"""Registrar en la terminal (rostro y tarjeta) y lecturas rechazadas, con equipos simulados y una base temporal.

Uso: venv/bin/python tests/test_enroll.py
"""
import io
import json
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from simulator import TODAY, TZ, D, Fake, M, S, app, devices, finish, folder, fresh, get_current_user, ok

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from PIL import Image

import backend.routers.employees as routes
from backend.services.hikvision import HikvisionClient
from backend.services.attendance_processor import process_daily_attendance_bulk

one, two = Fake(), Fake()
D.Base.metadata.create_all(D.engine)
faces = Path(folder.name) / "uploads" / "faces"
faces.mkdir(parents=True)
devices.UPLOADS_DIR = routes.UPLOADS_DIR = faces
db = D.SessionLocal()
db.add(M.SystemConfig(entry_tolerance_minutes=10, exit_tolerance_minutes=10))
db.add(M.User(username="prueba", hashed_password="x", full_name="x", role="admin", is_active=True))
for i, fake in enumerate((one, two), 1):
    db.add(M.DeviceConfig(id=i, name=f"Equipo {i}", ip_address="127.0.0.1", port=fake.port, username="x", password="x", is_active=True, is_online=True,
                          sync_interval_minutes=1, automatic_sync_enabled=True, last_successful_sync=TODAY - timedelta(days=3)))
sched = M.Schedule(name="Oficina", shift_type="continuous", work_start_time="07:00", work_end_time="17:00", work_days="1,2,3,4,5,6,7")
db.add(sched)
db.flush()
for i in range(1, 5):
    e = M.Employee(employee_code=f"300{i}", device_user_id=f"300{i}", first_name=f"Nombre{i}", last_name="Prueba", is_active=True, synced_to_device=True, schedule_id=sched.id,
                   card_number="777" if i == 2 else None, email="=formula" if i == 9 else None)
    db.add(e)
    db.flush()
    for d, fake in ((1, one), (2, two)):
        fake.users[e.employee_code] = dict(name=e.full_name)
        db.add(M.EmployeeDeviceSync(employee_id=e.id, device_id=d, synced=True))
db.commit()
db.close()
app.dependency_overrides[get_current_user] = lambda: fresh().get(M.User, 1)
api = TestClient(app)
EMP = "/api/employees"


