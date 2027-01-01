"""Marcas al instante: escucha a cada biométrico activo y descarga sus marcas apenas alguien se identifica.

El aviso del equipo solo dice «hay algo nuevo»; las marcas se guardan con la descarga de siempre. Es así porque, al
conectarse, el equipo repite primero los avisos que nadie había recibido, aunque sean de hace meses. Mientras se pone al
día, o si el canal falla, se le pregunta cada POLL segundos. La descarga periódica completa sigue como respaldo.
"""
import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import requests
from requests.auth import HTTPDigestAuth

from backend.database import SessionLocal
from backend.services import devices

logger = logging.getLogger(__name__)

POLL = 5              # segundos entre consultas mientras el canal no está al día
HEARTBEAT = 5         # segundos entre señales de vida del equipo cuando no hay avisos
SILENCE = 30          # sin nada en este tiempo, la conexión se da por perdida
RETRY = (5, 300)      # primera espera y espera máxima para volver a conectar
WRONG_PASSWORD = 1800 # insistir con una contraseña rechazada puede bloquear el equipo
RECENT = timedelta(minutes=2)

SUBSCRIBE = ('<?xml version="1.0" encoding="UTF-8"?><SubscribeEvent version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema">'
             f"<heartbeat>{HEARTBEAT}</heartbeat><eventMode>all</eventMode></SubscribeEvent>")

_listeners = {}
_lock = threading.Lock()


def read_parts(response):
    """Avisos del equipo, uno por uno, en cuanto llegan."""
    buffer = b""
    while True:
        chunk = response.raw.read1(65536)
        if not chunk:
            return
        buffer += chunk
        while (end := buffer.find(b"\r\n\r\n")) >= 0:
            length = re.search(rb"Content-Length:\s*(\d+)", buffer[:end], re.I)
            start = end + 4
            size = int(length.group(1)) if length else 0
            if len(buffer) < start + size:
                break
            body, buffer = buffer[start:start + size], buffer[start + size:]
            if body.lstrip()[:1] == b"{":
                try:
                    yield json.loads(body.decode("utf-8", "replace"))
                except ValueError:
                    logger.debug("Aviso del biométrico que no se pudo leer")


class Listener:
    def __init__(self, device_id: int, address: tuple):
        self.device_id, self.address = device_id, address
        self.state = "connecting"  # connecting | catching_up | live | password
        self.stopped, self.wake = threading.Event(), threading.Event()
        for job in (self._listen, self._download):
            threading.Thread(target=job, daemon=True, name=f"biometrico-{device_id}{job.__name__}").start()

    def stop(self):
        self.stopped.set()
        self.wake.set()

    def _listen(self):
        ip, port, username, password = self.address
        wait = RETRY[0]
        while not self.stopped.is_set():
            began = time.monotonic()
            try:
                with requests.Session() as session, session.post(
                        f"http://{ip}:{port}/ISAPI/Event/notification/subscribeEvent", data=SUBSCRIBE, headers={"Content-Type": "application/xml"},
                        auth=HTTPDigestAuth(username, password), stream=True, timeout=(5, SILENCE)) as response:
                    if response.status_code == 401:
                        self.state = "password"
                        logger.warning(f"El biométrico {self.device_id} rechazó la contraseña del canal de avisos")
                        self.stopped.wait(WRONG_PASSWORD)
                        continue
                    response.raise_for_status()
                    self.state = "catching_up"
                    for event in read_parts(response):
                        if self.stopped.is_set():
                            return
                        self._heard(event)
            except Exception as e:
                logger.debug(f"Canal de avisos del biométrico {self.device_id} interrumpido: {e}")
            self.state = "connecting"
            self.wake.set()  # desde ya se le pregunta cada POLL segundos
            wait = RETRY[0] if time.monotonic() - began > 60 else min(wait * 2, RETRY[1])
            self.stopped.wait(wait)

    def _heard(self, event: dict):
        if event.get("eventType") == "heartBeat":  # solo la envía cuando ya no tiene avisos atrasados
            self.state = "live"
            return
        try:
            when = datetime.fromisoformat(event.get("dateTime", "").replace("Z", "+00:00"))
            if when.astimezone(timezone.utc) > datetime.now(timezone.utc) - RECENT:
                self.state = "live"
        except ValueError:
            pass
        detail = event.get("AccessControllerEvent") or {}
        if self.state == "live" and (detail.get("employeeNoString") or detail.get("employeeNo")):
            self.wake.set()

    def _download(self):
        from backend.services.scheduler import quick_sync
        while not self.stopped.is_set():
            called = self.wake.wait(60 if self.state == "live" else POLL)
            self.wake.clear()
            if self.stopped.is_set() or not (called or self.state != "live"):
                continue
            try:
                new = quick_sync(self.device_id)
                if called and new is None:      # hay otra descarga en curso: se hace al terminar
                    self.wake.set()
                elif called and new == 0:       # el aviso puede llegar un instante antes que la marca
                    self.stopped.wait(1.5)
                    quick_sync(self.device_id)
            except Exception as e:
                logger.error(f"Descarga al instante del biométrico {self.device_id}: {e}")
            self.stopped.wait(1)                # varias marcas seguidas se descargan juntas


def refresh():
    """Escucha a los equipos activos y deja de escuchar a los demás. Se llama cada pocos segundos."""
    db = SessionLocal()
    try:
        main = devices.get_device(db)
        wanted = {d.id: (d.ip_address, d.port, d.username, d.password) for d in devices.active_devices(db)} if main and main.automatic_sync_enabled is not False else {}
    finally:
        db.close()
    with _lock:
        for device_id, listener in list(_listeners.items()):
            if wanted.get(device_id) != listener.address:
                listener.stop()
                del _listeners[device_id]
        for device_id, address in wanted.items():
            if device_id not in _listeners:
                _listeners[device_id] = Listener(device_id, address)


def stop():
    with _lock:
        for listener in _listeners.values():
            listener.stop()
        _listeners.clear()


def mode(device_id: int) -> str:
    """Cómo llegan las marcas de un equipo ahora: live (al instante), poll (cada POLL segundos) o interval (descarga periódica)."""
    from backend.services.scheduler import can_hurry
    listener = _listeners.get(device_id)
    if not listener or not can_hurry(device_id):
        return "interval"
    return "live" if listener.state == "live" else "poll"
