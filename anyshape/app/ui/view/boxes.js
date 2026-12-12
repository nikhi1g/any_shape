// The boxes of parts in the frame of the parent they share, as the verbs measure them, and where a tool
// that works on a box (view/align.js, mirror.js, ruler.js) draws beside it.
export const under = (p, q) => p === q || p.startsWith(`${q}/`);
const SVG = 'http://www.w3.org/2000/svg';

/** A layer of its own over the view, and `piece(tag, cls)` to add to it. */
export function layer(el, cls) {
  const svg = document.createElementNS(SVG, 'svg');
  svg.setAttribute('class', `al ${cls}`);
  svg.setAttribute('hidden', '');
  el.append(svg);
  const piece = (tag, c) => {
    const e = document.createElementNS(SVG, tag);
    e.setAttribute('class', c);
    svg.append(e);
    return e;
  };
  return { svg, piece };
}

export function createBoxes(el, ctx) {
  const vp = ctx.viewport;
  const { THREE, items } = vp.three;
  const V3 = THREE.Vector3;
  let boxes = null; // {key, F, each: path -> Box3 in the parts' parent frame}; `key` is what they were measured from

  /** Each part's true box in the frame of the parent they share, as the verb measures it. */
  function measure(ps) {
    const its = [...items.values()].filter((it) => it.mesh && ps.some((p) => under(it.path, p)));
    const key = [ctx.store.get('scene')?.rev, ...ps, ...its.map((it) => it.mesh.geometry.uuid)].join();
    if (boxes?.key === key) return boxes;
    const ups = new Set(ps.map((p) => p.slice(0, Math.max(0, p.lastIndexOf('/')))));
    const F = new THREE.Matrix4();
    if (ups.size === 1) {
      let n = ctx.store.get('scene')?.root;
      const up = [...ups][0];
      while (n && n.path !== up) n = n.children.find((c) => under(up, c.path));
      if (n?.world?.length === 16) F.set(...n.world);
    }
    const Fi = F.clone().invert();
    const M = new THREE.Matrix4();
    const p = new V3();
    const each = new Map();
    for (const path of ps) {
      const box = new THREE.Box3();
      for (const it of its) {
        if (!under(it.path, path)) continue;
        M.multiplyMatrices(Fi, it.world);
        const a = it.mesh.geometry.attributes.position;
        const square = [0, 1, 2, 4, 5, 6, 8, 9, 10].every((i) => Math.min(Math.abs(M.elements[i]), Math.abs(Math.abs(M.elements[i]) - 1)) < 1e-6);
        if (square) box.union(it.mesh.geometry.boundingBox.clone().applyMatrix4(M));
        else for (let i = 0; i < a.count; i++) box.expandByPoint(p.fromBufferAttribute(a, i).applyMatrix4(M));
      }
      if (!box.isEmpty()) each.set(path, box);
    }
    return (boxes = { key, F, each });
  }

  /** A point of frame F on the screen, in the view's own pixels. */
  function flatIn(F) {
    const { width, height } = el.getBoundingClientRect();
    const cam = vp.three.camera;
    return (x, y, z) => {
      const v = new V3(x, y, z).applyMatrix4(F).project(cam);
      return [((v.x + 1) / 2) * width, ((1 - v.y) / 2) * height];
    };
  }

  /**
   * Box REF of frame F on the screen: {d: its edges as a path, axes: x, y, z each as {at: its near, middle
   * and far point, out: the way off the box, `far` px long, seen: whether `room` px show}}. x and y stand on
   * the ground edges nearest the viewer, z on the upright edge farthest to the right.
   */
  function beside(ref, F, far, room) {
    const flat = flatIn(F);
    const mid = ref.getCenter(new V3());
    const corner = (i) => [i & 1 ? ref.max.x : ref.min.x, i & 2 ? ref.max.y : ref.min.y, i & 4 ? ref.max.z : ref.min.z];
    const c = Array.from({ length: 8 }, (_, i) => flat(...corner(i)));
    const d = [[0, 1], [2, 3], [4, 5], [6, 7], [0, 2], [1, 3], [4, 6], [5, 7], [0, 4], [1, 5], [2, 6], [3, 7]]
      .map(([a, b]) => `M${c[a].map((x) => x.toFixed(1))}L${c[b].map((x) => x.toFixed(1))}`).join('');
    const eye = vp.three.camera.getWorldDirection(new V3()).transformDirection(F.clone().invert());
    const nx = eye.x > 0 ? ref.min.x : ref.max.x;
    const ny = eye.y > 0 ? ref.min.y : ref.max.y;
    const right = [0, 1, 2, 3].reduce((a, b) => (c[b][0] > c[a][0] + 0.5 ? b : a));
    const [zx, zy] = corner(right);
    const spot = [(v) => [v, ny, ref.min.z], (v) => [nx, v, ref.min.z], (v) => [zx, zy, v]];
    const inner = flat(mid.x, mid.y, ref.min.z);
    const axes = spot.map((on, i) => {
      const at = [0, 1, 2].map((s) => flat(...on([ref.min, mid, ref.max][s].getComponent(i))));
      const along = [at[2][0] - at[0][0], at[2][1] - at[0][1]];
      const o = [along[1], -along[0]]; // square to the axis on the screen, away from the box's middle
      const s = (o[0] * (at[1][0] - inner[0]) + o[1] * (at[1][1] - inner[1]) < 0 ? -far : far) / (Math.hypot(...o) || 1);
      return { at, out: [o[0] * s, o[1] * s], seen: Math.hypot(...along) > room };
    });
    return { d, axes };
  }
  return { measure, flatIn, beside };
}
