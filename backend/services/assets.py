"""Entrega de las pantallas: pocos archivos, comprimidos y guardados en el navegador.

Al arrancar se unen los archivos de código y de estilos que listan app.html e index.html. El nombre del
resultado depende de su contenido, así que el navegador puede guardarlo un año: si algo cambia, cambia el nombre.
Las pantallas quedan fijas hasta el siguiente reinicio, igual que el servidor.
"""
import gzip
import hashlib
import logging
import os
import re
import tempfile
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.middleware.gzip import GZipMiddleware, GZipResponder
from starlette.responses import Response
from starlette.requests import HTTPConnection
from starlette.staticfiles import StaticFiles

from backend.services.web_security import SVG_POLICY, user_from_cookie

logger = logging.getLogger(__name__)

FOREVER = "max-age=31536000, immutable"
NEVER = "no-store, no-cache, must-revalidate, max-age=0"
TEXT = ("application/json", "application/javascript", "text/", "image/svg+xml")
THUMB_SIZE = 128
LOGO_SIZE = 320  # el original se conserva para los reportes en PDF

SCRIPT = re.compile(r'[ \t]*<script src="(/js/[^"?]+)(?:\?[^"]*)?"></script>\n?')
STYLE = re.compile(r'[ \t]*<link rel="stylesheet" href="(/static/[^"?]+)(?:\?[^"]*)?" />\n?')
IMPORT = re.compile(r"""@import url\(['"]([^'"?]+)(?:\?[^'"]*)?['"]\);""")
FONT = re.compile(r"""url\(['"]?(fonts/[^'")?]+)['"]?\)""")


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]


class Bundle:
    """Páginas y archivos unidos, en memoria."""

    def __init__(self, frontend: Path):
        self.frontend = frontend
        self.files = {}  # dirección -> (contenido, comprimido, tipo)
        self.pages = {name: self._page(name) for name in ("index.html", "app.html")}
        # sw.js guarda estos archivos para abrir sin conexión; su contenido cambia con cada versión
        worker = (frontend / "sw.js").read_text(encoding="utf-8")
        listed = ", ".join(f"'{url}'" for url in self.files)
        worker = worker.replace("const FILES = [];", f"const FILES = [{listed}];")
        self.worker = worker.replace("asistencia-pwa-dev", f"asistencia-pwa-{_digest(worker.encode())}").encode()

    def _source(self, url: str) -> Path:
        folder, path = ("css", url.removeprefix("/static/")) if url.startswith("/static/") else ("js", url.removeprefix("/js/"))
        return self.frontend / folder / path

    def _add(self, name: str, text: str, kind: str, media_type: str) -> str:
        data = text.encode()
        url = f"/assets/{name}.{_digest(data)}.{kind}"
        self.files[url] = (data, gzip.compress(data, 9, mtime=0), media_type)
        return url

    def _css(self, path: Path) -> str:
        text = IMPORT.sub(lambda m: self._css(path.parent / m[1]), path.read_text(encoding="utf-8"))

        def font(m):
            file = path.parent / m[1]
            return f"url('/static/{file.relative_to(self.frontend / 'css').as_posix()}?v={_digest(file.read_bytes())}')"
        return FONT.sub(font, text)

    def _page(self, name: str) -> bytes:
        html = (self.frontend / name).read_text(encoding="utf-8")
        stem = name.split(".")[0]
        head, body = html.split("</head>", 1)

        styles = STYLE.findall(head)
        css = "\n".join(self._css(self._source(url)) for url in styles)
        scripts = SCRIPT.findall(body)
        js = "\n;\n".join(self._source(url).read_text(encoding="utf-8") for url in scripts)

        # El tema va dentro de la página: tiene que pintar antes que nada, sin esperar otra descarga
        def inline(m):
            code = self._source(m[1]).read_text(encoding="utf-8")
            if "</script" in code:
                raise ValueError(f"{m[1]} no se puede incluir en la página")
            return f"  <script>\n{code}</script>\n"
        head = SCRIPT.sub(inline, STYLE.sub("", head))

        tags = ""
        text_font = re.search(r"url\('([^']*ibm-plex-sans[^']*)'\)", css)
        if text_font:
            tags += f'  <link rel="preload" as="font" type="font/woff2" href="{text_font[1]}" crossorigin />\n'
        if styles:
            tags += f'  <link rel="stylesheet" href="{self._add(stem, css, "css", "text/css; charset=utf-8")}" />\n'
        if scripts:
            tags += f'  <script defer src="{self._add(stem, js, "js", "application/javascript; charset=utf-8")}"></script>\n'
        return f"{head}{tags}</head>{SCRIPT.sub('', body)}".encode()

    def response(self, url: str, headers) -> Response:
        if url not in self.files:
            return Response(status_code=404, headers={"Cache-Control": "no-store"})
        data, packed, media_type = self.files[url]
        extra = {"Cache-Control": f"public, {FOREVER}", "Vary": "Accept-Encoding"}
        if "gzip" in headers.get("accept-encoding", ""):
            return Response(packed, media_type=media_type, headers={**extra, "Content-Encoding": "gzip"})
        return Response(data, media_type=media_type, headers=extra)


