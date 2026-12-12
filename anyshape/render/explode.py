"""Exploded views by removal order.

After Li, Agrawala, Curless and Salesin, "Automated generation of interactive 3D exploded view
diagrams" (SIGGRAPH 2008): under each assembly, parts come off one at a time, each along an axis
in which nothing still in place blocks it, outermost first; the part that remains (the first child,
which designs add as the base or frame) stays. Each part is then placed along its axis clear of the
parts it came off, which are placed first. A stack separates in stacking order; a post through
plates comes out of them along its axis; a screw sunk in a bracket comes out above it.

Blocking is tested on the meshes, not on boxes: a ray from a point of one part along the axis hits
a face of the other. A face parallel to the axis cannot block, so a peg slides out of its hole.
Sub-assemblies explode inside first and then move as one, so a sub-assembly keeps together.
A reference object rides with the sibling it was placed on (`meta["on"]`), else stays.
"""
from __future__ import annotations

import numpy as np

AXES = ((2, 1.0), (2, -1.0), (0, 1.0), (0, -1.0), (1, 1.0), (1, -1.0))  # +Z first: assemblies stack
MAX_UNITS = 160  # past this many children an assembly spreads radially (cost grows as n squared)
GAP = 0.06  # clearance between exploded parts at k = 1, of the assembly's diagonal


