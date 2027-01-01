/* audit.js — Historial de cambios hechos por los usuarios del sistema. Se descarga al abrir la pestaña */

const AuditPage = {
  page: 1,

  actions: {
    CREATE: ['Creación', 'green'], UPDATE: ['Cambio', 'blue'], DELETE: ['Eliminación', 'red'],
    DEVICE_CONTROL: ['Control de la terminal', 'purple'], SYNC: ['Sincronización', 'gray'],
    EXPORT: ['Descarga', 'gray'], RESTORE: ['Restauración', 'yellow'],
  },
  entities: {
    Employee: 'Empleados', AttendanceRecord: 'Marcaciones', AttendanceJustification: 'Justificaciones',
    Department: 'Departamentos', Position: 'Cargos', SystemConfig: 'Configuración', Device: 'Terminal biométrica',
    Database: 'Copias de seguridad', System: 'Retención de datos', Schedule: 'Horarios', DailySchedule: 'Turnos por día', User: 'Usuarios y permisos', Role: 'Roles',
    EmployeeLeave: 'Novedades', ShiftConfirmation: 'Turnos confirmados', CorrectionRequest: 'Correcciones pedidas',
  },

  async render(containerId = 'pageContent') {
    const content = document.getElementById(containerId);
    if (!content) return;
    const options = entries => entries.map(([value, name]) => `<option value="${value}">${name}</option>`).join('');

    content.innerHTML = `
      <div class="filter-bar no-search">
        ${UI.filterSheet(`
        <div class="field"><label for="filterAuditAction">Acción</label>
          <select id="filterAuditAction"><option value="">Todas</option>${options(Object.entries(this.actions).map(([k, v]) => [k, v[0]]))}</select></div>
        <div class="field"><label for="filterAuditEntity">Módulo</label>
          <select id="filterAuditEntity"><option value="">Todos</option>${options(Object.entries(this.entities))}</select></div>
        ${UI.rangeField('filterAuditDates')}`, 'AuditPage.clearFilters()')}
        <div class="filter-end">
          <button class="btn btn-secondary hide-mobile" data-clear hidden onclick="AuditPage.clearFilters()">Limpiar</button>
          <button class="btn-icon tall hide-mobile" id="btnRefreshAudit" title="Actualizar" aria-label="Actualizar">${Icons.refresh()}</button>
          <button class="btn btn-secondary" id="btnExportAudit">${Icons.download()} Exportar CSV</button>
        </div>
      </div>
      <div class="table-card">
        <div class="table-wrap">
          <table class="table-auto audit-table">
            <thead><tr><th>Fecha</th><th class="hide-mobile">Usuario</th><th class="hide-mobile">Acción</th><th class="hide-mobile">Módulo</th><th>Detalle</th></tr></thead>
            <tbody id="auditTableBody">${UI.skeletonRows(8, 5)}</tbody>
          </table>
        </div>
        <div class="pagination" id="auditPagination"></div>
      </div>`;

    UI.initRange('filterAuditDates', '', () => this.load(1), { maxDate: 'today' });
    ['filterAuditAction', 'filterAuditEntity']
      .forEach(id => document.getElementById(id).addEventListener('change', () => this.load(1)));
    document.getElementById('btnRefreshAudit').addEventListener('click', () => this.load(this.page));
    document.getElementById('btnExportAudit').addEventListener('click', e => this.exportCsv(e.currentTarget));
    await this.load(1);
  },

  query() {
    const value = id => document.getElementById(id).value;
    const q = new URLSearchParams();
    if (value('filterAuditAction')) q.set('action', value('filterAuditAction'));
    if (value('filterAuditEntity')) q.set('entity', value('filterAuditEntity'));
    const { from, to } = UI.range('filterAuditDates');
    if (from) {
      q.set('date_from', from);
      // El servidor compara con las 00:00 de la fecha: se pide el día siguiente para incluir el elegido
      const end = new Date(to + 'T00:00:00');
      end.setDate(end.getDate() + 1);
      q.set('date_to', UI.isoDate(end));
    }
    return q;
  },

  clearFilters() {
    ['filterAuditAction', 'filterAuditEntity'].forEach(id => { document.getElementById(id).value = ''; });
    UI.setRange('filterAuditDates', '');
    this.load(1);
  },

  async load(page) {
    UI.syncFilters();
    const q = this.query();
    q.set('page', page);
    q.set('limit', 20);
    try {
      const data = await API.get(`/api/audit?${q}`);
      const tbody = document.getElementById('auditTableBody');
      if (!tbody || !data) return;
      this.page = data.page;
      tbody.innerHTML = data.items?.length ? data.items.map(log => this.row(log)).join('')
        : `<tr><td colspan="5">${UI.empty('No hay registros', 'Prueba con otros filtros.')}</td></tr>`;
      document.getElementById('auditPagination').innerHTML = data.items?.length ? UI.pagination(data, 'AuditPage.load') : '';
    } catch (e) {
      console.error(e);
      const tbody = document.getElementById('auditTableBody');
      if (tbody) tbody.innerHTML = `<tr><td colspan="5">${UI.empty('No se pudo cargar la auditoría', UI.esc(e.message))}</td></tr>`;
    }
  },

  row(log) {
    const [name, color] = this.actions[log.action] || [UI.esc(log.action), 'gray'];
    const badge = `<span class="badge badge-${color}">${name}</span>`;
    const entity = this.entities[log.entity] || UI.esc(log.entity);
    const user = log.user ? UI.esc(log.user.full_name) : 'Sistema';
    return `
      <tr>
        <td class="cell-date">${UI.dateTime(log.created_at)}</td>
        <td class="hide-mobile cell-strong">${user}</td>
        <td class="hide-mobile">${badge}</td>
        <td class="hide-mobile">${entity}</td>
        <td class="audit-detail">
          <div class="only-mobile-block audit-mobile">${badge}<div class="cell-note">${user} · ${entity}</div></div>
          ${UI.esc(log.details || '—')}
        </td>
      </tr>`;
  },

  async exportCsv(button) {
    button.disabled = true;
    try {
      await UI.download(`/api/audit/export?${this.query()}`, `auditoria_${UI.isoDate()}.csv`);
      Toast.show('Auditoría exportada', 'success');
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    } finally {
      button.disabled = false;
    }
  },
};
