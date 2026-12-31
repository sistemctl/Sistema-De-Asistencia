"""Agrega el último día de trabajo de los empleados inactivos. Solo agrega una columna vacía; se puede repetir sin daño."""
import sys
from pathlib import Path

from sqlalchemy import inspect, text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def run_migration(engine):
    if "inactive_since" in {col["name"] for col in inspect(engine).get_columns("employees")}:
        return []
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        conn.execute(text("ALTER TABLE employees ADD COLUMN inactive_since DATE"))
    return ["employees.inactive_since"]


if __name__ == "__main__":
    from backend.database import engine
    print("Agregado:", run_migration(engine) or "nada, ya estaba")
