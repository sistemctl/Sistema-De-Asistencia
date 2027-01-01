import os
import shutil
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from backend.database import get_db
from backend.auth import get_current_user, require, require_admin
from backend.config import APP_NAME, APP_VERSION
from backend.models import SystemConfig, User
from backend.services import legal

router = APIRouter(prefix="/api/settings", tags=["settings"])

CLOCK = r"^([01]\d|2[0-3]):[0-5]\d$"  # HH:MM


class SettingsUpdateSchema(BaseModel):
    system_name: str
    company_name: str
    primary_color: str
    accent_color: str
    bg_base_color: Optional[str] = None
    bg_surface_color: Optional[str] = None
    work_days: str
    time_format: str
    tolerance_enable: bool
    entry_tolerance_minutes: int
    exit_tolerance_minutes: int
    require_checkin: bool
    require_checkout: bool
    mark_late_enable: bool
    mark_late_limit_minutes: int
    mark_absent_if_late_enable: bool
    mark_absent_if_late_limit_minutes: int
    mark_early_departure_enable: bool
    mark_early_departure_limit_minutes: int
    mark_absent_if_early_checkout_enable: bool
    mark_absent_if_early_checkout_limit_minutes: int
    no_checkin_enable: bool
    no_checkin_status: str
    no_checkout_enable: bool
    no_checkout_status: str
    flexible_shift_enable: bool
    flexible_shift_start: str
    flexible_shift_end: str
    smtp_host: Optional[str] = "smtp.gmail.com"
    smtp_port: Optional[int] = 587
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_use_tls: Optional[bool] = True
    email_notifications_enabled: Optional[bool] = False
    email_alerts_recipients: Optional[str] = None
    alert_device_offline: Optional[bool] = True
    alert_employee_lateness: Optional[bool] = True
    alert_admin_daily_report: Optional[bool] = True
    cleanup_enabled: Optional[bool] = False
    cleanup_time: Optional[str] = "02:00"
    retention_attendance_days: Optional[int] = 1825
    retention_audit_logs_days: Optional[int] = 365
    retention_sync_logs_days: Optional[int] = 30
    cleanup_attendance_enabled: Optional[bool] = True
    cleanup_audit_enabled: Optional[bool] = True
    cleanup_sync_enabled: Optional[bool] = True
    qr_badge_show_blood_type: Optional[bool] = True
    qr_badge_show_department: Optional[bool] = True
    mobile_qr_portal_enabled: Optional[bool] = False
    daily_report_time: Optional[str] = "19:00"
    absences_check_time: Optional[str] = "11:00"
    backup_dir: Optional[str] = "backups"
    backup_retention_days: Optional[int] = 7
    button_style: Optional[str] = "rounded"
    sidebar_style: Optional[str] = "dark"
    theme_preset: Optional[str] = "default"
    card_style: Optional[str] = "glass"
    enable_mesh_bg: Optional[bool] = True



