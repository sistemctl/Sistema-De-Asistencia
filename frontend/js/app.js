/* app.js — Router SPA principal */

Auth.guard();  // Redirige a login si no hay token

const PAGES = {
  dashboard:  { module: DashboardPage,  title: 'Dashboard',   sub: 'Resumen general' },
  attendance: { module: AttendancePage, title: 'Asistencia',  sub: 'Registros del dispositivo' },
  access:     { module: AccessPage,     title: 'Accesos',     sub: 'Quién abrió cada puerta' },
  employees:  { module: EmployeesPage,  title: 'Empleados',   sub: 'Gestión de personal' },
  leaves:     { module: LeavesPage,     title: 'Novedades',   sub: 'Gestión de incapacidades, vacaciones y licencias' },
  parameters: { module: ParametersPage, title: 'Configuración General', sub: 'Configuración de departamentos, cargos y horarios' },
  reports:    { module: ReportsPage,    title: 'Reportes',    sub: 'Exportar datos' },
  device:     { module: DevicePage,     title: 'Dispositivo', sub: 'Biométricos y descarga de marcas' },
  system:     { module: SystemConfigPage,     title: 'Configuración del Sistema', sub: 'Apariencia, correo, copias de seguridad y auditoría' },
  users:      { module: UsersPage,      title: 'Usuarios',    sub: 'Quién puede entrar y qué puede hacer' },
};

let currentPage = '';
let devicePollInterval = null;

function navigate(page) {
  // Extraer la página base si tiene sufijos de sub-ruta (ej: reports/records -> reports)
  const basePage = page.split('/')[0];
  if (!PAGES[basePage]) return;

  // Control de accesos en el frontend
  const user = Auth.user();
  // Volver a entrar con la página permitida: cambiar solo el nombre dejaba cargar la pantalla
  // original y las dos se peleaban por la dirección sin parar
  if ((basePage === 'users' && !Auth.canManageUsers()) || (basePage === 'access' && !Auth.canViewAccess()) ||
      ((basePage === 'device' || basePage === 'system') && user?.role !== 'admin')) {
    return navigate('dashboard');
  }

  const previousBasePage = currentPage.split('/')[0];
  currentPage = page;

  // Sincronizar el hash de la URL si es diferente
  if (window.location.hash !== '#' + page) {
    window.location.hash = page;
  }

  // Actualizar nav activo
  document.querySelectorAll('.nav-item').forEach(el => {
    const isActive = el.id === `nav-${basePage}`;
    el.classList.toggle('active', isActive);
    if (isActive) el.setAttribute('aria-current', 'page'); else el.removeAttribute('aria-current');
  });

  // Actualizar topbar
  const topbarTitle = document.getElementById('topbarTitle');
  const topbarSubtitle = document.getElementById('topbarSubtitle');
  if (topbarTitle) topbarTitle.textContent = PAGES[basePage].title;
  if (topbarSubtitle) topbarSubtitle.textContent = PAGES[basePage].sub;

  // Renderizar página
  const contentEl = document.getElementById('pageContent');
  if (basePage !== previousBasePage) {
    contentEl.classList.remove('page-fade-in');
    if (basePage === 'system') {
      const subRoute = page.split('/')[1] || 'branding';
      PAGES[basePage].module.render(subRoute);
    } else if (basePage === 'device') {
      const subRoute = page.split('/')[1] || 'device_status';
      PAGES[basePage].module.render(subRoute);
    } else {
      PAGES[basePage].module.render();
    }
    void contentEl.offsetWidth; // Force reflow
    contentEl.classList.add('page-fade-in');
  } else {
    // Si la página base es la misma (ej. reports), delegar al submódulo para cambiar de pestaña/vista sin recrear el DOM
    if (basePage === 'reports') {
      const subRoute = page.split('/')[1] || 'analytics';
      ReportsPage.switchReportTab(subRoute);
    } else if (basePage === 'system') {
      const subRoute = page.split('/')[1] || 'branding';
      SystemConfigPage.switchTab(subRoute);
    } else if (basePage === 'device') {
      const subRoute = page.split('/')[1] || 'device_status';
      DevicePage.switchTab(subRoute);
    }
  }
}

