"""Uno o varios biométricos: conexión, revisión y envío de empleados.

El equipo principal es el primero que se registró. Los pausados conservan su
configuración, pero no descargan marcas ni reciben cambios automáticos.

Los de asistencia guardan a todo el personal activo. Los de solo acceso abren una puerta:
guardan únicamente a las personas autorizadas y sus lecturas no cuentan para la asistencia.
En los dos casos `allowed_ids` decide quién puede pasar. A un activo sin permiso se lo retira de la puerta;
a un inactivo se lo bloquea en todos los equipos, sin borrar su rostro ni sus huellas.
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
from backend.models import (
    DeviceAccessDepartment, DeviceAccessPerson, DeviceConfig, DevicePendingDeletion, Employee, EmployeeDeviceSync,
)
from backend.services.hikvision import HikvisionClient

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
    return cfg.name or f"Biométrico {cfg.id}"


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


def get_rules(db: Session, cfg: DeviceConfig) -> dict:
    people = db.query(DeviceAccessPerson).filter_by(device_id=cfg.id).all()
    return dict(
        department_ids=sorted(i for (i,) in db.query(DeviceAccessDepartment.department_id).filter_by(device_id=cfg.id)),
        allowed_ids=sorted(p.employee_id for p in people if p.allowed),
        blocked_ids=sorted(p.employee_id for p in people if not p.allowed),
    )


def allowed_ids(db: Session, cfg: DeviceConfig, rules: dict = None) -> set:
    """Empleados que pueden estar en un equipo: los activos y, en una puerta, solo los autorizados."""
    active = db.query(Employee.id).filter(Employee.is_active == True)  # noqa: E712
    if not is_access(cfg):
        return {i for (i,) in active}
    rules = rules or get_rules(db, cfg)
    granted = {i for (i,) in active.filter(
        Employee.department_id.in_(rules["department_ids"]) | Employee.id.in_(rules["allowed_ids"]))}
    return granted - set(rules["blocked_ids"])


def is_allowed(db: Session, cfg: DeviceConfig, emp: Employee) -> bool:
    return bool(emp.is_active) and (not is_access(cfg) or emp.id in allowed_ids(db, cfg))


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
    if not is_allowed(db, cfg, emp):
        raise DeviceError(f"{emp.full_name} no tiene permiso para {device_name(cfg)}" if emp.is_active else f"{emp.full_name} está inactivo")
    code = device_code(emp)
    client.create_user(code, emp.full_name, emp.card_number)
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
    _row(db, emp.id, cfg.id).blocked = False
    db.commit()
    return photo_error


def push_to_active(db: Session, employees: list[Employee], photo=False, pause: float = 0) -> list[dict]:
    """Envía a todos los equipos activos. Lo que no llega queda pendiente y se reintenta solo."""
    results = []
    for cfg in active_devices(db):
        if is_access(cfg):
            results += _push_to_access(db, cfg, employees, photo)
            continue
        with connect(cfg) as client:
            online = client.check_online()
            for emp in employees:
                result = dict(employee_id=emp.id, device_id=cfg.id, device=device_name(cfg), online=online, ok=False, error=None, photo_error=None)
                if not emp.is_active:
                    # Un inactivo no debe poder marcar: si está en el equipo, se bloquea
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
            allowed = allowed_ids(db, cfg)
            for emp in employees:
                _mark_paused(db, cfg, emp, emp.id in allowed)
    db.commit()
    return results


def _push_to_access(db: Session, cfg: DeviceConfig, employees: list[Employee], photo: bool) -> list[dict]:
    """En una puerta: actualiza a los autorizados que ya están, agrega a los nuevos y retira a quien perdió el permiso."""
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
                result["error"] = None if result["ok"] else TO_REMOVE if emp.is_active else TO_BLOCK
            else:
                try:
                    if not online:
                        raise DeviceError("Sin conexión")
                    result["photo_error"] = push_employee(db, client, cfg, emp, photo or known[emp.id])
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
    return results


def _mark_paused(db: Session, cfg: DeviceConfig, emp: Employee, allowed: bool):
    """Deja el cambio pendiente en un equipo en pausa donde esa persona ya está."""
    row = _row(db, emp.id, cfg.id)
    if row and not (row.blocked and not emp.is_active):
        mark(db, emp, cfg, False, None if allowed else TO_REMOVE if emp.is_active else TO_BLOCK)


def _shut_out(db: Session, client, cfg: DeviceConfig, emp: Employee) -> bool:
    """Impide el paso a quien no debe pasar: al inactivo se lo bloquea y al activo sin permiso se lo retira de la puerta."""
    return _withdraw(db, client, cfg, emp) if emp.is_active else _block(db, client, cfg, emp)


def _block(db: Session, client, cfg: DeviceConfig, emp: Employee) -> bool:
    """Bloquea a un inactivo sin borrar nada de él en el equipo. Si no se puede, queda pendiente: todavía podría entrar."""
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
        raise DeviceError("De un equipo de asistencia no se retira a nadie")
    if not emp.is_active:
        raise DeviceError("A un inactivo se lo bloquea, no se lo borra del equipo")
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
    Se llama en cada sincronización."""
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


