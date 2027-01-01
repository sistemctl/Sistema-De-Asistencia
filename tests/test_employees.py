"""Ciclo del empleado: crear, modificar, accesos, biométricos, horarios, desactivar, eliminar, reportes y permisos.

Usa equipos simulados y una base temporal por parte. No toca la base ni los equipos reales.
Uso: venv/bin/python tests/test_employees.py [parte ...]   Sin partes: todas a la vez.
"""
import subprocess
import sys
from datetime import date, datetime, time as clock, timedelta
from io import BytesIO
from pathlib import Path

PARTS = ["crear", "modificar", "accesos", "biometricos", "horarios", "desactivar", "eliminar", "reportes", "permisos"]

if len(sys.argv) != 2:
    chosen = sys.argv[1:] or PARTS
    running = [(p, subprocess.Popen([sys.executable, "-B", __file__, p], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)) for p in chosen]
    bad = 0
    for part, process in running:
        output = process.communicate()[0]
        lines = [x for x in output.splitlines() if x.startswith(("ok ", "FALLA"))]
        print(f"\n── {part}\n" + "\n".join(lines if any(x.startswith("FALLAS:") for x in lines) else output.splitlines()))
        bad += process.returncode != 0
    print(f"\nPARTES CON FALLAS: {bad}")
    sys.exit(bool(bad))

PART = sys.argv[1]
from simulator import TODAY, D, Fake, M, S, app, devices, finish, folder, get_current_user, fresh, ok, settle  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

import backend.routers.employees as routes  # noqa: E402
from backend.services.attendance_processor import process_attendance_report, process_daily_attendance_bulk  # noqa: E402

DAY = TODAY.date()
faces = Path(folder.name) / "faces"
faces.mkdir()
devices.UPLOADS_DIR = routes.UPLOADS_DIR = faces
D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
one, two = Fake(), Fake()


def device(fake, name, **extra):
    cfg = M.DeviceConfig(name=name, ip_address="127.0.0.1", port=fake.port, username="x", password="x", is_online=True, is_active=True,
                         last_successful_sync=TODAY - timedelta(minutes=5), **extra)
    db.add(cfg)
    db.commit()
    return cfg.id


ONE, TWO = device(one, "Principal"), device(two, "Lima")
db.add(M.SystemConfig(entry_tolerance_minutes=10, exit_tolerance_minutes=10))
ALL_WEEK = "1,2,3,4,5,6,7"
rows = dict(
    office=M.Schedule(name="Oficina", shift_type="continuous", work_start_time="07:00", work_end_time="17:00", work_days=ALL_WEEK),
    split=M.Schedule(name="Partida", shift_type="split", work_start_time="07:30", work_end_time="18:00", lunch_start_time="12:00", lunch_end_time="14:00",
                     entry_cutoff_time="10:00", mark_late_entries=True, work_days=ALL_WEEK),
    flex=M.Schedule(name="Flexible", shift_type="flexible", work_start_time="00:00", work_end_time="00:00", work_days=ALL_WEEK),
    night=M.Schedule(name="Noche", shift_type="continuous", work_start_time="18:00", work_end_time="06:00", work_days=ALL_WEEK),
    uci=M.Department(name="UCI"), ward=M.Department(name="Urgencias"), nurse=M.Position(name="Enfermería"),
    admin=M.User(username="a", hashed_password="x", full_name="x", role="admin", is_active=True),
)
db.add_all(rows.values())
db.commit()
OFFICE, SPLIT, FLEX, NIGHT, UCI, WARD, NURSE, ADMIN = (r.id for r in rows.values())
app.dependency_overrides[get_current_user] = lambda: M.User(id=ADMIN, role="admin", is_active=True)
api = TestClient(app, raise_server_exceptions=False)
EMP = "/api/employees"


def new(code, first="Nombre", last="Prueba", **extra):
    return api.post(EMP, json=dict(employee_code=str(code), first_name=first, last_name=last, **extra))


def put(emp_id, **fields):
    return api.put(f"{EMP}/{emp_id}", json=fields)


def get(emp_id):
    return api.get(f"{EMP}/{emp_id}").json()


def mark(emp_id, when, **extra):
    db.add(M.AttendanceRecord(employee_id=emp_id, event_time=when, device_user_id="x", device_event_id=f"{emp_id}-{when}", **extra))
    db.commit()


def picture():
    image = BytesIO()
    Image.new("RGB", (300, 300), "white").save(image, "JPEG")
    return dict(file=("a.jpg", image.getvalue(), "image/jpeg"))


def both(code):
    return str(code) in one.users, str(code) in two.users


def enter(code):
    """Si cada equipo de asistencia lo dejaría pasar."""
    return one.enters(code), two.enters(code)


def refused(response, *words):
    """Se rechaza con un mensaje, no con un error interno."""
    return 400 <= response.status_code < 500 and all(w.lower() in response.text.lower() for w in words)


def daily(emp_id, day=DAY):
    return next((s for s in process_daily_attendance_bulk(fresh(), day) if s["employee_id"] == emp_id), None)


def report(emp_id=None, start=DAY, end=DAY, **extra):
    return process_attendance_report(fresh(), date_from=start, date_to=end, employee_id=emp_id, **extra)


def at(day, text):
    return datetime.combine(day, clock.fromisoformat(text))


