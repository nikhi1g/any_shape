// Draggable panel splits whose sizes are remembered. Double-click a split to restore its default.
export function layout(app, store) {
  for (const s of app.querySelectorAll('.split')) {
    const name = s.dataset.split;
    const min = +s.dataset.min;
    const max = +s.dataset.max;
    const dir = +s.dataset.dir;
    const isRow = s.classList.contains('row');
    const apply = (px) => {
      const v = Math.round(Math.min(max, Math.max(min, px)));
      app.style.setProperty(`--${name}`, `${v}px`);
      return v;
    };
    let size = apply(store.pref(`size.${name}`, +s.dataset.default));
    s.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      s.setPointerCapture(e.pointerId);
      const start = isRow ? e.clientY : e.clientX;
      const base = size;
      document.body.classList.add(isRow ? 'resizing-row' : 'resizing-col');
      const move = (ev) => {
        size = apply(base + dir * ((isRow ? ev.clientY : ev.clientX) - start));
      };
      const up = () => {
        s.removeEventListener('pointermove', move);
        s.removeEventListener('pointerup', up);
        document.body.classList.remove('resizing-row', 'resizing-col');
        store.savePref(`size.${name}`, size);
        window.dispatchEvent(new Event('resize'));
      };
      s.addEventListener('pointermove', move);
      s.addEventListener('pointerup', up);
    });
    s.addEventListener('dblclick', () => {
      size = apply(+s.dataset.default);
      store.savePref(`size.${name}`, size);
      window.dispatchEvent(new Event('resize'));
    });
  }
}

/** Open or close a split to a size (the bottom panel's tabs use this). */
export function setSize(name, px) {
  const app = document.getElementById('app');
  const s = app.querySelector(`.split[data-split="${name}"]`);
  const v = Math.round(Math.min(+s.dataset.max, Math.max(+s.dataset.min, px)));
  app.style.setProperty(`--${name}`, `${v}px`);
  try {
    localStorage.setItem(`anyshape.size.${name}`, JSON.stringify(v));
  } catch {
    /* session only */
  }
  window.dispatchEvent(new Event('resize'));
  return v;
}

export function getSize(name) {
  return parseInt(getComputedStyle(document.getElementById('app')).getPropertyValue(`--${name}`), 10);
}
