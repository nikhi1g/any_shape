"""Is a part's mesh printable as written? The `mesh` check, and what `export` asks before it writes
an STL or a 3MF.

    soundness(V, F, exact=None, shells=1, tolerance=None) -> dict
    mesh(design) -> list[Finding]
    read(path) -> (V, F)        an STL or 3MF file as written, for checking a file on disk
    weld(V, F) -> (V, F)        equal corners joined: what an indexed file must be written from

A slicer needs a surface that is closed (every edge in exactly two triangles), wound one way (each
of those two walks the edge in the other direction, so the normals agree and point out), that does
not cross itself, in as many bodies as the part means: one, unless the part says `shells=N`. A
sealed void is an inner shell of a body, not a body. Edge counts, winding, bodies and crossings are
computed here with numpy; manifold3d's verdict, when it is installed, is a second opinion from the
library many slicers and CAD tools use for meshes, and a disagreement is a fault.

The volume of the mesh is set against the exact solid's. A mesh within `tolerance` of every surface
point differs from the solid by at most area x tolerance (computed bound); more than twice that
means faces are missing or doubled.
"""
from __future__ import annotations

from collections import OrderedDict

import numpy as np

from anyshape.model import Finding

EPS = 1e-9  # barycentric slack of the crossing test: touching within it counts as crossing
CHUNK = 1 << 21  # candidate pairs per numpy batch: about 100 MB of temporaries at most

# code -> (what is wrong, after "the mesh"; what to do)
FAULTS = {
    "mesh.open": ("is open", "a face is missing or a seam is not shared: rebuild the solid so it is closed"),
    "mesh.nonmanifold": ("has edges in more than two triangles", "bodies touch along an edge: fuse them or move them apart"),
    "mesh.winding": ("is wound both ways", "a face is flipped: rebuild the solid; slicers guess which side is in, some wrongly"),
    "mesh.inside_out": ("is inside out", "every normal points in: the solid is reversed; rebuild it"),
    "mesh.crossing": ("crosses itself", "two bodies overlap or a face passes through another: fuse them (a union)"),
    "mesh.shells": ("has more bodies than meant", "fuse them into one solid, or say shells=N on the part when they are meant apart"),
    "mesh.rejected": ("is refused by manifold3d", "rebuild the solid; the two tests disagree, so keep the file for a report"),
}


def _signed(T: np.ndarray) -> np.ndarray:
    """Six times the signed volume of each triangle's tetrahedron with the origin."""
    return np.einsum("ij,ij->i", T[:, 0], np.cross(T[:, 1], T[:, 2]))


