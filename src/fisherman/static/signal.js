(() => {
  const canvas = document.querySelector("#signal-field");
  const stage = canvas.closest(".trace-stage");
  const button = document.querySelector(".motion-control");
  const context = canvas.getContext("2d");
  if (!context) return;

  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const cycle = 4700;
  let paused = reducedMotion.matches;
  let visible = true;
  let width = 0;
  let height = 0;
  let resolution = 1;
  let frame;
  let elapsed = 0;
  let lastFrame = 0;

  function draw() {
    if (!width || !height) return;

    const ctx = context;
    const xs = [.34, .45, .56, .67].map(fraction => fraction * width);
    const ys = [height / 6, height / 2, height * 5 / 6];
    const progress = elapsed % cycle / cycle;

    ctx.setTransform(resolution, 0, 0, resolution, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.lineCap = "square";
    ctx.lineJoin = "miter";

    ctx.setLineDash([2, 4]);
    ctx.lineWidth = 1;
    ctx.strokeStyle = "#e5e9ff94";
    for (let row = 0; row < 2; row++) {
      ctx.beginPath();
      ctx.moveTo(xs[row + 1], ys[row]);
      ctx.lineTo(xs[row + 1], ys[row + 1]);
      ctx.stroke();
    }
    ctx.setLineDash([]);

    for (let row = 0; row < ys.length; row++) {
      ctx.fillStyle = row === 2 ? "#ffd6be" : "#c8d4ff";
      ctx.fillRect(xs[row], ys[row] - 1, xs[row + 1] - xs[row], 2);
      ctx.strokeStyle = ctx.fillStyle;
      ctx.strokeRect(xs[row + 1] - 3, ys[row] - 3, 6, 6);
    }

    if (!paused || elapsed) {
      const sweep = xs[0] + (xs[3] - xs[0]) * progress;
      ctx.strokeStyle = "#ffffff64";
      ctx.beginPath();
      ctx.moveTo(sweep, ys[0] - 18);
      ctx.lineTo(sweep, ys[2] + 18);
      ctx.stroke();
      const row = Math.min(2, Math.floor(progress * 3));
      ctx.fillStyle = "#fafaff";
      ctx.fillRect(sweep - 2, ys[row] - 2, 5, 5);
    }
  }

  function animate(timestamp) {
    frame = undefined;
    if (timestamp - lastFrame >= 32) {
      elapsed += lastFrame ? Math.min(timestamp - lastFrame, 50) : 0;
      lastFrame = timestamp;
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
    ({width, height} = canvas.getBoundingClientRect());
    resolution = Math.min(devicePixelRatio || 1, 1.6);
    canvas.width = Math.round(width * resolution);
    canvas.height = Math.round(height * resolution);
    draw();
  }).observe(stage);

  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    syncAnimation();
  }).observe(stage);

  button.hidden = false;
  button.addEventListener("click", () => {
    paused = !paused;
    updateControl();
  });
  reducedMotion.addEventListener("change", (event) => {
    paused = event.matches;
    elapsed = 0;
    draw();
    updateControl();
  });
  document.addEventListener("visibilitychange", syncAnimation);
  updateControl();
})();
