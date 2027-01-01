"""Permisos y roles: qué puede hacer cada cuenta. Este es el único lugar donde se definen; las pantallas los piden al servidor.

Para agregar uno: escribirlo aquí y exigirlo en su ruta con require("…"), de backend/auth.py."""

# grupo → {permiso: (nombre, los que necesita para servir de algo)}
GROUPS = {
    "Empleados": {
        "employees.view": ("Ver empleados", ()),
        "employees.enroll": ("Enrolar rostro, huella y tarjeta", ("employees.view",)),
        "employees.edit": ("Crear, cambiar y eliminar empleados", ("employees.enroll",)),
    },
    "Asistencia": {
        "attendance.view": ("Ver la asistencia", ("employees.view",)),
        "corrections.request": ("Pedir correcciones", ("attendance.view",)),
        "attendance.edit": ("Corregir y justificar la asistencia", ("corrections.request",)),  # y aprobar lo que otros piden
        "leaves.view": ("Ver novedades", ("employees.view",)),
        "leaves.edit": ("Registrar novedades", ("leaves.view",)),
    },
    "Horarios": {
        "schedules.view": ("Ver horarios y turnos", ("leaves.view",)),  # los turnos muestran quién está de vacaciones o incapacidad
        "schedules.edit": ("Programar horarios y turnos", ("schedules.view",)),
        "rules.edit": ("Cambiar reglas de asistencia y festivos", ()),
    },
    "Reportes": {
        "reports.view": ("Ver y descargar reportes", ("attendance.view",)),
        "payroll.view": ("Ver y descargar la nómina", ("attendance.view",)),
        "doors.view": ("Ver el registro de accesos", ("employees.view",)),
    },
    "Terminales": {
        "devices.sync": ("Sincronizar las terminales", ()),
        "devices.edit": ("Configurar las terminales", ("devices.sync", "employees.view")),
        "doors.open": ("Abrir y cerrar puertas a distancia", ("devices.edit",)),
    },
}
NAMES = {key: name for group in GROUPS.values() for key, (name, _) in group.items()}
NEEDS = {key: needs for group in GROUPS.values() for key, (_, needs) in group.items()}


def complete(keys) -> list:
    """Los permisos dados y los que necesitan, en el orden de las pantallas. Los que ya no existen se ignoran."""
    found, pending = set(), [key for key in keys if key in NAMES]
    while pending:
        key = pending.pop()
        if key not in found:
            found.add(key)
            pending.extend(NEEDS[key])
    return [key for key in NAMES if key in found]


# Lo que se le puede dar a una cuenta limitada por áreas. Lo demás es de toda la clínica (terminales, puertas, reglas),
# o permitiría corregir la propia asistencia o pasar empleados de un área a otra
BY_AREA = complete(["schedules.edit", "corrections.request", "reports.view", "payroll.view", "doors.view"])

# Lo que trae marcado cada rol. Después se ajusta en cada cuenta, salvo el administrador, que siempre puede todo.
ROLES = {
    "admin": dict(name="Administrador", hint="Tiene acceso a todo, incluidas las cuentas, las copias y la auditoría.", permissions=list(NAMES)),
    "hr_admin": dict(name="Talento Humano", hint="Gestiona empleados, turnos, asistencia, novedades y nómina.", permissions=complete(
        ["employees.edit", "attendance.edit", "leaves.edit", "schedules.edit", "reports.view", "payroll.view", "doors.view", "devices.sync"])),
    "area_head": dict(name="Jefe de área", hint="Programa los turnos, ve la asistencia de sus áreas y pide correcciones.", permissions=complete(["schedules.edit", "corrections.request", "reports.view"]), allowed=BY_AREA),
    "viewer": dict(name="Consulta", hint="Ve empleados, turnos, asistencia y reportes, sin cambiar nada.", permissions=complete(["schedules.view", "reports.view"])),
    "support": dict(name="Soporte técnico", hint="Configura las terminales y enrola al personal, sin ver su asistencia.", permissions=complete(["employees.enroll", "devices.edit"])),
}


def by_area(role: str) -> bool:
    """Si ese rol solo ve a los empleados de las áreas de su cuenta."""
    return "allowed" in ROLES.get(role, {})


def role_name(role: str) -> str:
    return ROLES[role]["name"] if role in ROLES else role


def names(keys) -> str:
    return ", ".join(NAMES[key] for key in NAMES if key in keys)
