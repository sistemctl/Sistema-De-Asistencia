"""Crea la tabla de turnos de referencia con los cuatro que más se repiten en las marcaciones, desactivados hasta que Talento
Humano los confirme. Solo agrega una tabla; se puede repetir sin daño."""
import sys
from pathlib import Path

from sqlalchemy import inspect, text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SHIFTS = [("Día", "07:00", "19:00"), ("Noche", "19:00", "07:00"), ("Mañana", "07:00", "13:00"), ("Tarde", "13:00", "19:00")]


def run_migration(engine):
    from backend.models import ReferenceShift

    if inspect(engine).has_table(ReferenceShift.__tablename__):
        return []
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        ReferenceShift.__table__.create(conn)
        conn.execute(ReferenceShift.__table__.insert(), [dict(name=n, start_time=a, end_time=b, is_active=False) for n, a, b in SHIFTS])
    return [ReferenceShift.__tablename__]


if __name__ == "__main__":
    from backend.database import engine
    print("Agregado:", run_migration(engine) or "nada, ya estaba")
