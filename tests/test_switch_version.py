"""Cambio de versión: la nueva queda en uso si responde y, si no, vuelve la anterior con su entorno y su configuración.

Usa una carpeta temporal y órdenes simuladas del servidor. Uso: venv/bin/python tests/test_switch_version.py
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
base = Path(tempfile.mkdtemp())
app, tools, unit = base / "app", base / "bin", base / "asistencia.service"
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
failures = 0


def ok(name, condition, detail=""):
    global failures
    failures += not condition
    print(("ok    " if condition else "FALLA ") + name, "" if condition else detail)


def git(*args):
    return subprocess.run(["git", "-C", app, "-c", "user.name=p", "-c", "user.email=p@example.com", *args], check=True, capture_output=True, text=True).stdout.strip()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def version(name, works=True):
    write(app / "server.py", f"""import http.server, sys
{'' if works else 'sys.exit("versión dañada")'}
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(("{name} " + sys.argv[1]).encode())
    def log_message(self, *a): pass
http.server.HTTPServer.allow_reuse_address = True
http.server.HTTPServer(("127.0.0.1", {port}), H).serve_forever()
""")
    write(app / "asistencia.service", f"# {name}\nExecStart={app}/venv/bin/python -m uvicorn x\n")
    git("add", "server.py", "asistencia.service", ".gitignore")
    git("commit", "-qm", name)
    git("branch", "-f", name)


def environment(path):
    (path / "bin").mkdir(parents=True)
    (path / "bin" / "python").symlink_to(sys.executable)
    (path / "nombre").write_text(path.name)


write(tools / "id", "#!/bin/sh\necho 0\n")
write(tools / "sudo", '#!/bin/sh\nshift 2\nexec "$@"\n')
write(tools / "journalctl", "#!/bin/sh\necho registro\n")
write(tools / "systemctl", f"""#!/bin/sh
case $1 in
  stop) [ -f {base}/pid ] && kill $(cat {base}/pid) 2>/dev/null; rm -f {base}/pid; sleep 0.3;;
  start) cd {app}; venv/bin/python server.py "$(cat venv/nombre)" >/dev/null 2>&1 & echo $! > {base}/pid;;
esac
""")
app.mkdir()
git("init", "-q", "-b", "principal")
(app / ".gitignore").write_text("venv\nvenvs/\n")
version("uno")
version("dos")
version("rota", works=False)
git("reset", "-q", "--hard", "uno")
environment(app / "venv")
environment(app / "venvs" / "nuevo")
unit.write_text(f"# instalada\nExecStart={app}/venv/bin/uvicorn backend.main:app\n")
variables = {**os.environ, "PATH": f"{tools}:{os.environ['PATH']}", "SWITCH_DIR": str(app), "SWITCH_URL": f"http://127.0.0.1:{port}", "SWITCH_UNIT": str(unit), "SWITCH_WAIT": "4"}


def switch(ref, name="nuevo"):
    return subprocess.run(["bash", ROOT / "scripts" / "switch_version.sh", ref, name], env=variables, capture_output=True, text=True, timeout=60)


def answer():
    try:
        return urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3).read().decode()
    except OSError as e:
        return str(e)


try:
    subprocess.run([tools / "systemctl", "start"], check=True)
    time.sleep(1)
    ok("empieza la versión uno con su entorno", answer() == "uno venv", answer())
    done = switch("rota")
    ok("si la nueva no responde, vuelve la anterior con su entorno", done.returncode == 1 and answer() == "uno venv" and (app / "venv").resolve() == app / "venvs" / "anterior" and git("rev-parse", "HEAD") == git("rev-parse", "uno"), (done.stdout, done.stderr, answer()))
    ok("y la configuración anterior, aunque su carpeta se haya movido", "# instalada" in unit.read_text() and "venv/bin/python -m uvicorn backend.main:app" in unit.read_text(), unit.read_text())
    done = switch("dos")
    ok("la que responde queda en uso con el entorno nuevo", done.returncode == 0 and answer() == "dos nuevo" and "# dos" in unit.read_text(), (done.stdout, done.stderr, answer()))
    ok("el entorno anterior se conserva", (app / "venvs" / "anterior" / "nombre").exists())
    done = switch("rota")
    ok("también vuelve cuando ya se usaba un enlace", done.returncode == 1 and answer() == "dos nuevo", (done.stdout, done.stderr, answer()))
    (app / "server.py").write_text("cambio sin guardar")
    refused = [switch("dos"), switch("dos", "no-existe"), switch("no-existe")]
    git("checkout", "-q", "server.py")
    refused.append(switch("uno"))
    ok("sin una versión o un entorno válidos, o con cambios sueltos, no toca nada", all(r.returncode == 1 for r in refused) and answer() == "dos nuevo", [r.stdout for r in refused])
finally:
    subprocess.run([tools / "systemctl", "stop"])
    shutil.rmtree(base, ignore_errors=True)
print(f"FALLAS: {failures}")
sys.exit(bool(failures))
