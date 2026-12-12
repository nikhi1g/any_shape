// A hand sketch open for editing over the view: its lines, a glyph per constraint, its dimensions.
// All of it is drawn from the application's answer to `shape sketch NAME ID`; every edit is that
// verb again (add, set, del), solved and built there, one undo step each. Nothing is solved here.
//
// store `sketch`: {shape, id, path} asks for a sketch; the editor fills in state, dof, points, lines,
// free, conflict and constraints; null closes it.
import { len, shown } from '../core/dom.js';

const NS = 'http://www.w3.org/2000/svg';
const GLYPH = { horizontal: 'H', vertical: 'V', perpendicular: '⊥', parallel: '∥', equal: '=', coincident: '◦', fixed: '■' };
// The baseline's colours on this theme: blue can still move, the theme's ink (its black) is fully defined, red conflicts.
const COLOR = { 'under-defined': 'var(--accent)', 'fully defined': 'var(--fg-strong)', conflict: 'var(--danger)' };
const TEXT = { 'under-defined': 'Under-defined', 'fully defined': 'Fully defined', conflict: 'Conflict' };

const svgEl = (tag, attrs = {}, text) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) e.setAttribute(k, v);
  if (text != null) e.textContent = text;
  return e;
};
const num = (v) => String(+(+v).toFixed(2));
const inMm = (x, then) => then(+(x * len.mm).toFixed(6));

