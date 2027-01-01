"""Completar datos con Excel y desactivar a varios: qué cambia, qué se rechaza y que nada se borra de las terminales.

Usa una base temporal y equipos simulados. Uso: venv/bin/python tests/test_employee_data.py
"""
import io
from datetime import date, datetime, timedelta

from simulator import TODAY, D, Fake, M, S, app, finish, get_current_user, ok

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
fakes = [Fake(), Fake()]
for n, fake in enumerate(fakes, 1):
    db.add(M.DeviceConfig(id=n, name=f"Terminal {n}", ip_address="127.0.0.1", port=fake.port, username="u", password="p", is_active=True, is_online=True))
every = "1,2,3,4,5,6,7"
db.add_all([M.SystemConfig(company_name="Prueba"), *(M.Department(id=i, name=n) for i, n in enumerate(("URGENCIAS", "UCI MÉDICA", "FARMACIA"), 1)),
            *(M.Position(id=i, name=n) for i, n in enumerate(("AUXILIAR ENFERMERIA", "PROFESIONAL  DE CARTERA"), 1)),
            M.Schedule(id=1, name="Marcaciones", shift_type="flexible", work_start_time="00:00", work_end_time="00:00", work_days=every),
            M.Schedule(id=2, name="CORRIDO", shift_type="continuous", work_start_time="06:00", work_end_time="18:00", work_days=every),
            M.User(id=1, username="jefe", full_name="Jefe", role="admin", hashed_password="x", is_active=True), M.User(id=2, username="mira", full_name="Mira", role="viewer", hashed_password="x", is_active=True, permissions=["schedules.view"])])
db.commit()
people = {}
for code, name, dept, pos, sched, active in (("101", "Ana", None, None, 1, True), ("102", "Beto", 1, None, 1, True), ("00103", "Caro", None, 1, None, True), ("104", "Dani", 1, 1, 1, True), ("105", "Eva", None, None, 1, False), ("106", "=1+1", None, None, 1, True)):
    emp = M.Employee(employee_code=code, device_user_id=code, first_name=name, last_name="PEÑA", department_id=dept, position_id=pos, schedule_id=sched, is_active=active, created_at=TODAY - timedelta(days=200))
    db.add(emp)
    db.flush()
    people[code] = emp.id
    for n, fake in enumerate(fakes, 1):
        fake.users[code] = dict(name=name)
        fake.faces.add(code)
        db.add(M.EmployeeDeviceSync(employee_id=emp.id, device_id=n, synced=True, blocked=not active))
db.commit()
user = [1]
app.dependency_overrides[get_current_user] = lambda: db.get(M.User, user[0])
web = TestClient(app, raise_server_exceptions=False)
URL = "/api/employees/data/excel"


def emp(code):
    db.expire_all()
    return db.get(M.Employee, people[code])


def sheet_of(content):
    return load_workbook(io.BytesIO(content))


def packed(rows, head=("Código", "Empleado", "Departamento", "Cargo", "Horario"), book=None):
    if book is None:
        book = Workbook()
        book.active.append(head)
        for row in rows:
            book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def load(content, signature="", name="datos.xlsx"):
    return web.post(URL, files=dict(file=(name, content)), data=dict(signature=signature))


print("── Descargar ──")
book = sheet_of(web.get(URL).content)
rows = [[c.value for c in r] for r in book["Empleados"].iter_rows()]
ok("solo activos a los que les falta algo", sorted(r[0] for r in rows[1:]) == ["00103", "101", "102", "106"], rows)
ok("con los datos que ya tienen", next(r for r in rows if r[0] == "102") == ["102", "Beto PEÑA", "URGENCIAS", None, "Marcaciones"])
ok("el código conserva los ceros y un nombre no es fórmula", all(r[n].data_type == "s" for r in book["Empleados"].iter_rows(min_row=2) for n in (0, 1)))
rules = {str(v.sqref): v.formula1 for v in book["Empleados"].data_validations.dataValidation}
ok("con listas para elegir", rules == {"C2:C5": "Listas!$A$2:$A$4", "D2:D5": "Listas!$B$2:$B$3", "E2:E5": "Listas!$C$2:$C$3"}, rules)
ok("todos los activos, si se pide", sheet_of(web.get(f"{URL}?everyone=true").content)["Empleados"].max_row == 6)

print("── Revisar ──")
same = load(web.get(URL).content).json()
ok("el archivo sin tocar no cambia nada", same["changes"] == [] and same["errors"] == [] and same["same"] == 4, same)
sheet = book["Empleados"]
for row in sheet.iter_rows(min_row=2):
    if row[0].value == "101":
        row[2].value, row[3].value = "uci medica", "Auxiliar Enfermería"  # sin tildes ni mayúsculas exactas
    if row[0].value == "00103":
        row[2].value = "FARMACIA"
    if row[0].value == "102":
        row[2].value = None  # ya tiene departamento: vacío no lo borra
good = packed(None, book=book)
seen = load(good).json()
ok("muestra de qué a qué cambia", {c["code"]: [(f["label"], f["old"], f["new"]) for f in c["fields"]] for c in seen["changes"]} ==
   {"101": [("Departamento", None, "UCI MÉDICA"), ("Cargo", None, "AUXILIAR ENFERMERIA")], "00103": [("Departamento", None, "FARMACIA")]}, seen)