// ── Sidebar nav ──────────────────────────────────────────────────────────────
// Los enlaces (#pagina) cambian el hash; aquí solo se cierra el panel en celular
document.querySelectorAll('.nav-item[data-page]').forEach(el => {
  el.addEventListener('click', () => {
    if (document.getElementById('sidebar').classList.contains('open')) Sidebar.setOpen(false);
  });
});

// Listener global para cambios de hash
window.addEventListener('hashchange', () => {
  const page = window.location.hash.slice(1);
  const basePage = page.split('/')[0];
  const currentBase = currentPage.split('/')[0];
  if (page && PAGES[basePage] && (page !== currentPage || basePage !== currentBase)) {
    navigate(page);
  }
});

// ── Logout ───────────────────────────────────────────────────────────────────
document.getElementById('logoutBtn').addEventListener('click', () => {
  Modal.confirm(
    '¿Cerrar Sesión?',
    '¿Estás seguro de que deseas salir del sistema? Tendrás que volver a ingresar tus credenciales para acceder.',
    () => Auth.logout(),
    'warning'
  );
});

// ── Sync button en topbar ────────────────────────────────────────────────────
const syncBtn = document.getElementById('syncBtn');
if (syncBtn) {
  syncBtn.addEventListener('click', async () => {
    syncBtn.disabled = true; syncBtn.textContent = '⟳ Syncing...';
    try {
      await API.post('/api/device/sync', {});
      Toast.show('Sincronización iniciada', 'info');
    } catch(e) { Toast.show(e.message, 'error'); }
    setTimeout(() => { syncBtn.disabled = false; syncBtn.textContent = '⟳ Sync'; }, 3000);
  });
}

// ── Modal close ──────────────────────────────────────────────────────────────
document.getElementById('modalClose').addEventListener('click', Modal.close);
// Use event listener on overlay but respect force-password lock
document.getElementById('modalOverlay').addEventListener('click', (e) => {
  const user = Auth.user();
  if (user && user.force_password_change) return; // Bloquear cierre si es obligatorio
  if (e.target === document.getElementById('modalOverlay')) Modal.close();
});

// ── Copy to Clipboard global helper with elastic tooltip ────────────────────
document.addEventListener('click', async (e) => {


  // Copy to clipboard
  const copyEl = e.target.closest('.copyable');
  if (!copyEl) return;

  const textToCopy = copyEl.getAttribute('data-copy') || copyEl.innerText.trim();
  if (!textToCopy) return;

  try {
    await navigator.clipboard.writeText(textToCopy);
    
    // Remover tooltip anterior si existe
    const existingTooltip = copyEl.querySelector('.copy-tooltip');
    if (existingTooltip) existingTooltip.remove();

    // Crear tooltip flotante elástico
    const tooltip = document.createElement('span');
    tooltip.className = 'copy-tooltip';
    tooltip.innerText = '¡Copiado!';
    
    // Asegurar posicionamiento relativo del padre
    const originalPosition = window.getComputedStyle(copyEl).position;
    if (originalPosition === 'static') {
      copyEl.style.position = 'relative';
    }

    copyEl.appendChild(tooltip);

    // Auto-eliminar tooltip al terminar animación
    setTimeout(() => {
      tooltip.remove();
      if (originalPosition === 'static') {
        copyEl.style.position = '';
      }
    }, 600);
  } catch (err) {
    console.error('Fallo al copiar texto: ', err);
  }
});

