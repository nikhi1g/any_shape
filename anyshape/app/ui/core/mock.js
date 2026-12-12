// The API of core/api.js on a fixture, for `?mock`: screenshots and work on the window with no
// application behind it. ponytail: a handful of verbs answer from memory; anything else fails
// with code 2. Upgrade path: point the window at a real daemon (`anyshape open`).
import { rowText } from './api.js';
import { splitArgs } from './dom.js';

export { rowText };
export { parseRows } from './api.js';

const P = (name, def, lo, hi, unit = 'mm', extra = {}) => ({ name, type: Number.isInteger(def) && !extra.float ? 'int' : 'float', default: def, lo, hi, unit, ...extra });
const leafProps = (size, mass, extra = {}) => ({
  size, bbox: [0, 0, 0, ...size], volume_mm3: size[0] * size[1] * size[2] * 0.4, area_mm2: 2 * (size[0] * size[1] + size[1] * size[2] + size[0] * size[2]),
  com: size.map((s) => s / 2), mass_g: mass, mass_kind: mass == null ? undefined : 'computed', faces: 18, edges: 44, ...extra,
});
const node = (path, kind, definition, extra = {}) => ({
  path, name: path.split('/').pop() || 'cart_mover', kind, definition, doc: '', params: {}, param_spec: [], overridden: [],
  ports: {}, joint: null, material: null, process: null, key: null, shape_key: kind === 'assembly' ? null : `k_${path}`, qty: 1,
  meta: {}, props: {}, children: [], ...extra,
});

