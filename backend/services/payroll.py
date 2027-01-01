"""Jornadas por revisar y horas para nómina. Da horas, no dinero, y nunca inventa las que faltan.

Las horas son las mismas de Asistencia: aquí solo se reparten según el reloj (día o noche) y el calendario (domingo o festivo).
Una jornada cuenta entera en el período en que empieza, aunque termine al día siguiente."""
import statistics
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import List, Optional

from sqlalchemy.orm import Session, selectinload

from backend.models import AttendanceRecord, Employee, Holiday, ShiftConfirmation, SystemConfig
from backend.services import report_cache, shifts as pairing
from backend.services.attendance_processor import WITH_DETAILS, _day_calculator, parse_time, worked_on, worked_since
from backend.utils import get_local_now

KINDS = ("day", "night", "holiday_day", "holiday_night")
MARKS = {  # marcaciones de una jornada con horas fijas: clave, tipo y nombre
    "split": (("entry_1", "entry", "la entrada"), ("exit_1", "exit", "la salida a almuerzo"), ("entry_2", "entry", "el regreso de almuerzo"), ("exit_2", "exit", "la salida")),
    "other": (("entry_1", "entry", "la entrada"), ("exit_1", "exit", "la salida")),
}
SLOTS = {"split": dict(entry_1="start", exit_1="lunch_out", entry_2="lunch_in", exit_2="end"), "other": dict(entry_1="start", exit_1="end")}
LATE_EXIT = timedelta(hours=4)  # hasta cuándo puede llegar la salida de una jornada con horas fijas


def rules(db: Session) -> dict:
    config = db.query(SystemConfig).first()
    return {"night_start": config.night_start if config else "19:00", "night_end": config.night_end if config else "06:00", "weekly_hours": config.weekly_hours if config else 42}


