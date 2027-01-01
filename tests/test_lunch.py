"""Control del almuerzo: a tiempo, con tardanza, sin marcación del regreso, lo que no se puede saber, el día en curso, permisos y Excel.

Usa una base temporal. Uso: venv/bin/python tests/test_lunch.py
"""
import io
from datetime import date, datetime

from simulator import D, M, app, finish, get_current_user, ok

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.services import attendance_processor as P, lunch

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
hours = dict(shift_type="split", work_start_time="07:30", lunch_start_time="12:00", lunch_end_time="14:00", work_end_time="18:00", work_days="1,2,3,4,5")
db.add_all([
    M.SystemConfig(company_name="Clínica de prueba", mark_late_enable=True),
    M.Schedule(id=1, name="Partido", entry_cutoff_time="10:00", mark_late_entries=True, **hours),
    M.Schedule(id=2, name="Con tolerancia", mark_late_entries=True, late_tolerance_minutes=10, **hours),
    M.Schedule(id=3, name="Corrido", shift_type="continuous", work_start_time="07:00", work_end_time="19:00", work_days="1,2,3,4,5,6,7"),
    M.Department(id=1, name="Urgencias"), M.Holiday(date=date(2026, 9, 9), name="Festivo", is_active=True, is_custom=True),
    M.User(id=1, username="jefe", full_name="Jefe", role="admin", hashed_password="x", is_active=True),
    M.User(id=2, username="lector", full_name="Lector", role="viewer", hashed_password="x", is_active=True, permissions=["reports.view", "payroll.view", "doors.view"]),
    M.User(id=3, username="nadie", full_name="Nadie", role="viewer", hashed_password="x", is_active=True)])
db.commit()
user = [1]
app.dependency_overrides[get_current_user] = lambda: db.get(M.User, user[0])
web, number = TestClient(app), 0
MON, LATER = date(2026, 9, 7), datetime(2026, 9, 30, 12)


def person(marks, day=MON, schedule=1):
    global number
    number += 1
    emp = M.Employee(employee_code=str(8000 + number), first_name=f"P{number}", last_name="PRUEBA", schedule_id=schedule, department_id=1, is_active=True)
    db.add(emp)
    db.flush()
    add(emp.id, marks, day)
    return emp.id


def add(emp, marks, day):
    db.add_all([M.AttendanceRecord(employee_id=emp, event_time=datetime.combine(day, datetime.strptime(m, "%H:%M").time()), event_type="entry", auth_method="face") for m in marks.split()])
    db.commit()


def see(emp, now=LATER, day=MON):
    rows = lunch.days(db, day, day, now, employee_id=emp)
    return (rows[0]["state"], rows[0]["back"] and f"{rows[0]['back']:%H:%M}", rows[0]["late"]) if rows else None


def check(name, marks, expected, schedule=1):
    got = see(person(marks, schedule=schedule))
    ok(f"{name} ({marks})", got == expected, got)


print("── Un día terminado ──")
check("a tiempo", "07:28 12:03 13:57 18:04", ("ontime", "13:57", 0))
check("a la hora exacta", "07:28 12:03 14:00 18:04", ("ontime", "14:00", 0))
check("con tardanza", "07:28 12:03 14:25 18:04", ("late", "14:25", 25))
check("dentro de la tolerancia de su horario", "07:28 12:03 14:09 18:04", ("ontime", "14:09", 0), 2)
check("fuera de la tolerancia", "07:28 12:03 14:11 18:04", ("late", "14:11", 11), 2)
check("no marcó el regreso", "07:28 12:03 18:04", ("missing", None, 0))
check("no marcó nada a mediodía", "07:28 18:04", ("missing", None, 0))
check("solo marcó en la mañana", "07:28", ("missing", None, 0))
check("salida repetida, sin regreso", "07:28 12:01 12:03 18:04", ("missing", None, 0))
check("regresó muy temprano: no se dice que no marcó", "07:03 12:03 12:49 18:32", ("ontime", "12:49", 0))
check("regresó después de las 16:00: es tardanza, no la salida", "07:52 12:05 16:03 19:32", ("late", "16:03", 123))
check("salió tarde y regresó tarde", "08:32 13:20 15:40 18:04", ("late", "15:40", 100))
check("una sola a las 13:08: no se sabe", "07:35 13:08 18:01", ("unclear", None, 0))
check("13:34 y 15:40: no se sabe", "08:32 13:34 15:40 18:04", ("unclear", None, 0))
check("12:03 y 12:14: no se sabe", "07:23 12:03 12:14 18:00", ("unclear", None, 0))
check("dos después de las 16:00 sin salida a almuerzo: no se sabe", "07:37 16:06 18:07", ("unclear", None, 0))
check("salida repetida al final del día", "07:37 12:04 18:03 18:07", ("missing", None, 0))
ok("quien no tiene jornada partida no aparece", see(person("07:00 19:02", schedule=3)) is None)
free = person("08:00 12:00", date(2026, 9, 9))
ok("en festivo no se exige", see(free, day=date(2026, 9, 9)) is None)
ok("sin marcaciones no aparece: eso es ausencia", see(person("")) is None)

