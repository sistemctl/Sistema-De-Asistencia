"""Jefe de área: en ninguna pantalla, descarga, foto ni aviso ve a empleados de otras áreas, y tampoco puede cambiarlos."""
import asyncio
import base64
import io
import json
import re
import time as clock
import zipfile
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path

from simulator import TODAY, D, M, api_routes, app, devices, finish, folder, ok  # siempre primero: cambia la base por una temporal
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select, text

import backend.config as config
import backend.routers.employees as routes
from backend.auth import get_password_hash, session_token
from backend.permissions import BY_AREA, ROLES
from backend.routers import ws
from backend.services import area_scope, report_cache
from backend.services.assets import Uploads

D.Base.metadata.create_all(D.engine)
db, DAY = D.SessionLocal(), TODAY.date()
faces = Path(folder.name) / "uploads" / "faces"
faces.mkdir(parents=True)
(faces.parent / "justifications").mkdir()
devices.UPLOADS_DIR = routes.UPLOADS_DIR = config.UPLOADS_DIR = faces
next(r for r in app.routes if getattr(r, "name", "") == "uploads").app = Uploads(directory=str(faces.parent))

urgent, other, empty = (M.Department(name=n) for n in ("Urgencias", "Zzfarmacia", "Zzsinjefe"))
shift = M.Schedule(name="Día", shift_type="continuous", work_start_time="06:00", work_end_time="18:00", work_days="1,2,3,4,5,6,7")
loose = M.Schedule(name="Libre", shift_type="flexible", work_start_time="00:00", work_end_time="00:00", work_days="1,2,3,4,5,6,7")
door = M.DeviceConfig(name="Puerta", ip_address="127.0.0.1", port=9, username="x", password="x", is_active=True)
db.add_all([urgent, other, empty, shift, loose, door, M.SystemConfig(company_name="Prueba"), M.ReferenceShift(name="Mañana", start_time="07:00", end_time="13:00")])
db.flush()
# Uno propio y tres ajenos: de otra área, sin área e inactivo. Los ajenos llevan «Zz» en todo: así se busca cualquier rastro
staff = {}
for n, (key, area, active) in enumerate((("mine", urgent, True), ("mine2", urgent, True), ("other", other, True), ("nobody", None, True), ("gone", other, False)), 1):
    own = key.startswith("mine")
    code = f"{'1' if own else '77'}000{n}"
    e = staff[key] = M.Employee(employee_code=code, device_user_id=code, first_name="Ana" if own else f"Zz{key}", last_name=f"Propia{n}" if own else f"Zzajeno{n}", department_id=area and area.id, schedule_id=(loose if key in ("mine2", "nobody") else shift).id,
                                is_active=active, photo_path=f"faces/{code}.jpg", email=f"{'a' if own else 'zz'}{n}@x.co", created_at=TODAY - timedelta(days=300), inactive_since=None if active else DAY - timedelta(days=3))
    Image.new("RGB", (60, 60)).save(faces / f"{code}.jpg")
    (faces.parent / "justifications" / f"{code}.pdf").write_bytes(b"%PDF-1.4")
    db.add(e)
    db.flush()
    for back in range(1, 20):
        for hour, kind in ((6, "entry"), (18, "exit"))[:1 if back % 5 == 0 else 2]:
            when = datetime.combine(DAY - timedelta(days=back), datetime.min.time()) + timedelta(hours=hour, minutes=n * 7)
            db.add(M.AttendanceRecord(employee_id=e.id, device_user_id=code, device_event_id=f"{n}-{when}", event_time=when, event_type=kind, auth_method="face", is_late=n % 2 == 0, device_id=door.id))
    db.add_all([M.AccessRecord(device_id=door.id, employee_id=e.id, device_user_id=code, person_name=e.full_name, event_time=TODAY - timedelta(days=1), auth_method="face", device_event_id=f"a{n}"),
                M.EmployeeLeave(employee_id=e.id, leave_type="vacation", start_date=DAY + timedelta(days=3), end_date=DAY + timedelta(days=5), description=f"{'' if own else 'Zz'}viaje"),
                M.AttendanceJustification(employee_id=e.id, date=DAY - timedelta(days=5), justification_type="medical", reason=f"{'' if own else 'Zz'}cita", override_status="justified", document_path=f"justifications/{code}.pdf"),
                M.EmployeeDailySchedule(employee_id=e.id, date=DAY + timedelta(days=1), schedule_id=shift.id, is_off=False),
                M.ShiftConfirmation(employee_id=e.id, start_time=datetime.combine(DAY - timedelta(days=8), datetime.min.time()), end_time=datetime.combine(DAY - timedelta(days=8), datetime.min.time()) + timedelta(hours=8))])
