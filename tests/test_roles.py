"""Roles propios: crearlos, cambiarlos con sus cuentas, eliminarlos, y que nunca den más de lo marcado."""
from simulator import D, M, api_routes, app, finish, ok, real_engine  # siempre primero: cambia la base por una temporal
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from backend.auth import get_password_hash
from backend.permissions import BY_AREA, NAMES, ROLES
from backend.services import area_scope
from migrations.migration_custom_roles import run_migration

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
urgent, other = M.Department(name="Urgencias"), M.Department(name="Farmacia")
db.add_all([urgent, other, M.SystemConfig(company_name="Prueba")])
db.flush()
db.add_all([M.Employee(employee_code="1", first_name="Ana", last_name="Propia", department_id=urgent.id, is_active=True), M.Employee(employee_code="2", first_name="Zz", last_name="Ajena", department_id=other.id, is_active=True)])
secret = get_password_hash("Clave123*")
for name, role in (("admin", "admin"), ("th", "hr_admin")):
    db.add(M.User(username=name, full_name=name.title(), role=role, hashed_password=secret, is_active=True, permissions=ROLES[role]["permissions"]))
db.commit()
areas = urgent.id, other.id


def enter(name):
    web = TestClient(app, raise_server_exceptions=False)
    answer = web.post("/api/auth/login", json=dict(username=name, password="Clave123*")).json()
    web.headers["Authorization"], web.account = f"Bearer {answer['access_token']}", answer["user"]
    return web


boss, hr = enter("admin"), enter("th")
fixed = boss.get("/api/auth/roles").json()["roles"]
role = lambda name, *permissions, **extra: dict(dict(name=name, hint="", by_area=False, permissions=list(permissions)), **extra)  # noqa: E731
new = lambda *a, **k: boss.post("/api/auth/roles", json=role(*a, **k))  # noqa: E731
put = lambda id, *a, **k: boss.put(f"/api/auth/roles/{id}", json=role(*a, **k))  # noqa: E731
listed = lambda: {r["id"]: r for r in boss.get("/api/auth/roles").json()["roles"]}  # noqa: E731
account = lambda name, **data: boss.post("/api/auth/users", json=dict(dict(username=name, password="Clave123*", full_name=name.title()), **data))  # noqa: E731
users = lambda: {u["username"]: u for u in boss.get("/api/auth/users").json()}  # noqa: E731
change = lambda name, **data: boss.put(f"/api/auth/users/{users()[name]['id']}", json=data)  # noqa: E731
logs = lambda entity: [(x.action, x.details) for x in db.query(M.AuditLog).filter_by(entity=entity).order_by(M.AuditLog.id)]  # noqa: E731

print("── Crear ──")
r = new("  Nómina   clínica ", "payroll.view", hint="Liquida las horas")
pay = r.json().get("id")
ok("se crea con lo marcado y lo que eso necesita", r.status_code == 201 and listed()[pay]["permissions"] == ["employees.view", "attendance.view", "payroll.view"] and listed()[pay]["name"] == "Nómina clínica" and listed()[pay]["hint"] == "Liquida las horas", r.text)
bad = dict(repetido=new("nomina CLINICA", "employees.view"), del_sistema=new("administrador", "employees.view"), con_tilde=new("Jefe de area", "employees.view"), corto=new(" a ", "employees.view"), vacio=new("Sin nada"), largo=new("x" * 41, "employees.view"), inventado=new("Raro", "todo"),
           de_area=new("Coordinación", "employees.view", "devices.edit", by_area=True), corrige=new("Coordinación", "attendance.edit", by_area=True))
ok("se rechaza un nombre repetido o parecido al de un rol fijo, y uno sin permisos", {k: x.status_code for k, x in bad.items()} == dict(repetido=400, del_sistema=400, con_tilde=400, corto=400, vacio=400, largo=422, inventado=422, de_area=400, corrige=400), {k: (x.status_code, x.text) for k, x in bad.items()})
ok("uno limitado a sus áreas no lleva permisos de toda la clínica", "Configurar las terminales" in bad["de_area"].json()["detail"])
zone = new("Coordinación", "schedules.edit", "reports.view", by_area=True).json()["id"]
ok("los roles fijos siguen iguales y no se tocan", [r for r in boss.get("/api/auth/roles").json()["roles"] if not r["custom"]] == fixed and [put("hr_admin", "Otro", "employees.view").status_code, boss.delete("/api/auth/roles/viewer").status_code, put("admin", "Otro", "employees.view").status_code] == [400] * 3)
ok("y uno que no existe se dice", [put(x, "Otro", "employees.view").status_code for x in ("custom_999", "custom_x", "custom_-1", "nada", "custom_99999999999999")] == [404] * 5 and account("x1", role="custom_999").status_code == 404)
ok("solo el administrador los maneja", [hr.get("/api/auth/roles").status_code, hr.post("/api/auth/roles", json=role("Mío", "employees.view")).status_code, hr.put(f"/api/auth/roles/{pay}", json=role("Mío", "employees.view")).status_code, hr.post(f"/api/auth/roles/{pay}/preview", json=role("Mío", "employees.view")).status_code, hr.delete(f"/api/auth/roles/{pay}").status_code] == [403] * 5)

