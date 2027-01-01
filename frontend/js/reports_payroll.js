/* reports_payroll.js — Resumen para nómina: horas de cada empleado en el período. No calcula dinero */

const ReportsPayroll = {
  page: 1, rows: [],

  async render(content) {
    content.innerHTML = `
      <div class="filter-bar">
        <div class="field wide"><label for="pySearch">Empleado</label><input type="text" id="pySearch" placeholder="Nombre o código"></div>
        ${UI.filterSheet(`
        ${UI.rangeField('pyDates', 'lastMonth')}
        <div class="field"><label for="pyDepartment">Departamento</label><select id="pyDepartment"><option value="">Todos</option></select></div>
        <div class="field"><label for="pyState">Mostrar</label><select id="pyState"><option value="">Todos los empleados</option><option value="review">Con jornadas por revisar</option><option value="ready">Completos</option></select></div>`, 'ReportsPayroll.clearFilters()')}
        <div class="filter-actions hide-mobile"><button class="btn btn-secondary" data-clear hidden onclick="ReportsPayroll.clearFilters()">Limpiar</button></div>
        <div class="filter-end"><button class="btn btn-primary" id="pyExport">${Icons.download()} Descargar Excel</button></div>
      </div>
      <div id="pyTotals" aria-live="polite"><div class="skeleton sk-kpi"></div></div>
      <div class="table-card">
        <div class="table-wrap"><table class="table-auto">
          <thead><tr><th>Empleado</th><th class="num hide-mobile">Jornadas</th><th class="num hide-mobile">Día</th><th class="num hide-mobile">Noche</th><th class="num hide-mobile">Dom. o festivo, día</th><th class="num hide-mobile">Dom. o festivo, noche</th>
            <th class="num">Total</th><th class="num hide-mobile" id="pyOver">Más de 42 h</th><th class="num">Por revisar</th></tr></thead>
          <tbody id="pyTable">${UI.skeletonRows(8, 9)}</tbody>
        </table></div>
        <div class="pagination" id="pyPag"></div>
      </div>
      <p class="cell-muted door-foot" id="pyFoot"></p>`;
    let timer;
    document.getElementById('pySearch').addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => this.load(), 300); });
    UI.initRange('pyDates', 'lastMonth', () => this.load(), { maxDate: 'today' });
    document.getElementById('pyDepartment').addEventListener('change', () => this.load());
    document.getElementById('pyState').addEventListener('change', () => { UI.syncFilters(); this.go(1); });
    document.getElementById('pyExport').onclick = async e => {
      const button = e.currentTarget, { from, to } = UI.range('pyDates');
      button.classList.add('btn-loading');
      try { await UI.download(`/api/reports/payroll/excel?${this.params()}`, `nomina_${from}_a_${to}.xlsx`); } catch (err) { Toast.show(UI.esc(err.message), 'error'); }
      button.classList.remove('btn-loading');
    };
    API.get('/api/employees/departments', true).then(list => document.getElementById('pyDepartment')?.insertAdjacentHTML('beforeend', UI.options(list || []))).catch(console.warn);
    await this.load();
  },

  clearFilters() {
    for (const id of ['pySearch', 'pyDepartment', 'pyState']) document.getElementById(id).value = '';
    UI.setRange('pyDates', 'lastMonth');
    this.load();
  },

  params() {
    const { from, to } = UI.range('pyDates'), value = id => document.getElementById(id).value.trim();
    return new URLSearchParams(Object.entries({ date_from: from, date_to: to, search: value('pySearch'), department_id: value('pyDepartment') }).filter(([, v]) => v));
  },

  async load() {
    if (!document.getElementById('pyTable')) return;
    UI.syncFilters();
    const request = this.request = (this.request || 0) + 1;
    try {
      const data = await API.get(`/api/reports/payroll?${this.params()}`);
      if (!data || request !== this.request || !document.getElementById('pyTable')) return;
      this.rows = data.items;
      const sum = (...keys) => this.rows.reduce((t, r) => t + keys.reduce((n, k) => n + r[k], 0), 0), pending = this.rows.filter(r => r.review).length, rules = data.rules;
      const stat = (label, value, sub) => `<div class="stat"><span class="stat-label">${label}</span><span class="stat-value">${value}</span><span class="stat-sub">${sub}</span></div>`;
      const hours = minutes => `${Math.floor(minutes / 60).toLocaleString('es-CO')} h`;
      document.getElementById('pyTotals').innerHTML = `
        <div class="stat-grid compact">
          ${stat('Total de horas', hours(sum('total')), `${this.rows.length.toLocaleString('es-CO')} empleados`)}
          ${stat('De noche', hours(sum('night', 'holiday_night')), `de ${rules.night_start} a ${rules.night_end}`)}
          ${stat('En domingo o festivo', hours(sum('holiday_day', 'holiday_night')), 'de día y de noche')}
          ${stat('Jornadas por revisar', sum('review').toLocaleString('es-CO'), 'sin horas completas')}
        </div>
        ${pending ? `<div class="notice"><strong>${pending.toLocaleString('es-CO')} de ${this.rows.length.toLocaleString('es-CO')} empleados tienen horas incompletas.</strong> Corrige sus jornadas antes de liquidar: toca el número de la columna «Por revisar».</div>` : '<div style="height:14px"></div>'}`;
      document.getElementById('pyOver').textContent = `Más de ${rules.weekly_hours} h`;
      document.getElementById('pyFoot').textContent = `Son horas marcadas, no dinero ni horas extra autorizadas. Cada jornada cuenta completa en el día en que empieza. «Más de ${rules.weekly_hours} h» suma cada semana de lunes a domingo, en el período en que termina. El Excel trae además cada jornada con su entrada y su salida.`;
      this.go(1);
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  go(page) {
    const self = ReportsPayroll, state = document.getElementById('pyState').value, size = 50, { from, to } = UI.range('pyDates'), canReview = Auth.canManageAttendance() || Auth.canExportReports();
    const rows = self.rows.filter(r => !state || (state === 'review' ? r.review : r.state === 'Completo'));
    self.page = page;
    document.getElementById('pyTable').innerHTML = rows.slice((page - 1) * size, page * size).map(r => {
      const cell = key => `<td class="num hide-mobile">${r[key] ? UI.time(r[key]) : '<span class="cell-muted">—</span>'}</td>`;
      const extra = [[r.night + r.holiday_night, 'de noche'], [r.holiday_day + r.holiday_night, 'en dom. o festivo']].filter(([n]) => n).map(([n, text]) => `${UI.time(n)} ${text}`).join(' · ');
      return `<tr>
        <td><strong>${UI.esc(UI.name(r.employee_name))}</strong><div class="cell-note">${UI.esc(r.employee_code)}${r.department ? ` · ${UI.esc(r.department)}` : ''}</div>${extra ? `<div class="cell-note only-mobile-block">${extra}</div>` : ''}</td>
        <td class="num hide-mobile">${r.shifts}</td>${cell('day')}${cell('night')}${cell('holiday_day')}${cell('holiday_night')}
        <td class="num"><strong>${UI.time(r.total)}</strong>${r.open ? '<div class="cell-note">En curso</div>' : ''}</td>${cell('over')}
        <td class="num">${r.review ? `<button type="button" class="badge badge-yellow" ${canReview ? '' : 'disabled'} onclick="ReviewPage.openFor(${UI.arg(r.employee_code)}, '${from}', '${to}')" aria-label="Revisar ${r.review} ${r.review === 1 ? 'jornada' : 'jornadas'} de ${UI.esc(UI.name(r.employee_name))}">${r.review}</button>` : '<span class="cell-muted">—</span>'}</td>
      </tr>`;
    }).join('') || `<tr><td colspan="9">${UI.empty('Sin empleados', 'Prueba con otras fechas o borra los filtros.')}</td></tr>`;
    const pages = Math.max(1, Math.ceil(rows.length / size));
    document.getElementById('pyPag').innerHTML = pages > 1 ? UI.pagination({ page, pages, total: rows.length }, 'ReportsPayroll.go') : '';
  },
};
