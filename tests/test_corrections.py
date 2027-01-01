"""Correcciones con aprobación: quién pide y quién aprueba, que nada cambie antes de aprobar y que nadie corrija su propia asistencia."""
import io
import json
from datetime import date, datetime, timedelta
from pathlib import Path

from simulator import TODAY, D, M, app, finish, folder, ok, real_engine  # siempre primero: cambia la base por una temporal
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

import backend.config as config
from backend.auth import get_password_hash
from backend.permissions import ROLES
from backend.services import area_scope, shift_plan
from migrations.migration_user_employee import run_migration

D.Base.metadata.create_all(D.engine)
config.BASE_DIR = Path(folder.name)  # los comprobantes de estas pruebas no van a la carpeta real
db, DAY = D.SessionLocal(), TODAY.date()
ago = lambda n: DAY - timedelta(days=n)  # noqa: E731
at = lambda n, hour, minute=0: datetime.combine(ago(n), datetime.min.time()) + timedelta(hours=hour, minutes=minute)  # noqa: E731
urgent, other = M.Department(name="Urgencias"), M.Department(name="Farmacia")
fixed = M.Schedule(name="Día", shift_type="continuous", work_start_time="06:00", work_end_time="18:00", work_days="1,2,3,4,5,6,7")
free = M.Schedule(name="Libre", shift_type="flexible", work_start_time="00:00", work_end_time="00:00", work_days="1,2,3,4,5,6,7")
db.add_all([urgent, other, fixed, free, M.SystemConfig(company_name="Prueba")])
db.flush()
staff = {}
for key, area, shift in (("nurse", urgent, fixed), ("free", urgent, free), ("chief", urgent, fixed), ("clerk", other, fixed), ("hr", other, fixed)):
    staff[key] = M.Employee(employee_code=f"9{len(staff)}", first_name=key.title(), last_name="Prueba", department_id=area.id, schedule_id=shift.id, is_active=True, created_at=TODAY - timedelta(days=90))
db.add_all(staff.values())
db.flush()
ids = {k: e.id for k, e in staff.items()}
for key in ids:
    for n in range(2, 12):
        for hour in ((6, 18) if n != 5 else (6,)) if n != 4 else ():  # el día 4 no vino y el 5 olvidó la salida
            db.add(M.AttendanceRecord(employee_id=ids[key], event_time=at(n, hour), event_type="entry" if hour == 6 else "exit", auth_method="face", device_event_id=f"{key}{n}{hour}"))
secret = get_password_hash("Clave123*")
for name, role, areas, own in (("jefe", "area_head", [urgent], "chief"), ("jefa", "area_head", [urgent], None), ("farma", "area_head", [other], None), ("th", "hr_admin", [], "hr"), ("th2", "hr_admin", [], None), ("admin", "admin", [], None), ("consulta", "viewer", [], None), ("soporte", "support", [], None)):
    db.add(M.User(username=name, full_name=name.title(), role=role, hashed_password=secret, is_active=True, permissions=ROLES[role]["permissions"], departments=areas, employee_id=ids.get(own)))
db.commit()


def enter(name):
    web = TestClient(app, raise_server_exceptions=False)
    answer = web.post("/api/auth/login", json=dict(username=name, password="Clave123*")).json()
    web.headers["Authorization"], web.account = f"Bearer {answer['access_token']}", answer["user"]
    return web


head, head2, pharma, hr, hr2, boss, viewer, support = map(enter, ("jefe", "jefa", "farma", "th", "th2", "admin", "consulta", "soporte"))
mark = lambda when, kind="exit", **extra: dict(event_time=when.isoformat(), event_type=kind, **extra)  # noqa: E731
ask = lambda web, who, kind, data, reason="Lo olvidó": web.post("/api/corrections", json=dict(employee_id=ids[who], kind=kind, data=data, reason=reason))  # noqa: E731
decide = lambda web, id, approve=True, note=None: web.post(f"/api/corrections/{id}/decide", json=dict(approve=approve, note=note))  # noqa: E731
listed = lambda web, **q: web.get("/api/corrections", params=q).json()  # noqa: E731
TABLES = (M.AttendanceRecord, M.AttendanceJustification, M.EmployeeLeave, M.ShiftConfirmation, M.EmployeeDailySchedule)


def rows():
    with D.SessionLocal() as s:
        return [s.query(t).count() for t in TABLES]


def report(who):
    return json.dumps([r for r in hr2.get("/api/reports/report", params=dict(date_from=ago(12), date_to=DAY, employee_id=ids[who])).json()["items"]], sort_keys=True)


