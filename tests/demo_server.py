"""Demostración completa: el sistema de verdad con personas ficticias, equipos simulados y una base temporal.

No toca la base, las fotos ni los equipos reales. Al cerrarla se borra todo.
Uso: venv/bin/python tests/demo_server.py [--host 127.0.0.1] [--port 8003]
Usuarios: admin, gestor, auditor, soporte y jefe (de Urgencias). Contraseña de todos: demo
Equipos: GET /demo ; apagar o encender uno: POST /demo/{id}/off o /demo/{id}/on ; que alguien marque: POST /demo/{id}/mark
"""
import argparse
import random
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from simulator import TODAY, D, Fake, M, S, app, devices, folder  # siempre primero: cambia la base por una temporal

import uvicorn
from PIL import Image, ImageDraw
from fastapi.responses import JSONResponse

import backend.config as config
import backend.routers.employees as routes
from backend.auth import get_password_hash
from backend.permissions import ROLES
from backend.services import live
from backend.services.assets import Uploads

args = argparse.ArgumentParser()
args.add_argument("--host", default="127.0.0.1")
args.add_argument("--port", type=int, default=8003)
args = args.parse_args()

random.seed(7)
DAY = TODAY.date()
faces = Path(folder.name) / "uploads" / "faces"
faces.mkdir(parents=True)
devices.UPLOADS_DIR = routes.UPLOADS_DIR = config.UPLOADS_DIR = faces
next(r for r in app.routes if getattr(r, "name", "") == "uploads").app = Uploads(directory=str(faces.parent))
D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
fakes = {}


def device(name, **extra):
    fake = Fake()
    cfg = M.DeviceConfig(name=name, ip_address="127.0.0.1", port=fake.port, username="demo", password="demo", is_online=True,
                         last_successful_sync=TODAY - timedelta(minutes=5), last_check=TODAY, **extra)
    db.add(cfg)
    db.flush()
    fakes[cfg.id] = fake
    return cfg


readers = [device("Entrada principal", is_active=True), device("Sede Lima", is_active=True)]
uci_door, pharmacy_door = device("UCI", purpose="access", is_active=True), device("Farmacia", purpose="access", is_active=False)
db.add(M.SystemConfig(company_name="Clínica de demostración", entry_tolerance_minutes=10, exit_tolerance_minutes=10))
password = get_password_hash("demo")
for username, name, role in (("admin", "Usuario Demostración", "admin"), ("gestor", "Gestor de Prueba", "hr_admin"), ("auditor", "Auditor de Prueba", "viewer"), ("soporte", "Soporte de Prueba", "support")):
    db.add(M.User(username=username, full_name=name, role=role, hashed_password=password, is_active=True, permissions=ROLES[role]["permissions"]))
chief = M.User(username="jefe", full_name="Jefe de Prueba", role="area_head", hashed_password=password, is_active=True, permissions=ROLES["area_head"]["permissions"])
db.add(chief)
week, every = "1,2,3,4,5", "1,2,3,4,5,6,7"
schedules = [
    M.Schedule(name="Administrativo", shift_type="split", work_start_time="07:30", lunch_start_time="12:00", lunch_end_time="14:00", work_end_time="18:00",
               entry_cutoff_time="10:00", mark_late_entries=True, work_days=week),
    M.Schedule(name="Corrido", shift_type="continuous", work_start_time="06:00", work_end_time="18:00", work_days=every),
    M.Schedule(name="Noche", shift_type="continuous", work_start_time="18:00", work_end_time="06:00", work_days=every),
    M.Schedule(name="Flexible", shift_type="flexible", work_start_time="00:00", work_end_time="00:00", work_days=every)]
departments = [M.Department(name=n) for n in ("UCI", "Urgencias", "Administración", "Farmacia")]
positions = [M.Position(name=n) for n in ("Enfermería", "Medicina", "Auxiliar", "Coordinación")]
db.add_all(schedules + departments + positions)
chief.departments = [departments[1]]
db.flush()
db.add_all([M.ReferenceShift(name=n, start_time=a, end_time=b, is_active=a == "19:00") for n, a, b in (("Día", "07:00", "19:00"), ("Noche", "19:00", "07:00"), ("Mañana", "07:00", "13:00"))])
db.add_all([M.DeviceAccessDepartment(device_id=uci_door.id, department_id=departments[0].id), M.DeviceAccessPosition(device_id=pharmacy_door.id, position_id=positions[3].id)])
first = "Ana Bruno Carla Darío Elena Fabián Gloria Hugo Inés Julián Karen Leonel Marta Nicolás Olga Pablo Rosa Simón Teresa Úrsula Víctor Wendy Ximena Yolanda".split()
last = "Muestra Ejemplo Prueba Demo Ficticia Modelo".split()
people = []
for i, name in enumerate(first):
    schedule = schedules[2] if i == 5 else schedules[i % 2] if i % 6 else schedules[3]
    people.append(M.Employee(employee_code=str(900100 + i), device_user_id=str(900100 + i), first_name=name, last_name=f"{last[i % 6]} Peña" if i % 5 == 0 else last[i % 6],
                             schedule_id=schedule.id, department_id=departments[i % 4].id if i % 7 else None, position_id=positions[i % 4].id,
                             card_number=str(70000 + i) if i % 4 == 0 else None, is_active=i < 22, inactive_since=DAY - timedelta(days=12) if i == 22 else None))
