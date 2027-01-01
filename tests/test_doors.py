"""Puertas por piso: permisos con último día, permisos por cargo y quién abrió una puerta sin marcación de asistencia."""
import time
from datetime import datetime, timedelta

from simulator import D, M, S, TODAY, Fake, app, devices, finish, fresh, ok, real_engine  # siempre primero: cambia la base por una temporal
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.auth import get_password_hash
from backend.permissions import ROLES
from backend.services import door_check
from migrations.migration_door_rules import run_migration

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
ward4, ward6 = M.Department(name="Piso 4"), M.Department(name="Piso 6")
nurse, porter = M.Position(name="Auxiliar"), M.Position(name="Camillero")
db.add_all([ward4, ward6, nurse, porter, M.SystemConfig(company_name="x")])
db.flush()
hashed = get_password_hash("Clave123*")
for name, role in (("admin", "admin"), ("talento", "hr_admin"), ("auditor", "viewer"), ("jefe", "area_head"), ("soporte", "support")):
    user = M.User(username=name, full_name=name, role=role, hashed_password=hashed, is_active=True, permissions=[*ROLES[role]["permissions"], *(["doors.view"] if role == "area_head" else [])])
    db.add(user)
    if role == "area_head":
        user.departments = [ward4]
people = {}
for code, name, area, position in (("1", "Ana", ward6, nurse), ("2", "Luis", ward4, nurse), ("3", "Sara", None, porter), ("4", "Juan", ward4, None), ("5", "Rita", ward6, None)):
    people[code] = M.Employee(employee_code=code, device_user_id=code, first_name=name, last_name="Prueba", department_id=area and area.id, position_id=position and position.id, is_active=True)
db.add_all(people.values())
db.flush()
terminals = {}
for name, purpose in (("Piso 1", "attendance"), ("Puerta 4", "access"), ("Puerta 6", "access")):
    fake = Fake()
    cfg = M.DeviceConfig(name=name, ip_address="127.0.0.1", port=fake.port, username="x", password="x", purpose=purpose, is_active=True, is_online=True)
    db.add(cfg)
    db.flush()
    terminals[name] = (cfg.id, fake)
db.commit()
ID = {code: emp.id for code, emp in people.items()}
WARD4, WARD6, NURSE, PORTER = ward4.id, ward6.id, nurse.id, porter.id
(D4, door4), (D6, door6) = terminals["Puerta 4"], terminals["Puerta 6"]


def login(name):
    web = TestClient(app)
    web.headers["Authorization"] = f"Bearer {web.post('/api/auth/login', json=dict(username=name, password='Clave123*')).json()['access_token']}"
    return web


def settle():
    limit = time.monotonic() + 15
    time.sleep(.1)
    while any(devices.job_status(i)["status"] == "running" for i in (D4, D6)) and time.monotonic() < limit:
        time.sleep(.05)


def sync():
    devices._auto_tried.clear()
    S.sync_job()
    settle()


boss = login("admin")
url4, url6 = f"/api/device/devices/{D4}/access", f"/api/device/devices/{D6}/access"
inside = lambda fake: set(fake.users)  # noqa: E731
day = TODAY.date()
iso = lambda n: (day + timedelta(days=n)).isoformat()  # noqa: E731

print("── Por departamento y por cargo ──")
boss.put(url6, json=dict(department_ids=[WARD6]))
settle()
ok("la del piso 6 entra al 6 y no al 4", inside(door6) == {"1", "5"} and inside(door4) == set(), (inside(door6), inside(door4)))
r = boss.post(f"{url4}/preview", json=dict(department_ids=[WARD4], position_ids=[PORTER])).json()
ok("vista previa: dice si entra por departamento o por cargo", [(p["code"], p["reason"]) for p in r["people"]] == [("4", "Por su departamento"), ("2", "Por su departamento"), ("3", "Por su cargo")], r["people"])
ok("y no guarda", boss.get(url4).json()["position_ids"] == [])
boss.put(url4, json=dict(department_ids=[WARD4], position_ids=[PORTER]))
settle()
ok("el camillero entra aunque no tenga departamento", inside(door4) == {"2", "3", "4"}, inside(door4))
boss.put(f"/api/employees/{ID['5']}", json=dict(position_id=PORTER))
settle()
ok("al recibir el cargo entra, sin perder lo de su departamento", "5" in inside(door4) and "5" in inside(door6), (inside(door4), inside(door6)))
boss.put(f"/api/employees/{ID['5']}", json=dict(position_id=NURSE))
settle()
ok("al cambiar de cargo se retira solo", "5" not in inside(door4) and "5" in inside(door6))
boss.put(url4, json=dict(department_ids=[WARD4], blocked_ids=[ID["3"]]))
settle()
ok("una pantalla sin actualizar no borra los cargos, y el bloqueo gana", boss.get(url4).json()["position_ids"] == [PORTER] and "3" not in inside(door4))
ok("un cargo que no existe se rechaza", boss.put(url4, json=dict(department_ids=[WARD4], position_ids=[999])).status_code == 409 and boss.get(url4).json()["position_ids"] == [PORTER])
boss.put(url4, json=dict(department_ids=[WARD4], position_ids=[PORTER]))
settle()

