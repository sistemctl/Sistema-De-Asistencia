/* route.js — Dirección de cada pantalla: /panel/pantalla y /panel/pantalla/pestaña.
   Por dentro cada una conserva su nombre corto (device, system/audit); aquí se cambia por el que se ve. */
const Route = {
  base: '/panel',
  names: {
    dashboard: 'inicio',
    attendance: 'asistencia',
    'attendance/review': 'asistencia/por-revisar',
    'attendance/lunch': 'asistencia/almuerzo',
    'attendance/recent': 'asistencia/recientes',
    'attendance/corrections': 'asistencia/correcciones',
    'attendance/rejected': 'asistencia/observadas',
    access: 'accesos',
    employees: 'empleados',
    leaves: 'novedades',
    schedules: 'horarios',
    'schedules/reference': 'horarios/referencia',
    'schedules/plan': 'horarios/cuadro-mensual',
    'schedules/matrix': 'horarios/semana',
    'schedules/calendar': 'horarios/calendario',
    'schedules/holidays': 'horarios/festivos',
    areas: 'departamentos',
    'areas/positions': 'departamentos/cargos',
    reports: 'reportes',
    'reports/records': 'reportes/registros',
    'reports/payroll': 'reportes/nomina',
    device: 'terminales',
    'device/access_people': 'terminales/autorizados',
    'device/people': 'terminales/enrolamiento',
    'device/remote_control': 'terminales/control-remoto',
    'device/device_settings': 'terminales/autenticacion',
    'device/sync_history': 'terminales/historial',
    system: 'configuracion',
    'system/branding': 'configuracion/apariencia',
    'system/email_settings': 'configuracion/correo',
    'system/backup_settings': 'configuracion/copias',
    'system/scheduler_settings': 'configuracion/tareas',
    'system/maintenance': 'configuracion/retencion',
    'system/legal': 'configuracion/legal',
    'system/audit': 'configuracion/auditoria',
    users: 'usuarios',
    'users/matrix': 'usuarios/roles',
  },

  href(page) { return `${this.base}/${this.names[page] || page}`; },

  /* Pantalla abierta, con su nombre corto. Vacío si la dirección no es de ninguna */
  get() {
    const path = location.pathname.toLowerCase().replace(/\/+$/, '');
    if (!path.startsWith(`${this.base}/`)) return location.hash.slice(1); // enlaces guardados de antes: /app#device
    const [page, tab] = path.slice(this.base.length + 1).split('/');
    return this.ids[`${page}/${tab}`] || this.ids[page] || '';
  },

  /* Abrir una pantalla y poder volver atrás */
  go(page) {
    if (this.get() === page) return;
    history.pushState(null, '', this.href(page));
    setTimeout(() => this.changed()); // quien la abre termina primero lo que estaba haciendo
  },

  /* Corregir la dirección sin abrir nada ni sumar un paso a «volver atrás» */
  set(page) {
    if (location.pathname + location.hash !== this.href(page)) history.replaceState(null, '', this.href(page));
  },

  changed() { window.dispatchEvent(new Event('routechange')); },
};
Route.ids = Object.fromEntries(Object.entries(Route.names).map(([page, name]) => [name, page]));

window.addEventListener('popstate', () => Route.changed());
// Los enlaces a otra pantalla no recargan el sistema; con Ctrl, Mayús o el botón del medio se abren aparte
document.addEventListener('click', e => {
  const link = e.target.closest?.(`a[href^="${Route.base}/"]`);
  if (!link || link.target || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
  e.preventDefault();
  Route.go(Route.ids[link.getAttribute('href').slice(Route.base.length + 1)] || 'dashboard');
});
