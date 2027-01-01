/* access.js — Historial de las terminales de solo acceso */

/* Pestaña «Historial» de la pantalla «Accesos». Los permisos de las puertas están en doors.js */
const AccessPage = {
  page: 1,

  async render(content) {
    this.page = 1;
    content.innerHTML = `
      <div class="filter-bar">
        <div class="field wide"><label for="acSearch">Empleado</label><input type="text" id="acSearch" placeholder="Nombre o código"></div>
        ${UI.filterSheet(`
        ${UI.rangeField('acDates', 'last7')}
        <div class="field"><label for="acDoor">Puerta</label><select id="acDoor"><option value="">Todas</option></select></div>
        <div class="field"><label for="acDept">Departamento</label><select id="acDept"><option value="">Todos</option></select></div>`, 'AccessPage.clearFilters()')}
        <div class="filter-actions hide-mobile"><button class="btn btn-secondary" data-clear hidden onclick="AccessPage.clearFilters()">Limpiar</button></div>
        <div class="filter-end"><button class="btn btn-primary" id="acExport">${Icons.download()} Descargar Excel</button></div>
      </div>
      <div class="table-card">
        <div class="table-wrap"><table class="table-auto line-list">
          <thead><tr><th>Empleado</th><th class="hide-mobile">Departamento</th><th>Puerta</th><th>Fecha y hora</th><th>Autenticación</th></tr></thead>
          <tbody id="acTable">${UI.skeletonRows(8, 5)}</tbody>
        </table></div>
        <div class="pagination" id="acPag"></div>
      </div>
      <p class="cell-muted door-foot">Este registro corresponde únicamente a los accesos por puerta. No se incluye en la asistencia, las tardanzas ni las horas trabajadas.</p>`;
    let timer;
    const reload = () => { this.page = 1; this.load(); };
    document.getElementById('acSearch').addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(reload, 300); });
    UI.initRange('acDates', 'last7', reload, { maxDate: 'today' });
    ['acDoor', 'acDept'].forEach(id => document.getElementById(id).addEventListener('change', reload));
    document.getElementById('acExport').onclick = e => this.export(e.currentTarget);
    this.load();
    for (const [id, path] of [['acDoor', '/api/access/doors'], ['acDept', '/api/employees/departments']]) {
      API.get(path).then(items => document.getElementById(id)?.insertAdjacentHTML('beforeend', UI.options(items || []))).catch(console.warn);
    }
  },

  clearFilters() {
    for (const [id, value] of Object.entries({ acSearch: '', acDoor: '', acDept: '' })) document.getElementById(id).value = value;
    UI.setRange('acDates', 'last7');
    this.go(1);
  },

  params() {
    const value = id => document.getElementById(id).value.trim();
    const all = { search: value('acSearch'), date_from: UI.range('acDates').from, date_to: UI.range('acDates').to, device_id: value('acDoor'), department_id: value('acDept') };
    return new URLSearchParams(Object.entries(all).filter(([, v]) => v));
  },

  async load() {
    if (!document.getElementById('acTable')) return;
    UI.syncFilters();
    const size = 50, params = this.params(), request = this.request = (this.request || 0) + 1;
    params.set('skip', (this.page - 1) * size);
    params.set('limit', size);
    try {
      const data = await API.get(`/api/access?${params}`), body = document.getElementById('acTable');
      if (!body || !data || request !== this.request) return;
      body.innerHTML = data.items.map(r => `
        <tr>
          <td><strong>${UI.esc(UI.name(r.name) || 'No está en el sistema')}</strong><div class="cell-note">${UI.esc(r.code)}</div></td>
          <td class="hide-mobile">${UI.esc(r.department || '—')}</td>
          <td>${UI.esc(r.door || 'Terminal eliminada')}</td>
          <td class="cell-date">${UI.dateTime(r.event_time)}</td>
          <td class="line-end">${UI.method(r.auth_method)}</td>
        </tr>`).join('') || `<tr><td colspan="5">${UI.empty('Sin accesos', 'Prueba con otras fechas o borra los filtros.')}</td></tr>`;
      document.getElementById('acPag').innerHTML = data.total > size ? UI.pagination({ total: data.total, page: this.page, pages: Math.ceil(data.total / size) }, 'AccessPage.go') : '';
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  go(page) { AccessPage.page = page; AccessPage.load(); },

  async export(button) {
    button.classList.add('btn-loading');
    try { await UI.download(`/api/access/excel?${this.params()}`, `accesos_${UI.isoDate()}.xlsx`); } catch (e) { Toast.show(UI.esc(e.message), 'error'); }
    button.classList.remove('btn-loading');
  },
};
