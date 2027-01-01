"""Marcas al instante y estado de los biométricos, con equipos simulados y una base temporal.

Uso: venv/bin/python tests/test_terminals.py
"""
import threading
import time
from datetime import timedelta

from simulator import TODAY, D, Fake, M, S, app, finish, fresh, get_current_user, ok

from fastapi.testclient import TestClient

from backend.routers import device as R
from backend.services import live

live.POLL, live.RETRY, live.WRONG_PASSWORD = 1, (0.2, 1), 3600
one, two, door = Fake(), Fake(), Fake()
D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
db.add(M.SystemConfig(entry_tolerance_minutes=10, exit_tolerance_minutes=10))
user = M.User(username="prueba", hashed_password="x", full_name="x", role="admin", is_active=True)
db.add(user)
for i, (fake, purpose) in enumerate(((one, "attendance"), (two, "attendance"), (door, "access")), 1):
    db.add(M.DeviceConfig(id=i, name=f"Equipo {i}", ip_address="127.0.0.1", port=fake.port, username="x", password="x", is_active=True, purpose=purpose, is_online=True,
                          sync_interval_minutes=1, automatic_sync_enabled=True, last_successful_sync=TODAY - timedelta(minutes=3)))
db.flush()
for i in range(1, 61):
    db.add(M.Employee(employee_code=f"{1000 + i}", device_user_id=f"{1000 + i}", first_name=f"Nombre{i}", last_name="Prueba", is_active=True, synced_to_device=True))
db.flush()
for e in db.query(M.Employee):
    for d in (1, 2):
        db.add(M.EmployeeDeviceSync(employee_id=e.id, device_id=d, synced=True))
    for fake in (one, two):
        fake.users[e.device_user_id] = dict(name=e.full_name)
db.commit()
db.close()
app.dependency_overrides[get_current_user] = lambda: fresh().get(M.User, 1)
api = TestClient(app)


def count(device_id, code=None, table=M.AttendanceRecord):
    q = fresh().query(table).filter(table.device_id == device_id)
    return (q.filter(table.device_user_id == code) if code else q).count()


def wait(condition, seconds=10.0):
    began = time.monotonic()
    while time.monotonic() - began < seconds:
        if condition():
            return time.monotonic() - began
        time.sleep(0.05)
    return None


def state(device_id):
    return live._listeners[device_id].state if device_id in live._listeners else None


def logins(fake):
    return fake.stream_logins


# ── Al instante ───────────────────────────────────────────────────────────────
live.refresh()
ok("escucha a los tres equipos", wait(lambda: all(state(i) == "live" for i in (1, 2, 3))) is not None, [state(i) for i in (1, 2, 3)])
one.identify(1, "1001")
time.sleep(1.5)
ok("sin una descarga completa buena no se descarga nada", count(1) == 0 and live.mode(1) == "interval", (count(1), live.mode(1)))
S.sync_job()
ok("la descarga completa trae la marca y habilita las rápidas", count(1) == 1 and [live.mode(i) for i in (1, 2, 3)] == ["live"] * 3, [live.mode(i) for i in (1, 2, 3)])
two.identify(1, "1002")
took = wait(lambda: count(2, "1002") == 1)
ok("una marca se guarda en menos de 3 segundos", took is not None and took < 3, took)
ok("y queda en el historial de descargas", wait(lambda: fresh().query(M.SyncLog).filter_by(device_id=2, events_new=1, status="success").count() == 1) is not None)
door.identify(1, "1003")
took = wait(lambda: count(3, "1003", M.AccessRecord) == 1)
ok("la puerta también, aparte de la asistencia", took is not None and took < 3 and count(3) == 0, took)
logs = fresh().query(M.SyncLog).count()
one.notice(TODAY)
time.sleep(1)
ok("un aviso sin persona no provoca descargas", fresh().query(M.SyncLog).count() == logs)
one.notice(one.now().replace(tzinfo=None), "1004")
time.sleep(0.4)
one.mark(4, one.now().replace(tzinfo=None, microsecond=0), "1004")
ok("si el aviso llega antes que la marca, se vuelve a mirar", wait(lambda: count(1, "1004") == 1, 4) is not None)

