// The design tree: search, zoom into any level, hide, and each node's mass and cost.
import { h, fmt, later } from '../core/dom.js';
import { icon } from './icons.js';
import { hover } from './thumb.js';

// ponytail: rows are real DOM nodes, capped here. A 400 joint arm is about 2000 rows and fine;
// past the cap, rows beyond it are not drawn. Upgrade path: a windowed list (fixed row height).
const MAX_ROWS = 4000;
const SEV = { error: 0, warn: 1, info: 2 };

export function mount(el, ctx) {
  const { store } = ctx;
  const open = new Set(store.pref('tree.open', []));
  const closed = new Set(store.pref('tree.closed', []));
  let query = '';

  const search = h('input', { type: 'search', placeholder: 'Find a part', 'aria-label': 'Find a part',
    oninput: () => {
      query = search.value.trim().toLowerCase();
      schedule();
    },
    onkeydown: (e) => {
      if (e.key === 'Escape') {
        search.value = '';
        query = '';
        schedule();
        list.focus();
      }
      if (e.key === 'ArrowDown') list.focus();
    } });
  const crumbs = h('nav', { class: 'crumbs', 'aria-label': 'Zoom level' });
  const list = h('div', { class: 'scroll tree-list', tabindex: 0, role: 'tree', onkeydown: keys });
  el.append(h('div', { class: 'head' }, search), crumbs, list);
  const pic = hover(document.body, (p) => list.querySelector(`.row[data-path="${CSS.escape(p)}"]`)); // outside the panel's clip
  list.addEventListener('mouseleave', pic.hide);

  const schedule = later(() => (render(), pic.keep()));
  for (const k of ['scene', 'selection', 'hidden', 'costs', 'zoom']) store.on(k, schedule);
  // a part selected elsewhere (the view, a finding, the palette) is shown: its levels open, its row in sight
  let reveal = false;
  store.on('selection', (sel) => {
    const p = sel?.paths?.[0];
    if (!p || list.querySelector(`.row[data-path="${CSS.escape(p)}"]`)) return;
    const zoom = store.get('zoom') || '';
    if (zoom && p !== zoom && !p.startsWith(zoom + '/')) store.set('zoom', '');
    const segs = p.split('/');
    for (let i = 1; i < segs.length; i++) {
      const a = segs.slice(0, i).join('/');
      closed.delete(a);
      open.add(a);
    }
    reveal = true;
  });

  const index = () => {
    const m = new Map();
    const root = store.get('scene')?.root;
    if (root) (function walk(n, parent) {
      m.set(n.path, { n, parent });
      for (const c of n.children) walk(c, n.path);
    })(root, null);
    return m;
  };

  const isOpen = (n, depth) => (open.has(n.path) ? true : closed.has(n.path) ? false : depth < 1);
  function toggle(path, depth, n) {
    if (isOpen(n, depth)) {
      open.delete(path);
      closed.add(path);
    } else {
      closed.delete(path);
      open.add(path);
    }
    store.savePref('tree.open', [...open].slice(-500));
    store.savePref('tree.closed', [...closed].slice(-500));
    schedule();
  }

  let visible = []; // paths in display order, for the arrow keys
  function render() {
    const scene = store.get('scene');
    const root = scene?.root;
    const zoom = store.get('zoom') || '';
    const idx = index();
    const top = idx.get(zoom)?.n || root;
    if (top && top.path !== zoom) store.set('zoom', top.path);

    // breadcrumb: the project, then each level down to the zoom
    const parts = zoom ? zoom.split('/') : [];
    crumbs.replaceChildren(
      ...[root?.name || scene?.project?.name || 'design', ...parts].flatMap((p, i) => {
        const path = parts.slice(0, i).join('/');
        const b = h('button', { class: ['ghost', 'crumb', path === zoom && 'here'], title: 'Zoom to this level',
          onclick: () => store.set('zoom', path) }, i === 0 ? scene?.project?.name || p : p);
        return i ? [h('span', { class: 'muted' }, '/'), b] : [b];
      }));

    if (!top) {
      list.replaceChildren(h('div', { class: 'empty' }, 'Waiting for the design.'));
      return;
    }
    if (!top.children.length && top.kind === 'assembly') {
      list.replaceChildren(h('div', { class: 'empty' },
        h('b', null, 'Nothing here yet.'), h('br'),
        'Pick a shape below, then click where it goes.'));
      return;
    }

    const sel = new Set(store.get('selection')?.paths || []);
    const hidden = store.get('hidden') || new Set();
    const costs = store.get('costs') || {};
    // made and bought leaves without a price, counted up the tree, so no sum reads as complete when it is not
    const unpriced = new Map();
    if (Object.keys(costs).length) (function count(n) {
      let k = !n.children.length && (n.kind === 'made' || n.kind === 'bought') && costs[n.path] == null && !n.meta?.loose ? 1 : 0;
      for (const c of n.children) k += count(c);
      if (k) unpriced.set(n.path, k);
      return k;
    })(root);
    const worst = new Map();
    for (const f of scene.findings || []) {
      const p = f.path || '';
      if (!worst.has(p) || SEV[f.severity] < SEV[worst.get(p)]) worst.set(p, f.severity);
    }

    // search keeps every match and the ancestors that lead to it
    let keep = null;
    if (query) {
      keep = new Set();
      for (const [p, { n }] of idx) {
        if (!p.startsWith(top.path)) continue;
        if (`${n.name} ${n.definition || ''} ${n.key || ''}`.toLowerCase().includes(query)) {
          for (let q = p; q != null; q = idx.get(q)?.parent) keep.add(q);
        }
      }
    }

    const rows = [];
    visible = [];
    // a design whose root is one part shows that part as its only row
    (function walk(list, depth) {
      for (const c of list) {
        if (rows.length >= MAX_ROWS) return;
        if (keep && !keep.has(c.path)) continue;
        const kids = c.children.length > 0;
        const expanded = kids && (keep ? true : isOpen(c, depth));
        visible.push(c.path);
        rows.push(row(c, depth, kids, expanded));
        if (expanded) walk(c.children, depth + 1);
      }
    })(top.kind === 'assembly' ? top.children : [top], 0);
    if (query && !rows.length) rows.push(h('div', { class: 'empty' }, `No part matches "${query}".`));
    if (rows.length >= MAX_ROWS) rows.push(h('div', { class: 'empty' }, `First ${MAX_ROWS} rows shown; search to narrow.`));
    list.replaceChildren(...rows);
    if (reveal) {
      reveal = false;
      list.querySelector('.row.sel')?.scrollIntoView({ block: 'nearest' });
    }

    function row(n, depth, kids, expanded) {
      const off = [...hidden].some((p) => n.path === p || n.path.startsWith(p + '/'));
      const mass = n.props?.mass_g;
      const cost = costs[n.path];
      return h('div', {
        class: ['row', sel.has(n.path) && 'sel', off && 'off'], role: 'treeitem', 'data-path': n.path,
        'aria-selected': sel.has(n.path) ? 'true' : 'false', 'aria-expanded': kids ? String(expanded) : null,
        title: [n.path || n.name, n.definition || n.key, n.doc].filter(Boolean).join('\n'),
        style: { paddingLeft: `${4 + depth * 14}px` },
        onclick: (e) => pick(n.path, e),
        ondblclick: () => (kids ? store.set('zoom', n.path) : ctx.focus(n.path)),
        onmouseenter: () => pic.show(n.shape_key, n.path),
      },
      kids ? h('button', { class: ['ghost', 'caret', expanded && 'open'], title: expanded ? 'Close' : 'Open', 'aria-label': expanded ? 'Collapse' : 'Expand',
        onclick: (e) => (e.stopPropagation(), toggle(n.path, depth, n)) }, icon('caret', 12)) : h('span', { class: 'caret' }),
      h('span', { class: ['kind', n.kind], title: n.kind }),
      h('span', { class: 'name', title: n.name }, n.name, n.qty > 1 ? h('span', { class: 'muted' }, ` x${n.qty}`) : null),
      n.meta?.mate ? h('span', { class: ['mated', n.meta.mate.broken && 'broken'],
        title: `Held by a mate: ${n.meta.mate.kind} on ${n.meta.mate.on}${n.meta.mate.broken ? ', which no longer holds' : ''}` }, icon('mate', 12)) : null,
      worst.has(n.path) ? h('span', { class: ['dot', worst.get(n.path)], title: 'Has findings' }) : null,
      h('span', { class: 'num mass', title: mass == null ? 'Mass unknown' : `Mass, ${n.props.mass_kind || 'computed'}` }, fmt.mass(mass)),
      costCell(n, cost, unpriced.get(n.path)),
      h('button', { class: ['ghost', 'eye', off && 'on'], title: off ? 'Show' : 'Hide', 'aria-label': off ? 'Show' : 'Hide',
        onclick: (e) => (e.stopPropagation(), hide(n.path)) }, icon(off ? 'eye-off' : 'eye', 14)));
    }
  }

  function costCell(n, cost, missing) {
    if (n.kind === 'reference') return h('span', { class: 'num cost' });
    if (!missing) return h('span', { class: 'num cost' }, fmt.usd(cost));
    const title = n.children.length ? `${missing} part${missing > 1 ? 's' : ''} inside without a price` : 'No price yet';
    return h('span', { class: 'num cost warn', title }, cost == null ? '?' : `${fmt.usd(cost)}+`);
  }

  function pick(path, e) {
    const cur = store.get('selection')?.paths || [];
    if (e && (e.metaKey || e.ctrlKey)) ctx.select(cur.includes(path) ? cur.filter((p) => p !== path) : [...cur, path]);
    else if (e && e.shiftKey && cur.length) {
      const a = visible.indexOf(cur[cur.length - 1]);
      const b = visible.indexOf(path);
      ctx.select(visible.slice(Math.min(a, b), Math.max(a, b) + 1));
    } else ctx.select([path]);
  }

  function hide(path) {
    const next = new Set(store.get('hidden'));
    if (next.has(path)) next.delete(path);
    else next.add(path);
    store.set('hidden', next);
  }

  function keys(e) {
    const cur = store.get('selection')?.paths?.[0];
    const i = visible.indexOf(cur);
    const idx = index();
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      const j = Math.max(0, Math.min(visible.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)));
      if (visible[j] != null) ctx.select([visible[j]]);
      requestAnimationFrame(() => list.querySelector('.row.sel')?.scrollIntoView({ block: 'nearest' }));
    } else if ((e.key === 'ArrowRight' || e.key === 'ArrowLeft') && cur != null) {
      const n = idx.get(cur)?.n;
      if (!n?.children.length) {
        if (e.key === 'ArrowLeft' && idx.get(cur)?.parent) ctx.select([idx.get(cur).parent]);
      } else {
        const depth = cur.split('/').length - (store.get('zoom') ? store.get('zoom').split('/').length : 0) - 1;
        if (isOpen(n, depth) !== (e.key === 'ArrowRight')) toggle(cur, depth, n);
      }
    } else if (e.key === 'Enter' && cur != null) {
      if (idx.get(cur)?.n.children.length) store.set('zoom', cur);
      else ctx.focus(cur);
    } else if (e.key === 'Backspace' && !e.metaKey) {
      const z = store.get('zoom');
      if (z) store.set('zoom', idx.get(z)?.parent || '');
    } else return;
    e.preventDefault();
  }

  render();
  ctx.findPart = () => search.focus();
}
