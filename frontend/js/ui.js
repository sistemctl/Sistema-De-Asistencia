/* ui.js — Piezas de interfaz compartidas por las pantallas */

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

  // Los nombres llegan de los equipos y de planillas en MAYÚSCULAS; se muestran siempre igual
  name: v => String(v ?? '').toLocaleLowerCase('es').trim().split(/\s+/)
    .map((w, i) => i && ['de', 'del', 'la', 'las', 'los', 'y'].includes(w) ? w : w.charAt(0).toLocaleUpperCase('es') + w.slice(1)).join(' '),

  icon(paths, size = 16) {
    return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
  },

  // Librerías pesadas: se descargan la primera vez que una pantalla las usa
  _libs: {
    chart: ['chart-4.4.0.js'],
    pdf: ['html2canvas-1.4.1.js', 'jspdf-2.5.1.js'],
    qr: ['qrcode-1.0.0.js'],
    lunch: ['/js/attendance_lunch.js'],
    users: ['/js/users.js', '/js/roles.js'],
    corrections: ['/js/corrections.js'],
    legal: ['/js/legal.js'],
    audit: ['/js/audit.js'],
    doors: ['/js/doors.js'],
    plan: ['/static/schedules_plan.css', '/js/schedules_plan.js'], // pantalla que se abre poco: no pesa en la primera carga
  },
  _loading: {},

  need(name) {
    const load = file => new Promise((resolve, reject) => {
      const style = file.endsWith('.css'), tag = document.createElement(style ? 'link' : 'script');
      if (style) { tag.rel = 'stylesheet'; tag.href = file; }
      else tag.src = file.startsWith('/') ? file : `/js/vendor/${file}`;
      tag.onload = resolve;
      tag.onerror = () => { tag.remove(); reject(new Error('No se pudo descargar una parte de la pantalla. Revisa la conexión e inténtalo de nuevo.')); };
      document.head.append(tag);
    });
    return this._loading[name] ??= Promise.all(this._libs[name].map(load)).catch(e => { delete this._loading[name]; throw e; });
  },

  // Miniatura de la foto. La dirección trae la fecha del archivo: cambia solo cuando cambia la foto
  thumb: photoPath => `/uploads/${UI.esc(photoPath.replace(/^faces\//, 'thumbs/'))}`,

  avatar(name, photoPath) {
    return photoPath
      ? `<div class="emp-avatar"><img src="${UI.thumb(photoPath)}" alt="" loading="lazy" decoding="async"></div>`
      : avatarHtml(UI.esc(name));
  },

  empty(title, text = '', action = '') {
    return `<div class="empty-state"><h3>${title}</h3>${text ? `<p>${text}</p>` : ''}${action}</div>`;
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

  /* Pestañas como enlaces: sirven recargar, volver atrás y abrir en otra ventana */
  tabs(base, list) {
    return list.map(([id, name], i) => `<a class="tab-btn" data-tab="${id}" href="${Route.href(i ? `${base}/${id}` : base)}">${name}</a>`).join('');
  },

  markTab(id) {
    document.querySelectorAll('.tab-btn').forEach(tab => {
      tab.classList.toggle('active', tab.dataset.tab === id);
      if (tab.dataset.tab === id) tab.setAttribute('aria-current', 'page'); else tab.removeAttribute('aria-current');
    });
    document.querySelector('.tab-btn.active')?.scrollIntoView({ block: 'nearest', inline: 'center' });
  },

  // ── Filtros ────────────────────────────────────────────────────────────────
  presets: { today: 'Hoy', yesterday: 'Ayer', last7: 'Últimos 7 días', last30: 'Últimos 30 días', thisMonth: 'Este mes', lastMonth: 'Mes pasado' },

  presetDates(preset) {
    const t = new Date(), y = t.getFullYear(), m = t.getMonth(), d = t.getDate(), now = new Date(y, m, d); // sin hora: con ella «hoy» pasaba del máximo permitido
    return {
      today: [now, now], yesterday: [new Date(y, m, d - 1), new Date(y, m, d - 1)],
      last7: [new Date(y, m, d - 6), now], last30: [new Date(y, m, d - 29), now],
      thisMonth: [new Date(y, m, 1), now], lastMonth: [new Date(y, m - 1, 1), new Date(y, m, 0)],
    }[preset] || [];
  },

  /* Fechas y período, iguales en todas las pantallas. preset vacío: se puede ver todo, sin límite de fechas */
  rangeField: (id, preset = '') => `
    <div class="field wide"><label for="${id}">Fechas</label><input type="text" id="${id}" placeholder="Todas las fechas"></div>
    <div class="field"><label for="${id}Preset">Período</label><select id="${id}Preset" data-preset>
      ${preset ? '' : '<option value="">Todas las fechas</option>'}
      ${Object.entries(UI.presets).map(([value, name]) => `<option value="${value}" ${value === preset ? 'selected' : ''}>${name}</option>`).join('')}
      <option value="custom" hidden>Personalizado</option>
    </select></div>`,

  initRange(id, preset, onChange, options = {}) {
    const select = document.getElementById(`${id}Preset`);
    let last;
    const picker = flatpickr(`#${id}`, {
      mode: 'range', locale: 'es', showMonths: innerWidth > 800 ? 2 : 1, dateFormat: 'Y-m-d', altInput: true, altFormat: 'd M Y',
      defaultDate: UI.presetDates(preset), ...options,
      onClose: () => {
        if (picker.input.value === last) return; // se abrió y se cerró sin elegir
        last = picker.input.value;
        select.value = last ? 'custom' : '';
        onChange();
      },
    });
    picker.altInput.setAttribute('aria-label', 'Fechas');
    last = picker.input.value;
    picker.usePreset = value => { select.value = value; picker.setDate(UI.presetDates(value)); last = picker.input.value; };
    select.addEventListener('change', () => { picker.usePreset(select.value); onChange(); });
  },

  range(id) {
    const [from, to] = document.getElementById(id)._flatpickr.selectedDates;
    return { from: from ? UI.isoDate(from) : '', to: from ? UI.isoDate(to || from) : '' };
  },

  setRange: (id, preset) => document.getElementById(id)._flatpickr.usePreset(preset),

  /* En computador los campos siguen en la misma fila. En celular se abren desde abajo con «Filtros».
     fields: HTML de los campos; clear: llamada que los borra */
  filterSheet(fields, clear) {
    return `
      <button type="button" class="btn btn-secondary filter-open" aria-haspopup="dialog" aria-expanded="false" onclick="UI.toggleFilters(this, true)">${Icons.filter()} <span>Filtros</span></button>
      <div class="filter-scrim" onclick="UI.toggleFilters(this, false)"></div>
      <div class="filter-fields">
        <div class="filter-head"><strong>Filtros</strong><button type="button" class="modal-close" aria-label="Cerrar filtros" onclick="UI.toggleFilters(this, false)">✕</button></div>
        ${fields}
        <div class="filter-foot">
          <button type="button" class="btn btn-secondary" onclick="${clear}">Limpiar</button>
          <button type="button" class="btn btn-primary" onclick="UI.toggleFilters(this, false)">Ver resultados</button>
        </div>
      </div>
      <p class="filter-applied" aria-live="polite"></p>`;
  },

  toggleFilters(from, open) {
    const bar = from.closest('.filter-bar'), panel = bar.querySelector('.filter-fields'), button = bar.querySelector('.filter-open');
    bar.classList.toggle('filters-open', open);
    button.setAttribute('aria-expanded', open);
    if (!open) { panel.removeAttribute('role'); panel.removeAttribute('aria-modal'); return button.focus(); }
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-modal', 'true');
    panel.setAttribute('aria-label', 'Filtros');
    panel.querySelector('.modal-close').focus();
  },

  /* Cuántos filtros hay puestos y cuáles. Se llama cada vez que la pantalla vuelve a pedir la lista */
  syncFilters() {
    document.querySelectorAll('.filter-bar:has(.filter-fields)').forEach(bar => {
      const fields = [...bar.querySelectorAll('.filter-fields :is(select, input:not([type="hidden"], [type="checkbox"])):not([data-preset])')];
      bar._start ??= new Map(fields.map(f => [f, f.tagName === 'SELECT' ? '' : f.value]));
      const text = f => f.tagName === 'SELECT' ? f.selectedOptions[0]?.text
        : f.value.replace(/^(\d+ \S+) (\d{4}) a (.+ \2)$/, '$1 a $3');
      const n = fields.filter(f => f.value !== (bar._start.get(f) ?? '')).length;
      // Si se eligió un período, se lee «Hoy» y no la fecha
      const period = bar.querySelector('[data-preset]'), named = period?.value && period.value !== 'custom' && period.selectedOptions[0].text;
      const list = fields.filter(f => f.value).map(f => named && f.tagName !== 'SELECT' ? named : text(f)).join(' · ');
      const search = bar.querySelector(':scope > .field :is(input, select)')?.value;
      bar.querySelectorAll('[data-clear]').forEach(b => { b.hidden = !n && !search; });
      bar.querySelector('.filter-open span').textContent = n ? `Filtros (${n})` : 'Filtros';
      bar.querySelector('.filter-open').classList.toggle('on', n > 0);
      bar.querySelector('.filter-applied').textContent = list.charAt(0).toUpperCase() + list.slice(1);
    });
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

  /* Columnas de persona para las listas en ventana. En celular el código, el área y el cargo van bajo el nombre:
     así el dato que se busca queda a la vista */
  personColumns(...more) {
    const text = v => v && v !== '-' ? UI.esc(v) : '';
    return [
      ['Nombre', r => `<span class="cell-strong">${UI.esc(UI.name(r.full_name))}</span><span class="cell-note only-mobile-block">${[r.employee_code, ...more.map(([, field]) => r[field])].map(text).filter(Boolean).join(' · ')}</span>`],
      ['Código', r => `<code>${UI.esc(r.employee_code)}</code>`, 'hide-mobile'],
      ...more.map(([name, field]) => [name, r => text(r[field]) || '—', 'hide-mobile']),
    ];
  },

  hours: v => isNaN(parseFloat(v)) ? UI.esc(v ?? '—') : `<span class="nowrap">${parseFloat(v).toLocaleString('es')} h</span>`,

  /* Minutos como «176 h 05» */
  time: minutes => `<span class="nowrap">${Math.floor(minutes / 60).toLocaleString('es-CO')} h${minutes % 60 ? ` ${String(minutes % 60).padStart(2, '0')}` : ''}</span>`,

  percent(v) {
    const n = parseFloat(v);
    return isNaN(n) ? UI.esc(v ?? '—') : `${n.toLocaleString('es', { maximumFractionDigits: 1 })} %`;
  },

  openTable(title, columns, rows) {
    Modal.open(title, UI.table(columns, rows), '<button class="btn btn-secondary" onclick="Modal.close()">Cerrar</button>');
    document.getElementById('modalBox').style.maxWidth = '940px';
  },

  // ── Botones y menús ────────────────────────────────────────────────────────
  // El API devuelve 100 registros si no se pide un límite
  allEmployees: (query = '') => API.get(`/api/employees?limit=5000${query}`).then(list => list || []),

  dots: '<circle cx="12" cy="5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="12" cy="19" r="1"/>',

  iconButton(icon, label, onclick, cls = '') {
    return `<button type="button" class="btn-icon ${cls}" onclick="${onclick}" title="${label}" aria-label="${label}">${icon}</button>`;
  },

  /* Editar y eliminar, siempre visibles al final de la fila */
  rowActions(onEdit, onDelete) {
    return `<div class="row-actions">${onEdit ? UI.iconButton(Icons.edit(), 'Editar', onEdit) : ''}${onDelete ? UI.iconButton(Icons.delete(), 'Eliminar', onDelete) : ''}</div>`;
  },

  toggle(id, label, { checked = false, disabled = false, onchange = '' } = {}) {
    return `
      <label class="toggle-switch">
        <input type="checkbox" ${id ? `id="${id}"` : ''} aria-label="${label}" ${checked ? 'checked' : ''} ${disabled ? 'disabled' : ''} ${onchange ? `onchange="${onchange}"` : ''}>
        <span class="slider"></span>
      </label>`;
  },

  /* Fila de configuración: texto a la izquierda, control e interruptor a la derecha */
  rejected: why => why ? `<span class="badge badge-gray rejected" title="${UI.esc(why)}. Se incluye en la asistencia.">Marcación observada</span>` : '',

  settingRow(title, hint, control = '', toggleId = '') {
    return `
      <div class="rule-row">
        <div class="rule-text"><strong>${title}</strong>${hint ? `<span>${hint}</span>` : ''}</div>
        <div class="rule-control">${control}${toggleId ? UI.toggle(toggleId, title) : ''}</div>
      </div>`;
  },

  settingGroup: (title, text, rows) => `<section class="card rule-group"><h3>${title}</h3>${text ? `<p>${text}</p>` : ''}${rows.join('')}</section>`,

  unitInput: (id, label, unit, attrs = 'min="0"') => `<span class="input-unit"><input type="number" class="form-control" id="${id}" ${attrs} aria-label="${label}"><span>${unit}</span></span>`,

  timeInput: (id, label) => `<input type="time" class="form-control" id="${id}" aria-label="${label}" required>`,

  /* fields: id del control → [campo del API, valor si falta]. Devuelve false si se cambió de pantalla */
  fillFields(fields, data) {
    for (const [id, [field, fallback]] of Object.entries(fields)) {
      const el = document.getElementById(id);
      if (!el) return false;
      const value = data[field] ?? fallback;
      if (el.type === 'checkbox') el.checked = value;
      else el.value = el.type === 'time' ? String(value || fallback).slice(0, 5) : value;
    }
    return true;
  },

  readFields(fields) {
    const data = {};
    for (const [id, [field, fallback]] of Object.entries(fields)) {
      const el = document.getElementById(id);
      if (el.type === 'checkbox') data[field] = el.checked;
      else if (el.type === 'number') data[field] = el.value === '' ? fallback : parseInt(el.value, 10);
      else data[field] = el.value.trim() || fallback;
    }
    return data;
  },

  /* Descarga un archivo del API. Un enlace normal no sirve: no envía la sesión */
  async download(path, filename) {
    const r = await fetch(path, { headers: { Authorization: `Bearer ${API.token()}` } });
    if (r.status === 401) return Auth.logout();
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || 'No se pudo generar el archivo');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await r.blob());
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  },

  dateTime: v => new Date(v).toLocaleString('es', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }),

  options(items, selected, label = i => i.name) {
    return items.map(i => `<option value="${i.id}" ${String(i.id) === String(selected ?? '') ? 'selected' : ''}>${UI.esc(label(i))}</option>`).join('');
  },

  scheduleLabel: s => s.shift_type === 'flexible' ? `${s.name} (flexible)` : `${s.name} (${s.work_start_time} a ${s.work_end_time})`,

  // Compara sin mayúsculas ni tildes
  plain: v => String(v ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase(),
  matches: (employee, query) => UI.plain(query).split(/\s+/).every(word => UI.plain(`${employee.first_name} ${employee.last_name} ${employee.employee_code}`).includes(word)),

  /* Buscar y elegir un empleado en un formulario */
  picker(searchId, selectId, employees) {
    UI._pickers = { ...UI._pickers, [selectId]: employees };
    return `
      <input type="text" id="${searchId}" placeholder="Buscar por nombre o código" oninput="UI.filterPicker('${selectId}', this.value)" autocomplete="off" class="picker-search" />
      <select id="${selectId}" size="5" aria-label="Resultados">${UI.pickerOptions(employees)}</select>`;
  },

  pickerOptions: employees => UI.options(employees, null, e => `${UI.name(`${e.first_name} ${e.last_name}`)} (${e.employee_code})`),

  filterPicker(selectId, query) {
    const select = document.getElementById(selectId);
    const found = UI._pickers[selectId].filter(e => UI.matches(e, query));
    select.innerHTML = UI.pickerOptions(found);
    if (query.trim() && found.length) select.selectedIndex = 0;
  },

  /* Abre o cierra el panel .popover que sigue al botón */
  popover(button) {
    const panel = button.nextElementSibling, opening = panel.hidden;
    UI.closePopovers();
    panel.hidden = !opening;
    button.setAttribute('aria-expanded', opening);
  },

  /* Menú de acciones flotante: no se corta dentro de una tabla. items: [{ label, hint, danger, run }] */
  menu(button, items) {
    const wasOpen = button.getAttribute('aria-expanded') === 'true';
    UI.closePopovers();
    if (wasOpen) return;
    const el = document.createElement('div');
    el.className = 'popover floating-menu';
    el.setAttribute('role', 'menu');
    items.filter(Boolean).forEach(item => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = `popover-item ${item.danger ? 'danger' : ''}`;
      b.setAttribute('role', 'menuitem');
      b.innerHTML = item.label + (item.hint ? `<small>${item.hint}</small>` : '');
      b.onclick = () => { UI.closePopovers(); item.run(); };
      el.append(b);
    });
    document.body.append(el);
    const r = button.getBoundingClientRect(), h = el.offsetHeight, w = el.offsetWidth;
    const below = r.bottom + 6 + h <= innerHeight;
    el.style.top = `${below ? r.bottom + 6 : Math.max(8, r.top - h - 6)}px`;
    el.style.left = `${Math.max(8, Math.min(r.right - w, innerWidth - w - 8))}px`;
    button.setAttribute('aria-expanded', 'true');
    el.addEventListener('keydown', e => {
      const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
      if (!step) return;
      e.preventDefault();
      const all = [...el.children];
      all[(all.indexOf(document.activeElement) + step + all.length) % all.length].focus();
    });
    el.firstElementChild.focus({ preventScroll: true });
    UI._menuButton = button;
  },

  closePopovers(returnFocus = false) {
    const button = UI._menuButton;
    UI._menuButton = null;
    document.querySelectorAll('.floating-menu').forEach(m => m.remove());
    document.querySelectorAll('[aria-expanded="true"] + .popover').forEach(p => { p.hidden = true; });
    document.querySelectorAll('.app-shell [aria-expanded="true"]').forEach(b => {
      if (b === button || b.nextElementSibling?.classList.contains('popover')) b.setAttribute('aria-expanded', 'false');
    });
    if (returnFocus) button?.focus();
  },

  // ── Asistencia diaria ──────────────────────────────────────────────────────
  scheduleBadge(r) {
    const names = { split: 'Partida', continuous: 'Continua', flexible: 'Flexible' };
    // Con novedad, en festivo o en descanso el día no tiene turno, aunque la persona sí tenga horario
    const shifts = (r.turns || []).map(s => s.name).filter(Boolean).join(' y ');
    return `<span class="cell-muted">${r.planned ? UI.esc(r.planned) : shifts ? `${UI.esc(shifts)} (flexible)` : names[r.schedule_type] || (r.leave_type ? 'Con novedad' : r.is_holiday ? 'Festivo' : 'Sin turno')}</span>`;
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
    if (r.on_shift) status = badge('green', 'En turno');
    else if (r.turns?.some(s => s.state === 'review') && !r.justification) {
      // Están las dos horas, pero cerca falta otra marcación y no se sabe a qué turno pertenece cada una
      const unclear = r.turns.find(s => s.state === 'review' && s.start && s.end);
      status = badge('yellow', 'Por revisar') + (unclear ? `<div class="cell-note">${new Date(unclear.end) - new Date(unclear.start) < 36e5 ? 'Menos de una hora' : 'Falta una marcación cercana'}</div>` : '');
    }
    else if (r.after_shift) status = badge('gray', 'Salida del turno anterior');
    else if (hasPunch) status = r.is_late && !r.justification ? badge('yellow', 'Tardanza') : badge('green', 'Presente');
    else if (r.is_holiday && r.is_off) status = badge('purple', 'Festivo');
    else if (r.unmarked) status = badge('gray', 'Sin marcación');
    else if (r.pending) status = badge('gray', 'Pendiente');
    else if (r.is_off) status = badge('gray', 'Descanso');
    else status = badge('red', 'Ausente');

    const none = '<span class="cell-muted">—</span>';
    const punch = (key, lateMinutes = 0) => {
      if (!p[key]) return none;
      const time = new Date(p[key]).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' });
      return `<span class="cell-time">${time}</span>`
        + (methods[key] ? `<div class="cell-note">${UI.method(methods[key])}</div>` : '')
        + (lateMinutes ? `<div class="cell-note warning">${lateMinutes} min de tardanza</div>` : '');
    };
    if (r.turns?.length) return { status, lunchOut: none, lunchIn: none, ...this.shiftTimes(r, methods) };
    const split = r.schedule_type === 'split';
    return {
      status,
      entry: r.missing_entry_1 && !r.justification ? `${none}<div class="cell-note danger">Sin marcación</div>` : punch('entry_1', late1),
      lunchOut: split ? punch('exit_1') : none,
      lunchIn: split ? punch('entry_2', late2) : none,
      exit: punch(split ? 'exit_2' : 'exit_1'),
    };
  },

  /* Entrada y salida de quien no tiene horas fijas. Un turno puede terminar al día siguiente, y en un día pueden empezar dos */
  shiftTimes(r, methods) {
    const clock = iso => new Date(iso).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' });
    const cell = (shift, key, n) => {
      if (!shift[key]) return `<div><span class="cell-muted">—</span>${shift.state === 'open' ? '' : `<div class="cell-note warning">Sin ${key === 'start' ? 'entrada' : 'salida'}</div>`}</div>`;
      const notes = [
        key === 'end' && shift.start && shift.end.slice(0, 10) > shift.start.slice(0, 10) && 'Día siguiente',
        key === 'end' && shift.confirmed && 'Turno confirmado',
        key === 'start' && shift.minutes_after_start && `${shift.minutes_after_start} min después de la hora`,
        UI.method(methods[`${key === 'start' ? 'entry' : 'exit'}_${n + 1}`]),
      ].filter(t => t && t !== '—');
      return `<div><span class="cell-time">${clock(shift[key])}</span>${notes.map(t => `<div class="cell-note">${t}</div>`).join('')}</div>`;
    };
    return { entry: r.turns.map((s, n) => cell(s, 'start', n)).join(''), exit: r.turns.map((s, n) => cell(s, 'end', n)).join('') };
  },

  shortDate: iso => new Date(iso + 'T00:00:00').toLocaleDateString('es', { day: '2-digit', month: 'short', year: 'numeric' }),

  /* En celular, fecha y departamento van debajo del nombre */
  dayMeta: r => `<span class="cell-note only-mobile-block">${UI.shortDate(r.date)}${r.department && r.department.trim() && r.department !== '-' ? ` · ${UI.esc(r.department)}` : ''}</span>`,

  /* Celdas comunes de un registro diario. En celular la fila se convierte en un bloque: data-label nombra cada hora */
  dayCells(r, d, joinLunch = false) {
    const lunch = r.schedule_type === 'split' ? '' : 'hide-mobile';
    return `
      <td class="cell-date hide-mobile">${UI.shortDate(r.date)}</td>
      <td class="hide-mobile">${UI.scheduleBadge(r)}</td>
      <td class="day-time day-in" data-label="Entrada">${d.entry}</td>
      ${joinLunch
        ? `<td class="day-time day-lunch ${lunch}" data-label="Almuerzo">${lunch || (!r.punches?.exit_1 && !r.punches?.entry_2) ? '<span class="cell-muted">—</span>' : `${d.lunchOut} a ${d.lunchIn}`}</td>`
        : `<td class="day-time ${lunch}" data-label="Almuerzo">${d.lunchOut}</td><td class="day-time ${lunch}" data-label="Regreso">${d.lunchIn}</td>`}
      <td class="day-time" data-label="Salida">${d.exit}</td>
      <td class="day-status">${d.status}</td>`;
  },

  method(method) {
    if (!method) return '—';
    const m = String(method).toLowerCase();
    if (m.includes('face') || m.includes('facial')) return 'Facial';
    if (m.includes('qr')) return 'Credencial QR';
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
            <span class="share-label">${s.label}${s.hint ? `<small>${s.hint}</small>` : ''}</span>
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

document.addEventListener('pointerdown', e => {
  if (!e.target.closest('.popover, [aria-expanded="true"]')) UI.closePopovers();
});
document.addEventListener('keydown', e => {
  const sheet = document.querySelector('.filters-open .filter-fields');
  if (e.key === 'Escape' && !e.defaultPrevented) { if (sheet) UI.toggleFilters(sheet, false); else UI.closePopovers(true); }
  if (e.key !== 'Tab' || !sheet) return;
  // Con los filtros abiertos, Tab no sale del panel
  const all = [...sheet.querySelectorAll('button, select, input:not([type="hidden"])')].filter(x => x.offsetParent);
  const edge = e.shiftKey ? all[0] : all.at(-1);
  if (document.activeElement === edge) { e.preventDefault(); (e.shiftKey ? all.at(-1) : all[0]).focus(); }
});
// Un menú flotante no sigue a su botón al desplazar la página
document.addEventListener('scroll', e => { if (UI._menuButton && !e.target.closest?.('.floating-menu')) UI.closePopovers(); }, true);

// Meses en minúscula también en los campos de fecha: «31 dic 2026», como en el resto del sistema
if (window.flatpickr?.l10ns.es) flatpickr.l10ns.es.months.shorthand = flatpickr.l10ns.es.months.shorthand.map(m => m.toLowerCase());
