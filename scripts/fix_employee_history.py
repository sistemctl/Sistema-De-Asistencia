"""Pone al día a los empleados que ya estaban inactivos y recupera marcas sin dueño.

1. Último día de trabajo de los inactivos: su última marca antes de quedar inactivos.
2. Marcas sin empleado cuyo código es de alguien que existe: se le vinculan.

Uso:  venv/bin/python scripts/fix_employee_history.py                Muestra lo que haría, sin cambiar nada
      venv/bin/python scripts/fix_employee_history.py --apply        Lo hace y guarda cómo deshacerlo en backups/
      venv/bin/python scripts/fix_employee_history.py --undo ARCHIVO Lo deshace
"""
import argparse
import json
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func  # noqa: E402

from backend.database import SessionLocal  # noqa: E402
from backend.models import AttendanceRecord, Employee  # noqa: E402

args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
args.add_argument("--apply", action="store_true")
args.add_argument("--undo", type=Path)
args = args.parse_args()
db = SessionLocal()


def set_day(emp_id, day):
    # Se conserva updated_at: es la referencia de cuándo quedó inactivo
    db.query(Employee).filter_by(id=emp_id).update({"inactive_since": day, "updated_at": Employee.updated_at}, synchronize_session=False)


if args.undo:
    saved = json.loads(args.undo.read_text())
    for emp_id in saved["employees"]:
        set_day(int(emp_id), None)
    ids = saved["marks"]
    for n in range(0, len(ids), 500):
        db.query(AttendanceRecord).filter(AttendanceRecord.id.in_(ids[n:n + 500])).update({"employee_id": None}, synchronize_session=False)
    db.commit()
    print(f"Deshecho: {len(saved['employees'])} fechas y {len(ids)} marcas")
    sys.exit()

days = {}
print("Inactivos sin último día de trabajo:")
for emp in db.query(Employee).filter(Employee.is_active == False, Employee.inactive_since.is_(None)).order_by(Employee.first_name):  # noqa: E712
    marks = db.query(AttendanceRecord).filter(AttendanceRecord.employee_id == emp.id)
    last = marks.filter(AttendanceRecord.event_time <= emp.updated_at).with_entities(func.max(AttendanceRecord.event_time)).scalar()
    later = marks.filter(AttendanceRecord.event_time > emp.updated_at).count()
    if last:
        days[emp.id] = last.date()
    print(f"  {emp.employee_code:<12} {emp.full_name:<42} {last.date() if last else 'sin marcas: queda sin fecha'}"
          + (f"   ({later} marcas después de quedar inactivo, {emp.updated_at.date()})" if later else ""))

owners = {e.employee_code: e for e in db.query(Employee)}
orphans = [m for m in db.query(AttendanceRecord).filter(AttendanceRecord.employee_id.is_(None)) if m.device_user_id in owners]
print("\nMarcas sin dueño que se vinculan:")
for code, n in Counter(m.device_user_id for m in orphans).items():
    dates = [m.event_time.date() for m in orphans if m.device_user_id == code]
    print(f"  {code:<12} {owners[code].full_name:<42} {n} marcas, del {min(dates)} al {max(dates)}")

if not args.apply:
    print("\nNo se cambió nada. Para hacerlo: --apply")
    sys.exit()

undo = Path("backups") / f"historial_empleados_{datetime.now():%Y%m%d_%H%M%S}.json"
undo.write_text(json.dumps(dict(employees=[str(i) for i in days], marks=[m.id for m in orphans])))
for emp_id, day in days.items():
    set_day(emp_id, day)
for mark in orphans:
    mark.employee_id = owners[mark.device_user_id].id
db.commit()
print(f"\nHecho: {len(days)} fechas y {len(orphans)} marcas. Para deshacer: --undo {undo}")