print("── Pedir no cambia nada ──")
start, before = rows(), report("nurse")
r = {k: ask(head, *args) for k, args in dict(
    mark=("nurse", "mark", mark(at(5, 18, 10))), pair=("free", "mark", mark(at(5, 19), pair_with=at(5, 6).isoformat())), day=("nurse", "justification", dict(date=ago(4).isoformat(), justification_type="absence", override_status="present")),
    leave=("nurse", "leave", dict(leave_type="vacation", start_date=(DAY + timedelta(days=5)).isoformat(), end_date=(DAY + timedelta(days=9)).isoformat()))).items()}
ok("un jefe pide marcaciones, justificaciones y novedades", all(x.status_code == 201 for x in r.values()), {k: x.text for k, x in r.items()})
asked = {k: x.json().get("id") for k, x in r.items()}
ok("y la asistencia sigue igual", rows() == start and report("nurse") == before)
mine = listed(head)
ok("las ve en su lista, sin poder aprobarlas", mine["total"] == 4 and mine["waiting"] == 0 and all(i["can_cancel"] and not i["can_decide"] for i in mine["items"]), mine)
texts = {i["id"]: i["text"] for i in mine["items"]}
ok("cada una dice con claridad qué se hará", texts[asked["mark"]] == f"Salida el {ago(5):%d/%m/%Y} a las 18:10" and texts[asked["day"]] == f"Justificar la ausencia del {ago(4):%d/%m/%Y}: quedará presente" and texts[asked["leave"]].startswith("Vacaciones del ") and "del turno con entrada el" in texts[asked["pair"]], texts)
ok("y muestra qué marcó el empleado ese día", next(i for i in mine["items"] if i["id"] == asked["mark"])["marks"] == [at(5, 6).isoformat()] and next(i for i in mine["items"] if i["id"] == asked["leave"])["marks"] is None)
ok("no aprueba lo suyo ni cambia nada directamente", [decide(head, asked["mark"]).status_code, head.post("/api/attendance/manual", json=dict(employee_id=ids["nurse"], event_time=at(5, 18).isoformat(), event_type="exit")).status_code, head.post("/api/leaves", json=dict(employee_id=ids["nurse"], leave_type="vacation", start_date=str(DAY), end_date=str(DAY))).status_code] == [403] * 3)
ok("otro jefe de la misma área la ve, y el de otra no", listed(head2)["total"] == 4 and not any(i["can_cancel"] or i["can_decide"] for i in listed(head2)["items"]) and listed(pharma)["total"] == 0)
ok("ni la decide ni la retira quien no debe", [decide(pharma, asked["mark"]).status_code, pharma.delete(f"/api/corrections/{asked['mark']}").status_code, decide(head2, asked["mark"]).status_code, head2.delete(f"/api/corrections/{asked['mark']}").status_code, decide(viewer, asked["mark"]).status_code] == [404, 404, 403, 403, 403])
ok("Consulta puede verlas, pero no pedir; Soporte no las ve", listed(viewer)["total"] == 4 and ask(viewer, "nurse", "mark", mark(at(5, 17))).status_code == 403 and support.get("/api/corrections").status_code == 403)

print("── Lo que no se puede pedir ──")
bad = dict(otra_area=ask(head, "clerk", "mark", mark(at(5, 18))), futura=ask(head, "nurse", "mark", mark(TODAY + timedelta(days=1))), repetida=ask(head, "nurse", "mark", mark(at(6, 18))), ya_pedida=ask(head, "nurse", "mark", mark(at(5, 18, 10))),
           mismo_dia=ask(head2, "nurse", "justification", dict(date=ago(4).isoformat(), justification_type="other", override_status="on_time")), se_cruza=ask(head2, "nurse", "leave", dict(leave_type="medical", start_date=(DAY + timedelta(days=8)).isoformat(), end_date=(DAY + timedelta(days=20)).isoformat())),
           al_reves=ask(head, "nurse", "leave", dict(leave_type="vacation", start_date=str(DAY), end_date=str(ago(1)))), incompleta=ask(head, "nurse", "mark", {}), tipo=ask(head, "nurse", "mark", mark(at(5, 18), "salir")), sin_motivo=ask(head, "nurse", "mark", mark(at(5, 18)), "  "))
ok("se rechaza con un mensaje que se entiende", {k: x.status_code for k, x in bad.items()} == dict(otra_area=404, futura=400, repetida=400, ya_pedida=409, mismo_dia=409, se_cruza=409, al_reves=400, incompleta=400, tipo=400, sin_motivo=400) and all(isinstance(x.json()["detail"], str) for x in bad.values()), {k: (x.status_code, x.text) for k, x in bad.items()})
ok("y no queda nada", rows() == start and listed(head)["total"] == 4)

