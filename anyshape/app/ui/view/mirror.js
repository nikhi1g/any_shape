// The Mirror tool in the view: a double arrow along each axis beside the selection. A click on one turns
// the parts into their mirror image across that axis, where they stand, by one `mirror`.
import { selected } from '../shell/commands.js';
import { createBoxes, layer } from './boxes.js';

const REACH = 11; // px: how near an arrow a press takes it
const OUT = 26; // px: how far the arrows stand off the box
const HALF = 17; // px: half an arrow

export function mount(el, ctx) {
  const vp = ctx.viewport;
  if (!vp?.addTool) return () => {};
  const { THREE } = vp.three;
  const { measure, beside } = createBoxes(el, ctx);
  const { svg, piece } = layer(el, 'mi-tool');
  const edges = piece('path', 'al-box');
  const arrows = ['x', 'y', 'z'].map((axis) => {
    const back = piece('path', 'mi-edge'), e = piece('path', 'mi-arrow');
    e.dataset.axis = axis;
    return { axis, e, back, at: null, dir: null };
  });
  let hot = null, press = null, busy = false;
  const on = () => ctx.store.get('tool') === 'mirror';
  const paths = () => selected(ctx).filter((p) => p !== '');

  function frame() {
    svg.toggleAttribute('hidden', !on());
    if (!on()) return;
    const { F, each } = measure(paths());
    const ref = new THREE.Box3();
    for (const b of each.values()) ref.union(b);
    svg.toggleAttribute('hidden', ref.isEmpty());
    if (ref.isEmpty()) return;
    const b = beside(ref, F, OUT, 6); // an axis looked at end on flips nothing the eye can see
    edges.setAttribute('d', b.d);
    b.axes.forEach(({ at, out, seen }, i) => {
      const a = arrows[i];
      const l = Math.hypot(at[2][0] - at[0][0], at[2][1] - at[0][1]) || 1;
      const [ux, uy] = a.dir = [(at[2][0] - at[0][0]) / l, (at[2][1] - at[0][1]) / l];
      a.at = seen ? [at[1][0] + out[0], at[1][1] + out[1]] : null;
      for (const p of [a.e, a.back]) p.toggleAttribute('hidden', !seen);
      if (!seen) return;
      const p = (u, v) => `${(a.at[0] + ux * u - uy * v).toFixed(1)},${(a.at[1] + uy * u + ux * v).toFixed(1)}`;
      const d = `M${p(-HALF, 0)}L${p(HALF, 0)}` + [-1, 1].map((s) => `M${p(s * (HALF - 6), -5)}L${p(s * HALF, 0)}L${p(s * (HALF - 6), 5)}`).join('');
      a.back.setAttribute('d', d);
      a.e.setAttribute('d', d);
      a.e.setAttribute('class', `mi-arrow${a === hot ? ' on' : ''}`);
    });
  }
  function arrowAt(e) {
    const r = el.getBoundingClientRect();
    let best = null, least = REACH;
    for (const a of arrows) {
      if (!a.at) continue;
      const x = e.clientX - r.left - a.at[0], y = e.clientY - r.top - a.at[1];
      const along = Math.max(-HALF, Math.min(HALF, x * a.dir[0] + y * a.dir[1]));
      const l = Math.hypot(x - along * a.dir[0], y - along * a.dir[1]);
      if (l <= least) [best, least] = [a, l];
    }
    return best;
  }
  async function flip(a) {
    if (busy) return;
    busy = true;
    try {
      await ctx.run(['mirror', ...paths(), a.axis]);
    } finally {
      busy = false;
    }
  }

  const off = vp.addTool({
    down(e) { return !!(press = on() ? arrowAt(e) : null); }, // anywhere else the click selects
    up(e) {
      const a = press;
      press = null;
      if (a && arrowAt(e) === a) flip(a);
    },
    cancel() { press = null; },
    hover(e) {
      const a = on() ? arrowAt(e) : null;
      if (a !== hot) {
        hot = a;
        vp.invalidate();
      }
      return !!a;
    },
    frame,
  });
  const offs = ['selection', 'tool'].map((k) => ctx.store.on(k, () => {
    hot = press = null;
    if (on() && !paths().length) ctx.store.set('tool', 'select');
    vp.invalidate();
  }));
  return () => (off(), offs.forEach((f) => f()), svg.remove());
}
