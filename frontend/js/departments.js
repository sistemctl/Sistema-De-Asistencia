/* departments.js — Departamentos, y la lista con formulario que también usan los cargos */

/* Lista de nombre, descripción y número de empleados. cfg: { page, url, field, one, many, prefix, example, title, intro } */
function catalogPage(cfg) {
  return {
    items: [],

    async render() {
      const canEdit = Auth.can('employees.edit');
      document.getElementById('tabContent').innerHTML = `
        <div class="list-head">
          <p>${cfg.intro}</p>
          ${canEdit ? `<button class="btn btn-primary" data-main onclick="${cfg.page}.openForm()">${Icons.plus()} Nuevo ${cfg.one}</button>` : ''}
        </div>
        <div class="table-card">
          <div class="table-wrap">
            <table class="table-auto">
              <thead><tr>
                <th>Nombre</th><th class="hide-mobile">Descripción</th><th class="num">Empleados</th>
                ${canEdit ? '<th class="cell-actions"><span class="sr-only">Acciones</span></th>' : ''}
              </tr></thead>
              <tbody id="${cfg.prefix}Table">${UI.skeletonRows(4, 4)}</tbody>
            </table>
          </div>
        </div>`;
      await this.loadData();
    },

    async loadData() {
      try {
        const [items, employees] = await Promise.all([API.get(cfg.url), UI.allEmployees()]);
        this.items = items || [];
        const tbody = document.getElementById(`${cfg.prefix}Table`);
        if (!tbody) return;
        if (!this.items.length) {
          tbody.innerHTML = `<tr><td colspan="4">${UI.empty(`No hay ${cfg.many}`, `Crea el primer ${cfg.one} para organizar a los empleados.`)}</td></tr>`;
          return;
        }
        const canEdit = Auth.can('employees.edit');
        tbody.innerHTML = this.items.map(i => `
          <tr>
            <td><span class="cell-strong">${UI.esc(i.name)}</span>${i.description ? `<div class="cell-note only-mobile-block">${UI.esc(i.description)}</div>` : ''}</td>
            <td class="cell-muted hide-mobile">${i.description ? UI.esc(i.description) : '—'}</td>
            <td class="num">${employees.filter(e => e[cfg.field] === i.id).length}</td>
            ${canEdit ? `<td class="cell-actions">${UI.rowActions(`${cfg.page}.openForm(${i.id})`, `${cfg.page}.remove(${i.id})`)}</td>` : ''}
          </tr>`).join('');
      } catch (e) {
        Toast.show(`No se pudieron cargar los ${cfg.many}`, 'error');
      }
    },

    openForm(id = null) {
      const item = id ? this.items.find(i => i.id === id) : null;
      Modal.open(`${item ? 'Editar' : 'Nuevo'} ${cfg.one}`, `
        <div class="field">
          <label for="${cfg.prefix}Name">Nombre</label>
          <input id="${cfg.prefix}Name" placeholder="${cfg.example}" value="${UI.esc(item?.name)}" />
        </div>
        <div class="field">
          <label for="${cfg.prefix}Desc">Descripción (opcional)</label>
          <textarea id="${cfg.prefix}Desc" rows="3">${UI.esc(item?.description)}</textarea>
        </div>`,
        `<button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
         <button class="btn btn-primary" onclick="${cfg.page}.save(${id})">Guardar</button>`);
      setTimeout(() => document.getElementById(`${cfg.prefix}Name`)?.focus(), 60); // la ventana aún es invisible al abrirse
    },

    async save(id = null) {
      const name = document.getElementById(`${cfg.prefix}Name`).value.trim();
      const description = document.getElementById(`${cfg.prefix}Desc`).value.trim() || null;
      if (!name) { Toast.show('Escribe el nombre', 'warning'); return; }
      try {
        if (id) await API.put(`${cfg.url}/${id}`, { name, description });
        else await API.post(cfg.url, { name, description });
        Toast.show(`${cfg.title} guardado`, 'success');
        Modal.close();
        this.loadData();
      } catch (e) {
        Toast.show(e.message, 'error');
      }
    },

    remove(id) {
      const item = this.items.find(i => i.id === id);
      Modal.confirm(`¿Eliminar ${cfg.one}?`, `Se eliminará <strong>${UI.esc(item?.name)}</strong>. Los empleados asignados quedarán sin ${cfg.one}.`, async () => {
        try {
          await API.delete(`${cfg.url}/${id}`);
          Toast.show(`${cfg.title} eliminado`, 'success');
          this.loadData();
        } catch (e) {
          Toast.show(e.message, 'error');
        }
      });
    },
  };
}

const DepartmentsPage = catalogPage({
  page: 'DepartmentsPage', url: '/api/employees/departments', field: 'department_id', prefix: 'dept',
  one: 'departamento', many: 'departamentos', title: 'Departamento',
  intro: 'Áreas de la empresa. Sirven para filtrar listas y reportes.', example: 'Ej. Contabilidad',
});
