// Direct manipulation in the view: drag a part, its handles (size, lift, turn), the dimensions beside
// them, box selection, nudges, the snap menu and the hint line. `createHands(v)` gets the viewport's
// insides and answers the calls of a view tool (viewport.js, "view tools").
//
// A gesture previews by matrices alone; the model is not asked until it ends, and then by one command
// (`place`, `shape edit`, `duplicate`; several parts as one `batch --one-step`). The preview stands
// until the scene that came of it is drawn, so nothing jumps back in between.
import * as THREE from '../vendor/three/three.module.js';
import { middle, resized } from './sizing.js';
import { together } from '../shell/commands.js';
import { settled, turn } from '../core/turn.js';
import { typed } from '../shell/inspector.js';
import { len, shown } from '../core/dom.js';

const V3 = THREE.Vector3, M4 = THREE.Matrix4, DEG = 180 / Math.PI;
const SNAPS = len.mm === 1 ? [0, 0.1, 0.25, 0.5, 1, 2, 5] : [0, 0.01, 0.02, 0.05, 0.1, 0.25].map((x) => x * len.mm);
const REACH = 14, NEAR = 9; // px: how near a handle a press takes it; over the part itself, which is there to be dragged, nearer
const APART = 30; // px between two handles: no press is within reach of both
const PAUSE = 400; // ms without a press that end a burst of nudges: one command and one undo step each
const KEEP = 90; // px: how far the pointer may stray before a handle's numbers go
const clean = (x, q = 1e4) => Math.round(x * q) / q + 0;

