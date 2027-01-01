"""Reporte diario por correo: a quién se envía, qué dice y cuándo no se envía.

Usa una base temporal y no envía correos. Uso: venv/bin/python tests/test_daily_report_mail.py
"""
from datetime import date, datetime

from simulator import D, M, finish, ok

from backend.services import email
from backend.services.attendance_processor import process_daily_attendance_bulk

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
DAY = date(2026, 9, 7)
config = M.SystemConfig(system_name="Prueba", email_notifications_enabled=True, alert_admin_daily_report=True, email_alerts_recipients="a@example.com, b@example.com")
db.add_all([
    config, M.Schedule(id=1, name="Oficina", shift_type="continuous", work_start_time="07:00", work_end_time="17:00", work_days="1,2,3,4,5"),
    M.Employee(id=1, employee_code="1", first_name="Puntual", last_name="PRUEBA", schedule_id=1, is_active=True),
    M.Employee(id=2, employee_code="2", first_name="Ausente", last_name="PRUEBA", schedule_id=1, is_active=True),
    M.AttendanceRecord(employee_id=1, event_time=datetime(2026, 9, 7, 6, 55), device_event_id="1", auth_method="face"),
    M.AttendanceRecord(employee_id=1, event_time=datetime(2026, 9, 7, 17, 5), device_event_id="2", auth_method="face")])
db.commit()
sent = []
email.send_smtp_email = lambda cfg, subject, html, to, *a: sent.append((subject, html, to))
summaries = process_daily_attendance_bulk(db, DAY)


def send():
    sent.clear()
    email.notify_daily_report(db, str(DAY), summaries)
    return list(sent)


mail = send()
ok("se envía a todos los destinatarios", len(mail) == 1 and mail[0][2] == ["a@example.com", "b@example.com"] and str(DAY) in mail[0][0], mail)
html = mail[0][1]
ok("trae a cada empleado con su estado y su hora de entrada", "Puntual PRUEBA" in html and "06:55:00" in html and "Ausente PRUEBA" in html and "Ausen" in html.split("Ausente PRUEBA")[1], html)
config.alert_admin_daily_report = False
db.commit()
ok("con el reporte apagado no se envía", send() == [])
config.alert_admin_daily_report, config.email_alerts_recipients = True, " , "
db.commit()
ok("sin destinatarios tampoco", send() == [])
db.close()
finish()