print("── Usarlo en una cuenta ──")
made = account("nomina", role=pay).json()
ok("la cuenta toma sus permisos y su nombre", made["role_id"] == pay and made["role_name"] == "Nómina clínica" and made["permissions"] == listed()[pay]["permissions"] and made["areas"] is None and made["role"] == "viewer", made)
payer = enter("nomina")
ask = lambda web: {path for path, rt in api_routes() if "GET" in rt.methods and path.startswith("/api") and "{" not in path and web.get(path).status_code != 403}  # noqa: E731
with D.SessionLocal() as s:
    s.add(M.User(username="igual", full_name="Igual", role="viewer", hashed_password=secret, is_active=True, permissions=["payroll.view"]))
    s.commit()
ok("abre justo lo mismo que una cuenta con esos permisos, y nada más", ask(payer) == ask(enter("igual")) and payer.get("/api/reports/payroll?date_from=2027-01-01&date_to=2027-01-01").status_code == 200 and payer.get("/api/leaves").status_code == 403)
ok("con todos los permisos tampoco es administrador", (lambda id: account("casi", role=id).status_code == 201 and [enter("casi").get(p).status_code for p in ("/api/auth/users", "/api/auth/roles", "/api/audit", "/api/backup/export")] == [403] * 4)(new("Casi todo", *NAMES).json()["id"]))
ok("el limitado pide áreas", account("zona", role=zone).status_code == 400 and account("zona", role=zone, areas=[areas[0]]).status_code == 201)
head = enter("zona")
ok("y solo ve a su gente", "Propia" in head.get("/api/employees").text and "Ajena" not in head.get("/api/employees").text and head.account["role_name"] == "Coordinación" and [a["name"] for a in head.account["areas"]] == ["Urgencias"])
ok("sin cambiar lo que es de toda la clínica", head.post("/api/schedules", json=dict(name="N", shift_type="continuous", work_start_time="06:00", work_end_time="18:00", work_days="1")).status_code == 403)
ok("ni recibir en su cuenta lo que su rol no admite", change("zona", permissions=["devices.edit"]).status_code == 400 and change("zona", permissions=["attendance.edit"]).status_code == 400)
ok("los roles dicen cuántas cuentas los usan", (listed()[pay]["users"], listed()[zone]["users"], listed()["hr_admin"]["users"], listed()["area_head"]["users"]) == (1, 1, 1, 0), listed())

print("── Cambiarlo ──")
account("nomina2", role=pay)
account("ajustada", role=pay, permissions=["payroll.view", "doors.view"])
before = users()
see = boss.post(f"/api/auth/roles/{pay}/preview", json=role("Nómina clínica", "payroll.view", "reports.view")).json()["accounts"]
ok("antes de guardar dice qué gana y pierde cada cuenta", {a["username"]: (a["adjusted"], a["gains"], a["loses"]) for a in see} == dict(nomina=(False, "Ver y descargar reportes", ""), nomina2=(False, "Ver y descargar reportes", ""), ajustada=(True, "Ver y descargar reportes", "Ver el registro de accesos")), see)
ok("mirarlo no cambia nada", users() == before and "reports.view" not in listed()[pay]["permissions"])
r = put(pay, "Nómina clínica", "payroll.view", "reports.view")
after = users()
ok("al guardar cambian las cuentas del rol", r.json() == dict(updated=2) and all("reports.view" in after[n]["permissions"] for n in ("nomina", "nomina2")), r.text)
ok("la ajustada queda como estaba, y las demás también", all(after[n] == before[n] for n in before if n not in ("nomina", "nomina2")))
ok("vale enseguida, sin volver a entrar", payer.get("/api/reports/report").status_code == 200)
r = put(pay, "Liquidación", "payroll.view", hint="Nueva", adjusted=[after["ajustada"]["id"], after["th"]["id"]])
now = users()
ok("la ajustada cambia si se elige, y nunca una cuenta de otro rol", r.json() == dict(updated=3) and now["ajustada"]["permissions"] == listed()[pay]["permissions"] and now["th"] == after["th"], r.text)
ok("quitar un permiso también vale enseguida", payer.get("/api/reports/report").status_code == 403)
ok("el nombre nuevo se ve en las cuentas", now["nomina"]["role_name"] == "Liquidación" and payer.get("/api/auth/me").json()["role_name"] == "Liquidación")
ok("no se cambia a quiénes ve mientras haya cuentas", [put(zone, "Coordinación", "schedules.edit", by_area=False).status_code, boss.post(f"/api/auth/roles/{zone}/preview", json=role("Coordinación", "schedules.edit")).status_code, put(pay, "Liquidación", "payroll.view", by_area=True).status_code] == [409] * 3 and "Ajena" not in head.get("/api/employees").text)
ok("un cambio rechazado no toca las cuentas", put(pay, "Consulta", "employees.view", "payroll.view", "doors.view").status_code == 400 and users() == now)
ok("guardar lo mismo no hace nada", put(pay, "Liquidación", "payroll.view", hint="Nueva").json() == dict(updated=0))

