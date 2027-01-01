"""Los turnos de quien no tiene horas fijas: cada entrada con su salida, aunque el turno pase de medianoche.

Usa una base temporal. Uso: venv/bin/python tests/test_shifts.py
"""
import io
from datetime import date, datetime, timedelta

from simulator import D, M, app, finish, get_current_user, ok, real_engine

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import inspect, text
from sqlalchemy.pool import StaticPool

from backend.services import attendance_processor as P
from backend.services.report_generator import generate_attendance_excel
from migrations.migration_reference_shifts import run_migration

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
db.add(M.SystemConfig(company_name="Clínica de prueba", mark_late_enable=True, mark_late_limit_minutes=0))
every = "1,2,3,4,5,6,7"
db.add_all([
    M.Schedule(id=1, name="Marcaciones", shift_type="flexible", work_start_time="00:00", work_end_time="00:00", work_days=every),
    M.Schedule(id=2, name="Noche", shift_type="continuous", work_start_time="18:00", work_end_time="06:00", work_days=every),
    M.Schedule(id=3, name="Solo entre semana", shift_type="flexible", work_start_time="00:00", work_end_time="00:00", work_days="1,2,3,4,5"),
    M.Holiday(date=date(2026, 9, 9), name="Festivo", is_active=True, is_custom=True)])
db.commit()
number = 0


def person(*marks, schedule=1):
    """marks: «7 18:45» es el 7 de septiembre a las 18:45; «entry 7 18:45» la registró una persona como entrada."""
    global number
    number += 1
    emp = M.Employee(employee_code=str(9000 + number), first_name=f"P{number}", last_name="PRUEBA", schedule_id=schedule, is_active=True)
    db.add(emp)
    db.flush()
    for mark in marks:
        *kind, day, hour = mark.split()
        db.add(M.AttendanceRecord(employee_id=emp.id, event_time=datetime.strptime(hour, "%H:%M").replace(2026, 9, 1) + timedelta(days=int(day) - 1),
                                  event_type=kind[0] if kind else "entry", auth_method="manual" if kind else "face"))
    db.commit()
    return emp.id


def days(emp, first=1, last=30, now=None):
    calculate = P._day_calculator(db, [db.get(M.Employee, emp)], date(2026, 9, first), date(2026, 9, last), now)
    return {d: calculate(db.get(M.Employee, emp), date(2026, 9, d)) for d in range(first, last + 1)}


def turns(emp, **kw):
    clock = lambda iso: iso and f"{int(iso[8:10])} {iso[11:16]}"  # noqa: E731
    return [(clock(t["start"]), clock(t["end"]), t["minutes"] if t["state"] == "ok" else t["state"]) for d in days(emp, **kw).values() for t in d["turns"]]