print("── Aprobar ──")
review = lambda who: [(i["date"], i["reason"]) for i in hr2.get("/api/attendance/review", params=dict(date_from=ago(12), date_to=DAY, search=staff_code[who])).json()["items"]]  # noqa: E731
staff_code = dict(nurse="90", free="91")
waiting = review("nurse"), review("free")
todo = listed(hr)
ok("Talento Humano las tiene por decidir, y Inicio se lo avisa", todo["waiting"] == 4 and all(i["can_decide"] for i in todo["items"]) and hr.get("/api/dashboard/attention").json()["corrections"] == 4 and head.get("/api/dashboard/attention").json()["corrections"] == 0, todo)
direct = [hr2.post("/api/attendance/manual", json=dict(employee_id=ids["clerk"], event_time=at(5, 18, 10).isoformat(), event_type="exit")).status_code]
ok("aprobar las cuatro", [decide(hr, id).status_code for id in asked.values()] == [200] * 4)
ok("esas jornadas dejan de estar por revisar", all("exit" in [reason for _, reason in w] for w in waiting) and review("nurse") == review("free") == [], (waiting, review("nurse"), review("free")))
ok("deja lo mismo que una corrección directa", direct == [201] and rows() == [start[0] + 3, start[1] + 1, start[2] + 1, start[3] + 1, 0], (start, rows()))
strip = lambda text: {k: v for d in json.loads(text) if d["date"] == ago(5).isoformat() for k, v in d.items() if k not in ("employee_id", "employee_name", "employee_code", "department", "department_id", "photo_path")}  # noqa: E731
ok("con el mismo cálculo del día", strip(report("nurse")) == strip(report("clerk")) and strip(report("nurse")), (strip(report("nurse")), strip(report("clerk"))))
with D.SessionLocal() as s:
    just, leave = s.query(M.AttendanceJustification).one(), s.query(M.EmployeeLeave).one()
    ok("la justificación y la novedad quedan con el motivo que se escribió", just.reason == leave.description == "Lo olvidó" and just.override_status == "present")
    logs = [x.details for x in s.query(M.AuditLog).order_by(M.AuditLog.id)]
ok("la auditoría dice quién la pidió, quién la aprobó y qué se registró", any(x.startswith("Corrección pedida para Nurse Prueba: Salida el") and "Motivo: Lo olvidó" in x for x in logs) and any("Marcación manual registrada (exit) para Nurse Prueba" in x and "Corrección pedida por Jefe" in x for x in logs) and any(x.startswith("Corrección aprobada de Nurse Prueba") for x in logs), logs)
ok("una ya decidida no se vuelve a decidir ni se retira", [decide(hr2, asked["mark"]).status_code, decide(hr2, asked["mark"], False, "no").status_code, head.delete(f"/api/corrections/{asked['mark']}").status_code] == [409] * 3 and rows()[0] == start[0] + 3)
ok("quien la pidió ve quién la aprobó", {(i["status"], i["decided_by"]) for i in listed(head)["items"]} == {("approved", "Th")})
again = [ask(head, "nurse", "justification", dict(date=ago(4).isoformat(), justification_type="absence", override_status="present")), ask(head, "nurse", "leave", dict(leave_type="medical", start_date=(DAY + timedelta(days=9)).isoformat(), end_date=(DAY + timedelta(days=9)).isoformat()))]
ok("no se pide lo que ya está registrado", [x.status_code for x in again] == [409, 400], [x.text for x in again])

print("── Rechazar, retirar y lo que cambió entretanto ──")
id = ask(head, "nurse", "mark", mark(at(7, 12))).json()["id"]
ok("rechazar pide un motivo", decide(hr, id, False).status_code == 400 and decide(hr, id, False, "  ").status_code == 400 and decide(hr, id, False, "No coincide con la cámara").status_code == 200)
last = next(i for i in listed(head)["items"] if i["id"] == id)
ok("el jefe ve por qué, y no se registró nada", last["status"] == "rejected" and last["note"] == "No coincide con la cámara" and rows()[0] == start[0] + 3)
id = ask(head, "nurse", "mark", mark(at(7, 12))).json()["id"]
ok("después se puede volver a pedir, y retirarla", head.delete(f"/api/corrections/{id}").status_code == 204 and decide(hr, id).status_code == 409 and listed(head, status="cancelled")["total"] == 1)
id = ask(head, "nurse", "mark", mark(at(8, 12))).json()["id"]
hr2.post("/api/attendance/manual", json=dict(employee_id=ids["nurse"], event_time=at(8, 12).isoformat(), event_type="exit"))
r = decide(hr, id)
ok("si otro ya la registró, al aprobar avisa y sigue por decidir", r.status_code == 400 and "Ya existe" in r.json()["detail"] and listed(hr)["waiting"] == 1, r.text)
ok("y se puede rechazar", decide(hr, id, False, "Ya estaba").status_code == 200)
id = ask(head, "nurse", "mark", mark(at(9, 12))).json()["id"]
with D.SessionLocal() as s:
    s.query(M.User).filter_by(username="jefe").update({"permissions_text": ""})
    s.commit()