def crear():
    r = new(100, "  José ", " Muñoz  ", department_id=UCI, position_id=NURSE, schedule_id=OFFICE, phone="", email="")
    e = r.json()
    ok("crea con sus datos, sin espacios sobrantes", r.status_code == 201 and (e["full_name"], e["department_id"], e["schedule_id"], e["position_id"]) == ("José Muñoz", UCI, OFFICE, NURSE), r.text)
    ok("lo vacío queda sin dato", (e["phone"], e["email"]) == (None, None), e)
    ok("llega a los dos equipos y queda al día", both(100) == (True, True) and e["synced_to_device"], (one.users, two.users))
    ok("código repetido se rechaza", refused(new(100), "código"))
    for name, code in [("vacío", ""), ("con letras", "12A"), ("con espacios por dentro", "1 2"), ("con dígitos no comunes", "²"), ("demasiado largo", "1" * 40)]:
        ok(f"código {name} se rechaza", refused(new(code)))
    ok("código con espacios alrededor se limpia", new(" 101 ").json().get("employee_code") == "101")
    ok("nombre vacío se rechaza", refused(new(102, "   ")) and refused(new(102, "A", "")))
    ok("nombre demasiado largo se rechaza", refused(new(102, "A" * 200)))
    ok("departamento inexistente se rechaza", refused(new(102, department_id=999), "departamento"))
    ok("cargo inexistente se rechaza", refused(new(102, position_id=999), "cargo"))
    ok("horario inexistente se rechaza", refused(new(102, schedule_id=999), "horario"))
    ok("hora inválida se rechaza", refused(new(102, work_start_time="25:99")))
    ok("un rechazo no deja nada a medias", api.get(f"{EMP}?search=102").json() == [] and "102" not in one.users)

    a = new(103, card_number=" 555 ").json()
    ok("la tarjeta física llega a los equipos", a["card_number"] == "555" and one.users["103"].get("card") == "555" == two.users["103"].get("card"), one.users["103"])
    ok("tarjeta repetida se rechaza y dice de quién es", refused(new(104, card_number="555"), "Nombre Prueba"))
    q = new(105, qr_enabled=True).json()
    ok("con QR recibe un código", (q["card_number"] or "").isdigit() and one.users["105"]["card"] == q["card_number"], q)

    r = api.post(f"{EMP}/{a['id']}/photo", files=picture())
    ok("la foto se guarda y llega a los equipos", r.status_code == 200 and (faces / "103.jpg").exists() and "103" in one.faces & two.faces, r.text)
    ok("un archivo que no es imagen se rechaza", refused(api.post(f"{EMP}/{a['id']}/photo", files=dict(file=("a.txt", b"x", "text/plain")))))

    two.online = False
    e = new(106).json()
    ok("con un equipo apagado se crea y dice dónde falta", both(106) == (True, False) and not e["synced_to_device"] and e.get("pending_devices") == ["Lima"], e)
    two.online = True
    S.sync_job()
    ok("al volver el equipo lo recibe", both(106) == (True, True) and get(e["id"])["synced_to_device"] and get(e["id"]).get("pending_devices") == [])

    # Importar no cambia lo que ya está bien en el sistema
    one.users["100"]["name"] = "JOSE MUNOZ"
    one.users["103"]["card"] = "999"
    one.users["900"] = dict(name="Traida Delequipo")
    one.online = False
    put(q["id"], last_name="Pendiente")
    one.online = True
    first = {k: one.users[k] for k in one.users}
    one.users = dict([("0", dict(name="Relleno"))] + list(first.items()))
    r = api.post(f"{EMP}/import-from-device")
    names = {x["employee_code"]: x for x in api.get(EMP).json()}
    ok("importar agrega a quien faltaba", r.status_code == 200 and names.get("900", {}).get("full_name") == "Traida Delequipo", r.text)
    ok("importar conserva tildes y eñes", names["100"]["full_name"] == "José Muñoz", names["100"]["full_name"])
    ok("importar no reemplaza una tarjeta", names["103"]["card_number"] == "555", names["103"]["card_number"])
    ok("importar no borra lo pendiente de enviar", names["105"].get("pending_devices") == ["Principal"], names["105"])

    # QR en lote
    one.users["103"]["card"] = "555"
    r = api.post(f"{EMP}/bulk-qr-generate").json()
    for d in (ONE, TWO):
        settle(d)
    S.sync_job()
    names = {x["employee_code"]: x for x in api.get(EMP).json()}
    ok("QR en lote respeta la tarjeta física", names["103"]["card_number"] == "555" and one.users["103"].get("card") == "555", names["103"]["card_number"])
    ok("QR en lote llega a los equipos", names["100"]["qr_enabled"] and one.users["100"].get("card") == names["100"]["card_number"] == two.users["100"].get("card"), (r, one.users["100"]))


def modificar():
    a = new(200, "Ana", "Uno", schedule_id=OFFICE, department_id=UCI, card_number="111").json()["id"]
    b = new(201, "Beto", "Dos", card_number="222").json()["id"]
    before = get(a)
    for field, value in dict(first_name="Anita", last_name="Peña", phone="300", email="a@b.co", position_id=NURSE, department_id=WARD, schedule_id=SPLIT, card_number="333").items():
        r = put(a, **{field: value})
        after = r.json()
        others = {k: v for k, v in after.items() if k not in (field, "full_name", "position", "department", "schedule") and before.get(k) != v}
        ok(f"cambiar {field} no toca lo demás", r.status_code == 200 and after[field] == value and not others, (r.text[:200], others))
        before = after
    ok("nombre y tarjeta nuevos llegan a los equipos", [(f.users["200"]["name"], f.users["200"].get("card")) for f in (one, two)] == [("Anita Pena", "333")] * 2, one.users["200"])
    for field in ("phone", "email", "position_id", "department_id", "schedule_id", "card_number"):
        ok(f"se puede quitar {field}", put(a, **{field: None}).json().get(field, "x") is None)
    ok("quitar la tarjeta la borra de los equipos", "card" not in one.users["200"] and "card" not in two.users["200"])
    for field in ("first_name", "last_name", "is_active", "qr_enabled", "work_start_time"):
        ok(f"{field} no puede quedar sin valor", refused(put(a, **{field: None})))
    ok("nombre vacío se rechaza", refused(put(a, first_name="  ")))
    ok("tarjeta de otra persona se rechaza", refused(put(a, card_number="222"), "Beto Dos"))
    ok("guardar su propia tarjeta no es repetida", put(b, card_number="222").status_code == 200)
    ok("departamento, cargo y horario inexistentes se rechazan", all(refused(put(a, **{f: 999})) for f in ("department_id", "position_id", "schedule_id")))
    ok("un rechazo no cambia nada", (get(a)["full_name"], get(a)["schedule_id"], get(a)["card_number"]) == ("Anita Peña", None, None), get(a))
    ok("el código no se cambia", put(a, employee_code="999").json().get("employee_code", "200") == "200")
    ok("modificar a quien no existe: 404", put(9999, phone="1").status_code == 404)

    # Carné QR y tarjeta física
    ok("activar el QR conserva la tarjeta", put(b, qr_enabled=True).json()["card_number"] == "222")
    ok("desactivar el QR borra su código", put(b, qr_enabled=False).json()["card_number"] is None)
    put(b, qr_enabled=True)
    ok("pasar de QR a tarjeta física la conserva", put(b, qr_enabled=False, card_number="444").json()["card_number"] == "444")
    ok("sin QR, volver a decir que no tiene QR no borra la tarjeta", put(b, qr_enabled=False).json()["card_number"] == "444")
    old = put(b, qr_enabled=True).json()["card_number"]
    r = api.post(f"{EMP}/{b}/regenerate-qr").json()
    ok("cambiar el código llega a los equipos", r["new_card_number"] != old and one.users["201"]["card"] == r["new_card_number"], r)

    # En lote
    r = api.put(f"{EMP}/bulk-update", json=dict(employee_ids=[a, b], department_id=WARD, schedule_id=OFFICE))
    ok("cambio en lote", r.json().get("updated_count") == 2 and {get(i)["department_id"] for i in (a, b)} == {WARD} and {get(i)["schedule_id"] for i in (a, b)} == {OFFICE}, r.text)
    ok("lote con departamento inexistente se rechaza", refused(api.put(f"{EMP}/bulk-update", json=dict(employee_ids=[a], department_id=999))))
    ok("lote sin elegidos se rechaza", refused(api.put(f"{EMP}/bulk-update", json=dict(employee_ids=[], department_id=WARD))))
    api.delete(f"{EMP}/departments/{WARD}")
    ok("borrar el departamento no borra al personal", get(a)["department_id"] is None and get(a)["full_name"] == "Anita Peña", get(a))
    ok("queda en auditoría", db.query(M.AuditLog).filter_by(entity="Employee", action="UPDATE", entity_id=str(a)).count() > 0)


