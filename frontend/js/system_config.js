/* system_config.js — Apariencia, correo, copias de seguridad, limpieza y tareas.
   Cada formulario guarda con PATCH solo sus campos: el PUT de este API restablece lo que no recibe. */

const SystemConfigPage = {
  currentTab: 'branding',
  settings: {},
  dirty: false,

  tabs: [
    ['branding', 'Apariencia'], ['email_settings', 'Correo'], ['backup_settings', 'Copias de seguridad'],
    ['maintenance', 'Limpieza de datos'], ['scheduler_settings', 'Tareas'], ['audit', 'Auditoría'], ['users', 'Usuarios'],
  ],

  async render(tab = 'branding') {
    document.getElementById('pageContent').innerHTML = `
      <div class="tabs-container">
        ${this.tabs.map(([id, name]) => `<button class="tab-btn" data-tab="${id}" onclick="SystemConfigPage.switchTab('${id}')">${name}</button>`).join('')}
      </div>
      <div id="systemTabContent"></div>`;
    await this.switchTab(this.tabs.some(([id]) => id === tab) ? tab : 'branding');
  },

  async switchTab(tab) {
    this.currentTab = tab;
    // Sincronizar el hash con la pestaña activa
    if (window.location.hash !== `#system/${tab}`) {
      window.location.hash = `system/${tab}`;
      return;
    }
    document.querySelectorAll('.tab-btn').forEach(btn => btn.classList.toggle('active', btn.dataset.tab === tab));
    document.querySelector('.tab-btn.active')?.scrollIntoView({ block: 'nearest', inline: 'center' });
    const content = document.getElementById('systemTabContent');
    if (!content) return;
    this.dirty = false;

    if (tab === 'users') return UsersPage.render('list', 'systemTabContent');
    if (tab === 'audit') return AuditPage.render('systemTabContent');
    if (tab === 'branding') return this.renderBranding(content);
    return this.renderForm(content, this.forms[tab]);
  },

  async loadSettings() {
    this.settings = await API.get('/api/settings') || {};
    return this.settings;
  },

  async save(data, message) {
    try {
      await API.patch('/api/settings', data);
      Object.assign(this.settings, data);
      this.dirty = false;
      Toast.show(message, 'success');
      return true;
    } catch (e) {
      console.error(e);
      Toast.show(UI.esc(e.message), 'error');
      return false;
    }
  },

  // ── Formularios de correo, copias, limpieza y tareas ───────────────────────
  async renderForm(content, form) {
    content.innerHTML = `
      <form class="rules" id="sysForm">
        ${form.html()}
        <div class="rules-save">${form.extraButton || ''}<button type="submit" class="btn btn-primary" id="btnSaveSystem" disabled>${form.button}</button></div>
      </form>
      ${form.after?.() || ''}`;
    const el = document.getElementById('sysForm');
    el.addEventListener('input', () => { this.dirty = true; form.update?.(); });
    el.addEventListener('submit', async e => {
      e.preventDefault();
      const data = UI.readFields(form.fields);
      form.prepare?.(data);
      if (await this.save(data, form.saved)) form.loaded?.();
    });
    try {
      await this.loadSettings();
      if (!el.isConnected || !UI.fillFields(form.fields, this.settings)) return;
      form.loaded?.();
      form.update?.();
      el.querySelectorAll('.rules-save .btn').forEach(b => { b.disabled = false; });
    } catch (e) {
      console.error(e);
      Toast.show('No se pudo cargar la configuración', 'error');
    }
  },

  emailProblem() {
    if (!this.settings.email_notifications_enabled) return 'Los correos están desactivados: no se envía ningún aviso ni reporte.';
    if (!this.settings.email_alerts_recipients) return 'No hay destinatarios: el reporte diario y los avisos no se envían a nadie.';
    return '';
  },

  forms: {
    email_settings: {
      button: 'Guardar correo',
      saved: 'Configuración de correo guardada',
      extraButton: '<button type="button" class="btn btn-secondary" id="btnTestEmail" disabled onclick="SystemConfigPage.testEmail()">Enviar correo de prueba</button>',
      fields: {
        sysEmailNotificationsEnabled: ['email_notifications_enabled', false],
        sysEmailAlertsRecipients: ['email_alerts_recipients', ''],
        sysAlertAdminDailyReport: ['alert_admin_daily_report', true],
        sysAlertEmployeeLateness: ['alert_employee_lateness', true],
        sysSmtpHost: ['smtp_host', 'smtp.gmail.com'],
        sysSmtpPort: ['smtp_port', 587],
        sysSmtpUseTls: ['smtp_use_tls', true],
        sysSmtpUsername: ['smtp_username', ''],
      },
      html: () => {
        const always = '<span class="badge badge-gray">Siempre</span>';
        return [
          UI.settingGroup('Correos del sistema', '', [
            UI.settingRow('Enviar correos', 'Interruptor general. Apagado, no se envía ninguno.', '', 'sysEmailNotificationsEnabled'),
            `<div class="field"><label for="sysEmailAlertsRecipients">Destinatarios</label>
              <input id="sysEmailAlertsRecipients" type="text" placeholder="persona1@empresa.com, persona2@empresa.com">
              <div class="field-hint">Reciben el reporte diario y los avisos. Separa los correos con comas.</div></div>`,
          ]),
          UI.settingGroup('Qué se envía', '', [
            UI.settingRow('Reporte diario', 'Asistencias, faltas y tardanzas del día. La hora se cambia en la pestaña Tareas.', '', 'sysAlertAdminDailyReport'),
            UI.settingRow('Llegada tarde al empleado', 'Le escribe a quien llega tarde, si tiene correo registrado.', '', 'sysAlertEmployeeLateness'),
            UI.settingRow('Ausencias del día', 'Lista de quienes no han marcado entrada.', always),
            UI.settingRow('Biométrico sin conexión', 'Cuando el equipo deja de responder.', always),
          ]),
          UI.settingGroup('Cuenta que envía los correos', 'Con Gmail se necesita una contraseña de aplicación, no la de la cuenta.', [
            `<div class="form-row">
              <div class="field"><label for="sysSmtpHost">Servidor de correo (SMTP)</label><input id="sysSmtpHost" type="text" required></div>
              <div class="field"><label for="sysSmtpPort">Puerto</label><input id="sysSmtpPort" type="number" min="1" max="65535" required></div>
              <div class="field"><label for="sysSmtpUsername">Correo de la cuenta</label><input id="sysSmtpUsername" type="email" autocomplete="off"></div>
              <div class="field"><label for="sysSmtpPassword">Contraseña</label><input id="sysSmtpPassword" type="password" autocomplete="new-password"></div>
            </div>`,
            UI.settingRow('Usar STARTTLS', 'Lo normal con el puerto 587. Apagado usa SSL, habitual en el puerto 465.', '', 'sysSmtpUseTls'),
          ]),
        ].join('');
      },
      loaded() {
        const input = document.getElementById('sysSmtpPassword');
        input.value = '';
        input.placeholder = SystemConfigPage.settings.smtp_password ? 'Guardada. Escribe otra para cambiarla' : 'Sin configurar';
      },
      prepare(data) {
        // Vacía significa "sin cambios"
        const password = document.getElementById('sysSmtpPassword').value;
        if (password) data.smtp_password = password;
      },
    },

    backup_settings: {
      button: 'Guardar copia automática',
      saved: 'Copia automática guardada',
      fields: {
        sysBackupDir: ['backup_dir', 'backups'],
        sysBackupRetentionDays: ['backup_retention_days', 7],
      },
      html: () => UI.settingGroup('Copia automática', 'Todos los días a las 04:00 se guarda una copia de los datos y las fotos.', [
        `<div class="field"><label for="sysBackupDir">Carpeta del servidor</label>
          <div class="input-action"><input id="sysBackupDir" type="text" required>
            <button type="button" class="btn btn-secondary" onclick="SystemConfigPage.selectBackupDirectory()">Elegir carpeta</button></div>
          <div class="field-hint">Mejor en otro disco: si falla el del sistema, la copia se salva.</div></div>`,
        UI.settingRow('Conservar las copias', 'Las más antiguas se borran solas.', UI.unitInput('sysBackupRetentionDays', 'Días que se conservan las copias', 'días', 'min="1" max="365" required')),
      ]),
      after: () => `
        <div class="rules rules-after">
          ${UI.settingGroup('Copia manual', '', [UI.settingRow('Descargar una copia ahora', 'Un archivo .zip con todos los datos y las fotos. Guárdalo en un lugar seguro.',
            `<button class="btn btn-secondary" id="btnExportBackup" onclick="SystemConfigPage.exportBackup()">${Icons.download()} Descargar</button>`),
            '<div id="exportProgress" class="busy-row" hidden><span>Preparando la copia. Puede tardar unos minutos.</span><div class="progress busy"><div></div></div></div>'])}
          <section class="card rule-group danger-zone">
            <h3>Restaurar una copia</h3>
            <p>Reemplaza <strong>todos los datos actuales</strong> por los de la copia. Lo registrado después de esa copia se pierde. Descarga antes una copia de hoy.</p>
            <div class="restore-row">
              <input id="restoreFileInput" type="file" accept=".zip,.sql,.backup" hidden>
              <button class="btn btn-secondary" onclick="document.getElementById('restoreFileInput').click()">Elegir archivo</button>
              <span id="restoreFileName" class="cell-muted">Ningún archivo elegido</span>
              <button class="btn btn-danger" id="btnRestoreBackup" onclick="SystemConfigPage.restoreBackup()" disabled>Restaurar</button>
            </div>
            <div id="restoreProgress" class="busy-row" hidden><span>Restaurando los datos. No cierres esta página.</span><div class="progress busy"><div></div></div></div>
          </section>
        </div>`,
      loaded() {
        const input = document.getElementById('restoreFileInput');
        input.onchange = () => {
          document.getElementById('restoreFileName').textContent = input.files[0]?.name || 'Ningún archivo elegido';
          document.getElementById('btnRestoreBackup').disabled = !input.files.length;
        };
      },
    },

    maintenance: {
      button: 'Guardar limpieza',
      saved: 'Configuración de limpieza guardada',
      extraButton: '<button type="button" class="btn btn-danger" id="btnManualCleanup" disabled onclick="SystemConfigPage.runManualCleanup()">Limpiar ahora</button>',
      fields: {
        sysCleanupEnabled: ['cleanup_enabled', false],
        sysCleanupTime: ['cleanup_time', '02:00'],
        sysCleanupAttendanceEnabled: ['cleanup_attendance_enabled', true],
        sysRetAttendance: ['retention_attendance_days', 1825],
        sysCleanupAuditEnabled: ['cleanup_audit_enabled', true],
        sysRetAudit: ['retention_audit_logs_days', 365],
        sysCleanupSyncEnabled: ['cleanup_sync_enabled', true],
        sysRetSync: ['retention_sync_logs_days', 30],
      },
      // [interruptor, días, nombre, clave en la respuesta del servidor]
      targets: [
        ['sysCleanupAttendanceEnabled', 'sysRetAttendance', 'Marcaciones de asistencia', 'attendance'],
        ['sysCleanupAuditEnabled', 'sysRetAudit', 'Historial de auditoría', 'audit_logs'],
        ['sysCleanupSyncEnabled', 'sysRetSync', 'Historial de descargas del biométrico', 'sync_logs'],
      ],
      html() {
        return UI.settingGroup('Limpieza automática', 'Borra para siempre los registros antiguos, para que el sistema no crezca sin límite.', [
          UI.settingRow('Limpiar todos los días', 'A la hora indicada.', UI.timeInput('sysCleanupTime', 'Hora de la limpieza'), 'sysCleanupEnabled'),
        ]) + UI.settingGroup('Qué se borra y cuánto se conserva', 'Se aplica tanto a la limpieza automática como a «Limpiar ahora».', this.targets.map(([toggle, days, name]) =>
          UI.settingRow(name, `<span id="${days}Hint"></span>`, UI.unitInput(days, `Días que se conserva: ${name}`, 'días', 'min="1" max="36500" required'), toggle)));
      },
      update() {
        this.targets.forEach(([toggle, days]) => {
          document.getElementById(`${days}Hint`).textContent = !document.getElementById(toggle).checked ? 'No se borra nunca.'
            : `Hoy se borraría lo anterior al ${SystemConfigPage.cutoff(document.getElementById(days).value)}.`;
        });
      },
    },

    scheduler_settings: {
      button: 'Guardar tareas',
      saved: 'Tareas guardadas',
      fields: {
        schedReportEnabled: ['alert_admin_daily_report', true],
        schedReportTime: ['daily_report_time', '19:00'],
        schedAbsencesTime: ['absences_check_time', '11:00'],
        schedCleanupEnabled: ['cleanup_enabled', false],
        schedCleanupTime: ['cleanup_time', '02:00'],
      },
      html: () => `
        <div id="schedEmailNotice"></div>
        ${UI.settingGroup('Por correo', '', [
          UI.settingRow('Aviso de ausencias', 'Lista de quienes no han marcado entrada a esa hora.', UI.timeInput('schedAbsencesTime', 'Hora del aviso de ausencias')),
          UI.settingRow('Reporte diario', 'Asistencias, faltas y tardanzas del día.', UI.timeInput('schedReportTime', 'Hora del reporte diario'), 'schedReportEnabled'),
        ])}
        ${UI.settingGroup('Mantenimiento', '', [
          UI.settingRow('Limpieza de datos', 'Borra registros antiguos. Lo que se conserva se elige en «Limpieza de datos».', UI.timeInput('schedCleanupTime', 'Hora de la limpieza'), 'schedCleanupEnabled'),
          UI.settingRow('Ajuste de la hora del biométrico', 'Todos los días, hora fija.', '<span class="fixed-time">03:00</span>'),
          UI.settingRow('Copia de seguridad', 'Todos los días, hora fija.', '<span class="fixed-time">04:00</span>'),
        ])}`,
      loaded() {
        const problem = SystemConfigPage.emailProblem();
        document.getElementById('schedEmailNotice').innerHTML = problem
          ? `<div class="notice">${problem} <button type="button" class="link-btn" onclick="SystemConfigPage.switchTab('email_settings')">Ir a Correo</button></div>` : '';
      },
    },
  },

  // Fecha a partir de la cual se conserva
  cutoff(days) {
    const n = parseInt(days, 10);
    if (!(n > 0)) return '…';
    return new Date(UI.daysAgo(n) + 'T00:00:00').toLocaleDateString('es', { day: 'numeric', month: 'long', year: 'numeric' });
  },

  // ── Correo ─────────────────────────────────────────────────────────────────
  testEmail() {
    // La prueba usa lo guardado en el servidor, no lo que está escrito en pantalla
    if (this.dirty) return Toast.show('Guarda los cambios antes de enviar la prueba', 'warning');
    Modal.open('Enviar correo de prueba', `
      <div class="field"><label for="testEmailRecipient">Enviar a</label>
        <input type="email" id="testEmailRecipient" value="${UI.esc(this.settings.smtp_username)}"></div>`, `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
      <button class="btn btn-primary" id="btnSendTestEmailSubmit">Enviar prueba</button>`);
    document.getElementById('btnSendTestEmailSubmit').onclick = async () => {
      const input = document.getElementById('testEmailRecipient');
      if (!input.value.trim() || !input.checkValidity()) return Toast.show('Escribe un correo válido', 'warning');
      const recipient = input.value.trim();
      Modal.close();
      Toast.show('Enviando la prueba…', 'info');
      try {
        await API.post('/api/settings/test-email', { recipient });
        Toast.show(`Prueba enviada a ${UI.esc(recipient)}`, 'success');
      } catch (e) {
        console.error(e);
        Toast.show(UI.esc(e.message), 'error', 8000);
      }
    };
  },

  // ── Copias de seguridad ────────────────────────────────────────────────────
  async exportBackup() {
    const button = document.getElementById('btnExportBackup'), progress = document.getElementById('exportProgress');
    button.disabled = true;
    progress.hidden = false;
    try {
      await UI.download('/api/backup/export', `copia_asistencia_${UI.isoDate()}.zip`);
      Toast.show('Copia descargada', 'success');
    } catch (e) {
      console.error(e);
      Toast.show(UI.esc(e.message), 'error');
    } finally {
      button.disabled = false;
      progress.hidden = true;
    }
  },

  restoreBackup() {
    const file = document.getElementById('restoreFileInput').files[0];
    if (!file) return;
    Modal.confirm('Reemplazar todos los datos',
      `Los datos actuales se reemplazarán por los de <strong>${UI.esc(file.name)}</strong>. No se puede deshacer.`,
      async () => {
        const button = document.getElementById('btnRestoreBackup'), progress = document.getElementById('restoreProgress');
        button.disabled = true;
        progress.hidden = false;
        const form = new FormData();
        form.append('file', file);
        try {
          await API.postForm('/api/backup/restore', form);
          Toast.show('Datos restaurados. Recargando…', 'success');
          setTimeout(() => window.location.reload(), 2000);
        } catch (e) {
          console.error(e);
          Toast.show(UI.esc(e.message), 'error', 8000);
          button.disabled = false;
          progress.hidden = true;
        }
      });
  },

  selectBackupDirectory() {
    const folder = '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>';
    Modal.open('Elegir carpeta', `
      <p class="form-intro">Carpeta del servidor: <strong id="dirBrowserPath"></strong></p>
      <div id="dirBrowserBody" class="dir-list"></div>`, `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
      <button class="btn btn-primary" id="btnSelectDirSubmit" disabled>Usar esta carpeta</button>`);
    let current = '';

    const open = async path => {
      const list = document.getElementById('dirBrowserBody');
      list.innerHTML = '<div class="loading-overlay"><div class="spinner"></div></div>';
      try {
        // Para el servidor "/" significa su propia carpeta; "/." es la raíz del disco
        const data = await API.get(`/api/backup/browse-directories?path=${encodeURIComponent(path === '/' ? '/.' : path)}`);
        if (!data || !list.isConnected) return;
        current = data.current_path;
        document.getElementById('dirBrowserPath').textContent = current;
        document.getElementById('btnSelectDirSubmit').disabled = false;
        const item = (target, name, icon) => {
          const b = document.createElement('button');
          b.type = 'button';
          b.className = 'dir-item';
          b.innerHTML = UI.icon(icon) + `<span>${UI.esc(name)}</span>`;
          b.onclick = () => open(target);
          return b;
        };
        list.replaceChildren(
          ...(data.parent_path ? [item(data.parent_path, 'Subir un nivel', '<path d="M12 19V5M5 12l7-7 7 7"/>')] : []),
          ...(data.subdirectories || []).map(d => item(d.path, d.name, folder)));
        if (!data.subdirectories?.length) list.insertAdjacentHTML('beforeend', '<p class="field-hint dir-empty">No hay carpetas dentro de esta.</p>');
      } catch (e) {
        list.innerHTML = `<div class="notice">${UI.esc(e.message)}</div>`;
        const home = document.createElement('button');
        home.type = 'button';
        home.className = 'btn btn-secondary btn-sm';
        home.textContent = 'Ir a la carpeta del sistema';
        home.onclick = () => open('');
        list.append(home);
      }
    };

    open(document.getElementById('sysBackupDir').value.trim());
    document.getElementById('btnSelectDirSubmit').onclick = () => {
      document.getElementById('sysBackupDir').value = current;
      this.dirty = true;
      Modal.close();
    };
  },

  // ── Limpieza ───────────────────────────────────────────────────────────────
  runManualCleanup() {
    // El servidor borra según lo guardado: con cambios pendientes se borraría algo distinto de lo que se ve
    if (this.dirty) return Toast.show('Guarda los cambios antes de limpiar', 'warning');
    const { targets, fields } = this.forms.maintenance;
    const active = targets.filter(([toggle]) => this.settings[fields[toggle][0]]);
    if (!active.length) return Toast.show('No hay nada elegido para borrar', 'warning');
    Modal.confirm('Borrar registros antiguos', `Se borrará para siempre:<span class="confirm-list">${active.map(([, days, name]) =>
      `<span>${name}: lo anterior al ${this.cutoff(this.settings[fields[days][0]])}</span>`).join('')}</span>`,
      async () => {
        const button = document.getElementById('btnManualCleanup');
        button.classList.add('btn-loading');
        try {
          const { stats } = await API.post('/api/settings/manual-cleanup', {});
          Modal.open('Limpieza terminada', `<dl class="data-list">${targets.map(([, , name, key]) =>
            `<div><dt>${name}</dt><dd>${Number(stats?.[key] || 0).toLocaleString('es-CO')} borrados</dd></div>`).join('')}</dl>`,
            '<button class="btn btn-primary" onclick="Modal.close()">Aceptar</button>');
        } catch (e) {
          console.error(e);
          Toast.show(UI.esc(e.message), 'error');
        } finally {
          button.classList.remove('btn-loading');
        }
      });
  },

  // ── Apariencia ─────────────────────────────────────────────────────────────
  presets: {
    light:    { name: 'Azul claro', p: '#2563eb', a: '#475569', b: '#f8fafc', s: '#ffffff' },
    default:  { name: 'Azul noche', p: '#3b82f6', a: '#00e676', b: '#060912', s: '#0c101e' },
    emerald:  { name: 'Esmeralda',  p: '#10b981', a: '#34d399', b: '#030712', s: '#0f172a' },
    ocean:    { name: 'Océano',     p: '#0ea5e9', a: '#38bdf8', b: '#0f172a', s: '#1e293b' },
    sunset:   { name: 'Coral',      p: '#f43f5e', a: '#fb7185', b: '#09050d', s: '#150d22' },
    steel:    { name: 'Acero',      p: '#a1a1aa', a: '#facc15', b: '#0f0f11', s: '#18181b' },
  },

  brandFields: {
    sysSystemName: ['system_name', ''],
    sysCompanyName: ['company_name', ''],
    sysPrimaryColor: ['primary_color', '#1e3a5f'],
    sysAccentColor: ['accent_color', '#00e676'],
    sysBgBaseColor: ['bg_base_color', '#f8fafc'],
    sysBgSurfaceColor: ['bg_surface_color', '#ffffff'],
  },
  colorIds: ['sysPrimaryColor', 'sysAccentColor', 'sysBgBaseColor', 'sysBgSurfaceColor'],

  async renderBranding(content) {
    const color = (id, name, hint) => `
      <div class="field"><label for="${id}">${name}</label>
        <div class="color-field"><input id="${id}" type="color"><span id="${id}Hex"></span></div>
        <div class="field-hint">${hint}</div></div>`;
    content.innerHTML = `
      <form class="rules" id="brandForm">
        ${UI.settingGroup('Identidad', '', [`
          <div class="form-row">
            <div class="field"><label for="sysSystemName">Nombre del sistema</label><input id="sysSystemName" type="text" required></div>
            <div class="field"><label for="sysCompanyName">Nombre de la empresa o sede</label><input id="sysCompanyName" type="text" required></div>
          </div>
          <span class="field-label">Logotipo</span>
          <div class="logo-field">
            <div id="sysLogoPreviewContainer" class="logo-preview">
              ${UI.icon('<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/>', 24)}
              <img id="sysLogoImgPreview" alt="Logotipo actual" hidden>
            </div>
            <div>
              <input id="sysLogoFileInput" type="file" accept=".png,.jpg,.jpeg,.svg" hidden>
              <button type="button" class="btn btn-secondary btn-sm" onclick="document.getElementById('sysLogoFileInput').click()">Elegir archivo</button>
              <div class="field-hint">PNG o SVG, máximo 2 MB. Se guarda al elegirlo.</div>
            </div>
          </div>`])}
        ${UI.settingGroup('Paleta', '', [`
          <div class="preset-grid">
            ${Object.entries(this.presets).map(([id, c]) => `
              <button type="button" class="preset-btn" data-preset="${id}" onclick="SystemConfigPage.applyPreset('${id}')">
                <span class="preset-swatches">${[c.p, c.s, c.b].map(x => `<span style="background:${x}"></span>`).join('')}</span>${c.name}
              </button>`).join('')}
          </div>`])}
        ${UI.settingGroup('Colores personalizados', '', [`
          <div class="form-row">
            ${color('sysPrimaryColor', 'Color principal', 'Botones, selección y enlaces. Se ajusta si no se lee bien sobre el fondo.')}
            ${color('sysAccentColor', 'Color secundario', 'Línea de los encabezados en los reportes PDF.')}
            ${color('sysBgBaseColor', 'Fondo de la página', 'Con un fondo oscuro, todo el sistema usa colores oscuros.')}
            ${color('sysBgSurfaceColor', 'Fondo de las tarjetas', 'También se usa en el menú y las ventanas.')}
          </div>`])}
        <div class="rules-save"><button type="submit" class="btn btn-primary" id="btnSaveBranding" disabled>Guardar apariencia</button></div>
      </form>`;

    this.colorIds.forEach(id => document.getElementById(id).addEventListener('input', () => {
      this.preset = 'custom';
      this.previewColors();
    }));
    document.getElementById('sysLogoFileInput').addEventListener('change', e => this.handleLogoUpload(e));
    document.getElementById('brandForm').addEventListener('submit', e => { e.preventDefault(); this.saveBranding(); });

    try {
      const data = await this.loadSettings();
      if (!UI.fillFields(this.brandFields, data)) return;
      // Solo se resalta la paleta si los colores guardados siguen siendo los suyos
      const saved = this.presets[data.theme_preset];
      this.preset = data.theme_preset;
      this.showColors(!!saved && saved.p === data.primary_color && saved.b === data.bg_base_color);
      this.showLogo(data.logo_path);
      document.getElementById('btnSaveBranding').disabled = false;
    } catch (e) {
      console.error(e);
      Toast.show('No se pudo cargar la apariencia', 'error');
    }
  },

  applyPreset(id) {
    const c = this.presets[id];
    [c.p, c.a, c.b, c.s].forEach((value, i) => { document.getElementById(this.colorIds[i]).value = value; });
    this.preset = id;
    this.previewColors();
  },

  showColors(isPreset) {
    this.colorIds.forEach(id => { document.getElementById(`${id}Hex`).textContent = document.getElementById(id).value.toUpperCase(); });
    document.querySelectorAll('.preset-btn').forEach(btn => {
      const active = isPreset && btn.dataset.preset === this.preset;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', String(active));
    });
  },

  previewColors() {
    this.showColors(this.preset !== 'custom');
    window.applyThemeColors(...this.colorIds.map(id => document.getElementById(id).value));
    // Al salir sin guardar se recuperan los colores guardados
    if (this.previewing) return;
    this.previewing = true;
    window.addEventListener('hashchange', () => { this.previewing = false; window.loadSystemBranding(); }, { once: true });
  },

  showLogo(path) {
    const img = document.getElementById('sysLogoImgPreview');
    img.hidden = !path;
    if (path) img.src = path;
    document.getElementById('sysLogoPreviewContainer').classList.toggle('has-logo', !!path);
  },

  async handleLogoUpload(event) {
    const file = event.target.files[0];
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) return Toast.show('El logotipo no puede pesar más de 2 MB', 'warning');
    const form = new FormData();
    form.append('file', file);
    try {
      const data = await API.postForm('/api/settings/logo', form);
      this.showLogo(data.logo_path);
      Toast.show('Logotipo guardado', 'success');
      await window.loadSystemBranding();
      if (this.previewing) window.applyThemeColors(...this.colorIds.map(id => document.getElementById(id).value));
    } catch (e) {
      console.error(e);
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  async saveBranding() {
    const data = { ...UI.readFields(this.brandFields), theme_preset: this.preset || 'custom' };
    if (!data.system_name || !data.company_name) return Toast.show('Escribe el nombre del sistema y el de la empresa', 'warning');
    if (await this.save(data, 'Apariencia guardada')) await window.loadSystemBranding();
  },
};