class SettingsPatchSchema(BaseModel):
    system_name: Optional[str] = None
    company_name: Optional[str] = None
    primary_color: Optional[str] = None
    accent_color: Optional[str] = None
    bg_base_color: Optional[str] = None
    bg_surface_color: Optional[str] = None
    work_days: Optional[str] = None
    time_format: Optional[str] = None
    tolerance_enable: Optional[bool] = None
    entry_tolerance_minutes: Optional[int] = None
    exit_tolerance_minutes: Optional[int] = None
    require_checkin: Optional[bool] = None
    require_checkout: Optional[bool] = None
    mark_late_enable: Optional[bool] = None
    mark_late_limit_minutes: Optional[int] = None
    mark_absent_if_late_enable: Optional[bool] = None
    mark_absent_if_late_limit_minutes: Optional[int] = None
    mark_early_departure_enable: Optional[bool] = None
    mark_early_departure_limit_minutes: Optional[int] = None
    mark_absent_if_early_checkout_enable: Optional[bool] = None
    mark_absent_if_early_checkout_limit_minutes: Optional[int] = None
    no_checkin_enable: Optional[bool] = None
    no_checkin_status: Optional[str] = None
    no_checkout_enable: Optional[bool] = None
    no_checkout_status: Optional[str] = None
    flexible_shift_enable: Optional[bool] = None
    flexible_shift_start: Optional[str] = None
    flexible_shift_end: Optional[str] = None
    night_start: Optional[str] = Field(None, pattern=CLOCK)
    night_end: Optional[str] = Field(None, pattern=CLOCK)
    weekly_hours: Optional[int] = Field(None, ge=1, le=84)
    rights_holder: Optional[str] = Field(None, max_length=150)
    legal_name: Optional[str] = Field(None, max_length=150)
    tax_id: Optional[str] = Field(None, max_length=30)
    privacy_contact: Optional[str] = Field(None, max_length=150)
    privacy_policy_url: Optional[str] = Field(None, max_length=300)
    support_contact: Optional[str] = Field(None, max_length=150)
    privacy_published: Optional[bool] = None
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_use_tls: Optional[bool] = None
    email_notifications_enabled: Optional[bool] = None
    email_alerts_recipients: Optional[str] = None
    alert_device_offline: Optional[bool] = None
    alert_employee_lateness: Optional[bool] = None
    alert_admin_daily_report: Optional[bool] = None
    cleanup_enabled: Optional[bool] = None
    cleanup_time: Optional[str] = None
    retention_attendance_days: Optional[int] = None
    retention_audit_logs_days: Optional[int] = None
    retention_sync_logs_days: Optional[int] = None
    cleanup_attendance_enabled: Optional[bool] = None
    cleanup_audit_enabled: Optional[bool] = None
    cleanup_sync_enabled: Optional[bool] = None
    qr_badge_show_blood_type: Optional[bool] = None
    qr_badge_show_department: Optional[bool] = None
    mobile_qr_portal_enabled: Optional[bool] = None
    daily_report_time: Optional[str] = None
    absences_check_time: Optional[str] = None
    backup_dir: Optional[str] = None
    backup_retention_days: Optional[int] = None
    button_style: Optional[str] = None
    sidebar_style: Optional[str] = None
    theme_preset: Optional[str] = None
    card_style: Optional[str] = None
    enable_mesh_bg: Optional[bool] = None



@router.get("/public")
def get_public_settings(db: Session = Depends(get_db)):
    """Devuelve solo los campos de branding seguros (sin autenticación, para la página de login)."""
    config = db.query(SystemConfig).first()
    if not config:
        return {
            "system_name": APP_NAME,
            "company_name": "Hikvision DS-K1T323MBWX",
            "logo_path": None,
            "primary_color": "#1e3a5f",
            "accent_color": "#00e676",
            "bg_base_color": "#f8fafc",
            "bg_surface_color": "#ffffff",
            "button_style": "rounded",
            "sidebar_style": "dark",
            "theme_preset": "default",
            "card_style": "glass",
            "enable_mesh_bg": True,
            **legal.public(None),
        }
    return {
        **legal.public(config),
        "system_name": config.system_name,
        "company_name": config.company_name,
        "logo_path": config.logo_path,
        "primary_color": config.primary_color,
        "accent_color": config.accent_color,
        "bg_base_color": config.bg_base_color or "#f8fafc",
        "bg_surface_color": config.bg_surface_color or "#ffffff",
        "button_style": getattr(config, "button_style", "rounded") or "rounded",
        "sidebar_style": getattr(config, "sidebar_style", "dark") or "dark",
        "theme_preset": getattr(config, "theme_preset", "default") or "default",
        "card_style": getattr(config, "card_style", "glass") or "glass",
        "enable_mesh_bg": getattr(config, "enable_mesh_bg", True) if getattr(config, "enable_mesh_bg", True) is not None else True,
    }

@router.get("/privacy")
def read_privacy(db: Session = Depends(get_db)):
    """El aviso de privacidad, sin iniciar sesión: los empleados no tienen cuenta."""
    return legal.notice(db.query(SystemConfig).first())


