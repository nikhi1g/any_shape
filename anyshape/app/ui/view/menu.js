// The menu at the pointer: right click, or two fingers. Its rows are the window's actions
// (shell/commands.js), so it names, keys and runs them as the toolbar and Help do. On a part, what
// applies to it; on empty space paste, select all, the views and the pointing device.
import { h } from '../core/dom.js';
import { act, command, enabled, nodeAt, selected } from '../shell/commands.js';

const PART = [['copy', 'duplicate'], ['hole', 'solid', 'group', 'ungroup'], ['align', 'drop'], ['lock', 'hide'], ['fit'], ['delete']];
const EMPTY = [['paste', 'selectAll', 'showAll'], ['fit', 'iso', 'front', 'top', 'right'], ['inputAuto', 'inputTrackpad', 'inputMouse']];

export function mount(el, ctx) {
  const vp = ctx.viewport;
  if (!document.querySelector('link[data-menu]')) {
    const link = h('link', { rel: 'stylesheet', href: new URL('./menu.css', import.meta.url).href });
    link.dataset.menu = '';
    document.head.append(link);
  }
  const box = h('div', { class: 'vm', role: 'menu', tabindex: '-1', hidden: true });
  document.body.append(box);
  let back = null;

  function close() {
    if (box.hidden) return;
    const mine = box.contains(document.activeElement);
    box.hidden = true;
    if (mine) back?.focus?.({ preventScroll: true });
  }
  const label = (id) => (id === 'lock' && selected(ctx).every((p) => { const n = nodeAt(ctx, p); return n?.locked || n?.meta?.locked; }) ? 'Unlock' : command(id).label);
  const row = (id) => {
    const c = command(id), on = c.on?.(ctx);
    return h('button', { class: 'ghost', role: c.on ? 'menuitemradio' : 'menuitem', 'aria-checked': c.on ? String(!!on) : null, 'data-act': id,
      onclick: () => { close(); act(ctx, id); }, onpointerenter: (e) => e.currentTarget.focus({ preventScroll: true }) },
    h('span', { class: 'vm-on' }, on ? '✓' : ''), h('span', null, label(id)), h('span', { class: 'vm-key' }, c.key || ''));
  };
  function open(x, y) {
    const hit = vp.pick(x, y, { edges: false });
    if (hit && !selected(ctx).some((p) => p === '' || hit.path === p || hit.path.startsWith(`${p}/`))) ctx.select([hit.path]);
    const groups = (hit ? PART : EMPTY).map((ids) => ids.filter((id) => command(id) && enabled(ctx, id))).filter((g) => g.length);
    box.replaceChildren(...groups.map((g) => h('div', { class: 'vm-group', role: 'group' }, g.map(row))));
    back = document.activeElement;
    box.hidden = false;
    const r = box.getBoundingClientRect();
    box.style.left = `${Math.max(4, Math.min(x + 1, innerWidth - r.width - 4))}px`;
    box.style.top = `${Math.max(4, Math.min(y + 1, innerHeight - r.height - 4))}px`;
    box.focus({ preventScroll: true });
  }
  box.addEventListener('keydown', (e) => {
    const rows = [...box.querySelectorAll('button')], i = rows.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') rows[(i + 1) % rows.length].focus();
    else if (e.key === 'ArrowUp') rows[(i <= 0 ? rows.length : i) - 1].focus();
    else if (e.key === 'Escape' || e.key === 'Tab') close();
    else if (e.key === 'Enter' || e.key === ' ') rows[i]?.click();
    else return;
    e.preventDefault();
    e.stopPropagation(); // Escape shuts the menu and keeps the selection
  });
  const away = (e) => { if (!box.contains(e.target)) close(); };
  for (const t of ['pointerdown', 'wheel']) window.addEventListener(t, away, true);
  window.addEventListener('blur', close);
  box.addEventListener('contextmenu', (e) => e.preventDefault());
  const off = vp.onMenu(open);
  return () => {
    off();
    for (const t of ['pointerdown', 'wheel']) window.removeEventListener(t, away, true);
    window.removeEventListener('blur', close);
    box.remove();
  };
}
