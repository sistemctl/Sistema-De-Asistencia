"""Roles: los fijos de backend/permissions.py y los que crea un administrador.

Un rol propio se apoya en uno fijo: «viewer» si ve a todos los empleados, «area_head» si solo ve los de sus áreas. Así le valen los mismos límites,
y nunca es administrador. Los fijos también se pueden cambiar, menos Administrador: el cambio es una fila con «system_id», y sus cuentas conservan el
rol fijo en «role», que es el que decide los límites. Cada cuenta guarda sus permisos: al cambiar un rol se actualizan las cuentas que los tienen sin ajustar."""
import unicodedata

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from backend.models import CustomRole, User
from backend.permissions import BY_AREA, ROLES, complete, names


def _custom(row: CustomRole) -> dict:
    permissions = complete(row.permissions_text.split(","))
    found = dict(name=row.name, hint=row.hint, permissions=[p for p in permissions if p in BY_AREA] if row.by_area else permissions, custom=True)
    return dict(found, allowed=BY_AREA) if row.by_area else found


def _system(id: str, row: CustomRole | None) -> dict:
    """Un rol fijo con sus cambios, si los tiene, y cómo era para poder volver."""
    original = ROLES[id]
    found = dict(original, **{k: v for k, v in _custom(row).items() if k != "custom"}) if row else dict(original)
    changed = any(found[k] != original[k] for k in ("name", "hint", "permissions"))
    return dict(found, id=id, custom=False, original={k: original[k] for k in ("name", "hint", "permissions")} if changed else None)


def catalog(db: Session) -> list:
    """Todos los roles, los fijos primero, con cuántas cuentas usan cada uno."""
    rows = db.query(CustomRole).order_by(CustomRole.name).all()
    changes, own = {row.system_id: row for row in rows if row.system_id}, [row for row in rows if not row.system_id]
    used = dict(db.query(User.custom_role_id, func.count()).group_by(User.custom_role_id))
    fixed = dict(db.query(User.role, func.count()).filter(or_(User.custom_role_id.is_(None), User.custom_role_id.in_([row.id for row in changes.values()]))).group_by(User.role))
    return [*(dict(_system(id, changes.get(id)), users=fixed.get(id, 0)) for id in ROLES), *(dict(_custom(r), id=f"custom_{r.id}", users=used.get(r.id, 0)) for r in own)]


def _change_of(db: Session, id: str, lock: bool) -> CustomRole | None:
    query = db.query(CustomRole).filter(CustomRole.system_id == id)
    return (query.with_for_update() if lock else query).first()


def row_of(db: Session, id: str, lock: bool = False) -> CustomRole:
    """La fila de un rol propio."""
    if id in ROLES:
        raise HTTPException(status_code=400, detail="Los roles del sistema no se eliminan")
    number = id.removeprefix("custom_")
    query = db.query(CustomRole).filter(CustomRole.system_id.is_(None), CustomRole.id == (int(number) if id.startswith("custom_") and number.isascii() and number.isdigit() and len(number) < 10 else 0))
    row = (query.with_for_update() if lock else query).first()
    if not row:
        raise HTTPException(status_code=404, detail="Ese rol ya no existe. Recarga la página.")
    return row


def editable(db: Session, id: str, lock: bool = False) -> CustomRole:
    """La fila que se cambia. La de un rol fijo que nadie ha cambiado es nueva, igual al original y sin guardar."""
    if id == "admin":
        raise HTTPException(status_code=400, detail="El rol Administrador no se cambia: siempre tiene todos los permisos, para no perder el acceso al sistema")
    if id not in ROLES:
        return row_of(db, id, lock)
    role = ROLES[id]
    return _change_of(db, id, lock) or CustomRole(system_id=id, name=role["name"], hint=role["hint"], by_area="allowed" in role, permissions_text=",".join(role["permissions"]))


def accounts(db: Session, row: CustomRole):
    if row.system_id:
        return db.query(User).filter(User.role == row.system_id, or_(User.custom_role_id.is_(None), User.custom_role_id == (row.id or 0)))
    return db.query(User).filter(User.custom_role_id == row.id)


def find(db: Session, id: str) -> tuple:
    """Su definición, el rol fijo en que se apoya y, si es propio o tiene cambios, su fila."""
    if id in ROLES:
        row = _change_of(db, id, lock=True) if id != "admin" else None
        return _system(id, row), id, row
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
    taken = [r["name"] for id, r in ROLES.items() if id != row.system_id] + [other for (other,) in db.query(CustomRole.name).filter(CustomRole.id != (row.id or 0))]
    if _plain(name) in map(_plain, taken):
        raise HTTPException(status_code=400, detail="Ya hay un rol con ese nombre")
    if not data.permissions:
        raise HTTPException(status_code=400, detail="Marca al menos un permiso")
    permissions, before = complete(data.permissions), complete((row.permissions_text or "").split(","))
    check_allowed("Un rol limitado a sus áreas", permissions, data.by_area)
    if row.system_id and data.by_area != row.by_area:
        raise HTTPException(status_code=409, detail="En un rol del sistema no se cambia a quiénes ve. Crea un rol nuevo.")
    if row.id and data.by_area != row.by_area and accounts(db, row).count():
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
    if (row.id or row.system_id) and hint != row.hint:
        changes.append("descripción")
    row.name, row.hint, row.by_area, row.permissions_text = name, hint, data.by_area, ",".join(permissions)
    return changes


def effect(db: Session, row: CustomRole, permissions: list) -> list:
    """Qué ganaría y qué perdería cada cuenta del rol con esos permisos. adjusted: la que hoy no tiene los del rol; esa no cambia sola."""
    now, new = set(_custom(row)["permissions"]), set(complete(permissions))
    found = []
    for user in accounts(db, row).order_by(User.full_name):
        has = set(user.permissions)
        found.append(dict(user=user, adjusted=has != now, gains=new - has, loses=has - new))
    return found
