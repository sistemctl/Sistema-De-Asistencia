/* schedules.js — Horarios: catálogo, turnos por semana y calendario. Las pestañas están en screens.js */

const SchedulesPage = {
  matrixSearch: '',
  matrixFilterDept: '',
  matrixFilterPosition: '',
  matrixFilterSchedule: '',

  dayNames: ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom'],

  formatWorkDays(str) {
    const days = (str || '').split(',').map(Number).filter(Boolean).sort((a, b) => a - b);
    if (!days.length) return 'Ninguno';
    if (days.length === 7) return 'Todos los días';
    const name = d => this.dayNames[d - 1];
    const consecutive = days.every((d, i) => !i || d === days[i - 1] + 1);
    return consecutive && days.length > 2 ? `${name(days[0])} a ${name(days.at(-1))}` : days.map(name).join(', ');
  },

  /* Desde la ficha de un empleado: abrir los turnos por semana ya filtrados */
  openForEmployee(name) {
    Modal.close();
    Object.assign(this, { matrixSearch: name, matrixFilterDept: '', matrixFilterPosition: '', matrixFilterSchedule: '' });
    if (window.location.hash === '#schedules/matrix') SchedulesScreen.reload();
    else window.location.hash = 'schedules/matrix';
  },

  // ── Catálogo ───────────────────────────────────────────────────────────────
  async renderCatalog(container) {
    const canEdit = Auth.can('schedules.edit') && !Auth.areas(); // los usan todas las áreas
    container.innerHTML = `
      <div class="list-head">
        <p>Horarios que se pueden asignar a los empleados.</p>
        ${canEdit ? `<button class="btn btn-primary" id="btnNewSchedule" data-main>${Icons.plus()} Nuevo horario</button>` : ''}
      </div>
      <div class="table-card">
        <div class="table-wrap">
          <table class="schedule-table">
            <thead><tr>
              <th>Horario</th><th class="hide-mobile">Días</th><th class="hide-mobile">Entrada</th><th class="hide-mobile">Almuerzo</th><th class="hide-mobile">Salida</th><th class="hide-mobile">Tardanza propia</th><th class="num">Empleados</th>
              ${canEdit ? '<th class="cell-actions"><span class="sr-only">Acciones</span></th>' : ''}
            </tr></thead>
            <tbody id="scheduleTable">${UI.skeletonRows(4, 8)}</tbody>
          </table>
        </div>
      </div>`;
    document.getElementById('btnNewSchedule')?.addEventListener('click', () => this.openForm());
    await this.loadTable();
  },

  async loadTable() {
    try {
      const [schedules, employees] = await Promise.all([API.get('/api/schedules'), UI.allEmployees()]);
      this.schedules = schedules || [];
      this.staff = employees;
      const tbody = document.getElementById('scheduleTable');
      if (!tbody) return;
      if (!this.schedules.length) {
        tbody.innerHTML = `<tr><td colspan="8">${UI.empty('No hay horarios', 'Crea el primero para asignarlo a los empleados.')}</td></tr>`;
        return;
      }
      const canEdit = Auth.can('schedules.edit') && !Auth.areas(); // los usan todas las áreas
      const none = '<span class="cell-muted">—</span>';
      const kinds = { split: 'Jornada partida', continuous: 'Jornada continua', flexible: 'Flexible' };
      tbody.innerHTML = this.schedules.map(s => {
        const flexible = s.shift_type === 'flexible', split = s.shift_type === 'split';
        const night = !flexible && s.work_start_time > s.work_end_time;
        const late = split && s.mark_late_entries;
        return `
          <tr>
            <td><span class="cell-strong">${UI.esc(s.name)}</span><div class="cell-note">${kinds[s.shift_type] || ''}</div>
              <div class="cell-note only-mobile-block">${this.formatWorkDays(s.work_days)}${flexible ? '' : `, ${s.work_start_time} a ${s.work_end_time}`}${split ? `<br>Almuerzo ${s.lunch_start_time} a ${s.lunch_end_time}` : ''}</div></td>
            <td class="cell-date hide-mobile">${this.formatWorkDays(s.work_days)}</td>
            ${flexible
              ? '<td colspan="3" class="cell-muted hide-mobile">Sin horas fijas: cada entrada se une con su salida, aunque sea al día siguiente</td>'
              : `<td class="cell-time hide-mobile">${s.work_start_time}${split && s.entry_cutoff_time ? `<div class="cell-note">Límite ${s.entry_cutoff_time}</div>` : ''}</td>
                 <td class="cell-time cell-date hide-mobile">${split ? `${s.lunch_start_time} a ${s.lunch_end_time}` : none}</td>
                 <td class="cell-time hide-mobile">${s.work_end_time}${night ? '<div class="cell-note">Día siguiente</div>' : ''}</td>`}
            <td class="cell-date hide-mobile">${late ? (s.late_tolerance_minutes ? `Tras ${s.late_tolerance_minutes} min` : 'Sin tolerancia') : none}</td>
            <td class="num">${employees.filter(e => e.schedule_id === s.id).length}</td>
            ${canEdit ? `<td class="cell-actions">${UI.rowActions(`SchedulesPage.openForm(${s.id})`, `SchedulesPage.deleteSchedule(${s.id})`)}</td>` : ''}
          </tr>`;
      }).join('');
    } catch (e) {
      Toast.show('No se pudieron cargar los horarios', 'error');
    }
  },

  // ── Turnos por semana ──────────────────────────────────────────────────────
  getMonday(d) {
    const monday = new Date(d);
    monday.setDate(monday.getDate() - (monday.getDay() || 7) + 1);
    monday.setHours(0, 0, 0, 0);
    return monday;
  },

  async renderWeeklyMatrix(container) {
    this.currentWeekStart ??= this.getMonday(new Date());
    const canEdit = Auth.can('schedules.edit');
    const chevron = d => UI.icon(`<polyline points="${d}"/>`);

    container.innerHTML = `
      <div class="week-bar">
        <div class="week-nav">
          ${UI.iconButton(chevron('15 18 9 12 15 6'), 'Semana anterior', 'SchedulesPage.moveWeek(-7)')}
          <strong id="weekIndicator" aria-live="polite"></strong>
          <div class="day-strip" id="dayStrip" role="group" aria-label="Día"></div>
          ${UI.iconButton(chevron('9 18 15 12 9 6'), 'Semana siguiente', 'SchedulesPage.moveWeek(7)')}
          <button class="btn btn-secondary btn-sm" id="btnThisWeek" onclick="SchedulesPage.moveWeek(0)">Esta semana</button>
        </div>
        ${canEdit ? '<button class="btn btn-primary" data-main onclick="SchedulesPage.openRotationalGeneratorModal()">Generar turnos rotativos</button>' : ''}
      </div>
      <div class="filter-bar">
        <div class="field wide"><label for="matrixSearchInput">Empleado</label>
          <input type="text" id="matrixSearchInput" placeholder="Nombre, código o cargo" value="${UI.esc(this.matrixSearch)}" oninput="SchedulesPage.filterMatrix()"></div>
        ${UI.filterSheet(`
        <div class="field"><label for="matrixFilterDept">Departamento</label><select id="matrixFilterDept" onchange="SchedulesPage.filterMatrix()"><option value="">Todos</option></select></div>
        <div class="field"><label for="matrixFilterPosition">Cargo</label><select id="matrixFilterPosition" onchange="SchedulesPage.filterMatrix()"><option value="">Todos</option></select></div>
        <div class="field"><label for="matrixFilterSchedule">Horario habitual</label><select id="matrixFilterSchedule" onchange="SchedulesPage.filterMatrix()"><option value="">Todos</option></select></div>`, 'SchedulesPage.clearMatrixFilters()')}
      </div>
      <div class="table-card">
        <div class="table-wrap matrix-scroll">
          <table class="matrix-table" id="matrixGrid">
            <thead><tr id="matrixHead"><th>Empleado</th></tr></thead>
            <tbody id="matrixTable">${UI.skeletonRows(8, 8)}</tbody>
          </table>
        </div>
      </div>
      <div class="matrix-legend">
        <span><i class="shift">07:00</i> Horario habitual</span>
        <span><i class="shift changed">07:00</i> Turno solo de ese día</span>
        <span><i class="shift off">Libre</i> Descanso</span>
        <span><i class="shift leave">Vacaciones</i> Novedad</span>
        <span><i class="holiday-key"></i> Festivo</span>
        ${canEdit ? '<span class="hint">Toca un día para cambiar su turno, o un nombre para cambiar su horario habitual.</span>' : ''}
      </div>`;

    try {
      const [schedules, depts, positions] = await Promise.all([
        API.get('/api/schedules', true), API.get('/api/employees/departments', true), API.get('/api/employees/positions', true),
      ]);
      this.schedules = schedules || [];
      const fill = (id, items, value) => {
        const select = document.getElementById(id);
        if (select) select.innerHTML = `<option value="">Todos</option>${UI.options(items || [], value)}`;
      };
      fill('matrixFilterDept', depts, this.matrixFilterDept);
      fill('matrixFilterPosition', positions, this.matrixFilterPosition);
      fill('matrixFilterSchedule', this.schedules, this.matrixFilterSchedule);
      UI.syncFilters();
      await this.loadWeek();
    } catch (e) {
      this.matrixError(e);
    }
  },

  matrixError(e) {
    console.error(e);
    const tbody = document.getElementById('matrixTable');
    if (tbody) tbody.innerHTML = `<tr><td colspan="8">${UI.empty('No se pudo cargar la semana', 'Revisa la conexión e inténtalo de nuevo.')}</td></tr>`;
  },

  clearMatrixFilters() {
    ['matrixSearchInput', 'matrixFilterDept', 'matrixFilterPosition', 'matrixFilterSchedule'].forEach(id => { document.getElementById(id).value = ''; });
    this.filterMatrix();
  },

  /* En celular se ve un día a la vez: la tira elige cuál */
  pickDay(i) {
    this.matrixDay = i;
    document.getElementById('matrixGrid').dataset.day = i;
    document.querySelectorAll('#dayStrip button').forEach((b, n) => b.setAttribute('aria-pressed', n === i));
  },

  paintDays(week) {
    const today = UI.isoDate(), now = week.findIndex(d => UI.isoDate(d) === today);
    document.getElementById('btnThisWeek').classList.toggle('hide-mobile', now >= 0);
    document.getElementById('dayStrip').innerHTML = week.map((d, i) =>
      `<button type="button" class="${i === now ? 'today' : ''}" aria-label="${d.toLocaleDateString('es', { weekday: 'long', day: 'numeric', month: 'long' })}" onclick="SchedulesPage.pickDay(${i})"><small>${this.dayNames[i].charAt(0)}</small>${d.getDate()}</button>`).join('');
    this.pickDay(this.matrixDay ?? Math.max(now, 0));
  },

  moveWeek(days) {
    if (days) this.currentWeekStart.setDate(this.currentWeekStart.getDate() + days);
    else { this.currentWeekStart = this.getMonday(new Date()); this.matrixDay = null; }
    this.loadWeek();
  },

  /* Trae los datos de la semana y repinta las filas; conserva búsqueda y filtros */
  async loadWeek() {
    const week = Array.from({ length: 7 }, (_, i) => {
      const d = new Date(this.currentWeekStart);
      d.setDate(d.getDate() + i);
      return d;
    });
    const from = UI.isoDate(week[0]), to = UI.isoDate(week[6]), today = UI.isoDate();
    const show = (d, year) => d.toLocaleDateString('es', { day: 'numeric', month: 'short', ...(year && { year: 'numeric' }) });
    document.getElementById('weekIndicator').textContent = `${show(week[0])} – ${show(week[6], true)}`;
    document.getElementById('matrixHead').innerHTML = `<th>Empleado</th>${week.map((d, i) =>
      `<th class="${UI.isoDate(d) === today ? 'today' : ''}">${this.dayNames[i]} <span>${d.getDate()}</span><span class="only-mobile">&nbsp;de ${d.toLocaleDateString('es', { month: 'long' })}</span></th>`).join('')}`;

    this.paintDays(week);

    const request = this._weekRequest = {};
    try {
      // La semana de Año Nuevo necesita los festivos de los dos años
      const years = [...new Set([week[0].getFullYear(), week[6].getFullYear()])];
      const [employees, daily, leaves, ...holidays] = await Promise.all([
        UI.allEmployees('&is_active=true'),
        API.get(`/api/employees/daily-schedules?start_date=${from}&end_date=${to}`),
        API.get(`/api/leaves?date_from=${from}&date_to=${to}`),
        ...years.map(y => API.get(`/api/holidays?year=${y}`)),
      ]);
      if (request !== this._weekRequest) return; // ya se pidió otra semana
      this.week = week.map(UI.isoDate);
      this.employees = employees;
      this.daily = Object.fromEntries((daily || []).map(d => [`${d.employee_id}_${d.date}`, d]));
      this.leaves = leaves || [];
      this.holidays = Object.fromEntries(holidays.flat().filter(h => h?.is_active).map(h => [h.date, h.name]));
      this.displayMatrixRows();
    } catch (e) {
      this.matrixError(e);
    }
  },

  filterMatrix() {
    this.matrixSearch = document.getElementById('matrixSearchInput').value;
    this.matrixFilterDept = document.getElementById('matrixFilterDept').value;
    this.matrixFilterPosition = document.getElementById('matrixFilterPosition').value;
    this.matrixFilterSchedule = document.getElementById('matrixFilterSchedule').value;
    UI.syncFilters();
    if (this.employees) this.displayMatrixRows();
  },

  /* Turno de un empleado en una fecha: { cls, text, title } y además kind 'leave' o el horario que cumple.
     data: horarios, turnos por día y novedades; la semana abierta si no se indica */
  dayShift(e, date, index, data = this) {
    const hours = s => s.shift_type === 'flexible' ? 'Flexible' : `${s.work_start_time}<br><i class="shift-to"> a </i>${s.work_end_time}`;
    const leave = data.leaves.find(l => l.employee_id === e.id && l.start_date <= date && l.end_date >= date);
    if (leave) {
      const name = LeavesPage.types[leave.leave_type]?.[0] || leave.leave_type;
      return { cls: 'leave', kind: 'leave', text: UI.esc(name), title: `${name} (se administra en Novedades)` };
    }
    const own = data.daily[`${e.id}_${date}`];
    if (own?.is_off) return { cls: 'off changed', text: 'Libre', title: 'Descanso asignado solo para este día' };
    if (own?.schedule) return { cls: 'changed', schedule: own.schedule, text: hours(own.schedule), title: `Turno solo de este día: ${own.schedule.name}` };
    const base = data.schedules.find(s => s.id === e.schedule_id);
    if (!base) return { cls: 'off', text: 'Sin turno', title: 'No tiene horario habitual' };
    return base.work_days.split(',').includes(String(index + 1))
      ? { cls: '', schedule: base, text: hours(base), title: `Horario habitual: ${base.name}` }
      : { cls: 'off', text: 'Libre', title: 'Descanso de su horario habitual' };
  },

  displayMatrixRows() {
    const tbody = document.getElementById('matrixTable');
    if (!tbody) return;
    const words = UI.plain(this.matrixSearch).split(/\s+/);
    const same = (filter, value) => !filter || String(value) === filter;
    const found = this.employees.filter(e =>
      same(this.matrixFilterDept, e.department_id) && same(this.matrixFilterPosition, e.position_id) && same(this.matrixFilterSchedule, e.schedule_id)
      && words.every(w => UI.plain(`${e.full_name} ${e.employee_code} ${e.position?.name || ''}`).includes(w)));

    if (!found.length) {
      tbody.innerHTML = `<tr><td colspan="8">${UI.empty('Ningún empleado coincide con los filtros', '', '<button class="btn btn-secondary" onclick="SchedulesPage.clearMatrixFilters()">Quitar los filtros</button>')}</td></tr>`;
      return;
    }
    const canEdit = Auth.can('employees.edit');
    // El horario habitual es un dato del empleado; los turnos de cada día son del permiso de horarios
    const wrap = can => can ? ['button type="button"', 'button'] : ['div', 'div'];
    const canPlan = Auth.can('schedules.edit'), [tag, end] = wrap(canEdit), [dayTag, dayEnd] = wrap(canPlan);
    tbody.innerHTML = found.map(e => `
      <tr>
        <td>
          <${tag} class="cell-person" ${canEdit ? `onclick="SchedulesPage.changeEmployeeSchedule(${e.id})" title="Cambiar su horario habitual"` : ''}>
            ${UI.avatar(e.full_name, e.photo_path)}
            <span>${UI.esc(UI.name(e.full_name))}<span class="cell-note">${UI.esc(e.position?.name || 'Sin cargo')}</span></span>
          </${end}>
        </td>
        ${this.week.map((date, i) => {
          const s = this.dayShift(e, date, i), holiday = this.holidays[date];
          return `<td class="${holiday ? 'holiday' : ''}" id="cell-emp-${e.id}-date-${date}">
            <${dayTag} class="shift ${s.cls}" title="${UI.esc(holiday ? `Festivo: ${holiday}. ${s.title}` : s.title)}" ${canPlan ? `onclick="SchedulesPage.changeEmployeeDailySchedule(${e.id}, '${date}')"` : ''}>${s.text}</${dayEnd}>
          </td>`;
        }).join('')}
      </tr>`).join('');
  },

  changeEmployeeDailySchedule(employeeId, date) {
    const e = this.employees.find(x => x.id === employeeId);
    const own = this.daily[`${employeeId}_${date}`];
    const base = this.schedules.find(s => s.id === e.schedule_id);
    const weekday = this.week.indexOf(date) + 1;
    const usual = !base ? 'No tiene' : base.work_days.split(',').includes(String(weekday)) ? UI.scheduleLabel(base) : `${base.name}: descansa este día`;
    const current = own?.is_off ? 'off' : own?.schedule_id ? 'custom' : 'default';
    const leave = this.leaves.find(l => l.employee_id === employeeId && l.start_date <= date && l.end_date >= date);
    const option = (value, title, hint) => `
      <label class="choice"><input type="radio" name="dailySchedType" value="${value}" ${current === value ? 'checked' : ''}
        onchange="document.getElementById('dailyCustomSchedDiv').hidden = this.value !== 'custom'">
        <span>${title}${hint ? `<small>${UI.esc(hint)}</small>` : ''}</span></label>`;

    Modal.open('Turno del día', `
      <p class="form-intro"><strong>${UI.esc(UI.name(e.full_name))}</strong><br>${new Date(date + 'T00:00:00').toLocaleDateString('es', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}</p>
      ${leave ? '<p class="notice">Ese día tiene una novedad registrada, que prevalece sobre el turno.</p>' : ''}
      <div class="choices">
        ${option('default', 'Su horario habitual', usual)}
        ${option('off', 'Descanso')}
        ${option('custom', 'Otro turno, solo este día')}
      </div>
      <div class="field" id="dailyCustomSchedDiv" ${current === 'custom' ? '' : 'hidden'}>
        <label for="fDailyScheduleId">Turno</label>
        <select id="fDailyScheduleId">${UI.options(this.schedules, own?.schedule_id, UI.scheduleLabel)}</select>
      </div>`,
      `<button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
       <button class="btn btn-primary" onclick="SchedulesPage.saveEmployeeDailySchedule(${employeeId}, '${date}')">Guardar</button>`);
  },

  async saveEmployeeDailySchedule(employeeId, date) {
    const type = document.querySelector('input[name="dailySchedType"]:checked').value;
    try {
      await API.post('/api/employees/daily-schedules/assign', {
        employee_id: employeeId, date,
        schedule_id: type === 'custom' ? parseInt(document.getElementById('fDailyScheduleId').value) : null,
        is_off: type === 'off',
      });
      Modal.close();
      Toast.show('Turno guardado', 'success');
      await this.loadWeek();
      document.getElementById(`cell-emp-${employeeId}-date-${date}`)?.classList.add('cell-updated');
    } catch (e) {
      Toast.show(e.message, 'error');
    }
  },

  changeEmployeeSchedule(employeeId) {
    const e = this.employees.find(x => x.id === employeeId);
    Modal.open('Horario habitual', `
      <p class="form-intro"><strong>${UI.esc(UI.name(e.full_name))}</strong></p>
      <div class="field">
        <label for="fQuickAssignScheduleId">Horario</label>
        <select id="fQuickAssignScheduleId"><option value="">Sin horario</option>${UI.options(this.schedules, e.schedule_id, UI.scheduleLabel)}</select>
        <div class="field-hint">Si lo cambias, se borran sus turnos rotativos y de un solo día desde hoy, y sus días anteriores se calculan con el horario nuevo.</div>
      </div>`,
      `<button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
       <button class="btn btn-primary" onclick="SchedulesPage.saveEmployeeSchedule(${employeeId})">Guardar</button>`);
  },

  async saveEmployeeSchedule(employeeId) {
    const value = document.getElementById('fQuickAssignScheduleId').value;
    try {
      await API.put(`/api/employees/${employeeId}`, { schedule_id: value ? parseInt(value) : null });
      Modal.close();
      Toast.show('Horario asignado', 'success');
      this.loadWeek();
    } catch (e) {
      Toast.show(e.message, 'error');
    }
  },

  // ── Turnos rotativos ───────────────────────────────────────────────────────
  async openRotationalGeneratorModal() {
    let employees;
    try {
      employees = await UI.allEmployees('&is_active=true');
    } catch (e) {
      Toast.show('No se pudo cargar la lista de empleados', 'error');
      return;
    }
    // Propone 4 días de día, 4 de noche y 4 de descanso si hay horarios con esos nombres
    const named = (...words) => this.schedules.find(s => words.some(w => UI.plain(s.name).includes(w)))?.id ?? '';
    const steps = [[4, named('dia', 'diurno', 'manana')], [4, named('noche', 'nocturno')], [4, 'off'], [0, ''], [0, ''], [0, '']];

    Modal.open('Generar turnos rotativos', `
      <p class="form-intro">Repite un ciclo de turnos entre dos fechas. Por ejemplo: 4 días de día, 4 de noche y 4 de descanso.</p>
      <div class="field">
        <label for="fGenSearchEmp">Empleados</label>
        <input type="text" id="fGenSearchEmp" placeholder="Buscar por nombre o código" oninput="SchedulesPage.filterGenEmployees(this.value)" autocomplete="off">
        <div class="pick-list">
          ${employees.map(e => `<label class="gen-emp-label"><input type="checkbox" class="gen-emp-checkbox" value="${e.id}" onchange="SchedulesPage.countGen()"> <span>${UI.esc(UI.name(e.full_name))}</span> <small>${UI.esc(e.employee_code)}</small></label>`).join('')}
        </div>
        <div class="pick-foot"><label><input type="checkbox" onchange="SchedulesPage.pickAllGen(this.checked)"> Seleccionar todos los visibles</label><span id="genCount" aria-live="polite">0 elegidos</span></div>
      </div>
      <div class="form-row">
        <div class="field"><label for="fGenStartDate">Desde</label><input type="date" id="fGenStartDate" value="${UI.isoDate()}"></div>
        <div class="field"><label for="fGenEndDate">Hasta</label><input type="date" id="fGenEndDate" value="${UI.daysAgo(-30)}"></div>
      </div>
      <span class="field-label">Ciclo</span>
      ${steps.map(([days, schedule], i) => `
        <div class="rot-row" ${i > 2 ? 'hidden' : ''}>
          <input type="number" class="form-control gen-step-days" min="0" value="${days}" aria-label="Días del paso ${i + 1}">
          <span>días de</span>
          <select class="form-control gen-step-sched" aria-label="Turno del paso ${i + 1}">
            <option value="">Su horario habitual</option>
            <option value="off" ${schedule === 'off' ? 'selected' : ''}>Descanso</option>
            ${UI.options(this.schedules, schedule, UI.scheduleLabel)}
          </select>
        </div>`).join('')}
      <button type="button" class="btn btn-secondary btn-sm" onclick="SchedulesPage.addGenStep(this)">${Icons.plus()} Agregar paso</button>
      <p class="notice">Reemplaza los turnos de un solo día que ya existan en esas fechas para los empleados elegidos.</p>`,
      `<button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
       <button class="btn btn-primary" onclick="SchedulesPage.saveRotationalCycles()">Generar turnos</button>`);
  },

  filterGenEmployees(query) {
    const words = UI.plain(query).split(/\s+/);
    document.querySelectorAll('.gen-emp-label').forEach(label => {
      const text = UI.plain(label.textContent);
      label.hidden = !words.every(w => text.includes(w));
    });
  },

  pickAllGen(checked) {
    document.querySelectorAll('.gen-emp-label:not([hidden]) .gen-emp-checkbox').forEach(c => { c.checked = checked; });
    this.countGen();
  },

  countGen() {
    const n = document.querySelectorAll('.gen-emp-checkbox:checked').length;
    document.getElementById('genCount').textContent = `${n} ${n === 1 ? 'elegido' : 'elegidos'}`;
  },

  addGenStep(button) {
    document.querySelector('.rot-row[hidden]').hidden = false;
    button.hidden = !document.querySelector('.rot-row[hidden]');
  },

  async saveRotationalCycles() {
    const empCbs = document.querySelectorAll('.gen-emp-checkbox:checked');
    const employeeIds = Array.from(empCbs).map(cb => parseInt(cb.value));

    if (!employeeIds.length) {
      Toast.show('Elige al menos un empleado', 'warning');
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
      Toast.show('Elige las dos fechas', 'warning');
      return;
    }

    if (new Date(start_date) > new Date(end_date)) {
      Toast.show('La fecha final debe ser igual o posterior a la inicial', 'warning');
      return;
    }

    if (totalDays <= 0) {
      Toast.show('El ciclo debe tener al menos un día', 'warning');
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
      Toast.show(`Turnos generados: ${response.total_records || 0} días asignados`, 'success');
      this.loadWeek();
    } catch(e) {
      Toast.show(e.message, 'error');
    }
  },

  // ── Calendario ─────────────────────────────────────────────────────────────
  async renderCalendar(container) {
    const now = new Date();
    this.calMonth ??= new Date(now.getFullYear(), now.getMonth(), 1);
    const chevron = d => UI.icon(`<polyline points="${d}"/>`);
    container.innerHTML = `
      <div class="week-bar cal-bar">
        <div class="week-nav">
          ${UI.iconButton(chevron('15 18 9 12 15 6'), 'Mes anterior', 'SchedulesPage.moveMonth(-1)')}
          <strong id="calTitle" aria-live="polite"></strong>
          ${UI.iconButton(chevron('9 18 15 12 9 6'), 'Mes siguiente', 'SchedulesPage.moveMonth(1)')}
          <button class="btn btn-secondary btn-sm" onclick="SchedulesPage.moveMonth(0)">Este mes</button>
        </div>
        <select id="calDeptFilter" class="form-control" aria-label="Departamento" onchange="SchedulesPage.loadCalendar()"><option value="">Todos los departamentos</option></select>
        <button class="btn btn-secondary" data-main onclick="SchedulesPage.exportCalendarPDF(this)">${Icons.download()} Exportar PDF</button>
      </div>
      <div class="calendar" id="calendarGrid"><div class="loading-overlay"><div class="spinner"></div></div></div>
      <div class="matrix-legend">
        <span class="cal-chip continuous"><i></i>Jornada continua</span>
        <span class="cal-chip split"><i></i>Jornada partida</span>
        <span class="cal-chip flexible"><i></i>Flexible</span>
        <span class="cal-chip leave"><i></i>Con novedad</span>
        <span class="hint">Empleados programados por día y horario, con sus turnos y novedades. Selecciona una línea para ver el detalle.</span>
      </div>`;
    API.get('/api/employees/departments', true).then(items => document.getElementById('calDeptFilter')?.insertAdjacentHTML('beforeend', UI.options(items || []))).catch(console.warn);
    await this.loadCalendar();
  },

  moveMonth(n) {
    const now = new Date(), m = this.calMonth;
    this.calMonth = n ? new Date(m.getFullYear(), m.getMonth() + n, 1) : new Date(now.getFullYear(), now.getMonth(), 1);
    this.loadCalendar();
  },

  async loadCalendar() {
    const month = this.calMonth, start = this.getMonday(month), title = month.toLocaleDateString('es', { month: 'long', year: 'numeric' });
    const lastDay = new Date(month.getFullYear(), month.getMonth() + 1, 0);
    const days = [];
    for (const d = new Date(start); d <= lastDay || days.length % 7; d.setDate(d.getDate() + 1)) days.push(new Date(d));
    document.getElementById('calTitle').textContent = title.charAt(0).toUpperCase() + title.slice(1);
    const dept = document.getElementById('calDeptFilter').value, from = UI.isoDate(days[0]), to = UI.isoDate(days.at(-1));
    const request = this._calRequest = {};
    try {
      const years = [...new Set([days[0].getFullYear(), days.at(-1).getFullYear()])];
      const [employees, schedules, daily, leaves, ...holidays] = await Promise.all([
        UI.allEmployees(`&is_active=true${dept ? `&department_id=${dept}` : ''}`), API.get('/api/schedules', true),
        API.get(`/api/employees/daily-schedules?start_date=${from}&end_date=${to}`), API.get(`/api/leaves?date_from=${from}&date_to=${to}`),
        ...years.map(y => API.get(`/api/holidays?year=${y}`)),
      ]);
      const grid = document.getElementById('calendarGrid');
      if (!grid || request !== this._calRequest) return; // ya se pidió otro mes
      const own = Object.fromEntries((daily || []).map(d => [`${d.employee_id}_${d.date}`, d])), leavesOf = {};
      for (const l of leaves || []) (leavesOf[l.employee_id] ??= []).push(l);
      const feasts = Object.fromEntries(holidays.flat().filter(h => h?.is_active).map(h => [h.date, h.name]));

      this.calDays = Object.fromEntries(days.map((d, n) => {
        const date = UI.isoDate(d), groups = {};
        for (const e of employees) {
          const s = this.dayShift(e, date, n % 7, { schedules: schedules || [], daily: own, leaves: leavesOf[e.id] || [] });
          const [key, name, kind] = s.kind === 'leave' ? ['leave', 'Con novedad', 'leave'] : s.schedule ? [s.schedule.id, s.schedule.name, s.schedule.shift_type] : [];
          if (key) (groups[key] ??= { key, name, kind, people: [] }).people.push([e, s]);
        }
        return [date, Object.values(groups).sort((a, b) => (a.key === 'leave') - (b.key === 'leave') || b.people.length - a.people.length)];
      }));
      const today = UI.isoDate();
      grid.innerHTML = this.dayNames.map(n => `<div class="cal-head" aria-hidden="true">${n}</div>`).join('') + days.map(d => {
        const date = UI.isoDate(d), groups = this.calDays[date], long = d.toLocaleDateString('es', { weekday: 'long', day: 'numeric', month: 'long' });
        return `
          <section class="cal-day ${d.getMonth() === month.getMonth() ? '' : 'outside'} ${date === today ? 'today' : ''} ${feasts[date] ? 'holiday' : ''}" data-date="${date}" aria-label="${long}">
            <header><strong>${d.getDate()}</strong><span class="cal-week">${this.dayNames[(d.getDay() + 6) % 7]}</span>${feasts[date] ? `<small title="Festivo: ${UI.esc(feasts[date])}">${UI.esc(feasts[date])}</small>` : ''}</header>
            <div class="cal-chips">${groups.map(g => `<button type="button" class="cal-chip ${g.kind}" title="${UI.esc(g.name)}: ${g.people.length}" onclick="SchedulesPage.openDay('${date}', '${g.key}')"><i></i><span>${UI.esc(g.name)}</span><b>${g.people.length}</b></button>`).join('')
              || '<span class="cell-note">Sin personal programado</span>'}</div>
          </section>`;
      }).join('');
      if (Sidebar.mobile.matches) grid.querySelector('.today:not(.outside)')?.scrollIntoView({ block: 'start' });
    } catch (e) {
      const grid = document.getElementById('calendarGrid');
      if (grid) grid.innerHTML = UI.empty('No se pudo cargar el calendario', UI.esc(e.message), '<button class="btn btn-secondary" onclick="SchedulesPage.loadCalendar()">Intentar de nuevo</button>');
    }
  },

  openDay(date, key) {
    const group = this.calDays[date].find(g => String(g.key) === key);
    const day = new Date(date + 'T00:00:00').toLocaleDateString('es', { weekday: 'long', day: 'numeric', month: 'long' });
    UI.openTable(`${group.name}, ${day}`, [
      ['Empleado', ([e]) => `<span class="cell-strong">${UI.esc(UI.name(e.full_name))}</span><div class="cell-note">${UI.esc(e.employee_code)}${e.department ? `<span class="only-mobile"> · ${UI.esc(e.department.name)}</span>` : ''}</div>`],
      ['Departamento', ([e]) => UI.esc(e.department?.name || '—'), 'hide-mobile'],
      [key === 'leave' ? 'Novedad' : 'Horas', ([, s]) => s.text.replace(/<br>.*<\/i>/, ' a ')],
    ], group.people);
  },

  async exportCalendarPDF(button) {
    button.classList.add('btn-loading');
    try {
      await UI.need('pdf');
      // La copia que se dibuja usa siempre colores claros y el tamaño de computador
      const canvas = await html2canvas(document.getElementById('calendarGrid'), {
        scale: 2, backgroundColor: '#ffffff', windowWidth: 1400,
        onclone: (_, grid) => grid.classList.add('printing'),
      });
      const pdf = new window.jspdf.jsPDF({ orientation: 'landscape', unit: 'mm', format: 'a4' });
      const dept = document.getElementById('calDeptFilter');
      pdf.setFontSize(14);
      pdf.text(`Calendario de turnos, ${document.getElementById('calTitle').textContent.toLowerCase()}`, 10, 12);
      pdf.setFontSize(10);
      pdf.text(dept.selectedOptions[0].text, 10, 18);
      const scale = Math.min(277 / canvas.width, 180 / canvas.height);
      pdf.addImage(canvas.toDataURL('image/png'), 'PNG', 10, 22, canvas.width * scale, canvas.height * scale);
      pdf.setFontSize(8);
      pdf.setTextColor(95, 108, 128);
      pdf.text(`Generado con ValeryTurnos el ${new Date().toLocaleDateString('es-CO')}`, 287, 206, { align: 'right' });
      pdf.save(`calendario_turnos_${UI.isoDate(this.calMonth).slice(0, 7)}.pdf`);
      Toast.show('Calendario exportado', 'success');
    } catch (e) {
      console.error(e);
      Toast.show('No se pudo generar el PDF del calendario', 'error');
    }
    button.classList.remove('btn-loading');
  },

  // ── Formulario de horario ──────────────────────────────────────────────────
  async openForm(id = null) {
    let s = null;
    try {
      if (id) s = await API.get(`/api/schedules/${id}`);
    } catch (e) {
      Toast.show('No se pudo abrir el horario', 'error');
      return;
    }
    const type = s?.shift_type || 'continuous';
    const workDays = (s?.work_days || '1,2,3,4,5').split(',');
    const names = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo'];
    const staff = id ? (this.staff || []).filter(e => e.schedule_id === id).length : 0;
    const kind = (value, text) => `<option value="${value}" ${type === value ? 'selected' : ''}>${text}</option>`;

    Modal.open(id ? 'Editar horario' : 'Nuevo horario', `
      ${staff ? `<div class="notice">${staff === 1 ? '1 empleado tiene' : `${staff} empleados tienen`} este horario. Si cambias las horas o los días, también se calculan de nuevo sus días anteriores.</div>` : ''}
      <div class="field"><label for="fSchedName">Nombre</label><input id="fSchedName" value="${UI.esc(s?.name)}" placeholder="Ej. Administrativo" /></div>
      <div class="field">
        <label for="fSchedType">Tipo de jornada</label>
        <select id="fSchedType" onchange="SchedulesPage.onShiftTypeChange()">
          ${kind('continuous', 'Continua: una entrada y una salida')}${kind('split', 'Partida: con salida y regreso de almuerzo')}${kind('flexible', 'Flexible: sin horas fijas')}
        </select>
      </div>
      <div class="field">
        <span class="field-label">Días de trabajo</span>
        <div class="day-pills">
          ${names.map((name, i) => {
            const on = workDays.includes(String(i + 1));
            return `<button type="button" class="day-pill ${on ? 'active' : ''}" data-day="${i + 1}" aria-pressed="${on}" aria-label="${name}" onclick="this.setAttribute('aria-pressed', this.classList.toggle('active'))">${this.dayNames[i]}</button>`;
          }).join('')}
        </div>
      </div>
      <div class="field-hint" id="fSchedFlexible" hidden>Cada entrada se une con su salida, aunque sea al día siguiente. El turno cuenta en el día en que empieza. No registra tardanzas, y solo cuenta ausencia si ese día tenía un turno programado.</div>
      <div class="form-row" id="continuousShiftFields">
        <div class="field"><label for="fSchedStart">Entrada</label><input id="fSchedStart" type="time" value="${s?.work_start_time || '07:00'}" onchange="SchedulesPage.onShiftTypeChange()" /></div>
        <div class="field"><label for="fSchedEnd">Salida</label><input id="fSchedEnd" type="time" value="${s?.work_end_time || '18:00'}" onchange="SchedulesPage.onShiftTypeChange()" />
          <div class="field-hint" id="fSchedNight" hidden>Termina al día siguiente.</div></div>
      </div>
      <div id="splitShiftFields">
        <div class="form-row">
          <div class="field"><label for="fSchedLunchStart">Salida a almuerzo</label><input id="fSchedLunchStart" type="time" value="${s?.lunch_start_time || '12:00'}" /></div>
          <div class="field"><label for="fSchedLunchEnd">Regreso de almuerzo</label><input id="fSchedLunchEnd" type="time" value="${s?.lunch_end_time || '14:00'}" /></div>
        </div>
        <div class="field">
          <label for="fSchedEntryCutoff">Hora límite de entrada (opcional)</label>
          <input id="fSchedEntryCutoff" type="time" value="${s?.entry_cutoff_time || ''}" />
          <div class="field-hint">Una marcación anterior a esta hora se toma como entrada; una posterior, como salida a almuerzo, y el reporte indica «Sin marcación de entrada». Si se deja vacía, se usa la mitad de la mañana.</div>
        </div>
        <label class="choice">
          <input id="fSchedMarkLate" type="checkbox" ${s?.mark_late_entries ? 'checked' : ''} onchange="document.getElementById('fSchedLateTolWrap').hidden = !this.checked" />
          <span>Registrar tardanza en la entrada y en el regreso de almuerzo<small>El reporte PDF muestra los minutos de tardanza y conserva la hora real de la marcación.</small></span>
        </label>
        <div class="field" id="fSchedLateTolWrap" ${s?.mark_late_entries ? '' : 'hidden'}>
          <label for="fSchedLateTol">Tolerancia en minutos</label>
          <input id="fSchedLateTol" type="number" min="0" max="240" step="1" value="${s?.late_tolerance_minutes ?? 0}" />
          <div class="field-hint">Con 0, un minuto de retraso ya se registra como tardanza.</div>
        </div>
      </div>`,
      `<button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
       <button class="btn btn-primary" onclick="SchedulesPage.saveSchedule(${id})">Guardar</button>`);
    this.onShiftTypeChange();
  },

  onShiftTypeChange() {
    const value = id => document.getElementById(id).value;
    const type = value('fSchedType');
    document.getElementById('splitShiftFields').hidden = type !== 'split';
    document.getElementById('continuousShiftFields').hidden = type === 'flexible';
    document.getElementById('fSchedFlexible').hidden = type !== 'flexible';
    document.getElementById('fSchedNight').hidden = type !== 'continuous' || value('fSchedStart') <= value('fSchedEnd');
  },

  async saveSchedule(id) {
    const value = i => document.getElementById(i).value;
    const type = value('fSchedType'), split = type === 'split', flexible = type === 'flexible';
    const body = {
      name: value('fSchedName').trim(),
      shift_type: type,
      work_start_time: flexible ? '00:00' : value('fSchedStart'),
      work_end_time: flexible ? '00:00' : value('fSchedEnd'),
      lunch_start_time: split ? value('fSchedLunchStart') : null,
      lunch_end_time: split ? value('fSchedLunchEnd') : null,
      work_days: [...document.querySelectorAll('.day-pill.active')].map(b => b.dataset.day).join(','),
      mark_late_entries: split && document.getElementById('fSchedMarkLate').checked,
      late_tolerance_minutes: parseInt(value('fSchedLateTol'), 10) || 0,
      entry_cutoff_time: split ? value('fSchedEntryCutoff') : '',
    };
    const problem = this.scheduleProblem(body);
    if (problem) { Toast.show(problem, 'warning'); return; }

    try {
      if (id) await API.put(`/api/schedules/${id}`, body);
      else await API.post('/api/schedules', body);
      Modal.close();
      Toast.show('Horario guardado', 'success');
      SchedulesScreen.reload();
    } catch (e) {
      Toast.show(e.message, 'error');
    }
  },

  scheduleProblem(b) {
    if (!b.name) return 'Escribe el nombre del horario';
    if (!b.work_days) return 'Elige al menos un día de trabajo';
    if (b.shift_type === 'flexible') return '';
    if (!b.work_start_time || !b.work_end_time) return 'Completa la entrada y la salida';
    if (b.work_start_time === b.work_end_time) return 'La entrada y la salida no pueden ser a la misma hora';
    if (b.shift_type !== 'split') return ''; // la jornada continua puede terminar al día siguiente
    if (b.work_start_time > b.work_end_time) return 'La entrada debe ser antes de la salida';
    if (!b.lunch_start_time || !b.lunch_end_time) return 'Completa las horas de almuerzo';
    if (b.lunch_start_time >= b.lunch_end_time) return 'El regreso de almuerzo debe ser posterior a la salida a almuerzo';
    if (b.lunch_start_time < b.work_start_time || b.lunch_end_time > b.work_end_time) return 'El almuerzo debe quedar dentro de la jornada';
    if (b.entry_cutoff_time && (b.entry_cutoff_time <= b.work_start_time || b.entry_cutoff_time >= b.lunch_start_time)) return 'La hora límite debe estar entre la entrada y la salida a almuerzo';
    if (b.late_tolerance_minutes < 0 || b.late_tolerance_minutes > 240) return 'La tolerancia debe estar entre 0 y 240 minutos';
    return '';
  },

  deleteSchedule(id) {
    const s = this.schedules.find(x => x.id === id);
    Modal.confirm('¿Eliminar horario?', `Se eliminará <strong>${UI.esc(s?.name)}</strong>. Solo se puede si ningún empleado lo tiene asignado ni planificado.`, async () => {
      try {
        await API.delete(`/api/schedules/${id}`);
        Toast.show('Horario eliminado', 'success');
        SchedulesScreen.reload();
      } catch (e) {
        Toast.show(e.message, 'error');
      }
    });
  },
};

