/* roles.js — Roles del sistema y roles propios. Comparte con users.js los permisos y las casillas */

const RolesPage = {
  async render(content) {
    content.innerHTML = '<div class="skeleton sk-kpi"></div>';
    try { await UsersPage.loadRoles(); } catch (e) { content.innerHTML = UI.empty('No se pudieron cargar los roles', UI.esc(e.message)); return; }
    const { roles, groups } = UsersPage, yes = `<span class="perm-yes">${Icons.check(16, 16)}<span class="sr-only">Sí</span></span>`, no = '<span class="cell-muted" aria-label="No">—</span>';
    content.innerHTML = `
      <div class="list-head"><p>Un rol trae permisos marcados para las cuentas que lo usan. Los del sistema no se cambian: copia uno y ajusta la copia.</p>
        <button class="btn btn-primary" id="btnNewRole" data-main>${Icons.plus()} Nuevo rol</button></div>
      <div class="table-card role-list"><div class="table-wrap"><table class="table-auto">
        <thead><tr><th>Rol</th><th class="hide-mobile">A quiénes ve</th><th class="hide-mobile">Cuentas</th><th class="cell-actions"><span class="sr-only">Acciones</span></th></tr></thead>
        <tbody>${roles.map(r => `<tr>
          <td><strong>${UI.esc(r.name)}</strong>${r.custom ? '' : ' <span class="badge badge-gray">Del sistema</span>'}<div class="cell-note">${UI.esc(r.hint)}</div>
            <div class="cell-note only-mobile-block">${r.allowed ? 'Solo sus áreas' : 'Todos los empleados'}, ${r.users ? `${r.users} ${r.users === 1 ? 'cuenta' : 'cuentas'}` : 'ninguna cuenta'}</div></td>
          <td class="hide-mobile">${r.allowed ? 'Solo sus áreas' : 'Todos los empleados'}</td>
          <td class="hide-mobile">${r.users || '<span class="cell-muted">Ninguna</span>'}</td>
          <td class="cell-actions"><div class="row-actions">
            ${r.custom ? UI.iconButton(Icons.edit(), 'Editar', `RolesPage.openForm('${r.id}')`) : ''}
            ${r.id === 'admin' ? '' : UI.iconButton(UI.icon('<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/>', 14), 'Copiar', `RolesPage.openForm('${r.id}', true)`)}
            ${r.custom ? UI.iconButton(Icons.delete(), 'Eliminar', `RolesPage.remove('${r.id}')`) : ''}
          </div></td></tr>`).join('')}</tbody>
      </table></div></div>
      <h3 class="role-title">Qué puede hacer cada rol</h3>
      <div class="table-card perm-matrix"><div class="table-wrap">
        <table class="table-auto">
          <thead><tr><th>Permiso</th>${roles.map(r => `<th title="${UI.esc(r.hint)}">${UI.esc(r.name)}</th>`).join('')}</tr></thead>
          <tbody>${groups.map(g => `
            <tr class="perm-group"><th colspan="${roles.length + 1}" scope="rowgroup">${UI.esc(g.name)}</th></tr>${g.permissions.map(p => `
            <tr><td>${UI.esc(p.name)}</td>${roles.map(r => `<td>${r.permissions.includes(p.id) ? yes : no}</td>`).join('')}</tr>`).join('')}`).join('')}
            <tr class="perm-group"><th colspan="${roles.length + 1}" scope="rowgroup">Solo del administrador</th></tr>
            <tr><td>Usuarios, roles, copias de seguridad, correo y auditoría</td>${roles.map(r => `<td>${r.id === 'admin' ? yes : no}</td>`).join('')}</tr>
          </tbody>
        </table>
      </div></div>
      <p class="field-hint perm-note">Un rol que solo ve sus áreas no corrige la asistencia: la pide, y quien tiene «Corregir y justificar la asistencia» la aprueba. Tampoco crea empleados ni usa las terminales.</p>`;
    document.getElementById('btnNewRole').addEventListener('click', () => this.openForm());
  },

  openForm(id = null, copy = false) {
    const r = UsersPage.role(id), edit = !!r && !copy, locked = edit && r.users > 0;
    Modal.open(edit ? 'Editar rol' : 'Nuevo rol', `
      <div id="rForm">
        <div class="field"><label for="rName">Nombre</label><input id="rName" maxlength="40" value="${edit ? UI.esc(r.name) : ''}" placeholder="Por ejemplo, Recepción" autocomplete="off">
          ${copy ? `<div class="field-hint">Copia de ${UI.esc(r.name)}. Escribe un nombre distinto.</div>` : ''}</div>
        <div class="field"><label for="rHint">Para qué sirve (opcional)</label><input id="rHint" maxlength="200" value="${edit ? UI.esc(r.hint) : ''}" autocomplete="off"></div>
        <div class="field"><label for="rScope">A quiénes ve</label>
          <select id="rScope" ${locked ? 'disabled' : ''}><option value="">Todos los empleados</option><option value="1" ${r?.allowed ? 'selected' : ''}>Solo los empleados de sus áreas</option></select>
          <div class="field-hint" id="rScopeHint"></div></div>
        <div id="uPerms">${UsersPage.permissionSets(r?.permissions || [])}</div>
      </div>
      <div id="rEffect" hidden></div>`, `
      <button class="btn btn-secondary" id="rBack">Cancelar</button>
      <button class="btn btn-primary" id="rSave">Guardar</button>`);
    const scope = document.getElementById('rScope'), limits = () => {
      const allowed = scope.value && UsersPage.role('area_head').allowed;
      document.querySelectorAll('#uPerms input').forEach(c => { c.disabled = !!allowed && !allowed.includes(c.value); if (c.disabled) c.checked = false; });
      document.getElementById('rScopeHint').textContent = locked ? 'No se puede cambiar mientras haya cuentas con este rol.' : allowed ? 'Las áreas se eligen en cada cuenta. Los permisos sobre toda la clínica no están disponibles.' : '';
    };
    scope.addEventListener('change', limits);
    document.getElementById('uPerms').addEventListener('change', e => UsersPage.follow(e.target));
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
