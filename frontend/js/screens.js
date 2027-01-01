/* screens.js — Pantallas con pestañas. Cada pestaña tiene su dirección, escrita en route.js */

/* tabs: función que devuelve [id, nombre, dibujar(contenedor)]; lo que no puede ver el usuario se deja en false */
function tabbedPage(base, tabs, { action } = {}) {
  return {
    current: '',
    list: () => tabs().filter(Boolean),

    async render(tab) {
      document.getElementById('pageContent').innerHTML = `
        <div class="tabs-container">${UI.tabs(base, this.list())}<div class="tabs-action" id="tabAction"></div></div>
        <div id="tabHost"></div>`;
      await this.openTab(tab);
    },

    async openTab(tab) {
      const list = this.list(), found = list.find(([id]) => id === tab);
      if (tab && !found) Route.set(base);
      const [id, , draw] = found || list[0];
      this.current = id;
      UI.markTab(id);
      // Contenedor nuevo cada vez: lo que siga cargando de la pestaña anterior no pisa a esta
      const content = document.createElement('div');
      content.id = 'tabContent';
      document.getElementById('tabHost').replaceChildren(content);
      // Vaciar antes de dibujar: al recargar, el botón anterior tiene el mismo id que el nuevo
      document.getElementById('tabAction').innerHTML = action?.() || '';
      const drawing = draw(content);
      placeMainActions();
      await drawing;
    },

    reload() { return this.openTab(this.current); },
  };
}

/* En computador el botón principal de cada pestaña va arriba a la derecha; en celular, en su sitio dentro del contenido */
function placeMainActions() {
  const slot = document.getElementById('tabAction');
  if (!slot) return;
  for (const button of document.querySelectorAll('#tabHost [data-main], #tabAction [data-main]')) {
    if (!button.home) button.before(button.home = document.createComment('acción'));
    if (Sidebar.mobile.matches) button.home.after(button);
    else slot.append(button);
  }
}

/* Pestaña cuyo código se descarga la primera vez que se abre: no pesa en la primera carga */
const lazy = (name, draw) => async content => {
  try { await UI.need(name); } catch (e) {
    content.innerHTML = UI.empty('No se pudo abrir esta pestaña', UI.esc(e.message), '<button class="btn btn-secondary" onclick="location.reload()">Intentar de nuevo</button>');
    return;
  }
  if (!content.isConnected) return; // ya se abrió otra
  await draw(content);
  placeMainActions();
};

/* Abre la solicitud de corrección con lo que ya se sabe de esa fila */
const askCorrection = about => UI.need('corrections').then(() => Corrections.ask(about)).catch(e => Toast.show(UI.esc(e.message), 'error'));

const AttendanceScreen = tabbedPage('attendance', () => [
  ['records', 'Control diario', c => AttendancePage.renderRecords(c)],
  ['review', 'Jornadas por revisar', c => ReviewPage.render(c)],
  ['lunch', 'Almuerzo', lazy('lunch', c => LunchPage.render(c))],
  ['recent', 'Últimas marcaciones', c => AttendancePage.renderRecent(c)],
  ['corrections', 'Correcciones', lazy('corrections', c => Corrections.render(c))],
  ['rejected', 'Marcaciones observadas', c => RejectedPage.render(c)],
], {
  action: () => AttendanceScreen.current === 'corrections' ? '' : Auth.can('attendance.edit') && `<button class="btn btn-primary" onclick="AttendancePage.openManualPunchModal()">${Icons.plus()} Registrar marcación</button>` || Auth.can('corrections.request') && `<button class="btn btn-primary" onclick="askCorrection()">${Icons.plus()} Pedir corrección</button>`,
});

const AccessScreen = tabbedPage('access', () => [
  Auth.can('doors.view') && ['history', 'Historial', c => AccessPage.render(c)],
  Auth.can('doors.view') && Auth.can('attendance.view') && ['no_entry', 'Sin marcación de entrada', lazy('doors', c => NoEntryPage.render(c))],
  Auth.can('devices.edit') && ['matrix', 'Permisos por puerta', lazy('doors', c => DoorMatrix.render(c))],
]);

