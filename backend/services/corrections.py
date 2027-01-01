"""Correcciones que alguien pide y otra cuenta aprueba. Al aprobarlas se registran por el mismo camino que una corrección directa.

Nadie aprueba lo que pidió ni lo de su propia ficha de empleado. Mientras están por aprobar no cambian ningún cálculo."""
import json
from datetime import date, datetime
from typing import Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, NaiveDatetime, model_validator
from sqlalchemy.orm import Session

from backend.auth import can
from backend.models import AttendanceJustification, CorrectionRequest
from backend.schemas import AttendanceJustificationCreate, LeaveCreate
from backend.services import area_scope
from backend.services.attendance_processor import LEAVES
from backend.utils import get_local_now


class Mark(BaseModel):
    event_time: NaiveDatetime
    event_type: Literal["entry", "exit"]
    pair_with: Optional[NaiveDatetime] = None  # la otra marcación de ese turno, en quien no tiene horas fijas

    def days(self):
        return self.event_time.date(), self.event_time.date()

    def text(self):
        name = "Entrada" if self.event_type == "entry" else "Salida"
        pair = f", del turno con {'salida' if self.event_type == 'entry' else 'entrada'} el {self.pair_with:%d/%m/%Y a las %H:%M}" if self.pair_with else ""
        return f"{name} el {self.event_time:%d/%m/%Y a las %H:%M}{pair}"

    def apply(self, db, employee_id, reason, user_id):
        from backend.routers.attendance import ManualPunchCreate, _register_mark
        return _register_mark(db, ManualPunchCreate(employee_id=employee_id, **self.model_dump()), user_id)[1]


class Shift(BaseModel):
    start_time: NaiveDatetime
    end_time: NaiveDatetime

    def days(self):
        return self.start_time.date(), self.end_time.date()

    def text(self):
        return f"Confirmar el turno del {self.start_time:%d/%m/%Y %H:%M} al {self.end_time:%d/%m/%Y %H:%M}"

    def apply(self, db, employee_id, reason, user_id):
        from backend.routers.attendance import ShiftPair, _confirm_pair
        return _confirm_pair(db, ShiftPair(employee_id=employee_id, **self.model_dump()), user_id)[1]


class Justification(BaseModel):
    date: date
    justification_type: Literal["absence", "lateness", "other"]
    override_status: Literal["present", "on_time"]

    def days(self):
        return self.date, self.date

    def text(self):
        what = {"absence": "la ausencia", "lateness": "la tardanza", "other": "el día"}[self.justification_type]
        return f"Justificar {what} del {self.date:%d/%m/%Y}: quedará {'presente' if self.override_status == 'present' else 'a tiempo'}"

    def apply(self, db, employee_id, reason, user_id):
        from backend.routers.attendance import _save_justification
        if db.query(AttendanceJustification).filter_by(employee_id=employee_id, date=self.date).first():
            raise HTTPException(status_code=409, detail="Ese día ya está justificado")
        return _save_justification(db, AttendanceJustificationCreate(employee_id=employee_id, reason=reason, **self.model_dump()))[1]


class Leave(BaseModel):
    leave_type: Literal[tuple(LEAVES)]
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def in_order(self):
        if self.end_date < self.start_date:
            raise ValueError("El último día debe ser igual o posterior al primero")
        return self

    def days(self):
        return self.start_date, self.end_date

    def text(self):
        return f"{LEAVES[self.leave_type]} del {self.start_date:%d/%m/%Y} al {self.end_date:%d/%m/%Y}"

    def apply(self, db, employee_id, reason, user_id):
        from backend.routers.leaves import save_leave
        return save_leave(db, LeaveCreate(employee_id=employee_id, description=reason, **self.model_dump()))[1]


# tipo → (sus datos, permiso para pedirlo, permiso para aprobarlo)
KINDS = {"mark": (Mark, "attendance.view", "attendance.edit"), "shift": (Shift, "attendance.view", "attendance.edit"),
         "justification": (Justification, "attendance.view", "attendance.edit"), "leave": (Leave, "leaves.view", "leaves.edit")}


def content(row: CorrectionRequest):
    return KINDS[row.kind][0](**json.loads(row.data))


def visible(db: Session, user):
    """Las que esa cuenta puede ver. Un Jefe de área solo recibe las de sus empleados: lo limita la sesión."""
    return db.query(CorrectionRequest).filter(CorrectionRequest.kind.in_([kind for kind, (_, see, _) in KINDS.items() if can(user, see)]))


def to_decide(db: Session, user):
    """Las que esa cuenta puede aprobar o rechazar."""
    found = visible(db, user).filter(CorrectionRequest.status == "pending", CorrectionRequest.user_id.is_distinct_from(user.id),
                                     CorrectionRequest.kind.in_([kind for kind, (*_, decide) in KINDS.items() if can(user, decide)]))
    return found.filter(CorrectionRequest.employee_id != user.employee_id) if user.employee_id else found


def why_not(row: CorrectionRequest, user) -> str:
    """Por qué esa cuenta no puede decidir la solicitud. Vacío si puede."""
    if not can(user, KINDS[row.kind][2]):
        return "Tu cuenta no puede aprobar correcciones"
    if row.user_id == user.id:
        return "Otra cuenta debe decidir lo que tú pediste"
    if user.employee_id and row.employee_id == user.employee_id:
        return "No puedes decidir sobre tu propia asistencia"
    return ""


def check(db: Session, kind: str, data, employee_id: int, reason: str, user_id: int):
    """Comprueba que se podría registrar hoy: la registra y lo deshace."""
    if kind != "leave" and max(data.days()) > get_local_now().date() or kind == "mark" and data.event_time > get_local_now().replace(tzinfo=None):
        raise HTTPException(status_code=400, detail="Esa fecha u hora todavía no ha pasado")
    same = db.query(CorrectionRequest).filter(CorrectionRequest.status == "pending", CorrectionRequest.employee_id == employee_id, CorrectionRequest.kind == kind)
    first, last = data.days()
    for other in same:
        a, b = content(other).days()
        if other.data == data.model_dump_json() or kind in ("leave", "justification") and a <= last and b >= first:
            raise HTTPException(status_code=409, detail=f"Ya hay una solicitud por aprobar para eso: {content(other).text()}")
    own, db.info[area_scope.OWN] = db.info.get(area_scope.OWN), None  # lo propio sí se puede pedir; aquí no queda guardado
    try:
        data.apply(db, employee_id, reason, user_id)
    finally:
        db.rollback()
        db.info[area_scope.OWN] = own


def decide(db: Session, row: CorrectionRequest, user, approve: bool, note: Optional[str]) -> list:
    """Aprueba o rechaza sin confirmar el guardado. Devuelve lo que va a la auditoría."""
    data, asked = content(row), row.user.full_name if row.user else "una cuenta eliminada"
    entries = []
    if approve:
        action, entity, id, text = data.apply(db, row.employee_id, row.reason, user.id)
        entries.append((action, entity, id, f"{text}. Corrección pedida por {asked}"))
    row.status, row.note, row.decided_by, row.decided_at = "approved" if approve else "rejected", note, user.id, get_local_now().replace(tzinfo=None)
    verb = "aprobada" if approve else "rechazada"
    entries.append(("UPDATE", "CorrectionRequest", str(row.id), f"Corrección {verb} de {row.employee.full_name}: {data.text()}. Pedida por {asked}{f'. Motivo del rechazo: {note}' if note else ''}"))
    db.flush()
    return entries