def split_minutes(parts: list, night: tuple, holidays: set) -> dict:
    """Minutos de cada tipo entre la entrada y la salida de cada parte. Suman exactamente los minutos de la jornada."""
    (start_night, end_night), result = night, dict.fromkeys(KINDS, 0)
    seconds = counted = 0
    for at, end in parts:
        while at < end:
            midnight = datetime.combine(at.date(), time.min)
            cuts = (midnight + timedelta(days=1), datetime.combine(at.date(), start_night), datetime.combine(at.date(), end_night), end)
            until, clock = min(c for c in cuts if c > at), at.time()
            dark = clock >= start_night or clock < end_night if start_night > end_night else start_night <= clock < end_night
            free = at.weekday() == 6 or at.date() in holidays
            seconds += (until - at).total_seconds()
            minutes = int(seconds // 60)
            result[("holiday_" if free else "") + ("night" if dark else "day")] += minutes - counted
            at, counted = until, minutes
    return result


def journeys(s: dict, now: datetime) -> list:
    """Jornadas que empiezan ese día. state: «ok» tiene horas, «open» sigue en curso, «review» le falta algo.
    parts son los tramos que suman horas; missing, las marcaciones que faltan; reason, exit | entry | lunch | unclear."""
    moment = lambda iso: iso and datetime.fromisoformat(iso)  # noqa: E731
    if s["turns"]:
        found = []
        for t in s["turns"]:
            start, end = moment(t["start"]), moment(t["end"])
            gone = "exit" if not end else "entry" if not start else None
            review = t["state"] == "review"
            found.append(dict(start=start, end=end, lunch_out=None, lunch_in=None, minutes=t["minutes"], state=t["state"], name=t["name"], confirmed=t["confirmed"], flexible=True,
                              parts=[(start, end)] if t["state"] == "ok" else [], reason=(gone or "unclear") if review else None,
                              missing=[{"type": gone, "slot": "end" if gone == "exit" else "start", "label": "la salida" if gone == "exit" else "la entrada"}] if review and gone else []))
        return found
    marks = {key: moment(value) for key, value in s["punches"].items()}
    if not any(marks.values()):
        return []
    split = s["schedule_type"] == "split"
    wanted = MARKS["split" if split else "other"]
    parts = [(marks[a], marks[b]) for a, b in (("entry_1", "exit_1"), ("entry_2", "exit_2")) if marks[a] and marks[b] and marks[b] > marks[a]]
    if not split and marks["entry_1"] and marks["exit_1"] and marks["exit_1"] - marks["entry_1"] < pairing.SAME_MARK:
        # Una sola marcación, o la misma repetida: con horas fijas, después de la mitad de la jornada es la salida
        marks["entry_1" if marks["exit_1"] == marks["entry_1"] else "exit_1"] = None
    missing = [{"type": kind, "slot": SLOTS["split" if split else "other"][key], "label": label} for key, kind, label in wanted if not marks[key]]
    day, leaves = date.fromisoformat(s["date"]), parse_time(s["work_end"] or "")
    limit = datetime.combine(day + timedelta(days=1), time.min)
    if leaves:
        limit = datetime.combine(day + timedelta(days=s["work_end"] <= s["work_start"]), leaves) + LATE_EXIT
    last = marks["exit_2" if split else "exit_1"]
    state = "ok" if not missing and s["minutes_worked"] else "open" if missing and not last and now < limit else "review"
    gone = [m["label"] for m in missing]
    return [dict(start=marks["entry_1"], end=last, lunch_out=split and marks["exit_1"] or None, lunch_in=split and marks["entry_2"] or None, minutes=s["minutes_worked"], state=state, name=None,
                 confirmed=None, flexible=False, parts=parts, missing=missing if state == "review" else [],
                 reason=None if state != "review" else "exit" if "la salida" in gone else "entry" if "la entrada" in gone else "lunch" if gone else "unclear")]


def reason_text(j: dict) -> str:
    """Por qué está por revisar, en una frase."""
    gone = [m["label"] for m in j["missing"]]
    if gone:
        return f"Falta{'n' if len(gone) > 1 else ''} {' y '.join(filter(None, (', '.join(gone[:-1]), gone[-1])))}"
    if j["start"] and j["end"] and j["end"] - j["start"] < timedelta(hours=1):
        return "Menos de una hora entre las marcaciones"
    return "No es seguro que las marcaciones sean del mismo turno"


def _people(db: Session, first: date, search: str = "", department_id: Optional[int] = None, employee_id: Optional[int] = None) -> List[Employee]:
    query = db.query(Employee).filter(worked_since(first))
    if employee_id:
        query = query.filter(Employee.id == employee_id)
    if department_id:
        query = query.filter(Employee.department_id == department_id)
    for word in (search or "").split():
        like = f"%{word}%"
        query = query.filter(Employee.first_name.ilike(like) | Employee.last_name.ilike(like) | Employee.employee_code.ilike(like))
    return query.options(*WITH_DETAILS, selectinload(Employee.position)).all()


def _dates(first: date, last: date) -> list:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def to_review(db: Session, first: date, last: date, reason: str = "", **who) -> list:
    """Jornadas por revisar del período, de la más reciente a la más antigua."""
    now = get_local_now().replace(tzinfo=None)
    return report_cache.remember(db, ("review", now.replace(second=0, microsecond=0), first, last, reason, *sorted(who.items())), lambda: _to_review(db, first, last, reason, now, **who))


def _to_review(db: Session, first: date, last: date, reason: str, now: datetime, **who) -> list:
    people = _people(db, first, **who)
    calculate = _day_calculator(db, people, first, last, now)
    rows = []
    for emp in people:
        for day in _dates(first, last):
            if worked_on(emp, day):
                s = calculate(emp, day)
                rows += [dict(j, summary=s) for j in journeys(s, now) if j["state"] == "review" and (not reason or j["reason"] == reason)]
    return sorted(rows, key=lambda r: (-date.fromisoformat(r["summary"]["date"]).toordinal(), r["summary"]["employee_name"], r["start"] or r["end"]))


def pending(db: Session, employee_ids: set, first: date, last: date, now: datetime) -> dict:
    """Jornadas por revisar de esas personas, por empleado, fecha, entrada y salida: para corregir varias sin calcular cada una."""
    people = db.query(Employee).options(*WITH_DETAILS).filter(Employee.id.in_(employee_ids)).all()
    calculate = _day_calculator(db, people, first, last, now)
    return {(emp.id, day, j["start"], j["end"]): dict(j, summary=s) for emp in people for day in _dates(first, last) if worked_on(emp, day)
            for s in [calculate(emp, day)] for j in journeys(s, now) if j["state"] == "review"}


def place_times(row: dict, times: dict) -> list:
    """Día y tipo de cada hora escrita para una jornada por revisar: [(tipo, momento)]. Solo para las marcaciones que le faltan."""
    missing = {m["slot"]: m["type"] for m in row["missing"]}
    if not times or set(times) - set(missing):
        raise ValueError("Esa marcación ya no falta. Actualiza la lista.")
    s, marks = row["summary"], {slot: row[slot] for slot in ("start", "lunch_out", "lunch_in", "end")}
    day = date.fromisoformat(s["date"])
    for slot, at in times.items():
        when = datetime.combine(day, at)
        if row["flexible"]:  # un turno dura menos de un día: la hora solo puede caer antes o después de la que ya está
            known = row["start"] or row["end"]
            when = datetime.combine(known.date(), at)
            if slot == "end" and when <= known:
                when += timedelta(days=1)
            elif slot == "start" and when >= known:
                when -= timedelta(days=1)
        elif s["work_start"] and s["work_end"] <= s["work_start"] and when < datetime.combine(day, parse_time(s["work_start"])) - LATE_EXIT:
            when += timedelta(days=1)  # turno fijo de noche: esa hora es de la mañana siguiente
        marks[slot] = when
    order = [m for m in marks.values() if m]
    if any(b <= a for a, b in zip(order, order[1:])):
        raise ValueError("Las horas no están en orden. Revisa si falta otra marcación o si la hora es de la tarde.")
    return [(missing[slot], marks[slot]) for slot in times]


def ignored_times(db: Session, row: dict, times: dict, now: datetime) -> str:
    """Con horas fijas, una marcación muy lejos de su hora se toma como otra o no cuenta. Dice cuál, o "" si todas sirvieron.
    Se llama con las marcaciones ya agregadas y sin confirmar el guardado."""
    day = date.fromisoformat(row["summary"]["date"])
    emp = db.query(Employee).options(*WITH_DETAILS).filter(Employee.id == row["summary"]["employee_id"]).one()
    found = journeys(_day_calculator(db, [emp], day, day, now)(emp, day), now)
    labels = {m["slot"]: m["label"] for m in row["missing"]}
    return next((f"Con el horario de ese día, las {at:%H:%M} no cuentan como {labels[slot]}. No se guardó."
                 for slot, at in times.items() if not found or not found[0][slot] or found[0][slot].time().replace(second=0) != at.replace(second=0)), "")


def usual_times(db: Session, rows: list) -> None:
    """Agrega a cada jornada «usual»: a qué hora suele marcar esa persona lo que falta. Es una ayuda para preguntar, no un dato."""
    rows = [r for r in rows if r["flexible"] and r["missing"]]
    if not rows:
        return
    days, ids = [(r["start"] or r["end"]) for r in rows], {r["summary"]["employee_id"] for r in rows}
    marks, shifts = defaultdict(list), {}
    for r in db.query(AttendanceRecord.employee_id, AttendanceRecord.event_time, AttendanceRecord.auth_method, AttendanceRecord.event_type).filter(
            AttendanceRecord.employee_id.in_(ids), AttendanceRecord.event_time >= min(days) - timedelta(days=45), AttendanceRecord.event_time < max(days) + timedelta(days=45)):
        marks[r.employee_id].append(r)
    for id, found in marks.items():
        shifts[id] = [s for s in pairing.pair_marks(found) if s.state == "ok"]
    clock = lambda t: t.hour * 60 + t.minute  # noqa: E731
    for r in rows:
        known, side = (r["start"], "start") if r["start"] else (r["end"], "end")
        gap = lambda s: abs(clock(getattr(s, side).event_time) - clock(known)) % 1440  # noqa: E731, B023
        alike = [s.minutes for s in shifts.get(r["summary"]["employee_id"], []) if min(gap(s), 1440 - gap(s)) <= 60]
        if len(alike) >= 3:
            length = timedelta(minutes=statistics.median(alike))
            when = known + length if side == "start" else known - length
            when = when.replace(minute=0, second=0, microsecond=0) + timedelta(minutes=round((when.minute + when.second / 60) / 5) * 5)
            r["usual"] = {"time": when.strftime("%H:%M"), "next_day": when.date() > known.date(), "previous_day": when.date() < known.date(), "times": len(alike)}


def confirmed_shifts(db: Session, first: date, last: date, **who) -> list:
    """Turnos confirmados a mano que empiezan en el período."""
    ids = {e.id for e in _people(db, first, **who)}
    start, end = datetime.combine(first, time.min), datetime.combine(last + timedelta(days=1), time.min)
    return [c for c in db.query(ShiftConfirmation).options(selectinload(ShiftConfirmation.user), selectinload(ShiftConfirmation.employee).selectinload(Employee.department)).filter(
        ShiftConfirmation.start_time >= start, ShiftConfirmation.start_time < end).order_by(ShiftConfirmation.start_time.desc(), ShiftConfirmation.id.desc()) if c.employee_id in ids]


def summary(db: Session, first: date, last: date, **who) -> dict:
    """Una fila por empleado con sus horas del período, y cada jornada para poder comprobarlas."""
    now = get_local_now().replace(tzinfo=None)
    return report_cache.remember(db, ("payroll", now.replace(second=0, microsecond=0), first, last, *sorted(who.items())), lambda: _summary(db, first, last, now, **who), weight=lambda s: len(s["rows"]) + len(s["detail"]))


def _summary(db: Session, first: date, last: date, now: datetime, **who) -> dict:
    people, rule = _people(db, first, **who), rules(db)
    night = parse_time(rule["night_start"]), parse_time(rule["night_end"])
    monday = first - timedelta(days=first.weekday())  # las semanas se suman completas, aunque empiecen antes del período
    calculate = _day_calculator(db, people, monday, last, now)
    holidays = {d for (d,) in db.query(Holiday.date).filter(Holiday.is_active == True, Holiday.date >= monday, Holiday.date <= last + timedelta(days=2))}  # noqa: E712
    rows, detail = [], []
    for emp in sorted(people, key=lambda e: e.full_name.strip().lower()):
        row = {"employee_id": emp.id, "employee_name": emp.full_name, "employee_code": emp.employee_code, "department": emp.department.name if emp.department else "",
               "position": emp.position.name if emp.position else "", "photo_path": None, "shifts": 0, **dict.fromkeys(KINDS, 0), "total": 0, "over": 0, "review": 0, "open": 0, "excused": 0}
        weeks = defaultdict(int)
        for day in _dates(monday, last):
            if not worked_on(emp, day):
                continue
            s = calculate(emp, day)
            weeks[day - timedelta(days=day.weekday())] += s["minutes_worked"] or 0
            if day < first:
                continue
            row["excused"] += bool(s["leave_type"] or s["justification"])
            row["photo_path"] = s["photo_path"]
            for j in journeys(s, now):
                parts = split_minutes(j["parts"], night, holidays)
                total = sum(parts.values())
                for kind in KINDS:
                    row[kind] += parts[kind]
                row["total"] += total
                row["shifts"] += j["state"] == "ok"
                row["review"] += j["state"] == "review"
                row["open"] += j["state"] == "open"
                detail.append({**j, **parts, "employee": row, "date": day, "total": total})
        # Una semana se cuenta en el período en que termina su domingo: así no se cuenta dos veces ni se pierde
        row["over"] = sum(max(minutes - rule["weekly_hours"] * 60, 0) for week, minutes in weeks.items() if week + timedelta(days=6) <= last)
        rows.append(row)
    return {"rules": rule, "rows": rows, "detail": detail}


def state_text(row: dict) -> str:
    if row["review"]:
        return "Incompleto: faltan horas"
    if row["open"]:
        return "En curso"
    return "Completo" if row["shifts"] else "Sin jornadas"