@router.get("/about")
def read_about(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return legal.about(db.query(SystemConfig).first())


# Lo único que cambia quien tiene el permiso de reglas sin ser administrador. El correo decide a quién llegan los reportes, y la
# limpieza borra historial: eso es del administrador.
RULES = {
    "work_days", "time_format", "tolerance_enable", "entry_tolerance_minutes", "exit_tolerance_minutes", "require_checkin", "require_checkout", "mark_late_enable",
    "mark_late_limit_minutes", "mark_absent_if_late_enable", "mark_absent_if_late_limit_minutes", "mark_early_departure_enable", "mark_early_departure_limit_minutes",
    "mark_absent_if_early_checkout_enable", "mark_absent_if_early_checkout_limit_minutes", "no_checkin_enable", "no_checkin_status", "no_checkout_enable", "no_checkout_status",
    "flexible_shift_enable", "flexible_shift_start", "flexible_shift_end", "night_start", "night_end", "weekly_hours",
}
TECHNICAL = ("smtp_", "email_", "backup_", "cleanup_", "retention_", "alert_")  # no le sirven a ninguna pantalla de las demás cuentas


@router.get("")
def read_settings(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    found = {**get_settings(db), **legal.values(db.query(SystemConfig).first()), "app": f"{APP_NAME} {APP_VERSION}"}
    return found if user.role == "admin" else {key: value for key, value in found.items() if not key.startswith(TECHNICAL)}


def get_settings(db: Session) -> dict:
    config = db.query(SystemConfig).first()
    if not config:
        return {
            "system_name": APP_NAME,
            "company_name": "Hikvision DS-K1T323MBWX",
            "logo_path": None,
            "primary_color": "#1e3a5f",
            "accent_color": "#00e676",
            "bg_base_color": "#f8fafc",
            "bg_surface_color": "#ffffff",
            "work_days": "1,2,3,4,5",
            "time_format": "24h",
            "tolerance_enable": True,
            "entry_tolerance_minutes": 10,
            "exit_tolerance_minutes": 10,
            "require_checkin": True,
            "require_checkout": True,
            "mark_late_enable": True,
            "mark_late_limit_minutes": 0,
            "mark_absent_if_late_enable": False,
            "mark_absent_if_late_limit_minutes": 60,
            "mark_early_departure_enable": True,
            "mark_early_departure_limit_minutes": 0,
            "mark_absent_if_early_checkout_enable": False,
            "mark_absent_if_early_checkout_limit_minutes": 60,
            "no_checkin_enable": True,
            "no_checkin_status": "Absent",
            "no_checkout_enable": True,
            "no_checkout_status": "Absent",
            "flexible_shift_enable": True,
            "flexible_shift_start": "09:00:00",
            "flexible_shift_end": "18:00:00",
            "night_start": "19:00",
            "night_end": "06:00",
            "weekly_hours": 42,
            "smtp_host": "smtp.gmail.com",
            "smtp_port": 587,
            "smtp_username": "",
            "smtp_password": "",
            "smtp_use_tls": True,
            "email_notifications_enabled": False,
            "email_alerts_recipients": "",
            "alert_device_offline": True,
            "alert_employee_lateness": True,
            "alert_admin_daily_report": True,
            "cleanup_enabled": False,
            "cleanup_time": "02:00",
            "retention_attendance_days": 1825,
            "retention_audit_logs_days": 365,
            "retention_sync_logs_days": 30,
            "cleanup_attendance_enabled": True,
            "cleanup_audit_enabled": True,
            "cleanup_sync_enabled": True,
            "qr_badge_show_blood_type": True,
            "qr_badge_show_department": True,
            "mobile_qr_portal_enabled": False,
            "daily_report_time": "19:00",
            "absences_check_time": "11:00",
            "backup_dir": "backups",
            "backup_retention_days": 7,
            "button_style": "rounded",
            "sidebar_style": "dark",
            "theme_preset": "default",
            "card_style": "glass",
            "enable_mesh_bg": True
        }
    return {
        "system_name": config.system_name,
        "company_name": config.company_name,
        "logo_path": config.logo_path,
        "primary_color": config.primary_color,
        "accent_color": config.accent_color,
        "bg_base_color": config.bg_base_color or "#f8fafc",
        "bg_surface_color": config.bg_surface_color or "#ffffff",
        "work_days": config.work_days,
        "time_format": config.time_format,
        "tolerance_enable": config.tolerance_enable,
        "entry_tolerance_minutes": config.entry_tolerance_minutes,
        "exit_tolerance_minutes": config.exit_tolerance_minutes,
        "require_checkin": config.require_checkin,
        "require_checkout": config.require_checkout,
        "mark_late_enable": config.mark_late_enable,
        "mark_late_limit_minutes": config.mark_late_limit_minutes,
        "mark_absent_if_late_enable": config.mark_absent_if_late_enable,
        "mark_absent_if_late_limit_minutes": config.mark_absent_if_late_limit_minutes,
        "mark_early_departure_enable": config.mark_early_departure_enable,
        "mark_early_departure_limit_minutes": config.mark_early_departure_limit_minutes,
        "mark_absent_if_early_checkout_enable": config.mark_absent_if_early_checkout_enable,
        "mark_absent_if_early_checkout_limit_minutes": config.mark_absent_if_early_checkout_limit_minutes,
        "no_checkin_enable": config.no_checkin_enable,
        "no_checkin_status": config.no_checkin_status,
        "no_checkout_enable": config.no_checkout_enable,
        "no_checkout_status": config.no_checkout_status,
        "flexible_shift_enable": config.flexible_shift_enable,
        "flexible_shift_start": config.flexible_shift_start,
        "flexible_shift_end": config.flexible_shift_end,
        "night_start": config.night_start,
        "night_end": config.night_end,
        "weekly_hours": config.weekly_hours,
        "smtp_host": config.smtp_host,
        "smtp_port": config.smtp_port,
        "smtp_username": config.smtp_username,
        # Nunca se envía la contraseña real: solo si está configurada
        "smtp_password": "••••••••" if config.smtp_password else "",
        "smtp_use_tls": config.smtp_use_tls,
        "email_notifications_enabled": config.email_notifications_enabled,
        "email_alerts_recipients": config.email_alerts_recipients,
        "alert_device_offline": config.alert_device_offline,
        "alert_employee_lateness": config.alert_employee_lateness,
        "alert_admin_daily_report": config.alert_admin_daily_report,
        "cleanup_enabled": config.cleanup_enabled,
        "cleanup_time": config.cleanup_time,
        "retention_attendance_days": config.retention_attendance_days,
        "retention_audit_logs_days": config.retention_audit_logs_days,
        "retention_sync_logs_days": config.retention_sync_logs_days,
        "cleanup_attendance_enabled": config.cleanup_attendance_enabled,
        "cleanup_audit_enabled": config.cleanup_audit_enabled,
        "cleanup_sync_enabled": config.cleanup_sync_enabled,
        "qr_badge_show_blood_type": config.qr_badge_show_blood_type,
        "qr_badge_show_department": config.qr_badge_show_department,
        "mobile_qr_portal_enabled": config.mobile_qr_portal_enabled,
        "daily_report_time": config.daily_report_time or "19:00",
        "absences_check_time": config.absences_check_time or "11:00",
        "backup_dir": config.backup_dir or "backups",
        "backup_retention_days": config.backup_retention_days if config.backup_retention_days is not None else 7,
        "button_style": getattr(config, "button_style", "rounded") or "rounded",
        "sidebar_style": getattr(config, "sidebar_style", "dark") or "dark",
        "theme_preset": getattr(config, "theme_preset", "default") or "default",
        "card_style": getattr(config, "card_style", "glass") or "glass",
        "enable_mesh_bg": getattr(config, "enable_mesh_bg", True) if getattr(config, "enable_mesh_bg", True) is not None else True
    }

@router.put("")
def update_settings(
    data: SettingsUpdateSchema,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin)
):
    config = db.query(SystemConfig).first()
    if not config:
        config = SystemConfig()
        db.add(config)
        
    config.system_name = data.system_name
    config.company_name = data.company_name
    config.primary_color = data.primary_color
    config.accent_color = data.accent_color
    config.bg_base_color = data.bg_base_color
    config.bg_surface_color = data.bg_surface_color
    config.work_days = data.work_days
    config.time_format = data.time_format
    config.tolerance_enable = data.tolerance_enable
    config.entry_tolerance_minutes = data.entry_tolerance_minutes
    config.exit_tolerance_minutes = data.exit_tolerance_minutes
    config.require_checkin = data.require_checkin
    config.require_checkout = data.require_checkout
    config.mark_late_enable = data.mark_late_enable
    config.mark_late_limit_minutes = data.mark_late_limit_minutes
    config.mark_absent_if_late_enable = data.mark_absent_if_late_enable
    config.mark_absent_if_late_limit_minutes = data.mark_absent_if_late_limit_minutes
    config.mark_early_departure_enable = data.mark_early_departure_enable
    config.mark_early_departure_limit_minutes = data.mark_early_departure_limit_minutes
    config.mark_absent_if_early_checkout_enable = data.mark_absent_if_early_checkout_enable
    config.mark_absent_if_early_checkout_limit_minutes = data.mark_absent_if_early_checkout_limit_minutes
    config.no_checkin_enable = data.no_checkin_enable
    config.no_checkin_status = data.no_checkin_status
    config.no_checkout_enable = data.no_checkout_enable
    config.no_checkout_status = data.no_checkout_status
    config.flexible_shift_enable = data.flexible_shift_enable
    config.flexible_shift_start = data.flexible_shift_start
    config.flexible_shift_end = data.flexible_shift_end
    
    # Guardar campos SMTP
    config.smtp_host = data.smtp_host
    config.smtp_port = data.smtp_port
    config.smtp_username = data.smtp_username
    if data.smtp_password and data.smtp_password != '••••••••' and data.smtp_password.strip() != '':
        config.smtp_password = data.smtp_password
    config.smtp_use_tls = data.smtp_use_tls
    config.email_notifications_enabled = data.email_notifications_enabled
    config.email_alerts_recipients = data.email_alerts_recipients
    
    config.alert_device_offline = data.alert_device_offline
    config.alert_employee_lateness = data.alert_employee_lateness
    config.alert_admin_daily_report = data.alert_admin_daily_report
    
    config.cleanup_enabled = data.cleanup_enabled
    config.cleanup_time = data.cleanup_time
    config.retention_attendance_days = data.retention_attendance_days
    config.retention_audit_logs_days = data.retention_audit_logs_days
    config.retention_sync_logs_days = data.retention_sync_logs_days
    config.cleanup_attendance_enabled = data.cleanup_attendance_enabled
    config.cleanup_audit_enabled = data.cleanup_audit_enabled
    config.cleanup_sync_enabled = data.cleanup_sync_enabled
    config.qr_badge_show_blood_type = data.qr_badge_show_blood_type
    config.qr_badge_show_department = data.qr_badge_show_department
    config.mobile_qr_portal_enabled = data.mobile_qr_portal_enabled
    config.daily_report_time = data.daily_report_time
    config.absences_check_time = data.absences_check_time
    config.backup_dir = data.backup_dir
    config.backup_retention_days = data.backup_retention_days
    config.button_style = data.button_style or "rounded"
    config.sidebar_style = data.sidebar_style or "dark"
    config.theme_preset = data.theme_preset or "default"
    config.card_style = data.card_style or "glass"
    config.enable_mesh_bg = data.enable_mesh_bg if data.enable_mesh_bg is not None else True
    
    db.commit()
    db.refresh(config)

    # Configurar dinámicamente el estado de las tareas del scheduler (pausar/reanudar)
    from backend.services.scheduler import configure_scheduler_jobs
    configure_scheduler_jobs(db)

    from backend.services.audit import log_action
    log_action(db, current_user.id, "UPDATE", "SystemConfig", str(config.id), "Configuración general del sistema actualizada")

    return {"status": "success", "message": "Configuración actualizada correctamente."}


@router.patch("")
def patch_settings(
    data: SettingsPatchSchema,
    db: Session = Depends(get_db),
    current_user: User = Depends(require("rules.edit"))
):
    config = db.query(SystemConfig).first()
    if not config:
        config = SystemConfig()
        db.add(config)
        db.commit()
        db.refresh(config)

    update_dict = data.model_dump(exclude_unset=True)
    if current_user.role != "admin" and set(update_dict) - RULES:
        raise HTTPException(status_code=403, detail="Solo un administrador puede cambiar esa configuración.")
    for field in ("night_start", "night_end", "weekly_hours"):
        if update_dict.get(field, "") is None:
            del update_dict[field]
    if update_dict.get("night_start", config.night_start) == update_dict.get("night_end", config.night_end):
        raise HTTPException(status_code=400, detail="La noche no puede empezar y terminar a la misma hora.")
    legal_change = legal.apply(config, update_dict)
    for field, value in update_dict.items():
        if field == "smtp_password":
            if value and value != '••••••••' and value.strip() != '':
                config.smtp_password = value
        else:
            setattr(config, field, value)
            
    db.commit()
    db.refresh(config)

    # Configurar dinámicamente el estado de las tareas del scheduler (pausar/reanudar)
    from backend.services.scheduler import configure_scheduler_jobs
    configure_scheduler_jobs(db)

    from backend.services.audit import log_action
    log_action(db, current_user.id, "UPDATE", "SystemConfig", str(config.id), legal_change or "Configuración parcial del sistema actualizada")

    return {"status": "success", "message": "Configuración actualizada correctamente."}

@router.post("/manual-cleanup")
def manual_cleanup(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin)
):
    from backend.services.maintenance import cleanup_old_data
    config = db.query(SystemConfig).first()
    if not config:
        raise HTTPException(status_code=404, detail="Configuración no encontrada.")
    
    try:
        deleted_stats = cleanup_old_data(db, config)
        from backend.services.audit import log_action
        log_action(db, current_user.id, "DELETE", "System", "Cleanup", f"Depuración manual ejecutada. Eliminados: {deleted_stats}")
        return {"status": "success", "message": "Depuración manual ejecutada correctamente.", "stats": deleted_stats}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/test-email")
