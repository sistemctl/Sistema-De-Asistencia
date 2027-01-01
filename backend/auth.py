"""
Módulo de autenticación: JWT, bcrypt y dependencia de usuario actual.
"""
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from backend.config import SECRET_KEY, ALGORITHM, ACCESS_TOKEN_EXPIRE_HOURS
from backend.database import get_db
from backend.models import User
from backend.permissions import NAMES, by_area
from backend.services import area_scope

# ── Configuración ─────────────────────────────────────────────────────────────
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


# ── Contraseñas ───────────────────────────────────────────────────────────────

def _key(password: str) -> bytes:
    """bcrypt solo usa los primeros 72 bytes. Se recortan aquí, como siempre se hizo, para que las contraseñas largas sigan sirviendo."""
    return password.encode("utf-8")[:72]


def get_password_hash(password: str) -> str:
    return bcrypt.hashpw(_key(password), bcrypt.gensalt(12)).decode("ascii")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(_key(plain_password), hashed_password.encode("ascii"))
    except ValueError:  # lo guardado no es una contraseña cifrada
        return False


# ── Tokens JWT ────────────────────────────────────────────────────────────────

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o expirado",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _password_mark(user: User) -> str:
    """Cambia con la contraseña: así, al cambiarla se cierran las sesiones que quedaron abiertas en otros equipos."""
    return hashlib.sha256(user.hashed_password.encode()).hexdigest()[:16]


def session_token(user: User, scope: str = "app") -> str:
    """scope: «app» para los datos; «files» solo para ver fotos y recibir las marcas en vivo."""
    return create_access_token({"sub": user.username, "scope": scope, "pwd": _password_mark(user)})


def user_from_token(db: Session, token: str, scope: str = "app") -> User:
    payload = decode_token(token)
    username = payload.get("sub")
    if not username or payload.get("scope") != scope:
        raise HTTPException(status_code=401, detail="Token inválido")
    user = db.query(User).filter(User.username == username).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Usuario no encontrado o inactivo")
    if payload.get("pwd") != _password_mark(user):
        raise HTTPException(status_code=401, detail="La contraseña cambió. Vuelve a iniciar sesión.")
    user.scope = area_scope.limit(db, user)  # desde aquí, esta sesión de la base solo ve a los empleados de sus áreas
    return user


# ── Dependencias FastAPI ──────────────────────────────────────────────────────

def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    return user_from_token(db, token)


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Solo un administrador puede hacer esto")
    return current_user


require_admin.permission = "admin"


def can(user: User, permission: str) -> bool:
    return permission in user.permissions


def require(permission: str, everyone: bool = False):
    """Exige un permiso de backend/permissions.py. «.permission» le dice a las pruebas qué pide cada ruta.
    everyone: para lo que es de toda la clínica. No lo puede usar una cuenta limitada por áreas."""
    if permission not in NAMES:
        raise ValueError(f"No existe el permiso {permission}")

    def dep(current_user: User = Depends(get_current_user)) -> User:
        if not can(current_user, permission):
            raise HTTPException(status_code=403, detail=f"Tu cuenta no tiene el permiso «{NAMES[permission]}»")
        if everyone and by_area(current_user.role):
            raise HTTPException(status_code=403, detail="Esto es de toda la clínica: solo lo cambia una cuenta que no esté limitada por áreas")
        return current_user
    dep.permission, dep.everyone = permission, everyone
    return dep


_NO_USER_HASH = get_password_hash("nadie entra con esta")


def authenticate_user(db: Session, username: str, password: str) -> Optional[User]:
    user = db.query(User).filter(User.username == username).first()
    # Se compara siempre: si no, la rapidez de la respuesta diría qué usuarios existen
    valid = verify_password(password, user.hashed_password if user else _NO_USER_HASH)
    return user if user and valid else None
