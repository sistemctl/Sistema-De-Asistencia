"""Router de horarios (schedules): CRUD de turnos."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.auth import check_permission, check_permission_or
require_manage_schedules = check_permission("perm_manage_schedules")
require_view_schedules = check_permission_or("perm_manage_schedules", "perm_view_employees")

from backend.database import get_db
from backend.models import Schedule, Employee, ReferenceShift
from backend.schemas import ReferenceShiftIn, ScheduleCreate, ScheduleOut, ScheduleUpdate
from backend.services.audit import log_action

router = APIRouter(prefix="/api/schedules", tags=["schedules"])


@router.get("", response_model=list[ScheduleOut])
def list_schedules(db: Session = Depends(get_db), _=Depends(require_view_schedules)):
    """Lista todos los horarios disponibles en el sistema."""
    return db.query(Schedule).order_by(Schedule.name).all()


# ── Turnos de referencia (van antes de «/{schedule_id}») ──────────────────────

def _reference(r: ReferenceShift) -> dict:
    return dict(id=r.id, name=r.name, start_time=r.start_time, end_time=r.end_time, minutes=r.minutes, is_active=r.is_active)


def _save_reference(db: Session, user, row: ReferenceShift, data: ReferenceShiftIn) -> dict:
    if db.query(ReferenceShift).filter(ReferenceShift.name == data.name, ReferenceShift.id != row.id).first():
        raise HTTPException(status_code=400, detail="Ya existe un turno de referencia con ese nombre")
    new = row.id is None
    for field, value in data.model_dump().items():
        setattr(row, field, value)
    db.add(row)
    db.commit()
    log_action(db, user.id, "CREATE" if new else "UPDATE", "ReferenceShift", str(row.id),
               f"Turno de referencia {row.name}: {row.start_time} a {row.end_time}, {'en uso' if row.is_active else 'por confirmar'}")
    return _reference(row)


def _find_reference(id: int, db: Session) -> ReferenceShift:
    row = db.get(ReferenceShift, id)
    if not row:
        raise HTTPException(status_code=404, detail="Turno de referencia no encontrado")
    return row


@router.get("/reference-shifts")
def list_reference_shifts(db: Session = Depends(get_db), _=Depends(require_view_schedules)):
    return [_reference(r) for r in db.query(ReferenceShift).order_by(ReferenceShift.start_time, ReferenceShift.id)]


@router.post("/reference-shifts", status_code=201)
def create_reference_shift(data: ReferenceShiftIn, db: Session = Depends(get_db), user=Depends(require_manage_schedules)):
    return _save_reference(db, user, ReferenceShift(), data)


@router.put("/reference-shifts/{id}")
def update_reference_shift(id: int, data: ReferenceShiftIn, db: Session = Depends(get_db), user=Depends(require_manage_schedules)):
    return _save_reference(db, user, _find_reference(id, db), data)


@router.delete("/reference-shifts/{id}", status_code=204)
def delete_reference_shift(id: int, db: Session = Depends(get_db), user=Depends(require_manage_schedules)):
    row = _find_reference(id, db)
    name = row.name
    db.delete(row)
    db.commit()
    log_action(db, user.id, "DELETE", "ReferenceShift", str(id), f"Eliminado turno de referencia {name}")


@router.get("/{schedule_id}", response_model=ScheduleOut)
def get_schedule(schedule_id: int, db: Session = Depends(get_db), _=Depends(require_view_schedules)):
    """Obtiene los detalles de un horario específico."""
    schedule = db.query(Schedule).filter(Schedule.id == schedule_id).first()
    if not schedule:
        raise HTTPException(status_code=404, detail="Horario no encontrado")
    return schedule


def _text(s: Schedule) -> str:
    """Resumen del horario para la auditoría."""
    if s.shift_type == "flexible":
        return f"flexible, días {s.work_days}"
    lunch = f", almuerzo {s.lunch_start_time} a {s.lunch_end_time}" if s.shift_type == "split" else ""
    cutoff = f", límite {s.entry_cutoff_time}" if s.entry_cutoff_time else ""
    late = f", tardanza tras {s.late_tolerance_minutes} min" if s.mark_late_entries else ""
    return f"{s.work_start_time} a {s.work_end_time}{lunch}, días {s.work_days}{cutoff}{late}"


@router.post("", response_model=ScheduleOut, status_code=201)
def create_schedule(data: ScheduleCreate, db: Session = Depends(get_db), user=Depends(require_manage_schedules)):
    """Crea un nuevo horario (solo administrador)."""
    # Verificar si ya existe un horario con el mismo nombre
    if db.query(Schedule).filter(Schedule.name == data.name).first():
        raise HTTPException(status_code=400, detail="Ya existe un horario con ese nombre")
    
    schedule = Schedule(**data.model_dump())
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    log_action(db, user.id, "CREATE", "Schedule", str(schedule.id), f"Creado horario {schedule.name}: {_text(schedule)}")
    return schedule


@router.put("/{schedule_id}", response_model=ScheduleOut)
def update_schedule(schedule_id: int, data: ScheduleUpdate, db: Session = Depends(get_db), user=Depends(require_manage_schedules)):
    """Actualiza un horario existente (solo administrador)."""
    schedule = db.query(Schedule).filter(Schedule.id == schedule_id).first()
    if not schedule:
        raise HTTPException(status_code=404, detail="Horario no encontrado")
    
    # Se valida el horario completo, tal como quedaría
    current = {field: getattr(schedule, field) for field in ScheduleCreate.model_fields}
    try:
        checked = ScheduleCreate(**{**current, **data.model_dump(exclude_unset=True)})
    except ValidationError as e:
        raise RequestValidationError([{**error, "loc": ("body", *error["loc"])} for error in e.errors(include_context=False)])
    if db.query(Schedule).filter(Schedule.name == checked.name, Schedule.id != schedule_id).first():
        raise HTTPException(status_code=400, detail="Ya existe un horario con ese nombre")

    before = f"{schedule.name}: {_text(schedule)}"
    for field, value in checked.model_dump().items():
        setattr(schedule, field, value)
    db.commit()
    db.refresh(schedule)
    log_action(db, user.id, "UPDATE", "Schedule", str(schedule.id), f"Horario {before} → {schedule.name}: {_text(schedule)}")
    return schedule


@router.delete("/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: int, db: Session = Depends(get_db), user=Depends(require_manage_schedules)):
    """Elimina un horario (solo administrador)."""
    schedule = db.query(Schedule).filter(Schedule.id == schedule_id).first()
    if not schedule:
        raise HTTPException(status_code=404, detail="Horario no encontrado")

    from datetime import date
    from backend.models import Employee, EmployeeDailySchedule

    # 1. Validar uso en perfil de empleados
    using_employees = db.query(Employee).filter(Employee.schedule_id == schedule_id).all()
    if using_employees:
        names = [emp.full_name for emp in using_employees[:5]]
        names_str = ", ".join(names)
        if len(using_employees) > 5:
            names_str += f" y {len(using_employees) - 5} más"
        raise HTTPException(
            status_code=400,
            detail=f"No se puede eliminar el horario porque está asignado como horario base a: {names_str}. "
                   f"Asígnales otro horario antes de eliminarlo."
        )

    # 2. Validar uso en la planificación futura del calendario semanal
    today = date.today()
    using_dailies = db.query(EmployeeDailySchedule).filter(
        EmployeeDailySchedule.schedule_id == schedule_id,
        EmployeeDailySchedule.date >= today
    ).all()
    if using_dailies:
        emp_ids = list(set([d.employee_id for d in using_dailies]))
        using_emp_names = db.query(Employee).filter(Employee.id.in_(emp_ids)).all()
        names = [emp.full_name for emp in using_emp_names[:5]]
        names_str = ", ".join(names)
        if len(using_emp_names) > 5:
            names_str += f" y {len(using_emp_names) - 5} más"
        raise HTTPException(
            status_code=400,
            detail=f"No se puede eliminar el horario porque está planificado en el calendario de: {names_str}. "
                   f"Cambia esos turnos en «Programación semanal» antes de eliminarlo."
        )
        
    name = schedule.name
    db.delete(schedule)
    db.commit()
    log_action(db, user.id, "DELETE", "Schedule", str(schedule_id), f"Eliminado horario {name}")
