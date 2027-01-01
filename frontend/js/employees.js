/* employees.js — Empleados: lista, ficha, formulario, carné y sincronización con el biométrico */

const EmployeesPage = {
  page: 1, limit: 50, search: '', items: [], depts: [], positions: [], schedules: [],
  filterDept: '', filterPosition: '', filterStatus: '', filterSchedule: '', filterScheduleType: '', filterPhoto: '',
  visibleColumns: { code: true, position: true, dept: true, schedule: true, device: true, creds: true, status: true, ...JSON.parse(localStorage.getItem('employees_columns') || '{}') },
  // En el celular la tabla no cabe: se empieza con las fichas
  currentView: localStorage.getItem('employees_view') || 'table',

  columnNames: { code: 'Código', position: 'Cargo', dept: 'Departamento', schedule: 'Horario', device: 'Sincronización', creds: 'Credenciales', status: 'Estado' },

  async render() {
    const isAdmin = Auth.can('employees.edit');
    const select = (id, label, all) => `<div class="field"><label for="${id}">${label}</label><select id="${id}"><option value="">${all}</option></select></div>`;

    document.getElementById('pageContent').innerHTML = `
      <div class="filter-bar">
        <div class="field wide">
          <label for="empSearch">Empleado</label>
          <input type="text" id="empSearch" placeholder="Nombre o código" value="${UI.esc(this.search)}" />
        </div>
        ${UI.filterSheet(`
        ${select('filterDept', 'Departamento', 'Todos')}
        ${select('filterStatus', 'Estado', 'Todos')}
        <div class="filter-more">
          <button class="btn btn-secondary hide-mobile" id="btnMoreFilters" aria-expanded="false" onclick="UI.popover(this)">${Icons.filter()} Más filtros</button>
          <div class="popover filter-panel" hidden>
            ${select('filterPosition', 'Cargo', 'Todos')}
            ${select('filterSchedule', 'Horario', 'Todos')}
            ${select('filterScheduleType', 'Tipo de jornada', 'Todos')}
            ${select('filterPhoto', 'Foto', 'Todos')}
          </div>
        </div>`, "document.getElementById('btnClearFilters').click()")}
        <div class="filter-actions hide-mobile"><button class="btn btn-secondary" id="btnClearFilters" hidden>Limpiar</button></div>
        ${isAdmin ? `
          <div class="filter-end">
            <button class="btn btn-secondary" id="btnMoreActions" aria-haspopup="menu" aria-expanded="false" aria-label="Más acciones" onclick="EmployeesPage.moreActions(this)"><span class="only-mobile">${UI.icon(UI.dots, 20)}</span><span class="with-icon hide-mobile">Más acciones ${Icons.chevronDown()}</span></button>
            <button class="btn btn-primary" id="btnNewEmp" onclick="EmployeesPage.openForm()">${Icons.plus()} Nuevo empleado</button>
          </div>` : ''}
      </div>

      <div class="table-card">
        <div class="table-tools">
          ${isAdmin ? `<label class="select-all"><input type="checkbox" id="selectAllEmps" onchange="EmployeesPage.toggleSelectAll(this)"> <span id="bulkCount">Elegir todos</span></label>` : ''}
          <div class="tools-end">
            <div class="col-picker" id="colSelectorContainer">
              <button class="btn btn-secondary btn-sm" aria-expanded="false" onclick="UI.popover(this)">Columnas</button>
              <div class="popover right filter-panel" hidden>
                ${Object.entries(this.columnNames).map(([col, name]) => `<label class="choice"><input type="checkbox" ${this.visibleColumns[col] ? 'checked' : ''} onchange="EmployeesPage.toggleColumn('${col}', this.checked)"><span>${name}</span></label>`).join('')}
              </div>
            </div>
            <div class="segmented hide-mobile" role="group" aria-label="Vista">
              <button type="button" id="btnViewTable" onclick="EmployeesPage.setView('table')">Tabla</button>
              <button type="button" id="btnViewGrid" onclick="EmployeesPage.setView('grid')">Fichas</button>
            </div>
          </div>
        </div>
        ${isAdmin ? `
          <div class="bulk-bar" id="bulkActionsBar" hidden>
            <span class="bulk-group"><select class="form-control" id="bulkDeptSelect" aria-label="Departamento para los elegidos"></select><button class="btn btn-secondary btn-sm" onclick="EmployeesPage.applyBulkDept()">Asignar</button></span>
            <span class="bulk-group"><select class="form-control" id="bulkScheduleSelect" aria-label="Horario para los elegidos"></select><button class="btn btn-secondary btn-sm" onclick="EmployeesPage.applyBulkSchedule()">Asignar</button></span>
            <button class="btn btn-secondary btn-sm" onclick="EmployeesPage.applyBulkSync()">Sincronizar</button>
            <button class="btn btn-danger btn-sm" onclick="EmployeesPage.applyBulkDelete()">Eliminar</button>
          </div>` : ''}
        <div id="employeesViewContainer"><div class="loading-overlay"><div class="spinner"></div></div></div>
        <div class="pagination" id="empPagination"></div>
      </div>`;

    this.updateView();
    this.updateColumnStyles();

    const list = this.loadTable(); // a la vez que los filtros
    const [depts, positions, schedules] = await Promise.all([
      API.get('/api/employees/departments', true), API.get('/api/employees/positions', true), API.get('/api/schedules', true),
    ]);
    Object.assign(this, { depts: depts || [], positions: positions || [], schedules: schedules || [] });
    if (!document.getElementById('filterDept')) return; // se cambió de pantalla mientras cargaba

    const status = [{ id: 'true', name: 'Activos' }, { id: 'false', name: 'Inactivos' }];
    const kinds = [{ id: 'continuous', name: 'Continua' }, { id: 'split', name: 'Partida' }, { id: 'flexible', name: 'Flexible' }];
    const none = { id: 'none', name: 'Sin horario' };
    for (const [id, items] of [['filterDept', [{ id: 'none', name: 'Sin departamento' }, ...this.depts]], ['filterStatus', status], ['filterPosition', [{ id: 'none', name: 'Sin cargo' }, ...this.positions]], ['filterPhoto', [{ id: 'none', name: 'Sin foto' }]], ['filterSchedule', [none, ...this.schedules]], ['filterScheduleType', kinds]]) {
      const el = document.getElementById(id);
      el.insertAdjacentHTML('beforeend', UI.options(items, this[id]));
      el.addEventListener('change', () => { this[id] = el.value; this.page = 1; this.loadTable(); });
    }
    if (isAdmin) {
      document.getElementById('bulkDeptSelect').innerHTML = `<option value="">Cambiar departamento…</option>${UI.options(this.depts)}`;
      document.getElementById('bulkScheduleSelect').innerHTML = `<option value="">Cambiar horario…</option>${UI.options([none, ...this.schedules])}`;
    }

    let timer = null;
    document.getElementById('empSearch').addEventListener('input', e => {
      clearTimeout(timer);
      timer = setTimeout(() => { this.search = e.target.value.trim(); this.page = 1; this.loadTable(); }, 300);
    });
    document.getElementById('btnClearFilters').addEventListener('click', () => {
      clearTimeout(timer);
      this.search = '';
      document.getElementById('empSearch').value = '';
      for (const id of this.filterIds) { this[id] = ''; document.getElementById(id).value = ''; }
      this.page = 1; this.loadTable();
    });
    UI.syncFilters();
    await list;
  },

  filterIds: ['filterDept', 'filterStatus', 'filterPosition', 'filterSchedule', 'filterScheduleType', 'filterPhoto'],

  /* Desde el panel de inicio: abrir la lista ya filtrada, por ejemplo { filterDept: 'none' } */
  openFiltered(filters) {
    this.filterIds.forEach(id => { this[id] = filters[id] || ''; });
    this.search = '';
    this.page = 1;
    Route.go('employees');
  },

  moreActions(button) {
    UI.menu(button, [
      { label: 'Completar datos con Excel', hint: 'Departamento, cargo y horario de muchos empleados a la vez', run: () => EmployeeData.open() },
      { label: 'Importar de la terminal', hint: 'Agrega los usuarios de la terminal que no están en el sistema', run: () => this.importFromDevice() },
      { label: 'Sincronizar con las terminales', hint: 'Envía todos los empleados activos y sus fotos', run: () => this.exportToDevice() },
      { label: 'Generar credenciales QR', hint: 'Para los empleados activos sin tarjeta ni credencial QR', run: () => this.generateBulkQR() },
    ]);
  },

  rowMenu(button, id) {
    const e = this.items.find(x => x.id === id);
    UI.menu(button, [
      { label: 'Ver ficha', run: () => this.showProfile(id) },
      e.is_active && { label: 'Enrolar en la terminal', hint: 'Rostro, huella o tarjeta', run: () => this.enroll(id) },
      e.qr_enabled && { label: 'Imprimir credencial', run: () => this.showBadge(id) },
      e.is_active && { label: 'Sincronizar con las terminales', run: () => this.syncEmployeeToDevice(id) },
      e.is_active && { label: 'Desactivar', hint: 'No podrá marcar; se conserva su historial', run: () => this.deactivate(id, UI.name(e.full_name)) },
      { label: 'Eliminar', danger: true, run: () => this.deleteEmployee(id) },
    ]);
  },

  // En el celular la tabla no cabe: siempre fichas
  view: () => Sidebar.mobile.matches ? 'grid' : EmployeesPage.currentView,

  setView(view) {
    this.currentView = view;
    localStorage.setItem('employees_view', view);
    this.updateView();
    this.renderItems();
  },

  updateView() {
    const table = this.view() === 'table';
    document.getElementById('btnViewTable').setAttribute('aria-pressed', table);
    document.getElementById('btnViewGrid').setAttribute('aria-pressed', !table);
    document.getElementById('colSelectorContainer').hidden = !table;
  },

  toggleColumn(col, visible) {
    this.visibleColumns[col] = visible;
    localStorage.setItem('employees_columns', JSON.stringify(this.visibleColumns));
    this.updateColumnStyles();
  },

  updateColumnStyles() {
    let style = document.getElementById('col-toggle-style');
    if (!style) {
      style = document.createElement('style');
      style.id = 'col-toggle-style';
      document.head.appendChild(style);
    }
    style.textContent = Object.entries(this.visibleColumns).filter(([, on]) => !on).map(([col]) => `.employees-table .col-${col} { display: none; }`).join('\n');
  },

  async loadTable() {
    UI.syncFilters();
    // Se pide uno más para saber si hay otra página
    const params = new URLSearchParams({ skip: (this.page - 1) * this.limit, limit: this.limit + 1 });
    const filters = { search: this.search, department_id: this.filterDept, position_id: this.filterPosition, schedule_id: this.filterSchedule, shift_type: this.filterScheduleType, photo: this.filterPhoto, is_active: this.filterStatus };
    for (const [name, value] of Object.entries(filters)) if (value !== '') params.set(name, value);

    this.filtered = Object.values(filters).some(v => v !== '');
    const extra = [this.filterPosition, this.filterSchedule, this.filterScheduleType, this.filterPhoto].filter(Boolean).length;
    document.getElementById('btnClearFilters').hidden = !this.filtered;
    document.getElementById('btnMoreFilters').innerHTML = `${Icons.filter()} Más filtros${extra ? ` (${extra})` : ''}`;

    const request = this._request = {};
    try {
      const list = await API.get(`/api/employees?${params}`) || [];
      if (request !== this._request || !document.getElementById('employeesViewContainer')) return;
      this.items = list.slice(0, this.limit);
      this.hasNext = list.length > this.limit;
      this.renderItems();
    } catch (e) {
      Toast.show('No se pudieron cargar los empleados', 'error');
    }
  },

  renderItems() {
    const container = document.getElementById('employeesViewContainer');
    if (!this.items.length) {
      container.innerHTML = this.filtered
        ? UI.empty('Ningún empleado coincide con los filtros', '', '<button class="btn btn-secondary" onclick="document.getElementById(\'btnClearFilters\').click()">Quitar los filtros</button>')
        : UI.empty('Aún no hay empleados', 'Crea el primero o impórtalos de la terminal.', Auth.can('employees.edit') ? '<button class="btn btn-primary" onclick="EmployeesPage.openForm()">Nuevo empleado</button>' : '');
    } else {
      container.innerHTML = this.view() === 'table' ? this.tableHtml() : `<div class="employee-grid">${this.items.map(e => this.cardHtml(e)).join('')}</div>`;
    }
    this.onRowCheckboxChange();
    this.renderPagination();
  },

  // ── Partes comunes de la tabla y las fichas ────────────────────────────────
  photo: e => UI.avatar(e.full_name, e.photo_path),

  checkbox: e => `<label class="check-hit"><input type="checkbox" class="emp-checkbox" value="${e.id}" aria-label="Elegir a ${UI.esc(UI.name(e.full_name))}" onchange="EmployeesPage.onRowCheckboxChange()"></label>`,

  scheduleText(e) {
    if (!e.schedule) return '<span class="cell-muted">Sin horario</span>';
    const s = e.schedule;
    return `${UI.esc(s.name)}<div class="cell-note">${s.shift_type === 'flexible' ? 'Flexible' : `${s.work_start_time} a ${s.work_end_time}`}</div>`;
  },

  syncText(e, canSend) {
    const where = UI.esc((e.pending_devices || []).join(', '));
    if (!e.is_active) return where ? `<span class="badge badge-red" title="Aún puede usar esa terminal">Bloqueo pendiente</span><div class="cell-note">${where}</div>` : '<span class="cell-muted">Bloqueado</span>';
    if (e.open_devices?.length) return `<span class="badge badge-red" title="Aún puede marcar o acceder en esa terminal">Bloqueo pendiente</span><div class="cell-note">${UI.esc(e.open_devices.join(', '))}</div>`;
    if (e.synced_to_device && !where) return `<span class="sync-ok">${Icons.check()} Sincronizado</span>`;
    return `${canSend
      ? `<button type="button" class="btn btn-secondary btn-sm" id="sync-badge-${e.id}" onclick="EmployeesPage.syncEmployeeToDevice(${e.id})" title="No está en la terminal o tiene cambios pendientes">Sincronizar</button>`
      : '<span class="badge badge-yellow">Pendiente</span>'}${where ? `<div class="cell-note">Pendiente en ${where}</div>` : ''}`;
  },

  credentials(e) {
    const item = (on, icon, yes, no) => `<span class="cred ${on ? 'on' : ''}" title="${on ? yes : no}" role="img" aria-label="${on ? yes : no}">${icon}</span>`;
    return `<span class="creds">${item(e.photo_path, Icons.face(), 'Rostro registrado', 'Sin rostro')}${item(e.card_number, Icons.card(), `Tarjeta ${UI.esc(e.card_number)}`, 'Sin tarjeta')}</span>`;
  },

  day: iso => new Date(`${iso}T00:00:00`).toLocaleDateString('es', { day: 'numeric', month: 'short', year: 'numeric' }),
  status: e => e.is_active ? '<span class="badge badge-green">Activo</span>' : `<span class="badge badge-gray">Inactivo</span>${e.inactive_since ? `<div class="cell-note">Hasta ${EmployeesPage.day(e.inactive_since)}</div>` : ''}`,

  actions(e) {
    if (!Auth.can('employees.edit')) return e.is_active ? `<div class="row-actions"><button type="button" class="btn btn-secondary btn-sm" onclick="EmployeesPage.enroll(${e.id})">Enrolar</button></div>` : '';
    return `<div class="row-actions">
      ${UI.iconButton(Icons.edit(), 'Editar', `EmployeesPage.openForm(${e.id})`)}
      <button type="button" class="btn-icon" aria-haspopup="menu" aria-expanded="false" title="Más acciones" aria-label="Más acciones de ${UI.esc(UI.name(e.full_name))}" onclick="EmployeesPage.rowMenu(this, ${e.id})">${UI.icon(UI.dots)}</button>
    </div>`;
  },

  tableHtml() {
    const isAdmin = Auth.can('employees.edit'), canEnroll = Auth.can('employees.enroll');
    return `
      <div class="table-wrap">
        <table class="employees-table">
          <thead><tr>
            ${isAdmin ? '<th class="cell-check"><span class="sr-only">Elegir</span></th>' : ''}
            <th>Empleado</th>
            ${Object.entries(this.columnNames).map(([col, name]) => `<th class="col-${col}">${name}</th>`).join('')}
            ${canEnroll ? '<th class="cell-actions"><span class="sr-only">Acciones</span></th>' : ''}
          </tr></thead>
          <tbody id="empTable">
            ${this.items.map(e => `
              <tr>
                ${isAdmin ? `<td class="cell-check">${this.checkbox(e)}</td>` : ''}
                <td>
                  <button type="button" class="cell-person" onclick="EmployeesPage.showProfile(${e.id})" title="Ver ficha">
                    ${this.photo(e)}<span>${UI.esc(UI.name(e.full_name))}${e.email ? `<span class="cell-note">${UI.esc(e.email)}</span>` : ''}</span>
                  </button>
                </td>
                <td class="col-code"><code class="copyable" title="Copiar código">${UI.esc(e.employee_code)}</code></td>
                <td class="col-position">${UI.esc(e.position?.name || '—')}</td>
                <td class="col-dept">${UI.esc(e.department?.name || '—')}</td>
                <td class="col-schedule">${this.scheduleText(e)}</td>
                <td class="col-device">${this.syncText(e, canEnroll)}</td>
                <td class="col-creds">${this.credentials(e)}</td>
                <td class="col-status">${this.status(e)}</td>
                ${canEnroll ? `<td class="cell-actions">${this.actions(e)}</td>` : ''}
              </tr>`).join('')}
          </tbody>
        </table>
      </div>`;
  },

  cardHtml(e) {
    const isAdmin = Auth.can('employees.edit'), canEnroll = Auth.can('employees.enroll');
    return `
      <article class="employee-card">
        <header>
          ${isAdmin ? this.checkbox(e) : ''}
          <button type="button" class="cell-person" onclick="EmployeesPage.showProfile(${e.id})" title="Ver ficha">
            ${this.photo(e)}<span>${UI.esc(UI.name(e.full_name))}<span class="cell-note">${UI.esc(e.position?.name || 'Sin cargo')}</span></span>
          </button>
          ${canEnroll ? this.actions(e) : ''}
        </header>
        <dl>
          <div><dt>Código</dt><dd><code class="copyable" title="Copiar código">${UI.esc(e.employee_code)}</code></dd></div>
          <div><dt>Departamento</dt><dd>${UI.esc(e.department?.name || 'Sin departamento')}</dd></div>
          <div><dt>Horario</dt><dd>${this.scheduleText(e)}</dd></div>
        </dl>
        <footer>${this.status(e)}${this.credentials(e)}<span class="grow"></span>${this.syncText(e, canEnroll)}</footer>
      </article>`;
  },

  renderPagination() {
    const el = document.getElementById('empPagination');
    if (!this.items.length && this.page === 1) { el.innerHTML = ''; return; }
    const start = (this.page - 1) * this.limit;
    const sizes = [[10, '10 por página'], [50, '50 por página'], [100, '100 por página'], [200, '200 por página'], [10000, 'Todos']];
    el.innerHTML = `
      <div class="page-size">
        <span class="pagination-info">Empleados ${start + 1} a ${start + this.items.length}</span>
        <select class="form-control" aria-label="Empleados por página" onchange="EmployeesPage.setLimit(this.value)">
          ${sizes.map(([n, text]) => `<option value="${n}" ${n === this.limit ? 'selected' : ''}>${text}</option>`).join('')}
        </select>
      </div>
      <div class="pagination-btns">
        <button class="page-btn" id="prevPageBtn" ${this.page === 1 ? 'disabled' : ''} onclick="EmployeesPage.goPage(${this.page - 1})">Anterior</button>
        <button class="page-btn" id="nextPageBtn" ${this.hasNext ? '' : 'disabled'} onclick="EmployeesPage.goPage(${this.page + 1})">Siguiente</button>
      </div>`;
  },

  setLimit(n) { this.limit = parseInt(n); this.goPage(1); },
  goPage(p) { this.page = p; this.loadTable(); },

  // ── Acciones sobre varios ──────────────────────────────────────────────────
  toggleSelectAll(master) {
    document.querySelectorAll('.emp-checkbox').forEach(c => { c.checked = master.checked; });
    this.onRowCheckboxChange();
  },

  onRowCheckboxChange() {
    const master = document.getElementById('selectAllEmps');
    if (!master) return;
    const n = this.getSelectedEmployeeIds().length, total = document.querySelectorAll('.emp-checkbox').length;
    document.getElementById('bulkActionsBar').hidden = !n;
    document.getElementById('bulkActionsBar').dataset.count = n;
    document.getElementById('bulkCount').textContent = n ? `${n} ${n === 1 ? 'elegido' : 'elegidos'}` : 'Elegir todos';
    master.checked = n > 0 && n === total;
    master.indeterminate = n > 0 && n < total;
  },

  getSelectedEmployeeIds: () => [...document.querySelectorAll('.emp-checkbox:checked')].map(c => parseInt(c.value)),

  async bulkUpdate(selectId, field, what) {
    const ids = this.getSelectedEmployeeIds(), value = document.getElementById(selectId).value;
    if (!ids.length) return;
    if (!value) { Toast.show(`Elige el ${what} que quieres asignar`, 'warning'); return; }
    try {
      await API.put('/api/employees/bulk-update', { employee_ids: ids, [field]: value === 'none' ? null : parseInt(value) });
      Toast.show(`Cambio de ${what} guardado para ${ids.length} ${ids.length === 1 ? 'empleado' : 'empleados'}`, 'success');
      await this.loadTable();
    } catch (e) {
      Toast.show(e.message || 'No se pudo guardar el cambio', 'error');
    }
  },

  applyBulkDept() { return this.bulkUpdate('bulkDeptSelect', 'department_id', 'departamento'); },
  applyBulkSchedule() { return this.bulkUpdate('bulkScheduleSelect', 'schedule_id', 'horario'); },

  async applyBulkSync() {
    const ids = this.getSelectedEmployeeIds();
    if (!ids.length) return;
    Toast.show('Sincronizando empleados con las terminales…', 'info');
    try {
      const res = await API.post('/api/employees/bulk-sync', { employee_ids: ids });
      if (res.failed > 0) Toast.show(`Sincronizados: ${res.synced}. Con error: ${res.failed}`, 'warning');
      else Toast.show(`Empleados sincronizados: ${res.synced}`, 'success');
      await this.loadTable();
    } catch (e) {
      Toast.show(e.message || 'No se pudo sincronizar con la terminal', 'error');
    }
  },

  applyBulkDelete() {
    const ids = this.getSelectedEmployeeIds();
    if (!ids.length) return;
    Modal.confirm(`¿Eliminar ${ids.length} ${ids.length === 1 ? 'empleado' : 'empleados'}?`, 'Se eliminarán del sistema y de las terminales, junto con sus fotos. Esta acción no se puede deshacer. Los empleados con marcaciones u otro historial no se eliminan.', async () => {
      try {
        const { deleted_count: n, kept = [] } = await API.post('/api/employees/bulk-delete', { employee_ids: ids });
        if (n) Toast.show(`Empleados eliminados: ${n}`, 'success');
        if (kept.length) Modal.open(kept.length === 1 ? '1 empleado no se eliminó' : `${kept.length} empleados no se eliminaron`, `
          <p class="form-intro">Tienen historial que se perdería. Si ya no están vinculados, desactívalos desde «Más acciones» en la lista.</p>
          ${UI.table([['Empleado', k => UI.esc(k.name)], ['Tiene', k => UI.esc(k.reason)]], kept)}`,
          '<button class="btn btn-primary" onclick="Modal.close()">Entendido</button>');
        await this.loadTable();
      } catch (e) {
        Toast.show(UI.esc(e.message), 'error');
      }
    });
  },

  deleteEmployee(id) {
    const e = this.items.find(x => x.id === id);
    Modal.confirm('¿Eliminar empleado?', `Se eliminará a <strong>${UI.esc(UI.name(e?.full_name))}</strong> del sistema y de las terminales. Esta acción no se puede deshacer. Elimina solo registros creados por error: si el empleado se retiró, desactívalo.`, async () => {
      try {
        await API.delete(`/api/employees/${id}`);
        Toast.show('Empleado eliminado', 'success');
        this.loadTable();
      } catch (err) {
        if (err.status === 409 && e?.is_active) this.deactivate(id, UI.name(e.full_name), UI.esc(err.message));
        else Toast.show(UI.esc(err.message), 'error');
      }
    });
  },

  deactivate(id, name, reason = '') {
    Modal.confirm(reason ? 'No se puede eliminar' : '¿Desactivar empleado?', `${reason ? `${reason}<br><br>` : ''}Al desactivar a <strong>${UI.esc(name)}</strong> ya no puede marcar ni abrir puertas. Su rostro y su huella se conservan en las terminales, por si se reincorpora. Hoy queda como su último día de trabajo; puedes cambiarlo al editar.`, async () => {
      try {
        this.savedMessage(await API.put(`/api/employees/${id}`, { is_active: false }), 'Empleado desactivado');
        this.loadTable();
      } catch (e) {
        Toast.show(UI.esc(e.message), 'error');
      }
    }, 'warning', 'Desactivar');
  },

  /* Avisa si un equipo no respondió: quien ya no debe pasar todavía podría usarlo */
  savedMessage(e, text) {
    const open = e.open_devices || [], send = (e.pending_devices || []).filter(name => !open.includes(name));
    const notes = [send.length && `Sincronización pendiente en ${UI.esc(send.join(', '))}: se hará al recuperar la conexión`,
      open.length && `Aún puede usar ${UI.esc(open.join(', '))}: se bloqueará al recuperar la conexión`].filter(Boolean);
    if (notes.length) Toast.show([text, ...notes].join('. '), 'warning', 7000);
    else Toast.show(text, 'success');
  },

  // ── Ficha ──────────────────────────────────────────────────────────────────
  async showProfile(id) {
    try {
      const { employee: emp, stats, devices = [], doors = [], recent_records: records = [] } = await API.get(`/api/employees/${id}/attendance-summary`);
      const isAdmin = Auth.can('employees.edit');
      const item = this.items.find(e => e.id === id);
      const stat = (label, value, sub) => `<div class="stat"><span class="stat-label">${label}</span><span class="stat-value">${value}</span><span class="stat-sub">${sub}</span></div>`;
      const types = { entry: 'Entrada', exit: 'Salida' };
      const shown = doors.filter(d => d.allowed || d.present);
      const button = (text, action, cls = 'btn-secondary') => `<button class="btn ${cls}" onclick="${action}">${text}</button>`;

      Modal.open('Ficha del empleado', `
        <div class="sheet-head">
          ${this.photo(emp)}
          <div>
            <h3>${UI.esc(UI.name(emp.full_name))}</h3>
            <div class="cell-muted">${UI.esc(emp.position)} · ${UI.esc(emp.department)}</div>
            <div class="sheet-tags">${this.status(emp)}<span class="cell-muted">Código <code>${UI.esc(emp.employee_code)}</code></span><span class="cell-muted">Horario: ${UI.esc(emp.schedule)}</span></div>
          </div>
        </div>
        ${!emp.is_active ? '' : devices.length > 1 ? `<div class="sheet-devices">${devices.map(d => `<span class="badge badge-${!d.allowed && d.present && !d.blocked ? 'red' : d.allowed && d.synced ? 'green' : 'gray'}" ${d.error ? `title="${UI.esc(d.error)}"` : ''}>${UI.esc(d.name)}: ${d.allowed ? (d.synced ? 'puede marcar' : 'sincronización pendiente') : d.present && !d.blocked ? 'bloqueo pendiente' : 'no marca aquí'}</span>`).join('')}</div>` : ''}
        ${item?.is_active === false && item.pending_devices?.length ? `<div class="notice">Está inactivo, pero aún puede usar ${UI.esc(item.pending_devices.join(', '))}. Se bloqueará al recuperar la conexión.</div>` : ''}
        ${shown.length ? `<h4 class="sheet-title">Puertas</h4><div class="sheet-devices">${shown.map(d => d.allowed
          ? `<span class="badge badge-${d.synced ? 'green' : 'gray'}">${UI.esc(d.name)}: ${UI.esc(d.reason.toLowerCase())}${d.until ? ` hasta el ${UI.shortDate(d.until)}` : ''}${d.synced ? '' : ', sincronización pendiente'}</span>`
          : `<span class="badge badge-red">${UI.esc(d.name)}: ${emp.is_active ? 'sin permiso, retiro pendiente' : 'bloqueo pendiente'}</span>`).join('')}</div>` : ''}
        ${stats ? `<h4 class="sheet-title">${emp.is_active ? `Últimos ${stats.total_days} días` : 'Últimos 30 días, hasta su retiro'}</h4>
        <div class="stat-grid compact">
          ${stat('Días asistidos', stats.days_present, `de ${stats.total_days}`)}
          ${stat('Días sin asistir', stats.days_absent, 'incluye descansos y festivos')}
          ${stat('Tardanzas', stats.days_late, stats.days_late === 1 ? 'día' : 'días')}
          ${stat('Horas trabajadas', stats.total_hours_worked ? stats.total_hours_worked.toLocaleString('es') : '—', stats.avg_hours_per_day ? `${stats.avg_hours_per_day.toLocaleString('es')} por día asistido` : '')}
        </div>
        <h4 class="sheet-title">Últimas marcaciones</h4>
        ${UI.table([
          ['Fecha', r => new Date(r.event_time).toLocaleDateString('es', { weekday: 'short', day: 'numeric', month: 'short' }), 'cell-date'],
          ['Hora', r => new Date(r.event_time).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' }), 'cell-time'],
          ['Tipo', r => `${types[r.event_type] || 'Marcación'}${r.is_late && r.event_type === 'entry' ? ' <span class="badge badge-yellow">Tardanza</span>' : ''} ${UI.rejected(r.rejected)}`],
          ['Medio', r => `${UI.method(r.auth_method)}${r.device_name ? `<div class="cell-note">${UI.esc(r.device_name)}</div>` : ''}`],
        ], records)}` : ''}`,
        `${emp.is_active && Auth.can('employees.enroll') ? button('Enrolar en la terminal', `EmployeesPage.enroll(${id})`) : ''}
         ${isAdmin && item?.qr_enabled ? button('Imprimir credencial', `EmployeesPage.showBadge(${id})`) : ''}
         ${!Auth.can('reports.view') ? '' : button('Ver reporte', `Modal.close(); ReportsPage.openForEmployee(${id})`)}
         ${isAdmin ? button('Editar', `EmployeesPage.openForm(${id})`, 'btn-primary') : button('Cerrar', 'Modal.close()')}`);
      document.getElementById('modalBox').style.maxWidth = '680px';
    } catch (e) {
      Toast.show(`No se pudo abrir la ficha: ${e.message}`, 'error');
    }
  },

  // ── Formulario ─────────────────────────────────────────────────────────────
  async openForm(id = null) {
    this.selectedPhotoFile = null;
    let emp = null, schedules, devices;
    try {
      [emp, schedules, devices] = await Promise.all([
        id ? API.get(`/api/employees/${id}`) : null, API.get('/api/schedules', true),
        API.get(id ? `/api/employees/${id}/devices` : '/api/employees/device-options')]);
    } catch (e) {
      Toast.show(`No se pudo abrir el formulario: ${e.message}`, 'error');
      return;
    }
    this.editing = emp;
    this.devices = devices || [];
    this.live = null;
    const v = field => UI.esc(emp?.[field] ?? '');
    const input = (fieldId, label, field, attrs = '') => `<div class="field"><label for="${fieldId}">${label}</label><input id="${fieldId}" value="${v(field)}" ${attrs} /></div>`;
    const hasPhoto = !!emp?.photo_path;

    Modal.open(id ? 'Editar empleado' : 'Nuevo empleado', `
      <div class="photo-field">
        <button type="button" class="photo-preview" onclick="document.getElementById('fPhotoInput').click()" aria-label="Elegir foto">
          <img id="fPhotoPreview" alt="" ${hasPhoto ? `src="/uploads/${v('photo_path')}"` : 'hidden'} />
          <span id="fPhotoPlaceholder" ${hasPhoto ? 'hidden' : ''}>${Icons.face(28, 28)}</span>
        </button>
        <input type="file" id="fPhotoInput" accept="image/*" hidden onchange="EmployeesPage.onPhotoSelected(event)" />
        <div>
          <span class="field-label">Foto del rostro</span>
          <div class="photo-actions">
            <button type="button" class="btn btn-secondary btn-sm" onclick="document.getElementById('fPhotoInput').click()">Elegir archivo</button>
            <button type="button" class="btn btn-secondary btn-sm" onclick="EmployeesPage.startWebcam()">Usar cámara</button>
            <button type="button" class="btn btn-secondary btn-sm" onclick="EmployeesPage.captureFromDevice(this)">Tomar en la terminal</button>
          </div>
          <div class="field-hint">Al guardar se sincroniza con las terminales para el reconocimiento facial.</div>
        </div>
      </div>
      <div class="webcam" id="webcamContainer" style="display:none">
        <video id="fWebcamVideo" autoplay playsinline></video>
        <div><button type="button" class="btn btn-primary btn-sm" onclick="EmployeesPage.captureWebcam()">Tomar foto</button>
        <button type="button" class="btn btn-secondary btn-sm" onclick="EmployeesPage.stopWebcam()">Cancelar</button></div>
        <canvas id="fWebcamCanvas" width="640" height="480" hidden></canvas>
      </div>

      <section class="form-section">
        <h4>Datos personales</h4>
        <div class="form-row">${input('fFirstName', 'Nombre', 'first_name')}${input('fLastName', 'Apellido', 'last_name')}</div>
        <div class="form-row">
          <div class="field"><label for="fCode">Código</label><input id="fCode" value="${v('employee_code')}" inputmode="numeric" placeholder="Solo números" ${id ? 'readonly' : ''} />
            <div class="field-hint">${id ? 'No se puede cambiar.' : 'Es el número con el que lo identifica la terminal.'}</div></div>
          ${input('fPhone', 'Teléfono (opcional)', 'phone')}
        </div>
        ${input('fEmail', 'Correo (opcional)', 'email', 'type="email"')}
      </section>

      <section class="form-section">
        <h4>Trabajo</h4>
        <div class="form-row">
          <div class="field"><label for="fPositionId">Cargo</label><select id="fPositionId" onchange="EmployeesPage.paintDevices()"><option value="">Sin cargo</option>${UI.options(this.positions, emp?.position_id)}</select></div>
          <div class="field"><label for="fDept">Departamento</label><select id="fDept" onchange="EmployeesPage.paintDevices()"><option value="">Sin departamento</option>${UI.options(this.depts, emp?.department_id)}</select></div>
        </div>
        <div class="form-row">
          <div class="field"><label for="fScheduleId">Horario</label><select id="fScheduleId" onchange="document.getElementById('fScheduleHint').hidden = ${!id} || this.value === '${emp?.schedule_id ?? ''}'"><option value="">Sin horario</option>${UI.options(schedules || [], emp?.schedule_id, UI.scheduleLabel)}</select>
            <div class="field-hint" id="fScheduleHint" hidden>Al cambiarlo se borran sus turnos rotativos y de un solo día desde hoy, y sus días anteriores se calculan con el horario nuevo.</div></div>
          ${id ? `<div class="field"><label for="fIsActive">Estado</label><select id="fIsActive" onchange="EmployeesPage.paintDevices()"><option value="true">Activo</option><option value="false" ${emp.is_active ? '' : 'selected'}>Inactivo</option></select></div>` : ''}
        </div>
        ${id ? `<div class="field" id="fLastDayField" hidden><label for="fInactiveSince">Último día de trabajo</label><input id="fInactiveSince" type="date" max="${UI.isoDate()}" value="${emp.is_active ? UI.isoDate() : emp.inactive_since || ''}" />
          <div class="field-hint">Sale en los reportes hasta ese día.${emp.is_active ? ' Al guardar ya no podrá marcar ni abrir puertas. Su rostro y su huella se conservan en las terminales, por si se reincorpora.' : emp.inactive_since ? '' : ' Sin esta fecha no aparece en ningún reporte.'}</div></div>` : ''}
      </section>

      ${this.devicesSection()}

      <section class="form-section">
        <h4>Credenciales</h4>
        <div class="rule-row">
          <div class="rule-text"><strong>Credencial QR</strong><span id="fQrHint">${emp?.qr_enabled ? 'Al desactivarla se elimina su código actual.' : 'Al activarla se asigna un código, si no tiene tarjeta.'}</span></div>
          <div class="rule-control">
            ${emp?.qr_enabled ? `<button type="button" class="btn btn-secondary btn-sm" onclick="EmployeesPage.regenerateQR(${id})">Cambiar código</button>` : ''}
            ${UI.toggle('fQrEnabled', 'Credencial QR', { checked: emp?.qr_enabled })}
          </div>
        </div>
        <div class="field"><label for="fCard">Número de tarjeta (opcional)</label><div class="input-action"><input id="fCard" value="${v('card_number')}" ${emp?.qr_enabled ? 'readonly' : ''} />${emp?.qr_enabled ? '' : `<button type="button" class="btn btn-secondary" onclick="EmployeesPage.readCard(this, ${id})">Leer en la terminal</button>`}</div>
          ${emp?.qr_enabled ? '<div class="field-hint">Es el código de su credencial QR.</div>' : ''}</div>
        <p class="field-hint">La huella se enrola después de guardar el empleado, con «Enrolar en la terminal».</p>
      </section>`,
      `<button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
       <button class="btn btn-primary" id="btnSaveEmployee" onclick="EmployeesPage.saveEmployee(${id})">Guardar</button>`);
    document.getElementById('modalBox').style.maxWidth = '640px';
    this.paintDevices();
    if (id && this.devices.length) this.loadLive(id);
  },

  // ── Terminales y accesos autorizados ─────────────────────────────────────────
  devicesSection() {
    const can = Auth.can('devices.edit'), readers = this.devices.filter(d => d.purpose !== 'access'), doors = this.devices.filter(d => d.purpose === 'access');
    const row = (d, control) => `<div class="rule-row">
      <div class="rule-text"><strong>${UI.esc(d.name)}</strong><span id="fDeviceState${d.id}" aria-live="polite"></span></div>
      <div class="rule-control">${control}</div>
    </div>`;
    const none = (text, action) => `<p class="field-hint">${text} ${can ? action : ''}</p>`;
    return `<section class="form-section" id="fDevices">
      <h4>Terminales y accesos autorizados</h4>
      ${can ? '' : '<p class="field-hint">Solo puede modificarlo quien administra las terminales.</p>'}
      <h5>Terminales de asistencia</h5>
      ${readers.length ? `<p class="field-hint">Registra su entrada y su salida en las terminales seleccionadas. Al guardar se sincronizan su nombre, foto y tarjeta.</p>
        <div id="fReaders" tabindex="-1">${readers.map(d => row(d, UI.toggle(`fDevice${d.id}`, `Marca en ${UI.esc(d.name)}`, { checked: d.rule !== 'block', disabled: !can, onchange: 'EmployeesPage.paintDevices()' }))).join('')}</div>`
        : none('Aún no hay terminales registradas.', 'Se agregan en Terminales biométricas.')}
      <h5>Puertas</h5>
      ${doors.length ? `<p class="field-hint">Solo controlan el acceso: no se incluyen en la asistencia.</p>
        ${doors.map(d => row(d, `<select id="fDevice${d.id}" class="form-control" aria-label="Acceso a ${UI.esc(d.name)}" onchange="EmployeesPage.paintDevices()" ${can ? '' : 'disabled'}>
          ${UI.options([{ id: 'department', name: 'Según departamento y cargo' }, { id: 'allow', name: 'Permitir' }, { id: 'block', name: 'Bloquear' }], d.rule)}</select>
          <label class="door-until" id="fDoorUntil${d.id}" hidden>Último día <input type="date" id="fUntil${d.id}" min="${UI.isoDate()}" value="${d.until || ''}" onchange="EmployeesPage.paintDevices()" ${can ? '' : 'disabled'}></label>`)).join('')}`
        : none('Aún no hay puertas registradas.', 'Se agregan en Terminales biométricas, como terminal de solo acceso.')}
    </section>`;
  },

  /* Biométricos en los que podrá marcar. Sin equipos o sin permiso para cambiarlos no hay nada que revisar */
  chosenReaders() {
    const readers = this.devices.filter(d => d.purpose !== 'access'), active = readers.filter(d => d.is_active !== false);
    if (!Auth.can('devices.edit') || !readers.some(d => this.chosenRule(d) !== d.rule)) return null;
    return (active.length ? active : readers).filter(d => this.chosenRule(d) === 'allow');
  },

  chosenRule(d) {
    const input = document.getElementById(`fDevice${d.id}`);
    return input.type === 'checkbox' ? (input.checked ? 'allow' : 'block') : input.value;
  },

  /* Último día del permiso en una puerta. Vacío: no termina */
  chosenUntil(d) { return d.purpose === 'access' && this.chosenRule(d) === 'allow' ? document.getElementById(`fUntil${d.id}`).value || null : null; },

  /* Explica qué pasa en cada equipo con lo elegido en el formulario, y muestra la fecha de retiro si está inactivo */
  paintDevices() {
    const active = document.getElementById('fIsActive')?.value !== 'false';
    const lastDay = document.getElementById('fLastDayField');
    if (lastDay) lastDay.hidden = active;
    for (const d of this.devices) if (d.purpose === 'access') document.getElementById(`fDoorUntil${d.id}`).hidden = this.chosenRule(d) !== 'allow';
    for (const d of this.devices) document.getElementById(`fDeviceState${d.id}`).textContent = d.purpose === 'access' ? this.doorState(d, active) : this.readerState(d, active);
  },

  doorState(d, active) {
    if (!active) return 'Sin acceso: está inactivo.';
    const rule = this.chosenRule(d), byDepartment = d.department_ids.includes(Number(document.getElementById('fDept').value)), byPosition = d.position_ids.includes(Number(document.getElementById('fPositionId').value));
    const enters = rule === 'allow' || (rule === 'department' && (byDepartment || byPosition)), until = this.chosenUntil(d);
    const text = rule === 'allow' ? `Con acceso: permiso individual${until ? ` hasta el ${UI.shortDate(until)}` : ', sin fecha de fin'}.` : rule === 'block' ? 'Sin acceso: bloqueo individual.'
      : byDepartment ? 'Con acceso: por su departamento.' : byPosition ? 'Con acceso: por su cargo.' : 'Sin acceso: no lo autorizan su departamento ni su cargo.';
    if (enters !== d.allowed || !this.editing) return text;
    return text + (d.is_active === false ? ' La terminal está en pausa.' : enters && !d.synced ? ' Sincronización pendiente.' : !enters && d.present && !d.blocked ? ' Conserva el acceso: retiro pendiente en la terminal.' : '');
  },

  readerState(d, active) {
    const marks = this.chosenRule(d) === 'allow', saved = d.rule !== 'block', live = this.live?.[d.id];
    if (!active) return 'No puede marcar: está inactivo. Su rostro y su huella se conservan.';
    if (!this.editing) return marks ? 'Podrá marcar aquí al guardar.' : 'No se sincronizará con esta terminal.';
    if (marks !== saved || !this.editing.is_active) return marks ? 'Podrá marcar aquí al guardar.' : 'No podrá marcar aquí. Su rostro y su huella se conservan en la terminal.';
    const wait = d.is_active === false ? ' La terminal está en pausa.' : live && !live.online ? ' La terminal no responde en este momento.' : '';
    if (!marks) return d.present && !d.blocked ? `Aún puede marcar aquí: se bloqueará al recuperar la conexión.${wait}` : `No marca aquí: está bloqueado en la terminal.${wait}`;
    if (!d.synced || (live?.online && !live.present)) return `Sincronización pendiente con esta terminal.${wait}`;
    // Si el equipo no responde, lo que tenía en la última revisión
    const seen = live?.online ? live : d.last;
    if (!seen) return `Puede marcar aquí.${wait}`;
    if (live?.online && !live.enters) return 'Está bloqueado en la terminal. Usa «Sincronizar» en Terminales biométricas.';
    const join = list => list.length > 1 ? `${list.slice(0, -1).join(', ')} y ${list.at(-1)}` : list[0];
    const has = [seen.face && 'rostro', seen.fingerprints && 'huella', seen.card && 'tarjeta'].filter(Boolean);
    if (!has.length) return `Está registrado en la terminal, pero sin credenciales: aún no puede marcar.${wait}`;
    const lacks = [!seen.face && 'el rostro', !seen.fingerprints && 'la huella'].filter(Boolean);
    return `Puede marcar con ${join(has)}.${lacks.length ? ` No tiene ${lacks.join(' ni ')} en esta terminal.` : ''}${wait}`;
  },

  /* Lo que hay en cada equipo ahora. Llega después de abrir, para no demorar el formulario */
  async loadLive(id) {
    try {
      const live = await API.get(`/api/employees/${id}/devices/live`);
      if (this.editing?.id !== id || !document.getElementById('fDevices')) return;
      this.live = Object.fromEntries(live.map(d => [d.id, d]));
      this.paintDevices();
    } catch (e) { console.warn('No se pudo consultar a las terminales', e); }
  },

  /* Marca el dato rechazado junto a su campo. Sin campo conocido, avisa arriba */
  showProblem(field, message) {
    document.querySelectorAll('#modalBody .field-error').forEach(el => el.remove());
    document.querySelectorAll('#modalBody [aria-invalid]').forEach(el => { el.removeAttribute('aria-invalid'); el.removeAttribute('aria-describedby'); });
    if (!message) return;
    const input = document.getElementById(field);
    if (!input) { Toast.show(UI.esc(message), 'error'); return; }
    input.insertAdjacentHTML('afterend', `<div class="field-error" id="${field}Error" role="alert">${UI.esc(message)}</div>`);
    input.setAttribute('aria-invalid', 'true');
    input.setAttribute('aria-describedby', `${field}Error`);
    input.focus();
  },

  formFields: { first_name: 'fFirstName', last_name: 'fLastName', employee_code: 'fCode', phone: 'fPhone', email: 'fEmail', card_number: 'fCard', position_id: 'fPositionId', department_id: 'fDept', schedule_id: 'fScheduleId', inactive_since: 'fInactiveSince' },

  async saveEmployee(id) {
    const value = field => document.getElementById(field)?.value.trim() ?? '';
    const number = field => value(field) ? parseInt(value(field)) : null;
    let body = {
      first_name: value('fFirstName'),
      last_name: value('fLastName'),
      employee_code: value('fCode'),
      position_id: number('fPositionId'),
      department_id: number('fDept'),
      schedule_id: number('fScheduleId'),
      email: value('fEmail') || null,
      phone: value('fPhone') || null,
      card_number: value('fCard') || null,
      qr_enabled: document.getElementById('fQrEnabled').checked,
    };
    if (id) body.is_active = value('fIsActive') === 'true';
    if (body.is_active === false) body.inactive_since = value('fInactiveSince') || null;
    const today = UI.isoDate();
    const [field, problem] = !body.first_name ? ['fFirstName', 'Escribe el nombre']
      : !body.last_name ? ['fLastName', 'Escribe el apellido']
      : !body.employee_code ? ['fCode', 'Escribe el código']
      : !id && !/^\d+$/.test(body.employee_code) ? ['fCode', 'El código debe tener solo números']
      : body.email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(body.email) ? ['fEmail', 'Revisa el correo: no parece válido']
      : body.inactive_since === null && (this.editing.is_active || this.editing.inactive_since) ? ['fInactiveSince', 'Elige su último día de trabajo']
      : body.inactive_since > today ? ['fInactiveSince', 'No puede ser un día futuro']
      : this.chosenReaders()?.length === 0 ? ['fReaders', 'Selecciona al menos una terminal de asistencia activa. De lo contrario, no podrá marcar.'] : [];
    const ended = problem ? null : this.devices.find(d => this.chosenUntil(d) && this.chosenUntil(d) < today);
    if (ended) return this.showProblem(`fUntil${ended.id}`, 'El último día no puede ser un día pasado');
    this.showProblem(field, problem);
    if (problem) return;

    const rules = Auth.can('devices.edit') ? Object.fromEntries(this.devices.filter(d => this.chosenRule(d) !== d.rule || this.chosenUntil(d) !== (d.until || null)).map(d => [d.id, this.chosenRule(d)])) : {};
    const until = Object.fromEntries(this.devices.filter(d => rules[d.id] === 'allow' && d.purpose === 'access').map(d => [d.id, this.chosenUntil(d)]));
    if (!id && Object.keys(rules).length) Object.assign(body, { device_rules: rules, device_until: Object.fromEntries(Object.entries(until).filter(([, day]) => day)) });
    // Solo lo que cambió: enviar el horario borra los turnos futuros, y enviar el carné
    // desactivado borra la tarjeta, aunque nadie los haya tocado
    if (id) body = Object.fromEntries(Object.entries(body).filter(([k, v]) => v !== (this.editing[k] || (typeof v === 'boolean' ? false : null))));

    const button = document.getElementById('btnSaveEmployee');
    button.classList.add('btn-loading');
    try {
      const saved = id ? await API.put(`/api/employees/${id}`, body) : await API.post('/api/employees', body);
      let photoError = '', deviceError = '', current = saved;
      if (id && Object.keys(rules).length) {
        try {
          await API.put(`/api/employees/${saved.id}/devices`, { rules, until });
          current = await API.get(`/api/employees/${saved.id}`) || saved;
        } catch (e) {
          deviceError = e.message;
        }
      }
      if (this.selectedPhotoFile) {
        const form = new FormData();
        form.append('file', this.selectedPhotoFile);
        try {
          await API.postForm(`/api/employees/${id || saved.id}/photo`, form);
        } catch (e) {
          photoError = e.message;
        }
      }
      if (deviceError) Toast.show(`Se guardó el empleado, pero no sus terminales y accesos: ${UI.esc(deviceError)}`, 'warning', 7000);
      if (photoError) Toast.show(`Se guardó el empleado, pero no la foto: ${UI.esc(photoError)}`, 'warning', 7000);
      if (!deviceError && !photoError) this.savedMessage(current, 'Empleado guardado');
      Modal.close();
      if (Route.get().startsWith('device')) DevicePage.refreshPeople(); else this.loadTable();
      // Recién creado y sin foto: se ofrece registrarlo en la terminal
      if (!id && !this.selectedPhotoFile && (await this.captureDevices(saved.id)).some(d => d.is_online)) this.enroll(saved.id, { isNew: true });
    } catch (e) {
      button.classList.remove('btn-loading');
      const [wrong] = Object.keys(e.fields || {});
      this.showProblem(this.formFields[wrong] || (/tarjeta/i.test(e.message) ? 'fCard' : /código/i.test(e.message) ? 'fCode' : ''), e.message);
    }
  },

  // ── Foto ───────────────────────────────────────────────────────────────────
  setPhoto(file) {
    this.selectedPhotoFile = file;
    const img = document.getElementById('fPhotoPreview');
    if (!img) return;
    img.src = URL.createObjectURL(file);
    img.hidden = false;
    document.getElementById('fPhotoPlaceholder').hidden = true;
  },

  onPhotoSelected(event) {
    const file = event.target.files[0];
    if (!file) return;
    if (!file.type.startsWith('image/')) { Toast.show('Elige un archivo de imagen', 'error'); return; }
    this.setPhoto(file);
  },

  async startWebcam() {
    const container = document.getElementById('webcamContainer');
    const video = document.getElementById('fWebcamVideo');
    if (!container || !video) return;
    
    if (this.webcamStream) return;

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      Toast.show('El navegador solo permite usar la cámara en una conexión segura (HTTPS). Elige un archivo o usa la terminal.', 'error');
      return;
    }
    
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 } });
      this.webcamStream = stream;
      video.srcObject = stream;
      container.style.display = 'flex';
      Toast.show('Cámara encendida', 'info');
    } catch (err) {
      Toast.show('No se pudo usar la cámara: ' + err.message, 'error');
    }
  },

  stopWebcam() {
    const container = document.getElementById('webcamContainer');
    const video = document.getElementById('fWebcamVideo');
    if (container) container.style.display = 'none';
    if (video) video.srcObject = null;
    
    if (this.webcamStream) {
      this.webcamStream.getTracks().forEach(track => track.stop());
      this.webcamStream = null;
    }
  },

  captureWebcam() {
    const video = document.getElementById('fWebcamVideo');
    const canvas = document.getElementById('fWebcamCanvas');
    if (!video || !canvas || !this.webcamStream) return;
    
    const context = canvas.getContext('2d');
    context.translate(canvas.width, 0);
    context.scale(-1, 1);
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    context.setTransform(1, 0, 0, 1, 0, 0);
    
    canvas.toBlob(blob => {
      this.setPhoto(blob);
      this.stopWebcam();
      Toast.show('Foto tomada', 'success');
    }, 'image/jpeg', 0.9);
  },

  /* Terminales donde se puede registrar a alguien: las activas de asistencia y, si ya existe, solo donde marca */
  async captureDevices(id = null) {
    let readers = [];
    try { readers = ((await API.get('/api/device/status')).devices || []).filter(d => d.is_active && d.purpose !== 'access'); } catch (e) { return []; }
    if (!id) return readers;
    try {
      const allowed = new Set((await API.get(`/api/employees/${id}/devices`)).filter(d => d.allowed).map(d => d.id));
      return readers.filter(d => allowed.has(d.id));
    } catch (e) { return readers; }
  },

  /* Desde el formulario: con varias terminales pregunta en cuál está la persona */
  async pickDevice(button, run) {
    const readers = await this.captureDevices();
    if (!readers.length) return Toast.show('No hay terminales activas', 'warning');
    if (readers.length === 1) return run(readers[0]);
    UI.menu(button, readers.map(d => ({ label: d.name, hint: d.is_online ? 'El empleado está frente a esta terminal' : 'Sin conexión', run: () => run(d) })));
  },

  async takeFace(device) {
    const r = await fetch('/api/employees/device-capture/face', { method: 'POST', headers: API.headers(), body: JSON.stringify({ device_id: device }) });
    if (!r.ok) throw await API.error(r);
    return r.blob();
  },

  captureFromDevice(button) {
    this.stopWebcam();
    return this.pickDevice(button, async d => {
      button.classList.add('btn-loading');
      Toast.show(`El empleado debe mirar la cámara de ${UI.esc(d.name)}`, 'info', 7000);
      try {
        this.setPhoto(await this.takeFace(d.id));
        Toast.show('Foto tomada. Revísala: se cambia al guardar', 'success');
      } catch (e) {
        Toast.show(UI.esc(e.message), 'error');
      } finally {
        button.classList.remove('btn-loading');
      }
    });
  },

  readCard(button, id) {
    return this.pickDevice(button, async d => {
      button.classList.add('btn-loading');
      Toast.show(`Acerca la tarjeta a ${UI.esc(d.name)}`, 'info', 7000);
      try {
        const { card_number } = await API.post(`/api/employees/device-capture/card${id ? `?employee_id=${id}` : ''}`, { device_id: d.id });
        const input = document.getElementById('fCard');
        if (input) { input.value = card_number; Toast.show('Tarjeta leída. Se guarda al guardar el empleado', 'success'); }
      } catch (e) {
        Toast.show(UI.esc(e.message), 'error');
      } finally {
        button.classList.remove('btn-loading');
      }
    });
  },

  // ── Carné ──────────────────────────────────────────────────────────────────
  async showBadge(id) {
    try {
      const emp = await API.get(`/api/employees/${id}`);
      if (!emp) return;
      if (!emp.card_number) {
        Toast.show("Este empleado no tiene credencial QR.", "error");
        return;
      }
      await UI.need('qr');
      
      const settings = await API.get('/api/settings') || {};
      const companyName = settings.company_name || "Mi Empresa";
      const primaryColor = settings.primary_color || "#1a5cff";
      const logoPath = settings.logo_path || "";
      
      const photoSrc = emp.photo_path ? `/uploads/${emp.photo_path}` : null;
      const initial = emp.first_name.charAt(0);
      
      Modal.open('Credencial QR', `
        <div style="display:flex; flex-direction:column; align-items:center;">
          <p style="font-size:0.8rem; color:var(--text-3); text-align:center; margin-bottom:20px;">
            Presiona el botón de abajo para imprimir esta credencial.
          </p>
          
          <!-- CONTENEDOR A IMPRIMIR (Tamaño CR80 - Tarjeta de PVC) -->
          <div id="printBadgeContainer" style="width: 213px; height: 338px; background: #fff; border-radius: 12px; box-shadow: 0 10px 25px rgba(0,0,0,0.1); overflow: hidden; position: relative; font-family: 'Inter', sans-serif; border: 1px solid #e2e8f0; margin-bottom: 20px;">
            <!-- Fondo Superior -->
            <div style="height: 110px; background: linear-gradient(135deg, ${primaryColor}, #312e81); position: relative; text-align: center; padding-top: 15px;">
              ${logoPath ? `<img src="${logoPath}" style="max-height:30px; max-width:80%; object-fit:contain; filter: brightness(0) invert(1);" />` : `<div style="color:#fff; font-weight:800; font-size:1.0rem; letter-spacing:-0.5px; line-height: 1.2;">${companyName}</div>`}
              <div style="position: absolute; bottom: -33px; left: 50%; transform: translateX(-50%); width: 66px; height: 66px; border-radius: 50%; background: #fff; border: 2px solid #fff; overflow: hidden; box-shadow: 0 4px 6px rgba(0,0,0,0.1);">
                ${photoSrc ? `<img src="${photoSrc}" style="width:100%; height:100%; object-fit:cover;" />` : `<div style="width:100%; height:100%; background:var(--surface-3); display:flex; align-items:center; justify-content:center; font-size:1.6rem; font-weight:bold; color:var(--text-3);">${initial}</div>`}
              </div>
            </div>
            
            <!-- Datos del empleado -->
            <div style="margin-top: 38px; text-align: center; padding: 0 12px;">
              <div style="font-weight: 800; font-size: 0.95rem; color: #0f172a; line-height: 1.2; margin-bottom: 2px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; text-overflow: ellipsis; max-height: 36px;">${emp.first_name}<br/>${emp.last_name}</div>
              <div style="font-size: 0.65rem; font-weight: 700; color: ${primaryColor}; margin-bottom: 6px; text-transform: uppercase; letter-spacing: 0.5px;">${emp.position?.name || 'EMPLEADO'}</div>
              
              <!-- Departamento -->
              <div style="display: flex; justify-content: center; align-items: center; gap: 8px; font-size: 0.62rem; color: #64748b; font-weight: 600; margin-bottom: 8px; line-height: 1;">
                ${settings.qr_badge_show_department && emp.department?.name ? `<span>${emp.department.name}</span>` : ''}
              </div>
              
              <!-- Contenedor del QR -->
              <div style="display:flex; justify-content:center; margin-bottom:4px;">
                <div id="qrcodeBadge" style="padding:3px; background:#fff; border-radius:6px; border:1px solid #e2e8f0; display: inline-flex;"></div>
              </div>
              
              <div style="font-size: 0.62rem; color: #64748b; font-family: var(--font-body); font-variant-numeric: tabular-nums; font-weight: 600; letter-spacing: 0.5px; margin-bottom: 4px;">ID: ${emp.employee_code}</div>
            </div>
            
            <!-- Franja inferior -->
            <div style="position: absolute; bottom: 0; left: 0; right: 0; height: 8px; background: ${primaryColor};"></div>
          </div>
        </div>
      `, `<button class="btn btn-secondary" onclick="Modal.close()">Cerrar</button>
          <button class="btn btn-primary" onclick="window.print()" style="display:flex; align-items:center; gap:6px;">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9V2h12v7"></path><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"></path><rect x="6" y="14" width="12" height="8"></rect></svg>
            Imprimir
          </button>`);
          
      // Generar el código QR dentro del div correspondiente
      setTimeout(() => {
        new QRCode(document.getElementById("qrcodeBadge"), {
          text: emp.card_number,
          width: 65,
          height: 65,
          colorDark: "#000000",
          colorLight: "#ffffff",
          correctLevel: QRCode.CorrectLevel.H
        });
      }, 50);
      
    } catch(e) {
      Toast.show(e.message, "error");
    }
  },

  generateBulkQR() {
    Modal.confirm('¿Generar credenciales QR?', 'Se asignará una credencial a los empleados activos que no tienen tarjeta ni credencial QR, y se sincronizará con las terminales. Las tarjetas existentes no cambian.', async () => {
      try {
        const res = await API.post('/api/employees/bulk-qr-generate');
        Toast.show(res.message || 'Credenciales QR generadas', 'success');
        this.loadTable();
      } catch (e) {
        Toast.show(e.message || 'No se pudieron generar los códigos', 'error');
      }
    }, 'warning');
  },

  async regenerateQR(id) {
    // confirm() del navegador: Modal.confirm cerraría el formulario que está abierto
    if (!confirm('¿Cambiar el código QR? La credencial impresa dejará de funcionar.')) return;
    try {
      const res = await API.post(`/api/employees/${id}/regenerate-qr`);
      Toast.show(res.message || 'Código cambiado', 'success');
      this.openForm(id);
    } catch (e) {
      Toast.show(e.message || 'No se pudo cambiar el código', 'error');
    }
  },

  // ── Biométrico ─────────────────────────────────────────────────────────────
  /* Traslado completo entre el sistema y el equipo. El equipo no informa el avance: la barra solo indica que sigue trabajando */
  deviceTransfer({ title, question, working, url, done }) {
    Modal.confirm(title, question, async () => {
      Modal.open(working, `
        <div class="progress busy" role="progressbar" aria-label="${working}"><div></div></div>
        <p class="form-intro">Puede tardar varios minutos. No cierres esta ventana.</p>`);
      const close = document.getElementById('modalClose');
      close.style.display = 'none';
      try {
        const res = await API.post(url);
        if (res.status !== 'success') throw new Error(res.message || 'La terminal no completó la operación');
        Toast.show(done(res), res.failed > 0 ? 'warning' : 'success');
        this.loadTable();
      } catch (e) {
        Toast.show(e.message || 'No hay conexión con la terminal', 'error');
      } finally {
        Modal.close();
        close.style.display = '';
      }
    }, 'warning');
  },

  importFromDevice() {
    this.deviceTransfer({
      title: '¿Importar empleados de la terminal?',
      question: 'Se agregarán los usuarios de la terminal que no están en el sistema. En los empleados existentes solo se completan la foto o la tarjeta que falten.',
      working: 'Importando empleados de la terminal',
      url: '/api/employees/import-from-device',
      done: r => `Empleados creados: ${r.imported}. Tarjetas completadas: ${r.updated}. Fotos: ${r.photos_imported}. Total en la terminal: ${r.total_device_users}.`,
    });
  },

  exportToDevice() {
    this.deviceTransfer({
      title: '¿Sincronizar a todos los empleados?',
      question: 'Se sincronizarán <strong>todos</strong> los empleados activos con su información, tarjeta y foto. Los ya registrados en las terminales se actualizarán.',
      working: 'Sincronizando empleados con las terminales',
      url: '/api/employees/export-all-to-device',
      done: r => `Empleados sincronizados: ${r.synced} de ${r.total}. Fotos: ${r.photos}.${r.failed > 0 ? ` Con error: ${r.failed}.` : ''}`,
    });
  },

  async syncEmployeeToDevice(id) {
    const button = document.getElementById(`sync-badge-${id}`);
    button?.classList.add('btn-loading');
    Toast.show('Sincronizando con las terminales…', 'info');
    try {
      const res = await API.post(`/api/employees/${id}/sync-to-device`);
      if (!res.ok) throw new Error(res.message || 'No se pudo sincronizar con la terminal');
      Toast.show(res.pending?.length ? `Sincronizado. Pendiente en: ${UI.esc(res.pending.join(', '))}` : 'Empleado sincronizado', res.pending?.length ? 'warning' : 'success');
      this.loadTable();
    } catch (e) {
      button?.classList.remove('btn-loading');
      Toast.show(e.message || 'No hay conexión con la terminal', 'error');
    }
  },

  // ── Registrar en la terminal: rostro, huella y tarjeta ─────────────────────
  async enroll(id, { start = 'face', isNew = false } = {}) {
    let emp, readers;
    try {
      [emp, readers] = await Promise.all([API.get(`/api/employees/${id}`), this.captureDevices(id)]);
    } catch (e) {
      return Toast.show(UI.esc(e.message), 'error');
    }
    if (!readers.length) return Toast.show('El empleado no marca en ninguna terminal activa', 'warning');
    this._enroll = { id, emp, photo: null, card: null };
    const fingers = ['Pulgar', 'Índice', 'Medio', 'Anular', 'Meñique'];
    const hand = (name, first) => `<optgroup label="${name}">${fingers.map((f, i) => `<option value="${first + i}" ${first + i === 2 ? 'selected' : ''}>${f}</option>`).join('')}</optgroup>`;
    const choice = (kind, title, hint, off = false) => `<label class="choice"><input type="radio" name="enKind" value="${kind}" ${kind === start ? 'checked' : ''} ${off ? 'disabled' : ''}><span>${title}<small>${hint}</small></span></label>`;
    Modal.open('Enrolar en la terminal', `
      <div id="enSetup">
        <p class="form-intro">${isNew ? 'Empleado guardado. ' : ''}<strong>${UI.esc(UI.name(emp.full_name))}</strong> debe estar frente a la terminal.${isNew ? ' Si no está, puedes hacerlo después desde su ficha.' : ''}</p>
        ${readers.length > 1 ? `<div class="field"><label for="enDevice">Terminal</label><select id="enDevice">${UI.options(readers)}</select><div class="field-hint">Después se sincroniza con sus demás terminales.</div></div>` : `<input type="hidden" id="enDevice" value="${readers[0].id}">`}
        <div class="choices" role="radiogroup" aria-label="Credencial que se enrola">
          ${choice('face', 'Rostro', emp.photo_path ? 'Reemplaza la foto actual, con confirmación previa.' : 'Aún no tiene foto. Se confirma antes de guardarla.')}
          ${choice('finger', 'Huella', 'La terminal puede solicitar el mismo dedo 2 o 3 veces.')}
          ${choice('card', 'Tarjeta', emp.qr_enabled ? 'Usa credencial QR. Para asignar una tarjeta, desactívala en «Editar».' : emp.card_number ? `Reemplaza la ${UI.esc(emp.card_number)}.` : 'Se lee el número al acercarla.', emp.qr_enabled)}
        </div>
        <div class="field" id="enFingerField" hidden><label for="enFinger">Dedo</label><select id="enFinger">${hand('Mano derecha', 1)}${hand('Mano izquierda', 6)}</select></div>
      </div>
      <div class="fp-progress" id="enWait" hidden aria-live="polite"><div class="spinner"></div><h3 id="enWaitTitle"></h3><p>La terminal espera unos 50 segundos. No cierres esta ventana: durante ese tiempo no se puede marcar en esa terminal.</p></div>
      <div class="enroll-check" id="enCheck" hidden></div>`, `
      <button class="btn btn-secondary" id="enCancel" onclick="Modal.close()">${isNew ? 'Ahora no' : 'Cancelar'}</button>
      <button class="btn btn-secondary" id="enAgain" hidden>Repetir</button>
      <button class="btn btn-primary" id="enGo">Empezar</button>`);
    const paint = () => { document.getElementById('enFingerField').hidden = document.querySelector('[name=enKind]:checked').value !== 'finger'; };
    document.querySelectorAll('[name=enKind]').forEach(i => i.addEventListener('change', paint));
    paint();
    document.getElementById('enGo').onclick = () => this.enrollStart();
    document.getElementById('enAgain').onclick = () => this.enrollStart();
  },

  enrollShow(step) {
    const el = key => document.getElementById(key);
    if (!el('enSetup')) return false; // se cerró la ventana
    el('enSetup').hidden = step !== 'setup';
    el('enWait').hidden = step !== 'wait';
    el('enCheck').hidden = step !== 'check';
    el('enGo').hidden = step === 'wait';
    el('enAgain').hidden = step !== 'check';
    el('enCancel').disabled = step === 'wait';
    return true;
  },

  async enrollStart() {
    const el = key => document.getElementById(key), job = this._enroll;
    const kind = document.querySelector('[name=enKind]:checked').value, device_id = Number(el('enDevice').value), finger_id = Number(el('enFinger').value);
    el('enWaitTitle').textContent = { face: 'Mirar la cámara de la terminal', finger: 'Colocar el dedo en la terminal', card: 'Acercar la tarjeta a la terminal' }[kind];
    this.enrollShow('wait');
    try {
      if (kind === 'finger') {
        const res = await API.post(`/api/employees/${job.id}/fingerprint/enroll`, { finger_id, device_id });
        return this.enrollDone(`Huella enrolada${res?.quality != null ? ` (calidad: ${res.quality})` : ''}${res?.not_copied?.length ? `. No se pudo copiar a: ${UI.esc(res.not_copied.join(', '))}` : ''}`, res?.not_copied?.length ? 'warning' : 'success');
      }
      if (kind === 'face') job.photo = await this.takeFace(device_id);
      else job.card = (await API.post(`/api/employees/device-capture/card?employee_id=${job.id}`, { device_id })).card_number;
      if (this._enroll !== job || !this.enrollShow('check')) return;
      const check = el('enCheck');
      if (kind === 'face') {
        const now = job.emp.photo_path;
        check.innerHTML = `<p class="form-intro">¿El rostro se ve completo, de frente y con buena luz?</p>
          <div class="enroll-photos">${now ? `<figure><img src="/uploads/${UI.esc(now)}" alt=""><figcaption>Foto actual</figcaption></figure>` : ''}<figure><img id="enPhoto" alt="Foto tomada en la terminal"><figcaption>Foto nueva</figcaption></figure></div>`;
        el('enPhoto').src = URL.createObjectURL(job.photo);
      } else {
        check.innerHTML = `<p class="form-intro">Se leyó la tarjeta <strong>${UI.esc(job.card)}</strong>.${job.emp.card_number && job.emp.card_number !== job.card ? ` Reemplaza a la ${UI.esc(job.emp.card_number)}, que dejará de funcionar.` : ''}</p>`;
      }
      el('enGo').textContent = kind === 'face' ? 'Usar esta foto' : 'Guardar tarjeta';
      el('enGo').onclick = () => this.enrollSave(kind);
    } catch (e) {
      this.enrollBack();
      Toast.show(UI.esc(e.message), 'error', 7000);
    }
  },

  enrollBack() {
    if (!this.enrollShow('setup')) return;
    const go = document.getElementById('enGo');
    go.textContent = 'Reintentar';
    go.onclick = () => this.enrollStart();
  },

  async enrollSave(kind) {
    const job = this._enroll, button = document.getElementById('enGo');
    button.classList.add('btn-loading');
    try {
      if (kind === 'face') {
        const form = new FormData();
        form.append('file', new File([job.photo], 'rostro.jpg', { type: 'image/jpeg' }));
        await API.postForm(`/api/employees/${job.id}/photo`, form);
        this.enrollDone('Rostro enrolado', 'success');
      } else {
        const saved = await API.put(`/api/employees/${job.id}`, { card_number: job.card });
        Modal.close();
        this.savedMessage(saved, 'Tarjeta asignada');
        this.afterEnroll();
      }
    } catch (e) {
      button.classList.remove('btn-loading');
      this.enrollBack();
      Toast.show(UI.esc(e.message), 'error', 7000);
    }
  },

  enrollDone(text, type) {
    Modal.close();
    Toast.show(text, type, 6000);
    this.afterEnroll();
  },

  afterEnroll() {
    if (Route.get().startsWith('device')) DevicePage.refreshPeople();
    else if (document.getElementById('btnNewEmp') || document.getElementById('btnClearFilters')) this.loadTable();
  },
};
