"""
Configuración de SQLAlchemy con PostgreSQL: engine, sesión y Base declarativa.
"""
import logging
import os
import secrets

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from backend.config import DATABASE_URL
from backend.services import report_cache

logger = logging.getLogger(__name__)

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,       # Verifica la conexión antes de usarla
    pool_size=10,             # Conexiones simultáneas al pool
    max_overflow=20,          # Conexiones extra en picos
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
report_cache.watch(engine, SessionLocal)


class Base(DeclarativeBase):
    pass


def get_db():
    """Dependency de FastAPI: provee una sesión de BD y la cierra al terminar."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """Crea todas las tablas si no existen y siembra datos iniciales."""
    _prepare_tables()
    _seed_initial_data()


def update_schema():
    """Deja una copia restaurada, aunque sea antigua, con las tablas y columnas que usa esta versión."""
    from migrations import migration_device_contents, migration_payroll, migration_reference_shifts
    _prepare_tables()
    for migration in (migration_device_contents, migration_reference_shifts, migration_payroll):
        migration.run_migration(engine)


def _prepare_tables():
    from backend import models  # noqa: F401 — importar para registrar los modelos
    Base.metadata.create_all(bind=engine)
    _apply_database_migrations()
    from migrations.migration_multi_device import run_migration
    run_migration(engine)
    from migrations.migration_access_devices import run_migration as run_access_migration
    run_access_migration(engine)
    from migrations.migration_door_rules import run_migration as run_door_rules_migration
    run_door_rules_migration(engine)
    from migrations.migration_employee_inactive import run_migration as run_inactive_migration
    run_inactive_migration(engine)
    from migrations.migration_permissions import run_migration as run_permissions_migration
    run_permissions_migration(engine)
    from migrations.migration_user_employee import run_migration as run_user_employee_migration
    run_user_employee_migration(engine)
    from migrations.migration_custom_roles import run_migration as run_custom_roles_migration
    run_custom_roles_migration(engine)
    from migrations.migration_legal_info import run_migration as run_legal_info_migration
    run_legal_info_migration(engine)
    from migrations.migration_attendance_index import run_migration as run_index_migration
    try:
        run_index_migration(engine)
    except Exception:  # solo da rapidez: sin él todo funciona igual
        logger.exception("No se pudo crear el índice de marcas por empleado")
    from migrations.migration_sync_log_index import run_migration as run_sync_index_migration
    try:
        run_sync_index_migration(engine)
    except Exception:
        logger.exception("No se pudo crear el índice del historial de sincronización")


def _apply_database_migrations():
    """Ejecuta migraciones rápidas para añadir columnas nuevas si no existen."""
    from sqlalchemy import text
    db = SessionLocal()
    try:
        # Añadir button_style si no existe
        try:
            db.execute(text("ALTER TABLE system_config ADD COLUMN button_style VARCHAR(50) DEFAULT 'rounded'"))
            db.commit()
            logger.info("Migración: Columna button_style agregada exitosamente.")
        except Exception:
            db.rollback()
            
        # Añadir sidebar_style si no existe
        try:
            db.execute(text("ALTER TABLE system_config ADD COLUMN sidebar_style VARCHAR(50) DEFAULT 'dark'"))
            db.commit()
            logger.info("Migración: Columna sidebar_style agregada exitosamente.")
        except Exception:
            db.rollback()
    finally:
        db.close()


def _initial_password(path) -> str:
    """Contraseña al azar que cumple las reglas de las pantallas, guardada en un archivo que solo puede leer su dueño."""
    password = secrets.token_urlsafe(12) + "aA1*"
    path.unlink(missing_ok=True)  # si ya existía, sus permisos podrían ser otros
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(password + "\n")
    return password


def _seed_initial_data():
    """Crea el usuario admin, la config del dispositivo y del sistema si no existen."""
    from backend.models import User, DeviceConfig, Department, SystemConfig
    from backend.auth import get_password_hash
    from backend.config import (
        APP_NAME, DEFAULT_ADMIN_USERNAME, INITIAL_PASSWORD_FILE,
        DEVICE_IP, DEVICE_PORT, DEVICE_USERNAME, DEVICE_PASSWORD,
        SYNC_INTERVAL_MINUTES,
    )

    db = SessionLocal()
    try:
        # Usuario admin, solo en una base sin usuarios: si alguien lo elimina o le cambia el nombre, no vuelve a aparecer
        if not db.query(User).first():
            password = _initial_password(INITIAL_PASSWORD_FILE)
            db.add(User(
                username=DEFAULT_ADMIN_USERNAME,
                hashed_password=get_password_hash(password),
                full_name="Administrador",
                role="admin",
                is_active=True,
                force_password_change=True,
            ))
            logger.info(f"Usuario {DEFAULT_ADMIN_USERNAME} creado. Su contraseña inicial está en {INITIAL_PASSWORD_FILE}")

        # Configuración del dispositivo
        device_cfg = db.query(DeviceConfig).order_by(DeviceConfig.id).first()
        if not device_cfg:
            db.add(DeviceConfig(
                name="Terminal 1",
                ip_address=DEVICE_IP,
                port=DEVICE_PORT,
                username=DEVICE_USERNAME,
                password=DEVICE_PASSWORD,
                sync_interval_minutes=SYNC_INTERVAL_MINUTES,
            ))
            logger.info(f"Config dispositivo creada: {DEVICE_IP}:{DEVICE_PORT}")
        else:
            if not device_cfg.password and DEVICE_PASSWORD:
                device_cfg.password = DEVICE_PASSWORD
                logger.info("Config dispositivo actualizada desde .env con nueva contraseña")

        # Configuración del sistema por defecto
        if not db.query(SystemConfig).first():
            db.add(SystemConfig(
                system_name=APP_NAME,
                company_name="Hikvision DS-K1T323MBWX",
                primary_color="#4f46e5",
                accent_color="#7c3aed",
                work_days="1,2,3,4,5",
                time_format="24h",
                entry_tolerance_minutes=10,
            ))
            logger.info("Configuracion de sistema inicial creada")

        # Departamento por defecto
        if not db.query(Department).first():
            db.add(Department(name="General", description="Departamento por defecto"))

        db.commit()
    except Exception as e:
        db.rollback()
        logger.error(f"Error en seed inicial: {e}")
    finally:
        db.close()


