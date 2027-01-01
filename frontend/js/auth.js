/* auth.js — Token management & API helper */

const API = {
  token: () => localStorage.getItem('token'),
  _cache: {},

  headers() {
    return { 'Content-Type': 'application/json', 'Authorization': `Bearer ${this.token()}` };
  },

  /* Error listo para mostrar. `fields` dice qué dato rechazó el servidor, para marcarlo en el formulario */
  async error(r) {
    let detail;
    try { detail = (await r.json()).detail; } catch (e) { /* no respondió con un mensaje */ }
    const fields = {};
    if (Array.isArray(detail)) {
      for (const d of detail) fields[d.loc?.at(-1)] ??= d.type === 'value_error' ? d.msg.replace(/^Value error, /, '')
        : d.type === 'string_too_long' ? `Usa máximo ${d.ctx.max_length} caracteres` : 'Este dato no es válido';
      detail = Object.values(fields)[0];
    }
    return Object.assign(new Error(detail || 'No se pudo completar la operación. Inténtalo de nuevo.'), { status: r.status, fields });
  },

  async get(path, cache = false) {
    if (cache && this._cache[path]) {
      return this._cache[path];
    }
    const r = await fetch(path, { headers: this.headers() });
    if (r.status === 401) { Auth.logout(); return null; }
    if (!r.ok) throw await this.error(r);
    const data = await r.json();
    if (cache) {
      this._cache[path] = data;
    }
    return data;
  },

  async post(path, body) {
    this._cache = {}; // Invalidate cache on modification
    const r = await fetch(path, { method: 'POST', headers: this.headers(), body: JSON.stringify(body) });
    if (r.status === 401) { Auth.logout(); return null; }
    if (!r.ok) throw await this.error(r);
    return r.json();
  },

  async put(path, body) {
    this._cache = {}; // Invalidate cache on modification
    const r = await fetch(path, { method: 'PUT', headers: this.headers(), body: JSON.stringify(body) });
    if (r.status === 401) { Auth.logout(); return null; }
    if (!r.ok) throw await this.error(r);
    const renewed = r.headers.get('X-Session-Token'); // al cambiar la contraseña propia, esta sesión sigue abierta
    if (renewed) localStorage.setItem('token', renewed);
    return r.json();
  },

  async patch(path, body) {
    this._cache = {}; // Invalidate cache on modification
    const r = await fetch(path, { method: 'PATCH', headers: this.headers(), body: JSON.stringify(body) });
    if (r.status === 401) { Auth.logout(); return null; }
    if (!r.ok) throw await this.error(r);
    return r.json();
  },

  async delete(path) {
    this._cache = {}; // Invalidate cache on modification
    const r = await fetch(path, { method: 'DELETE', headers: this.headers() });
    if (r.status === 401) { Auth.logout(); return null; }
    if (!r.ok) throw await this.error(r);
    return r.status === 204 ? null : r.json();
  },

  async postForm(path, formData) {
    this._cache = {}; // Invalidate cache on modification
    const r = await fetch(path, { method: 'POST', headers: { 'Authorization': `Bearer ${this.token()}` }, body: formData });
    if (r.status === 401) { Auth.logout(); return null; }
    if (!r.ok) throw await this.error(r);
    return r.json();
  },
};

const Auth = {
  user: () => JSON.parse(localStorage.getItem('user') || 'null'),
  isAdmin: () => Auth.user()?.role === 'admin',
  /* Permisos de backend/permissions.py. El servidor vuelve a comprobarlos en cada pedido */
  can: permission => !!Auth.user()?.permissions?.includes(permission),

  /* Si corrige directamente la asistencia de ese empleado. La de su propia ficha, no: la pide y otra cuenta la aprueba */
  fixes: (employeeId, permission = 'attendance.edit') => Auth.can(permission) && Auth.user().employee_id !== employeeId,
  asks: (employeeId, permission) => Auth.can('corrections.request') && !Auth.fixes(employeeId, permission),

  /* Nombres de las áreas de la cuenta, o null si ve a todos los empleados */
  areas: () => Auth.user()?.areas?.map(a => a.name) ?? null,

  // Con cualquiera de estos permisos se abre la pantalla. Las que no están aquí las ve todo el mundo
  pages: {
    attendance: ['attendance.view'], leaves: ['leaves.view'], access: ['doors.view', 'devices.edit'], reports: ['reports.view', 'payroll.view'],
    employees: ['employees.view'], areas: ['employees.view'], schedules: ['schedules.view', 'rules.edit'], device: ['devices.edit'], system: ['rules.edit'],
  },
  canOpen: page => page === 'users' ? Auth.isAdmin() : !Auth.pages[page] || Auth.pages[page].some(Auth.can),

  /* Trae los permisos actuales de la cuenta: pudieron cambiar con la sesión abierta. Responde si cambiaron */
  async refresh() {
    const key = u => JSON.stringify([u?.role, u?.role_name, u?.permissions, u?.areas ?? null, u?.employee_id ?? null]), before = key(Auth.user());
    const user = await API.get('/api/auth/me');
    if (!user) return false;
    localStorage.setItem('user', JSON.stringify(user));
    return key(user) !== before;
  },

  logout() {
    fetch('/api/auth/logout', { method: 'POST', keepalive: true }).catch(() => {});
    localStorage.removeItem('token');
    localStorage.removeItem('user');
    window.location.href = '/';
  },

  guard() {
    if (!localStorage.getItem('token')) window.location.href = '/';
  },
};

