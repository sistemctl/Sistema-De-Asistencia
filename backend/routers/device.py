"""Router de los biométricos: equipos, estado, conexión, sincronización, historial y control remoto.

Las rutas aceptan `device_id`; sin él se usa el equipo principal.
"""
import ipaddress
import threading
import time
from datetime import date, datetime, timedelta
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import DateTime, case, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require
from backend.database import get_db
from backend.models import AccessRecord, AttendanceRecord, Department, DeviceAccessDepartment, DeviceAccessPerson, DeviceAccessPosition, DeviceConfig, Employee, Position, SyncLog
from backend.schemas import DeviceConfigOut, DeviceConfigUpdate, DeviceStatusOut, SyncLogOut
from backend.services import devices, live, scheduler as sched
from backend.services.audit import log_action
from backend.utils import get_local_now

router = APIRouter(prefix="/api/device", tags=["device"])
manage = require("devices.edit")
sync_allowed = require("devices.sync")
move_door = require("doors.open")


def _get(db: Session, device_id: Optional[int]) -> DeviceConfig:
    cfg = devices.get_device(db, device_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="La terminal no existe" if device_id else "No hay terminales configuradas")
    return cfg


def _now() -> datetime:
    return get_local_now().replace(tzinfo=None)


# ── Estado y conexión ─────────────────────────────────────────────────────────

@router.get("/status", response_model=DeviceStatusOut)
def get_device_status(device_id: Optional[int] = None, db: Session = Depends(get_db), _=Depends(get_current_user)):
    cfg = _get(db, device_id)
    return DeviceStatusOut(
        id=cfg.id,
        name=devices.device_name(cfg),
        is_active=cfg.is_active is not False,
        purpose=cfg.purpose,
        is_online=bool(cfg.is_online),
        ip_address=cfg.ip_address,
        last_check=cfg.last_check,
        last_successful_sync=cfg.last_successful_sync,
        total_events_synced=cfg.total_events_synced or 0,
        is_mock_mode=not cfg.is_online,
        devices=[dict(id=d.id, name=devices.device_name(d), is_active=d.is_active is not False, is_online=bool(d.is_online), purpose=d.purpose)
                 for d in devices.all_devices(db)],
    )


GAP = timedelta(minutes=10)
_details: dict[int, tuple] = {}  # lo que cuesta consultar se guarda un minuto: la pantalla se actualiza sola


def _own_logs(db: Session, device_id: int):
    """Los registros anteriores a tener varios equipos no dicen cuál: son del principal."""
    own = SyncLog.device_id == device_id
    return own | SyncLog.device_id.is_(None) if device_id == _get(db, None).id else own


def _gaps(db: Session, cfg: DeviceConfig) -> list[dict]:
    """Períodos de los últimos 30 días en que no se pudo descargar: entre una descarga buena y la siguiente."""
    now = _now()
    logs = db.query(SyncLog).filter(_own_logs(db, cfg.id), SyncLog.started_at > now - timedelta(days=30))
    good = logs.filter(SyncLog.status == "success").with_entities(
        SyncLog.started_at.label("end"), func.lag(SyncLog.started_at, type_=DateTime).over(order_by=SyncLog.started_at).label("start")).subquery()
    limit = max(GAP, 3 * timedelta(minutes=_get(db, None).sync_interval_minutes or 1))
    # La resta de fechas no se escribe igual en todas las bases: se compara aquí, solo el día y la hora
    found = [(start, end) for start, end in db.query(good.c.start, good.c.end) if start and end - start > limit]
    last = logs.filter(SyncLog.status == "success").with_entities(func.max(SyncLog.started_at)).scalar()
    if last and cfg.is_active is not False and now - last > limit:
        found.append((last, None))
    result = []
    for start, end in sorted(found, key=lambda g: g[0], reverse=True)[:10]:
        tried = logs.filter(SyncLog.started_at > start, SyncLog.started_at < (end or now), SyncLog.status.in_(("offline", "error")))
        offline, error = tried.with_entities(func.sum(case((SyncLog.status == "offline", 1), else_=0)), func.sum(case((SyncLog.status == "error", 1), else_=0))).one()
        result.append(dict(start=start, end=end, reason="offline" if (offline or 0) > (error or 0) else "error" if error else "stopped"))
    return result


