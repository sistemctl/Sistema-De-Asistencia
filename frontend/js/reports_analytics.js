/* reports_analytics.js — Analytics sub-module (KPIs, Charts, Comparative Table, Metric Details) */

const ReportsAnalytics = {
  lineChart: null,
  trend: null,

  // Carga KPIs y Gráficos Sincronizados
  // Lo elegido en los filtros de «Resumen»
  query(extra = {}) {
    const { date_from, date_to } = ReportsPage.getDates('anDateRange');
    const value = id => document.getElementById(id)?.value || '';
    const person = value('anFilterEntity') && value('anFilterEntityInput').match(/\(([^)]+)\)/)?.[1];
    const all = { ...extra, date_from, date_to, search: person, department_id: value('anFilterDepartment'), position_id: value('anFilterPosition'), schedule_id: value('anFilterSchedule') };
    return new URLSearchParams(Object.entries(all).filter(([, v]) => v));
  },

  async loadBest() {
    const card = document.getElementById('anBestCard');
    card.hidden = !!document.getElementById('anFilterEntity')?.value; // con una sola persona no hay a quién comparar
    if (card.hidden) return;
    const request = this._best = {};
    try {
      const data = await API.get(`/api/reports/analytics/details?${this.query({ type: 'punctuality' })}`);
      const body = document.getElementById('anBest');
      if (!body || request !== this._best) return;
      // A igual porcentaje, primero quien asistió más días
      const best = (data || []).filter(e => !isNaN(parseFloat(e.rate))).sort((a, b) => parseFloat(b.rate) - parseFloat(a.rate) || b.ontime_entries - a.ontime_entries);
      body.innerHTML = best.length ? best.slice(0, 3).map((emp, i) => `
        <div class="person-row">
          <span class="best-rank ${i === 0 ? 'first' : ''}">${i + 1}</span>
          <div class="grow">
            <div class="person-name">${UI.esc(UI.name(emp.full_name))}</div>
            <div class="person-meta">${UI.esc(emp.department)}</div>
          </div>
          <div class="person-end">${UI.percent(emp.rate)}<div class="person-meta">${emp.ontime_entries} de ${emp.total_entries} a tiempo</div></div>
        </div>`).join('') : UI.empty('Aún no hay datos suficientes');
    } catch (e) {
      console.error('Error cargando puntualidad:', e);
      const body = document.getElementById('anBest');
      if (body) body.innerHTML = UI.empty('No se pudo cargar la puntualidad');
    }
  },

  async loadAnalytics() {
    try {
      const request = this._request = {}, asked = this.query();
      const current = () => request === this._request && document.getElementById('anTasaAsistencia'); // no cambió de filtros ni de pantalla
      UI.need('chart').catch(() => {}); // se descarga mientras llegan los datos
      const best = this.loadBest(); // a la vez: el servidor hace un solo cálculo para todo
      const data = await API.get(`/api/reports/analytics?${this.query({ compare: 'false' })}`);
      if (!data || !current()) return;

      this.paintTrends({});
      // Actualizar valores de los KPIs en la UI
      document.getElementById('anTasaAsistencia').textContent = UI.percent(data.kpis.punctuality_rate);
      document.getElementById('anTotalTardanzas').textContent = Number(data.kpis.total_lates).toLocaleString('es');
      document.getElementById('anDiaCritico').textContent = data.kpis.critical_day;
      document.getElementById('anTasaAusencia').textContent = UI.percent(data.kpis.absence_rate);
      document.getElementById('anHorasTrabajadas').textContent = `${Math.round(parseFloat(data.kpis.hours_worked)).toLocaleString('es')} h`;
      document.getElementById('anSalidasTempranas').textContent = data.kpis.early_exits;
      document.getElementById('anDistribution').innerHTML = UI.shareBar([
        { label: 'A tiempo', value: data.distribution.ontime, color: 'ontime', onclick: "ReportsPage.showMetricDetails('punctuality')" },
        { label: 'Tardanza', value: data.distribution.late, color: 'late', onclick: "ReportsPage.showMetricDetails('lates')" },
        { label: 'Ausente', value: data.distribution.absent, color: 'absent', onclick: "ReportsPage.showMetricDetails('absences')" },
        { label: 'Sin marcación', value: data.distribution.unmarked, color: 'unmarked', hint: 'Sin hora fija de entrada' },
        { label: 'Vacaciones y permisos', value: data.distribution.leaves, color: 'leave' },
      ]);

      this.trend = data.trend;
      // La comparación exige calcular también el período anterior: llega después y no retrasa las cifras
      const compared = API.get(`/api/reports/analytics?${asked}`).then(all => all && current() && this.paintTrends(all.kpis)).catch(console.error);
      await Promise.all([this.drawTrend(), best, compared]);
    } catch(e) {
      console.error(e);
      Toast.show('No se pudieron cargar las analíticas', 'error');
    }
  },

  /* El cambio frente al período anterior. Vacío: todavía viene en camino */
  paintTrends(kpis) {
    this.updateTrendBadge('anTasaAsistenciaTrend', kpis.punctuality_rate_trend, false, ' pts');
    this.updateTrendBadge('anTotalTardanzasTrend', kpis.total_lates_trend, true);
    this.updateTrendBadge('anTasaAusenciaTrend', kpis.absence_rate_trend, true, ' pts');
    this.updateTrendBadge('anHorasTrabajadasTrend', kpis.hours_worked_trend, false);
    this.updateTrendBadge('anSalidasTempranasTrend', kpis.early_exits_trend, true);
  },

  trendConfig() {
    const line = (label, data, color) => ({
      label, data, borderColor: UI.color(`--chart-${color}`), backgroundColor: UI.color(`--chart-${color}`),
      borderWidth: 2, tension: 0, pointRadius: 0, pointHoverRadius: 5, pointHoverBorderWidth: 2, pointHoverBorderColor: UI.color('--surface-1'),
    });
    return {
      type: 'line',
      data: { labels: this.trend.labels, datasets: [line('A tiempo', this.trend.present, 'ontime'), line('Tardanza', this.trend.late, 'late')] },
      options: UI.chartOptions({ onClick: (e, active) => { if (active?.length) this.showDayDetails(this.trend.labels[active[0].index]); } }),
    };
  },

  async drawTrend() {
    if (!this.trend || !document.getElementById('anLineChart')) return;
    await UI.need('chart');
    const canvas = document.getElementById('anLineChart');
    if (!canvas || !this.trend) return;
    this.lineChart?.destroy();
    this.lineChart = new Chart(canvas, this.trendConfig());
    canvas.style.cursor = 'pointer';
  },

  async openTrendFullscreen() {
    if (!this.trend) return;
    await UI.need('chart');
    Modal.open('Entradas por día', '<div class="chart-container" style="height:min(60vh, 520px)"><canvas id="fullscreenChartCanvas"></canvas></div>',
      '<button class="btn btn-secondary" onclick="Modal.close()">Cerrar</button>');
    document.getElementById('modalBox').style.maxWidth = '1100px';
    new Chart(document.getElementById('fullscreenChartCanvas'), this.trendConfig());
  },

  async loadComparativeAnalytics() {
    const container = document.getElementById('repAnalyticsTableContainer');
    if (!container) return;

    const getEntityHeader = () => {
      if (ReportsPage.currentTab === 'general') return 'Empleado';
      if (ReportsPage.currentTab === 'departments') return 'Departamento';
      if (ReportsPage.currentTab === 'positions') return 'Cargo';
      if (ReportsPage.currentTab === 'schedules') return 'Horario';
      return 'Nombre';
    };

    container.innerHTML = `
      <div class="table-card">
        <div class="panel-head" style="margin:0; padding:16px 20px">
          <div>
            <h3 class="panel-title">Comparación por ${getEntityHeader().toLowerCase()}</h3>
            <div class="panel-sub">En las fechas elegidas</div>
          </div>
        </div>
        <div class="table-wrap table-scroll">
          <table class="table-auto day-list">
            <thead><tr>
              <th>${getEntityHeader()}</th>
              <th class="num">Puntualidad</th>
              <th class="num">Tardanzas</th>
              <th class="num">Entrada promedio</th>
              <th>Día con más tardanzas</th>
            </tr></thead>
            <tbody>${UI.skeletonRows(5, 5)}</tbody>
          </table>
        </div>
      </div>
    `;

    const request = this._table = {};
    const { date_from, date_to } = ReportsPage.getDates('anDateRange');

    try {
      const deptId = document.getElementById('anFilterDepartment')?.value;
      const posId = document.getElementById('anFilterPosition')?.value;
      const schedId = document.getElementById('anFilterSchedule')?.value;
      const filterVal = document.getElementById('anFilterEntity')?.value || '';
      
      const params = new URLSearchParams();
      params.set('entity_type', ReportsPage.currentTab || 'general');
      if (date_from) params.set('date_from', date_from);
      if (date_to) params.set('date_to', date_to);
      if (deptId) params.set('department_id', deptId);
      if (posId) params.set('position_id', posId);
      if (schedId) params.set('schedule_id', schedId);
      
      if (filterVal) {
        const text = document.getElementById('anFilterEntityInput')?.value || '';
        const match = text.match(/\(([^)]+)\)/);
        if (match && match[1]) {
          params.set('search', match[1]);
        }
      }

      const results = await API.get(`/api/reports/analytics/batch?${params}`) || [];
      if (request !== this._table || !container.isConnected) return; // cambió de filtros o de pantalla

      if (!results.length) {
        container.querySelector('tbody').innerHTML = `<tr><td colspan="5">${UI.empty('No hay datos para estos filtros')}</td></tr>`;
        return;
      }

      const tbody = container.querySelector('tbody');
      tbody.innerHTML = results.map(r => {
        const rate = parseFloat(r.punctuality);
        return `
          <tr>
            <td><span class="cell-strong">${UI.esc(r.code ? UI.name(r.name) : r.name)}</span> ${r.code ? `<code class="cell-muted">${UI.esc(r.code)}</code>` : ''}</td>
            <td class="num day-status"><span class="badge badge-${isNaN(rate) ? 'gray' : rate >= 90 ? 'green' : rate >= 70 ? 'yellow' : 'red'}">${UI.percent(r.punctuality)}</span></td>
            <td class="num day-time day-in" data-label="Tardanzas">${r.lates}</td>
            <td class="num day-time" data-label="Entrada">${r.avg_entry === '--:--' ? '<span class="cell-muted">—</span>' : r.avg_entry}</td>
            <td class="day-time wide" data-label="Más tardanzas">${r.critical === 'Ninguno' ? '<span class="cell-muted">—</span>' : UI.esc(r.critical)}</td>
          </tr>`;
      }).join('');
    } catch (e) {
      console.error('Error al generar la tabla comparativa', e);
      if (request !== this._table) return;
      container.querySelector('tbody').innerHTML = `<tr><td colspan="5">${UI.empty('No se pudo cargar la comparación', 'Inténtalo de nuevo en un momento.')}</td></tr>`;
    }
  },

  // Columnas de las ventanas de detalle
  columns: {
    person: UI.personColumns(['Departamento', 'department']),
    rate: ['Puntualidad', r => {
      const n = parseFloat(r.rate);
      return isNaN(n) ? `<span class="cell-muted">${r.total_entries ? 'Sin hora fija' : 'Sin asistencias'}</span>` : `<span class="badge badge-${n >= 90 ? 'green' : n >= 75 ? 'yellow' : 'red'}">${UI.percent(r.rate)}</span>`;
    }, 'num'],
    delay: ['Retraso', r => `<span class="cell-note warning">${UI.esc(r.delay)}</span>`, 'num'],
  },

  async showMetricDetails(type) {
    const { person, rate, delay } = this.columns;
    const views = {
      punctuality: ['Puntualidad por empleado', [...person, ['Días', 'total_entries', 'num'], ['A tiempo', 'ontime_entries', 'num hide-mobile'], ['Tardanzas', 'late_entries', 'num'], rate]],
      lates: ['Tardanzas', [...person, ['Fecha', r => `<span class="nowrap">${UI.shortDate(r.date)}</span>`], ['Hora prevista', 'schedule_time', 'num hide-mobile'], ['Entrada', 'entry_time', 'num'], delay]],
      avg_entry: ['Hora promedio de entrada', [...person, ['Hora prevista', 'schedule_time', 'num hide-mobile'], ['Promedio', 'avg_entry', 'num']]],
      critical_day: ['Puntualidad por día de la semana', [['Día', 'day_name'], ['Días', 'total_entries', 'num'], ['A tiempo', 'ontime_entries', 'num hide-mobile'], ['Tardanzas', 'late_entries', 'num'], rate]],
      hours_worked: ['Horas trabajadas', [...person, ['Días', 'days_worked', 'num hide-mobile'], ['Total', r => UI.hours(r.total_hours), 'num'], ['Promedio diario', r => UI.hours(r.avg_daily_hours), 'num']]],
      early_exits: ['Salidas anticipadas', [...person, ['Fecha', r => `<span class="nowrap">${UI.shortDate(r.date)}</span>`], ['Hora prevista', 'schedule_time', 'num hide-mobile'], ['Salida', 'exit_time', 'num']]],
      absences: ['Ausencias', [...person, ['Fecha', r => `<span class="nowrap">${UI.shortDate(r.date)}</span>`], ['Detalle', 'detail']]],
    };

    try {
      const data = await API.get(`/api/reports/analytics/details?${this.query({ type })}`);

      UI.openTable(views[type][0], views[type][1], data);
    } catch(err) {
      Toast.show('No se pudo cargar el detalle: ' + err.message, 'error');
    }
  },

  // Cambio frente al período anterior: verde si mejora, rojo si empeora
  updateTrendBadge(elementId, trend, lowerIsBetter = false, unit = '') {
    const el = document.getElementById(elementId);
    if (!el) return;
    // Sin definir: viene en camino y se guarda su espacio, para que la pantalla no salte al llegar
    const waiting = trend === undefined;
    el.style.visibility = waiting ? 'hidden' : '';
    el.style.display = trend === null ? 'none' : '';
    el.textContent = waiting ? `+00,0${unit}` : `${trend > 0 ? '+' : ''}${Number(trend || 0).toLocaleString('es')}${unit}`;
    el.className = `trend-badge ${!trend ? 'trend-neutral' : (trend > 0) !== lowerIsBetter ? 'trend-up' : 'trend-down'}`;
  },

  async showDayDetails(dateLabel) {
    // La etiqueta es "dd/mm"; el año sale del rango (que puede cruzar de diciembre a enero)
    const { date_from } = ReportsPage.getDates('anDateRange');
    const [fromYear, fromMonth] = (date_from || UI.isoDate()).split('-');
    const [day, month] = dateLabel.split('/');
    const targetDate = `${month < fromMonth ? Number(fromYear) + 1 : fromYear}-${month}-${day}`;
    try {
      const data = await API.get(`/api/reports/analytics/details?type=lates&date_from=${targetDate}&date_to=${targetDate}`);
      const { person, delay } = this.columns;
      UI.openTable(`Tardanzas del ${dateLabel}`, [...person, ['Hora prevista', 'schedule_time', 'num hide-mobile'], ['Entrada', 'entry_time', 'num'], delay], data);
    } catch (err) {
      Toast.show('No se pudo cargar el detalle del día: ' + err.message, 'error');
    }
  }
};

window.addEventListener('themechange', () => ReportsAnalytics.drawTrend());
