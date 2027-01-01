"""Permisos: qué pide cada ruta, qué trae cada rol y cómo pasan las cuentas anteriores al sistema nuevo."""
import re
from pathlib import Path

from simulator import D, M, api_routes, app, finish, ok, real_engine  # siempre primero: cambia la base por una temporal
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.auth import get_current_user
from backend.permissions import GROUPS, NAMES, NEEDS, ROLES, complete
from migrations.migration_permissions import BEFORE, run_migration, translate

D.Base.metadata.create_all(D.engine)
print("── Cada ruta dice qué permiso pide ──")
PUBLIC = {"/api/auth/login", "/api/auth/logout", "/api/settings/public", "/api/settings/privacy", "/api/health"}
# Solo piden iniciar sesión: la propia cuenta, los totales de Inicio, si las terminales están en línea, la configuración sin datos técnicos, «Acerca de» y los festivos.
# Antes de agregar una aquí: ¿de verdad puede verla cualquier cuenta?
ANYONE = {"GET /api/auth/me", "PUT /api/auth/users/{user_id}", "GET /api/dashboard/kpis", "GET /api/dashboard/weekly", "GET /api/device/status", "GET /api/settings", "GET /api/settings/about", "GET /api/holidays"}


def asked(dependant):
    for d in dependant.dependencies:
        if hasattr(d.call, "permission"):
            yield d.call.permission
        yield from asked(d)


def for_everyone(dependant):
    return any(getattr(d.call, "everyone", False) or for_everyone(d) for d in dependant.dependencies)


shared = {f"{m} {path}" for path, r in api_routes() if for_everyone(r.dependant) for m in r.methods}  # cambian algo de toda la clínica
needs = {f"{m} {path}": set(asked(r.dependant)) for path, r in api_routes() if path.startswith("/api") and path not in PUBLIC for m in r.methods}
ok("se revisan todas las rutas", len(needs) > 120, len(needs))
free = {route for route, found in needs.items() if not found}
ok("ninguna ruta quedó sin permiso", free == ANYONE, free ^ ANYONE)
ok("cada una pide uno solo", all(len(found) == 1 for found in needs.values() if found), [r for r, f in needs.items() if len(f) > 1])
ok("todos los permisos protegen algo", {p for found in needs.values() for p in found} == {*NAMES, "admin"}, {p for found in needs.values() for p in found} ^ {*NAMES, "admin"})
ok("cuentas, copias, auditoría, limpieza y correo son del administrador", all(found == {"admin"} for r, found in needs.items()
    if re.search(r"/api/(audit|backup|auth/(users|roles)|settings/(manual|test|logo))", r) and r not in ANYONE) and needs["PUT /api/settings"] == {"admin"})
changes = {r: f for r, f in needs.items() if not r.startswith("GET") and f and next(iter(f)).endswith(".view")}
ok("ningún permiso de «ver» deja cambiar algo", not changes, changes)
used = {p for file in Path("frontend/js").glob("*.js") for p in re.findall(r"Auth\.can\('([\w.]+)'\)|'(\w+\.(?:view|edit|sync|open|enroll|request))'", file.read_text("utf-8")) for p in p if p}
ok("las pantallas usan permisos que existen", used <= set(NAMES) and len(used) > 10, used - set(NAMES))

print("── Roles ──")
has = {role: set(r["permissions"]) for role, r in ROLES.items()}
ok("cada rol trae también lo que sus permisos necesitan", all(r["permissions"] == complete(r["permissions"]) for r in ROLES.values()))
ok("el administrador puede todo", has["admin"] == set(NAMES))
ok("Consulta no cambia nada ni ve la nómina", all(p.endswith(".view") for p in has["viewer"]) and "payroll.view" not in has["viewer"])
ok("Soporte configura y enrola, sin ver asistencia, turnos ni nómina", has["support"] == {"employees.view", "employees.enroll", "devices.sync", "devices.edit"}, has["support"])
ok("el jefe de área programa turnos, sin nómina ni correcciones", "schedules.edit" in has["area_head"] and not has["area_head"] & {"payroll.view", "attendance.edit", "employees.edit", "leaves.edit"})
ok("y no se le puede dar nada que afecte a toda la clínica", not set(ROLES["area_head"]["allowed"]) & {"employees.edit", "employees.enroll", "attendance.edit", "leaves.edit", "rules.edit", "devices.sync", "devices.edit", "doors.open"})
ok("abrir puertas a distancia solo lo trae el administrador", [r for r in has if "doors.open" in has[r]] == ["admin"])
ok("los permisos que no existen se ignoran", complete(["nada", "payroll.view", ""]) == ["employees.view", "attendance.view", "payroll.view"])

print("── Cada cuenta entra solo a lo suyo ──")
web, now = TestClient(app, raise_server_exceptions=False), {}
app.dependency_overrides[get_current_user] = lambda: now["user"]


def refused(user):
    """Rutas que responden que falta el permiso. Solo se prueban de verdad las de lectura; las demás, con datos vacíos."""
    now["user"], found = user, set()
    for route in needs:
        method, path = route.split(" ")
        r = web.request(method, re.sub(r"\{[^}]+\}", "999999", path))
        if r.status_code == 403:
            found.add(route)
    return found


for role in ("hr_admin", "viewer", "support", "area_head"):
    expected = {r for r, f in needs.items() if f and not f <= has[role] or role == "area_head" and r in shared}
    got = refused(M.User(id=50, username=role, full_name=role, force_password_change=False, role=role, is_active=True, permissions=list(has[role])))
    ok(f"{ROLES[role]['name']}: {len(needs) - len(expected)} rutas permitidas, {len(expected)} negadas", got == expected, got ^ expected)