@router.get("/detail")
def get_detail(device_id: Optional[int] = None, db: Session = Depends(get_db), _=Depends(manage)):
    """Cómo llegan las marcas de un equipo, qué tiene guardado y cuándo no se pudo descargar. Solo lee."""
    cfg = _get(db, device_id)
    record = AccessRecord if devices.is_access(cfg) else AttendanceRecord
    last = db.query(func.max(record.event_time)).filter(record.device_id == cfg.id).scalar()
    detail = dict(id=cfg.id, mode=live.mode(cfg.id), poll_seconds=live.POLL, interval=_get(db, None).sync_interval_minutes or 1,
                  automatic=_get(db, None).automatic_sync_enabled is not False, last_mark=last)
    key = (cfg.ip_address, cfg.port, bool(cfg.is_online), cfg.is_active)
    known = _details.get(cfg.id)
    if not known or known[0] != key or time.monotonic() - known[1] > 60:
        gaps, contents, online = _gaps(db, cfg), None, cfg.is_online
        db.rollback()  # no retener la base mientras responde el equipo
        try:
            if not online:
                raise ConnectionError("sin conexión")
            with devices.connect(cfg) as client:
                info = client.get_device_info().get("DeviceInfo", {})
                contents = dict(client.user_counts(), capacity=client.user_capacity(), model=info.get("model"), firmware=info.get("firmwareVersion"))
        except Exception:
            contents = None
        known = _details[detail["id"]] = (key, time.monotonic(), dict(gaps=gaps, contents=contents))
    return dict(detail, **known[2])


@router.get("/config", response_model=DeviceConfigOut)
def get_config(device_id: Optional[int] = None, db: Session = Depends(get_db), _=Depends(manage)):
    return _get(db, device_id)


@router.put("/config", response_model=DeviceConfigOut)
def update_config(data: DeviceConfigUpdate, device_id: Optional[int] = None, db: Session = Depends(get_db), user=Depends(manage)):
    cfg = _get(db, device_id)
    fields = data.model_dump(exclude_none=True)
    main = devices.get_device(db)
    if cfg.id != main.id:
        # La frecuencia es una sola para todos y se guarda en el equipo principal
        fields.pop("sync_interval_minutes", None)
        fields.pop("automatic_sync_enabled", None)
    _check_address(db, fields.get("ip_address", cfg.ip_address), fields.get("port", cfg.port), cfg.id)

    for field, value in fields.items():
        setattr(cfg, field, value)
    db.commit()
    db.refresh(cfg)
    log_action(db, user.id, "UPDATE", "Device", str(cfg.id), f"Conexión de {devices.device_name(cfg)} actualizada")

    if "sync_interval_minutes" in fields:
        sched.update_sync_interval(fields["sync_interval_minutes"])
    # Pausar o reanudar la descarga automática según lo guardado
    sched.configure_scheduler_jobs(db)
    return cfg


@router.post("/check-connection")
def check_connection(device_id: Optional[int] = None, db: Session = Depends(get_db), _=Depends(sync_allowed)):
    """Comprueba si el equipo responde ahora mismo."""
    cfg = _get(db, device_id)
    with devices.connect(cfg) as client:
        cfg.is_online = client.check_online()
    cfg.last_check = _now()
    db.commit()
    return {"is_online": cfg.is_online, "ip_address": cfg.ip_address}


# ── Varios equipos ────────────────────────────────────────────────────────────

