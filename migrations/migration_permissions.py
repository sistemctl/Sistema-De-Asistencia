"""Pasa los permisos de cada cuenta a una sola columna, con los nombres de backend/permissions.py.
Solo agrega la columna «permissions» y llena las que están vacías: las columnas anteriores no se tocan y se puede repetir sin daño."""
import sys
from pathlib import Path

from sqlalchemy import inspect, text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# A qué equivale cada permiso anterior. «perm_manage_users» no aparece: las cuentas son solo del administrador
BEFORE = {
    "perm_view_employees": ["employees.view", "leaves.view", "schedules.view"],
    "perm_manage_employees": ["employees.edit", "leaves.edit"],
    "perm_manage_schedules": ["schedules.edit"],
    "perm_manage_attendance": ["attendance.edit"],
    "perm_export_reports": ["reports.view", "payroll.view", "doors.view"],
    "perm_sync_device": ["devices.sync"],
    "perm_manage_device": ["devices.edit", "doors.open", "doors.view"],
    "perm_manage_settings": ["rules.edit"],
}


def translate(old) -> list:
    """old: los permisos anteriores que tenía la cuenta."""
    from backend.permissions import complete
    return complete(key for name in old for key in BEFORE.get(name, ()))


def run_migration(engine):
    columns = {c["name"] for c in inspect(engine).get_columns("users")}
    old = [name for name in BEFORE if name in columns]
    with engine.begin() as conn:
        if "permissions" not in columns:
            if engine.dialect.name == "postgresql":
                conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            conn.execute(text("ALTER TABLE users ADD COLUMN permissions TEXT"))
        rows = conn.execute(text(f"SELECT {', '.join(['id', *old])} FROM users WHERE permissions IS NULL")).mappings().all()
        for row in rows:
            conn.execute(text("UPDATE users SET permissions = :p WHERE id = :id"), dict(id=row["id"], p=",".join(translate(n for n in old if row[n]))))
    return len(rows)


if __name__ == "__main__":
    from backend.database import engine
    print("Cuentas actualizadas:", run_migration(engine))
