"""Horario flexible: un turno completo y uno sin salida.

Usa una base temporal. Uso: venv/bin/python tests/test_flexible_shift.py
"""
from datetime import date, datetime

from simulator import D, M, finish, ok

from backend.services.attendance_processor import process_daily_attendance_bulk

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
db.add_all([
    M.SystemConfig(),
    M.Schedule(id=1, name="Flexible", shift_type="flexible", work_days="1,2,3,4,5,6,7", work_start_time="00:00", work_end_time="00:00"),
    M.Employee(id=1, employee_code="1", first_name="Completo", last_name="PRUEBA", schedule_id=1, is_active=True),
    M.Employee(id=2, employee_code="2", first_name="Sin salida", last_name="PRUEBA", schedule_id=1, is_active=True)])
DAY = date(2026, 6, 28)
for number, (employee, hour) in enumerate([(1, 12), (1, 20), (2, 10)]):
    db.add(M.AttendanceRecord(employee_id=employee, event_time=datetime(2026, 6, 28, hour), device_event_id=f"P{number}", auth_method="face"))
db.commit()
complete, single = (next(s for s in process_daily_attendance_bulk(db, DAY) if s["employee_id"] == i) for i in (1, 2))
ok("entrada y salida: presente, sin tardanza y con 8 horas", complete["is_present"] and not complete["is_late"] and not complete["missing_punches"] and complete["hours_worked"] == 8.0, complete)
ok("una sola marcación: presente y falta la salida", single["is_present"] and single["missing_punches"] and single["punches"]["entry_1"] and single["punches"]["exit_1"] is None, single)
db.close()
finish()
