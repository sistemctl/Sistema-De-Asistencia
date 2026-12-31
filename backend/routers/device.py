"""Router de los biométricos: equipos, estado, conexión, sincronización, historial y control remoto.

Las rutas aceptan `device_id`; sin él se usa el equipo principal.
"""
import ipaddress
import threading
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from backend.auth import get_current_user, check_permission, check_permission_or
from backend.database import get_db
from backend.models import AttendanceRecord, DeviceConfig, SyncLog
from backend.schemas import DeviceConfigOut, DeviceConfigUpdate, DeviceStatusOut, SyncLogOut
from backend.services import devices, scheduler as sched
from backend.services.audit import log_action
from backend.utils import get_local_now

router = APIRouter(prefix="/api/device", tags=["device"])
manage = check_permission("perm_manage_device")
sync_allowed = check_permission_or("perm_manage_device", "perm_sync_device")


def _get(db: Session, device_id: Optional[int]) -> DeviceConfig:
    cfg = devices.get_device(db, device_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="Ese biométrico no existe" if device_id else "No hay configuración de dispositivo")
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
        is_online=bool(cfg.is_online),
        ip_address=cfg.ip_address,
        last_check=cfg.last_check,
        last_successful_sync=cfg.last_successful_sync,
        total_events_synced=cfg.total_events_synced or 0,
        is_mock_mode=not cfg.is_online,
        devices=[dict(id=d.id, name=devices.device_name(d), is_active=d.is_active is not False, is_online=bool(d.is_online))
                 for d in devices.all_devices(db)],
    )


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
def check_connection(device_id: Optional[int] = None, db: Session = Depends(get_db), _=Depends(get_current_user)):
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


def _check_address(db: Session, ip: str, port: int, own_id: int = None):
    for d in devices.all_devices(db):
        if d.id != own_id and d.ip_address == ip and d.port == port:
            raise HTTPException(status_code=409, detail=f"Esa dirección ya es de {devices.device_name(d)}")


def _inspect(db: Session, cfg) -> dict:
    try:
        return devices.inspect_device(db, cfg)
    except devices.DeviceError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"El equipo respondió, pero no se pudo leer: {e}")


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
    log_action(db, user.id, "CREATE", "Device", str(cfg.id), f"Agregado {devices.device_name(cfg)} ({cfg.ip_address}), en pausa")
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
        return {"ok": True, "message": "El equipo ya estaba activo"}
    report = _inspect(db, cfg)
    if report["conflicts"]:
        c = report["conflicts"][0]
        raise HTTPException(status_code=409, detail=(
            f"{len(report['conflicts'])} números del equipo pertenecen a otra persona. Por ejemplo, el {c['code']} es "
            f"{c['device_name']} en el equipo y {c['employee_name']} en el sistema. Corrígelo en el equipo antes de activarlo."))
    try:
        with devices.connect(cfg) as client:
            client.sync_time()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No se activó: la hora del equipo está mal y no se pudo ajustar ({e})")

    devices.register_present(db, cfg, report["matched_ids"])
    if not cfg.sync_from:
        cfg.sync_from = _now()  # Las marcas anteriores del equipo no se traen
    cfg.is_active = True
    cfg.is_online = True
    db.commit()
    log_action(db, user.id, "UPDATE", "Device", str(cfg.id), f"{devices.device_name(cfg)} activado")
    return {"ok": True, "message": "Equipo activado", "missing": report["missing"]}


@router.post("/devices/{device_id}/pause")
def pause_device(device_id: int, db: Session = Depends(get_db), user=Depends(manage)):
    cfg = _get(db, device_id)
    if [d.id for d in devices.active_devices(db)] == [cfg.id]:
        raise HTTPException(status_code=409, detail="Es el único equipo activo. Activa otro antes de pausarlo.")
    cfg.is_active = False
    db.commit()
    log_action(db, user.id, "UPDATE", "Device", str(cfg.id), f"{devices.device_name(cfg)} en pausa")
    return {"ok": True}


