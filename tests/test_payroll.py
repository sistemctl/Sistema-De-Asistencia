"""Jornadas por revisar y resumen para nómina: reparto de horas calculado a mano, turnos confirmados, permisos y Excel.

Usa una base temporal. Uso: venv/bin/python tests/test_payroll.py
"""
import io
from datetime import date, datetime, time, timedelta

from simulator import D, M, app, finish, get_current_user, ok, real_engine

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import inspect, text
from sqlalchemy.pool import StaticPool

from backend.services import attendance_processor as P, payroll
from migrations.migration_payroll import run_migration

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
every = "1,2,3,4,5,6,7"
db.add_all([
    M.SystemConfig(company_name="Clínica de prueba", mark_late_enable=True),
    M.Schedule(id=1, name="Marcaciones", shift_type="flexible", work_start_time="00:00", work_end_time="00:00", work_days=every),
    M.Schedule(id=2, name="Partido", shift_type="split", work_start_time="07:30", lunch_start_time="12:00", lunch_end_time="14:00", work_end_time="18:00", work_days="1,2,3,4,5"),
    M.Schedule(id=3, name="Noche fija", shift_type="continuous", work_start_time="18:00", work_end_time="06:00", work_days=every),
    M.Department(id=1, name="Urgencias"), M.Holiday(date=date(2026, 9, 9), name="Festivo", is_active=True, is_custom=True),
    M.User(id=1, username="jefe", full_name="Quien Confirma", role="admin", hashed_password="x", is_active=True),
    M.User(id=2, username="lector", full_name="Solo Mira", role="viewer", hashed_password="x", is_active=True, permissions=["reports.view", "payroll.view", "doors.view"]),
    M.User(id=3, username="nadie", full_name="Sin Permisos", role="viewer", hashed_password="x", is_active=True)])
db.commit()
user = [1]
app.dependency_overrides[get_current_user] = lambda: db.get(M.User, user[0])
web = TestClient(app)
number = 0


def at(text):
    day, hour = text.split()
    return datetime.strptime(hour, "%H:%M").replace(2026, 9, 1) + timedelta(days=int(day) - 1)


def person(*marks, schedule=1, name="PRUEBA"):
    """Septiembre de 2026: el 6, el 13 y el 20 son domingo; el 9 es festivo."""
    global number
    number += 1
    emp = M.Employee(employee_code=str(7000 + number), first_name=f"P{number}", last_name=name, schedule_id=schedule, department_id=1, is_active=True)
    db.add(emp)
    db.flush()
    db.add_all([M.AttendanceRecord(employee_id=emp.id, event_time=at(m), event_type="entry", auth_method="face") for m in marks])
    db.commit()
    return emp.id


def row(emp, first=1, last=30):
    return payroll.summary(db, date(2026, 9, first), date(2026, 9, last), employee_id=emp)["rows"][0]


def hours(emp, **kw):
    r = row(emp, **kw)
    return tuple(r[k] for k in payroll.KINDS)


