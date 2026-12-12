"""Feature recognition: what a solid is made of, read from its B-rep faces alone, so an imported
STEP or STL part (no ops, no code) has holes, faces and stock a drawing, a check or an agent can use.

    recognize(shape) -> dict      {"holes", "planes", "prism", "sheet"}: plain JSON values
    holes(shape) -> list          through and blind round holes, with counterbores and countersinks
    planes(shape) -> list         planar outer faces (the solid lies wholly behind each), normals out
    prism(shape) -> dict          the stock box, how full it is, and the axis it is extruded along
    sheet(shape) -> dict | None   a constant-thickness body: thickness, mid-surface area, bends
    annotate(shape, rows)         marks the drawing's hole rows (draw.views.cylinders) with the
                                  countersinks and drilled sides found here, for parts with no hole ops
    table_rows(shape)             those rows made from the holes found here, for a mesh (no round faces)

A hole is a chain of concave coaxial round faces that touch end to end. Its narrowest full
cylinder is the drill; a wider cylinder between the drill and the open end is a counterbore, a cone
widening to the open end a countersink, a cone closing the far end a drill point. Both ends open:
through; one: blind, entered from it; none: an inner void, not a hole. `axis` points from the
entry into the material, `at` is the axis point at the entry, `depth` the drill's full-diameter
length, `length` from the entry to the drill's far end.

An STL import is all triangles: its bores are rings of facets fitted to circles, its countersinks
and drill points cones of facets fitted on a bore's axis, its planes the coplanar facets together.

Positions and directions are in the shape's own frame, in mm and degrees. Every number is computed
from the B-rep (kind "computed"; a mesh's within its round-off); `faces` are indices as
`core.mesh.faces` and `measure --face N` count them.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

KIND = "computed"
_LIN = 1e-3  # mm: ends that touch, radii that match
_DIR = 1e-6  # 1 - |cos| below which two directions are parallel
_FULL = 2 * math.pi * 0.98  # a round face closing the circle


def recognize(shape: Any) -> dict:
    """Every feature this module finds; each list empty and `sheet` None when there is none."""
    faces = _faces(shape)
    return {"holes": _holes(shape, faces), "planes": _planes(shape, faces), "prism": _prism(shape, faces),
            "sheet": _sheet(shape, faces), "kind": KIND}


def holes(shape: Any) -> list:
    return _holes(shape, _faces(shape))


def planes(shape: Any) -> list:
    return _planes(shape, _faces(shape))


def prism(shape: Any) -> dict:
    return _prism(shape, _faces(shape))


def sheet(shape: Any) -> dict | None:
    return _sheet(shape, _faces(shape))


# -- faces --------------------------------------------------------------------------------------------
def _w(shape: Any) -> Any:
    return getattr(shape, "wrapped", shape)


def _v(p: Any) -> np.ndarray:
    return np.array([p.X(), p.Y(), p.Z()], dtype=float)


def _faces(shape: Any) -> list:
    """One record per face: kind, area, centre; planes their outward normal and offset; round faces
    their axis line, radius, concavity, angle swept and extent along the axis."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_REVERSED
    from .mesh import faces as indexed
    out = []
    for i, f in enumerate(indexed(shape)):
        s = BRepAdaptor_Surface(f)
        t = s.GetType()
        g = GProp_GProps()
        BRepGProp.SurfaceProperties_s(f, g)
        rec: dict = {"face": i, "kind": "other", "area": abs(g.Mass()), "centre": _v(g.CentreOfMass())}
        flip = f.Orientation() == TopAbs_REVERSED
        if t == GeomAbs_Plane:
            ax = s.Plane().Position()
            n = _v(ax.Direction()) * (1 if ax.Direct() else -1) * (-1 if flip else 1)
            rec.update(kind="plane", normal=n, offset=float(n @ rec["centre"]))
        elif t in (GeomAbs_Cylinder, GeomAbs_Cone):
            cone = t == GeomAbs_Cone
            geo = s.Cone() if cone else s.Cylinder()
            pos = geo.Position()
            loc, d = _v(pos.Location()), _v(pos.Direction())
            u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
            if cone:  # P(u, v) = loc + (R + v sin a) radial + v cos a dir
                a, R = geo.SemiAngle(), geo.RefRadius()
                ends = [(v * math.cos(a), R + v * math.sin(a)) for v in (v0, v1)]
            else:
                ends = [(v0, geo.Radius()), (v1, geo.Radius())]
            line_d, p0 = _line(loc, d)
            sign = float(np.sign(d @ line_d))
            base = float((loc - p0) @ line_d)
            ends = sorted((base + sign * tt, r) for tt, r in ends)
            rec.update(kind="cone" if cone else "cylinder", dir=line_d, p0=p0, t0=ends[0][0], t1=ends[1][0],
                       r0=ends[0][1], r1=ends[1][1], span=u1 - u0, hole=pos.Direct() == flip)
            if cone:
                rec["half_angle"] = math.degrees(abs(a))
        out.append(rec)
    return out


