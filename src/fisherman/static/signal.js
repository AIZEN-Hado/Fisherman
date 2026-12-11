(() => {
  const canvas = document.querySelector("#signal-field");
  const button = document.querySelector(".motion-control");
  const hero = canvas.closest(".hero");
  const context = canvas.getContext("2d");
  if (!context) return;

  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const turn = Math.PI * 2;
  const samples = Array.from({ length: 157 }, (_, index) => {
    const angle = turn * index / 156;
    return [Math.cos(angle * 2), Math.sin(angle * 2), Math.cos(angle * 3), Math.sin(angle * 3)];
  });
  const strands = Array.from({ length: 72 }, (_, index) => {
    const phase = turn * index / 72;
    return [Math.cos(phase), Math.sin(phase), .19 + .17 * Math.cos(phase - .8)];
  });
  const particles = Array.from({ length: 54 }, (_, index) => [
    (index * .6180339887) % 1,
    (index * .7548776662) % 1,
    .4 + (index % 6) * .17,
  ]);

  let paused = reducedMotion.matches;
  let visible = true;
  let width, height, resolution, frame;
  let elapsed = 0;
  let lastFrame = 0;
  let pointerX = 0;
  let pointerY = 0;
  let offsetX = 0;
  let offsetY = 0;

  function draw() {
    if (!width || !height) return;
    const ctx = context;
    const size = Math.min(width * .41, height * .42);
    const centerX = width * .54;
    const centerY = height * .50;
    const pitch = -.51 + Math.sin(elapsed * .24) * .09 + offsetY * .16;
    const yaw = .30 + Math.sin(elapsed * .33) * .14 + offsetX * .17;
    const roll = -.28 + elapsed * .09;
    const cosPitch = Math.cos(pitch), sinPitch = Math.sin(pitch);
    const cosYaw = Math.cos(yaw), sinYaw = Math.sin(yaw);
    const cosRoll = Math.cos(roll), sinRoll = Math.sin(roll);
    const wave = Math.sin(elapsed * .69) * .034;

    ctx.setTransform(resolution, 0, 0, resolution, 0, 0);
    ctx.clearRect(0, 0, width, height);

    for (const [x, y, radius] of particles) {
      const drift = elapsed * .012 * radius;
      const px = ((x + drift) % 1) * width;
      const py = y * height;
      ctx.fillStyle = x > .94 ? "#e6f4b45e" : "#b0c4943d";
      ctx.fillRect(px, py, radius, radius);
    }

    const halo = ctx.createRadialGradient(centerX, centerY, 0, centerX, centerY, size * 1.5);
    halo.addColorStop(0, "#b1d8771e");
    halo.addColorStop(.66, "#a6bd6b0a");
    halo.addColorStop(1, "#7d996000");
    ctx.fillStyle = halo;
    ctx.fillRect(0, 0, width, height);

    for (const [phaseCos, phaseSin, opacity] of strands) {
      const gleam = opacity > .33;
      ctx.strokeStyle = gleam
        ? `rgba(218,239,160,${opacity + .15})`
        : `rgba(145,182,125,${opacity})`;
      ctx.lineWidth = gleam ? .92 : .68;
      ctx.beginPath();
      for (let index = 0; index < samples.length; index++) {
        const [c2, s2, c3, s3] = samples[index];
        const radial = c3 * phaseCos - s3 * phaseSin;
        const vertical = s3 * phaseCos + c3 * phaseSin;
        const r = 1 + (.31 + wave) * radial;
        const x = r * c2;
        const y = r * s2;
        const z = .36 * vertical;

        const x1 = x * cosYaw + z * sinYaw;
        const z1 = z * cosYaw - x * sinYaw;
        const y2 = y * cosPitch - z1 * sinPitch;
        const z2 = z1 * cosPitch + y * sinPitch;
        const scale = size * 3.9 / (3.9 - z2);
        const px = centerX + (x1 * cosRoll - y2 * sinRoll) * scale;
        const py = centerY + (x1 * sinRoll + y2 * cosRoll) * scale;
        if (index === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
      ctx.stroke();
    }
  }

  function animate(now) {
    frame = undefined;
    if (now - lastFrame >= 32) {
      elapsed += lastFrame ? Math.min((now - lastFrame) / 1000, .05) : 0;
      lastFrame = now;
      offsetX += (pointerX - offsetX) * .045;
      offsetY += (pointerY - offsetY) * .045;
      draw();
    }
    if (!paused && visible && !document.hidden) frame = requestAnimationFrame(animate);
  }

  function syncAnimation() {
    if (frame !== undefined) cancelAnimationFrame(frame);
    frame = undefined;
    lastFrame = 0;
    if (!paused && visible && !document.hidden) frame = requestAnimationFrame(animate);
  }

  function updateControl() {
    button.textContent = paused ? "Play motion" : "Pause motion";
    syncAnimation();
  }

  new ResizeObserver(() => {
    ({ width, height } = canvas.getBoundingClientRect());
    if (!width || !height) return;
    resolution = Math.min(devicePixelRatio || 1, 1.6);
    canvas.width = Math.round(width * resolution);
    canvas.height = Math.round(height * resolution);
    draw();
  }).observe(canvas);

  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    syncAnimation();
  }).observe(hero);

  hero.addEventListener("pointermove", (event) => {
    const rect = hero.getBoundingClientRect();
    pointerX = (event.clientX - rect.left) / rect.width - .5;
    pointerY = (event.clientY - rect.top) / rect.height - .5;
  }, { passive: true });
  hero.addEventListener("pointerleave", () => { pointerX = pointerY = 0; });

  button.hidden = false;
  button.addEventListener("click", () => {
    paused = !paused;
    updateControl();
  });

  reducedMotion.addEventListener("change", (event) => {
    paused = event.matches;
    updateControl();
  });
  document.addEventListener("visibilitychange", syncAnimation);
  updateControl();
})();
