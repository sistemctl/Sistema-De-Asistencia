/* access.js — Terminales de solo acceso: quién entra por cada puerta e historial */

/* Pestaña «Quién entra» de la pantalla Biométricos */
const DoorRules = {
  request: 0,

  async render(content, device) {
    this.device = device;
    content.innerHTML = '<div class="skeleton sk-kpi"></div>';
    try {
      const [saved, departments, employees] = await Promise.all([
        API.get(`/api/device/devices/${device.id}/access`), API.get('/api/employees/departments', true), UI.allEmployees('&is_active=true')]);
      if (!saved || this.device !== device || !content.isConnected) return;
      Object.assign(this, { departments, employees, result: saved, byId: new Map(employees.map(e => [e.id, e])),
        rules: { department_ids: saved.department_ids, allowed_ids: saved.allowed_ids, blocked_ids: saved.blocked_ids } });
      this.saved = this.key();
    } catch (e) {
      content.innerHTML = `<div class="notice">${UI.esc(e.message)}</div>`;
      return;
    }
    const staff = id => this.employees.filter(e => e.department_id === id).length;
    const without = staff(null);
    content.innerHTML = `
      <div class="list-head">
        <p>Solo estas personas quedan guardadas en <strong>${UI.esc(device.name)}</strong> y pueden abrir la puerta, a cualquier hora.</p>
        <div class="list-head-actions"><button class="btn btn-primary" id="doorSave" disabled>Guardar permisos</button></div>
      </div>
      ${without ? `<div class="notice">${without} ${without === 1 ? 'empleado activo no tiene' : 'empleados activos no tienen'} departamento, así que no ${without === 1 ? 'entra' : 'entran'} por esa vía. Asígnalo en <a href="#employees">Empleados</a> o dales un permiso individual aquí.</div>` : ''}
      <div class="grid-2 door-grid">
        <section class="card rule-group">
          <h3>Departamentos</h3>
          <p>Entra todo su personal activo. Si alguien cambia de departamento, su permiso cambia solo.</p>
          <div class="check-grid">${this.departments.map(d => `<label><input type="checkbox" value="${d.id}" data-dept ${this.rules.department_ids.includes(d.id) ? 'checked' : ''}><span>${UI.esc(d.name)} <span class="cell-muted">(${staff(d.id)})</span></span></label>`).join('')}</div>
        </section>
        <section class="card rule-group">
          <h3>Excepciones por persona</h3>
          <p>Un permiso deja entrar a alguien de otro departamento. Un bloqueo siempre gana.</p>
          <div class="field"><label for="doorSearch">Empleado</label>${UI.picker('doorSearch', 'doorEmployee', this.employees)}</div>
          <div class="door-buttons">
            <button type="button" class="btn btn-secondary" onclick="DoorRules.add('allowed_ids')">Dar permiso</button>
            <button type="button" class="btn btn-secondary" onclick="DoorRules.add('blocked_ids')">Bloquear</button>
          </div>
          <div id="doorExceptions"></div>
        </section>
      </div>
      <section class="card door-people" id="doorPeople" aria-live="polite"></section>`;
    content.querySelectorAll('[data-dept]').forEach(box => box.addEventListener('change', () => {
      this.rules.department_ids = [...content.querySelectorAll('[data-dept]:checked')].map(b => Number(b.value));
      this.changed();
    }));
    document.getElementById('doorSave').onclick = () => this.save();
    this.paintExceptions();
    this.paintPeople();
  },

  key() { return JSON.stringify(['department_ids', 'allowed_ids', 'blocked_ids'].map(k => [...this.rules[k]].sort((a, b) => a - b))); },

  add(kind) {
    const id = Number(document.getElementById('doorEmployee').value);
    if (!id) return Toast.show('Elige un empleado', 'warning');
    for (const k of ['allowed_ids', 'blocked_ids']) this.rules[k] = this.rules[k].filter(i => i !== id);
    this.rules[kind].push(id);
    const search = document.getElementById('doorSearch');
    search.value = '';
    UI.filterPicker('doorEmployee', '');
    this.changed();
  },

  drop(kind, id) {
    this.rules[kind] = this.rules[kind].filter(i => i !== id);
    this.changed();
  },

  paintExceptions() {
    const names = { allowed_ids: ['Con permiso individual', 'green'], blocked_ids: ['Bloqueados', 'red'] };
    document.getElementById('doorExceptions').innerHTML = Object.entries(names).map(([kind, [title, color]]) => !this.rules[kind].length ? '' : `
      <h4 class="sheet-title">${title}</h4>
      <div class="door-chips">${this.rules[kind].map(id => {
        const name = UI.name(this.byId.get(id)?.full_name) || 'Empleado inactivo';
        return `<span class="badge badge-${color}">${UI.esc(name)}<button type="button" onclick="DoorRules.drop('${kind}', ${id})" aria-label="Quitar a ${UI.esc(name)}">×</button></span>`;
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
    const state = p => pending ? '' : p.synced && !p.error ? '<span class="badge badge-green">En el equipo</span>'
      : `<span class="badge badge-${p.synced ? 'yellow' : 'gray'}">${p.synced ? 'Revisar' : 'Falta enviar'}</span>${p.error ? `<div class="cell-note">${UI.esc(p.error)}</div>` : ''}`;
    document.getElementById('doorPeople').innerHTML = `
      <h3>${people.length === 1 ? 'Entra 1 persona' : `Entran ${people.length} personas`}${pending ? ' <span class="badge badge-yellow">Sin guardar</span>' : ''}</h3>
      ${pending ? line('Se agregan', added, 'door-added') + line('Se retiran', removed, 'door-removed') : ''}
      ${!pending && left.length ? `<div class="notice"><strong>Todavía pueden entrar sin permiso (${left.length}):</strong> ${UI.esc(left.slice(0, 12).join(', '))}${left.length > 12 ? '…' : ''}. ${this.device.is_active === false ? 'Se corrige al completar o activar el equipo.' : 'Se corrige cuando el equipo vuelva a responder.'}</div>` : ''}
      ${people.length ? UI.table([
        ['Persona', p => `<strong>${UI.esc(p.name)}</strong><div class="cell-note">${UI.esc(p.code)}${p.no_credential ? ' · Sin foto ni tarjeta: solo podrá entrar si tiene huella' : ''}</div>`],
        ['Departamento', p => UI.esc(p.department || 'Sin departamento'), 'hide-mobile'],
        ['Entra por', p => p.reason === 'Permiso individual' ? 'Permiso individual' : 'Departamento'],
        ...(pending ? [] : [['Estado', state]]),
      ], people) : UI.empty('Nadie puede entrar todavía', 'Elige un departamento o da un permiso individual.')}`;
  },

  save() {
    const { people, added, removed } = this.result, paused = this.device.is_active === false;
    const text = `Entrarán ${people.length} ${people.length === 1 ? 'persona' : 'personas'}. Se agregan ${added.length} y se retiran ${removed.length}. ${paused ? 'Se aplicará al completar o activar el equipo.' : 'Se aplica ahora mismo en la puerta.'}`;
    Modal.confirm(`Guardar permisos de ${UI.esc(this.device.name)}`, text, async () => {
      const save = document.getElementById('doorSave');
      try {
        this.result = await API.put(`/api/device/devices/${this.device.id}/access`, this.rules);
        this.saved = this.key();
        save.disabled = true;
        this.paintPeople();
        Toast.show(paused ? 'Permisos guardados' : 'Permisos guardados. Enviando a la puerta…', 'success');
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

/* Pantalla «Accesos» */
const AccessPage = {
  page: 1,

  async render() {
    this.page = 1;
    document.getElementById('pageContent').innerHTML = `
      <div class="filter-bar">
        <div class="field wide"><label for="acSearch">Persona</label><input type="text" id="acSearch" placeholder="Nombre o código"></div>
        ${UI.filterSheet(`
        ${UI.rangeField('acDates', 'last7')}
        <div class="field"><label for="acDoor">Puerta</label><select id="acDoor"><option value="">Todas</option></select></div>
        <div class="field"><label for="acDept">Departamento</label><select id="acDept"><option value="">Todos</option></select></div>`, 'AccessPage.clearFilters()')}
        <div class="filter-actions hide-mobile"><button class="btn btn-secondary" data-clear hidden onclick="AccessPage.clearFilters()">Limpiar</button></div>
        <div class="filter-end"><button class="btn btn-primary" id="acExport">${Icons.download()} Descargar Excel</button></div>
      </div>
      <div class="table-card">
        <div class="table-wrap"><table class="table-auto line-list">
          <thead><tr><th>Persona</th><th class="hide-mobile">Departamento</th><th>Puerta</th><th>Fecha y hora</th><th>Medio</th></tr></thead>
          <tbody id="acTable">${UI.skeletonRows(8, 5)}</tbody>
        </table></div>
        <div class="pagination" id="acPag"></div>
      </div>
      <p class="cell-muted door-foot">Este historial solo dice quién abrió cada puerta. No cuenta para la asistencia, las tardanzas ni las horas.</p>`;
    let timer;
    const reload = () => { this.page = 1; this.load(); };
    document.getElementById('acSearch').addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(reload, 300); });
    UI.initRange('acDates', 'last7', reload, { maxDate: 'today' });
    ['acDoor', 'acDept'].forEach(id => document.getElementById(id).addEventListener('change', reload));
    document.getElementById('acExport').onclick = e => this.export(e.currentTarget);
    this.load();
    for (const [id, path] of [['acDoor', '/api/access/doors'], ['acDept', '/api/employees/departments']]) {
      API.get(path).then(items => document.getElementById(id)?.insertAdjacentHTML('beforeend', UI.options(items || []))).catch(console.warn);
    }
  },

  clearFilters() {
    for (const [id, value] of Object.entries({ acSearch: '', acDoor: '', acDept: '' })) document.getElementById(id).value = value;
    UI.setRange('acDates', 'last7');
    this.go(1);
  },

  params() {
    const value = id => document.getElementById(id).value.trim();
    const all = { search: value('acSearch'), date_from: UI.range('acDates').from, date_to: UI.range('acDates').to, device_id: value('acDoor'), department_id: value('acDept') };
    return new URLSearchParams(Object.entries(all).filter(([, v]) => v));
  },

  async load() {
    if (!document.getElementById('acTable')) return;
    UI.syncFilters();
    const size = 50, params = this.params(), request = this.request = (this.request || 0) + 1;
    params.set('skip', (this.page - 1) * size);
    params.set('limit', size);
    try {
      const data = await API.get(`/api/access?${params}`), body = document.getElementById('acTable');
      if (!body || !data || request !== this.request) return;
      body.innerHTML = data.items.map(r => `
        <tr>
          <td><strong>${UI.esc(UI.name(r.name) || 'No está en el sistema')}</strong><div class="cell-note">${UI.esc(r.code)}</div></td>
          <td class="hide-mobile">${UI.esc(r.department || '—')}</td>
          <td>${UI.esc(r.door || 'Equipo quitado')}</td>
          <td class="cell-date">${UI.dateTime(r.event_time)}</td>
          <td class="line-end">${UI.method(r.auth_method)}</td>
        </tr>`).join('') || `<tr><td colspan="5">${UI.empty('Sin accesos', 'Prueba con otras fechas o borra los filtros.')}</td></tr>`;
      document.getElementById('acPag').innerHTML = data.total > size ? UI.pagination({ total: data.total, page: this.page, pages: Math.ceil(data.total / size) }, 'AccessPage.go') : '';
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  go(page) { AccessPage.page = page; AccessPage.load(); },

  async export(button) {
    button.classList.add('btn-loading');
    try { await UI.download(`/api/access/excel?${this.params()}`, `accesos_${UI.isoDate()}.xlsx`); } catch (e) { Toast.show(UI.esc(e.message), 'error'); }
    button.classList.remove('btn-loading');
  },
};
