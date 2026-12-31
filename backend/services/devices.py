"""Uno o varios biométricos: conexión, revisión y envío de empleados.

El equipo principal es el primero que se registró. Los pausados conservan su
configuración, pero no descargan marcas ni reciben cambios automáticos.
"""
import logging
import re
import threading
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime

import requests
from requests.auth import HTTPDigestAuth
from sqlalchemy.orm import Session

from backend.config import UPLOADS_DIR
from backend.models import DeviceConfig, DevicePendingDeletion, Employee, EmployeeDeviceSync
from backend.services.hikvision import HikvisionClient

logger = logging.getLogger(__name__)

MAX_CLOCK_DRIFT = 120  # segundos


class DeviceError(Exception):
    """Problema con el equipo, con un mensaje listo para mostrar."""


# ── Equipos ───────────────────────────────────────────────────────────────────

def all_devices(db: Session) -> list[DeviceConfig]:
    return db.query(DeviceConfig).order_by(DeviceConfig.id).all()


def active_devices(db: Session) -> list[DeviceConfig]:
    return [d for d in all_devices(db) if d.is_active is not False]


def get_device(db: Session, device_id: int = None) -> DeviceConfig | None:
    """El equipo indicado o, sin indicarlo, el principal."""
    if device_id is None:
        return db.query(DeviceConfig).order_by(DeviceConfig.id).first()
    return db.query(DeviceConfig).filter(DeviceConfig.id == device_id).first()


def device_name(cfg: DeviceConfig) -> str:
    return cfg.name or f"Biométrico {cfg.id}"


def names_if_several(db: Session) -> dict:
    """Nombre de cada equipo para mostrarlo en las marcas; vacío si solo hay uno."""
    found = all_devices(db)
    return {d.id: device_name(d) for d in found} if len(found) > 1 else {}


@contextmanager
def connect(cfg):
    client = HikvisionClient(cfg.ip_address, cfg.port, cfg.username, cfg.password)
    try:
        yield client
    finally:
        client.close()


# ── Empleados en los equipos ──────────────────────────────────────────────────

def device_code(emp: Employee) -> str:
    return emp.device_user_id or emp.employee_code


def _row(db: Session, emp_id: int, device_id: int, create=False) -> EmployeeDeviceSync | None:
    row = db.query(EmployeeDeviceSync).filter_by(employee_id=emp_id, device_id=device_id).first()
    if not row and create:
        row = EmployeeDeviceSync(employee_id=emp_id, device_id=device_id, synced=False)
        db.add(row)
    return row


def refresh_flag(db: Session, emp: Employee):
    """Resume en el empleado si está al día en los equipos activos."""
    db.flush()
    active = [d.id for d in active_devices(db)]
    states = [s for (s,) in db.query(EmployeeDeviceSync.synced).filter(
        EmployeeDeviceSync.employee_id == emp.id, EmployeeDeviceSync.device_id.in_(active))]
    emp.synced_to_device = bool(states) and all(states)


def mark(db: Session, emp: Employee, cfg: DeviceConfig, synced: bool, error: str = None):
    row = _row(db, emp.id, cfg.id, create=True)
    row.synced, row.last_error, row.updated_at = synced, error, datetime.now()
    refresh_flag(db, emp)


def photo_file(emp: Employee):
    path = UPLOADS_DIR.parent / emp.photo_path if emp.photo_path else None
    return path if path and path.exists() else None


def push_employee(db: Session, client, cfg: DeviceConfig, emp: Employee, photo=False) -> str | None:
    """Registra o actualiza al empleado en un equipo. Devuelve el error de la foto, si lo hubo."""
    code = device_code(emp)
    client.create_user(code, emp.full_name, emp.card_number, long_term=emp.is_active)
    emp.device_user_id = code
    photo_error = None
    path = photo_file(emp) if photo else None
    if path:
        try:
            client.upload_face_photo(code, path.read_bytes())
        except Exception as e:
            photo_error = str(e)
            logger.error(f"Foto de {emp.employee_code} rechazada por {device_name(cfg)}: {e}")
    # Si estaba pendiente de borrarse (se eliminó y se volvió a crear), ya no debe borrarse
    db.query(DevicePendingDeletion).filter_by(device_id=cfg.id, device_user_id=code).delete()
    mark(db, emp, cfg, True, photo_error)
    db.commit()
    return photo_error


