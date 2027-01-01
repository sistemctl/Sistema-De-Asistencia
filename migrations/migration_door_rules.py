"""Puertas: agrega la fecha de fin a los permisos individuales, vacía (sin fin). La tabla de cargos autorizados ya la crea el arranque. Se puede repetir sin daño."""
import sys
from pathlib import Path

from sqlalchemy import inspect, text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def run_migration(engine) -> bool:
    if "until" in {c["name"] for c in inspect(engine).get_columns("device_access_people")}:
        return False
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        conn.execute(text("ALTER TABLE device_access_people ADD COLUMN until DATE"))
    return True


if __name__ == "__main__":
    from backend.database import engine
    print("Columna agregada" if run_migration(engine) else "Ya estaba")