def _edges(F: np.ndarray, n: int) -> dict:
    """Half-edges grouped by undirected edge: open, over-full and same-way edges, and the
    triangle pairs across each shared edge."""
    he = F[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    lo, hi = he.min(1), he.max(1)
    ukey = lo * n + hi
    uniq, inv, cnt = np.unique(ukey, return_inverse=True, return_counts=True)
    dkey = he[:, 0] * n + he[:, 1]
    dk, dcnt = np.unique(dkey, return_counts=True)
    order = np.argsort(ukey, kind="stable")
    k = ukey[order]
    same = k[1:] == k[:-1]
    return {"he": he, "count": cnt[inv], "open": cnt == 1, "over": cnt > 2, "uniq": uniq,
            "sameway": dk[dcnt > 1], "pairs": (order[:-1][same] // 3, order[1:][same] // 3)}


def _bodies(F: np.ndarray, pairs, six: np.ndarray, closed: bool) -> tuple[int, int, np.ndarray]:
    """(bodies, voids, label per triangle): triangles joined across shared edges are one shell; a
    closed shell of positive volume is a body, of negative volume a void (an inner shell). Of an
    open mesh every shell is a body."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    m = len(F)
    a, b = pairs
    g = coo_matrix((np.ones(len(a), np.int8), (a, b)), shape=(m, m))
    k, label = connected_components(g, directed=False)
    if not closed:
        return int(k), 0, label
    vol = np.bincount(label, weights=six, minlength=k)
    return int((vol > 0).sum()), int((vol < 0).sum()), label


def _seg_tri(P0, P1, A, B, C) -> np.ndarray:
    """Does segment P0P1 pass through triangle ABC (edges included, segment ends excluded)?
    Moller and Trumbore's ray test (1997) cut to the segment; parallel pairs never hit."""
    d, e1, e2 = P1 - P0, B - A, C - A
    p = np.cross(d, e2)
    det = np.einsum("ij,ij->i", e1, p)
    scale = np.linalg.norm(d, axis=1) * np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1)
    ok = np.abs(det) > 1e-12 * scale
    inv = 1.0 / np.where(ok, det, 1.0)
    s = P0 - A
    u = np.einsum("ij,ij->i", s, p) * inv
    q = np.cross(s, e1)
    v = np.einsum("ij,ij->i", d, q) * inv
    t = np.einsum("ij,ij->i", e2, q) * inv
    return ok & (u >= -EPS) & (v >= -EPS) & (u + v <= 1 + EPS) & (t > EPS) & (t < 1 - EPS)


def _entries(i0: np.ndarray, c: np.ndarray):
    """(triangle, cell [k, 3], cell id) for every grid cell each triangle's box covers."""
    cnt = c.prod(1)
    tri = np.repeat(np.arange(len(c)), cnt)
    o = np.arange(len(tri)) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    cx, cy = c[tri, 0], c[tri, 1]
    cell = i0[tri] + np.stack([o % cx, (o // cx) % cy, o // (cx * cy)], 1)
    g = cell.max(0) + 1
    return tri, cell, (cell[:, 0] * g[1] + cell[:, 1]) * g[2] + cell[:, 2]


def _grid(lo: np.ndarray, hi: np.ndarray):
    """A uniform grid for the triangles' boxes: (cell size [3], origin, triangle, cell, cell id) per
    entry. Cells are the mean box size on each axis (so a plate's two faces fall in different
    cells), scaled by the power of two that makes the fewest entries plus pairs within cells."""
    m = len(lo)
    base = lo.min(0)
    span = float((hi.max(0) - base).max()) or 1.0
    h0 = np.maximum((hi - lo).mean(0), 1e-6 * span)
    best = None
    for f in 2.0 ** np.arange(-2, 40):
        h = h0 * f
        i0 = np.floor((lo - base) / h).astype(np.int64)
        c = np.floor((hi - base) / h).astype(np.int64) - i0 + 1
        if c.astype(float).prod(1).sum() > 16 * m + 64:
            continue
        tri, cell, cid = _entries(i0, c)
        s = np.unique(cid, return_counts=True)[1].astype(np.int64)
        cost = len(cid) + int((s * (s - 1) // 2).sum())
        if best is None or cost < best[0]:
            best = (cost, h, base, tri, cell, cid)
        elif cost > 2 * best[0] or len(s) == 1:
            break
    return best[1:]


def _planes(T: np.ndarray) -> np.ndarray:
    """An id per triangle, equal for triangles in one plane (normal to 1e-6 either way round,
    offset to 1e-5 mm); a triangle with no area is a plane of its own."""
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    ln = np.linalg.norm(n, axis=1)
    n = np.divide(n, ln[:, None], out=np.zeros_like(n), where=ln[:, None] > 0)
    k = np.argmax(np.abs(n) > 1e-9, axis=1)
    n *= np.where(n[np.arange(len(n)), k] < 0, -1.0, 1.0)[:, None]
    key = np.c_[np.round(n * 1e6), np.round(np.einsum("ij,ij->i", n, T[:, 0]) * 1e5)].astype(np.int64)
    key[ln <= 0] = np.c_[np.full((int((ln <= 0).sum()), 3), 2_000_000), np.flatnonzero(ln <= 0)]
    return np.unique(key, axis=0, return_inverse=True)[1].reshape(-1)


def crossings(V: np.ndarray, F: np.ndarray) -> np.ndarray:
    """Pairs of triangles [k, 2] that cross or touch, among pairs that share no vertex.

    A uniform grid of the triangles' boxes; each pair is tested in the one cell holding the low
    corner of its two boxes' overlap, so no pair is tested twice; then each edge of one triangle
    against the other. ponytail: pairs sharing a vertex are skipped (they meet there by design), so
    a fan folded through itself and coplanar overlaps go unseen; trigger: a mesh that slices badly
    with no fault here; upgrade: a coplanar 2D overlap test and the shared-vertex cases of a
    full triangle-triangle test.
    """
    T = V[F].astype(np.float64)
    m = len(T)
    if m < 2:
        return np.zeros((0, 2), np.int64)
    lo, hi = T.min(1), T.max(1)
    pad = 1e-9 * float(np.abs(hi - lo).max() or 1.0)
    lo, hi = lo - pad, hi + pad
    h, base, tri, cell, cid = _grid(lo, hi)
    plane = _planes(T)[tri]
    order = np.lexsort((plane, cid))
    tri, cell, cid, plane = tri[order], cell[order], cid[order], plane[order]
    # Entries sorted by cell, then plane: an entry's partners are the rest of its cell past its own
    # plane's run, one contiguous range. Two triangles of one plane can only overlap flat, which the
    # segment test does not see anyway, and the faces of a CAD part are mostly long flat slivers.
    end = np.searchsorted(cid, cid, side="right")
    cut = np.flatnonzero((cid[1:] != cid[:-1]) | (plane[1:] != plane[:-1])) + 1
    run_end = np.append(cut, len(cid))[np.searchsorted(cut, np.arange(len(cid)), side="right")]
    n = end - run_end
    start = np.cumsum(n) - n
    found = []
    p0 = 0
    while p0 < len(cid):  # entries in batches of about CHUNK candidate pairs
        p1 = max(int(np.searchsorted(start, start[p0] + CHUNK, side="right")), p0 + 1)
        rows = np.arange(p0, p1)
        k = n[rows]
        tot = int(k.sum())
        p0 = p1
        if not tot:
            continue
        I = np.repeat(rows, k)
        J = np.arange(tot) - np.repeat(np.cumsum(k) - k, k) + run_end[I]
        a, b = tri[I], tri[J]
        corner = np.maximum(lo[a], lo[b])
        keep = (corner <= np.minimum(hi[a], hi[b])).all(1)  # the boxes overlap
        keep &= (np.floor((corner - base) / h).astype(np.int64) == cell[I]).all(1)  # in this cell only
        a, b = a[keep], b[keep]
        keep = ~(F[a][:, :, None] == F[b][:, None, :]).any((1, 2))
        a, b = a[keep], b[keep]
        if not len(a):
            continue
        hit = np.zeros(len(a), bool)
        for x, y in ((a, b), (b, a)):
            X, Y = T[x], T[y]
            for e in range(3):
                hit |= _seg_tri(X[:, e], X[:, (e + 1) % 3], Y[:, 0], Y[:, 1], Y[:, 2])
        found.append(np.stack([a[hit], b[hit]], 1))
    return np.concatenate(found) if found else np.zeros((0, 2), np.int64)


def _manifold(V: np.ndarray, F: np.ndarray) -> str | None:
    """manifold3d's verdict: '' when it takes the mesh as a manifold, its error when not, None
    when it is not installed."""
    try:
        import manifold3d as m3
    except ImportError:
        return None
    try:
        got = m3.Manifold(m3.Mesh(vert_properties=np.ascontiguousarray(V, np.float32),
                                  tri_verts=np.ascontiguousarray(F, np.uint32)))
    except Exception as e:  # noqa: BLE001: its constructor raises on a mesh it refuses
        return str(e) or type(e).__name__
    status = got.status()
    return "" if status == m3.Error.NoError else str(status).rsplit(".", 1)[-1]


def soundness(V, F, exact: float | None = None, shells: int | None = 1, tolerance: float | None = None) -> dict:
    """What a slicer would make of the mesh (vertices [n, 3], triangles [m, 3] of vertex indices).

    `exact`: the solid's volume in mm3, for the deviation; `shells`: the bodies the part is meant to
    be (None: any number); `tolerance`: the chordal tolerance it was meshed at, for the volume bound.
    Returns triangles, volume, deviation (fraction of exact), bound, bodies, voids, the counts
    behind each fault, `at` (a point of each fault, mm) and `faults`: [(code, text)], empty when sound.
    """
    V = np.asarray(V, np.float64).reshape(-1, 3)
    F = np.asarray(F, np.int64).reshape(-1, 3)
    m = len(F)
    r: dict = {"triangles": m, "vertices": int(len(V)), "faults": [], "at": {}}
    if not m:
        r["faults"].append(("mesh.open", "no triangles"))
        return r
    T = V[F]
    six = _signed(T)
    r["volume"] = float(six.sum() / 6)
    area = float(np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1).sum() / 2)
    r["area"] = area
    e = _edges(F, len(V))
    mid = lambda keys: (V[keys // len(V)] + V[keys % len(V)]) / 2  # noqa: E731

    def fault(code: str, count: int, what: str, where) -> None:
        r[code.split(".")[1]] = count
        if count:
            r["faults"].append((code, what))
            if where is not None:
                r["at"][code] = np.round(np.asarray(where, float), 1).tolist()

    open_, over = e["uniq"][e["open"]], e["uniq"][e["over"]]
    fault("mesh.open", len(open_), f"{len(open_)} edges have one triangle", mid(open_[:1])[0] if len(open_) else None)
    fault("mesh.nonmanifold", len(over), f"{len(over)} edges are in more than two triangles",
          mid(over[:1])[0] if len(over) else None)
    sw = e["sameway"]
    fault("mesh.winding", len(sw), f"{len(sw)} edges are walked the same way by two triangles",
          mid(sw[:1])[0] if len(sw) else None)
    closed = not (len(open_) or len(over) or len(sw))
    inside_out = closed and r["volume"] < 0
    fault("mesh.inside_out", int(inside_out), f"every normal points in (volume {r['volume']:.1f} mm3)", None)
    bodies, voids, label = _bodies(F, e["pairs"], -six if inside_out else six, closed)
    r["bodies"], r["voids"] = bodies, voids
    if shells is not None and bodies > shells:
        first = np.flatnonzero(label != label[0])[:1]
        fault("mesh.shells", bodies, f"{bodies} bodies where {shells} {'is' if shells == 1 else 'are'} meant",
              T[first[0]].mean(0) if len(first) else None)
    x = crossings(V, F)
    fault("mesh.crossing", len(x), f"{len(x)} pairs of triangles cross", T[x[0, 0]].mean(0) if len(x) else None)
    verdict = _manifold(V, F)
    r["manifold3d"] = None if verdict is None else not verdict
    if verdict and closed:  # it refuses what the edge counts passed
        fault("mesh.rejected", 1, f"manifold3d refuses it: {verdict}", V.mean(0))
    if exact:
        r["exact"] = float(exact)
        r["deviation"] = (abs(r["volume"]) - exact) / exact
        if tolerance:
            r["bound"] = 2 * area * tolerance / exact
    return r


def weld(V, F) -> tuple[np.ndarray, np.ndarray]:
    """Join equal corners, so triangles of neighbouring faces share the vertex of a shared edge (the
    kernel meshes each face with its own copies); triangles left with two equal corners are dropped.
    An indexed file (3MF) written unwelded is open at every face border."""
    V = np.asarray(V)
    u, inv = np.unique(V.reshape(-1, 3), axis=0, return_inverse=True)
    F = inv.reshape(-1)[np.asarray(F, np.int64)]
    return u, F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])]


def read(path) -> tuple[np.ndarray, np.ndarray]:
    """(vertices, triangles) of an STL (read by trimesh) or 3MF file as written. Equal corners are
    joined, as slicers join an STL's repeated corners; a 3MF keeps its own indices."""
    from pathlib import Path
    p = Path(path)
    if p.suffix.lower() == ".3mf":
        return _read_3mf(p)
    import trimesh
    got = trimesh.load(str(p), file_type="stl", process=False, force="mesh")
    return weld(np.asarray(got.vertices, np.float64), np.asarray(got.faces, np.int64))


def _read_3mf(p) -> tuple[np.ndarray, np.ndarray]:
    """Every object's mesh of a 3MF package, its vertices and triangles as written (3MF core
    spec 1.3). ponytail: build item transforms are not applied, nor components followed; trigger:
    a 3MF from another tool with placed or nested objects; upgrade: walk <build> and <components>.
    (trimesh's reader needs networkx, which is not installed.)"""
    import xml.etree.ElementTree as ET
    import zipfile
    V: list = []
    F: list = []
    with zipfile.ZipFile(p) as z:
        for name in (n for n in z.namelist() if n.lower().endswith(".model")):
            for mesh_el in ET.fromstring(z.read(name)).iter():
                if not mesh_el.tag.endswith("}mesh"):
                    continue
                base = len(V)
                for el in mesh_el.iter():
                    if el.tag.endswith("}vertex"):
                        V.append((float(el.get("x")), float(el.get("y")), float(el.get("z"))))
                    elif el.tag.endswith("}triangle"):
                        F.append((base + int(el.get("v1")), base + int(el.get("v2")), base + int(el.get("v3"))))
    return np.array(V, np.float64).reshape(-1, 3), np.array(F, np.int64).reshape(-1, 3)


def describe(r: dict) -> str:
    """The faults of a `soundness` result in one line: `the mesh is open: 6 edges have one triangle, first at [x, y, z]`."""
    return "; ".join(f"the mesh {FAULTS[c][0]}: {w}" + (f", first at {r['at'][c]}" if r["at"].get(c) else "")
                     for c, w in r["faults"])


_MEMO: OrderedDict = OrderedDict()  # (hash(shape), tolerance, angular, shells) -> (shape, result); bounded
_MEMO_MAX = 64


def of_shape(shape, tolerance: float, angular: float, shells: int | None = 1, mesh=None) -> dict:
    """`soundness` of a shape meshed as `export` meshes it (or of `mesh`, the (V, F) it will write)."""
    key = (hash(shape), tolerance, angular, shells)
    hit = _MEMO.get(key)
    if hit is not None and hit[0] is shape:
        _MEMO.move_to_end(key)
        return hit[1]
    if mesh is None:
        from anyshape.export.writers import triangles
        mesh = triangles(shape, tolerance, angular)
    try:
        exact = abs(float(shape.volume))
    except Exception:  # noqa: BLE001: no exact volume, no deviation
        exact = None
    r = soundness(*mesh, exact=exact or None, shells=shells, tolerance=tolerance)
    _MEMO[key] = (shape, r)
    while len(_MEMO) > _MEMO_MAX:
        _MEMO.popitem(last=False)
    return r


def shells_of(node) -> int | None:
    """The bodies a part is meant to be: its `shells` metadata, else one. `shells=any` allows any."""
    v = node.meta.get("shells")
    if v is None:
        return 1
    if str(v).lower() in ("any", "*", "none"):
        return None
    return int(v)


def settings(design) -> tuple[float, float]:
    """The chordal and angular tolerance `export` meshes at (settings.export.tolerance, .angular)."""
    from . import common
    return (float(common.setting(design, "export.tolerance", 0.01)),
            float(common.setting(design, "export.angular", 0.1)))


def mesh(design) -> list[Finding]:
    """Each made part's STL and 3MF mesh as `export` writes it: closed, wound one way, not crossing itself, one body unless the part says shells=N; its triangle count and its volume against the exact solid's."""
    tol, ang = settings(design)
    by_key: dict = {}
    for n in design.leaves(("made",)):
        if n.shape_key:
            by_key.setdefault(n.shape_key, []).append(n)
    out: list[Finding] = []
    for nodes in by_key.values():
        node = nodes[0]
        more = [n.path for n in nodes[1:]]
        tail = f"; the same for {', '.join(more[:3])}" + (f" and {len(more) - 3} more" if len(more) > 3 else "") if more else ""
        try:
            shape = design.shape(node)
            if not shape.solids():
                continue  # export writes no mesh of it; dfm and print say it is not a solid
            shells = shells_of(node)
            r = of_shape(shape, tol, ang, shells)
        except Exception as e:  # noqa: BLE001: nobody knows this mesh is sound; the rest still run
            out.append(Finding("error", "mesh.skipped", node.path, f"mesh not checked: {type(e).__name__}: {e}",
                               hint="reproduce with `anyshape check --only mesh`"))
            continue
        for code, what in r["faults"]:
            at = r["at"].get(code)
            out.append(Finding("error", code, node.path, f"the STL and 3MF mesh {FAULTS[code][0]}: {what}"
                               + (f", first at {at} mm" if at else "") + tail, value=float(r.get(code.split(".")[1], 1)),
                               hint=FAULTS[code][1] + "; `export --force` writes it anyway"))
        dev, bound = r.get("deviation"), r.get("bound")
        if dev is not None and bound is not None and abs(dev) > bound and not r["faults"]:
            out.append(Finding("warn", "mesh.volume", node.path,
                               f"the mesh holds {100 * dev:+.3f} % of the exact volume, more than area x tolerance "
                               f"allows ({100 * bound:.3f} %){tail}", value=round(100 * dev, 4),
                               limit=round(100 * bound, 4), unit="%",
                               hint="faces are missing or doubled in the mesh; set export.tolerance finer or rebuild"))
        if not r["faults"]:
            voids = f", {r['voids']} sealed void{'s' if r['voids'] > 1 else ''}" if r["voids"] else ""
            bodies = f"{r['bodies']} bod{'ies' if r['bodies'] > 1 else 'y'}"
            vol = f"; volume {100 * dev:+.3f} % from the exact solid" if dev is not None else ""
            out.append(Finding("info", "mesh.sound", node.path,
                               f"{r['triangles']} triangles at {tol:g} mm: closed, wound one way, no crossings, "
                               f"{bodies}{voids}{vol}{tail}", value=float(r["triangles"]), unit="triangles"))
    return out
