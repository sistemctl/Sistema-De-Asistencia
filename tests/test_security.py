"""Seguridad de la web: qué se puede ver sin iniciar sesión, permisos, intentos de contraseña y cabeceras.

Usa una base y archivos temporales. Uso: venv/bin/python tests/test_security.py
"""
import re
import sys
import time
from datetime import timedelta
from pathlib import Path

from simulator import D, M, api_routes, app, folder, ok  # siempre primero: cambia la base por una temporal
import simulator

from fastapi.testclient import TestClient
from PIL import Image
from starlette.websockets import WebSocketDisconnect

import backend.config as config
import backend.routers.employees as employees_routes
from backend.auth import create_access_token, get_password_hash
from backend.routers import ws
from backend.services import assets, devices, web_security

root = Path(folder.name) / "uploads"
for name in ("faces", "justifications", "logo"):
    (root / name).mkdir(parents=True)
devices.UPLOADS_DIR = employees_routes.UPLOADS_DIR = config.UPLOADS_DIR = root / "faces"
next(r for r in app.routes if getattr(r, "name", "") == "uploads").app = assets.Uploads(directory=str(root))
Image.new("RGB", (480, 640), "teal").save(root / "faces" / "123.jpg")
Image.effect_noise((2200, 1800), 60).convert("RGB").save(root / "logo" / "logo.jpeg")
Image.new("RGBA", (900, 700), (0, 0, 0, 0)).save(root / "logo" / "logo.png")
(root / "logo" / "logo.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
(root / "justifications" / "just_1.pdf").write_bytes(b"%PDF-1.4 incapacidad")

D.Base.metadata.create_all(D.engine)
KEY = "Prueba123*"
hashed = get_password_hash(KEY)
with D.SessionLocal() as db:
    db.add_all([
        M.User(username="jefe", full_name="Jefe", role="admin", hashed_password=hashed, is_active=True),
        M.User(username="usuarios", full_name="Sin administrar", role="hr_admin", hashed_password=hashed, is_active=True, permissions=[]),
        M.User(username="nada", full_name="Sin permisos", role="viewer", hashed_password=hashed, is_active=True),
        M.User(username="mira", full_name="Mira", role="viewer", hashed_password=hashed, is_active=True, permissions=["schedules.view"]),
        M.User(username="asiste", full_name="Asistencia", role="viewer", hashed_password=hashed, is_active=True, permissions=["attendance.edit"]),
        M.User(username="retirado", full_name="Retirado", role="admin", hashed_password=hashed, is_active=False),
        M.DeviceConfig(name="Uno", ip_address="127.0.0.1", port=9, username="x", password="x", is_active=True)])
    db.commit()


def enter(username, password=KEY, base="http://testserver", **headers):
    web = TestClient(app, base_url=base, client=("192.168.4.50", 5000), raise_server_exceptions=False)
    r = web.post("/api/auth/login", json=dict(username=username, password=password), headers=headers)
    if r.status_code == 200:
        web.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    web.answer = r
    return web


def live(web, message=None):
    """Lo que recibe por el canal en tiempo real: None si no lo dejan entrar."""
    try:
        with web.websocket_connect("/ws") as socket:
            joined = len(ws.manager.active_connections)
            return joined
    except WebSocketDisconnect:
        return None


stranger = TestClient(app, raise_server_exceptions=False)
boss = enter("jefe")

print("── Sin iniciar sesión ──")
for path in ("/uploads/faces/123.jpg", "/uploads/thumbs/123.jpg", "/uploads/faces/123.jpg?v=1", "/uploads/justifications/just_1.pdf", "/uploads/no-existe.jpg", "/uploads/logo/../faces/123.jpg", "/uploads/logo%2f..%2ffaces%2f123.jpg"):
    r = stranger.get(path)
    ok(f"{path} no se entrega", r.status_code in (401, 404) and r.content in (b"", b'{"detail":"Not Found"}') and "immutable" not in r.headers.get("cache-control", ""), (r.status_code, r.content[:40]))
ok("no revela si una foto existe", stranger.get("/uploads/faces/123.jpg").status_code == stranger.get("/uploads/faces/999.jpg").status_code == 401)
ok("las marcas en vivo no se pueden escuchar", live(stranger) is None)
ok("la documentación técnica no es pública", all(stranger.get(p).status_code == 404 for p in ("/docs", "/redoc", "/openapi.json")))
OPEN = {"/api/auth/login", "/api/auth/logout", "/api/settings/public", "/api/settings/privacy", "/api/health"}
closed = [(m, path) for path, r in api_routes() if path.startswith("/api") and path not in OPEN for m in r.methods]
exposed = [(m, path) for m, path in closed if stranger.request(m, re.sub(r"\{[^}]+\}", "1", path)).status_code != 401]
ok("todo lo demás de /api exige iniciar sesión", not exposed and len(closed) > 120, (len(closed), exposed))
ok("el logo sí se ve al iniciar sesión, y pesa poco", stranger.get("/uploads/logo/logo.jpeg?v=1").status_code == 200 and len(stranger.get("/uploads/logo/logo.jpeg?v=1").content) < (root / "logo/logo.jpeg").stat().st_size / 10)
ok("el logo original se conserva", Image.open(root / "logo/logo.jpeg").size == (2200, 1800))
png = stranger.get("/uploads/logo/logo.png?v=1")
(root / "copia.png").write_bytes(png.content)
ok("un logo transparente sigue transparente", Image.open(root / "copia.png").mode == "RGBA")
svg = stranger.get("/uploads/logo/logo.svg")
ok("un logo SVG abierto aparte no puede ejecutar código", "sandbox" in svg.headers["content-security-policy"] and "script-src" not in svg.headers["content-security-policy"])

print("── Con sesión ──")
r = boss.get("/uploads/faces/123.jpg?v=1")
ok("las fotos se ven, solo en su navegador", r.status_code == 200 and "private" in r.headers["cache-control"] and boss.get("/uploads/thumbs/123.jpg").status_code == 200)
ok("recibe las marcas en vivo", live(boss) == 1)
ok("quien no puede ver personas no recibe las marcas", live(enter("nada")) == 0)
cookie = boss.answer.headers["set-cookie"]
ok("la cookie no la puede leer una página ni viaja desde otro sitio", "HttpOnly" in cookie and "samesite=strict" in cookie.lower() and "secure" not in cookie.lower(), cookie)
outside = enter("jefe", **{"X-Forwarded-Proto": "https"})
ok("por internet la cookie solo viaja cifrada", "secure" in outside.answer.headers["set-cookie"].lower())
files_token = boss.cookies[web_security.COOKIE]
ok("la cookie de fotos no sirve para los datos", stranger.get("/api/employees", headers={"Authorization": f"Bearer {files_token}"}).status_code == 401)
only_cookie = TestClient(app, cookies={web_security.COOKIE: files_token})
ok("ni para hacer cambios desde otra página", only_cookie.get("/api/employees").status_code == 401 and only_cookie.delete("/api/auth/users/3").status_code == 401)
ok("la sesión de datos no sirve como cookie", TestClient(app, cookies={web_security.COOKIE: boss.answer.json()["access_token"]}).get("/uploads/faces/123.jpg").status_code == 401)
old = create_access_token({"sub": "jefe"})
ok("una sesión del formato anterior pide entrar de nuevo", stranger.get("/api/auth/me", headers={"Authorization": f"Bearer {old}"}).status_code == 401)
expired = create_access_token({"sub": "jefe", "scope": "files"}, timedelta(seconds=-5))
ok("una cookie vencida no sirve", TestClient(app, cookies={web_security.COOKIE: expired}).get("/uploads/faces/123.jpg").status_code == 401)
leaving = enter("mira")
leaving.post("/api/auth/logout")
ok("al cerrar sesión ya no se ven las fotos", leaving.get("/uploads/faces/123.jpg").status_code == 401)
ok("los soportes médicos solo los ve quien maneja la asistencia", (enter("mira").get("/uploads/justifications/just_1.pdf").status_code, enter("asiste").get("/uploads/justifications/just_1.pdf").status_code) == (401, 200))

print("── Permisos ──")
nobody, viewer, keeper = enter("nada"), enter("mira"), enter("usuarios")
ok("sin permisos no se ve quién faltó ni quién marcó", [nobody.get(p).status_code for p in ("/api/dashboard/kpis/details?type=absent", "/api/dashboard/recent-events", "/api/device/logs", "/api/device/security")] == [403] * 4)
ok("pero sí los totales", nobody.get("/api/dashboard/kpis").status_code == nobody.get("/api/dashboard/weekly").status_code == 200)
ok("ver empleados y turnos no deja ver quién faltó; ver la asistencia sí", [who.get(p).status_code for who in (viewer, enter("asiste")) for p in ("/api/dashboard/kpis/details?type=absent", "/api/dashboard/recent-events")] == [403, 403, 200, 200])
users = {u["username"]: u["id"] for u in boss.get("/api/auth/users").json()}
account = lambda who, name, **data: who.put(f"/api/auth/users/{users[name]}", json=data)  # noqa: E731
ok("solo un administrador entra a las cuentas y a los roles", [keeper.get("/api/auth/roles").status_code, keeper.get("/api/auth/users").status_code, keeper.delete(f"/api/auth/users/{users['nada']}").status_code,
    keeper.post("/api/auth/users", json=dict(username="nuevo", password="Otra1234*", full_name="x")).status_code] == [403] * 4)
ok("nadie se da permisos ni rol a sí mismo", [account(keeper, "usuarios", **d).status_code for d in (dict(role="admin"), dict(permissions=["rules.edit"]), dict(is_active=True))] == [403] * 3)
ok("ni cambia a otra cuenta", [account(keeper, n, password="Otra1234*").status_code for n in ("jefe", "nada")] == [403] * 2)
ok("pero sí su propio nombre", account(keeper, "usuarios", full_name="Otro nombre").status_code == 200)
ok("un administrador no puede quitarse el rol ni suspenderse ni eliminarse: siempre queda uno", [account(boss, "jefe", role="viewer").status_code, account(boss, "jefe", is_active=False).status_code,
    boss.delete(f"/api/auth/users/{users['jefe']}").status_code] == [400] * 3 and boss.get("/api/auth/users").status_code == 200)
ok("un rol que no existe se rechaza", account(boss, "nada", role="dueño").status_code == 404)
made = boss.post("/api/auth/users", json=dict(username="nueva", password="Otra1234*", full_name="Cuenta Nueva", role="viewer", permissions=["leaves.view"])).json()
users["nueva"] = made["id"]
account(boss, "nueva", role="hr_admin", permissions=["attendance.edit"], is_active=False, password="Distinta1*")
account(boss, "nueva", role="hr_admin", is_active=False)
boss.delete(f"/api/auth/users/{made['id']}")
logs = [(l["action"], l["details"]) for l in boss.get("/api/audit?entity=User").json()["items"]][::-1]
ok("cada cambio de acceso queda en la auditoría, sin la contraseña", logs[-3:] == [
    ("CREATE", "Cuenta creada: Cuenta Nueva (nueva), Consulta, con Ver empleados, Ver novedades"),
    ("UPDATE", "Cuenta de Cuenta Nueva (nueva): rol de «Consulta» a «Talento Humano»; se le dio: Ver la asistencia, Pedir correcciones, Corregir y justificar la asistencia; se le quitó: Ver novedades; cuenta suspendida; contraseña cambiada"),
    ("DELETE", "Cuenta eliminada: Cuenta Nueva (nueva), Talento Humano")] and "1*" not in str(logs), logs)
ok("se ve el último ingreso de cada cuenta", {u["username"]: bool(u["last_login"]) for u in boss.get("/api/auth/users").json()}["retirado"] is False and all(u["last_login"] for u in boss.get("/api/auth/users").json() if u["username"] == "jefe"))

session = D.SessionLocal()
session.add(M.User(username="reglas", full_name="Reglas", role="hr_admin", hashed_password=session.query(M.User).filter_by(username="jefe").one().hashed_password, is_active=True, permissions=["rules.edit"]))
if not session.query(M.SystemConfig).first():
    session.add(M.SystemConfig(company_name="Prueba"))
session.commit()
session.close()
rules = enter("reglas")
ok("quien cambia reglas no descarga ni restaura copias, ni ve carpetas del servidor", [rules.get("/api/backup/export").status_code, rules.post("/api/backup/restore", files=dict(file=("a.zip", b"x"))).status_code,
    rules.get("/api/backup/browse-directories").status_code] == [403] * 3)
ok("ni borra historial, ni cambia el correo de los reportes", [rules.post("/api/settings/manual-cleanup").status_code, rules.post("/api/settings/test-email", json=dict(recipient="a@b.co")).status_code,
    rules.patch("/api/settings", json=dict(email_alerts_recipients="a@b.co")).status_code, rules.patch("/api/settings", json=dict(weekly_hours=40, cleanup_enabled=True)).status_code] == [403] * 4)
ok("pero sí las reglas", rules.patch("/api/settings", json=dict(weekly_hours=40)).status_code == 200 and rules.get("/api/settings").json()["weekly_hours"] == 40)
from backend.routers.settings import RULES  # noqa: E402
screen = open("frontend/js/system_settings.js", encoding="utf-8").read().split("fields: {")[1].split("\n  },")[0]
ok("se permite justo lo que guarda la pantalla de reglas", RULES == {"work_days", *re.findall(r"\['(\w+)',", screen)}, RULES ^ {"work_days", *re.findall(r"\['(\w+)',", screen)})
private = ("smtp_username", "email_alerts_recipients", "backup_dir", "cleanup_enabled")
ok("los datos técnicos solo los ve el administrador", not set(private) & set(rules.get("/api/settings").json()) and set(private) <= set(boss.get("/api/settings").json()))
ok("el servidor rechaza contraseñas débiles", boss.put(f"/api/auth/users/{users['nada']}", json=dict(password="12345678")).status_code == 400 and boss.post("/api/auth/users", json=dict(username="debil", password="a", full_name="x")).status_code == 400)

print("── Cambio de contraseña ──")
first, second = enter("mira"), enter("mira")
r = first.put(f"/api/auth/users/{users['mira']}", json=dict(password="Nueva123*"))
first.headers["Authorization"] = f"Bearer {r.headers.get('x-session-token')}"
ok("quien la cambia sigue adentro", first.get("/api/auth/me").status_code == 200 and first.get("/uploads/faces/123.jpg").status_code == 200)
ok("las otras sesiones se cierran, también para las fotos", second.get("/api/auth/me").status_code == 401 and second.get("/uploads/faces/123.jpg").status_code == 401)
ok("la contraseña anterior ya no sirve", enter("mira").answer.status_code == 401 and enter("mira", "Nueva123*").answer.status_code == 200)
fired = enter("asiste")
boss.put(f"/api/auth/users/{users['asiste']}", json=dict(is_active=False))
ok("al desactivar una cuenta se corta todo de inmediato", fired.get("/api/auth/me").status_code == 401 and fired.get("/uploads/faces/123.jpg").status_code == 401 and live(fired) is None)
ok("una cuenta desactivada no puede entrar", enter("retirado").answer.status_code == 401)
ws.RECHECK_SECONDS = 0.2
waiting = enter("nada")
try:
    with waiting.websocket_connect("/ws") as socket:
        boss.put(f"/api/auth/users/{users['nada']}", json=dict(is_active=False))
        socket.receive_text()
    closed = False
except WebSocketDisconnect:
    closed = True
ok("y se cierran sus marcas en vivo aunque tenga la pantalla abierta", closed)

print("── Intentos de contraseña ──")
guard = web_security.login_guard
guard._failures.clear()
codes = [enter("jefe", "mala").answer.status_code for _ in range(5)]
blocked = enter("jefe").answer
ok("tras 5 fallos hay que esperar, aun con la correcta", codes == [401] * 5 and blocked.status_code == 429 and "Espera 15 minutos" in blocked.json()["detail"] and int(blocked.headers["retry-after"]) > 800, (codes, blocked.text))
ok("otra persona desde el mismo equipo sí entra", enter("usuarios").answer.status_code == 200)
tunnel = lambda ip, name="jefe", key=KEY: TestClient(app, client=("172.17.0.2", 1)).post("/api/auth/login", json=dict(username=name, password=key), headers={"CF-Connecting-IP": ip}).status_code  # noqa: E731
ok("la misma persona desde otro lugar también", tunnel("200.1.1.1") == 200)
for _ in range(5):
    tunnel("200.9.9.9", key="mala")
ok("por internet se bloquea a quien falla, no a todos los que entran por el túnel", (tunnel("200.9.9.9"), tunnel("200.1.1.1")) == (429, 200))
fake = lambda ip: TestClient(app, client=("192.168.4.77", 1)).post("/api/auth/login", json=dict(username="jefe", password="mala"), headers={"CF-Connecting-IP": ip}).status_code  # noqa: E731
ok("en la red local no se puede fingir otra dirección", [fake(f"9.9.9.{i}") for i in range(6)][-1] == 429)
codes = [tunnel("200.5.5.5", f"persona{i}", "mala") for i in range(31)]
ok("probar muchos usuarios desde un lugar también se bloquea", codes[29] == 401 and codes[30] == 429)
guard._failures = {k: [t - guard.WINDOW for t in v] for k, v in guard._failures.items()}
ok("al pasar el tiempo puede volver a entrar", enter("jefe").answer.status_code == 200)
start = time.perf_counter(); enter("jefe", "mala"); known = time.perf_counter() - start
start = time.perf_counter(); enter("noexiste", "mala"); unknown = time.perf_counter() - start
ok("la demora no revela qué usuarios existen", unknown > known / 2, (known, unknown))

print("── Instalación nueva ──")
config.INITIAL_PASSWORD_FILE = Path(folder.name) / "clave_inicial.txt"
D._seed_initial_data()
with D.SessionLocal() as db:
    ok("con usuarios ya creados no aparece la cuenta inicial", not db.query(M.User).filter_by(username="admin").first() and not config.INITIAL_PASSWORD_FILE.exists())
    kept = [{c.name: getattr(u, c.name) for c in M.User.__table__.columns} for u in db.query(M.User)]
    db.query(M.User).delete()
    db.commit()
D._seed_initial_data()
first = config.INITIAL_PASSWORD_FILE.read_text().strip()
ok("la contraseña inicial solo la lee el dueño del servidor", config.INITIAL_PASSWORD_FILE.stat().st_mode & 0o777 == 0o600)
entered = enter("admin", first).answer
ok("sirve para entrar y obliga a cambiarla", entered.status_code == 200 and entered.json()["user"]["force_password_change"] is True, entered.text)
ok("la contraseña que estaba publicada no entra", enter("admin", "admin123").answer.status_code == 401)
with D.SessionLocal() as db:
    db.query(M.User).delete()
    db.add_all([M.User(**row) for row in kept])
    db.commit()

print("── Cabeceras ──")
page = stranger.get("/panel").headers
ok("la página no carga código de otros sitios ni se muestra dentro de otra", "default-src 'self'" in page["content-security-policy"] and "frame-ancestors 'self'" in page["content-security-policy"] and page["x-frame-options"] == "SAMEORIGIN" and page["x-content-type-options"] == "nosniff")
ok("por internet exige conexión cifrada; en la red local no la fuerza", "strict-transport-security" not in page and "strict-transport-security" in stranger.get("/panel", headers={"X-Forwarded-Proto": "https"}).headers)
ok("otra página web no puede leer las respuestas", "access-control-allow-origin" not in stranger.get("/api/health", headers={"Origin": "https://otra.example"}).headers)

print(f"\n{'Todo bien' if not simulator.failures else f'{simulator.failures} fallas'}")
sys.exit(bool(simulator.failures))