ok("y todavía no guarda nada", emp("101").department_id is None)
bad = load(packed([("999", "Nadie", "URGENCIAS"), (101, "Ana Peña", "URGENCIAS"), (101.0, None, "FARMACIA"), ("102", "Ana PEÑA", "FARMACIA"), ("105", None, "URGENCIAS"), ("104", None, "COCINA", "PROFESIONAL DE CARTERA"), (None, "Sin código", "URGENCIAS")])).json()
ok("cada fila con problema dice cuál", [(e["row"], e["problem"].split(".")[0].split(":")[0][:38]) for e in bad["errors"]] == [
    (2, "Ningún empleado tiene ese código"), (4, "El código está repetido"), (5, "El código es de Beto PEÑA, no de ese e"), (6, "El empleado está inactivo"), (7, "No existe el departamento «COCINA»"), (8, "Falta el código")], bad["errors"])
ok("lo demás sí se puede guardar, aunque el código llegue como número", [(c["code"], [f["new"] for f in c["fields"]]) for c in bad["changes"]] == [("101", ["URGENCIAS"]), ("104", ["PROFESIONAL  DE CARTERA"])], bad["changes"])
ok("archivos que no sirven", [load(c, name=n).status_code for c, n in ((b"hola", "a.xlsx"), (packed([], head=("Nombre", "Cargo")), "b.xlsx"), (packed([("101",)], head=("Código", "Otro")), "c.xlsx"), (b"x" * (5 * 1024 * 1024 + 9), "d.xlsx"))] == [400] * 4)

print("── Guardar ──")
ok("con otra revisión no guarda", load(good, "inventada").status_code == 409 and emp("101").department_id is None)
fresh = emp("00103")
fresh.department_id = 1
db.commit()
ok("si alguien cambió los datos entretanto, tampoco", load(good, seen["signature"]).status_code == 409 and emp("101").department_id is None)
emp("00103").department_id = None
db.commit()
done = load(good, seen["signature"])
ok("guarda justo lo revisado", done.json() == {"updated": 2} and (emp("101").department_id, emp("101").position_id, emp("00103").department_id, emp("102").department_id) == (2, 1, 3, 1), done.text)
ok("cargarlo otra vez no hace nada", load(good).json()["changes"] == [])
log = db.query(M.AuditLog).filter(M.AuditLog.details.like("Datos completados%")).one()
ok("queda en la auditoría con cada cambio", "101 (Ana PEÑA): Departamento de «sin asignar» a «UCI MÉDICA»" in log.details and log.user_id == 1, log.details)
ok("nadie se creó ni se eliminó", db.query(M.Employee).count() == 6)
db.add_all([M.EmployeeDailySchedule(employee_id=people["101"], date=TODAY.date() + timedelta(days=d), schedule_id=1) for d in (-2, 2)])
db.commit()
move = packed([("101", None, None, None, "Corrido")])
ok("al cambiar de horario, lo planeado desde hoy deja de valer y lo pasado queda", load(move, load(move).json()["signature"]).status_code == 200 and emp("101").schedule_id == 2
   and [r.date < TODAY.date() for r in db.query(M.EmployeeDailySchedule).filter_by(employee_id=people["101"])] == [True])
user[0] = 2
ok("sin permiso no se descarga ni se carga", web.get(URL).status_code == 403 and load(good).status_code == 403)
ok("ni se desactiva", web.put("/api/employees/bulk-deactivate", json=dict(employee_ids=[people["101"]], last_day="today")).status_code == 403 and emp("101").is_active)
user[0] = 1

print("── Desactivar a varios ──")
old = datetime.combine(TODAY.date() - timedelta(days=45), datetime.min.time()) + timedelta(hours=7)
db.add(M.AttendanceRecord(employee_id=people["101"], event_time=old, event_type="entry", auth_method="face"))
db.add(M.AttendanceRecord(employee_id=people["104"], event_time=TODAY - timedelta(hours=1), event_type="entry", auth_method="face"))
db.commit()
silent = {p["employee_code"]: p for p in web.get("/api/dashboard/kpis/details?type=silent").json()}
ok("la lista de Inicio trae a quién desactivar", silent["101"]["id"] == people["101"] and "104" not in silent, silent)
fakes[1].online = False
ids = [people[c] for c in ("101", "102", "105")]
done = web.put("/api/employees/bulk-deactivate", json=dict(employee_ids=ids, last_day="last_mark")).json()
ok("desactiva solo a los activos y avisa si una terminal no respondió", done == dict(deactivated=2, waiting=2), done)
ok("último día: el de su última marcación, o sin fecha si nunca marcó", emp("101").inactive_since == old.date() and not emp("101").is_active and emp("102").inactive_since is None and not emp("102").is_active)
ok("se bloquean en la terminal, no se borran", not fakes[0].enters("101") and "101" in fakes[0].users and "101" in fakes[0].faces)
fakes[1].online = True
S.sync_job()
ok("la que no respondió los bloquea al volver, sin borrarlos", not fakes[1].enters("101") and not fakes[1].enters("102") and "101" in fakes[1].users and "101" in fakes[1].faces)
ok("su historial sigue", db.query(M.AttendanceRecord).filter_by(employee_id=people["101"]).count() == 1)
ok("los demás siguen entrando", fakes[0].enters("104") and fakes[1].enters("104") and emp("104").is_active)
web.put("/api/employees/bulk-deactivate", json=dict(employee_ids=[people["106"]], last_day="today"))
ok("o hoy, si se elige", emp("106").inactive_since == TODAY.date() or emp("106").inactive_since == date.today())
ok("queda en la auditoría", db.query(M.AuditLog).filter(M.AuditLog.details.like("Desactivados en lote 2 empleados%")).count() == 1)
ok("si ninguno está activo, lo dice", web.put("/api/employees/bulk-deactivate", json=dict(employee_ids=ids, last_day="today")).status_code == 404)
finish()
