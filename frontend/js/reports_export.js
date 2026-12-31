/* reports_export.js — Reports Export sub-module (Excel, PDF Async, Consolidated, Column Selection) */

const ReportsExport = {
  toggleExportMenu(event) {
    event.stopPropagation();
    const menu = document.getElementById('repExportMenu');
    if (menu) {
      menu.style.display = menu.style.display === 'none' ? 'block' : 'none';
    }
  },

  closeExportMenu() {
    const menu = document.getElementById('repExportMenu');
    if (menu) {
      menu.style.display = 'none';
    }
  },

  openColumnSelector(title, onConfirm, pdf = false) {
    // En el PDF, el nombre, el código y el área van siempre en el encabezado de cada persona
    const columns = pdf ? { period: 'Fecha', schedule: 'Turno', punches: 'Marcaciones', hours: 'Horas', status: 'Estado' } : { period: 'Fecha', employee_code: 'Código', employee_name: 'Nombre', department: 'Departamento', schedule: 'Horario', punches: 'Marcaciones', status: 'Estado' };
    const html = `
      <p class="cell-muted" style="margin-bottom:12px">Elige las columnas que quieres incluir.</p>
      <div class="check-grid">
        ${Object.entries(columns).map(([key, label]) => `<label><input type="checkbox" id="col_${key}" checked /> ${label}</label>`).join('')}
      </div>
    `;
    const footer = `
      <button class="btn btn-secondary" onclick="Modal.close()">Cancelar</button>
      <button class="btn btn-primary" id="btnConfirmExport">Generar</button>
    `;

    Modal.open(title, html, footer);

    document.getElementById('btnConfirmExport').addEventListener('click', () => {
      const selected = Object.keys(columns).filter(key => document.getElementById('col_' + key)?.checked);

      if (selected.length === 0) {
        Toast.show('Debes seleccionar al menos una columna', 'warning');
        return;
      }

      Modal.close();
      onConfirm(selected.join(','));
    });
  },

  getExportFilename(extension, prefix = 'Reporte') {
    const filterInput = document.getElementById('recFilterEntityInput');
    let namePart = 'Todos';
    if (filterInput && filterInput.value.trim() && !filterInput.value.includes('Todos')) {
      let rawName = filterInput.value.split('(')[0].trim();
      namePart = rawName.replace(/[^a-zA-Z0-9áéíóúÁÉÍÓÚñÑ\s-]/g, '').trim().replace(/\s+/g, '_');
    }
    const { date_from, date_to } = ReportsPage.getDates('recDateRange');
    let datePart = '';
    if (date_from && date_to) {
      datePart = `_${date_from}_a_${date_to}`;
    } else if (date_from) {
      datePart = `_desde_${date_from}`;
    } else {
      datePart = `_${UI.isoDate()}`;
    }
    return `${prefix}_${namePart}${datePart}.${extension}`;
  },

  exportReport(format) {
    let title = 'Exportar PDF';
    if (format === 'excel') title = 'Exportar Excel';
    if (format === 'csv') title = 'Exportar CSV';
    
    this.openColumnSelector(title, (columns) => {
      this.executeExportReport(format, columns);
    }, format === 'pdf');
  },

  exportConsolidated() {
    this.openColumnSelector('Exportar consolidado diario', (columns) => {
      this.executeExportConsolidated(columns);
    });
  },

  executeExportReport(format, columns) {
    const token = API.token();
    const filterVal = document.getElementById('recFilterEntity')?.value || '';
    const repGranularity = document.getElementById('recGranularity').value;
    const { date_from, date_to } = ReportsPage.getDates('recDateRange');
    
    const params = new URLSearchParams({
      granularity: repGranularity,
      export: format
    });

    if (date_from) params.set('date_from', date_from);
    if (date_to) params.set('date_to', date_to);
    if (columns) params.set('columns', columns);

    if (filterVal) params.set('employee_id', filterVal);
    
    const deptId = document.getElementById('recFilterDepartment')?.value;
    const posId = document.getElementById('recFilterPosition')?.value;
    const schedId = document.getElementById('recFilterSchedule')?.value;
    if (deptId) params.set('department_id', deptId);
    if (posId) params.set('position_id', posId);
    if (schedId) params.set('schedule_id', schedId);

    if (format === 'excel' || format === 'csv') {
      const isCsv = format === 'csv';
      const toastMsg = isCsv ? 'Generando reporte CSV...' : 'Generando reporte de Excel...';
      const successMsg = isCsv ? 'Reporte CSV descargado con éxito' : 'Reporte de Excel descargado con éxito';
      const errorMsg = isCsv ? 'Error al generar reporte CSV' : 'Error al generar reporte de Excel';
      const ext = isCsv ? 'csv' : 'xlsx';

      Toast.show(toastMsg, 'info');
      fetch(`/api/reports/report?${params}`, { headers: { Authorization: `Bearer ${token}` } })
        .then(r => {
          if (!r.ok) throw new Error();
          return r.blob();
        })
        .then(blob => {
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = this.getExportFilename(ext, 'Reporte');
          a.click();
          Toast.show(successMsg, 'success');
        })
        .catch(() => Toast.show(errorMsg, 'error'));
      return;
    }

    // PDF Asíncrono
    Toast.show('Iniciando generación de PDF...', 'info');
    params.delete('export');

    fetch(`/api/reports/report/async?${params}`, { headers: { Authorization: `Bearer ${token}` } })
      .then(r => {
        if (!r.ok) throw new Error('Error al iniciar generación de reporte');
        return r.json();
      })
      .then(data => {
        const taskId = data.task_id;
        
        Modal.open(
          'Generando PDF',
          `
          <p>Puede tardar unos segundos. No cierres esta ventana.</p>
          <div class="progress" style="margin:18px 0 8px"><div id="reportProgressBar"></div></div>
          <div id="reportProgressPercent" class="cell-strong">0%</div>
          `,
          '<button class="btn btn-secondary" id="cancelReportBtn">Cancelar</button>'
        );

        const closeBtn = document.getElementById('modalClose');
        if (closeBtn) closeBtn.style.display = 'none';

        let isPolling = true;
        const pollInterval = setInterval(() => {
          if (!isPolling) return;

          fetch(`/api/reports/report/status/${taskId}`, { headers: { Authorization: `Bearer ${token}` } })
            .then(r => r.json())
            .then(statusData => {
              if (statusData.status === 'processing') {
                const progress = statusData.progress || 0;
                const bar = document.getElementById('reportProgressBar');
                const pct = document.getElementById('reportProgressPercent');
                if (bar) bar.style.width = `${progress}%`;
                if (pct) pct.textContent = `${progress}%`;
              } else if (statusData.status === 'completed') {
                isPolling = false;
                clearInterval(pollInterval);
                
                const bar = document.getElementById('reportProgressBar');
                const pct = document.getElementById('reportProgressPercent');
                if (bar) bar.style.width = '100%';
                if (pct) pct.textContent = '100% - Descargando...';

                setTimeout(() => {
                  fetch(`/api/reports/report/download/${taskId}`, { headers: { Authorization: `Bearer ${token}` } })
                    .then(res => {
                      if (!res.ok) throw new Error();
                      return res.blob();
                    })
                    .then(blob => {
                      const url = URL.createObjectURL(blob);
                      const a = document.createElement('a');
                      a.href = url;
                      a.download = this.getExportFilename('pdf', 'Reporte');
                      a.click();
                      
                      if (closeBtn) closeBtn.style.display = 'block';
                      Modal.close();
                      Toast.show('Reporte PDF descargado con éxito', 'success');
                    })
                    .catch(() => {
                      if (closeBtn) closeBtn.style.display = 'block';
                      Modal.close();
                      Toast.show('Error al descargar el archivo PDF', 'error');
                    });
                }, 500);

              } else if (statusData.status === 'failed' || statusData.status === 'not_found') {
                isPolling = false;
                clearInterval(pollInterval);
                if (closeBtn) closeBtn.style.display = 'block';
                Modal.close();
                Toast.show(`Falla al generar reporte: ${statusData.error || 'Desconocido'}`, 'error');
              }
            })
            .catch(() => {
              isPolling = false;
              clearInterval(pollInterval);
              if (closeBtn) closeBtn.style.display = 'block';
              Modal.close();
              Toast.show('Error de conexión al verificar estado del reporte', 'error');
            });
        }, 1500);

        const handleCancel = () => {
          isPolling = false;
          clearInterval(pollInterval);
          if (closeBtn) closeBtn.style.display = 'block';
          Modal.close();
          Toast.show('Generación de reporte cancelada', 'warning');
        };

        const cancelBtn = document.getElementById('cancelReportBtn');
        if (cancelBtn) {
          cancelBtn.addEventListener('click', handleCancel);
        }
      })
      .catch(err => {
        Toast.show(err.message || 'Error al solicitar reporte PDF', 'error');
      });
  },

  executeExportConsolidated(columns) {
    const token = API.token();
    const filterVal = document.getElementById('recFilterEntity')?.value || '';
    const { date_from, date_to } = ReportsPage.getDates('recDateRange');
    const params = new URLSearchParams();
    if (date_from) params.set('date_from', date_from);
    if (date_to) params.set('date_to', date_to);
    if (columns) params.set('columns', columns);

    if (filterVal) params.set('employee_id', filterVal);

    const deptId = document.getElementById('recFilterDepartment')?.value;
    const posId = document.getElementById('recFilterPosition')?.value;
    const schedId = document.getElementById('recFilterSchedule')?.value;
    if (deptId) params.set('department_id', deptId);
    if (posId) params.set('position_id', posId);
    if (schedId) params.set('schedule_id', schedId);

    Toast.show('Generando consolidado diario...', 'info');

    fetch(`/api/reports/consolidated?${params}`, { headers: { Authorization: `Bearer ${token}` } })
      .then(r => {
        if (!r.ok) throw new Error();
        return r.blob();
      })
      .then(blob => {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = this.getExportFilename('xlsx', 'Consolidado'); a.click();
        Toast.show('Reporte Consolidado descargado con éxito', 'success');
      })
      .catch(() => Toast.show('Error al generar Excel Consolidado', 'error'));
  }
};
