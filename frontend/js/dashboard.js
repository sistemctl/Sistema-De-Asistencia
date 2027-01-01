/* dashboard.js — Panel de inicio */

const DashboardPage = {
  chart: null,
  weekly: null,
  selectedDate: null,
  LIVE: 6,

  /* Los mismos grupos que calcula el servidor: [nombre, color, explicación] */
  groups: {
    ontime: ['A tiempo', 'ontime'],
    late: ['Tardanza', 'late'],
    absent: ['Ausentes', 'absent', 'Con turno y sin marcación'],
    unmarked: ['Sin marcación', 'unmarked', 'No tienen hora fija de entrada'],
    off: ['En descanso o con novedad', 'leave'],
    pending: ['Por llegar', 'pending', 'Turno sin iniciar'],
  },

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

        <section class="dash-cols">
          <div class="dash-col">
          <article class="card" style="order:1">
            <div class="panel-head"><h3 class="panel-title" id="dayTitle">Resumen de la jornada</h3></div>
            <div id="dayBody"><div class="skeleton sk-kpi"></div></div>
          </article>
          <article class="card" style="order:4" ${this.canSeePeople() ? '' : 'hidden'}>
            <div class="panel-head">
              <div>
                <h3 class="panel-title">Marcaciones en tiempo real</h3>
                <div class="panel-sub">Se actualiza con cada marcación</div>
              </div>
              <a class="btn btn-secondary btn-sm" href="${Route.href('attendance/recent')}">Ver todas</a>
            </div>
            <div class="person-list" id="liveFeedBody"><div class="skeleton sk-kpi"></div></div>
          </article>
          </div>
          <div class="dash-col">
          <article class="card" style="order:2">
            <div class="panel-head"><h3 class="panel-title">Pendientes</h3></div>
            <div id="attentionBody"><div class="skeleton sk-kpi"></div></div>
          </article>
          <article class="card" style="order:3" ${this.canSeePeople() ? '' : 'hidden'}>
            <div class="panel-head">
              <div>
                <h3 class="panel-title">Por departamento</h3>
                <div class="panel-sub">Ordenado por mayor número de ausencias</div>
              </div>
            </div>
            <div class="dash-areas" id="areasBody"><div class="skeleton sk-kpi"></div></div>
          </article>
          </div>
        </section>

        <article class="card">
          <div class="panel-head">
            <div>
              <h3 class="panel-title">Asistencia de la semana</h3>
              <div class="panel-sub">Empleados por día, últimos 7 días. No incluye descansos ni novedades</div>
            </div>
          </div>
          <div class="chart-container"><canvas id="weeklyChart" role="img" aria-label="Asistencia de los últimos 7 días"></canvas></div>
        </article>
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
    if (!document.getElementById('dayBody')) return; // el usuario ya está en otra pantalla
    await Promise.all([this.loadDay(), this.loadAttention(), this.loadWeekly(), this.loadLiveFeed()]);
  },

  // ── Cómo va el día y departamentos ───────────────────────────────────────────
  async loadDay() {
    const request = this._day = {};
    try {
      const d = await API.get(`/api/dashboard/kpis${this.selectedDate ? `?date=${this.selectedDate}` : ''}`);
      if (!d || request !== this._day || !document.getElementById('dayBody')) return;
      const today = this.isToday();
      const day = new Date(`${d.target_date}T12:00:00`).toLocaleDateString('es', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
      document.getElementById('statusDate').textContent = `${today ? 'Hoy, ' : ''}${day}`;
      document.getElementById('dayTitle').textContent = today ? 'Resumen de la jornada' : 'Resumen del día';
      document.getElementById('dayBody').innerHTML = `
        <div class="dash-rate"><strong>${d.today_present.toLocaleString('es')}</strong><span>de ${d.total_employees.toLocaleString('es')} empleados ${today ? 'con marcación hoy' : 'con marcación'}</span></div>
        ${UI.shareBar(Object.entries(this.groups).filter(([id]) => id !== 'pending' || d.groups.pending)
          .map(([id, [label, color, hint]]) => ({ label, color, hint, value: d.groups[id], onclick: `DashboardPage.showPeople('${id}')` })))}`;
      this.overdue = today ? d.groups.absent : 0;
      this.paintAttention();
      this.paintAreas(d.departments);
    } catch (e) {
      console.error('Error cargando el día:', e);
      Toast.show('No se pudo cargar el resumen de la jornada', 'error');
    }
  },

  paintAreas(areas) {
    const body = document.getElementById('areasBody');
    if (!areas.length) {
      body.innerHTML = UI.empty(this.canSeePeople() ? 'No hay empleados' : 'Tu usuario no tiene permiso para ver esta información');
      return;
    }
    this.areas = new Map(areas.map(a => [String(a.id ?? 'none'), a.name || 'Sin departamento']));
    const num = (value, cls = '') => `<td class="num ${value ? cls : 'cell-muted'}">${value}</td>`;
    body.innerHTML = `
      <table class="table-auto">
        <thead><tr><th>Departamento</th><th class="num">Con marcación</th><th class="num">Tardanzas</th><th class="num">Ausentes</th></tr></thead>
        <tbody>${areas.map(a => `
          <tr>
            <td><button type="button" class="link-row" onclick="DashboardPage.showPeople('total', '${a.id ?? 'none'}')">${UI.esc(a.name || 'Sin departamento')}</button></td>
            <td class="num">${a.ontime + a.late} de ${a.total}</td>${num(a.late, 'dash-late')}${num(a.absent, 'dash-absent')}
          </tr>`).join('')}</tbody>
      </table>`;
  },

  canSeePeople: () => Auth.can('attendance.view'),

  async showPeople(type, area) {
    const names = { total: 'Todo el personal' };
    const label = names[type] || this.groups[type]?.[0];
    const status = ['Estado', r => { const [name, color] = this.groups[r.group]; return `<span class="dash-state"><span class="key-dot" style="background:var(--chart-${color})"></span>${name}</span>`; }];
    const entry = ['Entrada', r => r.check_in || '—', 'num'], start = ['Entrada prevista', r => r.shift_start || '—', 'num'];
    const extra = {
      ontime: [entry],
      late: [[...start.slice(0, 2), 'num hide-mobile'], entry, ['Retraso', r => `<span class="cell-note warning">${UI.esc(r.delay)}</span>`, 'num']],
      absent: [start], pending: [['Entrada prevista', 'shift_start', 'num']], off: [['Motivo', 'reason']], total: [status, entry],
    };
    try {
      const params = new URLSearchParams({ type });
      if (this.selectedDate) params.set('date', this.selectedDate);
      if (area) params.set('department', area);
      const data = await API.get(`/api/dashboard/kpis/details?${params}`);
      if (type === 'silent') return EmployeeData.showSilent(data);
      UI.openTable(UI.esc(area ? this.areas.get(area) : label), [
        ...UI.personColumns(...(area ? [] : [['Departamento', 'department']]), ['Cargo', 'position']),
        ...(extra[type] || []),
      ], data);
    } catch (err) {
      Toast.show('No se pudo cargar la lista: ' + UI.esc(err.message), 'error');
    }
  },

  // ── Por atender ──────────────────────────────────────────────────────────────
  async loadAttention() {
    try {
      this.attention = Auth.can('employees.view') ? await API.get('/api/dashboard/attention') : {};
      this.paintAttention();
    } catch (e) {
      console.error('Error cargando lo pendiente:', e);
      const body = document.getElementById('attentionBody');
      if (body) body.innerHTML = UI.empty('No se pudieron cargar los pendientes');
    }
  },

  paintAttention() {
    const body = document.getElementById('attentionBody'), a = this.attention;
    if (!body || !a) return;
    const people = (n = 0) => `${n.toLocaleString('es')} ${n === 1 ? 'empleado' : 'empleados'}`;
    const rows = [];
    const add = (n, text, action, hint) => n && rows.push(`
      <button type="button" class="attention-row" onclick="${action}"><span>${text}</span><small>${hint}</small></button>`);
    if (this.canSeePeople()) add(this.overdue, `<strong>${people(this.overdue)}</strong> sin marcación de entrada después de la hora prevista`, "DashboardPage.showPeople('absent')", 'Ver el detalle');
    if (a.offline?.length) {
      const text = `<strong>${UI.esc(a.offline.join(', '))}</strong> sin conexión`;
      rows.push(Auth.canOpen('device') ? `<button type="button" class="attention-row" onclick="Route.go('device')"><span>${text}</span><small>Ver la terminal</small></button>`
        : `<div class="attention-row"><span>${text}</span><small>Informa al administrador del sistema</small></div>`);
    }
    if (Auth.can('employees.edit') && a.missing) {
      for (const [key, filter, name] of [['department', 'filterDept', 'departamento'], ['schedule', 'filterSchedule', 'horario'], ['position', 'filterPosition', 'cargo'], ['photo', 'filterPhoto', 'foto']]) {
        add(a.missing[key], `<strong>${people(a.missing[key])}</strong> sin ${name}`, `EmployeesPage.openFiltered({ ${filter}: 'none', filterStatus: 'true' })`, 'Completar los datos en Empleados');
      }
    }
    add(a.corrections, `<strong>${a.corrections} ${a.corrections === 1 ? 'corrección' : 'correcciones'}</strong> por aprobar`, "Route.go('attendance/corrections')", 'Aprobar o rechazar');
    add(a.no_entry, `<strong>${people(a.no_entry)}</strong> ${a.no_entry === 1 ? 'abrió' : 'abrieron'} una puerta sin marcación de entrada`, "Route.go('access/no_entry')", 'Revisar los accesos de ayer y de hoy');
    add(a.silent, `<strong>${people(a.silent)}</strong> sin marcaciones en ${a.silent_days} días`, "DashboardPage.showPeople('silent')", Auth.can('employees.edit') ? 'Revisar y desactivar a quienes se retiraron' : 'Verificar si continúan vinculados');
    body.innerHTML = rows.length ? rows.join('') : UI.empty('Todo al día', 'No hay nada pendiente por resolver.');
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
          ...['ontime', 'late', 'absent'].map(id => series(this.groups[id][0], d[id], this.groups[id][1])),
          series('Sin marcación', d.unmarked, 'unmarked', true),
        ],
      },
      options: UI.chartOptions({ stacked: true }),
    });
  },

  // ── Marcaciones en vivo ──────────────────────────────────────────────────────
  liveRowHtml(rec, time) {
    const name = UI.name(rec.employee_name || rec.full_name);
    const exit = rec.event_type === 'exit';
    const label = !rec.event_type ? '<span class="badge badge-gray">Marcación</span>'
      : exit ? '<span class="badge badge-gray">Salida</span>'
      : rec.is_late ? '<span class="badge badge-yellow">Entrada con tardanza</span>'
      : '<span class="badge badge-green">Entrada</span>';
    return `
      <div class="person-row live-feed-row">
        ${UI.avatar(name, rec.photo_path)}
        <div class="grow">
          <div class="person-name">${UI.esc(name)}</div>
          <div class="person-meta">${UI.esc([rec.department || 'Sin departamento', rec.device_name].filter(Boolean).join(' · '))}</div>${UI.rejected(rec.rejected)}
        </div>
        ${label}
        <div class="person-end">${time}</div>
      </div>`;
  },

  async loadLiveFeed() {
    if (!this.canSeePeople()) return;
    try {
      const data = await API.get(`/api/dashboard/recent-events?limit=${this.LIVE}`);
      const body = document.getElementById('liveFeedBody');
      if (!body) return;
      body.innerHTML = data?.length
        ? data.map(rec => this.liveRowHtml(rec, new Date(rec.event_time).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }))).join('')
        : UI.empty('Aún no hay marcaciones');
    } catch (e) {
      console.error('Error cargando marcaciones recientes:', e);
      const body = document.getElementById('liveFeedBody');
      if (body) body.innerHTML = UI.empty('No se pudieron cargar las marcaciones');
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
    [...body.querySelectorAll('.live-feed-row')].slice(this.LIVE).forEach(row => row.remove());
  },

  initWebSocket() {
    if (this.ws) return;
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    this.ws = new WebSocket(`${protocol}//${window.location.host}/ws`);

    this.ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        if (!document.getElementById('dayBody') || !this.isToday()) return;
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
