// The window's actions, each once: what it is called, its key, when it applies and the verb it sends.
// The toolbar (shell/topbar.js), the keys (shell/keys.js) and the command palette (Cmd K, here) all
// read this list, so a button, a key and a palette row cannot disagree.
import { h, splitArgs } from '../core/dom.js';
import { turn } from '../core/turn.js';
import { euler } from './inspector.js';

const MAX = 12;

// -- what the actions act on ---------------------------------------------------------------------
/** The selected paths, without a part whose assembly is selected too. */
export function selected(ctx) {
  const ps = [...new Set(ctx.store.get('selection')?.paths || [])];
  return ps.filter((p) => !ps.some((q) => q !== p && (q === '' || p.startsWith(`${q}/`))));
}
export function nodeAt(ctx, path) {
  let n = ctx.store.get('scene')?.root;
  for (let at = ''; n && n.path !== path;) {
    n = (n.children || []).find((c) => path === c.path || path.startsWith(`${c.path}/`));
    if (!n || n.path === at) return null;
    at = n.path;
  }
  return n || null;
}
const nodes = (ctx) => selected(ctx).map((p) => nodeAt(ctx, p)).filter(Boolean);
/** The name of the hand shape a node uses, or null for a code part, a bought part or an assembly. */
export const shapeOf = (n) => (String(n?.definition || '').startsWith('shape:') ? n.definition.slice(6) : null);
const some = (ctx) => selected(ctx).some((p) => p !== '');
const hand = (ctx) => { const ns = nodes(ctx); return ns.length > 0 && ns.every(shapeOf); };

