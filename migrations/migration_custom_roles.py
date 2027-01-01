"""Roles propios: agrega a las cuentas la columna «custom_role_id», vacía. La tabla «custom_roles» ya la crea el arranque. Se puede repetir sin daño."""
import sys
from pathlib import Path

from sqlalchemy import inspect, text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def run_migration(engine) -> bool:
    if "custom_role_id" in {c["name"] for c in inspect(engine).get_columns("users")}:
        return False
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        conn.execute(text("ALTER TABLE users ADD COLUMN custom_role_id INTEGER REFERENCES custom_roles(id)"))
    return True


if __name__ == "__main__":
    from backend.database import engine
    print("Columna agregada" if run_migration(engine) else "Ya estaba")