def accesos():
    door, closed = Fake(), Fake()
    DOOR, CLOSED = device(door, "UCI", purpose="access"), device(closed, "Farmacia", purpose="access")
    db.query(M.DeviceConfig).filter_by(id=CLOSED).update(dict(is_active=False))
    db.add(M.DeviceAccessDepartment(device_id=DOOR, department_id=UCI))
    db.commit()
    inside = new(300, "Dentro", department_id=UCI).json()["id"]
    out = new(301, "Fuera", department_id=WARD).json()["id"]
    settle(DOOR)
    ok("crear en el área autorizada da acceso", set(door.users) == {"300"} and both(301) == (True, True), door.users)

    def doors(emp_id):
        r = api.get(f"{EMP}/{emp_id}/doors")
        return {d["name"]: (d["rule"], d["allowed"]) for d in r.json()} if r.status_code == 200 else r.text

    def rule(emp_id, device_id, value):
        r = api.put(f"{EMP}/{emp_id}/doors", json=dict(rules={str(device_id): value}))
        settle(device_id)
        return r

    ok("la ficha lista todas las puertas", doors(inside) == {"UCI": ("department", True), "Farmacia": ("department", False)}, doors(inside))
    r = rule(out, DOOR, "allow")
    ok("permitir desde la ficha lo agrega a la puerta", r.status_code == 200 and "301" in door.users and doors(out)["UCI"] == ("allow", True), (r.text, door.users))
    page = api.get(f"/api/device/devices/{DOOR}/access").json()
    ok("la puerta muestra el mismo permiso", page["allowed_ids"] == [out] and {p["code"] for p in page["people"]} == {"300", "301"}, page)
    rule(inside, DOOR, "block")
    ok("bloquear desde la ficha lo retira al momento", "300" not in door.users and doors(inside)["UCI"] == ("block", False) and both(300) == (True, True), door.users)
    api.put(f"/api/device/devices/{DOOR}/access", json=dict(department_ids=[UCI], allowed_ids=[], blocked_ids=[out]))
    settle(DOOR)
    ok("cambiar desde la puerta se ve igual en la ficha", (doors(inside)["UCI"], doors(out)["UCI"]) == (("department", True), ("block", False)) and set(door.users) == {"300"}, (doors(inside), doors(out), door.users))
    rule(out, DOOR, "department")
    ok("volver a «según su departamento» quita la excepción", doors(out)["UCI"] == ("department", False) and api.get(f"/api/device/devices/{DOOR}/access").json()["blocked_ids"] == [])
    r = rule(inside, DOOR, "block")
    ok("no deja una puerta activa sin nadie", r.status_code == 409 and "300" in door.users and doors(inside)["UCI"] == ("department", True), r.text)
    ok("una puerta en pausa guarda el permiso sin enviarlo", rule(out, CLOSED, "allow").status_code == 200 and not closed.users and doors(out)["Farmacia"] == ("allow", True))
    ok("las puertas no se mezclan con los biométricos", set(doors(out)) == {"UCI", "Farmacia"}, doors(out))
    ok("regla desconocida se rechaza", refused(rule(out, DOOR, "quizas")))
    ok("equipo inexistente se rechaza", refused(rule(out, 999, "allow")))
    ok("empleado inexistente: 404", api.get(f"{EMP}/9999/doors").status_code == 404 and rule(9999, DOOR, "allow").status_code == 404)
    ok("los cambios quedan en auditoría", db.query(M.AuditLog).filter(M.AuditLog.entity_id == str(out), M.AuditLog.details.like("%UCI%")).count() >= 1)

    put(out, department_id=UCI)
    settle(DOOR)
    ok("cambiar de área da acceso", "301" in door.users)
    door.online = False
    r = rule(out, DOOR, "block")
    ok("con la puerta apagada avisa que aún puede entrar", r.status_code == 200 and "301" in door.users and get(out).get("pending_devices") == ["UCI"], (r.text, get(out)))
    door.online = True
    S.sync_job()
    settle(DOOR)
    ok("al volver la puerta lo retira", "301" not in door.users and get(out).get("pending_devices") == [])
    rule(out, DOOR, "department")
    api.delete(f"{EMP}/departments/{UCI}")
    S.sync_job()
    settle(DOOR)
    ok("borrar el departamento cierra el paso a su personal", not door.users, door.users)


