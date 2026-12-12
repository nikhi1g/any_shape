// The Align tool in the view: three dots per axis (near, middle, far) around the box of the selected
// parts. A click on a dot brings every part there, by one `align`; a click on a selected part pins it,
// and the dots move to its box. A dot that would move nothing is grey.
import { selected } from '../shell/commands.js';
import { createBoxes, layer, under } from './boxes.js';

const SIDES = ['min', 'mid', 'max'];
const DOT = 7; // px: a dot's radius
const REACH = 14; // px: how near a dot a press takes it
const OUT = 26; // px: how far the dots stand off the box

export function mount(el, ctx) {
  const vp = ctx.viewport;
  if (!vp?.addTool) return () => {};
  const { THREE, items } = vp.three;
  const V3 = THREE.Vector3;
  const { measure, beside } = createBoxes(el, ctx);
  const { svg, piece } = layer(el, 'al-tool');
  const refLine = piece('path', 'al-box');
  const lines = piece('path', 'al-line');
  const dots = ['x', 'y', 'z'].flatMap((axis) => SIDES.map((side) => {
    const e = piece('circle', 'al-dot');
    e.dataset.dot = `${axis}=${side}`;
    return { arg: `${axis}=${side}`, axis: 'xyz'.indexOf(axis), side: SIDES.indexOf(side), e, at: null, done: false };
  }));

  let pin = null; // the part the others come to, or null: the box around all of them
  let hot = null; // the dot under the pointer
  let press = null; // {dot} or {path}, from the press to the release
  let busy = false;

  const on = () => ctx.store.get('tool') === 'align';
  const paths = () => selected(ctx).filter((p) => p !== '');

  const sideOf = (box, axis, side) => [box.min, box.getCenter(new V3()), box.max][side].getComponent(axis);

  function frame() {
    const show = on();
    svg.toggleAttribute('hidden', !show);
    if (!show) return;
    const { F, each } = measure(paths());
    const ref = new THREE.Box3();
    for (const [p, b] of each) if (!pin || p === pin) ref.union(b);
    svg.toggleAttribute('hidden', each.size < 2 || ref.isEmpty());
    if (each.size < 2 || ref.isEmpty()) return;
    const { d: edges, axes } = beside(ref, F, OUT, 3.4 * DOT); // looked at end on, an axis has no room for three dots
    refLine.setAttribute('d', edges);
    let d = '';
    for (let axis = 0; axis < 3; axis++) {
      const { at, out: o, seen } = axes[axis];
      // The camera stays, so a row of dots that runs out of the view is closed up and slid back in: clear of
      // the cube on its left and the prompt at its foot.
      const room = [[118, el.clientWidth - 16], [16, el.clientHeight - 48]], half = [0, 1].map((i) => Math.abs(at[2][i] - at[0][i]) / 2);
      const k = Math.min(1, ...room.map(([a, b], i) => Math.max(1, b - a) / Math.max(1e-6, 2 * half[i])));
      const c0 = [0, 1].map((i) => (at[0][i] + at[2][i]) / 2);
      const c1 = room.map(([a, b], i) => Math.max(a + k * half[i], Math.min(b - k * half[i], c0[i] + o[i])));
      for (const q of dots) {
        if (q.axis !== axis) continue;
        q.at = seen ? [0, 1].map((i) => c1[i] + k * (at[q.side][i] - c0[i])) : null;
        const want = sideOf(ref, axis, q.side);
        q.done = [...each.values()].every((b) => Math.abs(sideOf(b, axis, q.side) - want) < 1e-3);
        q.e.toggleAttribute('hidden', !seen);
        q.e.setAttribute('class', `al-dot${q.done ? ' done' : ''}${q === hot && !q.done ? ' on' : ''}`);
        if (!seen) continue;
        q.e.setAttribute('cx', q.at[0].toFixed(1));
        q.e.setAttribute('cy', q.at[1].toFixed(1));
        q.e.setAttribute('r', q === hot && !q.done ? DOT + 2 : DOT);
        d += `M${at[q.side].map((x) => x.toFixed(1))}L${q.at.map((x) => x.toFixed(1))}`;
      }
    }
    lines.setAttribute('d', d);
  }

  // the parts as the dot under the pointer would leave them, drawn over where they are now
  const ghosts = new THREE.Group();
  const ghostMat = new THREE.MeshBasicMaterial({ color: '#539bf5', transparent: true, opacity: 0.35, depthWrite: false });
  vp.three.scene.add(ghosts);
  let shown = '';
  function before() {
    const q = on() && hot && !hot.done ? hot : null;
    const now = q && measure(paths());
    const key = q ? [q.arg, pin, now.key].join() : '';
    if (key === shown) return;
    shown = key;
    ghosts.clear();
    if (!q) return;
    const { F, each } = now;
    const ref = new THREE.Box3();
    for (const [p, b] of each) if (!pin || p === pin) ref.union(b);
    for (const [p, b] of each) {
      const by = new V3().setComponent(q.axis, sideOf(ref, q.axis, q.side) - sideOf(b, q.axis, q.side));
      if (p === pin || by.length() < 1e-3) continue;
      const M = F.clone().multiply(new THREE.Matrix4().makeTranslation(by)).multiply(F.clone().invert());
      for (const it of items.values()) {
        if (!it.mesh || !under(it.path, p)) continue;
        const g = new THREE.Mesh(it.mesh.geometry, ghostMat);
        g.matrixAutoUpdate = false;
        g.matrix.multiplyMatrices(M, it.world);
        ghosts.add(g);
      }
    }
  }

  function dotAt(e) {
    const r = el.getBoundingClientRect();
    let best = null;
    let least = REACH;
    for (const q of dots) {
      const l = q.at ? Math.hypot(e.clientX - r.left - q.at[0], e.clientY - r.top - q.at[1]) : Infinity;
      if (l <= least) [best, least] = [q, l];
    }
    return best;
  }
  /** The selected part under the pointer, or null. */
  function partAt(e) {
    const h = vp.pick(e.clientX, e.clientY);
    return h ? paths().find((p) => under(h.path, p)) ?? null : null;
  }
  async function line(q) {
    if (busy || q.done) return;
    busy = true;
    try {
      await ctx.run(['align', ...paths(), q.arg, ...(pin ? [`to=${pin}`] : [])]);
    } finally {
      busy = false;
    }
  }

  const off = vp.addTool({
    down(e) {
      if (!on()) return false;
      const dot = dotAt(e);
      const path = dot ? null : partAt(e);
      press = dot ? { dot } : path ? { path } : null;
      return !!press; // anywhere else the click selects, as without the tool
    },
    up(e) {
      const p = press;
      press = null;
      if (p?.dot && dotAt(e) === p.dot) line(p.dot);
      else if (p?.path && partAt(e) === p.path) {
        pin = pin === p.path ? null : p.path;
        vp.invalidate();
      }
    },
    cancel() { press = null; },
    hover(e) {
      const q = on() ? dotAt(e) : null;
      if (q !== hot) {
        hot = q;
        vp.invalidate();
      }
      return !!q;
    },
    before,
    frame,
  });
  const offs = [
    ctx.store.on('selection', () => {
      if (pin && !paths().includes(pin)) pin = null;
      if (on() && paths().length < 2) ctx.store.set('tool', 'select'); // nothing left to line up
      vp.invalidate();
    }),
    ctx.store.on('tool', () => {
      pin = hot = press = null;
      vp.invalidate();
    }),
  ];
  return () => (off(), offs.forEach((f) => f()), svg.remove(), vp.three.scene.remove(ghosts), ghostMat.dispose());
}
