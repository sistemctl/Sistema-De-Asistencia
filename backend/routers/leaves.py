from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List, Optional
from datetime import date

from backend.database import get_db
from backend.models import EmployeeLeave, Employee
from backend.schemas import LeaveOut, LeaveCreate, LeaveUpdate
from backend.auth import require
from backend.services.attendance_processor import LEAVES
from backend.services.audit import log_action

# Permitimos a los gestores de empleados administrar novedades (vacaciones/incapacidades)
require_manage_leaves = require("leaves.edit")
require_view_leaves = require("leaves.view")

router = APIRouter(prefix="/api/leaves", tags=["leaves"])

@router.get("", response_model=List[LeaveOut])
def get_leaves(
    employee_id: Optional[int] = Query(None),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    leave_type: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    _=Depends(require_view_leaves)
):
    """Obtiene el listado de novedades (vacaciones, incapacidades, licencias, etc.)."""
    query = db.query(EmployeeLeave)
    
    if employee_id:
        query = query.filter(EmployeeLeave.employee_id == employee_id)
    if date_from:
        query = query.filter(EmployeeLeave.end_date >= date_from)
    if date_to:
        query = query.filter(EmployeeLeave.start_date <= date_to)
    if leave_type:
        query = query.filter(EmployeeLeave.leave_type == leave_type)
        
    return query.order_by(EmployeeLeave.start_date.desc()).all()


def _check_overlap(db: Session, employee_id: int, start: date, end: date, but: int = None):
    found = db.query(EmployeeLeave).filter(EmployeeLeave.employee_id == employee_id, EmployeeLeave.id != (but or 0),
                                           EmployeeLeave.start_date <= end, EmployeeLeave.end_date >= start).first()
    if found:
        raise HTTPException(status_code=400, detail=f"El empleado ya tiene una novedad registrada ({leave_text(found)})")


def leave_text(leave) -> str:
    return f"{LEAVES.get(leave.leave_type, leave.leave_type)}, del {leave.start_date:%d/%m/%Y} al {leave.end_date:%d/%m/%Y}"


def save_leave(db: Session, data: LeaveCreate) -> tuple:
    """Agrega la novedad sin confirmar el guardado. Devuelve la novedad y lo que va a la auditoría."""
    emp = db.query(Employee).filter(Employee.id == data.employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")
    _check_overlap(db, emp.id, data.start_date, data.end_date)
    leave = EmployeeLeave(**data.model_dump())
    db.add(leave)
    db.flush()
    return leave, ("CREATE", "EmployeeLeave", str(leave.id), f"Novedad de {emp.full_name}: {leave_text(leave)}")


@router.post("", response_model=LeaveOut, status_code=201)
def create_leave(data: LeaveCreate, db: Session = Depends(get_db), user=Depends(require_manage_leaves)):
    """Registra una nueva novedad (vacaciones, incapacidad, etc.) con validación de traslapes."""
    leave, entry = save_leave(db, data)
    db.commit()
    log_action(db, user.id, *entry)
    db.refresh(leave)
    return leave


@router.put("/{leave_id}", response_model=LeaveOut)
def update_leave(leave_id: int, data: LeaveUpdate, db: Session = Depends(get_db), user=Depends(require_manage_leaves)):
    """Actualiza una novedad existente, validando posibles traslapes."""
    leave = db.query(EmployeeLeave).filter(EmployeeLeave.id == leave_id).first()
    if not leave:
        raise HTTPException(status_code=404, detail="Novedad no encontrada")
    fields, before = data.model_dump(exclude_unset=True), leave_text(leave)
    if "start_date" in fields or "end_date" in fields:
        _check_overlap(db, leave.employee_id, fields.get("start_date", leave.start_date), fields.get("end_date", leave.end_date), but=leave_id)
    for field, value in fields.items():
        setattr(leave, field, value)
    db.commit()
    log_action(db, user.id, "UPDATE", "EmployeeLeave", str(leave_id), f"Novedad de {leave.employee.full_name}: {before} → {leave_text(leave)}")
    db.refresh(leave)
    return leave


@router.delete("/{leave_id}", status_code=204)
def delete_leave(leave_id: int, db: Session = Depends(get_db), user=Depends(require_manage_leaves)):
    """Elimina una novedad del sistema."""
    leave = db.query(EmployeeLeave).filter(EmployeeLeave.id == leave_id).first()
    if not leave:
        raise HTTPException(status_code=404, detail="Novedad no encontrada")
    text = f"Novedad eliminada de {leave.employee.full_name}: {leave_text(leave)}"
    db.delete(leave)
    db.commit()
    log_action(db, user.id, "DELETE", "EmployeeLeave", str(leave_id), text)