db.add(M.AccessRecord(device_id=door.id, device_user_id="770009", person_name="Zzdesconocido", event_time=TODAY - timedelta(days=1), auth_method="face", device_event_id="a9"))
secret = get_password_hash("Clave123*")
for name, role, keys, areas in (("jefe", "area_head", BY_AREA, [urgent]), ("vacio", "area_head", BY_AREA, []), ("todo", "viewer", BY_AREA, []), ("admin", "admin", [], [])):
    db.add(M.User(username=name, full_name=name, role=role, hashed_password=secret, is_active=True, permissions=keys, departments=areas))
db.commit()
ids, codes = {k: e.id for k, e in staff.items()}, {k: e.employee_code for k, e in staff.items()}
OUT = [k for k in ids if not k.startswith("mine")]


def enter(name):
    web = TestClient(app, raise_server_exceptions=False)
    answer = web.post("/api/auth/login", json=dict(username=name, password="Clave123*")).json()
    web.headers["Authorization"], web.account = f"Bearer {answer['access_token']}", answer["user"]
    return web


head, nobody, full, boss = map(enter, ("jefe", "vacio", "todo", "admin"))
ok("la cuenta sabe cuáles son sus áreas", [a["name"] for a in head.account["areas"]] == ["Urgencias"] and full.account["areas"] is None and nobody.account["areas"] == [] and head.get("/api/auth/me").json() == head.account)

print("── Ninguna consulta muestra a otros ──")
month, first, last = f"{DAY:%Y-%m}", (DAY - timedelta(days=19)).isoformat(), (DAY + timedelta(days=6)).isoformat()
WIDE = dict(date_from=first, date_to=last, start_date=first, end_date=last, month=month, date=(DAY - timedelta(days=5)).isoformat(), day=(DAY - timedelta(days=5)).isoformat(), year=str(DAY.year), page_size=200, limit=200, type="total", granularity="daily")


def words(answer) -> str:
    """Todo el texto de la respuesta, también el de adentro de un Excel o un PDF."""
    data, kind = answer.content, answer.headers.get("content-type", "")
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as book:
            return " ".join(book.read(n).decode("utf-8", "ignore") for n in book.namelist())
    if data[:4] == b"%PDF":
        found = ""
        for part in re.findall(rb"stream\r?\n(.*?)endstream", data, re.S):
            try:
                found += zlib.decompress(base64.a85decode(b"<~" + part.strip(), adobe=True)).decode("latin-1")
            except Exception:
                pass  # una imagen
        return found
    return data.decode("utf-8", "ignore") + kind


TRACE = re.compile(r"zz|77000\d", re.I)
reads = sorted({path for path, r in api_routes() if path.startswith("/api") and "GET" in r.methods})
seen, leaks, broken, allowed = {}, [], [], []
for path in reads:
    for key in OUT if "{" in path else ("",):
        url = re.sub(r"\{[^}]+\}", str(ids[key]) if key else "", path)
        mine, everyone = head.get(url, params=WIDE), full.get(url, params=WIDE)
        if mine.status_code == 403:
            break
        if mine.status_code >= 500:
            broken.append((url, mine.status_code, mine.text[:200]))
        if mine.status_code == 200:
            allowed.append(path)
        if TRACE.search(words(mine)):
            leaks.append((url, TRACE.search(words(mine)).group()))
        if TRACE.search(words(everyone)):
            seen[path] = True
ok(f"se recorrieron las consultas permitidas ({len(set(allowed))} responden)", len(set(allowed)) >= 30, sorted(set(allowed)))
ok("ninguna falla con una cuenta limitada", not broken, broken)
ok("ninguna muestra a alguien de otra área, sin área, inactivo de otra área ni desconocido", not leaks, leaks)
ok(f"y la búsqueda sirve: en {len(seen)} de ellas, quien ve a todos sí los encuentra", len(seen) >= 18, sorted(seen))
print("   ", ", ".join(sorted(p.removeprefix("/api/") for p in seen)))
for query in ("search=zz", "search=77000", f"employee_id={ids['other']}", f"department_id={other.id}", "department_id=0"):
    extra = [p for p in reads if "{" not in p and TRACE.search(words(head.get(f"{p}?{query}", params={k: v for k, v in WIDE.items() if k != query.split("=")[0]})).replace(query, ""))]
    ok(f"tampoco pidiéndolo con {query}", not extra, extra)