const quote = (s) => (/^[\w@%+=:,./-]+$/.test(s) ? s : `'${String(s).replace(/'/g, `'"'"'`)}'`);
/** Several verbs as one command and one undo step; a single one is sent as it is. */
export function together(lines) {
  return lines.length === 1 ? lines[0] : ['batch', '--one-step', '--', ...lines.map((a) => a.map((x) => quote(String(x))).join(' '))];
}
const given = new Set(); // names handed out whose part the window has not seen yet
/** BASE1, BASE2...: the first that no part and no shape has, the shapes no part uses any more included. */
export async function freeName(api, root, base) {
  const taken = new Set(), b = base.replace(/[^A-Za-z0-9_-]+/g, '_');
  (function walk(n) {
    if (!n) return;
    taken.add(n.name);
    given.delete(n.name);
    if (String(n.definition || '').startsWith('shape:')) taken.add(n.definition.slice(6));
    (n.children || []).forEach(walk);
  })(root);
  for (const r of (await api.cmd(['shape', 'list'], { read: true }))?.rows || []) if (r._ === 'shape') taken.add(r.name);
  let i = 1;
  while (taken.has(`${b}${i}`) || given.has(`${b}${i}`)) i++;
  given.add(`${b}${i}`);
  return `${b}${i}`;
}
const each = (ctx, fn) => ctx.run(together(selected(ctx).filter((p) => p !== '').map(fn)));

// -- copy, paste, duplicate ----------------------------------------------------------------------
let clip = { paths: [], n: 0 };
let repeat = null; // the last duplicate: [{path, from: [x, y, z]}], so a second one repeats the move made since
const r3 = (v) => +v.toFixed(3) + 0;
const at = (n) => (n?.local?.length === 16 ? [n.local[3], n.local[7], n.local[11]] : [0, 0, 0]);
const made = (res) => (res?.rows || []).filter((r) => r._ === 'duplicated' && r.path).map((r) => r.path);

async function duplicate(ctx, paths, place) {
  const res = await ctx.run(together(paths.map((p) => {
    const pos = place(p);
    return ['duplicate', p, ...(pos ? [`pos=${pos.map(r3).join(',')}`] : [])];
  })));
  const now = made(res);
  if (now.length) ctx.select(now);
  return now;
}
/** Cut takes the parts out and keeps how they stood: the next paste puts them back, the ones after make copies. */
async function cut(ctx) {
  const kept = nodes(ctx).map((n) => ({ path: n.path, use: n.definition, pos: at(n).map(r3), rot: euler(n.local).map(r3) }));
  const r = await each(ctx, (p) => ['remove', p]);
  if (r?.code) return;
  clip = { paths: kept.map((k) => k.path), n: 0, cut: kept };
  ctx.select([]);
}
const pastes = (ctx) => !!clip.cut || clip.paths.some((p) => nodeAt(ctx, p));
/** Beside the original, and each further paste one step further along. */
async function paste(ctx) {
  const back = clip.cut?.filter((k) => !nodeAt(ctx, k.path)); // one that undo brought back is copied
  clip.cut = null;
  if (back?.length) {
    const r = await ctx.run(together(back.map((k) => ['add', k.path.split('/').slice(0, -1).join('/') || '/', k.path.split('/').pop(), k.use,
      `pos=${k.pos.join(',')}`, `rot=${k.rot.join(',')}`])));
    if (r?.code) clip.cut = back;
    else ctx.select(clip.paths);
    return r;
  }
  const k = ++clip.n;
  return duplicate(ctx, clip.paths, (p) => {
    const size = nodeAt(ctx, p)?.props?.size;
    if (k === 1 || !size) return null; // the verb's own place: beside the original
    const [x, y, z] = at(nodeAt(ctx, p));
    return [x + k * (size[0] + 10), y, z];
  });
}
async function duplicateRepeat(ctx) {
  const paths = selected(ctx).filter((p) => p !== '');
  const was = repeat && repeat.length === paths.length && repeat.every((r) => paths.includes(r.path)) ? new Map(repeat.map((r) => [r.path, r.from])) : new Map();
  const from = paths.map((p) => at(nodeAt(ctx, p)));
  const now = await duplicate(ctx, paths, (p) => {
    const here = at(nodeAt(ctx, p)), w = was.get(p) || here;
    return here.map((v, i) => 2 * v - w[i]);
  });
  repeat = now.map((path, i) => ({ path, from: from[i] }));
}

const holeArgv = (ctx, hole) => {
  const op = ctx.store.get('selection')?.op; // one feature of the shape is open in the inspector
  return op && nodes(ctx).length === 1 ? ['shape', 'edit', shapeOf(nodes(ctx)[0]), op, `hole=${hole}`]
    : together([...new Set(nodes(ctx).map(shapeOf))].map((n) => ['shape', 'set', n, `hole=${hole}`]));
};
const tool = (id, label, key, extra) => ({ id, label, key, tool: id, now: true, run: (ctx) => ctx.store.set('tool', id), ...extra });
const button = (label) => () => document.querySelector(`[aria-label^="${label}"]`)?.click();
/** A view action the window does itself (`now`), then its verb, so the log shows it; the verb's event `d` is not done again. */
export async function atOnce(ctx, d, now, argv) {
  const forget = ctx.viewport?.own?.(d);
  try { now(); } catch { /* the verb says why */ }
  const r = await ctx.run(argv);
  if (r?.code) forget?.();
  return r;
}
function look(ctx, id) {
  if (id !== 'fit') return atOnce(ctx, { op: 'camera', view: id }, () => ctx.viewport?.camera?.(id), ['view', 'camera', id]);
  const paths = selected(ctx).filter((p) => p !== '');
  return atOnce(ctx, { op: 'fit', paths }, () => ctx.viewport?.fit?.(paths), ['view', 'fit', ...paths]);
}
const input = (id, kind, label) => ({ id, label: `Input: ${label}`, words: 'pointer device', now: true, on: (ctx) => ctx.store.get('input') === kind, run: (ctx) => ctx.store.set('input', kind) });

/**
 * One row per action: {id, label, key, also, argv(ctx) or run(ctx), when(ctx)}. `key` reads as it is
 * shown: 'Cmd C' (Cmd or Ctrl), 'Ctrl H' (Ctrl only), 'Shift I', 'D'. `when` false greys a button and
 * leaves the key alone; `needs` says in Help what it waits for and `words` what else a person calls it.
 * An action waits for the commands before it, except one marked `now`, which changes no part. `sketch: true` acts by key only while a
 * sketch tool is on. `on(ctx)` marks the one in use of several that exclude each other.
 */
export const COMMANDS = [
  { id: 'undo', label: 'Undo', key: 'Cmd Z', argv: () => ['undo'] },
  { id: 'redo', label: 'Redo', key: 'Shift Cmd Z', also: ['Cmd Y'], argv: () => ['redo'] },
  { id: 'import', label: 'Import a STEP or STL file', key: 'Shift Cmd I', words: 'open load file model cad', run: (ctx) => ctx.importFiles() },
  { id: 'cut', label: 'Cut', key: 'Cmd X', needs: 'Select a hand-built part', when: hand, run: cut },
  { id: 'copy', label: 'Copy', key: 'Cmd C', when: some, run: (ctx) => { clip = { paths: selected(ctx).filter((p) => p !== ''), n: 0 }; } },
  { id: 'paste', label: 'Paste', key: 'Cmd V', needs: 'Copy a part first', when: pastes, run: paste },
  { id: 'duplicate', label: 'Duplicate and repeat', key: 'Cmd D', words: 'clone repeat pattern array', when: some, run: duplicateRepeat },
  { id: 'delete', label: 'Delete', key: 'Delete', words: 'remove erase', also: ['Backspace'], when: some, run: async (ctx) => {
    const r = await each(ctx, (p) => ['remove', p]);
    if (!r?.code) ctx.select([]);
  } },
  { id: 'selectAll', label: 'Select all', key: 'Cmd A', run: (ctx) => {
    const root = ctx.store.get('scene')?.root, hidden = ctx.store.get('hidden') || new Set();
    if (root) ctx.select(root.children.length ? root.children.map((c) => c.path).filter((p) => !hidden.has(p)) : ['']);
  } },
  { id: 'group', label: 'Group', key: 'Cmd G', words: 'combine union merge join cut subtract', needs: 'Select two or more hand-built parts', when: (ctx) => selected(ctx).length > 1 && hand(ctx), run: async (ctx) => {
    const r = await ctx.run(['group', ...selected(ctx)]);
    const p = !r?.code && (r.rows || []).find((x) => x._ === 'grouped' && x.path)?.path;
    if (p) ctx.select([p]);
  } },
  { id: 'ungroup', label: 'Ungroup', key: 'Shift Cmd G', words: 'split separate', needs: 'Select a group', when: (ctx) => selected(ctx).length === 1 && !!nodes(ctx)[0]?.meta?.group, run: async (ctx) => {
    const r = await ctx.run(['ungroup', selected(ctx)[0]]);
    if (!r?.code) ctx.select((r.rows || []).filter((x) => x._ === 'ungrouped' && x.path).map((x) => x.path));
  } },
  tool('align', 'Align', 'L', { words: 'centre center line', needs: 'Select two or more parts', when: (ctx) => selected(ctx).length > 1 }),
  tool('mirror', 'Mirror', 'M', { words: 'flip reflect', when: some }),
  { id: 'drop', label: 'Drop to the plane', key: 'D', words: 'floor ground workplane rest', when: some, argv: (ctx) => ['drop', ...selected(ctx).filter((p) => p !== '')] },
  { id: 'hole', label: 'Hole', key: 'H', words: 'cut subtract negative', needs: 'Select a hand-built part', when: hand, argv: (ctx) => holeArgv(ctx, true) },
  { id: 'solid', label: 'Solid', key: 'S', words: 'fill', needs: 'Select a hand-built part', when: hand, argv: (ctx) => holeArgv(ctx, false) },
  { id: 'glass', label: 'See-through', key: 'T', words: 'transparent xray', when: some, run: (ctx) => {
    const now = new Set(ctx.store.get('glass') || []), ps = selected(ctx), all = ps.every((p) => now.has(p));
    for (const p of ps) all ? now.delete(p) : now.add(p);
    ctx.store.set('glass', now);
    return ctx.run(['view', 'glass', ...now]);
  } },
  { id: 'hide', label: 'Hide', key: 'Ctrl H', words: 'invisible', when: some, run: (ctx) => {
    const ps = selected(ctx);
    ctx.store.set('hidden', new Set([...(ctx.store.get('hidden') || []), ...ps]));
    ctx.select([]);
    return ctx.run(['view', 'hide', ...ps]);
  } },
  { id: 'showAll', label: 'Show all', key: 'Shift Ctrl H', needs: 'Nothing is hidden', when: (ctx) => (ctx.store.get('hidden')?.size || 0) > 0, run: (ctx) => {
    ctx.store.set('hidden', new Set());
    return ctx.run(['view', 'show']);
  } },
  { id: 'isolate', label: 'Isolate', key: 'Shift I', words: 'only alone', when: some, argv: (ctx) => ['view', 'isolate', ...selected(ctx)] },
  { id: 'lock', label: 'Lock', key: 'Cmd L', words: 'unlock freeze', when: some, argv: (ctx) => [nodes(ctx).every((n) => n.locked || n.meta?.locked) ? 'unlock' : 'lock', ...selected(ctx)] },
  tool('select', 'Select', 'V'),
  tool('sketch-rect', 'Sketch rectangle', 'S', { sketch: true }),
  tool('sketch-circle', 'Sketch circle', 'C', { sketch: true }),
  tool('sketch-poly', 'Sketch polygon', 'Y', { sketch: true }),
  tool('measure', 'Measure', 'I', { words: 'ruler distance length' }),
  tool('mate', 'Mate', 'J', { words: 'attach joint connect' }),
  tool('note', 'Note', 'N', { words: 'comment' }),
  { id: 'fit', label: 'Fit', key: 'F', words: 'zoom frame', now: true, run: (ctx) => look(ctx, 'fit') },
  { id: 'iso', label: 'Iso view', key: '0', now: true, run: (ctx) => look(ctx, 'iso') },
  { id: 'front', label: 'Front view', key: '1', now: true, run: (ctx) => look(ctx, 'front') },
  { id: 'top', label: 'Top view', key: '7', now: true, run: (ctx) => look(ctx, 'top') },
  { id: 'right', label: 'Right view', key: '3', now: true, run: (ctx) => look(ctx, 'right') },
  { id: 'normal', label: 'Look straight at the selected face', key: 'Shift N', now: true, run: (ctx) => ctx.normalTo() },
  input('inputAuto', 'auto', 'Automatic'),
  input('inputTrackpad', 'trackpad', 'Trackpad'),
  input('inputMouse', 'mouse', 'Mouse'),
  { id: 'section', label: 'Section', key: 'X', words: 'cut inside', now: true, run: button('Section') },
  { id: 'explode', label: 'Explode', key: 'Shift E', now: true, run: button('Explode') },
  { id: 'find', label: 'Find a part', key: '/', words: 'search', now: true, run: (ctx) => ctx.findPart?.() },
  { id: 'library', label: 'Search the library', key: 'Shift L', words: 'buy screw motor bearing', now: true, run: (ctx) => ctx.searchLibrary?.() },
  { id: 'help', label: 'Help', key: '?', now: true, run: (ctx) => ctx.palette?.(true) },
];
/** What the pointer and the arrows do in the view: in Help beside the actions, and nothing to run. */
const GESTURES = [
  ['Move a part', 'drag it'], ['Move a copy', 'Alt drag'], ['Nudge one snap step', 'arrows'], ['Nudge ten snap steps', 'Shift arrows'],
  ['Raise or lower', 'Ctrl Up, Ctrl Down'], ['Size a part', 'drag a square'], ['Size evenly', 'Shift drag a square'], ['Size about the centre', 'Alt drag a square'],
  ['Type a size, height or angle', 'click its number'], ['Lift off the plane', 'drag the cone'], ['Turn', 'drag a curved arrow'], ['Turn in steps of 45 degrees', 'Shift drag the arrow'],
  ['Add to or take from the selection', 'Shift click'], ['Fit a part, or everything', 'double click it, or empty space'], ['Cancel', 'Escape'],
];
const BY_DEVICE = { // the gestures of the scheme in use (view/input.js)
  trackpad: [['Orbit the view', 'drag empty space'], ['Select by box', 'Shift drag empty space'], ['Zoom the view', 'two fingers, or pinch'],
    ['Pan the view', 'Space drag, or Shift and two fingers'], ['Menu of actions', 'two-finger tap']],
  mouse: [['Orbit the view', 'right drag'], ['Select by box', 'drag empty space'], ['Zoom the view', 'wheel'],
    ['Pan the view', 'middle drag, or Shift right drag'], ['Menu of actions', 'right click']],
};
const byId = new Map(COMMANDS.map((c) => [c.id, c]));
export const command = (id) => byId.get(id) || null;
export const enabled = (ctx, id) => { const c = command(id); return !!c && (!c.when || !!c.when(ctx)); };
/** Run an action by id: what its button, its key and its palette row all do. */
export function act(ctx, id) {
  const c = command(id);
  if (!c) return null;
  const go = () => (c.when && !c.when(ctx) ? null : c.run ? c.run(ctx) : ctx.run(c.argv(ctx)));
  return c.now ? go() : turn(go);
}

/** Whether a key press is the one `spec` names. */
export function pressed(spec, e) {
  const want = spec.split(' '), k = want.pop().toLowerCase();
  const cmd = want.includes('Cmd'), ctrl = want.includes('Ctrl');
  const mod = cmd ? e.metaKey || e.ctrlKey : ctrl ? e.ctrlKey && !e.metaKey : !e.metaKey && !e.ctrlKey;
  return mod && !e.altKey && e.key.toLowerCase() === k && (/^[a-z0-9]$|^[a-z]{2,}$/.test(k) ? e.shiftKey === want.includes('Shift') : true);
}

// -- the command palette: every action, every part by name, and any verb typed in full -------------
function actions(ctx) {
  const a = [
    ...COMMANDS.filter((c) => c.id !== 'help').map((c) => ({ label: c.label, key: c.key, words: c.words, off: c.when && !c.when(ctx) ? c.needs || 'Select a part first' : '', run: () => act(ctx, c.id) })),
    ...[...GESTURES, ...BY_DEVICE[ctx.store.get('scheme')] || BY_DEVICE.trackpad].map(([label, key]) => ({ label, key, run: () => {} })),
    { label: 'Run checks', argv: ['check'], tab: 'findings' },
    { label: 'Export the selection or everything', argv: () => ['export', ...selected(ctx).slice(0, 1)], tab: 'files' },
    { label: 'Draw the selection or every part', argv: () => ['draw', selected(ctx)[0] || '--all'], tab: 'files' },
    { label: 'Write the report', run: () => ctx.writeReport() },
    // the Mac app's own menu items (shell/native.js)
    ...(ctx.store.get('menus') || []).map(({ title, key }) => ({ label: title.replace(/\.\.\.$/, ''), key,
      run: () => window.webkit.messageHandlers.anyshape.postMessage({ op: 'menu', title }) })),
  ];
  for (const [id, label] of [['findings', 'Findings'], ['bom', 'Bill of materials'], ['console', 'Console'], ['notes', 'Notes'], ['sheet', 'Report'], ['files', 'Files']]) {
    a.push({ label: `Show ${label}`, run: () => ctx.tab(id) });
  }
  return a;
}

/** Subsequence match, scored: earlier, tighter and word-start hits rank higher. */
export function score(q, text) {
  if (!q) return 1;
  const t = text.toLowerCase();
  let s = 0;
  let last = -1;
  for (const ch of q.toLowerCase()) {
    const j = t.indexOf(ch, last + 1);
    if (j < 0) return 0;
    s += (j === last + 1 ? 3 : 1) + (j === 0 || /[\s/_:.-]/.test(t[j - 1]) ? 2 : 0);
    last = j;
  }
  return s / (1 + t.length / 40);
}

/** As good as a match at the start of the label, when `q` starts one of the other words for it. */
const called = (q, words) => (q.trim() && (words || '').split(' ').some((w) => w.startsWith(q.trim().toLowerCase())) ? 3 * q.trim().length + 1 : 0);

export function mount(ctx) {
  const input = h('input', { type: 'text', placeholder: 'Action, part, or any verb', 'aria-label': 'Command', spellcheck: 'false', autocomplete: 'off' });
  const list = h('div', { class: 'cp-list', role: 'listbox' });
  const box = h('div', { class: 'cp', role: 'dialog', 'aria-label': 'Command palette' }, input, list);
  const veil = h('div', { class: 'cp-veil', hidden: true, onmousedown: (e) => e.target === veil && close() }, box);
  document.body.append(veil);
  let items = [];
  let at = 0;
  let verbs = null; // the names of the verbs there are, read when the palette first opens
  const readVerbs = async () => {
    const names = (await ctx.api.cmd(['--help'], { read: true })).rows.filter((r) => r._ === 'verb').map((r) => r.name);
    if (names.length) { verbs = new Set(names); if (!veil.hidden) paint(); }
  };
  let help = false; // opened by Help: all of it, to read through or search

  function candidates(q) {
    const out = actions(ctx).map((x) => ({ ...x, s: Math.max(score(q, x.label), called(q, x.words)) * (x.off && !help ? 0.8 : 1) })).filter((x) => q || help || !x.off);
    const root = ctx.store.get('scene')?.root;
    if (root && q) (function walk(n) {
      if (n.path) out.push({ label: n.path, hint: n.kind, s: score(q, n.path) * 0.9, run: () => ctx.focus(n.path) });
      n.children.forEach(walk);
    })(root);
    const hits = out.filter((x) => x.s > 0).sort((a, b) => b.s - a.s).slice(0, help && !q ? Infinity : MAX);
    // a verb typed in full: in the palette alone, and only one there is
    const verb = q.trim().replace(/^anyshape\s+/, '').split(/\s/)[0];
    if (!help && verb && (!verbs || verbs.has(verb)) && (!hits.length || /\s/.test(q.trim()))) hits.push(
      { label: `anyshape ${q.trim()}`, hint: 'run', verb: true, argv: splitArgs(q.trim().replace(/^anyshape\s+/, '')) });
    return hits;
  }

  function paint() {
    items = candidates(input.value);
    at = Math.min(at, Math.max(0, items.length - 1));
    list.replaceChildren(...items.map((x, i) => h('div', { class: ['cp-item', i === at && 'on', x.verb && 'verb', x.off && 'off'], role: 'option', title: x.off || null,
      'aria-selected': i === at ? 'true' : 'false', onmousemove: () => at !== i && ((at = i), paint()), onclick: () => pick(i) },
    h('span', { class: x.verb ? 'mono' : '' }, x.label), h('span', { class: 'spacer' }), x.off ? h('span', { class: 'muted' }, x.off) : null,
    x.key ? h('span', { class: 'kbd' }, x.key) : x.hint ? h('span', { class: 'muted' }, x.hint) : null)));
  }

  async function pick(i) {
    const x = items[i];
    if (!x || x.off) return; // it stays open and says what the action waits for
    close();
    if (x.run) return x.run();
    const argv = typeof x.argv === 'function' ? x.argv() : x.argv;
    if (x.verb) ctx.tab('console');
    const r = await ctx.run(argv);
    if (!r.code && x.tab) ctx.tab(x.tab, { reload: true });
  }

  let back = null;
  function open(all) {
    help = !!all;
    if (!help && !verbs) readVerbs();
    input.placeholder = help ? 'Find an action, a tool or a key' : 'Action, part, or any verb';
    back = document.activeElement;
    veil.hidden = false;
    input.value = '';
    at = 0;
    paint();
    input.focus();
  }
  function close() {
    veil.hidden = true;
    back?.focus?.();
  }
  input.addEventListener('input', () => ((at = 0), paint()));
  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      at = (at + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % Math.max(1, items.length);
      paint();
    } else if (e.key === 'Enter') pick(at);
    else if (e.key === 'Escape') close();
    else return;
    e.preventDefault();
    e.stopPropagation();
  });
  ctx.palette = (all) => (veil.hidden ? open(all) : close());
}
