"""Router de asistencia: listado, filtros, estadísticas."""
import io
from datetime import datetime, date, time, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Query, HTTPException, status, Form, File, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, selectinload
from pathlib import Path

from backend.auth import get_current_user, check_permission, check_permission_or

require_view_attendance = check_permission_or("perm_manage_attendance", "perm_export_reports")
require_manage_attendance = check_permission("perm_manage_attendance")

from backend.database import get_db
from backend.services import devices, lunch, payroll
from backend.services.audit import log_action
from backend.utils import ACCESS_GRANTED, METHODS, rejected_reading
from backend.models import AttendanceRecord, Employee, AttendanceJustification, ShiftConfirmation
from backend.services.assets import photo_ref
from backend.services.report_generator.lunch_excel import lunch_excel
from backend.services.shifts import MAX_SHIFT
from backend.schemas import AttendanceOut, AttendanceJustificationCreate, AttendanceJustificationOut

from pydantic import BaseModel, Field, NaiveDatetime

class ManualPunchCreate(BaseModel):
    employee_id: int
    event_time: NaiveDatetime  # hora local
    event_type: str  # 'entry' or 'exit'
    pair_with: Optional[NaiveDatetime] = None  # la otra marcación de ese turno, si se registra desde «Jornadas por revisar»


class ShiftPair(BaseModel):
    employee_id: int
    start_time: NaiveDatetime
    end_time: NaiveDatetime

# La persona y su área se traen en una consulta para toda la lista, no en una por fila
WITH_EMPLOYEE = selectinload(AttendanceRecord.employee).selectinload(Employee.department)

router = APIRouter(prefix="/api/attendance", tags=["attendance"])


