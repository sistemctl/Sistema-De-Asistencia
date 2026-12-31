"""Prepara la base para varios biométricos. Solo agrega columnas y tablas; se puede repetir sin daño."""
import sys
from pathlib import Path

from sqlalchemy import inspect, text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

COLUMNS = [
    ("device_config", "name", "VARCHAR(80)"),
    ("device_config", "is_active", "BOOLEAN DEFAULT TRUE"),
    ("device_config", "sync_from", "TIMESTAMP"),
    ("attendance_records", "device_id", "INTEGER REFERENCES device_config(id) ON DELETE SET NULL"),
    ("sync_logs", "device_id", "INTEGER REFERENCES device_config(id) ON DELETE SET NULL"),
]


def run_migration(engine):
    from backend.models import DevicePendingDeletion, EmployeeDeviceSync

    current = inspect(engine)
    missing = [(t, c, kind) for t, c, kind in COLUMNS if c not in {col["name"] for col in current.get_columns(t)}]
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            # Si otra operación tiene la tabla ocupada, fallar pronto en vez de dejar las marcas en espera
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        for table, column, kind in missing:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {kind}"))
        conn.execute(text("UPDATE device_config SET is_active = TRUE WHERE is_active IS NULL"))
        conn.execute(text("UPDATE device_config SET name = 'Biométrico ' || id WHERE name IS NULL"))
        for model in (EmployeeDeviceSync, DevicePendingDeletion):
            model.__table__.create(conn, checkfirst=True)
        # Los empleados actuales están en el equipo que ya existía, que es el primero
        conn.execute(text("""
            INSERT INTO employee_device_sync (employee_id, device_id, synced)
            SELECT e.id, d.id, COALESCE(e.synced_to_device, FALSE)
            FROM employees e CROSS JOIN (SELECT MIN(id) AS id FROM device_config) d
            WHERE d.id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM employee_device_sync s WHERE s.device_id = d.id)"""))
    return [f"{t}.{c}" for t, c, _ in missing]


if __name__ == "__main__":
    from backend.database import engine
    print("Columnas agregadas:", run_migration(engine) or "ninguna, ya estaban")
