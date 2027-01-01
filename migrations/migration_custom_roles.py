"""Roles propios: agrega «custom_role_id» a las cuentas y «system_id» a los roles, vacías. La tabla «custom_roles» ya la crea el arranque. Se puede repetir sin daño."""
import sys
from pathlib import Path

from sqlalchemy import inspect, text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def run_migration(engine) -> bool:
    tables = inspect(engine)
    missing = [(table, column, kind) for table, column, kind in (("users", "custom_role_id", "INTEGER REFERENCES custom_roles(id)"), ("custom_roles", "system_id", "VARCHAR(20)"))
               if column not in {c["name"] for c in tables.get_columns(table)}]
    if not missing:
        return False
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        for table, column, kind in missing:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {kind}"))
            if column == "system_id":
                conn.execute(text("CREATE UNIQUE INDEX custom_roles_system_id_key ON custom_roles (system_id)"))
    return True


if __name__ == "__main__":
    from backend.database import engine
    print("Columna agregada" if run_migration(engine) else "Ya estaba")
