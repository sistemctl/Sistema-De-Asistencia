"""Protecciones de la web: sesión para fotos y tiempo real, límite de intentos al entrar y cabeceras del navegador."""
import ipaddress
import logging
import threading
import time
from typing import Optional

from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection

logger = logging.getLogger(__name__)

# ── Dirección real de quien entra ─────────────────────────────────────────────
# Desde internet todo llega por el túnel de Cloudflare, que corre en Docker en este mismo servidor.
TUNNEL = [ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("172.16.0.0/12"), ipaddress.ip_network("::1/128")]


def _from_tunnel(request: HTTPConnection) -> bool:
    try:
        address = ipaddress.ip_address(request.client.host)
    except (AttributeError, ValueError):
        return False
    return any(address in network for network in TUNNEL)


def client_address(request: HTTPConnection) -> str:
    """La cabecera de Cloudflare solo se cree si el pedido llegó por el túnel: en la red local cualquiera podría inventarla."""
    host = request.client.host if request.client else "desconocida"
    return (request.headers.get("cf-connecting-ip") or host) if _from_tunnel(request) else host


def is_https(request: HTTPConnection) -> bool:
    return request.url.scheme in ("https", "wss") or request.headers.get("x-forwarded-proto", "").startswith("https")


# ── Intentos de contraseña ────────────────────────────────────────────────────

class LoginGuard:
    """Tras varios fallos seguidos hay que esperar. Se cuenta por usuario desde cada dirección, y por dirección en total.

    No se bloquea la cuenta para todos: así nadie puede dejar por fuera a otra persona fallando a propósito.
    """
    WINDOW = 15 * 60
    PER_USER = 5
    PER_ADDRESS = 30

    def __init__(self):
        self._lock = threading.Lock()
        self._failures = {}  # clave -> momentos de los fallos

    @staticmethod
    def _keys(address: str, username: str):
        return (address, username.strip().lower()[:100]), (address,)

    def _recent(self, key, now):
        recent = [t for t in self._failures.get(key, ()) if now - t < self.WINDOW]
        if recent:
            self._failures[key] = recent
        else:
            self._failures.pop(key, None)
        return recent

    def wait(self, address: str, username: str) -> int:
        """Segundos que faltan para poder intentar de nuevo. 0 si puede."""
        now = time.monotonic()
        with self._lock:
            waits = [recent[-limit] + self.WINDOW - now for key, limit in zip(self._keys(address, username), (self.PER_USER, self.PER_ADDRESS))
                     if len(recent := self._recent(key, now)) >= limit]
        return int(max(waits, default=-1)) + 1

    def failed(self, address: str, username: str):
        now = time.monotonic()
        with self._lock:
            if len(self._failures) > 20000:  # un ataque desde muchas direcciones no debe llenar la memoria
                for key in list(self._failures):
                    self._recent(key, now)
            for key in self._keys(address, username):
                self._failures.setdefault(key, []).append(now)
        logger.warning(f"Contraseña incorrecta para «{username[:60]!r}» desde {address}")

    def passed(self, address: str, username: str):
        with self._lock:
            self._failures.pop(self._keys(address, username)[0], None)


login_guard = LoginGuard()


# ── Sesión para lo que el navegador pide solo ─────────────────────────────────
# Una imagen o el canal en tiempo real no pueden enviar el encabezado de la sesión. Para ellos hay una cookie que
# solo sirve para eso: los datos y los cambios la ignoran, así que otra página no puede aprovecharla.
COOKIE = "asistencia_archivos"


def set_files_cookie(response, request: HTTPConnection, token: str, seconds: int):
    response.set_cookie(COOKIE, token, max_age=seconds, path="/", httponly=True, samesite="strict", secure=is_https(request))


def user_from_cookie(connection: HTTPConnection) -> Optional[object]:
    """Usuario de la cookie, o None. Consulta la base: no llamarla directamente desde código asíncrono."""
    token = connection.cookies.get(COOKIE)
    if not token:
        return None
    from fastapi import HTTPException

    from backend import auth, database
    db = database.SessionLocal()
    try:
        return auth.user_from_token(db, token, scope="files")
    except HTTPException:
        return None
    finally:
        db.close()


# ── Cabeceras ─────────────────────────────────────────────────────────────────

POLICY = "; ".join((
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline'",  # los botones de las pantallas usan onclick="..."
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    "connect-src 'self' ws: wss:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'self'",
))
SVG_POLICY = "default-src 'none'; style-src 'unsafe-inline'; sandbox"  # un SVG abierto aparte podría traer código


class SecurityHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        https = is_https(HTTPConnection(scope))

        async def with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("Content-Security-Policy", POLICY)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "SAMEORIGIN")
                headers.setdefault("Referrer-Policy", "same-origin")
                headers.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
                if https:
                    headers.setdefault("Strict-Transport-Security", "max-age=15552000")
            await send(message)
        await self.app(scope, receive, with_headers)
