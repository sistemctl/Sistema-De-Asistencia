"""Router de autenticación: login, logout, perfil."""
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from backend.auth import authenticate_user, session_token, get_current_user, get_password_hash, require_admin
from backend.config import ACCESS_TOKEN_EXPIRE_HOURS
from backend.database import get_db
from backend.models import Department, Employee, User
from backend.permissions import GROUPS, ROLES, by_area, names
from backend.schemas import LoginRequest, Token, UserCreate, UserOut, UserUpdate

from backend.services.audit import log_action
from backend.services.web_security import COOKIE, client_address, login_guard, set_files_cookie
from backend.utils import get_local_now

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _open_session(user: User, request: Request, response: Response) -> str:
    set_files_cookie(response, request, session_token(user, "files"), ACCESS_TOKEN_EXPIRE_HOURS * 3600)
    return session_token(user)


@router.post("/login", response_model=Token)
def login(data: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    address = client_address(request)
    seconds = login_guard.wait(address, data.username)
    if seconds:
        minutes = -(-seconds // 60)
        raise HTTPException(status_code=429, headers={"Retry-After": str(seconds)},
                            detail=f"Demasiados intentos fallidos. Espera {minutes} {'minuto' if minutes == 1 else 'minutos'} e inténtalo de nuevo.")
    user = authenticate_user(db, data.username, data.password)
    if not user:
        login_guard.failed(address, data.username)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Credenciales incorrectas")
    login_guard.passed(address, data.username)
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Esta cuenta está desactivada")
    user.last_login = get_local_now().replace(tzinfo=None)
    db.commit()
    return Token(access_token=_open_session(user, request, response), user=UserOut.model_validate(user))


@router.post("/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(COOKIE, path="/")


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    return db.query(User).all()


def _check_password(password: str):
    """Las mismas reglas que muestran las pantallas."""
    if len(password) < 8 or not all(re.search(kind, password) for kind in (r"[a-z]", r"[A-Z]", r"\d", r"[\W_]")):
        raise HTTPException(status_code=400, detail="La contraseña debe tener al menos 8 caracteres, con mayúsculas, minúsculas, números y símbolos")


def _set_access(db: Session, user: User, role: str, permissions, areas):
    """Deja la cuenta con ese rol, esos permisos y esas áreas. Con None se conservan, o se toman los del rol si cambió."""
    if permissions is None and role != user.role:
        permissions = ROLES[role]["permissions"]
    user.role = role
    if permissions is not None:
        extra = set(permissions) - set(ROLES[role].get("allowed", permissions))
        if extra:
            raise HTTPException(status_code=400, detail=f"{ROLES[role]['name']} no puede tener: {names(extra)}. Son permisos sobre toda la clínica.")
        user.permissions = permissions
    if not by_area(role):
        user.departments = []
    elif areas is not None:
        user.departments = db.query(Department).filter(Department.id.in_(areas)).order_by(Department.name).all()
        if len(user.departments) < len(set(areas)):
            raise HTTPException(status_code=400, detail="Una de las áreas ya no existe. Recarga la página.")
    if by_area(role) and not user.departments and (areas is not None or permissions is not None):
        raise HTTPException(status_code=400, detail="Elige al menos un área para esta cuenta")


def _set_employee(db: Session, user: User, employee_id: int):
    """Une la cuenta con su ficha de empleado. Con 0 queda sin ficha."""
    employee = db.get(Employee, employee_id) if employee_id else None
    if employee_id and not employee:
        raise HTTPException(status_code=400, detail="Ese empleado ya no existe. Recarga la página.")
    user.employee = employee


def _employee_name(user: User) -> str:
    return f"{user.employee.full_name} ({user.employee.employee_code})" if user.employee else "ninguna"


def _area_names(user: User) -> str:
    return ", ".join(d.name for d in user.departments) or "ninguna"


@router.get("/roles")
def list_roles(_: User = Depends(require_admin)):
    """Los roles y los permisos, como los muestra la pantalla de Usuarios."""
    return {"roles": [dict(role, id=id) for id, role in ROLES.items()],
            "groups": [dict(name=group, permissions=[dict(id=id, name=name, needs=needs) for id, (name, needs) in items.items()]) for group, items in GROUPS.items()]}


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(data: UserCreate, db: Session = Depends(get_db), current_user: User = Depends(require_admin)):
    _check_password(data.password)
    if db.query(User).filter(User.username == data.username).first():
        raise HTTPException(status_code=400, detail="El usuario ya existe")
    user = User(username=data.username, hashed_password=get_password_hash(data.password), full_name=data.full_name,
                force_password_change=data.force_password_change)
    _set_access(db, user, data.role, data.permissions, data.areas or [])
    _set_employee(db, user, data.employee_id or 0)
    db.add(user)
    db.commit()
    db.refresh(user)
    granted = "todos los permisos" if user.role == "admin" else names(user.permissions) or "ningún permiso"
    log_action(db, current_user.id, "CREATE", "User", str(user.id), f"Cuenta creada: {user.full_name} ({user.username}), {user.role_name}, con {granted}{f'. Áreas: {_area_names(user)}' if by_area(user.role) else ''}{f'. Ficha de empleado: {_employee_name(user)}' if user.employee else ''}")
    return user


@router.put("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, data: UserUpdate, request: Request, response: Response, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Un administrador cambia cualquier cuenta. Los demás, solo su nombre y su contraseña."""
    own, is_admin = user_id == current_user.id, current_user.role == "admin"
    if not is_admin and (not own or any(value is not None for value in (data.role, data.is_active, data.permissions, data.areas, data.employee_id))):
        raise HTTPException(status_code=403, detail="Solo un administrador puede hacer esto")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if own and (data.role not in (None, "admin") and is_admin or data.is_active is False):
        # Quien hace el cambio es un administrador activo: así siempre queda al menos uno
        raise HTTPException(status_code=400, detail="No puedes quitarte el rol de administrador ni suspender tu propia cuenta. Pídeselo a otro administrador.")
    if own and user.employee_id and data.employee_id not in (None, user.employee_id):
        raise HTTPException(status_code=400, detail="No puedes cambiar tu propia ficha de empleado. Pídeselo a otro administrador.")
    if data.password is not None:
        _check_password(data.password)

    changes = []
    if data.full_name is not None and data.full_name != user.full_name:
        changes.append(f"nombre de «{user.full_name}» a «{data.full_name}»")
        user.full_name = data.full_name
    if data.employee_id is not None and data.employee_id != (user.employee_id or 0):
        linked = _employee_name(user)
        _set_employee(db, user, data.employee_id)
        changes.append(f"ficha de empleado: {_employee_name(user)} (antes, {linked})")
    before, role, areas = set(user.permissions), user.role_name, _area_names(user)
    if any(value is not None for value in (data.role, data.permissions, data.areas)):
        _set_access(db, user, data.role or user.role, data.permissions, data.areas)
    if user.role_name != role:
        changes.append(f"rol de «{role}» a «{user.role_name}»")
    if _area_names(user) != areas:
        changes.append(f"áreas: {_area_names(user)} (antes, {areas})")
    after = set(user.permissions)
    if after - before:
        changes.append(f"se le dio: {names(after - before)}")
    if before - after:
        changes.append(f"se le quitó: {names(before - after)}")
    if data.is_active is not None and data.is_active != user.is_active:
        changes.append("cuenta activada" if data.is_active else "cuenta suspendida")
        user.is_active = data.is_active
    if data.password is not None:
        user.hashed_password = get_password_hash(data.password)
        changes.append("contraseña cambiada")
    if data.force_password_change is not None and (is_admin or data.force_password_change is False):
        user.force_password_change = data.force_password_change

    db.commit()
    db.refresh(user)
    if changes:
        log_action(db, current_user.id, "UPDATE", "User", str(user.id), f"Cuenta de {user.full_name} ({user.username}): {'; '.join(changes)}")
    if data.password is not None and own:
        # Las demás sesiones se cierran; la de quien la cambió sigue abierta
        response.headers["X-Session-Token"] = _open_session(user, request, response)
    return user


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_admin)):
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="No puedes eliminar tu propia cuenta")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    text = f"Cuenta eliminada: {user.full_name} ({user.username}), {user.role_name}"
    db.delete(user)
    db.commit()
    log_action(db, current_user.id, "DELETE", "User", str(user_id), text)
