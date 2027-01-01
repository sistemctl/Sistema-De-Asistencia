"""Solicitudes de corrección: pedirlas, verlas, aprobarlas, rechazarlas o retirarlas. Las reglas están en backend/services/corrections.py."""
from collections import defaultdict
from datetime import datetime, time, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session, selectinload

from backend.auth import can, require
from backend.database import get_db
from backend.models import AttendanceRecord, CorrectionRequest, Employee
from backend.services import corrections
from backend.services.audit import log_action
from backend.utils import get_local_now

router = APIRouter(prefix="/api/corrections", tags=["corrections"])
may_ask, may_see = require("corrections.request"), require("attendance.view")


class Ask(BaseModel):
    employee_id: int
    kind: Literal[tuple(corrections.KINDS)]
    data: dict
    reason: str = Field(min_length=1, max_length=500)


class Decision(BaseModel):
    approve: bool
    note: Optional[str] = Field(None, max_length=500)


def _find(db: Session, user, id: int, lock: bool = False) -> CorrectionRequest:
    query = corrections.visible(db, user).filter(CorrectionRequest.id == id)
    row = (query.with_for_update() if lock else query).first()  # dos cuentas no deciden la misma a la vez
    if not row:
        raise HTTPException(status_code=404, detail="Esa solicitud ya no está")
    if row.status != "pending":
        raise HTTPException(status_code=409, detail="Esa solicitud ya se decidió o se retiró. Actualiza la lista.")
    return row


@router.get("")
def list_requests(status: str = Query("", pattern="^(pending|approved|rejected|cancelled|)$"), page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                  db: Session = Depends(get_db), user=Depends(may_see)):
    """Primero las que están por aprobar, y en cada grupo la más reciente."""
    query = corrections.visible(db, user)
    if status:
        query = query.filter(CorrectionRequest.status == status)
    total = query.count()
    rows = query.options(selectinload(CorrectionRequest.employee).selectinload(Employee.department), selectinload(CorrectionRequest.user), selectinload(CorrectionRequest.decider)).order_by(
        CorrectionRequest.status != "pending", CorrectionRequest.created_at.desc(), CorrectionRequest.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    marks = _marks(db, [r for r in rows if r.status == "pending" and r.kind != "leave"])
    return dict(total=total, page=page, pages=max(1, -(-total // page_size)), waiting=corrections.to_decide(db, user).count(), items=[dict(
        id=r.id, employee_id=r.employee_id, employee_name=r.employee.full_name, employee_code=r.employee.employee_code, department=r.employee.department.name if r.employee.department else None,
        kind=r.kind, text=corrections.content(r).text(), reason=r.reason, status=r.status, asked_by=r.user.full_name if r.user else None, created_at=r.created_at.isoformat(),
        decided_by=r.decider.full_name if r.decider else None, decided_at=r.decided_at and r.decided_at.isoformat(), note=r.note, marks=marks.get(r.id),
        can_decide=r.status == "pending" and not corrections.why_not(r, user), can_cancel=r.status == "pending" and r.user_id == user.id,
    ) for r in rows])


def _marks(db: Session, rows: list) -> dict:
    """Lo que el empleado marcó ese día: es lo primero que mira quien decide."""
    if not rows:
        return {}
    days = {r.id: corrections.content(r).days() for r in rows}
    found = defaultdict(list)
    for who, when in db.query(AttendanceRecord.employee_id, AttendanceRecord.event_time).filter(
            AttendanceRecord.employee_id.in_({r.employee_id for r in rows}), AttendanceRecord.event_time >= datetime.combine(min(a for a, _ in days.values()), time.min),
            AttendanceRecord.event_time < datetime.combine(max(b for _, b in days.values()) + timedelta(days=1), time.min)).order_by(AttendanceRecord.event_time):
        found[who].append(when)
    return {r.id: [when.isoformat() for when in found[r.employee_id] if days[r.id][0] <= when.date() <= days[r.id][1]] for r in rows}


@router.post("", status_code=201)
def ask(body: Ask, db: Session = Depends(get_db), user=Depends(may_ask)):
    """Pide una corrección. Se comprueba que se podría registrar, pero no cambia nada hasta que otra cuenta la apruebe."""
    schema, needed, _ = corrections.KINDS[body.kind]
    if not can(user, needed):
        raise HTTPException(status_code=403, detail="Tu cuenta no puede pedir novedades")
    reason = " ".join(body.reason.split())
    if not reason:
        raise HTTPException(status_code=400, detail="Escribe el motivo")
    try:
        data = schema(**body.data)
    except ValidationError as e:
        problem = e.errors()[0]
        raise HTTPException(status_code=400, detail=str(problem["ctx"]["error"]) if problem["type"] == "value_error" else "Completa todos los datos de la corrección")
    user_id = user.id
    corrections.check(db, body.kind, data, body.employee_id, reason, user_id)
    row = CorrectionRequest(employee_id=body.employee_id, kind=body.kind, data=data.model_dump_json(), reason=reason, user_id=user_id, created_at=get_local_now().replace(tzinfo=None))
    db.add(row)
    db.commit()
    id = row.id
    log_action(db, user_id, "CREATE", "CorrectionRequest", str(id), f"Corrección pedida para {row.employee.full_name}: {data.text()}. Motivo: {reason}")
    return {"id": id}


@router.post("/{id}/decide")
def decide(id: int, body: Decision, db: Session = Depends(get_db), user=Depends(may_ask)):
    """Aprueba, y la corrección queda registrada en ese momento, o rechaza con un motivo."""
    row, user_id, note = _find(db, user, id, lock=True), user.id, " ".join((body.note or "").split())
    problem = corrections.why_not(row, user)
    if problem:
        raise HTTPException(status_code=403, detail=problem)
    if not body.approve and not note:
        raise HTTPException(status_code=400, detail="Escribe por qué se rechaza")
    entries = corrections.decide(db, row, user, body.approve, note or None)
    db.commit()
    for entry in entries:
        log_action(db, user_id, *entry)
    return {"status": "approved" if body.approve else "rejected"}


@router.delete("/{id}", status_code=204)
def cancel(id: int, db: Session = Depends(get_db), user=Depends(may_ask)):
    """Quien la pidió la retira mientras nadie la haya decidido."""
    row = _find(db, user, id, lock=True)
    if row.user_id != user.id:
        raise HTTPException(status_code=403, detail="Solo puede retirarla quien la pidió")
    row.status, row.decided_at = "cancelled", get_local_now().replace(tzinfo=None)
    text = f"Solicitud retirada de {row.employee.full_name}: {corrections.content(row).text()}"
    db.commit()
    log_action(db, user.id, "UPDATE", "CorrectionRequest", str(id), text)
