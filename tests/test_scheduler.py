"""Tareas automáticas: se pausan, se reanudan y cambian de hora según la configuración.

Usa una base temporal. Uso: venv/bin/python tests/test_scheduler.py
"""
from simulator import D, M, S, finish, ok

D.Base.metadata.create_all(D.engine)
db = D.SessionLocal()
config = M.SystemConfig(email_notifications_enabled=False, cleanup_enabled=False)
device = M.DeviceConfig(name="Uno", ip_address="127.0.0.1", port=9, username="x", password="x", is_active=False, automatic_sync_enabled=False)
db.add_all([config, device])
db.commit()
S.live.refresh = lambda *a, **k: None
TASKS = ("sync_hikvision", "send_daily_report", "check_daily_absences", "run_daily_cleanup")


def state():
    return {name: S._scheduler.get_job(name).next_run_time is not None for name in TASKS}


def hour(name):
    fields = {f.name: str(f) for f in S._scheduler.get_job(name).trigger.fields}
    return f"{int(fields['hour']):02d}:{int(fields['minute']):02d}"


S.start_scheduler()
try:
    S.configure_scheduler_jobs(db)
    ok("lo desactivado queda en pausa", not any(state().values()), state())

    config.email_notifications_enabled = config.alert_admin_daily_report = config.cleanup_enabled = device.automatic_sync_enabled = True
    config.email_alerts_recipients = "admin@example.com"
    config.absences_check_time, config.daily_report_time, config.cleanup_time = "08:30", "17:15", "04:45"
    db.commit()
    S.configure_scheduler_jobs(db)
    ok("al activarlo se reanuda", all(state().values()), state())
    times = [hour(name) for name in ("check_daily_absences", "send_daily_report", "run_daily_cleanup")]
    ok("cada tarea usa la hora configurada", times == ["08:30", "17:15", "04:45"], times)

    config.email_alerts_recipients = ""
    db.commit()
    S.configure_scheduler_jobs(db)
    ok("sin destinatarios no se buscan ausencias para avisar", state()["check_daily_absences"] is False and state()["run_daily_cleanup"] is True, state())
    ok("la copia de seguridad diaria no se puede pausar", S._scheduler.get_job("auto_backup").next_run_time is not None)
finally:
    S.stop_scheduler()
db.close()
finish()