class DeviceConnection(BaseModel):
    ip_address: str
    port: int = Field(80, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=255)
    purpose: Literal["attendance", "access"] = "attendance"

    @field_validator("ip_address")
    @classmethod
    def valid_ip(cls, value):
        try:
            return str(ipaddress.IPv4Address(value.strip()))
        except ValueError:
            raise ValueError("La dirección IP no es válida")


class DeviceCreate(DeviceConnection):
    name: str = Field(min_length=1, max_length=80)


class SendRequest(BaseModel):
    employee_ids: Optional[List[int]] = None
    fingerprints: bool = True


def _check_address(db: Session, ip: str, port: int, own_id: int = None):
    for d in devices.all_devices(db):
        if d.id != own_id and d.ip_address == ip and d.port == port:
            raise HTTPException(status_code=409, detail=f"Esa dirección ya es de {devices.device_name(d)}")


def _inspect(db: Session, cfg) -> dict:
    try:
        return devices.inspect_device(db, cfg)
    except devices.DeviceError as e:
        raise HTTPException(status_code=424, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=424, detail=f"La terminal respondió, pero no se pudo consultar: {e}")


@router.get("/devices", response_model=list[DeviceConfigOut])
def list_devices(db: Session = Depends(get_db), _=Depends(manage)):
    return devices.all_devices(db)


@router.post("/devices/inspect")
def inspect_new_device(data: DeviceConnection, db: Session = Depends(get_db), _=Depends(manage)):
    """Prueba la conexión y revisa un equipo antes de agregarlo. No cambia nada en él."""
    _check_address(db, data.ip_address, data.port)
    report = _inspect(db, data)
    report.pop("matched_ids")
    return report


@router.post("/devices", response_model=DeviceConfigOut, status_code=201)
def add_device(data: DeviceCreate, db: Session = Depends(get_db), user=Depends(manage)):
    """Agrega un equipo en pausa: no descarga marcas hasta que se active."""
    _check_address(db, data.ip_address, data.port)
    report = _inspect(db, data)
    main = devices.get_device(db)
    cfg = DeviceConfig(
        **data.model_dump(), is_active=False, is_online=True, last_check=_now(), total_events_synced=0,
        sync_interval_minutes=main.sync_interval_minutes if main else 1, automatic_sync_enabled=True,
    )
    db.add(cfg)
    db.commit()
    db.refresh(cfg)
    devices.register_present(db, cfg, report["matched_ids"])
    log_action(db, user.id, "CREATE", "Device", str(cfg.id), f"Agregado {devices.device_name(cfg)} ({cfg.ip_address}), en pausa" + (", solo acceso" if devices.is_access(cfg) else ""))
    return cfg


@router.post("/devices/{device_id}/review")
def review_device(device_id: int, db: Session = Depends(get_db), _=Depends(manage)):
    """Vuelve a revisar un equipo guardado. No cambia nada en él."""
    cfg = _get(db, device_id)
    report = _inspect(db, cfg)
    devices.register_present(db, cfg, report.pop("matched_ids"))
    return report


@router.post("/devices/{device_id}/activate")
def activate_device(device_id: int, db: Session = Depends(get_db), user=Depends(manage)):
    """Empieza a descargar las marcas. Antes ajusta la hora y comprueba que nadie tenga un número ajeno."""
    cfg = _get(db, device_id)
    if cfg.is_active is not False:
        return {"ok": True, "message": "La terminal ya estaba activa"}
    if devices.is_access(cfg) and not devices.allowed_ids(db, cfg):
        raise HTTPException(status_code=409, detail="Primero autoriza al personal de esta puerta.")
    report = _inspect(db, cfg)
    if report["conflicts"]:
        c = report["conflicts"][0]
        raise HTTPException(status_code=409, detail=(
            f"Códigos de la terminal que pertenecen a otro empleado: {len(report['conflicts'])}. Por ejemplo, el {c['code']} es "
            f"{c['device_name']} en la terminal y {c['employee_name']} en el sistema. Corrígelo en la terminal antes de activarla."))
    try:
        with devices.connect(cfg) as client:
            client.sync_time()
    except Exception as e:
        raise HTTPException(status_code=424, detail=f"No se activó: la hora de la terminal es incorrecta y no se pudo ajustar ({e})")

    devices.register_present(db, cfg, report["matched_ids"])
    if not cfg.sync_from:
        cfg.sync_from = _now()  # Las marcas anteriores del equipo no se traen
    cfg.is_active = True
    cfg.is_online = True
    db.commit()
    log_action(db, user.id, "UPDATE", "Device", str(cfg.id), f"{devices.device_name(cfg)} activado")
    if devices.is_access(cfg):
        # Retira a quien no tenga permiso y envía a quien falte
        devices.start_job(cfg.id, None, _log_send(cfg, user.id))
    return {"ok": True, "message": "Terminal activada", "missing": report["missing"]}


