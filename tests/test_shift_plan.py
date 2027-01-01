"""Cuadro mensual de turnos: guardar, Excel de ida y vuelta, permisos y qué cambia en asistencia, ausencias y nómina.

Usa una base temporal. Uso: venv/bin/python tests/test_shift_plan.py
"""
import io
from datetime import date, datetime, timedelta

from simulator import D, M, app, finish, get_current_user, ok

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.services import attendance_processor as P, payroll, shift_plan

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
every = "1,2,3,4,5,6,7"
db.add_all([
    M.SystemConfig(company_name="Clínica de prueba", mark_late_enable=True), M.Department(id=1, name="Urgencias"), M.Department(id=2, name="UCI"), M.Position(id=1, name="Enfermería"),
    M.Schedule(id=1, name="Marcaciones", shift_type="flexible", work_start_time="00:00", work_end_time="00:00", work_days=every),
    M.Schedule(id=2, name="Día", shift_type="continuous", work_start_time="07:00", work_end_time="19:00", work_days=every),
    M.Schedule(id=3, name="Noche", shift_type="continuous", work_start_time="19:00", work_end_time="07:00", work_days=every),
    M.Schedule(id=4, name="Lunes corto", shift_type="continuous", work_start_time="08:00", work_end_time="12:00", work_days="1"),
    M.Schedule(id=5, name="Diurno", shift_type="split", work_start_time="07:30", lunch_start_time="12:00", lunch_end_time="14:00", work_end_time="18:00", work_days="1,2,3,4,5"),
    M.Holiday(date=date(2027, 1, 11), name="Reyes", is_active=True, is_custom=True),
    M.User(id=1, username="jefe", full_name="Jefe", role="admin", hashed_password="x", is_active=True),
    M.User(id=2, username="mira", full_name="Mira", role="viewer", hashed_password="x", is_active=True, permissions=["schedules.view"]),
    M.User(id=3, username="nadie", full_name="Nadie", role="viewer", hashed_password="x", is_active=True)])
db.flush()
for id, code, name, dept, sched, active in ((1, "00101", "Ana", 1, 1, True), (2, "102", "Beto", 1, 1, True), (3, "103", "=1+1", None, 5, True), (4, "104", "Dani", 2, 1, True), (5, "105", "Eva", 1, 1, False)):
    db.add(M.Employee(id=id, employee_code=code, device_user_id=code, first_name=name, last_name="PEÑA", department_id=dept, position_id=1, schedule_id=sched, is_active=active, created_at=datetime(2026, 1, 1)))
db.commit()
user = [1]
app.dependency_overrides[get_current_user] = lambda: db.get(M.User, user[0])
web = TestClient(app, raise_server_exceptions=False)
URL = "/api/employees/daily-schedules/plan"
NOW = datetime(2027, 1, 31, 12)
number = 0


def mark(emp, *times):
    global number
    for text in times:
        number += 1
        db.add(M.AttendanceRecord(employee_id=emp, device_event_id=str(number), event_time=datetime.strptime(text, "%Y-%m-%d %H:%M"), event_type="entry", auth_method="face"))
    db.commit()


def put(*changes):
    return web.put(URL, json=dict(changes=[dict(employee_id=e, date=d, shift=s) for e, d, s in changes]))


def get(**params):
    return web.get(URL, params=dict(month="2027-01", **params)).json()


def day(emp, text, now=NOW):
    db.expire_all()
    person, when = db.get(M.Employee, emp), date.fromisoformat(text)
    return P._day_calculator(db, [person], when, when, now)(person, when)


print("── Ver y guardar ──")
data = get(department_id=1)
ok("los activos del departamento, en orden", [p["id"] for p in data["people"]] == [1, 2], data["people"])
ok("sin departamento", [p["id"] for p in get(department_id=0)["people"]] == [3])
ok("todos", len(get()["people"]) == 4)
ok("siglas únicas y sin el horario flexible", [(s["id"], s["code"]) for s in data["shifts"]] == [(2, "D"), (3, "N"), (4, "LU"), (5, "DI")], data["shifts"])
ok("con los festivos del mes", data["holidays"].get("2027-01-11") == "Reyes")
r = put((1, "2027-01-04", 2), (1, "2027-01-05", 3), (1, "2027-01-06", 0), (2, "2027-01-04", 3))
ok("guarda varios días a la vez", r.json() == dict(days=4, people=2), r.text)
ok("y se ven al volver", get(department_id=1)["people"][0]["plan"] == {"2027-01-04": 2, "2027-01-05": 3, "2027-01-06": 0})
ok("solo cuenta lo que cambia", put((1, "2027-01-04", 2), (1, "2027-01-05", None)).json() == dict(days=1, people=1))
ok("quitar lo que no estaba no es un cambio", put((1, "2027-01-09", None)).json() == dict(days=0, people=0))
ok("la programación semanal ve lo mismo", {d["date"] for d in web.get("/api/employees/daily-schedules?start_date=2027-01-01&end_date=2027-01-31&employee_id=1").json()} == {"2027-01-04", "2027-01-06"})
before = db.query(M.EmployeeDailySchedule).count()
for name, change in (("antes del 2027", (1, "2026-12-31", 2)), ("empleado inactivo", (5, "2027-01-07", 2)), ("turno que no existe", (1, "2027-01-07", 99)), ("horario flexible", (1, "2027-01-07", 1))):
    ok(f"rechaza: {name}", put((2, "2027-01-20", 2), change).status_code == 400)
