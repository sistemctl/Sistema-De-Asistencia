/* screens.js — Pantallas con pestañas. Cada pestaña tiene su dirección: #pantalla abre la primera y #pantalla/pestaña las demás */

/* tabs: función que devuelve [id, nombre, dibujar(contenedor)]; lo que no puede ver el usuario se deja en false */
function tabbedPage(base, tabs, { action } = {}) {
  return {
    current: '',
    list: () => tabs().filter(Boolean),

    async render(tab) {
      document.getElementById('pageContent').innerHTML = `
        <div class="tabs-container">${UI.tabs(base, this.list())}${action?.() || ''}</div>
        <div id="tabHost"></div>`;
      await this.openTab(tab);
    },

    async openTab(tab) {
      const list = this.list(), found = list.find(([id]) => id === tab);
      if (tab && !found) history.replaceState(null, '', `#${base}`);
      const [id, , draw] = found || list[0];
      this.current = id;
      UI.markTab(id);
      // Contenedor nuevo cada vez: lo que siga cargando de la pestaña anterior no pisa a esta
      const content = document.createElement('div');
      content.id = 'tabContent';
      document.getElementById('tabHost').replaceChildren(content);
      await draw(content);
    },

    reload() { return this.openTab(this.current); },
  };
}

const AttendanceScreen = tabbedPage('attendance', () => [
  ['records', 'Registros diarios', c => AttendancePage.renderRecords(c)],
  ['recent', 'Últimos movimientos', c => AttendancePage.renderRecent(c)],
], {
  action: () => Auth.canManageEmployees() && `
    <div class="tabs-action">
      <button class="btn btn-primary" onclick="AttendancePage.openManualPunchModal()">${Icons.plus()} Registrar marcación</button>
    </div>`,
});

const SchedulesScreen = tabbedPage('schedules', () => [
  ['catalog', 'Horarios', c => SchedulesPage.renderCatalog(c)],
  ['matrix', 'Turnos por semana', c => SchedulesPage.renderWeeklyMatrix(c)],
  ['calendar', 'Calendario', c => SchedulesPage.renderFullCalendar(c)],
  ['holidays', 'Festivos', () => HolidaysPage.render()],
]);

const AreasScreen = tabbedPage('areas', () => [
  ['departments', 'Departamentos', () => DepartmentsPage.render()],
  ['positions', 'Cargos', () => PositionsPage.render()],
]);

const UsersScreen = tabbedPage('users', () => [
  ['list', 'Usuarios', c => UsersPage.renderList(c)],
  ['matrix', 'Permisos por rol', c => { c.innerHTML = UsersPage.matrix(); }],
]);

const SystemScreen = tabbedPage('system', () => [
  Auth.canManageSettings() && ['rules', 'Reglas de asistencia', () => SystemSettingsPage.render()],
  ...(Auth.isAdmin() ? [
    ['branding', 'Apariencia', c => SystemConfigPage.open('branding', c)],
    ['email_settings', 'Correo', c => SystemConfigPage.open('email_settings', c)],
    ['backup_settings', 'Copias de seguridad', c => SystemConfigPage.open('backup_settings', c)],
    ['scheduler_settings', 'Tareas automáticas', c => SystemConfigPage.open('scheduler_settings', c)],
    ['maintenance', 'Limpieza de datos', c => SystemConfigPage.open('maintenance', c)],
    ['audit', 'Historial de cambios', () => AuditPage.render('tabContent')],
  ] : []),
]);