export function createSketchEditor(el, { store, api, viewport, refresh, toast, failure }) {
  const svg = svgEl('svg', { class: 'sk-svg' });
  const bar = document.createElement('div');
  bar.className = 'sk-bar';
  bar.hidden = true;
  el.append(svg, bar);
  let cur = null; // the store's sketch, plus sel: {lines: [], con: null}
  let drawn = '', busy = false;

  const lineOf = (c) => (c.line != null ? [c.line] : c.lines || []);
  /** The points a constraint touches, through its lines or directly. */
  function pointsOf(c) {
    const direct = c.points || (c.point != null ? [c.point] : []);
    return [...direct, ...lineOf(c).flatMap((i) => cur.lines[i] || [])];
  }

  function take(res) {
    const s = (res.rows || []).find((r) => r._ === 'sketch');
    if (!s) return false;
    const sel = cur.sel || { lines: [], con: null };
    const constraints = res.rows.filter((r) => r._ === 'constraint');
    const sig = JSON.stringify([s, constraints]);
    if (sig === cur.sig) return true; // read again and nothing changed: leave the field a person is typing in
    cur = { shape: cur.shape, id: cur.id, path: cur.path, state: s.state, dof: s.dof, plane: s.plane, offset: s.offset, points: s.points,
      lines: s.lines, free: s.free || [], conflict: s.conflict || '', constraints, sig,
      sel: { lines: sel.lines.filter((i) => i < s.lines.length), con: sel.con != null && sel.con < constraints.length ? sel.con : null } };
    store.set('sketch', cur);
    paintBar();
    draw();
    return true;
  }
  async function load() {
    if (!cur) return;
    const at = cur;
    const res = await api.cmd(['shape', 'sketch', cur.shape, cur.id], { read: true });
    if (cur !== at && !(cur && cur.shape === at.shape && cur.id === at.id)) return;
    if (!take(res)) close(); // the op is gone (undone, deleted): nothing to edit
  }
  /** One edit, one undo step: `shape sketch NAME ID add|set|del ...`, then the view catches up. */
  async function edit(...args) {
    if (!cur || busy) return null;
    busy = true;
    try {
      const argv = ['shape', 'sketch', cur.shape, cur.id, ...args.map(String)];
      const res = await api.cmd(argv);
      if (!cur) return res;
      if (!take(res)) toast(failure(res, argv)); // a refused edit says why; a conflict is shown on the sketch itself
      else { cur.sel.lines = []; paintBar(); draw(); }
      await refresh();
      return res;
    } finally {
      busy = false;
    }
  }
  function open(req) {
    cur = { shape: req.shape, id: req.id, path: req.path, sel: { lines: [], con: null } };
    bar.hidden = true;
    return load();
  }
  function close() {
    cur = null;
    drawn = '';
    svg.replaceChildren();
    bar.hidden = true;
    if (store.get('sketch')) store.set('sketch', null);
  }

  // -- the bar: state, one field, what the selection can become ---------------------------------
  function button(text, title, fn) {
    const b = document.createElement('button');
    b.textContent = text;
    b.title = title;
    b.onclick = fn;
    return b;
  }
  function field(label, value, commit) {
    const i = document.createElement('input');
    i.type = 'text';
    i.inputMode = 'decimal';
    i.className = 'sk-value';
    i.setAttribute('aria-label', label);
    i.placeholder = label;
    i.value = value;
    i.onkeydown = (e) => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      const v = Number(i.value);
      if (Number.isFinite(v)) commit(v); else toast(`${label}: a number, not ${JSON.stringify(i.value)}`);
    };
    return i;
  }
  const lengthOf = (i) => { const [a, b] = cur.lines[i].map((p) => cur.points[p]); return Math.hypot(b[0] - a[0], b[1] - a[1]); };
  function angleOf(i, j) { // counterclockwise from line i to line j, degrees: the solver's own measure
    const d = (k) => { const [a, b] = cur.lines[k].map((p) => cur.points[p]); return [b[0] - a[0], b[1] - a[1]]; };
    const [u, v] = [d(i), d(j)];
    return (Math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]) * 180) / Math.PI;
  }
  function paintBar() {
    if (!cur || !cur.state) { bar.hidden = true; return; }
    const { lines, con } = cur.sel, c = con == null ? null : cur.constraints[con];
    const chip = document.createElement('span');
    chip.className = 'sk-state';
    chip.dataset.state = cur.state;
    chip.style.color = COLOR[cur.state];
    chip.textContent = cur.state === 'conflict' ? `Conflict: ${cur.conflict}`
      : cur.state === 'under-defined' ? `${TEXT[cur.state]}, ${cur.dof} free` : TEXT[cur.state];
    const parts = [chip];
    if (c && c.value != null) {
      parts.push(c.type === 'angle' ? field('Angle, degrees', num(c.value), (v) => edit('set', con, v))
        : field(`Length, ${len.unit}`, shown(c.value), (x) => inMm(x, (v) => edit('set', con, v))));
    } else if (!c && lines.length === 1) {
      const has = cur.constraints.find((k) => k.type === 'distance' && k.line === lines[0]);
      parts.push(field(`Length, ${len.unit}`, shown(lengthOf(lines[0])), (x) => inMm(x, (v) => (has ? edit('set', has.n, v) : edit('add', `distance ${lines[0]} ${v}`)))));
    } else if (!c && lines.length === 2) {
      const [i, j] = lines;
      parts.push(field('Angle, degrees', num(angleOf(i, j)), (v) => edit('add', `angle ${i} ${j} ${v}`)),
        button('Equal', 'The two lines keep one length', () => edit('add', `equal ${i} ${j}`)),
        button('Parallel', 'The two lines stay parallel', () => edit('add', `parallel ${i} ${j}`)));
    }
    if (c) parts.push(button('Delete', `Remove ${c.words}`, () => edit('del', con)));
    parts.push(button('Done', 'Close the sketch (Escape)', close));
    bar.replaceChildren(...parts);
    bar.hidden = false;
    const f = bar.querySelector('input');
    if (f) { f.focus({ preventScroll: true }); f.select(); }
  }
  function select(what, i, e) {
    if (e) { e.preventDefault(); e.stopPropagation(); }
    if (what === 'con') cur.sel = { lines: [], con: cur.sel.con === i ? null : i };
    else {
      const ls = cur.sel.lines.includes(i) ? cur.sel.lines.filter((k) => k !== i) : [...cur.sel.lines, i].slice(-2);
      cur.sel = { lines: ls, con: null };
    }
    paintBar();
    draw();
  }

  // -- the drawing ------------------------------------------------------------------------------
  /** Drawn when the sketch or the selection changes, and after each frame of the view (the camera moved). */
  function draw() {
    if (!cur || !cur.state) return;
    const proj = viewport.planeProject(cur.path, cur.plane, cur.offset), r = el.getBoundingClientRect();
    const P = cur.points.map(([x, y]) => { const p = proj(x, y); return [p.x - r.left, p.y - r.top]; });
    const key = JSON.stringify([P.map((p) => p.map(Math.round)), cur.sel, cur.sig]);
    if (key === drawn) return;
    drawn = key;
    const bad = new Set(), badLines = new Set();
    for (const c of cur.constraints) if (c.conflict) { for (const p of pointsOf(c)) bad.add(p); for (const i of lineOf(c)) badLines.add(i); }
    const free = new Set(cur.free);
    const colorOf = (pts, i) => (i != null && badLines.has(i) ? COLOR.conflict
      : cur.state !== 'conflict' && pts.some((p) => free.has(p)) ? COLOR['under-defined']
        : cur.state === 'conflict' && pts.some((p) => bad.has(p)) && i == null ? COLOR.conflict : COLOR['fully defined']);
    const out = [];
    const mid = (i) => { const [a, b] = cur.lines[i].map((p) => P[p]); return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]; };
    const dir = (i) => { const [a, b] = cur.lines[i].map((p) => P[p]); const l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1; return [(b[0] - a[0]) / l, (b[1] - a[1]) / l]; };
    cur.lines.forEach(([a, b], i) => {
      const at = { x1: P[a][0], y1: P[a][1], x2: P[b][0], y2: P[b][1] };
      out.push(svgEl('line', { ...at, class: `sk-line${cur.sel.lines.includes(i) ? ' sel' : ''}`, stroke: colorOf([a, b], i), 'data-i': i,
        'data-state': badLines.has(i) ? 'conflict' : [a, b].some((p) => free.has(p)) && cur.state !== 'conflict' ? 'under-defined' : 'fully defined' }));
      const hit = svgEl('line', { ...at, class: 'sk-hit', 'data-line': i });
      hit.addEventListener('pointerdown', (e) => select('line', i, e));
      out.push(hit);
    });
    P.forEach((p, i) => out.push(svgEl('circle', { cx: p[0], cy: p[1], r: 3, class: 'sk-point', fill: colorOf([i]) })));
    // glyphs sit beside their line, in a row along it; dimensions on the other side
    const rows = new Map();
    const place = (k, at, d) => {
      const n = rows.get(k) || 0;
      rows.set(k, n + 1);
      return [at[0] - d[1] * 13 + d[0] * 18 * n, at[1] + d[0] * 13 + d[1] * 18 * n];
    };
    const mark = (c, at, text, cls) => {
      const g = svgEl('g', { class: `${cls}${cur.sel.con === c.n ? ' sel' : ''}${c.conflict ? ' conflict' : ''}`, 'data-n': c.n, 'data-type': c.type,
        transform: `translate(${at[0].toFixed(1)},${at[1].toFixed(1)})` });
      const w = Math.max(14, 7 * text.length + 6);
      g.append(svgEl('title', {}, c.words), svgEl('rect', { x: -w / 2, y: -8, width: w, height: 16, rx: 3 }), svgEl('text', { y: 4 }, text));
      g.addEventListener('pointerdown', (e) => select('con', c.n, e));
      out.push(g);
    };
    for (const c of cur.constraints) {
      const ls = lineOf(c);
      if (c.type === 'distance') {
        const [at, d] = ls.length ? [mid(ls[0]), dir(ls[0])] : [c.points.map((p) => P[p]).reduce((a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]), [1, 0]];
        mark(c, [at[0] + d[1] * 16, at[1] - d[0] * 16], num(c.value), 'sk-dim');
      } else if (c.type === 'angle') {
        const share = ls.length === 2 ? cur.lines[ls[0]].find((p) => cur.lines[ls[1]].includes(p)) : null;
        const at = share != null ? P[share] : mid(ls[0]);
        const m = ls.length === 2 ? mid(ls[1]) : at, n = mid(ls[0]);
        const b = [(m[0] + n[0]) / 2 - at[0], (m[1] + n[1]) / 2 - at[1]], l = Math.hypot(...b) || 1;
        mark(c, share != null ? [at[0] + (b[0] / l) * 26, at[1] + (b[1] / l) * 26] : place(`l${ls[0]}`, at, dir(ls[0])), `${num(c.value)}°`, 'sk-dim');
      } else if (ls.length) for (const i of ls) mark(c, place(`l${i}`, mid(i), dir(i)), GLYPH[c.type], 'sk-glyph');
      else { const p = pointsOf(c)[0]; mark(c, place(`p${p}`, [P[p][0] + 10, P[p][1] + 10], [0, 1]), GLYPH[c.type], 'sk-glyph'); }
    }
    svg.replaceChildren(...out);
  }

  // Keys while a sketch is open, before the window's own map: Delete removes the selected constraint
  // (not the part), Escape closes the sketch.
  function onKey(e) {
    if (!cur || e.metaKey || e.ctrlKey) return;
    const typing = e.target.closest?.('input, textarea, select, [contenteditable]');
    if (e.key === 'Escape') close();
    else if ((e.key === 'Delete' || e.key === 'Backspace') && !typing) { if (cur.sel && cur.sel.con != null) edit('del', cur.sel.con); }
    else return;
    e.preventDefault();
    e.stopPropagation();
  }
  window.addEventListener('keydown', onKey, true);
  const offs = [
    viewport.onFrame(draw),
    store.on('sketch', (v) => {
      if (v === cur) return;
      if (!v) return close();
      if (!v.state) open(v);
    }),
    store.on('scene', () => { if (cur && cur.state && !busy) load(); }), // undo, redo, an agent's edit: read it again
    store.on('tool', (t) => { if (cur && String(t || '').startsWith('sketch-')) close(); }),
  ];
  return {
    open, close, edit, select,
    get current() { return cur; },
    destroy() {
      close();
      window.removeEventListener('keydown', onKey, true);
      for (const off of offs) off();
      svg.remove();
      bar.remove();
    },
  };
}