export function createHands(v) {
  const { store, items, nodes, canvas } = v;
  if (!document.querySelector('link[data-hands]')) {
    const link = document.createElement('link');
    Object.assign(link, { rel: 'stylesheet', href: new URL('./hands.css', import.meta.url).href });
    link.dataset.hands = '';
    document.head.append(link);
  }
  const root = document.createElement('div');
  root.className = 'hd';
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const hint = document.createElement('div');
  hint.className = 'hd-hint';
  hint.hidden = true;
  root.append(svg, hint);
  v.el.append(root);
  const pool = new Map(); // svg element by name, made once and reused every frame
  const used = new Set();
  function draw(name, cls, d) {
    let e = pool.get(name);
    if (!e) { e = document.createElementNS(svg.namespaceURI, 'path'); e.dataset.h = name; pool.set(name, e); svg.append(e); }
    if (e.getAttribute('class') !== cls) e.setAttribute('class', cls);
    e.setAttribute('d', d);
    used.add(name);
  }

  // the keys follow the pointer out of a list, where a part was picked, into the view; never out of a field
  canvas.addEventListener('pointerenter', () => { if (document.activeElement?.closest?.('#tree, #bottom') && !document.activeElement.matches('input, textarea, select, [contenteditable]')) canvas.focus({ preventScroll: true }); });

  // -- snap --------------------------------------------------------------------------------------
  let step = 1, snapKey = null;
  const menu = document.createElement('label');
  menu.className = 'hd-snap';
  const pick = document.createElement('select');
  pick.setAttribute('aria-label', 'Snap step');
  for (const s of SNAPS) pick.add(new Option(s ? `${shown(s)} ${len.unit}` : 'Off', String(s)));
  menu.append('Snap', pick);
  root.append(menu);
  pick.addEventListener('change', () => { step = +pick.value; store.savePref?.(snapKey, step); canvas.focus({ preventScroll: true }); });
  function readSnap() {
    const k = `snap.${store.get('scene')?.project?.dir || store.get('scene')?.project?.name || ''}`;
    if (k === snapKey) return;
    snapKey = k;
    const first = store.get('settings')?.snap ?? 1; // the window's setting for a new project
    const s = Number(store.pref?.(k, first) ?? first);
    step = s === 0 ? 0 : SNAPS.slice(1).reduce((a, b) => (Math.abs(b - s) < Math.abs(a - s) ? b : a)); // the nearest, in another unit
    pick.value = String(step);
  }
  /** The move nearest `d` that takes `from` onto the grid. */
  const onto = (from, d) => (step ? clean(snapped(from + d) - from) : snapped(d));
  const snapped = (x) => clean(step ? Math.round(x / step) * step : Math.round(x * 100) / 100);

  // -- what the handles stand on -------------------------------------------------------------------
  let t = null, dirty = true; // {paths, F, Fi, box, own, its, mated}: see aim()
  let drag = null; // the gesture in hand
  let live = null; // what the parts are drawn with: {D} a move in the design frame, {k, about} a size in the part's own
  const under = v.under;
  function chosen() {
    const ps = [...new Set(store.get('selection')?.paths || [])].filter((p) => p !== '' && nodes.has(p));
    return ps.filter((p) => !ps.some((q) => q !== p && under(p, q)));
  }
  const mate = (path) => { const m = nodes.get(path)?.meta?.mate; return m && !m.broken ? m : null; };
  const locked = (path) => { for (let p = path; ; p = p.slice(0, p.lastIndexOf('/'))) { if (nodes.get(p)?.locked) return p; if (!p.includes('/')) return null; } };
  const itemsOf = (paths) => [...items.values()].filter((it) => it.mesh && paths.some((p) => under(it.path, p)));
  function frameOf(paths) { // the parent's frame: its ground plane is where parts move; parts of several parents share the design's
    const up = new Set(paths.map((p) => p.slice(0, Math.max(0, p.lastIndexOf('/')))));
    return up.size === 1 ? v.parentWorld(paths[0]) : new M4();
  }
  const _p = new V3();
  function grow(box, it, M) { // the part's true extent in the frame M takes it to
    const g = v.geom(it.key);
    if (!g?.ready) return;
    const P = g.data.positions;
    if (upright(M) || P.length > 9e5) return box.union(trueBox(it, g).applyMatrix4(M));
    const b = new THREE.Box3(), W = it.node.props?.bbox;
    for (let i = 0; i < P.length; i += 3) b.expandByPoint(_p.fromArray(P, i).applyMatrix4(M));
    const toF = M.clone().multiply(it.world.clone().invert()); // from the design's frame, in which the application measured it
    if (W?.length === 6 && upright(toF)) correct(b, boxOf(W).applyMatrix4(toF));
    box.union(b);
  }
  const upright = (M) => [0, 1, 2, 4, 5, 6, 8, 9, 10].every((i) => { const a = Math.abs(M.elements[i]); return a < 1e-6 || Math.abs(a - 1) < 1e-6; });
  const boxOf = (b) => new THREE.Box3(new V3(b[0], b[1], b[2]), new V3(b[3], b[4], b[5]));
  /** A mesh's corners lie on a round face, so its box falls short by up to the mesh's tolerance (0.1 mm): each
   * side goes to where the application measured it. Farther off than that can be, the measure is a bound, not a size. */
  function correct(b, e) {
    for (const m of ['min', 'max']) for (const a of ['x', 'y', 'z']) if (Math.abs(e[m][a] - b[m][a]) < 0.3) b[m][a] = clean(e[m][a], 1e6);
    return b;
  }
  function trueBox(it, g) { // in the part's own frame
    const b = g.faces.boundingBox.clone(), { bbox, size } = it.node.props || {};
    if (bbox?.length === 6 && upright(it.world)) return correct(b, boxOf(bbox).applyMatrix4(it.world.clone().invert()));
    if (size?.length !== 3) return b;
    // ponytail: turned, only its size is known exactly; what is round about its place is centred there, anything
    // else about its mesh (within 0.05 mm); trigger: a number off by that; upgrade: the own box in Node.props
    const c = b.getCenter(new V3()).toArray(), at = middle(it.node.meta?.ops);
    return correct(b, boxOf([-1, 1].flatMap((s) => c.map((x, i) => (at?.[i] ?? x) + (s * size[i]) / 2))));
  }
  function aim() {
    dirty = false;
    t = null;
    const paths = (store.get('tool') || 'select') === 'select' && !store.get('sketch') ? chosen() : [];
    if (!paths.length || paths.some(locked)) return;
    const its = itemsOf(paths).filter((it) => it.group.visible);
    const F = frameOf(paths), Fi = F.clone().invert(), box = new THREE.Box3();
    for (const it of its) grow(box, it, new M4().multiplyMatrices(Fi, v.rest(it)));
    if (box.isEmpty()) return;
    let own = null;
    const n = nodes.get(paths[0]), def = String(n.definition || '');
    if (paths.length === 1 && def.startsWith('shape:') && its.length === 1 && its[0].path === paths[0]) {
      const ops = n.meta?.ops, g = v.geom(its[0].key);
      if (ops?.length && g?.ready) own = { W: v.rest(its[0]), Wi: v.rest(its[0]).invert(), box: trueBox(its[0], g), ops, shape: def.slice(6), key: its[0].key };
    }
    t = { paths, F, Fi, box, own, its, mated: paths.some(mate) };
  }

  // -- the preview ---------------------------------------------------------------------------------
  const scaled = (k, about) => new M4().makeTranslation(...about).multiply(new M4().makeScale(...k)).multiply(new M4().makeTranslation(...about.map((x) => -x)));
  /** Draw the parts in hand where the gesture has them; called again whenever the viewport re-places everything. */
  function apply() {
    if (!live) return;
    const S = live.k && scaled(live.k, live.about);
    for (const it of live.its) {
      if (!items.has(it.path)) continue;
      const M = v.rest(it);
      if (live.D) M.premultiply(live.D);
      if (S && it.shown === live.key) M.multiply(S); // the old mesh stretched; its new one arrives at size
      const to = live.copies ? live.copies.get(it) : [it.group];
      for (const o of to || []) { o.matrix.copy(M); o.matrixWorldNeedsUpdate = true; }
    }
    v.invalidate();
  }
  function show(next) { live = next && { its: t ? t.its : [], ...live, ...next }; apply(); }
  function drop() { // back to what the scene says
    if (live?.copies) for (const os of live.copies.values()) for (const o of os) o.removeFromParent();
    live = null;
    dirty = true;
    v.placeAll();
    v.invalidate();
  }
  function copies(its) { // Alt: stand-ins that move while the originals stay; they share the parts' geometry
    const m = new Map();
    for (const it of its) {
      const os = [new THREE.Mesh(it.mesh.geometry, it.mesh.material), new THREE.LineSegments(it.edges.geometry, it.edges.material)];
      for (const o of os) { o.matrixAutoUpdate = false; v.marks.add(o); }
      m.set(it, os);
    }
    return m;
  }
  // a part held off the plane leaves its shadow there: its own mesh flattened, each pixel darkened once
  const shadowMat = new THREE.MeshBasicMaterial({ color: '#0d1117', transparent: true, opacity: 0.45, depthWrite: false, side: THREE.DoubleSide,
    stencilWrite: true, stencilFunc: THREE.EqualStencilFunc, stencilRef: 0, stencilZPass: THREE.IncrementStencilOp });
  const shadow = new THREE.Group();
  shadow.matrixAutoUpdate = false;
  v.scene.add(shadow);
  function castShadow() { // before a frame is drawn
    const on = t && !v.cut() && Math.abs(height()) > 0.01 ? t.its.filter((it) => it.mesh).slice(0, 200) : [];
    while (shadow.children.length > on.length) shadow.children.pop().parent = null;
    on.forEach((it, i) => {
      let m = shadow.children[i];
      if (!m) { m = new THREE.Mesh(it.mesh.geometry, shadowMat); m.matrixAutoUpdate = false; m.renderOrder = -0.5; m.frustumCulled = false; shadow.add(m); }
      m.geometry = it.mesh.geometry;
      const from = live?.copies?.get(it)?.[0].matrix || it.group.matrix;
      m.matrix.copy(t.F).multiply(new M4().makeScale(1, 1, 0)).multiply(t.Fi).multiply(from);
      m.matrixWorldNeedsUpdate = true;
    });
  }

  // -- geometry of the handles ---------------------------------------------------------------------
  const moved = (p) => (live?.D ? p.applyMatrix4(live.D) : p);
  const inF = (x, y, z) => moved(new V3(x, y, z).applyMatrix4(t.F));
  const inOwn = (x, y, z) => moved(new V3(x, y, z).applyMatrix4(t.own.W));
  const boxOwn = () => (live?.k ? t.own.box.clone().applyMatrix4(scaled(live.k, live.about)) : t.own.box);
  function boxF() {
    if (!live?.k) return t.box;
    return boxOwn().clone().applyMatrix4(new M4().multiplyMatrices(t.Fi, t.own.W));
  }
  /** How far the parts stand off the plane now. */
  const height = () => boxF().min.z + (live?.D ? new V3().setFromMatrixPosition(live.D).dot(dirs(t.F)[2]) : 0);
  const dirs = (M) => [0, 1, 2].map((i) => new V3().setFromMatrixColumn(M, i).normalize());
  function eye(at) { // from a point toward the viewer
    const c = v.camera();
    return c.isOrthographicCamera ? new V3(0, 0, 1).applyQuaternion(c.quaternion) : c.position.clone().sub(at).normalize();
  }
  const screen = (p) => v.project(p.toArray());
  const gap = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

  /** Every handle that shows now: {id, kind, at (world), ...}. */
  function handles() {
    if (!t) return [];
    const out = [], B = boxF(), c = B.getCenter(new V3()), mid = inF(c.x, c.y, c.z), px = v.worldPerPixel(mid), e = eye(mid);
    const [X, Y, Z] = dirs(t.F), taken = [], back = new V3(0, 0, 1).applyQuaternion(v.camera().quaternion);
    const apart = (p) => { const s = screen(p); return taken.every((q) => gap(q, s) >= APART); };
    const put = (h) => { taken.push(screen(h.at)); out.push(h); };
    /** Out along `dir` until it covers no handle set before it. */
    const clear = (p, dir) => { for (let i = 0; i < 16 && !apart(p); i++) p.addScaledVector(dir, 6 * px); return p; };
    if (t.own) {
      const b = boxOwn(), m = b.getCenter(new V3()), s = b.getSize(new V3()), D = dirs(t.own.W), [x, y, z] = D;
      // a footprint too small on screen for its handles: they stand out from it
      const out2 = (i) => Math.max(0, (2.2 * APART * px) / Math.max(0.5, Math.sqrt(Math.max(0, 1 - D[i].dot(e) ** 2))) - s.getComponent(i)) / 2;
      const ox = out2(0), oy = out2(1), xs = [b.min.x - ox, b.max.x + ox], ys = [b.min.y - oy, b.max.y + oy];
      // seen from the side a corner hides the one behind it: the nearer stays
      [0, 1, 2, 3].map((i) => ({ id: `c${i >> 1}${i & 1}`, kind: 'size', axes: 'xy', sx: i >> 1, sy: i & 1, at: inOwn(xs[i >> 1], ys[i & 1], b.min.z) }))
        .sort((p, q) => q.at.dot(back) - p.at.dot(back)).forEach((h) => apart(h.at) && put(h));
      if (Math.abs(z.dot(e)) < 0.97) put({ id: 'top', kind: 'size', axes: 'z', at: clear(inOwn(m.x, m.y, b.max.z), z) });
      const sides = [...[0, 1].map((sx) => ({ id: `x${sx}`, axes: 'x', sx, at: inOwn(xs[sx], m.y, b.min.z), d: x })), ...[0, 1].map((sy) => ({ id: `y${sy}`, axes: 'y', sy, at: inOwn(m.x, ys[sy], b.min.z), d: y }))];
      for (const { d, ...h } of sides) if (Math.abs(d.dot(e)) < 0.97 && apart(h.at)) put({ kind: 'size', ...h });
    }
    if (Math.abs(Z.dot(e)) < 0.97) put({ id: 'lift', kind: 'lift', at: clear(inF(c.x, c.y, B.max.z + 36 * px), Z), from: inF(c.x, c.y, B.max.z) });
    if (!t.mated) {
      const sx = X.dot(back) > -1e-3 ? 1 : -1, sy = Y.dot(back) > -1e-3 ? 1 : -1;
      const turns = [
        // off the nearest corner, between the two sides' numbers, which would cover it
        ['rz', Z, X, Y, [(sx > 0 ? B.max.x : B.min.x) + sx * 36 * px, (sy > 0 ? B.max.y : B.min.y) + sy * 36 * px, B.min.z], X.clone().multiplyScalar(sx).addScaledVector(Y, sy).normalize(), 1],
        ['rx', X, Y, Z, [c.x, c.y + sy * 36 * px, B.max.z + 16 * px], Y, sy],
        ['ry', Y, Z, X, [c.x + sx * 36 * px, c.y, B.max.z + 16 * px], X, sx],
      ];
      for (const [id, axis, u, w, p, along, s] of turns) {
        // its plane is edge-on, to the view or from where it stands: nothing to turn in
        if (Math.min(Math.abs(axis.dot(e)), Math.abs(axis.dot(back))) < 0.15) continue;
        const at = clear(inF(...p), along.clone().multiplyScalar(s)), centre = mid.clone().addScaledVector(axis, at.clone().sub(mid).dot(axis)), r = at.clone().sub(centre);
        put({ id, kind: 'turn', axis, u, w, at, centre, r: r.length(), a0: Math.atan2(r.dot(w), r.dot(u)), px });
      }
    }
    return out;
  }
  function handleAt(x, y) {
    let best = null, d = REACH;
    for (const h of handles()) {
      const s = screen(h.at), r = Math.hypot(s.x - x, s.y - y);
      if (r < d) { d = r; best = h; }
    }
    if (best && d > NEAR && t.paths.some((p) => under(v.pick(x, y, { edges: false })?.path || '', p))) return null;
    return best;
  }

  // -- pointer to model ------------------------------------------------------------------------------
  function alongAxis(x, y, p0, d) { // how far along the line p0 + s d the pointer is
    const { ray } = v.rayAt(x, y), w = ray.origin.clone().sub(p0), b = d.dot(ray.direction), den = 1 - b * b;
    return den < 1e-3 ? 0 : (d.dot(w) - b * ray.direction.dot(w)) / den;
  }
  /** Where the pointer is on the plane through p0 spanned by u and w; seen edge-on, along the one of them that shows. */
  function onPlane(x, y, p0, u, w) {
    const { ray } = v.rayAt(x, y), n = new V3().crossVectors(u, w), dn = n.dot(ray.direction);
    if (Math.abs(dn) < 0.1) {
      const d = Math.abs(u.dot(ray.direction)) <= Math.abs(w.dot(ray.direction)) ? u : w;
      return p0.clone().addScaledVector(d, alongAxis(x, y, p0, d));
    }
    const s = n.dot(p0.clone().sub(ray.origin)) / dn;
    return s > 0 || v.camera().isOrthographicCamera ? ray.origin.clone().addScaledVector(ray.direction, s) : null; // above the horizon
  }

  // -- sizes ---------------------------------------------------------------------------------------
  /** The scale that gives handle `h` the sizes `want` ({x, y, z} in mm), and the point that stays. */
  function sizeTo(h, want, { shift, alt } = {}) {
    const b = t.own.box, s = b.getSize(new V3()), m = b.getCenter(new V3());
    const about = [h.sx == null || alt ? m.x : h.sx ? b.min.x : b.max.x, h.sy == null || alt ? m.y : h.sy ? b.min.y : b.max.y, b.min.z];
    const k = ['x', 'y', 'z'].map((a) => (want[a] != null && s[a] > 1e-9 ? want[a] / s[a] : 1));
    if (shift) k.fill(k.reduce((a, c) => (Math.abs(Math.log(c)) > Math.abs(Math.log(a)) ? c : a), 1));
    return { k, about, key: t.own.key };
  }
  function resize({ k, about }) {
    if (k.every((x) => Math.abs(x - 1) < 1e-9)) return drop();
    const { own, paths } = t;
    return commit(() => {
      const one = resized(own.ops, own.shape, k, about);
      if (one) return [one.length ? one : null];
      // the whole shape is scaled about its own origin, then moved so the point that stays does
      const back = new V3(...about).multiplyScalar(1 - k[0]).applyMatrix4(new M4().extractRotation(own.W));
      return [['shape', 'scale', own.shape, String(+k[0].toPrecision(9))], back.length() > 1e-6 && !mate(paths[0]) ? moveLine(paths[0], shiftBy(back)) : null];
    });
  }

  // -- moves ---------------------------------------------------------------------------------------
  /** The command that moves a node by D (design frame): its own move with D on top, or its mate's offset. */
  function moveLine(path, D) {
    const n = nodes.get(path), P = v.parentWorld(path), held = mate(path);
    if (held) {
      const s = along(held, P, new V3().setFromMatrixPosition(D));
      return s ? ['place', path, `offset=${clean((+held.offset || 0) + s, 1e3)}`] : null;
    }
    const was = n.meta?.place || {};
    const { pos, rot } = v.decompose(P.clone().invert().multiply(D).multiply(P).multiply(v.trs(was.pos, was.rot)));
    return ['place', path, `pos=${pos.join(',')}`, `rot=${rot.join(',')}`];
  }
  const along = (held, P, d) => (held.axis ? clean(d.dot(new V3(...held.axis).transformDirection(P)), 1e3) : 0);
  /** A move as the mate of a single held part lets it go. */
  function allowed(d, paths = t.paths) {
    const held = paths.length === 1 && mate(paths[0]);
    if (!held) return d;
    const P = v.parentWorld(paths[0]);
    return held.axis ? new V3(...held.axis).transformDirection(P).multiplyScalar(along(held, P, d)) : new V3();
  }
  function whyHeld(path) {
    const m = mate(path);
    v.say(`${path} is held by a mate (${m.kind} on ${m.on}): it moves only ${m.kind === 'flush' ? 'out of the face' : 'along the axis'}, as the mate's offset.`, 'warn');
  }
  const worldMove = (F, x, y, z) => { const [X, Y, Z] = dirs(F); return new V3().addScaledVector(X, x).addScaledVector(Y, y).addScaledVector(Z, z); };
  const shiftBy = (d) => new M4().makeTranslation(d.x, d.y, d.z);

  // -- commands ------------------------------------------------------------------------------------
  let waiting = 0;
  /** A gesture's command, after every command before it: `lines()` reads the scene they left. `until(next)` holds it. */
  function commit(lines, until) {
    waiting++;
    return turn(async (next) => {
      if (until) { await until(next); await settled(); }
      const argvs = lines().filter(Boolean);
      let res = null;
      if (argvs.length) {
        const rev = store.get('scene')?.rev, argv = together(argvs);
        res = await v.cmd(argv).catch((e) => ({ code: 1, err: String(e) }));
        if (res?.code) store.set('say', { res, argv });
        else if (!await settled()) await v.settled(rev);
      }
      if (!--waiting && live && !drag && !live.its.some((it) => it.pend)) drop();
      return res;
    });
  }

  // -- nudges --------------------------------------------------------------------------------------
  let queue = null; // {paths, d, again, sent}: the burst of nudges in hand
  /** Move the selection by (x, y, z) mm along its parent's axes. */
  function moveBy(x, y, z) {
    const paths = chosen();
    if (!paths.length) return null;
    const stuck = paths.map(locked).find(Boolean);
    if (stuck) { v.say(`${stuck} is locked.`, 'warn'); return null; }
    const d = allowed(worldMove(frameOf(paths), x, y, z), paths);
    if (paths.length === 1 && mate(paths[0]) && d.length() < 1e-9) { whyHeld(paths[0]); return null; }
    if (drag) return null;
    if (dirty) aim();
    const D = (live?.D ? live.D.clone() : new M4()).premultiply(shiftBy(d));
    live = null;
    show({ D, its: itemsOf(paths) });
    if (queue && queue.paths.join() === paths.join()) { queue.d.add(d); queue.again?.(); return queue.sent; }
    const q = queue = { paths, d };
    const rest = (next) => new Promise((done) => {
      let timer = 0;
      q.again = () => { clearTimeout(timer); timer = setTimeout(done, PAUSE); };
      q.again();
      next.then(done); // something else was asked for: the burst is over
    });
    return q.sent = commit(() => { if (queue === q) queue = null; return paths.map((p) => moveLine(p, shiftBy(q.d))); }, rest);
  }
  /** An arrow key: one snap step (Shift ten) along the ground axis that points that way on screen; with Ctrl, in height. */
  function nudge(e) {
    const paths = chosen();
    if (!paths.length || e.altKey || !e.key.startsWith('Arrow')) return false;
    const n = (step || 0.1) * (e.shiftKey ? 10 : 1), up = e.key === 'ArrowUp' ? 1 : e.key === 'ArrowDown' ? -1 : 0;
    if (e.ctrlKey || e.metaKey) { if (up) moveBy(0, 0, up * n); return !!up; }
    const [X, Y, Z] = dirs(frameOf(paths)), q = v.camera().quaternion;
    const right = new V3(1, 0, 0).applyQuaternion(q), ahead = new V3(0, 1, 0).applyQuaternion(q).add(new V3(0, 0, -1).applyQuaternion(q));
    ahead.addScaledVector(Z, -ahead.dot(Z));
    const xIsRight = Math.abs(right.dot(X)) >= Math.abs(right.dot(Y)) - 1e-3;
    const [a, dir] = up ? [xIsRight ? Y : X, ahead] : [xIsRight ? X : Y, right];
    const by = (up || (e.key === 'ArrowRight' ? 1 : -1)) * (Math.sign(clean(dir.dot(a))) || 1) * n;
    if (a === X) moveBy(by, 0, 0); else moveBy(0, by, 0);
    return true;
  }

  // -- gestures ------------------------------------------------------------------------------------
  const HINTS = {
    move: [['Shift', 'straight line'], ['Alt', 'a copy']], corner: [['Shift', 'keep proportions'], ['Alt', 'about the centre']],
    side: [['Shift', 'keep proportions'], ['Alt', 'about the centre']], top: [['Shift', 'keep proportions']], turn: [['Shift', '45° steps']],
  };
  function say(keys) {
    hint.hidden = !keys?.length;
    hint.replaceChildren(...(keys || []).map(([k, what]) => {
      const s = document.createElement('span'), b = document.createElement('kbd');
      b.textContent = k;
      s.append(b, what);
      return s;
    }));
  }
  function hintFor(h) {
    if (h.kind === 'turn') return say(HINTS.turn);
    if (h.kind !== 'size') return say(null);
    return say(HINTS[h.axes === 'xy' ? 'corner' : h.axes === 'z' ? 'top' : 'side']);
  }

  let hot = null, pinned = false; // the handle whose numbers show; a clicked one keeps them
  function down(e) {
    if ((store.get('tool') || 'select') !== 'select' || store.get('sketch')) return false;
    if (dirty && !live) aim();
    const x = e.clientX, y = e.clientY, h = t && !live?.copies && !live?.k ? handleAt(x, y) : null;
    pinned = false;
    for (const n of nums) n._held = false;
    if (h) {
      hot = h.id;
      pinned = true;
      drag = { x, y, h, kind: h.kind, far: 2 };
    } else {
      hot = null;
      const hit = v.pick(x, y, { edges: false });
      drag = hit ? { x, y, kind: 'move', far: 4, hit, alt: e.altKey } : v.boxes(e) ? { x, y, kind: 'box', far: 4 } : null;
    }
    v.invalidate();
    return !!drag; // empty space is the camera's
  }
  function begin(e) { // the press has become a drag
    const g = drag;
    g.on = true;
    if (g.kind === 'box') return true;
    if (g.kind === 'move') {
      if (!chosen().some((p) => under(g.hit.path, p))) { // what is not selected is selected by dragging it
        const cur = e.shiftKey ? store.get('selection')?.paths || [] : [];
        store.set('selection', { paths: [...cur, g.hit.path], face: null, edge: null, point: null, op: null });
      }
      const stuck = chosen().map(locked).find(Boolean);
      if (stuck) { v.say(`${stuck} is locked.`, 'warn'); return false; }
    }
    if (dirty || !t) aim();
    if (!t) return false;
    // a move still on its way is part of where things are now: this one starts from there
    g.D0 = live?.D && !live.copies ? live.D.clone() : new M4();
    g.F = t.F;
    if (g.kind === 'move') {
      const it = items.get(g.hit.path);
      g.p0 = new V3(...g.hit.point).applyMatrix4(it.world.clone().invert()).applyMatrix4(it.group.matrix);
      const [X, Y] = dirs(t.F);
      g.q0 = onPlane(g.x, g.y, g.p0, X, Y);
      const lead = t.paths.find((p) => under(g.hit.path, p)) || t.paths[0]; // its place lands on the grid, the others keep theirs from it
      g.at = t.mated ? new V3() : new V3().setFromMatrixPosition(v.matrixOf(nodes.get(lead).world)).applyMatrix4(g.D0).applyMatrix4(t.Fi);
      say(t.mated ? null : HINTS.move);
      live = g.alt ? null : live && { D: live.D, its: t.its };
      if (g.alt && !t.mated) show({ D: g.D0.clone(), copies: copies(t.its) });
      return !!g.q0;
    }
    hintFor(g.h);
    g.up0 = height();
    if (g.h.kind === 'turn') g.ring = { centre: g.h.centre.clone(), a0: angleAt(g.h, g.x, g.y), last: 0 };
    else if (g.h.kind === 'size') { const [X, Y, Z] = dirs(t.own.W); g.axes = [X, Y, Z]; }
    live = live?.D ? { D: live.D, its: t.its } : null;
    return true;
  }
  function angleAt(h, x, y) {
    const q = onPlane(x, y, h.centre, h.u, h.w);
    if (!q) return null;
    q.sub(h.centre);
    return { a: Math.atan2(q.dot(h.w), q.dot(h.u)), r: q.length() };
  }
  function move(e) {
    const g = drag, x = e.clientX, y = e.clientY;
    if (!g) return;
    if (!g.on) {
      if (Math.hypot(x - g.x, y - g.y) < g.far) return;
      if (!begin(e)) { const was = drag; drag = null; say(null); if (was.kind !== 'box') drop(); return; }
    }
    g.cx = x; g.cy = y;
    if (g.kind === 'move') {
      const [X, Y] = dirs(g.F), q = onPlane(x, y, g.p0, X, Y);
      if (!q) return;
      q.sub(g.q0);
      let dx = onto(g.at.x, q.dot(X)), dy = onto(g.at.y, q.dot(Y));
      if (e.shiftKey) { if (Math.abs(q.dot(X)) >= Math.abs(q.dot(Y))) dy = 0; else dx = 0; }
      g.by = [dx, dy, 0];
      g.d = allowed(worldMove(g.F, dx, dy, 0));
      g.d0 = !g.d.length() && (dx || dy);
      show({ D: shiftBy(g.d).multiply(g.D0) });
    } else if (g.kind === 'lift') {
      const Z = dirs(g.F)[2], dz = onto(t.mated ? 0 : g.up0, alongAxis(x, y, g.h.at, Z) - alongAxis(g.x, g.y, g.h.at, Z));
      g.by = [0, 0, dz];
      g.d = allowed(worldMove(g.F, 0, 0, dz));
      show({ D: shiftBy(g.d).multiply(g.D0) });
    } else if (g.kind === 'turn') {
      const now = angleAt(g.h, x, y);
      if (!now || !g.ring.a0) return;
      let raw = (now.a - g.ring.a0.a) * DEG;
      raw = g.ring.last + ((((raw - g.ring.last) % 360) + 540) % 360) - 180; // never a jump past half a turn
      g.ring.last = raw;
      const q = e.shiftKey ? 45 : now.r / g.h.px <= g.h.r / g.h.px + 16 ? 22.5 : 1;
      g.angle = Math.round(raw / q) * q;
      show({ D: turned(g.h, g.angle).multiply(g.D0) });
    } else if (g.kind === 'size') show(sizeTo(g.h, wanted(e, x, y), { shift: e.shiftKey, alt: e.altKey }));
    v.invalidate();
  }
  const turned = (h, deg) => new M4().makeTranslation(...h.centre.toArray()).multiply(new M4().makeRotationAxis(h.axis, deg / DEG)).multiply(new M4().makeTranslation(...h.centre.clone().negate().toArray()));
  function wanted(e, x, y) { // the sizes the pointer asks of the handle in hand, on the snap grid
    const g = drag, h = g.h, b = t.own.box, s = b.getSize(new V3()), [X, Y, Z] = g.axes, least = step || 0.1;
    const size = (v0) => Math.max(least, snapped(v0)), twice = e.altKey ? 2 : 1;
    if (h.axes === 'z') return { z: size(s.z + alongAxis(x, y, h.at, Z) - alongAxis(g.x, g.y, h.at, Z)) };
    const sx = h.sx ? 1 : -1, sy = h.sy ? 1 : -1;
    if (h.axes === 'x') return { x: size(s.x + sx * twice * (alongAxis(x, y, h.at, X) - alongAxis(g.x, g.y, h.at, X))) };
    if (h.axes === 'y') return { y: size(s.y + sy * twice * (alongAxis(x, y, h.at, Y) - alongAxis(g.x, g.y, h.at, Y))) };
    const q0 = onPlane(g.x, g.y, h.at, X, Y), q = onPlane(x, y, h.at, X, Y);
    if (!q0 || !q) return {};
    q.sub(q0);
    const dx = sx * twice * q.dot(X), dy = sy * twice * q.dot(Y);
    if (!e.shiftKey) return { x: size(s.x + dx), y: size(s.y + dy) };
    const k = 1 + (dx * s.x + dy * s.y) / (s.x * s.x + s.y * s.y); // along the diagonal; the wider side keeps the grid
    return s.x >= s.y ? { x: size(s.x * k) } : { y: size(s.y * k) };
  }
  function up(e) {
    const g = drag;
    drag = null;
    if (!g) return;
    say(null);
    v.invalidate();
    if (!g.on) { // a click: on a handle its numbers stay; anywhere else it selects
      if (!g.h) v.click(e);
      return;
    }
    if (g.kind === 'box') {
      const cur = new Set(e.shiftKey || e.metaKey ? store.get('selection')?.paths || [] : []);
      for (const p of v.boxed(g.x, g.y, e.clientX, e.clientY)) cur.add(p);
      store.set('selection', { paths: [...cur], face: null, edge: null, point: null, op: null });
      return;
    }
    const paths = t.paths;
    if (g.kind === 'size') {
      if (!live?.k) return drop();
      return resize(live);
    }
    if (g.kind === 'turn') { hot = null; pinned = false; } // its ring was for this turn
    if (g.kind === 'turn') return g.angle ? commit(() => paths.map((p) => moveLine(p, turned(g.h, g.angle)))) : drop();
    if (!g.d || !g.d.length()) {
      if (g.d0 && mate(paths[0])) whyHeld(paths[0]);
      return drop();
    }
    if (live.copies) return copyTo(paths, g.d);
    return commit(() => paths.map((p) => moveLine(p, shiftBy(g.d))));
  }
  async function copyTo(paths, d) { // Alt: the originals stay, the copies land where they were dropped
    const res = await commit(() => paths.map((p) => {
      const P = v.parentWorld(p), at = new V3().setFromMatrixPosition(v.matrixOf(nodes.get(p).world)).add(d).applyMatrix4(P.invert());
      return ['duplicate', p, `pos=${at.toArray().map((x) => clean(x, 1e3)).join(',')}`];
    }));
    const made = (res?.rows || []).filter((r) => r._ === 'duplicated' && r.path).map((r) => r.path);
    if (made.length) store.set('selection', { paths: made, face: null, edge: null, point: null, op: null });
  }
  function cancel() {
    if (!drag) return false;
    drag = null;
    say(null);
    drop();
    return true;
  }
  /** The pointer moves with no button down: true while it is on a handle. */
  function hover(e) {
    if (nums.some((n) => n === document.activeElement)) return false;
    if (dirty && !live) aim();
    const h = t ? handleAt(e.clientX, e.clientY) : null;
    if (h && h.id !== hot) { hot = h.id; pinned = false; v.invalidate(); }
    else if (!h && hot && !pinned) {
      const own = handles().find((q) => q.id === hot), r = canvas.getBoundingClientRect();
      const near = [own && screen(own.at), ...nums.filter((n) => !n.hidden).map((n) => ({ x: r.left + n._at.x, y: r.top + n._at.y }))].filter(Boolean);
      if (!near.some((p) => Math.hypot(p.x - e.clientX, p.y - e.clientY) < KEEP)) { hot = null; v.invalidate(); }
    }
    return !!h;
  }

  // -- dimensions: witness lines and a number each, typed over in place ------------------------------
  const nums = [0, 1].map((i) => {
    const n = document.createElement('input');
    n.className = 'hd-num';
    n.hidden = true;
    n.spellcheck = false;
    n._at = { x: 0, y: 0 };
    n.addEventListener('focus', () => { n._was = n.value; n.select(); });
    n.addEventListener('blur', () => { n._was = null; v.invalidate(); });
    n.addEventListener('input', () => { n.style.width = `${Math.max(3, n.value.length)}ch`; });
    n.addEventListener('keydown', (e) => {
      e.stopPropagation();
      if (e.key === 'Enter') typeIn();
      else if (e.key === 'Escape') { for (const m of nums) { m._held = false; if (m._typed) m.value = m._typed; } canvas.focus({ preventScroll: true }); }
      else if (e.key === 'Tab') {
        const open = nums.filter((m) => !m.hidden && !m.readOnly), next = open[(open.indexOf(n) + (e.shiftKey ? open.length - 1 : 1)) % open.length];
        const keep = n.value;
        next.focus();
        n.value = keep; // typed so far, applied together by Enter
        n._held = true;
      } else return;
      e.preventDefault();
    });
    root.append(n);
    return n;
  });
  function typeIn() { // Enter: every number typed over, as one command
    const h = handles().find((q) => q.id === hot), want = {};
    for (const n of nums) if (!n.hidden && !n.readOnly && n._dim) {
      const x = n._dim.unit ? parseFloat(n.value) : typed(n.value);
      if (Number.isFinite(x) && n.value !== n._typed) want[n._dim.axis] = x;
      n._held = false;
    }
    canvas.focus({ preventScroll: true });
    if (!h || !Object.keys(want).length) return;
    const paths = t.paths;
    if (h.kind === 'turn') {
      hot = null; pinned = false;
      show({ D: turned(h, want.a) });
      commit(() => paths.map((p) => moveLine(p, turned(h, want.a))));
    } else if (want.up != null) {
      const d = allowed(worldMove(t.F, 0, 0, want.up - t.box.min.z));
      show({ D: shiftBy(d) });
      commit(() => paths.map((p) => moveLine(p, shiftBy(d))));
    } else if (Object.values(want).every((x) => x > 0)) {
      const to = sizeTo(h, want);
      show(to);
      resize(to);
    } else v.say('A size is more than 0.', 'warn');
  }
  /** What to write beside the handle that shows its numbers: [{a, b, out, value, axis}], a and b the ends measured. */
  function dimensions(h) {
    if (drag?.on && drag.kind === 'move') {
      if (!drag.by) return [];
      const B = t.box, c = B.getCenter(new V3()), [X, Y] = dirs(t.F), [dx, dy] = drag.by;
      const from = new V3(c.x, c.y, B.min.z).applyMatrix4(t.F).applyMatrix4(drag.D0), turn = from.clone().addScaledVector(X, dx);
      return [dx && { a: from, b: turn, value: dx, axis: 'dx' }, dy && { a: turn, b: turn.clone().addScaledVector(Y, dy), value: dy, axis: 'dy' }].filter(Boolean);
    }
    if (!h) return [];
    const e = eye(h.at), can = !drag && !live, right = new V3(1, 0, 0).applyQuaternion(v.camera().quaternion);
    if (h.kind === 'size') {
      const b = boxOwn(), s = b.getSize(new V3()), [X, Y] = dirs(t.own.W), out = [];
      const side = (d, at) => (at != null ? at : d.dot(e) >= 0 ? 1 : 0);
      if (h.axes.includes('x')) { const j = side(Y, h.sy), y = j ? b.max.y : b.min.y; out.push({ a: inOwn(b.min.x, y, b.min.z), b: inOwn(b.max.x, y, b.min.z), out: Y.clone().multiplyScalar(j ? 1 : -1), value: s.x, axis: 'x', can }); }
      if (h.axes.includes('y')) { const i = side(X, h.sx), x = i ? b.max.x : b.min.x; out.push({ a: inOwn(x, b.min.y, b.min.z), b: inOwn(x, b.max.y, b.min.z), out: X.clone().multiplyScalar(i ? 1 : -1), value: s.y, axis: 'y', can }); }
      if (h.axes === 'z') { const sx = X.dot(right) >= 0 ? 1 : 0, sy = Y.dot(right) >= 0 ? 1 : 0, at = [sx ? b.max.x : b.min.x, sy ? b.max.y : b.min.y]; out.push({ a: inOwn(...at, b.min.z), b: inOwn(...at, b.max.z), out: right, value: s.z, axis: 'z', can }); }
      return out;
    }
    const B = boxF(), [X, Y] = dirs(t.F), at = [X.dot(right) >= 0 ? B.max.x : B.min.x, Y.dot(right) >= 0 ? B.max.y : B.min.y];
    if (h.kind === 'lift') {
      const up = height(), foot = inF(...at, B.min.z).addScaledVector(dirs(t.F)[2], -up);
      return [{ a: foot, b: inF(...at, B.min.z), out: right, value: up, axis: 'up', can },
        { a: inF(...at, B.min.z), b: inF(...at, B.max.z), out: right, value: B.max.z - B.min.z, axis: 'z' }];
    }
    return [];
  }

  // -- drawing: every frame, over the picture --------------------------------------------------------
  let rect = null;
  const xy = (p) => { const s = screen(p); return [s.x - rect.left, s.y - rect.top]; };
  const path = (ps, close) => `M${ps.map((p) => xy(p).map((n) => n.toFixed(1)).join(',')).join('L')}${close ? 'Z' : ''}`;
  const square = ([x, y], r) => `M${x - r},${y - r}h${2 * r}v${2 * r}h${-2 * r}Z`;
  function frame() {
    if (dirty && !live) aim();
    used.clear();
    let k = 0;
    if (drag?.on && drag.kind === 'box') {
      rect = canvas.getBoundingClientRect();
      const g = drag;
      draw('box', 'hd-box', `M${g.x - rect.left},${g.y - rect.top}H${g.cx - rect.left}V${g.cy - rect.top}H${g.x - rect.left}Z`);
    } else if (t) {
      rect = canvas.getBoundingClientRect();
      k = paint();
    }
    for (const [name, e] of pool) if (!used.has(name) && e.hasAttribute('d')) e.removeAttribute('d');
    for (; k < nums.length; k++) if (!nums[k].hidden && nums[k] !== document.activeElement) nums[k].hidden = true;
  }
  const corners = (b, z, f) => [f(b.min.x, b.min.y, z), f(b.max.x, b.min.y, z), f(b.max.x, b.max.y, z), f(b.min.x, b.max.y, z)];
  function paint() {
    const B = boxF(), Z = dirs(t.F)[2], lift = height();
    const turning = drag?.on && drag.kind === 'turn';
    if (!turning) {
      if (t.own) draw('foot', 'hd-foot', path(corners(boxOwn(), boxOwn().min.z, inOwn), true));
      else draw('foot', 'hd-foot', path(corners(B, B.min.z, inF), true));
      if (Math.abs(lift) > 0.01) draw('land', 'hd-land', path(corners(B, B.min.z, (x, y, z) => inF(x, y, z).addScaledVector(Z, -lift)), true));
    }
    const all = handles(), moving = drag?.on && drag.kind === 'move';
    let shown = all.find((h) => h.id === hot) || null;
    if (turning) shown = drag.h;
    if (shown?.kind === 'turn') ring(shown);
    if (!moving) for (const h of all) {
      if (turning || (drag?.on && h.id !== drag.h?.id)) continue; // the one in hand, alone
      const on = h.id === hot ? ' on' : '';
      const c = xy(h.at);
      if (h.kind === 'turn') arrow(h, on);
      else if (h.kind === 'lift') {
        const f = xy(h.from), n = Math.hypot(c[0] - f[0], c[1] - f[1]) || 1, ux = (c[0] - f[0]) / n, uy = (c[1] - f[1]) / n;
        draw(h.id, `hd-h lift${on}`, `M${c[0] + ux * 9},${c[1] + uy * 9}L${c[0] - ux * 7 - uy * 6},${c[1] - uy * 7 + ux * 6}L${c[0] - ux * 7 + uy * 6},${c[1] - uy * 7 - ux * 6}Z`);
      } else draw(h.id, `hd-h${h.axes.length === 1 && h.axes !== 'z' ? ' side' : ''}${on}`, square(c, h.axes === 'xy' || h.axes === 'z' ? 6 : 5));
    }
    let k = 0;
    if (shown?.kind === 'turn') {
      const g = turning ? drag : null, a = g?.angle || 0, mid = shown.a0 + a / DEG / 2, r = shown.r + 62 * shown.px;
      const at = shown.centre.clone().addScaledVector(shown.u, Math.cos(mid) * r).addScaledVector(shown.w, Math.sin(mid) * r);
      number(k++, xy(at), { value: a, axis: 'a', unit: '°', can: !drag && !live });
    } else for (const d of dimensions(moving ? null : shown)) {
      if (k >= nums.length) break;
      const a = xy(d.a), b = xy(d.b);
      let o = [0, 0];
      if (d.out) { // clear of the part, the way its edge faces on screen
        const f = xy(d.a.clone().addScaledVector(d.out, v.worldPerPixel(d.a) * 10)), n = Math.hypot(f[0] - a[0], f[1] - a[1]) || 1;
        o = [(f[0] - a[0]) / n, (f[1] - a[1]) / n];
      }
      const at = (p, s) => `${(p[0] + o[0] * s).toFixed(1)},${(p[1] + o[1] * s).toFixed(1)}`;
      const L = d.out ? 26 : 0;
      draw(`dim${k}`, 'hd-dim', (d.out ? `M${at(a, 8)}L${at(a, L + 6)}M${at(b, 8)}L${at(b, L + 6)}` : '') + `M${at(a, L)}L${at(b, L)}`);
      number(k, [(a[0] + b[0]) / 2 + o[0] * (L + 16), (a[1] + b[1]) / 2 + o[1] * (L + 16)], d);
      k++;
    }
    return k;
  }
  function number(i, at, d) {
    const n = nums[i];
    n.hidden = false;
    n._at = { x: at[0], y: at[1] };
    n._dim = d;
    n.readOnly = !d.can;
    n.setAttribute('aria-label', { x: 'Width', y: 'Depth', z: 'Height', up: 'Height off the plane', a: 'Angle', dx: 'Moved along x', dy: 'Moved along y' }[d.axis]);
    if (n !== document.activeElement && !n._held) {
      const text = d.unit ? `${(+d.value).toFixed(d.value % 1 ? 1 : 0)}${d.unit}` : (d.value / len.mm).toFixed(len.mm === 1 ? 2 : 3);
      if (n.value !== text) n.value = text;
      n._typed = text;
      n.style.width = `${Math.max(3, text.length)}ch`;
    }
    n.style.transform = `translate(${at[0].toFixed(1)}px, ${at[1].toFixed(1)}px) translate(-50%, -50%)`;
  }
  const onRing = (h, a, r) => h.centre.clone().addScaledVector(h.u, Math.cos(a) * r).addScaledVector(h.w, Math.sin(a) * r);
  function arrow(h, on) { // a two-headed arc lying in the plane it turns in
    const w = (11 * h.px) / h.r, at = (da, dr = 0) => onRing(h, h.a0 + da, h.r + dr * h.px), ps = [];
    for (let i = -4; i <= 4; i++) ps.push(at((w * i) / 4));
    const head = (s) => path([at(s * w * 0.55, 5), at(s * w), at(s * w * 0.55, -5)]);
    const d = path(ps) + head(1) + head(-1);
    draw(`${h.id}-edge`, 'hd-turn-edge', d);
    draw(h.id, `hd-turn${on}`, d);
  }
  function ring(h) { // the protractor: the inner band turns in coarse steps, the outer by the degree
    const circle = (r) => { const ps = []; for (let i = 0; i < 72; i++) ps.push(onRing(h, (i * Math.PI) / 36, r)); return path(ps, true); };
    const r0 = Math.max(h.r - 16 * h.px, h.r * 0.5), r1 = h.r + 16 * h.px, r2 = h.r + 44 * h.px;
    draw('ring', 'hd-band', circle(r0) + circle(r1));
    draw('ring2', 'hd-band outer', circle(r1) + circle(r2));
    let ticks = '';
    for (let i = 0; i < 16; i++) ticks += path([onRing(h, h.a0 + (i * Math.PI) / 8, i % 2 ? r1 - 7 * h.px : r0), onRing(h, h.a0 + (i * Math.PI) / 8, r1)]);
    for (let i = 0; i < 72; i++) ticks += path([onRing(h, h.a0 + (i * Math.PI) / 36, r2 - (i % 3 ? 4 : 8) * h.px), onRing(h, h.a0 + (i * Math.PI) / 36, r2)]);
    draw('ticks', 'hd-dim', ticks);
    const a = (drag?.on && drag.angle) || 0;
    if (a) {
      const s = Math.max(-360, Math.min(360, a)) / DEG, n = Math.max(2, Math.ceil(Math.abs(s) * 12)), ps = [h.centre.clone()];
      for (let i = 0; i <= n; i++) ps.push(onRing(h, h.a0 + (s * i) / n, r2));
      draw('swept', 'hd-swept', path(ps, true));
    }
  }

  // -- the scene changes under the hands ---------------------------------------------------------------
  const soon = () => { dirty = true; v.invalidate(); };
  const offs = [
    store.on('selection', () => { hot = null; pinned = false; for (const n of nums) n._held = false; if (live && !drag) apply(); soon(); }),
    store.on('tool', soon), store.on('hidden', soon), store.on('sketch', soon),
  ];
  /** A new scene is in and placed: a move it brought needs no preview; a size waits for its mesh. */
  function onScene() {
    readSnap();
    dirty = true;
    if (drag?.on) {
      if (live?.its.some((it) => !items.has(it.path)) || (drag.kind === 'size' && live?.its[0] && live.its[0].key !== live.key)) cancel();
      else { // what was on its way is in the scene now
        drag.D0 = new M4();
        aim();
        if (!t) return cancel();
        if (drag.kind === 'size' && live) live.D = null;
        if (live) live.its = t.its;
      }
      return;
    }
    if (live && !(live.k && live.its.some((it) => items.has(it.path) && it.pend))) {
      if (queue) live = { ...live, D: shiftBy(queue.d) }; else drop();
    }
  }
  /** A mesh arrived: the stretched stand-in gives way to it. */
  function onMesh() { if (live?.k && !drag && !live.its.some((it) => it.pend)) drop(); else soon(); }
  readSnap();

  return {
    id: 'hands', down, move, up, hover, cancel, frame, apply, before: castShadow, onScene, onMesh, nudge, moveBy,
    /** For tests: the handles in client coordinates, and the snap step. */
    handles: () => { if (dirty && !live) aim(); return handles().map((h) => ({ id: h.id, ...screen(h.at) })); },
    get step() { return step; },
    destroy() {
      for (const off of offs) off();
      shadow.removeFromParent();
      shadowMat.dispose();
      root.remove();
    },
  };
}
