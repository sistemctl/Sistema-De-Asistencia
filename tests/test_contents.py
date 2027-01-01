"""Lo que de verdad hay en cada biométrico y su reparación, con equipos simulados y una base temporal.

Uso: venv/bin/python tests/test_contents.py
"""
from datetime import timedelta
from pathlib import Path

from simulator import TODAY, D, Fake, M, S, app, devices, finish, folder, fresh, get_current_user, ok, settle

from fastapi.testclient import TestClient
from sqlalchemy import text

from migrations.migration_device_contents import run_migration

one, two, door = Fake(), Fake(), Fake()
D.Base.metadata.create_all(D.engine)
with D.engine.begin() as c:  # como estaba la base antes
    c.execute(text("DROP TABLE device_finger_deletions"))
    for column in ("in_device", "has_face", "fingers", "has_card", "checked_at"):
        c.execute(text(f"ALTER TABLE employee_device_sync DROP COLUMN {column}"))
    c.execute(text("ALTER TABLE device_config DROP COLUMN copy_fingerprints"))
ok("la migración agrega lo que falta y se puede repetir", len(run_migration(D.engine)) == 7 and run_migration(D.engine) == [])

faces = Path(folder.name) / "uploads" / "faces"
faces.mkdir(parents=True)
devices.UPLOADS_DIR = faces
db = D.SessionLocal()
db.add(M.SystemConfig(entry_tolerance_minutes=10, exit_tolerance_minutes=10))
db.add(M.User(username="prueba", hashed_password="x", full_name="x", role="admin", is_active=True))
for i, (fake, purpose) in enumerate(((one, "attendance"), (two, "attendance"), (door, "access")), 1):
    db.add(M.DeviceConfig(id=i, name=f"Equipo {i}", ip_address="127.0.0.1", port=fake.port, username="x", password="x", is_active=True, purpose=purpose, is_online=True,
                          sync_interval_minutes=1, automatic_sync_enabled=True, last_successful_sync=TODAY - timedelta(minutes=3)))
db.flush()
NAMES = ["Completa", "Sin rostro", "Ausente", "Sin foto", "Rechazada", "Con huella", "Inactiva", "No marca aquí", "Con tarjeta"]
ids = {}
for i, name in enumerate(NAMES, 1):
    code = f"{2000 + i}"
    e = M.Employee(employee_code=code, device_user_id=code, first_name=name, last_name="Prueba", is_active=name != "Inactiva", synced_to_device=True,
                   photo_path=None if name in ("Sin foto", "Con tarjeta") else f"faces/{code}.jpg")
    if e.photo_path:
        (faces / f"{code}.jpg").write_bytes(b"\xff\xd8 foto")
    db.add(e)
    db.flush()
    ids[name] = e.id
    for d, fake in ((1, one), (2, two)):
        db.add(M.EmployeeDeviceSync(employee_id=e.id, device_id=d, synced=True, blocked=name == "Inactiva"))
        fake.users[code] = dict(name=e.full_name)
        fake.faces.add(code)
        if name == "Inactiva":
            fake.users[code]["valid"] = dict(enable=True, endTime="2024-01-02T00:00:00")
db.add(M.DeviceAccessPerson(device_id=2, employee_id=ids["No marca aquí"], allowed=False))
db.add(M.DeviceAccessPerson(device_id=3, employee_id=ids["Completa"], allowed=True))
db.commit()
code = {name: f"{2000 + i}" for i, name in enumerate(NAMES, 1)}
for name in ("Sin rostro", "Sin foto", "Rechazada", "Con huella", "Con tarjeta", "Inactiva", "No marca aquí"):
    two.faces.discard(code[name])
two.users.pop(code["Ausente"])
two.faces.discard(code["Ausente"])
two.fps[code["Con huella"]] = {1: "A"}
two.users[code["Con tarjeta"]]["card"] = "555"
one.fps[code["Completa"]] = {1: "B", 2: "C"}
one.fps[code["Con huella"]] = {1: "A"}
db.query(M.EmployeeDeviceSync).filter_by(employee_id=ids["Rechazada"], device_id=2).update(dict(last_error="El dispositivo rechazó la foto: Muy borrosa (código: faceQualityBad)"))
db.commit()
db.close()
app.dependency_overrides[get_current_user] = lambda: fresh().get(M.User, 1)
api = TestClient(app)


def listed(device_id=2):
    r = api.get(f"/api/device/devices/{device_id}/incomplete").json()
    return {p["name"].removesuffix(" Prueba"): (p["reason"], p["identifies"]) for p in r["people"]}, r


def row(name, device_id=2):
    return fresh().query(M.EmployeeDeviceSync).filter_by(employee_id=ids[name], device_id=device_id).first()


def writes(fake, since=0):
    return [c for c in fake.calls[since:] if c[0] == "PUT" or "FaceDataRecord" in c[1] or "FingerPrintDownload" in c[1]]


def sent(fake, kind, since=0):
    return len([c for c in fake.calls[since:] if kind in c[1]])


# ── Revisión ──────────────────────────────────────────────────────────────────
ok("sin revisar no inventa nada", listed()[1] == dict(checked_at=None, people=[], fingers_to_copy=[], copy_fingerprints=False), listed()[1])
ok("se puede revisar", api.post("/api/device/devices/2/review").status_code == 200 and api.post("/api/device/devices/1/review").status_code == 200)
ok("revisar no cambia nada en los equipos", not writes(one) and not writes(two), writes(two))
people, full = listed()
ok("dice a quién le falta algo y por qué", people == {
    "Sin rostro": ("not_sent", False), "Ausente": ("missing", False), "Sin foto": ("no_photo", False), "Rechazada": ("rejected", False), "Con huella": ("not_sent", True)}, people)
