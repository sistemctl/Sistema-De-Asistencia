/* legal.js — Aviso de privacidad, «Acerca de» e información legal. Se descarga al usarlo; el aviso también lo usa privacy.html, sin las demás pantallas */

const Legal = {
  esc: t => String(t ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`),

  /* Correo o teléfono, como enlace */
  contact(text) {
    const safe = this.esc(text), phone = String(text ?? '').replace(/[\s().-]/g, '');
    if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(text)) return `<a href="mailto:${safe}">${safe}</a>`;
    return /^\+?\d{7,15}$/.test(phone) ? `<a href="tel:${phone}">${safe}</a>` : safe;
  },

  /* Lo mínimo que pide el artículo 15 del Decreto 1377 de 2013, con los datos que maneja el sistema */
  notice(d) {
    const e = this.esc, contact = this.contact(d.privacy_contact), day = d.since && new Date(`${d.since}T12:00`).toLocaleDateString('es-CO', { day: 'numeric', month: 'long', year: 'numeric' });
    return `
      <h2>Responsable de los datos</h2>
      <p><strong>${e(d.legal_name)}</strong>${d.tax_id ? `, NIT ${e(d.tax_id)}` : ''}</p>
      <p>Contacto: ${contact}</p>
      <h2>Qué datos se usan</h2>
      <ul>
        <li>Identificación y datos laborales: nombre, código, departamento, cargo y horario.</li>
        <li>Asistencia: marcaciones, accesos por las puertas, novedades y justificaciones.</li>
        <li><strong>Datos sensibles:</strong> rostro y huella, que se usan para reconocerte en las terminales, y los de salud que aparezcan en incapacidades o comprobantes.</li>
      </ul>
      <h2>Para qué</h2>
      <p>Se recolectan, guardan y consultan para registrar y verificar la jornada, controlar el ingreso por las puertas, programar turnos, liquidar las horas trabajadas, tramitar novedades y cuidar la seguridad del sistema.</p>
      <h2>Los datos sensibles son voluntarios</h2>
      <p>No estás obligado a autorizar el uso de tu rostro, tu huella ni tus datos de salud. Se usan solo con tu autorización previa y expresa.</p>
      <h2>Tus derechos</h2>
      <ul>
        <li>Conocer, actualizar y rectificar tus datos, y consultarlos gratis.</li>
        <li>Pedir prueba de la autorización que diste y saber qué uso se ha dado a tus datos.</li>
        <li>Revocar la autorización o pedir que se supriman, si no hay un deber legal o contractual de conservarlos.</li>
        <li>Presentar quejas ante la Superintendencia de Industria y Comercio.</li>
      </ul>
      <p>Para ejercerlos, escribe o llama a ${contact}.</p>
      <h2>Política de tratamiento de datos</h2>
      <p>${d.privacy_policy_url ? `Puedes leerla en <a href="${e(d.privacy_policy_url)}" target="_blank" rel="noopener noreferrer">${e(d.privacy_policy_url)}</a>.` : `Puedes pedirla a ${contact}.`} Los cambios importantes se informarán por este mismo medio.</p>
      ${day ? `<p class="notice-date">Vigente desde el ${day}.</p>` : ''}`;
  },

  async about() {
    try {
      const d = await API.get('/api/settings/about'), day = new Date(`${d.date}T12:00`).toLocaleDateString('es-CO', { day: 'numeric', month: 'long', year: 'numeric' });
      const row = (name, value) => value ? `<div><dt>${name}</dt><dd>${value}</dd></div>` : '';
      Modal.open('Acerca de', `
        <div class="about-head"><strong>${UI.esc(d.name)}</strong><span>Control de asistencia y turnos</span></div>
        <dl class="about-list">${row('Versión', `${UI.esc(d.version)}, del ${day}`)}${row('En uso por', UI.esc(d.company_name))}${row('Soporte', d.support_contact && this.contact(d.support_contact))}${row('Privacidad', d.has_privacy && '<a href="/privacidad" target="_blank">Aviso de privacidad</a>')}</dl>
        <details class="perm-box"><summary><span>Componentes de otros autores</span><span class="perm-state">${d.components.length}</span></summary>
          <ul class="about-parts">${d.components.map(c => `<li><span>${UI.esc(c.name)} ${UI.esc(c.version)}</span><span>${UI.esc(c.license)}</span></li>`).join('')}</ul></details>
        <p class="field-hint">${UI.esc(d.copyright)}</p>`, '<button class="btn btn-secondary" onclick="Modal.close()">Cerrar</button>');
    } catch (e) { Toast.show(UI.esc(e.message), 'error'); }
  },

  preview() {
    const data = UI.readFields(this.form.fields);
    Modal.open('Aviso de privacidad', `<div class="privacy-text">${this.notice({ ...data, legal_name: data.legal_name || '[Falta la razón social]', privacy_contact: data.privacy_contact || '[falta el contacto]' })}</div>`,
      '<button class="btn btn-secondary" onclick="Modal.close()">Cerrar</button>');
  },

  form: {
    button: 'Guardar información legal', saved: 'Información legal guardada',
    extraButton: '<button type="button" class="btn btn-secondary" onclick="Legal.preview()">Ver el aviso</button>',
    fields: {
      lgHolder: ['rights_holder', ''], lgSupport: ['support_contact', ''], lgName: ['legal_name', ''], lgTax: ['tax_id', ''],
      lgContact: ['privacy_contact', ''], lgPolicy: ['privacy_policy_url', ''], lgPublished: ['privacy_published', false],
    },
    html() {
      const field = (id, label, hint, max, attrs = '') => `<div class="field"><label for="${id}">${label}</label><input id="${id}" type="text" maxlength="${max}" autocomplete="off" ${attrs}><div class="field-hint">${hint}</div></div>`;
      return `
        ${UI.settingGroup('Derechos y soporte', 'Aparecen al pie del inicio de sesión y en «Acerca de».', [`<div class="form-row">
          ${field('lgHolder', 'Titular de los derechos', 'Empresa o autor dueño del software. Vacío: solo el nombre del sistema.', 150)}
          ${field('lgSupport', 'Contacto de soporte', 'Correo o teléfono. Lo ve cualquiera que abra la página.', 150)}</div>`])}
        ${UI.settingGroup('Privacidad', 'El sistema usa rostro y huella, que la ley protege como datos sensibles. El aviso no reemplaza la autorización firmada por cada empleado.', [`<div class="form-row">
          ${field('lgName', 'Razón social', 'Responsable de los datos. Obligatoria para publicar.', 150)}
          ${field('lgTax', 'NIT', 'Opcional.', 30)}
          ${field('lgContact', 'Contacto para datos personales', 'Correo o teléfono. Obligatorio para publicar.', 150)}
          ${field('lgPolicy', 'Enlace a la política de datos', 'Opcional. Si no hay enlace, el aviso dice que se pida al contacto.', 300, 'inputmode="url" placeholder="https://"')}</div>`,
          UI.settingRow('Publicar el aviso', 'Actívalo cuando la empresa lo haya revisado. Se verá en el inicio de sesión.', '', 'lgPublished')])}`;
    },
    prepare(data) { for (const [name, value] of Object.entries(data)) if (value === '') data[name] = null; },
  },
};