def _line(loc: np.ndarray, d: np.ndarray) -> tuple:
    """An axis line as (unit direction with its first non-zero component positive, the line's point
    nearest the origin): the same line read from any face gives the same pair."""
    d = d / np.linalg.norm(d)
    for c in d:
        if abs(c) > 1e-9:
            if c < 0:
                d = -d
            break
    return d, loc - d * float(loc @ d)


def _coaxial(a: dict, b: dict) -> bool:
    if 1 - abs(float(a["dir"] @ b["dir"])) > _DIR:
        return False
    off = b["p0"] - a["p0"]
    return float(np.linalg.norm(off - a["dir"] * float(off @ a["dir"]))) < _LIN


# -- holes --------------------------------------------------------------------------------------------
def _holes(shape: Any, faces: list) -> list:
    axes: list = []  # [first face, [segments]]
    rounds = [f for f in faces if f["kind"] in ("cylinder", "cone") and f["hole"]] or _facet_rounds(shape, faces)
    for f in rounds:
        for ax in axes:
            if _coaxial(ax[0], f):
                ax[1].append(f)
                break
        else:
            axes.append([f, [f]])
    found = []
    inside = _inside(shape) if axes else None
    for first, segs in axes:
        for chain in _chains(_merged(segs)):
            h = _hole(inside, first, chain)
            if h:
                found.append(h)
    found.sort(key=lambda h: (-h["diameter"], h["at"]))
    return found


def _merged(segs: list) -> list:
    """The faces of one axis as segments: two halves of one ring summed round the axis, a bore cut
    in two lengths joined along it."""
    out: list = []
    for f in sorted(segs, key=lambda f: (f["t0"], f["t1"])):
        for s in out:
            if s["kind"] != f["kind"] or abs(s["r0"] - f["r0"]) >= _LIN or abs(s["r1"] - f["r1"]) >= _LIN:
                continue
            if abs(s["t0"] - f["t0"]) < _LIN and abs(s["t1"] - f["t1"]) < _LIN:  # two halves of one ring
                s["span"] += f["span"]
            elif s["kind"] == "cylinder" and f["t0"] <= s["t1"] + _LIN:  # one bore cut in two lengths
                s["t1"], s["span"] = max(s["t1"], f["t1"]), max(s["span"], f["span"])
            else:
                continue
            s["faces"].extend(f.get("faces") or [f["face"]])
            break
        else:
            out.append({k: f[k] for k in ("kind", "t0", "t1", "r0", "r1", "span", "half_angle", "mesh") if k in f}
                       | {"faces": list(f.get("faces") or [f["face"]])})
    return out


def _chains(segs: list) -> list:
    """Segments that touch end to end, in order along the axis."""
    chains: list = []
    for s in sorted(segs, key=lambda s: s["t0"]):
        if chains and s["t0"] <= max(x["t1"] for x in chains[-1]) + _LIN:
            chains[-1].append(s)
        else:
            chains.append([s])
    return chains