print("── Permisos con último día ──")
ok("un último día que ya pasó se rechaza", boss.put(url4, json=dict(department_ids=[WARD4], allowed_ids=[ID["1"]], until={ID["1"]: iso(-1)})).status_code == 400
   and boss.put(f"/api/employees/{ID['1']}/devices", json=dict(rules={D4: "allow"}, until={D4: iso(-1)})).status_code == 409)
r = boss.put(f"/api/employees/{ID['1']}/devices", json=dict(rules={D4: "allow"}, until={D4: iso(0)}))
settle()
mine = next(d for d in r.json() if d["id"] == D4)
ok("desde la ficha: entra hasta hoy, incluido", (mine["rule"], mine["until"], mine["allowed"]) == ("allow", iso(0), True) and "1" in inside(door4), mine)
ok("se ve también en la puerta", [(p["until"], p["reason"]) for p in boss.get(url4).json()["people"] if p["code"] == "1"] == [(iso(0), "Permiso individual")])
boss.put(f"/api/employees/{ID['1']}/devices", json=dict(rules={D4: "allow"}))
ok("guardar sin decir la fecha la conserva", boss.get(url4).json()["until"] == {str(ID["1"]): iso(0)})
boss.put(url4, json=dict(department_ids=[WARD4], allowed_ids=[ID["1"]]))
ok("también desde la puerta", boss.get(url4).json()["until"] == {str(ID["1"]): iso(0)})
settle()
real = devices.today
devices.today = lambda: day + timedelta(days=1)
ok("al día siguiente ya no cuenta, aunque la terminal no se haya actualizado", "1" not in [p["code"] for p in boss.get(url4).json()["people"]] and "Ana Prueba" in boss.get(url4).json()["to_withdraw"])
door4.online = False
sync()
ok("sin conexión sigue pendiente y se avisa", "1" in inside(door4) and "Ana Prueba" in boss.get(url4).json()["to_withdraw"])
door4.online = True
sync()
ok("al volver se retira sola de esa puerta y de ninguna otra", "1" not in inside(door4) and "1" in inside(door6) and inside(door4) == {"2", "3", "4"}, inside(door4))
logs = [a.details for a in fresh().query(M.AuditLog).filter(M.AuditLog.details.like("Terminó el permiso%"))]
ok("queda en la auditoría una sola vez", len(logs) == 1 and "1 (Ana Prueba) en Puerta 4" in logs[0], logs)
ok("y se borra de los permisos", fresh().query(M.DeviceAccessPerson).filter_by(device_id=D4).count() == 0)
devices.today = real
boss.put(f"/api/employees/{ID['1']}/devices", json=dict(rules={D4: "allow"}, until={D4: iso(5)}))
boss.put(f"/api/employees/{ID['1']}/devices", json=dict(rules={D4: "allow"}, until={D4: None}))
ok("se le puede quitar la fecha", boss.get(url4).json()["until"] == {} and ID["1"] in boss.get(url4).json()["allowed_ids"])
settle()
r = boss.post("/api/employees", json=dict(employee_code="6", first_name="Nueva", last_name="Prueba", device_rules={D6: "allow"}, device_until={D6: iso(3)}))
settle()
ok("un empleado nuevo puede empezar con un permiso temporal", r.status_code == 201 and boss.get(url6).json()["until"] == {str(r.json()["id"]): iso(3)} and "6" in inside(door6), r.text)
ok("la de asistencia no cambia con nada de esto", inside(terminals["Piso 1"][1]) >= {"5", "6"})

