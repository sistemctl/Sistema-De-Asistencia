"""El reporte PDF por empleado, y que PDF, Excel, Reportes y listas den la misma cifra.

Usa una base temporal. Uso: venv/bin/python tests/test_reports_pdf.py [archivo.pdf donde guardar el ejemplo]
"""
import io
import re
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from simulator import D, M, app, finish, folder, get_current_user, ok

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from PIL import Image

import backend.config as config
from backend.services import attendance_processor as P, email, scheduler
from backend.services.report_generator import generate_attendance_pdf, pdf_generator, pdf_process

faces = Path(folder.name) / "uploads" / "faces"
faces.mkdir(parents=True)
config.UPLOADS_DIR = faces
(faces.parent / "logo").mkdir()
Image.new("RGB", (2242, 1888), "white").save(faces.parent / "logo" / "logo.png")
Image.new("RGB", (640, 480), "#7799bb").save(faces / "foto.jpg")

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
db.add(M.SystemConfig(company_name="Clínica <Prueba> & Cía", logo_path="/uploads/logo/logo.png?v=1", mark_late_enable=True, mark_late_limit_minutes=0))
week = "1,2,3,4,5"
db.add_all([
    M.Schedule(id=1, name="Oficina", shift_type="split", work_start_time="07:30", lunch_start_time="12:00", lunch_end_time="14:00", work_end_time="17:00", work_days=week, mark_late_entries=True),
    M.Schedule(id=2, name="Corrido", shift_type="continuous", work_start_time="07:00", work_end_time="15:00", work_days=week),
    M.Schedule(id=3, name="Noche", shift_type="continuous", work_start_time="19:00", work_end_time="07:00", work_days="1,2,3,4,5,6,7"),
    M.Schedule(id=4, name="Marcaciones", shift_type="flexible", work_start_time="00:00", work_end_time="00:00", work_days="1,2,3,4,5,6,7"),
    M.Department(id=1, name="UCI"), M.Position(id=1, name="Enfermería"),
])
FIRST, LAST = date(2026, 8, 1), date(2026, 8, 31)  # 31 días, empieza en sábado
db.add(M.Holiday(date=date(2026, 8, 7), name="Festivo", is_active=True, is_custom=True))
db.commit()
number = 0


def person(name, schedule, **extra):
    global number
    number += 1
    row = M.Employee(employee_code=str(9000 + number), first_name=name, last_name="PRUEBA DE LA CRUZ", schedule_id=schedule, department_id=1, is_active=extra.pop("is_active", True), **extra)
    db.add(row)
    db.commit()
    return row.id


def mark(emp, day, *times):
    for text in times:
        next_day, hour = text.startswith("+"), text.lstrip("+")
        when = datetime.combine(date(2026, 8, day) + timedelta(days=next_day), datetime.strptime(hour, "%H:%M").time())
        db.add(M.AttendanceRecord(employee_id=emp, event_time=when, event_type="entry", auth_method="face"))
    db.commit()


office = person("OFICINA", 1, position_id=1, photo_path="faces/foto.jpg")
FULL = ("07:25", "12:01", "13:58", "17:03")
for d in range(1, 32):
    if date(2026, 8, d).weekday() < 5 and d not in (4, 5, 6, 7, 10, 11, 12, 13, 14):
        mark(office, d, *FULL)
mark(office, 4, "07:41", "12:01", "13:58", "17:03")   # 11 minutos tarde
mark(office, 5, "07:25", "12:01", "14:09", "17:03")   # tarde solo al volver del almuerzo
mark(office, 6, "07:25", "12:01", "13:58")            # sin salida
mark(office, 8, "08:00", "12:00")                     # sábado, su descanso
mark(office, 12, "08:00", "12:01", "13:58", "17:03")  # tarde, justificado
db.add_all([
    M.EmployeeLeave(employee_id=office, leave_type="vacation", start_date=date(2026, 8, 10), end_date=date(2026, 8, 11)),
    M.AttendanceJustification(employee_id=office, date=date(2026, 8, 12), justification_type="lateness", reason="Cita", override_status="on_time"),
    M.AttendanceJustification(employee_id=office, date=date(2026, 8, 13), justification_type="absence", reason="Cita", override_status="present"),
])                                                    # el 14 falta sin avisar
straight = person("CORRIDO", 2)
mark(straight, 3, "07:20", "15:02")                   # tarde sin regla propia en el horario
mark(straight, 4, "06:55", "15:02")
night = person("NOCHE", 3)
mark(night, 3, "18:55", "+07:04")
mark(night, 5, "+07:02")                              # sin entrada
free = person("LIBRE", 4)
mark(free, 3, "09:10", "11:40")
mark(free, 4, "09:10")
late_join = person("RETIRADO", 2, is_active=False, inactive_since=date(2026, 8, 12))
long_name = person("MARÍA FERNANDA DE LOS ÁNGELES GUADALUPE & <HIJOS> DEL SOCORRO", 4)
mixed = person("ROTATIVO", 2)
db.add_all([M.EmployeeDailySchedule(employee_id=mixed, date=date(2026, 8, 3), schedule_id=3, is_off=False), M.EmployeeDailySchedule(employee_id=mixed, date=date(2026, 8, 4), schedule_id=None, is_off=True)])
db.commit()
api = TestClient(app)
app.dependency_overrides[get_current_user] = lambda: db.query(M.User).first() or M.User(id=1, username="x", role="admin", is_active=True)