def biometricos():
    door = Fake()
    DOOR = device(door, "UCI", purpose="access")
    db.add(M.DeviceAccessDepartment(device_id=DOOR, department_id=UCI))
    db.commit()

    def rule(emp_id, **rules):
        ids = dict(one=ONE, two=TWO, door=DOOR)
        r = api.put(f"{EMP}/{emp_id}/devices", json=dict(rules={str(ids[k]): v for k, v in rules.items()}))
        for d in ids.values():
            settle(d)
        return r

    def shown(emp_id):
        r = api.get(f"{EMP}/{emp_id}/devices")
        return {d["name"]: (d["rule"], d["allowed"]) for d in r.json()} if r.status_code == 200 else r.text

    def count(emp_id):
        return fresh().query(M.AttendanceRecord).filter_by(employee_id=emp_id).count()

    def attempt(fake, serial, code, minor, seconds=30):
        fake.mark(serial, datetime.now().replace(microsecond=0) - timedelta(seconds=seconds), str(code))
        next(x for x in fake.events if x["serialNo"] == serial)["minor"] = minor

    # Al crear
    a = new(900, "Marca", card_number="555").json()["id"]
    ok("al crear queda en todos si nadie cambia nada", enter(900) == (True, True) and shown(a) == {"Principal": ("allow", True), "Lima": ("allow", True), "UCI": ("department", False)}, shown(a))
    calls = len(two.calls)
    r = new(901, "Solo", department_id=UCI, device_rules={str(TWO): "block", str(DOOR): "block"})
    settle(DOOR)
    ok("al crear sin un equipo nunca se le envía", r.status_code == 201 and both(901) == (True, False) and "901" not in door.users and not any("SetUp" in p for _, p in two.calls[calls:]), (r.text, two.users))
    ok("y no queda nada pendiente", r.json().get("pending_devices") == [] and r.json().get("synced_to_device") is True, r.text)
    r = new(902, "Ninguno", device_rules={str(ONE): "block", str(TWO): "block"})
    ok("al crear exige al menos un biométrico", refused(r, "terminal de asistencia") and both(902) == (False, False) and not db.query(M.Employee).filter_by(employee_code="902").first(), r.text)
    ok("al crear, un equipo inexistente se rechaza", refused(new(903, device_rules={"999": "block"})) and not db.query(M.Employee).filter_by(employee_code="903").first())

    # Desmarcar y volver a marcar
    api.post(f"{EMP}/{a}/photo", files=picture())
    api.post(f"{EMP}/{a}/fingerprint/enroll", json=dict(finger_id=2))
    b = new(904, "Otra").json()["id"]
    kept = lambda: "900" in two.faces and two.fps.get("900") and two.users["900"].get("card") == "555"  # noqa: E731
    r = rule(a, two="block")
    ok("desmarcar un equipo le impide pasar solo ahí", r.status_code == 200 and enter(900) == (True, False) and shown(a)["Lima"] == ("block", False), (r.text, two.users))
    ok("conserva ahí su rostro, huella y tarjeta", kept(), (two.users, two.faces, two.fps))
    ok("los demás no cambian", enter(904) == (True, True) and get(a).get("pending_devices") == [])
    ok("queda en auditoría", db.query(M.AuditLog).filter(M.AuditLog.entity_id == str(a), M.AuditLog.details.like("%Lima%")).count() >= 1)
    r = rule(a, one="block")
    ok("no se puede dejar sin ningún biométrico", refused(r, "terminal de asistencia") and enter(900) == (True, False) and shown(a)["Principal"] == ("allow", True), r.text)
    ok("se puede cambiar de uno a otro de una vez", rule(a, one="block", two="allow").status_code == 200 and enter(900) == (False, True), shown(a))
    rule(a, one="allow", two="block")

    # Ningún otro camino la habilita
    put(a, phone="1", last_name="Editada")
    api.post(f"{EMP}/{a}/photo", files=picture())
    ok("«Enviar» funciona y no la habilita donde no marca", api.post(f"{EMP}/{a}/sync-to-device").status_code == 200)
    api.post(f"{EMP}/bulk-sync", json=dict(employee_ids=[a, b]))
    api.post(f"{EMP}/export-all-to-device")
    api.put(f"{EMP}/bulk-update", json=dict(employee_ids=[a, b], position_id=NURSE))
    api.post(f"{EMP}/bulk-qr-generate")
    api.post(f"{EMP}/{a}/fingerprint/enroll", json=dict(finger_id=3))
    api.post(f"/api/device/devices/{TWO}/send", json={})
    settle(TWO)
    api.post(f"/api/device/devices/{TWO}/send", json=dict(employee_ids=[a]))
    settle(TWO)
    ok("enviarla sola a ese equipo se explica", "marca" in (devices.job_status(TWO).get("message") or ""), devices.job_status(TWO))
    S.sync_job()
    ok("ningún otro cambio la habilita ni la borra", enter(900) == (True, False) and kept() and enter(904) == (True, True), two.users)
    put(a, is_active=False)
    ok("al desactivarla no pasa por ninguno", enter(900) == (False, False))
    put(a, is_active=True)
    ok("al reactivarla vuelve solo donde marca", enter(900) == (True, False) and shown(a)["Lima"] == ("block", False), (one.users, two.users))
    r = api.post(f"{EMP}/{a}/fingerprint/enroll", json=dict(finger_id=1, device_id=TWO))
    ok("registrar la huella donde no marca se explica", r.status_code == 409 and "Lima" in r.text and enter(900) == (True, False), r.text)
    review = api.post(f"/api/device/devices/{TWO}/review", json={}).json()
    ok("la revisión del equipo lo cuenta bien", (review["employees"], review["missing"], review["extra"], review["blocked"]) == (1, 0, 0, 1), review)

    # Registrar la huella cuando no marca en el principal
    rule(a, one="block", two="allow")
    r = api.post(f"{EMP}/{a}/fingerprint/enroll", json=dict(finger_id=4))
    ok("la huella se registra en un equipo donde marca", r.status_code == 200 and 4 in two.fps["900"] and 4 not in one.fps["900"] and enter(900) == (False, True), (r.text, one.fps, two.fps))
    api.delete(f"{EMP}/{a}/fingerprint/2")
    ok("borrar una huella la quita también donde está bloqueada", 2 not in one.fps["900"] and 2 not in two.fps["900"], (one.fps, two.fps))
    rule(a, one="allow", two="block")

    # Intentos rechazados
    before = count(a), count(b)
    for n, minor in enumerate((8, 104, 76)):
        attempt(two, 9100 + n, 900, minor, 40 - n)
    attempt(two, 9110, 904, 104, 20)
    attempt(one, 9111, 900, 104, 15)
    S.sync_job()
    ok("un intento rechazado donde no marca no es una marca", count(a) == before[0] + 1, (before, count(a)))
    ok("las marcas de los demás no cambian", count(b) == before[1] + 1)

    # Volver a marcarlo
    prints = dict(two.fps["900"])
    ok("volver a marcarlo la habilita con la misma huella", rule(a, two="allow").status_code == 200 and enter(900) == (True, True) and two.fps["900"] == prints and kept(), two.users)
    solo = db.query(M.Employee).filter_by(employee_code="901").first().id
    api.post(f"{EMP}/{solo}/fingerprint/enroll", json=dict(finger_id=5))
    rule(solo, two="allow")
    ok("marcar un equipo donde nunca estuvo lo envía con su huella", enter(901) == (True, True) and 5 in two.fps.get("901", {}), (two.users, two.fps))

    # Con el equipo apagado
    two.online = False
    r = rule(a, two="block")
    row = get(a)
    ok("apagado: avisa que todavía puede marcar ahí", r.status_code == 200 and enter(900) == (True, True) and row.get("open_devices") == ["Lima"] and row.get("pending_devices") == ["Lima"], row)
    S.sync_job()
    two.online = True
    S.sync_job()
    ok("al volver se bloquea solo", enter(900) == (True, False) and get(a).get("pending_devices") == get(a).get("open_devices") == [], get(a))
    two.online = False
    rule(a, two="allow")
    row = get(a)
    ok("apagado: avisa que falta enviarlo", row.get("pending_devices") == ["Lima"] and row.get("open_devices") == [], row)
    two.online = True
    S.sync_job()
    ok("al volver se habilita solo", enter(900) == (True, True) and get(a).get("pending_devices") == [])
    c = new(905, "Nueva", device_rules={str(TWO): "block"}).json()["id"]
    two.online = False
    rule(c, two="allow")
    two.online = True
    S.sync_job()
    settle(TWO)
    ok("apagado: también llega quien nunca estuvo", enter(905) == (True, True), two.users)

    # En pausa
    r = api.post(f"/api/device/devices/{TWO}/pause").json()
    ok("en pausa: nadie depende solo de él", r.get("only_here") == 0, r)
    ok("un equipo en pausa no basta para marcar", refused(rule(a, one="block"), "terminal de asistencia"))
    rule(a, two="block")
    ok("en pausa queda pendiente", enter(900) == (True, True) and get(a).get("open_devices") == ["Lima"], get(a))
    api.post(f"/api/device/devices/{TWO}/activate")
    S.sync_job()
    ok("al activarlo se bloquea", enter(900) == (True, False) and get(a).get("open_devices") == [])
    rule(b, one="block")
    r = api.post(f"/api/device/devices/{TWO}/pause").json()
    ok("al pausar dice cuántos solo marcan ahí", r.get("only_here") == 1, r)
    api.post(f"/api/device/devices/{TWO}/activate")

    # Estado en vivo
    live = {d["id"]: d for d in api.get(f"{EMP}/{a}/devices/live").json()}
    ok("muestra lo que hay en cada equipo", (live[ONE]["online"], live[ONE]["present"], live[ONE]["enters"], live[ONE]["face"], live[ONE]["card"]) == (True,) * 5 and live[ONE]["fingerprints"] > 0 and live[TWO]["enters"] is False and live[TWO]["face"], live)
    ok("en una puerta donde no está lo dice", live[DOOR]["present"] is False, live[DOOR])
    two.online = False
    live = {d["id"]: d for d in api.get(f"{EMP}/{a}/devices/live").json()}
    ok("si un equipo no responde, muestra los demás", live[TWO]["online"] is False and live[ONE]["present"], live)
    two.online = True
    options = api.get(f"{EMP}/device-options").json()
    ok("opciones para un empleado nuevo", [(d["name"], d["purpose"], d["rule"]) for d in options] == [("Principal", "attendance", "allow"), ("Lima", "attendance", "allow"), ("UCI", "access", "department")], options)
    ok("su ficha separa biométricos y puertas", (lambda s: ([d["name"] for d in s["devices"]], [d["allowed"] for d in s["devices"]], [d["name"] for d in s["doors"]]))(api.get(f"{EMP}/{a}/attendance-summary").json()) == (["Principal", "Lima"], [True, False], ["UCI"]))
    ok("sin equipos inexistentes ni reglas raras", refused(api.put(f"{EMP}/{a}/devices", json=dict(rules={"999": "block"}))) and refused(rule(a, one="quizas")))

    # Quien no administra equipos
    app.dependency_overrides[get_current_user] = lambda: M.User(id=ADMIN, role="hr_admin", is_active=True, permissions=["employees.edit", "leaves.edit", "schedules.view"])
    ok("sin permiso de Dispositivo los ve pero no los cambia", isinstance(shown(a), dict) and api.get(f"{EMP}/device-options").status_code == 200 and rule(a, two="allow").status_code == 403 and enter(900) == (True, False))
    ok("tampoco los elige al crear, pero sí puede crear", new(906, device_rules={str(TWO): "block"}).status_code == 403 and not db.query(M.Employee).filter_by(employee_code="906").first() and new(907).status_code == 201)


