"""Uno o varios biométricos: conexión, revisión y envío de empleados.

El equipo principal es el primero que se registró. Los pausados conservan su
configuración, pero no descargan marcas ni reciben cambios automáticos.

En los de asistencia marca todo el personal activo, menos a quien se le quite ese equipo en su ficha.
Los de solo acceso abren una puerta: guardan únicamente a las personas autorizadas y sus lecturas no cuentan
para la asistencia. En los dos casos `allowed_ids` decide quién puede pasar. A un activo sin permiso se lo retira
de la puerta; en asistencia, y a un inactivo en cualquier equipo, se lo bloquea sin borrar su rostro ni sus huellas.
"""
import logging
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime

import requests
from requests.auth import HTTPDigestAuth
from sqlalchemy.orm import Session

from backend.config import UPLOADS_DIR
from backend.models import (
    DeviceAccessDepartment, DeviceAccessPerson, DeviceAccessPosition, DeviceConfig, DeviceFingerDeletion, DevicePendingDeletion, Employee, EmployeeDeviceSync,
)
from backend.services.audit import log_action
from backend.services.hikvision import HikvisionClient
from backend.utils import get_local_now

logger = logging.getLogger(__name__)

MAX_CLOCK_DRIFT = 120  # segundos
TO_REMOVE = "Pendiente de quitar"
TO_BLOCK = "Pendiente de bloquear"
RETRY_AFTER = 30 * 60  # segundos antes de repetir solo un envío que no se logró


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
    return cfg.name or f"Terminal {cfg.id}"


def names_if_several(db: Session) -> dict:
    """Nombre de cada equipo para mostrarlo en las marcas; vacío si solo hay uno."""
    found = [d for d in all_devices(db) if not is_access(d)]
    return {d.id: device_name(d) for d in found} if len(found) > 1 else {}


@contextmanager
def connect(cfg):
    client = HikvisionClient(cfg.ip_address, cfg.port, cfg.username, cfg.password)
    try:
        yield client
    finally:
        client.close()


# ── Quién va en cada equipo ───────────────────────────────────────────────────

def is_access(cfg) -> bool:
    return getattr(cfg, "purpose", None) == "access"


def today() -> date:
    return get_local_now().date()


def _ended(row: DeviceAccessPerson | None) -> bool:
    """Un permiso vale hasta el final de su último día."""
    return bool(row and row.until and row.until < today())


def get_rules(db: Session, cfg: DeviceConfig) -> dict:
    """Permisos vigentes. Los que terminaron no cuentan, aunque todavía no se hayan borrado."""
    people = [p for p in db.query(DeviceAccessPerson).filter_by(device_id=cfg.id) if not _ended(p)]
    return dict(
        department_ids=sorted(i for (i,) in db.query(DeviceAccessDepartment.department_id).filter_by(device_id=cfg.id)),
        position_ids=sorted(i for (i,) in db.query(DeviceAccessPosition.position_id).filter_by(device_id=cfg.id)),
        until={p.employee_id: p.until for p in people if p.allowed and p.until},
        allowed_ids=sorted(p.employee_id for p in people if p.allowed),
        blocked_ids=sorted(p.employee_id for p in people if not p.allowed),
    )


def allowed_ids(db: Session, cfg: DeviceConfig, rules: dict = None) -> set:
    """Empleados que pueden pasar por un equipo: los activos que marcan en él o, en una puerta, los autorizados."""
    active = db.query(Employee.id).filter(Employee.is_active == True)  # noqa: E712
    if not is_access(cfg):
        return {i for (i,) in active} - {i for (i,) in db.query(DeviceAccessPerson.employee_id).filter_by(device_id=getattr(cfg, "id", None), allowed=False)}
    rules = rules or get_rules(db, cfg)
    granted = {i for (i,) in active.filter(
        Employee.department_id.in_(rules["department_ids"]) | Employee.position_id.in_(rules["position_ids"]) | Employee.id.in_(rules["allowed_ids"]))}
    return granted - set(rules["blocked_ids"])


def _reason(emp: Employee, rules: dict) -> str:
    return ("Permiso individual" if emp.id in rules["allowed_ids"] else "Por su cargo" if emp.position_id in rules["position_ids"] and emp.department_id not in rules["department_ids"]
            else "Por su departamento")


def _drop_ended(db: Session, cfg: DeviceConfig):
    """Borra los permisos que terminaron y lo deja en la auditoría."""
    for row in db.query(DeviceAccessPerson).filter(DeviceAccessPerson.device_id == cfg.id, DeviceAccessPerson.until < today()).all():
        emp = db.get(Employee, row.employee_id)
        text = f"Terminó el permiso de {emp.employee_code} ({emp.full_name}) en {device_name(cfg)}: era hasta el {row.until:%d/%m/%Y}"
        db.delete(row)
        db.commit()
        log_action(db, None, "UPDATE", "Device", str(cfg.id), text)