def read(content, *options):
    return subprocess.run(["pdftotext", "-layout", *options, "-", "-"], input=content, capture_output=True, check=True).stdout.decode()


def pdf(emp=None, granularity="daily", start=FIRST, end=LAST, columns=None):
    rows = P.process_attendance_report(db, start, end, employee_id=emp, granularity=granularity)
    return generate_attendance_pdf(rows, granularity, columns=columns, period=(start, end))


def row(text, label):
    return re.sub(r"\s{2,}", " | ", next((line.strip() for line in text.split("\n") if line.strip().startswith(label)), "NO ESTÁ"))


def figures(text):
    """Las seis cifras de arriba."""
    lines = text.split("\n")
    return re.split(r"\s{2,}", lines[next(i for i, line in enumerate(lines) if "Días asistidos" in line) - 1].strip())


print("── Jornada partida ──")
content = pdf(office)
text = read(content)
if len(sys.argv) > 1:
    Path(sys.argv[1]).write_bytes(pdf())
ok("31 días caben en una hoja", text.count("\f") == 1 and "Página 1 de 1" in text)
ok("dice el período, la clínica y la persona", all(t in text for t in ("1 al 31 de agosto de 2026", "Clínica <Prueba> & Cía", "Oficina Prueba de la Cruz", "Enfermería", "UCI", "Oficina, 07:30 a 17:00")), text[:900])
for label, want in {
    "lun 03": "lun 03 | 07:25 | 12:01 | 13:58 | 17:03 | 7 h 41 min | A tiempo",
    "mar 04": "mar 04 | 07:41 · 11 min | 12:01 | 13:58 | 17:03 | 7 h 25 min | Tardanza",
    "mié 05": "mié 05 | 07:25 | 12:01 | 14:09 · 9 min | 17:03 | 7 h 30 min | Tardanza",
    "jue 06": "jue 06 | 07:25 | 12:01 | 13:58 | Sin salida | 4 h 36 min | A tiempo",
    "vie 07": "vie 07 | — | — | — | — | — | Festivo",
    "sáb 08": "sáb 08 | 08:00 | — | — | 12:00 | 4 h 00 min | Asistió",
    "dom 09": "dom 09 | — | — | — | — | — | Descanso",
    "lun 10": "lun 10 | — | — | — | — | — | Vacaciones",
    "mié 12": "mié 12 | 08:00 | 12:01 | 13:58 | 17:03 | 7 h 06 min | A tiempo (justificado)",
    "jue 13": "jue 13 | — | — | — | — | — | Justificado",
    "vie 14": "vie 14 | — | — | — | — | — | Ausente",
}.items():
    ok(want, row(text, label) == want, row(text, label))
days = P.process_attendance_report(db, FIRST, LAST, employee_id=office)
count = P.day_counts(days)
ok("festivo, descanso y vacaciones no son ausencia", figures(text) == ["18", "88,2 %", "2", "1", "0", "122 h 49 min"], [figures(text), count])
ok("suma los minutos tarde", "20 min en total" in text)
minutes = [int(h) * 60 + int(m) for h, m in re.findall(r"(\d+) h (\d\d) min +(?:A tiempo|Tardanza|Asistió)", text)]
ok("el total es la suma de las filas", row(text, "Total") == f"Total | {sum(minutes) // 60} h {sum(minutes) % 60:02d} min", [sum(minutes), row(text, "Total")])
ok("la barra suma todos los días", sum(map(int, re.findall(r"(?:A tiempo|Asistió en descanso o festivo|Tardanza|Ausente|Sin marcación|novedad): (\d+)", text))) == 31, text)