def horarios():
    e = new(400, "Horario", schedule_id=OFFICE).json()["id"]
    f = new(401, "Otra", schedule_id=OFFICE).json()["id"]
    DAILY = "/api/employees/daily-schedules"
    tomorrow, yesterday = DAY + timedelta(days=1), DAY - timedelta(days=1)

    def plan(emp_id=e):
        return {date.fromisoformat(d["date"]): (d["schedule_id"], d["is_off"]) for d in api.get(f"{DAILY}?start_date={DAY - timedelta(days=40)}&end_date={DAY + timedelta(days=40)}&employee_id={emp_id}").json()}

    def assign(day, schedule_id=None, is_off=False, emp_id=e):
        return api.post(f"{DAILY}/assign", json=dict(employee_id=emp_id, date=str(day), schedule_id=schedule_id, is_off=is_off))

    # Cálculo de cada tipo de jornada
    day = DAY - timedelta(days=5)
    for text in ("06:55", "17:05"):
        mark(e, at(day, text))
    s = daily(e, day)
    ok("continua: entrada, salida y horas", (s["schedule_type"], s["is_late"], bool(s["punches"]["exit_1"])) == ("continuous", False, True) and s["hours_worked"] > 9, s)
    put(e, schedule_id=SPLIT)
    s = daily(e, day)
    ok("partida: usa el horario nuevo", s["schedule_type"] == "split", s)
    put(e, schedule_id=FLEX)
    s = daily(e, day)
    ok("flexible: sin tardanza", s["schedule_type"] == "flexible" and not s["is_late"] and s["hours_worked"] > 9, s)
    put(e, schedule_id=None)
    s = daily(e, day)
    ok("sin horario: cuenta la asistencia como día libre", s["is_off"] and s["is_present"], s)
    put(e, schedule_id=OFFICE)
    night = DAY - timedelta(days=8)
    assign(night, NIGHT)
    mark(e, at(night, "17:50"))
    mark(e, at(night + timedelta(days=1), "06:10"))
    s = daily(e, night)
    ok("noche: la salida es del día siguiente", bool(s["punches"]["entry_1"] and s["punches"]["exit_1"]) and 11 < (s["hours_worked"] or 0) <= 13, s)
    r = report(e, night, night)[0]
    ok("noche: el reporte da lo mismo que el panel", r["punches"] == s["punches"] and r["hours_worked"] == s["hours_worked"], (r["punches"], s["punches"]))

    lone = DAY - timedelta(days=12)
    assign(lone, NIGHT)
    mark(e, at(lone + timedelta(days=1), "06:05"))
    s = daily(e, lone)
    ok("noche: si solo marcó la salida falta la entrada, sin tardanza", s["is_present"] and s["missing_punches"] and not s["is_late"] and s["punches"]["entry_1"] is None and s["punches"]["exit_1"], s)

    # Un día: descanso, otro turno, volver al habitual
    ok("descanso de un día", assign(DAY, is_off=True).status_code == 200 and daily(e)["is_off"])
    ok("otro turno ese día", assign(DAY, SPLIT).status_code == 200 and daily(e)["schedule_type"] == "split")
    ok("volver al habitual borra la excepción", assign(DAY).status_code == 200 and DAY not in plan() and daily(e)["schedule_type"] == "continuous")
    ok("turno inexistente se rechaza", refused(assign(DAY, 999)) and DAY not in plan())
    ok("turno a quien no existe se rechaza", refused(assign(DAY, SPLIT, emp_id=9999)))
    ok("descanso no guarda además un turno", assign(DAY, SPLIT, True).status_code == 200 and plan()[DAY] == (None, True), plan())
    db.add(M.Holiday(date=yesterday, name="Festivo", is_active=True))
    db.commit()
    ok("festivo: día libre", daily(e, yesterday)["is_off"])
    api.post("/api/leaves", json=dict(employee_id=e, leave_type="vacation", start_date=str(DAY - timedelta(days=3)), end_date=str(DAY - timedelta(days=2))))
    ok("novedad: día libre con su motivo", daily(e, DAY - timedelta(days=2))["leave_type"] == "vacation" and daily(e, DAY - timedelta(days=2))["is_off"])

    # Turnos rotativos
    def generate(start, end, steps, ids=(e,)):
        return api.post(f"{DAILY}/generate", json=dict(employee_ids=list(ids), start_date=str(start), end_date=str(end), sequence=steps))
    cycle = [dict(days=2, schedule_id=OFFICE), dict(days=1, schedule_id=NIGHT), dict(days=1, is_off=True)]
    r = generate(DAY, DAY + timedelta(days=5), cycle)
    ok("rotativos: repite el ciclo", [plan().get(DAY + timedelta(days=i)) for i in range(6)] == [(OFFICE, False), (OFFICE, False), (NIGHT, False), (None, True), (OFFICE, False), (OFFICE, False)], (r.text, plan()))
    generate(DAY, DAY + timedelta(days=5), cycle)
    ok("rotativos: repetir no duplica", len([d for d in plan() if d >= DAY]) == 6)
    ok("rotativos: fechas al revés se rechazan", refused(generate(DAY, yesterday, cycle)))
    ok("rotativos: días negativos se rechazan", refused(generate(DAY, tomorrow, [dict(days=-1, schedule_id=OFFICE), dict(days=3, is_off=True)])))
    ok("rotativos: un rango enorme se rechaza", refused(generate(DAY, DAY + timedelta(days=5000), cycle)))
    ok("rotativos: sin empleados válidos se rechaza", refused(generate(DAY, tomorrow, cycle, [9999])))

    # Cambiar el horario habitual y los turnos ya planeados
    past = DAY - timedelta(days=10)
    assign(past, SPLIT)
    put(e, phone="1")
    ok("cambiar otro dato conserva los turnos", len([d for d in plan() if d >= DAY]) == 6)
    put(e, schedule_id=OFFICE)
    ok("guardar el mismo horario conserva los turnos", len([d for d in plan() if d >= DAY]) == 6, plan())
    generate(DAY, tomorrow, cycle, [f])
    api.put(f"{EMP}/bulk-update", json=dict(employee_ids=[e, f], schedule_id=OFFICE))
    ok("el mismo horario en lote conserva los turnos", len([d for d in plan() if d >= DAY]) == 6 and tomorrow in plan(f), (plan(), plan(f)))
    db.query(M.Employee).filter_by(id=f).update(dict(schedule_id=SPLIT))
    db.commit()
    api.put(f"{EMP}/bulk-update", json=dict(employee_ids=[e, f], schedule_id=OFFICE))
    ok("en lote solo pierde turnos quien cambia", tomorrow in plan(e) and tomorrow not in plan(f), (plan(e), plan(f)))
    put(e, schedule_id=SPLIT)
    ok("cambiar el horario borra los turnos futuros y conserva los pasados", not [d for d in plan() if d >= DAY] and past in plan(), plan())

    # Horarios: crear, editar y eliminar
    base = dict(name="Nuevo", shift_type="split", work_start_time="08:00", work_end_time="18:00", lunch_start_time="12:00", lunch_end_time="14:00", work_days="1,2,3", entry_cutoff_time="10:00")
    r = api.post("/api/schedules", json=base)
    NEW = r.json().get("id")
    url = f"/api/schedules/{NEW}"
    ok("crear horario", r.status_code == 201, r.text)
    ok("nombre repetido se rechaza", refused(api.post("/api/schedules", json=base)))
    bad = dict(nombre=dict(name=" "), tipo=dict(shift_type="otro"), hora=dict(work_start_time="99:00"), formato=dict(work_start_time="8"), dias=dict(work_days=""),
               dia_8=dict(work_days="1,8"), sin_almuerzo=dict(lunch_start_time=None), almuerzo_fuera=dict(lunch_end_time="19:00"), almuerzo_al_reves=dict(lunch_start_time="15:00"),
               limite=dict(entry_cutoff_time="13:00"), tolerancia=dict(late_tolerance_minutes=-1))
    for name, change in bad.items():
        ok(f"horario inválido se rechaza: {name}", refused(api.post("/api/schedules", json={**base, "name": "Malo", **change})) and refused(api.put(url, json=change)))
    ok("los rechazos no cambian el horario", {k: api.get(url).json()[k] for k in base} == base, api.get(url).json())
    ok("la hora límite se puede borrar", not api.put(url, json=dict(entry_cutoff_time=None)).json()["entry_cutoff_time"])
    ok("la hora límite se puede borrar desde la pantalla", api.put(url, json=dict(entry_cutoff_time="09:00")).json()["entry_cutoff_time"] == "09:00" and not api.put(url, json=dict(entry_cutoff_time="")).json()["entry_cutoff_time"])
    r = api.put(url, json=dict(shift_type="continuous", lunch_start_time=None, lunch_end_time=None)).json()
    ok("al pasar a continua se borra el almuerzo", (r["shift_type"], r["lunch_start_time"], r["lunch_end_time"]) == ("continuous", None, None), r)
    ok("un turno de noche es válido", api.put(url, json=dict(work_start_time="18:00", work_end_time="06:00")).status_code == 200)
    ok("un horario asignado no se elimina", refused(api.delete(f"/api/schedules/{SPLIT}"), "Horario"))
    assign(tomorrow, NEW)
    ok("un horario planeado no se elimina", refused(api.delete(url), "Horario"))
    assign(tomorrow)
    ok("un horario libre se elimina", api.delete(url).status_code == 204)
    logs = {a for (a,) in db.query(M.AuditLog.action).filter_by(entity="Schedule")}
    ok("los cambios de horarios quedan en auditoría", logs == {"CREATE", "UPDATE", "DELETE"}, logs)
    ok("los turnos quedan en auditoría", db.query(M.AuditLog).filter_by(entity="DailySchedule").count() > 0)


