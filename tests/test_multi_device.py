"""Varios biométricos, con equipos simulados y una base temporal. No toca la base ni los equipos reales.

Uso: venv/bin/python tests/test_multi_device.py
"""
import json
import logging
import os
import re
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import sqlalchemy

folder = tempfile.TemporaryDirectory()
real_engine = sqlalchemy.create_engine
sqlalchemy.create_engine = lambda *a, **k: real_engine(f"sqlite:///{folder.name}/prueba.db", connect_args={"timeout": 20})
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import database as D  # noqa: E402

assert D.engine.dialect.name == "sqlite", "La prueba no usa la base temporal"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from backend import models as M  # noqa: E402
from backend.auth import get_current_user  # noqa: E402
from backend.main import app  # noqa: E402
from backend.services import devices, scheduler as S  # noqa: E402
from backend.services.attendance_processor import process_daily_attendance_bulk  # noqa: E402
from migrations.migration_multi_device import run_migration  # noqa: E402

logging.disable(logging.CRITICAL)
TZ = timezone(timedelta(hours=-5))
TODAY = datetime.now(TZ).replace(tzinfo=None, microsecond=0)
failures = 0


def ok(name, condition, detail=""):
    global failures
    failures += not condition
    print(("ok    " if condition else "FALLA ") + name, "" if condition else detail)


class Fake:
    """Biométrico simulado: responde lo mismo que usa el cliente ISAPI."""

    def __init__(self):
        self.users, self.fps, self.faces, self.events, self.calls = {}, {}, set(), [], []
        self.online, self.auth, self.clock_error, self.zone, self.clock_locked = True, True, 0, -5, False
        self.reject_photo = False
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def handle_any(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if not fake.online:
                    self.close_connection = True
                    return self.connection.close()
                fake.calls.append((self.command, self.path.split("/ISAPI")[1].split("?")[0]))
                status, body = (200, fake.reply(self.command, self.path, raw)) if fake.auth else (401, "{}")
                if body is None:
                    status, body = 400, json.dumps(dict(subStatusCode="faceQualityBad", statusString="x"))
                body = body if isinstance(body, str) else json.dumps(body)
                self.send_response(status)
                self.send_header("Content-Length", str(len(body.encode())))
                self.end_headers()
                self.wfile.write(body.encode())

            do_GET = do_POST = do_PUT = handle_any

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def now(self):
        return (datetime.now(timezone.utc) + timedelta(seconds=self.clock_error)).astimezone(timezone(timedelta(hours=self.zone)))

    def mark(self, serial, when, code):
        self.events.append(dict(serialNo=serial, time=when.replace(tzinfo=TZ).isoformat(), employeeNoString=code, currentVerifyMode="face"))
        self.events.sort(key=lambda e: e["time"])

    def reply(self, method, path, raw):
        if "deviceInfo" in path:
            return "<DeviceInfo><model>DEMO</model><firmwareVersion>V1</firmwareVersion><serialNumber>S</serialNumber></DeviceInfo>"
        if "System/time" in path:
            if method == "PUT":
                if self.clock_locked:
                    return None
                assert b"<timeZone>CST+5:00:00</timeZone>" in raw, raw
                self.clock_error, self.zone = 0, -5
                return "<ok/>"
            return f"<Time><timeMode>NTP</timeMode><localTime>{self.now().isoformat(timespec='seconds')}</localTime></Time>"
        if "UserInfo/capabilities" in path:
            return dict(UserInfo=dict(maxRecordNum=1000))
        data = json.loads(raw) if raw[:1] == b"{" else {}
        if "UserInfo/Search" in path:
            start = data["UserInfoSearchCond"]["searchResultPosition"]
            rows = [dict(employeeNo=c, name=u["name"], numOfFace=int(c in self.faces), numOfFP=len(self.fps.get(c, {})), numOfCard=int(bool(u.get("card"))))
                    for c, u in self.users.items()]
            return dict(UserInfoSearch=dict(UserInfo=rows[start:start + 30], responseStatusStrg="MORE" if start + 30 < len(rows) else "OK"))
        if "UserInfo/SetUp" in path:
            u = data["UserInfo"]
            self.users[u["employeeNo"]] = dict(name=u["name"])
        if "CardInfo/SetUp" in path:
            self.users[data["CardInfo"]["employeeNo"]]["card"] = data["CardInfo"]["cardNo"]
        if "UserInfo/Delete" in path:
            for u in data["UserInfoDelCond"]["EmployeeNoList"]:
                self.users.pop(u["employeeNo"], None)
        if "FaceDataRecord" in path:
            if self.reject_photo:
                return None
            self.faces.add(re.search(rb'"employeeNo": "([^"]+)"', raw).group(1).decode())
        if "FingerPrintUpload" in path:
            found = self.fps.get(data["FingerPrintCond"]["employeeNo"], {})
            return dict(FingerPrintInfo=dict(FingerPrintList=[dict(fingerPrintID=i, fingerData=d) for i, d in found.items()]))
        if "FingerPrintDownload" in path:
            f = data["FingerPrintCfg"]
            self.fps.setdefault(f["employeeNo"], {})[f["fingerPrintID"]] = f["fingerData"]
        if "CaptureFingerPrint" in path:
            return "<C><fingerData>NUEVA</fingerData><fingerPrintQuality>90</fingerPrintQuality></C>"
        if "AcsEvent" in path:
            c = data["AcsEventCond"]
            rows = [e for e in self.events if c["startTime"] <= e["time"] <= c["endTime"]]
            page = rows[c["searchResultPosition"]:][:c["maxResults"]]
            more = c["searchResultPosition"] + len(page) < len(rows)
            return dict(AcsEvent=dict(InfoList=page, responseStatusStrg="MORE" if more else "OK"))
        return dict(statusCode=1)


# ── Base antigua, con un solo equipo ──────────────────────────────────────────
one, two = Fake(), Fake()
D.Base.metadata.create_all(D.engine)
with D.engine.begin() as c:
    c.execute(text("DROP TABLE employee_device_sync"))
    c.execute(text("DROP TABLE device_pending_deletions"))
    for table, column in [("device_config", "name"), ("device_config", "is_active"), ("device_config", "sync_from")]:
        c.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))
    c.execute(text("INSERT INTO device_config (id, ip_address, port, username, password, is_online, sync_interval_minutes, automatic_sync_enabled, "
                   "total_events_synced, entry_tolerance_minutes, exit_tolerance_minutes, last_successful_sync) "
                   f"VALUES (1, '127.0.0.1', {one.port}, 'x', 'x', 1, 1, 1, 0, 10, 10, '{TODAY - timedelta(hours=1)}')"))
