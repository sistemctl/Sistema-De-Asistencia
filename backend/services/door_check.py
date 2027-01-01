"""Quién abrió una puerta sin tener marcación en las terminales de asistencia. Solo avisa: no crea marcaciones ni propone horas.

Se mira si hay alguna marcación en las horas anteriores, y no «la entrada de ese día», por dos motivos: quien viene de noche marcó el día antes,
y el tipo de una marcación (entrada o salida) a veces se deduce de la hora."""
from bisect import bisect_right
from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from backend.models import AccessRecord, AttendanceRecord, Department, DeviceConfig, Employee

BEFORE = timedelta(hours=16)  # lo más que puede durar un turno, con margen
AFTER = timedelta(hours=1)    # hay quien abre la puerta y marca enseguida


def without_mark(db: Session, first: date, last: date, now: datetime, department_id: int = None, search: str = None) -> list[dict]:
    """Un renglón por empleado y día, del más reciente al más antiguo. Lo de la última hora espera: todavía puede marcar."""
    start = datetime.combine(first, time.min)
    end = min(datetime.combine(last + timedelta(days=1), time.min), now - AFTER)
    q = (db.query(AccessRecord.employee_id, AccessRecord.event_time, AccessRecord.device_id)
         .join(Employee, Employee.id == AccessRecord.employee_id).filter(AccessRecord.event_time >= start, AccessRecord.event_time < end))
    if department_id:
        q = q.filter(Employee.department_id == department_id)
    for word in (search or "").split():
        q = q.filter(Employee.first_name.ilike(f"%{word}%") | Employee.last_name.ilike(f"%{word}%") | Employee.employee_code.ilike(f"%{word}%"))
    openings = q.order_by(AccessRecord.event_time).all()
    if not openings:
        return []

    marks = {}
    for employee_id, at in db.query(AttendanceRecord.employee_id, AttendanceRecord.event_time).filter(
            AttendanceRecord.event_time >= start - BEFORE, AttendanceRecord.event_time < datetime.combine(last + timedelta(days=1), time.min) + AFTER).order_by(AttendanceRecord.event_time):
        marks.setdefault(employee_id, []).append(at)

    found = {}
    for employee_id, at, device_id in openings:
        own = marks.get(employee_id, [])
        i = bisect_right(own, at)
        if (i and at - own[i - 1] <= BEFORE) or (i < len(own) and own[i] - at <= AFTER):
            continue
        row = found.setdefault((employee_id, at.date()), dict(first=at, device_id=device_id, times=0))
        row["times"] += 1

    people = {e.id: (e, name) for e, name in db.query(Employee, Department.name).outerjoin(Department, Department.id == Employee.department_id)
              .filter(Employee.id.in_({employee_id for employee_id, _ in found}))}
    doors = {d.id: d.name or f"Terminal {d.id}" for d in db.query(DeviceConfig)}
    rows = []
    for (employee_id, day), row in found.items():
        emp, department = people[employee_id]
        rows.append(dict(employee_id=employee_id, code=emp.employee_code, name=emp.full_name, department=department, date=day, first=row["first"], times=row["times"],
                         door=doors.get(row["device_id"]), marks=[at for at in marks.get(employee_id, []) if at.date() == day]))
    return sorted(rows, key=lambda r: r["first"], reverse=True)