def desactivar():
    e = new(500, "Sale", card_number="777", schedule_id=OFFICE).json()["id"]
    api.post(f"{EMP}/{e}/photo", files=picture())
    api.post(f"{EMP}/{e}/fingerprint/enroll", json=dict(finger_id=2))
    stay = new(501, "Sigue").json()["id"]
    ok("antes está completo en los dos", all("500" in f.users and "500" in f.faces and f.fps.get("500") for f in (one, two)))
    kept = lambda: both(500) == (True, True) and all("500" in f.faces and f.fps.get("500") and f.users["500"].get("card") == "777" for f in (one, two))  # noqa: E731
    r = put(e, is_active=False)
    ok("al desactivar ya no pasa por ningún equipo", r.status_code == 200 and enter(500) == (False, False), (one.users, two.users))
    ok("y conserva en ellos su rostro, huella y tarjeta", kept(), (one.users, two.users, one.faces, one.fps))
    ok("los demás siguen", enter(501) == (True, True))
    ok("guarda hoy como último día", r.json().get("inactive_since") == str(DAY), r.json().get("inactive_since"))
    ok("conserva su ficha, foto, tarjeta y horario", (faces / "500.jpg").exists() and (get(e)["card_number"], get(e)["schedule_id"]) == ("777", OFFICE))
    ok("no queda nada pendiente", get(e).get("pending_devices") == [])

    # Ningún camino lo devuelve a los equipos
    put(e, phone="1", last_name="Editada")
    api.post(f"{EMP}/{e}/photo", files=picture())
    api.post(f"{EMP}/{e}/sync-to-device")
    api.post(f"{EMP}/bulk-sync", json=dict(employee_ids=[e, stay]))
    api.post(f"{EMP}/export-all-to-device")
    api.put(f"{EMP}/bulk-update", json=dict(employee_ids=[e, stay], department_id=UCI))
    r = api.post(f"{EMP}/{e}/fingerprint/enroll", json=dict(finger_id=1))
    ok("registrar huella a un inactivo se explica", r.status_code == 409 and "inactiv" in r.text, r.text)
    api.post(f"/api/device/devices/{TWO}/send", json={})
    settle(TWO)
    api.post(f"/api/device/devices/{TWO}/send", json=dict(employee_ids=[e]))
    settle(TWO)
    S.sync_job()
    ok("ningún envío lo habilita ni lo borra", enter(500) == (False, False) and kept() and enter(501) == (True, True), (one.users, two.users))
    calls = len(one.calls)
    S.sync_job()
    ok("ya bloqueado no se vuelve a enviar", not any("UserInfo" in path for _, path in one.calls[calls:]), one.calls[calls:])
    report = api.post(f"/api/device/devices/{TWO}/review", json={}).json()
    ok("la revisión del equipo lo cuenta como bloqueado", (report["blocked"], report["extra"]) == (1, 0), report)

    # Si lo intenta, el equipo avisa de una lectura rechazada: no es una marca
    marks = lambda: fresh().query(M.AttendanceRecord).filter_by(employee_id=e).count()  # noqa: E731
    moment = datetime.now().replace(microsecond=0) - timedelta(seconds=30)
    db.query(M.Employee).filter_by(id=e).update(dict(inactive_since=DAY - timedelta(days=1)))
    db.commit()
    for n, minor in enumerate((8, 104, 76)):
        one.mark(9000 + n, moment + timedelta(seconds=n), "500")
        next(x for x in one.events if x["serialNo"] == 9000 + n)["minor"] = minor
    S.sync_job()
    ok("un intento rechazado de un inactivo no crea marcas", marks() == 0, marks())
    one.mark(9010, moment + timedelta(seconds=9), "501")
    next(x for x in one.events if x["serialNo"] == 9010)["minor"] = 104
    S.sync_job()
    ok("las marcas de los activos no cambian", fresh().query(M.AttendanceRecord).filter_by(employee_id=stay).count() == 1)
    ok("enviar solo a un inactivo se explica", refused(api.post(f"{EMP}/bulk-sync", json=dict(employee_ids=[e])), "inactiv"))
    ok("QR en lote lo omite", api.post(f"{EMP}/bulk-qr-generate").json()["generated_count"] == 1)
    for d in (ONE, TWO):
        settle(d)

    last = str(DAY - timedelta(days=4))
    ok("se puede corregir el último día", put(e, inactive_since=last).json().get("inactive_since") == last)
    ok("un último día futuro se rechaza", refused(put(e, inactive_since=str(DAY + timedelta(days=1)))) and get(e).get("inactive_since") == last)
    ok("un inactivo no puede quedar sin último día por error", refused(put(e, inactive_since=None)))
    ok("guardar de nuevo «inactivo» no cambia la fecha", put(e, is_active=False).json().get("inactive_since") == last)

    r = put(e, is_active=True)
    ok("reactivar lo habilita con su misma huella y borra la fecha", enter(500) == (True, True) and kept() and r.json().get("inactive_since", 1) is None, (r.text, one.users))
    ok("un activo no admite último día", refused(put(stay, inactive_since=last)))
    ok("desactivar con otra fecha", put(e, is_active=False, inactive_since=last).json().get("inactive_since") == last)
    put(e, is_active=True)

    # Con un equipo apagado
    two.online = False
    r = put(e, is_active=False).json()
    ok("apagado: dice en qué equipo todavía puede marcar", enter(500) == (False, True) and r.get("pending_devices") == ["Lima"], r)
    S.sync_job()
    ok("sigue pendiente mientras no responda", get(e).get("pending_devices") == ["Lima"])
    two.online = True
    S.sync_job()
    ok("al volver el equipo se bloquea solo", enter(500) == (False, False) and kept() and get(e).get("pending_devices") == [], two.users)

    # Reactivar y desactivar mientras un equipo está apagado
    two.online = False
    put(e, is_active=True)
    put(e, is_active=False)
    two.users["500"]["valid"] = dict(enable=False)  # El envío llegó, pero la respuesta se perdió
    two.online = True
    S.sync_job()
    ok("ante la duda lo comprueba en el equipo", enter(500) == (False, False) and get(e).get("pending_devices") == [], two.users)

    # El equipo responde bien pero no guarda el bloqueo
    put(e, is_active=True)
    two.ignore_block = True
    r = put(e, is_active=False).json()
    ok("si el equipo no guarda el bloqueo, lo avisa", enter(500) == (False, True) and r.get("pending_devices") == ["Lima"], r)
    two.ignore_block = False
    S.sync_job()
    ok("y lo repite", enter(500) == (False, False) and get(e).get("pending_devices") == [])

    # Alguien lo habilita desde la pantalla del equipo
    two.users["500"]["valid"] = dict(enable=False)
    api.post(f"/api/device/devices/{TWO}/send", json={})
    settle(TWO)
    ok("«Completar» lo vuelve a bloquear", enter(500) == (False, False) and devices.job_status(TWO)["blocked"] == 1, devices.job_status(TWO))

    # En pausa
    put(e, is_active=True)
    api.post(f"/api/device/devices/{TWO}/pause")
    r = put(e, is_active=False).json()
    ok("en pausa: queda pendiente", enter(500) == (False, True) and r.get("pending_devices") == ["Lima"], r)
    api.post(f"/api/device/devices/{TWO}/activate")
    S.sync_job()
    ok("al activarlo se bloquea", enter(500) == (False, False) and kept())

    # Los que ya estaban inactivos dentro de los equipos
    two.online = False
    put(e, is_active=True)
    two.online = True
    S.sync_job()
    db.query(M.Employee).filter_by(id=e).update(dict(is_active=False))
    db.commit()
    S.sync_job()
    ok("un inactivo que ya estaba en los equipos se bloquea en la sincronización", enter(500) == (False, False) and kept() and enter(501) == (True, True), (one.users, two.users))
    raised = 0
    with devices.connect(devices.get_device(db)) as client:
        for who in (e, stay):
            try:
                devices._withdraw(db, client, devices.get_device(db), db.get(M.Employee, who))
            except devices.DeviceError:
                raised += 1
    ok("nunca borra a nadie de un equipo de asistencia", raised == 2 and both(500) == both(501) == (True, True))

    # Ya no está en un equipo: no se lo agrega
    put(e, is_active=True)
    two.users.pop("500")
    put(e, is_active=False)
    ok("a quien no está en el equipo no se lo agrega", both(500) == (True, False) and get(e).get("pending_devices") == [])


