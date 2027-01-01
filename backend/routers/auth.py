"""Router de autenticación: login, logout, perfil."""
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from backend.auth import authenticate_user, session_token, get_current_user, get_password_hash, require_admin
from backend.config import ACCESS_TOKEN_EXPIRE_HOURS
from backend.database import get_db
from backend.models import User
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


# Como se llaman en la pantalla de Usuarios
ROLES = {"admin": "Súper administrador", "hr_admin": "Gestor de RR. HH.", "viewer": "Auditor"}
PERMISSIONS = {
    "perm_view_employees": "Ver empleados", "perm_export_reports": "Exportar reportes", "perm_manage_employees": "Gestionar empleados",
    "perm_manage_schedules": "Gestionar horarios", "perm_manage_attendance": "Gestionar asistencia", "perm_sync_device": "Sincronizar las terminales",
    "perm_manage_settings": "Cambiar reglas de asistencia", "perm_manage_device": "Configurar las terminales",
}


def _permissions(user) -> str:
    return "todos los permisos" if user.role == "admin" else ", ".join(name for field, name in PERMISSIONS.items() if getattr(user, field)) or "ningún permiso"


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(data: UserCreate, db: Session = Depends(get_db), current_user: User = Depends(require_admin)):
    _check_password(data.password)
    if db.query(User).filter(User.username == data.username).first():
        raise HTTPException(status_code=400, detail="El usuario ya existe")
    user = User(username=data.username, hashed_password=get_password_hash(data.password), full_name=data.full_name, role=data.role,
                force_password_change=data.force_password_change, **{field: getattr(data, field) for field in PERMISSIONS})
    db.add(user)
    db.commit()
    db.refresh(user)
    log_action(db, current_user.id, "CREATE", "User", str(user.id), f"Cuenta creada: {user.full_name} ({user.username}), {ROLES[user.role]}, con {_permissions(user)}")
    return user


@router.put("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, data: UserUpdate, request: Request, response: Response, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Un administrador cambia cualquier cuenta. Los demás, solo su nombre y su contraseña."""
    own, is_admin = user_id == current_user.id, current_user.role == "admin"
    access = {field: value for field in ("role", "is_active", *PERMISSIONS) if (value := getattr(data, field)) is not None}
    if not is_admin and (not own or access):
        raise HTTPException(status_code=403, detail="Solo un administrador puede hacer esto")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if own and (access.get("role", "admin") != "admin" or access.get("is_active") is False):
        # Quien hace el cambio es un administrador activo: así siempre queda al menos uno
        raise HTTPException(status_code=400, detail="No puedes quitarte el rol de administrador ni suspender tu propia cuenta. Pídeselo a otro administrador.")
    if data.password is not None:
        _check_password(data.password)

    changes = []
    if data.full_name is not None and data.full_name != user.full_name:
        changes.append(f"nombre de «{user.full_name}» a «{data.full_name}»")
        user.full_name = data.full_name
    if "role" in access and access["role"] != user.role:
        changes.append(f"rol de «{ROLES.get(user.role, user.role)}» a «{ROLES[access['role']]}»")
    for text, value in (("se le dio", True), ("se le quitó", False)):
        names = [name for field, name in PERMISSIONS.items() if access.get(field) is value and bool(getattr(user, field)) != value]
        if names:
            changes.append(f"{text}: {', '.join(names)}")
    if "is_active" in access and access["is_active"] != user.is_active:
        changes.append("cuenta activada" if access["is_active"] else "cuenta suspendida")
    for field, value in access.items():
        setattr(user, field, value)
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
    text = f"Cuenta eliminada: {user.full_name} ({user.username}), {ROLES.get(user.role, user.role)}"
    db.delete(user)
    db.commit()
    log_action(db, current_user.id, "DELETE", "User", str(user_id), text)
