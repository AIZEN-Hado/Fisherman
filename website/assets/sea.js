// The living background. One set of small fish swims as a single big fish, splits
// into the 36 benchmark tests, drifts behind the text, and ends as the logo.
// Without WebGL 2 the page keeps its CSS background and the plain SVG tests.
(() => {
  const canvas = document.getElementById('sea');
  const gl = canvas?.getContext('webgl2', { alpha: false, antialias: false, powerPreference: 'low-power' });
  if (!gl) return;

  const calm = matchMedia('(prefers-reduced-motion: reduce)');
  const small = Math.min(innerWidth, innerHeight) < 620;
  const N = small ? 3960 : 10080; // a multiple of the 36 tests
  const COLORS = { shoal: [.70, .95, .91], deep: [.20, .60, .62], lost: [1, .40, .28], won: [1, .80, .36] };

  // ---- drawing ----------------------------------------------------------
  const program = (vertex, fragment) => {
    const p = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
      const s = gl.createShader(type);
      gl.shaderSource(s, `#version 300 es\nprecision highp float;\n${source}`);
      gl.compileShader(s);
      gl.attachShader(p, s);
    }
    gl.linkProgram(p);
    return gl.getProgramParameter(p, gl.LINK_STATUS) ? p : null;
  };
  const water = program(
    'void main(){ vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); gl_Position = vec4(p * 2. - 1., 0., 1.); }',
    `uniform vec2 size; uniform float time, depth; out vec4 color;
    float hash(vec2 p){ p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
    float noise(vec2 p){ vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f);
      return mix(mix(hash(i), hash(i + vec2(1,0)), f.x), mix(hash(i + vec2(0,1)), hash(i + vec2(1,1)), f.x), f.y); }
    void main(){
      vec2 uv = gl_FragCoord.xy / size;
      float down = 1. - uv.y;
      float aspect = size.x / size.y;
      // Light falls from a point above the surface and fades as the page descends.
      vec2 d = vec2((uv.x - .68) * aspect, down + .55);
      float a = atan(d.x, d.y);
      float rays = noise(vec2(a * 9. + time * .05, time * .07)) * .65 + noise(vec2(a * 23. - time * .08, time * .05 + 9.)) * .35;
      rays = smoothstep(.34, .95, rays) * exp(-down * 1.9) * exp(-abs(a) * .9);
      float swell = noise(vec2(uv.x * aspect * 1.3 + time * .03, down * 1.6 - time * .02));
      vec3 c = mix(vec3(.012, .070, .088), vec3(.010, .034, .048), smoothstep(0., 1., down * .8 + depth * .75));
      c += vec3(.014, .050, .052) * swell * (1. - depth * .6);
      c += vec3(.10, .34, .34) * rays * (1. - depth);
      c += (hash(gl_FragCoord.xy + fract(time)) - .5) / 160.;
      color = vec4(c, 1.);
    }`);
  const shoal = program(
    `layout(location=0) in vec4 place; layout(location=1) in vec4 tint;
    uniform vec2 size; uniform float ratio; out vec4 color; flat out vec2 turn;
    void main(){
      gl_Position = vec4(place.x / size.x * 2. - 1., 1. - place.y / size.y * 2., 0., 1.);
      gl_PointSize = place.z * ratio; turn = vec2(cos(place.w), sin(place.w)); color = tint;
      if (tint.a < .004) gl_Position = vec4(2., 2., 2., 1.);
    }`,
    `in vec4 color; flat in vec2 turn; out vec4 result;
    void main(){
      vec2 q = gl_PointCoord * 2. - 1.;
      vec2 p = vec2(q.x * turn.x + q.y * turn.y, q.y * turn.x - q.x * turn.y);
      float b = (p.x - .18) / .74;
      float body = .34 * (1. - b * b) - abs(p.y);
      float tail = min((-.38 - p.x) * .62 + .02, .36) - abs(p.y);
      if (p.x < -.9) tail = -1.;
      float a = color.a * smoothstep(-.10, .12, max(body, tail));
      result = vec4(color.rgb * a, a * .72);
    }`);
  if (!water || !shoal) return;
  const where = (p, names) => Object.fromEntries(names.map((n) => [n, gl.getUniformLocation(p, n)]));
  const waterAt = where(water, ['size', 'time', 'depth']);
  const shoalAt = where(shoal, ['size', 'ratio']);
  const data = new Float32Array(N * 8);
  const blank = gl.createVertexArray();
  const layout = gl.createVertexArray();
  gl.bindVertexArray(layout);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, data.byteLength, gl.DYNAMIC_DRAW);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 32, 0);
  gl.enableVertexAttribArray(1);
  gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 32, 16);
  gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

  // ---- shapes -----------------------------------------------------------
  // A fish facing left, about 2 units long. Points are evenly spaced, not random.
  let seed = 7;
  const random = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  const height = (t) => .33 * Math.sin(Math.PI * t ** .6) ** .8 + .032;
  const fish = new Float32Array(N * 4); // x, y, z, position along the body
  const eye = new Uint8Array(N);
  const drawn = {};
  for (let i = 0; i < N; i++) {
    const r = random();
    const part = r < .66 ? 'body' : r < .82 ? 'tail' : r < .90 ? 'back' : r < .935 ? 'belly' : r < .985 ? 'side' : 'eye';
    const n = drawn[part] = (drawn[part] || 0) + 1;
    const u = (n * .7548776662) % 1, v = (n * .5698402910) % 1;
    let t, x, y, z;
    if (part === 'body') {
      t = .012 + .988 * u ** .9;
      const a = v * Math.PI * 2;
      y = Math.cos(a) * height(t); z = Math.sin(a) * height(t) * .42; x = -1 + t * 1.55;
      if (Math.hypot(x + .775, y - .05) < .062) { x -= .09; }
    } else if (part === 'tail') {
      const s = u ** .75, w = v * 2 - 1;
      t = 1 + s * .3; x = .5 + s * (.26 + .34 * Math.abs(w) ** 1.4); y = w * (.035 + s * .46); z = 0;
    } else if (part === 'back') {
      t = .24 + u * .56; const s = v ** .8;
      y = height(t) + s * .23 * Math.sin(Math.PI * Math.min(1, .16 + u * .84)) ** .7; x = -1 + t * 1.55 + s * .17; z = 0;
    } else if (part === 'belly') {
      t = .62 + u * .24; y = -height(t) - v * .16 * (1 - u * .7); x = -1 + t * 1.55 + v * .15; z = 0;
    } else if (part === 'side') {
      const f = n % 2 ? 1 : -1;
      t = .36 + u * .2; x = -1 + t * 1.55 + u * .1; y = -.07 - u * (.1 + v * .24); z = f * (.13 + u * .2);
    } else {
      const a = v * Math.PI * 2, q = Math.sqrt(u) * .036;
      t = .145; x = -.775 + Math.cos(a) * q; y = .05 + Math.sin(a) * q; z = -.105; eye[i] = 1;
    }
    fish.set([x, -y, z, t], i * 4);
  }
  const mark = new Float32Array(N * 2), barb = new Uint8Array(N);
  {
    const paths = [...document.querySelectorAll('#mark path')].map((p) => [p, p.getTotalLength()]);
    const total = paths.reduce((sum, p) => sum + p[1], 0);
    for (let i = 0; i < N; i++) {
      let at = ((i * .7548776662) % 1) * total, k = 0;
      while (k < paths.length - 1 && at > paths[k][1]) at -= paths[k++][1];
      const p = paths[k][0].getPointAtLength(at), a = random() * 6.283, q = Math.sqrt(random()) * 1.3;
      barb[i] = k === 2 ? 1 : 0;
      mark[i * 2] = (p.x + Math.cos(a) * q - 16) / 16;
      mark[i * 2 + 1] = (p.y + Math.sin(a) * q - 16) / 16;
    }
  }

  // ---- state ------------------------------------------------------------
  const px = new Float32Array(N), py = new Float32Array(N), vx = new Float32Array(N), vy = new Float32Array(N);
  const dx = new Float32Array(N), dy = new Float32Array(N), luck = new Float32Array(N), far = new Float32Array(N);
  const look = new Float32Array(N * 5); // red, green, blue, alpha, size
  const mode = new Uint8Array(N);
  const DRIFT = 0, FISH = 1, TESTS = 2, MARK = 3;
  let W = 0, H = 0, ratio = 1, count = N, scene = -1, since = 0, clock = 0, last = 0, slow = 0, seen = 0, started = false;
  let still = calm.matches, queued = false, turnX = 0, turnY = 0;
  const pointer = { x: -1e4, y: -1e4, sx: 0, sy: 0 };
  const stages = [...document.querySelectorAll('[data-sea]')].map((el) => [el, { fish: FISH, tests: TESTS, mark: MARK }[el.dataset.sea]]);
  const field = document.querySelector('[data-school]');
  const slots = field ? [...field.querySelectorAll('.slot')] : [];
  let spots = [];
  for (let i = 0; i < N; i++) { luck[i] = random(); far[i] = random(); }

  const measure = () => {
    W = innerWidth; H = innerHeight;
    ratio = Math.min(devicePixelRatio || 1, slow ? 1 : 2);
    canvas.width = Math.round(W * ratio); canvas.height = Math.round(H * ratio);
    const box = field?.querySelector('.school').getBoundingClientRect();
    spots = slots.map((s) => { const r = s.getBoundingClientRect(); return [r.left - box.left + r.width / 2, r.top - box.top + r.height / 2, r.width / 2]; });
  };

  const step = (now) => {
    const dt = still ? 0 : Math.max(0, Math.min(.034, (now - last) / 1000)); // the first frame can be older than `last`
    last = now; clock += dt;
    // Pick the stage nearest the middle of the screen, or let the shoal drift.
    let next = DRIFT;
    const rects = {};
    for (const [el, kind] of stages) {
      const r = el.getBoundingClientRect(); rects[kind] = r;
      if (r.top < H * .72 && r.bottom > H * .3) next = kind;
    }
    if (next !== scene) { scene = next; since = now; }
    const states = field?.dataset.view;
    const school = rects[TESTS] && field.querySelector('.school').getBoundingClientRect();
    const f = rects[FISH], m = rects[MARK];
    turnX += ((pointer.sx) - turnX) * Math.min(1, dt * 2.5); turnY += ((pointer.sy) - turnY) * Math.min(1, dt * 2.5);
    const yaw = -.34 + Math.sin(clock * .32) * .16 + turnX * .35, pitch = turnY * .16 + Math.sin(clock * .41) * .04;
    const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    const reach = small ? 70 : 125, damp = Math.exp(-8.5 * dt), scroll = scrollY;

    for (let i = 0; i < count; i++) {
      if (still || !started || now - since > luck[i] * 520) mode[i] = scene;
      const kind = mode[i], k = i * 4, t = fish[k + 3];
      let tx, ty, hx = -1, hy = 0, c = COLORS.shoal, glow = 1, alpha, size, pull = 26 + luck[i] * 30;
      if (kind === FISH) {
        const L = f.width / 2;
        const wave = Math.sin(t * 4.2 - clock * 2.6) * (.03 + .17 * t * t);
        const x = fish[k], y = fish[k + 1], z = fish[k + 2] + wave;
        const X = x * cy + z * sy, Z = z * cy - x * sy, Y = y * cp - Z * sp, D = Z * cp + y * sp;
        const s = 3.6 / (3.6 + D);
        tx = f.left + L + X * s * L; ty = f.top + f.height / 2 + (Y * s + Math.sin(clock * .7) * .022) * L;
        hy = Math.cos(t * 4.2 - clock * 2.6) * .3 * t + (luck[i] - .5) * .5;
        const near = Math.max(0, Math.min(1, .5 - D * 1.5));
        glow = .42 + near * .62; alpha = eye[i] ? 1 : .22 + near * .72;
        size = (small ? 4.4 : 5.2) + near * (small ? 3 : 5) + L / 260;
        if (eye[i]) { c = COLORS.lost; glow = 1.15; size += 1.5; }
      } else if (kind === TESTS && spots.length) {
        const j = i % spots.length, [ox, oy, L] = spots[j], state = slots[j].dataset[states];
        const lost = state === 'lost';
        const a = lost ? -1.1 + Math.sin(clock * .6 + j) * .06 : Math.sin(clock * .5 + j * 1.7) * .05;
        const wag = lost ? 0 : Math.sin(t * 4 - clock * 3.4 + j) * .10 * t * t;
        const x = fish[k], y = fish[k + 1] + wag;
        tx = school.left + ox + (x * Math.cos(a) - y * Math.sin(a)) * L + (lost ? 0 : Math.sin(clock * .42 + j * 2.1) * 7);
        ty = school.top + oy + (x * Math.sin(a) + y * Math.cos(a)) * L + (lost ? L * .22 : Math.sin(clock * .8 + j) * 3);
        hx = -Math.cos(a); hy = -Math.sin(a);
        c = COLORS[state] || (state === 'bad' ? COLORS.deep : COLORS.shoal);
        alpha = state === 'bad' ? .34 : .9; size = Math.max(3.4, L / 9.5); pull = 40 + luck[i] * 34;
      } else if (kind === MARK) {
        const L = m.width / 2, a = Math.sin(clock * .5) * .09 + turnX * .12;
        const x = mark[i * 2], y = mark[i * 2 + 1];
        tx = m.left + L + (x * Math.cos(a) - y * Math.sin(a)) * L + Math.sin(clock * .9 + luck[i] * 40) * 3;
        ty = m.top + m.height / 2 + (x * Math.sin(a) + y * Math.cos(a)) * L + Math.cos(clock * .8 + luck[i] * 30) * 3;
        hx = Math.cos(luck[i] * 6.28 + clock * .3); hy = Math.sin(luck[i] * 6.28 + clock * .3);
        alpha = .30 + far[i] * .55; size = (small ? 3.6 : 4.6) + far[i] * 3.4; glow = .6 + far[i] * .45;
        if (barb[i]) { c = COLORS.lost; glow = 1; }
      } else {
        // A few stay visible, moving at different depths. The rest wait unseen.
        const w = W + 120, h = H + 120, speed = 9 + far[i] * 24;
        const loop = (n, by) => ((n % by) + by) % by;
        tx = loop(luck[i] * 7919 * 13 - clock * speed, w) - 60;
        ty = loop(far[(i * 7) % N] * h * 5 - scroll * (.06 + far[i] * .22) + Math.sin(clock * .3 + luck[i] * 60) * 18, h) - 60;
        alpha = i % 23 === 0 ? .07 + far[i] * .26 : 0; size = 4 + far[i] * 7; glow = .8; pull = 7;
        if (Math.abs(tx - px[i]) > W * .6 && look[i * 5 + 3] < .5) px[i] = tx;
        if (Math.abs(ty - py[i]) > H * .6 && look[i * 5 + 3] < .5) py[i] = ty;
      }

      if (still) { px[i] = tx; py[i] = ty; vx[i] = vy[i] = 0; dx[i] = hx; dy[i] = hy; }
      else {
        if (!started) { px[i] = tx + W * (.5 + luck[i] * .9); py[i] = ty + (far[i] - .5) * H * 1.1; dx[i] = -1; }
        let ax = (tx - px[i]) * pull, ay = (ty - py[i]) * pull;
        const mx = px[i] - pointer.x, my = py[i] - pointer.y, near = mx * mx + my * my;
        if (near < reach * reach) {
          const q = Math.sqrt(near) || 1, push = (1 - q / reach) ** 2 * 9200;
          ax += (mx / q - my / q * .55) * push; ay += (my / q + mx / q * .55) * push;
        }
        // Long journeys curl, so the shoal turns instead of sliding.
        const away = Math.min(1, Math.hypot(tx - px[i], ty - py[i]) / 260);
        ax += Math.sin(py[i] * .011 + clock * 1.3 + luck[i] * 2) * 2100 * away; ay += Math.cos(px[i] * .010 - clock * 1.1) * 2100 * away;
        const lag = 1 - away * .82; // cap the pull from far off
        vx[i] = (vx[i] + ax * lag * dt) * damp; vy[i] = (vy[i] + ay * lag * dt) * damp;
        px[i] += vx[i] * dt; py[i] += vy[i] * dt;
        const v = Math.hypot(vx[i], vy[i]), w = Math.min(1, v / 130), e = Math.min(1, dt * 9);
        dx[i] += ((v ? vx[i] / v : 0) * w + hx * (1 - w) - dx[i]) * e;
        dy[i] += ((v ? vy[i] / v : 0) * w + hy * (1 - w) - dy[i]) * e;
      }
      const q = i * 5, e = still ? 1 : Math.min(1, dt * 4.5), o = i * 8;
      look[q] += (c[0] * glow - look[q]) * e; look[q + 1] += (c[1] * glow - look[q + 1]) * e; look[q + 2] += (c[2] * glow - look[q + 2]) * e;
      look[q + 3] += (alpha - look[q + 3]) * e; look[q + 4] += (size - look[q + 4]) * e;
      data[o] = px[i]; data[o + 1] = py[i]; data[o + 2] = look[q + 4]; data[o + 3] = Math.atan2(dy[i], dx[i]);
      data[o + 4] = look[q]; data[o + 5] = look[q + 1]; data[o + 6] = look[q + 2]; data[o + 7] = look[q + 3];
    }
    started = true;

    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.disable(gl.BLEND);
    gl.useProgram(water);
    gl.bindVertexArray(blank);
    gl.uniform2f(waterAt.size, canvas.width, canvas.height);
    gl.uniform1f(waterAt.time, clock + 20);
    gl.uniform1f(waterAt.depth, Math.min(1, scroll / Math.max(1, H * 2.4)));
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.enable(gl.BLEND);
    gl.useProgram(shoal);
    gl.bindVertexArray(layout);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, data, 0, count * 8);
    gl.uniform2f(shoalAt.size, W, H);
    gl.uniform1f(shoalAt.ratio, ratio);
    gl.drawArrays(gl.POINTS, 0, count);
  };

  // ---- running ----------------------------------------------------------
  let lastFrame = 0;
  const frame = (now) => {
    queued = false;
    // A machine that cannot keep up gets fewer fish.
    if (!still && lastFrame) {
      const gap = now - lastFrame;
      if (gap < 250) seen = seen * .95 + gap * .05;
      if (seen > 30 && now - slow > 2500 && count > 3000) { count = Math.max(2880, Math.floor(count * .6 / 36) * 36); slow = now; measure(); }
    }
    lastFrame = now;
    step(now);
    if (!still) ask();
  };
  const ask = () => { if (!queued && !stopped) { queued = true; requestAnimationFrame(frame); } };
  let stopped = false;
  canvas.addEventListener('webglcontextlost', () => { stopped = true; document.documentElement.classList.remove('sea-on'); canvas.hidden = true; });

  document.documentElement.classList.add('sea-on');
  measure();
  addEventListener('resize', () => { measure(); ask(); });
  document.fonts?.ready.then(() => { measure(); ask(); });
  addEventListener('scroll', ask, { passive: true });
  addEventListener('pointermove', (e) => {
    pointer.x = e.clientX; pointer.y = e.clientY;
    pointer.sx = e.clientX / W - .5; pointer.sy = e.clientY / H - .5;
  }, { passive: true });
  for (const name of ['pointerleave', 'pointercancel']) document.documentElement.addEventListener(name, () => { pointer.x = pointer.y = -1e4; });
  addEventListener('pointerup', (e) => { if (e.pointerType !== 'mouse') pointer.x = pointer.y = -1e4; });
  if (field) new MutationObserver(ask).observe(field, { attributes: true, attributeFilter: ['data-view'] });

  const toggle = document.querySelector('[data-motion]');
  const setStill = (value) => {
    still = value; lastFrame = 0; last = performance.now();
    document.documentElement.classList.toggle('still', value);
    if (toggle) toggle.textContent = value ? 'Play motion' : 'Pause motion';
    ask();
  };
  if (toggle) { toggle.hidden = false; toggle.addEventListener('click', () => setStill(!still)); }
  calm.addEventListener('change', () => setStill(calm.matches));
  setStill(still);
})();
