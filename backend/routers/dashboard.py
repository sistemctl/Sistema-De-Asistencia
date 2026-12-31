"""Router del panel de inicio: cómo va el día, qué hay por atender, la semana y las últimas marcas."""
from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, selectinload

from backend.auth import get_current_user, require_see_people, sees_people
from backend.database import get_db
from backend.models import AttendanceRecord, Employee, EmployeeLeave
from backend.services.assets import photo_ref
from backend.services.attendance_processor import GROUPS, group_days
from backend.services.devices import active_devices, names_if_several
from backend.utils import get_local_now

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

SILENT_DAYS = 30
LEAVES = {
    "vacation": "Vacaciones",
    "medical": "Incapacidad médica",
    "paid_leave": "Licencia remunerada",
    "unpaid_leave": "Licencia no remunerada",
    "suspension": "Suspensión",
}


def _now() -> datetime:
    return get_local_now().replace(tzinfo=None)


def _day(text: Optional[str]) -> date:
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return _now().date()


def _count(people) -> dict:
    found = Counter(s["group"] for s in people)
    return {group: found[group] for group in GROUPS}


@router.get("/kpis")
def get_kpis(date: str = None, db: Session = Depends(get_db), user=Depends(get_current_user)):
    day = _day(date)
    people = group_days(db, [day], _now())[day]
    areas = {}
    for s in people:
        areas.setdefault(s["department_id"], []).append(s)
    departments = [dict(id=id, name=members[0]["department"] if id else None, total=len(members), **_count(members)) for id, members in areas.items()]
    # Primero donde falta más gente; quienes no tienen departamento, al final
    departments.sort(key=lambda d: (d["id"] is None, -d["absent"], -d["late"], -d["total"], d["name"] or ""))
    groups = _count(people)
    return dict(target_date=day.isoformat(), total_employees=len(people), today_present=groups["ontime"] + groups["late"], groups=groups,
                departments=departments if sees_people(user) else [])  # en un área de una persona, el número ya dice quién faltó


@router.get("/weekly")
def get_weekly_data(db: Session = Depends(get_db), _=Depends(get_current_user)):
    now = _now()
    days = [now.date() - timedelta(days=i) for i in range(6, -1, -1)]
    counts = [_count(people) for people in group_days(db, days, now).values()]
    return dict(labels=[day.strftime("%a %d/%m") for day in days], **{group: [c[group] for c in counts] for group in GROUPS})


@router.get("/recent-events")
def get_recent_events(limit: int = 8, db: Session = Depends(get_db), _=Depends(require_see_people)):
    records = (
        db.query(AttendanceRecord)
        .options(selectinload(AttendanceRecord.employee).selectinload(Employee.department))
        .order_by(AttendanceRecord.event_time.desc())
        .limit(limit)
        .all()
    )
    names = names_if_several(db)
    result = []
    for r in records:
        emp = r.employee
        result.append({
            "employee_name": emp.full_name if emp else "Desconocido",
            "employee_code": emp.employee_code if emp else "-",
            "event_time": r.event_time.isoformat(),
            "event_type": r.event_type,
            "auth_method": r.auth_method,
            "photo_path": photo_ref(emp.photo_path) if emp else None,
            "is_late": r.is_late,
            "device_name": names.get(r.device_id),
            "department": emp.department.name if (emp and emp.department) else None
        })
    return result


def _silent(db: Session):
    """Activos sin ninguna marca reciente: pudieron retirarse, o no quedaron bien en el biométrico."""
    today = _now().date()
    since = datetime.combine(today - timedelta(days=SILENT_DAYS), time.min)
    last = db.query(AttendanceRecord.employee_id, func.max(AttendanceRecord.event_time).label("at")).group_by(AttendanceRecord.employee_id).subquery()
    away = db.query(EmployeeLeave.employee_id).filter(EmployeeLeave.start_date <= today, EmployeeLeave.end_date >= today)
    return db.query(Employee, last.c.at).outerjoin(last, last.c.employee_id == Employee.id).filter(
        Employee.is_active == True,  # noqa: E712
        Employee.created_at < since,  # a quien acaba de entrar todavía no se le puede exigir
        or_(last.c.at.is_(None), last.c.at < since),
        Employee.id.not_in(away),
    )


@router.get("/attention")
def get_attention(db: Session = Depends(get_db), _=Depends(require_see_people)):
    """Lo que alguien debe resolver y no depende del día que se esté mirando."""
    missing = lambda condition: func.count(Employee.id).filter(condition)  # noqa: E731
    row = db.query(
        missing(Employee.department_id.is_(None)), missing(Employee.position_id.is_(None)), missing(Employee.schedule_id.is_(None)),
        missing(func.coalesce(Employee.photo_path, "") == ""),
    ).filter(Employee.is_active == True).one()  # noqa: E712
    return dict(
        missing=dict(zip(("department", "position", "schedule", "photo"), row)),
        silent=_silent(db).count(),
        silent_days=SILENT_DAYS,
        offline=[d.name or "Biométrico" for d in active_devices(db) if not d.is_online],
    )


def _late_text(s: dict, day: date) -> str:
    entry, start = s["punches"]["entry_1"], s["shift_start"]
    minutes = int((datetime.fromisoformat(entry) - datetime.combine(day, start)).total_seconds() // 60) if entry and start else 0
    if minutes > 0 and not (s["late_entry_2_minutes"] and not s["late_entry_1_minutes"]):
        return f"{minutes} min tarde"
    return f"{s['late_entry_2_minutes']} min al volver del almuerzo" if s["late_entry_2_minutes"] else "Tarde"


def _off_text(s: dict) -> str:
    if s["leave_type"]:
        return LEAVES.get(s["leave_type"], s["leave_type"])
    return "Festivo" if s["is_holiday"] else "Ausencia justificada" if s["justification"] else "Descanso"


@router.get("/kpis/details")
def get_kpi_details(type: str, date: str = None, department: str = None, db: Session = Depends(get_db), _=Depends(require_see_people)):
    """Personas de un grupo del día. type: uno de GROUPS, «present», «total» o «silent». department: su número o «none»."""
    person = lambda e: dict(employee_code=e.employee_code, full_name=e.full_name, department=e.department.name if e.department else "-",  # noqa: E731
                            position=e.position.name if e.position else "-")
    details = (selectinload(Employee.position), selectinload(Employee.department))
    if type == "silent":
        return [dict(person(e), last_mark=at and at.isoformat()) for e, at in _silent(db).options(*details).order_by(Employee.last_name, Employee.first_name)]

    wanted = {"total": GROUPS, "present": ("ontime", "late")}.get(type, (type,))
    if not set(wanted) <= set(GROUPS):
        raise HTTPException(status_code=422, detail="Ese grupo no existe")
    day = _day(date)
    people = [s for s in group_days(db, [day], _now())[day]
              if s["group"] in wanted and (department is None or str(s["department_id"] or "none") == department)]
    by_id = {e.id: e for e in db.query(Employee).options(*details).filter(Employee.id.in_([s["employee_id"] for s in people]))}
    result = []
    for s in sorted(people, key=lambda s: (GROUPS.index(s["group"]), s["employee_name"])):
        entry = s["punches"]["entry_1"]
        result.append(dict(
            person(by_id[s["employee_id"]]), group=s["group"],
            check_in=datetime.fromisoformat(entry).strftime("%H:%M") if entry else None,
            shift_start=s["shift_start"].strftime("%H:%M") if s["shift_start"] else None,
            delay=_late_text(s, day) if s["group"] == "late" else None,
            reason=_off_text(s) if s["group"] == "off" else None,
        ))
    return result