task = head.get("/api/reports/report/async", params=WIDE).json()["task_id"]
for _ in range(100):
    if head.get(f"/api/reports/report/status/{task}").json()["status"] != "processing":
        break
    clock.sleep(.1)
ok("un reporte en PDF solo lo descarga quien lo pidió", full.get(f"/api/reports/report/status/{task}").json()["status"] == "not_found" and full.get(f"/api/reports/report/download/{task}").status_code == 404)
pdf = head.get(f"/api/reports/report/download/{task}")
ok("y el suyo solo trae a su gente", pdf.content[:4] == b"%PDF" and "Propia1" in words(pdf) and not TRACE.search(words(pdf)), pdf.status_code)

print("── Lo suyo sí lo ve, con los mismos datos ──")
same = lambda path, **q: (head.get(path, params={**WIDE, **q}).json(), full.get(path, params={**WIDE, **q, "department_id": urgent.id}).json())  # noqa: E731
for path in ("/api/employees", "/api/reports/report", "/api/reports/payroll", "/api/reports/analytics", "/api/employees/daily-schedules/plan"):
    a, b = same(path)
    ok(f"{path.removeprefix('/api/')}: igual que el total filtrado por su área", a == b and ("Propia1" in json.dumps(a) or a.get("kpis", {}).get("total_lates")), (str(a)[:300], str(b)[:300]))
ok("los totales de Inicio cuentan solo a su gente", head.get("/api/dashboard/kpis").json()["total_employees"] == 2 and full.get("/api/dashboard/kpis").json()["total_employees"] == 4)
ok("los departamentos son solo los suyos", [d["name"] for d in head.get("/api/employees/departments").json()] == ["Urgencias"] and len(full.get("/api/employees/departments").json()) == 3)
ok("los cálculos guardados no se mezclan", [w.get("/api/dashboard/kpis").json()["total_employees"] for w in (full, head, nobody, full, head)] == [4, 2, 0, 4, 2]
   and [w.get("/api/reports/report", params=WIDE).json()["total"] for w in (full, head, nobody, full)] == [121, 52, 0, 121])
ok("sin áreas asignadas no ve a nadie", nobody.get("/api/employees").json() in ([], {"items": [], "total": 0}) or "Propia" not in nobody.get("/api/employees").text, nobody.get("/api/employees").text[:200])

print("── Fotos y soportes ──")
ok("ve las fotos de su gente y no las demás", [head.get(f"/uploads/{f}/{codes[k]}.{x}").status_code for k in ("mine", "other", "nobody") for f, x in (("faces", "jpg"), ("thumbs", "jpg"), ("justifications", "pdf"))] == [200] * 3 + [401] * 6)
ok("quien ve a todos las sigue viendo", [full.get(f"/uploads/{f}/{codes['other']}.{x}").status_code for f, x in (("faces", "jpg"), ("thumbs", "jpg"), ("justifications", "pdf"))] == [200] * 3)
ok("sin rodeos en la dirección", [head.get(f"/uploads/{p}").status_code for p in (f"faces/../faces/{codes['other']}.jpg", f"faces/./{codes['other']}.jpg", f"faces//{codes['other']}.jpg", f"faces/%2e%2e/faces/{codes['other']}.jpg", f"FACES/{codes['other']}.jpg", "captura.jpg")] == [401] * 6)

print("── Marcaciones en vivo ──")


class Screen:
    def __init__(self):
        self.got = []

    async def send_text(self, text):
        self.got.append(json.loads(text))


limited, whole = Screen(), Screen()
ws.manager.connect(limited, frozenset({urgent.id}))
ws.manager.connect(whole, None)
for message in (dict(type="NEW_ATTENDANCE_RECORD", full_name="Propia", department_id=urgent.id), dict(type="NEW_ATTENDANCE_RECORD", full_name="Zz", department_id=other.id), dict(type="NEW_ATTENDANCE_RECORD", full_name="Zz", department_id=None), dict(type="NEW_ATTENDANCE", count=3)):
    asyncio.run(ws.manager.broadcast(message))
ok("solo recibe las de su gente", [m.get("full_name") for m in limited.got] == ["Propia", None] and len(whole.got) == 4, limited.got)
ws.manager.active_connections.clear()
with head.websocket_connect("/ws"):
    ok("al conectarse queda con sus áreas", list(ws.manager.active_connections.values()) == [frozenset({urgent.id})], ws.manager.active_connections)