ok("sin permisos solo queda lo que ve todo el mundo", refused(M.User(id=51, username="x", full_name="x", force_password_change=False, role="viewer", is_active=True)) == set(needs) - ANYONE)

print("── Lo que se ve a medias ──")
db = D.SessionLocal()
db.add_all([M.Employee(id=1, employee_code="1", first_name="Ana", last_name="Prueba", is_active=True), M.Employee(id=2, employee_code="2", first_name="Luis", last_name="Prueba", is_active=True, card_number="77", qr_enabled=True)])
db.commit()
now["user"] = M.User(id=60, role="support", username="soporte", full_name="Soporte", hashed_password="x", is_active=True, permissions=list(has["support"]))
db.add(now["user"])
db.commit()
profile = web.get("/api/employees/1/attendance-summary").json()
ok("Soporte abre la ficha sin su asistencia", profile["employee"]["employee_code"] == "1" and "devices" in profile and not {"stats", "recent_records"} & set(profile), profile)
change = lambda id, **data: web.put(f"/api/employees/{id}", json=data).status_code  # noqa: E731
r = web.put("/api/employees/1", json=dict(card_number="12345"))
ok("Soporte asigna la tarjeta leída", r.status_code == 200, (r.status_code, r.text))
ok("pero no cambia ni quita otros datos", [change(1, first_name="Otro"), change(1, is_active=False), change(1, card_number=None), change(1, card_number="9", department_id=None), change(2, card_number="9")] == [403] * 5)
ok("los pendientes de Inicio no le cuentan quién dejó de marcar", web.get("/api/dashboard/attention").json()["silent"] == 0 and web.get("/api/dashboard/kpis").json()["departments"] == [])
now["user"] = M.User(id=61, role="viewer", is_active=True, permissions=list(has["viewer"]))
ok("Consulta ve la ficha completa", {"stats", "recent_records"} <= set(web.get("/api/employees/1/attendance-summary").json()))
r = web.get("/api/reports/payroll?date_from=2027-01-01&date_to=2027-01-02")
ok("y el aviso dice qué permiso falta", r.status_code == 403 and "Ver y descargar la nómina" in r.json()["detail"], r.text)

print("── Cuentas ──")
boss = M.User(username="jefe", full_name="Jefe", role="admin", hashed_password="x", is_active=True)
db.add(boss)
db.commit()
now["user"] = db.get(M.User, boss.id)
new = lambda name, **data: web.post("/api/auth/users", json=dict(dict(username=name, password="Otra1234*", full_name=name), **data))  # noqa: E731
catalog = web.get("/api/auth/roles").json()
ok("las pantallas reciben los roles y permisos del servidor", [p["id"] for g in catalog["groups"] for p in g["permissions"]] == list(NAMES) and [g["name"] for g in catalog["groups"]] == list(GROUPS) and {r["id"] for r in catalog["roles"]} == set(ROLES))
made = new("consulta", role="viewer").json()
ok("una cuenta nueva trae los permisos de su rol", made["permissions"] == ROLES["viewer"]["permissions"] and made["role_name"] == "Consulta", made)
ok("un permiso trae los que necesita", new("nomina", role="viewer", permissions=["payroll.view"]).json()["permissions"] == ["employees.view", "attendance.view", "payroll.view"])
r = web.put(f"/api/auth/users/{made['id']}", json=dict(role="support")).json()
ok("al cambiar de rol toma los del nuevo", r["permissions"] == ROLES["support"]["permissions"], r)
ok("un permiso que no existe se rechaza", web.put(f"/api/auth/users/{made['id']}", json=dict(permissions=["todo"])).status_code == 422)
ok("Jefe de área necesita al menos un área", [x.status_code for x in (new("area", role="area_head"), web.put(f"/api/auth/users/{made['id']}", json=dict(role="area_head")))] == [400, 400])
ok("y el intento no cambió nada", {u["username"]: u["role"] for u in web.get("/api/auth/users").json()}["consulta"] == "support")

print("── Cuentas de la versión anterior ──")
old = real_engine("sqlite://")
names = [*BEFORE, "perm_manage_users"]
hr = ["perm_manage_employees", "perm_manage_schedules", "perm_export_reports", "perm_manage_attendance", "perm_sync_device", "perm_view_employees"]
with old.begin() as conn:
    conn.execute(text(f"CREATE TABLE users (id INTEGER PRIMARY KEY, role TEXT, {', '.join(f'{n} BOOLEAN' for n in names)})"))
    for id, role, on in ((1, "admin", names), (2, "hr_admin", hr), (3, "viewer", []), (4, "hr_admin", ["perm_manage_users"])):
        conn.execute(text(f"INSERT INTO users (id, role, {', '.join(on) or 'perm_sync_device'}) VALUES ({id}, '{role}', {', '.join(['1'] * len(on)) or 'NULL'})"))
read = lambda: dict(old.connect().execute(text("SELECT id, permissions FROM users")).all())  # noqa: E731
ok("se pasan todas las cuentas", run_migration(old) == 4)
ok("Talento Humano queda igual que el rol nuevo", read()[2].split(",") == ROLES["hr_admin"]["permissions"], read()[2])
ok("quien no tenía permisos sigue sin ninguno", read()[3] == read()[4] == "")
with old.begin() as conn:
    conn.execute(text("UPDATE users SET permissions = 'employees.view' WHERE id = 2"))
ok("al repetirlo no cambia lo que ya se ajustó", run_migration(old) == 0 and read()[2] == "employees.view")
ok("cada permiso anterior tiene equivalente", all(set(new) <= set(NAMES) and translate([name]) for name, new in BEFORE.items()) and set(NEEDS) == set(NAMES))

finish()
