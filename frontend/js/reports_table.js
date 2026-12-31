/* reports_table.js — Records Table sub-module (Detailed Table, Pagination, Row Statuses) */

const titleCase = (str) => {
  if (!str) return '';
  return str.toLowerCase().split(' ').map(word => word.charAt(0).toUpperCase() + word.slice(1)).join(' ');
};

const ReportsTable = {
  reportPage: 1,

  async loadReportTable(page = 1) {
    this.reportPage = page;
    const filterVal = document.getElementById('recFilterEntity')?.value || '';
    const repGranularity = document.getElementById('recGranularity').value;
    const { date_from, date_to } = ReportsPage.getDates('recDateRange');
    
    const params = new URLSearchParams({
      page: this.reportPage,
      page_size: 15,
      granularity: repGranularity
    });

    if (date_from) params.set('date_from', date_from);
    if (date_to) params.set('date_to', date_to);

    if (filterVal) params.set('employee_id', filterVal);
    
    const deptId = document.getElementById('recFilterDepartment')?.value;
    const posId = document.getElementById('recFilterPosition')?.value;
    const schedId = document.getElementById('recFilterSchedule')?.value;
    if (deptId) params.set('department_id', deptId);
    if (posId) params.set('position_id', posId);
    if (schedId) params.set('schedule_id', schedId);

    const tbody = document.getElementById('repTableBody');
    if (!tbody) return;
    
    tbody.innerHTML = UI.skeletonRows(8, 10);

    try {
      const data = await API.get(`/api/reports/report?${params}`);
      const thead = document.getElementById('repTableHead');
      if (!thead) return;
      
      const heads = repGranularity === 'daily'
        ? ['Empleado', 'Código', 'Departamento', 'Fecha', 'Jornada', 'Entrada', 'Sale a almorzar', 'Regresa', 'Salida', 'Estado']
        : ['Empleado', 'Código', 'Departamento', 'Período', 'Jornada', 'Asistió', 'Tardanzas', 'Incompletos', 'Marcaciones'];
      thead.innerHTML = `<tr>${heads.map(h => `<th>${h}</th>`).join('')}</tr>`;

      if (!data?.items?.length) {
        tbody.innerHTML = `<tr><td colspan="10">${UI.empty('Sin registros', 'Prueba con otras fechas u otro empleado.')}</td></tr>`;
        const pag = document.getElementById('repPagination');
        if (pag) pag.innerHTML = '';
        return;
      }

      const badge = (yes, goodWhenYes) => `<span class="badge badge-${yes === goodWhenYes ? 'green' : 'yellow'}">${yes ? 'Sí' : 'No'}</span>`;
      tbody.innerHTML = data.items.map(r => {
        const dept = r.department && !['', '-'].includes(r.department.trim()) ? UI.esc(r.department) : '<span class="cell-muted">Sin departamento</span>';
        const person = `
          <td><div class="cell-person">${UI.avatar(r.employee_name, r.photo_path)}<span>${UI.esc(titleCase(r.employee_name))}</span></div></td>
          <td><code>${UI.esc(r.employee_code)}</code></td>
          <td>${dept}</td>`;
        const day = (value, options) => new Date(value + 'T00:00:00').toLocaleDateString('es', options);

        if (repGranularity === 'daily') {
          const d = UI.day(r, true);
          return `<tr>${person}
            <td class="cell-date">${day(r.date, { day: '2-digit', month: 'short', year: 'numeric' })}</td>
            <td>${UI.scheduleBadge(r.schedule_type)}</td>
            <td>${d.entry}</td><td>${d.lunchOut}</td><td>${d.lunchIn}</td><td>${d.exit}</td>
            <td>${d.status}</td>
          </tr>`;
        }
        return `<tr>${person}
          <td class="cell-date">${day(r.period_start, { day: '2-digit', month: '2-digit' })} a ${day(r.period_end, { day: '2-digit', month: '2-digit', year: 'numeric' })}</td>
          <td>${UI.scheduleBadge(r.schedule_type)}</td>
          <td>${badge(!!r.is_present, true)}</td><td>${badge(!!r.is_late, false)}</td><td>${badge(!!r.missing_punches, false)}</td>
          <td>${r.total_raw_events}</td>
        </tr>`;
      }).join('');

      const pag = document.getElementById('repPagination');
      if (pag) pag.innerHTML = UI.pagination(data, 'ReportsTable.loadReportTable');

    } catch (e) {
      console.error(e);
      Toast.show('Error al refrescar tabla de reportes', 'error');
    }
  }
};
