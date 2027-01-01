"""Copias de seguridad: crear, restaurar todo o nada, copias antiguas, archivos ajenos, aviso de fallas y hora del servidor.

Usa un PostgreSQL temporal. Uso: venv/bin/python tests/test_backup.py
"""
import io
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import temp_postgres  # noqa: E402

temp = temp_postgres.start()
folder = tempfile.TemporaryDirectory()
os.chdir(folder.name)  # las copias toman «uploads» de la carpeta actual
Path("uploads/faces").mkdir(parents=True)
Path("uploads/faces/1.jpg").write_bytes(b"foto original")

import logging  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import inspect, text  # noqa: E402

import backend.config as config  # noqa: E402

config.INITIAL_PASSWORD_FILE = Path(folder.name) / "clave.txt"
from backend import database as D, models as M  # noqa: E402
from backend.auth import get_current_user  # noqa: E402
from backend.main import app  # noqa: E402
from backend.routers import backup as routes  # noqa: E402
from backend.services import backup_service as B, email, hikvision, scheduler as S  # noqa: E402

assert D.engine.url.port == int(temp["DB_PORT"]), "La prueba no usa el servidor temporal"
logging.disable(logging.CRITICAL)
failures = 0


def ok(name, condition, detail=""):
    global failures
    failures += not condition
    print(("ok    " if condition else "FALLA ") + name, "" if condition else detail)


tasks = []
routes.stop_scheduler, routes.start_scheduler = lambda: tasks.append("pausa"), lambda: tasks.append("sigue")
D.init_db()
D.update_schema()
with D.SessionLocal() as db:
    boss = db.query(M.User).one()
    db.query(M.SystemConfig).one().backup_dir = str(Path(folder.name) / "copias")
    db.add(M.Employee(id=1, employee_code="1", first_name="Ana", last_name="Prueba"))
    db.commit()
    db.refresh(boss)
    db.expunge(boss)
app.dependency_overrides[get_current_user] = lambda: boss
web = TestClient(app)
names = lambda: [n for (n,) in D.engine.connect().execution_options(isolation_level="AUTOCOMMIT").execute(text("select first_name from employees order by id"))]  # noqa: E731


def rename(name):
    with D.engine.begin() as c:
        c.execute(text("update employees set first_name = :n"), dict(n=name))
    Path("uploads/faces/1.jpg").write_bytes(name.encode())


def restore(content, filename="copia.zip"):
    D.engine.dispose()
    return web.post("/api/backup/restore", files=dict(file=(filename, content)))


print("── Restaurar ──")
copy = Path(B.create_backup_zip("copias"))
ok("la copia no deja archivos sueltos", sorted(os.listdir("copias")) == [copy.name])
rename("Cambiada")
answer = restore(copy.read_bytes())
ok("vuelven los datos y las fotos de la copia", answer.status_code == 200 and names() == ["Ana"] and Path("uploads/faces/1.jpg").read_bytes() == b"foto original", answer.text)
ok("las tareas automáticas se detienen y se reanudan", tasks == ["pausa", "sigue"], tasks)
before = list(Path("copias").glob("antes_restaurar_*.zip"))
ok("antes se guarda una copia de lo que había", len(before) == 1)
with D.SessionLocal() as db:
    ok("queda en la auditoría", db.query(M.AuditLog).filter_by(action="RESTORE", user_id=boss.id).count() == 1)
answer = restore(before[0].read_bytes())
ok("con esa copia se puede deshacer", answer.status_code == 200 and names() == ["Cambiada"], answer.text)
ok("no quedan archivos temporales", not list(Path("copias").glob("restaurar_*")) and not list(Path("copias").glob("*.sql")))

print("── Todo o nada ──")
data, _ = B.unpack_backup(copy, tempfile.mkdtemp(dir=folder.name))
broken = Path(data).read_text() + "\nINSERT INTO public.tabla_que_no_existe VALUES (1);\n"
answer = restore(broken.encode(), "rota.sql")
ok("si la copia falla al final, los datos quedan como estaban", answer.status_code == 500 and "tabla_que_no_existe" in answer.text and names() == ["Cambiada"], answer.text)
ok("y las tareas automáticas siguen", tasks[-1] == "sigue")
count = len(list(Path("copias").glob("antes_*")))
bad = io.BytesIO()
with zipfile.ZipFile(bad, "w") as z:
    z.writestr("otro.txt", "hola")
answers = [restore(b"cualquier cosa"), restore(bad.getvalue()), restore(copy.read_bytes()[:5000]), restore(b"-- PostgreSQL database dump\nCREATE TABLE public.otra (id int);")]
ok("un archivo ajeno o dañado se rechaza sin tocar nada", [a.status_code for a in answers] == [400] * 4 and names() == ["Cambiada"] and len(list(Path("copias").glob("antes_*"))) == count, [a.text for a in answers])
routes._restoring.acquire()
ok("no se restauran dos a la vez", restore(copy.read_bytes()).status_code == 409)
routes._restoring.release()

print("── Copia de una versión anterior ──")
with D.engine.begin() as c:
    c.execute(text("drop table shift_confirmations, reference_shifts"))
    c.execute(text("alter table system_config drop column night_start"))
    c.execute(text("alter table employees drop column inactive_since"))
old = Path(B.create_backup_zip("copias", "antigua")).read_bytes()
D.update_schema()
answer = restore(old)
found = inspect(D.engine)
lost = [f"{t.name}.{c.name}" for t in D.Base.metadata.sorted_tables for c in t.columns if not found.has_table(t.name) or c.name not in {x["name"] for x in found.get_columns(t.name)}]
ok("queda con todas las tablas y columnas de esta versión", answer.status_code == 200 and not lost, (answer.text, lost))

print("── Aviso de fallas ──")
sent = []
email.send_smtp_email = lambda cfg, subject, html, to, *a: sent.append((subject, html, to))
working = B.create_backup_zip


def fail(*_):
    raise OSError(24, "Too many open files")


B.create_backup_zip = fail
S.auto_backup_job()
ok("sin destinatarios no falla ni envía", sent == [])
with D.SessionLocal() as db:
    db.query(M.SystemConfig).one().email_alerts_recipients = "a@example.com, b@example.com"
    db.commit()
S.auto_backup_job()
ok("si no se pudo crear la copia, se avisa por correo", len(sent) == 1 and "Too many open files" in sent[0][1] and sent[0][2] == ["a@example.com", "b@example.com"], sent)
B.create_backup_zip, config.BACKUP_REMOTE, B.upload_backup_to_remote = working, "externa:copias", fail
S.auto_backup_job()
ok("si no se pudo guardar fuera del servidor, también", len(sent) == 2 and "fuera de él" in sent[1][1], sent)
B.upload_backup_to_remote = lambda *a: None
S.auto_backup_job()
ok("si todo sale bien no se envía nada", len(sent) == 2)

print("── Hora del servidor ──")
client = hikvision.HikvisionClient("127.0.0.1", 9, "x", "x")
client.clock_drift, puts = lambda: 400.0, []
client.session.put = lambda *a, **k: puts.append(a) or fail()
hikvision.server_clock_ok = lambda: False
try:
    client.sync_time()
    message = ""
except Exception as e:
    message = str(e)
ok("sin hora confirmada no se cambia la de la terminal", "no ha confirmado su propia hora" in message and not puts, message)
client.clock_drift = lambda: 3.0
ok("si la terminal ya está en hora no hay nada que cambiar", client.sync_time()["status"] == "success")

D.engine.dispose()
print(f"\n{'Todo bien' if not failures else f'{failures} fallas'}")
sys.exit(bool(failures))
