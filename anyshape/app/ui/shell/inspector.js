// Inspector: the selected node's parameters, joint, making, properties and ports; for a shape
// built by hand, its feature list. Every edit is a verb: set, unset, pose, shape ...
import { h, fmt, argValue, later, len, shown } from '../core/dom.js';
import { icon } from './icons.js';
import { act, command, enabled, shapeOf, together } from './commands.js';

// ops that add material, or remove it as a hole (direct.ops.VOCABULARY: those with a `hole` key)
// joints with one value per motion (anyshape/api.py MULTI) and what each value moves
const MULTI = { cylindrical: ['deg', 'mm'], planar: ['mm', 'mm', 'deg'], ball: ['deg', 'deg', 'deg'] };
const MULTI_NAMES = { cylindrical: ['turn', 'slide'], planar: ['x', 'y', 'turn'], ball: ['rx', 'ry', 'rz'] };
const ADDITIVE = new Set(['box', 'cylinder', 'sphere', 'cone', 'wedge', 'prism', 'torus', 'text', 'extrude', 'revolve', 'import',
  'sweep', 'loft', 'sheet', 'emboss', 'shape']);
// the sizes of each op, as fields on its row: [key, label, unit]; a key with three values gets x, y and z
const SIZES = {
  box: [['size']], wedge: [['size']], cylinder: [['d'], ['h']], sphere: [['d']], cone: [['d1'], ['d2'], ['h']],
  prism: [['n', 'sides', ''], ['d'], ['h']], torus: [['d1', 'd'], ['d2', 'tube']], text: [['size'], ['h']],
  extrude: [['profile'], ['h']], revolve: [['profile'], ['angle', 'turn', 'deg']], sheet: [['profile'], ['t']], emboss: [['size'], ['h']],
  rib: [['t']], draft: [['angle', 'angle', 'deg']], fillet: [['r']], chamfer: [['d']], shell: [['t']], hole: [['depth']], pattern: [['count', 'count', '']],
  stretch: [['by', 'by', '']],
};
export const MODIFIERS = {
  fillet: { r: 1, edges: 'all' },
  chamfer: { d: 1, edges: 'all' },
  shell: { t: 2, open: 'top' },
  mirror: { plane: 'YZ' },
  pattern: { of: '', kind: 'linear', count: 3, step: [20, 0, 0] },
  hole: { size: 'M5', kind: 'clearance', depth: 10, pos: [0, 0, 0], dir: [0, 0, -1] },
};

const MM = { mm: 1, cm: 10, m: 1000, in: 25.4, '"': 25.4, ft: 304.8 };
/** The size fields of an op (a stretch that ends the part: the part's `size` in mm): {label, unit, value, arg(v)}, `arg` the `k=v` that writes a new value; and the keys they cover. */
export function sizesOf(o, size) {
  const fields = [];
  const keys = new Set();
  if (o.op === 'stretch' && size?.length === 3 && o.by?.every((k) => k > 0)) { // what a person types is the size it ends at
    return { keys, fields: size.map((x) => +x.toFixed(4)).map((mm, i) => ({ label: 'xyz'[i], unit: 'mm', value: mm, arg: (x) => `by=${o.by.map((k, j) => (j === i ? +((k * x) / mm).toPrecision(9) : k)).join(',')}` })) };
  }
  for (const [k, label = k, unit = 'mm'] of SIZES[o.op] || []) {
    const v = o[k];
    if (k === 'profile') { // one plain outline: its own sizes; several, or a drawn one, stay words
      const q = Array.isArray(v) && v.length === 1 ? v[0] : null;
      const own = { rect: ['w', 'h'], slot: ['w', 'h'], circle: ['d'] }[q?.shape];
      if (!own) continue;
      for (const c of own) fields.push({ label: own.length > 1 ? { w: 'x', h: 'y' }[c] : c, unit, value: q[c], arg: (x) => `profile=${JSON.stringify([{ ...q, [c]: x }])}` });
    } else if (Array.isArray(v)) v.forEach((c, i) => fields.push({ label: 'xyz'[i], unit, value: c, arg: (x) => `${k}=${v.map((w, j) => (j === i ? x : w)).join(',')}` }));
    else if (typeof v === 'number') fields.push({ label, unit, value: v, arg: (x) => `${k}=${x}` });
    else continue;
    keys.add(k);
  }
  return { fields, keys };
}
/** A value of an op as the verb reads it: numbers as 1,2,3 and anything nested as JSON. */
const opArg = (v) => (Array.isArray(v) && v.some((x) => x && typeof x === 'object') ? JSON.stringify(v) : argValue(v));

/** A typed length, in mm: 25.4, 1 in, 1", 2.5cm, -3 mm; a bare number is in the unit shown. NaN when it is not one. */
export function typed(text) {
  const m = /^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)\s*(mm|cm|m|in|"|ft)?\s*$/i.exec(String(text));
  return m ? +m[1] * MM[(m[2] || len.unit).toLowerCase()] : NaN;
}

