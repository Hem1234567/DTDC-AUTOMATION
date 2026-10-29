/* Page, view and panel transitions. No dependencies. */
export const prefersReducedMotion = () => {
  const setting = document.documentElement.dataset.motion || 'system';
  if (setting === 'reduce') return true;
  if (setting === 'no-preference') return false;
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
};

export function withViewTransition(update, kind = 'screen') {
  if (!update) return;
  if (prefersReducedMotion() || typeof document.startViewTransition !== 'function') {
    update();
    return;
  }
  const root = document.documentElement;
  const previous = root.dataset.transitionKind;
  root.dataset.transitionKind = kind;
  const transition = document.startViewTransition(() => update());
  transition.finished.finally(() => {
    if (previous) root.dataset.transitionKind = previous;
    else delete root.dataset.transitionKind;
  });
}

export function staggerReveal(container, selector = '.reveal') {
  if (!container) return;
  [...container.querySelectorAll(selector)].forEach((element, index) => {
    element.style.animationDelay = `${Math.min(index, 12) * 40}ms`;
  });
}

export function animateNumber(element, from, to, duration = 600) {
  if (!element) return;
  if (prefersReducedMotion() || !Number.isFinite(Number(to))) {
    element.textContent = String(to);
    return;
  }
  const start = performance.now();
  const a = Number(from) || 0;
  const b = Number(to) || 0;
  const frame = (now) => {
    const t = Math.min(1, (now - start) / duration);
    const eased = 1 - Math.pow(1 - t, 3);
    element.textContent = String(Math.round(a + (b - a) * eased));
    if (t < 1) requestAnimationFrame(frame);
    else element.textContent = String(b);
  };
  requestAnimationFrame(frame);
}

export function flashRow(row) {
  if (!row) return;
  row.classList.remove('row-changed');
  void row.offsetWidth;
  row.classList.add('row-changed');
  setTimeout(() => row.classList.remove('row-changed'), 850);
}