db.expire_all()
ok("si algo se rechaza no se guarda nada", db.query(M.EmployeeDailySchedule).count() == before)
ok("mes inválido", web.get(URL, params=dict(month="2027-13")).status_code == 400)
ok("queda en la auditoría", db.query(M.AuditLog).filter(M.AuditLog.details.like("Cuadro de turnos del 2027-01-04 al 2027-01-06%")).count() == 1)
user[0] = 2
ok("quien solo mira puede ver, no guardar ni usar el Excel", (web.get(URL, params=dict(month="2027-01")).status_code, put((1, "2027-01-07", 2)).status_code, web.get(f"{URL}/excel?month=2027-01").status_code,
                                                             web.post(f"{URL}/excel", files=dict(file=("a.xlsx", b"x"))).status_code) == (200, 403, 403, 403))
user[0] = 3
ok("sin permisos no ve nada", web.get(URL, params=dict(month="2027-01")).status_code == 403)
user[0] = 1

print("── Qué cambia en asistencia ──")
mark(1, "2027-01-04 06:55", "2027-01-04 19:08")
s = day(1, "2027-01-04")
ok("vino a su turno: horas de sus marcaciones", (s["planned"], s["minutes_worked"], s["turns"][0]["name"], s["turns"][0]["minutes_after_start"]) == ("Día", 733, "Día", 0), s)
ok("asistió, sin tardanza", P.day_status(s) == ("ontime", "Asistió") and not s["is_late"])
mark(2, "2027-01-04 06:50", "2027-01-04 19:05")
s = day(2, "2027-01-04")
ok("cambió de turno: no pierde sus horas ni es ausente", (s["planned"], s["minutes_worked"], P.is_absent(s)) == ("Noche", 735, False), s)
old = P.calculate_daily_summary(db.get(M.Employee, 2), db.query(M.AttendanceRecord).filter_by(employee_id=2).all(), date(2026, 12, 1), None)
ok("antes del 2027 no hay turno programado en el cálculo", old["planned"] is None)
put((1, "2027-01-07", 2), (1, "2027-01-08", 2), (1, "2027-01-11", 2), (1, "2027-01-12", 3), (1, "2027-01-13", 3), (2, "2027-01-11", 0))
ok("no vino a su turno: ausente", P.day_status(day(1, "2027-01-07"))[0] == "absent")
ok("sin turno programado no se puede decir que faltó", P.day_status(day(1, "2027-01-09"))[0] == "unmarked")
ok("antes de la hora está pendiente", P.day_status(day(1, "2027-01-08", datetime(2027, 1, 8, 6)))[0] == "pending")
s = day(1, "2027-01-11")
ok("con turno programado en un festivo, no venir es ausencia", P.day_status(s)[0] == "absent" and P.is_absent(s) and P.expected_day(s), P.day_status(s))
ok("sin turno, el festivo es descanso", P.day_status(day(4, "2027-01-11")) == ("off", "Festivo"))
mark(1, "2027-01-12 19:20", "2027-01-13 07:10")
s = day(1, "2027-01-12")
ok("turno de noche: cuenta el día en que empieza y dice cuánto después llegó", (s["minutes_worked"], s["turns"][0]["name"], s["turns"][0]["minutes_after_start"]) == (710, "Noche", 20), s["turns"])
ok("salir de la noche anterior no tapa la ausencia de esa noche", P.day_status(day(1, "2027-01-13"))[0] == "absent", P.day_status(day(1, "2027-01-13")))
db.add(M.EmployeeLeave(employee_id=1, leave_type="vacation", start_date=date(2027, 1, 7), end_date=date(2027, 1, 8)))
db.commit()
ok("la novedad prevalece sobre el turno", P.day_status(day(1, "2027-01-07")) == ("leave", "Vacaciones") and get(department_id=1)["people"][0]["leaves"] == {"2027-01-07": "Vacaciones", "2027-01-08": "Vacaciones"})
counts = P.day_counts([day(1, d) for d in ("2027-01-04", "2027-01-12", "2027-01-13")])
ok("cuenta la ausencia y no inventa puntualidad", (counts["absent"], counts["fixed"], P.punctuality(counts), P.absence_rate(counts)) == (1, 3, None, 33.3), counts)
found = payroll._summary(db, date(2027, 1, 4), date(2027, 1, 12), NOW)
row = next(i for i in found["rows"] if "00101" in map(str, i.values()))
ok("nómina: las horas de las marcaciones", 733 + 710 in row.values(), row)
db.add(M.EmployeeDailySchedule(employee_id=3, date=date(2027, 1, 4), schedule_id=2))
db.commit()
mark(3, "2027-01-04 07:30", "2027-01-04 19:00")
s = day(3, "2027-01-04")
ok("quien tiene horario fijo se calcula como siempre", s["planned"] is None and s["is_late"] and s["minutes_worked"] == 690 and not s["turns"], s)