def is_allowed(db: Session, cfg: DeviceConfig, emp: Employee) -> bool:
    if not emp.is_active:
        return False
    if is_access(cfg):
        return emp.id in allowed_ids(db, cfg)
    return not db.query(DeviceAccessPerson.id).filter_by(device_id=cfg.id, employee_id=emp.id, allowed=False).first()


def _pending_text(cfg: DeviceConfig, emp: Employee) -> str:
    return TO_REMOVE if emp.is_active and is_access(cfg) else TO_BLOCK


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


def push_employee(db: Session, client, cfg: DeviceConfig, emp: Employee, photo=False, previous: bytes = None) -> str | None:
    """Registra o actualiza al empleado en un equipo. Devuelve el error de la foto, si lo hubo.

    `previous` es la foto que tenía: vuelve al equipo si este no acepta la nueva."""
    if not is_allowed(db, cfg, emp):
        raise DeviceError(f"{emp.full_name} no {'tiene permiso para' if is_access(cfg) else 'marca en'} {device_name(cfg)}" if emp.is_active else f"{emp.full_name} está inactivo")
    code = device_code(emp)
    client.create_user(code, emp.full_name, emp.card_number)
    emp.device_user_id = code
    photo_error = None
    path = photo_file(emp) if photo else None
    if path:
        try:
            client.upload_face_photo(code, path.read_bytes(), previous)
        except Exception as e:
            photo_error = str(e)
            logger.error(f"Foto de {emp.employee_code} rechazada por {device_name(cfg)}: {e}")
    # Si estaba pendiente de borrarse (se eliminó y se volvió a crear), ya no debe borrarse
    db.query(DevicePendingDeletion).filter_by(device_id=cfg.id, device_user_id=code).delete()
    mark(db, emp, cfg, True, photo_error)
    row = _row(db, emp.id, cfg.id)
    row.blocked, row.in_device = False, True
    if path and not photo_error:
        row.has_face = True
    db.commit()
    return photo_error


def push_to_active(db: Session, employees: list[Employee], photo=False, pause: float = 0, previous: bytes = None) -> list[dict]:
    """Envía a todos los equipos activos. Lo que no llega queda pendiente y se reintenta solo."""
    results = []
    for cfg in active_devices(db):
        if is_access(cfg):
            results += _apply_to_device(db, cfg, employees, photo, previous)
            continue
        allowed = allowed_ids(db, cfg)
        with connect(cfg) as client:
            online = client.check_online()
            for emp in employees:
                result = dict(employee_id=emp.id, device_id=cfg.id, device=device_name(cfg), online=online, ok=False, error=None, photo_error=None)
                if emp.id not in allowed:
                    # Está inactivo o no marca aquí: si está en el equipo, se bloquea
                    if _row(db, emp.id, cfg.id):
                        result["ok"] = _shut_out(db, client if online else None, cfg, emp)
                        result["error"] = None if result["ok"] else TO_BLOCK
                        results.append(result)
                    continue
                try:
                    if online:
                        # La primera vez que llega a un equipo va también su foto. Al reactivarlo también: pudo cambiar
                        row = _row(db, emp.id, cfg.id)
                        first = row is None or row.blocked
                        result["photo_error"] = push_employee(db, client, cfg, emp, photo or first, previous)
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
            allowed = allowed_ids(db, cfg)
            for emp in employees:
                _mark_paused(db, cfg, emp, emp.id in allowed)
    db.commit()
    return results


def _apply_to_device(db: Session, cfg: DeviceConfig, employees: list[Employee], photo: bool, previous: bytes = None) -> list[dict]:
    """Aplica los permisos en un equipo: actualiza a quienes ya están, agrega a los nuevos y le impide el paso a quien lo perdió."""
    allowed = allowed_ids(db, cfg)
    known = {r.employee_id: r.blocked for r in db.query(EmployeeDeviceSync).filter_by(device_id=cfg.id)}
    affected = [e for e in employees if e.id in allowed or e.id in known]
    if not affected:
        return []
    # Los nuevos van en segundo plano, porque también se copian sus huellas de los demás equipos
    busy = job_status(cfg.id)["status"] == "running"
    later = [e.id for e in affected if e.id in allowed and (busy or e.id not in known)]
    results = []
    with connect(cfg) as client:
        online = client.check_online()
        for emp in affected:
            if emp.id in later:
                continue
            result = dict(employee_id=emp.id, device_id=cfg.id, device=device_name(cfg), online=online, ok=False, error=None, photo_error=None)
            if emp.id not in allowed:
                result["ok"] = _shut_out(db, client if online else None, cfg, emp)
                result["error"] = None if result["ok"] else _pending_text(cfg, emp)
            else:
                try:
                    if not online:
                        raise DeviceError("Sin conexión")
                    result["photo_error"] = push_employee(db, client, cfg, emp, photo or known[emp.id], previous)
                    result["ok"] = True
                except Exception as e:
                    db.rollback()
                    result["error"] = str(e)
                    mark(db, emp, cfg, False, str(e) if online else None)
                    db.commit()
                    _auto_tried.pop((cfg.id, emp.id), None)
            results.append(result)
    if later and online:
        request_job(cfg.id, later)
    elif later and not is_access(cfg):
        for emp in affected:
            if emp.id in later:
                mark(db, emp, cfg, False)  # A las puertas las completa enforce_access
        db.commit()
    return results


