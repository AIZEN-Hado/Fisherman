// The red and white koi in the hero. It is drawn on the CPU with a plain 2D canvas,
// scrolls with the page like any other element, and stops when it is out of view.
(() => {
  const canvas = document.getElementById('koi');
  const pen = canvas?.getContext('2d', { alpha: false });
  if (!pen) return;
  const hero = canvas.parentElement;
  const place = hero.querySelector('.big-fish');
  const small = innerWidth < 620;
  const FULL = small ? 1300 : 3000;
  const DUST = small ? 60 : 190;
  // Far to near, white then red.
  const INKS = ['#6e6966', '#c4bfbb', '#fffaf5', '#7d0f1a', '#d31a2b', '#ff2b3d'];
  const WIDTHS = [1.1, 1.7, 2.5];

  let seed = 11;
  const random = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  const height = (t) => .33 * Math.sin(Math.PI * t ** .6) ** .8 + .032;

  // A fish facing left. Points are evenly spaced, not random.
  const X = new Float32Array(FULL), Y = new Float32Array(FULL), Z = new Float32Array(FULL), T = new Float32Array(FULL);
  const FX = new Float32Array(FULL), FY = new Float32Array(FULL), red = new Uint8Array(FULL), fin = new Uint8Array(FULL);
  const ox = new Float32Array(FULL), oy = new Float32Array(FULL), vx = new Float32Array(FULL), vy = new Float32Array(FULL);
  const drawn = {};
  for (let i = 0; i < FULL; i++) {
    const r = random();
    const part = r < .60 ? 'body' : r < .80 ? 'tail' : r < .91 ? 'back' : r < .95 ? 'belly' : 'side';
    const n = drawn[part] = (drawn[part] || 0) + 1;
    const u = (n * .7548776662) % 1, v = (n * .5698402910) % 1;
    let t, x, y, z = 0;
    if (part === 'body') {
      t = .012 + .988 * u ** .9;
      const a = v * Math.PI * 2;
      x = -1 + t * 1.55; y = Math.cos(a) * height(t); z = Math.sin(a) * height(t) * .42;
      if (Math.hypot(x + .775, y - .06) < .07) y += .12; // leave room for the eye
    } else if (part === 'tail') {
      const w = Math.round(v * 20) / 10 - 1; // long rays, like silk
      t = 1 + u * .42; x = .5 + u * (.34 + .34 * Math.abs(w) ** 1.3); y = w * (.035 + u * .5);
    } else if (part === 'back') {
      const ray = Math.round(u * 24) / 24;
      t = .24 + ray * .56; x = -1 + t * 1.55 + v * .2; y = height(t) + v * .26 * Math.sin(Math.PI * (.16 + ray * .84)) ** .7;
    } else if (part === 'belly') {
      t = .62 + u * .24; x = -1 + t * 1.55 + v * .18; y = -height(t) - v * .2 * (1 - u * .7);
    } else {
      const ray = Math.round(v * 7) / 7;
      t = .34 + u * .22; x = -1 + t * 1.55 + u * .14; y = -.06 - u * (.08 + ray * .32); z = (n % 2 ? 1 : -1) * (.13 + u * .24);
    }
    X[i] = x; Y[i] = -y; Z[i] = z; T[i] = t; fin[i] = part === 'body' ? 0 : 1;
    red[i] = Math.sin(x * 5.1 + 1.1) + Math.sin(y * 6.3 - x * 2.2 + .4) + Math.sin(x * 9.7 + y * 4.1) * .45 > .35 ? 1 : 0;
    // Where the point goes when the fish comes apart.
    const a = random() * Math.PI * 2, far = .25 + random();
    FX[i] = Math.cos(a) * far + .35; FY[i] = Math.sin(a) * far * .8;
  }
  const dust = Array.from({ length: DUST }, () => [random(), random(), .3 + random() * .7]);

  const calm = matchMedia('(prefers-reduced-motion: reduce)');
  let W = 0, H = 0, L = 0, CX = 0, CY = 0, count = FULL, sharp = 1.5;
  let visible = true, paused = calm.matches, running = 0, last = 0, clock = 0, beat = 0, age = 0, lookX = 0, lookY = 0;
  let gaps = 0, frames = 0, lastScroll = scrollY, rush = 0;
  const pointer = { x: -1e4, y: -1e4, px: -1e4, py: -1e4, on: 0 };

  const measure = () => {
    W = hero.clientWidth; H = hero.clientHeight;
    const ratio = Math.min(devicePixelRatio || 1, sharp);
    canvas.width = Math.round(W * ratio); canvas.height = Math.round(H * ratio);
    pen.setTransform(ratio, 0, 0, ratio, 0, 0);
    L = place.offsetWidth / 2.35; CX = place.offsetLeft + L * 1.05; CY = place.offsetTop + place.offsetHeight / 2;
  };

  const draw = (dt) => {
    clock += dt; age += dt;
    const top = scrollY;
    rush += (Math.min(1, Math.abs(top - lastScroll) / 60) - rush) * Math.min(1, dt * 8); lastScroll = top;
    beat += dt * (2.6 + rush * 9);
    // It gathers on arrival and comes apart as the page scrolls away.
    const arrive = paused ? 0 : Math.max(0, 1 - age / 1.5) ** 3;
    const leave = Math.min(1, Math.max(0, top / H - .06)) ** 1.25;
    const spread = (arrive * 1.5 + leave * 1.7) * L;
    const ease = Math.min(1, dt * 5);
    lookX += ((pointer.on ? pointer.x / W - .6 : 0) - lookX) * ease;
    lookY += ((pointer.on ? pointer.y / H - .4 : 0) - lookY) * ease;
    const yaw = -.32 + Math.sin(clock * .5) * .14 + lookX * .6, pitch = lookY * .3;
    const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    const sink = Math.sin(clock * .9) * 9, drift = Math.sin(clock * .45) * 8;
    const mx = pointer.x - pointer.px, my = pointer.y - pointer.py;
    const push = pointer.on ? 900 + Math.min(60, Math.hypot(mx, my)) * 260 : 0;
    const R = small ? 75 : 115, RR = R * R, damp = Math.exp(-7 * dt);
    const bold = Math.max(1, Math.min(1.5, L / 310));
    const lines = INKS.map(() => new Path2D());

    for (let i = 0; i < count; i++) {
      const t = T[i], swing = t * 4.1 - beat, amp = .025 + .17 * t * t;
      const x = X[i], y = Y[i], z = Z[i] + Math.sin(swing) * amp;
      const a = x * cy + z * sy, b = z * cy - x * sy, c = y * cp - b * sp, d = b * cp + y * sp;
      const s = 3.6 / (3.6 + d);
      const hx = CX + drift + a * s * L + FX[i] * spread, hy = CY + sink + c * s * L + FY[i] * spread;
      if (push) {
        const qx = hx + ox[i] - pointer.x, qy = hy + oy[i] - pointer.y, near = qx * qx + qy * qy;
        if (near < RR) {
          const q = Math.sqrt(near) || 1, f = (1 - q / R) * push * dt;
          vx[i] += qx / q * f + mx * (1 - q / R) * 7; vy[i] += qy / q * f + my * (1 - q / R) * 7;
        }
      }
      if (vx[i] || vy[i] || ox[i] || oy[i]) {
        vx[i] = (vx[i] - ox[i] * 70 * dt) * damp; vy[i] = (vy[i] - oy[i] * 70 * dt) * damp;
        ox[i] += vx[i] * dt; oy[i] += vy[i] * dt;
        if (Math.abs(ox[i]) + Math.abs(oy[i]) + Math.abs(vx[i]) + Math.abs(vy[i]) < .05) ox[i] = oy[i] = vx[i] = vy[i] = 0;
      }
      const px = hx + ox[i], py = hy + oy[i];
      if (px < -12 || px > W + 12 || py < -12 || py > H + 12) continue;
      const level = fin[i] ? (T[i] > 1.3 || d > .12 ? 0 : 1) : d < -.05 ? 2 : d < .06 ? 1 : 0;
      const long = ((small ? 2.2 : 3.4) + level * 1.3) * bold;
      let ex = long, ey = Math.cos(swing) * amp * long * 1.6 + (fin[i] ? Y[i] * long * .9 : 0);
      if (vx[i] || vy[i]) { ex += vx[i] * .012; ey += vy[i] * .012; }
      const line = lines[red[i] * 3 + level];
      line.moveTo(px - ex, py - ey); line.lineTo(px + ex, py + ey);
    }
    pointer.px = pointer.x; pointer.py = pointer.y;

    pen.fillStyle = '#070707';
    pen.fillRect(0, 0, W, H);
    for (let i = 0; i < DUST; i++) {
      const [x, y, z] = dust[i], r = z * (1 + (i % 5) * .35);
      pen.fillStyle = i % 3 ? '#4a4745' : '#a81626';
      pen.fillRect(((x * W - clock * 34 * z) % W + W) % W, ((y * H + Math.sin(clock * .5 + x * 40) * 14 - top * z * .35) % H + H) % H, r * 2.4, r * .8);
    }
    pen.globalAlpha = 1 - leave * .75;
    pen.lineCap = 'round';
    for (const k of [0, 3, 1, 4, 2, 5]) { pen.strokeStyle = INKS[k]; pen.lineWidth = WIDTHS[k % 3] * (small ? .8 : 1.05) * bold; pen.stroke(lines[k]); }
    // The eye, on the side facing the reader.
    if (spread < L * .5) {
      const z = -.115, a = -.775 * cy + z * sy, b = z * cy + .775 * sy, c = -.06 * cp - b * sp, s = 3.6 / (3.6 + b * cp);
      let k = Math.max(0, 1 - spread / (L * .5));
      const ex = CX + drift + a * s * L, ey = CY + sink + c * s * L;
      if (pointer.on) k *= Math.min(1, Math.max(0, Math.hypot(ex - pointer.x, ey - pointer.y) / R - .45) * 2);
      pen.globalAlpha *= k;
      pen.fillStyle = '#fffaf5'; pen.beginPath(); pen.arc(ex, ey, L * .046, 0, 7); pen.fill();
      pen.fillStyle = '#070707'; pen.beginPath(); pen.arc(ex - L * .006 + lookX * L * .02, ey + lookY * L * .02, L * .022, 0, 7); pen.fill();
    }
    pen.globalAlpha = 1;
  };

  const frame = (now) => {
    running = requestAnimationFrame(frame);
    const gap = now - last; last = now;
    draw(Math.max(0, Math.min(.04, gap / 1000)));
    // A slow computer gets fewer strokes and a softer picture, never a slower page.
    if (gap > 0 && gap < 400) { gaps += gap; frames++; }
    if (frames === 24) {
      if (gaps / frames > 19 && (count > 500 || sharp > 1)) { count = Math.max(500, Math.round(count * .7)); if (sharp > 1) { sharp = 1; measure(); } }
      gaps = frames = 0;
    }
  };
  const update = () => {
    const go = visible && !paused && !document.hidden;
    if (go && !running) { last = performance.now(); gaps = frames = 0; running = requestAnimationFrame(frame); }
    if (!go && running) { cancelAnimationFrame(running); running = 0; }
  };
  const still = () => { if (!running) draw(0); };

  new IntersectionObserver(([e]) => { visible = e.isIntersecting; update(); }).observe(hero);
  new ResizeObserver(() => { measure(); still(); }).observe(hero);
  document.addEventListener('visibilitychange', update);
  const move = (x, y) => {
    y += scrollY - hero.offsetTop;
    if (!pointer.on) { pointer.px = x; pointer.py = y; }
    pointer.x = x; pointer.y = y; pointer.on = 1;
  };
  const away = () => { pointer.on = 0; };
  addEventListener('pointermove', (e) => { if (e.pointerType === 'mouse') move(e.clientX, e.clientY); }, { passive: true });
  document.documentElement.addEventListener('pointerleave', away);
  // Touch events keep arriving while a finger scrolls; pointer events do not.
  for (const type of ['touchstart', 'touchmove']) addEventListener(type, (e) => move(e.touches[0].clientX, e.touches[0].clientY), { passive: true });
  for (const type of ['touchend', 'touchcancel']) addEventListener(type, away, { passive: true });

  const toggle = document.querySelector('[data-motion]');
  const setPaused = (value) => {
    paused = value;
    if (toggle) toggle.textContent = value ? 'Play motion' : 'Pause motion';
    update(); still();
  };
  if (toggle) { toggle.hidden = false; toggle.addEventListener('click', () => setPaused(!paused)); }
  calm.addEventListener('change', () => setPaused(calm.matches));
  measure();
  setPaused(paused);
})();
