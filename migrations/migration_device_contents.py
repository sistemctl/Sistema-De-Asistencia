"""Agrega lo que de verdad tiene cada equipo de cada persona (rostro, huellas y tarjeta, con la fecha de revisión), si se copian
las huellas solas a un equipo y las huellas por borrar cuando vuelva. Solo agrega columnas vacías y una tabla; se puede repetir sin daño."""
import sys
from pathlib import Path

from sqlalchemy import inspect, text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

COLUMNS = [
    ("employee_device_sync", "in_device", "BOOLEAN"),
    ("employee_device_sync", "has_face", "BOOLEAN"),
    ("employee_device_sync", "fingers", "INTEGER"),
    ("employee_device_sync", "has_card", "BOOLEAN"),
    ("employee_device_sync", "checked_at", "TIMESTAMP"),
    ("device_config", "copy_fingerprints", "BOOLEAN NOT NULL DEFAULT FALSE"),
]


def run_migration(engine):
    from backend.models import DeviceFingerDeletion

    found = inspect(engine)
    missing = [c for c in COLUMNS if c[1] not in {col["name"] for col in found.get_columns(c[0])}]
    new_table = not found.has_table(DeviceFingerDeletion.__tablename__)
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        for table, column, kind in missing:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {kind}"))
        DeviceFingerDeletion.__table__.create(conn, checkfirst=True)
    return [f"{table}.{column}" for table, column, _ in missing] + [DeviceFingerDeletion.__tablename__] * new_table


if __name__ == "__main__":
    from backend.database import engine
    print("Agregado:", run_migration(engine) or "nada, ya estaba")