def _hole(inside: Any, ax: dict, chain: list) -> dict | None:
    drills = [s for s in chain if s["kind"] == "cylinder" and s["span"] >= _FULL]
    if not drills:
        return None  # a part-round face: a slot end or a fillet, not a hole
    main = min(drills, key=lambda s: (s["r0"], s["t0"]))
    lo, hi = chain[0], max(chain, key=lambda s: s["t1"])
    d, p0 = ax["dir"], ax["p0"]
    eps = 0.05
    open_lo = lo["r0"] > _LIN and _open(inside, p0, d, lo["t0"] - eps, lo["r0"])
    open_hi = hi["r1"] > _LIN and _open(inside, p0, d, hi["t1"] + eps, hi["r1"])
    # a mesh's drill point is facets, not a cone: material on the axis within r beyond an end closes it
    shut = lambda t, sign, r: any(inside(p0 + d * (t + sign * r * k / 4)) for k in (1, 2, 3, 4))  # noqa: E731
    pointed = False
    if open_lo and lo.get("mesh") and shut(lo["t0"], -1, lo["r0"]):
        open_lo, pointed = False, True
    if open_hi and hi.get("mesh") and shut(hi["t1"], 1, hi["r1"]):
        open_hi, pointed = False, True
    if not (open_lo or open_hi):
        return None  # closed at both ends: a void inside the material
    below = [s for s in chain if s["t1"] <= main["t0"] + _LIN and s is not main]
    above = [s for s in chain if s["t0"] >= main["t1"] - _LIN and s is not main]
    wider = lambda side: any(s["r0"] > main["r0"] + _LIN or s["r1"] > main["r0"] + _LIN for s in side)  # noqa: E731
    if open_lo and open_hi:
        enter_hi = wider(above) or not wider(below)
    else:
        enter_hi = open_hi
    head, tail = (above, below) if enter_hi else (below, above)
    head.sort(key=lambda s: s["t0"], reverse=not enter_hi)  # from the drill out to the entry
    tail.sort(key=lambda s: s["t0"], reverse=enter_hi)  # from the drill on to the far end
    entry_t = hi["t1"] if enter_hi else lo["t0"]
    far_t = main["t0"] if enter_hi else main["t1"]
    out: dict = {
        "kind": "through" if open_lo and open_hi else "blind",
        "diameter": 2 * main["r0"], "depth": main["t1"] - main["t0"], "length": abs(entry_t - far_t),
        "axis": [float(x) + 0.0 for x in (-d if enter_hi else d)],
        "at": [float(x) + 0.0 for x in p0 + d * entry_t],
    }
    for s in head:
        r_in, r_out = (s["r0"], s["r1"]) if enter_hi else (s["r1"], s["r0"])  # near the drill, near the entry
        if s["kind"] == "cylinder" and s["r0"] > main["r0"] + _LIN and "cbore" not in out and "csk" not in out:
            out["cbore"] = {"diameter": 2 * s["r0"], "depth": s["t1"] - s["t0"]}
        elif s["kind"] == "cone" and r_out > r_in + _LIN and "csk" not in out:
            out["csk"] = {"diameter": 2 * r_out, "angle": 2 * s["half_angle"]}
    if out["kind"] == "blind":
        point = next((s for s in tail if s["kind"] == "cone"), None)
        if point and min(point["r0"], point["r1"]) < _LIN:
            out["bottom"], out["point_angle"] = "point", 2 * point["half_angle"]
        else:
            out["bottom"] = "flat"
        if pointed:
            out["bottom"] = "point"  # a mesh's: its facets are not fitted, so no angle
    out["faces"] = sorted(i for s in chain for i in s["faces"])
    return out


