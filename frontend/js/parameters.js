/* parameters.js — Configuración general: pestañas de departamentos, cargos, horarios, festivos y reglas */

const ParametersPage = {
  currentTab: 'departments',

  tabs: () => [
    ['departments', 'Departamentos', DepartmentsPage],
    ['positions', 'Cargos', PositionsPage],
    ['schedules', 'Horarios', SchedulesPage],
    ['holidays', 'Festivos', HolidaysPage],
    Auth.canManageSettings() && ['settings', 'Reglas de asistencia', SystemSettingsPage],
  ].filter(Boolean),

  async render() {
    document.getElementById('pageContent').innerHTML = `
      <div class="tabs-container">
        ${this.tabs().map(([id, name]) => `<button class="tab-btn" data-tab="${id}" onclick="ParametersPage.switchTab('${id}')">${name}</button>`).join('')}
      </div>
      <div id="paramContent"></div>`;
    await this.switchTab(this.currentTab);
  },

  async switchTab(tab) {
    this.currentTab = tab;
    document.querySelectorAll('.tab-btn').forEach(btn => btn.classList.toggle('active', btn.dataset.tab === tab));
    document.querySelector('.tab-btn.active')?.scrollIntoView({ block: 'nearest', inline: 'center' });
    await this.tabs().find(([id]) => id === tab)?.[2].render();
  },
};