def _mark_paused(db: Session, cfg: DeviceConfig, emp: Employee, allowed: bool):
    """Deja el cambio pendiente en un equipo en pausa donde esa persona ya está. A quien no esté se lo envía «Completar»."""
    row = _row(db, emp.id, cfg.id)
    if row and (allowed or not row.blocked):
        mark(db, emp, cfg, False, None if allowed else _pending_text(cfg, emp))


def _shut_out(db: Session, client, cfg: DeviceConfig, emp: Employee) -> bool:
    """Impide el paso a quien no debe pasar: de una puerta se retira al activo sin permiso; en los demás casos se bloquea."""
    return _withdraw(db, client, cfg, emp) if emp.is_active and is_access(cfg) else _block(db, client, cfg, emp)


def _block(db: Session, client, cfg: DeviceConfig, emp: Employee) -> bool:
    """Bloquea a una persona sin borrar nada de ella en el equipo. Si no se puede, queda pendiente: todavía podría entrar."""
    row = _row(db, emp.id, cfg.id)
    if row and row.blocked and row.synced:
        return True
    try:
        if client is None:
            raise DeviceError("sin conexión")
        if client.block_user(device_code(emp)):
            mark(db, emp, cfg, True)
            _row(db, emp.id, cfg.id).blocked = True
            logger.info(f"🔒 {emp.employee_code} bloqueado en {device_name(cfg)}")
        else:
            db.query(EmployeeDeviceSync).filter_by(employee_id=emp.id, device_id=cfg.id).delete()
            refresh_flag(db, emp)
        db.commit()
        return True
    except Exception as e:
        db.rollback()
        logger.warning(f"{emp.employee_code} queda pendiente de bloquear en {device_name(cfg)}: {e}")
        mark(db, emp, cfg, False, TO_BLOCK)
        db.commit()
        return False


def _withdraw(db: Session, client, cfg: DeviceConfig, emp: Employee) -> bool:
    """Retira de una puerta a un activo sin permiso, con su rostro y sus huellas. Si no se puede, queda pendiente: todavía podría entrar."""
    if not is_access(cfg):
        raise DeviceError("De una terminal de asistencia no se retira a ningún empleado")
    if not emp.is_active:
        raise DeviceError("A un empleado inactivo se le bloquea; no se elimina de la terminal")
    try:
        if client is None:
            raise DeviceError("sin conexión")
        client.delete_user(device_code(emp))
        db.query(EmployeeDeviceSync).filter_by(employee_id=emp.id, device_id=cfg.id).delete()
        refresh_flag(db, emp)
        db.commit()
        logger.info(f"🚪 {emp.employee_code} retirado de {device_name(cfg)}")
        return True
    except Exception as e:
        db.rollback()
        logger.warning(f"{emp.employee_code} queda pendiente de quitar de {device_name(cfg)}: {e}")
        mark(db, emp, cfg, False, TO_REMOVE)
        db.commit()
        return False


_auto_tried: dict[tuple, float] = {}


def queue_changes(db: Session, employees: list[Employee]):
    """Deja los cambios de muchos empleados pendientes en los equipos donde ya están y los envía en segundo plano."""
    for cfg in all_devices(db):
        present = {i for (i,) in db.query(EmployeeDeviceSync.employee_id).filter_by(device_id=cfg.id)} & allowed_ids(db, cfg)
        changed = [e for e in employees if e.id in present]
        for emp in changed:
            mark(db, emp, cfg, False)
        db.commit()
        if changed and cfg.is_active is not False:
            request_job(cfg.id, [e.id for e in changed])


def enforce_access(db: Session, client, cfg: DeviceConfig):
    """Bloquea o retira a quien no debe pasar y, en una puerta, agrega a quien falta, venga de donde venga el cambio.
    Se llama en cada sincronización: así se retira también a quien se le terminó el permiso."""
    _drop_ended(db, cfg)
    allowed = allowed_ids(db, cfg)
    rows = {r.employee_id: r for r in db.query(EmployeeDeviceSync).filter_by(device_id=cfg.id)}
    for emp in db.query(Employee).filter(Employee.id.in_(set(rows) - allowed)).all():
        _shut_out(db, client, cfg, emp)
    if not is_access(cfg):
        return
    now = time.monotonic()
    missing = [i for i in allowed if not (i in rows and rows[i].synced)
               and now - _auto_tried.get((cfg.id, i), -RETRY_AFTER) >= RETRY_AFTER]
    if missing and job_status(cfg.id)["status"] != "running":
        _auto_tried.update({(cfg.id, i): now for i in missing})
        request_job(cfg.id, missing)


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


