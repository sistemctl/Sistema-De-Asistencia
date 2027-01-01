"""
Modelos ORM de SQLAlchemy.
Tablas: users, departments, employees, attendance_records, device_config, sync_logs
"""
from datetime import datetime
from sqlalchemy import (
    Boolean, Column, Date, DateTime, Float, ForeignKey, Index,
    Integer, String, Text, Table, UniqueConstraint, false
)
from sqlalchemy.orm import relationship

from backend.config import APP_NAME
from backend.database import Base
from backend.permissions import BY_AREA, NAMES, by_area, complete, role_name


# Áreas de cada Jefe de área. Al eliminar el departamento o la cuenta se borra su fila
user_areas = Table(
    "user_areas", Base.metadata,
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("department_id", ForeignKey("departments.id", ondelete="CASCADE"), primary_key=True),
)


class CustomRole(Base):
    """Roles que crea un administrador, y sus cambios a los de backend/permissions.py. Las reglas están en backend/services/roles.py."""
    __tablename__ = "custom_roles"

    id = Column(Integer, primary_key=True)
    name = Column(String(40), unique=True, nullable=False)
    hint = Column(String(200), nullable=False, default="")
    by_area = Column(Boolean, nullable=False, default=False)  # si sus cuentas solo ven a los empleados de sus áreas
    permissions_text = Column("permissions", Text, nullable=False, default="")
    system_id = Column(String(20), unique=True, nullable=True)  # si no es propio: el rol fijo que esta fila cambia
    created_at = Column(DateTime, default=datetime.now)


class User(Base):
    """Usuarios del sistema web (administradores / visualizadores)."""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(150), nullable=False)
    role = Column(String(20), default="viewer")          # los de ROLES, en backend/permissions.py. Decide los límites, también en un rol propio
    custom_role_id = Column(Integer, ForeignKey("custom_roles.id"), nullable=True)
    custom_role = relationship("CustomRole")
    is_active = Column(Boolean, default=True)
    force_password_change = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.now)
    last_login = Column(DateTime, nullable=True)

    permissions_text = Column("permissions", Text, default="")  # los de backend/permissions.py, separados por comas

    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="SET NULL"), nullable=True)  # su ficha: nadie corrige su propia asistencia
    employee = relationship("Employee")
    departments = relationship("Department", secondary=user_areas, order_by="Department.name")

    @property
    def areas(self):
        """Los departamentos que puede ver, o None si los ve todos."""
        return list(self.departments) if by_area(self.role) else None

    @property
    def permissions(self) -> list:
        found = complete(NAMES if self.role == "admin" else (self.permissions_text or "").split(","))
        return [p for p in found if p in BY_AREA] if by_area(self.role) else found

    @property
    def role_name(self) -> str:
        return self.custom_role.name if self.custom_role else role_name(self.role)

    @property
    def role_id(self) -> str:
        """El rol como lo nombran las pantallas: «viewer», o «custom_3» si es propio."""
        return f"custom_{self.custom_role.id}" if self.custom_role and not self.custom_role.system_id else self.role

    @permissions.setter
    def permissions(self, keys):
        self.permissions_text = ",".join(complete(keys))


class Department(Base):
    """Departamentos / áreas de la empresa."""
    __tablename__ = "departments"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False)
    description = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    employees = relationship("Employee", back_populates="department")


class Position(Base):
    """Cargos / puestos de la empresa."""
    __tablename__ = "positions"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False)
    description = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    employees = relationship("Employee", back_populates="position")