def _facet_rounds(shape: Any, faces: list) -> list:
    """Bores of a triangle mesh (an STL import): rings of eight or more facet planes parallel to an
    axis, connected edge to edge, whose corners lie on one circle and whose normals face its centre.
    Each ring stands in for a concave cylinder face, so a mesh's holes chain as a B-rep's do. The
    radius is the circle through the corners, as the exporter put them on the true bore.

    Cones of sloped facets at a bore's ends (`_cones`) are its countersink or drill point."""
    flats = [f for f in faces if f["kind"] == "plane"]
    if len(flats) < 8 or len(flats) != len(faces):
        return []
    corners = _corners(shape)
    if any(len(corners[f["face"]]) != 3 for f in flats):
        return []  # planar faces that are not triangles: a B-rep, whose round faces would be exact
    dirs: list = []
    for d in [np.eye(3)[i] for i in range(3)] + [f["normal"] for f in flats]:
        if all(1 - abs(float(d @ e)) > _DIR for e in dirs):
            dirs.append(d / np.linalg.norm(d))
        if len(dirs) > 12:
            break  # ponytail: axes beyond the world's and the first planes' are not searched
    out = []
    for d in dirs:
        wall = [f for f in flats if abs(float(f["normal"] @ d)) < 1e-3]
        parent = {f["face"]: f["face"] for f in wall}

        def root(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        edges: dict = {}
        for f in wall:
            vs = [tuple(np.round(v, 4)) for v in corners[f["face"]]]
            for a, b in ((0, 1), (1, 2), (2, 0)):
                edges.setdefault(frozenset((vs[a], vs[b])), []).append(f["face"])
        for fs in edges.values():
            for j in fs[1:]:
                parent[root(j)] = root(fs[0])
        rings: dict = {}
        for f in wall:
            rings.setdefault(root(f["face"]), []).append(f)
        e1 = np.cross(d, [1.0, 0, 0] if abs(d[0]) < 0.9 else [0, 1.0, 0])
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(d, e1)
        for ring in rings.values():
            r = _ring(ring, corners, d, e1, e2)
            if r:
                out.append(r)
    used = {i for r in out for i in r["faces"]}
    rest = [f for f in flats if f["face"] not in used]
    return out + [c for b in out for c in _cones(b, rest, corners)]


def _cones(bore: dict, flats: list, corners: list) -> list:
    """Cones of facets at either end of a mesh bore, on its axis: a countersink or a drill point.
    Facets sloped to the axis, within three radii of it and one diameter of the bore's end,
    facing the axis, all round it, with their corners on one straight line of radius against height."""
    if not flats:
        return []
    d, p0, r = bore["dir"], bore["p0"], bore["r0"]
    N = np.array([f["normal"] for f in flats])
    P = np.array([corners[f["face"]] for f in flats]) - p0  # facets x 3 corners x xyz
    C = np.array([f["centre"] for f in flats]) - p0
    t = P @ d
    rho = np.linalg.norm(P - t[..., None] * d, axis=2)
    rc = C - np.outer(C @ d, d)
    slope = np.abs(N @ d)
    tc = t.mean(axis=1)
    ok = (slope > 0.02) & (slope < 0.98) & (rho.max(axis=1) <= 3 * r) & (np.einsum("ij,ij->i", rc, N) < 0)
    e1 = np.cross(d, [1.0, 0, 0] if abs(d[0]) < 0.9 else [0, 1.0, 0])
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(d, e1)
    out = []
    for end, side in ((bore["t1"], 1.0), (bore["t0"], -1.0)):
        m = ok & (side * (tc - end) > -1e-6) & (side * (tc - end) < 2 * r)
        if not m.any():
            continue
        az = np.sort(np.arctan2(rc[m] @ e2, rc[m] @ e1))
        if len(az) < 8 or np.diff(np.concatenate([az, az[:1] + 2 * math.pi])).max() > math.pi / 3:
            continue  # not all round the axis
        tt, rr = t[m].ravel(), rho[m].ravel()
        k, a = np.polyfit(tt, rr, 1)
        if np.abs(a + k * tt - rr).max() > 0.01 * r + 1e-3:
            continue  # corners off one cone
        lo, hi = float(tt.min()), float(tt.max())
        ids = sorted(f["face"] for f, x in zip(flats, m) if x)
        out.append({"kind": "cone", "dir": d, "p0": p0, "t0": lo, "t1": hi, "r0": max(0.0, float(a + k * lo)),
                    "r1": max(0.0, float(a + k * hi)), "half_angle": math.degrees(math.atan(abs(k))),
                    "span": 2 * math.pi, "hole": True, "mesh": True, "face": ids[0], "faces": ids})
    return out


def _ring(ring: list, corners: list, d: np.ndarray, e1: np.ndarray, e2: np.ndarray) -> dict | None:
    """A ring of facets as a concave cylinder record, or None when it is not round or not a hole."""
    normals = np.array([f["normal"] for f in ring])
    ang = np.sort(np.arctan2(normals @ e2, normals @ e1))
    if len(np.unique(np.round(ang, 4))) < 8:
        return None  # a square pocket or a few sides: not a bore
    gaps = np.diff(np.concatenate([ang, ang[:1] + 2 * math.pi]))
    if gaps.max() > math.pi / 3:
        return None  # an arc, not the whole round
    pts = np.unique(np.round(np.concatenate([corners[f["face"]] for f in ring]), 6), axis=0)
    x, y = pts @ e1, pts @ e2
    a, b, c = np.linalg.lstsq(np.column_stack([x, y, np.ones_like(x)]), -(x * x + y * y), rcond=None)[0]
    cx, cy = -a / 2, -b / 2
    r2 = cx * cx + cy * cy - c
    if r2 <= 0:
        return None
    r = math.sqrt(r2)
    if np.abs(np.hypot(x - cx, y - cy) - r).max() > 0.01 * r + 1e-3:
        return None  # corners off one circle
    cents = np.array([f["centre"] for f in ring])
    out_dir = np.column_stack([cents @ e1 - cx, cents @ e2 - cy])
    if (np.einsum("ij,ij->i", out_dir, np.column_stack([normals @ e1, normals @ e2])) >= 0).any():
        return None  # a facet faces away from the centre: a boss, not a hole
    line_d, p0 = _line(cx * e1 + cy * e2, d)
    t = pts @ line_d
    return {"kind": "cylinder", "dir": line_d, "p0": p0, "t0": float(t.min()), "t1": float(t.max()),
            "r0": r, "r1": r, "span": 2 * math.pi, "hole": True, "mesh": True, "face": min(f["face"] for f in ring),
            "faces": sorted(f["face"] for f in ring)}


def _corners(shape: Any) -> list:
    """The distinct corner points of each face, by face index."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from .mesh import faces as indexed
    out = []
    for f in indexed(shape):
        seen: dict = {}
        ex = TopExp_Explorer(f, TopAbs_VERTEX)
        while ex.More():
            p = _v(BRep_Tool.Pnt_s(TopoDS.Vertex(ex.Current())))
            seen.setdefault(tuple(np.round(p, 6)), p)
            ex.Next()
        out.append(np.array(list(seen.values())))
    return out


def _open(inside: Any, p0: np.ndarray, d: np.ndarray, t: float, r: float) -> bool:
    """True when the axis point at `t` and a ring at 0.9 r about it lie outside the material: the end
    opens onto air, not onto a floor or onto the narrower hole a counterbore was cut into."""
    e1 = np.cross(d, [1.0, 0, 0] if abs(d[0]) < 0.9 else [0, 1.0, 0])
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(d, e1)
    c = p0 + d * t
    pts = [c] + [c + 0.9 * r * (x * e1 + y * e2) for x, y in ((1, 0), (0, 1), (-1, 0), (0, -1))]
    return not any(inside(p) for p in pts)


def _inside(shape: Any):
    """A test of whether a point lies in the material: one classifier per solid, loaded once, so a
    mesh of thousands of facets is not reloaded for every point asked."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    found = []
    ex = TopExp_Explorer(_w(shape), TopAbs_SOLID)
    while ex.More():
        found.append(BRepClass3d_SolidClassifier(ex.Current()))
        ex.Next()

    def inside(p: np.ndarray) -> bool:
        q = gp_Pnt(*map(float, p))
        for c in found:
            c.Perform(q, 1e-7)
            if c.State() == TopAbs_IN:
                return True
        return False
    return inside


# -- planes and stock ---------------------------------------------------------------------------------
def _points(shape: Any) -> np.ndarray:
    """Vertices and points along every edge: enough to tell which side of a plane the solid lies on."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    pts = []
    ex = TopExp_Explorer(_w(shape), TopAbs_EDGE)
    while ex.More():
        c = BRepAdaptor_Curve(TopoDS.Edge(ex.Current()))
        a, b = c.FirstParameter(), c.LastParameter()
        k = 1 if c.GetType() == GeomAbs_Line else 8  # a line's ends say all; a curve can bulge between
        pts.extend(_v(c.Value(a + (b - a) * j / k)) for j in range(k + 1))
        ex.Next()
    return np.array(pts) if pts else np.zeros((0, 3))


def _planes(shape: Any, faces: list) -> list:
    """Outer planes, the coplanar faces of each as one (a side the kernel split, the triangles of an
    imported mesh): `face` the largest, `faces` all, `area` their sum, `centre` their centroid."""
    pts = _points(shape)
    if not len(pts):
        return []
    tol = 1e-6 * max(1.0, float(np.ptp(pts, axis=0).max()))
    try:  # only the hull's corners can stand proud of a plane: thousands of facets test a few points
        from scipy.spatial import ConvexHull
        pts = pts[ConvexHull(pts).vertices]
    except Exception:  # flat or degenerate point sets, or no scipy: every point, as before
        pass
    groups: dict = {}
    for f in faces:
        if f["kind"] == "plane":
            key = (*np.round(f["normal"], 5), round(f["offset"], 3))
            groups.setdefault(key, []).append(f)
    out = []
    for fs in groups.values():
        n, off = fs[0]["normal"], max(f["offset"] for f in fs)
        if float((pts @ n).max()) > off + tol:
            continue
        area = sum(f["area"] for f in fs)
        c = sum(f["centre"] * f["area"] for f in fs) / area if area > 0 else fs[0]["centre"]
        big = max(fs, key=lambda f: (f["area"], -f["face"]))
        out.append({"face": big["face"], "faces": sorted(f["face"] for f in fs),
                    "normal": [float(x) + 0.0 for x in np.round(n, 12)], "centre": [float(x) + 0.0 for x in c],
                    "area": area})
    out.sort(key=lambda p: (-p["area"], p["face"]))
    return out


def _prism(shape: Any, faces: list) -> dict:
    """The axis-aligned stock box, the share of it the part fills, and when every face is a cap at one
    of two levels or a wall parallel to one axis, that axis and the length along it (a part cut from
    a plate or a bar of that profile).

    ponytail: the box is axis-aligned; a part imported at an angle gets a loose box (trigger: the first
    tilted import; upgrade: frame it on its largest outer plane, or BRepBndLib.AddOBB)."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(_w(shape), box, False, False)
    if box.IsVoid():
        return {}
    mn, mx = _v(box.CornerMin()), _v(box.CornerMax())
    size = mx - mn
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(_w(shape), g)
    vol = abs(g.Mass())
    full = float(np.prod(size))
    out = {"min": [float(x) + 0.0 for x in mn], "max": [float(x) + 0.0 for x in mx], "size": [float(x) for x in size],
           "volume": vol, "fill": vol / full if full > 0 else None}
    best = None
    for i in range(3):
        d = np.eye(3)[i]
        caps, ok = 0.0, True
        for f in faces:
            if f["kind"] == "plane" and 1 - abs(float(f["normal"] @ d)) < _DIR:
                if min(abs(f["offset"] * np.sign(f["normal"][i]) - lv) for lv in (mn[i], mx[i])) > _LIN:
                    ok = False  # a floor between the two ends: a pocket or a blind hole
                    break
                caps += f["area"]
            elif f["kind"] == "plane" and abs(float(f["normal"] @ d)) < _DIR:
                continue
            elif f["kind"] == "cylinder" and 1 - abs(float(f["dir"] @ d)) < _DIR:
                continue
            else:
                ok = False
                break
        if ok and (best is None or caps > best[0]):
            best = (caps, i)
    if best:
        i = best[1]
        out["extruded"] = {"axis": [float(x) for x in np.eye(3)[i]], "length": float(size[i])}
    return out


# -- sheet --------------------------------------------------------------------------------------------
def _sheet(shape: Any, faces: list) -> dict | None:
    """A body of one thickness t: the faces that have a partner t away (an opposite parallel plane,
    or a coaxial round face t wider or narrower) hold twice its mid-surface area, and t times that
    area is its volume (exact for flats and bends alike). Thin: t at most a fifth of the box's middle
    side. The rim faces left over are its cut edges."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(_w(shape), g)
    vol = abs(g.Mass())
    if vol <= 0:
        return None
    flats = [f for f in faces if f["kind"] == "plane"]
    rounds = [f for f in faces if f["kind"] == "cylinder"]
    pairs: list = []  # (t, faces on one side, faces on the other)
    sides: dict = {}  # the coplanar faces of each plane, by its normal: a mesh pairs planes, not facets
    for f in flats:
        n = tuple(np.round(f["normal"], 5) + 0.0)
        sides.setdefault(n, {}).setdefault(round(f["offset"], 4), []).append(f["face"])
    for n, levels in sides.items():
        back = sides.get(tuple(-x + 0.0 for x in n), {})
        if n < tuple(-x + 0.0 for x in n):
            continue  # each opposite pair once
        for off, fa in levels.items():
            pairs.extend((off + o, fa, fb) for o, fb in back.items() if off + o > _LIN)
    for a in rounds:
        for b in rounds:
            if not a["hole"] and b["hole"] and _coaxial(a, b) and a["r0"] - b["r0"] > _LIN:
                pairs.append((a["r0"] - b["r0"], [a["face"]], [b["face"]]))
    if not pairs:
        return None
    box = _prism(shape, faces).get("size") or [0, 0, 0]
    middle = sorted(box)[1]
    area = {f["face"]: f["area"] for f in faces}
    for t in sorted({round(p[0], 6) for p in pairs}):
        if t > middle / 5:
            break
        cov = {i for p in pairs if abs(p[0] - t) < _LIN for side in p[1:] for i in side}
        mid = sum(area[i] for i in cov) / 2
        if abs(t * mid - vol) <= 0.02 * vol:
            bends = [{"inner_radius": b["r0"], "angle": math.degrees(b["span"]), "face": b["face"]}
                     for b in rounds if b["hole"] and b["face"] in cov and b["span"] < _FULL]  # a bore is no bend
            return {"thickness": t, "area": mid, "bends": bends, "rim_faces": sorted(set(area) - cov)}
    return None


# -- the drawing --------------------------------------------------------------------------------------
def annotate(shape: Any, rows: list) -> list:
    """Mark the hole rows of `draw.views.cylinders` (a drill each, along a world axis) with what this
    module found, so a part without hole ops still gets full callouts: `csk` (diameter, included
    angle) on a countersunk drill, and `into`, the unit vector the hole is drilled along, on a blind
    or headed one (a plain through hole has no side). Returns rows."""
    found = holes(shape)
    for g in rows:
        i = g["axis"]
        for h in found:
            if (abs(abs(h["axis"][i]) - 1) < _DIR and abs(h["diameter"] - 2 * g["r"]) < _LIN
                    and all(abs(h["at"][k] - g["at"][k]) < _LIN for k in range(3) if k != i)
                    and min(h["at"][i], h["at"][i] + h["axis"][i] * h["length"]) - _LIN <= g["t0"]
                    and g["t1"] <= max(h["at"][i], h["at"][i] + h["axis"][i] * h["length"]) + _LIN):
                if h.get("csk"):
                    g["csk"] = (h["csk"]["diameter"], h["csk"]["angle"])
                if h["kind"] == "blind" or h.get("csk") or h.get("cbore"):
                    g["into"] = tuple(h["axis"])
                break
    return rows


def table_rows(shape: Any) -> list:
    """The holes found here along a world axis, as `draw.views.cylinders` gives hole rows (with
    `cbore`, `csk` and `into` set as `annotate` and `draw.part.head_seats` would): the hole table of
    a part whose faces have no round ones to read, an STL import's."""
    out = []
    for h in holes(shape):
        i = max(range(3), key=lambda k: abs(h["axis"][k]))
        if abs(abs(h["axis"][i]) - 1) > _DIR:
            continue  # ponytail: as cylinders, an oblique hole has no view to be a circle in
        ends = [h["at"][i] + h["axis"][i] * (h["length"] - h["depth"]), h["at"][i] + h["axis"][i] * h["length"]]
        at = [round(c, 3) + 0.0 for c in h["at"]]
        at[i] = 0.0
        enter_hi = h["axis"][i] < 0
        g = {"axis": i, "at": tuple(at), "r": h["diameter"] / 2, "hole": True, "full": True,
             "t0": min(ends), "t1": max(ends), "span": 2 * math.pi, "through": h["kind"] == "through",
             "open": (True, True) if h["kind"] == "through" else (not enter_hi, enter_hi)}
        if h.get("cbore"):
            g["cbore"] = (h["cbore"]["diameter"], h["cbore"]["depth"])
        if h.get("csk"):
            g["csk"] = (h["csk"]["diameter"], h["csk"]["angle"])
        if h["kind"] == "blind" or h.get("csk") or h.get("cbore"):
            g["into"] = tuple(h["axis"])
        out.append(g)
    return out
