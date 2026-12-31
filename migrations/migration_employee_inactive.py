"""Agrega el último día de trabajo de los inactivos y si están bloqueados en cada equipo.
Solo agrega columnas vacías; se puede repetir sin daño."""
import sys
from pathlib import Path

from sqlalchemy import inspect, text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

COLUMNS = [("employees", "inactive_since", "DATE"), ("employee_device_sync", "blocked", "BOOLEAN NOT NULL DEFAULT FALSE")]


def run_migration(engine):
    found = inspect(engine)
    missing = [c for c in COLUMNS if c[1] not in {col["name"] for col in found.get_columns(c[0])}]
    if missing:
        with engine.begin() as conn:
            if engine.dialect.name == "postgresql":
                conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            for table, column, kind in missing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {kind}"))
    return [f"{table}.{column}" for table, column, _ in missing]


if __name__ == "__main__":
    from backend.database import engine
    print("Agregado:", run_migration(engine) or "nada, ya estaba")
