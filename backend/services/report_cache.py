"""Guarda unos segundos los cálculos de asistencia, para no repetirlos en cada página, tarjeta o lista de la misma pantalla.

Se descartan en cuanto se guarda algo que pueda cambiarlos: una marcación, una justificación, un horario, un empleado o la
configuración. El límite de tiempo cubre lo que depende de la hora (quién sigue en turno) y los cambios hechos por fuera del sistema.
Los resultados se comparten: quien los recibe no debe modificarlos.
"""
import re
import threading
import time
from collections import OrderedDict

from sqlalchemy import event

from backend.services import area_scope

SECONDS = 30
MAX_ROWS = 80_000  # en total: unos siete meses de todo el personal, cerca de 130 MB
# Se escriben todo el tiempo y no cambian ningún cálculo
UNRELATED = {"sync_logs", "device_config", "audit_logs", "access_records", "users", "employee_device_sync", "device_pending_deletions",
             "device_finger_deletions", "device_access_people", "device_access_departments", "device_access_positions", "user_areas", "correction_requests", "custom_roles"}
_TABLE = re.compile(r'\s*(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+(?:public\.)?"?(\w+)', re.I)

_lock = threading.Lock()
_kept = OrderedDict()  # clave -> (momento, resultado, cuántas filas)
_running = {}          # clave -> candado: dos pedidos iguales a la vez hacen un solo cálculo
_version, _cleaner = 0, None
_writing = threading.local()  # si este hilo tiene cambios sin confirmar


def clear():
    global _version
    with _lock:
        _version += 1
        _kept.clear()


def _settled(*_):
    """Terminó la operación de este hilo: desde ahora los demás ven (o ya no verán) lo que escribió."""
    if getattr(_writing, "active", False):
        _writing.active = False
        clear()


def watch(engine, sessions):
    """Descarta lo guardado cuando cambian los datos: al escribir, y otra vez después de confirmar, que es cuando los demás lo ven."""
    @event.listens_for(engine, "before_cursor_execute")
    def written(conn, cursor, statement, parameters, context, many):
        if statement[:6].upper() == "SELECT":
            return
        found = _TABLE.match(statement)
        if found and found[1].lower() not in UNRELATED:
            _writing.active = conn.info["report_data_changed"] = True
            clear()

    @event.listens_for(engine, "commit")
    def confirming(conn):  # llega justo antes de confirmar; quien confirma puede ser otro hilo
        if conn.info.pop("report_data_changed", False):
            _writing.active = True

    @event.listens_for(engine, "rollback")
    def undone(conn):
        conn.info.pop("report_data_changed", None)
        _settled()

    event.listen(sessions, "after_commit", _settled)
    event.listen(sessions, "after_rollback", _settled)


def _forget_old():
    """Libera la memoria de lo que ya venció, aunque nadie vuelva a pedir nada."""
    global _cleaner
    with _lock:
        now = time.monotonic()
        for key in [k for k, kept in _kept.items() if now - kept[0] >= SECONDS]:
            del _kept[key]
        _cleaner = _next_cleaning() if _kept else None


def _next_cleaning() -> threading.Timer:
    timer = threading.Timer(SECONDS, _forget_old)
    timer.daemon = True
    timer.start()
    return timer


def remember(db, key, calculate, weight=len):
    """El resultado de ese cálculo, guardado o recién hecho. weight dice cuántas filas ocupa.
    Quien está limitado por áreas solo comparte resultados con quien tiene las mismas."""
    global _cleaner
    key = (area_scope.of(db), *key)
    if getattr(_writing, "active", False):
        return calculate()  # incluye cambios sin confirmar: solo valen para quien los hizo
    with _lock:
        mine = _running.setdefault(key, [threading.Lock(), 0])
        mine[1] += 1
    try:
        with mine[0]:
            with _lock:
                found, version = _kept.get(key), _version
                if found and time.monotonic() - found[0] < SECONDS:
                    return found[1]
            rows = calculate()
            with _lock:
                size = weight(rows)
                if version == _version and size <= MAX_ROWS:
                    _kept.pop(key, None)
                    _kept[key] = (time.monotonic(), rows, size)
                    while sum(kept[2] for kept in _kept.values()) > MAX_ROWS:
                        _kept.popitem(last=False)
                    _cleaner = _cleaner or _next_cleaning()
            return rows
    finally:
        with _lock:
            mine[1] -= 1
            if not mine[1]:
                _running.pop(key, None)