/* Toast notifications */
const Toast = {
  show(message, type = 'info', duration = 3500) {
    const c = document.getElementById('toastContainer');
    const t = document.createElement('div');
    const icons = { success: '✓', error: '✕', info: 'ℹ', warning: '⚠' };
    t.className = `toast ${type}`;
    t.innerHTML = `<span>${icons[type] || 'ℹ'}</span><span>${message}</span>`;
    c.appendChild(t);
    setTimeout(() => { t.style.opacity = '0'; t.style.transition = 'opacity .2s'; setTimeout(() => t.remove(), 200); }, duration);
  },
};

/* Modal */
const Modal = {
  open(title, bodyHTML, footerHTML = '') {
    document.getElementById('modalBox').classList.remove('modal-drawer');
    document.getElementById('modalTitle').textContent = title;
    document.getElementById('modalBody').innerHTML = bodyHTML;
    document.getElementById('modalFooter').innerHTML = footerHTML;
    document.getElementById('modalOverlay').classList.add('open');
  },
  openDrawer(title, bodyHTML, footerHTML = '') {
    document.getElementById('modalBox').classList.add('modal-drawer');
    document.getElementById('modalTitle').textContent = title;
    document.getElementById('modalBody').innerHTML = bodyHTML;
    document.getElementById('modalFooter').innerHTML = footerHTML;
    document.getElementById('modalOverlay').classList.add('open');
  },
  close() {
    document.getElementById('modalOverlay').classList.remove('open');
    setTimeout(() => {
      document.getElementById('modalBox').classList.remove('modal-drawer');
    }, 450); // wait for translateX animation to complete
    const modalEl = document.querySelector('#modalOverlay .modal');
    if (modalEl) {
      modalEl.style.maxWidth = '';
    }
    if (typeof EmployeesPage !== 'undefined' && EmployeesPage.stopWebcam) {
      EmployeesPage.stopWebcam();
    }
  },
  confirm(title, message, onConfirm, type = 'danger', accept = 'Aceptar') {
    const isDanger = type !== 'warning';
    const modalBox = document.getElementById('modalBox');
    modalBox.classList.add('modal-sm');

    const icon = isDanger
      ? '<polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path><line x1="10" y1="11" x2="10" y2="17"></line><line x1="14" y1="11" x2="14" y2="17"></line>'
      : '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line>';
    const bodyHTML = `
      <div class="confirm-icon ${isDanger ? '' : 'warning'}">
        <svg viewBox="0 0 24 24" width="22" height="22" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round">${icon}</svg>
      </div>
      <h3 class="confirm-title">${title}</h3>
      <p class="confirm-text">${message}</p>
    `;

    const modalHeader = document.querySelector('.modal-header');
    if (modalHeader) modalHeader.style.display = 'none';

    const footerHTML = `
      <button class="btn btn-secondary" id="btnConfirmCancel" style="flex:1;">Cancelar</button>
      <button class="btn ${isDanger ? 'btn-danger' : 'btn-primary'}" id="btnConfirmAccept" style="flex:1;">${accept}</button>
    `;

    this.open('', bodyHTML, footerHTML);

    const modalFooter = document.getElementById('modalFooter');
    modalFooter.style.display = 'flex';
    modalFooter.style.gap = '12px';
    modalFooter.style.marginTop = '24px';
    modalFooter.style.paddingTop = '16px';

    const cleanUp = () => {
      modalBox.classList.remove('modal-sm');
      if (modalHeader) modalHeader.style.display = 'flex';
      modalFooter.style.display = '';
      modalFooter.style.gap = '';
      modalFooter.style.marginTop = '';
      modalFooter.style.paddingTop = '';
    };

    document.getElementById('btnConfirmCancel').onclick = () => {
      this.close();
      cleanUp();
    };

    document.getElementById('btnConfirmAccept').onclick = async () => {
      this.close();
      cleanUp();
      if (onConfirm) await onConfirm();
    };
  },
};

// ── Avatar con inicial ────────────────────────────────────────────────────────
// Neutro a propósito: en las tablas el color queda reservado para los estados
function avatarColor() {
  return { bg: 'var(--surface-3)', color: 'var(--text-2)' };
}

function avatarHtml(name, extraStyle = '') {
  const initial = (name || '?').charAt(0).toUpperCase();
  return `<div class="emp-avatar" aria-hidden="true" style="${extraStyle}">${initial}</div>`;
}
