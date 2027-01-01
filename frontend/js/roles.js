/* roles.js — Roles del sistema y roles propios. Comparte con users.js los permisos y las casillas */

const RolesPage = {
  current: '',     // el rol abierto
  comparing: false,

  async render(content) {
    content.innerHTML = '<div class="skeleton sk-kpi"></div>';
    try { await Promise.all([UsersPage.loadRoles(), UsersPage.loadUsers()]); } catch (e) { content.innerHTML = UI.empty('No se pudieron cargar los roles', UI.esc(e.message)); return; }
    content.innerHTML = `
      <div class="list-head">
        <div class="segmented" role="group" aria-label="Vista"><button id="rvOne">Por rol</button><button id="rvAll">Comparar</button></div>
        <button class="btn btn-primary" id="btnNewRole" data-main>${Icons.plus()} Nuevo rol</button>
      </div>
      <div id="roleView"></div>`;
    document.getElementById('btnNewRole').addEventListener('click', () => this.openForm());
    document.getElementById('rvOne').onclick = () => this.show(false);
    document.getElementById('rvAll').onclick = () => this.show(true);
    this.show(this.comparing);
  },

  show(comparing) {
    this.comparing = comparing;
    document.getElementById('rvOne').setAttribute('aria-pressed', !comparing);
    document.getElementById('rvAll').setAttribute('aria-pressed', comparing);
    const view = document.getElementById('roleView');
    if (comparing) { view.innerHTML = this.matrix(); return; }
    const { roles } = UsersPage, own = roles.filter(r => r.custom);
    if (!UsersPage.role(this.current)) this.current = roles[0].id;
    const item = r => `<button class="role-item" data-role="${r.id}"><strong>${UI.esc(r.name)}</strong><span>${this.count(r)}</span></button>`;
    view.innerHTML = `
      <div class="role-panel">
        <nav class="role-nav" aria-label="Roles">
          <h3>Del sistema</h3>${roles.filter(r => !r.custom).map(item).join('')}
          <h3>Propios</h3>${own.map(item).join('') || '<p class="field-hint">Todavía no hay. Crea uno o copia uno del sistema.</p>'}
        </nav>
        <div class="field role-select"><label for="rolePick">Rol</label><select id="rolePick">${roles.map(r => `<option value="${r.id}">${UI.esc(r.name)}</option>`).join('')}</select></div>
        <section class="role-detail" id="roleDetail" aria-live="polite"></section>
      </div>`;
    view.querySelectorAll('.role-item').forEach(b => { b.onclick = () => this.open(b.dataset.role); });
    document.getElementById('rolePick').onchange = e => this.open(e.target.value);
    this.open(this.current);
  },

  count: r => r.users ? `${r.users} ${r.users === 1 ? 'cuenta' : 'cuentas'}` : 'Sin cuentas',

  open(id) {
    this.current = id;
    const r = UsersPage.role(id), users = UsersPage.users.filter(u => u.role_id === id), total = UsersPage.groups.flatMap(g => g.permissions).length;
    document.querySelectorAll('.role-item').forEach(b => b.setAttribute('aria-current', b.dataset.role === id));
    document.getElementById('rolePick').value = id;
    const line = (name, has) => `<li class="${has ? '' : 'off'}">${has ? Icons.check(15, 15) : '<i aria-hidden="true"></i>'}<span>${UI.esc(name)}${has ? '' : '<span class="sr-only"> (no incluido)</span>'}</span></li>`;
    document.getElementById('roleDetail').innerHTML = `
      <header class="role-head">
        <div><h2>${UI.esc(r.name)}</h2><p>${UI.esc(r.hint) || 'Sin descripción'}</p></div>
        <div class="role-tools">
          ${id !== 'admin' ? `<button class="btn btn-secondary btn-sm" onclick="RolesPage.openForm('${id}')">${Icons.edit()} Editar</button>` : ''}
          ${id === 'admin' ? '' : `<button class="btn btn-secondary btn-sm" onclick="RolesPage.openForm('${id}', true)">${UI.icon('<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/>', 14)} Copiar</button>`}
          ${r.custom ? UI.iconButton(Icons.delete(), 'Eliminar', `RolesPage.remove('${id}')`) : ''}
        </div>
      </header>
      <dl class="role-facts">
        <div><dt>A quiénes ve</dt><dd>${r.allowed ? 'Solo los empleados de sus áreas' : 'Todos los empleados'}</dd></div>
        <div><dt>Permisos</dt><dd>${r.permissions.length} de ${total}</dd></div>
        <div><dt>Cuentas</dt><dd>${users.map(u => UI.esc(u.full_name) + (u.is_active ? '' : ' (suspendida)')).join(', ') || 'Ninguna'}</dd></div>
      </dl>
      <div class="role-perms">${UsersPage.groups.map(g => `<div><h3>${UI.esc(g.name)}</h3><ul>${g.permissions.map(p => line(p.name, r.permissions.includes(p.id))).join('')}</ul></div>`).join('')}
        <div><h3>Administración</h3><ul>${line('Usuarios, roles, copias, correo y auditoría', id === 'admin')}</ul></div></div>
      <p class="role-foot">${id === 'admin' ? 'No se modifica: siempre tiene todos los permisos, para no perder el acceso al sistema.' : `Al cambiar este rol se actualizan sus cuentas.${r.original ? ' Tiene cambios frente al original; al editarlo puedes volver a él.' : ''}`}${r.allowed ? ' No corrige la asistencia: la pide, y la aprueba quien puede corregirla.' : ''}</p>`;
  },

  matrix() {
    const { roles, groups } = UsersPage, yes = `<span class="perm-yes">${Icons.check(16, 16)}<span class="sr-only">Sí</span></span>`, no = '<span class="perm-no" aria-label="No">–</span>';
    const group = name => `<tr class="perm-group"><th colspan="${roles.length + 1}" scope="rowgroup">${UI.esc(name)}</th></tr>`;
    const row = (name, has) => `<tr><td>${UI.esc(name)}</td>${roles.map(r => `<td>${has(r) ? yes : no}</td>`).join('')}</tr>`;
    return `<div class="table-card perm-matrix"><div class="table-wrap"><table class="table-auto">
      <thead><tr><th>Permiso</th>${roles.map(r => `<th>${UI.esc(r.name)}</th>`).join('')}</tr></thead>
      <tbody>${groups.map(g => group(g.name) + g.permissions.map(p => row(p.name, r => r.permissions.includes(p.id))).join('')).join('')}
        ${group('Administración')}${row('Usuarios, roles, copias, correo y auditoría', r => r.id === 'admin')}</tbody>
    </table></div></div>`;
  },

  openForm(id = null, copy = false) {
    const r = UsersPage.role(id), edit = !!r && !copy, system = edit && !r.custom, locked = system || edit && r.users > 0;
    Modal.open(edit ? 'Editar rol' : 'Nuevo rol', `
      <div id="rForm">
        <div class="field"><label for="rName">Nombre</label><input id="rName" maxlength="40" value="${edit ? UI.esc(r.name) : ''}" placeholder="Por ejemplo, Recepción" autocomplete="off">
          ${copy ? `<div class="field-hint">Copia de ${UI.esc(r.name)}. Escribe un nombre distinto.</div>` : ''}</div>
        <div class="field"><label for="rHint">Para qué sirve (opcional)</label><input id="rHint" maxlength="200" value="${edit ? UI.esc(r.hint) : ''}" autocomplete="off"></div>
        <div class="field"><label for="rScope">A quiénes ve</label>
          <select id="rScope" ${locked ? 'disabled' : ''}><option value="">Todos los empleados</option><option value="1" ${r?.allowed ? 'selected' : ''}>Solo los empleados de sus áreas</option></select>
          <div class="field-hint" id="rScopeHint"></div></div>
        <div id="uPerms">${UsersPage.permissionSets(r?.permissions || [])}</div>
        ${edit && r.original ? '<button type="button" class="btn btn-secondary btn-sm" id="rOriginal">Volver al original</button>' : ''}
      </div>
      <div id="rEffect" hidden></div>`, `
      <button class="btn btn-secondary" id="rBack">Cancelar</button>
      <button class="btn btn-primary" id="rSave">Guardar</button>`);
    const scope = document.getElementById('rScope'), limits = () => {
      const allowed = scope.value && UsersPage.role('area_head').allowed;
      document.querySelectorAll('#uPerms input').forEach(c => { c.disabled = !!allowed && !allowed.includes(c.value); if (c.disabled) c.checked = false; });
      document.getElementById('rScopeHint').textContent = system ? 'En un rol del sistema no se puede cambiar.' : locked ? 'No se puede cambiar mientras haya cuentas con este rol.' : allowed ? 'Las áreas se eligen en cada cuenta. Los permisos sobre toda la clínica no están disponibles.' : '';
    };
    scope.addEventListener('change', limits);
    document.getElementById('uPerms').addEventListener('change', e => UsersPage.follow(e.target));
    document.getElementById('rOriginal')?.addEventListener('click', () => {
      document.getElementById('rName').value = r.original.name;
      document.getElementById('rHint').value = r.original.hint;
      document.querySelectorAll('#uPerms input').forEach(c => { c.checked = r.original.permissions.includes(c.value); });
      Toast.show('Valores originales puestos. Falta guardar', 'info');
    });
    limits();
    this.step(false);
    document.getElementById('rBack').onclick = () => this.confirming ? this.step(false) : Modal.close();
    document.getElementById('rSave').onclick = () => this.save(edit ? r : null);
  },

  /* El formulario, o lo que cambiará en las cuentas antes de guardar */
  step(confirming) {
    this.confirming = confirming;
    document.getElementById('rForm').hidden = confirming;
    document.getElementById('rEffect').hidden = !confirming;
    document.getElementById('rBack').textContent = confirming ? 'Volver' : 'Cancelar';
    document.getElementById('rSave').textContent = confirming ? 'Confirmar cambios' : 'Guardar';
    document.getElementById('modalBody').scrollTop = 0;
  },

  effect(accounts) {
    const row = a => `${a.gains ? `<div class="cell-note">Gana: ${UI.esc(a.gains)}</div>` : ''}${a.loses ? `<div class="cell-note warning">Pierde: ${UI.esc(a.loses)}</div>` : ''}`;
    const name = a => `<strong>${UI.esc(a.full_name)}</strong> <span class="cell-muted">${UI.esc(a.username)}${a.is_active ? '' : ', suspendida'}</span>`;
    const own = accounts.filter(a => !a.adjusted), adjusted = accounts.filter(a => a.adjusted);
    return `${own.length ? `<h4>Cuentas que cambiarán</h4><ul class="role-effect">${own.map(a => `<li>${name(a)}${row(a)}</li>`).join('')}</ul>` : ''}
      ${adjusted.length ? `<h4>Cuentas con permisos ajustados</h4><p class="field-hint">Quedan como están. Marca las que también deban tener los permisos del rol.</p>
        <div class="role-effect">${adjusted.map(a => `<label class="choice"><input type="checkbox" value="${a.id}"> <span>${name(a)}${row(a)}</span></label>`).join('')}</div>` : ''}`;
  },

  async save(role) {
    const value = id => document.getElementById(id).value.trim();
    const data = { name: value('rName'), hint: value('rHint'), by_area: !!value('rScope'), permissions: [...document.querySelectorAll('#uPerms input:checked')].map(c => c.value) };
    if (data.name.length < 3) return Toast.show('Escribe el nombre del rol, de al menos 3 letras', 'warning');
    if (!data.permissions.length) return Toast.show('Marca al menos un permiso', 'warning');
    const button = document.getElementById('rSave');
    button.classList.add('btn-loading');
    try {
      if (role && !this.confirming) {
        const accounts = (await API.post(`/api/auth/roles/${role.id}/preview`, data)).accounts.filter(a => a.gains || a.loses);
        // Una cuenta ajustada solo se pregunta si el rol cambia de permisos
        if (accounts.length && String(data.permissions) !== String(role.permissions)) {
          document.getElementById('rEffect').innerHTML = this.effect(accounts);
          button.classList.remove('btn-loading');
          return this.step(true);
        }
      }
      if (role) data.adjusted = [...document.querySelectorAll('#rEffect input:checked')].map(c => Number(c.value));
      const done = await (role ? API.put(`/api/auth/roles/${role.id}`, data) : API.post('/api/auth/roles', data));
      Toast.show(!role ? 'Rol creado. Ya se puede elegir en las cuentas' : done.updated ? `Rol guardado. ${done.updated === 1 ? 'Una cuenta actualizada' : `${done.updated} cuentas actualizadas`}` : 'Rol guardado', 'success');
      Modal.close();
      if (!role) this.current = done.id;
      UsersScreen.reload();
    } catch (e) {
      button.classList.remove('btn-loading');
      Toast.show(UI.esc(e.message), 'error');
    }
  },

  remove(id) {
    const r = UsersPage.role(id);
    if (r.users) return Toast.show(`${r.users === 1 ? 'Una cuenta usa' : `${r.users} cuentas usan`} este rol. Pásalas a otro rol antes de eliminarlo`, 'warning');
    Modal.confirm('Eliminar rol', `El rol <strong>${UI.esc(r.name)}</strong> dejará de aparecer al crear cuentas. Ninguna lo usa.`, async () => {
      try {
        await API.delete(`/api/auth/roles/${id}`);
        Toast.show('Rol eliminado', 'success');
        UsersScreen.reload();
      } catch (e) { Toast.show(UI.esc(e.message), 'error'); }
    });
  },
};