# ── Muchas a la vez y descargas cruzadas ──────────────────────────────────────
before = len(one.calls)
for i in range(50):
    one.identify(100 + i, f"{1011 + i}")
    time.sleep(0.02)
ok("50 marcas seguidas, todas una sola vez", wait(lambda: count(1) == 52) is not None, count(1))
ok("y se agrupan en pocas descargas", len([c for c in one.calls[before:] if "AcsEvent" in c[1]]) <= 12, len(one.calls) - before)
S._sync_lock.acquire()
two.identify(2, "1005")
time.sleep(1.5)
held = count(2, "1005")
S._sync_lock.release()
ok("con otra descarga en curso espera y la hace después", held == 0 and wait(lambda: count(2, "1005") == 1, 4) is not None, held)
threads = [threading.Thread(target=S.sync_job) for _ in range(3)] + [threading.Thread(target=S.quick_sync, args=(2,)) for _ in range(3)]
two.identify(3, "1006")
[t.start() for t in threads]
[t.join() for t in threads]
ok("descargas simultáneas no duplican", wait(lambda: count(2, "1006") == 1, 3) is not None and count(2) == 3, count(2))

# ── Cortes ────────────────────────────────────────────────────────────────────
one.stream = False
ok("si se corta el canal se pregunta cada pocos segundos", wait(lambda: live.mode(1) == "poll", 5) is not None, live.mode(1))
one.mark(201, one.now().replace(tzinfo=None, microsecond=0), "1007")
ok("y la marca llega igual", wait(lambda: count(1, "1007") == 1, 5) is not None)
one.stream = True
ok("vuelve a escuchar solo", wait(lambda: state(1) == "live", 8) is not None, state(1))
one.online = False
one.mark(202, one.now().replace(tzinfo=None, microsecond=0), "1008")
S.sync_job()
ok("equipo apagado: sin conexión y sin descargas rápidas", live.mode(1) == "interval" and not fresh().get(M.DeviceConfig, 1).is_online)
two.identify(4, "1008")
ok("los demás siguen al instante", wait(lambda: count(2, "1008") == 1, 3) is not None)
one.online = True
S.sync_job()
ok("al volver recupera lo que se marcó mientras tanto", count(1, "1008") == 1 and wait(lambda: live.mode(1) == "live", 8) is not None, live.mode(1))
two.clock_error, two.clock_locked = 7200, True
S.sync_job()
ok("con la hora mala no hay descargas rápidas", live.mode(2) == "interval")
two.clock_error, two.clock_locked = 0, False
S.sync_job()

# ── Avisos viejos ─────────────────────────────────────────────────────────────
total = count(1)
one.stream = False
wait(lambda: state(1) == "connecting", 5)
one.heartbeat = 1.5
for i in range(300):
    one.notice(TODAY - timedelta(days=130, minutes=i), "1001")
one.stream = True
wait(lambda: state(1) == "catching_up", 5)
seen = state(1)
ok("los avisos viejos no crean marcas ni cuentan como al día", wait(lambda: not one.pending, 20) is not None and seen == "catching_up" and count(1) == total, (seen, count(1), total))
ok("al terminar de repetirlos queda al instante", wait(lambda: state(1) == "live", 5) is not None, state(1))