class Schedule(Base):
    """Horarios / turnos de trabajo asignables a empleados."""
    __tablename__ = "schedules"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False)
    shift_type = Column(String(30), default="continuous", nullable=False)  # continuous / split / flexible
    work_start_time = Column(String(5), default="07:00")  # HH:MM
    work_end_time = Column(String(5), default="18:00")     # HH:MM
    lunch_start_time = Column(String(5), nullable=True)   # HH:MM
    lunch_end_time = Column(String(5), nullable=True)     # HH:MM
    work_days = Column(String(100), default="1,2,3,4,5", nullable=False) # Lunes a Viernes (1=Lunes, 7=Domingo)
    # Marcar tardanza en entrada y regreso de almuerzo (jornada partida), con tolerancia propia
    mark_late_entries = Column(Boolean, default=False, nullable=False)
    late_tolerance_minutes = Column(Integer, default=0, nullable=False)
    entry_cutoff_time = Column(String(5), nullable=True)  # HH:MM; sin marcar antes de esta hora = "Sin marcar entrada"
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    employees = relationship("Employee", back_populates="schedule")


class ReferenceShift(Base):
    """Turnos habituales de la clínica. Dan nombre al turno de quien no tiene horas fijas; no cambian ninguna hora ni tardanza."""
    __tablename__ = "reference_shifts"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(60), unique=True, nullable=False)
    start_time = Column(String(5), nullable=False)  # HH:MM
    end_time = Column(String(5), nullable=False)    # HH:MM; antes de la entrada = termina al día siguiente
    is_active = Column(Boolean, default=False, nullable=False)

    @property
    def minutes(self) -> int:
        start, end = (int(t[:2]) * 60 + int(t[3:]) for t in (self.start_time, self.end_time))
        return (end - start) % 1440 or 1440


class ShiftConfirmation(Base):
    """Dos marcaciones que alguien confirmó como la entrada y la salida del mismo turno. Solo para quien no tiene horas fijas."""
    __tablename__ = "shift_confirmations"

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True)
    start_time = Column(DateTime, nullable=False)  # hora exacta de cada marcación
    end_time = Column(DateTime, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    employee = relationship("Employee")
    user = relationship("User")


class Employee(Base):
    """Empleados registrados en el sistema."""
    __tablename__ = "employees"

    id = Column(Integer, primary_key=True, index=True)
    employee_code = Column(String(50), unique=True, nullable=False, index=True)  # Código empresa
    device_user_id = Column(String(50), nullable=True)   # ID en el dispositivo Hikvision
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)
    email = Column(String(150), nullable=True)
    phone = Column(String(30), nullable=True)
    position_id = Column(Integer, ForeignKey("positions.id"), nullable=True)
    department_id = Column(Integer, ForeignKey("departments.id"), nullable=True)
    schedule_id = Column(Integer, ForeignKey("schedules.id"), nullable=True)
    photo_path = Column(String(500), nullable=True)       # Ruta relativa a uploads/faces/
    card_number = Column(String(50), nullable=True)       # Número de tarjeta M1 o código QR virtual
    qr_enabled = Column(Boolean, default=False)           # Si tiene habilitado el acceso por QR
    is_active = Column(Boolean, default=True)
    inactive_since = Column(Date, nullable=True)          # Último día de trabajo de un inactivo: cuenta en los reportes hasta ese día
    synced_to_device = Column(Boolean, default=False)     # ¿Está registrado en el dispositivo?
    work_start_time = Column(String(5), default="07:00")  # HH:MM
    work_end_time = Column(String(5), default="18:00")
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    department = relationship("Department", back_populates="employees")
    position = relationship("Position", back_populates="employees")
    schedule = relationship("Schedule", back_populates="employees")
    # passive_deletes: la base impide borrar a quien tiene marcas, en vez de dejarlas sin dueño
    attendance_records = relationship("AttendanceRecord", back_populates="employee", passive_deletes="all")

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"