def forget_finger(db: Session, emp: Employee, finger_id: int, cfg: DeviceConfig):
    """Deja una huella eliminada pendiente de borrar en un equipo que no respondió."""
    wanted = dict(device_id=cfg.id, employee_id=emp.id, finger_id=finger_id)
    if not db.query(DeviceFingerDeletion).filter_by(**wanted).first():
        db.add(DeviceFingerDeletion(**wanted))
        db.commit()


def _deleted_fingers(db: Session, emp: Employee, device_id: int) -> set:
    return {i for (i,) in db.query(DeviceFingerDeletion.finger_id).filter_by(device_id=device_id, employee_id=emp.id)}


def process_pending_deletions(db: Session, client, cfg: DeviceConfig):
    for row in db.query(DeviceFingerDeletion).filter_by(device_id=cfg.id).all():
        emp = db.get(Employee, row.employee_id)
        try:
            if emp and client.find_user(device_code(emp)):
                client.delete_fingerprint(device_code(emp), row.finger_id)
                recheck(db, client, cfg, emp)
            db.delete(row)
            db.commit()
        except Exception as e:
            db.rollback()
            logger.error(f"No se pudo borrar una huella pendiente en {device_name(cfg)}: {e}")
    for row in db.query(DevicePendingDeletion).filter_by(device_id=cfg.id).all():
        code = row.device_user_id
        exists = db.query(Employee).filter((Employee.device_user_id == code) | (Employee.employee_code == code)).first()
        try:
            if not exists:
                client.delete_user(code)
            elif not is_allowed(db, cfg, exists):
                _shut_out(db, client, cfg, exists)
            db.delete(row)
            db.commit()
        except Exception as e:
            db.rollback()
            logger.error(f"No se pudo borrar {code} de {device_name(cfg)}: {e}")


def person_devices(db: Session, emp: Employee = None) -> list[dict]:
    """Todos los equipos, con la regla de esa persona y si puede pasar. Sin persona: lo que tendrá un empleado nuevo.

    `present`: está guardada en el equipo. `blocked`: el equipo no la deja pasar."""
    found = []
    for cfg in all_devices(db):
        rules, row = get_rules(db, cfg), _row(db, emp.id, cfg.id) if emp else None
        default = "department" if is_access(cfg) else "allow"
        rule = default if not emp else "allow" if emp.id in rules["allowed_ids"] else "block" if emp.id in rules["blocked_ids"] else default
        found.append(dict(
            id=cfg.id, name=device_name(cfg), purpose="access" if is_access(cfg) else "attendance", is_active=cfg.is_active is not False, is_online=bool(cfg.is_online),
            department_ids=rules["department_ids"], position_ids=rules["position_ids"], until=rules["until"].get(emp.id) if emp else None, rule=rule, allowed=bool(emp) and emp.id in allowed_ids(db, cfg, rules),
            present=bool(row), synced=bool(row and row.synced), blocked=bool(row and row.blocked), error=row.last_error if row else None,
            last=dict(present=row.in_device, face=row.has_face, fingerprints=row.fingers, card=row.has_card, checked_at=row.checked_at) if row and row.checked_at else None,
            reason=_reason(emp, rules) if emp else "Por su departamento"))
    return found


def live_status(db: Session, emp: Employee) -> list[dict]:
    """Lo que hay de esa persona en cada equipo en este momento. Solo lee."""
    code = device_code(emp)

    def read(cfg):
        status = dict(id=cfg["id"], online=False, present=False, enters=False, face=False, fingerprints=0, card=False)
        try:
            client = HikvisionClient(*cfg["access"])
            try:
                if client.check_online():
                    user = client.find_user(code)
                    status["online"] = True
                    if user:
                        status.update(present=True, enters=not client.is_expired(user), face=bool(user.get("numOfFace")),
                                      fingerprints=int(user.get("numOfFP") or 0), card=bool(user.get("numOfCard")))
            finally:
                client.close()
        except Exception as e:
            logger.warning(f"No se pudo consultar a {code} en {cfg['name']}: {e}")
            status["online"] = False
        return status

    found = [dict(id=d.id, name=device_name(d), access=(d.ip_address, d.port, d.username, d.password)) for d in all_devices(db)]
    if not found:
        return []
    with ThreadPoolExecutor(min(8, len(found))) as pool:
        return list(pool.map(read, found))


def only_here(db: Session, cfg: DeviceConfig) -> int:
    """Cuántos activos no pueden marcar en ningún otro equipo de asistencia activo."""
    others = [d for d in active_devices(db) if d.id != cfg.id and not is_access(d)]
    return len(allowed_ids(db, cfg).difference(*(allowed_ids(db, d) for d in others)))


