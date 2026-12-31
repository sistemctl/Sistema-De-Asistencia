/* dashboard.js — Dashboard page */

const DashboardPage = {
  chart: null,
  weekly: null,
  selectedDate: null,

  isToday() { return this.selectedDate === UI.isoDate(); },

  async render() {
    this.selectedDate = UI.isoDate();
    this.weekly = null;

    document.getElementById('pageContent').innerHTML = `
      <div class="dash-page">
        <header class="dash-head">
          <div>
            <h2 id="welcomeGreeting">${this.greeting()}</h2>
            <p id="statusDate">Resumen de hoy</p>
          </div>
          <div class="dash-date">
            <button id="dashGoToday" class="btn btn-secondary" style="display:none">Volver a hoy</button>
            <input id="dashDatePicker" class="form-control" aria-label="Ver los datos de otra fecha" readonly />
          </div>
        </header>

        <div class="stat-grid" id="kpiGrid">
          ${Array(5).fill('<div class="stat"><div class="skeleton sk-text w-50"></div><div class="skeleton sk-kpi"></div></div>').join('')}
        </div>

        <section class="dash-row">
          <article class="card">
            <div class="panel-head"><h3 class="panel-title">Estado del día</h3></div>
            <div id="statusBody"><div class="skeleton sk-kpi"></div></div>
          </article>
          <article class="card">
            <div class="panel-head">
              <div>
                <h3 class="panel-title">Asistencia de la semana</h3>
                <div class="panel-sub">Empleados por día, últimos 7 días</div>
              </div>
            </div>
            <div class="chart-container"><canvas id="weeklyChart" role="img" aria-label="Asistencia de los últimos 7 días"></canvas></div>
          </article>
        </section>

        <section class="dash-row reverse">
          <article class="card">
            <div class="panel-head">
              <div>
                <h3 class="panel-title">Últimas marcaciones</h3>
                <div class="panel-sub">Se actualiza cuando alguien marca en el lector</div>
              </div>
            </div>
            <div class="person-list" id="liveFeedBody"><div class="skeleton sk-kpi"></div></div>
          </article>
          <article class="card">
            <div class="panel-head">
              <div>
                <h3 class="panel-title">Mejor puntualidad</h3>
                <div class="panel-sub">Los tres primeros de los últimos 30 días</div>
              </div>
            </div>
            <div class="person-list" id="leaderboardBody"><div class="skeleton sk-kpi"></div></div>
          </article>
        </section>
      </div>`;

    if (window.flatpickr) {
      flatpickr('#dashDatePicker', {
        locale: 'es',
        dateFormat: 'Y-m-d',
        altInput: true,
        altFormat: 'd M Y',
        maxDate: 'today',
        defaultDate: this.selectedDate,
        onChange: (dates, dateStr) => {
          this.selectedDate = dateStr;
          document.getElementById('dashGoToday').style.display = this.isToday() ? 'none' : '';
          this.reload();
        }
      });
    }
    document.getElementById('dashGoToday').addEventListener('click', () => {
      document.getElementById('dashDatePicker')._flatpickr?.setDate(UI.isoDate(), true);
    });

    this.initWebSocket();
    await this.reload();
  },

  greeting() {
    const user = Auth.user();
    const hour = new Date().getHours();
    const hello = hour >= 5 && hour < 12 ? 'Buenos días' : hour >= 12 && hour < 19 ? 'Buenas tardes' : 'Buenas noches';
    return `${hello}, ${UI.esc(user ? (user.full_name || user.username) : 'Usuario')}`;
  },

  async reload() {
    if (!document.getElementById('kpiGrid')) return; // el usuario ya está en otra pantalla
    await Promise.all([this.loadDay(), this.loadWeekly(), this.loadLeaderboard(), this.loadLiveFeed()]);
  },

  // ── Indicadores y estado del día ─────────────────────────────────────────────
  async loadDay() {
    try {
      const d = await API.get(`/api/dashboard/kpis${this.selectedDate ? `?date=${this.selectedDate}` : ''}`);
      const grid = document.getElementById('kpiGrid');
      if (!d || !grid) return;

      const date = d.target_date ? new Date(`${d.target_date}T12:00:00`) : new Date();
      const day = date.toLocaleDateString('es', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
      document.getElementById('statusDate').textContent = `${this.isToday() ? 'Resumen de hoy, ' : 'Resumen del '}${day}`;

      grid.innerHTML = `
        ${this.stat('Total empleados', d.total_employees, 'activos', 'total')}
        ${this.stat('Presentes', d.today_present, `${Number(d.attendance_rate).toLocaleString('es')} % del personal`, 'present', 'ontime')}
        ${this.stat('Ausentes', d.today_absent, 'sin marcaciones', 'absent', 'absent')}
        ${this.stat('Tardanzas', d.today_late, 'llegaron después de la hora', 'late', 'late')}
        ${this.stat('Vacaciones y permisos', d.today_leaves, 'con novedad registrada', 'leaves', 'leave')}`;

      const pending = d.today_unmarked_count;
      document.getElementById('statusBody').innerHTML = `
        <div class="dash-rate"><strong>${Math.round(d.attendance_rate)} %</strong><span>del personal ${this.isToday() ? 'ha marcado hoy' : 'asistió'}</span></div>
        ${UI.shareBar([
          { label: 'A tiempo', value: Math.max(d.today_present - d.today_late, 0), color: 'ontime', onclick: "DashboardPage.showKPIDetails('present')" },
          { label: 'Tarde', value: d.today_late, color: 'late', onclick: "DashboardPage.showKPIDetails('late')" },
          { label: 'Ausentes', value: d.today_absent, color: 'absent', onclick: "DashboardPage.showKPIDetails('absent')" },
        ])}
        ${this.isToday() && pending ? `<p class="dash-note">${pending} ${pending === 1 ? 'persona ya debía haber entrado y no ha marcado' : 'personas ya debían haber entrado y no han marcado'}.</p>` : ''}`;
    } catch (e) {
      console.error('Error cargando indicadores:', e);
      Toast.show('No se pudieron cargar los indicadores del día', 'error');
    }
  },

  stat(label, value, sub, type, color) {
    return `<button type="button" class="stat" onclick="DashboardPage.showKPIDetails('${type}')" title="Ver la lista">
      <span class="stat-label">${color ? `<span class="key-dot" style="background:var(--chart-${color})"></span>` : ''}${label}</span>
      <span class="stat-value">${value ?? '—'}</span>
      <span class="stat-sub">${sub}</span>
    </button>`;
  },

  async showKPIDetails(type) {
    const titles = {
      total: 'Empleados activos',
      present: 'Empleados presentes',
      absent: 'Empleados ausentes',
      late: 'Llegadas tarde',
      leaves: 'Vacaciones y permisos'
    };
    const extra = {
      present: [['Entrada', 'check_in', 'num']],
      late: [['Entrada', 'check_in', 'num'], ['Retraso', r => `<span class="cell-note warning">${UI.esc(r.delay)}</span>`, 'num']],
      leaves: [['Tipo', 'leave_type']],
    };
    try {
      const data = await API.get(`/api/dashboard/kpis/details?type=${type}${this.selectedDate ? `&date=${this.selectedDate}` : ''}`);
      UI.openTable(titles[type], [
        ['Nombre', r => `<span class="cell-strong">${UI.esc(r.full_name)}</span>`],
        ['Código', r => `<code>${UI.esc(r.employee_code)}</code>`],
        ['Departamento', 'department'],
        ['Cargo', 'position'],
        ...(extra[type] || []),
      ], data);
    } catch (err) {
      Toast.show('No se pudo cargar la lista: ' + err.message, 'error');
    }
  },

  // ── Semana ───────────────────────────────────────────────────────────────────
  async loadWeekly() {
    try {
      UI.need('chart').catch(() => {}); // se descarga mientras llegan los datos
      this.weekly = await API.get('/api/dashboard/weekly');
      await this.drawWeekly();
    } catch (e) { console.warn(e); }
  },

  async drawWeekly() {
    if (!this.weekly || !document.getElementById('weeklyChart')) return;
    await UI.need('chart');
    const canvas = document.getElementById('weeklyChart');
    const d = this.weekly;
    if (!canvas || !d) return;
    // El servidor envía "Mon 28/12"
    const days = { Mon: 'lun', Tue: 'mar', Wed: 'mié', Thu: 'jue', Fri: 'vie', Sat: 'sáb', Sun: 'dom' };
    const labels = d.labels.map(l => l.replace(/^\w{3}/, w => days[w] || w));
    const gap = UI.color('--surface-1');
    const series = (label, data, color, last) => ({
      label, data, backgroundColor: UI.color(`--chart-${color}`), maxBarThickness: 24,
      borderColor: gap, borderWidth: { top: last ? 0 : 2 }, borderSkipped: false,
      borderRadius: last ? { topLeft: 4, topRight: 4 } : 0,
    });
    this.chart?.destroy();
    this.chart = new Chart(canvas, {
      type: 'bar',
      data: {
        labels,
        datasets: [
          series('A tiempo', d.present.map((p, i) => Math.max(p - d.late[i], 0)), 'ontime'),
          series('Tarde', d.late, 'late'),
          series('Ausentes', d.absent, 'absent', true),
        ],
      },
      options: UI.chartOptions({ stacked: true }),
    });
  },

  // ── Puntualidad ──────────────────────────────────────────────────────────────
  async loadLeaderboard() {
    const body = document.getElementById('leaderboardBody');
    try {
      const data = await API.get('/api/reports/analytics/details?type=punctuality');
      if (!data?.length) {
        body.innerHTML = UI.empty('Aún no hay datos suficientes');
        return;
      }
      body.innerHTML = [...data].sort((a, b) => parseFloat(b.rate) - parseFloat(a.rate)).slice(0, 3).map((emp, i) => `
        <div class="person-row">
          <span class="dash-rank ${i === 0 ? 'first' : ''}">${i + 1}</span>
          <div class="grow">
            <div class="person-name">${UI.esc(emp.full_name)}</div>
            <div class="person-meta">${UI.esc(emp.department)}</div>
          </div>
          <div class="person-end">${UI.esc(emp.rate)}<div class="person-meta">${emp.ontime_entries} de ${emp.total_entries} a tiempo</div></div>
        </div>`).join('');
    } catch (e) {
      console.error('Error cargando puntualidad:', e);
      if (body) body.innerHTML = UI.empty('No se pudo cargar la puntualidad');
    }
  },

  // ── Marcaciones en vivo ──────────────────────────────────────────────────────
  liveRowHtml(rec, time) {
    const name = rec.employee_name || rec.full_name;
    const exit = rec.event_type === 'exit';
    const label = exit ? '<span class="badge badge-gray">Salida</span>'
      : rec.is_late ? '<span class="badge badge-yellow">Entrada tarde</span>'
      : '<span class="badge badge-green">Entrada</span>';
    return `
      <div class="person-row live-feed-row">
        ${UI.avatar(name, rec.photo_path)}
        <div class="grow">
          <div class="person-name">${UI.esc(name)}</div>
          <div class="person-meta">${UI.esc([rec.department || 'Sin departamento', rec.device_name].filter(Boolean).join(' · '))}</div>
        </div>
        ${label}
        <div class="person-end">${time}</div>
      </div>`;
  },

  async loadLiveFeed() {
    try {
      const data = await API.get('/api/dashboard/recent-events?limit=5');
      const body = document.getElementById('liveFeedBody');
      if (!body) return;
      body.innerHTML = data?.length
        ? data.map(rec => this.liveRowHtml(rec, new Date(rec.event_time).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }))).join('')
        : UI.empty('Aún no hay marcaciones');
    } catch (e) {
      console.error('Error cargando marcaciones recientes:', e);
      const body = document.getElementById('liveFeedBody');
      if (body) body.innerHTML = UI.empty(e.status === 403 ? 'Tu usuario no tiene permiso para ver quién marcó' : 'No se pudieron cargar las marcaciones');
    }
  },

  addLiveFeedRecord(rec) {
    const body = document.getElementById('liveFeedBody');
    if (!body) return;
    const rowId = `live-rec-${rec.employee_code}-${rec.timestamp}`;
    if (document.getElementById(rowId)) return;

    body.querySelector('.empty-state')?.remove();
    body.insertAdjacentHTML('afterbegin', this.liveRowHtml(rec, rec.timestamp));
    body.firstElementChild.id = rowId;
    body.firstElementChild.classList.add('dash-new');
    [...body.querySelectorAll('.live-feed-row')].slice(5).forEach(row => row.remove());
  },

  initWebSocket() {
    if (this.ws) return;
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    this.ws = new WebSocket(`${protocol}//${window.location.host}/ws`);

    this.ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        if (!document.getElementById('kpiGrid') || !this.isToday()) return;
        if (data.type === 'NEW_ATTENDANCE') this.reload();
        else if (data.type === 'NEW_ATTENDANCE_RECORD') this.addLiveFeedRecord(data);
      } catch (e) {
        console.error('WS error:', e);
      }
    };

    this.ws.onclose = () => {
      this.ws = null;
      setTimeout(() => this.initWebSocket(), 5000);
    };
  }
};

window.addEventListener('themechange', () => DashboardPage.drawWeekly());
