"""Router de empleados: CRUD + foto + sincronización con dispositivo."""
import logging

logger = logging.getLogger(__name__)

import secrets
from datetime import date
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.auth import can, require
can_view, can_enroll, can_edit = require("employees.view"), require("employees.enroll"), require("employees.edit")
require_device = require("devices.edit")
from backend.config import UPLOADS_DIR
from backend.services.assets import forget_thumb, photo_ref


from backend.database import get_db
from backend.models import (
    AccessRecord, AttendanceJustification, AttendanceRecord, Department, DeviceFingerDeletion, Employee, EmployeeDailySchedule, EmployeeDeviceSync, EmployeeLeave,
    Position, Schedule,
)
from backend.services import devices, employee_data
from backend.utils import rejected_reading
from backend.services.audit import log_action
from backend.services.roles import plain
from backend.schemas import (
    EmployeeCreate, EmployeeOut, EmployeeUpdate,
    DepartmentCreate, DepartmentOut,
    PositionCreate, PositionOut
)

router = APIRouter(prefix="/api/employees", tags=["employees"])


def _repeated(db: Session, model, name: str, own_id: int = 0) -> bool:
    """«URGENCIAS» y «Urgencias» son el mismo."""
    return plain(name) in [plain(other) for (other,) in db.query(model.name).filter(model.id != own_id)]


# ── Departamentos ─────────────────────────────────────────────────────────────

@router.get("/departments", response_model=list[DepartmentOut])
def list_departments(db: Session = Depends(get_db), _=Depends(can_view)):
    return db.query(Department).order_by(Department.name).all()


@router.post("/departments", response_model=DepartmentOut, status_code=201)
def create_department(data: DepartmentCreate, db: Session = Depends(get_db), current_user=Depends(can_edit)):
    if _repeated(db, Department, data.name):
        raise HTTPException(status_code=400, detail="El departamento ya existe")
    dept = Department(**data.model_dump())
    db.add(dept)
    db.commit()
    db.refresh(dept)
    
    log_action(db, current_user.id, "CREATE", "Department", str(dept.id), f"Creado departamento {dept.name}")
    
    return dept


@router.put("/departments/{dept_id}", response_model=DepartmentOut)
def update_department(dept_id: int, data: DepartmentCreate, db: Session = Depends(get_db), current_user=Depends(can_edit)):
    dept = db.query(Department).filter(Department.id == dept_id).first()
    if not dept:
        raise HTTPException(status_code=404, detail="Departamento no encontrado")
    
    # Check duplicate name if name changed
    if data.name != dept.name:
        if _repeated(db, Department, data.name, dept_id):
            raise HTTPException(status_code=400, detail="El departamento ya existe")
            
    old_name = dept.name
    dept.name = data.name
    dept.description = data.description
    db.commit()
    db.refresh(dept)
    
    log_action(db, current_user.id, "UPDATE", "Department", str(dept.id), f"Actualizado departamento {old_name} -> {dept.name}")
    return dept


@router.delete("/departments/{dept_id}", status_code=204)
def delete_department(dept_id: int, db: Session = Depends(get_db), current_user=Depends(can_edit)):
    dept = db.query(Department).filter(Department.id == dept_id).first()
    if not dept:
        raise HTTPException(status_code=404, detail="Departamento no encontrado")
    dept_name = dept.name
    db.delete(dept)
    db.commit()

    log_action(db, current_user.id, "DELETE", "Department", str(dept_id), f"Eliminado departamento {dept_name}")


# ── Cargos (Positions) ────────────────────────────────────────────────────────

@router.get("/positions", response_model=list[PositionOut])
def list_positions(db: Session = Depends(get_db), _=Depends(can_view)):
    return db.query(Position).order_by(Position.name).all()


@router.post("/positions", response_model=PositionOut, status_code=201)
def create_position(data: PositionCreate, db: Session = Depends(get_db), current_user=Depends(can_edit)):
    if _repeated(db, Position, data.name):
        raise HTTPException(status_code=400, detail="El cargo ya existe")
    pos = Position(**data.model_dump())
    db.add(pos)
    db.commit()
    db.refresh(pos)
    
    log_action(db, current_user.id, "CREATE", "Position", str(pos.id), f"Creado cargo {pos.name}")
    
    return pos


@router.put("/positions/{pos_id}", response_model=PositionOut)
def update_position(pos_id: int, data: PositionCreate, db: Session = Depends(get_db), current_user=Depends(can_edit)):
    pos = db.query(Position).filter(Position.id == pos_id).first()
    if not pos:
        raise HTTPException(status_code=404, detail="Cargo no encontrado")
        
    # Check duplicate name if name changed
    if data.name != pos.name:
        if _repeated(db, Position, data.name, pos_id):
            raise HTTPException(status_code=400, detail="El cargo ya existe")
            
    old_name = pos.name
    pos.name = data.name
    pos.description = data.description
    db.commit()
    db.refresh(pos)
    
    log_action(db, current_user.id, "UPDATE", "Position", str(pos.id), f"Actualizado cargo {old_name} -> {pos.name}")
    return pos


@router.delete("/positions/{pos_id}", status_code=204)
def delete_position(pos_id: int, db: Session = Depends(get_db), current_user=Depends(can_edit)):
    pos = db.query(Position).filter(Position.id == pos_id).first()
    if not pos:
        raise HTTPException(status_code=404, detail="Cargo no encontrado")
    pos_name = pos.name
    db.delete(pos)
    db.commit()

    log_action(db, current_user.id, "DELETE", "Position", str(pos_id), f"Eliminado cargo {pos_name}")


# ── Empleados ─────────────────────────────────────────────────────────────────

