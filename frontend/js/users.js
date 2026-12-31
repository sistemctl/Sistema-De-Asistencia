/* users.js — Usuarios del sistema y permisos */

const UsersPage = {
  users: [],

  roles: {
    viewer: ['Auditor', 'Solo consulta y exporta reportes'],
    hr_admin: ['Gestor de RR. HH.', 'Gestiona empleados, horarios y asistencia'],
    admin: ['Súper administrador', 'Tiene acceso a todo, sin excepciones'],
  },

  /* [campo del API, id del control, nombre, roles que lo traen marcado al elegirlos] */
  permissions: [
    ['perm_view_employees', 'pViewEmployees', 'Ver empleados', ['viewer', 'hr_admin', 'admin']],
    ['perm_export_reports', 'pExportReports', 'Exportar reportes', ['viewer', 'hr_admin', 'admin']],
    ['perm_manage_employees', 'pManageEmployees', 'Gestionar empleados', ['hr_admin', 'admin']],
    ['perm_manage_schedules', 'pManageSchedules', 'Gestionar horarios', ['hr_admin', 'admin']],
    ['perm_manage_attendance', 'pManageAttendance', 'Gestionar asistencia', ['hr_admin', 'admin']],
    ['perm_sync_device', 'pSyncDevice', 'Sincronizar el biométrico', ['hr_admin', 'admin']],
    ['perm_manage_users', 'pManageUsers', 'Gestionar usuarios', ['hr_admin', 'admin']],
    ['perm_manage_settings', 'pManageSettings', 'Cambiar reglas y configuración', ['admin']],
    ['perm_manage_device', 'pManageDevice', 'Configurar el biométrico', ['admin']],
  ],

  // targetId: la pantalla propia o la pestaña dentro de Configuración del Sistema
  async render(subTab = 'list', targetId = 'pageContent') {
    const target = document.getElementById(targetId);
    if (!target) return;
    if (!Auth.canManageUsers()) {
      target.innerHTML = UI.empty('No tienes acceso', 'Tu cuenta no puede gestionar usuarios del sistema.');
      return;
    }
    target.innerHTML = `
      <div class="tabs-container">
        ${[['list', 'Usuarios'], ['matrix', 'Permisos por rol']]
          .map(([id, name]) => `<button class="user-tab-btn" data-tab="${id}" onclick="UsersPage.switchSubTab('${id}')">${name}</button>`).join('')}
      </div>
      <div id="userSubContent"></div>`;
    await this.switchSubTab(subTab);
  },

  async switchSubTab(subTab) {
    document.querySelectorAll('.user-tab-btn').forEach(btn => btn.classList.toggle('active', btn.dataset.tab === subTab));
    const container = document.getElementById('userSubContent');
    if (!container) return;
    if (subTab === 'matrix') {
      container.innerHTML = this.matrix();
      return;
    }
    container.innerHTML = `
      <div class="list-head">
        <p>Personas que pueden entrar al sistema. No son los empleados que marcan asistencia.</p>
        <button class="btn btn-primary" id="btnNewUser">${Icons.plus()} Nuevo usuario</button>
      </div>
      <div class="table-card"><div class="table-wrap">
        <table class="table-auto">
          <thead><tr>
            <th>Nombre</th><th class="hide-mobile">Usuario</th><th class="hide-mobile">Rol</th><th class="hide-mobile">Estado</th>
            <th class="cell-actions"><span class="sr-only">Acciones</span></th>
          </tr></thead>
          <tbody id="usersTable">${UI.skeletonRows(4, 5)}</tbody>
        </table>
      </div></div>`;
    document.getElementById('btnNewUser').addEventListener('click', () => this.openForm());
    await this.loadTable();
  },

  matrix() {
    const roles = Object.keys(this.roles).reverse();
    return `
      <div class="list-head"><p>Permisos que se marcan al elegir cada rol. Después se pueden ajustar en cada usuario, salvo en el súper administrador, que siempre los tiene todos.</p></div>
      <div class="table-card perm-matrix"><div class="table-wrap">
        <table class="table-auto">
          <thead><tr><th>Permiso</th>${roles.map(r => `<th>${this.roles[r][0]}</th>`).join('')}</tr></thead>
          <tbody>${this.permissions.map(([, , name, allowed]) => `
            <tr><td class="cell-strong">${name}</td>${roles.map(r => `<td>${allowed.includes(r)
              ? `<span class="perm-yes">${Icons.check(16, 16)}<span class="sr-only">Sí</span></span>`
              : '<span class="cell-muted" aria-label="No">—</span>'}</td>`).join('')}</tr>`).join('')}
          </tbody>
        </table>
      </div></div>`;
  },

  async loadTable() {
    try {
      this.users = await API.get('/api/auth/users') || [];
      const tbody = document.getElementById('usersTable');
      if (!tbody) return;
      const ownId = Auth.user()?.id;
      tbody.innerHTML = this.users.map(u => {
        const role = `<span class="badge badge-${u.role === 'admin' ? 'blue' : 'gray'}">${this.roles[u.role]?.[0] || UI.esc(u.role)}</span>`;
        const state = u.is_active ? '<span class="badge badge-green">Activo</span>' : '<span class="badge badge-gray">Suspendido</span>';
        return `
          <tr class="${u.is_active ? '' : 'row-off'}">
            <td>
              <div class="cell-person">${avatarHtml(UI.esc(u.full_name))}
                <span>${UI.esc(u.full_name)}${u.id === ownId ? ' <span class="cell-muted">(tú)</span>' : ''}
                  <span class="cell-note only-mobile-block">${UI.esc(u.username)}</span></span>
              </div>
              <div class="only-mobile-block leave-mobile">${role} ${u.is_active ? '' : state}</div>
            </td>
            <td class="hide-mobile"><code>${UI.esc(u.username)}</code></td>
            <td class="hide-mobile">${role}</td>
            <td class="hide-mobile">${state}</td>
            <td class="cell-actions"><div class="row-actions">
              ${UI.iconButton(Icons.edit(), 'Editar', `UsersPage.openForm(${u.id})`)}
              ${UI.iconButton(UI.icon('<circle cx="8" cy="15" r="4"/><path d="M11 12l8-8M16 7l3 3"/>', 14), 'Cambiar contraseña', `UsersPage.openChangePassword(${u.id})`)}
              ${u.id === ownId ? '' : UI.iconButton(Icons.delete(), 'Eliminar', `UsersPage.deleteUser(${u.id})`)}
            </div></td>
          </tr>`;
      }).join('');
    } catch (e) {
      console.error(e);
      Toast.show('No se pudieron cargar los usuarios', 'error');
    }
  },

  passwordFields: (id, confirmId, forceId) => `
    <div class="form-row">
      <div class="field"><label for="${id}">Contraseña</label><input id="${id}" type="password" autocomplete="new-password"></div>
      <div class="field"><label for="${confirmId}">Repetir contraseña</label><input id="${confirmId}" type="password" autocomplete="new-password"></div>
    </div>
    <p class="field-hint password-hint">Mínimo 8 caracteres, con mayúscula, minúscula, número y un símbolo.</p>
    <label class="choice"><input type="checkbox" id="${forceId}" checked> <span>Pedir que la cambie al entrar</span></label>`,

  passwordProblem(password, confirm) {
    if (password.length < 8) return 'La contraseña debe tener al menos 8 caracteres';
    if (!/[a-z]/.test(password)) return 'A la contraseña le falta una minúscula';
    if (!/[A-Z]/.test(password)) return 'A la contraseña le falta una mayúscula';
    if (!/\d/.test(password)) return 'A la contraseña le falta un número';
    if (!/[\W_]/.test(password)) return 'A la contraseña le falta un símbolo, por ejemplo ! o #';
    if (password !== confirm) return 'Las contraseñas no coinciden';
    return '';
  },

  openForm(id = null) {
    const u = this.users.find(x => x.id === id);
    const own = !!u && u.id === Auth.user()?.id;
    const role = u?.role || 'viewer';

    Modal.open(u ? 'Editar usuario' : 'Nuevo usuario', `
      <div class="form-row">
        <div class="field"><label for="uFullName">Nombre completo</label><input id="uFullName" value="${UI.esc(u?.full_name)}"></div>
        <div class="field"><label for="uUsername">Nombre de usuario</label><input id="uUsername" value="${UI.esc(u?.username)}" autocomplete="off" ${u ? 'disabled' : ''}>
          <div class="field-hint">${u ? 'No se puede cambiar.' : 'De 3 a 20 letras o números, sin espacios.'}</div></div>
      </div>
      ${u ? '' : this.passwordFields('uPassword', 'uPasswordConfirm', 'uForcePwd')}
      <div class="form-section">
        <h4>Rol y permisos</h4>
        ${own ? '<p class="field-hint own-hint">No puedes cambiar tu propio rol ni suspender tu cuenta, para que no pierdas el acceso.</p>' : ''}
        <div class="field"><label for="uRole">Rol</label>
          <select id="uRole" ${own ? 'disabled' : ''}>${Object.entries(this.roles).map(([value, [name]]) => `<option value="${value}" ${value === role ? 'selected' : ''}>${name}</option>`).join('')}</select>
          <div class="field-hint" id="uRoleHint"></div></div>
        <div class="check-grid" id="uPerms">
          ${this.permissions.map(([field, pid, name, allowed]) => `<label><input type="checkbox" id="${pid}" ${(u ? u[field] : allowed.includes(role)) ? 'checked' : ''}> ${name}</label>`).join('')}
        </div>
        ${u ? UI.settingRow('Cuenta activa', 'Si la apagas, no podrá entrar al sistema.', '', 'uIsActive') : ''}
      </div>`, `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
      <button class="btn btn-primary" id="btnSaveUser" onclick="UsersPage.saveUser(${u ? u.id : 'null'})">Guardar</button>`);

    if (u) {
      document.getElementById('uIsActive').checked = u.is_active;
      document.getElementById('uIsActive').disabled = own;
    }
    const select = document.getElementById('uRole');
    select.addEventListener('change', () => {
      this.permissions.forEach(([, pid, , allowed]) => { document.getElementById(pid).checked = allowed.includes(select.value); });
      this.showRole(select.value, own);
    });
    this.showRole(role, own);
  },

  showRole(role, own) {
    document.getElementById('uRoleHint').textContent = this.roles[role]?.[1] || '';
    // Al súper administrador el servidor le permite todo: desmarcar permisos no tendría efecto
    document.querySelectorAll('#uPerms input').forEach(c => { c.disabled = own || role === 'admin'; });
  },

  async saveUser(id) {
    const value = i => document.getElementById(i).value;
    const data = { full_name: value('uFullName').trim(), role: value('uRole') };
    this.permissions.forEach(([field, pid]) => { data[field] = document.getElementById(pid).checked; });
    if (!data.full_name) return Toast.show('Escribe el nombre completo', 'warning');

    const original = this.users.find(x => x.id === id);
    if (original) {
      data.is_active = document.getElementById('uIsActive').checked;
      Object.keys(data).forEach(k => { if (data[k] === original[k]) delete data[k]; });
      if (!Object.keys(data).length) return Modal.close();
    } else {
      data.username = value('uUsername').trim();
      data.password = value('uPassword');
      data.force_password_change = document.getElementById('uForcePwd').checked;
      if (!/^[a-zA-Z0-9_]{3,20}$/.test(data.username)) return Toast.show('El nombre de usuario debe tener de 3 a 20 letras o números, sin espacios', 'warning');
      const problem = this.passwordProblem(data.password, value('uPasswordConfirm'));
      if (problem) return Toast.show(problem, 'warning');
    }

    const button = document.getElementById('btnSaveUser');
    button.classList.add('btn-loading');
    try {
      if (original) await API.put(`/api/auth/users/${id}`, data);
      else await API.post('/api/auth/users', data);
      Toast.show(original ? 'Usuario guardado' : 'Usuario creado', 'success');
      Modal.close();
      this.loadTable();
    } catch (e) {
      button.classList.remove('btn-loading');
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  openChangePassword(id) {
    const u = this.users.find(x => x.id === id);
    Modal.open('Cambiar contraseña', `
      <p class="form-intro">Nueva contraseña para <strong>${UI.esc(u.full_name)}</strong> (${UI.esc(u.username)}).</p>
      ${this.passwordFields('newPassword', 'confirmPassword', 'cPwdForce')}`, `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
      <button class="btn btn-primary" onclick="UsersPage.savePassword(${id})">Cambiar contraseña</button>`);
  },

  async savePassword(id) {
    const password = document.getElementById('newPassword').value;
    const problem = this.passwordProblem(password, document.getElementById('confirmPassword').value);
    if (problem) return Toast.show(problem, 'warning');
    try {
      await API.put(`/api/auth/users/${id}`, { password, force_password_change: document.getElementById('cPwdForce').checked });
      Toast.show('Contraseña cambiada', 'success');
      Modal.close();
    } catch (e) {
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  deleteUser(id) {
    const u = this.users.find(x => x.id === id);
    Modal.confirm('Eliminar usuario',
      `<strong>${UI.esc(u.full_name)}</strong> perderá el acceso y sus acciones en la auditoría quedarán sin nombre. Para conservar el nombre, edita la cuenta y suspéndela.`,
      async () => {
        try {
          await API.delete(`/api/auth/users/${id}`);
          Toast.show('Usuario eliminado', 'success');
          this.loadTable();
        } catch (e) {
          Toast.show(UI.esc(e.message), 'error');
        }
      });
  },
};
