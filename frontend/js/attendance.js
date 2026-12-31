/* attendance.js — Registros de asistencia */

const AttendancePage = {
  page: 1, filters: {},
  currentTab: 'records',

  async render(tab = 'records') {
    this.currentTab = tab;

    document.getElementById('pageContent').innerHTML = `
      <div>
        <button class="att-tab-btn active" data-tab="records" onclick="AttendancePage.switchTab('records')">Registros diarios</button>
        <button class="att-tab-btn" data-tab="recent" onclick="AttendancePage.switchTab('recent')">Últimos movimientos</button>
        ${Auth.canManageEmployees() ? `
          <div class="tabs-action">
            <button class="btn btn-primary" onclick="AttendancePage.openManualPunchModal()">${Icons.plus()} Registrar marcación</button>
          </div>` : ''}
      </div>
      <div id="attTabContent"></div>
    `;

    await this.switchTab(tab);
  },

  async switchTab(tab) {
    this.currentTab = tab;
    document.querySelectorAll('.att-tab-btn').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.tab === tab);
    });

    const content = document.getElementById('attTabContent');

    if (tab === 'records') {
      content.innerHTML = `
        <div class="filter-bar">
          <div class="field wide">
            <label for="fSearch">Empleado</label>
            <input type="text" id="fSearch" placeholder="Nombre o código" />
          </div>
          <div class="field wide">
            <label for="fDateRange">Fechas</label>
            <input type="text" id="fDateRange" placeholder="Elegir fechas" />
          </div>
          <div class="field">
            <label for="fQuickRange">Período</label>
            <select id="fQuickRange" onchange="AttendancePage.setDateRange(this.value)">
              <option value="">Personalizado</option>
              <option value="today">Hoy</option>
              <option value="yesterday">Ayer</option>
              <option value="week">Últimos 7 días</option>
              <option value="month">Este mes</option>
              <option value="last_month">Mes pasado</option>
            </select>
          </div>
          <div class="filter-actions">
            <button class="btn btn-secondary" id="btnFilter">Actualizar</button>
            ${Auth.canManageEmployees() ? `<button class="btn btn-primary only-mobile" onclick="AttendancePage.openManualPunchModal()">Registrar marcación</button>` : ''}
          </div>
        </div>

        <div class="table-card">
          <div class="table-wrap">
            <table>
              <thead><tr>
                <th>Empleado</th><th>Código</th><th>Departamento</th><th>Fecha</th><th>Jornada</th>
                <th>Entrada</th><th>Sale a almorzar</th><th>Regresa</th><th>Salida</th><th>Estado</th><th>Justificación</th>
              </tr></thead>
              <tbody id="attTable">${UI.skeletonRows(8, 11)}</tbody>
            </table>
          </div>
          <div class="pagination" id="attPag"></div>
        </div>`;

      const now = new Date();
      const today = UI.isoDate(now);
      const firstDay = UI.isoDate(new Date(now.getFullYear(), now.getMonth(), 1));
      this._fp = flatpickr('#fDateRange', {
        mode: 'range', locale: 'es', showMonths: 2,
        dateFormat: 'Y-m-d', altInput: true, altFormat: 'd M Y',
        defaultDate: [firstDay, today],
        onClose: (selectedDates) => {
          if (selectedDates.length === 2 || selectedDates.length === 1) {
            this.page = 1;
            this.loadTable();
          }
        }
      });
      
      let searchTimeout = null;
      document.getElementById('fSearch').addEventListener('input', () => {
        clearTimeout(searchTimeout);
        searchTimeout = setTimeout(() => {
          this.page = 1; this.loadTable();
        }, 300);
      });

      document.getElementById('btnFilter').addEventListener('click', () => { this.page = 1; this.loadTable(); });
      await this.loadTable();

    } else if (tab === 'recent') {
      content.innerHTML = `
        <div class="card" style="max-width: 760px">
          <div class="panel-head">
            <div>
              <h3 class="panel-title">Últimos movimientos</h3>
              <div class="panel-sub">Marcaciones más recientes recibidas del lector</div>
            </div>
            <button class="btn btn-secondary btn-sm" onclick="AttendancePage.loadRecent()">Actualizar</button>
          </div>
          <div class="person-list" id="recentListAtt"><div class="skeleton sk-kpi"></div></div>
        </div>`;

      await this.loadRecent();
    }
  },

  setDateRange(range) {
    if (!this._fp) return;
    const today = new Date();
    let start = new Date();
    let end = new Date();
    
    if (range === 'today') {
      // already set
    } else if (range === 'yesterday') {
      start.setDate(today.getDate() - 1);
      end.setDate(today.getDate() - 1);
    } else if (range === 'week') {
      start.setDate(today.getDate() - 7);
    } else if (range === 'month') {
      start = new Date(today.getFullYear(), today.getMonth(), 1);
    } else if (range === 'last_month') {
      start = new Date(today.getFullYear(), today.getMonth() - 1, 1);
      end = new Date(today.getFullYear(), today.getMonth(), 0);
    }
    
    this._fp.setDate([start, end]);
    document.getElementById('fQuickRange').value = ''; // Reset select visually
    // Auto submit filter when a quick button is pressed
    document.getElementById('btnFilter').click();
  },

  async loadTable(page = 1) {
    const p = new URLSearchParams({ page: this.page, page_size: 50 });
    const search = document.getElementById('fSearch').value;
    const range = document.getElementById('fDateRange').value;
    if (search) p.set('search', search);
    if (range) {
      const dates = range.split(range.includes(' a ') ? ' a ' : ' to ');
      if (dates.length > 0 && dates[0]) p.set('date_from', dates[0]);
      if (dates.length > 1 && dates[1]) p.set('date_to', dates[1]);
      else if (dates.length === 1 && dates[0]) p.set('date_to', dates[0]);
    }

    try {
      const data = await API.get(`/api/attendance/daily-summary?${p}`);
      const tbody = document.getElementById('attTable');
      
      if (!data?.items?.length) {
        tbody.innerHTML = `<tr><td colspan="11">${UI.empty('Sin registros', 'Prueba con otras fechas o borra la búsqueda.')}</td></tr>`;
        document.getElementById('attPag').innerHTML = '';
        return;
      }

      // Guardar items cargados para justificaciones u otros modales
      AttendancePage.currentItems = data.items || [];
      
      tbody.innerHTML = data.items.map(r => {
        const d = UI.day(r);
        const name = UI.arg(r.employee_name);
        return `
        <tr>
          <td><button type="button" class="cell-person" onclick="AttendancePage.showEmployeeCard(${r.employee_id}, ${name}, ${UI.arg(r.employee_code)})" title="Ver ficha">
            ${UI.avatar(r.employee_name, r.photo_path)}<span>${UI.esc(r.employee_name)}</span>
          </button></td>
          <td><code>${UI.esc(r.employee_code)}</code></td>
          <td>${UI.esc(r.department)}</td>
          <td class="cell-date">${new Date(r.date + 'T00:00:00').toLocaleDateString('es', { day: '2-digit', month: 'short', year: 'numeric' })}</td>
          <td>${UI.scheduleBadge(r.schedule_type)}</td>
          <td>${d.entry}</td>
          <td>${d.lunchOut}</td>
          <td>${d.lunchIn}</td>
          <td>${d.exit}</td>
          <td>${d.status}</td>
          <td>${this.justificationCell(r, name)}</td>
        </tr>`;
      }).join('');

      document.getElementById('attPag').innerHTML = UI.pagination(data, 'AttendancePage.goPage');
    } catch(e) { Toast.show('Error cargando asistencia', 'error'); }
  },

  justificationCell(r, name) {
    const j = r.justification;
    if (j) {
      return `<div style="display:flex;align-items:center;gap:6px">
        <button type="button" class="badge badge-purple" title="${UI.esc(j.reason)}" onclick="AttendancePage.openJustifyModal(${r.employee_id}, '${r.date}', ${name}, '${j.justification_type}')">Justificado</button>
        ${j.document_path ? `<a href="/uploads/${UI.esc(j.document_path)}" target="_blank" class="btn-icon" title="Ver comprobante" aria-label="Ver comprobante">${UI.icon('<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline>', 14)}</a>` : ''}
        <button class="btn-icon" onclick="AttendancePage.removeJustification(${j.id})" title="Quitar justificación" aria-label="Quitar justificación">${UI.icon('<line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line>', 14)}</button>
      </div>`;
    }
    if (!r.is_present || r.is_late || r.missing_punches) {
      return `<button class="btn btn-secondary btn-sm" onclick="AttendancePage.openJustifyModal(${r.employee_id}, '${r.date}', ${name}, '${!r.is_present ? 'absence' : 'lateness'}')">Justificar</button>`;
    }
    return '<span class="cell-muted">—</span>';
  },

  goPage(p) { this.page = p; this.loadTable(); },

  // Vuelve a cargar la pestaña abierta
  refresh() { return this.currentTab === 'recent' ? this.loadRecent() : this.loadTable(); },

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
            <div class="person-name">${UI.esc(e.employee_name)}</div>
            <div class="person-meta">${UI.esc(e.department)}</div>
          </div>
          ${e.event_type === 'entry' ? (e.is_late ? '<span class="badge badge-yellow">Entrada tarde</span>' : '<span class="badge badge-green">Entrada</span>') : '<span class="badge badge-gray">Salida</span>'}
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
            <h3>${UI.esc(emp.full_name)}</h3>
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
          <button class="btn btn-primary" onclick="Modal.close(); ReportsPage.openForEmployee(${emp.id})">Ver reporte detallado</button>
          <button class="btn btn-secondary" onclick="Modal.close(); window.location.hash='#leaves'; setTimeout(() => { LeavesPage.openForm(); setTimeout(() => { const selectEmp = document.getElementById('leaveEmpId'); if (selectEmp) selectEmp.value = ${emp.id}; }, 200); }, 200);">Registrar novedad</button>
          <button class="btn btn-secondary" onclick="Modal.close(); window.location.hash='#parameters'; setTimeout(() => { ParametersPage.switchTab('schedules'); setTimeout(() => { if (typeof SchedulesPage !== 'undefined') SchedulesPage.switchSubTab('matrix'); }, 150); }, 200);">Ver horario de la semana</button>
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

  async openManualPunchModal() {
    try {
      const employees = await API.get('/api/employees?limit=5000') || [];
      this._employeeOptionsData = employees;
      
      const now = new Date();
      // format to YYYY-MM-DDTHH:MM
      const localISO = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

      Modal.open('Registrar marcación manual', `
        <div class="field">
          <label for="manPunchSearch">Empleado</label>
          <input type="text" id="manPunchSearch" placeholder="Buscar por nombre o código" oninput="AttendancePage.filterEmployees(this.value)" autocomplete="off" style="margin-bottom:8px" />
          <select id="manPunchEmpId" size="5" aria-label="Resultados">${this.employeeOptions(employees)}</select>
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
            <input type="text" id="manPunchTime" value="${localISO}" />
          </div>
        </div>
      `, `
        <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
        <button class="btn btn-primary" onclick="AttendancePage.submitManualPunch()">Registrar marcación</button>
      `);

      setTimeout(() => {
        if (window.flatpickr) {
          flatpickr("#manPunchTime", {
            enableTime: true,
            dateFormat: "Y-m-d\\TH:i",
            locale: "es",
            time_24hr: true,
            defaultDate: localISO
          });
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

    if (!employeeId) { Toast.show("Debe seleccionar un colaborador", "warning"); return; }
    if (!timeVal) { Toast.show("Debe ingresar la fecha y hora", "warning"); return; }

    try {
      await API.post('/api/attendance/manual', {
        employee_id: parseInt(employeeId),
        event_time: new Date(timeVal).toISOString(),
        event_type: type
      });

      Toast.show("Marcación manual registrada correctamente", "success");
      Modal.close();
      this.refresh();
    } catch (err) {
      Toast.show(err.message || "Error al guardar la marcación manual", "error");
    }
  },

  employeeOptions(employees) {
    return employees.map(e => `<option value="${e.id}">${UI.esc(`${e.first_name} ${e.last_name} (${e.employee_code})`)}</option>`).join('');
  },

  filterEmployees(query) {
    const q = query.toLowerCase();
    const filtered = (this._employeeOptionsData || []).filter(e => 
      (e.first_name || '').toLowerCase().includes(q) || 
      (e.last_name || '').toLowerCase().includes(q) || 
      (e.employee_code || '').toLowerCase().includes(q)
    );
    const select = document.getElementById('manPunchEmpId');
    if (!select) return;
    
    select.innerHTML = this.employeeOptions(filtered);
    if (filtered.length > 0) select.selectedIndex = 0;
  }
};