def save_person_rules(db: Session, emp: Employee, rules: dict[int, str], new=False, until: dict[int, date | None] = {}) -> tuple[list[DeviceConfig], list[str]]:
    """Guarda dónde marca una persona (allow o block) y por qué puertas entra (allow, block o department), sin confirmar
    ni enviar nada. until: último día del permiso en cada puerta. Devuelve los equipos que cambian y el detalle."""
    changed, changes = [], []
    for device_id, rule in rules.items():
        cfg = get_device(db, device_id)
        if not cfg:
            raise DeviceError("La terminal ya no existe. Recarga la página.")
        door = is_access(cfg)
        if not door and rule == "department":
            raise DeviceError(f"{device_name(cfg)} es de asistencia: indica si el empleado marca ahí o no")
        current = db.query(DeviceAccessPerson).filter_by(device_id=cfg.id, employee_id=emp.id).first()
        if _ended(current):
            db.delete(current)
            db.flush()
            current = None
        before = ("department" if door else "allow") if not current else "allow" if current.allowed else "block"
        old_end = current.until if current else None
        end = until.get(device_id, old_end) if door and rule == "allow" else None
        if rule == before and end == old_end:
            continue
        if end and end < today():
            raise DeviceError(f"El último día del permiso en {device_name(cfg)} ya pasó. Elige otra fecha.")
        changed.append(cfg)
        if not door:
            if current:
                db.delete(current)
            else:
                db.add(DeviceAccessPerson(device_id=cfg.id, employee_id=emp.id, allowed=False))
            db.flush()
            changes.append(f"{device_name(cfg)}: {'marca' if rule == 'allow' else 'no marca'} ahí")
            continue
        before = allowed_ids(db, cfg)
        if current:
            db.delete(current)
            db.flush()
        if rule != "department":
            db.add(DeviceAccessPerson(device_id=cfg.id, employee_id=emp.id, allowed=rule == "allow", until=end))
        db.flush()
        if cfg.is_active is not False and not new and before == {emp.id} and not is_allowed(db, cfg, emp):
            raise DeviceError(f"Es el único empleado autorizado en {device_name(cfg)}. Autoriza antes a otro o pausa la terminal.")
        changes.append(f"{device_name(cfg)}: {dict(allow='permiso individual', block='bloqueo', department='según su departamento y su cargo')[rule]}{f' hasta el {end:%d/%m/%Y}' if end else ''}")
    if any(not is_access(cfg) for cfg in changed):
        attendance = [d for d in all_devices(db) if not is_access(d)]
        usable = [d for d in attendance if d.is_active is not False] or attendance
        excluded = {i for (i,) in db.query(DeviceAccessPerson.device_id).filter_by(employee_id=emp.id, allowed=False)}
        if all(d.id in excluded for d in usable):
            raise DeviceError("Selecciona al menos una terminal de asistencia activa. De lo contrario, no podrá marcar.")
    return changed, changes


def set_person_rules(db: Session, emp: Employee, rules: dict[int, str], until: dict[int, date | None] = {}) -> list[str]:
    """Guarda las reglas de una persona y las lleva a los equipos que cambian. Devuelve lo que cambió."""
    try:
        changed, changes = save_person_rules(db, emp, rules, until=until)
    except DeviceError:
        db.rollback()
        raise
    db.commit()
    for cfg in changed:
        if cfg.is_active is not False:
            _apply_to_device(db, cfg, [emp], photo=False)
        else:
            _mark_paused(db, cfg, emp, is_allowed(db, cfg, emp))
            db.commit()
    return changes


def fill_pending(db: Session, employees: list[Employee]) -> list[Employee]:
    """Anota en cada empleado los equipos a los que falta enviarlo o donde todavía puede pasar sin permiso.
    En `open_devices`, solo estos últimos."""
    ids, found, still_open = [e.id for e in employees], {}, {}
    configs = {d.id: d for d in all_devices(db)}
    allowed = {d.id: allowed_ids(db, d) for d in configs.values()}
    for start in range(0, len(ids), 500):
        for row in db.query(EmployeeDeviceSync).filter(EmployeeDeviceSync.employee_id.in_(ids[start:start + 500])).order_by(EmployeeDeviceSync.device_id):
            cfg = configs[row.device_id]
            # En un equipo en pausa el envío espera, pero quien no tiene permiso todavía puede usarlo
            shut_out = row.employee_id not in allowed[cfg.id]
            if (shut_out and not row.blocked) or (not row.synced and cfg.is_active is not False):
                found.setdefault(row.employee_id, []).append(device_name(cfg))
                if shut_out:
                    still_open.setdefault(row.employee_id, []).append(device_name(cfg))
    for emp in employees:
        emp.open_devices = still_open.get(emp.id, [])
        emp.pending_devices = found.get(emp.id, [])
    return employees


def access_people(db: Session, cfg: DeviceConfig, rules: dict = None) -> list[dict]:
    """Lista final de quienes entran con esos permisos."""
    rules = rules or get_rules(db, cfg)
    states = {r.employee_id: r for r in db.query(EmployeeDeviceSync).filter_by(device_id=cfg.id)}
    found = db.query(Employee).filter(Employee.id.in_(allowed_ids(db, cfg, rules))).order_by(Employee.first_name, Employee.last_name)
    return [dict(id=e.id, code=e.employee_code, name=e.full_name, department=e.department.name if e.department else None,
                 reason=_reason(e, rules), until=rules["until"].get(e.id) if e.id in rules["allowed_ids"] else None,
                 synced=bool(e.id in states and states[e.id].synced), error=states[e.id].last_error if e.id in states else None,
                 no_credential=not photo_file(e) and not e.card_number)
            for e in found]