def _register_mark(db: Session, data: ManualPunchCreate, user_id: int) -> tuple:
    """Agrega la marcación sin confirmar el guardado. Devuelve la marcación y lo que va a la auditoría."""
    # Check employee
    emp = db.query(Employee).filter(Employee.id == data.employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")

    pair = None
    if data.pair_with:
        entry = data.event_type == "entry"
        pair = ShiftPair(employee_id=emp.id, start_time=data.event_time if entry else data.pair_with, end_time=data.pair_with if entry else data.event_time)
        _check_pair(db, pair, [data.pair_with])
        there = db.query(AttendanceRecord).filter(AttendanceRecord.employee_id == emp.id, AttendanceRecord.event_time >= data.event_time.replace(second=0, microsecond=0),
                                                  AttendanceRecord.event_time < data.event_time.replace(second=0, microsecond=0) + timedelta(minutes=1)).first()
        if there:  # ya había marcado a esa hora: se une esa marcación en vez de repetirla
            pair = pair.model_copy(update={"start_time" if entry else "end_time": there.event_time})
            return there, _confirm_pair(db, pair, user_id)[1]

    # Check if punch on exactly that time exists
    exists = db.query(AttendanceRecord).filter(
        AttendanceRecord.employee_id == data.employee_id,
        AttendanceRecord.event_time == data.event_time
    ).first()
    if exists:
        raise HTTPException(status_code=400, detail="Ya existe una marcación en esta fecha y hora para este empleado")

    # Determine late status if entry
    is_late = False
    if data.event_type == "entry":
        # Check tolerance vs schedule start time
        from backend.models import SystemConfig
        sys_config = db.query(SystemConfig).first()
        tolerance_enable = sys_config.tolerance_enable if (sys_config and hasattr(sys_config, 'tolerance_enable')) else True
        flexible_shift_enable = sys_config.flexible_shift_enable if (sys_config and hasattr(sys_config, 'flexible_shift_enable')) else True
        flexible_shift_end_str = sys_config.flexible_shift_end if (sys_config and hasattr(sys_config, 'flexible_shift_end')) else "18:00:00"
        
        tolerance = sys_config.entry_tolerance_minutes if (sys_config and tolerance_enable) else 0
        
        # We can calculate is_late based on employee base schedule
        # (la jornada flexible no tiene hora fija de llegada: nunca es tardanza)
        if emp.schedule and emp.schedule.shift_type != "flexible":
            sched = emp.schedule
            is_flexible_sched = False
            if flexible_shift_enable:
                sched_name = (sched.name or "").lower()
                if "flexible" in sched_name or "flex" in sched_name:
                    is_flexible_sched = True

            if is_flexible_sched:
                try:
                    eh, em = map(int, flexible_shift_end_str.split(":")[:2])
                    limit_min = eh * 60 + em + tolerance
                    punch_min = data.event_time.hour * 60 + data.event_time.minute
                    if punch_min > limit_min:
                        is_late = True
                except Exception:
                    pass
            else:
                sched_time_str = sched.work_start_time
                try:
                    sh, sm = map(int, sched_time_str.split(":"))
                    limit_min = sh * 60 + sm + tolerance
                    punch_min = data.event_time.hour * 60 + data.event_time.minute
                    if punch_min > limit_min:
                        is_late = True
                except Exception:
                    pass

    record = AttendanceRecord(
        employee_id=data.employee_id,
        device_user_id=emp.employee_code,
        event_time=data.event_time,
        event_type=data.event_type,
        auth_method="manual",
        is_late=is_late,
        raw_data='{"source": "manual_admin"}'
    )
    db.add(record)
    if pair:
        db.add(ShiftConfirmation(**pair.model_dump(), user_id=user_id))
    db.flush()
    return record, ("CREATE", "AttendanceRecord", str(record.id), f"Marcación manual registrada ({data.event_type}) para {emp.full_name} a las {data.event_time}")


@router.post("/manual", status_code=201)
def create_manual_punch(data: ManualPunchCreate, db: Session = Depends(get_db), current_user=Depends(require_manage_attendance)):
    record, entry = _register_mark(db, data, current_user.id)
    db.commit()
    db.refresh(record)
    log_action(db, current_user.id, *entry)
    return _serialize(record)


# ── Jornadas por revisar ───────────────────────────────────────────────────────

def _check_pair(db: Session, pair: ShiftPair, marks: list):
    """marks: las que ya deben existir. La otra puede ser la que se está registrando."""
    length = pair.end_time - pair.start_time
    if length <= timedelta(0):
        raise HTTPException(status_code=400, detail="La salida debe ser después de la entrada.")
    if length > MAX_SHIFT:
        raise HTTPException(status_code=400, detail="Entre la entrada y la salida hay más de 16 horas. Revisa la fecha.")
    found = {t for (t,) in db.query(AttendanceRecord.event_time).filter(AttendanceRecord.employee_id == pair.employee_id, AttendanceRecord.event_time.in_(marks))}
    if len(found) < len(set(marks)):
        raise HTTPException(status_code=404, detail="Esas marcaciones ya no están. Actualiza la lista.")
    if db.query(ShiftConfirmation).filter(ShiftConfirmation.employee_id == pair.employee_id, ShiftConfirmation.start_time <= pair.end_time, ShiftConfirmation.end_time >= pair.start_time).first():
        raise HTTPException(status_code=409, detail="Ese turno se cruza con otro que ya está confirmado.")


def _period(date_from: Optional[date] = Query(None), date_to: Optional[date] = Query(None)) -> tuple:
    from backend.utils import get_local_now

    last = date_to or get_local_now().date()
    first = date_from or last.replace(day=1)
    if first > last or (last - first).days > 92:
        raise HTTPException(status_code=400, detail="Elige un período de tres meses o menos.")
    return first, last


@router.get("/review")
def list_to_review(
    period: tuple = Depends(_period),
    search: str = Query(""),
    department_id: Optional[int] = Query(None),
    reason: str = Query("", pattern="^(exit|entry|lunch|unclear|)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _=Depends(require_view_attendance),
):
    """Jornadas sin horas completas: les falta una marcación o no es seguro que las dos sean del mismo turno."""
    rows = payroll.to_review(db, *period, reason=reason, search=search, department_id=department_id)
    shown = [dict(r) for r in rows[(page - 1) * page_size:page * page_size]]  # copias: el resultado se comparte
    payroll.usual_times(db, shown)
    return dict(total=len(rows), employees=len({r["summary"]["employee_id"] for r in rows}), page=page, pages=max(1, -(-len(rows) // page_size)), items=[{
        **{key: r["summary"][key] for key in ("employee_id", "employee_name", "employee_code", "department", "photo_path", "date", "schedule_name", "work_start", "work_end")},
        **{key: r[key] and r[key].isoformat() for key in ("start", "lunch_out", "lunch_in", "end")},
        "flexible": r["flexible"], "reason": r["reason"], "text": payroll.reason_text(r), "missing": r["missing"], "usual": r.get("usual"), "justified": bool(r["summary"]["justification"]),
    } for r in shown])


# ── Control del almuerzo ───────────────────────────────────────────────────────

def _lunch(period: tuple = Depends(_period), search: str = Query(""), department_id: Optional[int] = Query(None), db: Session = Depends(get_db), _=Depends(require_view_attendance)) -> tuple:
    return lunch.days(db, *period, search=search, department_id=department_id), *period


@router.get("/lunch")
def lunch_control(data: tuple = Depends(_lunch), by: str = Query("day", pattern="^(day|employee)$"), state: str = Query("", pattern="^(attention|late|missing|unclear|waiting|ontime|)$"),
                  page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200)):
    """A qué hora regresó cada empleado del almuerzo, por día o sumado por empleado."""
    days = data[0]
    wanted = lunch.ATTENTION if state == "attention" else (state,) if state else None
    if by == "employee":
        rows = [p for p in lunch.by_employee(days) if not wanted or any(p[k] for k in wanted)]
    else:
        rows = [r for r in days if not wanted or r["state"] in wanted]
    shown = rows[(page - 1) * page_size:page * page_size]
    return dict(total=len(rows), page=page, pages=max(1, -(-len(rows) // page_size)), totals={k: sum(r["state"] == k for r in days) for k in lunch.STATES}, items=shown if by == "employee" else [{
        **{key: r["summary"][key] for key in ("employee_id", "employee_name", "employee_code", "department", "photo_path", "date", "schedule_name")},
        "out": r["out"] and r["out"].isoformat(), "back": r["back"] and r["back"].isoformat(), "due": r["due"], "late": r["late"], "state": r["state"], "label": lunch.STATES[r["state"]], "note": r["note"],
    } for r in shown])


@router.get("/lunch/excel")
def lunch_control_excel(data: tuple = Depends(_lunch)):
    return StreamingResponse(io.BytesIO(lunch_excel(*data)), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="almuerzo_{data[1]}_a_{data[2]}.xlsx"'})


@router.get("/shifts/confirmed")
def list_confirmed(period: tuple = Depends(_period), search: str = Query(""), department_id: Optional[int] = Query(None), page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                   db: Session = Depends(get_db), _=Depends(require_view_attendance)):
    rows = payroll.confirmed_shifts(db, *period, search=search, department_id=department_id)
    return dict(total=len(rows), page=page, pages=max(1, -(-len(rows) // page_size)), items=[{
        "id": c.id, "employee_id": c.employee_id, "employee_name": c.employee.full_name, "employee_code": c.employee.employee_code, "department": c.employee.department.name if c.employee.department else "-",
        "photo_path": photo_ref(c.employee.photo_path), "date": c.start_time.date().isoformat(), "start": c.start_time.isoformat(), "end": c.end_time.isoformat(),
        "user": c.user.full_name if c.user else None, "created_at": c.created_at.isoformat(),
    } for c in rows[(page - 1) * page_size:page * page_size]])


def _confirm_pair(db: Session, data: ShiftPair, user_id: int) -> tuple:
    """Agrega la confirmación sin guardar todavía. Devuelve la confirmación y lo que va a la auditoría."""
    emp = db.get(Employee, data.employee_id)
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")
    _check_pair(db, data, [data.start_time, data.end_time])
    row = ShiftConfirmation(**data.model_dump(), user_id=user_id)
    db.add(row)
    db.flush()
    return row, ("CREATE", "ShiftConfirmation", str(row.id), f"Turno confirmado de {emp.full_name}: {data.start_time:%d/%m/%Y %H:%M} a {data.end_time:%d/%m/%Y %H:%M}")


@router.post("/shifts/confirm", status_code=201)
def confirm_shift(data: ShiftPair, db: Session = Depends(get_db), current_user=Depends(require_manage_attendance)):
    """Dos marcaciones que ya existen son la entrada y la salida del mismo turno."""
    row, entry = _confirm_pair(db, data, current_user.id)
    id = row.id
    db.commit()
    log_action(db, current_user.id, *entry)
    return {"id": id}


class ReviewFix(BaseModel):
    """Una jornada por revisar, como se vio en la lista, y su corrección: las horas que faltan o la confirmación del turno."""
    employee_id: int
    day: date
    start: Optional[NaiveDatetime] = None
    end: Optional[NaiveDatetime] = None
    times: dict[str, time] = {}
    confirm: bool = False


class ReviewFixes(BaseModel):
    items: list[ReviewFix] = Field(min_length=1, max_length=300)


@router.post("/review/batch")
def fix_several(data: ReviewFixes, db: Session = Depends(get_db), current_user=Depends(require_manage_attendance)):
    """Corrige varias jornadas. Cada una se guarda completa o no se guarda, y una con problema no detiene a las demás."""
    from backend.utils import get_local_now

    now, user_id, days = get_local_now().replace(tzinfo=None), current_user.id, [i.day for i in data.items]
    if max(days) - min(days) > timedelta(days=92):
        raise HTTPException(status_code=400, detail="Las jornadas son de más de tres meses. Guárdalas por partes.")
    found, saved, errors = payroll.pending(db, {i.employee_id for i in data.items}, min(days), max(days), now), 0, []
    for n, item in enumerate(data.items):
        try:
            row = found.pop((item.employee_id, item.day, item.start, item.end), None)
            if not row:
                raise ValueError("Esa jornada ya no está por revisar o cambió. Actualiza la lista.")
            if item.confirm:
                if not (row["flexible"] and row["reason"] == "unclear"):
                    raise ValueError("A esa jornada le falta una marcación: no basta con confirmarla.")
                entries = [_confirm_pair(db, ShiftPair(employee_id=item.employee_id, start_time=item.start, end_time=item.end), user_id)[1]]
            else:
                marks = payroll.place_times(row, item.times)
                if any(when > now for _, when in marks):
                    raise ValueError("Esa hora todavía no ha pasado.")
                other = (row["start"] or row["end"]) if row["flexible"] else None
                entries = [_register_mark(db, ManualPunchCreate(employee_id=item.employee_id, event_time=when, event_type=kind, pair_with=other), user_id)[1] for kind, when in marks]
                problem = "" if row["flexible"] else payroll.ignored_times(db, row, item.times, now)
                if problem:
                    raise ValueError(problem)
            db.commit()
        except (ValueError, HTTPException) as e:
            db.rollback()
            errors.append({"index": n, "problem": e.detail if isinstance(e, HTTPException) else str(e)})
            continue
        saved += 1
        for entry in entries:
            log_action(db, user_id, *entry)
    return {"saved": saved, "errors": errors}


@router.delete("/shifts/confirm/{id}", status_code=204)
def undo_confirmation(id: int, db: Session = Depends(get_db), current_user=Depends(require_manage_attendance)):
    """Vuelve a calcularse como antes. Las marcaciones no se tocan."""
    row = db.get(ShiftConfirmation, id)
    if not row:
        raise HTTPException(status_code=404, detail="Esa confirmación ya no está.")
    text = f"Confirmación anulada de {row.employee.full_name}: {row.start_time:%d/%m/%Y %H:%M} a {row.end_time:%d/%m/%Y %H:%M}"
    db.delete(row)
    db.commit()
    log_action(db, current_user.id, "DELETE", "ShiftConfirmation", str(id), text)


@router.get("", response_model=dict)
def list_attendance(
    employee_id: Optional[int] = Query(None),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    event_type: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _=Depends(require_view_attendance),
):
    q = db.query(AttendanceRecord)

    if employee_id:
        q = q.filter(AttendanceRecord.employee_id == employee_id)
    if date_from:
        q = q.filter(AttendanceRecord.event_time >= datetime.combine(date_from, datetime.min.time()))
    if date_to:
        q = q.filter(AttendanceRecord.event_time <= datetime.combine(date_to, datetime.max.time()))
    if event_type:
        q = q.filter(AttendanceRecord.event_type == event_type)

    if search:
        q = q.join(Employee).filter(
            (Employee.first_name.ilike(f"%{search}%")) |
            (Employee.last_name.ilike(f"%{search}%")) |
            (Employee.employee_code.ilike(f"%{search}%"))
        )

    total = q.count()
    records = q.options(WITH_EMPLOYEE).order_by(AttendanceRecord.event_time.desc()) \
               .offset((page - 1) * page_size) \
               .limit(page_size) \
               .all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
        "items": [_serialize(r) for r in records],
    }

@router.get("/daily-summary", response_model=dict)
def get_daily_summary(
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    employee_id: Optional[int] = Query(None),
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _=Depends(require_view_attendance),
):
    from backend.services.attendance_processor import process_days_bulk
    from datetime import timedelta
    from backend.utils import get_local_now

    if not date_from:
        date_from = get_local_now().date()
    if not date_to:
        date_to = get_local_now().date()
        
    delta = date_to - date_from
    days = [date_from + timedelta(days=i) for i in range(delta.days + 1)]
    days.reverse() # newer first
    
    all_summaries = []
    for daily_summaries in process_days_bulk(db, days).values():
        all_summaries.extend(daily_summaries)
        
    # Filter
    filtered = []
    for s in all_summaries:
        match = True
        if employee_id and s["employee_id"] != employee_id:
            match = False
        if search:
            search_lower = search.lower()
            if search_lower not in s["employee_name"].lower() and search_lower not in s["employee_code"].lower():
                match = False
        if match:
            filtered.append(s)
            
    total = len(filtered)
    start_idx = (page - 1) * page_size
    end_idx = start_idx + page_size
    
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size if page_size else 0,
        "items": filtered[start_idx:end_idx]
    }


