from collections import defaultdict
from datetime import datetime, date, time, timedelta
from functools import lru_cache
from types import SimpleNamespace
from typing import List, Dict, Optional
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload
from backend.models import (
    AttendanceJustification, AttendanceRecord, Employee, EmployeeDailySchedule, EmployeeLeave, Holiday, SystemConfig,
)
from backend.services.assets import photo_ref

@lru_cache(maxsize=512)  # son pocas horas distintas y se piden miles de veces por reporte
def parse_time(time_str: str) -> Optional[time]:
    if not time_str:
        return None
    try:
        return datetime.strptime(time_str, "%H:%M").time()
    except ValueError:
        return None

@lru_cache(maxsize=128)
def _work_days(text: str) -> frozenset:
    return frozenset(int(w) for w in text.split(",") if w.strip())

def _is_flexible(schedule, config) -> bool:
    """Sin hora fija: por el tipo de horario, o porque su nombre lo dice."""
    if schedule.shift_type == "flexible":
        return True
    return schedule.shift_type == "continuous" and (config.flexible_shift_enable if config else True) and "flex" in (schedule.name or "").lower()

def _late_minutes(punch_iso: Optional[str], expected: datetime, tolerance: int = 0) -> int:
    """Minutos completos de retraso respecto a la hora programada (07:40 vs 07:30 -> 10).
    Devuelve 0 si el retraso no supera la tolerancia."""
    if not punch_iso:
        return 0
    try:
        diff = (datetime.fromisoformat(punch_iso) - expected).total_seconds()
    except Exception:
        return 0
    minutes = int(diff // 60) if diff > 0 else 0
    return minutes if minutes > max(tolerance or 0, 0) else 0

def _apply_justification(summary: Dict, justification) -> Dict:
    summary["justification"] = None
    if justification:
        summary["justification"] = {
            "id": justification.id,
            "justification_type": justification.justification_type,
            "reason": justification.reason,
            "override_status": justification.override_status,
            "document_path": justification.document_path
        }
        if justification.override_status == "present":
            summary["is_present"] = True
            summary["missing_punches"] = False
        elif justification.override_status == "on_time":
            summary["is_present"] = True
            summary["is_late"] = False
            summary["late_entry_1_minutes"] = 0
            summary["late_entry_2_minutes"] = 0
    return summary

def calculate_daily_summary(employee: Employee, records: List[AttendanceRecord], target_date: date, config: SystemConfig, daily_schedule = None, is_holiday: bool = False, active_leave = None, justification = None) -> Dict:
    """
    Calculates the valid punches for an employee on a specific date, based on their schedule and system rules.
    """
    # Determine if there is a daily override, otherwise fallback to static schedule
    is_off = False
    if daily_schedule is not None:
        if daily_schedule.is_off:
            schedule = None
            is_off = True
        else:
            schedule = daily_schedule.schedule
    else:
        schedule = employee.schedule
        if schedule:
            try:
                is_off = (target_date.weekday() + 1) not in _work_days(schedule.work_days)
            except Exception:
                is_off = False
        else:
            is_off = True

    if is_holiday:
        is_off = True

    if active_leave is not None:
        is_off = True

    if is_off:
        schedule = None

    # Filter records, checking if it is a night shift crossing midnight
    is_night_shift = False
    if schedule and schedule.shift_type == "continuous":
        work_start = parse_time(schedule.work_start_time)
        work_end = parse_time(schedule.work_end_time)
        if work_start and work_end and work_start > work_end:
            is_night_shift = True

    if is_night_shift:
        target_start = datetime.combine(target_date, work_start)
        target_end = datetime.combine(target_date + timedelta(days=1), work_end)
        window_start = target_start - timedelta(hours=4)
        window_end = target_end + timedelta(hours=4)
        day_records = [r for r in records if window_start <= r.event_time <= window_end]
    else:
        day_records = [r for r in records if r.event_time.date() == target_date]

    # Sort chronologically
    day_records.sort(key=lambda r: r.event_time)

    # Base result structure
    summary = {
        "employee_id": employee.id,
        "employee_name": employee.full_name,
        "employee_code": employee.employee_code,
        "department": employee.department.name if employee.department else "-",
        "photo_path": employee.photo_path,
        "date": target_date.isoformat(),
        "schedule_type": "none",
        "work_start": None,           # hora de entrada del turno de ese día, "07:30"
        "punches": {
            "entry_1": None,
            "exit_1": None,
            "entry_2": None,
            "exit_2": None
        },
        "auth_methods": {
            "entry_1": None,
            "exit_1": None,
            "entry_2": None,
            "exit_2": None
        },
        "total_raw_events": len(day_records),
        "is_present": False,
        "is_late": False,
        "missing_punches": False,
        "hours_worked": None,         # float hours, e.g. 8.5
        "hours_worked_str": "-",      # formatted, e.g. "8 h 30 min"
        "is_holiday": is_holiday,
        "leave_type": active_leave.leave_type if active_leave else None,
        "is_early_exit": False,
        "is_off": is_off,
        # Horarios con "marcar tardanza en entradas": minutos de retraso en entrada y regreso de almuerzo
        "mark_late_entries": False,
        "missing_entry_1": False,
        "late_entry_1_minutes": 0,
        "late_entry_2_minutes": 0
    }


    if not schedule:
        # If no schedule, fallback to simply first and last punch of the day
        if day_records:
            summary["punches"]["entry_1"] = day_records[0].event_time.isoformat()
            summary["auth_methods"]["entry_1"] = day_records[0].auth_method
            summary["is_present"] = True
            if len(day_records) > 1:
                summary["punches"]["exit_1"] = day_records[-1].event_time.isoformat()
                summary["auth_methods"]["exit_1"] = day_records[-1].auth_method
                # Calculate hours worked
                worked_secs = (day_records[-1].event_time - day_records[0].event_time).total_seconds()
                summary["hours_worked"] = round(worked_secs / 3600, 2)
                h, m = divmod(int(worked_secs / 60), 60)
                summary["hours_worked_str"] = f"{h} h {m:02d} min"
            else:
                summary["missing_punches"] = True
        if is_off:
            summary["schedule_type"] = "off"
        return _apply_justification(summary, justification)

    summary["schedule_type"] = schedule.shift_type
    summary["work_start"] = schedule.work_start_time
    
    # Load advanced rules from SystemConfig
    require_checkin = config.require_checkin if config else True
    require_checkout = config.require_checkout if config else True
    mark_late_enable = config.mark_late_enable if config else True
    mark_late_limit_minutes = config.mark_late_limit_minutes if config else 0
    no_checkin_enable = config.no_checkin_enable if config else True
    no_checkin_status = config.no_checkin_status if config else "Absent"

    if schedule.shift_type in ("continuous", "flexible"):
        is_flexible_sched = _is_flexible(schedule, config)

        work_start = parse_time(schedule.work_start_time) if (schedule.work_start_time and not is_flexible_sched) else None
        work_end = parse_time(schedule.work_end_time) if (schedule.work_end_time and not is_flexible_sched) else None

        if not is_flexible_sched and (not work_start or not work_end):
            return _apply_justification(summary, justification)

        if is_flexible_sched:
            # Flexible / marking shift logic (First punch = Entry, Last punch = Exit)
            if day_records:
                best_entry = day_records[0]
                summary["punches"]["entry_1"] = best_entry.event_time.isoformat()
                summary["auth_methods"]["entry_1"] = best_entry.auth_method
                summary["is_present"] = True
                summary["is_late"] = False
                
                if len(day_records) >= 2:
                    best_exit = day_records[-1]
                    summary["punches"]["exit_1"] = best_exit.event_time.isoformat()
                    summary["auth_methods"]["exit_1"] = best_exit.auth_method
                else:
                    if require_checkout:
                        summary["missing_punches"] = True
            else:
                if require_checkin:
                    if no_checkin_enable:
                        if no_checkin_status == "Absent":
                            summary["is_present"] = False
                        elif no_checkin_status in ["Present", "Normal"]:
                            summary["is_present"] = True
                else:
                    summary["is_present"] = True
        else:
            # Standard continuous shift logic
            target_start = datetime.combine(target_date, work_start)
            if work_start > work_end:
                target_end = datetime.combine(target_date + timedelta(days=1), work_end)
            else:
                target_end = datetime.combine(target_date, work_end)
            mid_point = target_start + (target_end - target_start) / 2

            entries = [r for r in day_records if r.event_time <= mid_point]
            exits = [r for r in day_records if r.event_time > mid_point]

            if entries:
                best_entry = min(entries, key=lambda r: abs((r.event_time - target_start).total_seconds()))
                summary["punches"]["entry_1"] = best_entry.event_time.isoformat()
                summary["auth_methods"]["entry_1"] = best_entry.auth_method
                summary["is_present"] = True
                
                # Check late based on delay
                diff_minutes = (best_entry.event_time - target_start).total_seconds() / 60.0
                if mark_late_enable and diff_minutes > mark_late_limit_minutes:
                    summary["is_late"] = True
            elif day_records and is_night_shift:
                # Solo la marca de la mañana siguiente: trabajó, pero no marcó la entrada. No es una tardanza de medio día
                summary["is_present"] = True
                summary["missing_punches"] = True
            elif day_records:
                best_entry = day_records[0]
                summary["punches"]["entry_1"] = best_entry.event_time.isoformat()
                summary["auth_methods"]["entry_1"] = best_entry.auth_method
                summary["is_present"] = True
                diff_minutes = (best_entry.event_time - target_start).total_seconds() / 60.0
                if diff_minutes > mark_late_limit_minutes:
                    summary["is_late"] = True
            else:
                if require_checkin:
                    if no_checkin_enable:
                        if no_checkin_status == "Absent":
                            summary["is_present"] = False
                        elif no_checkin_status in ["Present", "Normal"]:
                            summary["is_present"] = True
                else:
                    summary["is_present"] = True

            if exits:
                best_exit = min(exits, key=lambda r: abs((r.event_time - target_end).total_seconds()))
                summary["punches"]["exit_1"] = best_exit.event_time.isoformat()
                summary["auth_methods"]["exit_1"] = best_exit.auth_method
                
                # Check early checkout
                diff_minutes = (target_end - best_exit.event_time).total_seconds() / 60.0
                if diff_minutes > 0: # Left early
                    summary["is_early_exit"] = True
            else:
                if require_checkout:
                    summary["missing_punches"] = True

        # Calculate hours_worked for continuous shift (common to both flexible and strict)
        e1 = summary["punches"]["entry_1"]
        x1 = summary["punches"]["exit_1"]
        if e1 and x1:
            try:
                worked_secs = (datetime.fromisoformat(x1) - datetime.fromisoformat(e1)).total_seconds()
                if worked_secs > 0:
                    summary["hours_worked"] = round(worked_secs / 3600, 2)
                    h, m = divmod(int(worked_secs / 60), 60)
                    summary["hours_worked_str"] = f"{h} h {m:02d} min"
            except Exception:
                pass

    elif schedule.shift_type == "split":
        # 2 Entries, 2 Exits
        s_start = parse_time(schedule.work_start_time)
        s_lunch_start = parse_time(schedule.lunch_start_time)
        s_lunch_end = parse_time(schedule.lunch_end_time)
        s_end = parse_time(schedule.work_end_time)

        if not (s_start and s_lunch_start and s_lunch_end and s_end):
            return _apply_justification(summary, justification)

        t_start = datetime.combine(target_date, s_start)
        t_lunch_s = datetime.combine(target_date, s_lunch_start)
        t_lunch_e = datetime.combine(target_date, s_lunch_end)
        t_end = datetime.combine(target_date, s_end)

        mid_morning = t_start + (t_lunch_s - t_start) / 2
        # Hora límite de entrada configurable por horario (ej. 10:00): lo marcado antes
        # cuenta como entrada; después se toma como salida a almuerzo.
        s_cutoff = parse_time(getattr(schedule, "entry_cutoff_time", None) or "")
        if s_cutoff:
            t_cutoff = datetime.combine(target_date, s_cutoff)
            if t_start < t_cutoff < t_lunch_s:
                mid_morning = t_cutoff
        mid_lunch = t_lunch_s + (t_lunch_e - t_lunch_s) / 2
        mid_afternoon = t_lunch_e + (t_end - t_lunch_e) / 2

        w1_events = [r for r in day_records if r.event_time <= mid_morning]
        w2_events = [r for r in day_records if mid_morning < r.event_time <= mid_lunch]
        w3_events = [r for r in day_records if mid_lunch < r.event_time <= mid_afternoon]
        w4_events = [r for r in day_records if r.event_time > mid_afternoon]

        # Entry 1
        if w1_events:
            best = min(w1_events, key=lambda r: abs((r.event_time - t_start).total_seconds()))
            summary["punches"]["entry_1"] = best.event_time.isoformat()
            summary["auth_methods"]["entry_1"] = best.auth_method
            summary["is_present"] = True
            
            diff_minutes = (best.event_time - t_start).total_seconds() / 60.0
            if mark_late_enable and diff_minutes > mark_late_limit_minutes:
                summary["is_late"] = True
        elif day_records:
            # Marcó en el día pero no en la mañana: no se inventa la entrada copiando
            # otra marcación (antes la salida a almuerzo aparecía duplicada como entrada).
            summary["is_present"] = True
            summary["missing_entry_1"] = True
        else:
            if require_checkin:
                if no_checkin_enable:
                    if no_checkin_status == "Absent":
                        summary["is_present"] = False
                    elif no_checkin_status in ["Present", "Normal"]:
                        summary["is_present"] = True
            else:
                summary["is_present"] = True

        # Exit 1 (Lunch out)
        if w2_events:
            best = min(w2_events, key=lambda r: abs((r.event_time - t_lunch_s).total_seconds()))
            summary["punches"]["exit_1"] = best.event_time.isoformat()
            summary["auth_methods"]["exit_1"] = best.auth_method

        # Entry 2 (Lunch return)
        if w3_events:
            best = min(w3_events, key=lambda r: abs((r.event_time - t_lunch_e).total_seconds()))
            summary["punches"]["entry_2"] = best.event_time.isoformat()
            summary["auth_methods"]["entry_2"] = best.auth_method

        # Exit 2
        if w4_events:
            best = min(w4_events, key=lambda r: abs((r.event_time - t_end).total_seconds()))
            summary["punches"]["exit_2"] = best.event_time.isoformat()
            summary["auth_methods"]["exit_2"] = best.auth_method
            
            diff_minutes = (t_end - best.event_time).total_seconds() / 60.0
            if diff_minutes > 0: # Left early
                summary["is_early_exit"] = True

        # Check missing punches
        punches = summary["punches"]
        if not punches["entry_1"] or not punches["exit_1"] or not punches["entry_2"] or not punches["exit_2"]:
            if punches["entry_1"] or punches["exit_1"] or punches["entry_2"] or punches["exit_2"]:
                summary["missing_punches"] = True

        # Tardanza por horario (configurable desde la web): entrada vs inicio y
        # regreso de almuerzo vs fin de almuerzo, con la tolerancia propia del horario.
        if getattr(schedule, "mark_late_entries", False):
            tol = getattr(schedule, "late_tolerance_minutes", 0) or 0
            summary["mark_late_entries"] = True
            late_1 = _late_minutes(summary["punches"]["entry_1"], t_start, tol)
            late_2 = _late_minutes(summary["punches"]["entry_2"], t_lunch_e, tol)
            summary["late_entry_1_minutes"] = late_1
            summary["late_entry_2_minutes"] = late_2
            summary["is_late"] = late_1 > 0 or late_2 > 0

        # Calculate hours_worked for split shift (session 1 + session 2)
        e1 = summary["punches"]["entry_1"]
        x1 = summary["punches"]["exit_1"]
        e2 = summary["punches"]["entry_2"]
        x2 = summary["punches"]["exit_2"]
        total_secs = 0
        try:
            if e1 and x1:
                total_secs += max((datetime.fromisoformat(x1) - datetime.fromisoformat(e1)).total_seconds(), 0)
            if e2 and x2:
                total_secs += max((datetime.fromisoformat(x2) - datetime.fromisoformat(e2)).total_seconds(), 0)
            if total_secs > 0:
                summary["hours_worked"] = round(total_secs / 3600, 2)
                h, m = divmod(int(total_secs / 60), 60)
                summary["hours_worked_str"] = f"{h} h {m:02d} min"
        except Exception:
            pass

    if day_records:
        summary["is_present"] = True

    return _apply_justification(summary, justification)

def worked_since(first_day: date):
    """Filtro: personal activo, más los inactivos que todavía trabajaban ese día o después."""
    return or_(Employee.is_active == True, Employee.inactive_since >= first_day)  # noqa: E712


def late_text(s: Dict, day: date, start: Optional[time]) -> str:
    entry = s["punches"]["entry_1"]
    minutes = int((datetime.fromisoformat(entry) - datetime.combine(day, start)).total_seconds() // 60) if entry and start else 0
    if minutes > 0 and not (s["late_entry_2_minutes"] and not s["late_entry_1_minutes"]):
        return f"{minutes} min tarde"
    return f"{s['late_entry_2_minutes']} min al volver del almuerzo" if s["late_entry_2_minutes"] else "Tarde"


def worked_on(employee: Employee, day: date) -> bool:
    """Si la persona cuenta ese día en paneles y reportes. Un inactivo sin fecha de retiro no cuenta."""
    return bool(employee.is_active) or (employee.inactive_since is not None and day <= employee.inactive_since)


def _plain(row, **extra):
    """Copia simple de una fila. Leerla es mucho más rápido, y el cálculo consulta los mismos datos miles de veces."""
    return row and SimpleNamespace(**{c.key: getattr(row, c.key) for c in row.__table__.columns}, **extra)


def _day_calculator(db: Session, employees: List[Employee], date_from: date, date_to: date):
    """Trae en pocas consultas todo lo del período y devuelve la función que calcula el día de una persona."""
    ids = [emp.id for emp in employees]
    config = _plain(db.query(SystemConfig).first())
    schedules = {}

    def schedule_of(row):
        if row.schedule and row.schedule.id not in schedules:
            schedules[row.schedule.id] = _plain(row.schedule)
        return row.schedule and schedules[row.schedule.id]

    people = {emp.id: SimpleNamespace(
        id=emp.id, full_name=emp.full_name, employee_code=emp.employee_code, photo_path=photo_ref(emp.photo_path),
        department=emp.department and SimpleNamespace(name=emp.department.name), schedule=schedule_of(emp)
    ) for emp in employees}

    # Solo las columnas que usa el cálculo. Incluye el día siguiente: ahí está la salida de un turno de noche
    punches = defaultdict(list)
    for r in db.query(AttendanceRecord.employee_id, AttendanceRecord.event_time, AttendanceRecord.auth_method).filter(
        AttendanceRecord.event_time >= datetime.combine(date_from, time.min),
        AttendanceRecord.event_time <= datetime.combine(date_to + timedelta(days=1), time.max),
        AttendanceRecord.employee_id.in_(ids)
    ):
        punches[(r.employee_id, r.event_time.date())].append(r)

    holidays = {h.date for h in db.query(Holiday).filter(Holiday.date >= date_from, Holiday.date <= date_to, Holiday.is_active == True)}  # noqa: E712

    dailies = {(d.employee_id, d.date): _plain(d, schedule=schedule_of(d)) for d in db.query(EmployeeDailySchedule).options(selectinload(EmployeeDailySchedule.schedule)).filter(
        EmployeeDailySchedule.employee_id.in_(ids),
        EmployeeDailySchedule.date >= date_from,
        EmployeeDailySchedule.date <= date_to
    )}

    leaves = {}
    for leave in db.query(EmployeeLeave).filter(
        EmployeeLeave.employee_id.in_(ids),
        EmployeeLeave.start_date <= date_to,
        EmployeeLeave.end_date >= date_from
    ):
        day, last = max(leave.start_date, date_from), min(leave.end_date, date_to)
        while day <= last:
            leaves[(leave.employee_id, day)] = leave
            day += timedelta(days=1)

    justifications = {(j.employee_id, j.date): j for j in db.query(AttendanceJustification).filter(
        AttendanceJustification.employee_id.in_(ids),
        AttendanceJustification.date >= date_from,
        AttendanceJustification.date <= date_to
    )}

    def calculate(emp: Employee, day: date) -> Dict:
        key = (emp.id, day)
        return calculate_daily_summary(
            people[emp.id],
            punches.get(key, []) + punches.get((emp.id, day + timedelta(days=1)), []),
            day,
            config,
            daily_schedule=dailies.get(key),
            is_holiday=day in holidays,
            active_leave=leaves.get(key),
            justification=justifications.get(key)
        )

    def shift(emp: Employee, day: date):
        """Turno de ese día y si se le asignó descanso: manda lo asignado para esa fecha y, si no hay, su horario."""
        daily = dailies.get((emp.id, day))
        return (daily.schedule, daily.is_off) if daily else (people[emp.id].schedule, False)
    return calculate, shift, config


# Área y horario de todos en una consulta cada uno, no una por persona
WITH_DETAILS = (selectinload(Employee.department), selectinload(Employee.schedule))


def process_days_bulk(db: Session, days: List[date]) -> Dict[date, List[Dict]]:
    """Resumen de todo el personal en cada uno de los días, en el orden recibido."""
    if not days:
        return {}
    first, last = min(days), max(days)
    employees = db.query(Employee).options(*WITH_DETAILS).filter(worked_since(first)).all()
    calculate, _, _ = _day_calculator(db, employees, first, last)
    return {day: [calculate(emp, day) for emp in employees if worked_on(emp, day)] for day in days}


def process_daily_attendance_bulk(db: Session, target_date: date) -> List[Dict]:
    return process_days_bulk(db, [target_date])[target_date]


# Cada persona está en uno solo, así que siempre suman el total del personal
GROUPS = ("ontime", "late", "absent", "pending", "unmarked", "off")


def _group(summary: Dict, shift, day_off: bool, start: Optional[time], config, day: date, now: datetime) -> str:
    if summary["is_present"]:
        return "late" if summary["is_late"] else "ontime"
    if day_off or summary["is_holiday"] or summary["leave_type"] or summary["justification"]:
        return "off"
    if not shift:
        return "unmarked"
    if summary["is_off"]:  # ese día de la semana no trabaja
        return "off"
    if _is_flexible(shift, config) or not start:
        return "unmarked"  # nadie sabe a qué hora debía llegar: no se puede decir que faltó
    return "pending" if datetime.combine(day, start) > now else "absent"


def group_days(db: Session, days: List[date], now: datetime) -> Dict[date, List[Dict]]:
    """Resumen de cada día con «group» (ver GROUPS) y «shift_start», la hora a la que debía entrar. Lo usa el panel de inicio."""
    first, last = min(days), max(days)
    employees = db.query(Employee).options(*WITH_DETAILS).filter(worked_since(first)).all()
    calculate, shift_of, config = _day_calculator(db, employees, first, last)
    result = {}
    for day in days:
        result[day] = []
        for emp in employees:
            if worked_on(emp, day):
                summary, (shift, day_off) = calculate(emp, day), shift_of(emp, day)
                start = parse_time(shift.work_start_time) if shift else None
                result[day].append({**summary, "department_id": emp.department_id, "shift_start": start,
                                    "group": _group(summary, shift, day_off, start, config, day, now)})
    return result


def process_attendance_report(
    db: Session,
    date_from: date,
    date_to: date,
    employee_id: Optional[int] = None,
    search: Optional[str] = None,
    granularity: str = "daily",
    department_id: Optional[int] = None,
    position_id: Optional[int] = None,
    schedule_id: Optional[int] = None
) -> List[Dict]:
    """
    Processes and aggregates attendance summaries for a range of dates,
    with daily, weekly, or monthly granularity.
    """
    # 1. Build employee query
    employee_query = db.query(Employee).filter(worked_since(date_from))
    if employee_id:
        employee_query = employee_query.filter(Employee.id == employee_id)
    if department_id:
        employee_query = employee_query.filter(Employee.department_id == department_id)
    if position_id:
        employee_query = employee_query.filter(Employee.position_id == position_id)
    if schedule_id:
        employee_query = employee_query.filter(Employee.schedule_id == schedule_id)
    if search:
        employee_query = employee_query.filter(
            (Employee.first_name.ilike(f"%{search}%")) |
            (Employee.last_name.ilike(f"%{search}%")) |
            (Employee.employee_code.ilike(f"%{search}%"))
        )
    employees = employee_query.options(*WITH_DETAILS).all()
    if not employees:
        return []

    # 2. Calculate every day of the range
    days = [date_from + timedelta(days=i) for i in range((date_to - date_from).days + 1)]
    calculate, _, _ = _day_calculator(db, employees, date_from, date_to)
    daily_summaries = [calculate(emp, d) for emp in employees for d in days if worked_on(emp, d)]

    if granularity == "daily":
        daily_summaries.sort(key=lambda s: (s["date"], s["employee_name"]), reverse=True)
        return daily_summaries

    elif granularity == "weekly":
        # Group by employee_id, year, and week
        weekly_groups = defaultdict(list)
        for s in daily_summaries:
            s_date = date.fromisoformat(s["date"])
            iso_yr, iso_wk, _ = s_date.isocalendar()
            weekly_groups[(s["employee_id"], iso_yr, iso_wk)].append(s)

        weekly_summaries = []
        for (emp_id, yr, wk), day_sums in weekly_groups.items():
            first = day_sums[0]
            p_start = date.fromisocalendar(yr, wk, 1)
            p_end = date.fromisocalendar(yr, wk, 7)

            total_raw = sum(x["total_raw_events"] for x in day_sums)
            is_present = any(x["is_present"] for x in day_sums)
            is_late = any(x["is_late"] for x in day_sums)
            missing_punches = any(x["missing_punches"] for x in day_sums)

            weekly_summaries.append({
                "employee_id": emp_id,
                "employee_name": first["employee_name"],
                "employee_code": first["employee_code"],
                "department": first["department"],
                "photo_path": first.get("photo_path"),
                "date": p_start.isoformat(),
                "schedule_type": first["schedule_type"],
                "punches": {
                    "entry_1": None,
                    "exit_1": None,
                    "entry_2": None,
                    "exit_2": None
                },
                "auth_methods": {
                    "entry_1": None,
                    "exit_1": None,
                    "entry_2": None,
                    "exit_2": None
                },
                "total_raw_events": total_raw,
                "is_present": is_present,
                "is_late": is_late,
                "missing_punches": missing_punches,
                "period_start": p_start.isoformat(),
                "period_end": p_end.isoformat(),
            })

        weekly_summaries.sort(key=lambda s: (s["period_start"], s["employee_name"]), reverse=True)
        return weekly_summaries

    elif granularity == "monthly":
        # Group by employee_id, year, and month
        monthly_groups = defaultdict(list)
        for s in daily_summaries:
            s_date = date.fromisoformat(s["date"])
            monthly_groups[(s["employee_id"], s_date.year, s_date.month)].append(s)

        monthly_summaries = []
        for (emp_id, yr, mo), day_sums in monthly_groups.items():
            first = day_sums[0]
            p_start = date(yr, mo, 1)
            if mo == 12:
                p_end = date(yr + 1, 1, 1) - timedelta(days=1)
            else:
                p_end = date(yr, mo + 1, 1) - timedelta(days=1)

            total_raw = sum(x["total_raw_events"] for x in day_sums)
            is_present = any(x["is_present"] for x in day_sums)
            is_late = any(x["is_late"] for x in day_sums)
            missing_punches = any(x["missing_punches"] for x in day_sums)

            monthly_summaries.append({
                "employee_id": emp_id,
                "employee_name": first["employee_name"],
                "employee_code": first["employee_code"],
                "department": first["department"],
                "photo_path": first.get("photo_path"),
                "date": p_start.isoformat(),
                "schedule_type": first["schedule_type"],
                "punches": {
                    "entry_1": None,
                    "exit_1": None,
                    "entry_2": None,
                    "exit_2": None
                },
                "auth_methods": {
                    "entry_1": None,
                    "exit_1": None,
                    "entry_2": None,
                    "exit_2": None
                },
                "total_raw_events": total_raw,
                "is_present": is_present,
                "is_late": is_late,
                "missing_punches": missing_punches,
                "period_start": p_start.isoformat(),
                "period_end": p_end.isoformat(),
            })

        monthly_summaries.sort(key=lambda s: (s["period_start"], s["employee_name"]), reverse=True)
        return monthly_summaries

