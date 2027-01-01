"""Conexión de las copias con Google Drive: con un Google simulado y una carpeta en lugar de Drive. Uso: venv/bin/python tests/test_setup_drive.py"""
import contextlib
import io
import json
import re
import sys
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import setup_drive as G  # noqa: E402

base = Path(tempfile.mkdtemp())
G.ENV, G.BACKUPS, G.CONFIG = base / ".env", base / "backups", base / "conf" / "rclone.conf"
cloud = base / "nube"
G.BACKUPS.mkdir()
cloud.mkdir()
content = b"PK datos de personas " * 5000
(G.BACKUPS / "backup_full_20270101_040000.zip").write_bytes(content)
(G.BACKUPS / "antes_de_algo.zip").write_bytes(b"no")
G.ENV.write_text("DB_NAME=x\nSECRET_KEY=abc=def\n")
G.drive_settings = lambda client, secret, token: dict(type="alias", remote=str(cloud))  # una carpeta hace de Drive
failures, asked, reply = 0, [], {}


def ok(name, condition, detail=""):
    global failures
    failures += not condition
    print(("ok    " if condition else "FALLA ") + name, "" if condition else detail)


class Google(BaseHTTPRequestHandler):
    def do_POST(self):
        asked.append(dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode())))
        good = asked[-1]["code"] == "4/bueno"
        self.send_response(200 if good else 400)
        self.end_headers()
        self.wfile.write(json.dumps(reply if good else {"error": "invalid_grant"}).encode())

    def log_message(self, *a):
        pass


server = HTTPServer(("127.0.0.1", 0), Google)
threading.Thread(target=server.serve_forever, daemon=True).start()
G.TOKEN = f"http://127.0.0.1:{server.server_port}/"
reply.update(access_token="a", refresh_token="r", expires_in=3600, scope=G.SCOPE)


def run(code="4/bueno", recover=None, client="1-a.apps.googleusercontent.com", state=None):
    """Hace el recorrido completo como una persona. Devuelve lo que se ve y el problema, si hubo."""
    screen = io.StringIO()

    def ask(text):
        seen = screen.getvalue()
        if "ID de cliente" in text:
            return f" {client} "
        if "Secreto" in text:
            return "secreto"
        if "Pégala" in text:
            sent = urllib.parse.parse_qs(urllib.parse.urlsplit(re.search(r"https://accounts\S+", seen)[0]).query)
            return f"http://127.0.0.1:53682/?state={state or sent['state'][0]}&code={urllib.parse.quote(code)}&scope=x"
        if "recuperación de las copias" in text:
            return recover.lower()
        return re.search(r"(?:\w{5}-){5}(\w{5})", seen)[1]
    with contextlib.redirect_stdout(screen):
        try:
            G.connect(ask, recover is not None)
        except G.Problem as e:
            return screen.getvalue(), str(e)
    return screen.getvalue(), None


before = G.ENV.read_text()
for name, options in (("un ID de cliente equivocado", dict(client="hola")), ("un permiso vencido", dict(code="4/malo")), ("la dirección de otro intento", dict(state="otro"))):
    ok(f"{name} avisa y no cambia nada", run(**options)[1] and G.ENV.read_text() == before and not G.CONFIG.exists() and not list(cloud.rglob("*.*")))
reply["scope"] = "otro"
ok("avisa si no se marcó el permiso de archivos", "casilla" in (run()[1] or ""))
reply["scope"] = G.SCOPE

screen, problem = run()
key = re.search(r"(?:\w{5}-){5}\w{5}", screen)[0]
stored = [p for p in cloud.rglob("*") if p.is_file()]
ok("conecta y sube solo la última copia", problem is None and [p.name for p in stored] == ["backup_full_20270101_040000.zip.bin"], (problem, stored))
ok("en Drive queda cifrada", b"personas" not in stored[0].read_bytes() and stored[0].parent.name == G.FOLDER)
ok("pide permiso solo para sus propios archivos", "drive.file" in urllib.parse.unquote(screen) and "auth/drive&" not in urllib.parse.unquote(screen))
ok("el permiso se pide con comprobación (PKCE)", asked[-1]["code_verifier"] and "code_challenge_method=S256" in screen)
ok("el sistema queda usándola y lo demás del .env sigue igual", G.ENV.read_text() == before + "BACKUP_REMOTE=copias_asistencia:\n")
ok("solo el dueño lee la configuración, y la clave no está a la vista", all(p.stat().st_mode & 0o077 == 0 for p in (G.CONFIG, G.ENV)) and key not in G.CONFIG.read_text())

settings = G.read_config()[G.LOCKED]["password"]
again, problem = run()
ok("autorizar otra vez conserva la clave", problem is None and G.read_config()[G.LOCKED]["password"] == settings and "Clave de recuperación" not in again and G.ENV.read_text().count("BACKUP_REMOTE") == 1, problem)
reply["refresh_token_expires_in"] = 604799
ok("avisa si el permiso vence en pocos días", "ATENCIÓN" in run()[0] and "ATENCIÓN" not in again)

G.CONFIG.unlink()
wrong = run(recover=G.new_key())
ok("en otro servidor, una clave equivocada no sirve ni cambia las copias", wrong[1] and not G.CONFIG.exists() and len([p for p in cloud.rglob("*") if p.is_file()]) == 1, wrong[1])
ok("en otro servidor, la clave guardada abre las copias", run(recover=key)[1] is None and G.CONFIG.exists())

print(f"\n{'Todo bien' if not failures else f'{failures} fallas'}")
sys.exit(bool(failures))