@router.post("/devices/{device_id}/pause")
def pause_device(device_id: int, db: Session = Depends(get_db), user=Depends(manage)):
    cfg = _get(db, device_id)
    others = [d for d in devices.active_devices(db) if d.id != cfg.id and not devices.is_access(d)]
    if not devices.is_access(cfg) and not others:
        raise HTTPException(status_code=409, detail="Es la única terminal de asistencia activa. Activa otra antes de pausarla.")
    only_here = 0 if devices.is_access(cfg) else devices.only_here(db, cfg)
    cfg.is_active = False
    db.commit()
    log_action(db, user.id, "UPDATE", "Device", str(cfg.id), f"{devices.device_name(cfg)} en pausa")
    return {"ok": True, "only_here": only_here}


@router.delete("/devices/{device_id}", status_code=204)
def delete_device(device_id: int, db: Session = Depends(get_db), user=Depends(manage)):
    cfg = _get(db, device_id)
    if cfg.id == devices.get_device(db).id:
        raise HTTPException(status_code=409, detail="La terminal principal no se puede eliminar")
    if cfg.is_active is not False:
        raise HTTPException(status_code=409, detail="Pausa la terminal antes de eliminarla")
    if any(db.query(m.id).filter(m.device_id == cfg.id).first() for m in (AttendanceRecord, AccessRecord)):
        raise HTTPException(status_code=409, detail="Esta terminal ya tiene registros guardados. Déjala en pausa.")
    if devices.job_status(cfg.id)["status"] == "running":
        raise HTTPException(status_code=409, detail="Hay una sincronización en curso en esta terminal")
    name = devices.device_name(cfg)
    db.delete(cfg)
    db.commit()
    log_action(db, user.id, "DELETE", "Device", str(device_id), f"Quitado {name}")


class UnknownUsers(BaseModel):
    codes: List[str] = Field(min_length=1)


@router.post("/devices/{device_id}/remove-unknown")
def remove_unknown_users(device_id: int, data: UnknownUsers, db: Session = Depends(get_db), user=Depends(manage)):
    """Borra de una puerta a usuarios que no existen en el sistema. Mientras estén en ella, pueden abrirla."""
    cfg = _door(db, device_id)
    codes = set(data.codes)
    if db.query(Employee.id).filter(Employee.employee_code.in_(codes) | Employee.device_user_id.in_(codes)).first():
        raise HTTPException(status_code=409, detail="Uno de esos códigos pertenece a un empleado. Vuelve a verificar la terminal.")
    removed = []
    try:
        with devices.connect(cfg) as client:
            for code in sorted(codes):
                client.delete_user(code)
                removed.append(code)
    except Exception as e:
        raise HTTPException(status_code=424, detail=f"Se borraron {len(removed)} de {len(codes)}: {e}")
    finally:
        if removed:
            log_action(db, user.id, "DELETE", "Device", str(cfg.id), f"Usuarios que no están en el sistema, borrados de {devices.device_name(cfg)}: {', '.join(removed)}")
    return {"ok": True, "removed": len(removed)}