export function mount(el, ctx) {
  const { store, api } = ctx;
  let ops = { key: '', rows: null };
  let materials = null;
  let processes = [];
  const names = {}; // what the library calls each of them
  const open = new Set(); // features whose other values are shown, `shape/id`

  const schedule = later(() => render());
  store.on('scene', schedule);
  store.on('selection', schedule);
  store.on('zoom', schedule);
  store.on('costs', schedule);
  store.on('hidden', schedule);
  el.addEventListener('input', (e) => (e.target.typing = true));
  el.addEventListener('change', (e) => (e.target.typing = false));

  const nodeAt = (path) => {
    const root = store.get('scene')?.root;
    if (!root) return null;
    let n = root;
    for (const seg of path ? path.split('/') : []) {
      n = n.children.find((c) => c.name === seg);
      if (!n) return null;
    }
    return n;
  };

  // while a slider is held, the panel is not redrawn under the pointer; it catches up on release
  let holding = false;
  function render() {
    if (holding) return;
    const scene = store.get('scene');
    const paths = store.get('selection')?.paths || [];
    if (!scene) return el.replaceChildren();
    if (paths.length > 1) return show([many(paths)]);
    const n = nodeAt(paths[0] ?? store.get('zoom') ?? '') || scene.root;
    const shape = shapeOf(n);
    const locked = isLocked(n);
    // the same shape at a new revision: the panel stays as it is until its features are read, so it never blinks
    if (shape) read(shape, scene.rev);
    if (shape && ops.keep) return;
    show([
      header(n, paths.length > 0),
      ...[shape ? features(shape) : null,
        params(n),
        joint(n),
        placement(n),
        making(n, shape),
      ].map((x) => (x && locked && x.setAttribute('inert', ''), x)),
      properties(n),
      ports(n),
    ].filter(Boolean));
  }

  // An edit redraws the panel while the person is already in the next field (Tab): the field, its
  // marked text and what is half typed in it carry over.
  const fieldsOf = () => [...el.querySelectorAll('input:not([type=range]), select, button')];
  function show(parts) {
    const was = document.activeElement;
    const i = el.contains(was) ? fieldsOf().indexOf(was) : -1;
    const text = i >= 0 && was.tagName === 'INPUT' && was.type === 'text' ? [was.value, was.selectionStart, was.selectionEnd] : null;
    el.replaceChildren(...parts);
    if (i < 0) return;
    const now = fieldsOf()[i];
    if (!now || now.tagName !== was.tagName || now.getAttribute('aria-label') !== was.getAttribute('aria-label')) return;
    now.focus({ preventScroll: true });
    if (!text) return;
    const all = text[1] === 0 && text[2] === text[0].length;
    if (was.typing) Object.assign(now, { value: text[0], typing: true });
    now.setSelectionRange(...(all ? [0, now.value.length] : [text[1], text[2]]));
  }

  const isLocked = (n) => !!(n.locked || n.meta?.locked);

  /** Whether parts can be touched and seen, for one part or several. */
  function lockHide(nodes) {
    const locked = nodes.every(isLocked);
    const hidden = nodes.every((n) => store.get('hidden')?.has(n.path));
    const toggle = (on, name, label, key, go) => h('button', { class: ['ghost', 'ib', on && 'on'], 'data-part': name, title: `${label} (${key})`,
      'aria-label': label, 'aria-pressed': String(on), onclick: go }, icon({ lock: on ? 'lock' : 'unlock', hide: on ? 'eye-off' : 'eye' }[name]));
    return [h('span', { class: 'spacer' }),
      command('lock') ? toggle(locked, 'lock', locked ? 'Unlock' : 'Lock', command('lock').key, () => act(ctx, 'lock')) : null,
      toggle(hidden, 'hide', hidden ? 'Show' : 'Hide', command(hidden ? 'showAll' : 'hide').key,
        () => (hidden ? ctx.run(['view', 'show', ...nodes.map((n) => n.path)]) : act(ctx, 'hide')))];
  }

  /** Hand shapes are solid or a hole; for one part or several. */
  function partBar(nodes, more = null) {
    const shapes = nodes.map(shapeOf);
    const hole = nodes.every((n) => n.hole) ? true : nodes.some((n) => n.hole) ? null : false;
    const make = (v) => v !== hole && ctx.run(together([...new Set(shapes)].map((s) => ['shape', 'set', s, `hole=${v}`])));
    const locked = nodes.every(isLocked);
    const kind = (v, label, id) => h('button', { class: ['seg', hole === v && 'on'], 'aria-pressed': String(hole === v), disabled: locked,
      title: `${command(id).label} (${command(id).key})`, onclick: () => make(v) }, icon(id, 14), label);
    return shapes.every(Boolean) ? h('div', { class: 'part-bar' }, h('div', { class: 'segs' }, kind(false, 'Solid', 'solid'), kind(true, 'Hole', 'hole')), h('span', { class: 'spacer' }), more) : null;
  }

  const section = (title, ...body) => h('section', { class: 'insp-sec' }, h('h3', null, title), body);

  function header(n, chosen) {
    const hand = !!shapeOf(n);
    return h('div', { class: 'insp-head' },
      h('div', { class: 'insp-title' }, h('span', { class: ['kind', n.kind] }), h('strong', null, n.name || store.get('scene')?.project?.name),
        hand ? null : h('span', { class: 'badge' }, n.kind), chosen && n.path ? lockHide([n]) : null),
      definition(n),
      chosen && n.path ? partBar([n]) : null,
      n.doc ? h('p', { class: 'doc' }, n.doc) : null);
  }

  // what the node is; editing it is `swap` (empty clears the swap): the same edit at any level
  function definition(n) {
    const what = n.definition || n.key || '';
    const label = h('button', { class: 'ghost def mono', title: 'Swap what this is (a definition, shape:NAME or a catalog key)' }, what);
    const input = h('input', { type: 'text', class: 'def-input mono', value: what, hidden: true, 'aria-label': 'Swap to',
      onkeydown: (e) => {
        if (e.key === 'Escape') return done();
        if (e.key !== 'Enter') return;
        const v = input.value.trim();
        done();
        if (v !== what) ctx.run(['swap', n.path || '/', v || '--clear']);
      },
      onblur: () => done() });
    const done = () => ((input.hidden = true), (label.hidden = false));
    label.addEventListener('click', () => {
      label.hidden = true;
      input.hidden = false;
      input.focus();
      input.select();
    });
    return h('div', null, label, input);
  }

  // where the node is in its parent and how it is turned there: `place PATH at= rot=`, the sum of what
  // the design says and every move made since
  function placement(n) {
    if (!n.path) return null;
    if (n.meta?.mate) return mated(n, n.meta.mate);
    const now = Array.isArray(n.local) && n.local.length === 16 ? n.local : [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
    const vals = [now[3], now[7], now[11], ...euler(now)];
    const cell = (v, i) => {
      const what = i < 3 ? 'position' : 'turn', axis = 'xyz'[i % 3];
      const field = h('input', { type: 'text', inputmode: 'decimal', class: 'num-field', value: i < 3 ? shown(v, 3) : r3(v), 'aria-label': `${what} ${axis}`,
        onfocus: (e) => e.target.select(),
        onchange: async () => {
          const x = i < 3 ? typed(field.value) : field.value.trim() === '' ? NaN : +field.value;
          field.classList.toggle('bad', !Number.isFinite(x));
          if (!Number.isFinite(x)) return;
          vals[i] = x; // the others keep every digit they have
          const r = await ctx.run(['place', n.path, `at=${vals.slice(0, 3).map(r6).join(',')}`, `rot=${vals.slice(3).map(r6).join(',')}`]);
          if (r.code) render();
        } });
      return h('label', { class: 'axis', title: `${i < 3 ? 'Where it is' : 'How it is turned'} in ${parentName(n)}, ${axis.toUpperCase()}` }, h('span', { class: 'muted' }, axis), field);
    };
    const row = (label, unit, i) => h('div', { class: 'field place' }, h('span', { class: 'pname' }, label, h('span', { class: 'muted' }, ` ${unit}`)),
      h('div', { class: 'ctl xyz' }, vals.slice(i, i + 3).map((v, k) => cell(v, i + k))));
    return section('Place', row('position', len.unit, 0), row('turn', 'deg', 3),
      n.meta?.place && !n.meta.hand ? h('button', { class: 'ghost sub', title: 'Undo every move made by hand', onclick: () => ctx.run(['place', n.path, '--clear']) },
        icon('reset', 14), 'Back to where the design puts it') : null);
  }
  const parentName = (n) => (n.path.includes('/') ? n.path.slice(0, n.path.lastIndexOf('/')) : store.get('scene')?.project?.name || 'the design');

  // a mate holds the node to another part: `place PATH offset= flip=`, and `--clear` frees it
  function mated(n, mt) {
    const off = h('input', { type: 'text', inputmode: 'decimal', class: 'num-field', value: shown(mt.offset || 0, 3), 'aria-label': 'mate offset',
      title: mt.kind === 'flush' ? `gap out of the face, ${len.unit}` : `slide along the axis, ${len.unit}`,
      onchange: () => ctx.run(['place', n.path, `offset=${r3(typed(off.value) || 0)}`]) });
    const flip = h('input', { type: 'checkbox', 'aria-label': 'mate flip', title: 'turn it half a turn on the mate',
      onchange: () => ctx.run(['place', n.path, `flip=${flip.checked}`]) });
    flip.checked = !!mt.flip;
    const row = (label, ctl) => h('div', { class: 'field place' }, h('label', null, h('span', { class: 'pname' }, label)),
      h('div', { class: 'ctl' }, ctl), h('span', { class: 'reset' }));
    return section('Mate',
      h('div', { class: ['sub', mt.broken ? 'error' : 'muted'] }, `${mt.kind} on ${mt.on}${mt.broken ? ', which no longer holds' : ''}`),
      row('offset', off), row('flip', flip),
      h('button', { class: 'ghost sub', onclick: () => ctx.run(['place', n.path, '--clear']) }, 'Free it'));
  }

  function many(paths) {
    const nodes = paths.map(nodeAt).filter(Boolean);
    const weighed = nodes.filter((n) => n.props?.mass_g != null);
    const short = nodes.filter((n) => n.kind !== 'hole').length - weighed.length; // a hole has no mass to know
    const mass = [weighed.length && fmt.mass(weighed.reduce((s, n) => s + n.props.mass_g, 0)), short > 0 && `${short} unknown`].filter(Boolean).join(', ');
    const costs = store.get('costs') || {};
    const cost = nodes.reduce((s, n) => s + (costs[n.path] || 0), 0);
    return h('div', null,
      h('div', { class: 'insp-head' }, h('div', { class: 'insp-title' }, h('strong', null, `${nodes.length} parts`), lockHide(nodes)), partBar(nodes,
        enabled(ctx, 'group') ? h('button', { class: 'primary', title: 'One part of them all; what is a hole cuts (Cmd G)', onclick: () => act(ctx, 'group') }, 'Group') : null)),
      section('Together', grid([...(mass ? [['mass', mass]] : []), ['cost', fmt.usd(cost)]])),
      section('Selected', nodes.map((n) => h('div', { class: 'link', onclick: () => ctx.select([n.path]) }, n.path))));
  }

  const target = (n, p) => (n.path ? `${n.path}.${p}` : `.${p}`);

  function params(n) {
    if (!n.param_spec?.length) return null;
    return section('Parameters', n.param_spec.map((s) => {
      const v = n.params?.[s.name] ?? s.default;
      const over = n.overridden?.includes(s.name);
      const commit = async (value) => {
        const r = await ctx.run(['set', `${target(n, s.name)}=${value}`]);
        if (r.code) render(); // a refused value does not stay in the field; the toast says why
      };
      let control;
      if (s.type === 'bool') {
        control = h('input', { type: 'checkbox', checked: !!v, onchange: (e) => commit(e.target.checked) });
      } else if (s.choices) {
        control = h('select', { onchange: (e) => commit(e.target.value) },
          s.choices.map((c) => h('option', { value: c, selected: c === v ? 'selected' : null }, c)));
      } else if (s.type === 'str') {
        control = h('input', { type: 'text', value: v ?? '', onchange: (e) => commit(e.target.value) });
      } else {
        control = numeric(v, s.lo, s.hi, s.type === 'int' ? 1 : null, commit, null, s.unit);
      }
      const inUnit = (x) => (s.unit === 'mm' && len.mm !== 1 ? shown(x, 3) : x);
      const range = s.lo != null && s.hi != null ? ` ${inUnit(s.lo)} to ${inUnit(s.hi)}` : '';
      return h('div', { class: ['field', over && 'over'], title: `${s.name}${s.unit ? `, ${s.unit === 'mm' ? len.unit : s.unit}` : ''}${range}${s.doc ? `\n${s.doc}` : ''}` },
        h('label', null, h('span', { class: 'pname' }, s.name), s.unit ? h('span', { class: 'muted' }, ` ${s.unit === 'mm' ? len.unit : s.unit}`) : null),
        control,
        over ? h('button', { class: 'ghost ib reset', title: `Back to ${inUnit(s.default)}`, 'aria-label': `Reset ${s.name}`,
          onclick: () => ctx.run(['unset', target(n, s.name)]) }, icon('reset', 14)) : h('span', { class: 'reset' }));
    }));
  }

  /** A slider when there is a range, with a field beside it; commits on release or Enter. */
  function numeric(v, lo, hi, step, commit, live, unit) {
    // a length takes what a CAD user types: 25.4, 1 in, 1", 2.5 cm; it shows and sends the parameter's own unit
    const field = unit === 'mm'
      ? h('input', { type: 'text', inputmode: 'decimal', class: 'num-field', value: len.mm === 1 ? v : shown(v, 3), min: lo ?? null, max: hi ?? null, 'aria-label': `value, ${len.unit} or with a unit`,
        onchange: (e) => {
          const x = typed(e.target.value);
          if (Number.isNaN(x)) return e.target.classList.add('bad');
          e.target.classList.remove('bad');
          e.target.value = shown(x, 4);
          commit(String(+x.toFixed(4)));
        } })
      : h('input', { type: 'number', class: 'num-field', value: v, step: step ?? 'any', min: lo ?? null, max: hi ?? null,
        onchange: (e) => e.target.value !== '' && commit(e.target.value) });
    if (lo == null || hi == null) return h('div', { class: 'ctl' }, field);
    // `live` runs while dragging, at most 15 times a second (a joint follows the pointer)
    let last = 0;
    let trail = 0;
    const slider = h('input', { type: 'range', min: lo, max: hi, step: step ?? niceStep(lo, hi), value: v,
      onpointerdown: () => {
        holding = true;
        addEventListener('pointerup', () => ((holding = false), schedule()), { once: true });
      },
      oninput: (e) => {
        field.value = unit === 'mm' ? shown(e.target.value, 3) : e.target.value;
        if (!live) return;
        clearTimeout(trail);
        const wait = 66 - (performance.now() - last);
        const go = () => ((last = performance.now()), live(slider.value));
        if (wait <= 0) go();
        else trail = setTimeout(go, wait);
      },
      onchange: (e) => {
        clearTimeout(trail);
        commit(e.target.value);
      } });
    return h('div', { class: 'ctl' }, slider, field);
  }

  function joint(n) {
    const j = n.joint;
    if (!j || j.kind === 'fixed') return null;
    const pose = async (v) => {
      const r = await ctx.run(['pose', `${n.path}=${v}`]);
      if (r.code) render();
    };
    // while dragging the joint is previewed (nothing saved); the release saves one undo step
    const live = (v) => api.cmd(['pose', `${n.path}=${v}`, '--preview']);
    // cylindrical, planar and ball joints carry one value per motion (api.MULTI), posed together
    const units = MULTI[j.kind];
    const unit = j.kind === 'slider' || j.kind === 'prismatic' ? 'mm' : 'deg';
    const span = (u) => (u === 'mm' ? 500 : 180);
    let rows;
    if (units) {
      const vals = units.map((_, i) => (Array.isArray(j.value) ? j.value[i] : 0) ?? 0);
      rows = units.map((u, i) => {
        const lo = (Array.isArray(j.lo) ? j.lo[i] : null) ?? -span(u);
        const hi = (Array.isArray(j.hi) ? j.hi[i] : null) ?? span(u);
        return h('div', { class: 'field' }, h('label', null, h('span', { class: 'pname' }, MULTI_NAMES[j.kind][i]), h('span', { class: 'muted' }, ` ${u === 'mm' ? len.unit : u}`)),
          numeric(vals[i], lo, hi, null, (v) => pose(vals.map((x, k) => (k === i ? v : x)).join(',')),
            (v) => live(vals.map((x, k) => (k === i ? v : x)).join(',')), u), h('span', { class: 'reset' }));
      });
    } else {
      rows = [h('div', { class: 'field' }, h('label', null, h('span', { class: 'pname', title: j.kind }, unit === 'mm' ? 'slide' : 'turn'), h('span', { class: 'muted' }, ` ${unit === 'mm' ? len.unit : unit}`)),
        numeric(j.value ?? 0, j.lo ?? -span(unit), j.hi ?? span(unit), null, pose, live, unit), h('span', { class: 'reset' }))];
    }
    // a coupled follower moves with its leader: its value is read here and set there
    if (j.leader) for (const r of rows) for (const i of r.querySelectorAll('input')) i.disabled = true;
    return section('Joint',
      rows,
      j.leader ? h('div', { class: 'muted sub' }, 'follows ', h('span', { class: 'link mono', onclick: () => ctx.select([j.leader]) }, j.leader),
        `${j.ratio != null && j.ratio !== 1 ? ` x ${j.ratio}` : ''}${j.offset ? ` + ${j.offset}` : ''}`) : null,
      j.effort != null || j.velocity != null
        ? h('div', { class: 'muted sub' }, [j.effort != null && `${unit === 'mm' ? 'push' : 'torque'} up to ${j.effort} ${unit === 'mm' ? 'N' : 'N m'}`,
          j.velocity != null && `speed up to ${j.velocity} ${unit}/s`].filter(Boolean).join(', ')) : null);
  }

  function making(n, shape) {
    if (n.kind === 'assembly' || n.kind === 'hole') return null; // a hole is not matter: nothing to make
    const rows = [];
    if (shape) {
      if (!materials) {
        // the library's materials and processes, read once
        materials = [];
        (async () => {
          const [m, p] = [await api.cmd(['lib', '--kind', 'materials'], { read: true }), await api.cmd(['lib', '--kind', 'processes'], { read: true })];
          for (const x of [...m.rows, ...p.rows]) if (x.key && x.name) names[x.key] = x.name;
          materials = m.rows.filter((x) => x.key).map((x) => x.key);
          processes = p.rows.filter((x) => x.key).map((x) => x.key);
          schedule();
        })();
      }
      // a shape with no material or process says so, and how the bill costs it meanwhile
      const line = (store.get('bom')?.rows || []).find((x) => x._ === 'made' && (x.at === n.path || x.key === n.definition));
      const unset = (what, effective) => h('option', { value: '', selected: 'selected', disabled: true },
        effective ? `not set, costed as ${effective}` : `not set: choose a ${what}`);
      const choose = (what, value, list) => h('select', { 'aria-label': what, onchange: (e) => ctx.run(['shape', 'set', shape, `${what}=${e.target.value}`]) },
        value ? null : unset(what, what === 'process' ? line?.process : null),
        [...new Set([value, ...list].filter(Boolean))].map((m) => h('option', { value: m, selected: m === value ? 'selected' : null }, names[m] || m)));
      rows.push(['material', choose('material', n.material, materials)]);
      rows.push(['process', choose('process', n.process, processes)]);
      const own = n.meta?.color, shown = own || n.meta?.tint || '#909dab';
      rows.push(['colour', h('span', { class: 'swatch' },
        h('input', { type: 'color', value: /^#[0-9a-f]{6}$/i.test(shown) ? shown : '#909dab', 'aria-label': 'colour', title: 'Pick a colour',
          onchange: (e) => ctx.run(['shape', 'set', shape, `color=${e.target.value}`]) }),
        own && n.material ? h('button', { class: 'ghost ib reset', title: `Back to the colour of ${n.material}`, 'aria-label': 'Reset colour',
          onclick: () => ctx.run(['shape', 'set', shape, 'color=']) }, icon('reset', 14)) : null)]);
    } else {
      if (n.material) rows.push(['material', n.material]);
      if (n.process) rows.push(['process', n.process]);
    }
    if (n.qty > 1) rows.push(['quantity', n.qty]);
    return rows.length ? section(n.kind === 'made' ? 'Made' : n.kind === 'bought' ? 'Bought' : 'Object', grid(rows)) : null;
  }

  /** One size: a length takes a typed unit (1 in); Enter or leaving the field writes it. */
  function sizeField(f, label, commit) {
    return h('input', { type: 'text', inputmode: 'decimal', class: 'num-field', value: f.unit === 'mm' ? shown(f.value, 4) : +(+f.value).toFixed(4), 'aria-label': label,
      onfocus: (e) => e.target.select(),
      onchange: (e) => {
        const v = f.unit === 'mm' ? typed(e.target.value) : e.target.value.trim() === '' ? NaN : +e.target.value;
        e.target.classList.toggle('bad', Number.isNaN(v));
        if (Number.isNaN(v)) return;
        e.target.value = f.unit === 'mm' ? shown(v, 4) : +v.toFixed(4);
        commit(+v.toFixed(4));
      } });
  }

  function read(shape, rev) {
    const key = `${shape}@${rev}`;
    if (ops.key === key) return;
    ops = { key, rows: null, keep: ops.key.startsWith(`${shape}@`) && !!el.querySelector('.op') };
    api.cmd(['shape', 'show', shape], { read: true }).then((r) => {
      if (ops.key !== key) return;
      ops = { key, rows: r.rows.filter((x) => x.op), err: r.code ? r.err : '' };
      schedule();
    });
  }

  function features(shape) {
    if (!ops.rows) return section('Features', h('div', { class: 'muted sub' }, 'Reading...'));
    let dragId = null;
    const list = ops.rows.map((o, i) => {
      const { fields, keys } = sizesOf(o, i === ops.rows.length - 1 ? nodeAt((store.get('selection')?.paths || [])[0] ?? '')?.props?.size : null);
      const write = async (arg) => {
        const r = await ctx.run(['shape', 'edit', shape, o.id, arg]);
        if (r.code) render(); // a refused value does not stay in the field; the toast says why
      };
      const extra = Object.entries(o).filter(([k]) => !['_', 'id', 'op', 'hole', 'index'].includes(k) && !keys.has(k));
      const summary = opSummary(Object.fromEntries(Object.entries(o).filter(([k]) => !keys.has(k)))); // the rest: the fields say the sizes
      const at = `${shape}/${o.id}`;
      const edit = h('div', { class: 'op-edit', hidden: !open.has(at) || !extra.length }, extra.map(([k, v]) =>
        h('label', { class: 'op-kv' }, h('span', { class: 'muted' }, k),
          h('input', { type: 'text', value: opArg(v), 'aria-label': `${o.id} ${k}`, onchange: (e) => write(`${k}=${e.target.value}`) }))));
      const sizes = fields.length ? h('div', { class: 'op-sizes' }, fields.map((f) => h('label', { title: f.unit === 'mm' ? len.unit : f.unit || null }, h('span', { class: 'muted' }, f.label),
        sizeField(f, `${o.id} ${f.label}`, (v) => write(f.arg(v)))))) : null;
      return h('div', { class: ['op', o.hole && 'hole'], draggable: 'true', 'data-id': o.id,
        ondragstart: (e) => ((dragId = o.id), e.dataTransfer.setData('text/plain', o.id)),
        ondragover: (e) => dragId && e.preventDefault(),
        ondrop: (e) => {
          e.preventDefault();
          if (dragId && dragId !== o.id) ctx.run(['shape', 'mv', shape, dragId, i]);
          dragId = null;
        } },
      h('div', { class: ['op-line', extra.length && 'more'], onclick: () => {
        if (!extra.length) return;
        edit.hidden = !edit.hidden;
        edit.hidden ? open.delete(at) : open.add(at);
      },
        title: Array.isArray(o.points) && o.op === 'extrude' ? 'Double-click to edit the sketch' : null,
        ondblclick: () => Array.isArray(o.points) && o.op === 'extrude'
          && store.set('sketch', { shape, id: o.id, path: (store.get('selection')?.paths || [])[0] ?? null }) },
        h('span', { class: 'op-i muted' }, i + 1),
        h('span', { class: 'op-name' }, o.op),
        h('span', { class: 'muted op-sum' }, summary),
        ADDITIVE.has(o.op) ? h('button', { class: ['ghost', 'ib', o.hole && 'on'], title: o.hole ? 'Make it solid' : 'Make it a hole',
          onclick: (e) => (e.stopPropagation(), ctx.run(['shape', 'edit', shape, o.id, `hole=${!o.hole}`])) }, icon('hole', 14)) : null,
        h('button', { class: 'ghost ib', title: 'Move up', disabled: i === 0,
          onclick: (e) => (e.stopPropagation(), ctx.run(['shape', 'mv', shape, o.id, i - 1])) }, icon('up', 14)),
        h('button', { class: 'ghost ib', title: 'Delete', onclick: (e) => (e.stopPropagation(), ctx.run(['shape', 'del', shape, o.id])) }, icon('trash', 14))),
      sizes, edit);
    });
    const add = h('select', { 'aria-label': 'Add a modifier', onchange: (e) => {
      const m = e.target.value;
      e.target.value = '';
      if (m) ctx.run(['shape', 'add', shape, m, ...Object.entries(MODIFIERS[m]).filter(([, v]) => v !== '').map(([k, v]) => `${k}=${argValue(v)}`)]);
    } }, h('option', { value: '' }, 'Add a modifier'), Object.keys(MODIFIERS).map((m) => h('option', { value: m }, m)));
    return section('Features',
      ops.err ? h('div', { class: 'error sub mono' }, ops.err) : null,
      list.length ? list : h('div', { class: 'muted sub' }, 'No features yet. Drop a primitive on this part, or add a modifier.'),
      h('div', { class: 'sub' }, add));
  }

  function properties(n) {
    const p = n.props || {};
    const rows = [];
    const only = ops.key.startsWith(`${shapeOf(n)}@`) && ops.rows?.length === 1 ? ops.rows[0] : null;
    if (only?.op === 'box' && !nonzero(only.rot)) { /* its own fields are the size */ } else if (p.size) rows.push(['size', `${p.size.map(fmt.mm).join(' x ')} ${len.unit}`]);
    else if (p.bbox) rows.push(['size', `${[0, 1, 2].map((i) => fmt.mm(p.bbox[i + 3] - p.bbox[i])).join(' x ')} ${len.unit}`]);
    if ('mass_g' in p) rows.push(['mass', p.mass_g == null ? h('span', { class: 'muted' }, 'unknown')
      : h('span', null, fmt.mass(p.mass_g), h('span', { class: 'muted' }, ` ${p.mass_kind || 'computed'}`))]);
    if (p.loose_g) rows.push(['loose items', h('span', { title: 'Bought items with no place in the design (a charger, cable ties): not in the mass or its centre' }, fmt.mass(p.loose_g))]);
    if (p.unknown_mass) rows.push(['mass unknown', `${p.unknown_mass} of ${p.parts} parts`]);
    else if (p.parts != null) rows.push(['parts', p.parts]);
    if (p.volume_mm3 != null) rows.push(['volume', `${fmt.num(p.volume_mm3 / 1000)} cm\u00b3`]);
    if (p.area_mm2 != null) rows.push(['area', `${fmt.num(p.area_mm2 / 100)} cm\u00b2`]);
    if (p.com) rows.push(['centre of mass', h('span', { class: 'mono' }, p.com.map((x) => fmt.mm(x)).join(', '))]);
    if (p.faces != null) rows.push(['faces, edges', `${p.faces}, ${p.edges}`]);
    return rows.length ? section('Properties', grid(rows)) : null;
  }

  function ports(n) {
    const names = Object.keys(n.ports || {});
    if (!names.length) return null;
    return section('Ports', grid(names.map((k) => {
      const m = n.ports[k];
      return [k, h('span', { class: 'mono muted' }, Array.isArray(m) && m.length === 16 ? [m[3], m[7], m[11]].map(fmt.mm).join(', ') : '')];
    })));
  }

  render();
}

const n4 = (v) => fmt.num(v, 4);
const nl = (v) => (len.mm === 1 ? n4(v) : shown(v)); // a length
const xyz = (v) => (Array.isArray(v) ? v.map(nl).join(' x ') : nl(v));
const val = (name, v) => v != null && `${name} ${nl(v)}`;
const nonzero = (v) => Array.isArray(v) && v.some((x) => +x);

/** Which edges or faces a modifier takes, in words: `vertical edges`, `edges near 2 points`. */
function selector(sel, what) {
  if (sel == null || sel === '') return '';
  if (typeof sel === 'string') return sel === 'all' ? `all ${what}` : `${sel} ${what}`;
  if (sel.near) return `${what} near ${sel.near.length} point${sel.near.length === 1 ? '' : 's'}`;
  if (sel.z) return `${what} at z ${nl(sel.z[0])} to ${nl(sel.z[1])}`;
  return `${what} ${argValue(sel)}`;
}

/** One line a person reads for an op of a hand-built shape (docs/design.md, 9). */
export function opSummary(o) {
  const where = [nonzero(o.pos) && `at ${o.pos.map(nl).join(', ')}`, nonzero(o.rot) && `turned ${o.rot.map(n4).join(', ')}`];
  const profile = (ps) => (ps || []).map((p) => ({
    rect: `rect ${nl(p.w)} x ${nl(p.h)}`, circle: `circle d ${nl(p.d)}`, slot: `slot ${nl(p.w)} x ${nl(p.h)}`,
    polygon: `polygon of ${(p.points || []).length}`,
  }[p.shape] || p.shape)).join(' and ');
  const plane = (p, off) => (p && typeof p === 'object' ? 'on a face' : `on ${p || 'XY'}`) + (+off ? ` + ${nl(off)}` : '');
  const parts = {
    box: [xyz(o.size)], wedge: [xyz(o.size)], cylinder: [val('d', o.d), val('h', o.h)], sphere: [val('d', o.d)],
    cone: [o.d1 != null && `d ${nl(o.d1)} to ${nl(o.d2)}`, val('h', o.h)], prism: [o.n != null && `${o.n} sides`, val('d', o.d), val('h', o.h)],
    torus: [val('d', o.d1), val('tube', o.d2)], text: [`"${o.s}"`, val('size', o.size), val('h', o.h)],
    extrude: [profile(o.profile), val('h', o.h), plane(o.plane, o.offset)],
    revolve: [profile(o.profile), o.angle != null && `${n4(o.angle)} deg`, plane(o.plane, o.offset)],
    fillet: [val('r', o.r), selector(o.edges, 'edges')], chamfer: [val('d', o.d), selector(o.edges, 'edges')],
    stretch: [o.by ? `${o.by.map(n4).join(' x ')} times its size` : 'times its size'],
    shell: [val('t', o.t), o.open != null && `open ${selector(o.open, 'faces')}`],
    mirror: [o.keep === false && 'the part itself', `across ${typeof o.plane === 'object' ? 'a plane' : o.plane || 'YZ'}`, o.of?.length && `of ${[].concat(o.of).join(', ')}`],
    pattern: [[o.count, o.count2 > 1 && `x ${o.count2}`, o.kind || 'linear'].filter(Boolean).join(' '), o.of?.length && `of ${[].concat(o.of).join(', ')}`,
      o.kind === 'polar' ? `${n4(o.angle ?? 360)} deg` : o.step && `step ${xyz(o.step)}`, o.count2 > 1 && o.step2 && `step2 ${xyz(o.step2)}`],
    hole: [o.size, o.kind, o.depth != null && `depth ${nl(o.depth)}`], import: [o.file],
    sweep: [profile(o.profile), `along ${(o.path || []).length} points`], loft: [`${(o.sections || []).length} sections`],
    draft: [o.angle != null && `${n4(o.angle)} deg`, selector(o.faces, 'faces')], rib: [`${(o.points || []).length} points`, val('t', o.t), plane(o.plane, o.offset)],
    sheet: [profile(o.profile), val('t', o.t), o.flanges?.length && `${o.flanges.length} flanges`],
    shape: [o.use],
    emboss: [`"${o.s}"`, val('size', o.size), val('h', o.h), plane(o.plane, o.offset)],
  }[o.op];
  if (!parts) {
    return Object.entries(o).filter(([k]) => !['_', 'id', 'op', 'hole', 'index'].includes(k))
      .map(([k, v]) => `${k} ${typeof v === 'object' ? argValue(v).slice(0, 24) : v}`).join(', ');
  }
  return [...parts, ...(o.op === 'stretch' ? [] : where)].filter(Boolean).join(', ');
}

/** To the micrometre, without -0 or exponents. */
const r3 = (v) => String(Math.round(+v * 1000) / 1000 + 0);
const r6 = (v) => String(+(+v).toFixed(6) + 0);

/** [rx, ry, rz] in degrees of a 4 x 4 frame, R = Rx * Ry * Rz (anyshape/core/frames.py to_euler). */
export function euler(m) {
  const deg = (a) => Math.round((a * 180) / Math.PI * 1e4) / 1e4 + 0;
  const s = Math.max(-1, Math.min(1, m[2]));
  return Math.abs(s) < 1 - 1e-9 ? [deg(Math.atan2(-m[6], m[10])), deg(Math.asin(s)), deg(Math.atan2(-m[1], m[0]))]
    : [deg(Math.atan2(m[9], m[5])), deg(Math.asin(s)), 0];
}

function grid(rows) {
  return h('dl', { class: 'kv' }, rows.flatMap(([k, v]) => [h('dt', null, k), h('dd', null, v)]));
}

function niceStep(lo, hi) {
  const span = Math.abs(hi - lo) || 1;
  const raw = span / 200;
  const p = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 5, 10].map((m) => m * p).find((s) => s >= raw);
}
