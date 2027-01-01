"""Información legal: agrega a la configuración el titular, el responsable de los datos y los contactos, vacíos. Se puede repetir sin daño.
La primera vez pone el nombre del sistema, solo si seguía con el que traía de fábrica."""
import sys
from pathlib import Path

from sqlalchemy import inspect, text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

COLUMNS = dict(rights_holder="VARCHAR(150)", legal_name="VARCHAR(150)", tax_id="VARCHAR(30)", privacy_contact="VARCHAR(150)", privacy_policy_url="VARCHAR(300)", support_contact="VARCHAR(150)",
               privacy_published="BOOLEAN NOT NULL DEFAULT FALSE", privacy_since="DATE")


def run_migration(engine) -> bool:
    missing = [name for name in COLUMNS if name not in {c["name"] for c in inspect(engine).get_columns("system_config")}]
    if not missing:
        return False
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        for name in missing:
            conn.execute(text(f"ALTER TABLE system_config ADD COLUMN {name} {COLUMNS[name]}"))
        conn.execute(text("UPDATE system_config SET system_name = 'ValeryTurnos' WHERE system_name = 'Control de Asistencia'"))
    return True


if __name__ == "__main__":
    from backend.database import engine
    print("Columnas agregadas" if run_migration(engine) else "Ya estaban")
