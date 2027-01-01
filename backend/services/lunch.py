"""Control del almuerzo: a qué hora regresó cada empleado de jornada partida, quién regresó con tardanza y quién no marcó el regreso.

No cambia horas ni tardanzas de Asistencia. No marcar no prueba una tardanza: por eso son estados distintos, y lo que no se puede
saber con las marcaciones queda «Por aclarar»."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import List, Optional

from sqlalchemy.orm import Session

from backend.models import AttendanceRecord, EmployeeDailySchedule, Schedule
from backend.services.attendance_processor import _day_calculator, parse_time, worked_on
from backend.services.payroll import _dates, _people
from backend.services.shifts import SAME_MARK
from backend.utils import get_local_now

STATES = {"ontime": "A tiempo", "late": "Con tardanza", "missing": "No marcó el regreso", "unclear": "Por aclarar",
          "waiting": "Aún no marca el regreso", "open": "En almuerzo", "justified": "Justificado"}
ATTENTION = ("late", "missing", "unclear", "waiting")
SHORTEST = timedelta(minutes=20)   # dos marcaciones más seguidas que esto pueden ser la misma salida repetida
APART = timedelta(minutes=30)
ORDER = {state: i for i, state in enumerate(("waiting", "late", "missing", "unclear", "open", "ontime", "justified"))}


def read_lunch(marks: list, out: Optional[datetime], back: Optional[datetime], start: datetime, end: datetime, leaves: datetime) -> tuple:
    """Salida a almuerzo, regreso y, si no es seguro, por qué. marks: todas las del día, en orden.

    out y back son las que eligió Asistencia, que reparte el día en franjas fijas: allí un regreso a las 12:45 queda como salida
    repetida, y uno a las 16:10 como salida final. Aquí se miran todas las marcaciones para no decir que no marcó."""
    clear = []
    for mark in marks:
        if not clear or mark - clear[-1] >= SAME_MARK:
            clear.append(mark)
    noon, evening = start + (end - start) / 2, end + (leaves - end) / 2
    clock = lambda t: f"{t:%H:%M}"  # noqa: E731
    if out and not back:
        after = [m for m in clear if m > out and m - out >= SAME_MARK]
        for m in after:
            if m <= noon and m - out >= SHORTEST or m > evening and after[-1] - m >= APART:
                return out, m, None
            if m <= noon:
                return out, None, f"Marcaciones a las {clock(out)} y {clock(m)}: puede ser la salida repetida o el regreso"
    elif back and not out:
        middle = [m for m in clear if noon < m <= evening]
        if len(middle) > 1 and middle[0] < end - APART:
            return middle[0], middle[1], None
        if len(middle) > 1 and middle[0] < end < middle[1]:
            return None, None, f"Marcaciones a las {clock(middle[0])} y {clock(middle[1])}: no es seguro cuál es el regreso"
        if back < end - APART:
            return None, None, f"Una sola marcación, a las {clock(back)}: puede ser la salida o el regreso"
    elif not out:
        late = [m for m in clear if m > evening]
        if len(late) > 1 and late[-1] - late[0] >= APART:
            return None, None, f"Marcaciones a las {clock(late[0])} y {clock(late[-1])}: la primera puede ser el regreso"
    return out, back, None


def _day(s: dict, marks: list, now: datetime) -> Optional[dict]:
    """El almuerzo de un día. None si no aplica o todavía no hay nada que mostrar."""
    rule, moment = s["lunch"], lambda iso: iso and datetime.fromisoformat(iso)
    if not rule or not marks or s["leave_type"] or s["is_holiday"]:
        return None
    day = date.fromisoformat(s["date"])
    start, end, leaves = (datetime.combine(day, parse_time(t)) for t in (rule["start"], rule["end"], s["work_end"]))
    out, back, doubt = read_lunch(marks, moment(s["punches"]["exit_1"]), moment(s["punches"]["entry_2"]), start, end, leaves)
    late = max(int((back - end).total_seconds() // 60), 0) if back else 0
    late = late if late > rule["tolerance"] else 0
    if back:
        state = "late" if late else "ontime"
    elif now < end:
        if not out and not doubt:
            return None  # sigue en la mañana
        state, doubt = "open", None
    elif doubt:
        state = "unclear"
    else:
        state = "waiting" if now < leaves and marks[-1] <= end + (leaves - end) / 2 else "missing"
    if s["justification"]:
        state = "justified"
    note = doubt or (f"Última marcación: {marks[-1]:%H:%M}" if state in ("missing", "waiting") else "")
    if back and not s["punches"]["entry_1"] and not out:
        note = "Sin marcaciones en la mañana"
    return {"summary": s, "out": out, "back": back, "due": rule["end"], "late": late, "state": state, "note": note}


def days(db: Session, first: date, last: date, now: Optional[datetime] = None, **who) -> List[dict]:
    """El almuerzo de cada día con marcaciones, del más reciente al más antiguo; en cada día, primero lo que hay que atender."""
    now = now or get_local_now().replace(tzinfo=None)
    planned = {i for (i,) in db.query(EmployeeDailySchedule.employee_id).join(Schedule, Schedule.id == EmployeeDailySchedule.schedule_id).filter(
        Schedule.shift_type == "split", EmployeeDailySchedule.date >= first, EmployeeDailySchedule.date <= last)}
    people = [e for e in _people(db, first, **who) if e.id in planned or e.schedule and e.schedule.shift_type == "split"]
    if not people:
        return []
    marks = defaultdict(list)
    for id, at in db.query(AttendanceRecord.employee_id, AttendanceRecord.event_time).filter(
            AttendanceRecord.employee_id.in_([e.id for e in people]), AttendanceRecord.event_time >= datetime.combine(first, time.min),
            AttendanceRecord.event_time < datetime.combine(last + timedelta(days=1), time.min)).order_by(AttendanceRecord.event_time):
        marks[id, at.date()].append(at)
    calculate = _day_calculator(db, people, first, last, now)
    found = (_day(calculate(e, day), marks[e.id, day], now) for e in people for day in _dates(first, last) if marks.get((e.id, day)) and worked_on(e, day))
    return sorted(filter(None, found), key=lambda r: (-date.fromisoformat(r["summary"]["date"]).toordinal(), ORDER[r["state"]], -r["late"], r["summary"]["employee_name"]))


def by_employee(rows: List[dict]) -> List[dict]:
    """Cuántas veces en el período, de quien más se repite a quien menos. Los días justificados no cuentan en contra."""
    people = {}
    for r in rows:
        s = r["summary"]
        row = people.setdefault(s["employee_id"], {**{k: s[k] for k in ("employee_id", "employee_name", "employee_code", "department", "photo_path")},
                                                   "days": 0, **dict.fromkeys(STATES, 0), "late_minutes": 0})
        row["days"] += 1
        row[r["state"]] += 1
        row["late_minutes"] += r["late"] if r["state"] == "late" else 0
    return sorted(people.values(), key=lambda p: (-p["late"] - p["missing"], -p["late_minutes"], p["employee_name"]))
