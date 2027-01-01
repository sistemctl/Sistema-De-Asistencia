/* attendance.js — Registros de asistencia */

const AttendancePage = {
  page: 1, filters: {},
  currentTab: 'records',

  async renderRecords(content) {
    this.currentTab = 'records';
    content.innerHTML = `
      <div class="filter-bar">
        <div class="field wide">
          <label for="fSearch">Empleado</label>
          <input type="text" id="fSearch" placeholder="Nombre o código" />
        </div>
        ${UI.filterSheet(UI.rangeField('fDateRange', 'thisMonth'), 'AttendancePage.clearFilters()')}
        <div class="filter-actions">
          <button class="btn btn-secondary hide-mobile" data-clear hidden onclick="AttendancePage.clearFilters()">Limpiar</button>
          <button class="btn-icon tall hide-mobile" id="btnFilter" title="Actualizar" aria-label="Actualizar">${Icons.refresh()}</button>
          ${Auth.can('attendance.edit') ? `<button class="btn btn-primary only-mobile" onclick="AttendancePage.openManualPunchModal()">Registrar marcación</button>` : Auth.can('corrections.request') ? '<button class="btn btn-primary only-mobile" onclick="askCorrection()">Pedir corrección</button>' : ''}
        </div>
      </div>

      <div class="table-card">
        <div class="table-wrap">
          <table class="day-list">
            <thead><tr>
              <th>Empleado</th><th>Departamento</th><th>Fecha</th><th>Jornada</th>
              <th>Entrada</th><th>Almuerzo</th><th>Salida</th><th>Estado</th><th>Justificación</th>
            </tr></thead>
            <tbody id="attTable">${UI.skeletonRows(8, 9)}</tbody>
          </table>
        </div>
        <div class="pagination" id="attPag"></div>
      </div>`;

    UI.initRange('fDateRange', 'thisMonth', () => { this.page = 1; this.loadTable(); });

    let searchTimeout = null;
    document.getElementById('fSearch').addEventListener('input', () => {
      clearTimeout(searchTimeout);
      searchTimeout = setTimeout(() => {
        this.page = 1; this.loadTable();
      }, 300);
    });

    document.getElementById('btnFilter').addEventListener('click', () => { this.page = 1; this.loadTable(); });
    await this.loadTable();
  },

  async renderRecent(content) {
    this.currentTab = 'recent';
    content.innerHTML = `
      <div class="card">
        <div class="panel-head">
          <div>
            <h3 class="panel-title">Últimas marcaciones</h3>
            <div class="panel-sub">Marcaciones más recientes recibidas de las terminales</div>
          </div>
          <button class="btn btn-secondary btn-sm" onclick="AttendancePage.loadRecent()">Actualizar</button>
        </div>
        <div class="person-list wide" id="recentListAtt"><div class="skeleton sk-kpi"></div></div>
      </div>`;

    await this.loadRecent();
  },

  clearFilters() {
    document.getElementById('fSearch').value = '';
    UI.setRange('fDateRange', 'thisMonth');
    this.page = 1;
    this.loadTable();
  },

  async loadTable(page = 1) {
    UI.syncFilters();
    const p = new URLSearchParams({ page: this.page, page_size: 50 });
    const search = document.getElementById('fSearch').value;
    const { from, to } = UI.range('fDateRange');
    if (search) p.set('search', search);
    if (from) { p.set('date_from', from); p.set('date_to', to); }

    try {
      const data = await API.get(`/api/attendance/daily-summary?${p}`);
      const tbody = document.getElementById('attTable');
      
      if (!data?.items?.length) {
        tbody.innerHTML = `<tr><td colspan="9">${UI.empty('Sin registros', 'Prueba con otras fechas o borra la búsqueda.')}</td></tr>`;
        document.getElementById('attPag').innerHTML = '';
        return;
      }

      // Guardar items cargados para justificaciones u otros modales
      AttendancePage.currentItems = data.items || [];
      
      tbody.innerHTML = data.items.map(r => {
        const d = UI.day(r);
        const name = UI.arg(UI.name(r.employee_name));
        return `
        <tr>
          <td><button type="button" class="cell-person" onclick="AttendancePage.showEmployeeCard(${r.employee_id}, ${name}, ${UI.arg(r.employee_code)})" title="Ver ficha">
            ${UI.avatar(r.employee_name, r.photo_path)}<span>${UI.esc(UI.name(r.employee_name))}<span class="cell-note hide-mobile">${UI.esc(r.employee_code)}</span>${UI.dayMeta(r)}</span>
          </button></td>
          <td class="hide-mobile">${UI.esc(r.department && r.department !== '-' ? r.department : '—')}</td>
          ${UI.dayCells(r, d, true)}
          <td class="day-extra">${this.justificationCell(r, name)}</td>
        </tr>`;
      }).join('');

      document.getElementById('attPag').innerHTML = UI.pagination(data, 'AttendancePage.goPage');
    } catch(e) { Toast.show('Error cargando asistencia', 'error'); }
  },

  justificationCell(r, name) {
    const j = r.justification, canEdit = Auth.fixes(r.employee_id);
    if (j) {
      return `<div style="display:flex;align-items:center;gap:6px">
        <${canEdit ? `button type="button" onclick="AttendancePage.openJustifyModal(${r.employee_id}, '${r.date}', ${name}, '${j.justification_type}')"` : 'span'} class="badge badge-purple" title="${UI.esc(j.reason)}">Justificado</${canEdit ? 'button' : 'span'}>
        ${j.document_path ? `<a href="/uploads/${UI.esc(j.document_path)}" target="_blank" class="btn-icon" title="Ver comprobante" aria-label="Ver comprobante">${UI.icon('<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline>', 14)}</a>` : ''}
        ${!canEdit ? '' : `<button class="btn-icon" onclick="AttendancePage.removeJustification(${j.id})" title="Quitar justificación" aria-label="Quitar justificación">${UI.icon('<line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line>', 14)}</button>`}
      </div>`;
    }
    if (r.after_shift) return '<span class="cell-muted">—</span>';
    const type = !r.is_present ? 'absence' : 'lateness', due = !r.is_present || r.is_late || r.missing_punches;
    if (due && Auth.asks(r.employee_id)) return `<button class="btn btn-secondary btn-sm" onclick="askCorrection({ kind: 'justification', employee_id: ${r.employee_id}, name: ${name}, date: '${r.date}', type: '${type}' })">Pedir justificación</button>`;
    if (canEdit && due) {
      return `<button class="btn btn-secondary btn-sm" onclick="AttendancePage.openJustifyModal(${r.employee_id}, '${r.date}', ${name}, '${type}')">Justificar</button>`;
    }
    return '<span class="cell-muted">—</span>';
  },

  goPage(p) { this.page = p; this.loadTable(); },

  // Vuelve a cargar la pestaña abierta
  refresh() { return AttendanceScreen.current === 'review' ? ReviewPage.load() : AttendanceScreen.current === 'lunch' ? LunchPage.load() : Route.get() === 'attendance/rejected' ? RejectedPage.load() : this.currentTab === 'recent' ? this.loadRecent() : this.loadTable(); },

  async loadRecent() {
    try {
      const items = await API.get('/api/dashboard/recent-events');
      const list = document.getElementById('recentListAtt');
      if (!list) return;
      if (!items?.length) {
        list.innerHTML = UI.empty('Aún no hay marcaciones');
        return;
      }
      list.innerHTML = items.map(e => `
        <div class="person-row">
          ${UI.avatar(e.employee_name, e.photo_path)}
          <div class="grow">
            <div class="person-name">${UI.esc(UI.name(e.employee_name))}</div>
            <div class="person-meta">${UI.esc(e.department || 'Sin departamento')}</div>${UI.rejected(e.rejected)}
          </div>
          ${!e.event_type ? '<span class="badge badge-gray">Marcación</span>' : e.event_type === 'entry' ? (e.is_late ? '<span class="badge badge-yellow">Entrada con tardanza</span>' : '<span class="badge badge-green">Entrada</span>') : '<span class="badge badge-gray">Salida</span>'}
          <div class="person-end">${new Date(e.event_time).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' })}<div class="person-meta">${this.timeAgo(e.event_time)}</div></div>
        </div>`).join('');
    } catch(e) { console.warn(e); }
  },

  timeAgo(iso) {
    const diff = Math.floor((Date.now() - new Date(iso)) / 1000);
    if (diff < 60) return 'hace un momento';
    if (diff < 3600) return `hace ${Math.floor(diff/60)} min`;
    if (diff < 86400) return `hace ${Math.floor(diff/3600)} h`;
    return new Date(iso).toLocaleDateString('es');
  },

  async showEmployeeCard(employeeId, employeeName, employeeCode) {
    try {
      Modal.openDrawer('Ficha del empleado', '<div class="loading-overlay"><div class="spinner"></div></div>');

      const emp = await API.get(`/api/employees/${employeeId}`);
      if (!emp) {
        Toast.show("No se pudo cargar la información del empleado", "error");
        Modal.close();
        return;
      }

      const row = (label, value) => `<div><dt>${label}</dt><dd>${UI.esc(value || 'Sin asignar')}</dd></div>`;
      Modal.openDrawer('Ficha del empleado', `
        <div class="sheet-head">
          ${UI.avatar(emp.full_name, emp.photo_path)}
          <div>
            <h3>${UI.esc(UI.name(emp.full_name))}</h3>
            <div class="cell-muted">Código <code>${UI.esc(emp.employee_code)}</code></div>
          </div>
        </div>
        <dl class="data-list">
          ${row('Cargo', emp.position?.name)}
          ${row('Departamento', emp.department?.name)}
          ${row('Horario', emp.schedule?.name)}
          ${row('Tarjeta', emp.card_number)}
        </dl>
        <div class="sheet-actions">
          ${Auth.can('reports.view') ? `<button class="btn btn-primary" onclick="Modal.close(); ReportsPage.openForEmployee(${emp.id})">Ver reporte detallado</button>` : ''}
          ${Auth.fixes(emp.id, 'leaves.edit') ? `<button class="btn btn-secondary" onclick="LeavesPage.openForEmployee(${emp.id})">Registrar novedad</button>` : Auth.asks(emp.id, 'leaves.edit') ? `<button class="btn btn-secondary" onclick="askCorrection({ employee_id: ${emp.id}, name: ${UI.arg(emp.full_name)} })">Pedir corrección</button>` : ''}
          ${Auth.can('schedules.view') ? `<button class="btn btn-secondary" onclick="SchedulesPage.openForEmployee(${UI.arg(emp.full_name)})">Ver horario de la semana</button>` : ''}
        </div>
      `, '<button class="btn btn-secondary" onclick="Modal.close()">Cerrar</button>');
    } catch(err) {
      console.error(err);
      Toast.show("Error al obtener información del empleado", "error");
      Modal.close();
    }
  },

  openJustifyModal(employeeId, dateStr, employeeName, defaultType) {
    const item = (AttendancePage.currentItems || []).find(x => x.employee_id === employeeId && x.date === dateStr);
    const existingJust = item ? item.justification : null;
    const existingReason = existingJust ? existingJust.reason : '';
    const existingOverride = existingJust ? existingJust.override_status : (defaultType === 'absence' ? 'present' : 'on_time');
    const existingDocPath = existingJust ? existingJust.document_path : null;

    const option = (value, text, selected) => `<option value="${value}" ${selected === value ? 'selected' : ''}>${text}</option>`;
    const html = `
      <form id="justifyForm" onsubmit="event.preventDefault(); AttendancePage.submitJustification(${employeeId}, '${dateStr}')">
        <p style="margin-bottom:16px"><strong>${UI.esc(employeeName)}</strong><br><span class="cell-muted">${new Date(dateStr + 'T00:00:00').toLocaleDateString('es', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}</span></p>
        <div class="form-row">
          <div class="field">
            <label for="justType">Qué se justifica</label>
            <select id="justType">
              ${option('absence', 'Ausencia', defaultType)}${option('lateness', 'Tardanza', defaultType)}${option('other', 'Otro motivo', defaultType)}
            </select>
          </div>
          <div class="field">
            <label for="justOverride">El día quedará como</label>
            <select id="justOverride">
              ${option('present', 'Presente', existingOverride)}${option('on_time', 'A tiempo, sin tardanza', existingOverride)}
            </select>
          </div>
        </div>
        <div class="field">
          <label for="justReason">Motivo</label>
          <textarea id="justReason" rows="4" required>${UI.esc(existingReason)}</textarea>
        </div>
        <div class="field">
          <label for="justFile">Comprobante (opcional)</label>
          <input type="file" id="justFile" accept=".pdf,.png,.jpg,.jpeg" />
          <div class="field-hint">PDF o imagen, máximo 5 MB.${existingDocPath ? ` <a href="/uploads/${UI.esc(existingDocPath)}" target="_blank">Ver el comprobante actual</a>` : ''}</div>
        </div>
      </form>
    `;
    const footer = `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
      <button class="btn btn-primary" onclick="document.getElementById('justifyForm').requestSubmit()">Guardar justificación</button>
    `;
    Modal.open('Justificar asistencia', html, footer);
  },

  async submitJustification(employeeId, dateStr) {
    const saveBtn = document.querySelector('button[onclick="document.getElementById(\'justifyForm\').requestSubmit()"]');
    if (saveBtn) saveBtn.classList.add('btn-loading');

    const type = document.getElementById('justType').value;
    const override = document.getElementById('justOverride').value;
    const reason = document.getElementById('justReason').value.trim();
    const fileInput = document.getElementById('justFile');

    if (!reason) {
      if (saveBtn) saveBtn.classList.remove('btn-loading');
      Toast.show('El motivo es obligatorio', 'warning');
      return;
    }

    const formData = new FormData();
    formData.append('employee_id', employeeId);
    formData.append('date', dateStr);
    formData.append('justification_type', type);
    formData.append('override_status', override);
    formData.append('reason', reason);

    if (fileInput && fileInput.files[0]) {
      const file = fileInput.files[0];
      if (file.size > 5 * 1024 * 1024) {
        if (saveBtn) saveBtn.classList.remove('btn-loading');
        Toast.show('El archivo excede el tamaño máximo permitido de 5MB', 'error');
        return;
      }
      formData.append('file', file);
    }

    try {
      const res = await API.postForm('/api/attendance/justify', formData);
      if (res && res.id) {
        Toast.show('Justificación guardada correctamente', 'success');
        Modal.close();
        this.loadTable();
      } else {
        Toast.show('Error al guardar justificación', 'error');
      }
    } catch (e) {
      Toast.show(e.message || 'Error de conexión', 'error');
    } finally {
      if (saveBtn) saveBtn.classList.remove('btn-loading');
    }
  },

  removeJustification(justificationId) {
    Modal.confirm('¿Quitar la justificación?', 'El día volverá a mostrar la ausencia o la tardanza original.', async () => {
      try {
        await API.delete(`/api/attendance/justify/${justificationId}`);
        Toast.show('Justificación quitada', 'success');
        this.loadTable();
      } catch (e) {
        Toast.show(e.message || 'No se pudo quitar la justificación', 'error');
      }
    });
  },

  /* about: empleado y día ya elegidos desde otra pantalla. La hora queda vacía: solo la pone quien la sabe */
  async openManualPunchModal(about = null) {
    try {
      const employees = about ? [] : await UI.allEmployees();
      this.afterPunch = about?.done;
      
      const now = new Date();
      // format to YYYY-MM-DDTHH:MM
      const localISO = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

      Modal.open('Registrar marcación manual', `
        <div class="field">
          ${about ? `<span class="field-label">Empleado</span><strong>${UI.esc(UI.name(about.name))}</strong><input type="hidden" id="manPunchEmpId" value="${about.employee_id}">`
            : `<label for="manPunchSearch">Empleado</label>${UI.picker('manPunchSearch', 'manPunchEmpId', employees)}`}
        </div>
        <div class="form-row">
          <div class="field">
            <label for="manPunchType">Tipo</label>
            <select id="manPunchType">
              <option value="entry">Entrada</option>
              <option value="exit">Salida</option>
            </select>
          </div>
          <div class="field">
            <label for="manPunchTime">Fecha y hora</label>
            <input type="text" id="manPunchTime" value="${about ? '' : localISO}" ${about ? 'placeholder="Elige el día y la hora"' : ''} />${about ? `<div class="field-hint">${UI.esc(about.hint)}</div>` : ''}
          </div>
        </div>
      `, `
        <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
        <button class="btn btn-primary" onclick="AttendancePage.submitManualPunch()">Registrar marcación</button>
      `);

      setTimeout(() => {
        if (window.flatpickr) {
          const picker = flatpickr("#manPunchTime", {
            enableTime: true,
            dateFormat: "Y-m-d\\TH:i",
            altInput: true,
            altFormat: "d M Y, H:i",
            locale: "es",
            time_24hr: true,
            defaultDate: about ? null : localISO
          });
          if (about) picker.jumpToDate(about.date);
        }
      }, 50);
    } catch (err) {
      Toast.show("Error al obtener lista de empleados", "error");
    }
  },

  async submitManualPunch() {
    const employeeId = document.getElementById('manPunchEmpId').value;
    const type = document.getElementById('manPunchType').value;
    const timeVal = document.getElementById('manPunchTime').value;

    if (!employeeId) { Toast.show("Selecciona un empleado", "warning"); return; }
    if (!timeVal) { Toast.show("Indica la fecha y la hora", "warning"); return; }

    try {
      await API.post('/api/attendance/manual', {
        employee_id: parseInt(employeeId),
        event_time: timeVal, // hora local: el servidor la compara con la del horario
        event_type: type
      });

      Toast.show("Marcación manual registrada correctamente", "success");
      Modal.close();
      if (this.afterPunch) this.afterPunch(); else this.refresh();
    } catch (err) {
      Toast.show(err.message || "Error al guardar la marcación manual", "error");
    }
  }
};