def push_to_active(db: Session, employees: list[Employee], photo=False, pause: float = 0) -> list[dict]:
    """Envía a todos los equipos activos. Lo que no llega queda pendiente y se reintenta solo."""
    results = []
    for cfg in active_devices(db):
        with connect(cfg) as client:
            online = client.check_online()
            for emp in employees:
                result = dict(employee_id=emp.id, device_id=cfg.id, device=device_name(cfg), online=online, ok=False, error=None, photo_error=None)
                try:
                    if online:
                        # La primera vez que llega a un equipo va también su foto
                        first = _row(db, emp.id, cfg.id) is None
                        result["photo_error"] = push_employee(db, client, cfg, emp, photo or first)
                        result["ok"] = True
                    else:
                        result["error"] = "Sin conexión"
                        mark(db, emp, cfg, False)
                        db.commit()
                except Exception as e:
                    db.rollback()
                    result["error"] = str(e)
                    logger.error(f"No se pudo enviar {emp.employee_code} a {device_name(cfg)}: {e}")
                    mark(db, emp, cfg, False, str(e))
                    db.commit()
                results.append(result)
                if pause and online:
                    time.sleep(pause)
    # Los equipos en pausa reciben el cambio cuando se activen. A quien no esté en ellos se lo envía «Completar»
    for cfg in all_devices(db):
        if cfg.is_active is False:
            for emp in employees:
                if _row(db, emp.id, cfg.id):
                    mark(db, emp, cfg, False)
    db.commit()
    return results


def remove_from_devices(db: Session, employees: list[Employee]):
    """Borra a los empleados de todos los equipos. Si uno no responde, queda pendiente para cuando vuelva."""
    for cfg in all_devices(db):
        with connect(cfg) as client:
            online = client.check_online()
            for emp in employees:
                code = device_code(emp)
                try:
                    if not online:
                        raise DeviceError("sin conexión")
                    client.delete_user(code)
                except Exception as e:
                    logger.warning(f"{emp.employee_code} queda pendiente de borrar en {device_name(cfg)}: {e}")
                    if not db.query(DevicePendingDeletion).filter_by(device_id=cfg.id, device_user_id=code).first():
                        db.add(DevicePendingDeletion(device_id=cfg.id, device_user_id=code))
                        db.flush()


def process_pending_deletions(db: Session, client, cfg: DeviceConfig):
    for row in db.query(DevicePendingDeletion).filter_by(device_id=cfg.id).all():
        code = row.device_user_id
        exists = db.query(Employee.id).filter((Employee.device_user_id == code) | (Employee.employee_code == code)).first()
        try:
            if not exists:
                client.delete_user(code)
            db.delete(row)
            db.commit()
        except Exception as e:
            db.rollback()
            logger.error(f"No se pudo borrar {code} de {device_name(cfg)}: {e}")


def employee_devices(db: Session, emp_id: int) -> list[dict]:
    rows = {r.device_id: r for r in db.query(EmployeeDeviceSync).filter_by(employee_id=emp_id)}
    return [dict(id=d.id, name=device_name(d), is_active=d.is_active is not False,
                 synced=bool(rows.get(d.id) and rows[d.id].synced), error=rows[d.id].last_error if d.id in rows else None)
            for d in all_devices(db)]


# ── Revisión de un equipo ─────────────────────────────────────────────────────

def _words(name: str) -> set:
    return set(re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()))


def same_person(a: str, b: str) -> bool:
    a, b = _words(a), _words(b)
    return len(a & b) >= min(2, len(a), len(b)) and bool(a & b)


def _find(data, key):
    if isinstance(data, dict):
        if key in data:
            return data[key]
        data = list(data.values())
    if isinstance(data, list):
        return next((v for v in (_find(x, key) for x in data) if v is not None), None)
    return None


