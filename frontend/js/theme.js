/* theme.js — Colores de marca y modo claro/oscuro.
   Se carga en <head> (login y app) para pintar el tema antes del contenido, sin parpadeo. */

function hexToRgb(hex) {
  const m = /^#?([a-f\d]{3}|[a-f\d]{6})$/i.exec(hex || '');
  if (!m) return null;
  const h = m[1].length === 3 ? m[1].replace(/./g, '$&$&') : m[1];
  return [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16)).join(', ');
}

const Theme = {
  _nums: hex => (hexToRgb(hex) || '0, 0, 0').split(', ').map(Number),
  _hex: nums => '#' + nums.map(n => Math.round(n).toString(16).padStart(2, '0')).join(''),

  // Mezcla un color hacia otro (0 = igual, 1 = totalmente el otro)
  mix(hex, target, amount) {
    const t = this._nums(target);
    return this._hex(this._nums(hex).map((n, i) => n + (t[i] - n) * amount));
  },

  luminance(hex) {
    const [r, g, b] = this._nums(hex).map(n => {
      const c = n / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  },

  contrast(a, b) {
    const [x, y] = [this.luminance(a), this.luminance(b)].sort((m, n) => n - m);
    return (x + 0.05) / (y + 0.05);
  },

  // Ajusta el color de marca lo mínimo necesario para que se lea sobre el fondo
  readable(hex, background, towards, min = 5.2) {
    let color = hex;
    for (let i = 1; i <= 20 && this.contrast(color, background) < min; i++) color = this.mix(hex, towards, i * 0.05);
    return color;
  },

  prefersDark() {
    const saved = localStorage.getItem('theme');
    return saved ? saved === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches;
  },

  setDark(dark) {
    localStorage.setItem('theme', dark ? 'dark' : 'light');
    this.apply(this.brand);
  },

  /* brand: { primary, accent, base, surface }. Los fondos claros guardados se ignoran en modo
     oscuro; una paleta con fondo oscuro se muestra oscura en ambos modos. */
  apply(brand) {
    this.brand = brand = brand || {};
    const root = document.documentElement;
    const userDark = this.prefersDark();
    const validBase = hexToRgb(brand.base) ? brand.base : null;
    const validSurface = hexToRgb(brand.surface) ? brand.surface : null;
    const paletteDark = !!validBase && this.luminance(validBase) < 0.18;
    const dark = userDark || paletteDark;

    root.classList.toggle('dark-theme', userDark);
    root.dataset.scheme = dark ? 'dark' : 'light';

    const vars = {};
    const usePalette = paletteDark || !dark;
    const surface = usePalette && validSurface ? validSurface : (dark ? '#181f29' : '#ffffff');
    if (usePalette) {
      if (validBase) vars['--bg-base'] = validBase;
      if (validSurface && validSurface.toLowerCase() !== '#ffffff') {
        const ink = dark ? '#ffffff' : '#17212f';
        vars['--surface-1'] = validSurface;
        vars['--surface-2'] = this.mix(validSurface, ink, 0.04);
        vars['--surface-3'] = this.mix(validSurface, ink, 0.1);
        vars['--border'] = this.mix(validSurface, ink, 0.12);
        vars['--border-light'] = this.mix(validSurface, ink, 0.18);
        vars['--border-strong'] = this.mix(validSurface, ink, 0.28);
      }
    }
    if (hexToRgb(brand.primary)) {
      const accent = this.readable(brand.primary, surface, dark ? '#ffffff' : '#000000', dark ? 5.4 : 4.6);
      vars['--accent'] = accent;
      vars['--accent-rgb'] = hexToRgb(accent);
      vars['--accent-hover'] = this.mix(accent, dark ? '#ffffff' : '#000000', 0.18);
      vars['--on-accent'] = this.contrast(accent, '#ffffff') >= 4.5 ? '#ffffff' : '#10151c';
    }
    if (hexToRgb(brand.accent)) {
      const second = this.readable(brand.accent, surface, dark ? '#ffffff' : '#000000');
      vars['--accent-2'] = second;
      vars['--accent-2-rgb'] = hexToRgb(second);
    }

    ['--bg-base', '--surface-1', '--surface-2', '--surface-3', '--border', '--border-light', '--border-strong',
     '--accent', '--accent-rgb', '--accent-hover', '--on-accent', '--accent-2', '--accent-2-rgb']
      .forEach(name => name in vars ? root.style.setProperty(name, vars[name]) : root.style.removeProperty(name));

    window.dispatchEvent(new Event('themechange')); // los gráficos se redibujan con los colores nuevos
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', surface);
  },

  // Marca recibida del servidor: se guarda para pintar la próxima carga sin parpadeo
  applySettings(s) {
    const brand = { primary: s.primary_color, accent: s.accent_color, base: s.bg_base_color, surface: s.bg_surface_color };
    localStorage.setItem('brand', JSON.stringify(brand));
    this.apply(brand);
  },

  // Favicon circular: el logo recortado o, si no hay, la inicial del sistema
  favicon(logoPath, color, systemName) {
    const link = document.getElementById('favicon');
    if (!link) return;
    if (!logoPath) {
      const initial = (systemName || 'A').charAt(0).toUpperCase();
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><circle cx="16" cy="16" r="16" fill="${color || '#2563eb'}"/><text x="16" y="22" font-family="Arial, sans-serif" font-size="17" font-weight="bold" text-anchor="middle" fill="#fff">${initial}</text></svg>`;
      link.type = 'image/svg+xml';
      link.href = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' }));
      return;
    }
    const img = new Image();
    img.crossOrigin = 'anonymous';
    link.type = 'image/png';
    img.onload = () => {
      const size = 64, canvas = document.createElement('canvas'), ctx = canvas.getContext('2d');
      canvas.width = canvas.height = size;
      ctx.arc(size / 2, size / 2, size / 2, 0, Math.PI * 2);
      ctx.clip();
      const scale = Math.max(size / img.width, size / img.height);
      ctx.drawImage(img, (size - img.width * scale) / 2, (size - img.height * scale) / 2, img.width * scale, img.height * scale);
      link.href = canvas.toDataURL('image/png');
    };
    img.onerror = () => { link.href = logoPath; };
    img.src = logoPath;
  },
};

try { Theme.apply(JSON.parse(localStorage.getItem('brand') || '{}')); } catch (e) { Theme.apply({}); }