/* Sin puertas todavía: una guía en lugar de tablas vacías */
Object.assign(AccessScreen, {
  tabs: { render: AccessScreen.render, openTab: AccessScreen.openTab },

  async render(tab) {
    if (UI.terminals?.some(d => d.purpose === 'access')) return this.tabs.render.call(this, tab);
    const content = document.getElementById('pageContent');
    content.innerHTML = '<div class="skeleton sk-kpi"></div>';
    const waiting = content.firstElementChild, status = await API.get('/api/device/status').catch(() => null);
    if (!waiting.isConnected) return; // ya se abrió otra pantalla
    if (!status || status.devices.some(d => d.purpose === 'access')) return this.tabs.render.call(this, tab);
    const can = Auth.can('devices.edit'), step = (title, text) => `<li><strong>${title}</strong><span>${text}</span></li>`;
    content.innerHTML = `
      <section class="card door-guide">
        <h3>Aún no hay puertas</h3>
        <p>Aquí se decide quién entra por cada puerta y se ve quién la abrió. Las terminales de asistencia siguen igual.</p>
        <ol>
          ${step('Agregar la terminal', 'Con su dirección IP y su contraseña. Queda en pausa: no cambia nada todavía.')}
          ${step('Elegir quién entra', 'Por departamento, por cargo o con un permiso individual.')}
          ${step('Probar y activar', 'Primero con un empleado. Después se sincronizan los demás.')}
        </ol>
        ${can ? `<button class="btn btn-primary" onclick="Route.go('device'); DevicePage.openAdd('access')">${Icons.plus()} Agregar puerta</button>` : '<p class="cell-muted">Las puertas las agrega quien administra las terminales.</p>'}
      </section>`;
  },

  openTab(tab) { return document.getElementById('tabHost') ? this.tabs.openTab.call(this, tab) : this.render(tab); },
});

const SchedulesScreen = tabbedPage('schedules', () => [
  ...(Auth.can('schedules.view') ? [
    ['catalog', 'Horarios', c => SchedulesPage.renderCatalog(c)],
    ['reference', 'Turnos de referencia', c => ReferenceShiftsPage.render(c)],
    ['plan', 'Cuadro mensual', lazy('plan', c => ShiftPlanPage.render(c))],
    ['matrix', 'Programación semanal', c => SchedulesPage.renderWeeklyMatrix(c)],
    ['calendar', 'Calendario', c => SchedulesPage.renderCalendar(c)],
  ] : []),
  ['holidays', 'Festivos', () => HolidaysPage.render()],
]);

const AreasScreen = tabbedPage('areas', () => [
  ['departments', 'Departamentos', () => DepartmentsPage.render()],
  ['positions', 'Cargos', () => PositionsPage.render()],
]);

const UsersScreen = tabbedPage('users', () => [
  ['list', 'Usuarios', lazy('users', c => UsersPage.renderList(c))],
  ['matrix', 'Roles', lazy('users', c => RolesPage.render(c))],
]);

const SystemScreen = tabbedPage('system', () => [
  Auth.can('rules.edit') && ['rules', 'Reglas de asistencia', () => SystemSettingsPage.render()],
  ...(Auth.isAdmin() ? [
    ['branding', 'Apariencia', c => SystemConfigPage.open('branding', c)],
    ['email_settings', 'Correo', c => SystemConfigPage.open('email_settings', c)],
    ['backup_settings', 'Copias de seguridad', c => SystemConfigPage.open('backup_settings', c)],
    ['scheduler_settings', 'Tareas programadas', c => SystemConfigPage.open('scheduler_settings', c)],
    ['maintenance', 'Retención de datos', c => SystemConfigPage.open('maintenance', c)],
    ['legal', 'Información legal', lazy('legal', c => SystemConfigPage.renderForm(c, Legal.form))],
    ['audit', 'Auditoría', lazy('audit', () => AuditPage.render('tabContent'))],
  ] : []),
]);