def eliminar():
    def history(emp_id):
        d = fresh()
        return d.query(M.AttendanceRecord).filter_by(employee_id=emp_id).count()

    a = new(600, "Error", schedule_id=OFFICE).json()["id"]
    api.post(f"{EMP}/{a}/photo", files=picture())
    db.add(M.EmployeeDailySchedule(employee_id=a, date=DAY, is_off=True))
    db.commit()
    r = api.delete(f"{EMP}/{a}")
    ok("sin historial se elimina de todo", r.status_code == 204 and both(600) == (False, False) and not (faces / "600.jpg").exists() and api.get(f"{EMP}/{a}").status_code == 404, r.text)
    ok("no deja turnos ni estados sueltos", fresh().query(M.EmployeeDeviceSync).filter_by(employee_id=a).count() == 0)

    b = new(601, "Historial").json()["id"]
    api.post(f"{EMP}/{b}/photo", files=picture())
    mark(b, TODAY)
    r = api.delete(f"{EMP}/{b}")
    ok("con marcas no se elimina y dice por qué", r.status_code == 409 and "marca" in r.text and "Historial Prueba" in r.text, r.text)
    ok("no pierde marcas, foto ni equipos", history(b) == 1 and (faces / "601.jpg").exists() and both(601) == (True, True), history(b))
    others = {}
    for n, (name, row) in enumerate(dict(
            novedad=lambda i: M.EmployeeLeave(employee_id=i, leave_type="vacation", start_date=DAY, end_date=DAY),
            justificación=lambda i: M.AttendanceJustification(employee_id=i, date=DAY, justification_type="absence", reason="x", override_status="present"),
            acceso=lambda i: M.AccessRecord(employee_id=i, device_event_id="z", event_time=TODAY)).items()):
        others[name] = new(610 + n, name).json()["id"]
        db.add(row(others[name]))
        db.commit()
        r = api.delete(f"{EMP}/{others[name]}")
        ok(f"con {name} no se elimina", r.status_code == 409, (r.status_code, r.text))
    clean = new(602, "Limpia").json()["id"]
    r = api.post(f"{EMP}/bulk-delete", json=dict(employee_ids=[b, clean])).json()
    ok("en lote elimina solo a quien no tiene historial e informa", r.get("deleted_count") == 1 and [k["name"] for k in r.get("kept", [])] == ["Historial Prueba"] and both(602) == (False, False) and both(601) == (True, True) and history(b) == 1, r)
    ok("la base impide perder marcas aunque lleguen a último momento", late_mark(new(603, "Carrera").json()["id"]))

    two.online = False
    c = new(604, "Apagado").json()["id"]
    two.users["604"] = dict(name="Apagado Prueba")
    ok("con un equipo apagado se elimina y queda pendiente", api.delete(f"{EMP}/{c}").status_code == 204 and both(604) == (False, True))
    two.online = True
    S.sync_job()
    ok("al volver se borra del equipo", both(604) == (False, False))
    ok("eliminar a quien no existe: 404", api.delete(f"{EMP}/9999").status_code == 404)
    ok("queda en auditoría", db.query(M.AuditLog).filter_by(entity="Employee", action="DELETE").count() >= 3)


def late_mark(emp_id):
    """Una marca que llega después de revisar el historial y antes de borrar."""
    original = getattr(routes, "_history", None)
    if not original:
        return False
    mark(emp_id, TODAY)
    routes._history = lambda *a: ""
    try:
        r = api.delete(f"{EMP}/{emp_id}")
    finally:
        routes._history = original
    d = fresh()
    return r.status_code == 409 and d.query(M.AttendanceRecord).filter_by(employee_id=emp_id).count() == 1 and both(603) == (True, True)


