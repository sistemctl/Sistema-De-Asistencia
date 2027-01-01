/* system_settings.js — Reglas de asistencia */

const SystemSettingsPage = {
  settings: {},

  /* id del control → [campo del API, valor si falta]. El tipo del valor indica cómo se lee */
  fields: {
    sysRequireCheckin: ['require_checkin', true],
    sysRequireCheckout: ['require_checkout', true],
    sysNoCheckinEnable: ['no_checkin_enable', true],
    sysNoCheckinStatus: ['no_checkin_status', 'Absent'],
    sysMarkLateEnable: ['mark_late_enable', true],
    sysMarkLateLimit: ['mark_late_limit_minutes', 0],
    sysToleranceEnable: ['tolerance_enable', true],
    sysEntryTolerance: ['entry_tolerance_minutes', 10],
    sysExitTolerance: ['exit_tolerance_minutes', 10],
    sysFlexibleShiftEnable: ['flexible_shift_enable', true],
    sysFlexibleShiftEnd: ['flexible_shift_end', '18:00:00'],
    sysNightStart: ['night_start', '19:00'],
    sysNightEnd: ['night_end', '06:00'],
    sysWeeklyHours: ['weekly_hours', 42],
    // Se guardan, pero el cálculo de asistencia todavía no los usa
    sysMarkAbsentIfLateEnable: ['mark_absent_if_late_enable', false],
    sysMarkAbsentIfLateLimit: ['mark_absent_if_late_limit_minutes', 60],
    sysMarkEarlyDepartureEnable: ['mark_early_departure_enable', true],
    sysMarkEarlyDepartureLimit: ['mark_early_departure_limit_minutes', 0],
    sysMarkAbsentIfEarlyCheckoutEnable: ['mark_absent_if_early_checkout_enable', false],
    sysMarkAbsentIfEarlyCheckoutLimit: ['mark_absent_if_early_checkout_limit_minutes', 60],
    sysNoCheckoutEnable: ['no_checkout_enable', true],
    sysNoCheckoutStatus: ['no_checkout_status', 'Absent'],
    sysFlexibleShiftStart: ['flexible_shift_start', '09:00:00'],
    sysTimeFormat: ['time_format', '24h'],
  },

  async render() {
    const row = UI.settingRow, group = UI.settingGroup;
    const minutes = (id, label, max = 600) => UI.unitInput(id, label, 'min', `min="0" max="${max}"`);
    const time = (id, label) => `<input type="time" class="form-control" id="${id}" aria-label="${label}">`;
    const status = (id, label) => `
      <select class="form-control" id="${id}" aria-label="${label}">
        <option value="Absent">Ausente</option><option value="Present">Presente</option><option value="Normal">Normal</option>
      </select>`;
    const days = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo'];

    document.getElementById('tabContent').innerHTML = `
      <form class="rules" id="rulesForm">
        ${group('Marcaciones', '', [
          row('Exigir marcación de entrada', 'Si se desactiva, un día sin marcaciones se registra como asistido.', '', 'sysRequireCheckin'),
          row('Exigir marcación de salida', 'Si falta la salida, el día queda señalado con marcaciones incompletas.', '', 'sysRequireCheckout'),
          row('Día sin ninguna marcación', 'Estado que se asigna cuando la entrada es obligatoria.', status('sysNoCheckinStatus', 'Contar el día sin marcaciones como'), 'sysNoCheckinEnable'),
        ])}
        ${group('Tardanzas', 'Los horarios de jornada partida pueden tener además su propia tolerancia, que se configura en cada horario.', [
          row('Tardanza en reportes', 'Se registra tardanza al superar estos minutos después de la hora de entrada.', minutes('sysMarkLateLimit', 'Minutos para contar tardanza'), 'sysMarkLateEnable'),
          row('Minutos de gracia en tiempo real', 'Se aplican al recibir cada marcación y en las notificaciones de tardanza. No modifican los reportes.', '', 'sysToleranceEnable'),
          row('Gracia en la entrada', '', minutes('sysEntryTolerance', 'Minutos de gracia en la entrada', 120)),
          row('Gracia en la salida', '', minutes('sysExitTolerance', 'Minutos de gracia en la salida', 120)),
        ])}
        ${group('Horario flexible', '', [
          row('Reconocer por el nombre', 'Un horario con «flex» en su nombre se trata como flexible: la primera marcación es la entrada y la última, la salida.', '', 'sysFlexibleShiftEnable'),
          row('Hora máxima de entrada', 'Solo para marcaciones manuales en esos horarios: después de esta hora se registran con tardanza.', time('sysFlexibleShiftEnd', 'Hora máxima de entrada')),
        ])}
        ${group('Resumen para nómina', 'Reparten las horas en Reportes → Nómina. No cambian las horas trabajadas. Confírmalos con quien liquida la nómina.', [
          row('Inicio de la noche', '', time('sysNightStart', 'Inicio de la noche')),
          row('Fin de la noche', '', time('sysNightEnd', 'Fin de la noche')),
          row('Máximo de horas por semana', 'El resumen muestra como información las horas que lo superan, de lunes a domingo.', UI.unitInput('sysWeeklyHours', 'Máximo de horas por semana', 'h', 'min="1" max="84"')),
        ])}
        ${group('Días laborables', 'Se usan en el reporte PDF de los empleados que no tienen horario asignado. En los demás se usan los días de su horario.', [
          `<div class="check-grid">${days.map((d, i) => `<label><input type="checkbox" class="sys-workday-check" value="${i + 1}"> ${d}</label>`).join('')}</div>`,
        ])}
        <details class="card rule-group">
          <summary>Opciones que todavía no se aplican <span class="badge badge-gray">Sin efecto</span></summary>
          <p>El sistema guarda estos valores, pero el cálculo de asistencia aún no los usa. Cambiarlos no modifica los reportes.</p>
          ${row('Ausente por tardanza excesiva', '', minutes('sysMarkAbsentIfLateLimit', 'Minutos de retraso'), 'sysMarkAbsentIfLateEnable')}
          ${row('Margen de salida anticipada', '', minutes('sysMarkEarlyDepartureLimit', 'Minutos de anticipación'), 'sysMarkEarlyDepartureEnable')}
          ${row('Ausente por salida anticipada', '', minutes('sysMarkAbsentIfEarlyCheckoutLimit', 'Minutos de anticipación'), 'sysMarkAbsentIfEarlyCheckoutEnable')}
          ${row('Día sin marcación de salida', '', status('sysNoCheckoutStatus', 'Contar el día sin salida como'), 'sysNoCheckoutEnable')}
          ${row('Hora inicial del horario flexible', '', time('sysFlexibleShiftStart', 'Hora inicial'))}
          ${row('Formato de hora', '', '<select class="form-control" id="sysTimeFormat" aria-label="Formato de hora"><option value="24h">24 horas (17:30)</option><option value="12h">12 horas (5:30 p. m.)</option></select>')}
        </details>
        <div class="rules-save"><button type="submit" class="btn btn-primary" id="btnSaveSystemSettings" disabled>Guardar reglas</button></div>
      </form>`;

    document.getElementById('rulesForm').addEventListener('submit', e => { e.preventDefault(); this.saveSettings(); });
    await this.loadSettings();
  },

  async loadSettings() {
    try {
      this.settings = await API.get('/api/settings');
      for (const [id, [field, fallback]] of Object.entries(this.fields)) {
        const el = document.getElementById(id);
        if (!el) return; // se cambió de pantalla mientras cargaba
        const value = this.settings[field] ?? fallback;
        if (el.type === 'checkbox') el.checked = value;
        else el.value = value;
      }
      const workDays = (this.settings.work_days || '1,2,3,4,5').split(',');
      document.querySelectorAll('.sys-workday-check').forEach(c => { c.checked = workDays.includes(c.value); });
      document.getElementById('btnSaveSystemSettings').disabled = false;
    } catch (e) {
      console.error(e);
      Toast.show('No se pudieron cargar las reglas', 'error');
    }
  },

  async saveSettings() {
    const data = { work_days: [...document.querySelectorAll('.sys-workday-check:checked')].map(c => c.value).join(',') };
    for (const [id, [field, fallback]] of Object.entries(this.fields)) {
      const el = document.getElementById(id);
      if (el.type === 'checkbox') data[field] = el.checked;
      else if (el.type === 'number') data[field] = el.value === '' ? fallback : parseInt(el.value, 10);
      else data[field] = el.value || fallback;
    }
    if (!data.work_days) { Toast.show('Elige al menos un día laborable', 'warning'); return; }

    const button = document.getElementById('btnSaveSystemSettings');
    button.classList.add('btn-loading');
    try {
      // PATCH cambia solo estas reglas. PUT devolvía a su valor inicial todo lo que no se enviaba (correo, respaldos, limpieza)
      await API.patch('/api/settings', data);
      Object.assign(this.settings, data);
      Toast.show('Reglas guardadas', 'success');
    } catch (e) {
      console.error(e);
      Toast.show(e.message, 'error');
    } finally {
      button.classList.remove('btn-loading');
    }
  },
};