// ── User info en sidebar ─────────────────────────────────────────────────────
function loadUserInfo() {
  const user = Auth.user();
  if (!user) return;
  document.getElementById('userName').textContent  = user.full_name;
  
  const roleLabels = { admin: 'Super Admin', hr_admin: 'Gestor RRHH', viewer: 'Auditor' };
  document.getElementById('userRole').textContent  = roleLabels[user.role] || user.role;
  document.getElementById('userAvatar').textContent = user.full_name.charAt(0).toUpperCase();


  const navUsers = document.getElementById('nav-users');
  if (navUsers) {
    navUsers.style.display = Auth.canManageUsers() ? 'flex' : 'none';
  }
  const navDevice = document.getElementById('nav-device');
  if (navDevice) {
    navDevice.style.display = user.role === 'admin' ? 'flex' : 'none';
  }
  const navSystem = document.getElementById('nav-system');
  if (navSystem) {
    navSystem.style.display = user.role === 'admin' ? 'flex' : 'none';
  }
  // Ocultar el título de un grupo cuando el usuario no puede ver ninguna de sus opciones
  document.querySelectorAll('.nav-section').forEach(section => {
    section.hidden = [...section.querySelectorAll('.nav-item')].every(item => item.style.display === 'none');
  });
}

// ── Branding del Sistema ──────────────────────────────────────────────────────
async function loadSystemBranding() {
  try {
    const data = await API.get('/api/settings');
    window.currentBrandingData = data;
    
    // Actualizar nombre de la pestaña/título
    document.title = data.system_name || 'Sistema de Asistencia';
    
    // Actualizar textos en sidebar
    const sysNameEl = document.getElementById('sidebarSystemName');
    const compNameEl = document.getElementById('sidebarCompanyName');
    if (sysNameEl) sysNameEl.textContent = data.system_name;
    if (compNameEl) compNameEl.textContent = data.company_name;
    
    // Actualizar logotipo en sidebar
    const logoSvg = document.getElementById('sidebarLogoSvg');
    const logoImg = document.getElementById('sidebarLogoImg');
    if (logoSvg && logoImg) {
      logoSvg.style.display = data.logo_path ? 'none' : 'block';
      logoImg.style.display = data.logo_path ? 'block' : 'none';
      if (data.logo_path) logoImg.src = data.logo_path;
      document.getElementById('sidebarLogoContainer')?.classList.toggle('has-logo', !!data.logo_path);
    }

    Theme.applySettings(data);
    Theme.favicon(data.logo_path, data.primary_color, data.system_name);
  } catch(e) {
    console.error('Error al cargar branding', e);
  }
}

// Vista previa de colores desde Configuración del Sistema
function applyThemeColors(primary, accent, base, surface) {
  Theme.apply({ primary, accent, base, surface });
}

// Exponer globalmente para que las pantallas de configuración los puedan invocar
window.loadSystemBranding = loadSystemBranding;
window.applyThemeColors = applyThemeColors;

// ── Device badge en topbar ───────────────────────────────────────────────────
async function updateDeviceBadge() {
  try {
    const s = await API.get('/api/device/status');
    // «Accesos» solo aparece si hay una terminal de solo acceso
    document.getElementById('nav-access').style.display = Auth.canViewAccess() && (s.devices || []).some(d => d.purpose === 'access') ? 'flex' : 'none';
    const badge = document.getElementById('deviceBadge');
    const text  = document.getElementById('deviceBadgeText');
    if (!badge || !text) return;
    badge.className = 'device-badge';
    const active = (s.devices || []).filter(d => d.is_active), online = active.filter(d => d.is_online).length;
    const good = active.length ? online === active.length : s.is_online;
    badge.classList.add(good ? 'online' : 'offline');
    text.textContent = active.length > 1 ? `${online} de ${active.length} equipos en línea` : good ? 'Dispositivo en línea' : 'Dispositivo sin conexión';
  } catch(e) { console.warn(e); }
}