def to_withdraw(db: Session, cfg: DeviceConfig, rules: dict = None) -> list[Employee]:
    """Quienes pueden abrir la puerta y no deben con esos permisos."""
    present = {i for (i,) in db.query(EmployeeDeviceSync.employee_id).filter_by(device_id=cfg.id, blocked=False)}
    return db.query(Employee).filter(Employee.id.in_(present - allowed_ids(db, cfg, rules))).order_by(Employee.first_name).all()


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
        raise DeviceError("No hay respuesta en esa dirección. Verifica la IP y que la terminal esté encendida y conectada a la red.")
    if r.status_code in (401, 403):
        raise DeviceError("La terminal rechazó el usuario o la contraseña. Verifícalos antes de repetir: varios intentos fallidos la bloquean.")
    if not r.ok or b"DeviceInfo" not in r.content:
        raise DeviceError("El dispositivo de esa dirección no es una terminal Hikvision compatible.")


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
    # Una puerta que apenas se va a agregar todavía no tiene autorizados
    allowed = set() if is_access(cfg) and not getattr(cfg, "id", None) else allowed_ids(db, cfg)
    active = [e for e in employees.values() if e.id in allowed]
    blocked = {e.id for e in employees.values() if e.id not in allowed and client.is_expired(present.get(device_code(e), {}))}
    if getattr(cfg, "id", None):
        store_contents(db, cfg, users)
    return dict(
        purpose="access" if is_access(cfg) else "attendance",
        extra=sum(1 for i in matched if i not in allowed and i not in blocked), blocked=len(blocked),
        model=info.get("model"), firmware=info.get("firmwareVersion"), serial=info.get("serialNumber"),
        capacity=capacity, users=len(users), faces=sum(1 for u in users if u.get("numOfFace")),
        fingerprints=sum(1 for u in users if u.get("numOfFP")),
        clock=clock.isoformat() if clock else None, clock_ok=drift is not None and abs(drift) <= MAX_CLOCK_DRIFT,
        matched=len(matched), matched_ids=matched, conflicts=conflicts, unknown=unknown,
        missing=sum(1 for e in active if device_code(e) not in present),
        missing_faces=sum(1 for e in active if e.photo_path and device_code(e) in present and not present[device_code(e)].get("numOfFace")),
        employees=len(active),
    )


# ── Lo que de verdad hay en cada equipo ───────────────────────────────────────

def note_contents(row: EmployeeDeviceSync, user: dict | None):
    user = user or {}
    row.in_device, row.has_face, row.has_card = bool(user), bool(user.get("numOfFace")), bool(user.get("numOfCard"))
    row.fingers, row.checked_at = int(user.get("numOfFP") or 0), datetime.now()


def store_contents(db: Session, cfg: DeviceConfig, users: list[dict]):
    """Guarda qué tiene el equipo de cada persona. No cambia nada en él."""
    present = {str(u.get("employeeNo")): u for u in users}
    for row, emp in db.query(EmployeeDeviceSync, Employee).join(Employee, Employee.id == EmployeeDeviceSync.employee_id).filter(EmployeeDeviceSync.device_id == cfg.id):
        note_contents(row, present.get(device_code(emp)))
    db.commit()


def recheck(db: Session, client, cfg: DeviceConfig, emp: Employee):
    """Vuelve a mirar a una persona en un equipo, después de cambiarle algo."""
    row = _row(db, emp.id, cfg.id)
    if row:
        note_contents(row, client.find_user(device_code(emp)))
        db.commit()


def photo_rejected(row: EmployeeDeviceSync) -> bool:
    """El equipo no acepta esa foto. Repetirla no sirve: hay que cambiarla, y al cambiarla se envía sola."""
    return bool(row.synced and not row.has_face and row.last_error and "rechazó la foto" in row.last_error and "busy" not in row.last_error.lower())


def incomplete_people(db: Session, cfg: DeviceConfig) -> dict:
    """A quién le falta algo en un equipo, según la última revisión: qué le falta, si puede identificarse y cómo se resuelve."""
    allowed = allowed_ids(db, cfg)
    rows = {r.employee_id: r for r in db.query(EmployeeDeviceSync).filter_by(device_id=cfg.id)}
    others = [d.id for d in active_devices(db) if d.id != cfg.id]
    with_finger = {i for (i,) in db.query(EmployeeDeviceSync.employee_id).filter(EmployeeDeviceSync.device_id.in_(others), EmployeeDeviceSync.fingers > 0)}
    people, no_finger = [], []
    checked = max((r.checked_at for r in rows.values() if r.checked_at), default=None)
    for emp in db.query(Employee).filter(Employee.id.in_(allowed)).order_by(Employee.first_name, Employee.last_name):
        row = rows.get(emp.id)
        if not checked or (row and row.in_device is None):
            continue
        identifies = bool(row and row.in_device and (row.has_face or row.fingers or row.has_card))
        if emp.id in with_finger and not (row and row.fingers):
            no_finger.append(emp.id)
        if not row or not row.in_device:
            reason = "missing"
        elif row.has_face:
            continue
        elif not photo_file(emp):
            if identifies:
                continue
            reason = "no_photo"
        else:
            reason = "rejected" if photo_rejected(row) else "not_sent"
        people.append(dict(id=emp.id, name=emp.full_name, code=emp.employee_code, reason=reason, identifies=identifies,
                           detail=row.last_error if reason == "rejected" else None, finger_elsewhere=emp.id in with_finger))
    return dict(checked_at=checked, people=people, fingers_to_copy=no_finger)