def _find(db: Session, emp_id: int) -> Employee:
    emp = db.query(Employee).filter(Employee.id == emp_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")
    return emp


def _ready(db: Session, emp: Employee) -> Employee:
    db.refresh(emp)
    return devices.fill_pending(db, [emp])[0]


def _check(db: Session, fields: dict, emp_id: int = None):
    """Revisa que exista lo que se asigna y que la tarjeta no sea de otra persona."""
    for field, model, name in (("department_id", Department, "El departamento"), ("position_id", Position, "El cargo"), ("schedule_id", Schedule, "El horario")):
        if fields.get(field) is not None and not db.get(model, fields[field]):
            raise HTTPException(status_code=404, detail=f"{name} elegido ya no existe. Recarga la página.")
    if fields.get("card_number"):
        owner = db.query(Employee).filter(Employee.card_number == fields["card_number"], Employee.id != emp_id).first()
        if owner:
            raise HTTPException(status_code=409, detail=f"Esa tarjeta ya es de {owner.full_name}{'' if owner.is_active else ' (inactivo)'}")


def _new_card(db: Session) -> str:
    """Código para el carné QR que no tenga nadie más."""
    while True:
        code = str(10 ** 9 + secrets.randbelow(9 * 10 ** 9))
        if not db.query(Employee.id).filter(Employee.card_number == code).first():
            return code


def _clear_future_shifts(db: Session, employee_ids: list):
    """Al cambiar el horario habitual, los turnos planeados desde hoy dejan de valer. Los pasados se conservan."""
    from backend.utils import get_local_now
    db.query(EmployeeDailySchedule).filter(
        EmployeeDailySchedule.employee_id.in_(employee_ids), EmployeeDailySchedule.date >= get_local_now().date()
    ).delete(synchronize_session=False)


def _history(db: Session, emp: Employee) -> str:
    """Lo que se perdería al eliminarlo. Vacío: se puede eliminar."""
    found = []
    for model, one, many in ((AttendanceRecord, "marcación", "marcaciones"), (AccessRecord, "acceso a puertas", "accesos a puertas"),
                             (EmployeeLeave, "novedad", "novedades"), (AttendanceJustification, "justificación", "justificaciones")):
        n = db.query(model).filter(model.employee_id == emp.id).count()
        if n:
            found.append(f"{n} {one if n == 1 else many}")
    return " y ".join(filter(None, [", ".join(found[:-1]), *found[-1:]]))


def _delete(db: Session, emp: Employee) -> str:
    """Elimina a quien no tiene historial. Devuelve por qué no se pudo; vacío si se eliminó."""
    kept = _history(db, emp)
    if kept:
        return kept
    photo = UPLOADS_DIR.parent / emp.photo_path if emp.photo_path else None
    try:
        # Primero la base: si llegó una marca hace un instante lo impide, y no se ha borrado nada más
        db.delete(emp)
        db.flush()
        devices.remove_from_devices(db, [emp])
        db.commit()
    except IntegrityError:
        db.rollback()
        return "marcaciones recientes"
    try:
        if photo:
            photo.unlink(missing_ok=True)
            forget_thumb(photo)
    except OSError as e:
        logger.error(f"No se pudo borrar la foto {photo}: {e}")
    return ""


@router.get("", response_model=list[EmployeeOut])
def list_employees(
    search: Optional[str] = Query(None),
    department_id: Optional[str] = Query(None),
    position_id: Optional[str] = Query(None),
    schedule_id: Optional[str] = Query(None),
    photo: Optional[Literal["none"]] = Query(None),
    shift_type: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    _=Depends(can_view),
):
    from sqlalchemy.orm import joinedload
    q = db.query(Employee).options(
        joinedload(Employee.department),
        joinedload(Employee.position),
        joinedload(Employee.schedule)
    )
    if search:
        like = f"%{search}%"
        q = q.filter(
            Employee.first_name.ilike(like) |
            Employee.last_name.ilike(like) |
            Employee.employee_code.ilike(like)
        )
    if department_id == "none":
        q = q.filter(Employee.department_id.is_(None))
    elif department_id:
        try:
            q = q.filter(Employee.department_id == int(department_id))
        except ValueError:
            raise HTTPException(status_code=422, detail="El departamento no es válido")
    if position_id == "none":
        q = q.filter(Employee.position_id.is_(None))
    elif position_id:
        try:
            q = q.filter(Employee.position_id == int(position_id))
        except ValueError:
            raise HTTPException(status_code=422, detail="El cargo no es válido")
    if photo == "none":
        q = q.filter(or_(Employee.photo_path.is_(None), Employee.photo_path == ""))
    if schedule_id:
        if schedule_id == "none":
            q = q.filter(Employee.schedule_id == None)
        else:
            try:
                q = q.filter(Employee.schedule_id == int(schedule_id))
            except ValueError:
                pass
    if shift_type:
        from backend.models import Schedule
        q = q.join(Employee.schedule).filter(Schedule.shift_type == shift_type)
    if is_active is not None:
        q = q.filter(Employee.is_active == is_active)
    return devices.fill_pending(db, q.order_by(Employee.last_name, Employee.id).offset(skip).limit(limit).all())


class CaptureBody(BaseModel):
    device_id: Optional[int] = None


_capturing: set[int] = set()


def _capture(db: Session, device_id: Optional[int], action):
    """Una captura en un equipo: la persona está frente a él. No retiene la base mientras se espera."""
    cfg = devices.get_device(db, device_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="La terminal no existe")
    db.expunge(cfg)
    db.rollback()
    if cfg.id in _capturing:
        raise HTTPException(status_code=409, detail=f"{devices.device_name(cfg)} ya tiene otro enrolamiento en curso")
    _capturing.add(cfg.id)
    try:
        with devices.connect(cfg) as client:
            if not client.check_online():
                raise HTTPException(status_code=503, detail=f"{devices.device_name(cfg)} está sin conexión")
            return action(client)
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"Captura en {devices.device_name(cfg)}: {e}")
        raise HTTPException(status_code=424, detail=str(e) if type(e) is Exception else "La terminal dejó de responder. Inténtalo de nuevo.")
    finally:
        _capturing.discard(cfg.id)


