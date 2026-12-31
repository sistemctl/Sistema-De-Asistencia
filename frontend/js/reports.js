/* reports.js — Módulo unificado e interactivo de Reportes y Analítica Premium */

const ReportsPage = {
  currentTab: 'general',
  loadedTabs: { analytics: false, records: false },

  // Abre los registros detallados de un empleado (desde su ficha)
  openForEmployee(id) {
    this.pendingEmployeeId = id;
    window.location.hash = 'reports/records';
  },

  metric(type, label, id, sub, trend) {
    return `<button type="button" class="stat" onclick="ReportsPage.showMetricDetails('${type}')" title="Ver el detalle">
      <span class="stat-label">${label}</span>
      <span class="stat-value"><span id="${id}">—</span></span>
      <span class="stat-sub">${trend ? `<span id="${id}Trend" class="trend-badge"></span>` : ''}${sub}</span>
    </button>`;
  },

  // Filtros de cada pestaña: prefix 'an' (analíticas) o 'rec' (registros)
  filtersHtml(prefix, extra = '') {
    const select = (name, all) => `<select id="${prefix}Filter${name}" class="form-control" aria-label="${all}" onchange="ReportsPage.onDropdownFilterChange('${prefix}')"><option value="">${all}</option></select>`;
    const panel = `document.getElementById('${prefix}AdvancedFilters')`;
    return `
      <div class="filter-bar">
        <div class="field wide">
          <label for="${prefix}FilterEntityInput">Empleado</label>
          <div class="searchable-select-wrapper ${prefix}-select-wrapper">
            <input type="text" id="${prefix}FilterEntityInput" placeholder="Todos los empleados" autocomplete="off" />
            <input type="hidden" id="${prefix}FilterEntity" value="" />
            <div class="searchable-select-dropdown popover ${prefix}-dropdown" style="display: none"></div>
          </div>
        </div>
        <div class="field wide">
          <label for="${prefix}DateRange">Fechas</label>
          <input type="text" id="${prefix}DateRange" placeholder="Elegir fechas" />
        </div>
        <div class="field">
          <label for="${prefix}DatePresets">Período</label>
          <select id="${prefix}DatePresets" onchange="ReportsPage.applyDatePreset('${prefix}', this.value)">
            <option value="">Personalizado</option>
            <option value="today">Hoy</option>
            <option value="yesterday">Ayer</option>
            <option value="last7">Últimos 7 días</option>
            <option value="last30" selected>Últimos 30 días</option>
            <option value="thisMonth">Este mes</option>
            <option value="lastMonth">Mes pasado</option>
          </select>
        </div>
        <div class="filter-actions">
          <button class="btn btn-secondary" onclick="${panel}.style.display = ${panel}.style.display === 'none' ? 'flex' : 'none'">${Icons.filter()} Más filtros</button>
          <div id="${prefix}AdvancedFilters" class="popover advanced-filters" style="display: none">
            ${select('Department', 'Todos los departamentos')}
            ${select('Position', 'Todos los cargos')}
            ${select('Schedule', 'Todos los horarios')}
          </div>
          <button class="btn btn-secondary" onclick="ReportsPage.clearAllFilters('${prefix}')">Limpiar</button>
          ${extra}
        </div>
      </div>`;
  },

  async render() {
    const hash = window.location.hash;
    const isRecords = hash.includes('/records') || hash.includes('-records');

    document.getElementById('pageContent').innerHTML = `
      <div class="tabs-container">
        <button id="repTabBtnAnalytics" class="tab-btn ${isRecords ? '' : 'active'}" onclick="ReportsPage.switchReportTab('analytics')">Analíticas</button>
        <button id="repTabBtnRecords" class="tab-btn ${isRecords ? 'active' : ''}" onclick="ReportsPage.switchReportTab('records')">Registros detallados</button>
      </div>

      <!-- ── ANALÍTICAS ── -->
      <div id="repTabContentAnalytics" style="${isRecords ? 'display: none;' : ''}">
        ${this.filtersHtml('an')}
        <div id="repAnalyticsDashboard">
          <div class="stat-grid report-section">
            ${this.metric('punctuality', 'Puntualidad', 'anTasaAsistencia', 'entradas a tiempo', true)}
            ${this.metric('lates', 'Tardanzas', 'anTotalTardanzas', 'entradas con retraso', true)}
            ${this.metric('absences', 'Ausencias', 'anTasaAusencia', 'sin justificar', true)}
            ${this.metric('early_exits', 'Salidas tempranas', 'anSalidasTempranas', 'antes de la hora', true)}
            ${this.metric('hours_worked', 'Horas trabajadas', 'anHorasTrabajadas', 'en total', true)}
            ${this.metric('critical_day', 'Día con más tardanzas', 'anDiaCritico', 'de la semana')}
          </div>
          <p class="field-hint report-section">La cifra en color debajo de cada indicador es el cambio frente al período anterior.</p>

          <div class="report-charts">
            <div class="card">
              <div class="panel-head">
                <div>
                  <h3 class="panel-title">Cómo se repartió la asistencia</h3>
                  <div class="panel-sub">Días-persona del período</div>
                </div>
              </div>
              <div id="anDistribution"><div class="skeleton sk-kpi"></div></div>
            </div>
            <div class="card">
              <div class="panel-head">
                <div>
                  <h3 class="panel-title">Entradas por día</h3>
                  <div class="panel-sub">Toca un día para ver sus tardanzas</div>
                </div>
                <button class="btn btn-secondary btn-sm" onclick="ReportsAnalytics.openTrendFullscreen()">Ampliar</button>
              </div>
              <div class="chart-container"><canvas id="anLineChart" role="img" aria-label="Entradas a tiempo y tarde por día"></canvas></div>
            </div>
          </div>
        </div>
        <div id="repAnalyticsTableContainer" style="display:none"></div>
      </div>

      <!-- ── REGISTROS DETALLADOS ── -->
      <div id="repTabContentRecords" style="${isRecords ? '' : 'display: none;'}">
        <select id="recGranularity" style="display: none;"><option value="daily" selected></option></select>
        ${this.filtersHtml('rec', `
          <div style="position: relative" id="repExportDropdownContainer">
            <button class="btn btn-primary" onclick="ReportsPage.toggleExportMenu(event)" aria-haspopup="true">${Icons.download()} Exportar ${Icons.chevronDown()}</button>
            <div id="repExportMenu" class="popover right" style="display: none">
              ${[["exportReport('excel')", 'Excel', 'Una fila por día y empleado'], ["exportReport('pdf')", 'PDF', 'Listo para imprimir'], ["exportReport('csv')", 'CSV', 'Para importar en otro programa'], ['exportConsolidated()', 'Consolidado diario', 'Resumen por día en Excel']]
                .map(([fn, name, hint]) => `<button type="button" class="popover-item" onclick="ReportsPage.${fn}; ReportsPage.closeExportMenu()">${name}<small>${hint}</small></button>`).join('')}
            </div>
          </div>`)}
        <div class="table-card">
          <div class="table-wrap">
            <table>
              <thead id="repTableHead"></thead>
              <tbody id="repTableBody">${UI.skeletonRows(8, 10)}</tbody>
            </table>
          </div>
          <div class="pagination" id="repPagination"></div>
        </div>
      </div>
    `;

    // Fechas por defecto (últimos 30 días)
    const thirtyDaysAgo = UI.daysAgo(29);
    const todayStr = UI.isoDate();

    // Inicializar los selectores de fechas independientes
    flatpickr("#anDateRange", { 
      mode: "range", 
      locale: "es", 
      showMonths: 1,
      dateFormat: "Y-m-d", 
      altInput: true, 
      altFormat: "d M Y", 
      defaultDate: [thirtyDaysAgo, todayStr],
      onClose: () => {
        document.getElementById('anDatePresets').value = '';
        ReportsPage.onFilterChange('an');
      }
    });

    flatpickr("#recDateRange", { 
      mode: "range", 
      locale: "es", 
      showMonths: 1,
      dateFormat: "Y-m-d", 
      altInput: true, 
      altFormat: "d M Y", 
      defaultDate: [thirtyDaysAgo, todayStr],
      onClose: () => {
        document.getElementById('recDatePresets').value = '';
        ReportsPage.onFilterChange('rec');
      }
    });

    // Cargar todas las opciones de los dropdowns y autocomplete
    await this.loadDropdownOptions();

    // Configurar listeners del buscador dinámico para 'an' y 'rec'
    ['an', 'rec'].forEach(prefix => {
      const input = document.getElementById(`${prefix}FilterEntityInput`);
      const dropdown = document.querySelector(`.${prefix}-dropdown`);
      
      if (input && dropdown) {
        input.addEventListener('focus', () => {
          const available = this.getFilteredEmployees(prefix);
          this.renderSearchableSelectItems(available, prefix);
          dropdown.style.display = 'block';
        });

        input.addEventListener('input', (e) => {
          const query = e.target.value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
          const available = this.getFilteredEmployees(prefix);
          if (!query) {
            this.renderSearchableSelectItems(available, prefix);
          } else {
            const filtered = available.filter(item => item.searchable.includes(query));
            this.renderSearchableSelectItems(filtered, prefix);
          }
        });

        input.addEventListener('keydown', (e) => {
          if (e.key === 'Enter') {
            e.preventDefault();
            const firstItem = dropdown.querySelector('.searchable-select-item:not(.all-option)');
            const allItem = dropdown.querySelector('.searchable-select-item');
            const targetItem = firstItem || allItem;
            if (targetItem) {
              targetItem.click();
            }
          }
        });
      }
    });

    // Listener global para clics fuera
    document.addEventListener('click', (e) => {
      ['an', 'rec'].forEach(prefix => {
        const wrapper = document.querySelector(`.${prefix}-select-wrapper`);
        const dropdown = document.querySelector(`.${prefix}-dropdown`);
        const input = document.getElementById(`${prefix}FilterEntityInput`);
        if (wrapper && !wrapper.contains(e.target)) {
          if (dropdown) dropdown.style.display = 'none';
          
          const hiddenVal = document.getElementById(`${prefix}FilterEntity`)?.value;
          if (!hiddenVal) {
            if (input) input.value = '';
          } else {
            const currentObj = this.filterOptionsData.find(x => x.id == hiddenVal);
            if (currentObj && input) {
              input.value = currentObj.text;
            }
          }
        }
      });
      
      ['an', 'rec'].forEach(prefix => {
        const advFilters = document.getElementById(`${prefix}AdvancedFilters`);
        const advBtn = advFilters?.previousElementSibling;
        if (advFilters && advBtn && !advFilters.contains(e.target) && !advBtn.contains(e.target)) {
          advFilters.style.display = 'none';
        }
      });
      
      const expContainer = document.getElementById('repExportDropdownContainer');
      if (expContainer && !expContainer.contains(e.target)) {
        ReportsPage.closeExportMenu();
      }
    });

    if (this.pendingEmployeeId) {
      const emp = this.filterOptionsData.find(x => x.id == this.pendingEmployeeId);
      if (emp) {
        document.getElementById('recFilterEntity').value = emp.id;
        document.getElementById('recFilterEntityInput').value = emp.text;
      }
      this.pendingEmployeeId = null;
    }

    // Resetear banderas de pestañas cargadas
    this.loadedTabs = { analytics: false, records: false };

    // Cargar y mostrar la pestaña inicial
    this.switchReportTab(isRecords ? 'records' : 'analytics');
  },

  async loadDropdownOptions() {
    this.filterOptionsData = [];

    try {
      // 1. Cargar Departamentos
      const depts = await API.get('/api/employees/departments', true) || [];
      ['an', 'rec'].forEach(prefix => {
        const deptSel = document.getElementById(`${prefix}FilterDepartment`);
        if (deptSel) {
          deptSel.innerHTML = '<option value="">Todos los departamentos</option>' + 
            depts.map(d => `<option value="${d.id}">${d.name}</option>`).join('');
        }
      });

      // 2. Cargar Cargos
      const positions = await API.get('/api/employees/positions', true) || [];
      ['an', 'rec'].forEach(prefix => {
        const posSel = document.getElementById(`${prefix}FilterPosition`);
        if (posSel) {
          posSel.innerHTML = '<option value="">Todos los cargos</option>' + 
            positions.map(p => `<option value="${p.id}">${p.name}</option>`).join('');
        }
      });

      // 3. Cargar Horarios
      const schedules = await API.get('/api/schedules', true) || [];
      ['an', 'rec'].forEach(prefix => {
        const schedSel = document.getElementById(`${prefix}FilterSchedule`);
        if (schedSel) {
          schedSel.innerHTML = '<option value="">Todos los horarios</option>' + 
            schedules.map(s => `<option value="${s.id}">${s.name}</option>`).join('');
        }
      });

      // 4. Cargar Empleados para buscador dinámico
      const emps = await API.get('/api/employees?limit=5000', true) || [];
      this.filterOptionsData = emps.map(e => {
        const fullName = `${e.first_name} ${e.last_name} ${e.employee_code}`;
        const searchable = fullName.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
        return {
          id: e.id,
          text: `${e.first_name} ${e.last_name} (${e.employee_code})`,
          searchable,
          department_id: e.department_id,
          position_id: e.position_id,
          schedule_id: e.schedule_id
        };
      });

      ['an', 'rec'].forEach(prefix => {
        const input = document.getElementById(`${prefix}FilterEntityInput`);
        const hidden = document.getElementById(`${prefix}FilterEntity`);
        if (input && hidden) {
          hidden.value = '';
          input.value = '';
          input.placeholder = 'Todos los empleados';
        }
        this.renderSearchableSelectItems(this.filterOptionsData, prefix);
      });

    } catch(e) {
      console.error('Error al cargar opciones de filtro de entidad', e);
      Toast.show('Error al cargar opciones de filtro', 'error');
    }
  },

  getFilteredEmployees(prefix) {
    const deptId = document.getElementById(`${prefix}FilterDepartment`)?.value;
    const posId = document.getElementById(`${prefix}FilterPosition`)?.value;
    const schedId = document.getElementById(`${prefix}FilterSchedule`)?.value;
    
    let list = this.filterOptionsData;
    if (deptId) list = list.filter(e => e.department_id == deptId);
    if (posId) list = list.filter(e => e.position_id == posId);
    if (schedId) list = list.filter(e => e.schedule_id == schedId);
    return list;
  },

  onDropdownFilterChange(prefix) {
    const hiddenVal = document.getElementById(`${prefix}FilterEntity`)?.value;
    if (hiddenVal) {
      const currentObj = this.filterOptionsData.find(x => x.id == hiddenVal);
      if (currentObj) {
        const deptId = document.getElementById(`${prefix}FilterDepartment`)?.value;
        const posId = document.getElementById(`${prefix}FilterPosition`)?.value;
        const schedId = document.getElementById(`${prefix}FilterSchedule`)?.value;
        
        let isValid = true;
        if (deptId && currentObj.department_id != deptId) isValid = false;
        if (posId && currentObj.position_id != posId) isValid = false;
        if (schedId && currentObj.schedule_id != schedId) isValid = false;
        
        if (!isValid) {
          document.getElementById(`${prefix}FilterEntity`).value = '';
          document.getElementById(`${prefix}FilterEntityInput`).value = '';
          document.getElementById(`${prefix}FilterEntityInput`).placeholder = 'Todos los empleados';
        }
      }
    }
    
    this.onFilterChange(prefix);
  },

  renderSearchableSelectItems(items, prefix) {
    const dropdown = document.querySelector(`.${prefix}-dropdown`);
    const input = document.getElementById(`${prefix}FilterEntityInput`);
    const hidden = document.getElementById(`${prefix}FilterEntity`);
    if (!dropdown) return;

    dropdown.innerHTML = '';

    const allText = 'Todos los empleados';

    const allDiv = document.createElement('div');
    allDiv.className = 'searchable-select-item popover-item all-option';
    allDiv.textContent = allText;
    allDiv.addEventListener('click', () => {
      input.value = '';
      input.placeholder = allText;
      hidden.value = '';
      dropdown.style.display = 'none';
      ReportsPage.onFilterChange(prefix);
    });
    dropdown.appendChild(allDiv);

    items.forEach(item => {
      const div = document.createElement('div');
      div.className = 'searchable-select-item popover-item';
      div.textContent = item.text;
      div.addEventListener('click', () => {
        input.value = item.text;
        hidden.value = item.id;
        dropdown.style.display = 'none';
        ReportsPage.onFilterChange(prefix);
      });
      dropdown.appendChild(div);
    });
  },

  async loadComparativeAnalytics() {
    return ReportsAnalytics.loadComparativeAnalytics();
  },

  getDates(inputId) {
    const el = document.getElementById(inputId);
    const range = el ? el.value : '';
    const res = { date_from: '', date_to: '' };
    if (range) {
      const dates = range.split(range.includes(' a ') ? ' a ' : ' to ');
      if (dates.length > 0 && dates[0]) res.date_from = dates[0].trim();
      if (dates.length > 1 && dates[1]) res.date_to = dates[1].trim();
      else res.date_to = res.date_from;
    }
    return res;
  },

  async onFilterChange(prefix) {
    if (prefix === 'an') {
      const filterVal = document.getElementById('anFilterEntity')?.value || '';
      const dashboard = document.getElementById('repAnalyticsDashboard');
      const compTable = document.getElementById('repAnalyticsTableContainer');

      if (filterVal === '') {
        if (dashboard) dashboard.style.display = 'block';
        if (compTable) compTable.style.display = 'block';
        await Promise.all([
          ReportsAnalytics.loadAnalytics(),
          ReportsAnalytics.loadComparativeAnalytics()
        ]);
      } else {
        if (dashboard) dashboard.style.display = 'block';
        if (compTable) compTable.style.display = 'none';
        await ReportsAnalytics.loadAnalytics();
      }
    } else if (prefix === 'rec') {
      await ReportsTable.loadReportTable(1);
    }
  },

  async onGranularityChange() {
    await ReportsTable.loadReportTable(1);
  },

  clearAllFilters(prefix) {
    document.getElementById(`${prefix}FilterEntity`).value = '';
    const input = document.getElementById(`${prefix}FilterEntityInput`);
    if (input) {
      input.value = '';
      input.placeholder = 'Todos los empleados';
    }
    document.getElementById(`${prefix}FilterDepartment`).value = '';
    document.getElementById(`${prefix}FilterPosition`).value = '';
    document.getElementById(`${prefix}FilterSchedule`).value = '';
    
    if (prefix === 'rec') {
      document.getElementById('recGranularity').value = 'daily';
    }
    
    const thirtyDaysAgo = UI.daysAgo(29);
    const todayStr = UI.isoDate();
    const fp = document.getElementById(`${prefix}DateRange`)?._flatpickr;
    if (fp) {
      fp.setDate([thirtyDaysAgo, todayStr]);
      document.getElementById(`${prefix}DatePresets`).value = 'last30';
    }
    
    this.onFilterChange(prefix);
  },

  toggleExportMenu(event) {
    ReportsExport.toggleExportMenu(event);
  },

  closeExportMenu() {
    ReportsExport.closeExportMenu();
  },

  switchReportTab(tabName) {
    const btnAnalytics = document.getElementById('repTabBtnAnalytics');
    const btnRecords = document.getElementById('repTabBtnRecords');
    const contentAnalytics = document.getElementById('repTabContentAnalytics');
    const contentRecords = document.getElementById('repTabContentRecords');
    
    const isAnalyticsActive = btnAnalytics?.classList.contains('active');
    const isRecordsActive = btnRecords?.classList.contains('active');
    
    if (tabName === 'analytics') {
      if (isAnalyticsActive && this.loadedTabs.analytics) return;
      btnAnalytics?.classList.add('active');
      btnRecords?.classList.remove('active');
      if (contentAnalytics) contentAnalytics.style.display = 'block';
      if (contentRecords) contentRecords.style.display = 'none';
      if (window.location.hash.startsWith('#reports')) {
        window.location.hash = 'reports/analytics';
      }
      if (!this.loadedTabs.analytics) {
        this.loadedTabs.analytics = true;
        this.onFilterChange('an');
      }
    } else {
      if (isRecordsActive && this.loadedTabs.records) return;
      btnAnalytics?.classList.remove('active');
      btnRecords?.classList.add('active');
      if (contentAnalytics) contentAnalytics.style.display = 'none';
      if (contentRecords) contentRecords.style.display = 'block';
      if (window.location.hash.startsWith('#reports')) {
        window.location.hash = 'reports/records';
      }
      if (!this.loadedTabs.records) {
        this.loadedTabs.records = true;
        ReportsTable.loadReportTable(1);
      }
    }
  },

  async loadAnalytics() {
    return ReportsAnalytics.loadAnalytics();
  },

  async loadReportTable(page = 1) {
    return ReportsTable.loadReportTable(page);
  },

  exportReport(format) {
    ReportsExport.exportReport(format);
  },

  exportConsolidated() {
    ReportsExport.exportConsolidated();
  },

  async showMetricDetails(type) {
    return ReportsAnalytics.showMetricDetails(type);
  },

  applyDatePreset(prefix, val) {
    const fp = document.getElementById(`${prefix}DateRange`)?._flatpickr;
    if (!fp) return;
    
    const today = new Date();
    let start, end;
    
    switch (val) {
      case 'today':
        start = end = today;
        break;
      case 'yesterday':
        start = end = new Date(today.getTime() - 24 * 60 * 60 * 1000);
        break;
      case 'last7':
        start = new Date(today.getTime() - 6 * 24 * 60 * 60 * 1000);
        end = today;
        break;
      case 'last30':
        start = new Date(today.getTime() - 29 * 24 * 60 * 60 * 1000);
        end = today;
        break;
      case 'thisMonth':
        start = new Date(today.getFullYear(), today.getMonth(), 1);
        end = today;
        break;
      case 'lastMonth':
        start = new Date(today.getFullYear(), today.getMonth() - 1, 1);
        end = new Date(today.getFullYear(), today.getMonth(), 0);
        break;
      default:
        return; // Manual input
    }
    
    fp.setDate([start, end]);
    this.onFilterChange(prefix);
  }
};

