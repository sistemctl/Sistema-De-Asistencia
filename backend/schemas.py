"""
Pydantic schemas para validación de requests y serialización de responses.
"""
import re
from datetime import datetime, date
from typing import Annotated, List, Literal, Optional
from pydantic import BaseModel, BeforeValidator, EmailStr, Field, StringConstraints, field_serializer, field_validator, model_validator

from backend.permissions import NAMES
from backend.services.assets import photo_ref


# ── Auth ──────────────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    username: str
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: "UserOut"

Permissions = List[Literal[tuple(NAMES)]]


class AreaOut(BaseModel):
    id: int
    name: str

    class Config:
        from_attributes = True


class UserEmployee(BaseModel):
    id: int
    employee_code: str
    full_name: str

    class Config:
        from_attributes = True


class UserOut(BaseModel):
    id: int
    username: str
    full_name: str
    role: str
    is_active: bool
    force_password_change: bool = False
    last_login: Optional[datetime] = None
    role_name: str
    role_id: str
    permissions: List[str]
    areas: Optional[List[AreaOut]] = None  # sin ellas ve a todos los empleados
    employee_id: Optional[int] = None
    employee: Optional[UserEmployee] = None

    class Config:
        from_attributes = True

class UserCreate(BaseModel):
    username: str
    password: str
    full_name: str
    role: str = "viewer"  # un rol fijo, o «custom_3» si es propio
    force_password_change: bool = False
    permissions: Optional[Permissions] = None  # sin ellos, los de su rol
    areas: Optional[List[int]] = None
    employee_id: Optional[int] = None

class RoleInput(BaseModel):
    name: str = Field(max_length=40)
    hint: str = Field("", max_length=200)
    by_area: bool = False
    permissions: Permissions
    adjusted: List[int] = []  # cuentas con permisos ajustados que también deben quedar como el rol


class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    password: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    force_password_change: Optional[bool] = None
    permissions: Optional[Permissions] = None
    areas: Optional[List[int]] = None
    employee_id: Optional[int] = None  # 0 la deja sin ficha de empleado




# ── Departments ───────────────────────────────────────────────────────────────

class DepartmentCreate(BaseModel):
    name: str
    description: Optional[str] = None

class DepartmentOut(DepartmentCreate):
    id: int
    created_at: datetime

    class Config:
        from_attributes = True


# ── Positions ─────────────────────────────────────────────────────────────────

class PositionCreate(BaseModel):
    name: str
    description: Optional[str] = None

class PositionOut(PositionCreate):
    id: int
    created_at: datetime

    class Config:
        from_attributes = True


# ── Schedules ─────────────────────────────────────────────────────────────────

def _clean(value):
    """Sin espacios sobrantes; lo vacío es «sin dato»."""
    return (value.strip() or None) if isinstance(value, str) else value


def _required(value):
    if value is None:
        raise ValueError("Este dato no puede quedar vacío")
    return value


def _text(limit: int, required=False):
    limited = Annotated[str, StringConstraints(max_length=limit)]
    if required:
        return Annotated[limited, BeforeValidator(lambda v: _required(_clean(v)))]
    return Annotated[Optional[limited], BeforeValidator(_clean)]