print("── Turnos completos ──")
emp = person("7 18:00", "8 06:00")
found = days(emp)
ok("de 18:00 a 6:00 son 12 horas del día en que empieza", turns(emp) == [("7 18:00", "8 06:00", 720)] and found[7]["minutes_worked"] == 720, turns(emp))
ok("al día siguiente solo sale: ni ausente, ni sin marcar, ni asistió", found[8]["after_shift"] and not (found[8]["is_present"] or found[8]["unmarked"] or P.is_absent(found[8])), found[8])
ok("y así lo dice", P.day_status(found[8]) == ("off", "Salida del turno anterior") and P._group(found[8]) == "off" and P.day_status(found[7]) == ("ontime", "Asistió"))
ok("un día sin marcaciones sigue «Sin marcación»", P.day_status(found[9])[1] == "Festivo" and P.day_status(found[10])[1] == "Sin marcación")
ok("el mes cuenta un día asistido", P.day_counts(list(found.values()))["present"] == 1 and P.day_counts(list(found.values()))["incomplete"] == 0)
ok("de 19:00 a 7:00", turns(person("7 18:52", "8 07:11")) == [("7 18:52", "8 07:11", 739)])
ok("turno de día", turns(person("7 06:51", "7 19:08")) == [("7 06:51", "7 19:08", 737)])
ok("turnos de seis horas", turns(person("7 06:50", "7 13:10", "8 12:52", "8 19:12")) == [("7 06:50", "7 13:10", 380), ("8 12:52", "8 19:12", 380)])
nights = person(*(m for d in (7, 8, 9) for m in (f"{d} 18:50", f"{d + 1} 07:10")))
ok("tres noches seguidas no cuentan el descanso", turns(nights) == [(f"{d} 18:50", f"{d + 1} 07:10", 740) for d in (7, 8, 9)], turns(nights))
ok("esos días asistió, y el último solo sale", [(d["is_present"], d["after_shift"]) for d in list(days(nights).values())[6:10]] == [(True, False)] * 3 + [(False, True)])
ok("de día y luego de noche", turns(person("7 06:50", "7 13:12", "7 18:50", "8 07:12")) == [("7 06:50", "7 13:12", 382), ("7 18:50", "8 07:12", 742)])
ok("dos turnos en un día suman sus horas", days(number)[7]["minutes_worked"] == 382 + 742)
ok("doble turno con salida y entrada", turns(person("7 06:50", "7 19:00", "7 19:06", "8 07:12"))[0][2] != 1462)
ok("fin de mes", turns(person("30 18:50", "31 07:10")) == [("30 18:50", "1 07:10", 740)])
ok("turno que empieza en festivo", days(person("9 18:50", "10 07:10"))[9]["minutes_worked"] == 740 and days(number)[9]["is_off"] and days(number)[10]["after_shift"])
ok("turno que empieza en su descanso", turns(person("12 18:50", "13 07:10", schedule=3)) == [("12 18:50", "13 07:10", 740)])
ok("quien marca el almuerzo tiene un solo turno", turns(person("7 08:10", "7 12:47", "7 14:16", "7 17:58")) == [("7 08:10", "7 17:58", 588)], turns(number))

print("── Marcaciones repetidas o faltantes ──")
ok("marcar dos veces seguidas no cambia nada", turns(person("7 18:50", "7 18:52", "8 07:10", "8 07:12")) == [("7 18:50", "8 07:10", 740)])
ok("pero se cuentan todas las marcaciones", days(number)[7]["total_raw_events"] == 2)
single = person("7 06:50")
ok("falta la salida: sin horas y por revisar", turns(single) == [("7 06:50", None, "review")] and days(single)[7]["missing_punches"] and days(single)[7]["minutes_worked"] is None)
ok("y así lo dice", P.day_status(days(single)[7]) == ("review", "Por revisar") and days(single)[7]["is_present"])
ok("falta la entrada", turns(person("7 07:14")) == [(None, "7 07:14", "review")])
ok("olvidó la entrada del primer turno: el segundo queda bien", turns(person("8 07:12", "8 18:50", "9 07:12")) == [(None, "8 07:12", "review"), ("8 18:50", "9 07:12", 742)], turns(number))
ok("olvidó la salida del primero: no se une con el siguiente", turns(person("7 18:50", "8 18:50", "9 07:12")) == [("7 18:50", None, "review"), ("8 18:50", "9 07:12", 742)])
doubt = person("7 07:05", "7 19:05", "8 07:05")
ok("si no es claro no adivina", all(t[2] == "review" for t in turns(doubt)) and not any(d["minutes_worked"] for d in days(doubt).values()), turns(doubt))
ok("más de 16 horas no es un turno", turns(person("7 06:50", "7 23:30")) == [("7 06:50", None, "review"), ("7 23:30", None, "review")] or all(t[2] == "review" for t in turns(number)), turns(number))
ok("menos de una hora tampoco", turns(person("7 10:00", "7 10:25")) == [("7 10:00", "7 10:25", "review")])

