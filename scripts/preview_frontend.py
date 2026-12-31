#!/usr/bin/env python
"""
Vista previa del frontend sin tocar producción.

Sirve los archivos de frontend/ de ESTA copia del proyecto y responde el API de dos formas:

  python scripts/preview_frontend.py            Consulta el sistema real, SOLO LECTURA:
                                                se reenvían los GET y el login; todo lo
                                                que modifique datos responde 403.
  python scripts/preview_frontend.py --mock     Datos ficticios; nunca contacta al sistema real.

No arranca el backend a propósito: un segundo backend iniciaría otro scheduler contra la
misma base de datos y el mismo biométrico.
"""
import argparse
import json
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"

# Mismas rutas que backend/main.py
PAGES = {
    "/": "index.html",
    "/app": "app.html",
    "/manifest.json": "manifest.json",
    "/sw.js": "sw.js",
    "/favicon.svg": "favicon.svg",
    "/static/favicon.svg": "favicon.svg",
}
MOUNTS = {"/static/": FRONTEND / "css", "/js/": FRONTEND / "js"}

# GET que no son de solo lectura: activan la cámara del equipo, generan un respaldo
# o dejan un registro en la auditoría
BLOCKED_GET = ("/api/employees/device-capture", "/api/backup/export", "/api/audit/export")
# GET /api/holidays crea los festivos de un año que aún no los tiene; estos ya existen
HOLIDAY_YEARS = ("2026", "2027")

mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("application/javascript", ".js")


class Handler(BaseHTTPRequestHandler):
    mock = False
    upstream = "http://127.0.0.1:8000"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def reply(self, status, body, ctype="application/json; charset=utf-8", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def reply_json(self, status, data):
        self.reply(status, json.dumps(data, ensure_ascii=False).encode())

    def serve_file(self, base, relative):
        path = (base / relative).resolve()
        if base.resolve() not in path.parents or not path.is_file():
            return self.reply_json(404, {"detail": "Not Found"})
        self.reply(200, path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream")

    def forward(self, body=None):
        import requests
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() in ("authorization", "content-type", "accept")}
        try:
            r = requests.request(self.command, self.upstream + self.path, headers=headers,
                                 data=body, timeout=120, allow_redirects=False)
        except requests.RequestException as e:
            return self.reply_json(502, {"detail": f"El sistema real no responde: {e.__class__.__name__}"})
        extra = {k: v for k, v in r.headers.items() if k.lower() == "content-disposition"}
        self.reply(r.status_code, r.content, r.headers.get("content-type", "application/json"), extra)

    def do_GET(self):
        url = urlsplit(self.path)
        path = unquote(url.path)
        if path in PAGES:
            return self.serve_file(FRONTEND, PAGES[path])
        for prefix, base in MOUNTS.items():
            if path.startswith(prefix):
                return self.serve_file(base, path[len(prefix):])
        if path == "/ws":
            return self.reply_json(404, {"detail": "Sin tiempo real en la vista previa"})
        if self.mock:
            import preview_mock
            data = preview_mock.get(path, {k: v[-1] for k, v in parse_qs(url.query).items()})
            return self.reply_json(404 if data is None else 200, data if data is not None else {"detail": "Sin dato ficticio"})
        if path.rstrip("/") in BLOCKED_GET:
            return self.reply_json(403, {"detail": "Vista previa: esta acción está desactivada"})
        if path.rstrip("/") == "/api/holidays" and parse_qs(url.query).get("year") not in [[y] for y in HOLIDAY_YEARS]:
            return self.reply_json(200, [])
        if path.startswith(("/api/", "/uploads/")):
            return self.forward()
        self.reply_json(404, {"detail": "Not Found"})

    def write_request(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.mock:
            import preview_mock
            return self.reply_json(200, preview_mock.write(self.command, urlsplit(self.path).path, body))
        if self.command == "POST" and self.path == "/api/auth/login":
            return self.forward(body)
        self.reply_json(403, {"detail": "Vista previa de solo lectura: no se guardó ningún cambio"})

    do_POST = do_PUT = do_PATCH = do_DELETE = write_request


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=8001)
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--mock", action="store_true", help="usar datos ficticios")
    args = p.parse_args()
    Handler.mock = args.mock
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    print(f"Vista previa en http://{args.host}:{args.port} ({'datos ficticios' if args.mock else 'solo lectura'})", flush=True)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