const state = {
  rev: 1,
  project: { name: 'cart_mover', dir: '~/designs/cart_mover', budget_usd: 400 },
  root: node('', 'assembly', 'design:cart_mover', {
    doc: 'Takes a wheeled trash cart to the street and back.',
    params: { wheel_d: 160, clearance: 40, hook_reach: 120 },
    param_spec: [P('wheel_d', 150, 100, 250), P('clearance', 40, 20, 80), P('hook_reach', 120, 60, 200)],
    overridden: ['wheel_d'],
    props: { bbox: [-320, -220, 0, 320, 220, 410], mass_g: 7340, com: [0, 4, 96], parts: 8, unknown_mass: 1 },
    children: [
      node('chassis', 'made', 'design:chassis', {
        doc: 'Welded plate frame carrying the drive and the hook.',
        params: { length: 600, width: 400, thickness: 6 },
        param_spec: [P('length', 600, 400, 900), P('width', 400, 300, 600), P('thickness', 6, 3, 12)],
        material: '6061-T6', process: 'cnc', ports: { hook: [1, 0, 0, 280, 0, 1, 0, 0, 0, 0, 1, 46, 0, 0, 0, 1] },
        props: leafProps([600, 400, 46], 3420),
      }),
      node('drive', 'assembly', 'design:drive', {
        props: { bbox: [-300, -220, 0, 300, 220, 160], mass_g: 3100, parts: 4, unknown_mass: 0 },
        children: [
          node('drive/wheel_l', 'bought', 'catalog:wheel_160_pu', { key: 'wheel_160_pu', joint: { kind: 'continuous', value: 0, effort: 4 }, props: leafProps([160, 50, 160], 620, { mass_kind: 'datasheet' }) }),
          node('drive/wheel_r', 'bought', 'catalog:wheel_160_pu', { key: 'wheel_160_pu', joint: { kind: 'continuous', value: 0, effort: 4 }, props: leafProps([160, 50, 160], 620, { mass_kind: 'datasheet' }) }),
          node('drive/motor_l', 'bought', 'catalog:gearmotor_37mm_24v', { key: 'gearmotor_37mm_24v', props: leafProps([37, 37, 90], 930, { mass_kind: 'datasheet' }) }),
          node('drive/motor_r', 'bought', 'catalog:gearmotor_37mm_24v', { key: 'gearmotor_37mm_24v', props: leafProps([37, 37, 90], 930, { mass_kind: 'datasheet' }) }),
        ],
      }),
      node('bracket', 'made', 'shape:bracket', { material: 'PETG', process: 'fdm', props: leafProps([40, 20, 17], 9.6, { mass_kind: 'estimate' }) }),
      node('hook', 'made', 'design:hook', {
        params: { reach: 120, lip: 18 }, param_spec: [P('reach', 120, 60, 200), P('lip', 18, 8, 40)],
        material: 'PETG', process: 'fdm', joint: { kind: 'revolute', lo: -10, hi: 90, value: 30, effort: 6 },
        props: leafProps([40, 120, 60], 140, { mass_kind: 'estimate' }),
      }),
      node('battery', 'bought', 'catalog:battery_6s_5ah', { key: 'battery_6s_5ah', props: leafProps([150, 50, 50], null) }),
      node('cart', 'reference', 'lib:trash_cart_96gal', { key: 'trash_cart_96gal', props: leafProps([740, 850, 1100], null) }),
    ],
  }),
  findings: [
    { severity: 'warn', code: 'clash.overlap', path: 'bracket', msg: 'bracket overlaps chassis by 0.8 mm3', value: 0.8, unit: 'mm3', hint: 'raise bracket 1 mm' },
    { severity: 'warn', code: 'joint.limit', path: 'hook', msg: 'pose 95 clamped to 90', value: 95, limit: 90, unit: 'deg' },
    { severity: 'info', code: 'bom.sourcing', path: 'battery', msg: 'no offer recorded', hint: 'anyshape source find battery 6s' },
  ],
};
/** The fixture's state, for tests that need a design in a given condition. */
export const fixture = state;
const costs = { '': 312.4, chassis: 96, drive: 168, 'drive/wheel_l': 24, 'drive/wheel_r': 24, 'drive/motor_l': 60, 'drive/motor_r': 60, bracket: 1.4, hook: 7 };
const shapes = {
  bracket: [
    { id: 'a1', op: 'box', size: [40, 20, 5], pos: [0, 0, 0], rot: [0, 0, 0] },
    { id: 'a2', op: 'cylinder', d: 5, h: 12, pos: [10, 0, 0], hole: true },
    { id: 'a3', op: 'extrude', plane: 'XY', offset: 5, h: 12, profile: [{ shape: 'rect', w: 10, h: 8, x: 0, y: 0 }] },
    { id: 'a4', op: 'fillet', r: 2, edges: 'vertical' },
  ],
};
const library = [
  { _: 'part', key: 'wheel_160_pu', name: 'Polyurethane wheel, 160 mm, 8 mm bore', category: 'wheel' },
  { _: 'part', key: 'gearmotor_37mm_24v', name: 'Gear motor 37 mm, 24 V, 60 rpm', category: 'motor' },
  { _: 'part', key: 'bearing_608zz', name: 'Ball bearing 8x22x7', category: 'bearing' },
  { _: 'part', key: 'm5_socket_cap', name: 'Socket head cap screw M5, ISO 4762', category: 'fastener' },
  { _: 'ref', key: 'trash_cart_96gal', name: '96 gallon wheeled trash cart', category: 'reference' },
  { _: 'ref', key: 'kerb_150', name: 'Street kerb, 150 mm', category: 'reference' },
  { _: 'material', key: 'PETG', name: 'PETG', density: 1.27 },
  { _: 'material', key: '6061-T6', name: 'Aluminium 6061-T6', density: 2.7 },
  { _: 'process', key: 'fdm', name: 'Fused deposition printing' },
  { _: 'process', key: 'cnc', name: 'CNC milling' },
];
let notes = [{ _: 'note', id: 'n1', path: 'hook', text: 'Lip must clear the cart rim by 10 mm', by: 'human' }];
const files_ = [];
const configs = { light: true };

const index = () => {
  const m = new Map();
  const walk = (n) => {
    m.set(n.path, n);
    n.children.forEach(walk);
  };
  walk(state.root);
  return m;
};
const listeners = new Set();
const emit = (t, d) => setTimeout(() => listeners.forEach((l) => l(t, d)), 0);
const changed = () => {
  state.rev++;
  emit('scene', { rev: state.rev });
};
const split = (t) => {
  const i = t.lastIndexOf('.');
  return i < 0 ? ['', t] : [t.slice(0, i).replace(/^\/+|\/+$/g, ''), t.slice(i + 1)];
};

