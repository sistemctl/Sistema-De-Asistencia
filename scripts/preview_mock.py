"""Datos ficticios para `preview_frontend.py --mock`. Ningún nombre corresponde a personas reales."""
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend.permissions import GROUPS, ROLES  # noqa: E402

NOW = datetime.now().replace(microsecond=0)
TODAY = NOW.date()
CREATED = "2026-01-15T08:00:00"

DEPTS = [{"id": i + 1, "name": n, "description": d, "created_at": CREATED} for i, (n, d) in enumerate([
    ("Urgencias", "Atención 24 horas"), ("Enfermería", None), ("Administración", "Oficinas y contabilidad"),
    ("Laboratorio clínico", "Toma de muestras"), ("Servicios generales", None)])]
POSITIONS = [{"id": i + 1, "name": n, "description": d, "created_at": CREATED} for i, (n, d) in enumerate([
    ("Auxiliar de enfermería", None), ("Médico general", None), ("Analista contable", "Área financiera"),
    ("Bacteriólogo", None), ("Auxiliar de servicios generales", None)])]


def _sched(i, name, kind, start, end, ls=None, le=None, days="1,2,3,4,5", late=False, cut=None):
    return dict(id=i, name=name, shift_type=kind, work_start_time=start, work_end_time=end,
                lunch_start_time=ls, lunch_end_time=le, work_days=days, mark_late_entries=late,
                late_tolerance_minutes=5 if late else 0, entry_cutoff_time=cut, created_at=CREATED)


SCHEDULES = [
    _sched(1, "Administrativo", "split", "07:30", "18:00", "12:00", "14:00", late=True, cut="10:00"),
    _sched(2, "Corrido", "continuous", "06:00", "18:00", days="1,2,3,4,5,6,7"),
    _sched(3, "Noche", "continuous", "18:00", "06:00", days="1,2,3,4,5,6,7"),
    _sched(4, "Por marcación", "flexible", "00:00", "00:00", days="1,2,3,4,5,6,7"),
]
NAMES = [("Ana", "Ejemplo Prueba"), ("Bruno", "Muestra Demo"), ("Carla", "Ficticia Modelo"), ("Diego", "Prueba Ensayo"),
         ("Elena", "Demo Ejemplo"), ("Fabio", "Modelo Muestra"), ("Gloria Patricia", "Ensayo de la Demostración"),
         ("Hugo", "Ejemplo Demo"), ("Irene", "Prueba Muestra"), ("Jaime", "Demo Ficticio"), ("Karen", "Muestra Ejemplo"),
         ("Luis", "Ensayo Prueba"), ("Marta", "Modelo Demo"), ("Nicolás", "Ejemplo Ensayo")]
EMPLOYEES = []
for _i, (_f, _l) in enumerate(NAMES):
    EMPLOYEES.append(dict(
        id=_i + 1, employee_code=str(100001 + _i * 37), device_user_id=str(100001 + _i * 37), first_name=_f, last_name=_l,
        full_name=f"{_f} {_l}", email=f"demo{_i + 1}@example.com" if _i % 3 else None, phone="3000000000" if _i % 2 else None,
        position_id=_i % 5 + 1, position=POSITIONS[_i % 5], department_id=_i % 5 + 1, department=DEPTS[_i % 5],
        schedule_id=None if _i == 9 else _i % 4 + 1, schedule=None if _i == 9 else SCHEDULES[_i % 4], photo_path=None,
        card_number=str(9000 + _i) if _i % 4 == 0 else None, qr_enabled=_i % 4 == 0, is_active=_i != 12,
        synced_to_device=_i % 5 != 3, work_start_time="07:00", work_end_time="18:00", created_at=CREATED))