class AttendanceRecord(Base):
    """Registros de asistencia obtenidos del dispositivo."""
    __tablename__ = "attendance_records"

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("employees.id"), nullable=True)
    device_event_id = Column(String(100), nullable=True)       # ID del evento en el dispositivo
    device_user_id = Column(String(50), nullable=True)         # ID del usuario en el dispositivo
    event_time = Column(DateTime, nullable=False, index=True)
    event_type = Column(String(30), default="entry")           # entry | exit | unknown
    auth_method = Column(String(30), nullable=True)            # face | card | face+card
    temperature = Column(Float, nullable=True)                  # Si el dispositivo lo provee
    mask_detected = Column(Boolean, nullable=True)
    is_late = Column(Boolean, default=False)
    device_id = Column(Integer, ForeignKey("device_config.id", ondelete="SET NULL"), nullable=True)  # Equipo donde se marcó
    raw_data = Column(Text, nullable=True)                      # JSON crudo del evento
    created_at = Column(DateTime, default=datetime.now)

    employee = relationship("Employee", back_populates="attendance_records")

    __table_args__ = (
        UniqueConstraint("device_event_id", name="uq_device_event_id"),
        Index("ix_attendance_records_employee_time", "employee_id", "event_time"),
    )


class DeviceConfig(Base):
    """Configuración del dispositivo Hikvision (editable desde la UI)."""
    __tablename__ = "device_config"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(80), nullable=True)
    purpose = Column(String(20), default="attendance", server_default="attendance", nullable=False)  # attendance | access (solo abre la puerta)
    is_active = Column(Boolean, default=True)             # En pausa: no descarga marcas ni recibe cambios
    sync_from = Column(DateTime, nullable=True)           # No traer marcas anteriores a esta fecha
    ip_address = Column(String(50), default="192.168.4.137")
    port = Column(Integer, default=80)
    username = Column(String(100), default="admin")
    password = Column(String(255), default="")
    sync_interval_minutes = Column(Integer, default=5)
    automatic_sync_enabled = Column(Boolean, default=True)
    copy_fingerprints = Column(Boolean, default=False, server_default=false(), nullable=False)  # La revisión diaria le copia las huellas de los demás
    is_online = Column(Boolean, default=False)
    last_check = Column(DateTime, nullable=True)
    last_successful_sync = Column(DateTime, nullable=True)
    total_events_synced = Column(Integer, default=0)
    entry_tolerance_minutes = Column(Integer, default=10)
    exit_tolerance_minutes = Column(Integer, default=10)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class EmployeeDeviceSync(Base):
    """Estado de cada empleado en cada biométrico. Sin fila: nunca se ha enviado a ese equipo."""
    __tablename__ = "employee_device_sync"

    id = Column(Integer, primary_key=True)
    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False)
    device_id = Column(Integer, ForeignKey("device_config.id", ondelete="CASCADE"), nullable=False, index=True)
    synced = Column(Boolean, default=False, nullable=False)
    last_error = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=datetime.now)
    # Está inactivo: el equipo conserva su rostro y sus huellas, pero no lo deja pasar
    blocked = Column(Boolean, default=False, server_default=false(), nullable=False)
    # Lo que de verdad hay en el equipo, según la última revisión. Vacío: no se ha revisado
    in_device = Column(Boolean, nullable=True)
    has_face = Column(Boolean, nullable=True)
    fingers = Column(Integer, nullable=True)
    has_card = Column(Boolean, nullable=True)
    checked_at = Column(DateTime, nullable=True)

    __table_args__ = (UniqueConstraint("employee_id", "device_id", name="uq_employee_device"),)


class DevicePendingDeletion(Base):
    """Usuarios por borrar de un biométrico que no respondió cuando se eliminó al empleado."""
    __tablename__ = "device_pending_deletions"

    id = Column(Integer, primary_key=True)
    device_id = Column(Integer, ForeignKey("device_config.id", ondelete="CASCADE"), nullable=False, index=True)
    device_user_id = Column(String(50), nullable=False)
    created_at = Column(DateTime, default=datetime.now)


class DeviceFingerDeletion(Base):
    """Huellas por borrar de un biométrico que no respondió cuando se eliminaron. Mientras tanto no se copian desde él."""
    __tablename__ = "device_finger_deletions"

    id = Column(Integer, primary_key=True)
    device_id = Column(Integer, ForeignKey("device_config.id", ondelete="CASCADE"), nullable=False, index=True)
    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False)
    finger_id = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=datetime.now)

    __table_args__ = (UniqueConstraint("device_id", "employee_id", "finger_id", name="uq_device_finger_deletion"),)