@router.get("/today")
def today_records(db: Session = Depends(get_db), _=Depends(require_view_attendance)):
    from backend.utils import get_local_now
    today = get_local_now().date()
    records = db.query(AttendanceRecord).options(WITH_EMPLOYEE).filter(
        AttendanceRecord.event_time >= datetime.combine(today, datetime.min.time()),
        AttendanceRecord.event_time <= datetime.combine(today, datetime.max.time()),
    ).order_by(AttendanceRecord.event_time.desc()).all()
    return [_serialize(r) for r in records]


@router.get("/recent")
def recent_events(limit: int = Query(10, ge=1, le=50), db: Session = Depends(get_db), _=Depends(require_view_attendance)):
    records = db.query(AttendanceRecord).options(WITH_EMPLOYEE) \
                .order_by(AttendanceRecord.event_time.desc()) \
                .limit(limit).all()
    return [_serialize(r) for r in records]


# ── Lecturas que el equipo rechazó pero que cuentan como marca ─────────────────

def _rejected(
    db: Session = Depends(get_db),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    device_id: Optional[int] = Query(None),
    search: Optional[str] = Query(None),
    only_mark: bool = Query(False),
    _=Depends(require_view_attendance),
) -> list[dict]:
    """Las lecturas rechazadas de esos días, con las demás marcas de la persona ese día. No cambia ningún cálculo."""
    raw = AttendanceRecord.raw_data
    q = db.query(AttendanceRecord).filter(raw.like('%"minor": %'), *(raw.notlike(f'%"minor": {code},%') for code in sorted(ACCESS_GRANTED)))
    today = date.today()
    first, last = date_from or today - timedelta(days=30), date_to or today
    if (last - first).days > 366:
        raise HTTPException(status_code=400, detail="Elige un período de un año o menos.")
    start, end = datetime.combine(first, datetime.min.time()), datetime.combine(last + timedelta(days=1), datetime.min.time())
    q = q.filter(AttendanceRecord.event_time >= start, AttendanceRecord.event_time < end)
    if device_id:
        # Las marcas anteriores a tener varios equipos no dicen cuál: son del principal
        main = devices.get_device(db)
        own = AttendanceRecord.device_id == device_id
        q = q.filter(own | AttendanceRecord.device_id.is_(None) if main and main.id == device_id else own)
    for word in (search or "").split():
        like = f"%{word}%"
        q = q.filter(AttendanceRecord.employee.has(Employee.first_name.ilike(like) | Employee.last_name.ilike(like) | Employee.employee_code.ilike(like)))
    found = [r for r in q.options(WITH_EMPLOYEE).order_by(AttendanceRecord.event_time.desc(), AttendanceRecord.id.desc()) if rejected_reading(r.raw_data)]

    # Si ese día la persona tuvo además una marca aceptada o puesta a mano
    accepted, people = set(), list({r.employee_id for r in found if r.employee_id})
    for i in range(0, len(people), 500):
        for who, when, text in db.query(AttendanceRecord.employee_id, AttendanceRecord.event_time, raw).filter(
                AttendanceRecord.employee_id.in_(people[i:i + 500]), AttendanceRecord.event_time >= start, AttendanceRecord.event_time < end):
            if not rejected_reading(text):
                accepted.add((who, when.date()))
    main, names = devices.get_device(db), {d.id: devices.device_name(d) for d in devices.all_devices(db)}
    rows = [dict(_serialize(r), reason=rejected_reading(r.raw_data), device=names.get(r.device_id or (main.id if main else None)),
                 only_mark=(r.employee_id, r.event_time.date()) not in accepted) for r in found]
    return [r for r in rows if r["only_mark"]] if only_mark else rows