print("── Excel ──")
content = web.get(f"{URL}/excel?month=2027-01&department_id=1").content
book = load_workbook(io.BytesIO(content))
sheet = book["Cuadro"]
ok("una fila por empleado y una columna por día", (sheet.max_row, sheet["AH2"].value, sheet["A4"].value, sheet["G4"].value, sheet["I4"].value) == (5, 31, "00101", "D", "L"), [c.value for c in sheet[4]])
ok("con la lista de siglas", [(r[0].value, r[1].value) for r in book["Turnos"].iter_rows(min_row=2)] == [("D", "Día"), ("N", "Noche"), ("LU", "Lunes corto"), ("DI", "Diurno"), ("L", "Descanso"), ("-", "Quitar lo programado")])
ok("un nombre no es fórmula", load_workbook(io.BytesIO(web.get(f"{URL}/excel?month=2027-01&department_id=0").content))["Cuadro"]["B4"].data_type == "s")


def pack(book):
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def load(content, signature=""):
    return web.post(f"{URL}/excel", files=dict(file=("cuadro.xlsx", content)), data=dict(signature=signature))


r = load(content).json()
ok("sin tocarlo no cambia nada", (r["days"], r["errors"], r["month"]) == (0, [], "2027-01"), r)
ok("y no deja guardar", load(content, r["signature"]).status_code == 400)
sheet["R4"], sheet["S4"], sheet["T4"], sheet["G4"], sheet["R5"], sheet["S5"] = "n", "Noche", "l", "-", "X", "D"
sheet.append(["999", "Otra persona", None, "D"])
sheet.append(["102", "Beto PEÑA", None, "D"])
changed = pack(book)
r = load(changed).json()
ok("resume los cambios por empleado", r["days"] == 5 and r["people"][0] == dict(code="00101", name="Ana PEÑA", days=4, removed=1, shifts=[dict(name="Noche", days=2), dict(name="Descanso", days=1)]), r)
ok("y dice qué no entiende", [(e["row"], e["problem"]) for e in r["errors"]] == [(5, "La sigla «X» no existe (día 15)."), (6, "Ningún empleado tiene ese código."), (7, "El código está repetido: ya aparece en la fila 5.")], r["errors"])
ok("revisar no guarda", "2027-01-15" not in get(department_id=1)["people"][0]["plan"])
ok("si cambió algo desde la revisión, no guarda", put((1, "2027-01-15", 3)).status_code == 200 and load(changed, r["signature"]).status_code == 409)
r = load(changed).json()
ok("al confirmar guarda", load(changed, r["signature"]).json() == dict(days=4, people=2))
plan = get(department_id=1)["people"]
ok("quedó como el archivo", {k: plan[0]["plan"].get(k) for k in ("2027-01-04", "2027-01-15", "2027-01-16", "2027-01-17")} == {"2027-01-04": None, "2027-01-15": 3, "2027-01-16": 3, "2027-01-17": 0} and plan[1]["plan"]["2027-01-16"] == 2, plan)
book["Cuadro"]["U4"] = "N"
renamed = pack(book)
db.get(M.Schedule, 3).name = "Turno de noche"
db.commit()
r = load(renamed).json()
ok("si el turno cambió de nombre después de descargarlo, lo dice", any("El turno «Noche» ya no existe" in e["problem"] for e in r["errors"]) and not any(s["name"] == "Noche" for p in r["people"] for s in p["shifts"]), r)
db.get(M.Schedule, 3).name = "Noche"
db.commit()
old = load_workbook(io.BytesIO(web.get(f"{URL}/excel?month=2026-12&department_id=1").content))
old["Cuadro"]["D4"] = "D"
ok("no cambia meses anteriores a 2027", load(pack(old)).json()["days"] == 0 and "desde el 01/01/2027" in load(pack(old)).json()["errors"][0]["problem"])
for name, bad in (("no es un Excel", b"hola"), ("es otro Excel", web.get("/api/employees/data/excel").content)):
    ok(f"rechaza si {name}", load(bad).status_code == 400)
finish()
