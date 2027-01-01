/* corrections.js — Correcciones que alguien pide y otra cuenta aprueba. Se descarga la primera vez que se usa */

const Corrections = {
  page: 1, items: [],
  states: { pending: ['Por aprobar', 'yellow'], approved: ['Aprobada', 'green'], rejected: ['Rechazada', 'red'], cancelled: ['Retirada', 'gray'] },

  async render(content) {
    this.page = 1;
    const ask = Auth.can('corrections.request');
    content.innerHTML = `
      <div class="filter-bar no-search">
        <div class="field"><label for="crState">Mostrar</label><select id="crState"><option value="">Todas</option>${Object.entries(this.states).map(([id, [name]]) => `<option value="${id}">${name}</option>`).join('')}</select></div>
        ${ask ? `<div class="filter-end"><button class="btn btn-primary" data-main onclick="Corrections.ask()">${Icons.plus()} Pedir corrección</button></div>` : ''}
      </div>
      <div class="table-card">
        <div class="table-wrap"><table class="table-auto line-list">
          <thead><tr><th>Empleado</th><th>Corrección</th><th>Pedida por</th><th>Estado</th><th class="cell-actions"><span class="sr-only">Acciones</span></th></tr></thead>
          <tbody id="crTable">${UI.skeletonRows(5, 5)}</tbody>
        </table></div>
        <div class="pagination" id="crPag"></div>
      </div>
      <p class="cell-muted door-foot">Una corrección no cambia la asistencia hasta que otra cuenta la aprueba. Nadie aprueba lo que pidió ni lo de su propia ficha.</p>`;
    document.getElementById('crState').addEventListener('change', () => this.go(1));
    await this.load();
  },

  go(page) { Corrections.page = page; return Corrections.load(); },

  async load() {
    const state = document.getElementById('crState');
    if (!state) return;
    try {
      const data = await API.get(`/api/corrections?page=${this.page}${state.value ? `&status=${state.value}` : ''}`), body = document.getElementById('crTable');
      if (!data || !body) return;
      if (!data.items.length && this.page > 1) return this.go(this.page - 1);
      this.items = data.items;
      body.innerHTML = data.items.map((r, i) => `
        <tr>
          <td><strong>${UI.esc(UI.name(r.employee_name))}</strong><div class="cell-note">${UI.esc([r.employee_code, r.department].filter(Boolean).join(' · '))}</div></td>
          <td>${UI.esc(r.text)}<div class="cell-note">Motivo: ${UI.esc(r.reason)}</div>${r.marks ? `<div class="cell-note">${this.marks(r.marks)}</div>` : ''}</td>
          <td>${UI.esc(r.asked_by || 'Cuenta eliminada')}<div class="cell-note">${UI.dateTime(r.created_at)}</div></td>
          <td>${this.state(r)}</td>
          <td class="cell-actions review-actions">${r.can_decide ? `<button class="btn btn-primary btn-sm" onclick="Corrections.approve(${i})">Aprobar</button><button class="btn btn-secondary btn-sm" onclick="Corrections.reject(${i})">Rechazar</button>` : ''}
            ${r.can_cancel ? `<button class="btn btn-secondary btn-sm" onclick="Corrections.cancel(${i})">Retirar</button>` : ''}</td>
        </tr>`).join('') || `<tr><td colspan="5">${UI.empty(state.value ? 'No hay correcciones en ese estado' : 'Sin correcciones pedidas', '')}</td></tr>`;
      document.getElementById('crPag').innerHTML = data.pages > 1 ? UI.pagination(data, 'Corrections.go') : '';
    } catch (e) { Toast.show(UI.esc(e.message), 'error'); }
  },

  marks: list => list.length ? `Marcó ese día: ${list.map(at => at.slice(11, 16)).join(', ')}` : 'Sin marcaciones ese día',

  state(r) {
    const [name, color] = this.states[r.status];
    return `<span class="badge badge-${color}">${name}</span>${r.decided_by ? `<div class="cell-note">${UI.esc(r.decided_by)}, ${UI.dateTime(r.decided_at)}</div>` : ''}${r.note ? `<div class="cell-note">${UI.esc(r.note)}</div>` : ''}`;
  },

  async send(request, done) {
    try {
      await request();
      Modal.close();
      Toast.show(done, 'success');
    } catch (e) { Toast.show(UI.esc(e.message), 'error', 7000); }
    await this.load();
  },

  approve(i) {
    const r = this.items[i];
    Modal.confirm('¿Aprobar la corrección?', `<strong>${UI.esc(UI.name(r.employee_name))}</strong><br>${UI.esc(r.text)}. Quedará registrada con tu usuario en la auditoría.`, () =>
      this.send(() => API.post(`/api/corrections/${r.id}/decide`, { approve: true }), 'Corrección aprobada y registrada'), 'warning', 'Aprobar');
  },

  reject(i) {
    const r = this.items[i];
    Modal.open('Rechazar la corrección', `
      <p class="form-intro"><strong>${UI.esc(UI.name(r.employee_name))}</strong><br>${UI.esc(r.text)}</p>
      <div class="field"><label for="crNote">Por qué se rechaza</label><textarea id="crNote" rows="3" maxlength="500"></textarea><div class="field-hint">Lo verá quien la pidió.</div></div>`, `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button><button class="btn btn-primary" id="crReject">Rechazar</button>`);
    document.getElementById('crReject').onclick = () => {
      const note = document.getElementById('crNote').value.trim();
      if (!note) return Toast.show('Escribe por qué se rechaza', 'warning');
      this.send(() => API.post(`/api/corrections/${r.id}/decide`, { approve: false, note }), 'Corrección rechazada');
    };
  },

  cancel(i) {
    const r = this.items[i];
    Modal.confirm('¿Retirar la solicitud?', `${UI.esc(r.text)}, de <strong>${UI.esc(UI.name(r.employee_name))}</strong>. Nadie podrá aprobarla.`, () =>
      this.send(() => API.delete(`/api/corrections/${r.id}`), 'Solicitud retirada'), 'warning', 'Retirar');
  },

  // ── Pedir ──────────────────────────────────────────────────────────────────
  /* about: lo que ya se sabe desde la pantalla donde se pulsó el botón.
     employee_id y name, kind, date, time, type; choices: marcaciones que faltan en un turno, como en «Jornadas por revisar»; start y end: turno por confirmar */
  async ask(about = {}) {
    let employees = [];
    if (!about.employee_id) {
      try { employees = await UI.allEmployees('&is_active=true'); } catch (e) { return Toast.show('No se pudo cargar la lista de empleados', 'error'); }
    }
    this.about = about;
    const kinds = [['mark', 'Una marcación que falta'], ['justification', 'Justificar una ausencia o tardanza'], Auth.can('leaves.view') && ['leave', 'Una novedad: vacaciones, incapacidad o licencia']].filter(Boolean);
    const option = (value, text, selected) => `<option value="${UI.esc(value)}" ${value === selected ? 'selected' : ''}>${UI.esc(text)}</option>`;
    const date = about.date || UI.isoDate(), choices = about.choices || [{ type: 'entry', text: 'Entrada' }, { type: 'exit', text: 'Salida' }];
    this.choices = choices;
    Modal.open('Pedir corrección', `
      <div class="field">${about.employee_id ? `<span class="field-label">Empleado</span><strong>${UI.esc(UI.name(about.name))}</strong>` : `<label for="crSearch">Empleado</label>${UI.picker('crSearch', 'crEmployee', employees)}`}</div>
      ${about.start ? `<p class="form-intro">Confirmar que la entrada del ${UI.dateTime(about.start)} y la salida del ${UI.dateTime(about.end)} son del mismo turno.</p>` : `
      <div class="field" ${about.kind ? 'hidden' : ''}><label for="crKind">Qué se corrige</label><select id="crKind">${kinds.map(([id, name]) => option(id, name, about.kind)).join('')}</select></div>
      <div data-kind="mark">
        <div class="field"><label for="crType">Marcación</label><select id="crType">${choices.map((c, n) => option(String(n), c.text, String(choices.findIndex(x => x.type === about.type)))).join('')}</select></div>
        <div class="form-row">
          <div class="field"><label for="crDay">Fecha</label><input type="date" id="crDay" value="${date}" max="${UI.isoDate()}"></div>
          <div class="field"><label for="crTime">Hora</label><input type="time" id="crTime" value="${about.time || ''}">${about.hint ? `<div class="field-hint">${UI.esc(about.hint)}</div>` : ''}</div>
        </div>
      </div>
      <div data-kind="justification">
        <div class="field"><label for="crJustDay">Día</label><input type="date" id="crJustDay" value="${date}" max="${UI.isoDate()}"></div>
        <div class="form-row">
          <div class="field"><label for="crJustType">Qué se justifica</label><select id="crJustType">${[['absence', 'Ausencia'], ['lateness', 'Tardanza'], ['other', 'Otro motivo']].map(([id, name]) => option(id, name, about.type)).join('')}</select></div>
          <div class="field"><label for="crJustAs">El día quedará como</label><select id="crJustAs">${[['present', 'Presente'], ['on_time', 'A tiempo, sin tardanza']].map(([id, name]) => option(id, name, about.type === 'lateness' ? 'on_time' : 'present')).join('')}</select></div>
        </div>
      </div>
      <div data-kind="leave">
        <div class="field"><label for="crLeave">Tipo</label><select id="crLeave">${LeavesPage.typeOptions()}</select></div>
        <div class="form-row">
          <div class="field"><label for="crFrom">Primer día</label><input type="date" id="crFrom" value="${date}"></div>
          <div class="field"><label for="crTo">Último día</label><input type="date" id="crTo" value="${date}"></div>
        </div>
      </div>`}
      <div class="field"><label for="crReason">Motivo</label><textarea id="crReason" rows="3" maxlength="500"></textarea>
        <div class="field-hint">No cambia la asistencia hasta que Talento Humano la apruebe. Si hay un comprobante, entrégaselo.</div></div>`, `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button><button class="btn btn-primary" id="crSend">Enviar solicitud</button>`);
    const kind = document.getElementById('crKind'), show = () => document.querySelectorAll('#modalBody [data-kind]').forEach(part => { part.hidden = part.dataset.kind !== kind.value; });
    if (kind) { kind.onchange = show; show(); }
    document.getElementById('crSend').onclick = e => this.submit(e.currentTarget);
  },

  /* Los datos de la solicitud, o el aviso de lo que falta */
  collect() {
    const value = id => document.getElementById(id).value, { about } = this;
    if (about.start) return { kind: 'shift', data: { start_time: about.start, end_time: about.end } };
    const kind = value('crKind');
    if (kind === 'mark') {
      const choice = this.choices[value('crType')];
      if (!value('crDay') || !value('crTime')) return 'Indica la fecha y la hora';
      return { kind, data: { event_type: choice.type, event_time: `${value('crDay')}T${value('crTime')}:00`, pair_with: choice.pair || null } };
    }
    if (kind === 'justification') return value('crJustDay') ? { kind, data: { date: value('crJustDay'), justification_type: value('crJustType'), override_status: value('crJustAs') } } : 'Indica el día';
    if (!value('crFrom') || !value('crTo')) return 'Elige el primer y el último día';
    return { kind, data: { leave_type: value('crLeave'), start_date: value('crFrom'), end_date: value('crTo') } };
  },

  async submit(button) {
    const employee_id = this.about.employee_id || Number(document.getElementById('crEmployee').value), reason = document.getElementById('crReason').value.trim(), found = this.collect();
    if (!employee_id) return Toast.show('Elige un empleado de la lista', 'warning');
    if (typeof found === 'string') return Toast.show(found, 'warning');
    if (!reason) return Toast.show('Escribe el motivo', 'warning');
    button.classList.add('btn-loading');
    try {
      await API.post('/api/corrections', { employee_id, reason, ...found });
      Modal.close();
      Toast.show('Solicitud enviada. La verás en Asistencia, en la pestaña Correcciones', 'success', 6000);
      await this.load();
    } catch (e) {
      button.classList.remove('btn-loading');
      Toast.show(UI.esc(e.message), 'error', 7000);
    }
  },
};