print("── Otros horarios ──")
text = read(pdf(straight))
ok("tarde también sin regla propia del horario", row(text, "lun 03") == "lun 03 | 07:20 · 20 min | 15:02 | 7 h 42 min | Tardanza", row(text, "lun 03"))
ok("sin columnas de almuerzo", "Salida a almuerzo" not in text and "Regreso de almuerzo" not in text)
ok("con hora fija sí falta", row(text, "mié 05").endswith("Ausente") and figures(text)[3] == "18", figures(text))
text = read(pdf(night))
ok("turno de noche", row(text, "lun 03") == "lun 03 | 18:55 | 07:04 | 12 h 09 min | A tiempo" and row(text, "mié 05").startswith("mié 05 | Sin entrada | 07:02"), [row(text, "lun 03"), row(text, "mié 05")])
ok("sin la entrada no afirma que llegó a tiempo", row(text, "mié 05").endswith("Asistió"), row(text, "mié 05"))
text = read(pdf(free))
ok("sin hora fija: sin marcar, no ausente", figures(text) == ["2", "—", "0", "0", "28", "2 h 30 min"] and "Ausente" not in text, figures(text))
ok("y no se inventa la puntualidad", "Sin hora fija" in text and "100" not in text and "sin hora fija" in text)
ok("una sola marca se avisa", row(text, "mar 04") == "mar 04 | 09:10 | Sin salida | — | Por revisar" and "En 1 día falta alguna marcación" in text, row(text, "mar 04"))
text = read(pdf(late_join))
ok("un retirado aparece hasta su último día", row(text, "mié 12") != "NO ESTÁ" and row(text, "jue 13") == "NO ESTÁ")
text = read(pdf(long_name))
ok("nombre largo y con signos, sin foto, en una hoja", text.count("\f") == 1 and "& <hijos> del Socorro" in text, text[:600])
text = read(pdf(mixed))
ok("con varios turnos dice el de cada día", "Varios turnos" in text and "Noche, 19:00 a 07:00" in row(text, "lun 03") and row(text, "mar 04").endswith("Descanso"), [row(text, "lun 03"), row(text, "mar 04")])

print("── Por semana, por mes y columnas ──")
for granularity in ("weekly", "monthly"):
    text = read(pdf(office, granularity))
    ok(f"{granularity}: mismas cifras que por día", figures(text) == ["18", "88,2 %", "2", "1", "0", "122 h 49 min"], figures(text))
    ok(f"{granularity}: no se sale de las fechas pedidas", all(FIRST <= datetime.strptime(d, "%d/%m/%Y").date() <= LAST for d in re.findall(r"\d\d/\d\d/\d{4}", text.split("Generado")[0])), text)
    ok(f"{granularity}: el total cuenta los días", granularity == "monthly" or row(text, "Total").startswith("Total | 18 |"), row(text, "Total"))
text = read(pdf(office, columns=["period", "status"]))
ok("solo las columnas elegidas", row(text, "mar 04") == "mar 04 | Tardanza" and "Entrada" not in text, row(text, "mar 04"))
ok("columnas que no existen en el PDF: sale completo", "Entrada" in read(pdf(office, columns=["employee_name"])))
text = read(pdf(office, start=date(2026, 7, 20)))
ok("dos meses: la fecha lleva el mes", "20 de julio al 31 de agosto de 2026" in text and row(text, "mar 04 ago").endswith("Tardanza"), text[:500])
ok("sin datos lo explica", "No hay registros" in read(generate_attendance_pdf([], "daily", period=(FIRST, LAST))))

print("── Varias personas ──")
steps = []
rows = P.process_attendance_report(db, FIRST, LAST)
many = generate_attendance_pdf(rows, "daily", progress_callback=steps.append)
text = read(many)
ok("una hoja por persona, en orden alfabético", text.count("\f") == 7 and [p.strip().split("\n")[-1].split("·")[1].split()[0] for p in text.split("\f")[:-1]] == ["Corrido", "Libre", "María", "Noche", "Oficina", "Retirado", "Rotativo"], text.count("\f"))
ok("el avance llega a 100 sin retroceder", steps == sorted(steps) and steps[-1] == 100, steps)
ok("pesa poco", len(many) < 150_000, len(many))
bad = generate_attendance_pdf([{**rows[0], "photo_path": "faces/no-existe.jpg"}], "daily")
ok("una foto que falta no impide el reporte", bad[:4] == b"%PDF")

