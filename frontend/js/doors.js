/* doors.js — Puertas: personal autorizado, permisos de todas las puertas juntas y accesos sin marcación. Se descarga al abrir una de esas pestañas */

const doorRules = saved => ({ department_ids: [...saved.department_ids], position_ids: [...saved.position_ids], allowed_ids: [...saved.allowed_ids], blocked_ids: [...saved.blocked_ids], until: { ...saved.until } });
const doorKey = rules => JSON.stringify([...['department_ids', 'position_ids', 'allowed_ids', 'blocked_ids'].map(k => [...rules[k]].sort((a, b) => a - b)), Object.entries(rules.until).sort()]);

/* Pestaña «Personal autorizado» de una terminal de solo acceso */
const DoorRules = {
  request: 0,

  async render(content, device) {
    this.device = device;
    content.innerHTML = '<div class="skeleton sk-kpi"></div>';
    try {
      const [saved, departments, positions, employees] = await Promise.all([
        API.get(`/api/device/devices/${device.id}/access`), API.get('/api/employees/departments', true), API.get('/api/employees/positions', true), UI.allEmployees('&is_active=true')]);
      if (!saved || this.device !== device || !content.isConnected) return;
      Object.assign(this, { departments, positions, employees, result: saved, byId: new Map(employees.map(e => [e.id, e])),
        rules: doorRules(saved) });
      this.saved = this.key();
    } catch (e) {
      content.innerHTML = `<div class="notice">${UI.esc(e.message)}</div>`;
      return;
    }
    const staff = (key, id) => this.employees.filter(e => e[key] === id).length, without = staff('department_id', null), chosen = this.rules.position_ids.length;
    const boxes = (list, key, field) => `<div class="check-grid">${list.map(d => `<label><input type="checkbox" value="${d.id}" data-rule="${key}" ${this.rules[key].includes(d.id) ? 'checked' : ''}><span>${UI.esc(d.name)} <span class="cell-muted">(${staff(field, d.id)})</span></span></label>`).join('')}</div>`;
    content.innerHTML = `
      <div class="list-head">
        <p>Solo el personal autorizado se registra en <strong>${UI.esc(device.name)}</strong> y puede abrir la puerta, a cualquier hora.</p>
        <div class="list-head-actions"><button class="btn btn-primary" id="doorSave" disabled>Guardar permisos</button></div>
      </div>
      ${without ? `<div class="notice">${without} ${without === 1 ? 'empleado activo no tiene' : 'empleados activos no tienen'} departamento y no ${without === 1 ? 'recibe' : 'reciben'} autorización por esta vía. Asígnalo en <a href="${Route.href('employees')}">Empleados</a> o registra aquí un permiso individual.</div>` : ''}
      <div class="grid-2 door-grid">
        <section class="card rule-group">
          <h3>Departamentos</h3>
          <p>Autoriza a todo su personal activo. El permiso se actualiza si el empleado cambia de departamento.</p>
          ${boxes(this.departments, 'department_ids', 'department_id')}
          <details class="door-positions" ${chosen ? 'open' : ''}><summary>También por cargo${chosen ? ` (${chosen})` : ''}</summary>
            <p>Autoriza a quienes tienen ese cargo, sin importar su departamento.</p>
            ${this.positions.length ? boxes(this.positions, 'position_ids', 'position_id') : '<p class="cell-muted">Aún no hay cargos.</p>'}</details>
        </section>
        <section class="card rule-group">
          <h3>Excepciones por empleado</h3>
          <p>El permiso autoriza a un empleado de otro departamento. El bloqueo siempre prevalece.</p>
          <div class="field"><label for="doorSearch">Empleado</label>${UI.picker('doorSearch', 'doorEmployee', this.employees)}</div>
          <div class="field"><label for="doorUntil">Último día (opcional)</label><input type="date" id="doorUntil" min="${UI.isoDate()}"><div class="field-hint">Al terminar ese día se retira solo de la puerta. Sin fecha, el permiso no termina.</div></div>
          <div class="door-buttons">
            <button type="button" class="btn btn-secondary" onclick="DoorRules.add('allowed_ids')">Dar permiso</button>
            <button type="button" class="btn btn-secondary" onclick="DoorRules.add('blocked_ids')">Bloquear</button>
          </div>
          <div id="doorExceptions"></div>
        </section>
      </div>
      <section class="card door-people" id="doorPeople" aria-live="polite"></section>`;
    content.querySelectorAll('[data-rule]').forEach(box => box.addEventListener('change', () => {
      const key = box.dataset.rule;
      this.rules[key] = [...content.querySelectorAll(`[data-rule="${key}"]:checked`)].map(b => Number(b.value));
      this.changed();
    }));
    document.getElementById('doorSave').onclick = () => this.save();
    this.paintExceptions();
    this.paintPeople();
  },

  key() { return doorKey(this.rules); },

  add(kind) {
    const id = Number(document.getElementById('doorEmployee').value);
    if (!id) return Toast.show('Elige un empleado', 'warning');
    const until = document.getElementById('doorUntil');
    if (kind === 'allowed_ids' && until.value && until.value < UI.isoDate()) return Toast.show('El último día no puede ser un día pasado', 'warning');
    for (const k of ['allowed_ids', 'blocked_ids']) this.rules[k] = this.rules[k].filter(i => i !== id);
    this.rules[kind].push(id);
    delete this.rules.until[id];
    if (kind === 'allowed_ids' && until.value) this.rules.until[id] = until.value;
    until.value = '';
    const search = document.getElementById('doorSearch');
    search.value = '';
    UI.filterPicker('doorEmployee', '');
    this.changed();
  },

  drop(kind, id) {
    this.rules[kind] = this.rules[kind].filter(i => i !== id);
    delete this.rules.until[id];
    this.changed();
  },

  paintExceptions() {
    const names = { allowed_ids: ['Con permiso individual', 'green'], blocked_ids: ['Bloqueados', 'red'] };
    document.getElementById('doorExceptions').innerHTML = Object.entries(names).map(([kind, [title, color]]) => !this.rules[kind].length ? '' : `
      <h4 class="sheet-title">${title}</h4>
      <div class="door-chips">${this.rules[kind].map(id => {
        const name = UI.name(this.byId.get(id)?.full_name) || 'Empleado inactivo';
        return `<span class="badge badge-${color}">${UI.esc(name)}${this.rules.until[id] ? `, hasta el ${UI.shortDate(this.rules.until[id])}` : ''}<button type="button" onclick="DoorRules.drop('${kind}', ${id})" aria-label="Quitar a ${UI.esc(name)}">×</button></span>`;
      }).join('')}</div>`).join('');
  },

  async changed() {
    this.paintExceptions();
    const save = document.getElementById('doorSave'), request = ++this.request;
    save.disabled = true;
    try {
      const result = await API.post(`/api/device/devices/${this.device.id}/access/preview`, this.rules);
      if (request !== this.request || !save.isConnected) return; // hubo otro cambio después
      this.result = result;
      this.paintPeople();
      save.disabled = this.key() === this.saved;
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  paintPeople() {
    const { people, added, removed, to_withdraw: left } = this.result, pending = this.key() !== this.saved;
    const line = (title, names, cls) => names.length ? `<p class="${cls}"><strong>${title} (${names.length}):</strong> ${UI.esc(names.slice(0, 12).join(', '))}${names.length > 12 ? ` y ${names.length - 12} más` : ''}</p>` : '';
    const state = p => pending ? '' : p.synced && !p.error ? '<span class="badge badge-green">Sincronizado</span>'
      : `<span class="badge badge-${p.synced ? 'yellow' : 'gray'}">${p.synced ? 'Verificar' : 'Pendiente de sincronizar'}</span>${p.error ? `<div class="cell-note">${UI.esc(p.error)}</div>` : ''}`;
    document.getElementById('doorPeople').innerHTML = `
      <h3>${people.length === 1 ? '1 empleado autorizado' : `${people.length} empleados autorizados`}${pending ? ' <span class="badge badge-yellow">Sin guardar</span>' : ''}</h3>
      ${pending ? line('Se agregan', added, 'door-added') + line('Se retiran', removed, 'door-removed') : ''}
      ${!pending && left.length ? `<div class="notice"><strong>Conservan acceso sin autorización (${left.length}):</strong> ${UI.esc(left.slice(0, 12).join(', '))}${left.length > 12 ? '…' : ''}. ${this.device.is_active === false ? 'Se corrige al sincronizar o activar la terminal.' : 'Se corrige cuando la terminal recupere la conexión.'}</div>` : ''}
      ${people.length ? UI.table([
        ['Empleado', p => `<strong>${UI.esc(p.name)}</strong><div class="cell-note">${UI.esc(p.code)}${p.no_credential ? ' · Sin rostro ni tarjeta: solo podrá acceder si tiene huella' : ''}</div>`],
        ['Departamento', p => UI.esc(p.department || 'Sin departamento'), 'hide-mobile'],
        ['Autorización', p => p.until ? `Permiso individual<div class="cell-note">Hasta el ${UI.shortDate(p.until)}</div>` : p.reason.replace('Por su ', '').replace(/^./, c => c.toUpperCase())],
        ...(pending ? [] : [['Estado', state]]),
      ], people) : UI.empty('Sin personal autorizado', 'Selecciona un departamento o un cargo, o asigna un permiso individual.')}`;
  },

  save() {
    const { people, added, removed } = this.result, paused = this.device.is_active === false;
    const text = `${people.length} ${people.length === 1 ? 'empleado autorizado' : 'empleados autorizados'}. Se agregan ${added.length} y se retiran ${removed.length}. ${paused ? 'Se aplicará al sincronizar o activar la terminal.' : 'Se aplica de inmediato en la puerta.'}`;
    Modal.confirm(`Guardar permisos de ${UI.esc(this.device.name)}`, text, async () => {
      const save = document.getElementById('doorSave');
      try {
        this.result = await API.put(`/api/device/devices/${this.device.id}/access`, this.rules);
        this.saved = this.key();
        save.disabled = true;
        this.paintPeople();
        Toast.show(paused ? 'Permisos guardados' : 'Permisos guardados. Sincronizando con la terminal…', 'success');
        if (!paused) this.follow();
      } catch (e) {
        Toast.show(UI.esc(e.message), 'error');
      }
    }, 'warning');
  },

  // Tras guardar, actualiza el estado de la lista cuando la puerta termina de recibirla
  async follow(tries = 40) {
    const device = this.device, box = document.getElementById('doorPeople');
    while (tries-- > 0 && box.isConnected && this.key() === this.saved) {
      await new Promise(r => setTimeout(r, 1500));
      const job = await API.get(`/api/device/devices/${device.id}/send`).catch(() => null);
      if (job?.status === 'running') continue;
      const result = await API.get(`/api/device/devices/${device.id}/access`).catch(() => null);
      if (result && box.isConnected && this.device === device && this.key() === this.saved) { this.result = result; this.paintPeople(); }
      return;
    }
  },
};

/* Pestaña «Permisos por puerta»: qué departamentos y cargos entran por cada una */
const DoorMatrix = {
  view: 'department_ids',

  async render(content) {
    content.innerHTML = '<div class="skeleton sk-kpi"></div>';
    try {
      const [devices, departments, positions, employees] = await Promise.all([API.get('/api/device/devices'), API.get('/api/employees/departments', true), API.get('/api/employees/positions', true), UI.allEmployees('&is_active=true')]);
      const doors = devices.filter(d => d.purpose === 'access');
      const saved = await Promise.all(doors.map(d => API.get(`/api/device/devices/${d.id}/access`)));
      if (!content.isConnected) return;
      this.lists = { department_ids: departments, position_ids: positions };
      this.employees = employees;
      this.doors = doors.map((d, i) => ({ id: d.id, name: d.name || `Terminal ${d.id}`, active: d.is_active !== false, rules: doorRules(saved[i]), saved: doorKey(doorRules(saved[i])) }));
    } catch (e) {
      content.innerHTML = `<div class="notice">${UI.esc(e.message)}</div>`;
      return;
    }
    if (!this.doors.length) { content.innerHTML = UI.empty('Aún no hay puertas', 'Se agregan en Terminales biométricas, como terminal de solo acceso.'); return; }
    content.innerHTML = `
      <div class="list-head">
        <div class="segmented" role="group" aria-label="Autorizar por"><button type="button" data-view="department_ids">Departamentos</button><button type="button" data-view="position_ids">Cargos</button></div>
        <div class="list-head-actions"><button class="btn btn-primary" id="dmSave" disabled>Guardar permisos</button></div>
      </div>
      <div class="table-card"><div class="table-wrap table-scroll"><table class="table-auto door-matrix" id="dmTable"></table></div></div>
      <p class="cell-muted door-foot">Un empleado entra si lo autoriza su departamento, su cargo o un permiso individual. Un bloqueo individual siempre prevalece.</p>`;
    content.querySelectorAll('[data-view]').forEach(b => b.addEventListener('click', () => { this.view = b.dataset.view; this.paint(); }));
    document.getElementById('dmTable').addEventListener('change', e => this.toggle(e.target));
    document.getElementById('dmSave').onclick = e => this.review(e.currentTarget);
    this.paint();
  },

  paint() {
    document.querySelectorAll('[data-view]').forEach(b => { b.classList.toggle('active', b.dataset.view === this.view); b.setAttribute('aria-pressed', String(b.dataset.view === this.view)); });
    const field = this.view === 'department_ids' ? 'department_id' : 'position_id', list = this.lists[this.view];
    const staff = id => this.employees.filter(e => e[field] === id).length;
    const single = d => d.rules.allowed_ids.length + d.rules.blocked_ids.length;
    document.getElementById('dmTable').innerHTML = `
      <thead><tr><th>${this.view === 'department_ids' ? 'Departamento' : 'Cargo'}</th>${this.doors.map(d => `<th>${UI.esc(d.name)}${d.active ? '' : '<div class="cell-note">En pausa</div>'}</th>`).join('')}</tr></thead>
      <tbody>${list.map(x => `<tr><th scope="row">${UI.esc(x.name)} <span class="cell-muted">(${staff(x.id)})</span></th>${this.doors.map((d, i) =>
        `<td><label><input type="checkbox" data-door="${i}" value="${x.id}" ${d.rules[this.view].includes(x.id) ? 'checked' : ''} aria-label="${UI.esc(x.name)} entra por ${UI.esc(d.name)}"></label></td>`).join('')}</tr>`).join('')}</tbody>
      <tfoot><tr><th scope="row">Excepciones individuales</th>${this.doors.map(d => `<td><button type="button" class="link-btn" onclick="DoorMatrix.open(${d.id})" aria-label="Ver las excepciones de ${UI.esc(d.name)}">${single(d) || 'Ninguna'}</button></td>`).join('')}</tr></tfoot>`;
    this.mark();
  },

  toggle(box) {
    const door = this.doors[box.dataset.door], id = Number(box.value);
    door.rules[this.view] = door.rules[this.view].filter(i => i !== id);
    if (box.checked) door.rules[this.view].push(id);
    this.mark();
  },

  changed() { return this.doors.filter(d => doorKey(d.rules) !== d.saved); },
  mark() { document.getElementById('dmSave').disabled = !this.changed().length; },
  open(id) { DevicePage.deviceId = id; Route.go('device/access_people'); },

  /* Antes de guardar: cuántos entran y salen de cada puerta */
  async review(button) {
    const doors = this.changed();
    button.classList.add('btn-loading');
    try {
      const results = await Promise.all(doors.map(d => API.post(`/api/device/devices/${d.id}/access/preview`, d.rules)));
      const text = doors.map((d, i) => `${UI.esc(d.name)}: se agregan ${results[i].added.length} y se retiran ${results[i].removed.length}. Quedan ${results[i].people.length} autorizados${d.active ? '' : ' (en pausa)'}.`).join('<br>');
      Modal.confirm('Guardar permisos de las puertas', `${text}<br>En las puertas activas se aplica de inmediato.`, () => this.save(doors), 'warning');
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    }
    button.classList.remove('btn-loading');
  },

  async save(doors) {
    const failed = [];
    for (const d of doors) {
      const key = doorKey(d.rules);
      try { await API.put(`/api/device/devices/${d.id}/access`, d.rules); d.saved = key; } catch (e) { failed.push(`${UI.esc(d.name)}: ${UI.esc(e.message)}`); }
    }
    if (document.getElementById('dmSave')) this.mark();
    if (failed.length) Toast.show(`No se guardó todo. ${failed.join(' ')}`, 'error', 9000);
    else Toast.show('Permisos guardados. Sincronizando con las puertas activas…', 'success');
  },
};

/* Pestaña «Sin marcación de entrada»: quién abrió una puerta y no marcó en las horas anteriores */
const NoEntryPage = {
  page: 1,

  render(content) {
    this.page = 1;
    content.innerHTML = `
      <div class="filter-bar">
        <div class="field wide"><label for="neSearch">Empleado</label><input type="text" id="neSearch" placeholder="Nombre o código"></div>
        ${UI.filterSheet(`
        ${UI.rangeField('neDates', 'last7')}
        <div class="field"><label for="neDept">Departamento</label><select id="neDept"><option value="">Todos</option></select></div>`, 'NoEntryPage.clearFilters()')}
        <div class="filter-actions hide-mobile"><button class="btn btn-secondary" data-clear hidden onclick="NoEntryPage.clearFilters()">Limpiar</button></div>
      </div>
      <div id="neWaiting"></div>
      <div class="table-card">
        <div class="table-wrap"><table class="table-auto line-list">
          <thead><tr><th>Empleado</th><th class="hide-mobile">Departamento</th><th>Abrió la puerta</th><th>Marcaciones ese día</th><th class="cell-actions"><span class="sr-only">Acciones</span></th></tr></thead>
          <tbody id="neTable">${UI.skeletonRows(5, 5)}</tbody>
        </table></div>
        <div class="pagination" id="nePag"></div>
      </div>
      <p class="cell-muted door-foot">Abrieron una puerta sin tener ninguna marcación de asistencia en las 16 horas anteriores ni en la hora siguiente. Es un aviso para revisar: no cambia la asistencia ni registra marcaciones.</p>`;
    let timer;
    const reload = () => { this.page = 1; this.load(); };
    document.getElementById('neSearch').addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(reload, 300); });
    UI.initRange('neDates', 'last7', reload, { maxDate: 'today' });
    document.getElementById('neDept').addEventListener('change', reload);
    API.get('/api/employees/departments').then(items => document.getElementById('neDept')?.insertAdjacentHTML('beforeend', UI.options(items || []))).catch(console.warn);
    return this.load();
  },

  clearFilters() {
    for (const id of ['neSearch', 'neDept']) document.getElementById(id).value = '';
    UI.setRange('neDates', 'last7');
    this.go(1);
  },

  go(page) { NoEntryPage.page = page; NoEntryPage.load(); },

  async load() {
    if (!document.getElementById('neTable')) return;
    UI.syncFilters();
    const range = UI.range('neDates'), request = this.request = (this.request || 0) + 1, value = id => document.getElementById(id).value.trim();
    if (!range.from) return;
    const all = { date_from: range.from, date_to: range.to, search: value('neSearch'), department_id: value('neDept'), page: this.page };
    const body = document.getElementById('neTable');
    try {
      const data = await API.get(`/api/access/no-entry?${new URLSearchParams(Object.entries(all).filter(([, v]) => v))}`);
      if (!data || request !== this.request || !body.isConnected) return;
      this.items = data.items;
      const hour = at => new Date(at).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit', hour12: false });
      const action = Auth.can('attendance.edit') ? 'Registrar marcación' : Auth.can('corrections.request') ? 'Pedir corrección' : '';
      document.getElementById('neWaiting').innerHTML = data.waiting.length ? `<div class="notice">${UI.esc(data.waiting.join(', '))} no tiene conexión: pueden faltar marcaciones por descargar.</div>` : '';
      body.innerHTML = data.items.map((r, i) => `
        <tr>
          <td><strong>${UI.esc(UI.name(r.name))}</strong><div class="cell-note">${UI.esc(r.code)}</div></td>
          <td class="hide-mobile">${UI.esc(r.department || 'Sin departamento')}</td>
          <td>${UI.dateTime(r.first)}<div class="cell-note">${UI.esc(r.door || 'Terminal eliminada')}${r.times > 1 ? `, ${r.times} veces` : ''}</div></td>
          <td><span class="only-mobile">Marcaciones ese día:&nbsp;</span>${r.marks.length ? r.marks.map(hour).join(', ') : 'Ninguna'}</td>
          <td class="cell-actions review-actions">${action ? `<button class="btn btn-secondary btn-sm" onclick="NoEntryPage.fix(${i})">${action}</button>` : ''}</td>
        </tr>`).join('') || `<tr><td colspan="5">${UI.empty('Nada por revisar', 'Todos los que abrieron una puerta tienen su marcación de asistencia.')}</td></tr>`;
      document.getElementById('nePag').innerHTML = data.pages > 1 ? UI.pagination(data, 'NoEntryPage.go') : '';
    } catch (e) {
      if (body.isConnected) body.innerHTML = `<tr><td colspan="5">${UI.empty('No se pudo cargar', UI.esc(e.message))}</td></tr>`;
    }
  },

  fix(i) {
    const r = this.items[i], about = { employee_id: r.employee_id, name: r.name, date: r.date, type: 'entry', hint: `Abrió ${r.door || 'una puerta'} a las ${r.first.slice(11, 16)}. Escribe la hora real de su entrada.` };
    if (Auth.can('attendance.edit')) AttendancePage.openManualPunchModal({ ...about, done: () => this.load() });
    else askCorrection({ ...about, kind: 'mark' });
  },
};