db = D.SessionLocal()
db.add(M.SystemConfig(entry_tolerance_minutes=10, exit_tolerance_minutes=10))
sched = M.Schedule(name="Oficina", shift_type="continuous", work_start_time="07:00", work_end_time="17:00", work_days="1,2,3,4,5,6,7")
user = M.User(username="prueba", hashed_password="x", full_name="x", role="admin", is_active=True)
db.add_all([sched, user])
db.flush()
for i in range(1, 5):
    db.add(M.Employee(employee_code=f"100{i}", device_user_id=f"100{i}", first_name=f"Nombre{i}", last_name="Prueba", schedule_id=sched.id, is_active=True, synced_to_device=True))
    one.users[f"100{i}"] = dict(name=f"Nombre{i} Prueba")
db.commit()

ok("la migración agrega lo que falta", len(run_migration(D.engine)) == 3)
ok("repetir la migración no hace nada", run_migration(D.engine) == [] and db.query(M.EmployeeDeviceSync).count() == 4)
ok("el equipo existente queda activo y con nombre", (devices.get_device(db).is_active, devices.get_device(db).name) == (True, "Biométrico 1"))

app.dependency_overrides[get_current_user] = lambda: db.merge(user)
api = TestClient(app)
conn = dict(ip_address="127.0.0.1", port=two.port, username="x", password="x")