def reportes():
    start, last = DAY - timedelta(days=9), DAY - timedelta(days=4)
    gone = new(700, "Retirada", schedule_id=OFFICE, department_id=UCI, position_id=NURSE).json()["id"]
    here = new(701, "Activa", schedule_id=OFFICE, department_id=UCI, position_id=NURSE).json()["id"]
    unknown = new(702, "Sinfecha", schedule_id=OFFICE).json()["id"]
    for i in range(10):
        for emp_id in (gone, here, unknown):
            for text, kind in (("07:30", "entry"), ("17:05", "exit")):
                mark(emp_id, at(start + timedelta(days=i), text), event_type=kind, is_late=kind == "entry")
    before = report(here, start, DAY)
    put(gone, is_active=False, inactive_since=str(last))
    db.query(M.Employee).filter_by(id=unknown).update(dict(is_active=False))
    db.commit()

    rows = report(gone, start, DAY)
    ok("aparece hasta su último día, y ni uno más", sorted(r["date"] for r in rows) == [str(start + timedelta(days=i)) for i in range(6)], [r["date"] for r in rows])
    ok("los activos no cambian", report(here, start, DAY) == before)
    ok("sin fecha de retiro queda como antes", report(unknown, start, DAY) == [] and daily(unknown, start) is None)
    ok("el último día cuenta y el siguiente no", bool(daily(gone, last)) and daily(gone, last + timedelta(days=1)) is None)
    ok("un período posterior al retiro no la incluye", {r["employee_id"] for r in report(None, DAY, DAY)} == {here})
    week = [r for r in report(None, start, DAY, granularity="weekly") if r["employee_id"] == gone]
    ok("resumen semanal: solo hasta su última semana", week and max(r["date"] for r in week) <= str(last), [r["date"] for r in week])
    span = f"date_from={start}&date_to={DAY}"
    for path in (f"/api/reports/analytics/batch?entity_type=general&{span}", f"/api/reports/analytics/details?type=punctuality&{span}", f"/api/reports/analytics/details?type=lates&{span}"):
        r = api.get(path)
        codes = {x.get("code") or x.get("employee_code") for x in r.json()} if r.status_code == 200 else r.text
        ok(f"análisis {path.split('?')[1].split('&')[0]}: incluye a la retirada, no a quien no tiene fecha", codes == {"700", "701"}, codes)
    lates = lambda: {x["name"]: x["lates"] for kind in ("departments", "positions", "schedules") for x in api.get(f"/api/reports/analytics/batch?entity_type={kind}&{span}").json()}  # noqa: E731
    ok("departamento, cargo y horario suman sus días", {lates().get(k) for k in ("UCI", "Enfermería", "Oficina")} == {16}, lates())
    detail = api.get(f"/api/reports/analytics/details?type=lates&{span}").json()
    ok("las tardanzas posteriores al retiro no cuentan", sum(x["employee_code"] == "700" for x in detail) == 6, len(detail))
    r = api.get(f"/api/reports/analytics?{span}")
    ok("indicadores generales responden", r.status_code == 200 and r.json()["kpis"]["total_lates"] == 16, r.text[:200])
    lists = lambda kind: api.get(f"/api/reports/analytics/details?type={kind}&{span}").json()  # noqa: E731
    kpis, people, week_days = r.json()["kpis"], lists("punctuality"), lists("critical_day")
    came, on_time = sum(x["total_entries"] for x in people), sum(x["ontime_entries"] for x in people)
    ok("tarjeta y listas dan las mismas tardanzas", {kpis["total_lates"], len(detail), sum(x["late_entries"] for x in people), sum(x["late_entries"] for x in week_days)} == {16}, [kpis, len(detail), people])
    ok("y la misma puntualidad, sobre los días asistidos", came and kpis["punctuality_rate"] == f"{round(on_time / came * 100, 1)}%" and sum(x["total_entries"] for x in week_days) == came, [kpis, came, on_time])
    ok("las tardanzas dicen la hora del turno y el retraso", all(x["schedule_time"] and x["entry_time"] == "07:30" and "min" in x["delay"] for x in detail), detail[:2])
    nobody = f"date_from={DAY + timedelta(days=40)}&date_to={DAY + timedelta(days=41)}"
    r = api.get(f"/api/reports/analytics?{nobody}")
    ok("sin asistencias no se inventa un porcentaje", r.json()["kpis"]["punctuality_rate"] == "—" and r.json()["kpis"]["punctuality_rate_trend"] is None, r.text[:200])
    ok("ni en la lista", all(x["rate"] == "—" for x in api.get(f"/api/reports/analytics/details?type=punctuality&{nobody}").json()))

    stats = api.get("/api/dashboard/kpis").json()
    ok("panel de hoy: solo personal actual", stats["total_employees"] == 1, stats)
    ok("panel de un día pasado: quienes trabajaban", api.get(f"/api/dashboard/kpis?date={start}").json()["total_employees"] == 2)
    w = api.get("/api/dashboard/weekly").json()
    totals = [sum(day) for day in zip(*(w[g] for g in ("ontime", "late", "absent", "pending", "unmarked", "off")))]
    ok("gráfica semanal: cada día con su personal", totals == [2, 2, 2, 1, 1, 1, 1], totals)
    r = api.get(f"/api/dashboard/kpis/details?type=total&date={start}")
    ok("detalle de un día pasado incluye a la retirada", {x["employee_code"] for x in r.json()} == {"700", "701"}, r.text[:200])
    r = api.get(f"{EMP}/{gone}/attendance-summary").json()
    ok("su ficha muestra lo que trabajó", r["stats"]["days_present"] == 6 and r["employee"].get("inactive_since") == str(last), r["stats"])


def permisos():
    door = Fake()
    DOOR = device(door, "UCI", purpose="access")
    db.add(M.DeviceAccessDepartment(device_id=DOOR, department_id=UCI))
    db.commit()
    e = new(800, department_id=UCI).json()["id"]
    settle(DOOR)
    free = new(801).json()["id"]
    roles = dict(
        rrhh=M.User(id=8, role="hr_admin", is_active=True, permissions=["employees.edit", "leaves.edit", "schedules.edit", "schedules.view", "reports.view", "payroll.view", "doors.view", "attendance.edit"]),
        auditor=M.User(id=9, role="viewer", is_active=True, permissions=["schedules.view", "reports.view", "payroll.view", "doors.view"]),
        solo_horarios=M.User(id=10, role="viewer", is_active=True, permissions=["schedules.edit"]),
        nadie=M.User(id=11, role="viewer", is_active=True),
    )
    shift = dict(name="P", shift_type="continuous", work_start_time="07:00", work_end_time="17:00", work_days="1")
    can = dict(rrhh={"ver", "crear", "editar", "borrar", "horario", "turno"}, auditor={"ver"}, solo_horarios={"ver", "horario", "turno"}, nadie=set())
    for name, user in roles.items():
        app.dependency_overrides[get_current_user] = lambda user=user: user
        tries = dict(
            ver=api.get(f"{EMP}/{e}"),
            crear=new(f"81{user.id}"),
            editar=put(free, phone="1"),
            borrar=api.delete(f"{EMP}/9999"),
            horario=api.post("/api/schedules", json={**shift, "name": name}),
            turno=api.post(f"{EMP}/daily-schedules/assign", json=dict(employee_id=e, date=str(DAY), is_off=True)),
            puertas=api.get(f"{EMP}/{e}/doors"),
            permiso=api.put(f"{EMP}/{free}/doors", json=dict(rules={str(DOOR): "allow"})),
        )
        got = {k for k, r in tries.items() if r.status_code != 403}
        ok(f"{name}: solo lo que le toca", got == can[name], (got, can[name]))
    settle(DOOR)
    ok("nadie sin permiso cambió una puerta", set(door.users) == {"800"}, door.users)


globals()[PART]()
print("── Festivos ──")
import backend.routers.holidays as holidays_routes  # noqa: E402
_colombia = holidays_routes.holidays.Colombia


def _alguien_mas_abre_el_mismo_ano(years):
    found = _colombia(years=years)
    with D.SessionLocal() as other:
        other.add_all([M.Holiday(date=d, name=n, is_active=True, is_custom=False) for d, n in found.items()])
        other.commit()
    return found


holidays_routes.holidays.Colombia = _alguien_mas_abre_el_mismo_ano
r = api.get("/api/holidays?year=2031")
holidays_routes.holidays.Colombia = _colombia
ok("dos personas abren a la vez los festivos de un año nuevo", r.status_code == 200 and len(r.json()) == len(_colombia(years=[2031])), r.text[:200])

finish()