class DeviceAccessDepartment(Base):
    """Áreas que pueden entrar por una terminal de solo acceso."""
    __tablename__ = "device_access_departments"

    id = Column(Integer, primary_key=True)
    device_id = Column(Integer, ForeignKey("device_config.id", ondelete="CASCADE"), nullable=False, index=True)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="CASCADE"), nullable=False)

    __table_args__ = (UniqueConstraint("device_id", "department_id", name="uq_device_department"),)


class DeviceAccessPosition(Base):
    """Cargos que pueden entrar por una terminal de solo acceso, sean del área que sean."""
    __tablename__ = "device_access_positions"

    id = Column(Integer, primary_key=True)
    device_id = Column(Integer, ForeignKey("device_config.id", ondelete="CASCADE"), nullable=False, index=True)
    position_id = Column(Integer, ForeignKey("positions.id", ondelete="CASCADE"), nullable=False)

    __table_args__ = (UniqueConstraint("device_id", "position_id", name="uq_device_position"),)


class DeviceAccessPerson(Base):
    """Excepciones por persona en una terminal de solo acceso. El bloqueo gana siempre."""
    __tablename__ = "device_access_people"

    id = Column(Integer, primary_key=True)
    device_id = Column(Integer, ForeignKey("device_config.id", ondelete="CASCADE"), nullable=False, index=True)
    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False)
    allowed = Column(Boolean, nullable=False)
    until = Column(Date, nullable=True)  # último día de un permiso; vacío: no termina

    __table_args__ = (UniqueConstraint("device_id", "employee_id", name="uq_device_access_person"),)