def check_access(cfg):
    """Comprueba dirección y contraseña con un solo intento: insistir puede bloquear el equipo."""
    try:
        r = requests.get(f"http://{cfg.ip_address}:{cfg.port}/ISAPI/System/deviceInfo",
                         auth=HTTPDigestAuth(cfg.username, cfg.password), timeout=8)
    except requests.RequestException:
        raise DeviceError("No hay respuesta en esa dirección. Revisa la IP y que el equipo esté encendido y en la red.")
    if r.status_code in (401, 403):
        raise DeviceError("El equipo rechazó el usuario o la contraseña. Verifícalos antes de repetir: varios intentos fallidos lo bloquean.")
    if not r.ok or b"DeviceInfo" not in r.content:
        raise DeviceError("En esa dirección responde algo que no es un biométrico Hikvision compatible.")


def inspect_device(db: Session, cfg) -> dict:
    """Lee el equipo sin cambiar nada y compara sus usuarios con los empleados."""
    check_access(cfg)
    with connect(cfg) as client:
        info = client.get_device_info().get("DeviceInfo", {})
        users = client.search_users()
        try:
            clock, drift = client.get_clock(), client.clock_drift()
        except Exception as e:
            logger.warning(f"No se pudo leer la hora de {cfg.ip_address}: {e}")
            clock = drift = None
        capacity = client.user_capacity()

    employees = {device_code(e): e for e in db.query(Employee)}
    # Quien ya se confirmó en este equipo no se compara otra vez: pudo cambiar de nombre
    known = {i for (i,) in db.query(EmployeeDeviceSync.employee_id).filter_by(device_id=getattr(cfg, "id", None))}
    matched, conflicts, unknown = [], [], []
    for u in users:
        code, emp = str(u.get("employeeNo")), employees.get(str(u.get("employeeNo")))
        if not emp:
            unknown.append(dict(code=code, name=u.get("name")))
        elif emp.id in known or same_person(u.get("name"), emp.full_name):
            matched.append(emp.id)
        else:
            conflicts.append(dict(code=code, device_name=u.get("name"), employee_name=emp.full_name))
    present = {str(u.get("employeeNo")): u for u in users}
    active = [e for e in employees.values() if e.is_active]
    return dict(
        model=info.get("model"), firmware=info.get("firmwareVersion"), serial=info.get("serialNumber"),
        capacity=capacity, users=len(users), faces=sum(1 for u in users if u.get("numOfFace")),
        fingerprints=sum(1 for u in users if u.get("numOfFP")),
        clock=clock.isoformat() if clock else None, clock_ok=drift is not None and abs(drift) <= MAX_CLOCK_DRIFT,
        matched=len(matched), matched_ids=matched, conflicts=conflicts, unknown=unknown,
        missing=sum(1 for e in active if device_code(e) not in present),
        missing_faces=sum(1 for e in active if e.photo_path and device_code(e) in present and not present[device_code(e)].get("numOfFace")),
        employees=len(active),
    )


def register_present(db: Session, cfg: DeviceConfig, employee_ids: list[int]):
    """Anota los empleados que ya estaban en el equipo, para no enviarlos otra vez."""
    known = {i for (i,) in db.query(EmployeeDeviceSync.employee_id).filter_by(device_id=cfg.id)}
    db.add_all(EmployeeDeviceSync(employee_id=i, device_id=cfg.id, synced=True) for i in employee_ids if i not in known)
    db.commit()


# ── Completar un equipo en segundo plano ──────────────────────────────────────

_jobs: dict[int, dict] = {}
_jobs_lock = threading.Lock()


def job_status(device_id: int) -> dict:
    job = _jobs.get(device_id)
    return {k: v for k, v in job.items() if k != "stop"} if job else dict(status="idle")


def stop_job(device_id: int):
    if device_id in _jobs:
        _jobs[device_id]["stop"] = True


def start_job(device_id: int, employee_ids: list[int] = None, on_finish=None) -> bool:
    with _jobs_lock:
        if _jobs.get(device_id, {}).get("status") == "running":
            return False
        _jobs[device_id] = dict(status="running", step="Leyendo el equipo…", total=0, done=0, users=0, photos=0,
                                fingerprints=0, failed=0, errors=[], stop=False)
    threading.Thread(target=run_job, args=(device_id, employee_ids, on_finish), daemon=True).start()
    return True