def samples(mesh: dict, n: int = 384) -> np.ndarray:
    """Points on a part's surface in its own frame: points spread over its triangles by area, and
    its vertices; cached with the mesh."""
    s = mesh.get("samples")
    if s is not None:
        return s
    pos = np.asarray(mesh["pos"], np.float64)
    tri = mesh.get("tri")
    pts = [pos[:: max(1, len(pos) // 192)]]
    if tri is not None and len(tri):
        a = pos[tri]
        area = np.linalg.norm(np.cross(a[:, 1] - a[:, 0], a[:, 2] - a[:, 0]), axis=1)
        if area.sum() > 0:
            rng = np.random.default_rng(0)
            idx = rng.choice(len(tri), n, p=area / area.sum())
            r1, r2 = rng.random(n), rng.random(n)
            sq = np.sqrt(r1)[:, None]
            b = a[idx]
            pts.append((1 - sq) * b[:, 0] + sq * (1 - r2[:, None]) * b[:, 1] + sq * r2[:, None] * b[:, 2])
    s = np.vstack(pts)
    mesh["samples"] = s
    return s


class Unit:
    """A child of the assembly being exploded: one leaf, or a sub-assembly as one body."""

    def __init__(self, path: str, items: list, inner: dict):
        self.path, self.items = path, items
        self.lo = np.min([i["lo"] for i in items], 0)
        self.hi = np.max([i["hi"] for i in items], 0)
        # Its leaves' boxes once its own children are exploded (they are done first).
        self.xl = np.array([i["lo"] + inner.get(id(i), 0.0) for i in items])
        self.xh = np.array([i["hi"] + inner.get(id(i), 0.0) for i in items])
        self._pts = self._tris = None

    def pts(self) -> np.ndarray:
        if self._pts is None:
            per = max(32, 900 // len(self.items))
            out = []
            for it in self.items:
                s = samples(it["mesh"])
                s = s[:: max(1, len(s) // per)]
                out.append(s @ it["m"][:3, :3].T + it["m"][:3, 3])
            self._pts = np.vstack(out)
        return self._pts

    def tris(self) -> np.ndarray:
        if self._tris is None:
            out = []
            for it in self.items:
                tri = it["mesh"].get("tri")
                if tri is None or not len(tri):
                    continue
                tri = tri[:: max(1, len(tri) * len(self.items) // 40000)]
                w = np.asarray(it["mesh"]["pos"], np.float64) @ it["m"][:3, :3].T + it["m"][:3, 3]
                out.append(w[tri])
            self._tris = np.concatenate(out) if out else np.zeros((0, 3, 3))
        return self._tris


def hit(pts: np.ndarray, tris: np.ndarray, axis: int, s: float, tol: float, reach: float = np.inf) -> bool:
    """Does a ray from any point along `s` times `axis` meet a triangle more than `tol` and less
    than `reach` ahead? Triangles parallel to the axis are passed by."""
    if not len(pts) or not len(tris):
        return False
    u, v = ((1, 2), (0, 2), (0, 1))[axis]
    h = pts[:, axis] * s
    D = tris[:, :, axis] * s
    P = tris[:, :, (u, v)]
    q = pts[:, (u, v)]
    tmin, tmax = P.min(1), P.max(1)
    keep = (D.max(1) > h.min() + tol) & (D.min(1) < h.max() + reach) & (tmax > q.min(0)).all(1) \
        & (tmin < q.max(0)).all(1)
    if not keep.any():
        return False
    P, D, tmin, tmax = P[keep], D[keep], tmin[keep], tmax[keep]
    a = P[:, 0]
    e1, e2 = P[:, 1] - a, P[:, 2] - a
    det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    ok = np.abs(det) > 1e-9 * (np.abs(e1).max(1) + np.abs(e2).max(1) + 1e-9) ** 2
    if not ok.any():
        return False
    a, e1, e2, det, D, tmin, tmax = a[ok], e1[ok], e2[ok], det[ok], D[ok], tmin[ok], tmax[ok]
    order = np.argsort(q[:, 0])
    q, h = q[order], h[order]
    for j in range(0, len(q), 48):  # strips of points across u, each against the triangles it meets
        qb, hb = q[j:j + 48], h[j:j + 48]
        sel = (tmax[:, 0] >= qb[0, 0]) & (tmin[:, 0] <= qb[-1, 0]) & (tmax[:, 1] >= qb[:, 1].min()) \
            & (tmin[:, 1] <= qb[:, 1].max())
        if not sel.any():
            continue
        r = qb[:, None, :] - a[sel][None]
        E1, E2, dt = e1[sel][None], e2[sel][None], det[sel][None]
        l1 = (r[..., 0] * E2[..., 1] - r[..., 1] * E2[..., 0]) / dt
        l2 = (E1[..., 0] * r[..., 1] - E1[..., 1] * r[..., 0]) / dt
        eps = 1e-6
        inside = (l1 > eps) & (l2 > eps) & (l1 + l2 < 1 - eps)
        if not inside.any():
            continue
        Ds = D[sel][None]
        z = Ds[..., 0] + l1 * (Ds[..., 1] - Ds[..., 0]) + l2 * (Ds[..., 2] - Ds[..., 0])
        ahead = z - hb[:, None]
        if (inside & (ahead > tol) & (ahead < reach)).any():
            return True
    return False


def _overlap(a_lo, a_hi, b_lo, b_hi, axis: int, tol: float) -> bool:
    """Do the boxes' shadows along `axis` overlap by more than `tol`?"""
    for j in range(3):
        if j != axis and min(a_hi[j], b_hi[j]) - max(a_lo[j], b_lo[j]) <= tol:
            return False
    return True


def width(lo: np.ndarray, hi: np.ndarray, axis: int) -> np.ndarray:
    """The narrower extent of each box across `axis`."""
    e = hi - lo
    return np.min(np.delete(e, axis, axis=-1), axis=-1)


def _far(lo, hi, axis: int, s: float) -> float:
    """How far a box reaches along s * axis."""
    return hi[axis] if s > 0 else -lo[axis]


def _near(lo, hi, axis: int, s: float) -> float:
    return lo[axis] if s > 0 else -hi[axis]


def separate(units: list[Unit], tol: float) -> dict:
    """Offsets (at k = 1) for the units of one assembly: path -> xyz."""
    lo = np.min([u.lo for u in units], 0)
    hi = np.max([u.hi for u in units], 0)
    diag = float(np.linalg.norm(hi - lo)) or 1.0
    gap = GAP * diag
    centre, half = (lo + hi) / 2, np.maximum((hi - lo) / 2, 1e-6)
    memo: dict = {}

    def blocked(p: Unit, q: Unit, axis: int, s: float) -> bool:
        """Does q stand in p's way along the axis, near enough to matter? A part far ahead (an
        arm high above a knob) does not hold the knob down: the knob only moves a little."""
        key = (id(p), id(q), axis, s)
        if key not in memo:
            reach = 2.0 * (p.hi[axis] - p.lo[axis]) + 3.0 * gap
            memo[key] = (_overlap(p.lo, p.hi, q.lo, q.hi, axis, tol)
                         and _far(q.lo, q.hi, axis, s) > _near(p.lo, p.hi, axis, s) + tol
                         and (hit(p.pts(), q.tris(), axis, s, tol, reach)
                              or hit(q.pts(), p.tris(), axis, -s, tol, reach)))
        return memo[key]

    n = len(units)
    LO = np.array([u.lo for u in units])
    HI = np.array([u.hi for u in units])
    # Leaf boxes: a sub-assembly's union box would make every part near it look buried.
    own = np.concatenate([np.full(len(u.items), k) for k, u in enumerate(units)])
    BL = np.concatenate([[i["lo"] for i in u.items] for u in units])
    BH = np.concatenate([[i["hi"] for i in u.items] for u in units])
    reach_m, touch_m = {}, {}  # (axis, sign) -> unit x unit
    for axis, s in AXES:
        o = own[:, None] != own[None, :]
        for j in range(3):
            if j != axis:
                o &= (np.minimum(BH[:, None, j], BH[None, :, j]) - np.maximum(BL[:, None, j], BL[None, :, j])) > tol
        far = BH[:, axis] if s > 0 else -BL[:, axis]
        near = BL[:, axis] if s > 0 else -BH[:, axis]
        # Only what lies within reach ahead counts: a part far above does not hold a knob down.
        size = (BH - BL)[:, axis]
        near_q = near[None, :]
        o_near = o & (near_q < (far + 2.0 * size + 3.0 * gap)[:, None])
        r = np.full((n, n), -np.inf)
        np.maximum.at(r, (own[:, None], own[None, :]), np.where(o_near, far[None, :] - near[:, None], -np.inf))
        reach_m[axis, s] = r
        # Backed: a leaf it rests on lies behind it that way (a contact normal).
        b = o & (near[None, :] < near[:, None] - tol) & (far[None, :] >= near[:, None] - 0.01 * diag)
        t = np.zeros((n, n), dtype=bool)
        np.logical_or.at(t, (own[:, None], own[None, :]), b)
        touch_m[axis, s] = t
    penalty = {(2, 1.0): -0.02}  # a near tie goes up: designs stack and chain along +Z

    def costs(alive: np.ndarray) -> list:
        """(cost, index, axis, sign) for every part still in place but the anchor: the distance it
        must travel along that axis to clear what its shadow meets, as a share of the diagonal;
        then away from what it rests on, then up, then the way it already faces most."""
        out = []
        for axis, s in AXES:
            far = HI[:, axis] if s > 0 else -LO[:, axis]
            esc = np.where(alive[None, :], reach_m[axis, s], -np.inf).max(1)
            backed = (touch_m[axis, s] & alive[None, :]).any(1)
            c = (np.clip(esc, 0, None) / diag + penalty.get((axis, s), 0.0) - 0.03 * backed
                 - 0.001 * (far - centre[axis] * s) / half[axis])
            out += [(float(c[i]), i, axis, s) for i in range(1, n) if alive[i]]
        return sorted(out)

    alive = np.ones(n, dtype=bool)
    anchor = units[0]
    removed: list = []  # (unit, axis, sign, the units still in place)
    for _ in range(n - 1):
        cands = costs(alive)
        left = [units[j] for j in range(n) if alive[j]]
        for c, i, axis, s in cands:
            if not any(blocked(units[i], q, axis, s) for q in left if q is not units[i]):
                break
        else:  # every part is held: the one that clears the rest soonest by its box goes
            c, i, axis, s = cands[0]
        alive[i] = False
        removed.append((units[i], axis, s, [units[j] for j in range(n) if alive[j]]))
    off = {anchor.path: np.zeros(3)}
    for u, axis, s, under in reversed(removed):  # placed after everything it came off
        # It moves across its own axis with the part it sits inside of most (a screw with its
        # bracket); a part that only touches another keeps its place.
        def inside(q):
            v = np.clip(np.minimum(u.hi, q.hi) - np.maximum(u.lo, q.lo), 0, None)
            return float(np.prod(v))
        host = max(under, key=inside)
        own_v = float(np.prod(np.maximum(u.hi - u.lo, 1e-9)))
        base = off[host.path].copy() if inside(host) > 0.25 * own_v else np.zeros(3)
        base[axis] = 0.0
        pl, ph = u.xl + base, u.xh + base
        t = 0.0
        reach = 2.0 * (u.hi[axis] - u.lo[axis]) + 3.0 * gap
        top = _far(u.lo, u.hi, axis, s) + reach
        for q in under:  # clear every leaf of what it came off, each where that leaf now is
            near0 = np.array([i["lo"][axis] if s > 0 else -i["hi"][axis] for i in q.items])
            if near0.min() > top:
                continue  # far ahead: it was not in the way
            ql, qh = q.xl + off[q.path], q.xh + off[q.path]
            o = np.ones((len(pl), len(ql)), dtype=bool)
            o &= (near0 <= top)[None, :]  # nor are its leaves that were far ahead
            for j in range(3):
                if j != axis:
                    o &= (np.minimum(ph[:, None, j], qh[None, :, j]) - np.maximum(pl[:, None, j], ql[None, :, j])) > tol
            if o.any():
                far = qh[:, axis] if s > 0 else -ql[:, axis]
                near = pl[:, axis] if s > 0 else -ph[:, axis]
                # Wide flat parts need more room: seen from 35 degrees up, a gap narrower than
                # about a third of a disc's width hides behind the disc's own top face.
                g = np.clip(0.35 * np.minimum(width(pl, ph, axis)[:, None], width(ql, qh, axis)[None, :]),
                            gap, 3 * gap)
                t = max(t, float(np.where(o, far[None, :] + g - near[:, None], 0.0).max()))
        base[axis] = s * t
        off[u.path] = base
    return off


def explode(items: list, top: str, k: float) -> None:
    """Move the items (dicts with node, m, lo, hi, mesh) of the subtree at `top` apart, k times the
    offsets that leave every part clear of what it came off. Sub-assemblies first, then up."""
    def chain(path: str) -> list[str]:
        rel = path[len(top) + 1:] if top else path
        parts = rel.split("/") if rel and path != top else []
        return [top] + ["/".join(([top] if top else []) + parts[:j + 1]) for j in range(len(parts))]

    solid = [it for it in items if it["node"].kind not in ("reference", "hole")]
    kids: dict = {}  # parent -> {child: [items]}, in the tree's order
    for it in solid:
        c = chain(it["node"].path)
        for a, b in zip(c, c[1:]):
            kids.setdefault(a, {}).setdefault(b, []).append(it)
    step: dict = {}
    inner: dict = {}  # id(item) -> offset from the explosions below the level being done
    lo, hi = (np.min([i["lo"] for i in solid], 0), np.max([i["hi"] for i in solid], 0)) if solid else (0, 0)
    tol = 1e-3 * float(np.linalg.norm(np.asarray(hi) - np.asarray(lo))) + 1e-3
    for parent in sorted(kids, key=lambda p: -(p.count("/") + 1 if p else 0)):
        units = [Unit(p, its, inner) for p, its in kids[parent].items()]
        if len(units) < 2:
            continue
        if len(units) > MAX_UNITS:
            # ponytail: a very wide assembly spreads radially from its centre (cheap, may cross).
            # The removal order measured 04:57 under fleet load: 160 bolts in a plate 0.18 s, 320
            # 0.67 s; a dense random pile of 160 boxes 0.53 s. A spatial grid over the shadows
            # would make it near linear and lift MAX_UNITS.
            plo = np.min([u.lo for u in units], 0)
            phi = np.max([u.hi for u in units], 0)
            c = (plo + phi) / 2
            off = {u.path: ((u.lo + u.hi) / 2 - c) * 0.5 for u in units}
        else:
            off = separate(units, tol)
        for u in units:
            d = off.get(u.path)
            if d is None or not d.any():
                continue
            step[u.path] = d
            for it in u.items:
                inner[id(it)] = inner.get(id(it), 0.0) + d
    for it in items:
        c = chain(it["node"].path)
        d = sum((step.get(p, np.zeros(3)) for p in c[1:]), np.zeros(3))
        if it["node"].kind == "reference":  # rides with the sibling it was placed on
            on = (it["node"].meta or {}).get("on")
            if isinstance(on, str) and on and (not top or on.startswith(top + "/")):
                d = sum((step.get(p, np.zeros(3)) for p in chain(on)[1:]), np.zeros(3))
        if not np.any(d):
            continue
        d = d * float(k)
        it["m"] = it["m"].copy()
        it["m"][:3, 3] += d
        it["lo"], it["hi"] = it["lo"] + d, it["hi"] + d