source = Path("backend/services/scheduler.py").read_text("utf-8")
ok("cada marcación que se envía dice su área", source.count('"type": "NEW_ATTENDANCE_RECORD"') == 1 and '"department_id": employee.department_id' in source)

print("── No cambia nada de otros ──")
state = lambda: {t.name: db.execute(select(t).order_by(*t.primary_key)).all() for t in D.Base.metadata.sorted_tables if t.name not in ("audit_logs", "users", "attendance_records")}  # noqa: E731
db.rollback()
before, tomorrow = state(), (DAY + timedelta(days=40)).isoformat()
plan = "/api/employees/daily-schedules"
tries = [head.post(f"{plan}/assign", json=dict(employee_id=ids[k], date=tomorrow, is_off=True)).status_code for k in OUT]
tries += [head.put(f"{plan}/plan", json=dict(changes=[dict(employee_id=ids["mine"], date=tomorrow, shift=0), dict(employee_id=ids["other"], date=tomorrow, shift=0)])).status_code]
tries += [head.post(f"{plan}/generate", json=dict(employee_ids=[ids["other"]], start_date=tomorrow, end_date=tomorrow, sequence=[dict(days=1, is_off=True)])).status_code]
ok("no programa turnos de otros, ni mezclados con los suyos", tries == [404, 404, 404, 400, 404], tries)
book = full.get(f"{plan}/plan/excel", params=dict(month=month))
r = head.post(f"{plan}/plan/excel", files=dict(file=("t.xlsx", book.content))).json()
ok("al cargar un Excel con otros, no dice de quién es ese código", len(r["errors"]) == 2 and {e["problem"] for e in r["errors"]} == {"Ningún empleado tiene ese código."}, r)
r = [head.post("/api/schedules", json=dict(name="Nuevo", shift_type="continuous", work_start_time="06:00", work_end_time="18:00", work_days="1")), head.put(f"/api/schedules/{shift.id}", json=dict(name="Otro")), head.delete(f"/api/schedules/{shift.id}"),
     head.post("/api/schedules/reference-shifts", json=dict(name="Tarde", start_time="13:00", end_time="19:00"))]
ok("no cambia los horarios de toda la clínica", [x.status_code for x in r] == [403] * 4, [(x.status_code, x.text[:100]) for x in r])
writes = [(m, path) for path, r in api_routes() if path.startswith("/api") and "/auth/" not in path for m in r.methods - {"GET"}]
results = [(m, path, head.request(m, re.sub(r"\{[^}]+\}", str(ids["other"]), path), json={}).status_code) for m, path in writes]
ok(f"ninguna de las {len(writes)} rutas que cambian datos acepta tocar a otro", all(code in (400, 403, 404, 422) for *_, code in results), [r for r in results if r[2] not in (400, 403, 404, 422)])
db.rollback()
after = state()
ok("la base quedó igual", before == after, [t for t in before if before[t] != after[t]])
r = [head.post(f"{plan}/assign", json=dict(employee_id=ids["mine"], date=tomorrow, is_off=True)).status_code, head.put(f"{plan}/plan", json=dict(changes=[dict(employee_id=ids["mine"], date=tomorrow, shift=shift.id)])).status_code,
     head.post(f"{plan}/generate", json=dict(employee_ids=[ids["mine2"], ids["other"]], start_date=tomorrow, end_date=tomorrow, sequence=[dict(days=1, is_off=True)])).json()["total_records"]]
ok("los turnos de su gente sí los programa", r == [200, 200, 1], r)
ok("y queda en la auditoría", db.query(M.AuditLog).filter(M.AuditLog.user_id == head.account["id"]).count() >= 3)

print("── Aunque una ruta se equivoque ──")


def attempt(action):
    with D.SessionLocal() as s:
        area_scope.limit(s, s.query(M.User).filter_by(username="jefe").one())
        try:
            action(s)
            s.commit()
            return "pasó"
        except Exception as e:
            return getattr(e, "status_code", type(e).__name__)


