"""Prepara la base para terminales de solo acceso. Solo agrega una columna y tablas; se puede repetir sin daño."""
import sys
from pathlib import Path

from sqlalchemy import inspect, text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def run_migration(engine):
    from backend.models import AccessRecord, DeviceAccessDepartment, DeviceAccessPerson

    current = inspect(engine)
    missing = "purpose" not in {col["name"] for col in current.get_columns("device_config")}
    tables = [m.__table__ for m in (DeviceAccessDepartment, DeviceAccessPerson, AccessRecord)]
    added = (["device_config.purpose"] if missing else []) + [t.name for t in tables if not current.has_table(t.name)]
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        if missing:
            # Los equipos que ya existen siguen siendo de asistencia
            conn.execute(text("ALTER TABLE device_config ADD COLUMN purpose VARCHAR(20) NOT NULL DEFAULT 'attendance'"))
        for table in tables:
            table.create(conn, checkfirst=True)
    return added


if __name__ == "__main__":
    from backend.database import engine
    print("Agregado:", run_migration(engine) or "nada, ya estaba")
