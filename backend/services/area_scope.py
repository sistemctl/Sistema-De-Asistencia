"""Límites de cada cuenta sobre los datos. Uno, por áreas: un Jefe de área solo ve y cambia datos de los empleados de sus departamentos.
Otro, para todos: nadie corrige su propia asistencia (ver _not_their_own).

Se aplica en la sesión de la base, no en cada ruta: lo que se agregue después también queda limitado. Cubre las consultas del ORM.
Lo que no pasa por ellas se cuida aparte: los cálculos guardados (report_cache), las fotos (assets) y las marcaciones en vivo (ws).
Ante la duda no se muestra nada: una cuenta limitada sin áreas no ve a nadie, y una consulta que no se puede limitar falla.
"""
from datetime import date
from functools import lru_cache
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session, with_loader_criteria

KEY, OWN = "areas", "own_employee"
OWN_PROBLEM = "No puedes cambiar tu propia asistencia, tus novedades ni tus turnos de hoy o de días pasados. Pide la corrección o que lo haga otra cuenta."


def limit(db: Session, user) -> Optional[frozenset]:
    """Deja la sesión con el límite de esa cuenta. Devuelve sus áreas, o None si ve a todos."""
    db.info[KEY], db.info[OWN] = None, user.employee_id
    db.info[KEY] = found = None if user.areas is None else frozenset(d.id for d in user.areas)
    return found


def of(db: Session) -> Optional[frozenset]:
    return db.info.get(KEY)


@lru_cache(maxsize=1)
def _personal() -> tuple:
    """Las tablas con datos de un empleado: todas las que tienen employee_id, menos las cuentas, que solo dicen cuál es su ficha."""
    from backend.database import Base
    from backend.models import User
    return tuple(m.class_ for m in Base.registry.mappers if "employee_id" in m.columns and m.class_ is not User)


@lru_cache(maxsize=256)
def _criteria(areas: frozenset) -> tuple:
    from backend.models import Department, Employee
    people = Employee.__table__
    inside = select(people.c.id).where(people.c.department_id.in_(areas))
    return (with_loader_criteria(Employee, Employee.department_id.in_(areas), include_aliases=True),
            with_loader_criteria(Department, Department.id.in_(areas), include_aliases=True),
            *(with_loader_criteria(model, model.employee_id.in_(inside), include_aliases=True) for model in _personal()))


@event.listens_for(Session, "do_orm_execute")
def _only_their_people(state):
    areas = of(state.session)
    if areas is None or state.is_column_load:  # lo segundo: volver a leer algo que ya se pudo ver
        return
    if not state.is_orm_statement or not (state.is_select or state.is_update or state.is_delete):
        raise RuntimeError("Esta consulta no se puede limitar por áreas")
    if not state.is_select and state.bind_mapper.class_ not in _personal():
        _shared()
    state.statement = state.statement.options(*_criteria(areas))


def check_own(db: Session, employee_ids, first_day: date):
    """Para los cambios de turnos en bloque, que no pasan por _not_their_own."""
    if db.info.get(OWN) in employee_ids and first_day <= _today():
        raise HTTPException(status_code=403, detail=OWN_PROBLEM)


def _today() -> date:
    from backend.utils import get_local_now
    return get_local_now().date()


@event.listens_for(Session, "before_flush")
def _not_their_own(session, *_):
    """Ninguna cuenta unida a una ficha de empleado cambia la asistencia de esa ficha, venga de la ruta que venga."""
    own = session.info.get(OWN)
    if own is None:
        return
    from backend.models import AttendanceJustification, AttendanceRecord, Employee, EmployeeDailySchedule, EmployeeLeave, ShiftConfirmation
    for item in (*session.new, *session.deleted, *(o for o in session.dirty if session.is_modified(o))):
        if isinstance(item, Employee):
            wrong = item.id == own and inspect(item).attrs.schedule_id.history.has_changes()
        else:
            wrong = getattr(item, "employee_id", None) == own and (
                isinstance(item, (AttendanceJustification, EmployeeLeave, ShiftConfirmation))
                or isinstance(item, AttendanceRecord) and item.auth_method == "manual"
                or isinstance(item, EmployeeDailySchedule) and item.date <= _today())
        if wrong:
            raise HTTPException(status_code=403, detail=OWN_PROBLEM)


@event.listens_for(Session, "before_flush")
def _only_change_their_people(session, *_):
    if of(session) is None:
        return
    from backend.models import AuditLog, Employee, User
    ids = set()
    for item in (*session.new, *session.deleted, *(o for o in session.dirty if session.is_modified(o))):
        if isinstance(item, _personal()):
            ids.add(item.employee_id)
        elif not isinstance(item, (AuditLog, User)):  # su propia cuenta y el registro de lo que hace
            _shared()
    if ids and {id for (id,) in session.query(Employee.id).filter(Employee.id.in_(ids))} != ids:
        raise HTTPException(status_code=403, detail="Uno de los empleados no es de tus áreas")


def _shared():
    raise HTTPException(status_code=403, detail="Esto es de toda la clínica: solo lo cambia una cuenta que no esté limitada por áreas")