def process_pending_deletions(db: Session, client, cfg: DeviceConfig):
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


def employee_devices(db: Session, emp_id: int) -> list[dict]:
    rows = {r.device_id: r for r in db.query(EmployeeDeviceSync).filter_by(employee_id=emp_id)}
    return [dict(id=d.id, name=device_name(d), is_active=d.is_active is not False,
                 synced=bool(rows.get(d.id) and rows[d.id].synced), error=rows[d.id].last_error if d.id in rows else None)
            for d in all_devices(db) if not is_access(d)]


def employee_doors(db: Session, emp: Employee) -> list[dict]:
    """Todas las puertas, con la regla de esa persona y si entra. `present`: está guardada en la terminal."""
    doors = []
    for cfg in all_devices(db):
        if not is_access(cfg):
            continue
        rules, row = get_rules(db, cfg), _row(db, emp.id, cfg.id)
        rule = "allow" if emp.id in rules["allowed_ids"] else "block" if emp.id in rules["blocked_ids"] else "department"
        doors.append(dict(id=cfg.id, name=device_name(cfg), is_active=cfg.is_active is not False, department_ids=rules["department_ids"], rule=rule,
                          allowed=emp.id in allowed_ids(db, cfg, rules), present=bool(row), synced=bool(row and row.synced),
                          reason="Permiso individual" if rule == "allow" else "Por su departamento"))
    return doors


def set_person_rules(db: Session, emp: Employee, rules: dict[int, str]) -> list[str]:
    """Cambia la excepción de una persona en varias puertas (allow, block o department) y la aplica. Devuelve lo que cambió."""
    changes = []
    for device_id, rule in rules.items():
        cfg = get_device(db, device_id)
        if not cfg or not is_access(cfg):
            raise DeviceError("Esa puerta no existe")
        current = db.query(DeviceAccessPerson).filter_by(device_id=cfg.id, employee_id=emp.id).first()
        before = "department" if not current else "allow" if current.allowed else "block"
        if rule == before:
            continue
        others = bool(allowed_ids(db, cfg) - {emp.id})
        if current:
            db.delete(current)
            db.flush()
        if rule != "department":
            db.add(DeviceAccessPerson(device_id=cfg.id, employee_id=emp.id, allowed=rule == "allow"))
        db.flush()
        if cfg.is_active is not False and not others and not is_allowed(db, cfg, emp):
            db.rollback()
            raise DeviceError(f"Nadie más puede entrar por {device_name(cfg)}. Autoriza antes a otra persona o pausa el equipo.")
        changes.append(f"{device_name(cfg)}: {dict(allow='permiso individual', block='bloqueo', department='según su departamento')[rule]}")
    db.commit()
    if changes:
        apply_doors(db, emp)
    return changes


def apply_doors(db: Session, emp: Employee):
    """Lleva a las puertas los permisos de una persona, sin tocar los equipos de asistencia."""
    for cfg in all_devices(db):
        if not is_access(cfg):
            continue
        if cfg.is_active is not False:
            _push_to_access(db, cfg, [emp], photo=False)
        else:
            _mark_paused(db, cfg, emp, is_allowed(db, cfg, emp))
            db.commit()


def fill_pending(db: Session, employees: list[Employee]) -> list[Employee]:
    """Anota en cada empleado los equipos a los que falta enviarlo o donde todavía puede pasar sin permiso."""
    ids, found = [e.id for e in employees], {}
    configs = {d.id: d for d in all_devices(db)}
    allowed = {d.id: allowed_ids(db, d) for d in configs.values()}
    for start in range(0, len(ids), 500):
        for row in db.query(EmployeeDeviceSync).filter(EmployeeDeviceSync.employee_id.in_(ids[start:start + 500])).order_by(EmployeeDeviceSync.device_id):
            cfg = configs[row.device_id]
            # En un equipo en pausa el envío espera, pero quien no tiene permiso todavía puede usarlo
            if (row.employee_id not in allowed[cfg.id] and not row.blocked) or (not row.synced and cfg.is_active is not False):
                found.setdefault(row.employee_id, []).append(device_name(cfg))
    for emp in employees:
        emp.pending_devices = found.get(emp.id, [])
    return employees


