/* schedules.js — Gestión de Horarios y Turnos */

const SchedulesPage = {
  currentSubTab: 'catalog',
  matrixFilterDept: '',
  matrixFilterPosition: '',
  matrixFilterSchedule: '',

  formatWorkDays(str) {
    if (!str) return '<span style="color:var(--text-3)">No especificado</span>';
    const days = str.split(',').map(Number).sort((a,b) => a - b);
    if (days.length === 0) return '<span style="color:var(--text-3)">Ninguno</span>';
    if (days.length === 7) return '<span style="color:var(--text-1);font-weight:600;">Todos los días</span>';
    
    const dayNamesShort = {
      1: 'Lun', 2: 'Mar', 3: 'Mié', 4: 'Jue', 5: 'Vie', 6: 'Sáb', 7: 'Dom'
    };
    
    // Check if consecutive range
    let isConsecutive = true;
    for (let i = 1; i < days.length; i++) {
      if (days[i] !== days[i-1] + 1) {
        isConsecutive = false;
        break;
      }
    }
    
    if (isConsecutive && days.length > 2) {
      return `<span style="font-weight:500;color:var(--text-2)">${dayNamesShort[days[0]]} a ${dayNamesShort[days[days.length-1]]}</span>`;
    }
    
    return `<span style="font-weight:500;color:var(--text-2)">${days.map(d => dayNamesShort[d]).join(', ')}</span>`;
  },

  async render(subTab = 'catalog') {
    this.currentSubTab = subTab;
    document.getElementById('paramContent').innerHTML = `
      <div class="section-header" style="margin-bottom:16px;">
        <div class="section-title">Horarios y Turnos</div>
      </div>
      
      <!-- Sub-pestañas internas -->
      <div class="subtabs-container" style="margin-bottom:20px; border-bottom:1px solid var(--border); display:flex; gap:24px;">
        <button class="sched-tab-btn ${subTab==='catalog'?'active':''}" onclick="SchedulesPage.switchSubTab('catalog')" style="background:none;border:none;color:var(--text-2);padding:12px 0;font-weight:600;font-size:0.92rem;cursor:pointer;position:relative;transition:color 0.2s;" data-tab="catalog">
          Catálogo de Horarios
        </button>
        <button class="sched-tab-btn ${subTab==='matrix'?'active':''}" onclick="SchedulesPage.switchSubTab('matrix')" style="background:none;border:none;color:var(--text-2);padding:12px 0;font-weight:600;font-size:0.92rem;cursor:pointer;position:relative;transition:color 0.2s;" data-tab="matrix">
          Matriz Semanal
        </button>
        <button class="sched-tab-btn ${subTab==='calendar'?'active':''}" onclick="SchedulesPage.switchSubTab('calendar')" style="background:none;border:none;color:var(--text-2);padding:12px 0;font-weight:600;font-size:0.92rem;cursor:pointer;position:relative;transition:color 0.2s;" data-tab="calendar">
          Calendario Visual
        </button>
      </div>
      <style>
        .sched-tab-btn.active { color: var(--accent) !important; }
        .sched-tab-btn::after { content:''; position:absolute; bottom:-1px; left:0; width:100%; height:2px; background:var(--accent); transform:scaleX(0); transition:transform 0.2s ease; }
        .sched-tab-btn.active::after { transform:scaleX(1); }
        .sched-tab-btn:hover { color:var(--text-1) !important; }
      </style>
      
      <div id="schedSubContent"></div>
    `;

    await this.switchSubTab(subTab);
  },

  async switchSubTab(subTab) {
    this.currentSubTab = subTab;
    document.querySelectorAll('.sched-tab-btn').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.tab === subTab);
    });

    const container = document.getElementById('schedSubContent');
    if (!container) return;

    if (subTab === 'catalog') {
      container.innerHTML = `
        <div class="section-actions" style="margin-bottom:20px; display:flex; justify-content:flex-end;">
          ${Auth.canManageEmployees() ? `
            <button class="btn btn-primary btn-sm" id="btnNewSchedule">
              <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2.5" fill="none" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:middle;margin-right:4px;"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
              Nuevo horario
            </button>
          ` : ''}
        </div>
        <div class="card">
          <div class="table-wrap">
            <table>
              <thead><tr>
                <th>Nombre del Horario</th>
                <th>Días Laborales</th>
                <th>Tipo de Jornada</th>
                <th>Horario de Trabajo</th>
                <th>Fecha de Creación</th>
                <th>Acciones</th>
              </tr></thead>
              <tbody id="scheduleTable">
                ${[1, 2, 3].map(() => `<tr>
                  <td><div class="skeleton sk-text w-50"></div></td>
                  <td><div class="skeleton sk-text w-50"></div></td>
                  <td><div class="skeleton sk-text w-25"></div></td>
                  <td><div class="skeleton sk-text w-50"></div></td>
                  <td><div class="skeleton sk-text w-25"></div></td>
                  <td><div class="skeleton sk-text w-25"></div></td>
                </tr>`).join('')}
              </tbody>
            </table>
          </div>
        </div>`;

      if (Auth.canManageEmployees()) {
        document.getElementById('btnNewSchedule')?.addEventListener('click', () => this.openForm());
      }
      await this.loadTable();
    } else if (subTab === 'matrix') {
      await this.renderWeeklyMatrix(container);
    } else if (subTab === 'calendar') {
      await this.renderFullCalendar(container);
    }
  },

  async loadTable() {
    try {
      const schedules = await API.get('/api/schedules') || [];
      const tbody = document.getElementById('scheduleTable');
      if (!tbody) return;
      if (!schedules.length) {
        tbody.innerHTML = `<tr><td colspan="6"><div class="empty-state"><div class="icon">
          <svg viewBox="0 0 24 24" width="48" height="48" stroke="currentColor" stroke-width="1.5" fill="none" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>
        </div><h3>No hay horarios creados</h3><p>Registra el primer turno u horario para asignarlo a tus empleados.</p></div></td></tr>`;
        return;
      }
      
      tbody.innerHTML = schedules.map(s => {
        const createdDate = new Date(s.created_at).toLocaleDateString('es-ES', {
          day: '2-digit', month: '2-digit', year: 'numeric'
        });
        const isSplit = s.shift_type === 'split';
        const isFlexible = s.shift_type === 'flexible';
        const typeBadge = isSplit 
          ? '<span class="badge badge-yellow">Jornada Partida</span>' 
          : (isFlexible 
            ? '<span class="badge badge-blue" style="background:rgba(79, 70, 229, 0.1); color:#818cf8; border:1px solid rgba(79, 70, 229, 0.2);">Flexible / Marcación</span>' 
            : '<span class="badge badge-green">Jornada Continua</span>');
        
        let timesHtml = '';
        if (isSplit) {
          timesHtml = `
            <div style="font-size:0.8rem; line-height:1.4; color:var(--text-2);">
              <div>🌅 <strong>Entrada:</strong> <code style="background:var(--surface-3);padding:1px 6px;border-radius:4px;">${s.work_start_time}</code></div>
              <div>🥪 <strong>Almuerzo:</strong> <code style="background:var(--surface-3);padding:1px 6px;border-radius:4px;">${s.lunch_start_time}</code> a <code style="background:var(--surface-3);padding:1px 6px;border-radius:4px;">${s.lunch_end_time}</code></div>
              <div>🌇 <strong>Salida:</strong> <code style="background:var(--surface-3);padding:1px 6px;border-radius:4px;">${s.work_end_time}</code></div>
              ${s.mark_late_entries ? `<div style="margin-top:3px;color:#d97706;font-weight:600;">⏱️ Marca tardanza (tolerancia ${s.late_tolerance_minutes || 0} min)</div>` : ''}
              ${s.entry_cutoff_time ? `<div style="color:var(--text-3);">🚪 Límite de entrada: <code style="background:var(--surface-3);padding:1px 6px;border-radius:4px;">${s.entry_cutoff_time}</code></div>` : ''}
            </div>`;
        } else if (isFlexible) {
          timesHtml = `<span style="font-size:0.82rem;color:var(--text-3);font-style:italic;">Por Marcación (Flexible)</span>`;
        } else {
          timesHtml = `<code style="background:var(--surface-3);padding:2px 8px;border-radius:5px;font-size:.78rem;font-family:'JetBrains Mono',monospace;">${s.work_start_time} – ${s.work_end_time}</code>`;
        }

        return `
        <tr>
          <td>
            <div style="font-weight:600;color:var(--text-1)">${s.name}</div>
          </td>
          <td>${this.formatWorkDays(s.work_days)}</td>
          <td>${typeBadge}</td>
          <td>${timesHtml}</td>
          <td style="color:var(--text-3)">${createdDate}</td>
          <td>
            <div style="display:flex;gap:6px">
              ${Auth.canManageEmployees() ? `
                <button class="btn btn-icon btn-sm" onclick="SchedulesPage.openForm(${s.id})" title="Editar">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" style="width:14px;height:14px;"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"></path><path d="M18.5 2.5a2.121 2.121 0 1 1 3 3L12 15l-4 1 1-4 9.5-9.5z"></path></svg>
                </button>
                <button class="btn btn-icon btn-sm btn-delete" onclick="SchedulesPage.deleteSchedule(${s.id}, '${s.name}')" title="Eliminar">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" style="width:14px;height:14px;"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path><line x1="10" y1="11" x2="10" y2="17"></line><line x1="14" y1="11" x2="14" y2="17"></line></svg>
                </button>
              ` : '-'}
            </div>
          </td>
        </tr>`;
      }).join('');
    } catch (e) {
      Toast.show('Error cargando horarios', 'error');
    }
  },

  getMonday(d) {
    d = new Date(d);
    const day = d.getDay();
    const diff = d.getDate() - day + (day === 0 ? -6 : 1);
    const mon = new Date(d.setDate(diff));
    mon.setHours(0,0,0,0);
    return mon;
  },

  async renderWeeklyMatrix(container) {
    if (!this.currentWeekStart) {
      this.currentWeekStart = this.getMonday(new Date());
    }

    const datesOfWeek = [];
    for (let i = 0; i < 7; i++) {
      const next = new Date(this.currentWeekStart);
      next.setDate(this.currentWeekStart.getDate() + i);
      datesOfWeek.push(next);
    }

    const start_date_str = datesOfWeek[0].toISOString().split('T')[0];
    const end_date_str = datesOfWeek[6].toISOString().split('T')[0];

    const formatDateIndicator = (start, end) => {
      const options = { day: '2-digit', month: 'short', year: 'numeric' };
      return `${start.toLocaleDateString('es-ES', options)} - ${end.toLocaleDateString('es-ES', options)}`;
    };

    container.innerHTML = `
      <div class="matrix-controls" style="display:flex; justify-content:space-between; align-items:center; margin-bottom:16px; gap:12px; flex-wrap:wrap;">
        <div style="display:flex; align-items:center; gap:8px;">
          <button class="btn btn-secondary btn-sm" onclick="SchedulesPage.prevWeek()" style="padding: 6px 12px; font-weight:600;">
            ← Anterior
          </button>
          <span style="font-weight:600; font-size:0.92rem; color:var(--text-1); min-width: 260px; text-align: center;" id="weekIndicator">
            ${formatDateIndicator(datesOfWeek[0], datesOfWeek[6])}
          </span>
          <button class="btn btn-secondary btn-sm" onclick="SchedulesPage.nextWeek()" style="padding: 6px 12px; font-weight:600;">
            Siguiente →
          </button>
          <button class="btn btn-secondary btn-sm" onclick="SchedulesPage.goToCurrentWeek()" style="padding: 6px 12px; margin-left: 8px;">
            Hoy
          </button>
        </div>

        <!-- Buscador y Filtros Rápidos -->
        <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap; flex:1; max-width:680px; justify-content:flex-end;">
          <!-- Buscador instantáneo de Colaborador -->
          <div style="flex:1; min-width:180px; position:relative;">
            <input type="text" id="matrixSearchInput" placeholder="Buscar colaborador..." oninput="SchedulesPage.filterMatrix()" style="width:100%; padding: 7px 12px 7px 32px; font-size: 0.82rem; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-card); color: var(--text-1); box-sizing: border-box;">
            <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2.5" fill="none" stroke-linecap="round" stroke-linejoin="round" style="position:absolute; left:10px; top:50%; transform:translateY(-50%); color:var(--text-3); pointer-events:none;"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>
          </div>

          <select id="matrixFilterDept" onchange="SchedulesPage.filterMatrix()" class="form-control" style="width:140px; padding: 6px 10px; font-size: 0.82rem; border-radius: 6px; border: 1px solid var(--border); background: var(--bg-card); color: var(--text-1);">
            <option value="">🏢 Todos Deps.</option>
          </select>

          <select id="matrixFilterPosition" onchange="SchedulesPage.filterMatrix()" class="form-control" style="width:140px; padding: 6px 10px; font-size: 0.82rem; border-radius: 6px; border: 1px solid var(--border); background: var(--bg-card); color: var(--text-1);">
            <option value="">💼 Todos Cargos</option>
          </select>

          <select id="matrixFilterSchedule" onchange="SchedulesPage.filterMatrix()" class="form-control" style="width:140px; padding: 6px 10px; font-size: 0.82rem; border-radius: 6px; border: 1px solid var(--border); background: var(--bg-card); color: var(--text-1);">
            <option value="">📅 Todos Horarios</option>
          </select>
        </div>

        <div>
          ${Auth.canManageEmployees() ? `
            <button class="btn btn-primary btn-sm" onclick="SchedulesPage.openRotationalGeneratorModal()">
              <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2.5" fill="none" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:middle;margin-right:6px;"><path d="M21.5 2v6h-6M21.34 15.57a10 10 0 1 1-.57-8.38l5.67-5.67"/></svg>
              Generar Turnos Rotativos
            </button>
          ` : ''}
        </div>
      </div>

      <style>
        .matrix-table-container {
          max-height: 550px;
          overflow-y: auto;
          overflow-x: auto;
          border-radius: 12px;
          border: 1px solid var(--border);
          position: relative;
          background: var(--bg-card, #ffffff);
        }
        .matrix-table-container::-webkit-scrollbar {
          width: 6px;
          height: 6px;
        }
        .matrix-table-container::-webkit-scrollbar-track {
          background: rgba(0, 0, 0, 0.02);
          border-radius: 3px;
        }
        .matrix-table-container::-webkit-scrollbar-thumb {
          background: rgba(0, 0, 0, 0.08);
          border-radius: 3px;
        }
        .matrix-table-container::-webkit-scrollbar-thumb:hover {
          background: rgba(0, 0, 0, 0.15);
        }
        .matrix-table {
          min-width: 1100px;
          border-collapse: collapse;
          width: 100%;
        }
        .matrix-table thead th {
          position: sticky;
          top: 0;
          background: var(--bg-card, #ffffff);
          z-index: 10;
          box-shadow: inset 0 -1px 0 var(--border);
        }
      </style>

      <div class="card" style="padding: 0; overflow: hidden;">
        <div class="matrix-table-container">
          <table class="matrix-table">
            <thead><tr>
              <th style="width:250px; text-align: left; padding: 12px 16px;">Colaborador</th>
              ${['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo'].map((day, idx) => {
                const d = datesOfWeek[idx];
                const dateLabel = `${d.getDate().toString().padStart(2, '0')}/${(d.getMonth() + 1).toString().padStart(2, '0')}`;
                return `<th style="text-align:center; padding: 12px 6px;">${day}<br><span style="font-size:0.72rem;font-weight:normal;color:var(--text-3);">${dateLabel}</span></th>`;
              }).join('')}
            </tr></thead>
            <tbody id="matrixTable">
              <tr><td colspan="8" style="text-align:center;padding:32px;"><div class="spinner" style="margin:auto;"></div></td></tr>
            </tbody>
          </table>
        </div>
      </div>
    `;

    try {
      const [employees, schedules, dailySchedules, leaves, holidays, depts, positions] = await Promise.all([
        API.get('/api/employees?limit=200'),
        API.get('/api/schedules'),
        API.get(`/api/employees/daily-schedules?start_date=${start_date_str}&end_date=${end_date_str}`),
        API.get(`/api/leaves?date_from=${start_date_str}&date_to=${end_date_str}`),
        API.get(`/api/holidays?year=${this.currentWeekStart.getFullYear()}`),
        API.get('/api/employees/departments', true) || [],
        API.get('/api/employees/positions', true) || []
      ]);

      this.cachedEmployees = employees || [];
      this.cachedSchedules = schedules || [];
      this.cachedDailySchedules = dailySchedules || [];
      this.cachedLeaves = leaves || [];
      this.cachedHolidays = holidays || [];
      this.datesOfWeek = datesOfWeek;

      // Populate filter dropdowns
      const deptSel = document.getElementById('matrixFilterDept');
      const posSel = document.getElementById('matrixFilterPosition');
      const schedSel = document.getElementById('matrixFilterSchedule');

      if (deptSel) deptSel.innerHTML = '<option value="">🏢 Todos Deps.</option>' +
        (depts || []).map(d => `<option value="${d.id}">${d.name}</option>`).join('');
      if (posSel) posSel.innerHTML = '<option value="">💼 Todos Cargos</option>' +
        (positions || []).map(p => `<option value="${p.id}">${p.name}</option>`).join('');
      if (schedSel) schedSel.innerHTML = '<option value="">📅 Todos Horarios</option>' +
        (schedules || []).map(s => `<option value="${s.id}">${s.name}</option>`).join('');

      // Restore selected values if any
      if (this.matrixFilterDept && deptSel) deptSel.value = this.matrixFilterDept;
      if (this.matrixFilterPosition && posSel) posSel.value = this.matrixFilterPosition;
      if (this.matrixFilterSchedule && schedSel) schedSel.value = this.matrixFilterSchedule;

      this.displayMatrixRows();
    } catch(err) {
      console.error(err);
      const tbody = document.getElementById('matrixTable');
      if (tbody) tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--danger);padding:24px;">Error al cargar el calendario semanal.</td></tr>`;
    }
  },

  filterMatrix() {
    this.matrixFilterDept = document.getElementById('matrixFilterDept')?.value || '';
    this.matrixFilterPosition = document.getElementById('matrixFilterPosition')?.value || '';
    this.matrixFilterSchedule = document.getElementById('matrixFilterSchedule')?.value || '';
    const query = document.getElementById('matrixSearchInput')?.value || '';
    this.displayMatrixRows(query);
  },

  displayMatrixRows(searchQuery = '') {
    const tbody = document.getElementById('matrixTable');
    if (!tbody) return;

    const filtered = this.cachedEmployees.filter(e => {
      if (this.matrixFilterDept && e.department_id !== parseInt(this.matrixFilterDept)) return false;
      if (this.matrixFilterPosition && e.position_id !== parseInt(this.matrixFilterPosition)) return false;
      if (this.matrixFilterSchedule && e.schedule_id !== parseInt(this.matrixFilterSchedule)) return false;

      const fullName = (e.full_name || '').toLowerCase();
      const posName = (e.position?.name || e.position_legacy || '').toLowerCase();
      const query = searchQuery.toLowerCase();
      return fullName.includes(query) || posName.includes(query);
    });

    if (!filtered.length) {
      tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;padding:24px;color:var(--text-3);">No se encontraron colaboradores</td></tr>`;
      return;
    }

    const dailyMap = {};
    this.cachedDailySchedules.forEach(ds => {
      dailyMap[`${ds.employee_id}_${ds.date}`] = ds;
    });

    const leavesMap = {};
    (this.cachedLeaves || []).forEach(l => {
      const start = new Date(l.start_date + 'T00:00:00');
      const end = new Date(l.end_date + 'T00:00:00');
      const cur = new Date(start);
      while (cur <= end) {
        const curStr = cur.toISOString().split('T')[0];
        leavesMap[`${l.employee_id}_${curStr}`] = l;
        cur.setDate(cur.getDate() + 1);
      }
    });

    const holidaysMap = {};
    (this.cachedHolidays || []).forEach(h => {
      holidaysMap[h.date] = h.name;
    });

    tbody.innerHTML = filtered.map(e => {
      const empSchedule = this.cachedSchedules.find(s => s.id === e.schedule_id);
      const workDaysList = empSchedule ? empSchedule.work_days.split(',') : [];

      const daysHtml = this.datesOfWeek.map((d, idx) => {
        const dateStr = d.toISOString().split('T')[0];
        const override = dailyMap[`${e.id}_${dateStr}`];
        const leave = leavesMap[`${e.id}_${dateStr}`];
        const holidayName = holidaysMap[dateStr];
        const weekdayNum = idx + 1; // 1-7

        let badgeHtml = '';
        let isOverride = false;
        let scheduleName = '';

        if (leave) {
          const typeLabels = {
            vacation: { text: "Vacaciones", color: "#0f766e" },
            medical: { text: "Incapacidad", color: "#7c3aed" },
            paid_leave: { text: "Lic. Rem.", color: "#2563eb" },
            unpaid_leave: { text: "Lic. No Rem.", color: "#4f46e5" },
            suspension: { text: "Suspensión", color: "#b91c1c" }
          };
          const info = typeLabels[leave.leave_type] || { text: leave.leave_type, color: "#64748b" };
          badgeHtml = `<span class="badge" style="font-size:0.72rem;padding:5px 10px;background:${info.color}15;color:${info.color};border:1px solid ${info.color}30;border-radius:6px;display:inline-block;font-weight:600;" title="Novedad: ${info.text} (Administre en el menú de Novedades)">${info.text}</span>`;
        } else if (override) {
          isOverride = true;
          if (override.is_off) {
            badgeHtml = `<span class="badge" style="font-size:0.72rem;padding:5px 10px;background:rgba(148,163,184,0.1);color:var(--text-3);border:1px dashed var(--border);border-radius:6px;display:inline-block;cursor:pointer;" title="Descanso Asignado por Rotación (Clic para modificar)">Libre (R)</span>`;
          } else if (override.schedule) {
            scheduleName = override.schedule.name;
            const timeRange = override.schedule.shift_type === 'flexible' ? 'Flexible' : `${override.schedule.work_start_time}-${override.schedule.work_end_time}`;
            badgeHtml = `<span class="badge" style="font-size:0.72rem;padding:5px 10px;background:rgba(59,130,246,0.15);color:#60a5fa;border:1px solid rgba(59,130,246,0.3);border-radius:6px;font-family:monospace;display:inline-block;cursor:pointer;" title="Turno Rotativo: ${scheduleName} (Clic para modificar)">${timeRange} (R)</span>`;
          } else {
            badgeHtml = `<span class="badge badge-gray" style="font-size:0.72rem;padding:5px 10px;border-radius:6px;display:inline-block;cursor:pointer;" title="Clic para modificar">Por Defecto</span>`;
          }
        } else {
          // Static default weekly schedule logic
          if (!empSchedule) {
            badgeHtml = `<span class="badge" style="font-size:0.72rem;padding:5px 10px;background:rgba(100,116,139,0.06);color:var(--text-3);border-radius:6px;display:inline-block;cursor:pointer;opacity:0.6;" title="Sin Horario Semanal (Clic para modificar)">Sin Turno</span>`;
          } else if (workDaysList.includes(String(weekdayNum))) {
            scheduleName = empSchedule.name;
            const timeRange = empSchedule.shift_type === 'flexible' ? 'Flexible' : `${empSchedule.work_start_time}-${empSchedule.work_end_time}`;
            badgeHtml = `<span class="badge badge-green" style="font-size:0.72rem;padding:5px 10px;border-radius:6px;font-family:monospace;display:inline-block;cursor:pointer;" title="Horario Fijo: ${scheduleName} (Clic para modificar)">${timeRange}</span>`;
          } else {
            badgeHtml = `<span class="badge badge-gray" style="font-size:0.72rem;padding:5px 10px;background:rgba(100,116,139,0.04);color:var(--text-3);border-radius:6px;display:inline-block;cursor:pointer;" title="Descanso Semanal Fijo (Clic para modificar)">Libre</span>`;
          }
        }

        const currentScheduleId = override ? override.schedule_id : (empSchedule ? empSchedule.id : null);
        const currentIsOff = override ? override.is_off : (!empSchedule || !workDaysList.includes(String(weekdayNum)));

        // Color coding classes mapping
        let cellClass = 'cell-work';
        let cellTitle = '';
        if (holidayName) {
          cellClass = 'cell-holiday';
          cellTitle = `Día Festivo: ${holidayName}`;
        } else if (leave) {
          cellClass = 'cell-leave';
        } else if (currentIsOff) {
          cellClass = 'cell-rest';
        }

        return `
          <td class="${cellClass}" id="cell-emp-${e.id}-date-${dateStr}" style="text-align:center;padding:12px 6px;vertical-align:middle;position:relative;" title="${cellTitle}" onclick="event.stopPropagation(); SchedulesPage.changeEmployeeDailySchedule(${e.id}, '${e.full_name.replace(/'/g, "\\'")}', '${dateStr}', ${currentScheduleId || 'null'}, ${currentIsOff})">
            ${badgeHtml}
          </td>`;
      }).join('');

      const avatar = e.photo_path 
        ? `<div class="emp-avatar"><img src="/uploads/${e.photo_path}?t=${new Date().getTime()}" alt=""></div>`
        : avatarHtml(e.full_name);

      return `
        <tr>
          <td style="padding:10px 14px; vertical-align:middle;">
            <div style="display:flex;align-items:center;gap:10px;">
              ${avatar}
              <div style="line-height:1.3;">
                <div class="emp-name-link" style="cursor:pointer;" onclick="SchedulesPage.changeEmployeeSchedule(${e.id}, '${e.full_name.replace(/'/g, "\\'")}', ${e.schedule_id || 'null'})" title="Cambiar Horario Base">${e.full_name}</div>
                <div style="font-size:0.7rem;color:var(--text-3);font-weight:600;">${e.position?.name || e.position_legacy || '-'}</div>
              </div>
            </div>
          </td>
          ${daysHtml}
        </tr>
      `;
    }).join('');
  },

  prevWeek() {
    this.currentWeekStart.setDate(this.currentWeekStart.getDate() - 7);
    this.renderWeeklyMatrix(document.getElementById('schedSubContent'));
  },

  nextWeek() {
    this.currentWeekStart.setDate(this.currentWeekStart.getDate() + 7);
    this.renderWeeklyMatrix(document.getElementById('schedSubContent'));
  },

  goToCurrentWeek() {
    this.currentWeekStart = this.getMonday(new Date());
    this.renderWeeklyMatrix(document.getElementById('schedSubContent'));
  },

  async changeEmployeeDailySchedule(employeeId, employeeName, dateStr, currentScheduleId, currentIsOff) {
    if (!Auth.canManageEmployees()) {
      Toast.show('No tienes permisos para modificar turnos diarios', 'warning');
      return;
    }

    try {
      const schedules = await API.get('/api/schedules') || [];
      const optionsHtml = schedules.map(s => {
        const timeInfo = s.shift_type === 'flexible' ? 'Flexible' : `${s.work_start_time} - ${s.work_end_time}`;
        return `<option value="${s.id}" ${(!currentIsOff && currentScheduleId === s.id) ? 'selected' : ''}>${s.name} (${timeInfo})</option>`;
      }).join('');

      Modal.open(`Turno de ${employeeName} (${dateStr})`, `
        <div style="padding: 10px 15px; text-align: left;">
          <p style="font-weight:600;font-size:0.92rem;margin-bottom:12px;color:var(--text-1);">
            Selecciona el turno para este día específico:
          </p>
          <div class="field" style="margin-bottom:14px;">
            <label style="display:flex; align-items:center; gap:8px; cursor:pointer; font-weight:normal;">
              <input type="radio" name="dailySchedType" value="default" ${(!currentScheduleId && !currentIsOff) ? 'checked' : ''} onchange="document.getElementById('dailyCustomSchedDiv').style.display='none'">
              Heredar Horario Semanal por Defecto
            </label>
          </div>
          <div class="field" style="margin-bottom:14px;">
            <label style="display:flex; align-items:center; gap:8px; cursor:pointer; font-weight:normal;">
              <input type="radio" name="dailySchedType" value="off" ${(currentIsOff && !currentScheduleId) ? 'checked' : ''} onchange="document.getElementById('dailyCustomSchedDiv').style.display='none'">
              Día Libre (Descanso)
            </label>
          </div>
          <div class="field" style="margin-bottom:14px;">
            <label style="display:flex; align-items:center; gap:8px; cursor:pointer; font-weight:normal;">
              <input type="radio" name="dailySchedType" value="custom" ${(currentScheduleId) ? 'checked' : ''} onchange="document.getElementById('dailyCustomSchedDiv').style.display='block'">
              Asignar Turno Específico del Catálogo
            </label>
          </div>
          <div id="dailyCustomSchedDiv" style="margin-left: 24px; margin-top: 8px; display: ${currentScheduleId ? 'block' : 'none'};">
            <select id="fDailyScheduleId" style="width:100%;">
              ${optionsHtml}
            </select>
          </div>
        </div>
      `, `
        <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
        <button class="btn btn-primary" onclick="SchedulesPage.saveEmployeeDailySchedule(${employeeId}, '${dateStr}')">Guardar Asignación</button>
      `);
    } catch (e) {
      Toast.show('Error al abrir asignación diaria', 'error');
    }
  },

  async saveEmployeeDailySchedule(employeeId, dateStr) {
    const selectedType = document.querySelector('input[name="dailySchedType"]:checked').value;
    let schedule_id = null;
    let is_off = false;

    if (selectedType === 'off') {
      is_off = true;
    } else if (selectedType === 'custom') {
      schedule_id = parseInt(document.getElementById('fDailyScheduleId').value);
    }

    try {
      await API.post('/api/employees/daily-schedules/assign', {
        employee_id: employeeId,
        date: dateStr,
        schedule_id: schedule_id,
        is_off: is_off
      });
      Modal.close();
      Toast.show('Turno diario modificado con éxito', 'success');
      
      // Volver a renderizar la tabla semanal
      await this.renderWeeklyMatrix(document.getElementById('schedSubContent'));
      
      // Buscar celda en el DOM y aplicar el destello
      const cell = document.getElementById(`cell-emp-${employeeId}-date-${dateStr}`);
      if (cell) {
        cell.classList.add('cell-updated');
        setTimeout(() => cell.classList.remove('cell-updated'), 1000);
      }
    } catch (e) {
      Toast.show(e.message, 'error');
    }
  },

  filterGenEmployees(val) {
    const q = val.toLowerCase();
    document.querySelectorAll('.gen-emp-label').forEach(label => {
      const text = label.textContent.toLowerCase();
      if (text.includes(q)) {
        label.style.setProperty('display', 'flex', 'important');
      } else {
        label.style.setProperty('display', 'none', 'important');
      }
    });
  },

  async openRotationalGeneratorModal() {
    try {
      const [employees, schedules] = await Promise.all([
        API.get('/api/employees?limit=1000&is_active=true'),
        API.get('/api/schedules')
      ]);

      const empList = employees || [];
      const schedList = schedules || [];

      const empCheckboxesHtml = empList.map(e => `
        <label class="gen-emp-label">
          <input type="checkbox" class="gen-emp-checkbox" value="${e.id}">
          <div style="display:flex; flex-direction:column; gap:2px; flex:1; min-width:0; text-align:left;">
            <span class="gen-emp-name">${e.full_name}</span>
            <span class="gen-emp-code">#${e.employee_code}</span>
          </div>
        </label>
      `).join('');

      // We generate the 6 rows
      let stepsHtml = '';
      for (let i = 1; i <= 6; i++) {
        let defaultDays = 0;
        let defaultVal = '';
        if (i === 1) {
          defaultDays = 4;
          const found = schedList.find(s => s.name.toLowerCase().includes('dia') || s.name.toLowerCase().includes('diurno') || s.name.toLowerCase().includes('mañana'));
          if (found) defaultVal = found.id.toString();
        } else if (i === 2) {
          defaultDays = 4;
          const found = schedList.find(s => s.name.toLowerCase().includes('noche') || s.name.toLowerCase().includes('nocturno'));
          if (found) defaultVal = found.id.toString();
        } else if (i === 3) {
          defaultDays = 4;
          defaultVal = 'off';
        }

        const optionsHtmlForStep = `
          <option value="" ${defaultVal === '' ? 'selected' : ''}>-- Sin Turno / Desactivado --</option>
          <option value="off" ${defaultVal === 'off' ? 'selected' : ''}>-- Descanso / Libre --</option>
          ${schedList.map(s => {
            const timeInfo = s.shift_type === 'flexible' ? 'Flexible' : `${s.work_start_time} - ${s.work_end_time}`;
            return `<option value="${s.id}" ${defaultVal === s.id.toString() ? 'selected' : ''}>${s.name} (${timeInfo})</option>`;
          }).join('')}
        `;

        stepsHtml += `
          <div class="rot-row">
            <span style="font-size:0.8rem; font-weight:700; color:var(--text-3);">Paso ${i}:</span>
            <div class="field">
              <input type="number" class="gen-step-days" data-step="${i}" min="0" value="${defaultDays}" style="text-align:center;" placeholder="Días">
            </div>
            <div style="font-size:0.8rem; color:var(--text-2); font-weight:600;">días con:</div>
            <div class="field">
              <select class="gen-step-sched" data-step="${i}">
                ${optionsHtmlForStep}
              </select>
            </div>
          </div>
        `;
      }

      Modal.open('Generador de Turnos Rotativos', `
        <style>
          .gen-emp-list::-webkit-scrollbar {
            width: 6px;
          }
          .gen-emp-list::-webkit-scrollbar-track {
            background: transparent;
          }
          .gen-emp-list::-webkit-scrollbar-thumb {
            background: var(--border-light);
            border-radius: 10px;
          }
          .gen-emp-list::-webkit-scrollbar-thumb:hover {
            background: var(--accent);
          }
          .gen-emp-label {
            display: flex;
            align-items: flex-start;
            gap: 12px;
            padding: 8px 12px;
            border-radius: 8px;
            cursor: pointer;
            transition: all 0.15s ease;
            user-select: none;
          }
          .gen-emp-label:hover {
            background: var(--surface-3);
          }
          .gen-emp-label input[type="checkbox"] {
            width: 15px;
            height: 15px;
            margin: 0;
            margin-top: 3px;
          }
          .gen-emp-name {
            font-weight: 600;
            color: var(--text-1);
            font-size: 0.82rem;
            line-height: 1.3;
          }
          .gen-emp-code {
            font-size: 0.72rem;
            color: var(--text-3);
            font-family: 'JetBrains Mono', monospace;
            font-weight: 500;
            line-height: 1.1;
          }
          .rot-row {
            display: grid;
            grid-template-columns: 60px 75px 85px 1fr;
            gap: 12px;
            align-items: center;
            margin-bottom: 12px;
          }
          .rot-row .field {
            margin-bottom: 0 !important;
          }
          .rot-row .field input, .rot-row .field select {
            margin: 0 !important;
          }
          .gen-step-sched {
            appearance: none;
            -webkit-appearance: none;
            -moz-appearance: none;
            background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='24' height='24' viewBox='0 0 24 24' fill='none' stroke='%2364748b' stroke-width='2.5' stroke-linecap='round' stroke-linejoin='round'><polyline points='6 9 12 15 18 9'></polyline></svg>");
            background-repeat: no-repeat;
            background-position: right 12px center;
            background-size: 14px;
            padding-right: 32px !important;
          }
          #fGenSearchEmp:focus {
            border-color: var(--accent);
            box-shadow: 0 0 0 3px rgba(var(--accent-rgb), 0.12);
            background: var(--bg-raised);
          }
          @media (max-width: 500px) {
            .rot-row {
              grid-template-columns: 1fr;
              gap: 6px;
            }
          }
        </style>

        <div style="max-height: 480px; overflow-y: auto; padding: 10px 15px; text-align: left;">
          <p style="font-size:0.85rem; color:var(--text-3); margin-bottom:18px; line-height:1.5;">
            Define un patrón cíclico de turnos (ej. 4 días de día, 4 de noche, 4 de descanso) y aplícalo a múltiples colaboradores en un rango de fechas.
          </p>
          
          <div class="field" style="margin-bottom:18px;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
              <label style="font-weight:700; font-size:0.75rem; color:var(--text-3); text-transform:uppercase; letter-spacing:0.05em; margin:0;">1. Seleccionar Colaboradores</label>
              <label style="font-size:0.82rem; display:flex; align-items:center; gap:8px; cursor:pointer; color:var(--text-2); user-select:none; transition: color 0.2s ease; margin:0;">
                <input type="checkbox" style="width:15px; height:15px;" onchange="document.querySelectorAll('.gen-emp-checkbox').forEach(cb => { if(cb.closest('label').style.display !== 'none') cb.checked = this.checked })">
                <span style="font-weight:600;">Seleccionar Visibles</span>
              </label>
            </div>
            <div style="margin-bottom:10px; position:relative;">
              <span style="position:absolute; left:12px; top:50%; transform:translateY(-50%); color:var(--text-3); font-size:0.85rem; pointer-events:none;">🔍</span>
              <input type="text" id="fGenSearchEmp" placeholder="Buscar por nombre o código..." oninput="SchedulesPage.filterGenEmployees(this.value)" style="width:100%; padding: 10px 16px 10px 36px; border-radius:10px; border:1px solid var(--border); background:var(--surface-2); color:var(--text-1); outline:none; font-size:0.85rem; transition: all 0.3s ease;">
            </div>
            <div class="gen-emp-list" style="max-height: 200px; overflow-y: auto; border:1px solid var(--border); padding:6px; border-radius:10px; background:var(--surface-2); display:flex; flex-direction:column; gap:2px;">
              ${empCheckboxesHtml}
            </div>
          </div>

          <div class="form-row" style="margin-bottom:18px;">
            <div class="field">
              <label for="fGenStartDate" style="font-weight:700; font-size:0.75rem; color:var(--text-3); text-transform:uppercase; letter-spacing:0.05em; display:block; margin-bottom:6px;">Fecha de Inicio</label>
              <input type="date" id="fGenStartDate" value="${new Date().toISOString().split('T')[0]}" style="width:100%;">
            </div>
            <div class="field">
              <label for="fGenEndDate" style="font-weight:700; font-size:0.75rem; color:var(--text-3); text-transform:uppercase; letter-spacing:0.05em; display:block; margin-bottom:6px;">Fecha de Fin</label>
              <input type="date" id="fGenEndDate" value="${new Date(Date.now() + 30*24*60*60*1000).toISOString().split('T')[0]}" style="width:100%;">
            </div>
          </div>

          <div style="margin-top:20px; margin-bottom:14px; padding-bottom:6px; border-bottom:1px solid var(--border); display:flex; align-items:center;">
            <span style="font-weight:700; font-size:0.75rem; color:var(--text-3); text-transform:uppercase; letter-spacing:0.05em;">2. Definición del Ciclo Rotativo</span>
          </div>
          
          <div style="display:flex; flex-direction:column; gap:4px;">
            ${stepsHtml}
          </div>
        </div>
      `, `
        <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
        <button class="btn btn-primary" onclick="SchedulesPage.saveRotationalCycles()">Generar Patrón</button>
      `);
    } catch(e) {
      Toast.show('Error al cargar formulario rotativo', 'error');
    }
  },

  async saveRotationalCycles() {
    const empCbs = document.querySelectorAll('.gen-emp-checkbox:checked');
    const employeeIds = Array.from(empCbs).map(cb => parseInt(cb.value));

    if (!employeeIds.length) {
      Toast.show('Por favor, selecciona al menos un colaborador', 'warning');
      return;
    }

    const start_date = document.getElementById('fGenStartDate').value;
    const end_date = document.getElementById('fGenEndDate').value;

    const sequence = [];
    const dayInputs = document.querySelectorAll('.gen-step-days');
    const schedSelects = document.querySelectorAll('.gen-step-sched');

    let totalDays = 0;
    for (let i = 0; i < dayInputs.length; i++) {
      const days = parseInt(dayInputs[i].value) || 0;
      if (days > 0) {
        const val = schedSelects[i].value;
        const is_off = val === 'off';
        const schedule_id = (val && val !== 'off') ? parseInt(val) : null;
        sequence.push({
          days: days,
          schedule_id: schedule_id,
          is_off: is_off
        });
        totalDays += days;
      }
    }

    if (!start_date || !end_date) {
      Toast.show('Por favor, ingresa las fechas de inicio y fin', 'warning');
      return;
    }

    if (new Date(start_date) > new Date(end_date)) {
      Toast.show('La fecha de inicio no puede ser posterior a la fecha de fin', 'warning');
      return;
    }

    if (totalDays <= 0) {
      Toast.show('La suma de días del ciclo debe ser mayor a 0', 'warning');
      return;
    }

    try {
      const response = await API.post('/api/employees/daily-schedules/generate', {
        employee_ids: employeeIds,
        start_date: start_date,
        end_date: end_date,
        sequence: sequence
      });
      Modal.close();
      Toast.show(`¡Horarios rotativos generados! (${response.total_records || 0} registros)`, 'success');
      this.renderWeeklyMatrix(document.getElementById('schedSubContent'));
    } catch(e) {
      Toast.show(e.message, 'error');
    }
  },

  async renderFullCalendar(container) {
    container.innerHTML = `
      <div class="card" style="padding: 20px; position: relative;">
        <div style="display:flex; justify-content:space-between; align-items:flex-end; margin-bottom: 16px; flex-wrap:wrap; gap:10px;">
          <div style="display:flex; align-items:center; gap:10px;">
            <div style="display:flex; flex-direction:column;">
              <label style="font-size: 0.75rem; font-weight: 600; color: var(--text-3); margin-bottom: 4px; text-transform: uppercase;">Departamento</label>
              <select id="calDeptFilter" class="form-control" style="min-width: 220px;" onchange="SchedulesPage.reloadCalendarEvents()">
                <option value="">Todos los departamentos</option>
              </select>
            </div>
          </div>
          <div style="display:flex; align-items:flex-end;">
            <button class="btn btn-secondary btn-sm" onclick="SchedulesPage.exportCalendarPDF()" style="display:flex; align-items:center; gap:6px;">
              <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2.5" fill="none"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
              Exportar PDF
            </button>
          </div>
        </div>
        <div id="fullCalendarDiv" style="min-height: 600px; background:#fff; padding: 10px; border-radius: 8px;"></div>
      </div>
    `;

    try {
      // Fetch departments for filter
      const depts = await API.get('/api/employees/departments', true) || [];
      const deptSelect = document.getElementById('calDeptFilter');
      if (deptSelect) {
        depts.forEach(d => {
          const opt = document.createElement('option');
          opt.value = d.id;
          opt.textContent = d.name;
          deptSelect.appendChild(opt);
        });
      }
      
      this.currentCalendarInstance = null;
      await this.reloadCalendarEvents();

    } catch (e) {
      container.innerHTML = '<div style="color:red; padding:20px;">Error al inicializar calendario visual: ' + e.message + '</div>';
    }
  },

  async reloadCalendarEvents() {
    const calEl = document.getElementById('fullCalendarDiv');
    if (!calEl) return;
    
    const deptId = document.getElementById('calDeptFilter')?.value;
    
    try {
      if (this.currentCalendarInstance) {
        this.currentCalendarInstance.destroy();
      }
      calEl.innerHTML = '<div style="padding:40px; text-align:center; color:var(--text-3);">Cargando horarios...</div>';

      const url = deptId ? `/api/employees?department_id=${deptId}&is_active=true` : '/api/employees?is_active=true';
      
      const [employees, schedules] = await Promise.all([
        API.get(url),
        API.get('/api/schedules')
      ]);

      calEl.innerHTML = ''; // clear loading
      const events = [];
      const dayMap = { 1:1, 2:2, 3:3, 4:4, 5:5, 6:6, 7:0 };
      
      employees.forEach(emp => {
        if (!emp.schedule_id) return;
        const sched = schedules.find(s => s.id === emp.schedule_id);
        if (!sched) return;

        const workDays = sched.work_days.split(',').map(d => dayMap[parseInt(d)]);
        const color = sched.shift_type === 'split' ? '#f59e0b' : (sched.shift_type === 'flexible' ? '#10b981' : '#1a5cff');

        events.push({
          title: emp.full_name,
          startTime: sched.shift_type === 'flexible' ? '00:00' : sched.work_start_time,
          endTime: sched.shift_type === 'flexible' ? '23:59' : sched.work_end_time,
          daysOfWeek: workDays,
          color: color,
          textColor: '#ffffff',
          extendedProps: {
            employee: emp.full_name,
            schedule: sched.name,
            shift_type: sched.shift_type,
            time_range: sched.shift_type === 'flexible' ? 'Flexible' : sched.work_start_time.substring(0,5) + ' - ' + sched.work_end_time.substring(0,5)
          }
        });
      });

      this.currentCalendarInstance = new FullCalendar.Calendar(calEl, {
        initialView: 'dayGridMonth',
        locale: 'es',
        buttonText: {
          today: 'Hoy',
          month: 'Mes',
          week: 'Semana',
          day: 'Día'
        },
        headerToolbar: {
          left: 'prev,next today',
          center: 'title',
          right: 'dayGridMonth,timeGridWeek,timeGridDay'
        },
        slotMinTime: '05:00:00',
        slotMaxTime: '23:00:00',
        events: events,
        allDaySlot: false,
        height: 'auto',
        displayEventTime: false,
        eventDisplay: 'block',
        dayMaxEvents: 3,
        moreLinkHint: 'Mostrar más',
        buttonHints: {
          prev: 'Anterior',
          next: 'Siguiente',
          today: 'Hoy'
        },
        eventContent: function(arg) {
          const shortName = arg.event.title.split(' ').slice(0, 2).join(' ');
          return {
            html: `<div style="padding: 2px 4px; font-size: 0.72rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; border-radius: 4px;">
              <span style="opacity:0.9; font-weight:700; background:rgba(0,0,0,0.15); padding:1px 4px; border-radius:3px; margin-right:4px;">${arg.event.extendedProps.time_range}</span>
              <span style="font-weight: 600;">${shortName}</span>
            </div>`
          };
        },
        eventClick: function(info) {
          Toast.show(info.event.extendedProps.employee + ' - ' + info.event.extendedProps.schedule, 'info');
        }
      });
      this.currentCalendarInstance.render();

    } catch(e) {
      console.error(e);
      Toast.show('Error al recargar calendario', 'error');
    }
  },

  async exportCalendarPDF() {
    try {
      const calEl = document.getElementById('fullCalendarDiv');
      if (!calEl) return;
      Toast.show('Preparando calendario para exportar...', 'info');
      
      const canvas = await html2canvas(calEl, { 
        scale: 2, 
        useCORS: true, 
        backgroundColor: '#ffffff' 
      });
      const imgData = canvas.toDataURL('image/png');
      
      const { jsPDF } = window.jspdf;
      const pdf = new jsPDF({ orientation: 'landscape', unit: 'mm', format: 'a4' });
      
      const pdfWidth = pdf.internal.pageSize.getWidth();
      // leave some margin
      const imgWidth = pdfWidth - 20;
      const imgHeight = (canvas.height * imgWidth) / canvas.width;
      
      pdf.setFontSize(14);
      pdf.text("Calendario Visual de Turnos", 10, 12);
      pdf.addImage(imgData, 'PNG', 10, 16, imgWidth, imgHeight);
      pdf.save('Calendario_Turnos.pdf');
      
      Toast.show('Calendario exportado exitosamente', 'success');
    } catch(e) {
      console.error(e);
      Toast.show('Error al generar el PDF del calendario', 'error');
    }
  },

  async changeEmployeeSchedule(employeeId, employeeName, currentScheduleId) {
    if (!Auth.canManageEmployees()) {
      Toast.show('No tienes permisos para modificar horarios', 'warning');
      return;
    }
    
    try {
      const schedules = await API.get('/api/schedules') || [];
      const optionsHtml = [
        `<option value="" ${currentScheduleId === null ? 'selected' : ''}>Sin Horario / Configuración Personalizada</option>`,
        ...schedules.map(s => {
          const timeInfo = s.shift_type === 'flexible' ? 'Flexible' : `${s.work_start_time} - ${s.work_end_time}`;
          return `<option value="${s.id}" ${currentScheduleId === s.id ? 'selected' : ''}>${s.name} (${timeInfo})</option>`;
        })
      ].join('');

      Modal.open('Reasignar Horario', `
        <div style="padding: 10px 15px; text-align: left;">
          <p style="font-weight:600;font-size:0.95rem;margin-bottom:12px;color:var(--text-1);">
            Selecciona el horario a asignar para <strong>${employeeName}</strong>:
          </p>
          <div class="field">
            <select id="fQuickAssignScheduleId" style="width:100%;">
              ${optionsHtml}
            </select>
          </div>
        </div>
      `, `
        <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
        <button class="btn btn-primary" onclick="SchedulesPage.saveEmployeeSchedule(${employeeId})">Asignar Horario</button>
      `);
    } catch(e) {
      Toast.show('Error al abrir reasignación', 'error');
    }
  },

  async saveEmployeeSchedule(employeeId) {
    const schedIdVal = document.getElementById('fQuickAssignScheduleId').value;
    const schedId = schedIdVal ? parseInt(schedIdVal) : null;

    try {
      await API.put(`/api/employees/${employeeId}`, { schedule_id: schedId });
      Modal.close();
      Toast.show('Horario asignado con éxito', 'success');
      this.renderWeeklyMatrix(document.getElementById('schedSubContent'));
    } catch (e) {
      Toast.show(e.message, 'error');
    }
  },

  async openForm(id = null) {
    let s = null;
    try {
      if (id) s = await API.get(`/api/schedules/${id}`);
      
      const isSplit = s?.shift_type === 'split';
      const workDaysList = (s?.work_days || '1,2,3,4,5').split(',');

      Modal.open(id ? 'Editar Horario' : 'Nuevo Horario', `
        <div class="form-row">
          <div class="field" style="width:100%"><label>Nombre del Horario / Turno</label><input id="fSchedName" value="${s?.name||''}" placeholder="Ej. Turno Mañana, Administrativo, Nocturno" /></div>
        </div>
        <div class="form-row">
          <div class="field" style="width:100%">
            <label>Tipo de Jornada</label>
            <select id="fSchedType" onchange="SchedulesPage.onShiftTypeChange(this)">
              <option value="continuous" ${s?.shift_type==='continuous'||!s?.shift_type?'selected':''}>Jornada Continua (Horario Corrido)</option>
              <option value="split" ${s?.shift_type==='split'?'selected':''}>Jornada Partida (Horario Cortado / Con Almuerzo)</option>
              <option value="flexible" ${s?.shift_type==='flexible'?'selected':''}>Flexible / Por Marcación (Sin horario fijo)</option>
            </select>
          </div>
        </div>
        <div class="form-row">
          <div class="field" style="width:100%">
            <label>Días Laborales / Activos</label>
            <div class="day-pill-container">
              ${[
                { id: 1, label: 'L' },
                { id: 2, label: 'M' },
                { id: 3, label: 'M' },
                { id: 4, label: 'J' },
                { id: 5, label: 'V' },
                { id: 6, label: 'S' },
                { id: 7, label: 'D' }
              ].map(day => {
                const isActive = workDaysList.includes(String(day.id));
                return `
                  <button type="button" class="day-pill ${isActive ? 'active' : ''}" data-day="${day.id}" onclick="this.classList.toggle('active')">${day.label}</button>
                `;
              }).join('')}
            </div>
            <style>
              .day-pill-container {
                display: flex;
                gap: 8px;
                margin-top: 6px;
              }
              .day-pill {
                width: 36px;
                height: 36px;
                border-radius: 50%;
                border: 1px solid var(--border, #2a2e3d);
                background: rgba(255, 255, 255, 0.03);
                color: var(--text-3, #94a3b8);
                font-weight: 700;
                font-size: 0.85rem;
                cursor: pointer;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                transition: all 0.2s ease;
              }
              .day-pill:hover {
                border-color: var(--text-2, #cbd5e1);
                color: var(--text-2, #cbd5e1);
              }
              .day-pill.active {
                background: var(--accent, #00e676) !important;
                border-color: var(--accent, #00e676) !important;
                color: #000 !important;
                box-shadow: 0 0 10px var(--accent-glow, rgba(0, 230, 118, 0.25)) !important;
              }
            </style>
          </div>
        </div>
        <div id="continuousShiftFields" class="form-row" style="${s?.shift_type === 'flexible' ? 'display:none;' : 'display:flex;'}">
          <div class="field"><label>Hora de Entrada</label><input id="fSchedStart" type="time" value="${s?.work_start_time||'07:00'}" /></div>
          <div class="field"><label>Hora de Salida</label><input id="fSchedEnd" type="time" value="${s?.work_end_time||'18:00'}" /></div>
        </div>
        <div id="splitShiftFields" style="${s?.shift_type === 'split' ? 'display:flex; gap:12px; width:100%; flex-direction:row;' : 'display:none; gap:12px; width:100%; flex-direction:row;'}">
          <div class="field"><label>Salida Almuerzo</label><input id="fSchedLunchStart" type="time" value="${s?.lunch_start_time||'12:00'}" /></div>
          <div class="field"><label>Regreso Almuerzo</label><input id="fSchedLunchEnd" type="time" value="${s?.lunch_end_time||'14:00'}" /></div>
        </div>
        <div id="lateEntriesFields" style="${s?.shift_type === 'split' ? 'display:block;' : 'display:none;'} margin-top:12px; padding:12px; border:1px solid var(--border, #2a2e3d); border-radius:8px;">
          <label style="display:flex; align-items:center; gap:10px; cursor:pointer; font-weight:600;">
            <input id="fSchedMarkLate" type="checkbox" ${s?.mark_late_entries ? 'checked' : ''}
                   onchange="document.getElementById('fSchedLateTolWrap').style.display = this.checked ? 'block' : 'none'" />
            Marcar tardanza en entrada y regreso de almuerzo
          </label>
          <div style="font-size:.78rem; color:var(--text-3); margin:4px 0 0 26px;">
            En el reporte PDF se mostrará "Entrada tardía" / "Regreso tardío" con los minutos de retraso, conservando la hora real de la marcación.
          </div>
          <div id="fSchedLateTolWrap" class="field" style="${s?.mark_late_entries ? 'display:block;' : 'display:none;'} margin:10px 0 0 26px; max-width:220px;">
            <label>Tolerancia (minutos)</label>
            <input id="fSchedLateTol" type="number" min="0" max="240" step="1" value="${s?.late_tolerance_minutes ?? 0}" />
            <div style="font-size:.72rem; color:var(--text-3); margin-top:4px;">0 = sin tolerancia (1 minuto tarde ya cuenta)</div>
          </div>
          <div class="field" style="margin:12px 0 0 0; max-width:260px;">
            <label>Hora límite de entrada</label>
            <input id="fSchedEntryCutoff" type="time" value="${s?.entry_cutoff_time||''}" />
            <div style="font-size:.72rem; color:var(--text-3); margin-top:4px;">
              Lo marcado antes de esta hora cuenta como entrada. Si no marca antes, el reporte dice "Sin marcar entrada" y lo siguiente se toma como salida a almuerzo. Vacío = automático (mitad de la mañana).
            </div>
          </div>
        </div>`,
        `<button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
         <button class="btn btn-primary" onclick="SchedulesPage.saveSchedule(${id||'null'})">Guardar</button>`);
    } catch (e) {
      Toast.show('Error al abrir formulario', 'error');
    }
  },

  onShiftTypeChange(selectEl) {
    const lateFields = document.getElementById('lateEntriesFields');
    if (lateFields) lateFields.style.display = selectEl.value === 'split' ? 'block' : 'none';
    const splitFields = document.getElementById('splitShiftFields');
    const continuousFields = document.getElementById('continuousShiftFields');
    if (selectEl.value === 'split') {
      splitFields.style.display = 'flex';
      continuousFields.style.display = 'flex';
    } else if (selectEl.value === 'flexible') {
      splitFields.style.display = 'none';
      continuousFields.style.display = 'none';
    } else {
      splitFields.style.display = 'none';
      continuousFields.style.display = 'flex';
    }
  },

  async saveSchedule(id) {
    const shiftType = document.getElementById('fSchedType').value;
    
    // Recopilar dias seleccionados
    const dayButtons = document.querySelectorAll('.day-pill.active');
    const selectedDays = Array.from(dayButtons).map(btn => btn.getAttribute('data-day')).map(Number).sort((a, b) => a - b);
    const workDaysStr = selectedDays.join(',');
    
    const body = {
      name: document.getElementById('fSchedName').value.trim(),
      shift_type: shiftType,
      work_start_time: shiftType === 'flexible' ? '00:00' : document.getElementById('fSchedStart').value,
      work_end_time: shiftType === 'flexible' ? '00:00' : document.getElementById('fSchedEnd').value,
      lunch_start_time: shiftType === 'split' ? document.getElementById('fSchedLunchStart').value : null,
      lunch_end_time: shiftType === 'split' ? document.getElementById('fSchedLunchEnd').value : null,
      work_days: workDaysStr,
      mark_late_entries: shiftType === 'split' && document.getElementById('fSchedMarkLate').checked,
      late_tolerance_minutes: parseInt(document.getElementById('fSchedLateTol').value, 10) || 0,
      entry_cutoff_time: shiftType === 'split' ? (document.getElementById('fSchedEntryCutoff').value || '') : ''
    };
    
    if (!body.name) { Toast.show('Por favor, ingresa el nombre del horario', 'warning'); return; }
    if (!body.work_days) { Toast.show('Por favor, selecciona al menos un día laboral', 'warning'); return; }
    if (body.late_tolerance_minutes < 0 || body.late_tolerance_minutes > 240) {
      Toast.show('La tolerancia debe estar entre 0 y 240 minutos', 'warning');
      return;
    }

    if (shiftType !== 'flexible' && body.work_start_time >= body.work_end_time) {
      Toast.show('La hora de inicio de jornada debe ser anterior a la hora de fin de jornada', 'warning');
      return;
    }

    if (shiftType === 'split') {
      if (body.entry_cutoff_time && (body.entry_cutoff_time <= body.work_start_time || body.entry_cutoff_time >= body.lunch_start_time)) {
        Toast.show('La hora límite de entrada debe estar entre la hora de entrada y la salida a almuerzo', 'warning');
        return;
      }
      if (!body.lunch_start_time || !body.lunch_end_time) {
        Toast.show('Debe definir las horas de inicio y fin de almuerzo', 'warning');
        return;
      }
      if (body.lunch_start_time >= body.lunch_end_time) {
        Toast.show('La hora de inicio de almuerzo debe ser anterior a la hora de fin de almuerzo', 'warning');
        return;
      }
      if (body.lunch_start_time < body.work_start_time || body.lunch_end_time > body.work_end_time) {
        Toast.show('El horario de almuerzo debe estar dentro del horario laboral', 'warning');
        return;
      }
    }
    
    try {
      if (id) await API.put(`/api/schedules/${id}`, body);
      else await API.post('/api/schedules', body);
      Modal.close();
      Toast.show('Horario guardado con éxito', 'success');
      this.switchSubTab(this.currentSubTab);
    } catch (e) {
      Toast.show(e.message, 'error');
    }
  },

  async deleteSchedule(id, name) {
    Modal.confirm(
      '¿Eliminar Horario?',
      `¿Estás seguro de que deseas eliminar el horario <strong>${name}</strong>? Los empleados que tengan este horario asignado pasarán a usar su horario personalizado.`,
      async () => {
        try {
          await API.delete(`/api/schedules/${id}`);
          Toast.show('Horario eliminado con éxito', 'success');
          this.switchSubTab(this.currentSubTab);
        } catch (e) {
          Toast.show(e.message, 'error');
        }
      },
      'danger'
    );
  }
};
