"""Nombre, versión, derechos y aviso de privacidad: qué se ve sin entrar, quién lo cambia y cuándo se publica."""
from datetime import date

from simulator import D, M, app, finish, ok, real_engine  # siempre primero: cambia la base por una temporal
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.auth import get_password_hash
from backend.config import APP_SINCE, APP_VERSION
from backend.permissions import ROLES
from migrations.migration_legal_info import run_migration

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
db.add(M.SystemConfig(company_name="Clínica de prueba"))
for name, role, permissions in (("admin", "admin", []), ("reglas", "viewer", ["rules.edit"])):
    db.add(M.User(username=name, full_name=name, role=role, hashed_password=get_password_hash("Clave123*"), is_active=True, permissions=permissions))
db.commit()


def enter(name):
    web = TestClient(app, raise_server_exceptions=False)
    web.headers["Authorization"] = f"Bearer {web.post('/api/auth/login', json=dict(username=name, password='Clave123*')).json()['access_token']}"
    return web


out, boss, other = TestClient(app, raise_server_exceptions=False), enter("admin"), enter("reglas")
public = lambda: out.get("/api/settings/public").json()  # noqa: E731
save = lambda **data: boss.patch("/api/settings", json=data)  # noqa: E731
year = date.today().year
years = str(year) if year <= APP_SINCE else f"{APP_SINCE}–{year}"

ok("el nombre de fábrica es el del sistema", public()["system_name"] == "ValeryTurnos")
ok("sin titular, los derechos van con el nombre del sistema", public()["copyright"] == f"© {years} ValeryTurnos. Todos los derechos reservados.", public())
ok("sin entrar no se dice la versión ni la terminal", APP_VERSION not in out.get("/api/settings/public").text + out.get("/").text and out.get("/api/health").json() == dict(status="ok") and "DS-K1T" not in out.get("/").text + out.get("/manifest.json").text)
about = boss.get("/api/settings/about").json()
ok("«Acerca de» la dice con la sesión iniciada", (about["name"], about["version"]) == ("ValeryTurnos", APP_VERSION) and other.get("/api/settings/about").status_code == 200 and out.get("/api/settings/about").status_code == 401)
ok("con los componentes, su versión y su licencia", all(c["license"] for c in about["components"]) and [c["name"] for c in about["components"] if not c["version"]] == ["IBM Plex"], about["components"])
ok("el aviso no se ve mientras no se publique", out.get("/api/settings/privacy").status_code == 404 and not public()["has_privacy"] and out.get("/privacidad").status_code == 200)
ok("no se publica sin responsable ni contacto", save(privacy_published=True).status_code == 400 and save(privacy_published=True, legal_name="Clínica SAS").status_code == 400 and not public()["has_privacy"])
ok("guardar los datos no lo publica", save(legal_name="  Clínica   SAS ", privacy_contact="datos@example.com", rights_holder="Autora", support_contact="300 000 0000").status_code == 200 and not public()["has_privacy"])
ok("el pie muestra titular y soporte", public()["copyright"] == f"© {years} Autora. Todos los derechos reservados." and public()["support_contact"] == "300 000 0000")
save(rights_holder="Autora S.A.S.")
ok("sin dos puntos seguidos", public()["copyright"] == f"© {years} Autora S.A.S. Todos los derechos reservados.")
ok("un enlace que no es web se rechaza", [save(privacy_policy_url=u).status_code for u in ("javascript:alert(1)", "clinica.example", "https://example.com/politica")] == [400, 400, 200])
ok("se publica cuando un administrador lo marca", save(privacy_published=True, tax_id="900").status_code == 200 and public()["has_privacy"])
found = out.get("/api/settings/privacy").json()
ok("y lo lee cualquiera, con su fecha", found == dict(legal_name="Clínica SAS", tax_id="900", privacy_contact="datos@example.com", privacy_policy_url="https://example.com/politica", system_name="ValeryTurnos", since=date.today().isoformat()), found)
ok("publicado, no se puede dejar sin contacto", save(privacy_contact="").status_code == 400 and out.get("/api/settings/privacy").json() == found)
config = db.query(M.SystemConfig).one()
config.privacy_since = date(2026, 1, 1)
db.commit()
save(support_contact="otro")
same = out.get("/api/settings/privacy").json()["since"]
save(legal_name="Clínica Nueva SAS")
ok("la fecha cambia solo si cambia el aviso", (same, out.get("/api/settings/privacy").json()["since"]) == ("2026-01-01", date.today().isoformat()))
ok("quien solo cambia reglas no puede tocarlo", other.patch("/api/settings", json=dict(rights_holder="Mío")).status_code == 403 and other.patch("/api/settings", json=dict(privacy_published=False)).status_code == 403 and other.patch("/api/settings", json=dict(time_format="12h")).status_code == 200)
ok("cada cambio queda en la auditoría con el responsable", any("Clínica Nueva SAS" in (x.details or "") and "publicado" in x.details for x in db.query(M.AuditLog)))
ok("se puede retirar", save(privacy_published=False).status_code == 200 and out.get("/api/settings/privacy").status_code == 404)

for before, after in (("Control de Asistencia", "ValeryTurnos"), ("Mi clínica", "Mi clínica")):
    old = real_engine("sqlite://")
    with old.begin() as conn:
        conn.execute(text("CREATE TABLE system_config (id INTEGER PRIMARY KEY, system_name TEXT)"))
        conn.execute(text("INSERT INTO system_config VALUES (1, :n)"), dict(n=before))
    first, again = run_migration(old), run_migration(old)
    with old.begin() as conn:
        name, shown = conn.execute(text("SELECT system_name, privacy_published FROM system_config")).one()
        conn.execute(text("UPDATE system_config SET system_name = 'Control de Asistencia'"))
    run_migration(old)
    ok(f"al actualizar, «{before}» queda «{after}», una sola vez", first and not again and name == after and not shown and old.connect().execute(text("SELECT system_name FROM system_config")).scalar() == "Control de Asistencia")

finish()