print("── Abrió una puerta sin marcación ──")
at = lambda d, h, m=0: datetime(2027, 3, d, h, m)  # noqa: E731
now = at(20, 12)
serial = iter(range(1000, 2000))
opened = lambda code, when, door=D6: db.add(M.AccessRecord(device_id=door, employee_id=ID[code], device_event_id=str(next(serial)), event_time=when))  # noqa: E731
marked = lambda code, when, kind="entry": db.add(M.AttendanceRecord(employee_id=ID[code], event_time=when, event_type=kind, auth_method="face", device_event_id=f"m{next(serial)}"))  # noqa: E731
opened("1", at(10, 7, 12)), opened("1", at(10, 9)), opened("1", at(10, 15), D4), marked("1", at(10, 19, 2), "exit")      # solo marcó la salida
opened("2", at(10, 8)), marked("2", at(10, 6, 55))                                                                    # marcó antes
opened("3", at(11, 2)), marked("3", at(10, 18, 50), "exit")                                                           # turno de noche, con el tipo mal deducido
opened("4", at(10, 7)), marked("4", at(10, 7, 40))                                                                    # abrió y marcó enseguida
opened("5", at(12, 7)), opened("5", at(20, 11, 30))                                                                   # nada; y una muy reciente
db.commit()
check = lambda first=1, last=20, **k: [(r["code"], r["first"], r["times"], r["door"], len(r["marks"])) for r in door_check.without_mark(fresh(), at(first, 0).date(), at(last, 0).date(), now, **k)]  # noqa: E731
ok("avisa solo de quien no tiene marcación antes", check() == [("5", at(12, 7), 1, "Puerta 6", 0), ("1", at(10, 7, 12), 3, "Puerta 6", 1)], check())
ok("lo de la última hora espera", ("5", at(20, 11, 30)) not in [r[:2] for r in check()] and len(door_check.without_mark(fresh(), at(20, 0).date(), at(20, 0).date(), at(20, 13))) == 1)
ok("filtra por departamento, nombre y fechas", [len(check(department_id=WARD4)), len(check(search="rita")), len(check(first=11))] == [0, 1, 1])
before = fresh().query(M.AttendanceRecord).count()
talent, audit, chief, support = login("talento"), login("auditor"), login("jefe"), login("soporte")
period = "date_from=2027-03-01&date_to=2027-03-15"
get = lambda web: web.get(f"/api/access/no-entry?{period}")  # noqa: E731
import backend.routers.access as access  # noqa: E402

access.get_local_now = lambda: now
ok("Talento Humano lo ve", [(r["code"], r["date"]) for r in get(talent).json()["items"]] == [("5", "2027-03-12"), ("1", "2027-03-10")], get(talent).text)
ok("el jefe de otro piso no ve a esos empleados", get(chief).json()["total"] == 0, get(chief).text)
opened("4", at(14, 7))
db.commit()
ok("pero sí a los suyos", [r["code"] for r in get(chief).json()["items"]] == ["4"] and get(talent).json()["total"] == 3)
ok("quien no ve la asistencia no lo ve", get(support).status_code == 403)
ok("más de tres meses se rechaza", talent.get("/api/access/no-entry?date_from=2026-01-01&date_to=2027-01-01").status_code == 400)
ok("no crea ni cambia ninguna marcación", fresh().query(M.AttendanceRecord).count() == before)
talent.post("/api/attendance/manual", json=dict(employee_id=ID["5"], event_time="2027-03-12T06:50", event_type="entry"))
ok("al registrar la marcación sale de la lista", [r["code"] for r in get(talent).json()["items"]] == ["4", "1"], get(talent).text)
db.query(M.DeviceConfig).filter_by(name="Piso 1").update(dict(is_online=False))
db.commit()
ok("avisa si la de asistencia no tiene conexión", get(talent).json()["waiting"] == ["Piso 1"])
opened("2", TODAY - timedelta(hours=3))
db.commit()
ok("Inicio cuenta los de ayer y hoy, solo a quien puede verlo", [login(n).get("/api/dashboard/attention").json()["no_entry"] for n in ("talento", "soporte")] == [1, 0])

print("── Base de datos ──")
old = real_engine("sqlite://")
with old.begin() as c:
    c.execute(text("CREATE TABLE device_access_people (id INTEGER PRIMARY KEY, device_id INTEGER, employee_id INTEGER, allowed BOOLEAN)"))
    c.execute(text("INSERT INTO device_access_people VALUES (1, 1, 1, 1)"))
ok("la migración agrega la fecha vacía y se puede repetir", [run_migration(old), run_migration(old)] == [True, False] and old.connect().execute(text("SELECT until FROM device_access_people")).all() == [(None,)])
ok("borrar un cargo autorizado no falla y quita ese permiso", boss.delete(f"/api/employees/positions/{PORTER}").status_code == 204 and boss.get(url4).json()["position_ids"] == [])

finish()