Time = Annotated[str, StringConstraints(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]
OptionalTime = Annotated[Optional[Time], BeforeValidator(_clean)]


class ScheduleCreate(BaseModel):
    name: _text(100, required=True)
    shift_type: Literal["continuous", "split", "flexible"] = "continuous"
    work_start_time: Time = "07:00"
    work_end_time: Time = "18:00"
    lunch_start_time: OptionalTime = None
    lunch_end_time: OptionalTime = None
    work_days: str = "1,2,3,4,5"
    mark_late_entries: bool = False
    late_tolerance_minutes: int = Field(0, ge=0, le=240)
    entry_cutoff_time: OptionalTime = None

    @field_validator("work_days")
    @classmethod
    def check_days(cls, v: str) -> str:
        days = {d.strip() for d in v.split(",") if d.strip()}
        if not days:
            raise ValueError("Elige al menos un día de trabajo")
        if days - set("1234567"):
            raise ValueError("Los días de trabajo van de 1 (lunes) a 7 (domingo)")
        return ",".join(sorted(days))

    @model_validator(mode="after")
    def check_split(self):
        if self.shift_type != "split":
            return self
        if not self.lunch_start_time or not self.lunch_end_time:
            raise ValueError("Completa las horas de almuerzo")
        if not self.work_start_time <= self.lunch_start_time < self.lunch_end_time <= self.work_end_time:
            raise ValueError("El almuerzo debe quedar dentro de la jornada y terminar después de empezar")
        if self.entry_cutoff_time and not self.work_start_time < self.entry_cutoff_time < self.lunch_start_time:
            raise ValueError("La hora límite debe estar entre la entrada y la salida a almorzar")
        return self


class ReferenceShiftIn(BaseModel):
    name: _text(60, required=True)
    start_time: Time
    end_time: Time
    is_active: bool = False

    @model_validator(mode="after")
    def check_length(self):
        start, end = (int(t[:2]) * 60 + int(t[3:]) for t in (self.start_time, self.end_time))
        if not 60 <= (end - start) % 1440 <= 960:
            raise ValueError("El turno debe durar entre 1 y 16 horas")
        return self


class ScheduleUpdate(BaseModel):
    """Cambios parciales. Se validan ya unidos al horario actual, con las reglas de ScheduleCreate."""
    name: Optional[str] = None
    shift_type: Optional[str] = None
    work_start_time: Optional[str] = None
    work_end_time: Optional[str] = None
    lunch_start_time: Optional[str] = None
    lunch_end_time: Optional[str] = None
    work_days: Optional[str] = None
    mark_late_entries: Optional[bool] = None
    late_tolerance_minutes: Optional[int] = None
    entry_cutoff_time: Optional[str] = None


class ReportPunches(BaseModel):
    entry_1: Optional[datetime] = None
    exit_1: Optional[datetime] = None
    entry_2: Optional[datetime] = None
    exit_2: Optional[datetime] = None

class ReportAuthMethods(BaseModel):
    entry_1: Optional[str] = None
    exit_1: Optional[str] = None
    entry_2: Optional[str] = None
    exit_2: Optional[str] = None

class ReportItem(BaseModel):
    employee_id: int
    employee_name: str
    employee_code: str
    department: str
    date: date
    schedule_type: str
    punches: ReportPunches
    auth_methods: Optional[ReportAuthMethods] = None
    total_raw_events: int
    is_present: bool
    is_late: bool
    missing_punches: bool
    period_start: Optional[date] = None  # for weekly/monthly grouping
    period_end: Optional[date] = None

class ReportResponse(BaseModel):
    total: int
    page: int
    page_size: int
    pages: int
    items: List[ReportItem]
    shift_type: Optional[str] = None
    work_start_time: Optional[str] = None
    work_end_time: Optional[str] = None
    lunch_start_time: Optional[str] = None
    lunch_end_time: Optional[str] = None

class ScheduleOut(BaseModel):
    id: int
    name: str
    shift_type: str
    work_start_time: str
    work_end_time: str
    lunch_start_time: Optional[str] = None
    lunch_end_time: Optional[str] = None
    work_days: str
    mark_late_entries: bool = False
    late_tolerance_minutes: int = 0
    entry_cutoff_time: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ── Daily Schedules ───────────────────────────────────────────────────────────

class DailyScheduleOut(BaseModel):
    id: int
    employee_id: int
    date: date
    schedule_id: Optional[int] = None
    is_off: bool
    schedule: Optional[ScheduleOut] = None

    class Config:
        from_attributes = True


class CycleStepInput(BaseModel):
    days: int = Field(ge=0, le=366)
    schedule_id: Optional[int] = None
    is_off: bool = False


class DailyScheduleGenerateInput(BaseModel):
    employee_ids: List[int]
    start_date: date
    end_date: date
    cycle_days_work: Optional[int] = 0
    cycle_nights_work: Optional[int] = 0
    cycle_days_off: Optional[int] = 0
    day_schedule_id: Optional[int] = None
    night_schedule_id: Optional[int] = None
    sequence: Optional[List[CycleStepInput]] = None


class DailyScheduleAssignInput(BaseModel):
    employee_id: int
    date: date
    schedule_id: Optional[int] = None
    is_off: bool = False


# ── Employees ─────────────────────────────────────────────────────────────────

class _EmployeeData(BaseModel):
    email: _text(150) = None
    phone: _text(30) = None
    position_id: Optional[int] = None
    department_id: Optional[int] = None
    schedule_id: Optional[int] = None
    card_number: _text(50) = None


class EmployeeCreate(_EmployeeData):
    employee_code: _text(32, required=True)
    first_name: _text(100, required=True)
    last_name: _text(100, required=True)
    qr_enabled: bool = False
    device_rules: dict[int, Literal["department", "allow", "block"]] = {}
    device_until: dict[int, date] = {}  # último día del permiso en cada puerta
    work_start_time: Time = "07:00"
    work_end_time: Time = "18:00"

    @field_validator('employee_code')
    @classmethod
    def validate_employee_code(cls, v: str) -> str:
        if not re.fullmatch("[0-9]+", v):
            raise ValueError("El código de empleado debe contener únicamente números (dígitos del 0 al 9)")
        return v


class EmployeeUpdate(_EmployeeData):
    """Solo se cambia lo que se envía. Lo obligatorio se puede omitir, pero no enviar vacío."""
    first_name: _text(100, required=True) = None
    last_name: _text(100, required=True) = None
    qr_enabled: bool = None
    work_start_time: Time = None
    work_end_time: Time = None
    is_active: bool = None
    inactive_since: date = None


class EmployeeOut(BaseModel):
    id: int
    employee_code: str
    device_user_id: Optional[str]
    first_name: str
    last_name: str
    full_name: str
    email: Optional[str]
    phone: Optional[str]
    position_id: Optional[int]
    position: Optional[PositionOut]
    department_id: Optional[int]
    department: Optional[DepartmentOut]
    schedule_id: Optional[int]
    schedule: Optional[ScheduleOut]
    photo_path: Optional[str]
    card_number: Optional[str]
    qr_enabled: bool
    is_active: bool
    inactive_since: Optional[date] = None
    synced_to_device: bool
    pending_devices: List[str] = []  # Equipos a los que falta enviarlo, o donde falta impedirle el paso
    open_devices: List[str] = []  # Solo estos últimos: todavía puede pasar sin permiso
    work_start_time: str
    work_end_time: str
    created_at: datetime

    @field_serializer("photo_path")
    def versioned_photo(self, path):
        return photo_ref(path)

    class Config:
        from_attributes = True


# ── Attendance ────────────────────────────────────────────────────────────────

class AttendanceOut(BaseModel):
    id: int
    employee_id: Optional[int]
    employee: Optional[EmployeeOut]
    device_event_id: Optional[str]
    event_time: datetime
    event_type: str
    auth_method: Optional[str]
    temperature: Optional[float]
    is_late: bool
    created_at: datetime

    class Config:
        from_attributes = True

class AttendanceFilter(BaseModel):
    employee_id: Optional[int] = None
    date_from: Optional[datetime] = None
    date_to: Optional[datetime] = None
    event_type: Optional[str] = None
    page: int = 1
    page_size: int = 50


# ── Device Config ─────────────────────────────────────────────────────────────

class DeviceConfigUpdate(BaseModel):
    name: Optional[str] = None
    ip_address: Optional[str] = None
    port: Optional[int] = None
    username: Optional[str] = None
    password: Optional[str] = None
    sync_interval_minutes: Optional[int] = None
    automatic_sync_enabled: Optional[bool] = None
    copy_fingerprints: Optional[bool] = None
    entry_tolerance_minutes: Optional[int] = None
    exit_tolerance_minutes: Optional[int] = None

class DeviceConfigOut(BaseModel):
    id: int
    name: Optional[str] = None
    purpose: str = "attendance"
    is_active: Optional[bool] = True
    sync_from: Optional[datetime] = None
    ip_address: str
    port: int
    username: str
    sync_interval_minutes: int
    automatic_sync_enabled: bool
    copy_fingerprints: bool = False
    is_online: bool
    last_check: Optional[datetime]
    last_successful_sync: Optional[datetime]
    total_events_synced: int
    entry_tolerance_minutes: int
    exit_tolerance_minutes: int

    class Config:
        from_attributes = True

class DeviceStatusOut(BaseModel):
    is_online: bool
    ip_address: str
    last_check: Optional[datetime]
    last_successful_sync: Optional[datetime]
    total_events_synced: int
    is_mock_mode: bool
    device_info: Optional[dict] = None
    id: Optional[int] = None
    name: Optional[str] = None
    is_active: bool = True
    purpose: str = "attendance"
    devices: List[dict] = []


# ── Sync Log ──────────────────────────────────────────────────────────────────

class SyncLogOut(BaseModel):
    id: int
    device_id: Optional[int] = None
    started_at: datetime
    finished_at: Optional[datetime]
    status: str
    events_fetched: int
    events_new: int
    error_message: Optional[str]
    is_mock: bool

    class Config:
        from_attributes = True


# ── Dashboard ─────────────────────────────────────────────────────────────────

class RecentEvent(BaseModel):
    employee_name: str
    event_time: datetime
    event_type: str
    auth_method: Optional[str]
    photo_path: Optional[str]


# ── Holidays ──────────────────────────────────────────────────────────────────

class HolidayOut(BaseModel):
    id: int
    date: date
    name: str
    is_active: bool
    is_custom: bool

    class Config:
        from_attributes = True

class HolidayCreate(BaseModel):
    date: date
    name: str
    is_active: bool = True

class HolidayUpdate(BaseModel):
    name: Optional[str] = None
    is_active: Optional[bool] = None


# ── Employee Leaves (Novedades) ───────────────────────────────────────────────

class LeaveOut(BaseModel):
    id: int
    employee_id: int
    leave_type: str
    start_date: date
    end_date: date
    description: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    employee: Optional[EmployeeOut] = None

    class Config:
        from_attributes = True

class LeaveCreate(BaseModel):
    employee_id: int
    leave_type: str
    start_date: date
    end_date: date
    description: Optional[str] = None

    @model_validator(mode='after')
    def validate_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("La fecha de fin no puede ser anterior a la fecha de inicio")
        return self

class LeaveUpdate(BaseModel):
    leave_type: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    description: Optional[str] = None

    @model_validator(mode='after')
    def validate_dates(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("La fecha de fin no puede ser anterior a la fecha de inicio")
        return self


# ── Attendance Justification (Justificaciones) ────────────────────────────────

class AttendanceJustificationOut(BaseModel):
    id: int
    employee_id: int
    date: date
    justification_type: str
    reason: str
    override_status: str
    document_path: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True

class AttendanceJustificationCreate(BaseModel):
    employee_id: int
    date: date
    justification_type: str  # 'absence', 'lateness', 'other'
    reason: str
    override_status: str     # 'present', 'on_time'


# ── Audit Logs ────────────────────────────────────────────────────────────────

class AuditLogOut(BaseModel):
    id: int
    user_id: Optional[int]
    action: str
    entity: str
    entity_id: Optional[str]
    details: Optional[str]
    ip_address: Optional[str]
    created_at: datetime
    user: Optional[UserOut] = None

    class Config:
        from_attributes = True

class AuditLogCreate(BaseModel):
    user_id: Optional[int] = None
    action: str
    entity: str
    entity_id: Optional[str] = None
    details: Optional[str] = None
    ip_address: Optional[str] = None


