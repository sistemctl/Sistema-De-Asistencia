/* leaves.js — Novedades: vacaciones, incapacidades, licencias y suspensiones */

const LeavesPage = {
  leaves: [],
  page: 1,
  limit: 50,

  types: {
    vacation: ['Vacaciones', 'green'],
    medical: ['Incapacidad médica', 'purple'],
    paid_leave: ['Licencia remunerada', 'blue'],
    unpaid_leave: ['Licencia no remunerada', 'yellow'],
    suspension: ['Suspensión', 'red'],
  },

  typeBadge(type) {
    const [name, color] = this.types[type] || [type, 'gray'];
    return `<span class="badge badge-${color}">${UI.esc(name)}</span>`;
  },

  typeOptions(selected) {
    return Object.entries(this.types).map(([id, [name]]) => `<option value="${id}" ${id === selected ? 'selected' : ''}>${name}</option>`).join('');
  },

  days: l => Math.round((new Date(l.end_date) - new Date(l.start_date)) / 864e5) + 1,
  daysText: n => `${n} ${n === 1 ? 'día' : 'días'}`,

  period(l) {
    const show = d => new Date(d + 'T00:00:00').toLocaleDateString('es', { day: 'numeric', month: 'short', year: 'numeric' });
    return l.start_date === l.end_date ? show(l.start_date) : `${show(l.start_date)} – ${show(l.end_date)}`;
  },

  // Días de cada novedad que caen dentro del año
  daysInYear(l, year) {
    const start = l.start_date > `${year}-01-01` ? l.start_date : `${year}-01-01`;
    const end = l.end_date < `${year}-12-31` ? l.end_date : `${year}-12-31`;
    return start > end ? 0 : this.days({ start_date: start, end_date: end });
  },

  async render() {
    const container = document.getElementById('pageContent');
    if (!container) return;
    const canEdit = Auth.can('leaves.edit');
    this.page = 1;

    container.innerHTML = `
      <div class="filter-bar">
        <div class="field wide">
          <label for="filterSearch">Empleado</label>
          <input type="text" id="filterSearch" placeholder="Nombre o código" />
        </div>
        ${UI.filterSheet(`
        <div class="field">
          <label for="filterType">Tipo</label>
          <select id="filterType"><option value="">Todos</option>${this.typeOptions()}</select>
        </div>
        ${UI.rangeField('filterDates')}`, "document.getElementById('btnResetFilters').click()")}
        <div class="filter-actions hide-mobile">
          <button class="btn btn-secondary" id="btnResetFilters" data-clear hidden>Limpiar</button>
        </div>
        ${canEdit ? `<button class="btn btn-primary filter-end" id="btnNewLeave">${Icons.plus()} Registrar novedad</button>` : Auth.can('corrections.request') ? `<button class="btn btn-primary filter-end" onclick="askCorrection({ kind: 'leave' })">${Icons.plus()} Pedir novedad</button>` : ''}
      </div>

      <div class="table-card">
        <div class="table-wrap">
          <table class="table-auto leaves-table">
            <thead><tr>
              <th>Empleado</th><th class="hide-mobile">Tipo</th><th class="hide-mobile">Fechas</th><th class="num hide-mobile">Duración</th><th class="hide-mobile">Observaciones</th>
              ${canEdit ? '<th class="cell-actions"><span class="sr-only">Acciones</span></th>' : ''}
            </tr></thead>
            <tbody id="leavesTableBody">${UI.skeletonRows(6, 6)}</tbody>
          </table>
        </div>
        <div class="pagination" id="leavesPagination"></div>
      </div>`;

    const filters = ['filterSearch', 'filterType'].map(id => document.getElementById(id));
    const apply = () => { this.page = 1; this.loadTable(); };
    let timer = null;
    filters[0].addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(apply, 300); });
    filters[1].addEventListener('change', apply);
    UI.initRange('filterDates', '', apply);
    document.getElementById('btnResetFilters').addEventListener('click', () => { filters.forEach(f => { f.value = ''; }); UI.setRange('filterDates', ''); apply(); });
    document.getElementById('btnNewLeave')?.addEventListener('click', () => this.openForm());

    await this.loadTable();
  },

  async loadTable() {
    UI.syncFilters();
    try {
      const value = id => document.getElementById(id).value.trim();
      const search = value('filterSearch');
      const params = new URLSearchParams();
      if (value('filterType')) params.set('leave_type', value('filterType'));
      const { from, to } = UI.range('filterDates');
      if (from) { params.set('date_from', from); params.set('date_to', to); }

      this.leaves = await API.get(`/api/leaves${params.size ? `?${params}` : ''}`) || [];
      const tbody = document.getElementById('leavesTableBody');
      if (!tbody) return;

      const found = search ? this.leaves.filter(l => l.employee && UI.matches(l.employee, search)) : this.leaves;
      const canEdit = Auth.can('leaves.edit');
      const pages = Math.ceil(found.length / this.limit) || 1;
      this.page = Math.min(this.page, pages);
      document.getElementById('leavesPagination').innerHTML = found.length
        ? UI.pagination({ total: found.length, page: this.page, pages }, 'LeavesPage.goPage') : '';

      if (!found.length) {
        const filtered = search || params.size;
        tbody.innerHTML = `<tr><td colspan="6">${UI.empty(filtered ? 'Ninguna novedad coincide con los filtros' : 'No hay novedades registradas',
          filtered ? '' : 'Registra aquí vacaciones, incapacidades, licencias y suspensiones.',
          filtered || !canEdit ? '' : '<button class="btn btn-primary" onclick="LeavesPage.openForm()">Registrar novedad</button>')}</td></tr>`;
        return;
      }

      const today = UI.isoDate();
      tbody.innerHTML = found.slice((this.page - 1) * this.limit, this.page * this.limit).map(l => {
        const name = UI.name(l.employee?.full_name) || `Empleado ${l.employee_id}`;
        return `
          <tr>
            <td>
              <button type="button" class="cell-person" onclick="LeavesPage.showEmployeeLeaveSummary(${l.employee_id}, ${UI.arg(name)})" title="Ver su historial de novedades">
                ${UI.avatar(name, l.employee?.photo_path)}
                <span>${UI.esc(name)}<span class="cell-note">${UI.esc(l.employee?.employee_code || '')}</span></span>
              </button>
              <div class="only-mobile-block leave-mobile">${this.typeBadge(l.leave_type)}<div class="cell-note">${this.period(l)} · ${this.daysText(this.days(l))}</div></div>
            </td>
            <td class="hide-mobile">${this.typeBadge(l.leave_type)}</td>
            <td class="cell-date hide-mobile">${this.period(l)}${l.start_date <= today && l.end_date >= today ? '<div class="cell-note">En curso</div>' : ''}</td>
            <td class="num cell-date hide-mobile">${this.daysText(this.days(l))}</td>
            <td class="cell-muted cell-clip hide-mobile" title="${UI.esc(l.description || '')}">${l.description ? UI.esc(l.description) : '—'}</td>
            ${canEdit ? `<td class="cell-actions">${Auth.fixes(l.employee_id, 'leaves.edit') ? UI.rowActions(`LeavesPage.openForm(${l.id})`, `LeavesPage.deleteLeave(${l.id})`) : ''}</td>` : ''}
          </tr>`;
      }).join('');
    } catch (e) {
      Toast.show('No se pudo cargar la lista de novedades', 'error');
    }
  },

  goPage(p) {
    this.page = p;
    this.loadTable();
  },

  /* Desde la ficha de un empleado: ir a Novedades con el formulario ya listo */
  openForEmployee(employeeId) {
    Modal.close();
    window.location.hash = '#leaves';
    this.openForm(null, employeeId);
  },

  async openForm(leaveId = null, employeeId = null) {
    const leave = leaveId ? this.leaves.find(l => l.id === leaveId) : null;
    let employees = [];
    if (!leave) {
      try {
        employees = await UI.allEmployees();
      } catch (e) {
        Toast.show('No se pudo cargar la lista de empleados', 'error');
        return;
      }
    }
    const today = UI.isoDate();

    Modal.open(leave ? 'Editar novedad' : 'Registrar novedad', `
      <input type="hidden" id="leaveId" value="${leaveId || ''}">
      <div class="field">
        ${leave
          ? `<span class="field-label">Empleado</span><strong>${UI.esc(UI.name(leave.employee?.full_name) || leave.employee_id)}</strong>`
          : `<label for="leaveEmpSearch">Empleado</label>${UI.picker('leaveEmpSearch', 'leaveEmpId', employees)}`}
      </div>
      <div class="field">
        <label for="leaveType">Tipo</label>
        <select id="leaveType">${this.typeOptions(leave?.leave_type)}</select>
      </div>
      <div class="form-row">
        <div class="field"><label for="leaveStart">Primer día</label><input id="leaveStart" type="date" value="${leave?.start_date || today}" onchange="LeavesPage.onDates(this)" /></div>
        <div class="field"><label for="leaveEnd">Último día</label><input id="leaveEnd" type="date" value="${leave?.end_date || today}" onchange="LeavesPage.onDates(this)" /></div>
      </div>
      <div class="field-hint" id="leaveDays" aria-live="polite"></div>
      <div class="field">
        <label for="leaveDesc">Observaciones (opcional)</label>
        <textarea id="leaveDesc" rows="3">${UI.esc(leave?.description)}</textarea>
      </div>`,
      `<button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
       <button class="btn btn-primary" onclick="LeavesPage.saveLeave()">Guardar</button>`);

    if (employeeId) {
      const select = document.getElementById('leaveEmpId');
      select.value = employeeId;
      select.selectedOptions[0]?.scrollIntoView({ block: 'nearest' });
    }
    this.onDates();
  },

  onDates(changed) {
    const start = document.getElementById('leaveStart'), end = document.getElementById('leaveEnd');
    // Al adelantar el inicio más allá del fin, el fin lo acompaña
    if (changed === start && start.value > end.value) end.value = start.value;
    const valid = start.value && end.value && start.value <= end.value;
    document.getElementById('leaveDays').textContent = valid
      ? `Duración: ${this.daysText(this.days({ start_date: start.value, end_date: end.value }))}, contando el primero y el último.` : 'El último día debe ser igual o posterior al primero.';
  },

  async saveLeave() {
    const value = id => document.getElementById(id)?.value;
    const leaveId = value('leaveId');
    const body = {
      leave_type: value('leaveType'),
      start_date: value('leaveStart'),
      end_date: value('leaveEnd'),
      description: value('leaveDesc').trim() || null,
    };
    if (!leaveId && !value('leaveEmpId')) { Toast.show('Elige un empleado de la lista', 'warning'); return; }
    if (!body.start_date || !body.end_date) { Toast.show('Elige el primer y el último día', 'warning'); return; }
    if (body.end_date < body.start_date) { Toast.show('El último día debe ser igual o posterior al primero', 'warning'); return; }

    try {
      if (leaveId) await API.put(`/api/leaves/${leaveId}`, body);
      else await API.post('/api/leaves', { employee_id: parseInt(value('leaveEmpId')), ...body });
      Toast.show('Novedad guardada', 'success');
      Modal.close();
      if (document.getElementById('leavesTableBody')) this.loadTable();
    } catch (e) {
      Toast.show(e.message || 'No se pudo guardar la novedad', 'error');
    }
  },

  deleteLeave(id) {
    const l = this.leaves.find(x => x.id === id);
    const type = this.types[l.leave_type]?.[0] || l.leave_type;
    Modal.confirm('¿Eliminar novedad?', `<strong>${UI.esc(type)}</strong> de <strong>${UI.esc(UI.name(l.employee?.full_name) || l.employee_id)}</strong> (${this.period(l)}). Esos días volverán a contar como días normales.`, async () => {
      try {
        await API.delete(`/api/leaves/${id}`);
        Toast.show('Novedad eliminada', 'success');
        this.loadTable();
      } catch (e) {
        Toast.show(e.message || 'No se pudo eliminar la novedad', 'error');
      }
    });
  },

  async showEmployeeLeaveSummary(employeeId, employeeName) {
    try {
      // Historial completo: no depende de los filtros de la lista
      const leaves = (await API.get(`/api/leaves?employee_id=${employeeId}`) || []).filter(l => l.employee_id === employeeId);
      const year = new Date().getFullYear();
      const total = test => leaves.filter(test).reduce((sum, l) => sum + this.daysInYear(l, year), 0);
      const stat = (label, n) => `<div class="stat"><span class="stat-label">${label}</span><span class="stat-value">${n}</span><span class="stat-sub">${n === 1 ? 'día' : 'días'} en ${year}</span></div>`;

      Modal.open(employeeName, `
        <div class="stat-grid compact">
          ${stat('Vacaciones', total(l => l.leave_type === 'vacation'))}
          ${stat('Incapacidades', total(l => l.leave_type === 'medical'))}
          ${stat('Otras', total(l => !['vacation', 'medical'].includes(l.leave_type)))}
        </div>
        ${UI.table([
          ['Tipo', l => this.typeBadge(l.leave_type)],
          ['Fechas', l => this.period(l), 'cell-date'],
          ['Duración', l => this.daysText(this.days(l)), 'num'],
          ['Observaciones', l => l.description ? UI.esc(l.description) : '—', 'cell-muted'],
        ], leaves)}`, '<button class="btn btn-secondary" onclick="Modal.close()">Cerrar</button>');
      document.getElementById('modalBox').style.maxWidth = '720px';
    } catch (e) {
      Toast.show('No se pudo cargar el historial', 'error');
    }
  },
};
