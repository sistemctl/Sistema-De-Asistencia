"""Agrega los turnos confirmados a mano y los parámetros del resumen para nómina (noche de 19:00 a 6:00 y 42 horas semanales).
Solo agrega una tabla y tres columnas; se puede repetir sin daño."""
import sys
from pathlib import Path

from sqlalchemy import inspect, text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

COLUMNS = [
    ("night_start", "VARCHAR(5) NOT NULL DEFAULT '19:00'"),
    ("night_end", "VARCHAR(5) NOT NULL DEFAULT '06:00'"),
    ("weekly_hours", "INTEGER NOT NULL DEFAULT 42"),
]


def run_migration(engine):
    from backend.models import ShiftConfirmation

    found = inspect(engine)
    missing = [c for c in COLUMNS if c[0] not in {col["name"] for col in found.get_columns("system_config")}]
    new_table = not found.has_table(ShiftConfirmation.__tablename__)
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        for column, kind in missing:
            conn.execute(text(f"ALTER TABLE system_config ADD COLUMN {column} {kind}"))
        ShiftConfirmation.__table__.create(conn, checkfirst=True)
    return [f"system_config.{column}" for column, _ in missing] + [ShiftConfirmation.__tablename__] * new_table


if __name__ == "__main__":
    from backend.database import engine
    print("Agregado:", run_migration(engine) or "nada, ya estaba")
