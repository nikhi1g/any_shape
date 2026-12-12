// Primitives and the library, both dragged into the view (or clicked, to place at the origin).
import { h, argValue } from '../core/dom.js';
import { icon } from './icons.js';
import { thumb } from './thumb.js';
import { freeName, together } from './commands.js';
import { resting } from '../view/sizing.js';

export const TYPE = 'application/x-anyshape+json';
export const PRIMITIVES = [
  ['box', { size: [20, 20, 20] }],
  ['cylinder', { d: 20, h: 20 }],
  ['sphere', { d: 20 }],
  ['cone', { d1: 20, d2: 0, h: 20 }],
  ['wedge', { size: [20, 20, 20] }],
  ['prism', { n: 6, d: 20, h: 20 }],
  ['torus', { d1: 30, d2: 8 }],
  ['text', { s: 'A', size: 10, h: 3 }],
];

const drag = (item, ctx) => ({
  draggable: 'true',
  ondragstart: (e) => {
    e.dataTransfer.setData(TYPE, JSON.stringify(item));
    e.dataTransfer.setData('text/plain', item.key || item.op);
    e.dataTransfer.effectAllowed = 'copy';
    ctx.dragged = item; // what the view shows under the pointer meanwhile
  },
  ondragend: () => (ctx.dragged = null),
});

export function mount(el, ctx) {
  const tiles = PRIMITIVES.map(([op, params]) => {
    const item = { type: 'primitive', op, params };
    return h('button', { class: 'ghost tile', 'data-op': op, title: `Click, then click where it goes; or drag it in. Shift-click adds it to the selected shape`, ...drag(item, ctx),
      onclick: (e) => { // a key press has no pointer to follow: the part goes beside what is there
        if (ctx.put && e.detail && !e.shiftKey && !e.altKey) ctx.put(item);
        else place(item, ctx, { into: e.shiftKey || e.altKey });
      } }, icon(op, 20), h('span', null, op));
  });

  let timer = 0;
  let seq = 0;
  const results = h('div', { class: 'scroll lib-list' });
  const search = h('input', { type: 'search', placeholder: 'Search parts to buy and real objects', 'aria-label': 'Search the library',
    oninput: () => {
      clearTimeout(timer);
      timer = setTimeout(find, 200);
    } });
  async function find() {
    const q = search.value.trim();
    el.classList.toggle('searching', !!q);
    const my = ++seq;
    if (!q) return results.replaceChildren();
    const res = await ctx.api.cmd(['lib', q, '--list'], { read: true }); // the list even for an exact key
    if (my !== seq) return; // a newer search replaced this one
    // `lib` rows: `part` and `ref` can be placed; `more` says how many were left out
    const items = res.rows.filter((r) => r.key && (r._ === 'part' || r._ === 'ref'));
    const more = res.rows.find((r) => r._ === 'more');
    results.replaceChildren(...(items.length ? items.map((r) => {
      const item = { type: 'lib', key: r.key, kind: r._ };
      return h('div', { class: 'lib-item', title: `${r.key}: drag into the view, or press Enter`, tabindex: 0, ...drag(item, ctx),
        onkeydown: (e) => e.key === 'Enter' && place(item, ctx),
        ondblclick: () => place(item, ctx) },
      thumb(r.key, true),
      h('span', { class: 'lib-name' }, r.name || r.key),
      h('span', { class: 'badge' }, r._ === 'ref' ? 'object' : r.category || 'part'));
    }) : [h('div', { class: 'empty' }, `Nothing in the library matches "${q}".`)]),
    ...(more ? [h('div', { class: 'empty' }, `${more.shown} of ${more.total}; add words to narrow.`)] : []));
  }

  el.append(h('div', { class: 'tiles' }, tiles), h('div', { class: 'head' }, search), results);
  ctx.store.on('tool', () => queueMicrotask(() => {
    for (const b of el.querySelectorAll('.tile')) b.classList.toggle('on', b.dataset.op === document.body.dataset.put);
  }));
  ctx.searchLibrary = () => search.focus();
}

/** Add an item with no drop point: a new part beside what is there, or with `into`, a feature of the
 * selected hand-built shape. */
let last = Promise.resolve(); // one after another: the next stands beside this one, under a name of its own
export function place(item, ctx, opts) { return (last = last.then(() => add(item, ctx, opts)).catch((e) => console.warn(e))); }
async function add(item, ctx, { into = false } = {}) {
  const { store } = ctx;
  const scene = store.get('scene');
  const nodes = new Map();
  if (scene?.root) (function walk(n) {
    nodes.set(n.path, n);
    n.children.forEach(walk);
  })(scene.root);
  const sel = nodes.get(store.get('selection')?.paths?.[0]);
  const zoom = nodes.get(store.get('zoom') || '');
  const parent = sel?.kind === 'assembly' ? sel.path : zoom?.kind === 'assembly' ? zoom.path : '';
  const kv = (params) => Object.entries(params).map(([k, v]) => `${k}=${argValue(v)}`);
  // a new part at the top level stands 10 mm to the +X side of what is there, on whole millimetres
  let lo = Infinity;
  let hi = -Infinity;
  if (!parent) for (const n of nodes.values()) if (n.props?.bbox?.length === 6) [lo, hi] = [Math.min(lo, n.props.bbox[0]), Math.max(hi, n.props.bbox[3])];
  const p = item.params || {};
  const half = (p.size?.[0] ?? p.d ?? p.d1 ?? 20) / 2;
  const at = hi > lo ? [`pos=${Math.ceil(hi + 10 + half)},0,0`] : [];

  if (item.type === 'primitive') {
    const shape = sel?.definition?.startsWith('shape:') ? sel.definition.slice(6) : null;
    if (into && shape) return ctx.run(['shape', 'add', shape, item.op, ...kv(item.params)]);
    const name = await freeName(ctx.api, scene?.root, item.op);
    return put(name, [['shape', 'new', name], ['shape', 'add', name, item.op, ...kv(resting(item.op, item.params))],
      ['add', parent || '/', name, `shape:${name}`, ...at]]);
  }
  if (item.type !== 'lib') return null;
  const name = await freeName(ctx.api, scene?.root, item.key.split(/[:/]/).pop());
  // a model's origin is where it mounts: drop rests it on the plane
  return put(name, [['add', parent || '/', name, item.key, ...at], ['drop', parent ? `${parent}/${name}` : name]]);

  async function put(name, lines) { // one undo step
    const path = parent ? `${parent}/${name}` : name, r = await ctx.run(together(lines));
    if (r.code) return;
    ctx.select([path]);
    ctx.viewport?.reveal?.(path);
    const has = (n) => n.path === path || (n.children || []).some(has);
    for (let i = 0; i < 40 && !has(store.get('scene').root); i++) await new Promise((f) => setTimeout(f, 25));
  }
}