/* Turnos de referencia: los habituales de la clínica. Dan nombre al turno de quien no tiene horas fijas; no cambian horas ni tardanzas */
const ReferenceShiftsPage = {
  async render(container) {
    const canEdit = Auth.can('schedules.edit') && !Auth.areas(); // los usan todas las áreas
    container.innerHTML = `
      <div class="list-head">
        <p>Turnos habituales de la clínica. Sirven para nombrar el turno de quien tiene horario flexible y mostrar cuánto después de la hora llegó. Es informativo: no cambia las horas trabajadas ni registra tardanzas.</p>
        ${canEdit ? `<button class="btn btn-primary" data-main onclick="ReferenceShiftsPage.openForm()">${Icons.plus()} Nuevo turno</button>` : ''}
      </div>
      <div class="table-card"><div class="table-wrap"><table class="table-auto">
        <thead><tr><th>Turno</th><th>Entrada</th><th>Salida</th><th class="hide-mobile">Duración</th><th class="hide-mobile">Estado</th>${canEdit ? '<th class="cell-actions"><span class="sr-only">Acciones</span></th>' : ''}</tr></thead>
        <tbody id="referenceTable">${UI.skeletonRows(4, canEdit ? 6 : 5)}</tbody>
      </table></div></div>`;
    try {
      this.shifts = await API.get('/api/schedules/reference-shifts');
    } catch (e) {
      Toast.show('No se pudieron cargar los turnos de referencia', 'error');
      return;
    }
    const tbody = document.getElementById('referenceTable');
    if (!tbody) return;
    tbody.innerHTML = this.shifts.map(s => `
      <tr>
        <td><span class="cell-strong">${UI.esc(s.name)}</span><div class="cell-note only-mobile-block">${s.is_active ? 'En uso' : 'Por confirmar'}</div></td>
        <td class="cell-time">${s.start_time}</td>
        <td class="cell-time">${s.end_time}${s.end_time <= s.start_time ? '<div class="cell-note">Día siguiente</div>' : ''}</td>
        <td class="hide-mobile">${Math.floor(s.minutes / 60)} h${s.minutes % 60 ? ` ${s.minutes % 60} min` : ''}</td>
        <td class="hide-mobile"><span class="badge badge-${s.is_active ? 'green' : 'gray'}">${s.is_active ? 'En uso' : 'Por confirmar'}</span></td>
        ${canEdit ? `<td class="cell-actions">${UI.rowActions(`ReferenceShiftsPage.openForm(${s.id})`, `ReferenceShiftsPage.remove(${s.id})`)}</td>` : ''}
      </tr>`).join('') || `<tr><td colspan="6">${UI.empty('No hay turnos de referencia', 'Crea los turnos habituales de la clínica.')}</td></tr>`;
  },

  openForm(id = null) {
    const s = this.shifts?.find(x => x.id === id);
    Modal.open(id ? 'Editar turno de referencia' : 'Nuevo turno de referencia', `
      <div class="field"><label for="fRefName">Nombre</label><input id="fRefName" maxlength="60" value="${UI.esc(s?.name)}" placeholder="Ej. Noche" /></div>
      <div class="form-row">
        <div class="field"><label for="fRefStart">Entrada</label><input id="fRefStart" type="time" value="${s?.start_time || '07:00'}" /></div>
        <div class="field"><label for="fRefEnd">Salida</label><input id="fRefEnd" type="time" value="${s?.end_time || '19:00'}" /><div class="field-hint">Si es anterior a la entrada, termina al día siguiente.</div></div>
      </div>
      <label class="choice"><input id="fRefActive" type="checkbox" ${s && !s.is_active ? '' : 'checked'} />
        <span>Usar este turno<small>Actívalo cuando Talento Humano confirme las horas.</small></span></label>`,
      `<button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
       <button class="btn btn-primary" onclick="ReferenceShiftsPage.save(${id})">Guardar</button>`);
  },

  async save(id) {
    const value = i => document.getElementById(i).value;
    const body = { name: value('fRefName').trim(), start_time: value('fRefStart'), end_time: value('fRefEnd'), is_active: document.getElementById('fRefActive').checked };
    const problem = !body.name ? 'Escribe el nombre del turno' : !body.start_time || !body.end_time ? 'Completa la entrada y la salida' : '';
    if (problem) { Toast.show(problem, 'warning'); return; }
    try {
      if (id) await API.put(`/api/schedules/reference-shifts/${id}`, body);
      else await API.post('/api/schedules/reference-shifts', body);
      Modal.close();
      Toast.show('Turno guardado', 'success');
      SchedulesScreen.reload();
    } catch (e) {
      Toast.show(e.message, 'error');
    }
  },

  remove(id) {
    const s = this.shifts.find(x => x.id === id);
    Modal.confirm('¿Eliminar turno de referencia?', `Se eliminará <strong>${UI.esc(s.name)}</strong>. Las horas trabajadas no cambian.`, async () => {
      try {
        await API.delete(`/api/schedules/reference-shifts/${id}`);
        Toast.show('Turno eliminado', 'success');
        SchedulesScreen.reload();
      } catch (e) {
        Toast.show(e.message, 'error');
      }
    });
  },
};
