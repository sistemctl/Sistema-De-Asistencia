/* holidays.js — Festivos nacionales y propios de la empresa */

const HolidaysPage = {
  currentYear: new Date().getFullYear(),
  holidays: [],

  async render() {
    const container = document.getElementById('tabContent');
    if (!container) return;
    const canEdit = Auth.canManageSettings();

    container.innerHTML = `
      <div class="list-head">
        <p>En un festivo activo no se exige asistencia. Desactívalo si ese día se trabaja normal.</p>
        <div class="list-head-actions">
          <select id="hYearSelect" class="form-control" aria-label="Año">
            ${[2025, 2026, 2027, 2028].map(y => `<option value="${y}" ${y === this.currentYear ? 'selected' : ''}>${y}</option>`).join('')}
          </select>
          ${canEdit ? `<button class="btn btn-primary" id="btnNewHoliday" data-main>${Icons.plus()} Nuevo festivo</button>` : ''}
        </div>
      </div>
      <div class="table-card">
        <div class="table-wrap">
          <table class="table-auto">
            <thead><tr>
              <th>Festivo</th><th class="hide-mobile">Fecha</th><th class="hide-mobile">Origen</th><th>Activo</th>
              ${canEdit ? '<th class="cell-actions"><span class="sr-only">Acciones</span></th>' : ''}
            </tr></thead>
            <tbody id="holidaysTable">${UI.skeletonRows(8, 5)}</tbody>
          </table>
        </div>
      </div>`;

    document.getElementById('hYearSelect').addEventListener('change', (e) => {
      this.currentYear = parseInt(e.target.value);
      this.loadTable();
    });
    document.getElementById('btnNewHoliday')?.addEventListener('click', () => this.openForm());
    await this.loadTable();
  },

  async loadTable() {
    try {
      this.holidays = await API.get(`/api/holidays?year=${this.currentYear}`) || [];
      const tbody = document.getElementById('holidaysTable');
      if (!tbody) return;
      const canEdit = Auth.canManageSettings();
      if (!this.holidays.length) {
        tbody.innerHTML = `<tr><td colspan="5">${UI.empty('No hay festivos en este año')}</td></tr>`;
        return;
      }
      tbody.innerHTML = this.holidays.map(h => {
        const date = new Date(h.date + 'T00:00:00').toLocaleDateString('es', { weekday: 'long', day: 'numeric', month: 'long' });
        return `
          <tr class="${h.is_active ? '' : 'row-off'}">
            <td><span class="cell-strong">${UI.esc(h.name)}</span><div class="cell-note only-mobile-block">${date}</div></td>
            <td class="hide-mobile cell-date">${date}</td>
            <td class="hide-mobile">${h.is_custom ? '<span class="badge badge-blue">Propio</span>' : '<span class="cell-muted">Nacional</span>'}</td>
            <td>${UI.toggle('', `Activo: ${UI.esc(h.name)}`, { checked: h.is_active, disabled: !canEdit, onchange: `HolidaysPage.setActive(${h.id}, this.checked)` })}</td>
            ${canEdit ? `<td class="cell-actions">${UI.rowActions(`HolidaysPage.openForm(${h.id})`, h.is_custom && `HolidaysPage.deleteHoliday(${h.id})`)}</td>` : ''}
          </tr>`;
      }).join('');
    } catch (e) {
      Toast.show('No se pudieron cargar los festivos', 'error');
    }
  },

  async setActive(id, active) {
    try {
      await API.put(`/api/holidays/${id}`, { is_active: active });
      Toast.show(active ? 'Festivo activado' : 'Festivo desactivado', 'success');
    } catch (e) {
      Toast.show(e.message, 'error');
    }
    this.loadTable();
  },

  openForm(id = null) {
    const h = id ? this.holidays.find(x => x.id === id) : null;
    Modal.open(h ? 'Editar festivo' : 'Nuevo festivo', `
      <div class="field">
        <label for="hName">Nombre</label>
        <input id="hName" placeholder="Ej. Aniversario de la empresa" value="${UI.esc(h?.name)}" />
      </div>
      <div class="field">
        <label for="hDate">Fecha</label>
        <input id="hDate" type="date" value="${h ? h.date : this.currentYear + '-01-01'}" ${h ? 'disabled' : ''} />
        ${h ? '<div class="field-hint">La fecha no se puede cambiar.</div>' : ''}
      </div>`,
      `<button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
       <button class="btn btn-primary" onclick="HolidaysPage.saveHoliday(${id})">Guardar</button>`);
  },

  async saveHoliday(id = null) {
    const name = document.getElementById('hName').value.trim();
    const date = document.getElementById('hDate').value;
    if (!name) { Toast.show('Escribe el nombre del festivo', 'warning'); return; }
    if (!date) { Toast.show('Elige la fecha', 'warning'); return; }
    try {
      if (id) await API.put(`/api/holidays/${id}`, { name });
      else await API.post('/api/holidays', { date, name, is_active: true });
      Toast.show('Festivo guardado', 'success');
      Modal.close();
      this.loadTable();
    } catch (e) {
      Toast.show(e.message, 'error');
    }
  },

  deleteHoliday(id) {
    const h = this.holidays.find(x => x.id === id);
    Modal.confirm('¿Eliminar festivo?', `Se eliminará <strong>${UI.esc(h?.name)}</strong> y ese día volverá a contar como día normal.`, async () => {
      try {
        await API.delete(`/api/holidays/${id}`);
        Toast.show('Festivo eliminado', 'success');
        this.loadTable();
      } catch (e) {
        Toast.show(e.message, 'error');
      }
    });
  },
};