ok("al quitarle el permiso deja de verlas enseguida", head.get("/api/corrections").status_code == 403)
with D.SessionLocal() as s:
    s.query(M.User).filter_by(username="jefe").update({"permissions_text": ",".join(ROLES["area_head"]["permissions"])})
    s.commit()

print("── Nadie corrige su propia asistencia ──")
own, when = ids["hr"], at(5, 18).isoformat()
day, tomorrow = ago(4).isoformat(), DAY + timedelta(days=1)
plan, sequence = "/api/employees/daily-schedules", [dict(days=1, is_off=True)]
monday = date(DAY.year, DAY.month, 1)
count = rows()
tries = dict(
    marcacion=hr.post("/api/attendance/manual", json=dict(employee_id=own, event_time=when, event_type="exit")), turno=hr.post("/api/attendance/shifts/confirm", json=dict(employee_id=own, start_time=at(6, 6).isoformat(), end_time=at(6, 18).isoformat())),
    justificar=hr.post("/api/attendance/justify", data=dict(employee_id=own, date=day, justification_type="absence", reason="x", override_status="present"), files=dict(file=("a.pdf", b"%PDF"))),
    novedad=hr.post("/api/leaves", json=dict(employee_id=own, leave_type="medical", start_date=day, end_date=day)), dia=hr.post(f"{plan}/assign", json=dict(employee_id=own, date=day, is_off=True)), hoy=hr.post(f"{plan}/assign", json=dict(employee_id=own, date=str(DAY), is_off=True)),
    rotativos=hr.post(f"{plan}/generate", json=dict(employee_ids=[ids["nurse"], own], start_date=day, end_date=str(tomorrow), sequence=sequence)), horario=hr.put(f"/api/employees/{own}", json=dict(schedule_id=free.id)),
    horario_en_lote=hr.put("/api/employees/bulk-update", json=dict(employee_ids=[own, ids["nurse"]], schedule_id=free.id)))
ok("ni con marcaciones, turnos, justificaciones, novedades u horarios", {k: x.status_code for k, x in tries.items()} == dict.fromkeys(tries, 403) and all("tu propia asistencia" in x.json()["detail"] for x in tries.values()), {k: (x.status_code, x.text[:120]) for k, x in tries.items()})
ok("y no queda nada a medias, ni el comprobante", rows() == count and not list(Path(folder.name).rglob("just_*")), (count, rows()))
r = hr.post("/api/attendance/review/batch", json=dict(items=[dict(employee_id=ids[k], day=ago(5).isoformat(), start=at(5, 6).isoformat(), end=None, times=dict(end="18:00")) for k in ("hr", "chief")])).json()
ok("al corregir varias, la suya se rechaza y las demás se guardan", r["saved"] == 1 and len(r["errors"]) == 1 and "tu propia asistencia" in r["errors"][0]["problem"], r)
future = max(tomorrow, shift_plan.PLAN_FROM)
ok("sus turnos de los próximos días sí los puede programar", hr.post(f"{plan}/assign", json=dict(employee_id=own, date=str(future), is_off=True)).status_code == 200 and hr.put(f"/api/employees/{own}", json=dict(phone="300")).status_code == 200)
r = ask(hr, "hr", "mark", mark(at(5, 18)))
ok("pero la puede pedir", r.status_code == 201, r.text)
mine = r.json()["id"]
ok("y la aprueba otra cuenta, nunca la suya", decide(hr, mine).status_code == 403 and hr.get("/api/dashboard/attention").json()["corrections"] == 1 and decide(hr2, mine).status_code == 200)
r = ask(head, "chief", "mark", mark(at(10, 12)))
ok("un jefe también pide lo suyo", r.status_code == 201)
with D.SessionLocal() as s:
    s.query(M.User).filter_by(username="th2").update({"employee_id": ids["chief"]})
    s.commit()
