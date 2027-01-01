/* route.js — Dirección de cada pantalla: /panel/pantalla y /panel/pantalla/pestaña. Van en inglés, por decisión del administrador.
   Por dentro cada una conserva su nombre corto (device, system/audit); aquí se cambia por el que se ve. */
const Route = {
  base: '/panel',
  names: {
    dashboard: 'dashboard',
    attendance: 'attendance',
    'attendance/review': 'attendance/review',
    'attendance/lunch': 'attendance/lunch',
    'attendance/recent': 'attendance/recent',
    'attendance/corrections': 'attendance/corrections',
    'attendance/rejected': 'attendance/flagged',
    access: 'access',
    'access/no_entry': 'access/no-entry',
    'access/matrix': 'access/permissions',
    employees: 'employees',
    leaves: 'leaves',
    schedules: 'schedules',
    'schedules/reference': 'schedules/reference',
    'schedules/plan': 'schedules/monthly',
    'schedules/matrix': 'schedules/weekly',
    'schedules/calendar': 'schedules/calendar',
    'schedules/holidays': 'schedules/holidays',
    areas: 'departments',
    'areas/positions': 'departments/positions',
    reports: 'reports',
    'reports/records': 'reports/records',
    'reports/payroll': 'reports/payroll',
    device: 'devices',
    'device/access_people': 'devices/authorized',
    'device/people': 'devices/enrollment',
    'device/remote_control': 'devices/remote-control',
    'device/device_settings': 'devices/authentication',
    'device/sync_history': 'devices/history',
    system: 'settings',
    'system/branding': 'settings/branding',
    'system/email_settings': 'settings/email',
    'system/backup_settings': 'settings/backups',
    'system/scheduler_settings': 'settings/tasks',
    'system/maintenance': 'settings/retention',
    'system/legal': 'settings/legal',
    'system/audit': 'settings/audit',
    users: 'users',
    'users/matrix': 'users/roles',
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