def _log_send(cfg: DeviceConfig, user_id: int):
    """Anota en la auditoría el resultado de un envío."""
    device_id, name = cfg.id, devices.device_name(cfg)

    def on_finish(job_db, job):
        removed = (f", {job['removed']} retirados" if job["removed"] else "") + (f", {job['blocked']} bloqueados" if job["blocked"] else "")
        log_action(job_db, user_id, "SYNC", "Device", str(device_id),
                   f"Sincronización con {name}: {job['users']} empleados, {job['photos']} fotos, {job['fingerprints']} huellas{removed} (Fallidos: {job['failed']})")
    return on_finish


# ── Quién entra por una puerta ────────────────────────────────────────────────

class AccessRules(BaseModel):
    department_ids: List[int] = []
    allowed_ids: List[int] = []
    blocked_ids: List[int] = []
    # Sin enviarlos se conservan los guardados
    position_ids: Optional[List[int]] = None
    until: Optional[Dict[int, date]] = None  # último día de cada permiso individual


def _asked(db: Session, cfg: DeviceConfig, data: AccessRules) -> dict:
    saved = devices.get_rules(db, cfg)
    rules = {k: sorted(set(saved[k] if v is None else v)) for k, v in data.model_dump(exclude={"until"}).items()}
    until = saved["until"] if data.until is None else data.until
    return dict(rules, until={i: day for i, day in until.items() if i in rules["allowed_ids"]})


def _door(db: Session, device_id: int) -> DeviceConfig:
    cfg = _get(db, device_id)
    if not devices.is_access(cfg):
        raise HTTPException(status_code=400, detail="Esa terminal es de asistencia: registra a todo el personal")
    return cfg


def _access_result(db: Session, cfg: DeviceConfig, rules: dict) -> dict:
    """Quién entra con esos permisos y qué cambia frente a los guardados."""
    before, after = devices.allowed_ids(db, cfg), devices.allowed_ids(db, cfg, rules)
    names = {e.id: e.full_name for e in db.query(Employee).filter(Employee.id.in_(before ^ after))}
    return dict(
        **rules, people=devices.access_people(db, cfg, rules),
        added=sorted(names[i] for i in after - before), removed=sorted(names[i] for i in before - after),
        to_withdraw=[e.full_name for e in devices.to_withdraw(db, cfg, rules)],
    )


@router.get("/devices/{device_id}/access")
def get_access(device_id: int, db: Session = Depends(get_db), _=Depends(manage)):
    cfg = _door(db, device_id)
    return _access_result(db, cfg, devices.get_rules(db, cfg))


@router.post("/devices/{device_id}/access/preview")
def preview_access(device_id: int, data: AccessRules, db: Session = Depends(get_db), _=Depends(manage)):
    """Muestra quién entraría, sin guardar."""
    cfg = _door(db, device_id)
    return _access_result(db, cfg, _asked(db, cfg, data))