db.add_all(people)
db.flush()
chief.employee_id = people[1].id
db.query(M.User).filter_by(username="gestor").one().employee_id = people[2].id
for i, emp in enumerate(people):
    for cfg in readers:
        fakes[cfg.id].users[emp.employee_code] = dict(name=devices.device_code(emp) and emp.full_name, **(dict(card=emp.card_number) if emp.card_number else {}))
        fakes[cfg.id].faces.add(emp.employee_code)
        db.add(M.EmployeeDeviceSync(employee_id=emp.id, device_id=cfg.id, synced=True, blocked=not emp.is_active))
        if not emp.is_active:
            fakes[cfg.id].users[emp.employee_code]["valid"] = dict(enable=True, endTime="2024-01-02T00:00:00")
    if emp.is_active and emp.department_id == departments[0].id:
        fakes[uci_door.id].users[emp.employee_code] = dict(name=emp.full_name)
        db.add(M.EmployeeDeviceSync(employee_id=emp.id, device_id=uci_door.id, synced=True))
    emp.synced_to_device = bool(emp.is_active)
    if i % 5:  # retrato inventado: una silueta de color con el peso de una foto real
        portrait = Image.effect_noise((480, 640), 26).convert("RGB")
        draw = ImageDraw.Draw(portrait)
        draw.ellipse((40, 420, 440, 900), fill=(40 + i * 7, 90, 200 - i * 6))
        draw.ellipse((130, 130, 350, 420), fill=(225 - i * 4, 180 - i * 3, 150))
        portrait.save(faces / f"{emp.employee_code}.jpg", quality=60)
        emp.photo_path = f"faces/{emp.employee_code}.jpg"
    if i in (20, 21):
        emp.created_at = TODAY - timedelta(days=200)  # para «Sin marcaciones recientes»
    if i == 21:
        continue  # Sin ninguna marca: es la única que se puede eliminar
    for back in range(35):
        day = DAY - timedelta(days=back)
        if day.weekday() == 6 or random.random() < .08 or (not emp.is_active and back < 12) or (i == 20 and back < 31):
            continue
        if i in (12, 18):  # sin horas fijas y de noche: el turno pasa de medianoche, y a veces olvida una marcación
            times = [["18:50", "31:10"], ["06:50", "13:10"], ["18:50"], ["06:50", "13:10", "18:52", "31:12"], ["16:15", "31:15"] if back % 2 else []][back % 5]  # y una pareja poco clara
        else:
            times = {"split": ["07:28", "12:03", "13:57", "18:04"], "flexible": ["08:10", "16:40"]}.get(emp.schedule.shift_type, ["17:52", "30:07"] if emp.schedule.name == "Noche" else ["05:56", "18:03"])
            if emp.schedule.shift_type == "split" and (i + back) % 4 == 0:  # para «Control del almuerzo»
                times = [["07:28", "12:03", "14:25", "18:04"], ["07:28", "12:03", "18:04"], ["07:28", "18:04"], ["07:28", "13:08", "18:04"]][(i + back) // 4 % 4 if i % 3 else 0]
        for n, hm in enumerate(times):
            hour, minute = map(int, hm.split(":"))
            when = datetime.combine(day, datetime.min.time()) + timedelta(hours=hour, minutes=minute + random.randint(-4, 9))
            if when < TODAY:
                db.add(M.AttendanceRecord(employee_id=emp.id, device_user_id=emp.employee_code, device_event_id=f"{emp.id}-{when}", event_time=when, event_type="exit" if n % 2 else "entry",
                                          auth_method=random.choice(["face", "face", "fingerprint"]), device_id=readers[i % 2].id))
# Accesos por la puerta de UCI, con o sin marcación de asistencia, para «Sin marcación de entrada»
for i, emp in enumerate(people[:10]):
    for back, hour in ((1, 7), (1, 11), (4, 15)):
        when = datetime.combine(DAY - timedelta(days=back), datetime.min.time()) + timedelta(hours=hour, minutes=i * 3)
        db.add(M.AccessRecord(employee_id=emp.id, device_id=uci_door.id, device_user_id=emp.employee_code, person_name=emp.full_name, device_event_id=f"puerta-{emp.id}-{when}", event_time=when, auth_method="face"))
db.add(M.AccessRecord(employee_id=people[21].id, device_id=uci_door.id, device_user_id=people[21].employee_code, device_event_id="puerta-sin", event_time=datetime.combine(DAY - timedelta(days=1), datetime.min.time()) + timedelta(hours=7, minutes=12), auth_method="face"))
db.commit()
# A la segunda terminal le faltan cosas, para «Por completar»
main, other = fakes[readers[0].id], fakes[readers[1].id]
codes = [e.employee_code for e in people]
for i in (1, 2, 3, 5, 10, 15):
    other.faces.discard(codes[i])
for i in (2, 3, 7, 8, 9):
    main.fps[codes[i]] = {1: "DEMO"}
other.fps[codes[3]] = {1: "DEMO"}
other.users.pop(codes[6])
other.users[codes[20]].pop("card", None)
other.faces -= {codes[6], codes[20]}
db.query(M.EmployeeDeviceSync).filter_by(employee_id=people[1].id, device_id=readers[1].id).update(
    dict(last_error="El dispositivo rechazó la foto: La calidad de la imagen es insuficiente (puede estar borrosa, mal iluminada o de lado). (código: faceQualityBad)"))
db.commit()
NAMES = {i: db.get(M.DeviceConfig, i).name for i in fakes}
db.close()


@app.get("/demo")
def demo_state():
    return {i: dict(name=NAMES[i], online=f.online, users={c: dict(u, enters=f.enters(c), face=c in f.faces, fingerprints=len(f.fps.get(c, {}))) for c, u in f.users.items()}) for i, f in fakes.items()}


@app.post("/demo/{device_id}/{state}")
def demo_power(device_id: int, state: str):
    fake = fakes[device_id]
    if state == "mark":  # alguien se identifica ahora
        fake.identify(int(time.time() * 1000), random.choice(list(fake.users)))
    else:
        fake.online = state == "on"
    return dict(online=fakes[device_id].online)


@app.middleware("http")
async def only_demo(request, call_next):
    """Nada de esto debe salir de la demostración: archivos del servidor, correo ni conexiones con otros equipos."""
    path, writes = request.url.path, request.method != "GET"
    device_change = path in ("/api/device/devices", "/api/device/config", "/api/device/devices/inspect") or (path.startswith("/api/device/devices/") and request.method in ("PUT", "PATCH", "DELETE") and not path.endswith("/access"))
    if path.startswith("/api/backup") or (writes and (path.startswith("/api/settings") or device_change)):
        return JSONResponse(dict(detail="No está disponible en la demostración"), status_code=403)
    return await call_next(request)


# Frente a las terminales: una cara y una tarjeta. Algunas lecturas de la semana llegan rechazadas
for n, fake in enumerate(fakes.values()):
    shot = Image.new("RGB", (480, 640), (214, 220, 228))
    draw = ImageDraw.Draw(shot)
    draw.ellipse((40, 420, 440, 900), fill=(50, 110, 130))
    draw.ellipse((130, 130, 350, 420), fill=(205, 160, 130))
    shot.save(faces / "captura.jpg", quality=80)
    fake.camera, fake.card, fake.progress = (faces / "captura.jpg").read_bytes(), str(5551000 + n), 2
week_marks = db.query(M.AttendanceRecord).filter(M.AttendanceRecord.event_time > TODAY - timedelta(days=6)).order_by(M.AttendanceRecord.id).all()
for r in week_marks[::9]:
    r.raw_data, r.auth_method = '{"major": 5, "minor": 104, "time": "x"}', "face"
lonely = week_marks[20]
lonely.raw_data = '{"major": 5, "minor": 104, "time": "x"}'
db.query(M.AttendanceRecord).filter(M.AttendanceRecord.employee_id == lonely.employee_id, M.AttendanceRecord.id != lonely.id, M.AttendanceRecord.event_time >= datetime.combine(lonely.event_time.date(), datetime.min.time()),
                                    M.AttendanceRecord.event_time < datetime.combine(lonely.event_time.date(), datetime.min.time()) + timedelta(days=1)).delete()
# Dos períodos sin descarga en el equipo principal: el sistema apagado y el equipo sin responder
for hours, status in ((200, "success"), (75, "success"), (30, "success"), (29.9, "offline"), (28, "offline"), (27.5, "success")):
    db.add(M.SyncLog(device_id=readers[0].id, started_at=TODAY - timedelta(hours=hours), status=status))
db.commit()


def sync_forever():
    while True:
        S.sync_job()
        live.refresh()
        time.sleep(15)


# La portada recoge cualquier dirección: las de la demostración van antes
added = [r for r in app.router.routes if getattr(r, "path", "").startswith("/demo")]
app.router.routes[:] = added + [r for r in app.router.routes if r not in added]
threading.Thread(target=sync_forever, daemon=True).start()
print(f"Demostración en http://{args.host}:{args.port}  (admin, gestor, auditor, soporte o jefe; contraseña demo)", flush=True)
# lifespan apagado: sin él no se siembra la configuración real ni se inician las tareas programadas
uvicorn.run(app, host=args.host, port=args.port, lifespan="off", log_level="warning")
folder.cleanup()
