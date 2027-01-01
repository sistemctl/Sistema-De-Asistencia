from collections import defaultdict
from datetime import datetime, date, time, timedelta
from functools import lru_cache
from types import SimpleNamespace
from typing import List, Dict, Optional
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload
from backend.models import (
    AttendanceJustification, AttendanceRecord, Employee, EmployeeDailySchedule, EmployeeLeave, Holiday, ReferenceShift, ShiftConfirmation, SystemConfig,
)
from backend.services import report_cache, shifts as pairing
from backend.services.assets import photo_ref
from backend.utils import get_local_now

@lru_cache(maxsize=512)  # son pocas horas distintas y se piden miles de veces por reporte
def parse_time(time_str: str) -> Optional[time]:
    if not time_str:
        return None
    try:
        return datetime.strptime(time_str, "%H:%M").time()
    except ValueError:
        return None

@lru_cache(maxsize=2048)  # cada fecha se escribe una vez por empleado
def _iso(day: date) -> str:
    return day.isoformat()

@lru_cache(maxsize=128)
def _work_days(text: str) -> frozenset:
    return frozenset(int(w) for w in text.split(",") if w.strip())

def _is_flexible(schedule, config) -> bool:
    """Sin hora fija: por el tipo de horario, o porque su nombre lo dice."""
    if schedule.shift_type == "flexible":
        return True
    return schedule.shift_type == "continuous" and (config.flexible_shift_enable if config else True) and "flex" in (schedule.name or "").lower()

# Desde este día, el turno programado de quien tiene horario flexible dice cuándo se lo esperaba. Sus horas salen siempre de sus
# marcaciones: así no se pierden si cambió de turno con otra persona. Antes de esta fecha nada se calcula distinto.
PLAN_FROM = date(2027, 1, 1)
NEAR_PLAN = timedelta(hours=4)  # una entrada más lejos de la hora programada es de otro turno

def event_kind(event_type: str, schedule) -> Optional[str]:
    """Entrada o salida, para las listas de marcaciones. Sin horas fijas no se sabe al recibirla: la hora no basta."""
    return None if schedule and schedule.shift_type == "flexible" else event_type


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
    if summary["is_present"] or justification:
        summary["unmarked"] = summary["pending"] = False
    return summary

def _set_worked(summary: Dict, seconds: float):
    minutes = int(seconds / 60)
    summary["hours_worked"] = round(seconds / 3600, 2)
    summary["minutes_worked"] = minutes
    summary["hours_worked_str"] = f"{minutes // 60} h {minutes % 60:02d} min"

def _must_check_in(config) -> bool:
    """Si quien no marca cuenta como no presente, según las reglas generales."""
    if not config:
        return True
    return config.require_checkin and not (config.no_checkin_enable and config.no_checkin_status in ("Present", "Normal"))


