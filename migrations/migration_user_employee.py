"""Une cada cuenta con su ficha de empleado. Solo agrega la columna «employee_id», vacía: no cambia nada hasta que se elija la ficha en Usuarios."""
import sys
from pathlib import Path

from sqlalchemy import inspect, text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def run_migration(engine) -> bool:
    if "employee_id" in {c["name"] for c in inspect(engine).get_columns("users")}:
        return False
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        conn.execute(text("ALTER TABLE users ADD COLUMN employee_id INTEGER REFERENCES employees(id) ON DELETE SET NULL"))
    return True


if __name__ == "__main__":
    from backend.database import engine
    print("Columna agregada" if run_migration(engine) else "Ya estaba")
