/* ui.js — Piezas de interfaz compartidas por Dashboard, Asistencia y Reportes */

const UI = {
  esc: v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])),

  // Texto como argumento de un onclick="..."
  arg: v => UI.esc(`'${String(v ?? '').replace(/\\/g, '\\\\').replace(/'/g, "\\'")}'`),

  // Fecha local AAAA-MM-DD. toISOString() usa UTC y después de las 7 p. m. daba el día siguiente
  isoDate(d = new Date()) {
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  },

  daysAgo(n) {
    const d = new Date();
    d.setDate(d.getDate() - n);
    return UI.isoDate(d);
  },

  icon(paths, size = 16) {
    return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
  },

  avatar(name, photoPath) {
    return photoPath
      ? `<div class="emp-avatar"><img src="/uploads/${UI.esc(photoPath)}" alt="" loading="lazy"></div>`
      : avatarHtml(UI.esc(name));
  },

  empty(title, text = '') {
    return `<div class="empty-state"><h3>${title}</h3>${text ? `<p>${text}</p>` : ''}</div>`;
  },

  skeletonRows(rows, cols) {
    return Array(rows).fill(`<tr><td colspan="${cols}"><div class="skeleton sk-text w-100"></div></td></tr>`).join('');
  },

  pagination(data, onPage) {
    return `
      <span class="pagination-info">${data.total} registros, página ${data.page} de ${data.pages}</span>
      <div class="pagination-btns">
        <button class="page-btn" ${data.page <= 1 ? 'disabled' : ''} onclick="${onPage}(${data.page - 1})">Anterior</button>
        <button class="page-btn" ${data.page >= data.pages ? 'disabled' : ''} onclick="${onPage}(${data.page + 1})">Siguiente</button>
      </div>`;
  },

  /* Tabla para ventanas de detalle. columns: [título, campo o función, clase] */
  table(columns, rows) {
    if (!rows?.length) return UI.empty('No hay registros para mostrar');
    const cell = (c, r) => typeof c[1] === 'function' ? c[1](r) : UI.esc(r[c[1]]);
    return `
      <div class="table-wrap table-scroll">
        <table class="table-auto">
          <thead><tr>${columns.map(c => `<th class="${c[2] || ''}">${c[0]}</th>`).join('')}</tr></thead>
          <tbody>${rows.map(r => `<tr>${columns.map(c => `<td class="${c[2] || ''}">${cell(c, r)}</td>`).join('')}</tr>`).join('')}</tbody>
        </table>
      </div>`;
  },

  openTable(title, columns, rows) {
    Modal.open(title, UI.table(columns, rows), '<button class="btn btn-secondary" onclick="Modal.close()">Cerrar</button>');
    document.getElementById('modalBox').style.maxWidth = '840px';
  },

  // ── Asistencia diaria ──────────────────────────────────────────────────────
  scheduleBadge(type) {
    const names = { split: 'Partida', continuous: 'Continua', flexible: 'Flexible' };
    return names[type] ? `<span class="cell-muted">${names[type]}</span>` : '<span class="badge badge-gray">Sin horario</span>';
  },

  /* Estado y marcaciones de un registro diario. withMethod agrega el medio usado (huella, facial…) */
  day(r, withMethod = false) {
    const p = r.punches || {};
    const methods = withMethod ? (r.auth_methods || {}) : {};
    const hasPunch = r.is_present || p.entry_1 || p.exit_1 || p.entry_2 || p.exit_2;
    const late1 = r.mark_late_entries ? (r.late_entry_1_minutes || 0) : 0;
    const late2 = r.mark_late_entries ? (r.late_entry_2_minutes || 0) : 0;
    const badge = (color, text) => `<span class="badge badge-${color}">${text}</span>`;

    let status;
    if (hasPunch) status = (late1 || late2) && !r.justification ? badge('yellow', 'Tarde') : badge('green', 'Presente');
    else if (r.is_holiday) status = badge('purple', 'Festivo');
    else if (r.is_off) status = badge('gray', 'Descanso');
    else status = badge('red', 'Ausente');

    const none = '<span class="cell-muted">—</span>';
    const punch = (key, lateMinutes = 0) => {
      if (!p[key]) return none;
      const time = new Date(p[key]).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' });
      return `<span class="cell-time">${time}</span>`
        + (methods[key] ? `<div class="cell-note">${UI.method(methods[key])}</div>` : '')
        + (lateMinutes ? `<div class="cell-note warning">${lateMinutes} min tarde</div>` : '');
    };
    const split = r.schedule_type === 'split';
    return {
      status,
      entry: r.missing_entry_1 && !r.justification ? `${none}<div class="cell-note danger">Sin marcar</div>` : punch('entry_1', late1),
      lunchOut: split ? punch('exit_1') : none,
      lunchIn: split ? punch('entry_2', late2) : none,
      exit: punch(split ? 'exit_2' : 'exit_1'),
    };
  },

  method(method) {
    const m = String(method).toLowerCase();
    if (m.includes('face') || m.includes('facial')) return 'Facial';
    if (m.includes('qr')) return 'Código QR';
    if (m.includes('card') || m.includes('tarjeta') || m.includes('m1')) return 'Tarjeta';
    if (m.includes('finger') || m.includes('huella')) return 'Huella';
    if (m === 'manual') return 'Manual';
    return UI.esc(method);
  },

  // ── Gráficos ───────────────────────────────────────────────────────────────
  /* Barra de proporciones con su lista. segments: [{ label, value, color, onclick }] */
  shareBar(segments) {
    const total = segments.reduce((sum, s) => sum + (s.value || 0), 0);
    const pct = v => total ? `${(v / total * 100).toLocaleString('es', { maximumFractionDigits: 1 })} %` : '0 %';
    const summary = segments.map(s => `${s.label}: ${s.value} (${pct(s.value)})`).join(', ');
    return `
      <div class="share-bar" role="img" aria-label="${UI.esc(summary)}">
        ${segments.filter(s => s.value > 0).map(s => `<span style="flex-grow:${s.value};background:var(--chart-${s.color})" title="${s.label}: ${s.value} (${pct(s.value)})"></span>`).join('')}
      </div>
      <div class="share-list">
        ${segments.map(s => {
          const tag = s.onclick ? 'button' : 'div';
          return `<${tag} class="share-row" ${s.onclick ? `type="button" onclick="${s.onclick}"` : ''}>
            <span class="key-dot" style="background:var(--chart-${s.color})"></span>
            <span class="share-label">${s.label}</span>
            <strong>${(s.value || 0).toLocaleString('es')}</strong>
            <span class="share-pct">${pct(s.value || 0)}</span>
          </${tag}>`;
        }).join('')}
      </div>`;
  },

  color: name => getComputedStyle(document.documentElement).getPropertyValue(name).trim(),

  /* Opciones comunes de Chart.js con los colores del tema activo */
  chartOptions(extra = {}) {
    const text = UI.color('--text-3'), font = { family: 'IBM Plex Sans', size: 12 };
    const axis = { ticks: { color: text, font, maxRotation: 0, autoSkipPadding: 14 }, border: { display: false } };
    return {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 250 },
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { align: 'start', labels: { color: UI.color('--text-2'), font, boxWidth: 8, boxHeight: 8, usePointStyle: true, pointStyle: 'circle', padding: 16 } },
        tooltip: {
          backgroundColor: UI.color('--surface-1'), borderColor: UI.color('--border-strong'), borderWidth: 1, padding: 10,
          titleColor: UI.color('--text-1'), bodyColor: UI.color('--text-2'), titleFont: { ...font, weight: 600 }, bodyFont: font,
          boxWidth: 8, boxHeight: 8, boxPadding: 5, usePointStyle: true,
        },
      },
      scales: {
        x: { ...axis, grid: { display: false }, stacked: !!extra.stacked },
        y: { ...axis, beginAtZero: true, stacked: !!extra.stacked, ticks: { ...axis.ticks, precision: 0, maxTicksLimit: 6 }, grid: { color: UI.color('--border') } },
      },
      ...(extra.onClick ? { onClick: extra.onClick } : {}),
    };
  },
};
