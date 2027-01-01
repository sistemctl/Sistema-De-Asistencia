/* users.js — Usuarios del sistema y permisos */

const UsersPage = {
  users: [],

  roles: [], groups: [], // los define el servidor, en backend/permissions.py

  role(id) { return this.roles.find(r => r.id === id); },

  async loadRoles() {
    if (!this.roles.length) Object.assign(this, await API.get('/api/auth/roles'));
  },

  /* Su ficha: para que nadie corrija ni apruebe su propia asistencia */
  async loadEmployees() {
    this.employees ??= await UI.allEmployees('&is_active=true');
  },

  async loadDepartments() {
    this.departments = await API.get('/api/employees/departments', true) || [];
  },

  /* Si sus permisos no son los que trae su rol */
  adjusted(u) { return u.role !== 'admin' && String(u.permissions) !== String(this.role(u.role)?.permissions); },

  async renderList(container) {
    container.innerHTML = `
      <div class="list-head">
        <p>Cuentas con acceso al sistema. Solo un administrador puede crearlas y dar permisos, y cada cambio queda en la auditoría.</p>
        <button class="btn btn-primary" id="btnNewUser" data-main>${Icons.plus()} Nuevo usuario</button>
      </div>
      <div class="table-card"><div class="table-wrap">
        <table class="table-auto">
          <thead><tr>
            <th>Nombre</th><th class="hide-mobile">Usuario</th><th class="hide-mobile">Rol</th><th class="hide-mobile">Último ingreso</th><th class="hide-mobile">Estado</th>
            <th class="cell-actions"><span class="sr-only">Acciones</span></th>
          </tr></thead>
          <tbody id="usersTable">${UI.skeletonRows(4, 6)}</tbody>
        </table>
      </div></div>`;
    document.getElementById('btnNewUser').addEventListener('click', () => this.openForm());
    await this.loadTable();
  },

  /* Una cuenta activa que nadie usa es una puerta abierta: se señala para suspenderla */
  lastLogin(u) {
    if (!u.last_login) return '<span class="cell-muted">Nunca</span>';
    const idle = u.is_active && Date.now() - new Date(u.last_login) > 90 * 864e5;
    return `${UI.shortDate(u.last_login.slice(0, 10))}${idle ? '<div class="cell-note warning">Más de 90 días sin usarse</div>' : ''}`;
  },

  async renderRoles(content) {
    content.innerHTML = '<div class="skeleton sk-kpi"></div>';
    try { await this.loadRoles(); } catch (e) { content.innerHTML = UI.empty('No se pudieron cargar los roles', UI.esc(e.message)); return; }
    const { roles } = this;
    content.innerHTML = `
      <div class="list-head"><p>Lo que trae marcado cada rol. Después se puede ajustar en cada cuenta, salvo en la del administrador, que siempre tiene todo.</p></div>
      <div class="table-card perm-matrix"><div class="table-wrap">
        <table class="table-auto">
          <thead><tr><th>Permiso</th>${roles.map(r => `<th title="${UI.esc(r.hint)}">${UI.esc(r.name)}</th>`).join('')}</tr></thead>
          <tbody>${this.groups.map(g => `
            <tr class="perm-group"><th colspan="${roles.length + 1}" scope="rowgroup">${UI.esc(g.name)}</th></tr>${g.permissions.map(p => `
            <tr><td>${UI.esc(p.name)}</td>${roles.map(r => `<td>${r.permissions.includes(p.id)
              ? `<span class="perm-yes">${Icons.check(16, 16)}<span class="sr-only">Sí</span></span>`
              : '<span class="cell-muted" aria-label="No">—</span>'}</td>`).join('')}</tr>`).join('')}`).join('')}
            <tr class="perm-group"><th colspan="${roles.length + 1}" scope="rowgroup">Solo del administrador</th></tr>
            <tr><td>Usuarios, copias de seguridad, correo y auditoría</td>${roles.map(r => `<td>${r.id === 'admin'
              ? `<span class="perm-yes">${Icons.check(16, 16)}<span class="sr-only">Sí</span></span>` : '<span class="cell-muted" aria-label="No">—</span>'}</td>`).join('')}</tr>
          </tbody>
        </table>
      </div></div>
      <p class="field-hint perm-note">Jefe de área solo ve a los empleados de las áreas que se le asignen. No corrige la asistencia: la pide, y quien tiene «Corregir y justificar la asistencia» la aprueba. Tampoco crea empleados ni usa las terminales.</p>`;
  },

  async loadTable() {
    try {
      [this.users] = await Promise.all([API.get('/api/auth/users').then(list => list || []), this.loadRoles(), this.loadDepartments()]);
      const tbody = document.getElementById('usersTable');
      if (!tbody) return;
      const ownId = Auth.user()?.id;
      tbody.innerHTML = this.users.map(u => {
        const role = `<span class="badge badge-${u.role === 'admin' ? 'blue' : 'gray'}">${UI.esc(u.role_name)}</span>${u.areas ? `<div class="cell-note${u.areas.length ? '' : ' warning'}">${UI.esc(u.areas.map(a => a.name).join(', ')) || 'Sin áreas: no ve a nadie'}</div>` : ''}${this.adjusted(u) ? '<div class="cell-note">Permisos ajustados</div>' : ''}`;
        const state = u.is_active ? '<span class="badge badge-green">Activo</span>' : '<span class="badge badge-gray">Suspendido</span>';
        return `
          <tr class="${u.is_active ? '' : 'row-off'}">
            <td>
              <div class="cell-person">${avatarHtml(UI.esc(u.full_name))}
                <span>${UI.esc(u.full_name)}${u.id === ownId ? ' <span class="cell-muted">(tú)</span>' : ''}
                  <span class="cell-note only-mobile-block">${UI.esc(u.username)}</span>
                  <span class="cell-note">${u.employee ? `Ficha: código ${UI.esc(u.employee.employee_code)}` : 'Sin ficha de empleado'}</span></span>
              </div>
              <div class="only-mobile-block leave-mobile">${role} ${u.is_active ? '' : state}<div class="cell-note">Último ingreso: ${this.lastLogin(u)}</div></div>
            </td>
            <td class="hide-mobile"><code>${UI.esc(u.username)}</code></td>
            <td class="hide-mobile">${role}</td>
            <td class="hide-mobile cell-date">${this.lastLogin(u)}</td>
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

  async openForm(id = null) {
    try { await this.loadEmployees(); } catch (e) { return Toast.show('No se pudo cargar la lista de empleados', 'error'); }
    const u = this.users.find(x => x.id === id);
    const own = !!u && u.id === Auth.user()?.id;
    const role = u?.role || 'viewer', granted = u?.permissions || this.role(role).permissions;

    Modal.open(u ? 'Editar usuario' : 'Nuevo usuario', `
      <div class="form-row">
        <div class="field"><label for="uFullName">Nombre completo</label><input id="uFullName" value="${UI.esc(u?.full_name)}"></div>
        <div class="field"><label for="uUsername">Nombre de usuario</label><input id="uUsername" value="${UI.esc(u?.username)}" autocomplete="off" ${u ? 'disabled' : ''}>
          <div class="field-hint">${u ? 'No se puede cambiar.' : 'De 3 a 20 letras o números, sin espacios.'}</div></div>
      </div>
      <div class="field"><label for="uEmployee">Ficha de empleado</label>
        <select id="uEmployee" ${own && u.employee_id ? 'disabled' : ''}><option value="0">No es empleado o no se conoce</option>${this.employeeOptions(u)}</select>
        <div class="field-hint">Con su ficha elegida, esta cuenta no puede corregir ni aprobar su propia asistencia.${own && u.employee_id ? ' La tuya la cambia otro administrador.' : ''}</div></div>
      ${u ? '' : this.passwordFields('uPassword', 'uPasswordConfirm', 'uForcePwd')}
      <div class="form-section">
        <h4>Rol y permisos</h4>
        ${own ? '<p class="field-hint own-hint">No puedes cambiar tu propio rol ni suspender tu cuenta, para que no pierdas el acceso.</p>' : ''}
        <div class="field"><label for="uRole">Rol</label>
          <select id="uRole" ${own ? 'disabled' : ''}>${this.roles.map(r => `<option value="${r.id}" ${r.id === role ? 'selected' : ''}>${UI.esc(r.name)}</option>`).join('')}</select>
          <div class="field-hint" id="uRoleHint"></div></div>
        <fieldset class="perm-set" id="uAreas"><legend>Áreas que puede ver</legend>
          <div class="area-list">${this.departments.map(d => `<label><input type="checkbox" value="${d.id}" ${u?.areas?.some(a => a.id === d.id) ? 'checked' : ''}> ${UI.esc(d.name)}</label>`).join('')}</div>
          <div class="field-hint">Un empleado sin departamento no le aparece a ningún jefe de área.</div>
        </fieldset>
        <div id="uPerms">${this.groups.map(g => `
          <fieldset class="perm-set"><legend>${UI.esc(g.name)}</legend>
            ${g.permissions.map(p => `<label><input type="checkbox" value="${p.id}" ${granted.includes(p.id) ? 'checked' : ''}> ${UI.esc(p.name)}</label>`).join('')}
          </fieldset>`).join('')}</div>
        ${u ? UI.settingRow('Cuenta activa', 'Si se desactiva, no podrá acceder al sistema.', '', 'uIsActive') : ''}
      </div>`, `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
      <button class="btn btn-primary" id="btnSaveUser" onclick="UsersPage.saveUser(${u ? u.id : 'null'})">Guardar</button>`);

    if (u) {
      document.getElementById('uIsActive').checked = u.is_active;
      document.getElementById('uIsActive').disabled = own;
    }
    const select = document.getElementById('uRole');
    select.addEventListener('change', () => {
      const { permissions } = this.role(select.value);
      document.querySelectorAll('#uPerms input').forEach(c => { c.checked = permissions.includes(c.value); });
      this.showRole(select.value, own);
    });
    document.getElementById('uPerms').addEventListener('change', e => this.follow(e.target));
    this.showRole(role, own);
  },

  employeeOptions(u) {
    const list = this.employees.map(e => ({ id: e.id, name: `${UI.name(`${e.first_name} ${e.last_name}`)} (${e.employee_code})` })).sort((a, b) => a.name.localeCompare(b.name, 'es'));
    if (u?.employee && !list.some(e => e.id === u.employee_id)) list.unshift({ id: u.employee_id, name: `${UI.name(u.employee.full_name)} (${u.employee.employee_code})` }); // está inactivo
    return UI.options(list, u?.employee_id);
  },

  /* Marcar un permiso marca los que necesita; quitarlo quita los que dependen de él */
  follow(box) {
    const all = this.groups.flatMap(g => g.permissions), input = id => document.querySelector(`#uPerms [value="${id}"]`);
    const linked = box.checked ? all.find(p => p.id === box.value).needs : all.filter(p => p.needs.includes(box.value)).map(p => p.id);
    for (const other of linked.map(input)) {
      if (other.checked === box.checked) continue;
      other.checked = box.checked;
      this.follow(other);
    }
  },

  showRole(role, own) {
    document.getElementById('uRoleHint').textContent = this.role(role)?.hint || '';
    // Al administrador el servidor le permite todo: desmarcar permisos no tendría efecto. Y hay roles que no admiten algunos
    const { allowed } = this.role(role) || {};
    document.querySelectorAll('#uPerms input').forEach(c => { c.disabled = own || role === 'admin' || !!allowed && !allowed.includes(c.value); });
    document.getElementById('uAreas').hidden = !allowed;
  },

  async saveUser(id) {
    const value = i => document.getElementById(i).value;
    const data = { full_name: value('uFullName').trim(), role: value('uRole'), employee_id: Number(value('uEmployee')) };
    data.permissions = [...document.querySelectorAll('#uPerms input:checked')].map(c => c.value);
    if (this.role(data.role).allowed) data.areas = [...document.querySelectorAll('#uAreas input:checked')].map(c => Number(c.value));
    if (!data.full_name) return Toast.show('Escribe el nombre completo', 'warning');
    if (data.areas && !data.areas.length) return Toast.show('Elige al menos un área para esta cuenta', 'warning');

    const original = this.users.find(x => x.id === id);
    if (original) {
      data.is_active = document.getElementById('uIsActive').checked;
      Object.keys(data).forEach(k => { if (String(data[k]) === String(k === 'areas' ? original.areas?.map(a => a.id) : k === 'employee_id' ? original[k] || 0 : original[k])) delete data[k]; });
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