def review_and_repair(db: Session, cfg: DeviceConfig) -> str:
    """Revisión diaria: guarda lo que hay en el equipo y envía a las personas y rostros que falten.
    Las huellas solo si ese equipo tiene activada la copia. Una foto rechazada no se repite."""
    with connect(cfg) as client:
        if not client.check_online():
            return "sin conexión"
        store_contents(db, cfg, client.search_users())
    found = incomplete_people(db, cfg)
    wanted = {p["id"] for p in found["people"] if p["reason"] in ("missing", "not_sent")}
    if cfg.copy_fingerprints:
        wanted.update(found["fingers_to_copy"])
    if not wanted:
        return "sin pendientes"
    started = start_job(cfg.id, sorted(wanted), fingerprints=bool(cfg.copy_fingerprints), retry_photos=False)
    return f"{len(wanted)} empleados por sincronizar" if started else "ya había una sincronización en curso"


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
    return {k: v for k, v in job.items() if k not in ("stop", "again", "full")} if job else dict(status="idle")


def stop_job(device_id: int):
    if device_id in _jobs:
        _jobs[device_id]["stop"] = True


def start_job(device_id: int, employee_ids: list[int] = None, on_finish=None, fingerprints=True, retry_photos=True) -> bool:
    with _jobs_lock:
        if _jobs.get(device_id, {}).get("status") == "running":
            return False
        _jobs[device_id] = dict(status="running", step="Consultando la terminal…", total=0, done=0, users=0, photos=0,
                                fingerprints=0, removed=0, blocked=0, failed=0, errors=[], stop=False, again=set())
    threading.Thread(target=run_job, args=(device_id, employee_ids, on_finish, fingerprints, retry_photos), daemon=True).start()
    return True


def request_job(device_id: int, employee_ids: list[int]):
    """Pide un envío automático. Si hay uno en curso, se hace al terminar."""
    if not start_job(device_id, employee_ids):
        with _jobs_lock:
            _jobs[device_id]["again"].update(employee_ids)


def request_full_job(device_id: int):
    """Pide un envío completo. El que esté en curso se detiene: trabajaba con los permisos anteriores."""
    if not start_job(device_id):
        with _jobs_lock:
            _jobs[device_id].update(stop=True, full=True)