@router.put("/devices/{device_id}/access")
def save_access(device_id: int, data: AccessRules, db: Session = Depends(get_db), user=Depends(manage)):
    cfg = _door(db, device_id)
    rules = _asked(db, cfg, data)
    if set(rules["allowed_ids"]) & set(rules["blocked_ids"]):
        raise HTTPException(status_code=400, detail="Un empleado no puede tener permiso y bloqueo a la vez")
    if any(day < devices.today() for day in rules["until"].values()):
        raise HTTPException(status_code=400, detail="El último día de un permiso ya pasó. Elige otra fecha.")
    active = cfg.is_active is not False
    result = _access_result(db, cfg, rules)
    if active and not result["people"]:
        raise HTTPException(status_code=409, detail="No habría personal autorizado. Selecciona al menos un departamento o un empleado, o pausa la terminal.")

    db.query(DeviceAccessDepartment).filter_by(device_id=cfg.id).delete()
    db.query(DeviceAccessPerson).filter_by(device_id=cfg.id).delete()
    db.add_all(DeviceAccessDepartment(device_id=cfg.id, department_id=i) for i in rules["department_ids"])
    db.query(DeviceAccessPosition).filter_by(device_id=cfg.id).delete()
    db.add_all(DeviceAccessPosition(device_id=cfg.id, position_id=i) for i in rules["position_ids"])
    db.add_all(DeviceAccessPerson(device_id=cfg.id, employee_id=i, allowed=ok, until=rules["until"].get(i) if ok else None)
               for key, ok in (("allowed_ids", True), ("blocked_ids", False)) for i in rules[key])
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Un departamento, un cargo o un empleado ya no existe. Recarga la página.")

    def names(found):
        return ", ".join(found) if found else "ninguno"
    log_action(db, user.id, "UPDATE", "Device", str(cfg.id),
               f"Permisos de {devices.device_name(cfg)}: {len(result['people'])} empleados. Agregados: {names(result['added'])}. Retirados: {names(result['removed'])}. "
               f"Departamentos: {names([n for (n,) in db.query(Department.name).filter(Department.id.in_(rules['department_ids'])).order_by(Department.name)])}. "
               f"Cargos: {names([n for (n,) in db.query(Position.name).filter(Position.id.in_(rules['position_ids'])).order_by(Position.name)])}")
    if active and not devices.start_job(cfg.id, None, _log_send(cfg, user.id)):
        devices.request_full_job(cfg.id)
    return dict(result, applying=active)


@router.get("/devices/{device_id}/incomplete")
def get_incomplete(device_id: int, db: Session = Depends(get_db), _=Depends(manage)):
    """A quién le falta algo en el equipo, según la última revisión."""
    cfg = _get(db, device_id)
    return dict(devices.incomplete_people(db, cfg), copy_fingerprints=bool(cfg.copy_fingerprints))


@router.post("/devices/{device_id}/send")
def send_to_device(device_id: int, data: SendRequest, db: Session = Depends(get_db), user=Depends(manage)):
    """Envía en segundo plano solo lo que le falta al equipo: empleados, fotos y huellas."""
    cfg = _get(db, device_id)
    if not devices.start_job(device_id, data.employee_ids, _log_send(cfg, user.id), fingerprints=data.fingerprints):
        raise HTTPException(status_code=409, detail="Ya hay una sincronización en curso en esta terminal")
    return devices.job_status(device_id)


@router.get("/devices/{device_id}/send")
def send_status(device_id: int, _=Depends(manage)):
    return devices.job_status(device_id)


@router.post("/devices/{device_id}/send/stop")
def stop_send(device_id: int, _=Depends(manage)):
    devices.stop_job(device_id)
    return {"ok": True}


# ── Sincronización e historial ────────────────────────────────────────────────

class SyncHistoricRequest(BaseModel):
    start_date: str
    end_date: str


def _check_active(db: Session, device_id: Optional[int]):
    if device_id is not None and _get(db, device_id).is_active is False:
        raise HTTPException(status_code=409, detail="La terminal está en pausa. Actívala para descargar sus marcaciones.")


@router.post("/sync")
def manual_sync(device_id: Optional[int] = None, db: Session = Depends(get_db), _=Depends(sync_allowed)):
    """Descarga las marcas ahora: de un equipo o, sin indicarlo, de todos los activos."""
    _check_active(db, device_id)
    threading.Thread(target=sched.sync_job, args=(device_id,), daemon=True).start()
    return {"ok": True, "message": "Sincronización iniciada en segundo plano"}


@router.post("/sync-historic")
def historic_sync(req: SyncHistoricRequest, device_id: Optional[int] = None, db: Session = Depends(get_db), _=Depends(sync_allowed)):
    """Descarga las marcas de un rango de fechas."""
    _check_active(db, device_id)
    threading.Thread(target=sched.sync_historic_job, args=(req.start_date, req.end_date, device_id), daemon=True).start()
    return {"ok": True, "message": f"Sincronización histórica del {req.start_date} al {req.end_date} iniciada"}