class AccessRecord(Base):
    """Aperturas de puerta. No cuentan para la asistencia y se conservan aunque se elimine al empleado."""
    __tablename__ = "access_records"

    id = Column(Integer, primary_key=True)
    device_id = Column(Integer, ForeignKey("device_config.id", ondelete="SET NULL"), nullable=True, index=True)
    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="SET NULL"), nullable=True, index=True)
    device_event_id = Column(String(100), nullable=False, unique=True)
    device_user_id = Column(String(50), nullable=True)
    person_name = Column(String(200), nullable=True)
    event_time = Column(DateTime, nullable=False, index=True)
    auth_method = Column(String(30), nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class SyncLog(Base):
    """Historial de sincronizaciones con el dispositivo."""
    __tablename__ = "sync_logs"

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(Integer, ForeignKey("device_config.id", ondelete="SET NULL"), nullable=True)
    started_at = Column(DateTime, default=datetime.now, index=True)
    finished_at = Column(DateTime, nullable=True)
    status = Column(String(20), default="running")   # running | success | error | offline
    events_fetched = Column(Integer, default=0)
    events_new = Column(Integer, default=0)
    error_message = Column(Text, nullable=True)
    is_mock = Column(Boolean, default=False)          # True si fue sincronización simulada


class SystemConfig(Base):
    """Configuración de personalización y parámetros generales del software."""
    __tablename__ = "system_config"

    id = Column(Integer, primary_key=True, index=True)
    system_name = Column(String(100), default=APP_NAME)
    company_name = Column(String(100), default="Hikvision DS-K1T323MBWX")
    logo_path = Column(String(500), nullable=True)
    primary_color = Column(String(30), default="#1e3a5f")
    accent_color = Column(String(30), default="#00e676")
    
    # Información legal: backend/services/legal.py
    rights_holder = Column(String(150), nullable=True)
    legal_name = Column(String(150), nullable=True)      # responsable de los datos personales
    tax_id = Column(String(30), nullable=True)
    privacy_contact = Column(String(150), nullable=True)
    privacy_policy_url = Column(String(300), nullable=True)
    support_contact = Column(String(150), nullable=True)
    privacy_published = Column(Boolean, default=False, server_default=false(), nullable=False)
    privacy_since = Column(Date, nullable=True)          # desde cuándo rige el texto publicado

    # Datos de retención y limpieza (Mantenimiento)
    cleanup_enabled = Column(Boolean, default=False)
    cleanup_time = Column(String(10), default="02:00")
    
    # Configuración de backups automáticos
    backup_dir = Column(String(255), default="backups", nullable=True)
    backup_retention_days = Column(Integer, default=7, nullable=True)
    
    # Tiempos de programación de tareas en segundo plano
    daily_report_time = Column(String(10), default="19:00")
    absences_check_time = Column(String(10), default="11:00")
    
    retention_attendance_days = Column(Integer, default=1825)
    retention_audit_logs_days = Column(Integer, default=365)
    retention_sync_logs_days = Column(Integer, default=30)
    
    cleanup_attendance_enabled = Column(Boolean, default=True)
    cleanup_audit_enabled = Column(Boolean, default=True)
    cleanup_sync_enabled = Column(Boolean, default=True)
    
    bg_base_color = Column(String(30), default="#f8fafc")
    bg_surface_color = Column(String(30), default="#ffffff")
    work_days = Column(String(100), default="1,2,3,4,5") # Lunes a Viernes (1=Lunes, 7=Domingo)
    time_format = Column(String(10), default="24h") # 12h / 24h
    button_style = Column(String(50), default="rounded")
    sidebar_style = Column(String(50), default="dark")
    theme_preset = Column(String(50), default="default")
    card_style = Column(String(50), default="glass")
    enable_mesh_bg = Column(Boolean, default=True)
    
    # ── QR Settings ──
    qr_badge_show_blood_type = Column(Boolean, default=True)
    qr_badge_show_department = Column(Boolean, default=True)
    mobile_qr_portal_enabled = Column(Boolean, default=False)
    
    tolerance_enable = Column(Boolean, default=True)
    entry_tolerance_minutes = Column(Integer, default=10)
    exit_tolerance_minutes = Column(Integer, default=10)
    require_checkin = Column(Boolean, default=True)
    require_checkout = Column(Boolean, default=True)
    
    # Turno normal tardanzas/ausencias
    mark_late_enable = Column(Boolean, default=True)
    mark_late_limit_minutes = Column(Integer, default=0)
    
    mark_absent_if_late_enable = Column(Boolean, default=False)
    mark_absent_if_late_limit_minutes = Column(Integer, default=60)
    
    mark_early_departure_enable = Column(Boolean, default=True)
    mark_early_departure_limit_minutes = Column(Integer, default=0)
    
    mark_absent_if_early_checkout_enable = Column(Boolean, default=False)
    mark_absent_if_early_checkout_limit_minutes = Column(Integer, default=60)
    
    # Sin registros
    no_checkin_enable = Column(Boolean, default=True)
    no_checkin_status = Column(String(20), default="Absent")
    no_checkout_enable = Column(Boolean, default=True)
    no_checkout_status = Column(String(20), default="Absent")
    
    # Turno flexible rango de horas
    flexible_shift_enable = Column(Boolean, default=True)
    flexible_shift_start = Column(String(10), default="09:00:00")
    flexible_shift_end = Column(String(10), default="18:00:00")

    # Resumen para nómina: las horas de noche y el máximo semanal. Los confirma quien liquida
    night_start = Column(String(5), default="19:00", server_default="19:00", nullable=False)
    night_end = Column(String(5), default="06:00", server_default="06:00", nullable=False)
    weekly_hours = Column(Integer, default=42, server_default="42", nullable=False)
    
    # Configuración de Correo SMTP y Alertas
    smtp_host = Column(String(100), default="smtp.gmail.com", nullable=True)
    smtp_port = Column(Integer, default=587, nullable=True)
    smtp_username = Column(String(150), nullable=True)
    smtp_password = Column(String(255), nullable=True)
    smtp_use_tls = Column(Boolean, default=True)
    email_notifications_enabled = Column(Boolean, default=False)
    email_alerts_recipients = Column(String(500), nullable=True)
    
    # Notificaciones Específicas
    alert_device_offline = Column(Boolean, default=True)
    alert_employee_lateness = Column(Boolean, default=True)
    alert_admin_daily_report = Column(Boolean, default=True)

    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class EmployeeDailySchedule(Base):
    """Asignación de turnos y descansos diarios para empleados (turnos rotativos)."""
    __tablename__ = "employee_daily_schedules"

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)
    schedule_id = Column(Integer, ForeignKey("schedules.id", ondelete="SET NULL"), nullable=True)
    is_off = Column(Boolean, default=False, nullable=False) # Si es verdadero, indica descanso obligatorio

    employee = relationship("Employee")
    schedule = relationship("Schedule")

    __table_args__ = (
        UniqueConstraint("employee_id", "date", name="uq_emp_date"),
    )


