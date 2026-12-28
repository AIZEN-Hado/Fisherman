// Tabs, copy buttons and the choice of test run on the home page. The pages work without it.
for (const tabs of document.querySelectorAll('[data-tabs]')) {
  const buttons = [...tabs.querySelectorAll('[role=tab]')];
  const select = (chosen) => {
    for (const b of buttons) {
      const on = b === chosen;
      b.setAttribute('aria-selected', on);
      b.tabIndex = on ? 0 : -1;
      document.getElementById(b.getAttribute('aria-controls')).hidden = !on;
    }
  };
  buttons.forEach((b, i) => {
    b.addEventListener('click', () => select(b));
    b.addEventListener('keydown', (e) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (!step) return;
      const next = buttons[(i + step + buttons.length) % buttons.length];
      select(next);
      next.focus();
    });
  });
}

for (const box of document.querySelectorAll('.copyable')) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'copy';
  button.textContent = 'Copy';
  button.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(box.querySelector('code').textContent);
      button.textContent = 'Copied';
    } catch {
      getSelection().selectAllChildren(box.querySelector('code'));
      button.textContent = 'Selected';
    }
    setTimeout(() => { button.textContent = 'Copy'; }, 1600);
  });
  box.append(button);
}

const school = document.querySelector('[data-school]');
if (school) {
  const buttons = [...school.querySelectorAll('[data-set]')];
  for (const button of buttons) {
    button.addEventListener('click', () => {
      school.dataset.view = button.dataset.set;
      for (const b of buttons) b.setAttribute('aria-pressed', b === button);
      for (const v of school.querySelectorAll('.verdict')) v.hidden = v.dataset.for !== button.dataset.set;
    });
  }
}

// Content below the first screen fades up once as it arrives.
if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
  const seen = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      e.target.classList.remove('wait');
      seen.unobserve(e.target);
    }
  }, { rootMargin: '0px 0px -8% 0px' });
  for (const el of document.querySelectorAll('[data-rise], .steps li, .pair > div, .checks dl div, details')) {
    if (el.getBoundingClientRect().top < innerHeight) continue;
    el.classList.add('rise', 'wait');
    seen.observe(el);
  }
}