@router.get("/logs", response_model=list[SyncLogOut])
def get_sync_logs(limit: int = 20, device_id: Optional[int] = None, db: Session = Depends(get_db), _=Depends(sync_allowed)):
    q = db.query(SyncLog)
    if device_id is not None:
        q = q.filter(_own_logs(db, device_id))
    return q.order_by(SyncLog.started_at.desc()).limit(limit).all()


# ── Control remoto ────────────────────────────────────────────────────────────

def _command(db: Session, device_id: Optional[int], user, action, audit: str, message: str, error: str) -> dict:
    cfg = _get(db, device_id)
    try:
        with devices.connect(cfg) as client:
            details = action(client)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{error}: {e}")
    log_action(db, user.id, "DEVICE_CONTROL", "Device", str(cfg.id), f"{audit} ({devices.device_name(cfg)})")
    return {"ok": True, "message": message, "details": details}


@router.post("/reboot")
def reboot_device(device_id: Optional[int] = None, db: Session = Depends(get_db), user=Depends(manage)):
    return _command(db, device_id, user, lambda c: c.reboot_device(), "Reinicio remoto de la terminal",
                    "Comando de reinicio enviado correctamente.", "No se pudo reiniciar la terminal")


@router.post("/open-door")
def open_door(device_id: Optional[int] = None, db: Session = Depends(get_db), user=Depends(move_door)):
    return _command(db, device_id, user, lambda c: c.open_door(), "Apertura remota de puerta",
                    "Comando de apertura enviado correctamente.", "No se pudo abrir la puerta")


@router.post("/close-door")
def close_door(device_id: Optional[int] = None, db: Session = Depends(get_db), user=Depends(move_door)):
    return _command(db, device_id, user, lambda c: c.close_door(), "Cierre remoto de puerta",
                    "Comando de cierre enviado correctamente.", "No se pudo cerrar la puerta")


@router.post("/sync-time")
def sync_device_time(device_id: Optional[int] = None, db: Session = Depends(get_db), user=Depends(manage)):
    return _command(db, device_id, user, lambda c: c.sync_time(), "Sincronización forzada de hora",
                    "Hora sincronizada con éxito.", "No se pudo sincronizar la hora")


@router.get("/security")
def get_security_settings(device_id: Optional[int] = None, db: Session = Depends(get_db), _=Depends(sync_allowed)):
    cfg = _get(db, device_id)
    fallback = {"mode": "faceOrCard", "voice_prompt": True, "volume": 50, "offline": True}
    if not cfg.is_online:
        return fallback
    try:
        with devices.connect(cfg) as client:
            mode, voice = client.get_verify_mode(), client.get_voice_prompt()
        return {"mode": mode, "voice_prompt": voice, "volume": 50 if voice else 0, "offline": False}
    except Exception as e:
        return {**fallback, "error": str(e)}


@router.post("/security/verify-mode")
def set_verify_mode(payload: dict, device_id: Optional[int] = None, db: Session = Depends(get_db), user=Depends(manage)):
    mode = payload.get("mode", "faceOnly")
    return _command(db, device_id, user, lambda c: c.set_verify_mode(mode), f"Modo de verificación cambiado a {mode}",
                    f"Modo de verificación cambiado a {mode} exitosamente.", "No se pudo cambiar el método de autenticación")


@router.post("/security/volume")
def set_volume(payload: dict, device_id: Optional[int] = None, db: Session = Depends(get_db), user=Depends(manage)):
    volume = payload.get("volume", 50)
    state = "activados" if volume > 0 else "silenciados"
    return _command(db, device_id, user, lambda c: c.set_voice_prompt(volume > 0), f"Avisos de voz {state}",
                    f"Avisos de voz {state} con éxito.", "No se pudieron configurar los avisos de voz")
