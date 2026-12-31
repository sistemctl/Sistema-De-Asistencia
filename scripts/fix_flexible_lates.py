"""Corrige marcas guardadas como tardanza en empleados con jornada flexible.

La jornada flexible no tiene hora fija de llegada, pero la sincronización la
comparaba contra las 00:00 y guardaba casi todo como tarde. Solo cambia la
columna is_late de verdadero a falso; no toca horas, tipos ni empleados.

Uso, desde la carpeta del sistema:
  venv/bin/python scripts/fix_flexible_lates.py                    solo muestra cuántas cambiaría
  venv/bin/python scripts/fix_flexible_lates.py --apply            corrige y guarda la lista de cambios
  venv/bin/python scripts/fix_flexible_lates.py --revert ARCHIVO   deshace una corrección anterior

No incluye los días en que el empleado tuvo asignado un turno de otro tipo.
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, update  # noqa: E402

from backend.database import SessionLocal  # noqa: E402
from backend.models import AttendanceRecord, Employee, EmployeeDailySchedule, Schedule  # noqa: E402

CHUNK = 1000


def pending_ids(db):
    other_shift = (
        db.query(EmployeeDailySchedule.id)
        .join(Schedule, Schedule.id == EmployeeDailySchedule.schedule_id)
        .filter(
            EmployeeDailySchedule.employee_id == AttendanceRecord.employee_id,
            EmployeeDailySchedule.date == func.date(AttendanceRecord.event_time),
            Schedule.shift_type != "flexible",
        )
        .exists()
    )
    rows = (
        db.query(AttendanceRecord.id)
        .join(Employee, Employee.id == AttendanceRecord.employee_id)
        .join(Schedule, Schedule.id == Employee.schedule_id)
        .filter(Schedule.shift_type == "flexible", AttendanceRecord.is_late.is_(True), ~other_shift)
        .order_by(AttendanceRecord.id)
        .all()
    )
    return [r[0] for r in rows]


def set_late(db, ids, value):
    """Cambia is_late sin confirmar. Devuelve cuántas marcas cambiaron."""
    changed = 0
    for i in range(0, len(ids), CHUNK):
        changed += db.execute(
            update(AttendanceRecord)
            .where(AttendanceRecord.id.in_(ids[i:i + CHUNK]), AttendanceRecord.is_late.is_(not value))
            .values(is_late=value)
            .execution_options(synchronize_session=False)
        ).rowcount
    return changed


def main():
    parser = argparse.ArgumentParser(description="Corrige tardanzas falsas de la jornada flexible.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true", help="aplica la corrección")
    group.add_argument("--revert", metavar="ARCHIVO", help="deshace la corrección guardada en ARCHIVO")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        if args.revert:
            ids = json.loads(Path(args.revert).read_text())["ids"]
            changed = set_late(db, ids, True)
            db.commit()
            print(f"Marcas devueltas a su valor anterior: {changed} de {len(ids)}")
            return

        ids = pending_ids(db)
        print(f"Marcas por corregir: {len(ids)}")
        if not args.apply or not ids:
            return

        # La lista se guarda antes de confirmar: sin ella no se podría deshacer
        folder = ROOT / "backups"
        folder.mkdir(exist_ok=True)
        path = folder / f"tardanzas_flexibles_{datetime.now():%Y%m%d_%H%M%S}.json"
        path.write_text(json.dumps({"column": "is_late", "from": True, "to": False, "ids": ids}))
        changed = set_late(db, ids, False)
        if changed != len(ids):
            raise RuntimeError(f"Se esperaban {len(ids)} cambios y fueron {changed}. No se guardó nada.")
        db.commit()
        print(f"Marcas corregidas: {changed}")
        print(f"Para deshacer: --revert {path}")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
