// What a size handle writes. `resized(ops, name, k, about)` is the command that makes a hand shape (ops:
// node.meta.ops) k = [kx, ky, kz] times its size, the point `about` of its own frame staying:
//   its own numbers, where one primitive can hold the new sizes (`shape edit`);
//   a stretch after its features, where it cannot (`shape add NAME stretch`, or an edit of the last one);
//   null when every length of the shape is to be scaled alike (`shape scale`, about the shape's own origin).
const TRIM = new Set(['fillet', 'chamfer', 'shell']); // these follow the body they trim
const fix = (v) => +(+v).toFixed(4) + 0;
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

function params(o, [kx, ky, kz], a) {
  const at = (p, i, k) => fix(a[i] + k * (p - a[i]));
  const pos = o.pos || [0, 0, 0];
  const moved = { pos: [at(pos[0], 0, kx), at(pos[1], 1, ky), at(pos[2], 2, kz)] };
  switch (o.op) {
    case 'box': case 'wedge': return { size: [fix(o.size[0] * kx), fix(o.size[1] * ky), fix(o.size[2] * kz)], ...moved };
    case 'cylinder': case 'prism': return { d: fix(o.d * kx), h: fix(o.h * kz), ...moved };
    case 'cone': return { d1: fix(o.d1 * kx), d2: fix(o.d2 * kx), h: fix(o.h * kz), ...moved };
    case 'sphere': return { d: fix(o.d * kx), ...moved };
    case 'torus': return { d1: fix(o.d1 * kx), d2: fix(o.d2 * kx), ...moved };
    case 'text': return { size: fix(o.size * kx), h: fix(o.h * kz), ...moved };
    case 'extrude': return {
      profile: o.profile.map((s) => {
        const out = { ...s, x: at(s.x || 0, 0, kx), y: at(s.y || 0, 1, ky) };
        if (s.w != null) out.w = fix(s.w * kx);
        if (s.h != null) out.h = fix(s.h * ky);
        if (s.d != null) out.d = fix(s.d * kx);
        if (s.points) out.points = s.points.map(([x, y]) => [fix(x * kx), fix(y * ky)]);
        return out;
      }),
      h: fix(o.h * kz), offset: at(o.offset || 0, 2, kz),
    };
    default: return null;
  }
}
/** A new part's one primitive, resting on the part's ground plane: a ball and a ring are centred on their place. */
export const resting = (op, p) => (op === 'sphere' ? { ...p, pos: [0, 0, p.d / 2] } : op === 'torus' ? { ...p, pos: [0, 0, p.d2 / 2] } : p);

/** Where a round shape of one feature has its middle, per axis (null: not known by its place). */
export function middle(ops) {
  const body = (ops || []).filter((o) => o && !TRIM.has(o.op)), o = body[0];
  if (body.length !== 1 || (o.rot || []).some((v) => Math.abs(v) > 1e-9)) return null;
  const [x, y, z] = o.pos || [0, 0, 0];
  return o.op === 'sphere' || o.op === 'torus' ? [x, y, z] : o.op === 'cylinder' || o.op === 'cone' ? [x, y, null] : null;
}

const FREE = new Set(['box', 'wedge']), ROUND = new Set(['cylinder', 'prism', 'cone', 'text', 'extrude']), BALL = new Set(['sphere', 'torus']);
/** Whether the numbers of one primitive can say it is k times its size. */
function holds(o, [kx, ky, kz]) {
  if ((o.rot || []).some((v) => Math.abs(v) > 1e-9)) return false;
  const round = Math.abs(kx / ky - 1) < 1e-9, even = round && Math.abs(kx / kz - 1) < 1e-9;
  if (o.op === 'extrude') {
    if ((o.plane || 'XY') !== 'XY' || o.points || o.taper || o.both || !Array.isArray(o.profile)) return false;
    return round || o.profile.every((p) => p.shape === 'polygon' || (p.shape === 'rect' && !p.rot));
  }
  return FREE.has(o.op) || (ROUND.has(o.op) && round) || (BALL.has(o.op) && even);
}

export function resized(ops, name, k, about) {
  const last = ops.at(-1), body = ops.filter((o) => !TRIM.has(o.op)), o = body[0];
  if (body.length === 1 && holds(o, k)) {
    const was = { pos: [0, 0, 0], offset: 0, ...o };
    const kv = Object.entries(params(o, k, about)).filter(([key, v]) => !same(v, was[key]))
      .map(([key, v]) => `${key}=${key === 'profile' ? JSON.stringify(v) : Array.isArray(v) ? v.join(',') : v}`);
    return kv.length ? ['shape', 'edit', name, o.id, ...kv] : [];
  }
  if (Math.max(...k) / Math.min(...k) - 1 < 1e-9 && !ops.some((x) => x.op === 'import')) return null; // a file's sizes are its own
  const on = last.op === 'stretch' ? last : null, by = on?.by || [1, 1, 1], pos = on?.pos || [0, 0, 0];
  const kv = [`by=${by.map((v, i) => +(v * k[i]).toFixed(6)).join(',')}`, `pos=${pos.map((v, i) => fix(v * k[i] + about[i] * (1 - k[i]))).join(',')}`];
  return on ? ['shape', 'edit', name, on.id, ...kv] : ['shape', 'add', name, 'stretch', ...kv];
}