// ── Reloj en tiempo real ──────────────────────────────────────────────────────
function startClock() {
  const timeEl = document.getElementById('topbarClockTime');
  const dateEl = document.getElementById('topbarClockDate');
  if (!timeEl || !dateEl) return;

  const tick = () => {
    const now = new Date();
    // HH:MM:SS
    timeEl.textContent = now.toLocaleTimeString('es-PE', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
    // Lun 31 may
    dateEl.textContent = now.toLocaleDateString('es-PE', { weekday: 'short', day: '2-digit', month: 'short' });
  };

  tick(); // inmediata
  setInterval(tick, 1000);
}

// ── Tema claro / oscuro ───────────────────────────────────────────────────────
function initTheme() {
  const btn = document.getElementById('themeToggleBtn');
  if (!btn) return;
  const paint = () => {
    const dark = Theme.prefersDark();
    btn.innerHTML = dark ? Icons.sun(18, 18) : Icons.moon(18, 18);
    btn.title = dark ? 'Usar modo claro' : 'Usar modo oscuro';
    btn.setAttribute('aria-label', btn.title);
  };
  paint();
  btn.addEventListener('click', () => { Theme.setDark(!Theme.prefersDark()); paint(); });
}

// ── Menú lateral: plegado en escritorio, panel deslizante en celular ──────────
const Sidebar = {
  mobile: window.matchMedia('(max-width: 800px)'),

  init() {
    this.el = document.getElementById('sidebar');
    this.btn = document.getElementById('sidebarToggle');
    this.shell = document.querySelector('.app-shell');
    this.shell.classList.toggle('sidebar-collapsed', localStorage.getItem('sidebar_collapsed') === '1');

    this.btn.addEventListener('click', () => {
      if (this.mobile.matches) return this.setOpen(!this.el.classList.contains('open'));
      const collapsed = this.shell.classList.toggle('sidebar-collapsed');
      localStorage.setItem('sidebar_collapsed', collapsed ? '1' : '0');
      this.sync();
    });
    document.getElementById('sidebarScrim').addEventListener('click', () => this.setOpen(false));
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && this.el.classList.contains('open')) this.setOpen(false);
    });
    this.mobile.addEventListener('change', () => { this.el.classList.remove('open'); this.sync(); });
    this.initTooltips();
    this.sync();
  },

  setOpen(open) {
    this.el.classList.toggle('open', open);
    this.sync();
    if (open) this.el.querySelector('.nav-item.active')?.focus();
    else this.btn.focus();
  },

  sync() {
    const expanded = this.mobile.matches ? this.el.classList.contains('open') : !this.shell.classList.contains('sidebar-collapsed');
    this.btn.setAttribute('aria-expanded', String(expanded));
    this.btn.title = expanded ? 'Contraer menú' : 'Abrir menú';
    this.btn.setAttribute('aria-label', this.btn.title);
  },

  // Nombre de la sección al pasar por los iconos cuando el menú está plegado
  initTooltips() {
    const tip = document.getElementById('navTooltip');
    const hide = () => { tip.hidden = true; };
    this.el.querySelectorAll('.nav-item').forEach(item => {
      const show = () => {
        if (this.mobile.matches || !this.shell.classList.contains('sidebar-collapsed')) return;
        const r = item.getBoundingClientRect();
        tip.textContent = item.textContent.trim();
        tip.style.left = `${r.right + 10}px`;
        tip.style.top = `${r.top + r.height / 2}px`;
        tip.hidden = false;
      };
      item.addEventListener('mouseenter', show);
      item.addEventListener('focus', show);
      item.addEventListener('mouseleave', hide);
      item.addEventListener('blur', hide);
      item.addEventListener('click', hide);
    });
  },
};

// ── Conexión en Tiempo Real WebSocket ──────────────────────────────────────────
function initWebSocket() {
  const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const wsUrl = `${protocol}//${location.host}/ws`;
  
  try {
    const ws = new WebSocket(wsUrl);
    ws.onopen = () => {
      console.log('⚡ Conexión WebSocket de eventos biométricos activa.');
    };
    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === 'new_attendance') {
          const emp = msg.data.employee_name || 'Empleado';
          const time = msg.data.event_time ? new Date(msg.data.event_time).toLocaleTimeString('es-PE', { hour: '2-digit', minute: '2-digit' }) : '';
          Toast.show(`⚡ Marcación Registrada: ${emp} (${time})`, 'success');
          if (window.location.hash === '#dashboard' || !window.location.hash) {
            if (typeof DashboardPage !== 'undefined' && DashboardPage.loadKPIs) {
              DashboardPage.loadKPIs();
              DashboardPage.loadRecentEvents();
            }
          }
        } else if (msg.type === 'device_status') {
          updateDeviceBadge();
        }
      } catch (e) {}
    };
    ws.onclose = () => {
      setTimeout(initWebSocket, 5000);
    };
  } catch (e) {
    console.warn('WebSocket init exception:', e);
  }
}

