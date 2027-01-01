/* device.js — Estado y configuración del biométrico */

const DevicePage = {
  currentTab: 'device_status',
  pollInterval: null,
  pollUntil: 0,
  devices: [],
  deviceId: null,
  sendTimer: null,

  current() { return this.devices.find(d => d.id === this.deviceId) || this.devices[0]; },
  isMain: d => d?.id === DevicePage.devices[0]?.id,
  name: d => UI.esc(d?.name || 'Biométrico'),
  // Cada orden va siempre al equipo elegido
  url(path) { return `/api/device/${path}${path.includes('?') ? '&' : '?'}device_id=${this.current()?.id ?? ''}`; },

  async loadDevices() {
    try {
      this.devices = await API.get('/api/device/devices') || [];
    } catch (e) {
      console.error(e);
      Toast.show('No se pudo cargar la lista de biométricos', 'error');
    }
    if (!this.current()) return;
    this.deviceId = this.current().id;
    const box = document.getElementById('deviceList');
    if (!box) return;
    box.innerHTML = `
      ${this.devices.map(d => {
        const [state, cls] = d.is_active === false ? ['En pausa', 'paused'] : d.is_online ? ['En línea', 'online'] : ['Sin conexión', 'offline'];
        return `<button type="button" class="device-card ${d.id === this.deviceId ? 'active' : ''}" aria-pressed="${d.id === this.deviceId}" onclick="DevicePage.selectDevice(${d.id})">
          <strong>${this.name(d)}</strong><span class="cell-muted">${this.isDoor(d) ? 'Solo acceso' : 'Asistencia'} · ${UI.esc(d.ip_address)}</span>
          <span class="device-state ${cls}"><i></i>${state}</span></button>`;
      }).join('')}
      ${Auth.isAdmin() ? '<button type="button" class="device-card device-add" onclick="DevicePage.openAdd()"><strong>+ Agregar equipo</strong><span class="cell-muted">Para marcar o para una puerta</span></button>' : ''}`;
  },

  selectDevice(id) {
    if (id === this.deviceId) return;
    this.deviceId = id;
    this.loadDevices();
    this.paintTabs();
    this.switchTab(this.currentTab);
  },

  isDoor: d => d?.purpose === 'access',

  tabs() {
    return [['device_status', 'Estado y conexión'], ...(this.isDoor(this.current()) ? [['access_people', 'Quién entra']] : []),
      ...(Auth.isAdmin() && this.current()?.is_active !== false ? [['people', 'Por completar']] : []),
      ...(Auth.isAdmin() ? [['remote_control', 'Control remoto'], ['device_settings', 'Verificación y voz']] : []),
      ['sync_history', 'Historial']];
  },

  paintTabs() {
    document.getElementById('deviceTabs').innerHTML = UI.tabs('device', this.tabs());
  },

  async render(tab = 'device_status') {
    document.getElementById('pageContent').innerHTML = `
      <div id="deviceList" class="device-list" role="group" aria-label="Biométricos"></div>
      <div class="tabs-container" id="deviceTabs"></div>
      <div id="deviceTabContent"></div>`;
    await this.loadDevices();
    if (!document.getElementById('deviceTabContent')) return;
    this.paintTabs();
    await this.switchTab(tab);
  },

  openTab(tab) { return this.switchTab(tab); },

  async switchTab(tab) {
    if (!this.tabs().some(([id]) => id === tab)) tab = 'device_status';
    this.currentTab = tab;
    // Sincronizar el hash con la pestaña activa
    const targetHash = tab === 'device_status' ? '#device' : `#device/${tab}`;
    if (window.location.hash !== targetHash) {
      window.location.hash = targetHash.slice(1);
      return;
    }
    this.stopPolling();
    clearTimeout(this.sendTimer);
    UI.markTab(tab);

    const content = document.getElementById('deviceTabContent');
    if (!content) return;
    if (tab === 'remote_control') content.innerHTML = this.remoteHtml();
    else if (tab === 'access_people') await DoorRules.render(content, this.current());
    else if (tab === 'device_settings') await this.renderSecurity(content);
    else if (tab === 'people') await this.renderPeople(content);
    else if (tab === 'sync_history') await this.renderHistory(content);
    else await this.renderStatus(content);
  },

  // ── A quién le falta algo en el equipo ─────────────────────────────────────
  async renderPeople(content) {
    content.innerHTML = '<div class="skeleton sk-kpi"></div>';
    const id = this.deviceId;
    let r;
    try { r = await API.get(`/api/device/devices/${id}/incomplete`); } catch (e) { content.innerHTML = `<div class="notice">${UI.esc(e.message)}</div>`; return; }
    if (id !== this.deviceId || this.currentTab !== 'people') return;
    const n = v => Number(v).toLocaleString('es-CO'), door = this.isDoor(this.current()), several = this.devices.filter(d => d.is_active !== false).length > 1;
    const reasons = {
      missing: () => 'No está guardado en el equipo', not_sent: () => 'Su foto no está en el equipo', no_photo: () => 'No tiene foto en el sistema',
      rejected: p => `El equipo no aceptó su foto${p.detail ? `: ${UI.esc(p.detail.replace(/^.*?rechazó la foto: /, '').replace(/ \(código:.*$/, ''))}` : ''}`,
    };
    const row = p => `<div class="fix-row"><div><strong>${UI.esc(UI.name(p.name))}</strong><span class="cell-muted">${UI.esc(p.code)} · ${reasons[p.reason](p)}</span></div>
      <div class="fix-actions">${p.reason === 'missing' || p.reason === 'not_sent' ? `<button class="btn btn-secondary btn-sm" onclick="DevicePage.sendPeople([${p.id}], this)">Enviar</button>`
        : `${door ? '' : `<button class="btn btn-secondary btn-sm" onclick="EmployeesPage.enroll(${p.id})">Tomar rostro</button>`}<button class="btn btn-secondary btn-sm" onclick="EmployeesPage.openForm(${p.id})">${p.reason === 'rejected' ? 'Cambiar foto' : 'Poner foto'}</button>`}
        ${p.identifies || p.reason === 'missing' ? '' : p.finger_elsewhere ? `<button class="btn btn-secondary btn-sm" onclick="DevicePage.sendPeople([${p.id}], this, true)">Copiar huella</button>`
        : door ? '' : `<button class="btn btn-secondary btn-sm" onclick="EmployeesPage.enroll(${p.id}, { start: 'finger' })">Registrar huella</button>`}</div></div>`;
    const group = (title, text, people) => `<section class="card rule-group"><h3>${title} <small>${n(people.length)}</small></h3><p>${text}</p><div class="fix-list">${people.map(row).join('')}</div></section>`;
    const cannot = r.people.filter(p => !p.identifies), face = r.people.filter(p => p.identifies), ready = r.people.filter(p => ['missing', 'not_sent'].includes(p.reason)).map(p => p.id);
    const when = r.checked_at && new Date(r.checked_at).toLocaleString('es', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false });
    content.innerHTML = `
      <div class="list-head">
        <p>${when ? `Lo que había en <strong>${this.name(this.current())}</strong> el ${when}. Se revisa solo cada madrugada y se envía lo que falte.` : `<strong>${this.name(this.current())}</strong> todavía no se ha revisado.`}</p>
        <div class="list-head-actions">
          <button class="btn btn-secondary" onclick="DevicePage.reviewPeople(this)">Revisar ahora</button>
          ${ready.length ? `<button class="btn btn-primary" onclick='DevicePage.sendPeople(${JSON.stringify(ready)}, this)'>Enviar lo que falta (${n(ready.length)})</button>` : ''}
        </div>
      </div>
      <div id="deviceSend"></div>
      <div class="fix-groups">${cannot.length ? group(door ? 'No pueden entrar' : 'No pueden identificarse', 'En este equipo no tienen rostro, huella ni tarjeta.', cannot) : ''}
      ${face.length ? group('Les falta el rostro', 'Pueden identificarse de otra forma, pero no con la cara.', face) : ''}
      ${when && !r.people.length ? UI.empty('No falta nadie', 'Todas las personas de este equipo pueden identificarse con su rostro o de otra forma.') : ''}
      ${several && when ? UI.settingGroup('Huellas de los otros equipos', r.fingers_to_copy.length ? `${n(r.fingers_to_copy.length)} ${r.fingers_to_copy.length === 1 ? 'persona tiene' : 'personas tienen'} huella en otro equipo y no en este.` : 'No falta ninguna huella de los otros equipos.', [
        UI.settingRow('Copiarlas cada madrugada', 'Actívalo después de comprobar con una persona que su huella copiada funciona aquí: entre modelos distintos puede no servir.', '', 'copyFingers'),
      ]) : ''}</div>`;
    const toggle = document.getElementById('copyFingers');
    if (toggle) {
      toggle.checked = r.copy_fingerprints;
      toggle.addEventListener('change', async () => {
        try {
          await API.put(`/api/device/config?device_id=${id}`, { copy_fingerprints: toggle.checked });
          Toast.show(toggle.checked ? 'Las huellas se copiarán cada madrugada' : 'Las huellas no se copiarán solas', 'success');
        } catch (e) { toggle.checked = !toggle.checked; Toast.show(UI.esc(e.message), 'error'); }
      });
    }
    this.pollSend();
  },

  refreshPeople() {
    const content = document.getElementById('deviceTabContent');
    if (content && this.currentTab === 'people') return this.renderPeople(content);
  },

  async reviewPeople(button) {
    button.classList.add('btn-loading');
    try {
      // También los demás: así se sabe quién tiene huella en otro equipo. Si uno no responde, no importa
      const others = this.devices.filter(d => d.id !== this.deviceId && d.is_active !== false && d.is_online);
      const [own] = await Promise.allSettled([this.deviceId, ...others.map(d => d.id)].map(id => API.post(`/api/device/devices/${id}/review`, {})));
      if (own.status === 'rejected') throw own.reason;
      await this.refreshPeople();
    } catch (e) {
      button.classList.remove('btn-loading');
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  async sendPeople(ids, button, fingerprints = false) {
    button.classList.add('btn-loading');
    try {
      await API.post(`/api/device/devices/${this.deviceId}/send`, { employee_ids: ids, fingerprints });
      this.sending = true;
      await this.pollSend();
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    } finally {
      button.classList.remove('btn-loading');
    }
  },

  // ── Estado y conexión ──────────────────────────────────────────────────────
  async renderStatus(content) {
    const admin = Auth.isAdmin(), d = this.current(), paused = d?.is_active === false, several = this.devices.length > 1, door = this.isDoor(d);
    const canPause = door || this.devices.filter(x => !this.isDoor(x) && x.is_active !== false).length > 1;
    const results = '<div id="deviceReport"></div><div id="deviceSend"></div>';
    content.innerHTML = `
      ${paused ? this.setupHtml(d) + results : ''}
      <div class="list-head">
        <p>${paused ? `<strong>${this.name(d)}</strong> está en pausa: no se descargan sus ${door ? 'accesos' : 'marcas'}.` : door ? `<strong>${this.name(d)}</strong> solo abre la puerta. Sus accesos se guardan aparte y no cuentan para la asistencia.` : several ? `El sistema se conecta con <strong>${this.name(d)}</strong> y descarga las marcas nuevas.` : 'El sistema se conecta con el equipo y descarga las marcas nuevas.'}</p>
        <div class="list-head-actions device-actions">
          <button class="btn btn-secondary" id="btnCheckConnection" onclick="DevicePage.checkConnection(this)">Verificar conexión</button>
          ${admin && !paused ? `
            <button class="btn btn-secondary" id="btnHistoricSync" onclick="DevicePage.historicSync()">Importar por fechas</button>
            <button class="btn btn-primary" id="btnManualSync" onclick="DevicePage.manualSync()">Sincronizar ahora</button>` : ''}
        </div>
      </div>
      <div id="deviceKpisRow"><div class="skeleton sk-kpi"></div></div>
      <div id="deviceOfflineAlertContainer"></div>
      <div id="deviceDetail"></div>
      ${admin ? `
        <form id="deviceForm" class="device-form">
          <div class="grid-2">
            <section class="card rule-group">
              <h3>Conexión con el equipo</h3>
              <div class="field"><label for="cfgName">Nombre</label><input id="cfgName" required maxlength="80" autocomplete="off" placeholder="Por ejemplo, Entrada principal"></div>
              <div class="form-row">
                <div class="field"><label for="cfgIp">Dirección IP</label><input id="cfgIp" required autocomplete="off"></div>
                <div class="field"><label for="cfgPort">Puerto</label><input id="cfgPort" type="number" min="1" max="65535" required></div>
                <div class="field"><label for="cfgUser">Usuario del equipo</label><input id="cfgUser" required autocomplete="off"></div>
                <div class="field"><label for="cfgPass">Contraseña del equipo</label><input id="cfgPass" type="password" placeholder="Sin cambios" autocomplete="new-password"></div>
              </div>
            </section>
            <section class="card rule-group">
              <h3>Descarga automática</h3>
              ${several ? '<p>Vale para todos los equipos activos.</p>' : ''}
              ${UI.settingRow('Descargar las marcas automáticamente', 'Si la apagas, las marcas llegan únicamente al sincronizar a mano.', '', 'cfgAutoSync')}
              <div id="syncOptionsContainer">${UI.settingRow('Cada cuánto', 'Revisión completa del equipo y respaldo: las marcas llegan al instante aunque aquí diga más.', UI.unitInput('cfgInterval', 'Minutos entre descargas', 'min', 'min="1" max="60" required'))}</div>
            </section>
          </div>
          <div class="form-end"><button type="submit" class="btn btn-primary" id="btnSaveDevice" disabled>Guardar conexión</button></div>
        </form>
        ${paused ? '' : `<div class="rules rules-after">${UI.settingGroup('Personal en este equipo', '', [
          UI.settingRow('Revisar', 'Compara los usuarios del equipo con los empleados. No cambia nada.', '<button class="btn btn-secondary" onclick="DevicePage.review(this)">Revisar equipo</button>'),
          UI.settingRow('Completar lo que falte', door ? 'Envía a los autorizados que falten y retira a quien no tenga permiso.' : 'Envía solo los empleados, fotos y huellas que no tenga.', '<button class="btn btn-secondary" onclick="DevicePage.openSend()">Completar</button>'),
          canPause ? UI.settingRow('Pausar este equipo', door ? 'Deja de aplicar cambios de permisos. La puerta sigue abriendo a quienes ya están en ella.' : 'Deja de descargar sus marcas y de enviarle cambios. Puedes activarlo de nuevo.', '<button class="btn btn-secondary" onclick="DevicePage.pause()">Pausar</button>') : '',
        ])}</div>`}
        ${paused ? '' : results}` : ''}`;
    document.getElementById('deviceForm')?.addEventListener('submit', e => { e.preventDefault(); this.saveConfig(); });
    document.getElementById('cfgAutoSync')?.addEventListener('change', () => this.toggleSyncOptions());
    await Promise.all([this.loadStatus(), this.loadConfig(), admin && this.pollSend()]);
    if (this.currentTab === 'device_status' && !this.pollInterval) this.pollInterval = setInterval(() => document.getElementById('deviceKpisRow') ? document.hidden || this.loadStatus() : this.stopPolling(), 15000);
  },

  // Cómo llegan las marcas, qué hay en el equipo y cuándo no se pudo descargar
  arrival(s, d) {
    if (s.is_active === false) return ['En pausa', 'No se descarga nada'];
    if (!d.automatic) return ['A mano', 'La descarga automática está apagada'];
    if (!s.is_online) return ['En espera', 'Se descargan cuando el equipo vuelva'];
    if (d.mode === 'live') return ['Al instante', 'El equipo avisa cada marca'];
    if (d.mode === 'poll') return [`Cada ${d.poll_seconds} segundos`, 'Conectando los avisos del equipo'];
    return [d.interval === 1 ? 'Cada minuto' : `Cada ${d.interval} minutos`, 'Descarga periódica'];
  },

  detailHtml(s, d) {
    const n = v => v == null ? '—' : Number(v).toLocaleString('es-CO'), c = d.contents;
    const when = v => new Date(v).toLocaleString('es', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false });
    const length = g => {
      const m = Math.round(((g.end ? new Date(g.end) : new Date()) - new Date(g.start)) / 60000), h = Math.floor(m / 60), days = Math.floor(h / 24);
      return days ? `${days} d ${h % 24} h` : h ? `${h} h ${m % 60} min` : `${m} min`;
    };
    const why = { offline: 'El equipo no respondía', error: 'La descarga falló', stopped: 'El sistema estaba apagado o la descarga en pausa' };
    const fact = (label, value) => `<div><dt>${label}</dt><dd>${value}</dd></div>`;
    return `
      <section class="card device-detail">
        <h3>Guardado en el equipo</h3>
        ${c ? `<dl class="device-facts">
          ${fact('Personas', `${n(c.users)}${c.capacity ? ` <small>de ${n(c.capacity)}</small>` : ''}`)}
          ${fact('Con rostro', n(c.faces))}${fact('Con huella', n(c.fingerprints))}${fact('Con tarjeta', n(c.cards))}
          ${fact('Modelo', `<span>${UI.esc(c.model || '—')}</span>${c.firmware ? ` <small>${UI.esc(c.firmware)}</small>` : ''}`)}</dl>`
        : '<p class="cell-muted">No se pudo leer: el equipo no responde.</p>'}
        <h3>Períodos sin descarga <small>últimos 30 días</small></h3>
        ${d.gaps.length ? `<ul class="device-gaps">${d.gaps.map(g => `<li><strong>${length(g)}</strong><span>${when(g.start)} – ${g.end ? when(g.end) : 'ahora'}</span><span class="cell-muted">${why[g.reason]}</span></li>`).join('')}</ul>`
        : '<p class="cell-muted">Ninguno de más de 10 minutos.</p>'}
      </section>`;
  },

  // [hora, día] para una tarjeta
  moment(value) {
    if (!value) return ['Nunca', ''];
    const at = new Date(value);
    return [at.toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit', hour12: false }),
      UI.isoDate(at) === UI.isoDate() ? 'Hoy' : at.toLocaleDateString('es', { day: 'numeric', month: 'short', year: 'numeric' })];
  },

  async loadStatus() {
    try {
      const id = this.deviceId;
      const [s, d] = await Promise.all([API.get(this.url('status')), Auth.isAdmin() ? API.get(this.url('detail')).catch(() => null) : null]);
      if (id !== this.deviceId) return; // se eligió otro equipo mientras respondía
      const row = document.getElementById('deviceKpisRow');
      if (!row || !s) return;
      const stat = (label, value, sub) => `<div class="stat"><span class="stat-label">${label}</span><span class="stat-value">${value}</span><span class="stat-sub">${sub}</span></div>`;
      row.innerHTML = `
        <div class="stat-grid compact">
          ${stat('Estado', `<span class="${s.is_online ? 'state-on' : 'state-off'}">${s.is_online ? 'En línea' : 'Sin conexión'}</span>`, `Dirección ${UI.esc(s.ip_address)}`)}
          ${d ? stat(this.isDoor(s) ? 'Cómo llegan los accesos' : 'Cómo llegan las marcas', ...this.arrival(s, d)) : ''}
          ${d ? stat(this.isDoor(s) ? 'Último acceso' : 'Última marca', ...this.moment(d.last_mark)) : ''}
          ${stat('Última descarga', ...this.moment(s.last_successful_sync))}
          ${stat(this.isDoor(s) ? 'Accesos descargados' : 'Marcas descargadas', Number(s.total_events_synced || 0).toLocaleString('es-CO'), 'Desde que se instaló')}
        </div>`;
      if (d) document.getElementById('deviceDetail').innerHTML = this.detailHtml(s, d);
      document.getElementById('deviceOfflineAlertContainer').innerHTML = s.is_online || s.is_active === false ? '' : `
        <div class="notice"><strong>El biométrico no responde.</strong> Revisa que esté encendido y conectado a la red. Las marcas quedan guardadas en el equipo y se descargan solas cuando vuelva.</div>`;
    } catch (e) {
      console.error(e);
      const row = document.getElementById('deviceKpisRow');
      if (row) row.innerHTML = `<div class="notice">No se pudo consultar el estado del biométrico.</div>`;
    }
  },

  async loadConfig() {
    if (!Auth.isAdmin()) return;
    try {
      const c = await API.get(this.url('config'));
      const set = (id, value) => { document.getElementById(id).value = value ?? ''; };
      if (!c || !document.getElementById('deviceForm')) return;
      set('cfgName', c.name); set('cfgIp', c.ip_address); set('cfgPort', c.port); set('cfgUser', c.username); set('cfgPass', '');
      const main = this.devices[0] || c; // la frecuencia es una sola y está en el equipo principal
      set('cfgInterval', main.sync_interval_minutes || 1);
      document.getElementById('cfgAutoSync').checked = main.automatic_sync_enabled;
      this.toggleSyncOptions();
      document.getElementById('btnSaveDevice').disabled = false;
    } catch (e) {
      console.error(e);
      Toast.show('No se pudo cargar la conexión del equipo', 'error');
    }
  },

  toggleSyncOptions() {
    const on = document.getElementById('cfgAutoSync').checked;
    document.getElementById('syncOptionsContainer').hidden = !on;
    document.getElementById('cfgInterval').disabled = !on;
  },

  async saveConfig() {
    const value = id => document.getElementById(id).value.trim();
    const body = { name: value('cfgName'), ip_address: value('cfgIp'), port: parseInt(value('cfgPort'), 10), username: value('cfgUser') };
    const schedule = {
      automatic_sync_enabled: document.getElementById('cfgAutoSync').checked,
      sync_interval_minutes: parseInt(value('cfgInterval'), 10) || 1,
    };
    const main = this.devices[0];
    const scheduleChanged = Object.keys(schedule).some(k => schedule[k] !== main?.[k]);
    const password = document.getElementById('cfgPass').value;
    if (password) body.password = password;
    try {
      if (this.isMain(this.current())) Object.assign(body, schedule);
      await API.put(this.url('config'), body);
      if (!this.isMain(this.current()) && scheduleChanged) await API.put(`/api/device/config?device_id=${main.id}`, schedule);
      Toast.show('Conexión guardada', 'success');
      await this.loadDevices();
      await Promise.all([this.loadStatus(), this.loadConfig()]);
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  async checkConnection(button) {
    button.classList.add('btn-loading');
    try {
      const r = await API.post(this.url('check-connection'), {});
      Toast.show(r.is_online ? 'El biométrico responde' : `El biométrico no responde en ${UI.esc(r.ip_address)}`, r.is_online ? 'success' : 'warning');
      this.loadDevices();
      this.loadStatus();
      window.updateDeviceBadge?.();
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    } finally {
      button.classList.remove('btn-loading');
    }
  },

  // ── Agregar y poner en marcha otro equipo ──────────────────────────────────
  openAdd() {
    Modal.open('Agregar biométrico', `
      <form id="addDeviceForm">
        <p class="form-intro">Primero se prueba la conexión y se revisa el equipo. No se cambia nada en él y se agrega en pausa.</p>
        <div class="choices" role="radiogroup" aria-label="Uso del equipo">
          <label class="choice"><input type="radio" name="newPurpose" value="attendance" checked><span>Asistencia<small>Registra entradas y salidas. Guarda a todo el personal.</small></span></label>
          <label class="choice"><input type="radio" name="newPurpose" value="access"><span>Solo acceso<small>Abre una puerta, como la de UCI. Guarda solo a quienes autorices y no cuenta para la asistencia.</small></span></label>
        </div>
        <div class="field"><label for="newName">Nombre</label><input id="newName" required maxlength="80" autocomplete="off" placeholder="Por ejemplo, Entrada de urgencias"></div>
        <div class="form-row">
          <div class="field"><label for="newIp">Dirección IP</label><input id="newIp" required autocomplete="off" inputmode="decimal" placeholder="192.168.1.50" pattern="\\s*(\\d{1,3}\\.){3}\\d{1,3}\\s*" title="Cuatro números separados por puntos"></div>
          <div class="field"><label for="newPort">Puerto</label><input id="newPort" type="number" min="1" max="65535" value="80" required></div>
          <div class="field"><label for="newUser">Usuario del equipo</label><input id="newUser" required value="admin" autocomplete="off"></div>
          <div class="field"><label for="newPass">Contraseña del equipo</label><input id="newPass" type="password" required autocomplete="new-password"></div>
        </div>
        <div id="addDeviceReport" aria-live="polite"></div>
      </form>`, `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
      <button class="btn btn-primary" id="addDeviceBtn" type="submit" form="addDeviceForm">Probar conexión</button>`);
    const form = document.getElementById('addDeviceForm'), button = document.getElementById('addDeviceBtn'), report = document.getElementById('addDeviceReport');
    let checked = false;
    const reset = () => { checked = false; button.textContent = 'Probar conexión'; report.innerHTML = ''; };
    // Si cambia la conexión hay que probarla de nuevo; el nombre no importa
    ['newIp', 'newPort', 'newUser', 'newPass'].forEach(id => document.getElementById(id).addEventListener('input', reset));
    document.querySelectorAll('[name=newPurpose]').forEach(i => i.addEventListener('change', reset));
    form.addEventListener('submit', async e => {
      e.preventDefault();
      const value = id => document.getElementById(id).value.trim();
      const connection = { ip_address: value('newIp'), port: Number(value('newPort')), username: value('newUser'), password: document.getElementById('newPass').value, purpose: document.querySelector('[name=newPurpose]:checked').value };
      button.classList.add('btn-loading');
      try {
        if (!checked) {
          report.innerHTML = this.reportHtml(await API.post('/api/device/devices/inspect', connection));
          checked = true;
          button.textContent = 'Agregar en pausa';
          report.scrollIntoView({ block: 'nearest' });
        } else {
          const added = await API.post('/api/device/devices', { ...connection, name: value('newName') });
          Modal.close();
          Toast.show('Equipo agregado en pausa', 'success');
          this.deviceId = added.id;
          await this.loadDevices();
          this.paintTabs();
          this.switchTab('device_status');
        }
      } catch (err) {
        report.innerHTML = `<div class="notice">${UI.esc(err.message)}</div>`;
      } finally {
        button.classList.remove('btn-loading');
      }
    });
  },

  setupHtml(d) {
    if (this.isDoor(d)) return `<div class="rules device-setup">${UI.settingGroup(`Poner en marcha ${this.name(d)}`, 'Sigue este orden. En pausa no se descarga nada ni se aplican cambios solos.', [
      UI.settingRow('1. Revisar', 'Muestra quién está guardado en el equipo y comprueba la hora. No cambia nada.', '<button class="btn btn-secondary" onclick="DevicePage.review(this)">Revisar equipo</button>'),
      UI.settingRow('2. Elegir quién entra', 'Por departamento, con permisos y bloqueos por persona.', '<button class="btn btn-secondary" onclick="DevicePage.switchTab(\'access_people\')">Elegir</button>'),
      UI.settingRow('3. Completar el personal', 'Prueba primero con una persona. Después envía al resto y retira a quien no tenga permiso.', '<button class="btn btn-secondary" onclick="DevicePage.openSend()">Completar</button>'),
      UI.settingRow('4. Activar', 'Ajusta la hora, deja solo a los autorizados y empieza a guardar los accesos.', '<button class="btn btn-primary" onclick="DevicePage.activate()">Activar</button>'),
      d.total_events_synced ? '' : '<div class="setup-remove"><button class="link-btn" onclick="DevicePage.remove()">Quitar este equipo</button></div>',
    ])}</div>`;
    return `<div class="rules device-setup">${UI.settingGroup(`Poner en marcha ${this.name(d)}`, 'Sigue este orden. Puedes hacerlo en varios días: mientras esté en pausa no afecta al control de asistencia.', [
      UI.settingRow('1. Revisar', 'Compara sus usuarios con los empleados y comprueba la hora. No cambia nada.', '<button class="btn btn-secondary" onclick="DevicePage.review(this)">Revisar equipo</button>'),
      UI.settingRow('2. Completar el personal', 'Envía solo los empleados, fotos y huellas que le falten. Puedes probar antes con una persona.', '<button class="btn btn-secondary" onclick="DevicePage.openSend()">Completar</button>'),
      UI.settingRow('3. Activar', 'Ajusta la hora del equipo y empieza a descargar las marcas desde ese momento. Las anteriores no se traen.', '<button class="btn btn-primary" onclick="DevicePage.activate()">Activar</button>'),
      this.isMain(d) || d.total_events_synced ? '' : '<div class="setup-remove"><button class="link-btn" onclick="DevicePage.remove()">Quitar este equipo</button></div>',
    ])}</div>`;
  },

  reportHtml(r, saved = false) {
    const n = v => Number(v || 0).toLocaleString('es-CO'), door = r.purpose === 'access';
    const item = (good, text) => `<li class="${good ? 'good' : 'warn'}">${good ? Icons.check() : '!'}<span>${text}</span></li>`;
    const list = (title, rows, text) => rows.length ? `<details class="report-list"><summary>${title}</summary><ul>${rows.slice(0, 200).map(x => `<li>${text(x)}</li>`).join('')}</ul></details>` : '';
    return `<div class="device-report">
      <strong>El equipo responde</strong>
      <div class="cell-muted">${UI.esc(r.model || 'Modelo desconocido')}${r.firmware ? ` · versión ${UI.esc(r.firmware)}` : ''}${r.capacity ? ` · hasta ${n(r.capacity)} personas` : ''}</div>
      <ul>
        ${item(!r.conflicts.length, r.conflicts.length ? `${n(r.conflicts.length)} números del equipo son de otra persona. Hay que corregirlo en el equipo antes de activarlo.` : 'Ningún número está asignado a otra persona.')}
        ${door ? `${r.employees ? item(!r.missing, r.missing ? `Faltan ${n(r.missing)} de ${n(r.employees)} personas autorizadas.` : `Tiene a las ${n(r.employees)} personas autorizadas.`) : item(false, 'Todavía no has elegido quién entra.')}
        ${r.extra ? item(false, `${n(r.extra)} empleados pueden abrir la puerta sin permiso. Se retiran, o se bloquean si están inactivos, al completar o activar.`) : ''}
        ${r.unknown.length ? item(false, `${n(r.unknown.length)} usuarios no están en el sistema y pueden abrir la puerta.`) : ''}` : item(!r.missing, r.missing ? `Faltan ${n(r.missing)} de ${n(r.employees)} empleados que marcan aquí.` : `Tiene a los ${n(r.employees)} empleados que marcan aquí.`) + (r.extra ? item(false, `${n(r.extra)} empleados inactivos, o que no marcan aquí, todavía pueden marcar. Se bloquean al completar o activar.`) : '')}
        ${r.blocked ? item(true, `${n(r.blocked)} empleados están bloqueados: están inactivos o no marcan aquí.`) : ''}
        ${r.missing_faces ? item(false, `${n(r.missing_faces)} empleados con foto en el sistema no tienen rostro en el equipo.`) : ''}
        ${item(r.clock_ok, r.clock_ok ? 'La hora es correcta.' : 'La hora o la zona horaria está mal. Se corrige al activarlo.')}
        ${item(true, `${n(r.users)} usuarios: ${n(r.faces)} con rostro y ${n(r.fingerprints)} con huella.`)}
      </ul>
      ${list(`Números de otra persona (${n(r.conflicts.length)})`, r.conflicts, c => `<code>${UI.esc(c.code)}</code> En el equipo: ${UI.esc(c.device_name)}. En el sistema: ${UI.esc(c.employee_name)}`)}
      ${list(`Usuarios que no están en el sistema (${n(r.unknown.length)})`, r.unknown, u => `<code>${UI.esc(u.code)}</code> ${UI.esc(u.name)}`)}
      ${door && saved && r.unknown.length ? '<button class="btn btn-secondary btn-sm report-remove" onclick="DevicePage.removeUnknown()">Borrarlos del equipo</button>' : ''}
    </div>`;
  },

  async review(button) {
    const box = document.getElementById('deviceReport');
    button.classList.add('btn-loading');
    try {
      const report = await API.post(`/api/device/devices/${this.deviceId}/review`, {});
      this.unknown = report.unknown;
      box.innerHTML = `<div class="card report-card">${this.reportHtml(report, true)}</div>`;
      box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    } catch (e) {
      box.innerHTML = `<div class="notice">${UI.esc(e.message)}</div>`;
    } finally {
      button.classList.remove('btn-loading');
    }
  },

  removeUnknown() {
    const id = this.deviceId, codes = this.unknown.map(u => u.code);
    this.deviceAction(`Borrar ${codes.length} ${codes.length === 1 ? 'usuario' : 'usuarios'} de ${this.name(this.current())}`,
      `Dejarán de abrir la puerta: ${UI.esc(this.unknown.slice(0, 8).map(u => u.name || u.code).join(', '))}${codes.length > 8 ? '…' : ''}. No se pueden recuperar desde el sistema.`,
      () => API.post(`/api/device/devices/${id}/remove-unknown`, { codes }), r => `${r.removed} usuarios borrados`, 'danger');
  },

  async openSend() {
    const d = this.current(), door = this.isDoor(d);
    let employees = [];
    try {
      if (door) employees = (await API.get(`/api/device/devices/${d.id}/access`)).people.map(p => ({ id: p.id, first_name: p.name, last_name: '', employee_code: p.code }));
      else employees = (await API.get('/api/employees?limit=1000&is_active=true')) || [];
    } catch (e) { console.warn(e); }
    if (door && !employees.length) { Toast.show('Primero elige quién entra', 'warning'); return this.switchTab('access_people'); }
    Modal.open(`Completar ${d.name || 'el equipo'}`, `
      <p class="form-intro">Se compara con el equipo y se envía solo lo que falte: empleados, tarjetas, fotos y huellas. Lo que ya tiene no se toca.</p>
      <div class="choices">
        <label class="choice"><input type="radio" name="sendWho" value="one" checked><span>Probar con una persona<small>Recomendado la primera vez.</small></span></label>
        <label class="choice"><input type="radio" name="sendWho" value="all"><span>${door ? `Las ${employees.length} personas autorizadas<small>También retira del equipo a quienes no tienen permiso.</small>` : 'Todo el personal que marca aquí<small>Puede tardar varios minutos. También bloquea a quien no debe marcar. Hazlo fuera de las horas de entrada y salida.</small>'}</span></label>
      </div>
      <div id="sendPicker" class="field"><label for="sendSearch">Empleado</label>${UI.picker('sendSearch', 'sendEmployee', employees)}</div>`, `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
      <button class="btn btn-primary" id="sendBtn">Enviar</button>`);
    const who = () => document.querySelector('[name=sendWho]:checked').value;
    document.querySelectorAll('[name=sendWho]').forEach(i => i.addEventListener('change', () => { document.getElementById('sendPicker').hidden = who() === 'all'; }));
    document.getElementById('sendBtn').onclick = async () => {
      const id = document.getElementById('sendEmployee').value;
      if (who() === 'one' && !id) return Toast.show('Elige un empleado', 'warning');
      try {
        await API.post(`/api/device/devices/${this.deviceId}/send`, who() === 'one' ? { employee_ids: [Number(id)] } : {});
        Modal.close();
        await this.pollSend();
        document.getElementById('deviceSend')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      } catch (e) {
        Toast.show(UI.esc(e.message), 'error');
      }
    };
  },

  async pollSend() {
    clearTimeout(this.sendTimer);
    const id = this.deviceId;
    let job;
    try { job = await API.get(`/api/device/devices/${id}/send`); } catch (e) { return console.warn(e); }
    const box = document.getElementById('deviceSend');
    if (!box || id !== this.deviceId || !job || job.status === 'idle') return;
    const running = job.status === 'running', percent = job.total ? Math.round(job.done / job.total * 100) : 0;
    const title = { running: job.step || 'Enviando…', done: job.total || job.removed || job.blocked ? 'Envío terminado' : 'No faltaba nada por enviar', stopped: 'Envío detenido', error: 'El envío se interrumpió' }[job.status];
    box.innerHTML = `
      <div class="card report-card" aria-live="polite">
        <div class="send-head"><strong>${UI.esc(title)}</strong>${running ? '<button class="btn btn-secondary btn-sm" onclick="DevicePage.stopSend(this)">Detener</button>' : ''}</div>
        ${job.message ? `<div class="notice">${UI.esc(job.message)}</div>` : ''}
        ${running || job.total ? `<div class="progress ${running && !job.total ? 'busy' : ''}"><div ${job.total ? `style="width:${percent}%"` : ''}></div></div>` : ''}
        ${job.total ? `<p class="cell-muted">${job.done} de ${job.total} personas. Enviados: ${job.users} empleados, ${job.photos} fotos y ${job.fingerprints} huellas.</p>` : ''}
        ${job.removed ? `<p class="cell-muted">Retirados del equipo por no tener permiso: ${job.removed}.</p>` : ''}
        ${job.blocked ? `<p class="cell-muted">Bloqueados en el equipo, por estar inactivos o no marcar aquí: ${job.blocked}.</p>` : ''}
        ${job.failed ? `<details class="report-list" ${running ? '' : 'open'}><summary>No se pudo completar: ${job.failed}</summary><ul>${job.errors.slice(0, 200).map(x => `<li>${UI.esc(x)}</li>`).join('')}</ul></details>` : ''}
      </div>`;
    if (running) this.sendTimer = setTimeout(() => this.pollSend(), 1500);
    else if (this.sending) { this.sending = false; this.refreshPeople(); }
  },

  async stopSend(button) {
    button.disabled = true;
    try { await API.post(`/api/device/devices/${this.deviceId}/send/stop`, {}); } catch (e) { Toast.show(UI.esc(e.message), 'error'); }
  },

  deviceAction(title, question, action, done, type = 'warning') {
    Modal.confirm(title, question, async () => {
      Toast.show('Un momento…', 'info');
      try {
        const r = await action();
        Toast.show(typeof done === 'function' ? done(r) : done, 'success');
        await this.loadDevices();
        this.paintTabs();
        this.switchTab('device_status');
        window.updateDeviceBadge?.();
      } catch (e) {
        Toast.show(UI.esc(e.message), 'error');
      }
    }, type);
  },

  activate() {
    const id = this.deviceId, door = this.isDoor(this.current());
    this.deviceAction(`Activar ${this.name(this.current())}`, this.isDoor(this.current()) ? 'Se ajustará la hora, se retirará a quien no tenga permiso y desde ahora la puerta abrirá solo a los autorizados.' : 'Se ajustará la hora del equipo y desde ahora sus marcas contarán para la asistencia.',
      () => API.post(`/api/device/devices/${id}/activate`, {}),
      r => r?.missing && !door ? `Equipo activado. Faltan ${r.missing} empleados: usa «Completar»` : 'Equipo activado');
  },
  pause() {
    const id = this.deviceId;
    this.deviceAction(`Pausar ${this.name(this.current())}`, this.isDoor(this.current()) ? 'La puerta seguirá abriendo a quienes ya están en ella, aunque les quites el permiso, hasta que lo actives de nuevo.' : 'Sus marcas dejarán de descargarse. Quedan guardadas en el equipo y se traen al activarlo de nuevo.',
      () => API.post(`/api/device/devices/${id}/pause`, {}), r => r?.only_here ? `Equipo en pausa. ${r.only_here} ${r.only_here === 1 ? 'empleado solo marca' : 'empleados solo marcan'} aquí: elige otro equipo en su ficha` : 'Equipo en pausa');
  },
  remove() {
    const id = this.deviceId;
    this.deviceAction(`Quitar ${this.name(this.current())}`, this.isDoor(this.current()) ? 'Se borra solo su conexión en el sistema. Quienes estén guardados en el equipo podrán seguir abriendo la puerta.' : 'Se borra solo su conexión en el sistema. En el equipo no cambia nada.',
      async () => { await API.delete(`/api/device/devices/${id}`); this.deviceId = null; }, 'Equipo quitado', 'danger');
  },

  // ── Sincronización ─────────────────────────────────────────────────────────
  async startSync(path, body, message) {
    try {
      await API.post(path, body);
      Toast.show(message, 'info');
      this.pollUntil = Date.now() + 20000; // el registro tarda unos segundos en aparecer
      this.switchTab('sync_history');
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  manualSync() {
    return this.startSync(this.url('sync'), {}, 'Sincronización iniciada');
  },

  historicSync() {
    const today = new Date();
    Modal.open('Importar por fechas', `
      <p class="form-intro">Trae del equipo las marcas de esos días. Las que ya están en el sistema no se repiten.</p>
      <div class="form-row">
        <div class="field"><label for="syncFrom">Desde</label><input type="date" id="syncFrom" value="${UI.isoDate(new Date(today.getFullYear(), today.getMonth(), 1))}" max="${UI.isoDate()}"></div>
        <div class="field"><label for="syncTo">Hasta</label><input type="date" id="syncTo" value="${UI.isoDate()}" max="${UI.isoDate()}"></div>
      </div>`, `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
      <button class="btn btn-primary" id="confirmSyncBtn">Importar marcas</button>`);
    document.getElementById('confirmSyncBtn').onclick = () => {
      const start_date = document.getElementById('syncFrom').value, end_date = document.getElementById('syncTo').value;
      if (!start_date || !end_date) return Toast.show('Elige las dos fechas', 'warning');
      if (end_date < start_date) return Toast.show('La fecha final debe ser igual o posterior a la inicial', 'warning');
      Modal.close();
      this.startSync(this.url('sync-historic'), { start_date, end_date }, 'Importación iniciada');
    };
  },

  async renderHistory(content) {
    content.innerHTML = `
      <div id="syncProgressBar" class="card sync-progress" hidden>
        <strong>Sincronizando con el biométrico…</strong>
        <div class="progress busy"><div></div></div>
      </div>
      <div class="list-head">
        <p>Últimas descargas de marcas${this.devices.length > 1 ? ` de <strong>${this.name(this.current())}</strong>` : ''}.</p>
        <label class="select-all"><input type="checkbox" id="logsOnlyUseful"> Solo las que trajeron marcas o fallaron</label>
      </div>
      <div class="table-card"><div class="table-wrap">
        <table class="table-auto">
          <thead><tr><th>Fecha</th><th>Resultado</th><th class="num">Marcas nuevas</th><th class="num hide-mobile">Leídas del equipo</th><th class="hide-mobile">Detalle</th></tr></thead>
          <tbody id="logsTable">${UI.skeletonRows(8, 5)}</tbody>
        </table>
      </div></div>`;
    document.getElementById('logsOnlyUseful').addEventListener('change', () => this.loadLogs());
    await this.loadLogs();
    if (this.currentTab === 'sync_history' && !this.pollInterval) this.pollInterval = setInterval(() => this.loadLogs(), 4000);
  },

  stopPolling() {
    clearInterval(this.pollInterval);
    this.pollInterval = null;
  },

  async loadLogs() {
    const onlyUseful = document.getElementById('logsOnlyUseful')?.checked;
    try {
      const all = await API.get(this.url(`logs?limit=${onlyUseful ? 500 : 50}`)) || [];
      const tbody = document.getElementById('logsTable');
      if (!tbody) return this.stopPolling();
      const running = all.slice(0, 5).some(l => l.status === 'running');
      const logs = onlyUseful ? all.filter(l => l.events_new || l.status !== 'success') : all;
      const states = { success: ['Correcta', 'green'], error: ['Error', 'red'], running: ['En curso', 'blue'], offline: ['Sin conexión', 'yellow'] };
      tbody.innerHTML = logs.length ? logs.map(l => {
        const [name, color] = states[l.status] || [UI.esc(l.status), 'gray'];
        return `
          <tr>
            <td class="cell-date">${UI.dateTime(l.started_at)}</td>
            <td><span class="badge badge-${color}">${name}</span>${l.error_message ? `<div class="cell-note only-mobile-block">${UI.esc(l.error_message)}</div>` : ''}</td>
            <td class="num ${l.events_new ? 'cell-strong' : 'cell-muted'}">${l.events_new}</td>
            <td class="num hide-mobile cell-muted">${l.events_fetched}</td>
            <td class="hide-mobile">${UI.esc(l.error_message)}</td>
          </tr>`;
      }).join('') : `<tr><td colspan="5">${onlyUseful ? UI.empty('Nada que mostrar', 'Las últimas 500 descargas no trajeron marcas nuevas.') : UI.empty('Aún no hay descargas')}</td></tr>`;
      document.getElementById('syncProgressBar').hidden = !running;
      if (!running && Date.now() > this.pollUntil) this.stopPolling();
    } catch (e) {
      console.warn(e);
    }
  },

  // ── Control remoto ─────────────────────────────────────────────────────────
  remoteHtml() {
    const action = (title, hint, button, fn, cls = 'btn-secondary') => UI.settingRow(title, hint, `<button class="btn ${cls}" onclick="DevicePage.${fn}()">${button}</button>`);
    const which = this.devices.length > 1 ? `Estas órdenes se aplican solo a ${this.name(this.current())}.` : '';
    return `
      <div class="rules">
        ${UI.settingGroup('Puerta', which, [
          action('Abrir la puerta', 'La abre por unos segundos, como si alguien se identificara.', 'Abrir puerta', 'remoteOpenDoor'),
          action('Cerrar la puerta', 'La bloquea de inmediato.', 'Cerrar puerta', 'remoteCloseDoor'),
        ])}
        ${UI.settingGroup('Equipo', which, [
          action('Ajustar la hora', 'Copia la hora del servidor, si no coincide. También se hace solo.', 'Ajustar hora', 'remoteSyncTime'),
          action('Reiniciar el equipo', 'Tarda uno o dos minutos. Mientras tanto nadie puede marcar.', 'Reiniciar', 'remoteReboot', 'btn-danger'),
        ])}
      </div>`;
  },

  async command(path, working, done, body = {}) {
    Toast.show(working, 'info');
    try {
      await API.post(path, body);
      Toast.show(done, 'success');
      return true;
    } catch (e) {
      console.error(e);
      Toast.show(UI.esc(e.message), 'error');
      return false;
    }
  },

  suffix() { return this.devices.length > 1 ? `: ${this.name(this.current())}` : ''; },

  remoteOpenDoor() {
    Modal.confirm(`Abrir la puerta${this.suffix()}`, 'Se abrirá ahora mismo y quedará registrado en la auditoría.',
      () => this.command(this.url('open-door'), 'Abriendo la puerta…', 'Orden de apertura enviada'), 'warning');
  },
  remoteCloseDoor() {
    Modal.confirm(`Cerrar la puerta${this.suffix()}`, 'Se bloqueará ahora mismo. Comprueba que nadie la esté usando.',
      () => this.command(this.url('close-door'), 'Cerrando la puerta…', 'Orden de cierre enviada'), 'warning');
  },
  remoteSyncTime() {
    return this.command(this.url('sync-time'), 'Ajustando la hora…', 'Hora del equipo ajustada');
  },
  remoteReboot() {
    Modal.confirm(`Reiniciar ${this.devices.length > 1 ? this.name(this.current()) : 'el equipo'}`, 'Tarda uno o dos minutos y mientras tanto nadie puede marcar.',
      () => this.command(this.url('reboot'), 'Enviando la orden…', 'El equipo se está reiniciando'));
  },

  // ── Verificación y voz ─────────────────────────────────────────────────────
  async renderSecurity(content) {
    content.innerHTML = `
      <div class="rules">
        <div id="securityNotice"></div>
        ${UI.settingGroup('Cómo se identifican los empleados', '', [
          `<div class="field"><label for="secVerifyMode">Modo de verificación</label>
            <select id="secVerifyMode" disabled>
              <option value="faceOnly">Solo rostro</option><option value="faceAndCard">Rostro y tarjeta, los dos</option>
              <option value="faceOrCard">Rostro o tarjeta</option><option value="faceOrFp">Rostro o huella</option>
            </select>
            <div class="field-hint">Si el equipo tiene otra combinación, por ejemplo rostro, huella o tarjeta, aquí aparece «Rostro o tarjeta». Al aplicar un modo se reemplaza el que tenga.</div></div>
          <div class="form-end"><button class="btn btn-primary" id="btnVerifyMode" onclick="DevicePage.setVerifyMode()" disabled>Aplicar modo</button></div>`,
        ])}
        ${UI.settingGroup('Voz', '', [UI.settingRow('Avisos de voz', 'El equipo habla al marcar. El volumen se ajusta en el propio equipo.', '', 'secVoice')])}
      </div>`;
    const select = document.getElementById('secVerifyMode'), voice = document.getElementById('secVoice');
    voice.disabled = true;
    voice.addEventListener('change', () => this.setVoice(voice));
    try {
      const res = await API.get(this.url('security'));
      if (!res || !select.isConnected) return;
      if (res.offline) {
        // El servidor responde valores de relleno: no se muestran como si fueran del equipo
        select.selectedIndex = -1;
        document.getElementById('securityNotice').innerHTML = '<div class="notice"><strong>No se pudo leer el equipo.</strong> Estos ajustes se podrán cambiar cuando vuelva la conexión.</div>';
        return;
      }
      select.value = res.mode;
      select.disabled = voice.disabled = false;
      voice.checked = !!res.voice_prompt;
      select.addEventListener('change', () => { document.getElementById('btnVerifyMode').disabled = false; });
    } catch (e) {
      console.error(e);
      Toast.show('No se pudieron leer los ajustes del equipo', 'error');
    }
  },

  setVerifyMode() {
    const select = document.getElementById('secVerifyMode');
    Modal.confirm(`Cambiar el modo de verificación${this.suffix()}`,
      `Desde ahora se marcará con: <strong>${select.selectedOptions[0].textContent}</strong>. Quien use otro medio no podrá marcar.`,
      async () => {
        const ok = await this.command(this.url('security/verify-mode'), 'Aplicando el modo…', 'Modo de verificación aplicado', { mode: select.value });
        if (ok) document.getElementById('btnVerifyMode').disabled = true;
      }, 'warning');
  },

  async setVoice(input) {
    // El equipo solo permite activar o silenciar la voz; el servidor lo recibe como volumen
    const ok = await this.command(this.url('security/volume'), 'Aplicando…', input.checked ? 'Avisos de voz activados' : 'Avisos de voz silenciados', { volume: input.checked ? 50 : 0 });
    if (!ok) input.checked = !input.checked;
  },
};
