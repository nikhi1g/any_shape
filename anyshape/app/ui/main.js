// Boot: the store, the API, the panels and the viewport, wired to the application's events.
import * as store from './core/store.js';
import { h } from './core/dom.js';
import * as turns from './core/turn.js';
import { layout, setSize } from './shell/layout.js';
import * as topbar from './shell/topbar.js';
import * as tree from './shell/tree.js';
import * as palette from './shell/palette.js';
import * as inspector from './shell/inspector.js';
import * as bottom from './shell/bottom.js';
import { keys } from './shell/keys.js';
import * as commands from './shell/commands.js';
import * as native from './shell/native.js';
import { failure } from './core/api.js';
import { deed } from './core/words.js';

// ?mock runs the window on a fixture with no application behind it (screenshots, design work).
const MOCK = new URLSearchParams(location.search).has('mock');
const raw = MOCK ? await import('./core/mock.js') : await import('./core/api.js');

let inflight = 0;
// argv (as JSON) -> how many of the window's own reads of it are waiting for their log event
const reads = new Map();
const api = {
  ...raw,
  /** `cmd(argv, {read: true})` marks a read the window makes for itself; the console hides those. */
  async cmd(argv, opts = {}) {
    store.set('busy', ++inflight > 0);
    if (opts.read) {
      const k = JSON.stringify(argv.map(String));
      if (reads.size > 200) reads.clear();
      reads.set(k, (reads.get(k) || 0) + 1);
    }
    try {
      const p = raw.cmd(argv, opts);
      if (!opts.read && argv[0] !== 'view') turns.sent(p); // a view verb leaves the model alone
      const res = await p;
      // files a command reports (export, draw, print, report) go to the files tab
      const made = res.rows.map((r) => r.file || r.path).filter((p) => typeof p === 'string' && p.startsWith('out/'));
      if (made.length) {
        const known = new Map((store.get('files') || []).map((f) => [f.path, f]));
        for (const p of made) known.set(p.slice(4), { path: p.slice(4) });
        store.set('files', [...known.values()].slice(-1000));
      }
      return res;
    } finally {
      store.set('busy', --inflight > 0);
    }
  },
};

const $ = (id) => document.getElementById(id);
let viewport = null;

