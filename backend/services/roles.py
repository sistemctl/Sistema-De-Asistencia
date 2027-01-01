"""Roles: los fijos de backend/permissions.py y los que crea un administrador.

Un rol propio se apoya en uno fijo: «viewer» si ve a todos los empleados, «area_head» si solo ve los de sus áreas. Así le valen los mismos límites,
y nunca es administrador. Cada cuenta guarda sus permisos: al cambiar un rol se actualizan las cuentas que los tienen sin ajustar."""
import unicodedata

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.models import CustomRole, User
from backend.permissions import BY_AREA, ROLES, complete, names


def _custom(row: CustomRole) -> dict:
    permissions = complete(row.permissions_text.split(","))
    found = dict(name=row.name, hint=row.hint, permissions=[p for p in permissions if p in BY_AREA] if row.by_area else permissions, custom=True)
    return dict(found, allowed=BY_AREA) if row.by_area else found


def catalog(db: Session) -> list:
    """Todos los roles, los fijos primero, con cuántas cuentas usan cada uno."""
    used = dict(db.query(User.custom_role_id, func.count()).filter(User.custom_role_id.isnot(None)).group_by(User.custom_role_id))
    fixed = dict(db.query(User.role, func.count()).filter(User.custom_role_id.is_(None)).group_by(User.role))
    return [*(dict(role, id=id, custom=False, users=fixed.get(id, 0)) for id, role in ROLES.items()),
            *(dict(_custom(r), id=f"custom_{r.id}", users=used.get(r.id, 0)) for r in db.query(CustomRole).order_by(CustomRole.name))]


def row_of(db: Session, id: str, lock: bool = False) -> CustomRole:
    number = id.removeprefix("custom_")
    query = db.query(CustomRole).filter(CustomRole.id == (int(number) if id.startswith("custom_") and number.isascii() and number.isdigit() and len(number) < 10 else 0))
    row = (query.with_for_update() if lock else query).first()
    if not row:
        raise HTTPException(status_code=404 if id not in ROLES else 400, detail="Ese rol ya no existe. Recarga la página." if id not in ROLES else "Los roles del sistema no se cambian. Copia el rol y cambia la copia.")
    return row


def find(db: Session, id: str) -> tuple:
    """Su definición, el rol fijo en que se apoya y, si es propio, su fila."""
    if id in ROLES:
        return ROLES[id], id, None
    row = row_of(db, id, lock=True)  # que no lo cambien ni eliminen mientras se le da a una cuenta
    return _custom(row), "area_head" if row.by_area else "viewer", row


def check_allowed(name: str, permissions, by_area: bool):
    extra = set(permissions) - set(BY_AREA) if by_area else set()
    if extra:
        raise HTTPException(status_code=400, detail=f"{name} no puede tener: {names(extra)}. Son permisos sobre toda la clínica.")


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


def fill(db: Session, row: CustomRole, data) -> list:
    """Comprueba los datos y los deja en el rol, sin guardar. Devuelve qué cambió, para la auditoría."""
    name = " ".join(data.name.split())
    if len(name) < 3:
        raise HTTPException(status_code=400, detail="El nombre del rol debe tener al menos 3 letras")
    taken = [r["name"] for r in ROLES.values()] + [other for (other,) in db.query(CustomRole.name).filter(CustomRole.id != (row.id or 0))]
    if _plain(name) in map(_plain, taken):
        raise HTTPException(status_code=400, detail="Ya hay un rol con ese nombre")
    if not data.permissions:
        raise HTTPException(status_code=400, detail="Marca al menos un permiso")
    permissions, before = complete(data.permissions), complete((row.permissions_text or "").split(","))
    check_allowed("Un rol limitado a sus áreas", permissions, data.by_area)
    if row.id and data.by_area != row.by_area and db.query(User).filter(User.custom_role_id == row.id).count():
        raise HTTPException(status_code=409, detail="No se puede cambiar a quiénes ve este rol mientras haya cuentas que lo usan. Crea otro rol y pásalas una por una.")
    gained, lost, changes = set(permissions) - set(before), set(before) - set(permissions), []
    if name != row.name:
        changes.append(f"nombre de «{row.name}» a «{name}»")
    if gained:
        changes.append(f"ahora incluye: {names(gained)}")
    if lost:
        changes.append(f"ya no incluye: {names(lost)}")
    if row.by_area is not None and data.by_area != row.by_area:
        changes.append("ahora solo ve sus áreas" if data.by_area else "ahora ve a todos los empleados")
    hint = " ".join(data.hint.split())
    if row.id and hint != row.hint:
        changes.append("descripción")
    row.name, row.hint, row.by_area, row.permissions_text = name, hint, data.by_area, ",".join(permissions)
    return changes


def effect(db: Session, row: CustomRole, permissions: list) -> list:
    """Qué ganaría y qué perdería cada cuenta del rol con esos permisos. adjusted: la que hoy no tiene los del rol; esa no cambia sola."""
    now, new = set(_custom(row)["permissions"]), set(complete(permissions))
    found = []
    for user in db.query(User).filter(User.custom_role_id == row.id).order_by(User.full_name):
        has = set(user.permissions)
        found.append(dict(user=user, adjusted=has != now, gains=new - has, loses=has - new))
    return found