/* Pestaña «Lecturas rechazadas»: las que el equipo no aceptó pero cuentan como marca. Solo para revisar */
const RejectedPage = {
  page: 1,

  async render(content) {
    this.page = 1;
    content.innerHTML = `
      <div class="filter-bar">
        <div class="field wide"><label for="rjSearch">Empleado</label><input type="text" id="rjSearch" placeholder="Nombre o código"></div>
        ${UI.filterSheet(`
        ${UI.rangeField('rjDates', 'last7')}
        <div class="field"><label for="rjDevice">Terminal</label><select id="rjDevice"><option value="">Todas</option></select></div>
        <div class="field"><label for="rjOnly">Mostrar</label><select id="rjOnly"><option value="">Todas</option><option value="true">Solo si es la única del día</option></select></div>`, 'RejectedPage.clearFilters()')}
        <div class="filter-actions hide-mobile"><button class="btn btn-secondary" data-clear hidden onclick="RejectedPage.clearFilters()">Limpiar</button></div>
        <div class="filter-end"><button class="btn btn-primary" id="rjExport">${Icons.download()} Descargar Excel</button></div>
      </div>
      <p class="cell-muted list-note" id="rjSummary" aria-live="polite"></p>
      <div class="table-card">
        <div class="table-wrap"><table class="table-auto line-list">
          <thead><tr><th>Empleado</th><th class="hide-mobile">Departamento</th><th>Terminal</th><th>Fecha y hora</th><th class="hide-mobile">Motivo</th><th>Ese día</th></tr></thead>
          <tbody id="rjTable">${UI.skeletonRows(8, 6)}</tbody>
        </table></div>
        <div class="pagination" id="rjPag"></div>
      </div>
      <p class="cell-muted door-foot">La terminal identificó al empleado, pero no validó la lectura. Estas marcaciones se incluyen en la asistencia y en los reportes. «Única marcación del día»: no hay otra marcación que confirme la asistencia.</p>`;
    let timer;
    const reload = () => { this.page = 1; this.load(); };
    document.getElementById('rjSearch').addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(reload, 300); });
    UI.initRange('rjDates', 'last7', reload, { maxDate: 'today' });
    ['rjDevice', 'rjOnly'].forEach(id => document.getElementById(id).addEventListener('change', reload));
    document.getElementById('rjExport').onclick = async e => {
      const button = e.currentTarget;
      button.classList.add('btn-loading');
      try { await UI.download(`/api/attendance/rejected/excel?${this.params()}`, `marcaciones_observadas_${UI.isoDate()}.xlsx`); } catch (err) { Toast.show(UI.esc(err.message), 'error'); }
      button.classList.remove('btn-loading');
    };
    API.get('/api/device/status').then(s => document.getElementById('rjDevice')?.insertAdjacentHTML('beforeend', UI.options((s?.devices || []).filter(d => d.purpose !== 'access')))).catch(console.warn);
    await this.load();
  },

  clearFilters() {
    for (const id of ['rjSearch', 'rjDevice', 'rjOnly']) document.getElementById(id).value = '';
    UI.setRange('rjDates', 'last7');
    this.go(1);
  },

  params() {
    const value = id => document.getElementById(id).value.trim();
    const all = { search: value('rjSearch'), date_from: UI.range('rjDates').from, date_to: UI.range('rjDates').to, device_id: value('rjDevice'), only_mark: value('rjOnly') };
    return new URLSearchParams(Object.entries(all).filter(([, v]) => v));
  },

  async load() {
    if (!document.getElementById('rjTable')) return;
    UI.syncFilters();
    const params = this.params(), request = this.request = (this.request || 0) + 1;
    params.set('page', this.page);
    try {
      const data = await API.get(`/api/attendance/rejected?${params}`), body = document.getElementById('rjTable');
      if (!body || !data || request !== this.request) return;
      document.getElementById('rjSummary').textContent = data.total ? `${data.total.toLocaleString('es-CO')} ${data.total === 1 ? 'marcación observada' : 'marcaciones observadas'}. ${data.only_mark.toLocaleString('es-CO')} ${data.only_mark === 1 ? 'es la única marcación del empleado' : 'son la única marcación del empleado'} en el día.` : '';
      body.innerHTML = data.items.map(r => `
        <tr>
          <td><strong>${UI.esc(UI.name(r.employee_name))}</strong><div class="cell-note">${UI.esc(r.employee_code)}</div></td>
          <td class="hide-mobile">${UI.esc(r.department && r.department !== '-' ? r.department : '—')}</td>
          <td>${UI.esc(r.device || '—')}</td>
          <td class="cell-date">${UI.dateTime(r.event_time)}</td>
          <td class="hide-mobile">${UI.esc(r.reason)}</td>
          <td class="line-end">${r.only_mark ? '<span class="badge badge-yellow">Única marcación del día</span>' : '<span class="cell-muted">Con otras marcaciones</span>'}</td>
        </tr>`).join('') || `<tr><td colspan="6">${UI.empty('Sin marcaciones observadas', 'Prueba con otras fechas o borra los filtros.')}</td></tr>`;
      document.getElementById('rjPag').innerHTML = data.pages > 1 ? UI.pagination(data, 'RejectedPage.go') : '';
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  go(page) { RejectedPage.page = page; RejectedPage.load(); },
};