@router.get("/rejected")
def list_rejected(page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200), rows=Depends(_rejected)):
    return dict(total=len(rows), only_mark=sum(r["only_mark"] for r in rows), page=page, pages=max(1, -(-len(rows) // page_size)),
                items=rows[(page - 1) * page_size:page * page_size])


@router.get("/rejected/excel")
def export_rejected(rows=Depends(_rejected)):
    from openpyxl import Workbook
    from openpyxl.styles import Font

    book = Workbook()
    sheet = book.active
    sheet.title = "Marcaciones observadas"
    sheet.append(["Fecha", "Hora", "Código", "Nombre", "Departamento", "Terminal", "Autenticación", "Motivo", "Única del día"])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for r in rows:
        when = datetime.fromisoformat(r["event_time"])
        sheet.append([when.date(), when.time()])
        values = (r["employee_code"], r["employee_name"], r["department"], r["device"], METHODS.get(r["auth_method"], r["auth_method"]), r["reason"], "Sí" if r["only_mark"] else "No")
        for column, value in enumerate(values, 3):
            cell = sheet.cell(sheet.max_row, column, value or "")
            cell.data_type = "s"  # Un nombre nunca se interpreta como fórmula
    for column, width in zip("ABCDEFGHI", (12, 10, 14, 36, 26, 22, 12, 46, 14)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    output = io.BytesIO()
    book.save(output)
    output.seek(0)
    return StreamingResponse(output, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="marcaciones_observadas_{date.today()}.xlsx"'})


def _serialize(r: AttendanceRecord) -> dict:
    emp = r.employee
    return {
        "id": r.id,
        "employee_id": r.employee_id,
        "employee_name": emp.full_name if emp else "Desconocido",
        "employee_code": emp.employee_code if emp else "-",
        "department": emp.department.name if emp and emp.department else "-",
        "photo_path": photo_ref(emp.photo_path) if emp else None,
        "event_time": r.event_time.isoformat(),
        "event_type": r.event_type,
        "auth_method": r.auth_method,
        "is_late": r.is_late,
        "rejected": rejected_reading(r.raw_data),
        "temperature": r.temperature,
    }


@router.post("/justify", response_model=AttendanceJustificationOut, status_code=201)
async def create_or_update_justification(
    employee_id: int = Form(...),
    date: date = Form(...),
    justification_type: str = Form(...),
    reason: str = Form(...),
    override_status: str = Form(...),
    file: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
    current_user=Depends(require_manage_attendance)
):
    # Check if employee exists
    emp = db.query(Employee).filter(Employee.id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")

    # Find existing justification for employee and date
    just = db.query(AttendanceJustification).filter(
        AttendanceJustification.employee_id == employee_id,
        AttendanceJustification.date == date
    ).first()

    # Create justifications directory
    from backend.config import BASE_DIR
    just_dir = BASE_DIR / "uploads" / "justifications"
    just_dir.mkdir(parents=True, exist_ok=True)

    document_path = None
    if file and file.filename:
        # Validate size (max 5MB)
        contents = await file.read()
        if len(contents) > 5 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="El archivo excede el tamaño máximo permitido de 5MB")

        # Validate extension
        suffix = Path(file.filename).suffix.lower()
        if suffix not in [".pdf", ".jpg", ".jpeg", ".png"]:
            raise HTTPException(status_code=400, detail="Formato de archivo no permitido. Solo se aceptan PDFs e imágenes (JPG, PNG)")

        # Unique file name
        filename = f"just_{employee_id}_{date}{suffix}"
        file_path = just_dir / filename
        
        # Save file to disk
        with open(file_path, "wb") as f:
            f.write(contents)
            
        document_path = f"justifications/{filename}"

    if just:
        just.justification_type = justification_type
        just.reason = reason
        just.override_status = override_status
        if document_path:
            # Delete old file
            if just.document_path:
                old_file_path = BASE_DIR / "uploads" / just.document_path
                if old_file_path.exists():
                    try:
                        old_file_path.unlink()
                    except Exception as e:
                        import logging
                        logging.getLogger(__name__).error(f"Error al eliminar justificante anterior: {e}")
            just.document_path = document_path
    else:
        just = AttendanceJustification(
            employee_id=employee_id,
            date=date,
            justification_type=justification_type,
            reason=reason,
            override_status=override_status,
            document_path=document_path
        )
        db.add(just)

    db.commit()
    db.refresh(just)

    from backend.services.audit import log_action
    action_type = "UPDATE" if just.id else "CREATE"
    log_action(db, current_user.id, action_type, "AttendanceJustification", str(just.id), f"Justificada ausencia o tardanza de {emp.full_name} el día {date}")

    return just


@router.delete("/justify/{justification_id}", status_code=204)
def delete_justification(
    justification_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_manage_attendance)
):
    just = db.query(AttendanceJustification).filter(AttendanceJustification.id == justification_id).first()
    if not just:
        raise HTTPException(status_code=404, detail="Justificación no encontrada")

    # Delete file from disk if exists
    if just.document_path:
        from backend.config import BASE_DIR
        file_path = BASE_DIR / "uploads" / just.document_path
        if file_path.exists():
            try:
                file_path.unlink()
            except Exception as e:
                import logging
                logging.getLogger(__name__).error(f"Error al eliminar archivo físico de justificación {justification_id}: {e}")

    # Log audit action
    emp = just.employee
    emp_name = emp.full_name if emp else "Desconocido"
    from backend.services.audit import log_action
    log_action(db, current_user.id, "DELETE", "AttendanceJustification", str(justification_id), f"Eliminada justificación para {emp_name} el día {just.date}")

    db.delete(just)
    db.commit()

