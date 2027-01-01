"""Soportes de las justificaciones: se guardan y llegan al resumen del día.

Usa una base temporal. Uso: venv/bin/python tests/test_justification_docs.py
"""
from datetime import date

from simulator import D, M, finish, fresh, ok

from backend.services.attendance_processor import calculate_daily_summary

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
DAY, FILE = date(2026, 9, 7), "justifications/just_test.pdf"
db.add_all([
    M.SystemConfig(),
    M.Employee(id=1, employee_code="1", first_name="Ana", last_name="PRUEBA", is_active=True),
    M.AttendanceJustification(employee_id=1, date=DAY, justification_type="absence", reason="Cita médica", override_status="present", document_path=FILE)])
db.commit()
saved = fresh().query(M.AttendanceJustification).one()
ok("el soporte queda guardado con la justificación", saved.document_path == FILE)
summary = calculate_daily_summary(employee=db.get(M.Employee, 1), records=[], target_date=DAY, config=db.query(M.SystemConfig).one(), justification=saved)
ok("el resumen del día lleva la justificación y su soporte", (summary.get("justification") or {}).get("document_path") == FILE, summary)
db.close()
finish()