print("── Los grandes, en un proceso aparte ──")
pdf_process.SMALL, steps = 0, []
apart = pdf_process.attendance_pdf(rows, "daily", steps.append, None, (FIRST, LAST))
plain_text = lambda content: re.sub(r"\d\d:\d\d · Página", "Página", read(content))  # sin la hora en que se generó
ok("sale el mismo PDF", plain_text(apart) == plain_text(generate_attendance_pdf(rows, "daily", period=(FIRST, LAST))) and abs(len(apart) - len(many)) < 2000, (len(apart), len(many)))
ok("informa el avance sin repetir ni retroceder", steps == sorted(set(steps)) and steps[-1] == 100 and len(steps) > 3, steps)
try:
    pdf_process.attendance_pdf([{**rows[0], "turns": None}], "daily")
    failed = ""
except RuntimeError as e:
    failed = str(e)
ok("si el proceso falla, se avisa y no queda esperando", "No se pudo generar el PDF" in failed, failed)
ok("y el siguiente sale bien", pdf_process.attendance_pdf(rows[:3], "daily")[:4] == b"%PDF")
pdf_process.SECONDS = .05
try:
    pdf_process.attendance_pdf(rows, "daily")
    failed = ""
except RuntimeError as e:
    failed = str(e)
ok("uno que no termina se cierra", bool(failed))
pdf_process.SECONDS = 300

print("── La misma cifra en todas partes ──")
span = f"date_from={FIRST}&date_to={LAST}"
card = api.get(f"/api/reports/analytics?{span}").json()
total = P.day_counts(rows)
absences = api.get(f"/api/reports/analytics/details?type=absences&{span}").json()
sheet = [r for r in load_workbook(io.BytesIO(api.get(f"/api/reports/report?{span}&export=excel").content)).active.iter_rows(min_row=2, values_only=True)]
states = [r[-1] for r in sheet]
pages = [figures(p) for p in text.split("\f")[:-1]]
ok("ausencias: tarjeta, lista, Excel y PDF", {card["distribution"]["absent"], len(absences), states.count("Ausente"), sum(int(p[3]) for p in pages)} == {total["absent"]}, [card["distribution"], len(absences), states.count("Ausente"), pages])
ok("sin marcar: tarjeta, Excel y PDF", {card["distribution"]["unmarked"], states.count("Sin marcación"), sum(int(p[4]) for p in pages)} == {total["unmarked"]} and total["unmarked"] > 50, [card["distribution"], total])
ok("tardanzas: tarjeta, Excel y PDF", {card["kpis"]["total_lates"], states.count("Tardanza"), sum(int(p[2]) for p in pages)} == {3}, [card["kpis"], pages])
ok("la tasa de ausencias solo mira días con hora fija", card["kpis"]["absence_rate"] == f"{round(total['absent'] / total['fixed'] * 100, 1)}%", card["kpis"])
people = {p["full_name"].split()[0]: p for p in api.get(f"/api/reports/analytics/details?type=punctuality&{span}").json()}
ok("en la lista, quien no tiene hora fija no lleva porcentaje", people["LIBRE"]["rate"] == "—" and people["OFICINA"]["rate"] == "88.2%", people["LIBRE"])
r = api.get(f"/api/reports/report/async?{span}&employee_id={office}&columns=period,schedule,punches,hours,status").json()
for _ in range(100):
    state = api.get(f"/api/reports/report/status/{r['task_id']}").json()
    if state["status"] != "processing":
        break
    time.sleep(0.05)
ok("la descarga de la web entrega ese PDF", state["status"] == "completed" and "1 al 31 de agosto de 2026" in read(api.get(f"/api/reports/report/download/{r['task_id']}").content), state)

print("── Hoy y correos ──")
today = P.get_local_now().replace(tzinfo=None)
db.query(M.Schedule).filter_by(id=3).update(dict(work_start_time="23:59"))
db.query(M.Schedule).filter_by(id=2).update(dict(work_start_time="00:00", work_end_time="08:00", work_days="1,2,3,4,5,6,7"))
db.commit()
now = {s["employee_id"]: s for s in P.process_daily_attendance_bulk(db, today.date())}
ok("antes de su hora está pendiente, no ausente", P.day_status(now[night])[1] == "Pendiente" and not P.is_absent(now[night]), now[night])
ok("un día que no ha llegado tampoco es ausencia", {P.day_status(s)[1] for s in P.process_attendance_report(db, today.date() + timedelta(days=1), today.date() + timedelta(days=1)) if not s["is_off"]} == {"Pendiente"})
sent = {}
email.notify_grouped_absences = lambda _db, absences, day: sent.update(absences=[a["employee_code"] for a in absences])
code = {e.id: e.employee_code for e in db.query(M.Employee)}
scheduler.check_daily_absences()
ok("el correo de las 11:00 solo lista a quien debía estar", code[straight] in sent["absences"] and not {code[free], code[night], code[long_name]} & set(sent["absences"]), sent)
finish()
