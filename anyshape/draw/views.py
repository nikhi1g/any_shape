"""Hidden-line projection of a shape into 2D view entities, and the round features behind them.

Views follow docs/design.md section 8: front looks along +Y, top looks down -Z, right looks along
-X; the isometric looks from front-right-top. View coordinates are world coordinates projected
with the origin kept, so a third-angle layout aligns views by sharing an axis:
front (x, z), top (x, y), right (y, z).
"""
from __future__ import annotations

import copy
import math
from collections import OrderedDict

VIEWS = {  # direction from the part to the eye, and the view's up
    "front": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "top": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    "right": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "iso": ((1.0, -1.0, 1.0), (0.0, 0.0, 1.0)),
}
AXES = {"front": (0, 2), "top": (0, 1), "right": (1, 2)}  # world axes shown as view (u, v)
AXIAL = {2: "top", 1: "front", 0: "right"}  # the view in which a hole along an axis is a circle


def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def basis(view: str):
    """The view's right and up unit vectors in world coordinates."""
    eye, up = VIEWS[view]
    fwd = tuple(-c for c in _unit(eye))
    right = _unit(_cross(fwd, up))
    return right, _cross(right, fwd)


def to_view(view: str, p) -> tuple:
    r, u = basis(view)
    return (sum(a * b for a, b in zip(p, r)), sum(a * b for a, b in zip(p, u)))


def project(shape, view: str, hidden: bool = True) -> tuple[list, list]:
    """(visible, hidden) entities of `shape` seen in `view`, in model millimetres."""
    eye, up = VIEWS[view]
    bb = shape.bounding_box()
    far = 10 * bb.diagonal + 1000.0
    vis, hid = shape.drawing_view(tuple(far * c for c in _unit(eye)), up, (0, 0, 0))
    return [x for e in vis for x in edge_entities(e)], ([x for e in hid for x in edge_entities(e)] if hidden else [])


MEMO_ITEMS = 200  # projections and round features kept, by shape key, oldest out first (about 40 parts)
_MEMO: OrderedDict = OrderedDict()


def _memo(key: tuple, shape, make):
    """Kept by shape key and the shape object itself: a key reused for other geometry (a test's
    project, a provider of another process) misses rather than answering for the wrong shape."""
    hit = _MEMO.get(key)
    if hit is None or hit[0] is not shape:
        hit = _MEMO[key] = (shape, make())
        while len(_MEMO) > MEMO_ITEMS:
            _MEMO.popitem(last=False)
    else:
        _MEMO.move_to_end(key)
    return hit[1]


def project_key(shape_key: str | None, shape, view: str, hidden: bool = True) -> tuple[list, list]:
    """`project`, kept by shape key: a part drawn again (report, the window, `draw --all`) skips the
    hidden-line pass, most of the time of a part sheet (measured, docs/review/speed.md)."""
    if not shape_key:
        return project(shape, view, hidden)
    vis, hid = _memo(("project", shape_key, view, hidden), shape, lambda: tuple(map(tuple, project(shape, view, hidden))))
    return list(vis), list(hid)


def cylinders_key(shape_key: str | None, shape) -> list[dict]:
    """`cylinders`, kept by shape key; a fresh copy each call, since the sheet writes into them."""
    if not shape_key:
        return cylinders(shape)
    return copy.deepcopy(_memo(("cylinders", shape_key), shape, lambda: cylinders(shape)))


TANGENT = "thin"  # draw.tangent: smooth edges (fillet to face) drawn thin (ISO 128), "none" or "full"