def run_job(device_id: int, employee_ids: list[int] = None, on_finish=None):
    """Envía al equipo solo lo que le falta: empleados, tarjetas, fotos y huellas."""
    from backend.database import SessionLocal

    job, db = _jobs[device_id], SessionLocal()
    sources = []
    try:
        cfg = get_device(db, device_id)
        with connect(cfg) as client:
            if not client.check_online():
                raise DeviceError("El equipo no responde.")
            present = {str(u.get("employeeNo")): u for u in client.search_users()}

            # Huellas: el sistema no las guarda, se copian de los otros equipos
            for other in active_devices(db):
                if other.id == cfg.id:
                    continue
                source = HikvisionClient(other.ip_address, other.port, other.username, other.password)
                sources.append((source, set()))
                try:
                    if source.check_online():
                        sources[-1][1].update(str(u.get("employeeNo")) for u in source.search_users() if u.get("numOfFP"))
                except Exception as e:
                    logger.warning(f"No se pudieron leer las huellas de {device_name(other)}: {e}")

            query = db.query(Employee).filter(Employee.is_active == True)  # noqa: E712
            if employee_ids:
                query = query.filter(Employee.id.in_(employee_ids))
            plan = []
            for emp in query.order_by(Employee.id):
                code, user, row = device_code(emp), present.get(device_code(emp)), _row(db, emp.id, cfg.id)
                if user and not row and not same_person(user.get("name"), emp.full_name):
                    job["failed"] += 1
                    job["errors"].append(f"{emp.full_name}: el número {code} pertenece a otra persona en el equipo")
                    continue
                data = not user or bool(emp.card_number and not user.get("numOfCard")) or bool(row and not row.synced)
                face = bool(photo_file(emp)) and (not (user and user.get("numOfFace")) or bool(row and not row.synced))
                finger = next((s for s, codes in sources if code in codes), None) if not (user and user.get("numOfFP")) else None
                if data or face or finger:
                    plan.append((emp.id, data, face, finger))
                elif not row:
                    mark(db, emp, cfg, True)
            db.commit()

            job.update(total=len(plan), step="Enviando…")
            streak = 0
            for emp_id, data, face, finger in plan:
                if job["stop"]:
                    break
                emp = db.get(Employee, emp_id)
                if not emp:
                    continue
                problems = []
                try:
                    if data:
                        photo_error = push_employee(db, client, cfg, emp, photo=face)
                        job["users"] += 1
                    elif face:
                        photo_error = None
                        try:
                            client.upload_face_photo(device_code(emp), photo_file(emp).read_bytes())
                        except Exception as e:
                            photo_error = str(e)
                        mark(db, emp, cfg, True, photo_error)
                        db.commit()
                    else:
                        photo_error = None
                    if face:
                        if photo_error:
                            problems.append(photo_error)
                        else:
                            job["photos"] += 1
                    if finger:
                        job["fingerprints"] += copy_fingerprints(finger, client, device_code(emp))
                    streak = 0
                except Exception as e:
                    db.rollback()
                    problems.append(str(e))
                    streak += 1
                if problems:
                    job["failed"] += 1
                    job["errors"].append(f"{emp.full_name}: {'; '.join(problems)}")
                job["done"] += 1
                if streak >= 5:
                    raise DeviceError("El equipo rechazó cinco envíos seguidos. Revisa la conexión y vuelve a intentarlo.")
                time.sleep(0.2)  # Espaciar las peticiones: el equipo se protege si llegan muy seguidas
        job.update(status="stopped" if job["stop"] and job["done"] < job["total"] else "done", step="")
    except Exception as e:
        db.rollback()
        logger.error(f"Error al completar el equipo {device_id}: {e}")
        job.update(status="error", step="", message=str(e))
    finally:
        for source, _ in sources:
            source.close()
        try:
            if on_finish:
                on_finish(db, job)
        except Exception as e:
            logger.error(f"No se pudo registrar el resultado del envío: {e}")
        db.close()


def copy_fingerprints(source, target, code: str) -> int:
    """Copia las huellas que el equipo de destino no tenga. Devuelve cuántas copió."""
    existing = {int(f["fingerPrintID"]) for f in target.get_fingerprints(code)}
    copied = 0
    for f in source.get_fingerprints(code):
        if int(f["fingerPrintID"]) not in existing:
            target.set_fingerprint(code, int(f["fingerPrintID"]), f["fingerData"])
            copied += 1
    return copied