ok("no se guarda nada de otro empleado", attempt(lambda s: s.add(M.EmployeeLeave(employee_id=ids["other"], leave_type="vacation", start_date=DAY, end_date=DAY))) == 403)
ok("ni con un cambio en bloque", attempt(lambda s: s.query(M.EmployeeLeave).delete()) == "pasó" and db.query(M.EmployeeLeave).count() == 3, db.query(M.EmployeeLeave).count())
ok("ni datos de toda la clínica, uno a uno o en bloque", [attempt(lambda s: s.add(M.Holiday(date=DAY, name="x"))), attempt(lambda s: s.query(M.Schedule).update({"name": "x"})), attempt(lambda s: setattr(s.query(M.Employee).first(), "department_id", None))] == [403] * 3)
ok("una consulta que no se puede limitar falla en vez de mostrar de más", attempt(lambda s: s.execute(text("SELECT * FROM employees"))) == attempt(lambda s: s.execute(select(M.Employee.__table__))) == "RuntimeError")
ok("el límite alcanza a todas las tablas con datos de un empleado", {m.__tablename__ for m in area_scope._personal()} == {t.name for t in D.Base.metadata.sorted_tables if "employee_id" in t.c and t.name != "users"} and len(area_scope._personal()) >= 9)
with D.SessionLocal() as s:
    ok("las tareas del sistema no quedan limitadas", area_scope.of(s) is None and s.query(M.Employee).count() == 5)

print("── La cuenta ──")
id = lambda name: next(u["id"] for u in boss.get("/api/auth/users").json() if u["username"] == name)  # noqa: E731
new = lambda name, **data: boss.post("/api/auth/users", json=dict(dict(username=name, password="Clave123*", full_name=name), **data))  # noqa: E731
r = new("farma", role="area_head", areas=[other.id])
ok("se crea con sus áreas y los permisos del rol", r.status_code == 201 and [a["name"] for a in r.json()["areas"]] == ["Zzfarmacia"] and r.json()["permissions"] == ROLES["area_head"]["permissions"], r.text)
ok("necesita al menos una, y que exista", [new("a1", role="area_head").status_code, new("a2", role="area_head", areas=[]).status_code, new("a3", role="area_head", areas=[999]).status_code] == [400] * 3 and "a1" not in boss.get("/api/auth/users").text)
r = boss.put(f"/api/auth/users/{id('farma')}", json=dict(permissions=["employees.view", "devices.edit", "doors.open"]))
ok("no acepta permisos sobre toda la clínica", r.status_code == 400 and "Configurar las terminales" in r.json()["detail"], r.text)
ok("ni siquiera escritos directamente en la base", M.User(role="area_head", permissions=["devices.edit", "attendance.edit"]).permissions == ["employees.view", "attendance.view", "corrections.request"])
farma = enter("farma")
ok("cada jefe ve solo lo suyo", "Zzajeno3" in farma.get("/api/employees").text and "Propia1" not in farma.get("/api/employees").text)
boss.put(f"/api/auth/users/{id('farma')}", json=dict(areas=[urgent.id, other.id]))
ok("al darle otra área la ve enseguida, sin volver a entrar", "Propia1" in farma.get("/api/employees").text and "Zzajeno3" in farma.get("/api/employees").text)
boss.put(f"/api/auth/users/{id('farma')}", json=dict(areas=[urgent.id]))
ok("y al quitársela deja de verla enseguida", "Propia1" in farma.get("/api/employees").text and not TRACE.search(farma.get("/api/employees").text))
ok("la auditoría dice qué áreas cambiaron", "áreas: Urgencias (antes, Urgencias, Zzfarmacia)" in db.query(M.AuditLog).filter_by(entity="User").order_by(M.AuditLog.id.desc()).first().details)
ok("nadie se cambia sus propias áreas", farma.put(f"/api/auth/users/{id('farma')}", json=dict(areas=[other.id])).status_code == 403)
ok("pero sí su contraseña", farma.put(f"/api/auth/users/{id('farma')}", json=dict(password="Nueva123*")).status_code == 200)
r = boss.put(f"/api/auth/users/{id('farma')}", json=dict(role="viewer")).json()
ok("al pasar a otro rol deja de estar limitada", r["areas"] is None and r["role_name"] == "Consulta" and r["permissions"] == ROLES["viewer"]["permissions"])
ok("y volver a Jefe de área pide las áreas otra vez", boss.put(f"/api/auth/users/{id('farma')}", json=dict(role="area_head")).status_code == 400)
with D.SessionLocal() as s:
    s.query(M.Employee).filter_by(id=ids["mine2"]).update({"department_id": other.id})
    s.commit()
ok("quien pasa a otra área deja de verse en esta", "Propia2" not in head.get("/api/employees").text and head.get("/api/dashboard/kpis").json()["total_employees"] == 1)

finish()