print("── Reparto de horas ──")
night, rest = (time(19), time(6)), {date(2026, 9, 9)}
split = lambda a, b, n=night: tuple(payroll.split_minutes([(at(a), at(b))], n, rest).values())  # noqa: E731
ok("de 18:00 a 6:00 entre semana: 1 h de día y 11 de noche", split("7 18:00", "8 06:00") == (60, 660, 0, 0), split("7 18:00", "8 06:00"))
ok("de 7:00 a 19:00 entre semana: todo de día", split("7 07:00", "7 19:00") == (720, 0, 0, 0))
ok("sábado 19:00 a domingo 7:00: 5 h de noche, y en domingo 6 de noche y 1 de día", split("5 19:00", "6 07:00") == (0, 300, 60, 360), split("5 19:00", "6 07:00"))
ok("domingo 19:00 a lunes 7:00: 5 h de noche en domingo, 6 de noche y 1 de día", split("6 19:00", "7 07:00") == (60, 360, 0, 300), split("6 19:00", "7 07:00"))
ok("víspera de festivo 18:00 a 6:00", split("8 18:00", "9 06:00") == (60, 300, 0, 360), split("8 18:00", "9 06:00"))
ok("festivo completo de 7:00 a 19:00", split("9 07:00", "9 19:00") == (0, 0, 720, 0))
ok("otra hora de noche: desde las 21:00", split("7 18:00", "8 06:00", (time(21), time(6))) == (180, 540, 0, 0))
ok("noche que no pasa de medianoche: de 0:00 a 5:00", split("7 22:00", "8 06:00", (time(0), time(5))) == (180, 300, 0, 0), split("7 22:00", "8 06:00", (time(0), time(5))))
parts = [(at("5 18:47") + timedelta(seconds=s), at("6 07:12") + timedelta(seconds=59 - s)) for s in range(60)]
ok("los segundos no se pierden ni se cuentan dos veces", all(sum(payroll.split_minutes([p], night, rest).values()) == int((p[1] - p[0]).total_seconds() // 60) for p in parts))

print("── Resumen ──")
emp = person("7 18:00", "8 06:00", "12 18:55", "13 07:05")
ok("dos noches del mismo empleado", hours(emp) == (60 + 5, 660 + 300, 65, 360), hours(emp))
ok("el total es el mismo de Asistencia", row(emp)["total"] == sum(s["minutes_worked"] or 0 for s in P.process_attendance_report(db, date(2026, 9, 1), date(2026, 9, 30), employee_id=emp)) == 720 + 730)
last = person("30 18:50", "31 07:10")
ok("el turno que empieza el último día cuenta entero en ese mes", row(last)["total"] == 740 and row(last)["shifts"] == 1, row(last))
ok("y nada en el siguiente", payroll.summary(db, date(2026, 10, 1), date(2026, 10, 31), employee_id=last)["rows"][0]["total"] == 0)
fixed = person("7 07:30", "7 12:00", "7 14:00", "7 18:00", "8 07:30", "8 18:00", "10 07:30", "10 12:00", "10 14:00", schedule=2)
r = row(fixed)
ok("jornada partida: sin el almuerzo", (r["total"], r["shifts"], r["review"]) == (510 + 270, 1, 2), r)
reasons = [(j["date"].day, j["state"], payroll.reason_text(j) if j["missing"] else "") for j in payroll.summary(db, date(2026, 9, 1), date(2026, 9, 30), employee_id=fixed)["detail"]]
ok("y dice qué falta", reasons == [(7, "ok", ""), (8, "review", "Faltan la salida a almuerzo y el regreso de almuerzo"), (10, "review", "Falta la salida")], reasons)
whole_day = person("7 19:03", "8 06:55", "8 06:56", schedule=3)
db.get(M.Employee, whole_day).schedule_id = None
db.commit()
ok("una sola marcación no es entrada y salida a la vez", [payroll.reason_text(j) for j in payroll.summary(db, date(2026, 9, 1), date(2026, 9, 30), employee_id=whole_day)["detail"]] == ["Falta la salida"] * 2)
ok("noche con horas fijas", hours(person("7 18:00", "8 06:00", schedule=3)) == (60, 660, 0, 0))
ok("quien no marcó aparece en cero", payroll.state_text(row(person())) == "Sin jornadas")
week = person(*(m for d in (1, 2, 3, 4) for m in (f"{d} 06:50", f"{d} 18:55")), "31 06:50", "31 18:55")
ok("más de 42 horas de lunes a domingo", row(week)["over"] == 4 * 725 - 42 * 60, row(week)["over"])
ok("una semana partida por el período se cuenta una vez, donde termina", row(week, 1, 3)["over"] == 0 and row(week, 4, 15)["over"] == 4 * 725 - 42 * 60, (row(week, 1, 3)["over"], row(week, 4, 15)["over"]))
many = person(*(m for d in range(1, 29) for m in ((f"{d} 18:{50 + d % 9}", f"{d + 1} 07:{10 + d % 9}") if d % 3 else ())))
whole = payroll.summary(db, date(2026, 9, 1), date(2026, 9, 30))
ok("todas las filas suman sus cuatro tipos", all(sum(r[k] for k in payroll.KINDS) == r["total"] for r in whole["rows"]) and row(many)["total"] > 10000)
ok("dos quincenas suman el mes", all(a["total"] + b["total"] == c["total"] and a["review"] + b["review"] == c["review"] for a, b, c in zip(
    payroll.summary(db, date(2026, 9, 1), date(2026, 9, 15))["rows"], payroll.summary(db, date(2026, 9, 16), date(2026, 9, 30))["rows"], whole["rows"])))

print("── En curso ──")
working = person("7 18:50")
now, get = at("7 23:00"), payroll.get_local_now
payroll.get_local_now = lambda: now
halfway = person("7 07:30", "7 12:00", schedule=2)
ok("quien sigue en turno no está por revisar", (row(working)["open"], row(working)["review"]) == (1, 0) and payroll.state_text(row(working)) == "En curso")
now = at("7 13:00")
ok("la jornada partida a mediodía tampoco", (row(halfway)["open"], row(halfway)["review"], row(halfway)["total"]) == (1, 0, 270), row(halfway))
now = at("7 23:30")
ok("pero sí si pasó su hora y no volvió a marcar", (row(halfway)["open"], row(halfway)["review"]) == (0, 1))
payroll.get_local_now = get

print("── Jornadas por revisar ──")
lonely = person(*(m for d in (1, 2, 3, 4) for m in (f"{d} 18:50", f"{d + 1} 07:10")), "14 18:52", name="SOLA")
find = lambda **q: web.get("/api/attendance/review", params=dict(date_from="2026-09-01", date_to="2026-09-30", **q))  # noqa: E731
item = find(search="sola").json()["items"]
ok("falta la salida, y a qué hora suele salir", len(item) == 1 and item[0]["text"] == "Falta la salida" and item[0]["usual"] == dict(time="07:10", next_day=True, previous_day=False, times=4), item)
ok("filtrar por motivo", find(search="sola", reason="entry").json()["total"] == 0 and find(search="sola", reason="exit").json()["total"] == 1 and find(reason="nada").status_code == 422)
ok("más de tres meses, no", web.get("/api/attendance/review?date_from=2026-01-01&date_to=2026-09-30").status_code == 400)
mark = lambda when, kind="exit", pair=None, who=None: web.post("/api/attendance/manual", json=dict(employee_id=who or lonely, event_time=when, event_type=kind, pair_with=pair))  # noqa: E731
ok("una salida anterior a la entrada se rechaza", mark("2026-09-14T10:00:00", pair="2026-09-14T18:52:00").status_code == 400)
ok("y una a más de 16 horas", mark("2026-09-15T12:00:00", pair="2026-09-14T18:52:00").status_code == 400)
ok("y si la otra marcación no existe", mark("2026-09-15T07:00:00", pair="2026-09-14T18:53:00").status_code == 404)
ok("nada de eso guardó la marcación", db.query(M.AttendanceRecord).filter_by(employee_id=lonely, auth_method="manual").count() == 0)
before = row(lonely)["total"]
ok("al registrar la que falta, suma sus horas", mark("2026-09-14T21:40:00", pair="2026-09-14T18:52:00").status_code == 201 and row(lonely)["total"] - before == 168 and row(lonely)["review"] == 0, row(lonely))

two = person("21 06:12", "21 20:55", name="SUELTAS")
ok("si la que falta ya estaba marcada, se unen sin repetirla", mark("2026-09-21T20:55:00", pair="2026-09-21T06:12:00", who=two).status_code == 201
   and (row(two)["total"], row(two)["shifts"], row(two)["review"]) == (883, 1, 0) and db.query(M.AttendanceRecord).filter_by(employee_id=two).count() == 2, row(two))
odd = person("15 16:15", "16 07:15", name="DUDOSA")
item = find(search="dudosa").json()["items"][0]
ok("dos marcaciones poco claras se pueden confirmar", item["reason"] == "unclear" and item["start"] and item["end"] and not item["missing"], item)
pair = dict(employee_id=odd, start_time=item["start"], end_time=item["end"])
user[0] = 2
ok("quien solo consulta no confirma", web.post("/api/attendance/shifts/confirm", json=pair).status_code == 403 and find().status_code == 200)
user[0] = 3
ok("sin permisos no ve la lista ni la nómina", find().status_code == 403 and web.get("/api/reports/payroll?date_from=2026-09-01&date_to=2026-09-30").status_code == 403)
user[0] = 1
done = web.post("/api/attendance/shifts/confirm", json=pair)
ok("confirmado: cuentan sus horas", done.status_code == 201 and row(odd)["total"] == 900 and find(search="dudosa").json()["total"] == 0, done.text)
ok("dos veces, no", web.post("/api/attendance/shifts/confirm", json=pair).status_code == 409)
seen = web.get("/api/attendance/shifts/confirmed?date_from=2026-09-01&date_to=2026-09-30&search=dudosa").json()["items"]
ok("queda quién lo hizo, también en la auditoría", seen[0]["user"] == "Quien Confirma" and db.query(M.AuditLog).filter_by(entity="ShiftConfirmation", action="CREATE").count() == 2, seen)
day = P.process_attendance_report(db, date(2026, 9, 15), date(2026, 9, 15), employee_id=odd)[0]
ok("Asistencia dice lo mismo", day["minutes_worked"] == 900 and P.day_status(day) == ("ontime", "Asistió") and day["turns"][0]["confirmed"])
db.add(M.AttendanceRecord(employee_id=odd, event_time=at("15 16:13"), event_type="entry", auth_method="face"))
db.commit()
ok("una marcación casi igual que llega después no lo daña", row(odd)["total"] == 900 and row(odd)["review"] == 0, row(odd))
ok("se puede anular", web.delete(f"/api/attendance/shifts/confirm/{done.json()['id']}").status_code == 204 and row(odd)["review"] == 1 and row(odd)["total"] == 0)

print("── Corregir varias a la vez ──")
night, morning = person("22 18:52", name="LOTE"), person("23 07:10", name="LOTE")
split, fixed = person("21 07:30", "21 18:00", schedule=2, name="LOTE"), person("22 18:01", schedule=3, name="LOTE")
doubt, wrong, gone = person("21 16:15", "22 07:15", name="LOTE"), person("21 07:25", schedule=2, name="LOTE"), person("24 18:50", name="LOTE")
seen = {i["employee_id"]: i for i in find(search="lote").json()["items"]}
ok("las siete están por revisar, y dicen qué les falta", len(seen) == 7 and [m["slot"] for m in seen[split]["missing"]] == ["lunch_out", "lunch_in"] and seen[morning]["missing"][0]["slot"] == "start", seen)
case = lambda who, confirm=False, **times: dict(employee_id=who, day=seen[who]["date"], start=seen[who]["start"], end=seen[who]["end"], times=times, confirm=confirm)  # noqa: E731
batch = lambda *items: web.post("/api/attendance/review/batch", json=dict(items=list(items)))  # noqa: E731
user[0] = 2
ok("quien solo consulta no corrige", batch(case(night, end="07:05")).status_code == 403)
user[0] = 1
mark("2026-09-25T07:00:00", pair="2026-09-24T18:50:00", who=gone)
manual = lambda: db.query(M.AttendanceRecord).filter_by(auth_method="manual").count()  # noqa: E731
count, logs = manual(), db.query(M.AuditLog).count()
r = batch(case(night, end="07:05"), case(morning, start="18:55"), case(split, lunch_out="12:02", lunch_in="13:58"), case(fixed, end="06:03"), case(doubt, confirm=True),
          case(wrong, lunch_out="12:00", lunch_in="11:00", end="18:00"), case(gone, end="07:10")).json()
ok("guarda las buenas y dice cuáles no", r["saved"] == 5 and [(e["index"], e["problem"].split(".")[0]) for e in r["errors"]] == [(5, "Las horas no están en orden"), (6, "Esa jornada ya no está por revisar o cambió")], r)
ok("la salida cae al día siguiente", row(night)["total"] == 733 and row(night)["review"] == 0, row(night))
ok("la entrada cae la noche anterior", row(morning)["total"] == 735 and db.query(M.AttendanceRecord).filter_by(employee_id=morning, event_time=datetime(2026, 9, 22, 18, 55)).count() == 1, row(morning))
ok("horario partido: las dos del almuerzo", row(split)["total"] == 272 + 242 and row(split)["review"] == 0, row(split))
ok("horario fijo de noche: la salida es de la mañana siguiente", row(fixed)["total"] == 722, row(fixed))
ok("el turno confirmado suma", row(doubt)["total"] == 900, row(doubt))
ok("de una jornada con problema no se guarda ninguna hora", manual() == count + 5 and row(wrong)["review"] == 1)
ok("cada marcación queda en la auditoría", db.query(M.AuditLog).count() == logs + 6)
ok("repetirlas no las duplica", batch(case(night, end="07:05"), case(split, lunch_out="12:02")).json()["saved"] == 0 and manual() == count + 5)
ok("no acepta una hora de algo que no falta, ni confirmar si falta una marcación", [e["problem"].split(":")[0].split(".")[0] for e in batch(case(wrong, start="07:00")).json()["errors"] + batch(case(wrong, confirm=True)).json()["errors"]]
   == ["Esa marcación ya no falta", "A esa jornada le falta una marcación"])
count = manual()
early = batch(case(wrong, lunch_out="12:00", lunch_in="12:40", end="18:00")).json()
ok("una hora que ese horario no toma en cuenta se avisa y no se guarda", early["errors"][0]["problem"] == "Con el horario de ese día, las 12:40 no cuentan como el regreso de almuerzo. No se guardó." and manual() == count, early)
far = person("27 18:50", name="LEJOS")
seen[far] = find(search="lejos").json()["items"][0]
ok("más de 16 horas de turno, no", "más de 16 horas" in batch(case(far, end="12:00")).json()["errors"][0]["problem"] and row(far)["review"] == 1)
payroll.get_local_now = lambda: at("21 17:30") + timedelta(hours=6)
import backend.utils as U  # noqa: E402
U_get, U.get_local_now = U.get_local_now, lambda: at("21 23:30")
ok("una hora que no ha pasado, no", batch(case(wrong, end="23:50")).json()["errors"][0]["problem"] == "Esa hora todavía no ha pasado.")
payroll.get_local_now, U.get_local_now = get, U_get
ok("vacío o con una hora mal escrita, no", batch().status_code == 422 and batch(case(wrong, end="25:00")).status_code == 422)

print("── Excel, parámetros y migración ──")
db.get(M.Employee, odd).first_name = "=1+1"
db.commit()
got = web.get("/api/reports/payroll/excel?date_from=2026-09-01&date_to=2026-09-30")
book = load_workbook(io.BytesIO(got.content))
table = list(book["Resumen"].values)
head = next(i for i, v in enumerate(table) if v[0] == "Código")
lines, total = table[head + 1:-1], table[-1]
ok("una fila por empleado y el total", len(lines) == number and abs(sum(v[9] for v in lines) - total[9]) < .001 and abs(sum(total[5:9]) - total[9]) < .001, total)
ok("señala a quien le faltan horas", any("ATENCIÓN" in str(v[0]) for v in table[:head]) and {v[14] for v in lines if v[11]} == {"Incompleto: faltan horas"})
ok("un nombre no se vuelve fórmula", any(c.value == "=1+1 DUDOSA" and c.data_type == "s" for c in book["Resumen"]["B"]))
detail = list(book["Jornadas"].values)
ok("cada jornada con su entrada y su salida", any(v[4] == at("7 18:00") and v[7] == at("8 06:00") and v[12] == 12 for v in detail) and "Falta la salida" in {v[14] for v in detail})
view = web.get("/api/reports/payroll?date_from=2026-09-01&date_to=2026-09-30&search=sola").json()
ok("la pantalla da lo mismo", len(view["items"]) == 1 and view["items"][0]["total"] == row(lonely)["total"] and view["rules"] == dict(night_start="19:00", night_end="06:00", weekly_hours=42))
ok("cambiar la noche", web.patch("/api/settings", json=dict(night_start="21:00", weekly_hours=40)).status_code == 200 and hours(emp)[0] > 60 and web.get("/api/settings").json()["weekly_hours"] == 40)
ok("una hora imposible se rechaza", [web.patch("/api/settings", json=d).status_code for d in (dict(night_start="25:00"), dict(weekly_hours=0), dict(night_start="06:00"))] == [422, 422, 400])
old = real_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
M.Base.metadata.create_all(old, tables=[t for t in M.Base.metadata.sorted_tables if t.name not in ("system_config", "shift_confirmations")])
with old.begin() as c:
    c.execute(text("CREATE TABLE system_config (id INTEGER PRIMARY KEY)"))
    c.execute(text("INSERT INTO system_config VALUES (1)"))
ok("la migración agrega lo que falta y se puede repetir", len(run_migration(old)) == 4 and run_migration(old) == [] and inspect(old).has_table("shift_confirmations"))
with old.connect() as c:
    ok("con los valores iniciales", tuple(c.execute(text("SELECT night_start, night_end, weekly_hours FROM system_config")).one()) == ("19:00", "06:00", 42))
finish()