print("── Pasar de un rol a otro ──")
r = change("nomina2", role="support").json()
ok("a uno fijo: toma los permisos de ese", r["role_id"] == r["role"] == "support" and r["permissions"] == ROLES["support"]["permissions"] and r["role_name"] == "Soporte técnico")
r = change("nomina2", role=zone, areas=[areas[1]]).json()
ok("a uno de áreas: queda limitada", r["role_id"] == zone and "Propia" not in enter("nomina2").get("/api/employees").text and "Ajena" in enter("nomina2").get("/api/employees").text)
r = change("nomina2", role=pay).json()
ok("y de vuelta: ve a todos otra vez y pierde las áreas", r["areas"] is None and "Propia" in enter("nomina2").get("/api/employees").text)
ok("nadie se da un rol propio a sí mismo", payer.put(f"/api/auth/users/{made['id']}", json=dict(role=zone)).status_code == 403 and boss.put(f"/api/auth/users/{boss.account['id']}", json=dict(role=pay)).status_code == 400)

print("── Eliminarlo ──")
r = boss.delete(f"/api/auth/roles/{zone}")
ok("no mientras una cuenta lo use", r.status_code == 409 and "1 cuenta usa" in r.json()["detail"], r.text)
change("zona", role="viewer")
ok("sí cuando queda libre", boss.delete(f"/api/auth/roles/{zone}").status_code == 204 and zone not in listed() and boss.delete(f"/api/auth/roles/{zone}").status_code == 404)
boss.delete(f"/api/auth/users/{users()['ajustada']['id']}")
ok("eliminar una cuenta no elimina su rol", listed()[pay]["users"] == 2)

print("── Auditoría y cuentas de antes ──")
found = logs("Role")
ok("queda quién creó, cambió y eliminó cada rol", [a for a, _ in found] == ["CREATE"] * 3 + ["UPDATE"] * 2 + ["DELETE"] and found[1][1].startswith("Rol creado: Coordinación, solo ve a los empleados de sus áreas, con Ver empleados") and found[5][1] == "Rol eliminado: Coordinación", found)
ok("y con qué cuentas", "ahora incluye: Ver y descargar reportes; descripción. Cuentas actualizadas: 2" in found[3][1] and "nombre de «Nómina clínica» a «Liquidación»" in found[4][1] and sum("por un cambio en el rol" in t for _, t in logs("User")) == 5, found)
old = real_engine("sqlite://")
with old.begin() as conn:
    conn.execute(text("CREATE TABLE custom_roles (id INTEGER PRIMARY KEY)"))
    conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, role TEXT)"))
    conn.execute(text("INSERT INTO users VALUES (1, 'hr_admin')"))
ok("las cuentas actuales quedan con su rol fijo", run_migration(old) and not run_migration(old) and "custom_role_id" in {c["name"] for c in inspect(old).get_columns("users")} and old.connect().execute(text("SELECT custom_role_id FROM users")).scalar() is None)
with D.SessionLocal() as s:
    u = M.User(username="v", full_name="v", hashed_password="x", role="area_head", custom_role=M.CustomRole(name="Zona 2", by_area=True, permissions_text=",".join(NAMES)), permissions=list(NAMES))
    s.add(u)
    s.commit()
    ok("aunque la base diga otra cosa, uno de áreas no pasa de sus límites", u.permissions == [p for p in NAMES if p in BY_AREA] and area_scope.limit(s, u) == frozenset())

finish()