# ── Agregar el segundo ────────────────────────────────────────────────────────
two.clock_error, two.zone = -300000000, 8
two.users = {f"100{i}": dict(name=f"NOMBRE{i} PRUEBA") for i in (1, 2, 3)}
two.auth = False
r = api.post("/api/device/devices/inspect", json=conn)
ok("contraseña equivocada: avisa y no insiste", r.status_code == 502 and "contraseña" in r.json()["detail"] and len(two.calls) <= 2, (r.text, two.calls))
two.auth = True
two.users["1002"]["name"] = "OTRA PERSONA"
r = api.post("/api/device/devices/inspect", json=conn).json()
ok("la revisión detecta hora mala, número ajeno y faltantes", (r["clock_ok"], len(r["conflicts"]), r["missing"], r["capacity"]) == (False, 1, 1, 1000), r)
ok("la revisión no cambia nada en el equipo", not [c for c in two.calls if c[0] == "PUT"], two.calls)
ok("IP inválida se rechaza", api.post("/api/device/devices/inspect", json={**conn, "ip_address": "equipo"}).status_code == 422)
ok("no se puede repetir una dirección", api.post("/api/device/devices/inspect", json={**conn, "port": one.port}).status_code == 409)
r = api.post("/api/device/devices", json={**conn, "name": "Entrada 2"})
ok("se agrega en pausa y sin mostrar la contraseña", r.status_code == 201 and r.json()["is_active"] is False and "password" not in r.json(), r.text)
ID2 = r.json()["id"]
S.sync_job()
ok("en pausa no descarga marcas", not [c for c in two.calls if "AcsEvent" in c[1]])
r = api.post(f"/api/device/devices/{ID2}/activate")
ok("con un número ajeno no se activa", r.status_code == 409 and "otra persona" in r.json()["detail"], r.text)
two.users["1002"]["name"] = "Nombre2 Prueba"
two.clock_locked = True
ok("si no se puede ajustar la hora no se activa", api.post(f"/api/device/devices/{ID2}/activate").status_code == 502)
two.clock_locked = False

# ── Completar ─────────────────────────────────────────────────────────────────
photo = Path(folder.name) / "faces"
photo.mkdir()
devices.UPLOADS_DIR = photo
(photo / "1003.jpg").write_bytes(b"jpg")
db.query(M.Employee).filter_by(employee_code="1003").update({"photo_path": "faces/1003.jpg"})
db.commit()
one.fps["1001"] = {2: "HUELLA"}
api.post(f"/api/device/devices/{ID2}/send", json={})
for _ in range(60):
    job = api.get(f"/api/device/devices/{ID2}/send").json()
    if job["status"] != "running":
        break
    time.sleep(0.1)
ok("completar envía solo lo que falta", (job["status"], job["total"], job["users"], job["photos"], job["fingerprints"], job["failed"]) == ("done", 3, 1, 1, 1, 0), job)
ok("el empleado, el rostro y la huella llegan al equipo", "1004" in two.users and "1003" in two.faces and two.fps.get("1001") == {2: "HUELLA"})
devices.start_job(ID2)
time.sleep(1)
ok("repetir no envía nada", devices.job_status(ID2)["total"] == 0, devices.job_status(ID2))
r = api.post(f"/api/device/devices/{ID2}/activate")
ok("se activa y corrige hora y zona", r.status_code == 200 and (two.clock_error, two.zone) == (0, -5), r.text)

# ── Marcas ────────────────────────────────────────────────────────────────────
marks = lambda: D.SessionLocal().query(M.AttendanceRecord)  # noqa: E731
two.mark(1, TODAY - timedelta(days=3), "1001")
t = TODAY + timedelta(minutes=1)
one.mark(7, t, "1001")
two.mark(7, t, "1002")
S.sync_job()
ok("mismo número y hora en los dos equipos: se guardan ambas", marks().count() == 2, marks().count())
ok("cada marca dice su equipo", {(m.employee_id, m.device_id) for m in marks()} == {(1, 1), (2, ID2)})
ok("el equipo principal conserva el formato del identificador", marks().filter_by(device_id=1).one().device_event_id == f"7_{one.events[0]['time']}")
S.sync_job()
S.sync_historic_job(str(TODAY.date()), str(TODAY.date()))
ok("repetir la descarga no duplica", marks().count() == 2, marks().count())

one.mark(8, TODAY.replace(hour=0) - timedelta(days=1) + timedelta(hours=7), "1003")
two.mark(8, TODAY.replace(hour=0) - timedelta(days=1) + timedelta(hours=17), "1003")
yesterday = (TODAY - timedelta(days=1)).date()
db.query(M.DeviceConfig).update({"sync_from": None})
db.commit()
S.sync_historic_job(str(yesterday), str(yesterday))
day = next(s for s in process_daily_attendance_bulk(D.SessionLocal(), yesterday) if s["employee_id"] == 3)
ok("entrada en uno y salida en el otro: una sola jornada", bool(day["punches"]["entry_1"] and day["punches"]["exit_1"]) and 9 < day["hours_worked"] <= 10, day)