def _flexible_day(summary: Dict, shifts: list, references: list, config, plan=None) -> None:
    """Día de quien no tiene horas fijas: los turnos que empiezan ese día, aunque terminen al siguiente."""
    for shift in shifts:
        name, after = pairing.reference(shift, references)
        if plan and shift.start:
            late = shift.start.event_time - datetime.combine(date.fromisoformat(summary["date"]), parse_time(plan.work_start_time))
            if abs(late) <= NEAR_PLAN:
                name, after = plan.name, max(int(late.total_seconds() // 60), 0)
        summary["turns"].append({
            "start": shift.start and shift.start.event_time.isoformat(),
            "end": shift.end and shift.end.event_time.isoformat(),
            "minutes": shift.minutes, "state": shift.state, "name": name, "minutes_after_start": after, "confirmed": shift.confirmed,
        })
    for n, shift in enumerate(shifts[:2], 1):
        for key, mark in ((f"entry_{n}", shift.start), (f"exit_{n}", shift.end)):
            if mark:
                summary["punches"][key] = mark.event_time.isoformat()
                summary["auth_methods"][key] = mark.auth_method
    summary["on_shift"] = any(shift.state == "open" for shift in shifts)
    summary["missing_punches"] = any(shift.state == "review" for shift in shifts) and (config.require_checkout if config else True)
    minutes = sum(shift.minutes or 0 for shift in shifts)
    if minutes:
        _set_worked(summary, minutes * 60)


def calculate_daily_summary(employee: Employee, records: List[AttendanceRecord], target_date: date, config: SystemConfig, daily_schedule = None, is_holiday: bool = False, active_leave = None, justification = None, now: Optional[datetime] = None,
                            shifts: Optional[list] = None, references: list = ()) -> Dict:
    """
    Calculates the valid punches for an employee on a specific date, based on their schedule and system rules.
    shifts: turnos ya unidos de quien no tiene horas fijas (ver shifts.py). Sin ellos se unen con las marcaciones recibidas.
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

    planned = employee.schedule if is_off else schedule  # en su descanso también puede empezar un turno
    flexible = bool(planned) and _is_flexible(planned, config)

    plan = None
    if (not flexible and daily_schedule is not None and schedule and schedule.shift_type == "continuous" and target_date >= PLAN_FROM
            and employee.schedule and _is_flexible(employee.schedule, config) and parse_time(schedule.work_start_time)):
        plan, flexible = schedule, True

    if is_holiday and not plan:  # quien tiene turno programado en un festivo debe venir
        is_off = True

    if active_leave is not None:
        is_off = True

    # Sin hora fija de entrada nadie sabe a qué hora debía llegar: si no marca, no se puede decir que faltó
    has_hour = bool(schedule) and not _is_flexible(schedule, config) and parse_time(schedule.work_start_time) is not None
    given_off = (is_holiday and not plan) or active_leave is not None or (daily_schedule is not None and daily_schedule.is_off)
    unmarked = not given_off and (not schedule or (not is_off and not has_hour))
    # Todavía no es su hora de entrada, o el día aún no llega: tampoco faltó
    now = now or get_local_now().replace(tzinfo=None)
    pending = not is_off and (target_date > now.date() or (has_hour and datetime.combine(target_date, parse_time(schedule.work_start_time)) > now))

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
        day_records = [r for r in records if r.event_time.date() == target_date] if records else []

    # Sort chronologically
    if len(day_records) > 1:
        day_records.sort(key=lambda r: r.event_time)

    # Base result structure
    summary = {
        "employee_id": employee.id,
        "employee_name": employee.full_name,
        "employee_code": employee.employee_code,
        "department": employee.department.name if employee.department else "-",
        "photo_path": employee.photo_path,
        "date": _iso(target_date),
        "schedule_type": "none",
        "schedule_name": schedule.name if schedule else None,
        "work_start": schedule.work_start_time if schedule and has_hour else None,  # horas del turno de ese día, "07:30"
        "work_end": schedule.work_end_time if schedule and has_hour else None,
        "fixed_hour": has_hour and not is_off,  # ese día debía llegar a una hora conocida
        "unmarked": unmarked and not pending,  # no marcó y no se puede decir que faltó (ver _apply_justification)
        "pending": pending,           # no ha marcado, pero todavía no es la hora de su turno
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
        "minutes_worked": None,
        "is_holiday": is_holiday,
        "leave_type": active_leave.leave_type if active_leave else None,
        "is_early_exit": False,
        "is_off": is_off,
        "planned": plan.name if plan and not is_off else None,  # turno programado de quien tiene horario flexible
        "turns": [],                  # sin horas fijas: turnos que empiezan este día, con su entrada, su salida y sus minutos
        "on_shift": False,            # sin horas fijas: entró y todavía no sale
        "after_shift": False,         # sin horas fijas: ese día solo salió del turno que empezó el día anterior
        # Horarios con "marcar tardanza en entradas": minutos de retraso en entrada y regreso de almuerzo
        "mark_late_entries": False,
        "missing_entry_1": False,
        "late_entry_1_minutes": 0,
        "late_entry_2_minutes": 0,
        "lunch": None                 # jornada partida: horario del almuerzo y tolerancia del regreso (ver services/lunch.py)
    }

    if flexible:
        if shifts is None:
            shifts = pairing.pair_marks(records, now)
        started = [s for s in shifts if (s.start or s.end).event_time.date() == target_date]
        summary["schedule_type"] = "off" if is_off else planned.shift_type
        if started:
            summary["is_present"] = True
            _flexible_day(summary, started, references, config, plan)
        elif not summary["planned"] and any(s.end and s.end.event_time.date() == target_date for s in shifts):
            summary["after_shift"], summary["unmarked"] = True, False
        elif not is_off:
            summary["is_present"] = not _must_check_in(config)
        return _apply_justification(summary, justification)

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
                _set_worked(summary, (day_records[-1].event_time - day_records[0].event_time).total_seconds())
            else:
                summary["missing_punches"] = True
        if is_off:
            summary["schedule_type"] = "off"
        return _apply_justification(summary, justification)

    summary["schedule_type"] = schedule.shift_type
    
    # Load advanced rules from SystemConfig
    require_checkin = config.require_checkin if config else True
    require_checkout = config.require_checkout if config else True
    mark_late_enable = config.mark_late_enable if config else True
    mark_late_limit_minutes = config.mark_late_limit_minutes if config else 0
    no_checkin_enable = config.no_checkin_enable if config else True
    no_checkin_status = config.no_checkin_status if config else "Absent"

    if schedule.shift_type == "continuous":
        work_start = parse_time(schedule.work_start_time)
        work_end = parse_time(schedule.work_end_time)

        if not work_start or not work_end:
            return _apply_justification(summary, justification)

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

        # Calculate hours_worked for continuous shift
        e1 = summary["punches"]["entry_1"]
        x1 = summary["punches"]["exit_1"]
        if e1 and x1:
            try:
                worked_secs = (datetime.fromisoformat(x1) - datetime.fromisoformat(e1)).total_seconds()
                if worked_secs > 0:
                    _set_worked(summary, worked_secs)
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

        tolerance = (schedule.late_tolerance_minutes or 0) if getattr(schedule, "mark_late_entries", False) else 0
        summary["lunch"] = {"start": schedule.lunch_start_time, "end": schedule.lunch_end_time, "tolerance": tolerance}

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
                _set_worked(summary, total_secs)
        except Exception:
            pass

    if day_records:
        summary["is_present"] = True

    return _apply_justification(summary, justification)

def worked_since(first_day: date):
    """Filtro: personal activo, más los inactivos que todavía trabajaban ese día o después."""
    return or_(Employee.is_active == True, Employee.inactive_since >= first_day)  # noqa: E712


LEAVES = {"vacation": "Vacaciones", "medical": "Incapacidad", "paid_leave": "Licencia remunerada",
          "unpaid_leave": "Licencia no remunerada", "suspension": "Suspensión"}


def late_minutes(s: Dict) -> tuple:
    """Minutos tarde al entrar y al volver del almuerzo."""
    if not (s["is_present"] and s["is_late"]):
        return 0, 0
    if s["mark_late_entries"]:
        return s["late_entry_1_minutes"], s["late_entry_2_minutes"]
    start, entry = parse_time(s["work_start"] or ""), s["punches"]["entry_1"]
    return (_late_minutes(entry, datetime.combine(date.fromisoformat(s["date"]), start)) if start else 0), 0


def late_text(s: Dict) -> str:
    entry, lunch = late_minutes(s)
    return f"{entry} min de tardanza" if entry else f"{lunch} min en el regreso de almuerzo" if lunch else "Tardanza"


def is_absent(s: Dict) -> bool:
    """Debía venir a una hora conocida y no marcó, sin permiso ni justificación."""
    return not (s["is_present"] or s["is_off"] or s["leave_type"] or s["after_shift"] or s["unmarked"] or s["pending"] or s["justification"])


def day_status(s: Dict) -> tuple:
    """Estado del día y su nombre. Lo usan el PDF, el Excel y el correo diario, para que digan lo mismo."""
    if s.get("justification"):
        return "justified", "A tiempo (justificado)" if s["justification"]["override_status"] == "on_time" else "Justificado"
    if s["leave_type"]:
        return "leave", LEAVES.get(s["leave_type"], "Novedad")
    if s["is_present"]:
        if s["is_late"]:
            return "late", "Tardanza"
        if s["on_shift"]:
            return "ontime", "En turno"
        if any(t["state"] == "review" for t in s["turns"]):
            return "review", "Por revisar"
        return "ontime", "A tiempo" if s["fixed_hour"] and s["punches"]["entry_1"] and not s["turns"] else "Asistió"
    if s["after_shift"]:
        return "off", "Salida del turno anterior"
    if s["is_holiday"] and s["is_off"]:
        return "off", "Festivo"
    if s["unmarked"]:
        return "unmarked", "Sin marcación"
    if s["pending"]:
        return "pending", "Pendiente"
    return ("off", "Descanso") if s["is_off"] else ("absent", "Ausente")


def expected_day(s: Dict) -> bool:
    """Día en que se esperaba a la persona: sin festivo, descanso ni novedad. Un festivo es descanso, salvo con turno programado."""
    return not (s["is_off"] or s["leave_type"])


def day_counts(days: List[Dict]) -> Dict:
    """Cuentas de un grupo de días. Las tarjetas, las listas y el PDF salen de aquí."""
    attended = [s for s in days if s["is_present"] and expected_day(s)]
    late = [late_minutes(s) for s in days if s["is_present"] and s["is_late"]]
    return {
        "days": len(days),
        "present": sum(s["is_present"] for s in days),
        "late": len(late),
        "late_minutes": sum(map(sum, late)),
        "absent": sum(map(is_absent, days)),
        "unmarked": sum(s["unmarked"] for s in days),
        "incomplete": sum(s["is_present"] and s["missing_punches"] for s in days),
        "minutes_worked": sum(s["minutes_worked"] or 0 for s in days),
        "pending": sum(s["pending"] for s in days),
        "fixed": sum(s["fixed_hour"] and (s["is_present"] or is_absent(s)) for s in days),  # días con hora de entrada conocida
        "attended": len(attended),                            # sin contar a quien vino en descanso o festivo
        "ontime": sum(not s["is_late"] for s in attended),
        "attended_fixed": sum(s["fixed_hour"] and not s["turns"] for s in attended),
    }


def shifts_of(days: List[Dict]) -> list:
    """Turnos distintos del período: nombre, hora de entrada y de salida (sin horas si no tiene hora fija)."""
    return sorted({(s["schedule_name"], s["work_start"] or "", s["work_end"] or "") for s in days if s["schedule_name"]})


def punctuality(counts: Dict) -> Optional[float]:
    """Porcentaje de días asistidos en que llegó a tiempo. None si nunca tuvo una hora de entrada que cumplir."""
    return round(counts["ontime"] / counts["attended"] * 100, 1) if counts["attended_fixed"] else None


def absence_rate(counts: Dict) -> Optional[float]:
    """Porcentaje de ausencias sobre los días con hora de entrada conocida."""
    return round(counts["absent"] / counts["fixed"] * 100, 1) if counts["fixed"] else None


def worked_on(employee: Employee, day: date) -> bool:
    """Si la persona cuenta ese día en paneles y reportes. Un inactivo sin fecha de retiro no cuenta."""
    return bool(employee.is_active) or (employee.inactive_since is not None and day <= employee.inactive_since)


def _plain(row, **extra):
    """Copia simple de una fila. Leerla es mucho más rápido, y el cálculo consulta los mismos datos miles de veces."""
    return row and SimpleNamespace(**{c.key: getattr(row, c.key) for c in row.__table__.columns}, **extra)


def _day_calculator(db: Session, employees: List[Employee], date_from: date, date_to: date, now: Optional[datetime] = None):
    """Trae en pocas consultas todo lo del período y devuelve la función que calcula el día de una persona."""
    ids = [emp.id for emp in employees]
    now = now or get_local_now().replace(tzinfo=None)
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

    holidays = {h.date for h in db.query(Holiday).filter(Holiday.date >= date_from, Holiday.date <= date_to, Holiday.is_active == True)}  # noqa: E712

    dailies = {(d.employee_id, d.date): _plain(d, schedule=schedule_of(d)) for d in db.query(EmployeeDailySchedule).options(selectinload(EmployeeDailySchedule.schedule)).filter(
        EmployeeDailySchedule.employee_id.in_(ids),
        EmployeeDailySchedule.date >= date_from,
        EmployeeDailySchedule.date <= date_to
    )}

    def rows(who, start, end):  # solo las columnas que usa el cálculo
        return db.query(AttendanceRecord.employee_id, AttendanceRecord.event_time, AttendanceRecord.auth_method, AttendanceRecord.event_type).filter(
            AttendanceRecord.event_time >= start, AttendanceRecord.event_time < end, AttendanceRecord.employee_id.in_(who))

    # Incluye el día siguiente: ahí está la salida de un turno de noche
    first, last = datetime.combine(date_from, time.min), datetime.combine(date_to + timedelta(days=1), time.min)
    flexible = {id for id, p in people.items() if p.schedule and _is_flexible(p.schedule, config)}
    flexible |= {d.employee_id for d in dailies.values() if d.schedule and _is_flexible(d.schedule, config)}
    punches = defaultdict(list)
    for r in rows([id for id in ids if id not in flexible], first, last + timedelta(days=1)):
        punches[(r.employee_id, r.event_time.date())].append(r)

    # Sin horas fijas hay que ver enteras las marcaciones seguidas, o un día daría distinto según las fechas del reporte
    shifts, waiting, margin = defaultdict(list), flexible, timedelta(days=3)
    confirmed = defaultdict(list)
    for c in db.query(ShiftConfirmation).filter(ShiftConfirmation.employee_id.in_(flexible)) if flexible else []:
        confirmed[c.employee_id].append(c)
    while waiting:
        low, high, marks = first - margin, last + margin, {id: [] for id in waiting}
        seen = high if high < now else now + pairing.MAX_SHIFT * 2  # después de ahora no hay nada más que leer
        for r in rows(list(waiting), low, high):
            marks[r.employee_id].append(r)
        for id, found in marks.items():
            found.sort(key=lambda r: r.event_time)
            if margin.days > 90 or pairing.complete([r.event_time for r in found], first, last, low, seen):
                for r in found:
                    punches[(id, r.event_time.date())].append(r)
                for shift in pairing.pair_marks(found, now, confirmed[id]):
                    days = {mark.event_time.date() for mark in ((shift.start or shift.end), shift.end) if mark}
                    for day in days:
                        shifts[(id, day)].append(shift)
                waiting = waiting - {id}
        margin *= 3
    references = [SimpleNamespace(name=r.name, start=parse_time(r.start_time), minutes=r.minutes) for r in db.query(ReferenceShift).filter(ReferenceShift.is_active == True)] if flexible else []  # noqa: E712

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

    tomorrow = {}  # el día siguiente de cada fecha: se pide una vez por empleado
    no_marks = {}  # (horario, día) -> resultado de quien no marcó: es igual para todos los que comparten horario

    def at_night(schedule) -> bool:
        start, end = parse_time(schedule.work_start_time), parse_time(schedule.work_end_time)
        return bool(start and end and start > end)

    nights = {id for id, schedule in schedules.items() if schedule and at_night(schedule)}

    def without_marks(person, day: date) -> Dict:
        key = (person.schedule and person.schedule.id, day)
        if key not in no_marks:
            no_marks[key] = calculate_daily_summary(person, [], day, config, is_holiday=day in holidays, now=now)
        same = no_marks[key]
        return {**same, "employee_id": person.id, "employee_name": person.full_name, "employee_code": person.employee_code,
                "department": person.department.name if person.department else "-", "photo_path": person.photo_path,
                "punches": {**same["punches"]}, "auth_methods": {**same["auth_methods"]}, "turns": [], "lunch": same["lunch"] and {**same["lunch"]}}

    def calculate(emp: Employee, day: date) -> Dict:
        id = emp.id
        key, person = (id, day), people[id]
        after = tomorrow.get(day) or tomorrow.setdefault(day, day + timedelta(days=1))
        own, following = punches.get(key, []), punches.get((id, after), [])
        turns = shifts.get(key, []) if id in flexible else None
        if not (own or turns or key in dailies or key in leaves or key in justifications) and not (
                following and turns is None and person.schedule and person.schedule.id in nights):  # de noche, la salida está en el día siguiente
            return without_marks(person, day)
        return calculate_daily_summary(
            person,
            own + following,
            day,
            config,
            daily_schedule=dailies.get(key),
            is_holiday=day in holidays,
            active_leave=leaves.get(key),
            justification=justifications.get(key),
            now=now,
            shifts=turns,
            references=references
        )

    return calculate


# Área y horario de todos en una consulta cada uno, no una por persona
WITH_DETAILS = (selectinload(Employee.department), selectinload(Employee.schedule))


def process_days_bulk(db: Session, days: List[date]) -> Dict[date, List[Dict]]:
    """Resumen de todo el personal en cada uno de los días, en el orden recibido."""
    if not days:
        return {}
    found = {day: [] for day in days}
    for s in report_cache.remember(db, ("days", this_minute(), *days), lambda: _days_bulk(db, days)):
        found[date.fromisoformat(s["date"])].append(s)
    return found


def this_minute() -> datetime:
    """Quién sigue en turno o aún no llega depende de la hora: un cálculo guardado solo vale para el minuto en que se hizo."""
    return get_local_now().replace(tzinfo=None, second=0, microsecond=0)


def _days_bulk(db: Session, days: List[date]) -> List[Dict]:
    first, last = min(days), max(days)
    employees = db.query(Employee).options(*WITH_DETAILS).filter(worked_since(first)).all()
    calculate = _day_calculator(db, employees, first, last)
    return [calculate(emp, day) for day in days for emp in employees if worked_on(emp, day)]


def process_daily_attendance_bulk(db: Session, target_date: date) -> List[Dict]:
    return process_days_bulk(db, [target_date])[target_date]


# Cada persona está en uno solo, así que siempre suman el total del personal
GROUPS = ("ontime", "late", "absent", "pending", "unmarked", "off")


def _group(summary: Dict) -> str:
    if summary["is_present"]:
        return "late" if summary["is_late"] else "ontime"
    if summary["unmarked"]:
        return "unmarked"
    if summary["is_off"] or summary["justification"] or summary["after_shift"]:
        return "off"
    return "pending" if summary["pending"] else "absent"


def group_days(db: Session, days: List[date], now: datetime) -> Dict[date, List[Dict]]:
    """Resumen de cada día con «group» (ver GROUPS). Lo usa el panel de inicio."""
    first, last = min(days), max(days)
    employees = db.query(Employee).options(*WITH_DETAILS).filter(worked_since(first)).all()
    calculate = _day_calculator(db, employees, first, last, now)
    result = {}
    for day in days:
        result[day] = []
        for emp in employees:
            if worked_on(emp, day):
                summary = calculate(emp, day)
                result[day].append({**summary, "department_id": emp.department_id, "group": _group(summary)})
    return result


def _every_day(db: Session, date_from: date, date_to: date, employee_id, search, department_id, position_id, schedule_id) -> List[Dict]:
    """Cada día de cada empleado que cumple los filtros."""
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
    calculate = _day_calculator(db, employees, date_from, date_to)
    return [calculate(emp, d) for emp in employees for d in (days if emp.is_active else [d for d in days if worked_on(emp, d)])]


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
    asked = (date_from, date_to, employee_id, search or "", department_id, position_id, schedule_id)
    daily_summaries = list(report_cache.remember(db, ("report", this_minute(), *asked), lambda: _every_day(db, *asked)))

    if granularity == "daily":
        daily_summaries.sort(key=lambda s: (s["date"], s["employee_name"]), reverse=True)
        return daily_summaries

    groups = defaultdict(list)
    for s in daily_summaries:
        day = date.fromisoformat(s["date"])
        first = day - timedelta(days=day.weekday()) if granularity == "weekly" else day.replace(day=1)
        groups[(s["employee_id"], first)].append(s)

    result = []
    for (emp_id, first), days_of in groups.items():
        last = first + timedelta(days=6) if granularity == "weekly" else (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)
        start, sample = max(first, date_from), days_of[0]
        nothing = dict.fromkeys(("entry_1", "exit_1", "entry_2", "exit_2"))
        result.append({
            "employee_id": emp_id,
            **{key: sample[key] for key in ("employee_name", "employee_code", "department", "photo_path", "schedule_type")},
            "shifts": shifts_of(days_of),
            "date": start.isoformat(),
            "punches": nothing,
            "auth_methods": nothing,
            "total_raw_events": sum(x["total_raw_events"] for x in days_of),
            **{key: any(x[key] for x in days_of) for key in ("is_present", "is_late", "missing_punches")},
            "counts": day_counts(days_of),
            "period_start": start.isoformat(),
            "period_end": min(last, date_to).isoformat(),
        })
    result.sort(key=lambda s: (s["period_start"], s["employee_name"]), reverse=True)
    return result
