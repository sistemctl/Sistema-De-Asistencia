/* login_scene.js — Animación del inicio de sesión: los mismos puntos forman el rostro, la huella y la credencial que lee una terminal,
   y cada lectura queda como una marcación en el reloj de 24 horas. Es un ejemplo: no usa datos de ningún empleado. */

const LoginScene = (() => {
  const COUNT = 1300, ZOOM = 1.1, CALM = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const DAY = [
    { time: '07:28', shape: 'face', name: 'Entrada' },
    { time: '12:03', shape: 'finger', name: 'Salida a almuerzo' },
    { time: '13:57', shape: 'card', name: 'Regreso' },
    { time: '18:04', shape: 'face', name: 'Salida' },
  ];
  const MORPH = 1000, SCAN = 1500, HOLD = 1000, REST = 1800; // milisegundos de cada paso

  let seed = 7; // siempre el mismo dibujo
  const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  const share = time => { const [h, m] = time.split(':'); return (h * 60 + +m) / 1440; };
  const ease = t => t < .5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2;
  const clamp = t => Math.max(0, Math.min(1, t));

  /* Cada figura: COUNT puntos [x, y, z, brillo, tamaño] alrededor de 0,0 y de unas 210 unidades de alto */

  // Reparte n puntos a lo largo de varias líneas, según su largo
  function along(lines, n, bright, size) {
    const parts = [];
    for (const line of lines) for (let i = 1; i < line.length; i++) parts.push([line[i - 1], line[i], Math.hypot(...line[i].map((v, k) => v - line[i - 1][k]))]);
    const total = parts.reduce((sum, p) => sum + p[2], 0), points = [];
    let part = 0, before = 0;
    for (let i = 0; i < n; i++) {
      const at = (i + .5) / n * total;
      while (at > before + parts[part][2] && part < parts.length - 1) before += parts[part++][2];
      const [a, b, length] = parts[part], t = (at - before) / length;
      points.push([...a.map((v, k) => v + (b[k] - v) * t), bright, size]);
    }
    return points;
  }

  function curve(points, steps = 10, closed = false) { // pasa suave por todos los puntos
    const out = [], n = points.length, get = i => closed ? points[(i + n) % n] : points[Math.max(0, Math.min(n - 1, i))];
    for (let i = 0; i < (closed ? n : n - 1); i++) for (let s = 0; s < steps; s++) {
      const t = s / steps, [a, b, c, d] = [get(i - 1), get(i), get(i + 1), get(i + 2)];
      out.push(b.map((_, k) => .5 * (2 * b[k] + (c[k] - a[k]) * t + (2 * a[k] - 5 * b[k] + 4 * c[k] - d[k]) * t * t + (3 * b[k] - a[k] - 3 * c[k] + d[k]) * t ** 3)));
    }
    out.push(closed ? points[0] : points[n - 1]);
    return out;
  }

  function face() {
    const depth = (x, y) => 62 * Math.sqrt(Math.max(0, 1 - (x / 78) ** 2 - ((y + 6) / 128) ** 2)) - 24;
    const on = (x, y, more = 0) => [x, y, depth(x, y) + more];
    const both = points => [points, points.map(([x, y, z]) => [-x, y, z])];
    const outline = [[0, -106], [34, -99], [58, -74], [66, -38], [64, 0], [56, 36], [40, 70], [20, 93], [0, 100]].map(p => on(...p));
    const strong = [
      ...both(curve(outline)),
      ...both(curve([on(11, -32, 5), on(26, -40, 6), on(42, -38, 4), on(51, -29, 2)])),                                           // ceja
      ...both(curve([on(14, -14), on(22, -21, 2), on(34, -21, 2), on(44, -12), on(34, -8), on(22, -8)], 8, true)),               // ojo
      ...both(curve([on(5, -22, 8), on(6, 0, 16), on(9, 16, 20), on(16, 24, 9), on(10, 29, 10), on(0, 31, 16)])),                // nariz
      curve([on(-24, 54), on(-10, 48, 5), on(0, 51, 6), on(10, 48, 5), on(24, 54), on(11, 64, 5), on(0, 66, 6), on(-11, 64, 5)], 8, true), // boca
      curve([on(-24, 54), on(-8, 56, 4), on(0, 57, 5), on(8, 56, 4), on(24, 54)]),
      ...both(curve([[66, -22, -22], [76, -24, -32], [77, -4, -36], [69, 16, -30], [63, 14, -22]])),                              // oreja
    ];
    const pupils = [-29, 29].flatMap(x => Array.from({ length: 12 }, (_, i) => [...on(x + 4 * Math.cos(i / 6 * Math.PI), -14.5 + 4 * Math.sin(i / 6 * Math.PI), 3), 1, 1.7]));
    // La malla de la cara: líneas a lo ancho y a lo alto sobre el volumen, más tenues
    const net = [];
    for (let y = -90; y <= 84; y += 14) {
      const half = 66 * Math.sqrt(Math.max(0, 1 - ((y + (y > 0 ? 0 : 4)) / 106) ** 2)) * (y > 20 ? 1 - (y - 20) / 420 : 1);
      net.push(Array.from({ length: 21 }, (_, i) => on(half * (i / 10 - 1) * .96, y)));
    }
    for (let k = -3; k <= 3; k++) net.push(Array.from({ length: 21 }, (_, i) => { const y = -98 + i * 9.6; return on(k * 18 * Math.sqrt(Math.max(0, 1 - (y / 112) ** 2)), y); }));
    return [...along(strong, 640, 1, 1.5), ...pupils, ...along(net, COUNT - 640 - 24, .46, 1.2)];
  }

  function finger() {
    const ridges = [];
    for (let k = 0; k < 11; k++) {
      const r = 5 + k * 7.4, ridge = [], lean = 5;
      // Arco arriba y dos lados que bajan; los de adentro forman el remolino
      for (let a = -Math.PI * (k < 3 ? 1.5 : 1.06); a <= (k < 3 ? .3 : .06) * Math.PI; a += .07) ridge.push([r * Math.cos(a) * .98, r * 1.16 * Math.sin(a) - 12, 0]);
      if (k >= 3) {
        const drop = Math.sqrt(Math.max(0, 1 - (r / 86) ** 2)) * 104;
        const leg = side => Array.from({ length: 14 }, (_, i) => { const t = (i + 1) / 14; return [side * r * (1 - .16 * t * t) + lean * t * t, -6 + drop * t, 0]; });
        ridge.unshift(...leg(-1).reverse());
        ridge.push(...leg(1));
      }
      // Cortes: una huella nunca es una línea entera
      let from = 0;
      while (from < ridge.length - 3) {
        const to = Math.min(ridge.length, from + 9 + Math.floor(random() * 22));
        if (to - from > 2) ridges.push(ridge.slice(from, to));
        from = to + 1;
      }
    }
    for (let k = 0; k < 4; k++) ridges.push(curve([[-17 + k * 3, 24 + k * 15, 0], [0, 15 + k * 15, 0], [19 - k * 3, 26 + k * 15, 0]]));
    return along(ridges, COUNT, .95, 1.75);
  }

  function card() {
    const N = 21, cell = 6, on = [];
    const finder = (r, c) => { const d = Math.max(Math.abs(r - 3), Math.abs(c - 3)); return d !== 2 && d < 4; };
    for (let r = 0; r < N; r++) for (let c = 0; c < N; c++) {
      const top = r < 8, left = c < 8, right = c > N - 9, low = r > N - 9;
      const lit = top && left ? r < 7 && c < 7 && finder(r, c) : top && right ? r < 7 && c > N - 8 && finder(r, c - N + 7) : low && left ? r > N - 8 && c < 7 && finder(r - N + 7, c) : random() < .48;
      if (lit) on.push([(c - 10) * cell, (r - 10) * cell + 22]);
    }
    const plate = (w, h, r) => { // borde de la credencial, con esquinas redondas
      const line = [];
      for (const [x, y, a] of [[w - r, -h + r, -90], [w - r, h - r, 0], [-w + r, h - r, 90], [-w + r, -h + r, 180]]) for (let i = 0; i <= 6; i++) { const t = (a + i * 15) * Math.PI / 180; line.push([x + r * Math.cos(t), y + r * Math.sin(t), 0]); }
      return [...line, line[0]];
    };
    const frame = [...along([plate(82, 108, 12)], 250, .8, 1.4), ...along([[[-15, -90, 0], [15, -90, 0]]], 24, .8, 2.2), ...along([[[-36, -66, 0], [36, -66, 0]]], 40, .5, 1.6)];
    const quarters = on.flatMap(([x, y]) => [[-1.5, -1.5], [1.5, -1.5], [-1.5, 1.5], [1.5, 1.5]].map(([a, b]) => [x + a, y + b, 0, 1, 3.05]));
    const all = [...quarters, ...frame];
    while (all.length < COUNT) all.push(all[all.length % frame.length + quarters.length]);
    return all.slice(-COUNT);
  }

  const check = () => [
    ...along([curve([[-44, 4, 0], [-14, 34, 0]], 6), curve([[-14, 34, 0], [48, -32, 0]], 6)], 620, 1, 3.4).map(([x, y, z, b, s]) => [x + (random() - .5) * 9, y + (random() - .5) * 9, z, b, s]),
    ...along([Array.from({ length: 73 }, (_, i) => [96 * Math.sin(i / 36 * Math.PI), -96 * Math.cos(i / 36 * Math.PI), 0])], COUNT - 620, .9, 1.9)];

  const shapes = { face: face(), finger: finger(), card: card(), check: check() };
  // Se ordenan de arriba abajo y por columnas: al transformarse los puntos viajan poco y no se cruzan en desorden
  for (const key in shapes) shapes[key].sort((a, b) => Math.round(a[1] / 26) - Math.round(b[1] / 26) || a[0] - b[0]);
  const drift = Array.from({ length: COUNT }, () => [random() * 2 * Math.PI, .4 + random() * .6, random() * .3]);

  let canvas, ctx, scale = 1, dial, list, from = shapes.face, to = shapes.face, started = 0, step = 0, done = false, paused = CALM, elapsed = 0, last = 0, recognized = null, ink = '37, 99, 235', mark = '217, 119, 6', faint = 1;

  /* ── Reloj ── */
  const at = (part, radius) => { const a = part * 2 * Math.PI; return [200 + radius * Math.sin(a), 200 - radius * Math.cos(a)].map(n => n.toFixed(1)); };

  function drawDial() { // una raya cada 15 minutos; la medianoche arriba
    dial.innerHTML = Array.from({ length: 96 }, (_, i) => {
      const [x1, y1] = at(i / 96, 196), [x2, y2] = at(i / 96, i % 4 ? 187 : 179);
      return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/>`;
    }).join('')
      + DAY.map(d => { const [x, y] = at(share(d.time), 192); return `<circle cx="${x}" cy="${y}" r="8"/>`; }).join('');
    list.innerHTML = DAY.map(d => `<li><time>${d.time}</time><span>${d.name}</span></li>`).join('');
  }

  // n: marcaciones que ya quedaron. Las rayas entre una entrada y su salida se encienden como horas trabajadas
  function registered(n) {
    const spans = [[0, 1], [2, 3]].filter(([, b]) => n > b).map(([a, b]) => [share(DAY[a].time), share(DAY[b].time)]);
    dial.querySelectorAll('line').forEach((line, i) => {
      const span = spans.find(([a, b]) => i / 96 >= a && i / 96 <= b);
      line.style.transitionDelay = span ? `${Math.round((i / 96 - span[0]) * 3600)}ms` : '0ms';
      line.classList.toggle('on', !!span);
    });
    dial.querySelectorAll('circle').forEach((c, i) => c.classList.toggle('on', i < n));
    list.querySelectorAll('li').forEach((li, i) => { li.classList.toggle('on', i < n); li.classList.toggle('now', i === n - 1); });
  }

  /* ── Puntos ── */
  function draw(clock, morph, beam) {
    const turn = CALM ? .3 : Math.sin(clock / 1900) * .42, move = ease(clamp(morph));
    ctx.setTransform(scale * ZOOM, 0, 0, scale * ZOOM, canvas.width / 2, canvas.height / 2);
    ctx.clearRect(-200, -200, 400, 400);
    const line = beam === null ? null : -122 + 244 * beam, spin = k => k === shapes.face ? turn : k === shapes.check ? 0 : turn * .55;
    const angles = [spin(from), spin(to)].map(a => [Math.sin(a), Math.cos(a)]);
    for (let i = 0; i < COUNT; i++) {
      const a = from[i], b = to[i], [phase, speed, wait] = drift[i], t = from === to ? 1 : ease(clamp((move - wait) / .7));
      const place = (p, [sin, cos]) => { const z = -p[0] * sin + p[2] * cos, near = 430 / (430 - z); return [(p[0] * cos + p[2] * sin) * near, p[1] * near, z]; };
      const [ax, ay] = place(a, angles[0]), [bx, by, bz] = place(b, angles[1]), loose = Math.sin(t * Math.PI) * 26;
      const x = ax + (bx - ax) * t + Math.cos(phase + clock / 700 * speed) * (loose + .35), y = ay + (by - ay) * t + Math.sin(phase + clock / 700 * speed) * (loose + .35);
      const read = line === null ? 1 : y < line ? 1 : 0, heat = line === null ? 0 : clamp(1 - Math.abs(y - line) / 20);
      const bright = (a[3] + (b[3] - a[3]) * t) * (read || .5) * faint * (bz < -40 ? .55 : 1), size = a[4] + (b[4] - a[4]) * t + heat * .9;
      ctx.fillStyle = heat > .05 ? `rgba(${mark},${Math.min(1, bright + heat * .6).toFixed(2)})` : `rgba(${ink},${bright.toFixed(2)})`;
      ctx.fillRect(x - size / 2, y - size / 2, size, size);
    }
    if (line !== null && beam > 0 && beam < 1) {
      const glow = ctx.createLinearGradient(-112, 0, 112, 0), fade = Math.min(1, beam * 8, (1 - beam) * 8);
      [[0, 0], [.2, .9], [.8, .9], [1, 0]].forEach(([stop, alpha]) => glow.addColorStop(stop, `rgba(${mark},${(alpha * fade).toFixed(2)})`));
      ctx.fillStyle = glow;
      ctx.fillRect(-112, line - .8, 224, 1.6);
      const trail = ctx.createLinearGradient(0, line - 42, 0, line);
      trail.addColorStop(0, `rgba(${mark},0)`);
      trail.addColorStop(1, `rgba(${mark},${(.13 * fade).toFixed(2)})`);
      ctx.fillStyle = trail;
      ctx.fillRect(-84, line - 42, 168, 42);
    }
  }

  function frame(now) {
    const passed = Math.min(now - last, 60); // al volver de otra pestaña sigue donde iba
    last = now;
    if (!paused || recognized) elapsed += passed;
    const t = elapsed - started;
    if (recognized) {
      draw(elapsed, t / 520, null);
      if (t > 680) { recognized(); return; }
    } else {
      draw(elapsed, t / MORPH, t < MORPH ? 0 : t < MORPH + SCAN ? (t - MORPH) / SCAN : null);
      if (!done && t >= MORPH + SCAN) { done = true; registered(step + 1); }
      if (t >= MORPH + SCAN + HOLD + (step === DAY.length - 1 ? REST : 0)) {
        step = (step + 1) % DAY.length;
        if (!step) registered(0);
        [from, to, started, done] = [to, shapes[DAY[step].shape], elapsed, false];
      }
    }
    requestAnimationFrame(frame);
  }

  // Los colores salen de la página: cambian con el modo claro u oscuro y con el color de la clínica
  function colors() {
    const style = getComputedStyle(canvas);
    [ink, mark] = ['--ink', '--mark'].map(name => style.getPropertyValue(name).trim());
    faint = document.documentElement.dataset.scheme === 'dark' ? 1 : 1.25; // sobre claro, los puntos tenues se pierden
    if (CALM) draw(0, 1, null);
  }

  function resize() {
    const size = canvas.clientWidth, ratio = Math.min(devicePixelRatio || 1, 2);
    if (!size) return;
    canvas.width = canvas.height = Math.round(size * ratio);
    scale = canvas.width / 400;
    if (CALM) draw(0, 1, null);
  }

  return {
    start() {
      [canvas, dial, list] = ['loginStage', 'loginDial', 'loginDay'].map(id => document.getElementById(id));
      ctx = canvas.getContext('2d');
      drawDial();
      new ResizeObserver(resize).observe(canvas);
      resize();
      colors();
      new MutationObserver(colors).observe(document.documentElement, { attributes: true });
      const button = document.getElementById('loginPause');
      if (CALM) { button.hidden = true; registered(DAY.length); return; } // quien pidió menos movimiento ve la jornada completa, quieta
      registered(0);
      button.addEventListener('click', () => {
        paused = !paused;
        button.setAttribute('aria-label', paused ? 'Reanudar la animación' : 'Pausar la animación');
        button.classList.toggle('paused', paused);
      });
      requestAnimationFrame(now => { last = now; frame(now); });
    },

    // Al entrar: los puntos forman un visto bueno. Nunca demora más de un segundo, aunque la pestaña no se esté dibujando
    recognized() {
      if (CALM || !ctx) return Promise.resolve();
      registered(DAY.length);
      [from, to, started] = [to, shapes.check, elapsed];
      return Promise.race([new Promise(resolve => { recognized = resolve; }), new Promise(resolve => setTimeout(resolve, 1000))]);
    },
  };
})();
