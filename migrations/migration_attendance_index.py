"""Índice para buscar rápido las marcas de una persona. Se crea sin detener las marcas nuevas; se puede repetir sin daño."""
import sys
from pathlib import Path

from sqlalchemy import text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

NAME = "ix_attendance_records_employee_time"


def run_migration(engine):
    if engine.dialect.name != "postgresql":
        with engine.begin() as conn:
            conn.execute(text(f"CREATE INDEX IF NOT EXISTS {NAME} ON attendance_records (employee_id, event_time)"))
        return True
    # CONCURRENTLY no puede ir dentro de una transacción
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        valid = conn.execute(text("SELECT indisvalid FROM pg_index WHERE indexrelid = to_regclass(:name)"), {"name": NAME}).scalar()
        if valid:
            return False
        if valid is False:  # quedó a medias en un intento anterior
            conn.execute(text(f"DROP INDEX CONCURRENTLY {NAME}"))
        conn.execute(text(f"CREATE INDEX CONCURRENTLY {NAME} ON attendance_records (employee_id, event_time)"))
    return True


if __name__ == "__main__":
    from backend.database import engine
    print("Índice creado" if run_migration(engine) else "Nada que hacer, ya estaba")
