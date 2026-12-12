// What the window (macos/AnyShape.swift) and the page tell each other. In a browser there is no window:
// `pointers`, `settings` and `menus` (the app's own items, for Help) stay unset and the page keeps its own ways.
//   window to page: window.anyshapeShell = {pointers: ['trackpad', 'mouse'], settings: {...}}, there before
//     the page loads; an `anyshape-shell` event after each change. Read here into the store's `pointers`
//     and `settings`: store.get('pointers'), store.on('pointers', fn).
//   page to window: {op: 'menu', title}: such an item, chosen in Help; {op: 'actions', list, on, tool}: the registry, once, for the menus; then the ids that
//     apply now and those in use (the tool in hand, the pointing device chosen), whenever either changes.
import { later, len } from '../core/dom.js';
import { COMMANDS, act, enabled } from './commands.js';

export function mount(ctx) {
  const { store } = ctx;
  const read = () => {
    for (const k of ['pointers', 'settings', 'menus']) {
      const v = window.anyshapeShell?.[k];
      if (v && JSON.stringify(v) !== JSON.stringify(store.get(k))) store.set(k, v);
    }
  };
  window.addEventListener('anyshape-shell', read);
  const system = window.matchMedia('(prefers-color-scheme: light)');
  const look = () => {
    const a = store.get('settings')?.appearance;
    const now = a === 'light' || (a === 'system' && system.matches) ? 'light' : 'dark', root = document.documentElement;
    const inch = store.get('settings')?.units === 'inch';
    // the 3D view takes its colours once, and every panel its unit
    if (ctx.viewport && (root.dataset.theme !== now || inch !== (len.unit === 'in'))) return location.reload();
    Object.assign(len, inch ? { unit: 'in', mm: 25.4 } : { unit: 'mm', mm: 1 });
    root.dataset.theme = now;
    const bg = getComputedStyle(root).getPropertyValue('--bg').trim();
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', bg); // the title bar's
  };
  store.on('settings', look);
  system.addEventListener('change', look);
  read();

  ctx.act = (id) => act(ctx, id); // a menu item chosen
  const bridge = window.webkit?.messageHandlers?.anyshape;
  if (!bridge) return;
  document.documentElement.classList.add('in-window'); // the title bar names the project
  let was = '';
  const tell = later(() => {
    const now = { on: COMMANDS.filter((c) => enabled(ctx, c.id)).map((c) => c.id),
      marked: COMMANDS.filter((c) => (c.on ? c.on(ctx) : c.tool && c.tool === store.get('tool'))).map((c) => c.id) };
    if (JSON.stringify(now) === was) return;
    was = JSON.stringify(now);
    bridge.postMessage({ op: 'actions', ...now });
  });
  bridge.postMessage({ op: 'actions', list: COMMANDS.map(({ id, label, key }) => ({ id, label, key: key || '' })) });
  for (const k of ['selection', 'scene', 'hidden', 'tool', 'input']) store.on(k, tell);
  tell();
}