print("── Al registrar la que falta ──")
ok("con la salida manual ya hay horas", turns(person("7 06:50", "exit 7 19:00")) == [("7 06:50", "7 19:00", 730)])
ok("la manual manda aunque la hora parezca otra cosa", turns(person("entry 7 19:15", "8 07:40")) == [("7 19:15", "8 07:40", 745)])
fixed = person("7 07:05", "exit 7 19:05", "entry 7 19:05", "8 07:05")
ok("un doble turno de 24 horas se aclara con las dos del cambio", turns(fixed) == [("7 07:05", "7 19:05", 720), ("7 19:05", "8 07:05", 720)], turns(fixed))
ok("una manual no se descarta por repetida", turns(person("7 18:50", "exit 7 18:52")) == [("7 18:50", "7 18:52", "review")], turns(number))

print("── Turno en curso ──")
now = datetime(2026, 9, 7, 21, 0)
live = days(person("7 18:50"), now=now)[7]
ok("entró y no ha salido: en turno, sin nada que revisar", live["on_shift"] and not live["missing_punches"] and P.day_status(live) == ("ontime", "En turno"))
ok("al otro día, pasadas 16 horas, queda por revisar", P.day_status(days(number, now=datetime(2026, 9, 8, 11, 0))[7])[1] == "Por revisar")
ok("salió en la mañana y volvió en la noche", turns(person("6 18:50", "7 07:12", "7 18:50"), now=now) == [("6 18:50", "7 07:12", 742), ("7 18:50", None, "open")])
ok("antes de marcar hoy no dice que faltó", P.day_status(days(person(), now=now)[7])[1] == "Sin marcación")

print("── El mismo resultado con cualquier fecha ──")
chain = person(*(m for d in range(3, 20) for m in (f"{d} 18:{45 + d % 12}", f"{d + 1} 07:{5 + d % 20:02d}")), "22 07:12", "22 18:50", "23 07:14", "26 06:50")
month = days(chain)
ok("un día solo da lo mismo que dentro del mes", all(days(chain, d, d)[d] == month[d] for d in range(1, 31)))
ok("y una semana también", all(days(chain, f, f + 6)[d] == month[d] for f in (1, 8, 15, 22) for d in range(f, f + 7)))
ok("la cadena larga queda bien unida", sum(t[2] == "review" for t in turns(chain)) == 2 and len(turns(chain)) == 20, turns(chain))

print("── Turnos programados ──")
mixed = person("7 17:50", "8 06:05", "9 18:50", "10 07:10")
db.add(M.EmployeeDailySchedule(employee_id=mixed, date=date(2026, 9, 7), schedule_id=2))
db.commit()
found = days(mixed)
ok("el día con horario fijo se calcula con ese horario", found[7]["fixed_hour"] and found[7]["minutes_worked"] == 735 and not found[7]["turns"])
ok("y su salida no cuenta otra vez al día siguiente", found[8]["after_shift"] and not found[8]["minutes_worked"] and found[9]["minutes_worked"] == 740)
plain = days(person("7 17:50", "8 06:05", schedule=2))
ok("los horarios fijos no cambian", plain[7]["minutes_worked"] == 735 and not plain[8]["after_shift"] and not plain[7]["turns"])

print("── Turnos de referencia ──")
blank = real_engine("sqlite://", poolclass=StaticPool)
ok("la migración crea la tabla una sola vez", run_migration(blank) == ["reference_shifts"] and run_migration(blank) == [] and inspect(blank).has_table("reference_shifts"))
with blank.connect() as c:
    ok("con los cuatro turnos sin confirmar", c.execute(text("select count(*), sum(is_active) from reference_shifts")).one() == (4, 0))
