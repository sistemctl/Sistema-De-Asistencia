"""
Punto de entrada principal de la API FastAPI.
Sistema de Control de Asistencia — Hikvision DS-K1T323MBWX
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from backend.config import APP_NAME, APP_VERSION, CORS_ORIGINS, FRONTEND_DIR
from backend.database import init_db, get_db

templates = Jinja2Templates(directory=str(FRONTEND_DIR / "templates"))
from backend.services.assets import NEVER, ScreenFiles, TextGZip, Uploads, load_bundle
from backend.services.scheduler import start_scheduler, stop_scheduler
from backend.routers import auth, employees, attendance, access, device, dashboard, reports, schedules, settings, daily_schedules, holidays, leaves, audit, backup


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
)

# ── Compresión ────────────────────────────────────────────────────────────────
app.add_middleware(TextGZip, minimum_size=1000, compresslevel=5)

# ── CORS ──────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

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

    @app.get("/app", include_in_schema=False)
    def serve_app():
        return serve_page("app.html")

    @app.get("/app/employees", include_in_schema=False)
    def serve_employees(request: Request, db: Session = Depends(get_db)):
        return templates.TemplateResponse(request=request, name="employees.html", context={
            "system_name": APP_NAME,
            "company_name": "Sistema de Asistencia",
            "employees": [],
            "departments": [],
            "positions": [],
            "schedules": []
        })

    @app.get("/app/reports", include_in_schema=False)
    def serve_reports(request: Request, db: Session = Depends(get_db)):
        return templates.TemplateResponse(request=request, name="reports.html", context={
            "system_name": APP_NAME,
            "company_name": "Sistema de Asistencia",
            "attendance_records": [],
            "active_filters": {}
        })

    @app.get("/app/device", include_in_schema=False)
    def serve_device(request: Request, db: Session = Depends(get_db)):
        return templates.TemplateResponse(request=request, name="device.html", context={
            "system_name": APP_NAME,
            "company_name": "Sistema de Asistencia",
            "device_config": None,
            "device_status": None,
            "device_logs": []
        })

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


@app.get("/api/health")
def health_check():
    return {"status": "ok", "app": APP_NAME, "version": APP_VERSION}