const toastEl = h('div', { id: 'toast', role: 'status' });
$('viewport').append(toastEl);
// What the current tool wants next, in the viewport's corner, as a CAD status line does.
const PROMPTS = {
  'sketch-rect': 'Drag a rectangle on the ground or a face, then move for height and click',
  'sketch-circle': 'Drag from the centre for the radius, then move for height and click',
  'sketch-poly': 'Click each corner; click the first or press Enter to close, then move for height and click',
  measure: 'Click a face, then a second face',
  align: 'Click a dot to line the parts up; click a part to pin it',
  mirror: ['Click a part first', 'Click an arrow to flip the part along it'],
  mate: ['Click a part first', 'Click a face of the selected part, then a face of another'],
  note: 'Click where the note goes',
  put: 'Click where it goes',
};
export function prompt(tool, selected) {
  const p = PROMPTS[tool];
  if (!p) return '';
  const text = Array.isArray(p) ? p[selected ? 1 : 0] : p;
  const name = commands.command(tool)?.label;  // the icon's name, so no tooltip is needed to learn it
  return `${name ? `${name}: ${text[0].toLowerCase()}${text.slice(1)}` : text}. Esc ends.`;
}
const promptEl = h('div', { id: 'prompt', role: 'status' });
$('viewport').append(promptEl);
const showPrompt = () => {
  promptEl.textContent = prompt(store.get('tool'), (store.get('selection')?.paths || []).length > 0);
  promptEl.hidden = !promptEl.textContent;
};
store.on('tool', showPrompt);
store.on('selection', showPrompt);
showPrompt();
let toastTimer = 0;
function toast(text, cls = 'error') {
  toastEl.textContent = text;
  toastEl.className = `show ${cls}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (toastEl.className = ''), 6000);
}

// After an undo or a redo what is still there stays selected; when all of it is gone (the copy a
// duplicate made), or a deleted part is back, the last selection that is whole again takes its place.
const picks = [];
store.on('selection', (s) => {
  if (!s?.paths?.length) return;
  picks.push(s.paths);
  picks.splice(0, picks.length - 20);
});
async function keepSelection(back) {
  await refresh();
  const there = (p) => p === '' || !!commands.nodeAt(ctx, p);
  const cur = store.get('selection')?.paths || [];
  const left = cur.filter(there);
  if (left.length ? left.length === cur.length : !cur.length && !back) return;
  ctx.select(left.length ? left : [...picks].reverse().find((ps) => ps.every(there)) || []);
}

const ctx = {
  store,
  api,
  get viewport() {
    return viewport;
  },
  /** Run a verb from a window control; a failure shows its message once. */
  async run(argv) {
    const res = await api.cmd(argv);
    if (res.code) toast(failure(res, argv));
    else if ((argv[0] === 'undo' || argv[0] === 'redo') && argv[1] !== '--peek') {
      // say what the step reverted, as the verb's row names it
      const r = (res.rows || []).find((x) => x._ === argv[0] && x.did);
      await keepSelection(/^(batch .*'remove |remove )/.test(r?.did || ''));
      if (r) toast(`${argv[0] === 'undo' ? 'Undid' : 'Redid'}: ${deed(r.did)}${r.by && r.by !== 'window' && r.by !== 'cli' ? ` (${r.by})` : ''}`, 'info');
    }
    return res;
  },
  select(paths, extra = {}) {
    store.set('selection', { paths, ...extra });
  },
  focus(path) {
    store.set('selection', { paths: [path] });
    return commands.atOnce(ctx, { op: 'focus', path }, () => viewport?.focus(path), ['view', 'focus', path]);
  },
  tab: (name, opts) => bottom.show(name, opts),
  /** Look straight at the selected face. */
  normalTo() {
    if (!viewport?.normalTo?.()) toast('Click a face first, then Shift N looks straight at it.', 'warn');
  },
  toast,
  /** Bring STEP and STL files in, each as a part: those given (dropped at `ev`), or the ones the person picks. */
  async importFiles(files, ev) {
    if (!files) {
      const pick = h('input', { type: 'file', accept: '.step,.stp,.stl', multiple: true });
      pick.addEventListener('change', () => ctx.importFiles([...pick.files]));
      return pick.click();
    }
    const at = ev && viewport?.landing?.(ev); // one file lands where it was let go; more stand beside each other
    const made = [];
    for (const f of files) {
      try {
        const path = await api.upload(f);
        const res = await ctx.run(['import', path, ...(at && files.length === 1 ? [`pos=${at.point.join(',')}`, `rot=${at.rot.join(',')}`] : [])]);
        const p = (res.rows || []).find((r) => r._ === 'added')?.path;
        if (p && !res.code) made.push(p);
      } catch (e) {
        toast(`${f.name}: ${e.message}`);
      }
    }
    if (made.length) ctx.select(made);
  },
  /** Whether a logged command was one of the window's own reads (each read is claimed once). */
  ownRead(argv) {
    const k = JSON.stringify(argv.map(String));
    const n = reads.get(k);
    if (!n) return false;
    if (n > 1) reads.set(k, n - 1);
    else reads.delete(k);
    return true;
  },
};

/** Cost of every node, as `tree` prices it (a line's cost shared among its instances, summed
 * upward); the whole design's is the bill's total, which adds shipping and tax. */
export function costsOf(treeRows, bomRows) {
  const costs = {};
  for (const r of treeRows) if (r._ === 'node' && r.path != null) costs[r.path === '/' ? '' : r.path] = r.cost_usd ?? null;
  const total = bomRows.find((r) => r._ === 'total');
  if (total?.total != null) costs[''] = total.total;
  return costs;
}

// The bill of materials once per revision, whoever set the scene; a newer revision waits its turn.
let bomRev = null;
let bomBusy = false;
async function loadBom() {
  if (bomBusy) return;
  bomBusy = true;
  try {
    while (store.get('scene') && store.get('scene').rev !== bomRev) {
      const s = store.get('scene');
      bomRev = s.rev;
      const b = await api.cmd(['bom'], { read: true });
      const t = await api.cmd(['tree'], { read: true });
      store.set('bom', { rev: s.rev, ...b });
      store.set('costs', costsOf(t.rows, b.rows));
    }
  } finally {
    bomBusy = false;
  }
}
store.on('scene', loadBom);
// the view says a thing once (the Mate tool's next step, why a mated part has no handle)
store.on('say', (m) => m && toast(m.res ? failure(m.res, m.argv) : m.text, m.res ? 'error' : m.cls));

// Scene: refetch on every `scene` event, coalesced.
let loading = null;
let again = false;
async function refresh() {
  if (loading) {
    again = true;
    return loading;
  }
  loading = (async () => {
    do {
      again = false;
      try {
        const done = turns.fetching();
        const s = await api.scene();
        if (s.rev !== store.get('scene')?.rev) store.set('scene', s);
        done();
      } catch (e) {
        toast(failure({ err: 'error code=offline msg="the application is not answering"' }));
      }
    } while (again);
  })();
  try {
    await loading;
  } finally {
    loading = null;
  }
}

native.mount(ctx);
layout(document.getElementById('app'), store);
topbar.mount($('top'), ctx);
tree.mount($('tree'), ctx);
palette.mount($('palette'), ctx);
inspector.mount($('inspector'), ctx);
bottom.mount($('bottom'), ctx);
keys(ctx);
commands.mount(ctx);

// the stream drops when the application stops; say so once, and catch up when it is back
let offline = false;
api.events((type) => {
  if (type === 'offline') {
    if (!offline) toast('Any Shape has stopped. Close this window and open the project again.');
    offline = true;
  } else {
    if (offline) refresh();
    offline = false;
    if (type === 'scene') refresh();
  }
});

// A palette item dropped on the viewport is the viewport's to place.
const vp = $('viewport');
vp.addEventListener('dragover', (e) => {
  if (['application/x-anyshape+json', 'Files'].some((t) => e.dataTransfer.types.includes(t))) e.preventDefault();
});
vp.addEventListener('drop', (e) => {
  if (e.dataTransfer.files?.length) {
    e.preventDefault();
    return ctx.importFiles([...e.dataTransfer.files], e);
  }
  const raw = e.dataTransfer.getData('application/x-anyshape+json');
  if (!raw) return;
  e.preventDefault();
  const item = JSON.parse(raw);
  if (ctx.land) ctx.land(item, e);
  else palette.place(item, ctx);
});

try {
  const { createViewport } = await import('./view/viewport.js');
  viewport = createViewport(vp, { store, api });
} catch (e) {
  vp.append(h('div', { class: 'vp-missing muted', title: String(e?.stack || e) }, 'The 3D view could not start.'));
  console.warn('viewport:', e);
}

if (viewport) {
  (await import('./view/viewcube.js')).mount(vp, ctx);
  for (const name of ['align', 'mirror', 'put', 'menu']) (await import(`./view/${name}.js`)).mount(vp, ctx);
  const { createSketchEditor } = await import('./view/sketch.js');
  ctx.sketch = createSketchEditor(vp, { store, api, viewport, refresh, toast, failure });
}

ctx.refresh = refresh;
turns.follow(refresh);
window.anyshape = ctx; // for the developer console and the shell's tests
await refresh();
// `anyshape open --sheet`: the model above, the sheet below it, half and half
if (new URLSearchParams(location.search).has('sheet')) {
  setSize('bottom', Math.round(window.innerHeight / 2));
  bottom.show('sheet', { reload: true });
}
document.body.dataset.ready = '1';