def test_email(
    payload: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin)
):
    recipient = payload.get("recipient")
    if not recipient:
        raise HTTPException(status_code=400, detail="Por favor, especifica el correo destinatario de prueba.")
        
    config = db.query(SystemConfig).first()
    if not config:
        raise HTTPException(status_code=404, detail="Configuración no encontrada. Guarda los cambios primero.")
        
    try:
        from backend.services.email import send_test_email
        send_test_email(config, recipient)
        return {"status": "success", "message": f"Correo de prueba enviado con éxito a {recipient}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"No se pudo enviar el correo: {str(e)}")

@router.post("/logo")
def upload_logo(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin)
):
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in [".png", ".jpg", ".jpeg", ".svg"]:
        raise HTTPException(status_code=400, detail="Formato de archivo no válido. Solo se admiten PNG, JPG, JPEG y SVG.")
        
    logo_dir = os.path.abspath("uploads/logo")
    os.makedirs(logo_dir, exist_ok=True)

    
    filename = f"logo{ext}"
    dest_path = os.path.join(logo_dir, filename)
    
    try:
        with open(dest_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"No se pudo guardar el archivo: {str(e)}")
        
    config = db.query(SystemConfig).first()
    if not config:
        config = SystemConfig()
        db.add(config)
        
    config.logo_path = f"/uploads/logo/{filename}?v={int(os.path.getmtime(dest_path))}"
    db.commit()
    
    return {"status": "success", "logo_path": config.logo_path}
