"""Panel de inicio: en qué grupo queda cada persona, departamentos, la semana y lo que hay por atender.

Usa una base temporal. Uso: venv/bin/python tests/test_dashboard.py
"""
import sys
from datetime import date, datetime, timedelta

from simulator import D, M, app, get_current_user, ok  # siempre primero: cambia la base por una temporal
import simulator

from fastapi.testclient import TestClient

from backend.routers import dashboard

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
MONDAY = date(2026, 3, 2)
NOW = [datetime(2026, 3, 2, 9, 0)]
dashboard.get_local_now = lambda: NOW[0]
app.dependency_overrides[get_current_user] = lambda: M.User(id=1, username="admin", role="admin", is_active=True)
web = TestClient(app, raise_server_exceptions=False)

db.query(M.SystemConfig).delete()
db.add_all([
    M.SystemConfig(),
    M.Department(id=1, name="Urgencias"), M.Department(id=2, name="Farmacia"), M.Position(id=1, name="Auxiliar"),
    M.Schedule(id=1, name="Mañana", shift_type="continuous", work_start_time="07:00", work_end_time="15:00", work_days="1,2,3,4,5"),
    M.Schedule(id=2, name="Tarde", shift_type="continuous", work_start_time="13:00", work_end_time="19:00", work_days="1,2,3,4,5,6,7"),
    M.Schedule(id=3, name="Noche", shift_type="continuous", work_start_time="18:00", work_end_time="06:00", work_days="1,2,3,4,5,6,7"),
    M.Schedule(id=4, name="Horario de marcaciones", shift_type="flexible", work_start_time="00:00", work_end_time="23:59", work_days="1,2,3,4,5,6,7"),
    M.Schedule(id=5, name="Turno flex", shift_type="continuous", work_start_time="06:00", work_end_time="18:00", work_days="1,2,3,4,5,6,7"),
])
db.commit()


def person(name, schedule=None, department=None, **data):
    e = M.Employee(first_name=name, last_name="Prueba", employee_code=name, schedule_id=schedule, department_id=department,
                   is_active=data.pop("is_active", True), created_at=data.pop("created_at", datetime(2025, 1, 1)), **data)
    db.add(e)
    db.commit()
    return e.id


def mark(id, *when):
    db.add_all([M.AttendanceRecord(employee_id=id, event_time=w, event_type="entry", auth_method="face") for w in when])
    db.commit()


def at(hour, minute=0, day=MONDAY):
    return datetime(day.year, day.month, day.day, hour, minute)


def kpis(day=None):
    r = web.get("/api/dashboard/kpis" + (f"?date={day}" if day else ""))
    return r.json() if r.status_code == 200 else dict(error=r.text)


def groups(day=None):
    """Nombre → grupo, según las listas que se abren al tocar cada número."""
    found = {}
    for g in dashboard.GROUPS:
        for p in web.get("/api/dashboard/kpis/details", params=dict(type=g, **(dict(date=day) if day else {}))).json():
            assert p["employee_code"] not in found, p
            found[p["employee_code"]] = g
    return found


a_tiempo, tarde, falta = person("a_tiempo", 1, 1), person("tarde", 1, 1), person("falta", 1, 1, position_id=1, photo_path="faces/1.jpg")
mark(a_tiempo, at(6, 55))
mark(tarde, at(7, 40))
por_llegar, noche, sin_hora, por_nombre, sin_horario = person("por_llegar", 2, 2), person("noche", 3, 2), person("sin_hora", 4), person("por_nombre", 5), person("sin_horario")
sin_hora_marco = person("sin_hora_marco", 4)
mark(sin_hora_marco, at(8))
vacaciones, cambio, descanso, justificada = person("vacaciones", 1), person("cambio", 1), person("descanso", 1), person("justificada", 1)
db.add_all([
    M.EmployeeLeave(employee_id=vacaciones, leave_type="vacation", start_date=MONDAY, end_date=MONDAY + timedelta(days=1)),
    M.EmployeeDailySchedule(employee_id=cambio, date=MONDAY, schedule_id=2, is_off=False),
    M.EmployeeDailySchedule(employee_id=descanso, date=MONDAY, schedule_id=None, is_off=True),
    M.AttendanceJustification(employee_id=justificada, date=MONDAY, justification_type="medical", reason="Cita", override_status="excused"),
])
db.commit()

print("── Lunes a las 9:00 ──")
want = dict(a_tiempo="ontime", tarde="late", falta="absent", por_llegar="pending", noche="pending", cambio="pending", sin_hora="unmarked", por_nombre="unmarked",
            sin_horario="unmarked", sin_hora_marco="ontime", vacaciones="off", descanso="off", justificada="off")
got = groups()
for name, group in want.items():
    ok(f"{name}: {group}", got.get(name) == group, got.get(name))
d = kpis()
ok("los grupos suman todo el personal", sum(d["groups"].values()) == d["total_employees"] == len(want), d)
ok("han marcado: a tiempo y tarde", d["today_present"] == 3, d["today_present"])
ok("cada número coincide con su lista", d["groups"] == {g: list(got.values()).count(g) for g in dashboard.GROUPS}, d["groups"])
rows = {p["employee_code"]: p for g in dashboard.GROUPS for p in web.get(f"/api/dashboard/kpis/details?type={g}").json()}
ok("la lista dice cuánto se retrasó y a qué hora debía entrar", (rows["tarde"]["delay"], rows["tarde"]["check_in"], rows["falta"]["shift_start"], rows["cambio"]["shift_start"]) == ("40 min de tardanza", "07:40", "07:00", "13:00"), rows["tarde"])
ok("y por qué no debía venir", [rows[n]["reason"] for n in ("vacaciones", "descanso", "justificada")] == ["Vacaciones", "Descanso", "Ausencia justificada"])

