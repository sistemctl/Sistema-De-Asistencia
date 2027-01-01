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
  name: d => UI.esc(d?.name || 'Terminal'),
  // Cada orden va siempre al equipo elegido
  url(path) { return `/api/device/${path}${path.includes('?') ? '&' : '?'}device_id=${this.current()?.id ?? ''}`; },

  async loadDevices() {
    try {
      this.devices = await API.get('/api/device/devices') || [];
    } catch (e) {
      console.error(e);
      Toast.show('No se pudo cargar la lista de terminales', 'error');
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
      ${Auth.can('devices.edit') ? '<button type="button" class="device-card device-add" onclick="DevicePage.openAdd()"><strong>+ Agregar terminal</strong><span class="cell-muted">De asistencia o de control de acceso</span></button>' : ''}`;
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
    return [['device_status', 'Estado y conexión'], ...(this.isDoor(this.current()) ? [['access_people', 'Personal autorizado']] : []),
      ...(Auth.can('devices.edit') && this.current()?.is_active !== false ? [['people', 'Enrolamiento pendiente']] : []),
      ...(Auth.can('devices.edit') ? [['remote_control', 'Control remoto'], ['device_settings', 'Autenticación y voz']] : []),
      ['sync_history', 'Historial de sincronización']];
  },

  paintTabs() {
    document.getElementById('deviceTabs').innerHTML = UI.tabs('device', this.tabs());
  },

  async render(tab = 'device_status') {
    document.getElementById('pageContent').innerHTML = `
      <div id="deviceList" class="device-list" role="group" aria-label="Terminales biométricas"></div>
      <div class="tabs-container" id="deviceTabs"></div>
      <div id="deviceTabContent"></div>`;
    // Las terminales ya conocidas se muestran mientras llega la lista completa. Si cambió algo, se vuelve a pintar
    const kind = () => JSON.stringify(this.devices.map(d => [d.id, d.is_active !== false, d.purpose]));
    if (!this.devices.length) this.devices = UI.terminals || [];
    const before = tab === 'device_status' && this.devices.length && kind();
    this._devices = this.loadDevices();
    if (before) {
      this.deviceId = this.current().id;
      this.paintTabs();
      const shown = this.switchTab(tab);
      await this._devices;
      if (kind() === before || this.currentTab !== tab) return shown;
    }
    await this._devices;
    if (!document.getElementById('deviceTabContent')) return;
    this.paintTabs();
    await this.switchTab(tab);
  },

  openTab(tab) { return this.switchTab(tab); },

  async switchTab(tab) {
    if (!this.tabs().some(([id]) => id === tab)) tab = 'device_status';
    this.currentTab = tab;
    // La dirección va con la pestaña: si cambia, se vuelve a entrar aquí con la nueva
    const page = tab === 'device_status' ? 'device' : `device/${tab}`;
    if (Route.get() !== page) return Route.go(page);
    this.stopPolling();
    clearTimeout(this.sendTimer);
    UI.markTab(tab);

    const content = document.getElementById('deviceTabContent');
    if (!content) return;
    if (tab === 'remote_control') content.innerHTML = this.remoteHtml();
    else if (tab === 'access_people') await lazy('doors', c => DoorRules.render(c, this.current()))(content);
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
      missing: () => 'No está registrado en la terminal', not_sent: () => 'Rostro pendiente de sincronizar', no_photo: () => 'Sin foto en el sistema',
      rejected: p => `La terminal rechazó la foto${p.detail ? `: ${UI.esc(p.detail.replace(/^.*?rechazó la foto: /, '').replace(/ \(código:.*$/, ''))}` : ''}`,
    };
    const row = p => `<div class="fix-row"><div><strong>${UI.esc(UI.name(p.name))}</strong><span class="cell-muted">${UI.esc(p.code)} · ${reasons[p.reason](p)}</span></div>
      <div class="fix-actions">${p.reason === 'missing' || p.reason === 'not_sent' ? `<button class="btn btn-secondary btn-sm" onclick="DevicePage.sendPeople([${p.id}], this)">Sincronizar</button>`
        : `${door ? '' : `<button class="btn btn-secondary btn-sm" onclick="EmployeesPage.enroll(${p.id})">Enrolar rostro</button>`}${Auth.can('employees.edit') ? `<button class="btn btn-secondary btn-sm" onclick="EmployeesPage.openForm(${p.id})">${p.reason === 'rejected' ? 'Cambiar foto' : 'Cargar foto'}</button>` : ''}`}
        ${p.identifies || p.reason === 'missing' ? '' : p.finger_elsewhere ? `<button class="btn btn-secondary btn-sm" onclick="DevicePage.sendPeople([${p.id}], this, true)">Copiar huella</button>`
        : door ? '' : `<button class="btn btn-secondary btn-sm" onclick="EmployeesPage.enroll(${p.id}, { start: 'finger' })">Enrolar huella</button>`}</div></div>`;
    const group = (title, text, people) => `<section class="card rule-group"><h3>${title} <small>${n(people.length)}</small></h3><p>${text}</p><div class="fix-list">${people.map(row).join('')}</div></section>`;
    const cannot = r.people.filter(p => !p.identifies), face = r.people.filter(p => p.identifies), ready = r.people.filter(p => ['missing', 'not_sent'].includes(p.reason)).map(p => p.id);
    const when = r.checked_at && new Date(r.checked_at).toLocaleString('es', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false });
    content.innerHTML = `
      <div class="list-head">
        <p>${when ? `Estado de <strong>${this.name(this.current())}</strong> al ${when}. La terminal se verifica y se sincroniza de forma automática cada madrugada.` : `<strong>${this.name(this.current())}</strong> aún no se ha verificado.`}</p>
        <div class="list-head-actions">
          <button class="btn btn-secondary" onclick="DevicePage.reviewPeople(this)">Verificar ahora</button>
          ${ready.length ? `<button class="btn btn-primary" onclick='DevicePage.sendPeople(${JSON.stringify(ready)}, this)'>Sincronizar pendientes (${n(ready.length)})</button>` : ''}
        </div>
      </div>
      <div id="deviceSend"></div>
      <div class="fix-groups">${cannot.length ? group(door ? 'Sin acceso' : 'Sin credenciales', 'No tienen rostro, huella ni tarjeta en esta terminal: no pueden identificarse.', cannot) : ''}
      ${face.length ? group('Rostro pendiente', 'Pueden identificarse con otra credencial, pero no con reconocimiento facial.', face) : ''}
      ${when && !r.people.length ? UI.empty('Enrolamiento completo', 'Todo el personal de esta terminal tiene al menos una credencial registrada.') : ''}
      ${several && when ? UI.settingGroup('Huellas de otras terminales', r.fingers_to_copy.length ? `${n(r.fingers_to_copy.length)} ${r.fingers_to_copy.length === 1 ? 'empleado tiene' : 'empleados tienen'} huella en otra terminal y no en esta.` : 'No hay huellas pendientes de copiar.', [
        UI.settingRow('Copia automática diaria', 'Actívala después de comprobar con un empleado que su huella copiada funciona en esta terminal: entre modelos distintos puede no ser compatible.', '', 'copyFingers'),
      ]) : ''}</div>`;
    const toggle = document.getElementById('copyFingers');
    if (toggle) {
      toggle.checked = r.copy_fingerprints;
      toggle.addEventListener('change', async () => {
        try {
          await API.put(`/api/device/config?device_id=${id}`, { copy_fingerprints: toggle.checked });
          Toast.show(toggle.checked ? 'Las huellas se copiarán cada madrugada' : 'La copia automática de huellas está desactivada', 'success');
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
    const admin = Auth.can('devices.edit'), d = this.current(), paused = d?.is_active === false, several = this.devices.length > 1, door = this.isDoor(d);
    const canPause = door || this.devices.filter(x => !this.isDoor(x) && x.is_active !== false).length > 1;
    const results = '<div id="deviceReport"></div><div id="deviceSend"></div>';
    content.innerHTML = `
      ${paused ? this.setupHtml(d) + results : ''}
      <div class="list-head">
        <p>${paused ? `<strong>${this.name(d)}</strong> está en pausa: no se descargan sus ${door ? 'accesos' : 'marcaciones'}.` : door ? `<strong>${this.name(d)}</strong> es de solo acceso. Sus registros se guardan por separado y no se incluyen en la asistencia.` : several ? `El sistema se conecta con <strong>${this.name(d)}</strong> y descarga las marcaciones nuevas.` : 'El sistema se conecta con la terminal y descarga las marcaciones nuevas.'}</p>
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
              <h3>Conexión con la terminal</h3>
              <div class="field"><label for="cfgName">Nombre</label><input id="cfgName" required maxlength="80" autocomplete="off" placeholder="Por ejemplo, Entrada principal"></div>
              <div class="form-row">
                <div class="field"><label for="cfgIp">Dirección IP</label><input id="cfgIp" required autocomplete="off"></div>
                <div class="field"><label for="cfgPort">Puerto</label><input id="cfgPort" type="number" min="1" max="65535" required></div>
                <div class="field"><label for="cfgUser">Usuario de la terminal</label><input id="cfgUser" required autocomplete="off"></div>
                <div class="field"><label for="cfgPass">Contraseña de la terminal</label><input id="cfgPass" type="password" placeholder="Sin cambios" autocomplete="new-password"></div>
              </div>
            </section>
            <section class="card rule-group">
              <h3>Descarga automática</h3>
              ${several ? '<p>Se aplica a todas las terminales activas.</p>' : ''}
              ${UI.settingRow('Descarga automática de marcaciones', 'Si se desactiva, las marcaciones solo se reciben al sincronizar manualmente.', '', 'cfgAutoSync')}
              <div id="syncOptionsContainer">${UI.settingRow('Intervalo de sincronización', 'Verificación completa de respaldo. Las marcaciones se reciben en tiempo real, sin depender de este intervalo.', UI.unitInput('cfgInterval', 'Minutos entre descargas', 'min', 'min="1" max="60" required'))}</div>
            </section>
          </div>
          <div class="form-end"><button type="submit" class="btn btn-primary" id="btnSaveDevice" disabled>Guardar conexión</button></div>
        </form>
        ${paused ? '' : `<div class="rules rules-after">${UI.settingGroup('Personal en esta terminal', '', [
          UI.settingRow('Verificar', 'Compara los usuarios de la terminal con los empleados. No realiza cambios.', '<button class="btn btn-secondary" onclick="DevicePage.review(this)">Verificar terminal</button>'),
          UI.settingRow('Sincronizar pendientes', door ? 'Agrega al personal autorizado que falte y retira a quien no tenga permiso.' : 'Envía únicamente los empleados, fotos y huellas que falten.', '<button class="btn btn-secondary" onclick="DevicePage.openSend()">Sincronizar</button>'),
          canPause ? UI.settingRow('Pausar esta terminal', door ? 'Deja de aplicar cambios de permisos. La puerta sigue abriendo al personal ya registrado.' : 'Suspende la descarga de marcaciones y el envío de cambios. Puede reactivarse en cualquier momento.', '<button class="btn btn-secondary" onclick="DevicePage.pause()">Pausar</button>') : '',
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
    if (!d.automatic) return ['Manual', 'La descarga automática está apagada'];
    if (!s.is_online) return ['En espera', 'Se descargan al recuperar la conexión'];
    if (d.mode === 'live') return ['En tiempo real', 'La terminal notifica cada marcación'];
    if (d.mode === 'poll') return [`Cada ${d.poll_seconds} segundos`, 'Conectando las notificaciones en tiempo real'];
    return [d.interval === 1 ? 'Cada minuto' : `Cada ${d.interval} minutos`, 'Descarga periódica'];
  },

  detailHtml(s, d) {
    const n = v => v == null ? '—' : Number(v).toLocaleString('es-CO'), c = d.contents;
    const when = v => new Date(v).toLocaleString('es', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false });
    const length = g => {
      const m = Math.round(((g.end ? new Date(g.end) : new Date()) - new Date(g.start)) / 60000), h = Math.floor(m / 60), days = Math.floor(h / 24);
      return days ? `${days} d ${h % 24} h` : h ? `${h} h ${m % 60} min` : `${m} min`;
    };
    const why = { offline: 'La terminal no respondía', error: 'La descarga falló', stopped: 'El sistema estaba detenido o la descarga en pausa' };
    const fact = (label, value) => `<div><dt>${label}</dt><dd>${value}</dd></div>`;
    return `
      <section class="card device-detail">
        <h3>Registrado en la terminal</h3>
        ${c ? `<dl class="device-facts">
          ${fact('Usuarios', `${n(c.users)}${c.capacity ? ` <small>de ${n(c.capacity)}</small>` : ''}`)}
          ${fact('Con rostro', n(c.faces))}${fact('Con huella', n(c.fingerprints))}${fact('Con tarjeta', n(c.cards))}
          ${fact('Modelo', `<span>${UI.esc(c.model || '—')}</span>${c.firmware ? ` <small>${UI.esc(c.firmware)}</small>` : ''}`)}</dl>`
        : '<p class="cell-muted">No se pudo consultar: la terminal no responde.</p>'}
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
      const [s, d] = await Promise.all([API.get(this.url('status')), Auth.can('devices.edit') ? API.get(this.url('detail')).catch(() => null) : null]);
      if (id !== this.deviceId) return; // se eligió otro equipo mientras respondía
      const row = document.getElementById('deviceKpisRow');
      if (!row || !s) return;
      const stat = (label, value, sub) => `<div class="stat"><span class="stat-label">${label}</span><span class="stat-value">${value}</span><span class="stat-sub">${sub}</span></div>`;
      row.innerHTML = `
        <div class="stat-grid compact">
          ${stat('Estado', `<span class="${s.is_online ? 'state-on' : 'state-off'}">${s.is_online ? 'En línea' : 'Sin conexión'}</span>`, `Dirección ${UI.esc(s.ip_address)}`)}
          ${d ? stat(this.isDoor(s) ? 'Recepción de accesos' : 'Recepción de marcaciones', ...this.arrival(s, d)) : ''}
          ${d ? stat(this.isDoor(s) ? 'Último acceso' : 'Última marcación', ...this.moment(d.last_mark)) : ''}
          ${stat('Última descarga', ...this.moment(s.last_successful_sync))}
          ${stat(this.isDoor(s) ? 'Accesos descargados' : 'Marcaciones descargadas', Number(s.total_events_synced || 0).toLocaleString('es-CO'), 'Desde la instalación')}
        </div>`;
      if (d) document.getElementById('deviceDetail').innerHTML = this.detailHtml(s, d);
      document.getElementById('deviceOfflineAlertContainer').innerHTML = s.is_online || s.is_active === false ? '' : `
        <div class="notice"><strong>La terminal no responde.</strong> Verifica que esté encendida y conectada a la red. Las marcaciones se conservan en la terminal y se descargan al recuperar la conexión.</div>`;
    } catch (e) {
      console.error(e);
      const row = document.getElementById('deviceKpisRow');
      if (row) row.innerHTML = `<div class="notice">No se pudo consultar el estado de la terminal.</div>`;
    }
  },

  async loadConfig() {
    if (!Auth.can('devices.edit')) return;
    try {
      const [c] = await Promise.all([API.get(this.url('config')), this._devices]); // la frecuencia sale de la lista completa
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
      Toast.show('No se pudo cargar la conexión de la terminal', 'error');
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
      Toast.show(r.is_online ? 'La terminal responde' : `La terminal no responde en ${UI.esc(r.ip_address)}`, r.is_online ? 'success' : 'warning');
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
  openAdd(purpose = 'attendance') {
    Modal.open('Agregar terminal biométrica', `
      <form id="addDeviceForm">
        <p class="form-intro">Primero se prueba la conexión y se verifica la terminal. No se realiza ningún cambio en ella y se agrega en pausa.</p>
        <div class="choices" role="radiogroup" aria-label="Uso de la terminal">
          <label class="choice"><input type="radio" name="newPurpose" value="attendance" ${purpose === 'attendance' ? 'checked' : ''}><span>Asistencia<small>Registra entradas y salidas de todo el personal.</small></span></label>
          <label class="choice"><input type="radio" name="newPurpose" value="access" ${purpose === 'access' ? 'checked' : ''}><span>Solo acceso<small>Controla una puerta, como la de UCI. Solo registra al personal autorizado y no se incluye en la asistencia.</small></span></label>
        </div>
        <div class="field"><label for="newName">Nombre</label><input id="newName" required maxlength="80" autocomplete="off" placeholder="Por ejemplo, Entrada de urgencias"></div>
        <div class="form-row">
          <div class="field"><label for="newIp">Dirección IP</label><input id="newIp" required autocomplete="off" inputmode="decimal" placeholder="192.168.1.50" pattern="\\s*(\\d{1,3}\\.){3}\\d{1,3}\\s*" title="Cuatro números separados por puntos"></div>
          <div class="field"><label for="newPort">Puerto</label><input id="newPort" type="number" min="1" max="65535" value="80" required></div>
          <div class="field"><label for="newUser">Usuario de la terminal</label><input id="newUser" required value="admin" autocomplete="off"></div>
          <div class="field"><label for="newPass">Contraseña de la terminal</label><input id="newPass" type="password" required autocomplete="new-password"></div>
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
          Toast.show('Terminal agregada en pausa', 'success');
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
    if (this.isDoor(d)) return `<div class="rules device-setup">${UI.settingGroup(`Puesta en marcha: ${this.name(d)}`, 'Sigue este orden. En pausa no se descarga nada ni se aplican cambios automáticos.', [
      UI.settingRow('1. Verificar', 'Muestra los usuarios registrados en la terminal y comprueba la hora. No realiza cambios.', '<button class="btn btn-secondary" onclick="DevicePage.review(this)">Verificar terminal</button>'),
      UI.settingRow('2. Autorizar personal', 'Por departamento o por cargo, con permisos y bloqueos individuales.', '<button class="btn btn-secondary" onclick="DevicePage.switchTab(\'access_people\')">Elegir</button>'),
      UI.settingRow('3. Sincronizar el personal', 'Prueba primero con un empleado. Después sincroniza al resto y retira a quien no tenga permiso.', '<button class="btn btn-secondary" onclick="DevicePage.openSend()">Sincronizar</button>'),
      UI.settingRow('4. Activar', 'Ajusta la hora, conserva solo al personal autorizado e inicia el registro de accesos.', '<button class="btn btn-primary" onclick="DevicePage.activate()">Activar</button>'),
      d.total_events_synced ? '' : '<div class="setup-remove"><button class="link-btn" onclick="DevicePage.remove()">Eliminar esta terminal</button></div>',
    ])}</div>`;
    return `<div class="rules device-setup">${UI.settingGroup(`Puesta en marcha: ${this.name(d)}`, 'Sigue este orden. Puedes hacerlo en varios días: mientras esté en pausa no afecta al control de asistencia.', [
      UI.settingRow('1. Verificar', 'Compara sus usuarios con los empleados y comprueba la hora. No realiza cambios.', '<button class="btn btn-secondary" onclick="DevicePage.review(this)">Verificar terminal</button>'),
      UI.settingRow('2. Sincronizar el personal', 'Envía únicamente los empleados, fotos y huellas que falten. Puedes probar antes con un empleado.', '<button class="btn btn-secondary" onclick="DevicePage.openSend()">Sincronizar</button>'),
      UI.settingRow('3. Activar', 'Ajusta la hora de la terminal e inicia la descarga de marcaciones desde ese momento. Las anteriores no se importan.', '<button class="btn btn-primary" onclick="DevicePage.activate()">Activar</button>'),
      this.isMain(d) || d.total_events_synced ? '' : '<div class="setup-remove"><button class="link-btn" onclick="DevicePage.remove()">Eliminar esta terminal</button></div>',
    ])}</div>`;
  },

  reportHtml(r, saved = false) {
    const n = v => Number(v || 0).toLocaleString('es-CO'), door = r.purpose === 'access';
    const item = (good, text) => `<li class="${good ? 'good' : 'warn'}">${good ? Icons.check() : '!'}<span>${text}</span></li>`;
    const list = (title, rows, text) => rows.length ? `<details class="report-list"><summary>${title}</summary><ul>${rows.slice(0, 200).map(x => `<li>${text(x)}</li>`).join('')}</ul></details>` : '';
    return `<div class="device-report">
      <strong>La terminal responde</strong>
      <div class="cell-muted">${UI.esc(r.model || 'Modelo desconocido')}${r.firmware ? ` · versión ${UI.esc(r.firmware)}` : ''}${r.capacity ? ` · hasta ${n(r.capacity)} usuarios` : ''}</div>
      <ul>
        ${item(!r.conflicts.length, r.conflicts.length ? `Códigos que pertenecen a otro empleado: ${n(r.conflicts.length)}. Corrígelos en la terminal antes de activarla.` : 'No hay códigos asignados a otro empleado.')}
        ${door ? `${r.employees ? item(!r.missing, r.missing ? `Faltan ${n(r.missing)} de ${n(r.employees)} empleados autorizados.` : `Los ${n(r.employees)} empleados autorizados están registrados.`) : item(false, 'Aún no hay personal autorizado.')}
        ${r.extra ? item(false, `${n(r.extra)} empleados pueden abrir la puerta sin permiso. Se retiran, o se bloquean si están inactivos, al sincronizar o activar.`) : ''}
        ${r.unknown.length ? item(false, `${n(r.unknown.length)} usuarios no están en el sistema y pueden abrir la puerta.`) : ''}` : item(!r.missing, r.missing ? `Faltan ${n(r.missing)} de ${n(r.employees)} empleados que marcan aquí.` : `Los ${n(r.employees)} empleados que marcan aquí están registrados.`) + (r.extra ? item(false, `${n(r.extra)} empleados inactivos, o que no marcan aquí, todavía pueden marcar. Se bloquean al sincronizar o activar.`) : '')}
        ${r.blocked ? item(true, `${n(r.blocked)} empleados están bloqueados: están inactivos o no marcan aquí.`) : ''}
        ${r.missing_faces ? item(false, `${n(r.missing_faces)} empleados con foto en el sistema no tienen rostro en la terminal.`) : ''}
        ${item(r.clock_ok, r.clock_ok ? 'La hora es correcta.' : 'La hora o la zona horaria es incorrecta. Se corrige al activar la terminal.')}
        ${item(true, `${n(r.users)} usuarios: ${n(r.faces)} con rostro y ${n(r.fingerprints)} con huella.`)}
      </ul>
      ${list(`Códigos de otro empleado (${n(r.conflicts.length)})`, r.conflicts, c => `<code>${UI.esc(c.code)}</code> En la terminal: ${UI.esc(c.device_name)}. En el sistema: ${UI.esc(c.employee_name)}`)}
      ${list(`Usuarios que no están en el sistema (${n(r.unknown.length)})`, r.unknown, u => `<code>${UI.esc(u.code)}</code> ${UI.esc(u.name)}`)}
      ${door && saved && r.unknown.length ? '<button class="btn btn-secondary btn-sm report-remove" onclick="DevicePage.removeUnknown()">Eliminarlos de la terminal</button>' : ''}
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
      () => API.post(`/api/device/devices/${id}/remove-unknown`, { codes }), r => `${r.removed} usuarios eliminados`, 'danger');
  },

  async openSend() {
    const d = this.current(), door = this.isDoor(d);
    let employees = [];
    try {
      if (door) employees = (await API.get(`/api/device/devices/${d.id}/access`)).people.map(p => ({ id: p.id, first_name: p.name, last_name: '', employee_code: p.code }));
      else employees = (await API.get('/api/employees?limit=1000&is_active=true')) || [];
    } catch (e) { console.warn(e); }
    if (door && !employees.length) { Toast.show('Primero autoriza al personal', 'warning'); return this.switchTab('access_people'); }
    Modal.open(`Sincronizar ${d.name || 'la terminal'}`, `
      <p class="form-intro">Se compara con la terminal y se envía únicamente lo que falte: empleados, tarjetas, fotos y huellas. Lo ya registrado no se modifica.</p>
      <div class="choices">
        <label class="choice"><input type="radio" name="sendWho" value="one" checked><span>Probar con un empleado<small>Recomendado la primera vez.</small></span></label>
        <label class="choice"><input type="radio" name="sendWho" value="all"><span>${door ? `Los ${employees.length} empleados autorizados<small>También retira de la terminal a quienes no tienen permiso.</small>` : 'Todo el personal que marca aquí<small>Puede tardar varios minutos. También bloquea a quien no debe marcar. Se recomienda hacerlo fuera de las horas de entrada y salida.</small>'}</span></label>
      </div>
      <div id="sendPicker" class="field"><label for="sendSearch">Empleado</label>${UI.picker('sendSearch', 'sendEmployee', employees)}</div>`, `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
      <button class="btn btn-primary" id="sendBtn">Sincronizar</button>`);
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
    const title = { running: job.step || 'Sincronizando…', done: job.total || job.removed || job.blocked ? 'Sincronización finalizada' : 'No había pendientes por sincronizar', stopped: 'Sincronización detenida', error: 'La sincronización se interrumpió' }[job.status];
    box.innerHTML = `
      <div class="card report-card" aria-live="polite">
        <div class="send-head"><strong>${UI.esc(title)}</strong>${running ? '<button class="btn btn-secondary btn-sm" onclick="DevicePage.stopSend(this)">Detener</button>' : ''}</div>
        ${job.message ? `<div class="notice">${UI.esc(job.message)}</div>` : ''}
        ${running || job.total ? `<div class="progress ${running && !job.total ? 'busy' : ''}"><div ${job.total ? `style="width:${percent}%"` : ''}></div></div>` : ''}
        ${job.total ? `<p class="cell-muted">${job.done} de ${job.total} empleados. Sincronizados: ${job.users} empleados, ${job.photos} fotos y ${job.fingerprints} huellas.</p>` : ''}
        ${job.removed ? `<p class="cell-muted">Retirados de la terminal por no tener permiso: ${job.removed}.</p>` : ''}
        ${job.blocked ? `<p class="cell-muted">Bloqueados en la terminal, por estar inactivos o no marcar aquí: ${job.blocked}.</p>` : ''}
        ${job.failed ? `<details class="report-list" ${running ? '' : 'open'}><summary>Con error: ${job.failed}</summary><ul>${job.errors.slice(0, 200).map(x => `<li>${UI.esc(x)}</li>`).join('')}</ul></details>` : ''}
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
    this.deviceAction(`Activar ${this.name(this.current())}`, this.isDoor(this.current()) ? 'Se ajustará la hora, se retirará a quien no tenga permiso y desde ahora la puerta abrirá solo a los autorizados.' : 'Se ajustará la hora de la terminal y desde ahora sus marcaciones se incluirán en la asistencia.',
      () => API.post(`/api/device/devices/${id}/activate`, {}),
      r => r?.missing && !door ? `Terminal activada. Faltan ${r.missing} empleados: usa «Sincronizar»` : 'Terminal activada');
  },
  pause() {
    const id = this.deviceId;
    this.deviceAction(`Pausar ${this.name(this.current())}`, this.isDoor(this.current()) ? 'La puerta seguirá abriendo al personal ya registrado, aunque se le retire el permiso, hasta que se active de nuevo.' : 'Sus marcaciones dejarán de descargarse. Se conservan en la terminal y se descargan al activarla de nuevo.',
      () => API.post(`/api/device/devices/${id}/pause`, {}), r => r?.only_here ? `Terminal en pausa. ${r.only_here} ${r.only_here === 1 ? 'empleado solo marca' : 'empleados solo marcan'} aquí: asigna otra terminal en su ficha` : 'Terminal en pausa');
  },
  remove() {
    const id = this.deviceId;
    this.deviceAction(`Eliminar ${this.name(this.current())}`, this.isDoor(this.current()) ? 'Solo se elimina su conexión en el sistema. El personal registrado en la terminal podrá seguir abriendo la puerta.' : 'Solo se elimina su conexión en el sistema. La terminal no se modifica.',
      async () => { await API.delete(`/api/device/devices/${id}`); this.deviceId = null; }, 'Terminal eliminada', 'danger');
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
      <p class="form-intro">Importa de la terminal las marcaciones de esas fechas. Las que ya están en el sistema no se duplican.</p>
      <div class="form-row">
        <div class="field"><label for="syncFrom">Desde</label><input type="date" id="syncFrom" value="${UI.isoDate(new Date(today.getFullYear(), today.getMonth(), 1))}" max="${UI.isoDate()}"></div>
        <div class="field"><label for="syncTo">Hasta</label><input type="date" id="syncTo" value="${UI.isoDate()}" max="${UI.isoDate()}"></div>
      </div>`, `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
      <button class="btn btn-primary" id="confirmSyncBtn">Importar marcaciones</button>`);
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
        <strong>Sincronizando con la terminal…</strong>
        <div class="progress busy"><div></div></div>
      </div>
      <div class="list-head">
        <p>Últimas descargas de marcaciones${this.devices.length > 1 ? ` de <strong>${this.name(this.current())}</strong>` : ''}.</p>
        <label class="select-all"><input type="checkbox" id="logsOnlyUseful"> Solo con marcaciones nuevas o con error</label>
      </div>
      <div class="table-card"><div class="table-wrap">
        <table class="table-auto">
          <thead><tr><th>Fecha</th><th>Resultado</th><th class="num">Marcaciones nuevas</th><th class="num hide-mobile">Leídas de la terminal</th><th class="hide-mobile">Detalle</th></tr></thead>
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
      }).join('') : `<tr><td colspan="5">${onlyUseful ? UI.empty('Sin resultados', 'Las últimas 500 descargas no incluyeron marcaciones nuevas.') : UI.empty('Aún no hay descargas')}</td></tr>`;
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
        ${!Auth.can('doors.open') ? '' : UI.settingGroup('Puerta', which, [
          action('Abrir la puerta', 'La abre durante unos segundos, igual que una identificación válida.', 'Abrir puerta', 'remoteOpenDoor'),
          action('Cerrar la puerta', 'La bloquea de inmediato.', 'Cerrar puerta', 'remoteCloseDoor'),
        ])}
        ${UI.settingGroup('Terminal', which, [
          action('Ajustar la hora', 'Copia la hora del servidor, si no coincide. También se ajusta automáticamente cada día.', 'Ajustar hora', 'remoteSyncTime'),
          action('Reiniciar la terminal', 'Tarda uno o dos minutos. Durante ese tiempo no se puede marcar.', 'Reiniciar', 'remoteReboot', 'btn-danger'),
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
    Modal.confirm(`Cerrar la puerta${this.suffix()}`, 'Se bloqueará ahora mismo. Comprueba que no esté en uso.',
      () => this.command(this.url('close-door'), 'Cerrando la puerta…', 'Orden de cierre enviada'), 'warning');
  },
  remoteSyncTime() {
    return this.command(this.url('sync-time'), 'Ajustando la hora…', 'Hora de la terminal ajustada');
  },
  remoteReboot() {
    Modal.confirm(`Reiniciar ${this.devices.length > 1 ? this.name(this.current()) : 'la terminal'}`, 'Tarda uno o dos minutos y durante ese tiempo no se puede marcar.',
      () => this.command(this.url('reboot'), 'Enviando la orden…', 'La terminal se está reiniciando'));
  },

  // ── Verificación y voz ─────────────────────────────────────────────────────
  async renderSecurity(content) {
    content.innerHTML = `
      <div class="rules">
        <div id="securityNotice"></div>
        ${UI.settingGroup('Método de autenticación', '', [
          `<div class="field"><label for="secVerifyMode">Modo de verificación</label>
            <select id="secVerifyMode" disabled>
              <option value="faceOnly">Solo rostro</option><option value="faceAndCard">Rostro y tarjeta (ambos)</option>
              <option value="faceOrCard">Rostro o tarjeta</option><option value="faceOrFp">Rostro o huella</option>
            </select>
            <div class="field-hint">Si la terminal tiene otra combinación, por ejemplo rostro, huella o tarjeta, aquí aparece «Rostro o tarjeta». Al aplicar un modo se reemplaza el que tenga.</div></div>
          <div class="form-end"><button class="btn btn-primary" id="btnVerifyMode" onclick="DevicePage.setVerifyMode()" disabled>Aplicar modo</button></div>`,
        ])}
        ${UI.settingGroup('Voz', '', [UI.settingRow('Avisos de voz', 'La terminal emite un mensaje de voz al marcar. El volumen se ajusta en la propia terminal.', '', 'secVoice')])}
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
        document.getElementById('securityNotice').innerHTML = '<div class="notice"><strong>No se pudo consultar la terminal.</strong> Estos ajustes se podrán cambiar cuando vuelva la conexión.</div>';
        return;
      }
      select.value = res.mode;
      select.disabled = voice.disabled = false;
      voice.checked = !!res.voice_prompt;
      select.addEventListener('change', () => { document.getElementById('btnVerifyMode').disabled = false; });
    } catch (e) {
      console.error(e);
      Toast.show('No se pudieron leer los ajustes de la terminal', 'error');
    }
  },

  setVerifyMode() {
    const select = document.getElementById('secVerifyMode');
    Modal.confirm(`Cambiar el modo de verificación${this.suffix()}`,
      `Desde ahora se marcará con: <strong>${select.selectedOptions[0].textContent}</strong>. No se aceptará ningún otro método.`,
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