# ── Un equipo apagado ─────────────────────────────────────────────────────────
two.online = False
db.expire_all()
before = devices.get_device(db, ID2).last_successful_sync
one.mark(9, TODAY + timedelta(minutes=2), "1004")
total = marks().count()
S.sync_job()
db.expire_all()
ok("un equipo apagado no detiene al otro", marks().count() == total + 1)
ok("su última descarga no avanza", devices.get_device(db, ID2).last_successful_sync == before and not devices.get_device(db, ID2).is_online)
r = api.put("/api/employees/1", json=dict(last_name="Cambiado"))
ok("editar llega al que responde y queda pendiente en el otro", r.status_code == 200 and "Cambiado" in one.users["1001"]["name"] and r.json()["synced_to_device"] is False, r.text)
ok("eliminar funciona con un equipo apagado", api.delete("/api/employees/4").status_code == 204 and "1004" not in one.users and "1004" in two.users)
r = api.post("/api/employees", json=dict(employee_code="1005", first_name="Nueva", last_name="Persona"))
ok("crear funciona con un equipo apagado", r.status_code == 201 and "1005" in one.users and "1005" not in two.users, r.text)

S.SYNC_MAX_EVENTS = 1000
start = before + timedelta(seconds=1)
for i in range(2300):
    two.mark(1000 + i, start + timedelta(milliseconds=0) + timedelta(seconds=i // 20), "1002")
total = marks().count()
two.online = True
S.sync_job()
ok("al volver recupera sus 2.300 marcas", marks().count() == total + 2300, marks().count() - total)
db.expire_all()
ok("al volver recibe lo pendiente", "Cambiado" in two.users["1001"]["name"] and "1005" in two.users and "1004" not in two.users, two.users)
ok("el empleado queda al día", db.get(M.Employee, 1).synced_to_device is True)

# ── Reloj ─────────────────────────────────────────────────────────────────────
two.clock_error, two.clock_locked = -7200, True
two.mark(9001, TODAY + timedelta(minutes=3), "1002")
total = marks().count()
S.sync_job()
ok("con la hora mal y sin poder corregirla no guarda marcas", marks().count() == total)
two.clock_locked = False
S.sync_job()
ok("corrige la hora sola y luego las guarda", two.clock_error == 0 and marks().count() == total + 1)

# ── Huella, foto y control ────────────────────────────────────────────────────
r = api.post("/api/employees/2/fingerprint/enroll", json=dict(finger_id=3, device_id=ID2)).json()
ok("la huella se registra en uno y se copia al otro", one.fps["1002"] == two.fps["1002"] == {3: "NUEVA"} and r["copied"] == ["Biométrico 1"], r)
one.calls.clear(), two.calls.clear()
api.post(f"/api/device/open-door?device_id={ID2}")
ok("abrir la puerta afecta solo al equipo elegido", any("RemoteControl" in p for _, p in two.calls) and not one.calls, (one.calls, two.calls))
two.calls.clear()
api.post("/api/device/open-door")
ok("sin indicar equipo se usa el principal", bool(one.calls) and not two.calls)
r = api.get("/api/employees/1/attendance-summary").json()
ok("la ficha dice en qué equipos está", [(d["name"], d["synced"]) for d in r["devices"]] == [("Biométrico 1", True), ("Entrada 2", True)], r.get("devices"))

# ── Pausar y quitar ───────────────────────────────────────────────────────────
ok("un equipo con marcas no se quita", api.delete(f"/api/device/devices/{ID2}").status_code == 409)
ok("se puede pausar", api.post(f"/api/device/devices/{ID2}/pause").status_code == 200)
ok("no se puede pausar el único activo", api.post("/api/device/devices/1/pause").status_code == 409)
api.put("/api/employees/1", json=dict(last_name="EnPausa"))
ok("en pausa no recibe cambios", "EnPausa" not in two.users["1001"]["name"])
total = marks().count()
api.post(f"/api/device/devices/{ID2}/activate")
S.sync_job()
ok("al reactivarlo se pone al día sin duplicar marcas", "EnPausa" in two.users["1001"]["name"] and marks().count() == total, (two.users["1001"], marks().count() - total))
status = api.get("/api/device/status").json()
ok("el estado lista los dos equipos", len(status["devices"]) == 2 and status["id"] == 1, status)
ok("el historial se separa por equipo", {x["device_id"] for x in api.get(f"/api/device/logs?device_id={ID2}").json()} == {ID2})
# ── Terminal de solo acceso ───────────────────────────────────────────────────
from migrations.migration_access_devices import run_migration as run_access  # noqa: E402


def settle(device_id):
    """Espera a que terminen los envíos en segundo plano."""
    for _ in range(200):
        if devices.job_status(device_id)["status"] != "running":
            time.sleep(0.05)
            if devices.job_status(device_id)["status"] != "running":
                return
        time.sleep(0.05)


def codes_in(fake):
    return set(fake.users)


uci, ward = M.Department(name="UCI"), M.Department(name="Urgencias")
db.add_all([uci, ward])
db.commit()
UCI, WARD = uci.id, ward.id
api.put("/api/employees/bulk-update", json=dict(employee_ids=[1, 2], department_id=UCI))
api.put("/api/employees/3", json=dict(department_id=WARD))
NEW = db.query(M.Employee.id).filter_by(employee_code="1005").scalar()
ok("repetir la migración de accesos no hace nada", run_access(D.engine) == [])
ok("los equipos existentes siguen siendo de asistencia", {d["purpose"] for d in api.get("/api/device/devices").json()} == {"attendance"})
ok("filtro de empleados sin área", [e["employee_code"] for e in api.get("/api/employees?department_id=none").json()] == ["1005"])

door = Fake()
door.users = {"1003": dict(name="Nombre3 Prueba"), "777": dict(name="Visitante")}
r = api.post("/api/device/devices", json=dict(ip_address="127.0.0.1", port=door.port, username="x", password="x", name="UCI", purpose="access"))
ok("se agrega como solo acceso, en pausa", r.status_code == 201 and (r.json()["purpose"], r.json()["is_active"]) == ("access", False), r.text)
DOOR = r.json()["id"]
url = f"/api/device/devices/{DOOR}"
ok("sin nadie autorizado no se activa", api.post(f"{url}/activate").status_code == 409)
r = api.post(f"{url}/access/preview", json=dict(department_ids=[UCI], allowed_ids=[NEW], blocked_ids=[2])).json()
ok("vista previa: área, permiso y bloqueo", [(p["code"], p["reason"]) for p in r["people"]] == [("1001", "Por su departamento"), ("1005", "Permiso individual")] and r["to_withdraw"] == ["Nombre3 Prueba"], r)
ok("la vista previa no guarda", api.get(f"{url}/access").json()["people"] == [])
ok("permiso y bloqueo a la vez se rechaza", api.put(f"{url}/access", json=dict(allowed_ids=[1], blocked_ids=[1])).status_code == 400)
ok("un equipo de asistencia no admite permisos", api.put("/api/device/devices/1/access", json=dict(department_ids=[UCI])).status_code == 400)
api.put(f"{url}/access", json=dict(department_ids=[UCI], blocked_ids=[2]))
ok("en pausa guardar no toca la terminal", codes_in(door) == {"1003", "777"})
api.post(f"{url}/send", json=dict(employee_ids=[1]))
settle(DOOR)
ok("probar con una persona envía solo a esa, con su huella", codes_in(door) == {"1003", "777", "1001"} and door.fps.get("1001") == {2: "HUELLA"}, (door.users, door.fps))
api.post(f"{url}/send", json=dict(employee_ids=[2]))
settle(DOOR)
ok("a un bloqueado no se le envía ni a mano", "1002" not in door.users and api.get(f"{url}/send").json()["status"] == "error", devices.job_status(DOOR))
r = api.post(f"{url}/review").json()
ok("la revisión avisa quién sobra", (r["extra"], [u["code"] for u in r["unknown"]], r["employees"]) == (1, ["777"], 1), r)
ok("borrar desconocidos no acepta a un empleado", api.post(f"{url}/remove-unknown", json=dict(codes=["1001"])).status_code == 409 and "1001" in door.users)
ok("borrar desconocidos no aplica a asistencia", api.post("/api/device/devices/1/remove-unknown", json=dict(codes=["777"])).status_code == 400)
api.post(f"{url}/remove-unknown", json=dict(codes=["777"]))
r = api.post(f"{url}/activate")
settle(DOOR)
ok("al activar quedan solo los autorizados", r.status_code == 200 and codes_in(door) == {"1001"}, (r.text, door.users))
full = ({"1001", "1002", "1003", "1005"},) * 2
ok("los de asistencia conservan a todo el personal", (codes_in(one), codes_in(two)) == full, (one.users, two.users))

# Un no autorizado nunca llega, por ningún camino
from io import BytesIO  # noqa: E402

from PIL import Image  # noqa: E402

image = BytesIO()
Image.new("RGB", (300, 300), "white").save(image, "JPEG")
import backend.routers.employees as routes  # noqa: E402

routes.UPLOADS_DIR = photo
r = api.post("/api/employees", json=dict(employee_code="1006", first_name="Ajena", last_name="Persona", department_id=WARD))
OTHER = r.json()["id"]
api.put(f"/api/employees/{OTHER}", json=dict(last_name="Editada"))
rp = api.post(f"/api/employees/{OTHER}/photo", files=dict(file=("a.jpg", image.getvalue(), "image/jpeg")))
api.post(f"/api/employees/{OTHER}/sync-to-device")
api.post("/api/employees/bulk-sync", json=dict(employee_ids=[OTHER, 3]))
api.post("/api/employees/export-all-to-device")
rf = api.post(f"/api/employees/{OTHER}/fingerprint/enroll", json=dict(finger_id=1)).json()
api.post(f"{url}/send", json={})
settle(DOOR)
S.sync_job()
settle(DOOR)
ok("un no autorizado nunca llega a la puerta", codes_in(door) == {"1001"} and door.faces <= {"1001"} and set(door.fps) == {"1001"} and rp.status_code == 200 and "UCI" not in rf["copied"], (door.users, door.faces, door.fps, rp.text, rf))
ok("pero sí a los de asistencia", "1006" in one.users and "1006" in two.users)
ok("la huella no se registra en una puerta", api.post("/api/employees/1/fingerprint/enroll", json=dict(finger_id=1, device_id=DOOR)).status_code == 400)

# Los cambios se aplican solos
api.put(f"/api/employees/{OTHER}", json=dict(department_id=UCI))
settle(DOOR)
ok("cambiar al área autorizada da acceso, con rostro y huella", "1006" in door.users and "1006" in door.faces and door.fps.get("1006") == {1: "NUEVA"}, (door.users, door.faces, door.fps))
r = api.get(f"/api/employees/{OTHER}/attendance-summary").json()
ok("la ficha dice a qué puertas entra y separa los equipos", [(d["name"], d["allowed"], d["reason"]) for d in r["doors"]] == [("UCI", True, "Por su departamento")] and len(r["devices"]) == 2, r)
api.put(f"/api/employees/{OTHER}", json=dict(department_id=WARD))
ok("cambiar de área la retira solo de la puerta", "1006" not in door.users and "1006" in one.users and "1006" in two.users)
api.put(f"{url}/access", json=dict(department_ids=[UCI], allowed_ids=[OTHER]))
settle(DOOR)
ok("guardar permisos agrega y quita el bloqueo", codes_in(door) == {"1001", "1002", "1006"}, door.users)
ok("nadie autorizado en una puerta activa se rechaza", api.put(f"{url}/access", json={}).status_code == 409 and codes_in(door) == {"1001", "1002", "1006"})
api.put(f"/api/employees/{OTHER}", json=dict(is_active=False))
ok("desactivar retira de la puerta aunque tenga permiso individual", "1006" not in door.users)
api.put(f"/api/employees/{OTHER}", json=dict(is_active=True))
settle(DOOR)
ok("reactivar devuelve el acceso", "1006" in door.users)

# Con la terminal apagada
door.online = False
api.put(f"{url}/access", json=dict(department_ids=[UCI], blocked_ids=[1]))
settle(DOOR)
api.put("/api/employees/2", json=dict(department_id=WARD))
r = api.get(f"{url}/access").json()
ok("apagada: avisa quién todavía puede entrar", set(r["to_withdraw"]) == {"Nombre1 EnPausa", "Nombre2 Prueba", "Ajena Editada"}, r)
api.delete(f"/api/employees/{OTHER}")
door.online = True
S.sync_job()
settle(DOOR)
ok("al volver se retira a todos los pendientes", codes_in(door) == set(), door.users)
api.put("/api/employees/2", json=dict(department_id=UCI))
settle(DOOR)
ok("y sigue recibiendo a los autorizados", codes_in(door) == {"1002"}, door.users)
db.query(M.Employee).filter_by(id=3).update(dict(department_id=UCI))
db.commit()
S.sync_job()
settle(DOOR)
ok("un cambio hecho por otra vía se corrige en la sincronización", codes_in(door) == {"1002", "1003"}, door.users)

# Lecturas: historial aparte
total, alerts = marks().count(), []
S.notify_attendance_alert = lambda *a, **k: alerts.append(a)
S._notify_new_marks = lambda n: alerts.append(n) if n else None
day = lambda: json.dumps(process_daily_attendance_bulk(D.SessionLocal(), TODAY.date()), default=str)  # noqa: E731
before = day()
for n, (code, minor) in enumerate([("1002", 75), ("1003", 38), ("1002", 104), ("1002", 76), ("888", 1)]):
    door.mark(50 + n, TODAY + timedelta(minutes=5, seconds=n), code)
    next(e for e in door.events if e["serialNo"] == 50 + n)["minor"] = minor
S.sync_job()
S.sync_job()
S.sync_historic_job(str(TODAY.date()), str((TODAY + timedelta(days=1)).date()), DOOR)
r = api.get("/api/access").json()
ok("guarda solo las lecturas aceptadas, sin duplicar", (r["total"], [(i["code"], i["auth_method"], i["door"]) for i in r["items"]]) == (3, [("888", "card", "UCI"), ("1003", "fingerprint", "UCI"), ("1002", "face", "UCI")]), r)
ok("no crea marcas ni cambia la asistencia ni avisa", marks().count() == total and day() == before and not alerts, (marks().count() - total, alerts))
ok("filtros del historial", (api.get("/api/access?search=nombre3").json()["total"], api.get(f"/api/access?department_id={UCI}").json()["total"], api.get(f"/api/access?date_to={TODAY.date() - timedelta(days=2)}").json()["total"]) == (1, 2, 0))
from openpyxl import load_workbook  # noqa: E402

rows = list(load_workbook(BytesIO(api.get("/api/access/excel").content)).active.values)
ok("exporta a Excel", len(rows) == 4 and rows[0][0] == "Fecha" and rows[2][2:4] == ("1003", "Nombre3 Prueba"), rows)
api.delete("/api/employees/3")
ok("eliminar al empleado conserva su nombre en el historial", "1003" not in door.users and any("Nombre3" in (i["name"] or "") for i in api.get("/api/access").json()["items"]))
ok("no se puede pausar la última de asistencia aunque quede una puerta", api.post(f"/api/device/devices/{ID2}/pause").status_code == 200 and api.post("/api/device/devices/1/pause").status_code == 409)
ok("una puerta sí se puede pausar", api.post(f"{url}/pause").status_code == 200)
api.put("/api/employees/2", json=dict(department_id=WARD))
ok("en pausa queda pendiente de quitar", "1002" in door.users and api.get(f"{url}/access").json()["to_withdraw"] == ["Nombre2 Prueba"])
ok("con accesos guardados no se quita", api.delete(url).status_code == 409)
ok("los permisos quedan en auditoría", D.SessionLocal().query(M.AuditLog).filter(M.AuditLog.details.like("Permisos de UCI%")).count() >= 3)

app.dependency_overrides[get_current_user] = lambda: M.User(id=9, username="otro", role="hr_admin", is_active=True)
ok("sin permiso: 403", {api.get("/api/device/devices").status_code, api.post("/api/device/devices", json=conn).status_code, api.post("/api/device/open-door").status_code, api.get("/api/access").status_code, api.get(f"{url}/access").status_code, api.put(f"{url}/access", json={}).status_code} == {403})

print(f"FALLAS: {failures}")
folder.cleanup()
sys.exit(1 if failures else 0)