def run_job(device_id: int, employee_ids: list[int] = None, on_finish=None, fingerprints=True, retry_photos=True):
    """Envía al equipo solo lo que le falta: empleados, tarjetas, fotos y, si se pide, huellas. Sin `retry_photos`
    no repite las fotos que ese equipo ya rechazó."""
    from backend.database import SessionLocal

    job, db = _jobs[device_id], SessionLocal()
    sources = []
    try:
        cfg = get_device(db, device_id)
        with connect(cfg) as client:
            if not client.check_online():
                raise DeviceError("La terminal no responde.")
            present = {str(u.get("employeeNo")): u for u in client.search_users()}

            # Huellas: el sistema no las guarda, se copian de los otros equipos
            for other in active_devices(db):
                if other.id == cfg.id or not fingerprints:
                    continue
                source = HikvisionClient(other.ip_address, other.port, other.username, other.password)
                sources.append((source, set(), other.id))
                try:
                    if source.check_online():
                        sources[-1][1].update(str(u.get("employeeNo")) for u in source.search_users() if u.get("numOfFP"))
                except Exception as e:
                    logger.warning(f"No se pudieron leer las huellas de {device_name(other)}: {e}")

            allowed = allowed_ids(db, cfg)
            query = db.query(Employee).filter(Employee.id.in_(allowed))
            if employee_ids:
                query = query.filter(Employee.id.in_(employee_ids))
                if not allowed.intersection(employee_ids):
                    raise DeviceError("El empleado no tiene permiso para esta puerta. Agrégalo en «Personal autorizado»." if is_access(cfg)
                                      else "El empleado está inactivo o no marca en esta terminal. Cámbialo en su ficha.")
            else:
                # A quien no debe pasar se lo bloquea o retira antes de enviar a nadie
                job["step"] = "Bloqueando empleados no autorizados…"
                rows = {r.employee_id: r.blocked for r in db.query(EmployeeDeviceSync).filter_by(device_id=cfg.id)}
                for emp in db.query(Employee).filter(Employee.id.not_in(allowed)).all():
                    user = present.get(device_code(emp))
                    if emp.id in rows or (user and same_person(user.get("name"), emp.full_name)):
                        if user and rows.get(emp.id) and not client.is_expired(user):
                            _row(db, emp.id, cfg.id).blocked = False  # Alguien lo habilitó directamente en el equipo
                            db.commit()
                            rows[emp.id] = False
                        if not _shut_out(db, client, cfg, emp):
                            job["failed"] += 1
                            job["errors"].append(f"{emp.full_name}: no se pudo {'retirar' if _pending_text(cfg, emp) == TO_REMOVE else 'bloquear'}. Todavía puede entrar")
                        elif _pending_text(cfg, emp) == TO_REMOVE:
                            job["removed"] += 1
                        elif not rows.get(emp.id):
                            job["blocked"] += 1
            plan = []
            for emp in query.order_by(Employee.id):
                code, user, row = device_code(emp), present.get(device_code(emp)), _row(db, emp.id, cfg.id)
                if user and not row and not same_person(user.get("name"), emp.full_name):
                    job["failed"] += 1
                    job["errors"].append(f"{emp.full_name}: el número {code} pertenece a otro empleado en la terminal")
                    continue
                data = not user or client.is_expired(user) or bool(emp.card_number and not user.get("numOfCard")) or bool(row and not row.synced)
                face = bool(photo_file(emp)) and (not (user and user.get("numOfFace")) or bool(row and not row.synced))
                if face and not retry_photos and row and photo_rejected(row) and not (user and user.get("numOfFace")):
                    face = False
                finger = next(((s, source_id) for s, codes, source_id in sources if code in codes), None) if not (user and user.get("numOfFP")) else None
                if data or face or finger:
                    plan.append((emp.id, data, face, finger))
                elif not row:
                    mark(db, emp, cfg, True)
            db.commit()

            job.update(total=len(plan), step="Sincronizando…")
            streak = 0
            for emp_id, data, face, finger in plan:
                if job["stop"]:
                    break
                emp = db.get(Employee, emp_id)
                if not emp or not is_allowed(db, cfg, emp):
                    continue  # Se eliminó o perdió el permiso durante el envío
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
                        if not photo_error:
                            _row(db, emp.id, cfg.id).has_face = True
                        db.commit()
                    else:
                        photo_error = None
                    if face:
                        if photo_error:
                            problems.append(photo_error)
                        else:
                            job["photos"] += 1
                    if finger:
                        # Las que están por borrarse en el equipo de origen no se copian: volverían a aparecer
                        job["fingerprints"] += copy_fingerprints(finger[0], client, device_code(emp), _deleted_fingers(db, emp, finger[1]))
                    streak = 0
                except Exception as e:
                    db.rollback()
                    problems.append(str(e))
                    streak += 1
                    if is_allowed(db, cfg, emp) and (is_access(cfg) or _row(db, emp.id, cfg.id)):
                        mark(db, emp, cfg, False, str(e))
                        db.commit()
                if problems:
                    job["failed"] += 1
                    job["errors"].append(f"{emp.full_name}: {'; '.join(problems)}")
                job["done"] += 1
                if streak >= 5:
                    raise DeviceError("La terminal rechazó cinco envíos seguidos. Verifica la conexión e inténtalo de nuevo.")
                time.sleep(0.2)  # Espaciar las peticiones: el equipo se protege si llegan muy seguidas
            job["step"] = "Comprobando…"
            try:
                store_contents(db, cfg, client.search_users() if plan else list(present.values()))
            except Exception as e:
                db.rollback()
                logger.warning(f"No se pudo comprobar {device_name(cfg)} después del envío: {e}")
        job.update(status="stopped" if job["stop"] and job["done"] < job["total"] else "done", step="")
    except Exception as e:
        db.rollback()
        logger.error(f"Error al completar el equipo {device_id}: {e}")
        job.update(status="error", step="", message=str(e))
    finally:
        for source, *_ in sources:
            source.close()
        try:
            if on_finish:
                on_finish(db, job)
        except Exception as e:
            logger.error(f"No se pudo registrar el resultado del envío: {e}")
        db.close()
        with _jobs_lock:
            again, job["again"], full = job["again"], set(), job.pop("full", False)
        if full:
            start_job(device_id)
        elif again:
            start_job(device_id, sorted(again))


def copy_fingerprints(source, target, code: str, skip=()) -> int:
    """Copia las huellas que el equipo de destino no tenga. Devuelve cuántas copió."""
    existing = {int(f["fingerPrintID"]) for f in target.get_fingerprints(code)}
    copied = 0
    for f in source.get_fingerprints(code):
        if int(f["fingerPrintID"]) not in existing and int(f["fingerPrintID"]) not in skip:
            target.set_fingerprint(code, int(f["fingerPrintID"]), f["fingerData"])
            copied += 1
    return copied