SETTINGS = dict(
    system_name="Control de Asistencia", company_name="Clínica Demostración", logo_path=None, primary_color="#2563eb",
    accent_color="#475569", bg_base_color="#f8fafc", bg_surface_color="#ffffff", work_days="1,2,3,4,5", time_format="24h",
    tolerance_enable=True, entry_tolerance_minutes=10, exit_tolerance_minutes=10, require_checkin=True, require_checkout=True,
    mark_late_enable=True, mark_late_limit_minutes=5, mark_absent_if_late_enable=False, mark_absent_if_late_limit_minutes=60,
    mark_early_departure_enable=True, mark_early_departure_limit_minutes=0, mark_absent_if_early_checkout_enable=False,
    mark_absent_if_early_checkout_limit_minutes=60, no_checkin_enable=True, no_checkin_status="Absent",
    no_checkout_enable=True, no_checkout_status="Absent", flexible_shift_enable=True, flexible_shift_start="09:00:00",
    flexible_shift_end="18:00:00", smtp_host="smtp.example.com", smtp_port=587, smtp_username="demo@example.com",
    smtp_password="", smtp_use_tls=True, email_notifications_enabled=False, email_alerts_recipients="demo@example.com",
    alert_device_offline=True, alert_employee_lateness=True, alert_admin_daily_report=True, cleanup_enabled=False,
    cleanup_time="02:00", retention_attendance_days=1825, retention_audit_logs_days=365, retention_sync_logs_days=30,
    cleanup_attendance_enabled=True, cleanup_audit_enabled=True, cleanup_sync_enabled=True, qr_badge_show_blood_type=True,
    qr_badge_show_department=True, mobile_qr_portal_enabled=False, daily_report_time="19:00", absences_check_time="11:00",
    backup_dir="backups", backup_retention_days=7, button_style="rounded", sidebar_style="dark", theme_preset="light",
    card_style="glass", enable_mesh_bg=True)

def _user(i, name, username, role):
    u = dict(id=i, username=username, full_name=name, role=role, is_active=i != 4, force_password_change=False,
             created_at=CREATED, last_login=None if i == 4 else (NOW - timedelta(hours=i * 5)).isoformat())
    u.update(role_name=ROLES[role]["name"], permissions=ROLES[role]["permissions"])
    return u


USERS = [_user(1, "Usuario Demostración", "admin", "admin"), _user(2, "Gestor de Prueba", "gestor", "hr_admin"),
         _user(3, "Auditor de Prueba", "auditor", "viewer"), _user(4, "Usuario Inactivo", "inactivo", "viewer")]


def _summary(emp, d, k):
    s = emp["schedule"]
    kind = s["shift_type"] if s else "off"
    absent, late, missing = k % 7 == 3, k % 5 == 1, k % 11 == 6
    leave = "vacation" if k % 13 == 9 else None
    at = lambda hm: f"{d.isoformat()}T{hm}:00"
    p = dict(entry_1=None, exit_1=None, entry_2=None, exit_2=None)
    l1 = l2 = 0
    if not absent and not leave:
        if kind == "split":
            p.update(entry_1=None if missing else at("07:52" if late else "07:26"), exit_1=at("12:03"),
                     entry_2=at("14:18" if late else "13:57"), exit_2=at("18:04"))
            if late:
                l1, l2 = 22, 18
        else:
            p.update(entry_1=at("06:41" if late else "05:55"), exit_1=None if missing else at("18:02"))
    present = any(p.values())
    just = None
    if absent and k % 2:
        just = dict(id=1, justification_type="absence", reason="Cita médica de prueba", override_status="present", document_path=None)
    return dict(employee_id=emp["id"], employee_name=emp["full_name"], employee_code=emp["employee_code"],
                department=emp["department"]["name"], photo_path=None, date=d.isoformat(), schedule_type=kind, punches=p,
                auth_methods={a: ("face" if v else None) for a, v in p.items()}, total_raw_events=sum(map(bool, p.values())),
                is_present=present or bool(just), is_late=late and present, missing_punches=missing and present,
                hours_worked=8.5 if present else None, hours_worked_str="8 h 30 min" if present else "-", is_holiday=False,
                leave_type=leave, is_early_exit=False, is_off=False, mark_late_entries=kind == "split",
                missing_entry_1=kind == "split" and missing and present, late_entry_1_minutes=l1, late_entry_2_minutes=l2,
                justification=just)


