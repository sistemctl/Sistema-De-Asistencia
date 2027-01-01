"""
Punto de entrada principal de la API FastAPI.
Sistema de Control de Asistencia — Hikvision DS-K1T323MBWX
"""
import logging
from contextlib import asynccontextmanager

from fastapi.exception_handlers import http_exception_handler
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

from backend.config import API_DOCS, APP_NAME, APP_VERSION, CORS_ORIGINS, FRONTEND_DIR
from backend.database import init_db
from backend.services.assets import NEVER, PACKED, ScreenFiles, Uploads, load_bundle
from backend.services.web_security import SecurityHeaders
from backend.services.scheduler import start_scheduler, stop_scheduler
from backend.routers import auth, employees, attendance, access, device, dashboard, reports, schedules, settings, daily_schedules, holidays, leaves, corrections, audit, backup


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Eventos de inicio y apagado de la aplicación."""
    logger.info(f"🚀 Iniciando {APP_NAME} v{APP_VERSION}")
    
    import asyncio
    from backend.routers import ws
    ws.main_loop = asyncio.get_running_loop()
    
    init_db()
    start_scheduler()
    logger.info("✅ Sistema listo")
    yield
    logger.info("🛑 Deteniendo scheduler...")
    stop_scheduler()


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description="API REST para el sistema de control de asistencia con Hikvision DS-K1T323MBWX",
    lifespan=lifespan,
    # La documentación técnica muestra cómo está hecho el sistema: solo se publica si se pide en .env
    docs_url="/docs" if API_DOCS else None,
    redoc_url=None,
    openapi_url="/openapi.json" if API_DOCS else None,
)

# Cuando un biométrico falla se responde 424 y no 502 ni 504: con esos dos, Cloudflare cambia el mensaje por su propia página

# ── Compresión ────────────────────────────────────────────────────────────────
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5, exclude_content_types=PACKED)

# ── CORS ──────────────────────────────────────────────────────────────────────
# Las pantallas salen de este mismo servidor: ninguna otra página necesita usarlo, salvo las que se escriban en .env
if CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
    )
app.add_middleware(SecurityHeaders)

# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(auth.router)
app.include_router(daily_schedules.router)
app.include_router(employees.router)
app.include_router(schedules.router)
app.include_router(attendance.router)
app.include_router(device.router)
app.include_router(access.router)
app.include_router(dashboard.router)
app.include_router(reports.router)
app.include_router(settings.router)
app.include_router(holidays.router)
app.include_router(leaves.router)
app.include_router(corrections.router)
app.include_router(audit.router)
app.include_router(backup.router)
from backend.routers import ws
app.include_router(ws.router)


# ── Archivos estáticos del frontend ──────────────────────────────────────────
if FRONTEND_DIR.exists():
    bundle = load_bundle(FRONTEND_DIR)

    @app.get("/assets/{name}", include_in_schema=False)
    def serve_bundle(name: str, request: Request):
        if not bundle:
            return Response(status_code=404)
        return bundle.response(f"/assets/{name}", request.headers)

    def serve_page(name: str):
        headers = {"Cache-Control": NEVER, "Pragma": "no-cache", "Expires": "0"}
        if bundle:
            return HTMLResponse(bundle.pages[name], headers=headers)
        return FileResponse(str(FRONTEND_DIR / name), headers=headers)

    app.mount("/static", ScreenFiles(directory=str(FRONTEND_DIR / "css")), name="static-css")
    app.mount("/js", ScreenFiles(directory=str(FRONTEND_DIR / "js")), name="static-js")
    app.mount("/uploads", Uploads(directory=str(FRONTEND_DIR.parent / "uploads")), name="uploads")

    @app.get("/", include_in_schema=False)
    def serve_login():
        return serve_page("index.html")

    @app.get("/panel", include_in_schema=False)
    @app.get("/panel/{screen:path}", include_in_schema=False)
    def serve_app(screen: str = ""):
        return serve_page("app.html")  # frontend/js/route.js abre la pantalla que dice la dirección

    @app.get("/app", include_in_schema=False)
    def old_address():
        return RedirectResponse("/panel")  # enlaces guardados de antes: el navegador conserva lo que sigue al #

    @app.get("/privacidad", include_in_schema=False)
    def serve_privacy():
        return FileResponse(str(FRONTEND_DIR / "privacy.html"), headers={"Cache-Control": NEVER})

    @app.get("/favicon.svg", include_in_schema=False)
    def serve_favicon_svg():
        return FileResponse(str(FRONTEND_DIR / "favicon.svg"), media_type="image/svg+xml")

    @app.get("/static/favicon.svg", include_in_schema=False)
    def serve_favicon_static():
        return FileResponse(str(FRONTEND_DIR / "favicon.svg"), media_type="image/svg+xml")

    @app.get("/manifest.json", include_in_schema=False)
    def serve_manifest():
        return FileResponse(str(FRONTEND_DIR / "manifest.json"), media_type="application/json")

    @app.get("/sw.js", include_in_schema=False)
    def serve_sw():
        headers = {"Cache-Control": "no-cache"}
        if bundle:
            return Response(bundle.worker, media_type="application/javascript", headers=headers)
        return FileResponse(str(FRONTEND_DIR / "sw.js"), media_type="application/javascript", headers=headers)


@app.exception_handler(404)
async def not_found(request: Request, error):
    """Quien escribe mal una dirección en el navegador ve una página; las pantallas siguen recibiendo el aviso del API."""
    page = FRONTEND_DIR / "not_found.html"
    if request.method == "GET" and not request.url.path.startswith("/api/") and "text/html" in request.headers.get("accept", "") and page.exists():
        return FileResponse(str(page), status_code=404, headers={"Cache-Control": "no-store"})
    return await http_exception_handler(request, error)


@app.get("/api/health")
def health_check():
    return {"status": "ok"}  # la versión y las terminales que se usan solo se dicen con la sesión iniciada