class Holiday(Base):
    """Días festivos nacionales y personalizados de la empresa."""
    __tablename__ = "holidays"

    id = Column(Integer, primary_key=True, index=True)
    date = Column(Date, unique=True, nullable=False, index=True)
    name = Column(String(150), nullable=False)
    is_active = Column(Boolean, default=True)  # True = es festivo/descanso, False = la empresa labora con normalidad
    is_custom = Column(Boolean, default=False) # True = agregado manualmente por el administrador
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class EmployeeLeave(Base):
    """Registro de novedades: vacaciones, incapacidades, licencias, etc."""
    __tablename__ = "employee_leaves"

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True)
    leave_type = Column(String(50), nullable=False)  # 'vacation', 'medical', 'paid_leave', 'unpaid_leave', 'suspension'
    start_date = Column(Date, nullable=False, index=True)
    end_date = Column(Date, nullable=False, index=True)
    description = Column(String(500), nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    employee = relationship("Employee")


class AttendanceJustification(Base):
    """Justificaciones individuales de faltas o retardos por día y empleado."""
    __tablename__ = "attendance_justifications"

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)
    justification_type = Column(String(50), nullable=False)  # 'absence', 'lateness', 'other'
    reason = Column(String(500), nullable=False)
    override_status = Column(String(50), nullable=False)      # 'present', 'on_time'
    document_path = Column(String(500), nullable=True)        # Ruta relativa a uploads/justifications/
    created_at = Column(DateTime, default=datetime.now)

    employee = relationship("Employee")

    __table_args__ = (
        UniqueConstraint("employee_id", "date", name="uq_emp_justification_date"),
    )


class CorrectionRequest(Base):
    """Corrección de asistencia que alguien pide y otra cuenta aprueba. No cambia ningún cálculo hasta que se aprueba."""
    __tablename__ = "correction_requests"

    id = Column(Integer, primary_key=True)
    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(20), nullable=False)                 # los de KINDS, en backend/services/corrections.py
    data = Column(Text, nullable=False)                       # lo que se registrará, en JSON
    reason = Column(String(500), nullable=False)
    status = Column(String(20), nullable=False, default="pending", index=True)  # 'pending', 'approved', 'rejected', 'cancelled'
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)
    decided_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    note = Column(String(500), nullable=True)                 # por qué se rechazó

    employee = relationship("Employee")
    user = relationship("User", foreign_keys=[user_id])
    decider = relationship("User", foreign_keys=[decided_by])


class AuditLog(Base):
    """Registro de acciones administrativas (Audit Logs) para trazabilidad de seguridad."""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    action = Column(String(100), nullable=False, index=True)      # e.g., 'CREATE_EMPLOYEE', 'UPDATE_SETTINGS'
    entity = Column(String(100), nullable=False, index=True)      # e.g., 'Employee', 'SystemConfig'
    entity_id = Column(String(100), nullable=True)                # El ID del registro afectado (string por si no es numérico)
    details = Column(Text, nullable=True)                         # Información en JSON crudo de lo que cambió
    ip_address = Column(String(50), nullable=True)                # IP desde donde se realizó el cambio
    created_at = Column(DateTime, default=datetime.now, index=True)

    user = relationship("User")