def _page(items, q, size_key="page_size"):
    page, size = int(q.get("page", 1)), int(q.get(size_key, 50))
    return dict(total=len(items), page=page, page_size=size, pages=max(1, -(-len(items) // size)),
                items=items[(page - 1) * size:page * size])


def _summaries():
    return [_summary(e, TODAY - timedelta(days=d), i + d * 3) for d in range(6) for i, e in enumerate(EMPLOYEES)]


def _details(kind):
    base = [dict(employee_code=e["employee_code"], full_name=e["full_name"], department=e["department"]["name"],
                 position=e["position"]["name"]) for e in EMPLOYEES[:8]]
    for i, r in enumerate(base):
        r.update(check_in="07:26 AM", delay=f"{12 + i} min tarde", leave_type="Vacaciones", status="Activo", total_entries=22,
                 ontime_entries=22 - i, late_entries=i, rate=f"{100 - i * 4.5:.1f}%", sort_rate=100 - i, date=TODAY.isoformat(),
                 schedule_time="07:30", entry_time="07:42 AM", avg_entry="07:28 AM", days_worked=21, total_hours=178.5,
                 avg_daily_hours=8.5, exit_time="05:20 PM", detail="Inasistencia injustificada")
    if kind == "critical_day":
        return [dict(day_name=n, total_entries=60, ontime_entries=52 - i, late_entries=8 + i, rate=f"{86 - i}%")
                for i, n in enumerate(["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"])]
    return base


def _device(i, name, ip, active, synced=True, purpose="attendance"):
    return dict(purpose=purpose, id=i, name=name, ip_address=ip, port=80, username="demo", sync_interval_minutes=5, automatic_sync_enabled=True,
                is_active=active, sync_from=None, is_online=True, last_check=NOW.isoformat(), last_successful_sync=NOW.isoformat() if synced else None,
                total_events_synced=48210 if synced else 0, entry_tolerance_minutes=10, exit_tolerance_minutes=10)


DEVICES = [_device(1, "Entrada principal", "192.0.2.10", True)]
SEND = {}
RULES, SENT = {}, {}


def _allowed(rules):
    return {e["id"] for e in EMPLOYEES if e["is_active"] and (e["department_id"] in rules["department_ids"] or e["id"] in rules["allowed_ids"])} - set(rules["blocked_ids"])


def _access(device, rules=None):
    saved = RULES.get(device["id"], dict(department_ids=[], position_ids=[], allowed_ids=[], blocked_ids=[], until={}))
    rules, sent = {k: (rules or saved).get(k, saved[k]) for k in saved}, SENT.get(device["id"], set())
    before, after = _allowed(saved), _allowed(rules)
    names = {e["id"]: e["full_name"] for e in EMPLOYEES}
    people = [dict(id=e["id"], code=e["employee_code"], name=e["full_name"], department=e["department"]["name"], synced=e["id"] in sent, error=None,
                   reason="Permiso individual" if e["id"] in rules["allowed_ids"] else "Por su departamento", no_credential=e["id"] % 7 == 0)
              for e in EMPLOYEES if e["id"] in after]
    return dict(rules, people=people, added=[names[i] for i in after - before], removed=[names[i] for i in before - after], to_withdraw=[names[i] for i in sent - after])


def _accesses(q):
    doors = [d for d in DEVICES if d["purpose"] == "access" and q.get("device_id") in (None, str(d["id"]))]
    rows = [dict(id=n, event_time=(NOW - timedelta(minutes=37 * n)).isoformat(), auth_method=("face", "card", "fingerprint")[n % 3], employee_id=e["id"],
                 code=e["employee_code"], name=e["full_name"], department=e["department"]["name"], door=doors[n % len(doors)]["name"])
            for n in range(130) for e in [EMPLOYEES[n % len(EMPLOYEES)]] if doors]
    rows = [r for r in rows if q.get("search", "").lower() in (r["name"] + r["code"]).lower()]
    skip = int(q.get("skip", 0))
    return dict(total=len(rows), items=rows[skip:skip + int(q.get("limit", 50))])


def _send_state():
    """Envío ficticio: avanza con el tiempo, 20 personas por segundo."""
    if not SEND:
        return dict(status="idle")
    total = SEND["total"]
    done = min(total, int((datetime.now() - SEND["start"]).total_seconds() * 20))
    if SEND.get("stop") is not None:
        done = min(done, SEND["stop"])
    status = "done" if done == total else "stopped" if SEND.get("stop") is not None else "running"
    failed = int(total > 1 and done > 20)
    return dict(status=status, step="Enviando…" if status == "running" else "", total=total, done=done, users=0, photos=min(done, 6), failed=failed,
                fingerprints=max(0, done - 6) if total > 1 else done,
                errors=["Bruno Muestra Demo: El dispositivo rechazó la foto: el rostro es demasiado pequeño"] if failed else [])


REPORT = dict(model="DS-DEMO-02", firmware="V0.0.0", serial="DEMO-0002", capacity=1000, users=361, faces=343, fingerprints=0,
              clock="2015-01-01T06:53:33+08:00", clock_ok=False, matched=360, conflicts=[], unknown=[dict(code="900001", name="Visitante Demo")],
              missing=0, missing_faces=6, employees=346)


def get(path, q):
    if path == "/api/settings/public" or path == "/api/settings":
        return SETTINGS
    if path == "/api/auth/roles":
        return {"roles": [dict(r, id=i) for i, r in ROLES.items()], "groups": [dict(name=g, permissions=[dict(id=i, name=n, needs=d) for i, (n, d) in items.items()]) for g, items in GROUPS.items()]}
    if path == "/api/auth/users":
        return USERS
    if path == "/api/auth/me":
        return USERS[0]
    device = next((d for d in DEVICES if str(d["id"]) == q.get("device_id")), DEVICES[0])
    if path == "/api/device/status":
        return dict(**{k: device[k] for k in ("id", "name", "is_active", "is_online", "ip_address", "last_check", "last_successful_sync", "total_events_synced", "purpose")},
                    is_mock_mode=False, devices=[{k: d[k] for k in ("id", "name", "is_active", "is_online", "purpose")} for d in DEVICES])
    if path == "/api/device/config":
        return device
    if path == "/api/access":
        return _accesses(q)
    if path == "/api/access/doors":
        return [dict(id=d["id"], name=d["name"], is_active=d["is_active"], department_ids=_access(d)["department_ids"]) for d in DEVICES if d["purpose"] == "access"]
    if path.startswith("/api/device/devices/") and path.endswith("/access"):
        return _access(next(d for d in DEVICES if str(d["id"]) == path.split("/")[4]))
    if path == "/api/device/devices":
        return DEVICES
    if path.startswith("/api/device/devices/") and path.endswith("/send"):
        return _send_state()
    if path == "/api/device/security":
        return dict(mode="faceOrCard", voice_prompt=True, volume=50, offline=False)
    if path == "/api/device/logs":
        return [dict(id=i, started_at=(NOW - timedelta(minutes=5 * i)).isoformat(), finished_at=(NOW - timedelta(minutes=5 * i - 1)).isoformat(),
                     status="error" if i == 4 else "success", events_fetched=i % 3, events_new=i % 2,
                     error_message="Tiempo de espera agotado" if i == 4 else None, is_mock=False) for i in range(1, 13)]
    if path == "/api/dashboard/kpis":
        areas = [dict(id=d["id"], name=d["name"], total=20, ontime=14, late=2, absent=1, pending=1, unmarked=2, off=0) for d in DEPTS]
        return dict(target_date=q.get("date", TODAY.isoformat()), total_employees=346, today_present=287, departments=areas,
                    groups=dict(ontime=269, late=18, absent=12, pending=9, unmarked=32, off=6))
    if path == "/api/dashboard/attention":
        return dict(missing=dict(department=4, position=0, schedule=1, photo=3), silent=2, silent_days=30, offline=[])
    if path == "/api/dashboard/weekly":
        days = [TODAY - timedelta(days=i) for i in range(6, -1, -1)]
        return dict(labels=[d.strftime("%a %d/%m") for d in days], ontime=[270, 274, 282, 254, 136, 93, 269], late=[21, 14, 19, 25, 6, 3, 18],
                    absent=[15, 18, 9, 27, 4, 0, 12], pending=[0] * 6 + [9], unmarked=[36, 34, 30, 35, 60, 70, 32], off=[4, 6, 6, 5, 140, 180, 6])
    if path == "/api/dashboard/recent-events":
        return [dict(employee_name=e["full_name"], employee_code=e["employee_code"], event_time=(NOW - timedelta(minutes=4 * i)).isoformat(),
                     event_type="exit" if i % 3 == 2 else "entry", auth_method=["face", "fingerprint", "card"][i % 3], photo_path=None, is_late=i == 1,
                     department=e["department"]["name"]) for i, e in enumerate(EMPLOYEES[:int(q.get("limit", 8))])]
    if path == "/api/dashboard/kpis/details" or path == "/api/reports/analytics/details":
        return _details(q.get("type"))
    if path == "/api/employees/departments":
        return DEPTS
    if path == "/api/employees/positions":
        return POSITIONS
    if path == "/api/employees/daily-schedules":
        start = date.fromisoformat(q["start_date"])
        return [dict(id=i * 10 + d, employee_id=i + 1, date=(start + timedelta(days=d)).isoformat(), schedule_id=None if d == 6 else (i + d) % 3 + 1,
                     is_off=d == 6, schedule=None if d == 6 else SCHEDULES[(i + d) % 3]) for i in range(5) for d in range(7)]
    if path == "/api/employees":
        items = [e for e in EMPLOYEES if q.get("search", "").lower() in (e["full_name"] + e["employee_code"]).lower()]
        skip = int(q.get("skip", 0))
        return items[skip:skip + int(q.get("limit", 50))]
    if path.startswith("/api/employees/"):
        emp = next((e for e in EMPLOYEES if str(e["id"]) == path.split("/")[3]), None)
        if path == "/api/employees/device-options" or (emp and path.endswith("/devices")):
            return [dict(id=d["id"], name=d["name"], purpose=d["purpose"], is_active=d["is_active"], department_ids=r["department_ids"], error=None,
                         allowed=bool(emp) and (not door or emp["id"] in _allowed(r)), present=bool(emp), synced=True, blocked=False,
                         rule=("allow" if emp["id"] in r["allowed_ids"] else "block" if emp["id"] in r["blocked_ids"] else "department") if door and emp else "department" if door else "allow")
                    for d in DEVICES for door in [d["purpose"] == "access"] for r in [_access(d) if door else dict(department_ids=[])]]
        if emp and path.endswith("/devices/live"):
            return [dict(id=d["id"], online=True, present=True, enters=True, face=True, fingerprints=1, card=False) for d in DEVICES]
        if emp and path.endswith("/attendance-summary"):
            return dict(employee=dict(id=emp["id"], employee_code=emp["employee_code"], full_name=emp["full_name"], department=emp["department"]["name"],
                                      position=emp["position"]["name"], schedule=(emp["schedule"] or {}).get("name", "Sin horario"), photo_path=None, is_active=emp["is_active"]),
                        devices=[dict(id=d["id"], name=d["name"], is_active=d["is_active"], allowed=True, present=True, blocked=False, synced=True, error=None) for d in DEVICES if d["purpose"] == "attendance"],
                        doors=[dict(id=d["id"], name=d["name"], allowed=True, synced=True, reason="Por su departamento") for d in DEVICES if d["purpose"] == "access" and emp["id"] in _allowed(_access(d))],
                        period=dict(date_from=(TODAY - timedelta(days=29)).isoformat(), date_to=TODAY.isoformat()),
                        stats=dict(total_days=30, days_present=22, days_absent=8, days_late=3, attendance_rate=73.3, total_hours_worked=187.0, avg_hours_per_day=8.5),
                        recent_records=[dict(event_time=(NOW - timedelta(hours=6 * i)).isoformat(), event_type="exit" if i % 2 else "entry",
                                             auth_method=["face", "fingerprint", "card"][i % 3], is_late=i == 2) for i in range(10)])
        return emp
    if path == "/api/schedules":
        return SCHEDULES
    if path.startswith("/api/schedules/"):
        return next((s for s in SCHEDULES if str(s["id"]) == path.split("/")[3]), None)
    if path == "/api/holidays":
        y = q.get("year", str(TODAY.year))
        return [dict(id=i, date=f"{y}-{md}", name=n, is_active=i != 3, is_custom=i == 4) for i, (md, n) in enumerate(
            [("01-01", "Año Nuevo"), ("05-01", "Día del Trabajo"), ("07-20", "Día de la Independencia"), ("12-08", "Inmaculada Concepción"), ("12-31", "Cierre de prueba")])]
    if path == "/api/leaves":
        kinds = ["vacation", "medical", "paid_leave", "unpaid_leave", "suspension"]
        return [dict(id=i + 1, employee_id=e["id"], leave_type=kinds[i], start_date=(TODAY - timedelta(days=i * 4)).isoformat(),
                     end_date=(TODAY + timedelta(days=6 - i * 3)).isoformat(), description="Registro de prueba" if i % 2 else None,
                     created_at=CREATED, updated_at=CREATED, employee=e) for i, e in enumerate(EMPLOYEES[:5])]
    if path == "/api/attendance/daily-summary":
        return _page([_summary(e, TODAY, i) for i, e in enumerate(EMPLOYEES)], q)
    if path == "/api/reports/report":
        return _page(_summaries(), q)
    if path == "/api/reports/analytics/batch":
        kind = q.get("entity_type")
        src = dict(departments=DEPTS, positions=POSITIONS, schedules=SCHEDULES).get(kind, EMPLOYEES)
        return [dict(id=e["id"], name=e.get("full_name") or e["name"], code=e.get("employee_code"), punctuality=f"{97 - i * 3:.1f}%",
                     lates=i * 2, avg_entry="07:28", critical="Lunes" if i % 2 else "Ninguno") for i, e in enumerate(src)]
    if path == "/api/reports/analytics":
        labels = [(TODAY - timedelta(days=i)).strftime("%d/%m") for i in range(29, -1, -1)]
        return dict(kpis=dict(punctuality_rate="91.4%", punctuality_rate_trend=2.3, total_lates=142, total_lates_trend=-11, avg_entry_time="07:28",
                              avg_entry_time_trend=-95, critical_day="Lunes", absence_rate="6.2%", absence_rate_trend=0.8, hours_worked="24310.5h",
                              hours_worked_trend=310.2, early_exits=37, early_exits_trend=4),
                    distribution=dict(ontime=5210, late=142, absent=388, leaves=64),
                    trend=dict(labels=labels, present=[270 + (i * 7) % 30 - (150 if i % 7 > 4 else 0) for i in range(30)], late=[8 + i % 9 for i in range(30)]))
    if path == "/api/audit":
        acts = [("CREATE", "Employee"), ("UPDATE", "SystemConfig"), ("DEVICE_CONTROL", "Device"), ("DELETE", "Department"), ("OTRA_ACCION", "OtroModulo")]
        return _page([dict(id=i, user_id=1, action=acts[i % 5][0], entity=acts[i % 5][1], entity_id=str(i), details="Registro de prueba actualizado",
                           ip_address="192.0.2.25", created_at=(NOW - timedelta(hours=i)).isoformat(), user=USERS[0]) for i in range(1, 31)], q, "limit")
    if path == "/api/backup/browse-directories":
        return dict(current_path="/demo", parent_path="/", subdirectories=[dict(name="respaldos", path="/demo/respaldos")])
    return None


def write(method, path, body):
    if path == "/api/auth/login":
        return dict(access_token="demo", token_type="bearer", user=USERS[0])
    data = json.loads(body) if body[:1] == b"{" else {}
    parts = path.split("/")
    if path.startswith("/api/device/devices/") and path.endswith(("/inspect", "/review")):
        cfg = next((d for d in DEVICES if str(d["id"]) == parts[4]), data)
        door = cfg.get("purpose") == "access"
        return dict(REPORT, purpose=cfg.get("purpose"), extra=12 if door else 0, missing=0, employees=len(_access(cfg)["people"]) if door and "id" in cfg else 0 if door else 346)
    if path.startswith("/api/device/devices/") and path.endswith("/access/preview"):
        return _access(dict(id=int(parts[4])), data)
    if path.startswith("/api/device/devices/") and path.endswith("/access"):
        result = _access(dict(id=int(parts[4])), data)
        RULES[int(parts[4])] = data
        SENT[int(parts[4])] = {p["id"] for p in result["people"]}
        return result
    if path.endswith("/remove-unknown"):
        return dict(ok=True, removed=len(data["codes"]))
    if path == "/api/device/devices":
        DEVICES.append(_device(max(d["id"] for d in DEVICES) + 1, data["name"], data["ip_address"], False, synced=False, purpose=data.get("purpose", "attendance")))
        SEND.clear()
        return DEVICES[-1]
    if path.startswith("/api/device/devices/"):
        device = next(d for d in DEVICES if str(d["id"]) == parts[4])
        if method == "DELETE":
            DEVICES.remove(device)
            RULES.pop(device["id"], None)
            SENT.pop(device["id"], None)
        elif path.endswith("/stop"):
            SEND["stop"] = _send_state()["done"]
        elif path.endswith("/send"):
            SEND.clear()
            SEND.update(start=datetime.now(), total=len(data.get("employee_ids") or range(106)))
        else:
            device["is_active"] = path.endswith("/activate")
            device["last_successful_sync"] = device["last_successful_sync"] or NOW.isoformat()
        return dict(ok=True, missing=0)
    if path == "/api/device/config" and method == "PUT":
        return dict(status="ok")
    return dict(status="ok", message="Respuesta ficticia", id=1)