print("── Pasa el día ──")
NOW[0] = at(6, 30)
ok("antes de la hora nadie está ausente", kpis()["groups"]["absent"] == 0 and groups()["falta"] == "pending")
NOW[0] = at(13, 0)
got = groups()
ok("a su hora deja de estar por llegar, también con turno cambiado", (got["por_llegar"], got["cambio"], got["noche"]) == ("absent", "absent", "pending"), got)
NOW[0] = at(20)
mark(noche, at(17, 50))
ok("turno de noche: llegó", groups()["noche"] == "ontime")
NOW[0] = at(9, day=MONDAY + timedelta(days=2))
got = groups(MONDAY)
ok("de un día pasado ya nadie está por llegar", "pending" not in got.values() and got["cambio"] == "absent", got)

print("── Fin de semana, festivo y semana ──")
SUNDAY = MONDAY + timedelta(days=6)
NOW[0] = at(23, day=SUNDAY)
got = groups()
ok("domingo: quien trabaja de lunes a viernes descansa, no falta", got["falta"] == "off" and got["por_llegar"] == "absent", got)
db.add(M.Holiday(date=MONDAY + timedelta(days=4), name="Festivo", is_active=True, is_custom=True))
db.commit()
d = kpis(MONDAY + timedelta(days=4))["groups"]
ok("festivo: nadie falta", d["absent"] == 0 and d["off"] == len(want), d)
w = web.get("/api/dashboard/weekly").json()
ok("la semana suma todo el personal cada día", [sum(w[g][i] for g in dashboard.GROUPS) for i in range(7)] == [len(want)] * 7, w)
ok("la semana coincide con el panel de cada día", all({g: w[g][i] for g in dashboard.GROUPS} == kpis(MONDAY + timedelta(days=i))["groups"] for i in range(7)))

print("── Por departamento ──")
NOW[0] = at(9)
d = kpis()["departments"]
ok("suman todo el personal", sum(a["total"] for a in d) == len(want))
ok("primero donde falta más gente y al final sin departamento", [a["name"] for a in d] == ["Urgencias", "Farmacia", None], d)
ok("Urgencias: una a tiempo, una tarde, una ausente", (d[0]["ontime"], d[0]["late"], d[0]["absent"], d[0]["total"]) == (1, 1, 1, 3), d[0])
ok("la lista del área trae solo su gente", {p["employee_code"] for p in web.get("/api/dashboard/kpis/details?type=total&department=1").json()} == {"a_tiempo", "tarde", "falta"}
   and len(web.get("/api/dashboard/kpis/details?type=total&department=none").json()) == len(want) - 5)
ok("un grupo que no existe se rechaza", web.get("/api/dashboard/kpis/details?type=otro").status_code == 422)

print("── Por atender ──")
NOW[0] = at(9)
nuevo = person("nuevo", 1, 1, created_at=datetime(2026, 2, 25))
person("inactivo", None, None, is_active=False)
antiguo = person("antiguo", 1, 1)
mark(antiguo, at(7, day=date(2026, 1, 5)))
db.add_all([M.DeviceConfig(name="Uno", ip_address="127.0.0.1", port=9, username="x", password="x", is_active=True, is_online=True),
            M.DeviceConfig(name="Dos", ip_address="127.0.0.2", port=9, username="x", password="x", is_active=True, is_online=False),
            M.DeviceConfig(name="En pausa", ip_address="127.0.0.3", port=9, username="x", password="x", is_active=False, is_online=False)])
db.commit()
a = web.get("/api/dashboard/attention").json()
listed = lambda **f: len(web.get("/api/employees", params=dict(limit=1000, is_active=True, **f)).json())  # noqa: E731
ok("fichas incompletas: el número es el mismo que abre Empleados", a["missing"] == dict(department=listed(department_id="none"), position=listed(position_id="none"), schedule=listed(schedule_id="none"), photo=listed(photo="none")), a["missing"])
ok("y son las esperadas", a["missing"] == dict(department=8, position=14, schedule=1, photo=14), a["missing"])
silent = {p["employee_code"]: p["last_mark"] for p in web.get("/api/dashboard/kpis/details?type=silent").json()}
ok("sin marcas en 30 días: número y lista iguales", a["silent"] == len(silent))
ok("incluye a quien dejó de marcar, con su última fecha, y a quien nunca marcó", silent.get("antiguo", "").startswith("2026-01-05") and "falta" in silent and silent["falta"] is None, silent)
ok("no incluye a quien acaba de entrar, está de vacaciones, marcó o está inactivo", not {"nuevo", "vacaciones", "a_tiempo", "inactivo"} & set(silent), silent)
ok("equipos sin conexión, sin contar los pausados", a["offline"] == ["Dos"], a["offline"])
ok("Empleados: filtro de cargo por número y valor inválido", listed(position_id="1") == 1 and web.get("/api/employees?position_id=x").status_code == 422)

print("── Permisos ──")
app.dependency_overrides[get_current_user] = lambda: M.User(id=2, username="nada", role="viewer", is_active=True)
r = web.get("/api/dashboard/kpis").json()
ok("sin permiso: totales sí, departamentos no", r["total_employees"] == len(want) + 2 and r["departments"] == [])
ok("sin permiso: ni listas ni pendientes", [web.get(p).status_code for p in ("/api/dashboard/attention", "/api/dashboard/kpis/details?type=absent", "/api/dashboard/kpis/details?type=silent")] == [403] * 3)

print(f"\n{'Todo bien' if not simulator.failures else f'{simulator.failures} fallas'}")
sys.exit(bool(simulator.failures))