// ── Init ─────────────────────────────────────────────────────────────────────
loadUserInfo();
initTheme();
Sidebar.init();
loadSystemBranding();
updateDeviceBadge();
startClock();
initWebSocket();

// Determinar la página inicial basada en el hash de la URL
const initialPage = window.location.hash.slice(1) || 'dashboard';
navigate(initialPage);

// Actualizar badge cada 60 seg
devicePollInterval = setInterval(() => {
  updateDeviceBadge();
}, 60000);

// Comprobar si necesita cambiar la contraseña
const currentUser = Auth.user();
if (currentUser && currentUser.force_password_change) {
  setTimeout(() => {
    Modal.open('Cambio de Contraseña Obligatorio', `
      <p style="color:var(--text-2);font-size:.875rem;margin-bottom:14px">Por razones de seguridad, debes actualizar tu contraseña antes de continuar.</p>
      <div class="field" style="margin-bottom:12px;">
        <label>Nueva Contraseña</label>
        <input id="forcedNewPassword" type="password" placeholder="Mínimo 8 caracteres (A-Z, a-z, 0-9, símbolos)" />
      </div>
      <div class="field">
        <label>Confirmar Contraseña</label>
        <input id="forcedConfirmPassword" type="password" placeholder="Repita la nueva contraseña" />
      </div>
      <div style="font-size:0.75rem; color:var(--text-3); margin-top: 8px;">
        La contraseña debe tener al menos 8 caracteres, incluyendo mayúsculas, minúsculas, números y caracteres especiales.
      </div>
    `, `<button class="btn btn-primary" id="btnForcePwdSave" style="width:100%">Guardar Contraseña</button>`);
    
    const closeBtn = document.getElementById('modalClose');
    if (closeBtn) closeBtn.style.display = 'none';
    
    // Deshabilitar click afuera (modificando evento o previniendo propagación)
    document.getElementById('modalBox').addEventListener('click', (e) => e.stopPropagation());
    // Se sobreescribe el onclick temporalmente
    const oldOverlayClick = document.getElementById('modalOverlay').onclick;
    document.getElementById('modalOverlay').onclick = null;

    document.getElementById('btnForcePwdSave').onclick = async () => {
      const pwd = document.getElementById('forcedNewPassword').value;
      const confirm = document.getElementById('forcedConfirmPassword').value;
      if (pwd !== confirm) { Toast.show('Las contraseñas no coinciden', 'warning'); return; }
      if (pwd.length < 8) { Toast.show('La contraseña debe tener al menos 8 caracteres', 'warning'); return; }
      if (!/(?=.*[a-z])/.test(pwd)) { Toast.show('La contraseña debe contener al menos una minúscula', 'warning'); return; }
      if (!/(?=.*[A-Z])/.test(pwd)) { Toast.show('La contraseña debe contener al menos una mayúscula', 'warning'); return; }
      if (!/(?=.*\d)/.test(pwd)) { Toast.show('La contraseña debe contener al menos un número', 'warning'); return; }
      if (!/(?=.*[\W_])/.test(pwd)) { Toast.show('La contraseña debe contener al menos un carácter especial', 'warning'); return; }

      try {
        document.getElementById('btnForcePwdSave').classList.add('btn-loading');
        await API.put('/api/auth/users/' + currentUser.id, { password: pwd, force_password_change: false });
        
        currentUser.force_password_change = false;
        localStorage.setItem('user', JSON.stringify(currentUser));
        
        Toast.show('Contraseña actualizada correctamente.', 'success');
        if (closeBtn) closeBtn.style.display = 'block';
        Modal.close();
      } catch(e) {
        document.getElementById('btnForcePwdSave').classList.remove('btn-loading');
        Toast.show(e.message, 'error');
      }
    };
  }, 500); // Dar tiempo a que renderice la app
}