print("── Hoy ──")
at = lambda h: datetime.combine(MON, datetime.strptime(h, "%H:%M").time())  # noqa: E731
emp = person("07:28 12:03")
ok("a las 12:30 está en almuerzo", see(emp, at("12:30"))[0] == "open", see(emp, at("12:30")))
ok("a las 14:01 aún no marca", see(emp, at("14:01"))[0] == "waiting")
ok("terminada la jornada, no marcó", see(emp, at("18:01"))[0] == "missing")
ok("en la mañana no aparece", see(person("07:28"), at("09:00")) is None)
ok("si salió a las 13:08 todavía no se duda", see(person("07:28 13:08"), at("13:20"))[0] == "open")
ok("si ya se fue, no marcó el regreso", see(person("07:28 12:03 17:00"), at("17:10"))[0] == "missing")

print("── Por empleado, permisos y Excel ──")
again = person("07:28 12:03 14:30 18:04")
add(again, "07:28 12:03 14:20 18:04", date(2026, 9, 8))
add(again, "07:28 12:03 18:04", date(2026, 9, 10))
add(again, "07:28 12:03 15:00 18:04", date(2026, 9, 11))
db.add(M.AttendanceJustification(employee_id=again, date=date(2026, 9, 11), justification_type="lateness", reason="Cita médica", override_status="justified"))
db.get(M.Employee, again).first_name = "=1+1"
db.commit()
span = "date_from=2026-09-01&date_to=2026-09-30"
get = lambda extra="", kind="": web.get(f"/api/attendance/lunch{kind}?{span}{extra}")  # noqa: E731
top = get("&by=employee").json()["items"][0]
ok("quien más se repite va primero", top["employee_id"] == again and (top["days"], top["late"], top["late_minutes"], top["missing"]) == (4, 2, 50, 1), top)
ok("el día justificado no cuenta en contra", top["justified"] == 1)
data = get().json()
ok("los totales son los de la lista", sum(data["totals"].values()) == data["total"], data["totals"])
ok("el filtro coincide con su total", all(get(f"&state={k}").json()["total"] == data["totals"][k] for k in ("late", "missing", "unclear", "ontime")))
ok("por páginas", len(get("&page_size=5&page=2").json()["items"]) == 5)
ok("un filtro desconocido se rechaza", get("&state=x").status_code == 422)
s = P.process_attendance_report(db, MON, MON, employee_id=again)[0]
ok("la tardanza es la misma de Asistencia", P.late_minutes(s) == (0, 30))
fixed = person("07:28 12:03 18:04")
done = web.post("/api/attendance/manual", json=dict(employee_id=fixed, event_time="2026-09-07T14:12:00", event_type="entry"))
ok("al registrar el regreso queda con su tardanza", done.status_code in (200, 201) and see(fixed) == ("late", "14:12", 12), (done.text, see(fixed)))
data = get().json()
got = get(kind="/excel")
book = load_workbook(io.BytesIO(got.content))
people, days = list(book["Por empleado"].values), list(book["Por día"].values)
ok("Excel: las dos hojas completas", len([r for r in days if r[0] and str(r[0]).startswith("80")]) == data["total"] and any(r[5] == 2 and r[6] == 50 and r[7] == 1 for r in people), people[-3:])
ok("un nombre no se vuelve fórmula", any(c.value == "=1+1 PRUEBA" and c.data_type == "s" for c in book["Por empleado"]["B"]))
user[0] = 2
ok("quien consulta reportes puede verlo", get().status_code == 200 and get(kind="/excel").status_code == 200)
user[0] = 3
ok("sin permisos, no", get().status_code == 403 and get(kind="/excel").status_code == 403)
finish()