ok("no incluye inactivos, bloqueados ni a quien se identifica con tarjeta", not {"Inactiva", "No marca aquí", "Con tarjeta"} & set(people))
ok("cuenta las huellas por copiar", full["fingers_to_copy"] == [ids["Completa"]], full["fingers_to_copy"])
last = next(d for d in api.get(f"/api/employees/{ids['Completa']}/devices").json() if d["id"] == 1)["last"]
ok("la ficha muestra la última revisión", (last["face"], last["fingerprints"], last["card"], bool(last["checked_at"])) == (True, 2, False, True), last)

# ── Reparación de madrugada ───────────────────────────────────────────────────
start = len(two.calls)
S.review_devices_job()
[settle(i) for i in (1, 2, 3)]
people = listed()[0]
ok("envía a quien faltaba y los rostros", {code["Sin rostro"], code["Ausente"], code["Con huella"]} <= two.faces and code["Ausente"] in two.users, two.faces)
ok("solo queda lo que necesita a una persona", people == {"Sin foto": ("no_photo", False), "Rechazada": ("rejected", False)}, people)
ok("la foto rechazada no se repite", sent(two, "FaceDataRecord", start) == 3, sent(two, "FaceDataRecord", start))
ok("no copia huellas sin haberlo activado", code["Completa"] not in two.fps, two.fps)
ok("no toca a la inactiva", not two.enters(code["Inactiva"]) and code["Inactiva"] in two.users and code["Inactiva"] not in two.faces)
ok("ni a quien no marca en ese equipo", code["No marca aquí"] not in two.faces)
S.sync_job(3)
S.review_devices_job()
[settle(i) for i in (1, 2, 3)]
ok("a la puerta solo llega quien tiene permiso", set(door.users) == {code["Completa"]}, door.users)
start = len(two.calls)
S.review_devices_job()
[settle(i) for i in (1, 2, 3)]
ok("otra noche sin novedades no escribe nada", not writes(two, start), writes(two, start))
two.reject_photo = True
two.faces.discard(code["Sin rostro"])
for _ in range(3):
    S.review_devices_job()
    settle(2)
ok("una foto que se rechaza se intenta una vez y queda con su motivo", listed()[0].get("Sin rostro") == ("rejected", False) and "calidad" in row("Sin rostro").last_error, row("Sin rostro").last_error)
start = len(two.calls)
S.review_devices_job()
settle(2)
ok("y no se repite", sent(two, "FaceDataRecord", start) == 0)
two.reject_photo = False
one.fps[code["Sin rostro"]] = {1: "D"}
api.post("/api/device/devices/2/send", json=dict(employee_ids=[ids["Sin rostro"]], fingerprints=False))
settle(2)
ok("a mano sí se vuelve a intentar", "Sin rostro" not in listed()[0] and code["Sin rostro"] in two.faces)
ok("enviar el rostro no copia la huella si no se pide", code["Sin rostro"] not in two.fps)
one.fps.pop(code["Sin rostro"])
two.online = False
S.review_devices_job()
ok("con un equipo apagado no falla ni borra lo que se sabía", row("Completa").has_face is True)
two.online = True

# ── Huellas ───────────────────────────────────────────────────────────────────
ok("se activa la copia", api.put("/api/device/config?device_id=2", json=dict(copy_fingerprints=True)).json()["copy_fingerprints"] is True)
start = len(two.calls)
S.review_devices_job()
settle(2)
ok("copia las huellas que faltan", two.fps.get(code["Completa"]) == {1: "B", 2: "C"} and row("Completa").fingers == 2, two.fps)
ok("sin repetir la foto rechazada de nadie", sent(two, "FaceDataRecord", start) == 0)
one.online = False
r = api.delete(f"/api/employees/{ids['Completa']}/fingerprint/1").json()
ok("eliminar una huella con un equipo apagado avisa", r["not_deleted"] == ["Equipo 1"] and two.fps[code["Completa"]] == {2: "C"}, r)
ok("y la deja pendiente ahí", fresh().query(M.DeviceFingerDeletion).count() == 1)
ok("anota lo que quedó", row("Completa").fingers == 1)
two.fps.pop(code["Completa"])
one.online = True
devices.start_job(2, [ids["Completa"]])
settle(2)
ok("mientras tanto la copia no la devuelve", two.fps.get(code["Completa"]) == {2: "C"}, two.fps)
S.sync_job()
ok("al volver se borra también ahí", one.fps[code["Completa"]] == {2: "C"} and fresh().query(M.DeviceFingerDeletion).count() == 0, one.fps)
one.online = False
api.delete(f"/api/employees/{ids['Completa']}/fingerprint/2")
one.online = True
api.post(f"/api/employees/{ids['Completa']}/fingerprint/enroll", json=dict(finger_id=2, device_id=1))
S.sync_job()
ok("registrar de nuevo ese dedo anula el borrado", one.fps[code["Completa"]] == {2: "NUEVA"}, one.fps)
app.dependency_overrides[get_current_user] = lambda: M.User(username="otro", role="viewer", is_active=True)
ok("sin permiso no se ve la lista", api.get("/api/device/devices/2/incomplete").status_code == 403)
finish()
