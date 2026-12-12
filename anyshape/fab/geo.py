"""Mesh analysis shared by printing, checks and cost: one tessellation per part, numpy only.

`analyse(shape)` returns a `Part` (vertices, triangles, normals, areas). Ray casting is a
vectorized Moller-Trumbore test, so wall thickness, pocket width and support height need no
spatial index. Every number here is computed from the part's own geometry.
"""
from __future__ import annotations

import math
from collections import OrderedDict

import numpy as np

# The six build directions: the part's direction that ends up pointing +Z, and the rotation doing it.
UPS = {
    "+Z": np.eye(3),
    "-Z": np.diag([1.0, -1.0, -1.0]),
    "+X": np.array([[0, 0, -1], [0, 1, 0], [1, 0, 0]], float),
    "-X": np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], float),
    "+Y": np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float),
    "-Y": np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float),
}
BED_EPS = 0.05  # mm: a triangle this close to the lowest point lies on the bed
_CACHE: OrderedDict = OrderedDict()
_CACHE_MAX = 32  # parts; the daemon is long-lived, so the cache is bounded


class Part:
    def __init__(self, V: np.ndarray, T: np.ndarray):
        self.V, self.T = V, T
        self._thick: dict = {}
        self.memo: dict = {}  # results of ray casts that checks and cost models each ask for, per part
        a, b, c = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
        cr = np.cross(b - a, c - a)
        n2 = np.linalg.norm(cr, axis=1)
        keep = n2 > 1e-12
        self.T = T[keep]
        self.tri = np.stack([a[keep], b[keep], c[keep]], axis=1)  # (n, 3, 3)
        self.area = n2[keep] / 2
        self.normal = cr[keep] / n2[keep][:, None]
        self.centroid = self.tri.mean(axis=1)
        self.volume = float(np.einsum("ij,ij->i", self.tri[:, 0], np.cross(self.tri[:, 1], self.tri[:, 2])).sum() / 6)
        if self.volume < 0:  # inward-wound tessellation: flip so normals point out
            self.tri = self.tri[:, ::-1]
            self.T = self.T[:, ::-1]
            self.normal = -self.normal
            self.volume = -self.volume

    @property
    def lo(self) -> np.ndarray:
        return self.V.min(axis=0)

    @property
    def hi(self) -> np.ndarray:
        return self.V.max(axis=0)

    def rotated(self, R: np.ndarray) -> "Part":
        return Part(self.V @ R.T, self.T)

    # -- rays ----------------------------------------------------------------------------
    def ray_hits(self, origins: np.ndarray, dirs: np.ndarray, skip: np.ndarray | None = None) -> np.ndarray:
        """Distance along each ray to the first triangle it crosses (inf when none); `skip` names
        a triangle per ray to ignore (the one it starts on).

        Moller-Trumbore, vectorized and written per component. Rays all along one axis (support,
        cutter reach, pockets) go in spatial chunks, each tested only against the triangles whose
        box its rays can meet; other rays are tested against every triangle.
        """
        out = np.full(len(origins), np.inf)
        if not len(origins) or not len(self.tri):
            return out
        d0 = dirs[0]
        axis = np.flatnonzero(np.abs(d0) > 1 - 1e-12)
        if len(axis) == 1 and len(origins) > 32 and np.all(dirs == d0):
            k = int(axis[0])
            i, j = [a for a in range(3) if a != k]
            lo, hi = self.tri.min(axis=1), self.tri.max(axis=1)
            o = origins
            cell = max(1e-6, float(np.ptp(o[:, i])) / max(1.0, math.sqrt(len(o) / 48)))
            order = np.lexsort((o[:, j], np.floor(o[:, i] / cell)))
            for c in np.array_split(order, max(1, len(order) // 48)):
                oc = o[c]
                a0, a1 = oc[:, [i, j]].min(axis=0) - 1e-9, oc[:, [i, j]].max(axis=0) + 1e-9
                m = (hi[:, i] >= a0[0]) & (lo[:, i] <= a1[0]) & (hi[:, j] >= a0[1]) & (lo[:, j] <= a1[1])
                m &= (hi[:, k] >= oc[:, k].min()) if d0[k] > 0 else (lo[:, k] <= oc[:, k].max())
                sel = np.flatnonzero(m)
                if len(sel):
                    out[c] = self._mt(oc, dirs[c], sel, None if skip is None else skip[c])
            return out
        rest = np.ones(len(origins), bool)
        if len(origins) > 64:  # mixed rays (walls, from every face): those along an axis still take the culled path
            for k in range(3):
                for sgn in (1.0, -1.0):
                    m = rest & (np.abs(dirs[:, k] - sgn) < 1e-12)
                    if m.sum() > 32:
                        e = np.zeros(3)
                        e[k] = sgn
                        out[m] = self.ray_hits(origins[m], np.tile(e, (int(m.sum()), 1)),
                                               None if skip is None else skip[m])
                        rest &= ~m
        idx = np.flatnonzero(rest)
        step = max(1, 1_000_000 // len(self.tri))
        every = np.arange(len(self.tri))
        for s in range(0, len(idx), step):
            r = idx[s:s + step]
            out[r] = self._mt(origins[r], dirs[r], every, None if skip is None else skip[r])
        return out

    def _mt(self, o: np.ndarray, d: np.ndarray, sel: np.ndarray, skip: np.ndarray | None) -> np.ndarray:
        """Nearest hit of rays `o + t d` among triangles `sel` (global indices)."""
        a = self.tri[sel, 0]
        e1, e2 = self.tri[sel, 1] - a, self.tri[sel, 2] - a
        ax, ay, az = a.T
        x1, y1, z1 = e1.T
        x2, y2, z2 = e2.T
        dx, dy, dz = d[:, 0:1], d[:, 1:2], d[:, 2:3]
        px, py, pz = dy * z2 - dz * y2, dz * x2 - dx * z2, dx * y2 - dy * x2
        det = px * x1 + py * y1 + pz * z1
        ok = np.abs(det) > 1e-12
        inv = 1.0 / np.where(ok, det, 1.0)
        tx, ty, tz = o[:, 0:1] - ax, o[:, 1:2] - ay, o[:, 2:3] - az
        u = (tx * px + ty * py + tz * pz) * inv
        ok &= (u >= -1e-9) & (u <= 1 + 1e-9)
        qx, qy, qz = ty * z1 - tz * y1, tz * x1 - tx * z1, tx * y1 - ty * x1
        v = (dx * qx + dy * qy + dz * qz) * inv
        ok &= (v >= -1e-9) & (u + v <= 1 + 1e-9)
        t = (x2 * qx + y2 * qy + z2 * qz) * inv
        ok &= t > 1e-6
        if skip is not None:
            ok &= sel[None, :] != np.asarray(skip)[:, None]
        return np.where(ok, t, np.inf).min(axis=1)

    def sample(self, n: int = 1500, mask: np.ndarray | None = None) -> np.ndarray:
        """Triangle indices: all of them when few, else an area-weighted, repeatable draw."""
        idx = np.flatnonzero(mask) if mask is not None else np.arange(len(self.area))
        if len(idx) <= n:
            return idx
        w = self.area[idx] / self.area[idx].sum()
        return np.unique(np.random.default_rng(0).choice(idx, size=n, replace=False, p=w))

    def thickness(self, mask: np.ndarray | None = None, n: int = 1500) -> tuple[np.ndarray, np.ndarray]:
        """(triangle indices, wall thickness behind each): a ray from the centroid inward. The
        whole-part result is kept on the part, since every check and model asks for it."""
        if mask is None and n in self._thick:
            return self._thick[n]
        idx = self.sample(n, mask)
        d = self.ray_hits(self.centroid[idx] - self.normal[idx] * 1e-4, -self.normal[idx], skip=idx)
        if mask is None:
            self._thick[n] = (idx, d)
        return idx, d

    # -- orientation ---------------------------------------------------------------------
    def stand(self, up: str, overhang_deg: float = 45.0) -> dict:
        """Overhang, height and bed contact with direction `up` pointing +Z. A downward face
        flatter than `overhang_deg` from horizontal overhangs."""
        u = UPS[up][2]  # the part-frame direction that becomes +Z
        h = self.V @ u
        z0 = h.min()
        nz = self.normal @ u
        tz = self.tri @ u
        on_bed = (tz.max(axis=1) - z0) < BED_EPS
        over = (nz < -math.cos(math.radians(overhang_deg)) - 1e-6) & ~on_bed  # flatter than overhang_deg
        return {"up": up, "height": float(h.max() - z0), "overhang_mm2": float(self.area[over].sum()),
                "bed_mm2": float(self.area[on_bed & (nz < -0.99)].sum()), "_over": over}

    def best(self, overhang_deg: float = 45.0, process: str = "fdm") -> list[dict]:
        """The six stands, best first. FDM and SLA: least overhang area (to 10 mm2), then a stand
        that keeps its footing (`steady`), then lowest height, then most bed contact. SLS needs no
        support (the powder holds the part): lowest height, which sets the build time."""
        stands = [self.stand(k, overhang_deg) for k in UPS]
        if process == "sls":
            return sorted(stands, key=lambda s: (round(s["height"], 2), round(s["overhang_mm2"])))
        return sorted(stands, key=lambda s: (round(s["overhang_mm2"] / 10), not steady(s), round(s["height"], 2),
                                             -round(s["bed_mm2"])))

    def support_mm3(self, stand: dict) -> float:
        """Support volume under the overhangs of `stand`: projected area times the drop to the
        part below or the bed. An upper bound for tree supports, close for grid supports."""
        over = stand["_over"]
        if not over.any():
            return 0.0
        key = ("support", stand["up"], int(over.sum()), round(stand["overhang_mm2"], 3))
        if key not in self.memo:
            self.memo[key] = self._support(stand)
        return self.memo[key]

    def _support(self, stand: dict) -> float:
        over = stand["_over"]
        R = UPS[stand["up"]]
        p = self.rotated(R)
        z0 = p.V[:, 2].min()
        idx = np.flatnonzero(over)
        o = p.centroid[idx] + np.array([0, 0, -1e-4])
        down = np.tile([0.0, 0.0, -1.0], (len(idx), 1))
        d = p.ray_hits(o, down, skip=idx)
        drop = np.minimum(d, p.centroid[idx, 2] - z0)
        proj = p.area[idx] * np.abs(p.normal[idx, 2])
        return float((proj * drop).sum())


BED_MIN_MM2, BED_TALL = 50.0, 8.0  # rule of thumb: 50 mm2 on the bed and height under 8 x sqrt(contact) (estimate)


def steady(stand: dict) -> bool:
    """Does a stand keep its footing on the bed without a brim?"""
    bed = stand["bed_mm2"]
    return bed >= BED_MIN_MM2 and stand["height"] <= BED_TALL * math.sqrt(bed)


def tessellate(shape, tolerance: float = 0.05, angular: float = 0.3) -> Part:
    """The Part of a shape meshed afresh. The kernel keeps a mesh on a shape and hands back the
    finest one made before (an export at 0.01 mm, say), so a mesh-free copy is meshed: the same
    shape gives the same numbers whatever ran earlier. The volume is the exact solid's."""
    try:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
        fresh = shape.__class__(BRepBuilderAPI_Copy(shape.wrapped, True, False).Shape())
    except Exception:
        fresh = shape
    v, t = fresh.tessellate(tolerance, angular)
    V = np.array([(p.X, p.Y, p.Z) for p in v], float)
    part = Part(V, np.asarray(t, dtype=np.int64).reshape(-1, 3))
    try:
        exact = abs(float(shape.volume))
    except Exception:
        exact = 0.0
    if exact > 0 and abs(exact - part.volume) < 0.05 * part.volume:  # a closed solid: trust the kernel
        part.volume = exact
    return part


def analyse(shape, tolerance: float = 0.05) -> Part:
    """The Part of a shape, cached by the shape's identity (bounded)."""
    key = (hash(shape), tolerance)
    hit = _CACHE.get(key)
    if hit is not None and hit[0] is shape:
        _CACHE.move_to_end(key)
        return hit[1]
    part = tessellate(shape, tolerance)
    _CACHE[key] = (shape, part)
    while len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)
    return part


def fit_xy(V: np.ndarray, bed: tuple[float, float]) -> float | None:
    """The turn about Z (degrees) that fits the XY footprint on the bed, or None: none when the
    part fits as modeled, else a quarter turn, else the smallest angle that fits."""
    from scipy.spatial import ConvexHull
    pts = V[:, :2]
    w, h = pts.max(axis=0) - pts.min(axis=0)
    if w <= bed[0] + 1e-6 and h <= bed[1] + 1e-6:
        return 0.0
    if h <= bed[0] + 1e-6 and w <= bed[1] + 1e-6:
        return 90.0
    bx, by = sorted(bed)
    try:
        hull = pts[ConvexHull(pts).vertices]
    except Exception:
        hull = pts
    angles = {0.0}
    for i in range(len(hull)):
        dx, dy = hull[(i + 1) % len(hull)] - hull[i]
        angles.add(math.atan2(dy, dx) % (math.pi / 2))
    best = None
    for a in sorted(angles):
        c, s = math.cos(-a), math.sin(-a)
        q = hull @ np.array([[c, s], [-s, c]])
        w, h = q.max(axis=0) - q.min(axis=0)
        lo, hi = sorted((w, h))
        if lo <= bx + 1e-6 and hi <= by + 1e-6:
            deg = -math.degrees(a)
            if w > h and bed[0] < bed[1] or w < h and bed[0] > bed[1]:
                deg += 90.0
            if best is None or abs(deg) < abs(best):
                best = deg
    return best


def rot_z(deg: float) -> np.ndarray:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
