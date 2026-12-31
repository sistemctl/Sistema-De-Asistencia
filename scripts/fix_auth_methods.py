"""Corrige con qué se identificó cada persona en las marcas ya guardadas (rostro, huella o tarjeta).

El sistema guardaba los métodos que el equipo permite, no el que se usó. El dato correcto está en la lectura
original de cada marca. Solo cambia ese dato: ni la hora, ni las tardanzas, ni las marcas manuales.

Uso:  venv/bin/python scripts/fix_auth_methods.py                Muestra lo que haría, sin cambiar nada
      venv/bin/python scripts/fix_auth_methods.py --apply        Lo hace y guarda cómo deshacerlo en backups/
      venv/bin/python scripts/fix_auth_methods.py --undo ARCHIVO Lo deshace
"""
import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.database import SessionLocal  # noqa: E402
from backend.models import AttendanceRecord, Employee  # noqa: E402
from backend.utils import METHODS, auth_method_of  # noqa: E402

args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
args.add_argument("--apply", action="store_true")
args.add_argument("--undo", type=Path)
args = args.parse_args()
db = SessionLocal()


def save(groups):
    for method, ids in groups:
        for n in range(0, len(ids), 1000):
            db.query(AttendanceRecord).filter(AttendanceRecord.id.in_(ids[n:n + 1000])).update({"auth_method": method}, synchronize_session=False)
    db.commit()  # todo o nada


if args.undo:
    saved = json.loads(args.undo.read_text())
    save(saved)
    print(f"Deshecho: {sum(len(ids) for _, ids in saved)} marcas")
    sys.exit()

changes = defaultdict(list)
query = db.query(AttendanceRecord.id, AttendanceRecord.auth_method, AttendanceRecord.raw_data, Employee.qr_enabled).outerjoin(
    Employee, Employee.id == AttendanceRecord.employee_id).filter(AttendanceRecord.raw_data.like("{%"))
for mark_id, old, raw, qr_enabled in query.yield_per(5000):
    new = auth_method_of(json.loads(raw), bool(qr_enabled))
    if new and new != old:
        changes[(old, new)].append(mark_id)

total = sum(map(len, changes.values()))
for (old, new), ids in sorted(changes.items(), key=lambda c: -len(c[1])):
    print(f"  {METHODS.get(old, old):<12} -> {METHODS[new]:<10} {len(ids):>7} marcas")
print(f"Total: {total} marcas")
if not args.apply or not total:
    print("No se cambió nada." + (" Para hacerlo: --apply" if total else ""))
    sys.exit()

undo = Path("backups") / f"metodos_marcas_{datetime.now():%Y%m%d_%H%M%S}.json"
before, after = defaultdict(list), defaultdict(list)
for (old, new), ids in changes.items():
    before[old] += ids
    after[new] += ids
undo.write_text(json.dumps(list(before.items())))
save(after.items())
print(f"Hecho. Para deshacer: --undo {undo}")