function run(argv) {
  const [verb, ...a] = argv;
  const nodes = index();
  const rows = [];
  const fail = (code, msg) => ({ code: 1, rows, err: rowText({ _: 'error', code, msg }) });
  switch (verb) {
    case 'tree': {
      // as the real verb: a node's cost is its own plus its children's
      const cost = (n) => {
        const vals = [costs[n.path] && !n.children.length ? costs[n.path] : null, ...n.children.map(cost)].filter((v) => v != null);
        return vals.length ? +vals.reduce((s, v) => s + v, 0).toFixed(2) : null;
      };
      for (const n of nodes.values()) rows.push({ _: 'node', path: n.path || '/', kind: n.kind, definition: n.definition, mass_g: n.props.mass_g, cost_usd: cost(n) ?? undefined });
      break;
    }
    case 'bom': {
      // the rows of the real `bom` verb: one per distinct item, then the total
      const lines = new Map();
      for (const n of nodes.values()) {
        if (n.kind !== 'made' && n.kind !== 'bought') continue;
        const key = n.kind === 'made' ? n.definition : n.key;
        const l = lines.get(key) || { _: n.kind, key, qty: 0, unit: costs[n.path] ?? (n.kind === 'made' ? 2 : null) };
        l.qty += 1;
        l.ext = l.unit == null ? null : +(l.unit * l.qty).toFixed(2);
        if (n.kind === 'made') Object.assign(l, { kind: 'estimate', process: n.process });
        else if (l.unit != null) Object.assign(l, { supplier: 'Example Supply', pn: `EX-${key.length}`, date: '2026-12-11', kind: 'datasheet' });
        else Object.assign(l, { status: 'unknown', why: 'no offer recorded' });
        lines.set(key, l);
      }
      rows.push(...lines.values());
      const sum = (k) => +[...lines.values()].filter((l) => l._ === k).reduce((s, l) => s + (l.ext || 0), 0).toFixed(2);
      const total = +(sum('made') + sum('bought')).toFixed(2);
      const budget = state.project.budget_usd;
      rows.push({ _: 'total', made: sum('made'), bought: sum('bought'), shipping: 0, tax: 0, total, budget, left: +(budget - total).toFixed(2), unknown: 1 });
      break;
    }
    case 'check':
      for (const f of state.findings) rows.push({ _: f.severity, ...f, severity: undefined });
      break;
    case 'lib': {
      const q = a.filter((x, i) => !x.startsWith('--') && a[i - 1] !== '--kind').join(' ').toLowerCase(); // --list: always the list
      const k = a.includes('--kind') ? a[a.indexOf('--kind') + 1] : null;
      const kinds = { parts: 'part', refs: 'ref', materials: 'material', processes: 'process' };
      const hits = library.filter((i) => (!q || `${i.key} ${i.name}`.toLowerCase().includes(q)) && (k ? i._ === kinds[k] : !q || i._ === 'part' || i._ === 'ref'));
      if (!hits.length) return fail('lib.none', `nothing matches '${q}'`);
      rows.push(...hits);
      break;
    }
    case 'shape': {
      const [sub, name, ...rest] = a;
      const ops = shapes[name];
      if (sub === 'list') { rows.push(...Object.entries(shapes).map(([n, o]) => ({ _: 'shape', name: n, ops: o.length }))); break; }
      if (!ops && sub !== 'new') return fail('no_shape', `no shape ${name}`);
      if (sub === 'show') ops.forEach((o, i) => rows.push({ _: 'op', index: i, ...o }));
      else if (sub === 'del') shapes[name] = ops.filter((o) => o.id !== rest[0]);
      else if (sub === 'mv') {
        const i = ops.findIndex((o) => o.id === rest[0]);
        const [o] = ops.splice(i, 1);
        ops.splice(+rest[1], 0, o);
      } else if (sub === 'edit') {
        const o = ops.find((x) => x.id === rest[0]);
        for (const kv of rest.slice(1)) {
          const k = kv.split('=')[0], v = kv.slice(k.length + 1);
          o[k] = v[0] === '[' || v[0] === '{' ? JSON.parse(v) : v === 'true' ? true : v === 'false' ? false : v.includes(',') ? v.split(',').map(Number) : isNaN(+v) ? v : +v;
        }
      } else if (sub === 'add') {
        const o = { id: 'a' + (ops.length + 1 + Math.floor(Math.random() * 90)), op: rest[0] };
        for (const kv of rest.slice(1)) {
          const [k, v] = kv.split('=');
          o[k] = isNaN(+v) ? v : +v;
        }
        ops.push(o);
        rows.push({ _: 'op', ...o });
      } else if (sub === 'new') shapes[name] = [];
      else if (sub === 'set') {
        const kv = Object.fromEntries(rest.map((x) => x.split('=')));
        if ('hole' in kv) for (const n of nodes.values()) if (n.definition === `shape:${name}`) Object.assign(n, kv.hole === 'true' ? { kind: 'hole', hole: true } : { kind: 'made', hole: undefined });
      }
      if (sub !== 'show') changed();
      break;
    }
    case 'set':
    case 'unset':
      for (const t of a) {
        const [target, value] = t.split('=');
        const [path, p] = split(target);
        const n = nodes.get(path);
        const spec = n?.param_spec.find((s) => s.name === p);
        if (!spec) return fail('no_param', `${path || '(root)'} has no parameter ${p}`);
        if (verb === 'set' && spec.lo != null && (+value < spec.lo || +value > spec.hi)) {
          return { code: 2, rows, err: rowText({ _: 'error', code: 'bad_value', msg: `${target}: ${value} is outside ${spec.lo} to ${spec.hi}`, hint: `${p} runs ${spec.lo} to ${spec.hi} ${spec.unit}` }) };
        }
        n.params[p] = verb === 'set' ? +value : spec.default;
        n.overridden = verb === 'set' ? [...new Set([...n.overridden, p])] : n.overridden.filter((x) => x !== p);
        rows.push({ _: verb, path, param: p, value: n.params[p] });
      }
      changed();
      break;
    case 'pose':
      for (const t of a) {
        const [path, value] = t.split('=');
        const n = nodes.get(path);
        if (!n?.joint) return fail('no_joint', `${path} has no joint`);
        n.joint = { ...n.joint, value: +value };
        rows.push({ _: 'pose', path, value: +value });
      }
      changed();
      break;
    case 'view': {
      // the event the real verb sends (commands/view.py)
      let d = { paths: a.slice(1), path: a[1] };
      if (a[0] === 'section') {
        const [axis, off] = a[1] === 'off' ? [null, null] : a.length > 2 ? [a[1], a[2]] : a[1].split('=');
        d = { axis, offset: off == null ? null : +off };
      } else if (a[0] === 'explode') d = { k: +a[1] };
      else if (a[0] === 'camera') d = { view: a[1] };
      else if (a[0] === 'zoom') d = { k: { in: 1.25, out: 0.8 }[a[1]] ?? +a[1] };
      emit('view', { op: a[0], ...d });
      rows.push({ _: 'view', op: a[0] });
      break;
    }
    case 'add': {
      const [at, name, use] = a, parent = at === '/' ? '' : at;
      const p = nodes.get(parent);
      if (!p || p.kind !== 'assembly') return fail('no_parent', `no assembly at ${parent || '(root)'}`);
      const path = parent ? `${parent}/${name}` : name;
      const shape = use.startsWith('shape:');
      p.children.push(node(path, shape ? 'made' : 'bought', shape ? use : `catalog:${use}`,
        { key: shape ? null : use, material: shape ? 'PETG' : null, process: shape ? 'fdm' : null, props: leafProps([20, 20, 20], shape ? 8 : null) }));
      rows.push({ _: 'add', path, use });
      changed();
      break;
    }
    case 'config':
      if (a[0] === 'list') for (const n of Object.keys(configs)) rows.push({ _: 'config', name: n, set: 1 });
      else if (a[0] === 'save') configs[a[1]] = true;
      else if (a[0] === 'load' && !configs[a[1]]) return fail('no_config', `no variant ${a[1]}`);
      rows.push({ _: 'config', name: a[1], [a[0]]: true });
      if (a[0] === 'load') changed();
      break;
    case 'swap':
      rows.push({ _: 'swap', path: a[0], definition: a[1] });
      changed();
      break;
    case 'place': {
      const n = nodes.get(a[0]);
      if (!n) return fail('no_node', `no node at ${a[0]}`);
      const kv = Object.fromEntries(a.slice(1).map((s) => [s.split('=')[0], s.slice(s.indexOf('=') + 1)]));
      const kind = ['flush', 'concentric'].find((k) => k in kv);
      if (a[1] === '--clear') { delete n.meta.place; delete n.meta.mate; }
      else if (kind || 'offset' in kv || 'flip' in kv) { // a mate: FACE,OTHER:FACE, then offset and flip alone
        const m = kind ? /^(.+?),([^,:=\s]+):(.+)$/.exec(kv[kind]) : null;
        if (kind ? !m || !nodes.get(m[2]) : !n.meta.mate) return fail('bad_value', `${kind || 'offset'}: expected FACE,OTHER:FACE`);
        const mate = kind ? { kind, on: m[2], a: m[3], b: m[1], axis: [0, 0, 1] } : { ...n.meta.mate }; // axis: as the build would answer
        if ('offset' in kv) mate.offset = +kv.offset;
        if ('flip' in kv) mate.flip = kv.flip === 'true';
        n.meta = { ...n.meta, mate, place: { mate } };
      } else if (n.meta.mate) return fail('bad_value', `${a[0]} is held by a mate (${n.meta.mate.kind} on ${n.meta.mate.on}), so it does not move by hand`);
      else if ('at' in kv) { // where it is and how it is turned in its parent; the fixture's parts turn about z only
        const at = kv.at.split(',').map(Number), w = (+(kv.rot || '0,0,0').split(',')[2] * Math.PI) / 180;
        n.local = [Math.cos(w), -Math.sin(w), 0, at[0], Math.sin(w), Math.cos(w), 0, at[1], 0, 0, 1, at[2], 0, 0, 0, 1];
        n.meta = { ...n.meta, place: { pos: at } };
      } else n.meta = { ...n.meta, place: Object.fromEntries(a.slice(1).map((kv) => [kv.split('=')[0], kv.split('=')[1].split(',').map(Number)])) };
      rows.push({ _: 'place', path: a[0] });
      changed();
      break;
    }
    case 'undo':
    case 'redo':
      rows.push({ _: verb, ok: true, ...(a[0] === '--peek' && { peek: true }) });
      if (a[0] !== '--peek') changed();
      break;
    case 'note':
      if (a[0] === 'list') rows.push(...notes);
      else if (a[0] === 'add') {
        // `--k v` and `--k=v`, as argparse reads them
        const opt = (k) => {
          const eq = a.find((x) => x.startsWith(`${k}=`));
          return eq ? eq.slice(k.length + 1) : a.includes(k) ? a[a.indexOf(k) + 1] : '';
        };
        const n = { _: 'note', id: 'n' + (notes.length + 1), text: a[1], path: opt('--path') || undefined, by: opt('--by') || 'agent' };
        if (opt('--face')) n.face = +opt('--face');
        if (opt('--at')) n.at = opt('--at').split(',').map(Number);
        notes = [...notes, n];
        rows.push(n);
        emit('notes', {});
      } else if (a[0] === 'resolve') {
        notes = notes.map((n) => (n.id === a[1] ? { ...n, resolved: '2026-12-12T03:30:00' } : n));
        emit('notes', {});
      }
      break;
    case 'report':
    case 'export':
    case 'draw': {
      if (a.includes('--help')) { // as the real verb answers it
        rows.push({ _: 'verb', name: verb, args: verb === 'export' ? '[PATH ...] [--step --iges --brep --stl --3mf --gltf --dxf --all] [--face N] [--files]' : '[PATH]' });
        break;
      }
      const made = { report: ['report.html', 'report.md'], export: ['step/cart_mover.step', 'stl/cart_mover-chassis.stl'], draw: ['drawings/cart_mover-chassis.pdf', 'drawings/cart_mover-chassis.svg'] }[verb];
      for (const f of made) {
        if (!files_.includes(f)) files_.push(f);
        rows.push({ _: 'file', path: `out/${f}`, bytes: 1000 + f.length * 913 });
      }
      if (verb === 'report') {
        sheetRev = revOf();
        // as the real verb: the sheet is written either way, and the exit says whether the design has errors
        const errors = state.findings.filter((f) => f.severity === 'error').length;
        rows.push({ _: 'report', path: 'out/report.html', gaps: 0, errors });
        if (errors) return { code: 1, rows, err: '' };
      }
      break;
    }
    case 'batch': {
      for (const line of a.slice(a.indexOf('--') + 1)) {
        const r = run(splitArgs(line));
        rows.push(...r.rows);
        if (r.code) return { code: r.code, rows, err: r.err };
      }
      break;
    }
    case 'remove':
    case 'duplicate': {
      const n = nodes.get(a[0]);
      const up = n && nodes.get(a[0].includes('/') ? a[0].slice(0, a[0].lastIndexOf('/')) : '');
      if (!n || !up) return fail('no_node', `no node at ${a[0]}`);
      if (verb === 'remove') {
        up.children = up.children.filter((c) => c !== n);
        rows.push({ _: 'removed', path: a[0] });
      } else {
        const c = JSON.parse(JSON.stringify(n)), stem = n.name.replace(/\d+$/, '');
        let i = 2;
        while (up.children.some((x) => x.name === `${stem}${i}`)) i++;
        c.name = `${stem}${i}`;
        c.path = up.path ? `${up.path}/${c.name}` : c.name;
        const pos = a[1] ? a[1].slice(4).split(',').map(Number) : [(n.props.size?.[0] || 20) + 1, 0, 0];
        c.local = [1, 0, 0, pos[0], 0, 1, 0, pos[1], 0, 0, 1, pos[2], 0, 0, 0, 1];
        up.children.push(c);
        rows.push({ _: 'duplicated', path: c.path, from: a[0] });
      }
      changed();
      break;
    }
    case 'lock':
    case 'unlock':
      for (const p of a) {
        if (!nodes.get(p)) return fail('no_node', `no node at ${p}`);
        nodes.get(p).locked = verb === 'lock';
        rows.push({ _: verb, path: p });
      }
      changed();
      break;
    default:
      return { code: 2, rows, err: rowText({ _: 'error', code: 'usage', msg: `the fixture has no verb ${verb}`, hint: 'run the window on a project: anyshape open' }) };
  }
  return { code: 0, rows, err: '' };
}