def load_bundle(frontend: Path):
    """Las pantallas unidas. Si algo falla, None: se entregan los archivos sueltos y el sistema sigue funcionando."""
    try:
        return Bundle(frontend)
    except Exception:
        logger.exception("No se pudieron unir los archivos de las pantallas; se entregan sueltos")
        return None


class _TextResponder(GZipResponder):
    async def send_with_compression(self, message):
        if message["type"] == "http.response.start":
            await super().send_with_compression(message)
            kind = Headers(raw=message["headers"]).get("content-type", "")
            self.content_type_is_excluded = not kind.startswith(TEXT) or kind.startswith("text/event-stream")
        else:
            await super().send_with_compression(message)


class TextGZip(GZipMiddleware):
    """Comprime datos y texto. Fotos, PDF, Excel y respaldos ya vienen comprimidos y pasan igual."""

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and "gzip" in Headers(scope=scope).get("accept-encoding", ""):
            await _TextResponder(self.app, self.minimum_size, compresslevel=self.compresslevel)(scope, receive, send)
        else:
            await self.app(scope, receive, send)


class ScreenFiles(StaticFiles):
    """Archivos sueltos de las pantallas. Los que llevan la versión en el nombre o en la dirección se guardan un año."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        fixed = path.startswith("vendor") or (path.startswith("fonts") and b"v=" in scope["query_string"])
        response.headers["Cache-Control"] = f"public, {FOREVER}" if fixed else "no-cache"
        return response


# ── Fotos ─────────────────────────────────────────────────────────────────────

def photo_ref(path, uploads: Path = None):
    """Dirección de la foto con la fecha del archivo: solo cambia cuando cambia la foto."""
    if not path:
        return path
    try:
        return f"{path}?v={os.stat((uploads or uploads_root()) / path).st_mtime_ns // 1_000_000}"
    except OSError:
        return path


def uploads_root() -> Path:
    from backend import config
    return config.UPLOADS_DIR.parent


def _make_thumb(source: Path, thumb: Path, size: int) -> bool:
    """Deja lista la copia pequeña. Lleva la misma fecha que la original: así se sabe si está al día."""
    if not source.is_file():
        thumb.unlink(missing_ok=True)  # la foto se eliminó
        return False
    stat = source.stat()
    if thumb.is_file() and thumb.stat().st_mtime_ns == stat.st_mtime_ns:
        return True
    from PIL import Image, ImageOps
    thumb.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=thumb.parent, suffix=".tmp")
    os.close(fd)
    try:
        with Image.open(source) as image:
            kind = image.format
            if kind == "JPEG":
                image.draft("RGB", (size * 2, size * 2))
            small = ImageOps.exif_transpose(image).convert("RGBA" if kind == "PNG" else "RGB")  # el logo puede ser transparente
            scale = size / min(small.size)
            if scale < 1:
                small = small.resize([max(round(side * scale), 1) for side in small.size], Image.Resampling.LANCZOS, reducing_gap=3)
            small.save(temp, format="PNG" if kind == "PNG" else "JPEG", quality=80, optimize=True)
        os.chmod(temp, 0o644)
        os.utime(temp, ns=(stat.st_mtime_ns, stat.st_mtime_ns))
        os.replace(temp, thumb)
    finally:
        Path(temp).unlink(missing_ok=True)
    return True


def forget_thumb(photo: Path):
    (photo.parent.parent / "thumbs" / photo.name).unlink(missing_ok=True)


def _may_open(folder: str, connection: HTTPConnection) -> bool:
    user = user_from_cookie(connection)
    if not user:
        return False
    if folder.split(os.sep)[0] == "justifications":  # incapacidades y permisos: solo quien maneja la asistencia
        return user.role == "admin" or bool(user.perm_manage_attendance or user.perm_export_reports)
    return True


class Uploads(StaticFiles):
    """Fotos y soportes, solo con sesión iniciada. El logo es público: se ve al iniciar sesión.

    Solo los guarda el navegador de quien los ve, no los intermediarios."""

    async def get_response(self, path, scope):
        versioned = b"v=" in scope["query_string"]
        folder, name = os.path.split(path)
        if folder != "logo" and not await run_in_threadpool(_may_open, folder, HTTPConnection(scope)):
            return Response(status_code=401, headers={"Cache-Control": "no-store"})
        root = Path(self.directory)
        original, small, size = {"thumbs": (os.path.join("faces", name), path, THUMB_SIZE),
                                 "logo": (path, os.path.join("thumbs", "logo", name), LOGO_SIZE)}.get(folder, (None, None, None))
        if name and original and not name.lower().endswith(".svg"):
            try:
                path = small if await run_in_threadpool(_make_thumb, root / original, root / small, size) else original
            except Exception as e:  # foto dañada o disco lleno: se entrega la original
                logger.warning(f"No se pudo crear la copia pequeña de {name}: {e}")
                path, versioned = original, False
        response = await super().get_response(path, scope)
        if name.lower().endswith(".svg"):
            response.headers["Content-Security-Policy"] = SVG_POLICY
        response.headers["Cache-Control"] = f"private, {FOREVER}" if versioned and response.status_code in (200, 304) else "private, no-cache"
        return response
