import re
from datetime import datetime
from zoneinfo import ZoneInfo
from backend.config import TIMEZONE

def get_local_now():
    """Retorna el datetime actual en la zona horaria configurada (con zona horaria)."""
    return datetime.now(ZoneInfo(TIMEZONE))

def to_local_datetime(dt: datetime):
    """Convierte un datetime (aware o naive) a la zona horaria local."""
    if dt.tzinfo:
        return dt.astimezone(ZoneInfo(TIMEZONE))
    # Si es naive, asumimos que viene en UTC (común en dispositivos) y lo pasamos a local
    return dt.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo(TIMEZONE))


# ── Con qué se identificó la persona ──────────────────────────────────────────

METHODS = {"face": "Facial", "card": "Tarjeta", "qr": "Credencial QR", "fingerprint": "Huella", "manual": "Manual"}

# Lecturas aceptadas según los códigos de Hikvision (tarjeta, huella, rostro, número y sus combinaciones).
# Las rechazadas también pueden traer el número de la persona, por ejemplo la 104: no se comprobó que fuera un rostro real.
ACCESS_GRANTED = {1, 2, 38, 40, 43, 46, 54, 57, 60, 63, 66, 69, 72, 75, 77, 101}
_REJECTED = {76: "La terminal no reconoció el rostro", 104: "No se verificó que fuera un rostro real"}


def rejected_reading(raw_data: str | None) -> str | None:
    """Por qué el equipo rechazó esa lectura, o None si la aceptó o no viene de un equipo. La marca cuenta igual."""
    found = re.search(r'"minor": ?(\d+)', raw_data or "")
    code = int(found.group(1)) if found else None
    return None if code is None or code in ACCESS_GRANTED else _REJECTED.get(code, f"La terminal rechazó la lectura (código {code})")


# Código de la lectura -> método usado. 76 y 104 son rostros que el equipo no aceptó
_METHOD_CODES = {1: "card", 2: "card", 38: "fingerprint", 75: "face", 76: "face", 104: "face"}
_METHOD_WORDS = {"card": ("card",), "fingerprint": ("fp", "fprint", "finger"), "face": ("face",)}


def auth_method_of(event: dict, qr_enabled: bool = False):
    """Método que usó la persona, según el código de la lectura. None si el equipo no lo dice.

    `currentVerifyMode` no sirve para saberlo: son todos los métodos que el equipo permite (rostro, huella, tarjeta o
    clave). Solo se mira si falta el código conocido y nombra un único método. El QR se lee como el número de una tarjeta.
    """
    method = _METHOD_CODES.get(event.get("minor"))
    if not method:
        allowed = str(event.get("currentVerifyMode") or "").lower()
        named = [name for name, words in _METHOD_WORDS.items() if any(word in allowed for word in words)]
        method = named[0] if len(named) == 1 and "pw" not in allowed else None
    return "qr" if method == "card" and qr_enabled else method