ok("ni la aprueba la cuenta unida a ese empleado, aunque la pida otro", decide(hr2, r.json()["id"]).status_code == 403 and decide(boss, r.json()["id"]).status_code == 200)
with D.SessionLocal() as s:
    s.info[area_scope.OWN] = ids["clerk"]
    s.query(M.AttendanceRecord).filter_by(employee_id=ids["clerk"]).first().is_late = True
    s.add(M.AttendanceRecord(employee_id=ids["clerk"], event_time=TODAY, event_type="entry", auth_method="face", device_event_id="nueva"))
    s.commit()
    ok("las marcaciones de las terminales no se afectan", True)

print("── La ficha de cada cuenta ──")
id = {u["username"]: u["id"] for u in boss.get("/api/auth/users").json()}
put = lambda name, web=boss, **data: web.put(f"/api/auth/users/{id[name]}", json=data)  # noqa: E731
r = put("th2", employee_id=ids["nurse"])
ok("un administrador la elige", r.status_code == 200 and r.json()["employee"] == dict(id=ids["nurse"], employee_code="90", full_name="Nurse Prueba"), r.text)
with D.SessionLocal() as s:
    ok("y queda en la auditoría", "ficha de empleado: Nurse Prueba (90) (antes, Chief Prueba (92))" in s.query(M.AuditLog).order_by(M.AuditLog.id.desc()).first().details)
ok("se puede quitar, y una que no existe se rechaza", put("th2", employee_id=0).json()["employee"] is None and put("th2", employee_id=9999).status_code == 400)
ok("nadie cambia la suya", put("th", hr, employee_id=0).status_code == 403 and put("admin", employee_id=ids["clerk"]).status_code == 200 and put("admin", employee_id=0).status_code == 400 and put("admin", employee_id=ids["hr"]).status_code == 400 and put("admin", full_name="Otro").status_code == 200)
old = real_engine("sqlite://")
with old.begin() as conn:
    conn.execute(text("CREATE TABLE employees (id INTEGER PRIMARY KEY)"))
    conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, role TEXT)"))
    conn.execute(text("INSERT INTO users VALUES (1, 'admin')"))
ok("las cuentas actuales quedan sin ficha: nada cambia hasta elegirla", run_migration(old) and not run_migration(old) and "employee_id" in {c["name"] for c in inspect(old).get_columns("users")} and old.connect().execute(text("SELECT employee_id FROM users")).scalar() is None)
with D.SessionLocal() as s:
    s.delete(s.get(M.User, id["jefe"]))
    s.commit()
ok("al eliminar una cuenta, sus solicitudes se conservan", listed(boss)["total"] >= 8)

print("── Comprobantes y novedades ──")
send = lambda content, name="a.pdf": hr2.post("/api/attendance/justify", data=dict(employee_id=ids["clerk"], date=day, justification_type="absence", reason="Cita", override_status="present"), files=dict(file=(name, io.BytesIO(content))))  # noqa: E731
saved = lambda: sorted((p.name, p.read_bytes()) for p in (Path(folder.name) / "uploads" / "justifications").glob("just_*"))  # noqa: E731
first, second = send(b"uno"), send(b"dos")
ok("reemplazar el comprobante por otro del mismo tipo conserva el nuevo", [first.status_code, second.status_code] == [201, 201] and saved() == [(f"just_{ids['clerk']}_{day}.pdf", b"dos")], (first.text, saved()))
ok("y por uno de otro tipo borra el anterior", send(b"tres", "b.png").status_code == 201 and saved() == [(f"just_{ids['clerk']}_{day}.png", b"tres")], saved())
ok("al quitar la justificación se borra", hr2.delete(f"/api/attendance/justify/{second.json()['id']}").status_code == 204 and saved() == [])
made = hr2.post("/api/leaves", json=dict(employee_id=ids["clerk"], leave_type="medical", start_date=day, end_date=day)).json()["id"]
hr2.put(f"/api/leaves/{made}", json=dict(end_date=str(ago(3))))
ok("no se cruzan dos novedades al editar", hr2.post("/api/leaves", json=dict(employee_id=ids["clerk"], leave_type="vacation", start_date=str(ago(3)), end_date=str(DAY))).status_code == 400)
hr2.delete(f"/api/leaves/{made}")
with D.SessionLocal() as s:
    ok("cada novedad creada, cambiada o eliminada queda en la auditoría", [x.action for x in s.query(M.AuditLog).filter_by(entity="EmployeeLeave", entity_id=str(made)).order_by(M.AuditLog.id)] == ["CREATE", "UPDATE", "DELETE"])

finish()