user = M.User(id=1, username="admin", full_name="Admin", role="admin", hashed_password="x", is_active=True)
db.add(user)
db.commit()
app.dependency_overrides[get_current_user] = lambda: user
http = TestClient(app)
url = "/api/schedules/reference-shifts"
made = http.post(url, json=dict(name="Noche", start_time="19:00", end_time="07:00", is_active=False))
ok("se crea", made.status_code == 201 and made.json()["minutes"] == 720, made.text)
late = person("7 19:12", "8 07:10")
ok("sin confirmar no aparece", days(late)[7]["turns"][0]["name"] is None)
ok("se confirma", http.put(f"{url}/{made.json()['id']}", json=dict(name="Noche", start_time="19:00", end_time="07:00", is_active=True)).json()["is_active"])
http.post(url, json=dict(name="Día", start_time="07:00", end_time="19:00", is_active=True))
turn = days(late)[7]
ok("da nombre al turno y dice cuánto después llegó", (turn["turns"][0]["name"], turn["turns"][0]["minutes_after_start"]) == ("Noche", 12), turn["turns"])
ok("pero no es tardanza ni cambia las horas", not turn["is_late"] and turn["minutes_worked"] == 718 and P.day_counts([turn])["late"] == 0)
ok("quien llega antes no lleva minutos", days(nights)[7]["turns"][0]["minutes_after_start"] == 0)
ok("nombre repetido", http.post(url, json=dict(name="Noche", start_time="18:00", end_time="06:00")).status_code == 400)
ok("horas imposibles", http.post(url, json=dict(name="Mal", start_time="07:00", end_time="07:00")).status_code == 422 and http.post(url, json=dict(name="Mal", start_time="25:00", end_time="07:00")).status_code == 422)
ok("se listan y se eliminan", [r["name"] for r in http.get(url).json()] == ["Día", "Noche"] and http.delete(f"{url}/{made.json()['id']}").status_code == 204 and len(http.get(url).json()) == 1)
user.role = "viewer"
ok("sin permiso no se cambian", http.post(url, json=dict(name="Otro", start_time="18:00", end_time="06:00")).status_code == 403)
user.role = "admin"

print("── Pantallas y reportes ──")
double = person("7 06:50", "7 13:12", "7 18:50", "8 07:12", "10 06:50")
q = dict(date_from="2026-09-07", date_to="2026-09-10", employee_id=double)
rows = {r["date"][-2:]: r for r in http.get("/api/attendance/daily-summary", params=q).json()["items"]}
ok("Asistencia recibe los dos turnos", len(rows["07"]["turns"]) == 2 and rows["07"]["turns"][1]["end"].startswith("2026-09-08T07:12"))
report = P.process_attendance_report(db, date(2026, 9, 7), date(2026, 9, 10), employee_id=double)
sheet = load_workbook(io.BytesIO(generate_attendance_excel(report, "daily"))).active
head = [c.value for c in sheet[1]]
cells = {r[head.index("Período") if "Período" in head else head.index("Fecha")].value: {h: c.value for h, c in zip(head, r)} for r in sheet.iter_rows(min_row=2)}
ok("el Excel trae los dos", cells["07/09/2026"]["Entrada"] == "06:50\n18:50" and cells["07/09/2026"]["Salida"] == "13:12\n07:12 (día sig.)", cells)
ok("y avisa lo que falta", cells["10/09/2026"]["Salida"] == "Sin salida" and cells["10/09/2026"]["Estado"] == "Por revisar")
month_row = P.process_attendance_report(db, date(2026, 9, 1), date(2026, 9, 30), employee_id=double, granularity="monthly")[0]
ok("el mes suma lo mismo que los días", month_row["counts"]["minutes_worked"] == 382 + 742 and month_row["counts"]["incomplete"] == 1)
ok("la lista en vivo no inventa entrada ni salida", all(e["event_type"] is None for e in http.get("/api/dashboard/recent-events").json() if e["employee_code"] == str(9000 + double)))
kpis = http.get("/api/dashboard/kpis", params=dict(date="2026-09-08")).json()
ok("los grupos del Inicio suman el total", sum(kpis["groups"].values()) == kpis["total_employees"] == number, kpis["groups"])
ok("y dice por qué no está", any(p["reason"] == "Salida del turno anterior" for p in http.get("/api/dashboard/kpis/details", params=dict(type="off", date="2026-09-08")).json()))
finish()