# ── Configuración ─────────────────────────────────────────────────────────────
two.auth = False
two.stream = False
before = logins(two)
wait(lambda: state(2) == "password", 6)
at = logins(two)
time.sleep(2)
ok("contraseña rechazada: un solo intento y no insiste", state(2) == "password" and logins(two) == at, (state(2), logins(two) - before))
two.auth = two.stream = True
api.put("/api/device/config?device_id=2", json=dict(password="nueva"))
live.refresh()
S.sync_job()
ok("al cambiar la contraseña vuelve a escuchar", wait(lambda: live.mode(2) == "live", 5) is not None, state(2))
s = D.SessionLocal()
s.get(M.DeviceConfig, 2).is_active = False
s.commit()
live.refresh()
ok("en pausa deja de escuchar", state(2) is None and wait(lambda: two.streams == 0, 6) is not None, (state(2), two.streams))
s.get(M.DeviceConfig, 2).is_active = True
s.get(M.DeviceConfig, 1).automatic_sync_enabled = False
s.commit()
live.refresh()
ok("sin descarga automática no escucha a ninguno", not live._listeners)
s.get(M.DeviceConfig, 1).automatic_sync_enabled = True
s.commit()

# ── Estado ────────────────────────────────────────────────────────────────────
live.refresh()
wait(lambda: state(1) == "live", 5)
s.query(M.SyncLog).delete()
now = TODAY.replace(second=0)


def log(minutes, status="success", device_id=1):
    s.add(M.SyncLog(device_id=device_id, started_at=now - timedelta(minutes=minutes), status=status))


for m in (0, 1, 2, 62, 63, 64, 1000, 1001, 60 * 24 * 40):
    log(m)
for m in range(5, 60):
    log(m, "offline")
log(500, device_id=2)
log(1002, device_id=None)
s.commit()
one.faces.add("1001")
R._details.clear()
d = api.get("/api/device/detail?device_id=1").json()
ok("períodos sin descarga, con su motivo", [(g["reason"], g["end"] is not None) for g in d["gaps"]] == [("offline", True), ("stopped", True)], d["gaps"])
ok("no mezcla equipos", len(api.get("/api/device/detail?device_id=2").json()["gaps"]) == 1)
ok("cómo llegan, última marca y contenido", (d["mode"], bool(d["last_mark"]), d["contents"]["users"], d["contents"]["faces"], d["contents"]["capacity"]) == ("live", True, 60, 1, 1000), d)
asked = len(one.calls)
api.get("/api/device/detail?device_id=1")
ok("repetir la consulta no molesta al equipo", len([c for c in one.calls[asked:] if "Count" in c[1]]) == 0)
one.online = False
s.get(M.DeviceConfig, 1).is_online = False
s.commit()
began = time.monotonic()
d = api.get("/api/device/detail?device_id=1").json()
ok("equipo apagado: responde enseguida y sin contenido", d["contents"] is None and time.monotonic() - began < 1, d)
app.dependency_overrides[get_current_user] = lambda: M.User(username="otro", role="viewer", is_active=True)
ok("sin permiso no se ve", api.get("/api/device/detail").status_code == 403)
s.close()

# ── Cortes repetidos: no quedan conexiones ni hilos abiertos ──────────────────
one.online = True
began = time.monotonic()
for _ in range(40):
    for fake in (one, two, door):
        fake.stream = False
    time.sleep(0.03)
    for fake in (one, two, door):
        fake.stream = True
    time.sleep(0.25)
ok("40 cortes seguidos: una conexión por equipo", wait(lambda: [f.streams for f in (one, two, door)] == [1, 1, 1], 8) is not None, [f.streams for f in (one, two, door)])
threads = [t for t in threading.enumerate() if t.name.startswith("biometrico-") and t.is_alive()]
ok("y dos hilos por equipo", len(threads) == 6, [t.name for t in threads])
ok("sin conexiones de base abiertas de más", D.engine.pool.checkedout() <= 1, D.engine.pool.status())
began = time.monotonic()
S.stop_scheduler()
ok("apagar no espera a los equipos", time.monotonic() - began < 0.5)
ok("y todo se cierra", wait(lambda: not [t for t in threading.enumerate() if t.name.startswith("biometrico-")], 8) is not None)
finish()
