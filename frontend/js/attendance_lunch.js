/* attendance_lunch.js — Control del almuerzo: a qué hora regresó cada empleado de jornada partida y quién no marcó el regreso */

const LunchPage = {
  page: 1, by: 'day', items: [],
  colors: { ontime: 'green', late: 'red', missing: 'yellow', waiting: 'yellow', unclear: 'gray', open: 'blue', justified: 'purple' },

  async render(content) {
    Object.assign(this, { page: 1, by: 'day' });
    content.innerHTML = `
      <div class="filter-bar">
        <div class="field wide"><label for="luSearch">Empleado</label><input type="text" id="luSearch" placeholder="Nombre o código"></div>
        ${UI.filterSheet(`
        ${UI.rangeField('luDates', 'today')}
        <div class="field"><label for="luState">Mostrar</label><select id="luState"><option value="">Todos</option><option value="attention">Por atender</option>
          <option value="late">Con tardanza</option><option value="missing">No marcó el regreso</option><option value="waiting">Aún no marca el regreso</option><option value="unclear">Por aclarar</option><option value="ontime">A tiempo</option></select></div>
        <div class="field"><label for="luDepartment">Departamento</label><select id="luDepartment"><option value="">Todos</option></select></div>`, 'LunchPage.clearFilters()')}
        <div class="filter-actions hide-mobile"><button class="btn btn-secondary" data-clear hidden onclick="LunchPage.clearFilters()">Limpiar</button></div>
        <div class="filter-end"><button class="btn btn-secondary" id="luExport">${Icons.download()} Descargar Excel</button></div>
      </div>
      <div id="luTotals" aria-live="polite"><div class="skeleton sk-kpi"></div></div>
      <div class="lunch-view"><div class="segmented" role="group" aria-label="Vista">
        <button type="button" data-by="day" aria-pressed="true" onclick="LunchPage.setView('day')">Por día</button>
        <button type="button" data-by="employee" aria-pressed="false" onclick="LunchPage.setView('employee')">Por empleado</button>
      </div></div>
      <div class="table-card">
        <div class="table-wrap"><table class="table-auto line-list">
          <thead id="luHead"></thead>
          <tbody id="luTable">${UI.skeletonRows(8, 6)}</tbody>
        </table></div>
        <div class="pagination" id="luPag"></div>
      </div>
      <p class="cell-muted door-foot">Incluye a los empleados con horario de jornada partida, en los días en que marcaron. Que falte la marcación del regreso no prueba una tardanza: confirma con el empleado antes de registrarla.</p>`;
    let timer;
    const reload = () => this.go(1);
    document.getElementById('luSearch').addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(reload, 300); });
    UI.initRange('luDates', 'today', reload, { maxDate: 'today' });
    ['luState', 'luDepartment'].forEach(id => document.getElementById(id).addEventListener('change', reload));
    document.getElementById('luExport').onclick = async e => {
      const button = e.currentTarget, { from, to } = UI.range('luDates');
      button.classList.add('btn-loading');
      try { await UI.download(`/api/attendance/lunch/excel?${this.params()}`, `almuerzo_${from}_a_${to}.xlsx`); } catch (err) { Toast.show(UI.esc(err.message), 'error'); }
      button.classList.remove('btn-loading');
    };
    API.get('/api/employees/departments', true).then(list => document.getElementById('luDepartment')?.insertAdjacentHTML('beforeend', UI.options(list || []))).catch(console.warn);
    // Hoy cambia solo: cada minuto se vuelve a consultar mientras la pestaña está a la vista
    clearInterval(this.clockTimer);
    this.clockTimer = setInterval(() => {
      if (!document.getElementById('luTable')) return clearInterval(this.clockTimer);
      if (!document.hidden && !document.querySelector('.modal-overlay.active') && UI.range('luDates').to === UI.isoDate()) this.load();
    }, 60000);
    await this.load();
  },

  clearFilters() {
    for (const id of ['luSearch', 'luState', 'luDepartment']) document.getElementById(id).value = '';
    UI.setRange('luDates', this.by === 'day' ? 'today' : 'last30');
    this.go(1);
  },

  go(page) { LunchPage.page = page; return LunchPage.load(); },

  // Por empleado tiene sentido en un período: si estaba en «Hoy» pasa a los últimos 30 días
  setView(by) {
    this.by = by;
    if (by === 'employee' && document.getElementById('luDatesPreset').value === 'today') UI.setRange('luDates', 'last30');
    this.go(1);
  },

  openEmployee(i) {
    document.getElementById('luSearch').value = this.items[i].employee_code;
    this.setView('day');
  },

  params(extra = {}) {
    const { from, to } = UI.range('luDates'), value = id => document.getElementById(id).value.trim();
    return new URLSearchParams(Object.entries({ date_from: from, date_to: to, search: value('luSearch'), department_id: value('luDepartment'), ...extra }).filter(([, v]) => v));
  },

  late: minutes => minutes < 60 ? `${minutes} min` : UI.time(minutes),

  person: r => `<strong>${UI.esc(UI.name(r.employee_name))}</strong><div class="cell-note">${UI.esc(r.employee_code)}${r.department && r.department !== '-' ? ` · ${UI.esc(r.department)}` : ''}</div>`,

  dayRow(r, i) {
    const time = iso => iso ? `<span class="cell-time">${iso.slice(11, 16)}</span>` : '<span class="cell-muted">—</span>';
    const pending = ['missing', 'waiting', 'unclear'].includes(r.state);
    return `<tr>
      <td>${this.person(r)}</td>
      <td class="cell-date">${UI.shortDate(r.date)}</td>
      <td><span class="only-mobile cell-muted">Salida </span>${time(r.out)}<span class="cell-muted" aria-label="a"> → </span><span class="only-mobile cell-muted">Regreso </span>${r.back ? time(r.back) : '<span class="mark-missing">sin marcación</span>'}<div class="cell-note">Debe regresar a las ${UI.esc(r.due)}</div></td>
      <td><span class="badge badge-${this.colors[r.state]}">${UI.esc(r.label)}</span>${r.late ? ` <strong>${this.late(r.late)}</strong>` : ''}${r.note ? `<div class="cell-note">${UI.esc(r.note)}</div>` : ''}</td>
      <td class="cell-actions review-actions">${!pending ? '' : Auth.fixes(r.employee_id) ? `<button class="btn btn-secondary btn-sm" onclick="LunchPage.fix(${i})">Registrar marcación</button>`
        : Auth.asks(r.employee_id) ? `<button class="btn btn-secondary btn-sm" onclick="askCorrection({ kind: 'mark', employee_id: ${r.employee_id}, name: ${UI.arg(r.employee_name)}, date: '${r.date}', type: '${r.out ? 'entry' : 'exit'}' })">Pedir corrección</button>` : ''}</td>
    </tr>`;
  },

  employeeRow(r, i) {
    const cell = (n, color) => `<td class="num hide-mobile">${n ? color ? `<span class="badge badge-${color}">${n}</span>` : n : '<span class="cell-muted">—</span>'}</td>`;
    const short = [[r.late, 'con tardanza'], [r.missing, 'sin marcación del regreso'], [r.unclear, 'por aclarar']].filter(([n]) => n).map(([n, text]) => `${n} ${text}`).join(' · ');
    return `<tr>
      <td>${this.person(r)}<div class="cell-note only-mobile-block">${r.days} ${r.days === 1 ? 'día' : 'días'}${short ? ` · ${short}` : ''}${r.late_minutes ? ` · ${this.late(r.late_minutes)} de tardanza` : ''}</div></td>
      ${cell(r.days)}${cell(r.ontime)}${cell(r.late, 'red')}
      <td class="num hide-mobile">${r.late_minutes ? this.late(r.late_minutes) : '<span class="cell-muted">—</span>'}</td>
      ${cell(r.missing, 'yellow')}${cell(r.unclear)}
      <td class="cell-actions review-actions"><button class="btn btn-secondary btn-sm" onclick="LunchPage.openEmployee(${i})">Ver días</button></td>
    </tr>`;
  },

  async load() {
    if (!document.getElementById('luTable')) return;
    UI.syncFilters();
    const request = this.request = (this.request || 0) + 1, day = this.by === 'day';
    try {
      const data = await API.get(`/api/attendance/lunch?${this.params({ state: document.getElementById('luState').value, by: this.by, page: this.page })}`), body = document.getElementById('luTable');
      if (!body || !data || request !== this.request) return;
      if (!data.items.length && this.page > 1) return this.go(this.page - 1);
      this.items = data.items;
      const t = data.totals, stat = (label, n, sub) => `<div class="stat"><span class="stat-label">${label}</span><span class="stat-value">${n.toLocaleString('es-CO')}</span><span class="stat-sub">${sub}</span></div>`;
      document.getElementById('luTotals').innerHTML = `<div class="stat-grid compact">
        ${stat('Regresaron a tiempo', t.ontime, 'en las fechas elegidas')}
        ${stat('Con tardanza', t.late, 'después de la hora de su horario')}
        ${stat('No marcaron el regreso', t.missing, t.waiting ? `y ${t.waiting} aún no ${t.waiting === 1 ? 'marca' : 'marcan'} hoy` : 'falta la marcación')}
        ${stat('Por aclarar', t.unclear, 'las marcaciones no lo dejan claro')}</div>`;
      document.querySelectorAll('.lunch-view [data-by]').forEach(b => b.setAttribute('aria-pressed', b.dataset.by === this.by));
      document.getElementById('luHead').innerHTML = day ? '<tr><th>Empleado</th><th>Fecha</th><th>Salida y regreso</th><th>Estado</th><th class="cell-actions"><span class="sr-only">Acciones</span></th></tr>'
        : '<tr><th>Empleado</th><th class="num">Días</th><th class="num">A tiempo</th><th class="num">Con tardanza</th><th class="num">Tiempo de tardanza</th><th class="num">No marcó el regreso</th><th class="num">Por aclarar</th><th class="cell-actions"><span class="sr-only">Acciones</span></th></tr>';
      body.innerHTML = data.items.map((r, i) => day ? this.dayRow(r, i) : this.employeeRow(r, i)).join('')
        || `<tr><td colspan="${day ? 5 : 8}">${UI.empty('Sin almuerzos para mostrar', UI.range('luDates').from === UI.isoDate() ? 'Hoy todavía no hay salidas a almuerzo. Elige otras fechas para ver días anteriores.' : 'Prueba con otras fechas o borra los filtros.')}</td></tr>`;
      document.getElementById('luPag').innerHTML = data.pages > 1 ? UI.pagination(data, 'LunchPage.go') : '';
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  // El mismo formulario de «Jornadas por revisar»
  fix(i) {
    const r = this.items[i], missing = [{ type: 'entry', label: 'el regreso de almuerzo' }];
    if (!r.out) missing.push({ type: 'exit', label: 'la salida a almuerzo' });
    ReviewPage.fix(i, { ...r, flexible: false, missing, text: r.note || r.label, hint: `Debe regresar a las ${r.due}` }, () => this.load());
  },
};