def picture(color, size=(300, 400)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG")
    return out.getvalue()


def person(i):
    return fresh().get(M.Employee, i)


def writes(fake, since=0):
    return [c for c in fake.calls[since:] if c[0] == "PUT" or "FaceDataRecord" in c[1]]


# ── Rostro ────────────────────────────────────────────────────────────────────
one.camera, one.progress = picture("red"), 2
r = api.post(f"{EMP}/device-capture/face", json=dict(device_id=1))
ok("toma el rostro aunque tarde en estar listo", (r.status_code, r.headers["content-type"], r.content == one.camera) == (200, "image/jpeg", True), (r.status_code, r.text[:200]))
ok("tomarlo no cambia nada hasta confirmar", person(1).photo_path is None and not writes(one) and not writes(two))
r = api.post(f"{EMP}/1/photo", files=dict(file=("rostro.jpg", r.content, "image/jpeg")))
ok("al confirmar queda como foto y llega a los dos equipos", r.status_code == 200 and bool(person(1).photo_path) and "3001" in one.faces & two.faces, r.text)
ok("queda en el historial de cambios", fresh().query(M.AuditLog).filter(M.AuditLog.details.contains("Foto cambiada a 3001")).count() == 1)
one.camera, one.progress, one.late = picture("red"), 1, 2
began = len(one.calls)
r = api.post(f"{EMP}/device-capture/face", json=dict(device_id=1))
ok("si el equipo cierra la cámara antes de que llegue, se vuelve a abrir", r.status_code == 200 and len([c for c in one.calls[began:] if c == ("POST", "/AccessControl/CaptureFaceData")]) == 3, r.text[:200])
HikvisionClient.FACE_SECONDS = 7
one.camera = None
r = api.post(f"{EMP}/device-capture/face", json=dict(device_id=1))
ok("si nadie se acerca lo explica", r.status_code == 424 and "ningún rostro" in r.json()["detail"], r.text)
two.online = False
ok("equipo apagado: lo dice", api.post(f"{EMP}/device-capture/face", json=dict(device_id=2)).status_code == 503)
two.online = True
ok("equipo que no existe", api.post(f"{EMP}/device-capture/face", json=dict(device_id=99)).status_code == 404)
one.camera, one.progress = picture("red"), 2
codes = []
threads = [threading.Thread(target=lambda: codes.append(api.post(f"{EMP}/device-capture/face", json=dict(device_id=1)).status_code)) for _ in range(2)]
threads[0].start()
time.sleep(0.5)
threads[1].start()
[t.join() for t in threads]
ok("dos capturas a la vez en el mismo equipo: la segunda espera su turno", sorted(codes) == [200, 409], codes)

# ── Una foto rechazada no deja a nadie sin rostro ─────────────────────────────
file = faces / "3001.jpg"
before, in_device = file.read_bytes(), dict(one.pictures)
one.reject_photo = two.reject_photo = True
one.accepts, two.accepts = one.pictures["3001"], two.pictures["3001"]
r = api.post(f"{EMP}/1/photo", files=dict(file=("otra.jpg", picture("blue"), "image/jpeg")))
ok("si ningún equipo la acepta se conserva la anterior", r.status_code == 400 and "Se conserva" in r.json()["detail"] and file.read_bytes() == before, r.text)
ok("y el equipo recupera el rostro que tenía", "3001" in one.faces & two.faces and one.pictures["3001"] == in_device["3001"], (one.faces, two.faces))
two.reject_photo = False
r = api.post(f"{EMP}/1/photo", files=dict(file=("otra.jpg", picture("blue"), "image/jpeg")))
ok("si uno la acepta se usa la nueva y avisa del otro", r.status_code == 400 and "Equipo 1" in r.json()["detail"] and "Equipo 2" not in r.json()["detail"] and file.read_bytes() != before, r.text)
ok("el que no la aceptó sigue con la anterior", one.pictures["3001"] == in_device["3001"] and two.pictures["3001"] != in_device["3001"])
one.reject_photo = False

# ── Un equipo que no entrega sus imágenes (Cede Lima) ─────────────────────────
before = file.read_bytes()
two.hides_faces = True
one.reject_photo = two.reject_photo = True
one.accepts, two.accepts = one.pictures["3001"], before
r = api.post(f"{EMP}/1/photo", files=dict(file=("otra.jpg", picture("green"), "image/jpeg")))
ok("si no entrega el rostro que tenía, recupera la foto anterior del servidor", r.status_code == 400 and file.read_bytes() == before and two.pictures.get("3001") == before, (r.text, two.faces))
one.reject_photo = two.reject_photo = False
two.camera, two.progress = picture("red"), 0
r = api.post(f"{EMP}/device-capture/face", json=dict(device_id=2))
ok("si no entrega la dirección de la foto, llega dentro de la respuesta", r.status_code == 200 and r.content == two.camera, r.text[:200])
two.hides_faces = False

# ── Tarjeta ───────────────────────────────────────────────────────────────────
one.card = "123456"
r = api.post(f"{EMP}/device-capture/card?employee_id=1", json=dict(device_id=1))
ok("lee la tarjeta sin guardarla", r.json() == dict(card_number="123456") and person(1).card_number is None, r.text)
api.put(f"{EMP}/1", json=dict(card_number="123456"))
ok("al guardar llega a los dos equipos", person(1).card_number == "123456" and one.users["3001"].get("card") == two.users["3001"].get("card") == "123456", one.users["3001"])
one.card = "777"
r = api.post(f"{EMP}/device-capture/card?employee_id=1", json=dict(device_id=1))
ok("si ya es de otra persona dice de quién", r.status_code == 409 and "Nombre2" in r.json()["detail"], r.text)
ok("la suya sí la puede volver a leer", api.post(f"{EMP}/device-capture/card?employee_id=2", json=dict(device_id=1)).status_code == 200)
one.card = None
r = api.post(f"{EMP}/device-capture/card", json=dict(device_id=1))
ok("si el equipo no lee tarjetas lo dice", r.status_code == 424 and "no permite" in r.json()["detail"], r.text)
app.dependency_overrides[get_current_user] = lambda: M.User(username="otro", role="viewer", is_active=True)
ok("sin permiso no se captura", {api.post(f"{EMP}/device-capture/{k}", json={}).status_code for k in ("face", "card")} == {403})
ok("sin permiso no se ven las rechazadas", {api.get(f"/api/attendance/rejected{p}").status_code for p in ("", "/excel")} == {403})
app.dependency_overrides[get_current_user] = lambda: fresh().get(M.User, 1)

# ── Lecturas rechazadas ───────────────────────────────────────────────────────
yesterday = datetime.combine(TODAY.date() - timedelta(days=1), datetime.min.time())
serial = 0


def read(fake, code, hour, minor):
    global serial
    serial += 1
    when = yesterday + timedelta(hours=hour)
    fake.events.append(dict(major=5, minor=minor, serialNo=serial, time=when.replace(tzinfo=TZ).isoformat(), employeeNoString=code, currentVerifyMode="face"))
    fake.events.sort(key=lambda e: e["time"])


read(one, "3001", 7, 104)
read(one, "3001", 17, 75)
read(two, "3002", 7, 104)
read(one, "3003", 7, 75)
read(one, "3003", 17, 38)
read(two, "3004", 8, 76)
S.sync_job()
r = api.get("/api/attendance/rejected").json()
rows = {i["employee_code"]: (i["device"], i["only_mark"]) for i in r["items"]}
ok("lista solo las rechazadas y dice si es la única del día", rows == {"3001": ("Equipo 1", False), "3002": ("Equipo 2", True), "3004": ("Equipo 2", True)} and (r["total"], r["only_mark"]) == (3, 2), r)
ok("explica el motivo", {i["employee_code"]: i["reason"] for i in r["items"]}["3001"] == "No se verificó que fuera un rostro real")
count = lambda **q: api.get("/api/attendance/rejected", params=q).json()["total"]
day = str(yesterday.date())
ok("filtra por equipo, persona, fecha y única del día", [count(device_id=1), count(device_id=2), count(search="nombre2 prueba"), count(search="3004"), count(date_from=day, date_to=day), count(date_to=str(yesterday.date() - timedelta(days=1))),
   count(only_mark=True)] == [1, 2, 1, 1, 3, 0, 2], [count(device_id=1), count(device_id=2), count(search="nombre2 prueba")])
ok("no acepta períodos enormes", api.get("/api/attendance/rejected", params=dict(date_from="2020-01-01")).status_code == 400)
sheet = load_workbook(io.BytesIO(api.get("/api/attendance/rejected/excel").content)).active
ok("el Excel trae lo mismo", sheet.max_row == 4 and sheet.cell(1, 9).value == "Única del día" and {(r[2], r[8]) for r in sheet.iter_rows(min_row=2, values_only=True)} == {("3001", "No"), ("3002", "Sí"), ("3004", "Sí")})
s = D.SessionLocal()
days = {d["employee_code"]: d for d in process_daily_attendance_bulk(s, yesterday.date())}
ok("siguen contando en la asistencia", days["3001"]["is_present"] and days["3002"]["is_present"], days["3001"])
s.add(M.AttendanceRecord(employee_id=2, device_user_id="3002", event_time=yesterday + timedelta(hours=16), event_type="exit", auth_method="manual", raw_data=json.dumps(dict(source="manual_admin"))))
s.commit()
s.close()
ok("una marca puesta a mano la acompaña", {i["employee_code"]: i["only_mark"] for i in api.get("/api/attendance/rejected").json()["items"]}["3002"] is False)
recent = api.get("/api/dashboard/recent-events?limit=20").json()
ok("las pantallas llevan la etiqueta", sum(bool(e["rejected"]) for e in recent) == 3 and sum(bool(e["rejected"]) for e in api.get(f"{EMP}/1/attendance-summary").json()["recent_records"]) == 1, recent[:2])
finish()
