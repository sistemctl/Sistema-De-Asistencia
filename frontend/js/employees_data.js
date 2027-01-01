/* employees_data.js — Completar datos con Excel y desactivar a varios empleados sin marcaciones */

const EmployeeData = {
  // ── Completar con Excel ────────────────────────────────────────────────────
  open() {
    this.file = null;
    Modal.open('Completar datos con Excel', `
      <p class="form-intro">Asigna departamento, cargo y horario a muchos empleados a la vez. No crea ni elimina empleados, y una celda vacía no borra nada.</p>
      <h4 class="sheet-title">1. Descarga el archivo</h4>
      <div class="choices">
        <label class="choice"><input type="radio" name="edWho" value="" checked><span>Empleados con datos incompletos<small>Los activos sin departamento, cargo u horario.</small></span></label>
        <label class="choice"><input type="radio" name="edWho" value="true"><span>Todos los empleados activos<small>Para revisar también los datos que ya tienen.</small></span></label>
      </div>
      <button class="btn btn-secondary" id="edDownload" style="margin-top:12px">${Icons.download()} Descargar Excel</button>
      <h4 class="sheet-title">2. Llénalo y cárgalo aquí</h4>
      <div class="field"><label for="edFile">Archivo de Excel</label><input type="file" id="edFile" accept=".xlsx"><div class="field-hint">Verás qué cambiaría antes de guardar.</div></div>`,
      '<button class="btn btn-secondary" onclick="Modal.close()">Cerrar</button><button class="btn btn-primary" id="edReview">Revisar archivo</button>');
    document.getElementById('edDownload').onclick = e => this.busy(e.currentTarget, () =>
      UI.download(`/api/employees/data/excel${document.querySelector('[name=edWho]:checked').value ? '?everyone=true' : ''}`, `completar_datos_${UI.isoDate()}.xlsx`));
    document.getElementById('edReview').onclick = e => {
      this.file = document.getElementById('edFile').files[0];
      if (!this.file) return Toast.show('Elige el archivo de Excel', 'warning');
      this.busy(e.currentTarget, async () => this.preview(await this.send()));
    };
  },

  async busy(button, run) {
    button.classList.add('btn-loading');
    try { await run(); } catch (e) { Toast.show(UI.esc(e.message), 'error', 7000); }
    button.classList.remove('btn-loading');
  },

  send(signature = '') {
    const body = new FormData();
    body.append('file', this.file);
    body.append('signature', signature);
    return API.postForm('/api/employees/data/excel', body);
  },

  preview(r) {
    if (!r) return;
    const n = r.changes.length, count = (v, one, many) => `${v.toLocaleString('es-CO')} ${v === 1 ? one : many}`;
    const value = text => text ? UI.esc(text) : '<span class="cell-muted">sin asignar</span>';
    const schedules = r.changes.filter(c => c.fields.some(f => f.field === 'schedule_id')).length;
    Modal.open('Revisa los cambios', `
      <p class="form-intro"><strong>${n ? `${count(n, 'empleado cambiará', 'empleados cambiarán')}.` : 'No hay cambios por guardar.'}</strong>
        ${r.same ? `${count(r.same, 'fila queda igual', 'filas quedan iguales')}.` : ''} ${r.errors.length ? `${count(r.errors.length, 'problema no se guardará', 'problemas no se guardarán')}.` : ''}</p>
      ${schedules ? `<div class="notice"><strong>${count(schedules, 'empleado cambia', 'empleados cambian')} de horario.</strong> Su asistencia de meses anteriores también se recalcula con el horario nuevo.</div>` : ''}
      ${r.errors.length ? `<h4 class="sheet-title">Filas con problemas</h4>${UI.table([['Fila', 'row', 'num'], ['Empleado', e => `${UI.esc(UI.name(e.name) || '—')}<div class="cell-note">${UI.esc(e.code)}</div>`], ['Problema', 'problem']], r.errors)}` : ''}
      ${n ? `<h4 class="sheet-title">Cambios</h4>${UI.table([['Empleado', c => `<span class="cell-strong">${UI.esc(UI.name(c.name))}</span><div class="cell-note">${UI.esc(c.code)}</div>`],
        ['Cambio', c => c.fields.map(f => `<div>${f.label}: ${value(f.old)} → <strong>${UI.esc(f.new)}</strong></div>`).join('')]], r.changes)}` : ''}`,
      `<button class="btn btn-secondary" onclick="EmployeeData.open()">Volver</button>${n ? `<button class="btn btn-primary" id="edSave">Guardar ${count(n, 'cambio', 'cambios')}</button>` : ''}`);
    document.getElementById('modalBox').style.maxWidth = '820px';
    if (n) document.getElementById('edSave').onclick = e => this.busy(e.currentTarget, async () => {
      const done = await this.send(r.signature);
      if (!done) return;
      Modal.close();
      Toast.show(`Datos guardados de ${count(done.updated, 'empleado', 'empleados')}`, 'success');
      EmployeesPage.loadTable();
    });
  },

  // ── Sin marcaciones recientes ──────────────────────────────────────────────
  showSilent(people) {
    this.people = people;
    const last = r => r.last_mark ? UI.shortDate(r.last_mark.slice(0, 10)) : 'Nunca';
    if (!Auth.can('employees.edit') || !people.length) return UI.openTable('Sin marcaciones recientes', [...UI.personColumns(['Departamento', 'department'], ['Cargo', 'position']), ['Última marcación', last, 'num']], people);
    Modal.open('Sin marcaciones recientes', `
      <p class="form-intro">Elige solo a quienes ya no trabajan en la clínica. Al desactivarlos no podrán marcar ni abrir puertas; su historial, su rostro y su huella se conservan.</p>
      ${UI.table([[`<input type="checkbox" id="slAll" aria-label="Elegir todos">`, r => `<input type="checkbox" class="sl-one" value="${r.id}" aria-label="Elegir a ${UI.esc(UI.name(r.full_name))}">`, 'cell-check'],
        ...UI.personColumns(['Departamento', 'department'], ['Cargo', 'position']), ['Última marcación', last, 'num']], people)}
      <div class="field" style="margin-top:16px"><label for="slDay">Último día de trabajo</label><select id="slDay">
        <option value="last_mark">El de su última marcación</option><option value="today">Hoy</option></select>
        <div class="field-hint">Salen en los reportes hasta ese día. Quien nunca marcó queda sin fecha y no sale. Se puede cambiar al editar al empleado.</div></div>`,
      '<button class="btn btn-secondary" onclick="Modal.close()">Cerrar</button><button class="btn btn-primary" id="slSave" disabled>Desactivar elegidos</button>');
    document.getElementById('modalBox').style.maxWidth = '940px';
    const all = document.getElementById('slAll'), boxes = [...document.querySelectorAll('.sl-one')], save = document.getElementById('slSave');
    const paint = () => {
      const n = boxes.filter(b => b.checked).length;
      save.disabled = !n;
      save.textContent = n ? `Desactivar ${n} ${n === 1 ? 'empleado' : 'empleados'}` : 'Desactivar elegidos';
      all.checked = n === boxes.length;
      all.indeterminate = n > 0 && n < boxes.length;
    };
    all.onchange = () => { boxes.forEach(b => { b.checked = all.checked; }); paint(); };
    boxes.forEach(b => { b.onchange = paint; });
    save.onclick = () => this.deactivate(boxes.filter(b => b.checked).map(b => parseInt(b.value)), document.getElementById('slDay').value);
  },

  deactivate(ids, day) {
    const names = this.people.filter(p => ids.includes(p.id)).map(p => UI.esc(UI.name(p.full_name)));
    const list = names.length > 8 ? `${names.slice(0, 8).join(', ')} y ${names.length - 8} más` : names.join(', ');
    document.getElementById('modalBox').style.maxWidth = ''; // la lista era más ancha
    Modal.confirm(`¿Desactivar ${ids.length} ${ids.length === 1 ? 'empleado' : 'empleados'}?`, `${list}.<br><br>No podrán marcar ni abrir puertas. No se eliminan de las terminales ni pierden su historial, y se pueden reactivar.`, async () => {
      Toast.show('Desactivando y bloqueando en las terminales…', 'info');
      try {
        const r = await API.put('/api/employees/bulk-deactivate', { employee_ids: ids, last_day: day });
        const text = `Empleados desactivados: ${r.deactivated}`;
        if (r.waiting) Toast.show(`${text}. ${r.waiting} aún ${r.waiting === 1 ? 'puede' : 'pueden'} usar alguna terminal: se bloquearán al recuperar la conexión`, 'warning', 7000);
        else Toast.show(text, 'success');
        if (document.getElementById('attentionBody')) { DashboardPage.loadAttention(); DashboardPage.loadDay?.(); }
      } catch (e) {
        Toast.show(UI.esc(e.message), 'error');
      }
    }, 'warning', 'Desactivar');
  },
};