def _mid(x) -> tuple:
    if x[0] == "line":
        return ((x[1] + x[3]) / 2, (x[2] + x[4]) / 2)
    if x[0] == "arc":
        a = math.radians((x[4] + x[5]) / 2)
        return (x[1] + x[3] * math.cos(a), x[2] + x[3] * math.sin(a))
    return x[1][len(x[1]) // 2]


def _seg_d(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _samples(e, tol: float) -> int:
    """Points along edge `e` so its chords stray from it by under tol / 2: two for a line; for a
    circle the sagitta bound r (1 - cos(step / 2)) <= tol / 2; else a fixed 256."""
    from build123d import GeomType
    if e.geom_type == GeomType.LINE:
        return 2
    if e.geom_type == GeomType.CIRCLE:
        step = 2 * math.acos(max(-1.0, 1 - tol / (2 * e.radius)))
        return min(1024, max(8, math.ceil(e.length / e.radius / step) + 1))
    return 256


def tangent_split(shape, view: str, ents: list, deg: float = 1.0) -> tuple[list, list]:
    """(hard, tangent) visible entities: an edge is tangent when the two faces meeting at it share a
    normal along it within `deg`, unless those faces are seen edge-on all along it (then the edge is
    their outline). A curved edge seen edge-on at a few points (a fillet's rim seen from the side) is
    tangent."""
    eye = _unit(VIEWS[view][0])
    c = math.cos(math.radians(deg))
    owners: dict = {}  # each edge once, with its faces: one pass, not every edge against every face
    for f in shape.faces():
        for q in f.edges():
            owners.setdefault(q, []).append(f)
    bb = shape.bounding_box()
    tol = 1e-4 * bb.diagonal + 1e-6
    paths = []
    for e, fs in owners.items():
        if len(fs) != 2:
            continue
        side, smooth = 0, True
        for t in (0.1, 0.3, 0.5, 0.7, 0.9):
            p = e.position_at(t)
            n0, n1 = (tuple(f.normal_at(p)) for f in fs)
            if sum(a * b for a, b in zip(n0, n1)) < c:
                smooth = False
                break
            side += abs(sum(a * b for a, b in zip(n0, eye))) < 1e-3
        if smooth and side < 5:
            n = _samples(e, tol)
            pp = [to_view(view, tuple(e.position_at(i / (n - 1)))) for i in range(n)]
            xs, ys = [p[0] for p in pp], [p[1] for p in pp]
            paths.append((min(xs) - tol, min(ys) - tol, max(xs) + tol, max(ys) + tol, pp))
    if not paths:
        return ents, []
    hard, tan = [], []
    for x in ents:
        m = _mid(x)
        on = any(x0 <= m[0] <= x1 and y0 <= m[1] <= y1 and min(_seg_d(m, a, b) for a, b in zip(pp, pp[1:])) < tol
                 for x0, y0, x1, y1, pp in paths)
        (tan if on else hard).append(x)
    return hard, tan


def edge_entities(e) -> list:
    """One projected edge as ("line", x1, y1, x2, y2), ("arc", cx, cy, r, a0, a1) or ("poly", pts)."""
    from build123d import GeomType
    gt = e.geom_type
    if gt == GeomType.LINE:
        a, b = e.start_point(), e.end_point()
        return [("line", a.X, a.Y, b.X, b.Y)]
    if gt == GeomType.CIRCLE:
        c, r = e.arc_center, e.radius
        if e.is_closed:
            return [("arc", c.X, c.Y, r, 0.0, 360.0)]
        ang = [math.degrees(math.atan2(p.Y - c.Y, p.X - c.X)) % 360
               for p in (e.start_point(), e.position_at(0.5), e.end_point())]
        sweep = (ang[2] - ang[0]) % 360
        if (ang[1] - ang[0]) % 360 <= sweep:
            return [("arc", c.X, c.Y, r, ang[0], ang[0] + sweep)]
        return [("arc", c.X, c.Y, r, ang[2], ang[2] + (360 - sweep))]
    n = max(32, min(192, int(e.length / 0.25)))  # smooth at 5:1 too: an ellipse of a small hole
    pts = [e.position_at(i / (n - 1)) for i in range(n)]
    return [("poly", [(p.X, p.Y) for p in pts])]


def cylinders(shape) -> list[dict]:
    """Round features along a world axis: holes (concave) and bosses (convex), merged per axis.

    Each: axis (0, 1, 2), at (the axis point, 3D, with the axis coordinate 0), r, t0, t1 (extent
    along the axis), hole, full (the faces close the circle), open (a hole's ends at t0 and t1 open
    onto air), through (open at both ends).
    """
    from build123d import GeomType
    from OCP.BRepTools import BRepTools
    groups: dict = {}
    for f in shape.faces():
        if f.geom_type != GeomType.CYLINDER:
            continue
        ax = f.axis_of_rotation
        d = (ax.direction.X, ax.direction.Y, ax.direction.Z)
        i = max(range(3), key=lambda k: abs(d[k]))
        if abs(d[i]) < 0.9999:
            continue  # ponytail: oblique axes get no callout; add when a design needs them
        r = f.radius
        q = f.position_at(0.5, 0.5)
        o = (ax.position.X, ax.position.Y, ax.position.Z)
        qv = (q.X, q.Y, q.Z)
        radial = [qv[k] - o[k] for k in range(3)]
        radial[i] = 0.0
        n = f.normal_at(q)
        hole = (n.X * radial[0] + n.Y * radial[1] + n.Z * radial[2]) < 0
        bb = f.bounding_box()
        t0, t1 = (bb.min.X, bb.min.Y, bb.min.Z)[i], (bb.max.X, bb.max.Y, bb.max.Z)[i]
        at = [round(o[k], 3) for k in range(3)]
        at[i] = 0.0
        key = (i, tuple(at), round(r, 3), hole)
        g = groups.setdefault(key, {"axis": i, "at": tuple(at), "r": r, "hole": hole, "t0": t0, "t1": t1, "span": 0.0})
        g["t0"], g["t1"] = min(g["t0"], t0), max(g["t1"], t1)
        u0, u1, _, _ = BRepTools.UVBounds_s(f.wrapped)  # u is the angle round the axis: a sloped
        g["span"] += u1 - u0  # entry face trims the height, never the angle
    points = _drill_points(shape)
    out = []
    for g in groups.values():
        g["full"] = g["span"] > 2 * math.pi * 0.98
        g["open"] = (False, False)
        if g["hole"]:
            g["open"] = tuple(_open(shape, g, t) and not _pointed(g, t, points) for t in (g["t0"] - 0.05, g["t1"] + 0.05))
        g["through"] = all(g["open"])
        out.append(g)
    return out


def _drill_points(shape) -> list:
    """Cones along a world axis: (axis, at, lo, hi, radius at lo, radius at hi), a point being 0."""
    from build123d import GeomType
    out = []
    for f in shape.faces():
        if f.geom_type != GeomType.CONE:
            continue
        ax = f.axis_of_rotation
        d = (ax.direction.X, ax.direction.Y, ax.direction.Z)
        i = max(range(3), key=lambda k: abs(d[k]))
        if abs(d[i]) < 0.9999:
            continue
        at = [round(c, 3) for c in (ax.position.X, ax.position.Y, ax.position.Z)]
        at[i] = 0.0
        bb = f.bounding_box()
        lo, hi = (bb.min.X, bb.min.Y, bb.min.Z)[i], (bb.max.X, bb.max.Y, bb.max.Z)[i]
        rings = {round(tuple(e.arc_center)[i], 3): e.radius for e in f.edges() if e.geom_type == GeomType.CIRCLE}
        out.append((i, tuple(at), lo, hi, rings.get(round(lo, 3), 0.0), rings.get(round(hi, 3), 0.0)))
    return out


def _pointed(g, t, points) -> bool:
    """True when a cone narrows away from the hole's end at `t`: a drill point closes it."""
    end = g["t1"] if t > g["t1"] else g["t0"]
    for i, at, lo, hi, r_lo, r_hi in points:
        if i != g["axis"] or at != g["at"]:
            continue
        if t > g["t1"] and abs(lo - end) < 1e-3 and abs(r_lo - g["r"]) < 1e-2 and r_hi < r_lo - 1e-3:
            return True
        if t < g["t0"] and abs(hi - end) < 1e-3 and abs(r_hi - g["r"]) < 1e-2 and r_lo < r_hi - 1e-3:
            return True
    return False


def _open(shape, g, t) -> bool:
    """True when the hole's end at `t` opens onto air: the axis and a ring at 0.9 r just beyond it
    are all outside the material. The ring finds a floor a smaller hole was cut into."""
    i = g["axis"]
    j, k = [a for a in range(3) if a != i]
    pts = [(0.0, 0.0)] + [(0.9 * g["r"] * c, 0.9 * g["r"] * s) for c, s in ((1, 0), (0, 1), (-1, 0), (0, -1))]
    for dj, dk in pts:
        p = list(g["at"])
        p[i], p[j], p[k] = t, p[j] + dj, p[k] + dk
        if _inside(shape, tuple(p)):
            return False
    return True


def _inside(shape, p) -> bool:
    try:
        return bool(shape.is_inside(p))
    except Exception:  # ponytail: shapes without a solid answer as open; holes then read THRU
        return False
