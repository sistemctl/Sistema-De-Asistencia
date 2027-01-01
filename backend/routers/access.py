"""Historial de accesos: quién abrió cada puerta de las terminales de solo acceso. No cuenta para la asistencia."""
import io
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.auth import can, require
from backend.database import get_db
from backend.models import AccessRecord, Department, DeviceConfig, Employee
from backend.services import devices, door_check
from backend.utils import METHODS, get_local_now

router = APIRouter(prefix="/api/access", tags=["access"])
can_view = require("doors.view")

MAX_EXPORT = 50000


def _filtered(
    db: Session = Depends(get_db),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    device_id: Optional[int] = Query(None),
    department_id: Optional[int] = Query(None),
    employee_id: Optional[int] = Query(None),
    search: Optional[str] = Query(None),
    _=Depends(can_view),
):
    q = (db.query(AccessRecord, Employee, Department.name, DeviceConfig)
         .outerjoin(Employee, Employee.id == AccessRecord.employee_id)
         .outerjoin(Department, Department.id == Employee.department_id)
         .outerjoin(DeviceConfig, DeviceConfig.id == AccessRecord.device_id))
    if date_from:
        q = q.filter(AccessRecord.event_time >= datetime.combine(date_from, datetime.min.time()))
    if date_to:
        q = q.filter(AccessRecord.event_time < datetime.combine(date_to + timedelta(days=1), datetime.min.time()))
    if device_id:
        q = q.filter(AccessRecord.device_id == device_id)
    if department_id:
        q = q.filter(Employee.department_id == department_id)
    if employee_id:
        q = q.filter(AccessRecord.employee_id == employee_id)
    for word in (search or "").split():
        like = f"%{word}%"
        q = q.filter(Employee.first_name.ilike(like) | Employee.last_name.ilike(like)
                     | AccessRecord.person_name.ilike(like) | AccessRecord.device_user_id.ilike(like))
    return q


def _row(record, emp, department, cfg) -> dict:
    return dict(
        id=record.id, event_time=record.event_time, auth_method=record.auth_method, employee_id=record.employee_id,
        code=emp.employee_code if emp else record.device_user_id, name=emp.full_name if emp else record.person_name,
        department=department, door=devices.device_name(cfg) if cfg else None,
    )


@router.get("")
def list_access(skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500), q=Depends(_filtered)):
    rows = q.order_by(AccessRecord.event_time.desc(), AccessRecord.id.desc()).offset(skip).limit(limit).all()
    return dict(total=q.count(), items=[_row(*r) for r in rows])


@router.get("/no-entry")
def list_without_mark(
    date_from: date, date_to: date, department_id: Optional[int] = None, search: Optional[str] = None,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200), db: Session = Depends(get_db), user=Depends(can_view),
):
    """Quién abrió una puerta sin marcación de asistencia en las horas anteriores. También muestra sus marcaciones: pide poder ver la asistencia."""
    if not can(user, "attendance.view"):
        raise HTTPException(status_code=403, detail="Tu cuenta no tiene el permiso «Ver la asistencia»")
    if date_to < date_from or (date_to - date_from).days > 92:
        raise HTTPException(status_code=400, detail="Elige un período de hasta tres meses")
    rows = door_check.without_mark(db, date_from, date_to, get_local_now().replace(tzinfo=None), department_id, search)
    return dict(total=len(rows), page=page, pages=max(1, -(-len(rows) // page_size)), items=rows[(page - 1) * page_size:page * page_size],
                # Con una terminal de asistencia sin conexión pueden faltar marcaciones por descargar
                waiting=[devices.device_name(d) for d in devices.active_devices(db) if not devices.is_access(d) and not d.is_online])


@router.get("/doors")
def list_doors(db: Session = Depends(get_db), _=Depends(can_view)):
    return [dict(id=d.id, name=devices.device_name(d), is_active=d.is_active is not False, department_ids=devices.get_rules(db, d)["department_ids"])
            for d in devices.all_devices(db) if devices.is_access(d)]


@router.get("/excel")
def export_access(q=Depends(_filtered)):
    from openpyxl import Workbook
    from openpyxl.styles import Font

    total = q.count()
    if total > MAX_EXPORT:
        raise HTTPException(status_code=400, detail=f"Son {total} accesos. Elige menos días: el máximo por archivo es {MAX_EXPORT}.")
    book = Workbook()
    sheet = book.active
    sheet.title = "Accesos"
    sheet.append(["Fecha", "Hora", "Código", "Nombre", "Departamento", "Puerta", "Medio"])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for found in q.order_by(AccessRecord.event_time.desc(), AccessRecord.id.desc()):
        r = _row(*found)
        sheet.append([r["event_time"].date(), r["event_time"].time(), None, None, None, None, None])
        for column, value in enumerate((r["code"], r["name"], r["department"], r["door"], METHODS.get(r["auth_method"], r["auth_method"])), 3):
            cell = sheet.cell(sheet.max_row, column, value or "")
            cell.data_type = "s"  # Un nombre nunca se interpreta como fórmula
    for column, width in zip("ABCDEFG", (12, 10, 14, 36, 26, 22, 12)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    output = io.BytesIO()
    book.save(output)
    output.seek(0)
    return StreamingResponse(output, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="accesos_{date.today()}.xlsx"'})
