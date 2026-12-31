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

METHODS = {"face": "Facial", "card": "Tarjeta", "qr": "Código QR", "fingerprint": "Huella", "manual": "Manual"}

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