export async function cmd(argv) {
  const t = performance.now();
  await new Promise((r) => setTimeout(r, 30));
  const res = run(argv.map(String));
  const out = res.rows.map((r) => JSON.stringify(r)).join('\n');
  emit('log', { argv, code: res.code, ms: Math.round(performance.now() - t) });
  return { code: res.code, out, err: res.err, rows: res.rows };
}

// revisions look like the real ones (hex), so the sheet can name the one it was written for
const revOf = () => (0xa0c000 + state.rev).toString(16);
let sheetRev = null;

export async function scene() {
  return JSON.parse(JSON.stringify({ rev: revOf(), project: state.project, root: state.root, findings: state.findings }));
}

export async function mesh() {
  throw new Error('the fixture has no meshes');
}

const SHEET = `<!doctype html><meta charset="utf-8"><body style="font:14px/1.5 Georgia,serif;max-width:720px;margin:24px auto;color:#222;background:#fff">
<h1>cart_mover</h1><h2>1. Gap</h2><p>Take a 96 gal trash cart to the street and back, within $400.</p>
<h2>2. Design</h2><p>Two driven wheels under a plate chassis; a hook grips the cart rim.</p>
<h2>3. Bill of materials</h2><p>Total $312.40 of $400.</p></body>`;

export async function file(path) {
  if (path === 'report.html') return new Response(`${SHEET}<p>Report, revision ${sheetRev || revOf()}</p>`, { headers: { 'Content-Type': 'text/html' } });
  if (files_.includes(path)) return new Response('fixture file ' + path);
  return new Response('not found', { status: 404 });
}

export async function reply() {
  return new Response('{}');
}

export function events(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export async function files() {
  return { files: files_.map((f, i) => ({ path: f, bytes: 1000 + f.length * 913, mtime: 1765500000 + 60 * i })), changed: 1765500000 + 30 };
}