@router.post("/device-capture/face")
def capture_face(body: CaptureBody, db: Session = Depends(get_db), _=Depends(can_enroll)):
    """Toma el rostro en el equipo y lo devuelve para revisarlo. No cambia la foto de nadie."""
    from fastapi import Response
    return Response(content=_capture(db, body.device_id, lambda client: client.capture_face()), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/device-capture/card")
def capture_card(body: CaptureBody, employee_id: Optional[int] = None, db: Session = Depends(get_db), _=Depends(can_enroll)):
    """Lee el número de una tarjeta en el equipo. Si ya es de otra persona, lo dice. No guarda nada."""
    number = _capture(db, body.device_id, lambda client: client.capture_card())
    _check(db, dict(card_number=number), employee_id)
    return {"card_number": number}


@router.get("/device-options")
def device_options(db: Session = Depends(get_db), _=Depends(can_view)):
    """Los equipos y la regla con la que empieza un empleado nuevo."""
    return devices.person_devices(db)


@router.get("/{emp_id}", response_model=EmployeeOut)
def get_employee(emp_id: int, db: Session = Depends(get_db), _=Depends(can_view)):
    return _ready(db, _find(db, emp_id))


@router.post("", response_model=EmployeeOut, status_code=201)
def create_employee(data: EmployeeCreate, db: Session = Depends(get_db), current_user=Depends(can_edit)):
    if db.query(Employee).filter(Employee.employee_code == data.employee_code).first():
        raise HTTPException(status_code=400, detail="El código de empleado ya existe")
    fields = data.model_dump(exclude={"device_rules", "device_until"})
    _check(db, fields)
    if data.device_rules and not can(current_user, "devices.edit"):
        raise HTTPException(status_code=403, detail="No tienes permiso para asignar terminales")
    if data.qr_enabled and not data.card_number:
        fields["card_number"] = _new_card(db)

    emp = Employee(**fields)
    db.add(emp)
    db.flush()
    try:
        # Antes de enviarlo: así nunca llega a un equipo donde no debe estar
        changes = devices.save_person_rules(db, emp, data.device_rules, new=True, until=data.device_until)[1]
    except devices.DeviceError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    db.refresh(emp)
    log_action(db, current_user.id, "CREATE", "Employee", str(emp.id), "; ".join([f"Creado empleado {emp.employee_code} ({emp.full_name})", *changes]))

    # Enviar a los biométricos activos; si alguno no responde, queda pendiente
    devices.push_to_active(db, [emp])
    return _ready(db, emp)


@router.post("/bulk-qr-generate")
def bulk_qr_generate(db: Session = Depends(get_db), current_user=Depends(can_edit)):
    """Da un código QR a los activos que no tienen tarjeta. Las tarjetas físicas no se tocan."""
    employees = db.query(Employee).filter(
        Employee.is_active == True,  # noqa: E712
        Employee.card_number.is_(None) | (Employee.card_number == ""),
    ).all()
    for emp in employees:
        emp.qr_enabled, emp.card_number = True, _new_card(db)
        db.flush()
    db.commit()
    log_action(db, current_user.id, "UPDATE", "Employee", "Bulk", f"Credenciales QR generadas para {len(employees)} empleados")
    devices.queue_changes(db, employees)
    count = len(employees)
    return {"status": "success", "generated_count": count,
            "message": f"Credenciales QR generadas para {count} empleados. Se están sincronizando con las terminales." if count else "Todos los empleados activos ya tienen tarjeta o credencial QR."}


@router.post("/{emp_id}/regenerate-qr")
def regenerate_qr(emp_id: int, db: Session = Depends(get_db), current_user=Depends(can_edit)):
    emp = _find(db, emp_id)
    old_card = emp.card_number
    emp.qr_enabled = True
    emp.card_number = _new_card(db)
    db.commit()
    log_action(db, current_user.id, "UPDATE", "Employee", str(emp.id), f"QR regenerado. Anterior: {old_card}, Nuevo: {emp.card_number}")
    devices.push_to_active(db, [emp])
    return {"status": "success", "message": "Credencial QR regenerada", "new_card_number": emp.card_number}


class BulkUpdateInput(BaseModel):
    employee_ids: List[int]
    department_id: Optional[int] = None
    schedule_id: Optional[int] = None


class BulkActionInput(BaseModel):
    employee_ids: List[int]


@router.put("/bulk-update")
def bulk_update_employees(
    data: BulkUpdateInput,
    db: Session = Depends(get_db),
    current_user=Depends(can_edit)
):
    if not data.employee_ids:
        raise HTTPException(status_code=400, detail="Selecciona al menos un empleado")

    fields = data.model_dump(exclude_unset=True, exclude={"employee_ids"})
    _check(db, fields)
    employees = db.query(Employee).filter(Employee.id.in_(data.employee_ids)).all()
    if not employees:
        raise HTTPException(status_code=404, detail="Ninguno de los empleados seleccionados fue encontrado")

    if "schedule_id" in fields:
        _clear_future_shifts(db, [e.id for e in employees if e.schedule_id != fields["schedule_id"]])
    for emp in employees:
        for field, value in fields.items():
            setattr(emp, field, value)
    db.commit()
    devices.push_to_active(db, employees)

    emp_codes_names = [f"{emp.employee_code} ({emp.full_name})" for emp in employees]
    log_action(db, current_user.id, "UPDATE", "Employee", None, f"Actualizados en lote {len(employees)} empleados: {', '.join(emp_codes_names)}")
    return {"status": "success", "updated_count": len(employees)}


class BulkDeactivateInput(BulkActionInput):
    last_day: Literal["last_mark", "today"]  # qué queda como último día de trabajo


@router.put("/bulk-deactivate")
def bulk_deactivate_employees(data: BulkDeactivateInput, db: Session = Depends(get_db), current_user=Depends(can_edit)):
    """Desactiva a varios. Se bloquean en las terminales, nunca se borran de ellas, y su historial se conserva."""
    from backend.utils import get_local_now
    employees = db.query(Employee).filter(Employee.id.in_(data.employee_ids), Employee.is_active == True).all()  # noqa: E712
    if not employees:
        raise HTTPException(status_code=404, detail="Ninguno de los empleados elegidos está activo")
    today = get_local_now().date()
    marks = dict(db.query(AttendanceRecord.employee_id, func.max(AttendanceRecord.event_time)).filter(AttendanceRecord.employee_id.in_([e.id for e in employees])).group_by(AttendanceRecord.employee_id).all())
    for emp in employees:
        emp.is_active = False
        # Sin marcaciones no se sabe cuándo dejó de venir: queda sin fecha y no sale en los reportes
        emp.inactive_since = today if data.last_day == "today" else min(marks[emp.id].date(), today) if emp.id in marks else None
    db.commit()
    people = ", ".join(f"{e.employee_code} ({e.full_name}, último día {e.inactive_since or 'sin fecha'})" for e in employees)
    log_action(db, current_user.id, "UPDATE", "Employee", None, f"Desactivados en lote {len(employees)} empleados: {people}")
    results = devices.push_to_active(db, employees)
    return {"deactivated": len(employees), "waiting": len({r["employee_id"] for r in results if not r["ok"]})}


@router.get("/data/excel")
def download_data(everyone: bool = False, db: Session = Depends(get_db), _=Depends(can_edit)):
    """Excel para completar departamento, cargo y horario."""
    from backend.utils import get_local_now
    return Response(employee_data.template(db, everyone), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=completar_datos_{get_local_now():%Y-%m-%d}.xlsx"})


@router.post("/data/excel")
def upload_data(file: UploadFile = File(...), signature: str = Form(""), db: Session = Depends(get_db), current_user=Depends(can_edit)):
    """Sin signature solo muestra qué cambiaría. Con la que devolvió esa revisión, lo guarda."""
    try:
        found = employee_data.review(db, file.file.read(employee_data.MAX_BYTES + 1))
    except employee_data.BadFile as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not signature:
        return found
    if signature != found["signature"]:
        raise HTTPException(status_code=409, detail="Los datos del sistema cambiaron desde la revisión. Carga el archivo otra vez para ver los cambios actuales.")
    if not found["changes"]:
        raise HTTPException(status_code=400, detail="No hay cambios por guardar.")
    people = {e.id: e for e in db.query(Employee).filter(Employee.id.in_([c["employee_id"] for c in found["changes"]]))}
    moved = [c["employee_id"] for c in found["changes"] if any(f["field"] == "schedule_id" for f in c["fields"])]
    if moved:
        _clear_future_shifts(db, moved)
    for change in found["changes"]:
        for f in change["fields"]:
            setattr(people[change["employee_id"]], f["field"], f["id"])
    db.commit()
    # A las terminales no hay que enviar nada: no guardan estos datos, y las puertas revisan el departamento en cada sincronización
    lines = "; ".join(f"{c['code']} ({c['name']}): " + ", ".join(f"{f['label']} de «{f['old'] or 'sin asignar'}» a «{f['new']}»" for f in c["fields"]) for c in found["changes"])
    log_action(db, current_user.id, "UPDATE", "Employee", None, f"Datos completados desde Excel, {len(people)} empleados: {lines}")
    return {"updated": len(people)}


@router.put("/{emp_id}", response_model=EmployeeOut)
def update_employee(emp_id: int, data: EmployeeUpdate, db: Session = Depends(get_db), current_user=Depends(can_enroll)):
    from backend.utils import get_local_now
    emp = _find(db, emp_id)
    fields = data.model_dump(exclude_unset=True)
    # Quien solo enrola asigna la tarjeta que leyó en la terminal, y nada más
    if not can(current_user, "employees.edit") and (set(fields) != {"card_number"} or not fields["card_number"] or emp.qr_enabled):
        raise HTTPException(status_code=403, detail="Tu cuenta puede enrolar, pero no cambiar los datos del empleado")
    _check(db, fields, emp_id)

    if fields.get("qr_enabled") and not (fields.get("card_number") or emp.card_number):
        fields["card_number"] = _new_card(db)
    elif fields.get("qr_enabled") is False and emp.qr_enabled and "card_number" not in fields:
        fields["card_number"] = None  # Era el código de su carné

    today = get_local_now().date()
    if fields.get("is_active", emp.is_active):
        if "inactive_since" in fields:
            raise HTTPException(status_code=400, detail="El último día de trabajo solo se anota a un empleado inactivo")
        fields["inactive_since"] = None
    elif emp.is_active:
        fields.setdefault("inactive_since", today)
    if fields.get("inactive_since") and fields["inactive_since"] > today:
        raise HTTPException(status_code=400, detail="El último día de trabajo no puede ser futuro")

    if "schedule_id" in fields and fields["schedule_id"] != emp.schedule_id:
        _clear_future_shifts(db, [emp.id])
    was_active = emp.is_active
    for field, value in fields.items():
        setattr(emp, field, value)
    db.commit()
    state = "" if was_active == emp.is_active else ": reactivado" if emp.is_active else f": inactivo, último día {emp.inactive_since}"
    log_action(db, current_user.id, "UPDATE", "Employee", str(emp.id), f"Actualizado empleado {emp.employee_code}{state}")

    devices.push_to_active(db, [emp])
    return _ready(db, emp)


@router.delete("/{emp_id}", status_code=204)
def delete_employee(emp_id: int, db: Session = Depends(get_db), current_user=Depends(can_edit)):
    emp = _find(db, emp_id)
    code, name = emp.employee_code, emp.full_name
    kept = _delete(db, emp)
    if kept:
        raise HTTPException(status_code=409, detail=f"{name} tiene {kept}. Para conservar su historial, desactívalo en vez de eliminarlo.")
    log_action(db, current_user.id, "DELETE", "Employee", str(emp_id), f"Eliminado empleado {code} ({name})")


# ── Biométricos donde marca y puertas por las que entra ───────────────────────

class PersonDevices(BaseModel):
    rules: Dict[int, Literal["department", "allow", "block"]]
    until: Dict[int, Optional[date]] = {}  # último día del permiso en una puerta; vacío: no termina


@router.get("/{emp_id}/devices")
def get_person_devices(emp_id: int, db: Session = Depends(get_db), _=Depends(can_view)):
    return devices.person_devices(db, _find(db, emp_id))


@router.get("/{emp_id}/devices/live")
def get_live_status(emp_id: int, db: Session = Depends(get_db), _=Depends(can_view)):
    """Pregunta a cada equipo si la persona está, si puede pasar y qué credenciales tiene. No cambia nada."""
    return devices.live_status(db, _find(db, emp_id))


@router.get("/{emp_id}/doors")
def get_doors(emp_id: int, db: Session = Depends(get_db), _=Depends(require_device)):
    return [d for d in devices.person_devices(db, _find(db, emp_id)) if d["purpose"] == "access"]


@router.put("/{emp_id}/doors")
@router.put("/{emp_id}/devices")
def set_person_devices(emp_id: int, data: PersonDevices, db: Session = Depends(get_db), current_user=Depends(require_device)):
    """Dónde marca y por qué puertas entra. En una puerta es la misma excepción que se ve en «Quién entra»."""
    emp = _find(db, emp_id)
    try:
        changes = devices.set_person_rules(db, emp, data.rules, data.until)
    except devices.DeviceError as e:
        raise HTTPException(status_code=409, detail=str(e))
    if changes:
        log_action(db, current_user.id, "UPDATE", "Employee", str(emp.id), f"Terminales de {emp.employee_code} ({emp.full_name}). {'; '.join(changes)}")
    return devices.person_devices(db, emp)


# ── Foto ──────────────────────────────────────────────────────────────────────

@router.post("/{emp_id}/photo")
async def upload_photo(
    emp_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user=Depends(can_enroll),
):
    emp = db.query(Employee).filter(Employee.id == emp_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")

    if not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Solo se permiten imágenes")

    try:
        from PIL import Image
        import io
        
        # Leer los bytes de la imagen subida
        img_bytes = await file.read()
        img = Image.open(io.BytesIO(img_bytes))
        
        # Convertir a RGB (necesario para guardar como JPEG y quitar canal alfa de PNG)
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
            
        # Redimensionar si es muy grande (máximo 800px de ancho/alto)
        max_size = (800, 800)
        img.thumbnail(max_size, Image.Resampling.LANCZOS)
        
        # Guardar en disco como JPEG con calidad 85 y optimizado
        filename = f"{emp.employee_code}.jpg"
        dest = UPLOADS_DIR / filename
        before = dest.read_bytes() if emp.photo_path == f"faces/{filename}" and dest.exists() else None
        img.save(dest, format="JPEG", quality=85, optimize=True)
    except Exception as img_err:
        raise HTTPException(status_code=400, detail=f"Error al procesar la imagen: {img_err}")

    emp.photo_path = f"faces/{filename}"
    db.commit()

    # Enviar la foto a los biométricos activos; si alguno la rechaza, avisar
    results = devices.push_to_active(db, [emp], photo=True, previous=before)
    problems = [f"{r['device']}: {r['photo_error'] or r['error']}" for r in results if r["photo_error"] or (r["online"] and r["error"])]
    sent = [r for r in results if r["online"]]
    if before and sent and all(r["photo_error"] for r in sent):
        # Ningún equipo la aceptó: sigue valiendo la anterior
        dest.write_bytes(before)
        raise HTTPException(status_code=400, detail=f"Se conserva la foto anterior: {' | '.join(problems)}")
    log_action(db, current_user.id, "UPDATE", "Employee", str(emp.id), f"Foto cambiada a {emp.employee_code} ({emp.full_name})")
    if problems:
        raise HTTPException(status_code=400, detail=f"No se pudo sincronizar con la terminal: {' | '.join(problems)}")

    return {"photo_path": photo_ref(emp.photo_path)}


@router.get("/{emp_id}/photo")
def get_photo(emp_id: int, db: Session = Depends(get_db), _=Depends(can_view)):
    emp = db.query(Employee).filter(Employee.id == emp_id).first()
    if not emp or not emp.photo_path:
        raise HTTPException(status_code=404, detail="Sin foto")
    path = UPLOADS_DIR.parent / emp.photo_path
    if not path.exists():
        raise HTTPException(status_code=404, detail="Archivo no encontrado")
    return FileResponse(str(path))


# ── Sincronización con dispositivo ───────────────────────────────────────────

@router.post("/{emp_id}/sync-to-device")
def sync_employee_to_device(emp_id: int, db: Session = Depends(get_db), _=Depends(can_enroll)):
    emp = db.query(Employee).filter(Employee.id == emp_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")

    results = devices.push_to_active(db, [emp])
    if not emp.is_active and all(r["ok"] for r in results):
        raise HTTPException(status_code=409, detail=f"{emp.full_name} está inactivo: no se sincroniza con las terminales")
    if not results:
        raise HTTPException(status_code=503, detail="No hay terminales activas")
    if not any(r["ok"] for r in results):
        raise HTTPException(status_code=503, detail=" | ".join(f"{r['device']}: {r['error']}" for r in results))
    return {"ok": True, "device_user_id": emp.device_user_id,
            "pending": [r["device"] for r in results if not r["ok"]]}


# ── Enrolamiento de huella dactilar ──────────────────────────────────────────

class FingerprintEnrollBody(BaseModel):
    finger_id: int = 1
    device_id: Optional[int] = None


def _on_other_devices(db: Session, main_id: int, emp: Employee, action, blocked=False) -> tuple[list, list]:
    """Repite una acción en los demás equipos activos donde va esa persona y, si se pide, donde está bloqueada.
    Devuelve los equipos (hechos, no hechos)."""
    done, failed = [], []
    present = {i for (i,) in db.query(EmployeeDeviceSync.device_id).filter_by(employee_id=emp.id)} if blocked else set()
    for cfg in devices.active_devices(db):
        if cfg.id == main_id or not (cfg.id in present or devices.is_allowed(db, cfg, emp)):
            continue
        try:
            with devices.connect(cfg) as client:
                if not client.check_online():
                    raise devices.DeviceError("sin conexión")
                action(client, cfg)
                _recheck(db, client, cfg, emp)
            done.append(cfg)
        except Exception as e:
            logger.error(f"Huella no aplicada en {devices.device_name(cfg)}: {e}")
            failed.append(cfg)
    return done, failed


def _recheck(db: Session, client, cfg, emp: Employee):
    """Anota qué quedó en el equipo. Si no se puede, lo dirá la revisión diaria."""
    try:
        devices.recheck(db, client, cfg, emp)
    except Exception as e:
        db.rollback()
        logger.warning(f"No se pudo comprobar a {emp.employee_code} en {devices.device_name(cfg)}: {e}")


@router.post("/{emp_id}/fingerprint/enroll")
def enroll_fingerprint(
    emp_id: int,
    body: FingerprintEnrollBody,
    db: Session = Depends(get_db),
    current_user=Depends(can_enroll),
):
    """Captura la huella en el equipo elegido y la copia a los demás.

    El empleado debe colocar el dedo en el lector; la captura es bloqueante
    (el equipo controla los reintentos de lectura)."""
    emp = db.query(Employee).filter(Employee.id == emp_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")
    if not emp.is_active:
        raise HTTPException(status_code=409, detail=f"{emp.full_name} está inactivo. Actívalo antes de enrolar su huella.")
    if body.finger_id < 1 or body.finger_id > 10:
        raise HTTPException(status_code=400, detail="El número de dedo debe estar entre 1 y 10")
    cfg = devices.get_device(db, body.device_id)
    if not cfg:
        raise HTTPException(status_code=503, detail="No hay terminales configuradas")
    if not devices.is_access(cfg) and not devices.is_allowed(db, cfg, emp):
        if body.device_id:
            raise HTTPException(status_code=409, detail=f"{emp.full_name} no marca en {devices.device_name(cfg)}. Selecciona otra terminal o cámbialo en su ficha.")
        cfg = next((d for d in devices.active_devices(db) if not devices.is_access(d) and devices.is_allowed(db, d, emp)), cfg)

    if devices.is_access(cfg):
        raise HTTPException(status_code=400, detail="La huella se enrola en una terminal de asistencia. Desde ahí se copia a las puertas autorizadas.")

    with devices.connect(cfg) as client:
        if not client.check_online():
            raise HTTPException(status_code=503, detail=f"{devices.device_name(cfg)} está sin conexión")
        try:
            # El usuario debe existir en el equipo antes de registrar su huella
            devices.push_employee(db, client, cfg, emp)
            capture = client.capture_fingerprint(finger_no=body.finger_id)
            client.set_fingerprint(devices.device_code(emp), body.finger_id, capture["fingerData"])
            _recheck(db, client, cfg, emp)
        except Exception as e:
            db.rollback()
            raise HTTPException(status_code=424, detail=f"No se pudo enrolar la huella: {str(e)}")

    def copy(client, other):
        devices.push_employee(db, client, other, emp)
        client.set_fingerprint(devices.device_code(emp), body.finger_id, capture["fingerData"])

    copied, not_copied = _on_other_devices(db, cfg.id, emp, copy)
    # Si ese dedo estaba por borrarse en alguno, ya tiene la huella nueva
    db.query(DeviceFingerDeletion).filter(DeviceFingerDeletion.employee_id == emp.id, DeviceFingerDeletion.finger_id == body.finger_id,
                                          DeviceFingerDeletion.device_id.in_([cfg.id] + [d.id for d in copied])).delete()
    db.commit()
    copied, not_copied = [devices.device_name(d) for d in copied], [devices.device_name(d) for d in not_copied]
    log_action(
        db, current_user.id, "UPDATE", "Employee", str(emp.id),
        f"Huella enrolada (dedo {body.finger_id}) para {emp.employee_code} ({emp.full_name}) en {', '.join([devices.device_name(cfg)] + copied)}",
    )
    return {"ok": True, "finger_id": body.finger_id, "quality": capture.get("quality"), "copied": copied, "not_copied": not_copied}


@router.delete("/{emp_id}/fingerprint/{finger_id}")
def delete_fingerprint(
    emp_id: int,
    finger_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(can_enroll),
):
    """Elimina una huella específica de un empleado en todos los equipos activos."""
    emp = db.query(Employee).filter(Employee.id == emp_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")

    done, failed = _on_other_devices(db, None, emp, lambda client, _cfg: client.delete_fingerprint(devices.device_code(emp), finger_id), blocked=True)
    if not done:
        raise HTTPException(status_code=424, detail="No se pudo eliminar la huella en ninguna terminal")
    # En los que no respondieron o están en pausa se borra cuando vuelvan. Sin esto, la copia entre equipos la devolvería
    present = {i for (i,) in db.query(EmployeeDeviceSync.device_id).filter_by(employee_id=emp.id)}
    for cfg in devices.all_devices(db):
        if cfg.id in present and cfg.id not in {d.id for d in done}:
            devices.forget_finger(db, emp, finger_id, cfg)
    done, failed = [devices.device_name(d) for d in done], [devices.device_name(d) for d in failed]

    log_action(
        db, current_user.id, "DELETE", "Employee", str(emp.id),
        f"Huella eliminada (dedo {finger_id}) para {emp.employee_code} ({emp.full_name}) en {', '.join(done)}",
    )
    return {"ok": True, "finger_id": finger_id, "not_deleted": failed}


@router.post("/import-from-device")
def import_employees_from_device(db: Session = Depends(get_db), _=Depends(can_edit)):
    from backend.services.hikvision import HikvisionClient
    import requests
    from requests.auth import HTTPDigestAuth

    cfg = devices.get_device(db)
    if not cfg:
        raise HTTPException(status_code=503, detail="No hay terminales configuradas")

    client = HikvisionClient(cfg.ip_address, cfg.port, cfg.username, cfg.password)
    if not client.check_online():
        raise HTTPException(status_code=503, detail="Terminal sin conexión")

    try:
        # Traer usuarios en páginas de 50 con manejo de reintentos por rate-limit y paginación real
        import time
        user_list = []
        start_pos = 1
        limit = 50
        search_id = None
        while True:
            users_page = None
            for attempt in range(3):
                try:
                    res = client.list_users(start=start_pos, limit=limit, search_id=search_id)
                    search_data = res.get("UserInfoSearchRet") or res.get("UserInfoSearch", {})
                    users_page = search_data.get("UserInfo", [])
                    if not search_id and users_page:
                        search_id = search_data.get("searchID")
                    break  # Éxito
                except Exception as e:
                    logger.error(f"Error importando página (intento {attempt+1}): {e}")
                    time.sleep(1)
            
            if users_page is None:
                raise HTTPException(status_code=424, detail="No se pudo establecer comunicación con la terminal")
                
            if not users_page:
                break
                
            user_list.extend(users_page)
            total_matches = search_data.get("totalMatches", 0)
            if len(user_list) >= total_matches:
                break
            start_pos += len(users_page)
            time.sleep(0.1)  # Pequeña pausa para no saturar el dispositivo

        # Quien ya se sabía que estaba en el equipo conserva su estado: puede tener cambios sin enviar
        known = {i for (i,) in db.query(EmployeeDeviceSync.employee_id).filter_by(device_id=cfg.id)}
        imported_count = 0
        updated_count = 0
        photos_imported = 0
        
        for u in user_list:
            device_uid = str(u.get("employeeNo"))
            name = u.get("name", "Empleado")
            face_url = u.get("faceURL")
            
            # Obtener número de tarjeta si tiene
            card_info = u.get("CardInfo", [])
            card_number = card_info[0].get("cardNo") if card_info else None
            
            # Dividir primer nombre y apellido
            parts = name.strip().split(" ", 1)
            if len(parts) == 2:
                first_name, last_name = parts[0], parts[1]
            else:
                first_name, last_name = parts[0], "-"
            
            # Buscar si ya existe por device_user_id o employee_code
            emp = db.query(Employee).filter(
                (Employee.device_user_id == device_uid) | 
                (Employee.employee_code == device_uid)
            ).first()
            
            if emp:
                # Actualizar información
                # Manda lo que hay en el sistema: el equipo guarda los nombres sin tildes ni eñes
                emp.device_user_id = device_uid
                if card_number and not emp.card_number and not db.query(Employee.id).filter(Employee.card_number == card_number).first():
                    emp.card_number = card_number
                    updated_count += 1
            else:
                # Crear nuevo empleado con el horario de 7:00 AM a 6:00 PM por defecto
                emp = Employee(
                    employee_code=device_uid,
                    device_user_id=device_uid,
                    first_name=first_name,
                    last_name=last_name,
                    card_number=card_number,
                    synced_to_device=True,
                    is_active=True,
                    work_start_time="07:00",
                    work_end_time="18:00",
                )
                db.add(emp)
                imported_count += 1
            db.flush()
            if emp.id not in known:
                devices.mark(db, emp, cfg, True)
            
            # Descargar foto de rostro del dispositivo si existe
            if face_url and not devices.photo_file(emp):
                try:
                    r = requests.get(
                        face_url,
                        auth=HTTPDigestAuth(cfg.username, cfg.password),
                        timeout=10
                    )
                    if r.status_code == 200:
                        filename = f"{emp.employee_code}.jpg"
                        dest = UPLOADS_DIR / filename
                        with open(dest, "wb") as f:
                            f.write(r.content)
                        emp.photo_path = f"faces/{filename}"
                        photos_imported += 1
                except Exception as img_err:
                    logger.error(f"Error al descargar foto para {device_uid} durante importación: {img_err}")
                
        db.commit()
        return {
            "status": "success",
            "imported": imported_count,
            "updated": updated_count,
            "photos_imported": photos_imported,
            "total_device_users": len(user_list)
        }
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"No se pudo importar desde la terminal: {str(e)}")


def _send_summary(results: list[dict], total: int) -> dict:
    """Un empleado cuenta como enviado si llegó a todos los equipos activos, sin errores de foto."""
    failed = {r["employee_id"] for r in results if not r["ok"] or r["photo_error"]}
    return dict(synced=total - len(failed), failed=len(failed))


@router.post("/bulk-sync")
def bulk_sync_employees(
    data: BulkActionInput,
    db: Session = Depends(get_db),
    current_user=Depends(can_enroll)
):
    if not data.employee_ids:
        raise HTTPException(status_code=400, detail="Selecciona al menos un empleado")

    employees = db.query(Employee).filter(Employee.id.in_(data.employee_ids), Employee.is_active == True).all()  # noqa: E712
    if not employees:
        raise HTTPException(status_code=409, detail="Los empleados seleccionados están inactivos: no se sincronizan con las terminales")
    results = devices.push_to_active(db, employees, photo=True, pause=0.2)
    if not any(r["online"] for r in results):
        raise HTTPException(status_code=503, detail="Ninguna terminal responde. Los cambios se sincronizarán al recuperar la conexión.")
    summary = _send_summary(results, len(employees))

    names = ', '.join(f"{e.employee_code} ({e.full_name})" for e in employees)
    log_action(db, current_user.id, "SYNC", "Employee", None, f"Sincronizados en lote {summary['synced']} empleados con las terminales (Fallidos: {summary['failed']}): {names}")

    return {"status": "success", **summary}


@router.post("/export-all-to-device")
def export_all_to_device(
    db: Session = Depends(get_db),
    current_user=Depends(can_enroll)
):
    """Exporta a todos los empleados activos a los biométricos activos (info + foto)."""
    employees = db.query(Employee).filter(Employee.is_active == True).all()  # noqa: E712
    results = devices.push_to_active(db, employees, photo=True, pause=0.2)
    if not any(r["online"] for r in results):
        raise HTTPException(status_code=503, detail="Ninguna terminal responde")
    summary = _send_summary(results, len(employees))
    photos = len({e.id for e in employees if e.photo_path} - {r["employee_id"] for r in results if r["photo_error"] or not r["ok"]})

    log_action(
        db, current_user.id, "SYNC", "Employee", None,
        f"Sincronización masiva con las terminales: {summary['synced']}/{len(employees)} empleados, {photos} fotos (Fallidos: {summary['failed']})"
    )

    return {"status": "success", "total": len(employees), "photos": photos, **summary}


@router.post("/bulk-delete")
def bulk_delete_employees(
    data: BulkActionInput,
    db: Session = Depends(get_db),
    current_user=Depends(can_edit)
):
    if not data.employee_ids:
        raise HTTPException(status_code=400, detail="Selecciona al menos un empleado")

    employees = db.query(Employee).filter(Employee.id.in_(data.employee_ids)).all()
    if not employees:
        raise HTTPException(status_code=404, detail="Ninguno de los empleados seleccionados fue encontrado")

    deleted, kept = [], []
    for emp in employees:
        label, name, emp_id = f"{emp.employee_code} ({emp.full_name})", emp.full_name, emp.id
        reason = _delete(db, emp)
        if reason:
            kept.append(dict(id=emp_id, name=name, reason=reason))
        else:
            deleted.append(label)
    if deleted:
        log_action(db, current_user.id, "DELETE", "Employee", None, f"Eliminados en lote {len(deleted)} empleados: {', '.join(deleted)}")
    return {"status": "success", "deleted_count": len(deleted), "kept": kept}


# ── Perfil de Asistencia por Empleado ─────────────────────────────────────────

@router.get("/{employee_id}/attendance-summary")
def get_employee_attendance_summary(
    employee_id: int,
    db: Session = Depends(get_db),
    user=Depends(can_view)
):
    """Retorna resumen de asistencia de los últimos 30 días y los últimos 20 registros para el modal de perfil."""
    from datetime import date, timedelta
    from backend.models import AttendanceRecord
    from backend.services.attendance_processor import event_kind, process_attendance_report
    from backend.utils import get_local_now

    emp = db.query(Employee).filter(Employee.id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")

    person = devices.person_devices(db, emp)
    profile = {
        "employee": {
            "id": emp.id,
            "employee_code": emp.employee_code,
            "full_name": emp.full_name,
            "department": emp.department.name if emp.department else "-",
            "position": emp.position.name if emp.position else "-",
            "schedule": emp.schedule.name if emp.schedule else "Sin horario",
            "photo_path": photo_ref(emp.photo_path),
            "is_active": emp.is_active,
            "inactive_since": emp.inactive_since,
        },
        "devices": [d for d in person if d["purpose"] == "attendance"],
        "doors": [d for d in person if d["purpose"] == "access"],
    }
    if not can(user, "attendance.view"):
        return profile  # quien solo enrola ve sus datos y sus terminales, no su asistencia

    today = get_local_now().date()
    date_from = today - timedelta(days=29)

    # Últimos 30 días de resumen procesado
    summaries = process_attendance_report(
        db=db,
        date_from=date_from,
        date_to=today,
        employee_id=employee_id,
        granularity="daily"
    )

    days_present = sum(1 for s in summaries if s["is_present"])
    days_late = sum(1 for s in summaries if s["is_late"])
    days_absent = sum(1 for s in summaries if not s["is_present"])
    total_days = len(summaries)
    device_names = devices.names_if_several(db)
    attendance_rate = round((days_present / total_days * 100) if total_days else 0, 1)

    # Sumar horas trabajadas del período
    total_hours = sum(s["hours_worked"] for s in summaries if s.get("hours_worked"))
    avg_hours_per_day = round(total_hours / days_present, 2) if days_present else 0

    # Últimos 20 registros RAW del dispositivo
    raw_records = (
        db.query(AttendanceRecord)
        .filter(AttendanceRecord.employee_id == employee_id)
        .order_by(AttendanceRecord.event_time.desc())
        .limit(20)
        .all()
    )

    recent_records = []
    for r in raw_records:
        recent_records.append({
            "event_time": r.event_time.isoformat(),
            "event_type": r.event_type if r.auth_method == "manual" else event_kind(r.event_type, emp.schedule),
            "auth_method": r.auth_method or "-",
            "is_late": r.is_late,
            "device_name": device_names.get(r.device_id),
            "rejected": rejected_reading(r.raw_data),
        })

    return {
        **profile,
        "period": {
            "date_from": date_from.isoformat(),
            "date_to": today.isoformat(),
        },
        "stats": {
            "total_days": total_days,
            "days_present": days_present,
            "days_absent": days_absent,
            "days_late": days_late,
            "attendance_rate": attendance_rate,
            "total_hours_worked": round(total_hours, 2),
            "avg_hours_per_day": avg_hours_per_day,
        },
        "recent_records": recent_records,
    }
