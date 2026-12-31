/* device.js — Estado y configuración del biométrico */

const DevicePage = {
  currentTab: 'device_status',
  pollInterval: null,
  pollUntil: 0,

  async render(tab = 'device_status') {
    const tabs = [['device_status', 'Estado y conexión'],
      ...(Auth.isAdmin() ? [['remote_control', 'Control remoto'], ['device_settings', 'Verificación y voz']] : []),
      ['sync_history', 'Historial']];
    document.getElementById('pageContent').innerHTML = `
      <div class="tabs-container">
        ${tabs.map(([id, name]) => `<button class="tab-btn" data-tab="${id}" onclick="DevicePage.switchTab('${id}')">${name}</button>`).join('')}
      </div>
      <div id="deviceTabContent"></div>`;
    await this.switchTab(tabs.some(([id]) => id === tab) ? tab : 'device_status');
  },

  async switchTab(tab) {
    this.currentTab = tab;
    // Sincronizar el hash con la pestaña activa
    const targetHash = tab === 'device_status' ? '#device' : `#device/${tab}`;
    if (window.location.hash !== '#device' && window.location.hash !== targetHash) {
      window.location.hash = targetHash.slice(1);
      return;
    }
    this.stopPolling();
    document.querySelectorAll('.tab-btn').forEach(btn => btn.classList.toggle('active', btn.dataset.tab === tab));
    document.querySelector('.tab-btn.active')?.scrollIntoView({ block: 'nearest', inline: 'center' });

    const content = document.getElementById('deviceTabContent');
    if (!content) return;
    if (tab === 'remote_control') content.innerHTML = this.remoteHtml();
    else if (tab === 'device_settings') await this.renderSecurity(content);
    else if (tab === 'sync_history') await this.renderHistory(content);
    else await this.renderStatus(content);
  },

  // ── Estado y conexión ──────────────────────────────────────────────────────
  async renderStatus(content) {
    const admin = Auth.isAdmin();
    content.innerHTML = `
      <div class="list-head">
        <p>El sistema se conecta con el equipo y descarga las marcas nuevas.</p>
        <div class="list-head-actions device-actions">
          <button class="btn btn-secondary" id="btnCheckConnection" onclick="DevicePage.checkConnection(this)">Verificar conexión</button>
          ${admin ? `
            <button class="btn btn-secondary" id="btnHistoricSync" onclick="DevicePage.historicSync()">Importar por fechas</button>
            <button class="btn btn-primary" id="btnManualSync" onclick="DevicePage.manualSync()">Sincronizar ahora</button>` : ''}
        </div>
      </div>
      <div id="deviceKpisRow"><div class="skeleton sk-kpi"></div></div>
      <div id="deviceOfflineAlertContainer"></div>
      ${admin ? `
        <form id="deviceForm" class="device-form">
          <div class="grid-2">
            <section class="card rule-group">
              <h3>Conexión con el equipo</h3>
              <div class="form-row">
                <div class="field"><label for="cfgIp">Dirección IP</label><input id="cfgIp" required autocomplete="off"></div>
                <div class="field"><label for="cfgPort">Puerto</label><input id="cfgPort" type="number" min="1" max="65535" required></div>
                <div class="field"><label for="cfgUser">Usuario del equipo</label><input id="cfgUser" required autocomplete="off"></div>
                <div class="field"><label for="cfgPass">Contraseña del equipo</label><input id="cfgPass" type="password" placeholder="Sin cambios" autocomplete="new-password"></div>
              </div>
            </section>
            <section class="card rule-group">
              <h3>Descarga automática</h3>
              ${UI.settingRow('Descargar las marcas automáticamente', 'Si la apagas, las marcas llegan únicamente al sincronizar a mano.', '', 'cfgAutoSync')}
              <div id="syncOptionsContainer">${UI.settingRow('Cada cuánto', '1 minuto es lo más cercano a tiempo real.', UI.unitInput('cfgInterval', 'Minutos entre descargas', 'min', 'min="1" max="60" required'))}</div>
            </section>
          </div>
          <div class="form-end"><button type="submit" class="btn btn-primary" id="btnSaveDevice" disabled>Guardar conexión</button></div>
        </form>` : ''}`;
    document.getElementById('deviceForm')?.addEventListener('submit', e => { e.preventDefault(); this.saveConfig(); });
    document.getElementById('cfgAutoSync')?.addEventListener('change', () => this.toggleSyncOptions());
    await Promise.all([this.loadStatus(), this.loadConfig()]);
  },

  async loadStatus() {
    try {
      const s = await API.get('/api/device/status');
      const row = document.getElementById('deviceKpisRow');
      if (!row || !s) return;
      const last = s.last_successful_sync && new Date(s.last_successful_sync);
      const lastDay = last && (UI.isoDate(last) === UI.isoDate() ? 'Hoy' : last.toLocaleDateString('es', { day: 'numeric', month: 'short', year: 'numeric' }));
      const stat = (label, value, sub) => `<div class="stat"><span class="stat-label">${label}</span><span class="stat-value">${value}</span><span class="stat-sub">${sub}</span></div>`;
      row.innerHTML = `
        <div class="stat-grid compact">
          ${stat('Estado', `<span class="${s.is_online ? 'state-on' : 'state-off'}">${s.is_online ? 'En línea' : 'Sin conexión'}</span>`, `Dirección ${UI.esc(s.ip_address)}`)}
          ${stat('Última sincronización', last ? last.toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit', hour12: false }) : 'Nunca', lastDay || '')}
          ${stat('Marcas descargadas', Number(s.total_events_synced || 0).toLocaleString('es-CO'), 'Desde que se instaló')}
        </div>`;
      document.getElementById('deviceOfflineAlertContainer').innerHTML = s.is_online ? '' : `
        <div class="notice"><strong>El biométrico no responde.</strong> Revisa que esté encendido y conectado a la red. Las marcas quedan guardadas en el equipo: cuando vuelva, usa «Importar por fechas» para traer las de esas horas.</div>`;
    } catch (e) {
      console.error(e);
      const row = document.getElementById('deviceKpisRow');
      if (row) row.innerHTML = `<div class="notice">No se pudo consultar el estado del biométrico.</div>`;
    }
  },

  async loadConfig() {
    if (!Auth.isAdmin()) return;
    try {
      const c = await API.get('/api/device/config');
      const set = (id, value) => { document.getElementById(id).value = value ?? ''; };
      if (!c || !document.getElementById('deviceForm')) return;
      set('cfgIp', c.ip_address); set('cfgPort', c.port); set('cfgUser', c.username); set('cfgPass', '');
      set('cfgInterval', c.sync_interval_minutes || 1);
      document.getElementById('cfgAutoSync').checked = c.automatic_sync_enabled;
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
    const body = {
      ip_address: value('cfgIp'),
      port: parseInt(value('cfgPort'), 10),
      username: value('cfgUser'),
      automatic_sync_enabled: document.getElementById('cfgAutoSync').checked,
      sync_interval_minutes: parseInt(value('cfgInterval'), 10) || 1,
    };
    const password = document.getElementById('cfgPass').value;
    if (password) body.password = password;
    try {
      await API.put('/api/device/config', body);
      Toast.show('Conexión guardada', 'success');
      await Promise.all([this.loadStatus(), this.loadConfig()]);
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  async checkConnection(button) {
    button.classList.add('btn-loading');
    try {
      const r = await API.post('/api/device/check-connection', {});
      Toast.show(r.is_online ? 'El biométrico responde' : `El biométrico no responde en ${UI.esc(r.ip_address)}`, r.is_online ? 'success' : 'warning');
      this.loadStatus();
      window.updateDeviceBadge?.();
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    } finally {
      button.classList.remove('btn-loading');
    }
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
    return this.startSync('/api/device/sync', {}, 'Sincronización iniciada');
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
      this.startSync('/api/device/sync-historic', { start_date, end_date }, 'Importación iniciada');
    };
  },

  async renderHistory(content) {
    content.innerHTML = `
      <div id="syncProgressBar" class="card sync-progress" hidden>
        <strong>Sincronizando con el biométrico…</strong>
        <div class="progress busy"><div></div></div>
      </div>
      <div class="list-head">
        <p>Últimas descargas de marcas.</p>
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
      const all = await API.get(`/api/device/logs?limit=${onlyUseful ? 500 : 50}`) || [];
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
    return `
      <div class="rules">
        ${UI.settingGroup('Puerta', '', [
          action('Abrir la puerta', 'La abre por unos segundos, como si alguien se identificara.', 'Abrir puerta', 'remoteOpenDoor'),
          action('Cerrar la puerta', 'La bloquea de inmediato.', 'Cerrar puerta', 'remoteCloseDoor'),
        ])}
        ${UI.settingGroup('Equipo', '', [
          action('Ajustar la hora', 'Copia la hora del servidor. También se hace solo cada día a las 03:00.', 'Ajustar hora', 'remoteSyncTime'),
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

  remoteOpenDoor() {
    Modal.confirm('Abrir la puerta', 'Se abrirá ahora mismo y quedará registrado en la auditoría.',
      () => this.command('/api/device/open-door', 'Abriendo la puerta…', 'Orden de apertura enviada'), 'warning');
  },
  remoteCloseDoor() {
    Modal.confirm('Cerrar la puerta', 'Se bloqueará ahora mismo. Comprueba que nadie la esté usando.',
      () => this.command('/api/device/close-door', 'Cerrando la puerta…', 'Orden de cierre enviada'), 'warning');
  },
  remoteSyncTime() {
    return this.command('/api/device/sync-time', 'Ajustando la hora…', 'Hora del equipo ajustada');
  },
  remoteReboot() {
    Modal.confirm('Reiniciar el equipo', 'Tarda uno o dos minutos y mientras tanto nadie puede marcar.',
      () => this.command('/api/device/reboot', 'Enviando la orden…', 'El equipo se está reiniciando'));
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
      const res = await API.get('/api/device/security');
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
    Modal.confirm('Cambiar el modo de verificación',
      `Desde ahora se marcará con: <strong>${select.selectedOptions[0].textContent}</strong>. Quien use otro medio no podrá marcar.`,
      async () => {
        const ok = await this.command('/api/device/security/verify-mode', 'Aplicando el modo…', 'Modo de verificación aplicado', { mode: select.value });
        if (ok) document.getElementById('btnVerifyMode').disabled = true;
      }, 'warning');
  },

  async setVoice(input) {
    // El equipo solo permite activar o silenciar la voz; el servidor lo recibe como volumen
    const ok = await this.command('/api/device/security/volume', 'Aplicando…', input.checked ? 'Avisos de voz activados' : 'Avisos de voz silenciados', { volume: input.checked ? 50 : 0 });
    if (!ok) input.checked = !input.checked;
  },
};
