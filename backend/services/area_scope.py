"""Límite por áreas: una cuenta de Jefe de área solo ve y cambia datos de los empleados de sus departamentos.

Se aplica en la sesión de la base, no en cada ruta: lo que se agregue después también queda limitado. Cubre las consultas del ORM.
Lo que no pasa por ellas se cuida aparte: los cálculos guardados (report_cache), las fotos (assets) y las marcaciones en vivo (ws).
Ante la duda no se muestra nada: una cuenta limitada sin áreas no ve a nadie, y una consulta que no se puede limitar falla.
"""
from functools import lru_cache
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import event, select
from sqlalchemy.orm import Session, with_loader_criteria

KEY = "areas"


def limit(db: Session, user) -> Optional[frozenset]:
    """Deja la sesión con el límite de esa cuenta. Devuelve sus áreas, o None si ve a todos."""
    db.info[KEY] = None
    db.info[KEY] = found = None if user.areas is None else frozenset(d.id for d in user.areas)
    return found


def of(db: Session) -> Optional[frozenset]:
    return db.info.get(KEY)


@lru_cache(maxsize=1)
def _personal() -> tuple:
    """Las tablas con datos de un empleado: todas las que tienen employee_id."""
    from backend.database import Base
    return tuple(m.class_ for m in Base.registry.mappers if "employee_id" in m.columns)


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
