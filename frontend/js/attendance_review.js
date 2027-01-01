/* attendance_review.js — Jornadas por revisar: les falta una marcación o no es seguro que las dos sean del mismo turno */

const ReviewPage = {
  page: 1, items: [],
  reasons: { exit: 'Falta la salida', entry: 'Falta la entrada', lunch: 'Falta el almuerzo', unclear: 'Turno por confirmar' },

  // Abre la pestaña con un empleado y unas fechas (desde Reportes → Nómina)
  openFor(code, from, to) {
    this.pending = { code, from, to };
    window.location.hash = 'attendance/review';
  },

  async render(content) {
    this.page = 1;
    content.innerHTML = `
      <div class="filter-bar">
        <div class="field wide"><label for="rvSearch">Empleado</label><input type="text" id="rvSearch" placeholder="Nombre o código"></div>
        ${UI.filterSheet(`
        ${UI.rangeField('rvDates', 'last30')}
        <div class="field"><label for="rvReason">Mostrar</label><select id="rvReason"><option value="">Todas las pendientes</option>
          ${Object.entries(this.reasons).map(([value, name]) => `<option value="${value}">${name}</option>`).join('')}
          <option value="confirmed">Ya confirmadas</option></select></div>
        <div class="field"><label for="rvDepartment">Departamento</label><select id="rvDepartment"><option value="">Todos</option></select></div>`, 'ReviewPage.clearFilters()')}
        <div class="filter-actions hide-mobile"><button class="btn btn-secondary" data-clear hidden onclick="ReviewPage.clearFilters()">Limpiar</button></div>
      </div>
      <p class="cell-muted list-note" id="rvSummary" aria-live="polite"></p>
      <div class="table-card">
        <div class="table-wrap"><table class="table-auto line-list">
          <thead><tr><th>Empleado</th><th>Fecha</th><th>Marcaciones</th><th id="rvHead">Motivo</th><th class="cell-actions"><span class="sr-only">Acciones</span></th></tr></thead>
          <tbody id="rvTable">${UI.skeletonRows(8, 5)}</tbody>
        </table></div>
        <div class="pagination" id="rvPag"></div>
      </div>
      <p class="cell-muted door-foot" id="rvFoot">Las horas de estas jornadas no se suman hasta corregirlas. La hora habitual es una ayuda para preguntar al empleado: registra solo la hora real.</p>`;
    let timer;
    const reload = () => this.go(1);
    document.getElementById('rvSearch').addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(reload, 300); });
    UI.initRange('rvDates', 'last30', reload, { maxDate: 'today' });
    ['rvReason', 'rvDepartment'].forEach(id => document.getElementById(id).addEventListener('change', reload));
    API.get('/api/employees/departments', true).then(list => document.getElementById('rvDepartment')?.insertAdjacentHTML('beforeend', UI.options(list || []))).catch(console.warn);
    if (this.pending) {
      UI.syncFilters(); // los filtros de partida son los de siempre: así «Limpiar» sabe qué cambió
      document.getElementById('rvSearch').value = this.pending.code;
      document.getElementById('rvDates')._flatpickr.setDate([this.pending.from, this.pending.to]);
      document.getElementById('rvDatesPreset').value = 'custom';
      this.pending = null;
    }
    await this.load();
  },

  clearFilters() {
    for (const id of ['rvSearch', 'rvReason', 'rvDepartment']) document.getElementById(id).value = '';
    UI.setRange('rvDates', 'last30');
    this.go(1);
  },

  go(page) { ReviewPage.page = page; return ReviewPage.load(); },

  clock: iso => iso.slice(11, 16),

  /* «18:52 → 07:10 (día siguiente)»; lo que falta se ve como un espacio en blanco */
  marks(r) {
    const one = iso => iso ? `<span class="cell-time">${this.clock(iso)}</span>` : '<span class="mark-missing">sin marcación</span>';
    const all = r.flexible === false && (r.lunch_out || r.lunch_in || r.missing?.length > 1) ? [r.start, r.lunch_out, r.lunch_in, r.end] : [r.start, r.end];
    return all.map(one).join('<span class="cell-muted" aria-label="a"> → </span>') + (r.start && r.end && r.end.slice(0, 10) > r.start.slice(0, 10) ? '<div class="cell-note">Salida al día siguiente</div>' : '');
  },

  hint(r) {
    if (r.hint) return r.hint;
    const u = r.usual;
    if (u) return `Hora habitual: ${u.time}${u.next_day ? ' del día siguiente' : u.previous_day ? ' del día anterior' : ''}`;
    return r.work_start ? `Horario: ${r.work_start} a ${r.work_end}` : '';
  },

  async load() {
    if (!document.getElementById('rvTable')) return;
    UI.syncFilters();
    const value = id => document.getElementById(id).value.trim(), { from, to } = UI.range('rvDates');
    const confirmed = value('rvReason') === 'confirmed', request = this.request = (this.request || 0) + 1;
    const all = { search: value('rvSearch'), date_from: from, date_to: to, department_id: value('rvDepartment'), reason: confirmed ? '' : value('rvReason'), page: this.page };
    try {
      const data = await API.get(`/api/attendance/${confirmed ? 'shifts/confirmed' : 'review'}?${new URLSearchParams(Object.entries(all).filter(([, v]) => v))}`), body = document.getElementById('rvTable');
      if (!body || !data || request !== this.request) return;
      if (!data.items.length && this.page > 1) return this.go(this.page - 1); // se corrigió la última de la página
      this.items = data.items;
      const n = data.total.toLocaleString('es-CO');
      document.getElementById('rvFoot').hidden = confirmed;
      document.getElementById('rvHead').textContent = confirmed ? 'Confirmación' : 'Motivo';
      document.getElementById('rvSummary').textContent = !data.total ? '' : confirmed ? `${n} ${data.total === 1 ? 'turno confirmado' : 'turnos confirmados'}.`
        : `${n} ${data.total === 1 ? 'jornada por revisar' : 'jornadas por revisar'} de ${data.employees.toLocaleString('es-CO')} ${data.employees === 1 ? 'empleado' : 'empleados'}.`;
      const canEdit = Auth.canManageAttendance();
      body.innerHTML = data.items.map((r, i) => `
        <tr>
          <td><strong>${UI.esc(UI.name(r.employee_name))}</strong><div class="cell-note">${UI.esc(r.employee_code)}${r.department && r.department !== '-' ? ` · ${UI.esc(r.department)}` : ''}</div></td>
          <td class="cell-date">${UI.shortDate(r.date)}</td>
          <td>${this.marks(r)}</td>
          <td>${confirmed ? `${UI.esc(r.user || 'Usuario eliminado')}<div class="cell-note">${UI.dateTime(r.created_at)}</div>`
            : `${UI.esc(r.text)}<div class="cell-note">${UI.esc(this.hint(r))}${r.justified ? ' · Día justificado' : ''}</div>`}</td>
          <td class="cell-actions review-actions">${!canEdit ? '' : confirmed ? `<button class="btn btn-secondary btn-sm" onclick="ReviewPage.undo(${i})">Anular</button>`
            : `${r.reason === 'unclear' && r.flexible ? `<button class="btn btn-secondary btn-sm" onclick="ReviewPage.confirm(${i})">Confirmar turno</button>` : ''}
               <button class="btn btn-secondary btn-sm" onclick="ReviewPage.fix(${i})">Registrar marcación</button>`}</td>
        </tr>`).join('') || `<tr><td colspan="5">${confirmed ? UI.empty('Sin turnos confirmados', 'Prueba con otras fechas.') : UI.empty('Sin jornadas por revisar', 'Prueba con otras fechas o borra los filtros.')}</td></tr>`;
      document.getElementById('rvPag').innerHTML = data.pages > 1 ? UI.pagination(data, 'ReviewPage.go') : '';
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  length: r => Math.floor((new Date(r.end) - new Date(r.start)) / 60000),

  confirm(i) {
    const r = this.items[i];
    Modal.confirm('¿Confirmar el turno?', `<strong>${UI.esc(UI.name(r.employee_name))}</strong> entró el ${UI.dateTime(r.start)} y salió el ${UI.dateTime(r.end)}. Se sumarán ${UI.time(this.length(r))}.`, () =>
      this.send(() => API.post('/api/attendance/shifts/confirm', { employee_id: r.employee_id, start_time: r.start, end_time: r.end }), 'Turno confirmado'), 'warning', 'Confirmar turno');
  },

  undo(i) {
    const r = this.items[i];
    Modal.confirm('¿Anular la confirmación?', `El turno de <strong>${UI.esc(UI.name(r.employee_name))}</strong> del ${UI.shortDate(r.date)} volverá a calcularse con sus marcaciones. Las marcaciones no se eliminan.`, () =>
      this.send(() => API.delete(`/api/attendance/shifts/confirm/${r.id}`), 'Confirmación anulada'), 'warning', 'Anular');
  },

  async send(request, done, reload = () => this.load()) {
    try {
      await request();
      Modal.close();
      Toast.show(done, 'success');
      await reload();
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  /* Lo que se puede registrar. Sin horas fijas va unida a la marcación que ya existe, para que el turno quede completo */
  choices(r) {
    if (!r.flexible) return (r.missing.length ? r.missing : [{ type: 'entry', label: 'la entrada' }, { type: 'exit', label: 'la salida' }]).map(m => ({ type: m.type, text: m.label[0].toUpperCase() + m.label.slice(1) }));
    const exit = iso => ({ type: 'exit', pair: iso, text: `La salida (entró a las ${this.clock(iso)})` }), entry = iso => ({ type: 'entry', pair: iso, text: `La entrada (salió a las ${this.clock(iso)})` });
    return r.start && r.end ? [exit(r.start), entry(r.end)] : r.start ? [exit(r.start), entry(r.start)] : [entry(r.end), exit(r.end)];
  },

  fix(i, r = this.items[i], reload) {
    const choices = this.choices(r), hint = this.hint(r), day = new Date(r.date + 'T00:00:00');
    if (r.usual) day.setDate(day.getDate() + r.usual.next_day - r.usual.previous_day);
    Modal.open('Registrar marcación', `
      <p style="margin-bottom:16px"><strong>${UI.esc(UI.name(r.employee_name))}</strong><br><span class="cell-muted">${UI.shortDate(r.date)} · ${UI.esc(r.text)}</span></p>
      <div class="field"><label for="rvKind">Marcación que falta</label><select id="rvKind">${choices.map((c, n) => `<option value="${n}">${UI.esc(c.text)}</option>`).join('')}</select></div>
      <div class="form-row">
        <div class="field"><label for="rvDay">Fecha</label><input type="date" id="rvDay" value="${UI.isoDate(day)}" max="${UI.isoDate()}"></div>
        <div class="field"><label for="rvTime">Hora</label><input type="time" id="rvTime">${hint ? `<div class="field-hint">${UI.esc(hint)}</div>` : ''}</div>
      </div>
      <p class="cell-muted">Queda como marcación manual y en la auditoría, con tu usuario.</p>`,
      `<button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button><button class="btn btn-primary" id="rvSave">Registrar marcación</button>`);
    document.getElementById('rvSave').onclick = async e => {
      const button = e.currentTarget, choice = choices[document.getElementById('rvKind').value], date = document.getElementById('rvDay').value, time = document.getElementById('rvTime').value;
      if (!date || !time) return Toast.show('Indica la fecha y la hora', 'warning');
      button.classList.add('btn-loading');
      await this.send(() => API.post('/api/attendance/manual', { employee_id: r.employee_id, event_time: `${date}T${time}:00`, event_type: choice.type, pair_with: choice.pair || null }), 'Marcación registrada', reload);
      button.classList.remove('btn-loading');
    };
  },
};