@router.delete("/devices/{device_id}", status_code=204)
def delete_device(device_id: int, db: Session = Depends(get_db), user=Depends(manage)):
    cfg = _get(db, device_id)
    if cfg.id == devices.get_device(db).id:
        raise HTTPException(status_code=409, detail="El equipo principal no se puede quitar")
    if cfg.is_active is not False:
        raise HTTPException(status_code=409, detail="Pausa el equipo antes de quitarlo")
    if db.query(AttendanceRecord.id).filter(AttendanceRecord.device_id == cfg.id).first():
        raise HTTPException(status_code=409, detail="Este equipo ya tiene marcas guardadas. Déjalo en pausa.")
    if devices.job_status(cfg.id)["status"] == "running":
        raise HTTPException(status_code=409, detail="Hay un envío en curso en este equipo")
    name = devices.device_name(cfg)
    db.delete(cfg)
    db.commit()
    log_action(db, user.id, "DELETE", "Device", str(device_id), f"Quitado {name}")


@router.post("/devices/{device_id}/send")
def send_to_device(device_id: int, data: SendRequest, db: Session = Depends(get_db), user=Depends(manage)):
    """Envía en segundo plano solo lo que le falta al equipo: empleados, fotos y huellas."""
    cfg = _get(db, device_id)
    name, user_id = devices.device_name(cfg), user.id

    def on_finish(job_db, job):
        log_action(job_db, user_id, "SYNC", "Device", str(device_id),
                   f"Envío a {name}: {job['users']} empleados, {job['photos']} fotos, {job['fingerprints']} huellas (Fallidos: {job['failed']})")

    if not devices.start_job(device_id, data.employee_ids, on_finish):
        raise HTTPException(status_code=409, detail="Ya hay un envío en curso en este equipo")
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
        raise HTTPException(status_code=409, detail="El equipo está en pausa. Actívalo para descargar sus marcas.")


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
def get_sync_logs(limit: int = 20, device_id: Optional[int] = None, db: Session = Depends(get_db), _=Depends(get_current_user)):
    q = db.query(SyncLog)
    if device_id is not None:
        # Los registros anteriores a tener varios equipos no dicen cuál: son del principal
        own = SyncLog.device_id == device_id
        q = q.filter(own | SyncLog.device_id.is_(None) if device_id == _get(db, None).id else own)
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
    return _command(db, device_id, user, lambda c: c.reboot_device(), "Reinicio remoto del dispositivo",
                    "Comando de reinicio enviado correctamente.", "Error reiniciando")


@router.post("/open-door")
def open_door(device_id: Optional[int] = None, db: Session = Depends(get_db), user=Depends(manage)):
    return _command(db, device_id, user, lambda c: c.open_door(), "Apertura remota de puerta",
                    "Comando de apertura enviado correctamente.", "Error abriendo puerta")


@router.post("/close-door")
def close_door(device_id: Optional[int] = None, db: Session = Depends(get_db), user=Depends(manage)):
    return _command(db, device_id, user, lambda c: c.close_door(), "Cierre remoto de puerta",
                    "Comando de cierre enviado correctamente.", "Error cerrando puerta")


@router.post("/sync-time")
def sync_device_time(device_id: Optional[int] = None, db: Session = Depends(get_db), user=Depends(manage)):
    return _command(db, device_id, user, lambda c: c.sync_time(), "Sincronización forzada de hora",
                    "Hora sincronizada con éxito.", "Error sincronizando hora")


@router.get("/security")
def get_security_settings(device_id: Optional[int] = None, db: Session = Depends(get_db), _=Depends(get_current_user)):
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
                    f"Modo de verificación cambiado a {mode} exitosamente.", "Error configurando nivel de verificación")


@router.post("/security/volume")
def set_volume(payload: dict, device_id: Optional[int] = None, db: Session = Depends(get_db), user=Depends(manage)):
    volume = payload.get("volume", 50)
    state = "activados" if volume > 0 else "silenciados"
    return _command(db, device_id, user, lambda c: c.set_voice_prompt(volume > 0), f"Avisos de voz {state}",
                    f"Avisos de voz {state} con éxito.", "Error al configurar avisos de voz")
