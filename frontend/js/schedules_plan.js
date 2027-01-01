/* schedules_plan.js — Cuadro mensual: se elige un turno y se marca en los días de cada empleado. También se llena con Excel */

const ShiftPlanPage = {
  pending: {},      // `${empleado}_${día}` -> turno; 0 es descanso y null quita lo programado. Se conserva al cambiar de mes o departamento
  department: null, // '' todos, '0' sin departamento
  brush: undefined,

  async render(container) {
    const now = new Date(), chevron = d => UI.icon(`<polyline points="${d}"/>`);
    this.month ??= new Date(now.getFullYear(), now.getMonth(), 1);
    this.canEdit = Auth.can('schedules.edit');
    container.innerHTML = `
      <div class="week-bar cal-bar plan-bar">
        <div class="week-nav">
          ${UI.iconButton(chevron('15 18 9 12 15 6'), 'Mes anterior', 'ShiftPlanPage.moveMonth(-1)')}
          <strong id="planTitle" aria-live="polite"></strong>
          ${UI.iconButton(chevron('9 18 15 12 9 6'), 'Mes siguiente', 'ShiftPlanPage.moveMonth(1)')}
          <button class="btn btn-secondary btn-sm" onclick="ShiftPlanPage.moveMonth(0)">Este mes</button>
        </div>
        <select id="planDept" class="form-control" aria-label="Departamento"></select>
        ${this.canEdit ? `<button class="btn btn-secondary" data-main onclick="ShiftPlanPage.openExcel()">${Icons.download()} Llenar con Excel</button>` : ''}
      </div>
      <div class="plan-brushes" id="planBrushes" role="group" aria-label="Turno para marcar"></div>
      <div class="table-card"><div class="table-wrap matrix-scroll plan-scroll"><table class="plan-table" id="planGrid"></table></div></div>
      <div class="matrix-legend">
        <span><i class="holiday-key"></i> Domingo o festivo</span>
        <span><i class="plan-key leave"></i> Con novedad</span>
        ${this.canEdit ? '<span><i class="plan-key unsaved"></i> Sin guardar</span>' : ''}
        <span class="hint">Con horario flexible, las horas salen de las marcaciones aunque el empleado cambie de turno.</span>
      </div>
      <div class="save-bar" id="planSave" hidden>
        <span id="planPending" aria-live="polite"></span>
        <button class="btn btn-secondary" onclick="ShiftPlanPage.discard()">Descartar</button>
        <button class="btn btn-primary" id="planSaveButton" onclick="ShiftPlanPage.save()">Guardar cuadro</button>
      </div>`;
    const select = document.getElementById('planDept');
    try {
      const departments = await API.get('/api/employees/departments', true) || [];
      this.department ??= String(departments[0]?.id ?? '');
      select.innerHTML = `${UI.options(departments, this.department)}${Auth.areas() ? '<option value="">Todas mis áreas</option>' : '<option value="0">Sin departamento</option><option value="">Todos los departamentos</option>'}`;
      select.value = this.department;
    } catch (e) { console.warn(e); }
    select.onchange = () => { this.department = select.value; this.load(); };
    this.listen(document.getElementById('planGrid'));
    await this.load();
  },

  moveMonth(n) {
    const now = new Date(), m = this.month;
    this.month = n ? new Date(m.getFullYear(), m.getMonth() + n, 1) : new Date(now.getFullYear(), now.getMonth(), 1);
    this.load();
  },

  query() { return `month=${UI.isoDate(this.month).slice(0, 7)}${this.department ? `&department_id=${this.department}` : ''}`; },

  async load() {
    const title = this.month.toLocaleDateString('es', { month: 'long', year: 'numeric' }), request = this._request = {};
    document.getElementById('planTitle').textContent = title.charAt(0).toUpperCase() + title.slice(1);
    try {
      const data = await API.get(`/api/employees/daily-schedules/plan?${this.query()}`);
      const grid = document.getElementById('planGrid');
      if (!data || !grid || request !== this._request) return; // ya se pidió otro mes
      this.data = data;
      this.days = Array.from({ length: new Date(this.month.getFullYear(), this.month.getMonth() + 1, 0).getDate() }, (_, i) => UI.isoDate(new Date(this.month.getFullYear(), this.month.getMonth(), i + 1)));
      this.shiftOf = Object.fromEntries(data.shifts.map((s, n) => [s.id, { ...s, color: s.start > s.end ? 'night' : `tone-${n % 4}` }]));
      if (this.brush === undefined || (this.brush && !this.shiftOf[this.brush])) this.brush = data.shifts[0]?.id ?? 0;
      this.paintBrushes();
      this.paintGrid();
      this.paintPending();
    } catch (e) {
      const grid = document.getElementById('planGrid');
      if (grid && request === this._request) grid.innerHTML = `<tbody><tr><td>${UI.empty('No se pudo cargar el cuadro', UI.esc(e.message), '<button class="btn btn-secondary" onclick="ShiftPlanPage.load()">Intentar de nuevo</button>')}</td></tr></tbody>`;
    }
  },

  // ── Dibujar ────────────────────────────────────────────────────────────────
  paintBrushes() {
    const box = document.getElementById('planBrushes');
    if (!this.canEdit) { box.innerHTML = this.data.shifts.map(s => `<span class="plan-brush"><i class="plan-mark ${this.shiftOf[s.id].color}">${UI.esc(s.code)}</i>${UI.esc(s.name)} <small>${s.start} a ${s.end}</small></span>`).join(''); return; }
    const brush = (value, mark, name, hours = '') => `<button type="button" class="plan-brush" data-brush="${value}" aria-pressed="${this.brush === value}">${mark}<span>${name}${hours ? ` <small>${hours}</small>` : ''}</span></button>`;
    box.innerHTML = this.data.shifts.map(s => brush(s.id, `<i class="plan-mark ${this.shiftOf[s.id].color}">${UI.esc(s.code)}</i>`, UI.esc(s.name), `${s.start} a ${s.end}`)).join('')
      + brush(0, '<i class="plan-mark off">L</i>', 'Descanso') + brush(null, '<i class="plan-mark">–</i>', 'Borrar');
    box.onclick = e => {
      const button = e.target.closest('[data-brush]');
      if (!button) return;
      this.brush = button.dataset.brush === 'null' ? null : Number(button.dataset.brush);
      box.querySelectorAll('[data-brush]').forEach(b => b.setAttribute('aria-pressed', b === button));
    };
  },

  value(person, day) {
    const key = `${person.id}_${day}`;
    return key in this.pending ? this.pending[key] : person.plan[day] ?? null;
  },

  /* Su horario habitual, si ese día trabaja: con horas fijas, en sus días y sin contar festivos */
  usual(person, day) {
    const works = person.usual?.days.split(',').includes(String((new Date(day + 'T00:00:00').getDay() + 6) % 7 + 1));
    return works && !this.data.holidays[day] ? this.shiftOf[person.usual.id] : undefined;
  },

  /* Lo que se ve en un día: turno programado, o el horario habitual en gris si tiene días fijos */
  cell(person, n) {
    const day = this.days[n], value = this.value(person, day), leave = person.leaves[day], shift = value && this.shiftOf[value];
    const usual = this.usual(person, day), works = value === null && usual;
    const mark = shift ? `<i class="plan-mark ${shift.color}">${UI.esc(shift.code)}</i>` : value === 0 ? '<i class="plan-mark off">L</i>' : works ? `<i class="plan-mark usual">${UI.esc(usual.code)}</i>` : '';
    const text = shift ? `${shift.name}, ${shift.start} a ${shift.end}` : value === 0 ? 'Descanso' : works ? `Horario habitual: ${usual.name}` : 'Sin turno programado';
    return { mark, title: `${Number(day.slice(8))}: ${text}${leave ? `. ${leave}, prevalece sobre el turno` : ''}`, leave, unsaved: `${person.id}_${day}` in this.pending };
  },

  paintGrid() {
    const grid = document.getElementById('planGrid'), { people, holidays, editable_from } = this.data, today = UI.isoDate();
    if (!people.length) { grid.innerHTML = `<tbody><tr><td>${UI.empty('No hay empleados en este departamento', 'Elige otro, o asígnales el departamento en Empleados.')}</td></tr></tbody>`; return; }
    const sunday = day => new Date(day + 'T00:00:00').getDay() === 0;
    this.columnClass = this.days.map(d => `${sunday(d) || holidays[d] ? 'holiday' : ''} ${d < editable_from ? 'locked' : ''}`);
    grid.innerHTML = `
      <thead><tr><th>Empleado</th>${this.days.map(d => `<th class="${d === today ? 'today' : ''}" title="${UI.esc(holidays[d] ? `Festivo: ${holidays[d]}` : '')}"><small>${SchedulesPage.dayNames[(new Date(d + 'T00:00:00').getDay() + 6) % 7].charAt(0)}</small>${Number(d.slice(8))}</th>`).join('')}</tr></thead>
      <tbody>${people.map((p, row) => `<tr><th scope="row"><span class="cell-strong">${UI.esc(UI.name(p.name))}</span><span class="cell-note">${UI.esc(p.position || 'Sin cargo')}</span></th>${this.days.map((_, n) => {
        const c = this.cell(p, n);
        return `<td data-at="${row},${n}" class="${this.columnClass[n]} ${c.leave ? 'leave' : ''} ${c.unsaved ? 'unsaved' : ''}" title="${UI.esc(c.title)}" ${this.canEdit ? `tabindex="${row || n ? -1 : 0}"` : ''}>${c.mark}</td>`;
      }).join('')}</tr>`).join('')}</tbody>
      <tfoot id="planTotals"></tfoot>`;
    this.paintTotals();
  },

  /* A cuántos se espera cada día en cada turno: programados y de horario habitual, sin contar a quien tiene una novedad */
  paintTotals() {
    const totals = {};
    for (const p of this.data.people) this.days.forEach((day, n) => {
      const own = this.value(p, day), value = own ?? this.usual(p, day)?.id;
      if (value && this.shiftOf[value] && !p.leaves[day]) (totals[value] ??= Array(this.days.length).fill(0))[n]++;
    });
    document.getElementById('planTotals').innerHTML = this.data.shifts.filter(s => totals[s.id]).map(s =>
      `<tr><th scope="row">${UI.esc(s.name)}: empleados</th>${totals[s.id].map(n => `<td>${n || ''}</td>`).join('')}</tr>`).join('');
  },

  paintPending() {
    const n = Object.keys(this.pending).length, people = new Set(Object.keys(this.pending).map(k => k.split('_')[0])).size;
    document.getElementById('planSave').hidden = !n;
    document.getElementById('planPending').textContent = n ? `${n} ${n === 1 ? 'día' : 'días'} sin guardar, de ${people} ${people === 1 ? 'empleado' : 'empleados'}` : '';
    window.onbeforeunload = n ? e => e.preventDefault() : null;
  },

  // ── Marcar ─────────────────────────────────────────────────────────────────
  /* Con ratón se puede arrastrar; con el dedo se toca cada día, para que la tabla se pueda desplazar; con teclado, flechas y Enter */
  listen(grid) {
    if (!this.canEdit) return;
    let painting = false;
    const at = e => e.target.closest?.('td[data-at]');
    grid.onpointerdown = e => { const cell = at(e); if (cell && e.pointerType === 'mouse' && e.button === 0) { painting = true; this.mark(cell); e.preventDefault(); cell.focus({ preventScroll: true }); } };
    grid.onpointerover = e => { if (painting && e.buttons & 1 && at(e)) this.mark(at(e)); else painting = false; };
    grid.onpointerup = () => { painting = false; };
    grid.onclick = e => { if (e.pointerType && e.pointerType !== 'mouse' && at(e)) this.mark(at(e)); };
    grid.onkeydown = e => {
      const cell = at(e), step = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] }[e.key];
      if (!cell) return;
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); this.mark(cell); }
      if (!step) return;
      e.preventDefault();
      const [row, n] = cell.dataset.at.split(',').map(Number), next = grid.querySelector(`[data-at="${row + step[0]},${n + step[1]}"]`);
      if (next) { cell.tabIndex = -1; next.tabIndex = 0; next.focus(); }
    };
  },

  mark(td) {
    if (td.classList.contains('locked')) return;
    const [row, n] = td.dataset.at.split(',').map(Number), person = this.data.people[row], day = this.days[n], key = `${person.id}_${day}`;
    if (this.value(person, day) === this.brush) return;
    if ((person.plan[day] ?? null) === this.brush) delete this.pending[key]; // volvió a como estaba guardado
    else this.pending[key] = this.brush;
    const c = this.cell(person, n);
    td.innerHTML = c.mark;
    td.title = c.title;
    td.classList.toggle('unsaved', c.unsaved);
    cancelAnimationFrame(this._totals); // al arrastrar se suman una vez por cuadro dibujado
    this._totals = requestAnimationFrame(() => { if (document.getElementById('planTotals')) { this.paintTotals(); this.paintPending(); } });
  },

  discard() {
    Modal.confirm('¿Descartar los cambios?', 'El cuadro vuelve a como estaba guardado.', () => { this.pending = {}; this.load(); }, 'warning', 'Descartar');
  },

  async save() {
    const button = document.getElementById('planSaveButton'), sent = { ...this.pending };
    button.classList.add('btn-loading');
    try {
      const r = await API.put('/api/employees/daily-schedules/plan', {
        changes: Object.entries(sent).map(([key, shift]) => ({ employee_id: Number(key.split('_')[0]), date: key.split('_')[1], shift })) });
      if (r) {
        for (const key in sent) if (this.pending[key] === sent[key]) delete this.pending[key]; // lo marcado mientras guardaba sigue pendiente
        Toast.show('Cuadro guardado', 'success');
        if (document.getElementById('planGrid')) await this.load();
      }
    } catch (e) { Toast.show(UI.esc(e.message), 'error', 7000); }
    button.classList.remove('btn-loading');
  },

  // ── Excel ──────────────────────────────────────────────────────────────────
  openExcel() {
    if (Object.keys(this.pending).length) return Toast.show('Guarda o descarta primero los cambios del cuadro', 'warning');
    const area = document.getElementById('planDept').selectedOptions[0]?.text || '', title = document.getElementById('planTitle').textContent;
    Modal.open('Llenar el cuadro con Excel', `
      <h4 class="sheet-title">1. Descarga el cuadro</h4>
      <p class="form-intro"><strong>${UI.esc(title)}</strong>, ${UI.esc(area)}. Trae a los empleados y los turnos que ya están guardados. Para otro mes u otro departamento, cámbialo antes en la pantalla.</p>
      <button class="btn btn-secondary" id="planDownload">${Icons.download()} Descargar Excel</button>
      <h4 class="sheet-title">2. Llénalo y cárgalo aquí</h4>
      <div class="field"><label for="planFile">Archivo de Excel</label><input type="file" id="planFile" accept=".xlsx"><div class="field-hint">Una celda vacía no cambia nada. Verás qué cambiaría antes de guardar.</div></div>`,
      '<button class="btn btn-secondary" onclick="Modal.close()">Cerrar</button><button class="btn btn-primary" id="planReview">Revisar archivo</button>');
    document.getElementById('planDownload').onclick = e => EmployeeData.busy(e.currentTarget, () =>
      UI.download(`/api/employees/daily-schedules/plan/excel?${this.query()}`, `cuadro_turnos_${UI.isoDate(this.month).slice(0, 7)}.xlsx`));
    document.getElementById('planReview').onclick = e => {
      this.file = document.getElementById('planFile').files[0];
      if (!this.file) return Toast.show('Elige el archivo de Excel', 'warning');
      EmployeeData.busy(e.currentTarget, async () => this.preview(await this.send()));
    };
  },

  send(signature = '') {
    const body = new FormData();
    body.append('file', this.file);
    body.append('signature', signature);
    return API.postForm('/api/employees/daily-schedules/plan/excel', body);
  },

  preview(r) {
    if (!r) return;
    const count = (v, one, many) => `${v.toLocaleString('es-CO')} ${v === 1 ? one : many}`, person = p => `<span class="cell-strong">${UI.esc(UI.name(p.name) || '—')}</span><div class="cell-note">${UI.esc(p.code)}</div>`;
    const month = new Date(`${r.month}-01T00:00:00`), title = month.toLocaleDateString('es', { month: 'long', year: 'numeric' });
    Modal.open('Revisa el cuadro', `
      <p class="form-intro">Cuadro de <strong>${title}</strong>. ${r.days ? `<strong>${count(r.days, 'día cambiará', 'días cambiarán')}</strong>, de ${count(r.people.length, 'empleado', 'empleados')}.` : 'No hay cambios por guardar.'}
        ${r.errors.length ? `${count(r.errors.length, 'problema no se guardará', 'problemas no se guardarán')}.` : ''}</p>
      ${r.errors.length ? `<h4 class="sheet-title">Filas con problemas</h4>${UI.table([['Fila', 'row', 'num'], ['Empleado', person], ['Problema', e => UI.esc(e.problem)]], r.errors)}` : ''}
      ${r.people.length ? `<h4 class="sheet-title">Cambios</h4>${UI.table([['Empleado', person], ['Días', 'days', 'num'],
        ['Turnos', p => [...p.shifts.map(s => `${UI.esc(s.name)}: ${s.days}`), p.removed && `Se quitan: ${p.removed}`].filter(Boolean).join('<br>')]], r.people)}` : ''}`,
      `<button class="btn btn-secondary" onclick="ShiftPlanPage.openExcel()">Volver</button>${r.days ? `<button class="btn btn-primary" id="planConfirm">Guardar ${count(r.days, 'día', 'días')}</button>` : ''}`);
    document.getElementById('modalBox').style.maxWidth = '820px';
    if (r.days) document.getElementById('planConfirm').onclick = e => EmployeeData.busy(e.currentTarget, async () => {
      if (!await this.send(r.signature)) return;
      Modal.close();
      Toast.show('Cuadro guardado', 'success');
      this.month = month;
      if (document.getElementById('planGrid')) this.load();
    });
  },
};