def access_people(db: Session, cfg: DeviceConfig, rules: dict = None) -> list[dict]:
    """Lista final de quienes entran con esos permisos."""
    rules = rules or get_rules(db, cfg)
    states = {r.employee_id: r for r in db.query(EmployeeDeviceSync).filter_by(device_id=cfg.id)}
    found = db.query(Employee).filter(Employee.id.in_(allowed_ids(db, cfg, rules))).order_by(Employee.first_name, Employee.last_name)
    return [dict(id=e.id, code=e.employee_code, name=e.full_name, department=e.department.name if e.department else None,
                 reason="Permiso individual" if e.id in rules["allowed_ids"] else "Por su departamento",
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
    blocked = {e.id for e in employees.values() if not e.is_active and client.is_expired(present.get(device_code(e), {}))}
    # Una puerta que apenas se va a agregar todavía no tiene autorizados
    allowed = set() if is_access(cfg) and not getattr(cfg, "id", None) else allowed_ids(db, cfg)
    active = [e for e in employees.values() if e.id in allowed]
    return dict(
        purpose="access" if is_access(cfg) else "attendance",
        extra=sum(1 for i in matched if i not in allowed and i not in blocked), blocked=len(blocked - allowed),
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
    return {k: v for k, v in job.items() if k not in ("stop", "again", "full")} if job else dict(status="idle")


def stop_job(device_id: int):
    if device_id in _jobs:
        _jobs[device_id]["stop"] = True


def start_job(device_id: int, employee_ids: list[int] = None, on_finish=None) -> bool:
    with _jobs_lock:
        if _jobs.get(device_id, {}).get("status") == "running":
            return False
        _jobs[device_id] = dict(status="running", step="Leyendo el equipo…", total=0, done=0, users=0, photos=0,
                                fingerprints=0, removed=0, blocked=0, failed=0, errors=[], stop=False, again=set())
    threading.Thread(target=run_job, args=(device_id, employee_ids, on_finish), daemon=True).start()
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

            allowed = allowed_ids(db, cfg)
            query = db.query(Employee).filter(Employee.id.in_(allowed))
            if employee_ids:
                query = query.filter(Employee.id.in_(employee_ids))
                if not allowed.intersection(employee_ids):
                    raise DeviceError("Esa persona no tiene permiso para esta puerta. Agrégala en «Quién entra»." if is_access(cfg)
                                      else "Esa persona está inactiva: no se envía a los equipos.")
            else:
                # A quien no debe pasar se lo bloquea o retira antes de enviar a nadie
                job["step"] = "Bloqueando a quienes no deben pasar…"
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
                            job["errors"].append(f"{emp.full_name}: no se pudo {'retirar' if emp.is_active else 'bloquear'}. Todavía puede entrar")
                        elif emp.is_active:
                            job["removed"] += 1
                        elif not rows.get(emp.id):
                            job["blocked"] += 1
            plan = []
            for emp in query.order_by(Employee.id):
                code, user, row = device_code(emp), present.get(device_code(emp)), _row(db, emp.id, cfg.id)
                if user and not row and not same_person(user.get("name"), emp.full_name):
                    job["failed"] += 1
                    job["errors"].append(f"{emp.full_name}: el número {code} pertenece a otra persona en el equipo")
                    continue
                data = not user or client.is_expired(user) or bool(emp.card_number and not user.get("numOfCard")) or bool(row and not row.synced)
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
                    if is_allowed(db, cfg, emp) and (is_access(cfg) or _row(db, emp.id, cfg.id)):
                        mark(db, emp, cfg, False, str(e))
                        db.commit()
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
        with _jobs_lock:
            again, job["again"], full = job["again"], set(), job.pop("full", False)
        if full:
            start_job(device_id)
        elif again:
            start_job(device_id, sorted(again))


def copy_fingerprints(source, target, code: str) -> int:
    """Copia las huellas que el equipo de destino no tenga. Devuelve cuántas copió."""
    existing = {int(f["fingerPrintID"]) for f in target.get_fingerprints(code)}
    copied = 0
    for f in source.get_fingerprints(code):
        if int(f["fingerPrintID"]) not in existing:
            target.set_fingerprint(code, int(f["fingerPrintID"]), f["fingerData"])
            copied += 1
    return copied
