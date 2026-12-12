"""Geometry the checks share: world boxes, pair search, exact overlap and distance, bounded caches.

Pairs are judged in the first part's own frame, so the result depends only on the two shapes and
their relative placement: the 399 identical link pairs of a 400 joint arm cost one boolean. The
memo lives for one check pass (shape keys are only unique within one design), so it needs no bound.
"""
from __future__ import annotations

import re
from ..model import IDENTITY

_WORDS = {
    "fastener": re.compile(r"screw|bolt|nut\b|nut_|washer|insert|rivet|dowel|standoff|fastener|"
                           r"\bpin\b|_pin|pin_|\bm\d+(x\d+)?\b|shcs|bhcs|fhcs|set_?screw|threaded_rod|stud"),
    "bearing": re.compile(r"bearing|bushing|\bbush\b|608|625|688|6\d\d\dz|lm\d+uu|igus"),
    "actuator": re.compile(r"motor|servo|stepper|actuator|nema|solenoid|gearmotor|linear_act|esc\b|"
                           r"winch|pump|muscle|dynamixel|xl430|mg996|sg90"),
}


def text(node) -> str:
    return " ".join(str(x) for x in (node.key or "", node.definition, node.name,
                                       node.meta.get("type", ""), node.meta.get("pn", ""))).lower()


def is_a(node, what: str) -> bool:
    """Whether a node is a fastener, bearing or actuator: `meta[what]` when given, else by its name."""
    flag = node.meta.get(what)
    if flag is not None:
        return bool(flag)
    return bool(_WORDS[what].search(text(node)))


def solids(design, kinds=("made", "bought", "reference")) -> list:
    return [n for n in design.leaves(kinds) if n.shape_key is not None]


def world_box(design, node) -> tuple | None:
    """(x0, y0, z0, x1, y1, z1) of a leaf in the design frame: `props.bbox`, else measured here."""
    bb = node.props.get("bbox") if node.props else None
    if bb and len(bb) == 6:
        return tuple(float(v) for v in bb)
    try:
        b = design.world_shape(node).bounding_box()
    except Exception:
        return None
    return (b.min.X, b.min.Y, b.min.Z, b.max.X, b.max.Y, b.max.Z)


def box_gap(a: tuple, b: tuple) -> float:
    """Distance between two boxes; negative is the smallest penetration depth."""
    sep = [max(b[i] - a[i + 3], a[i] - b[i + 3]) for i in range(3)]
    out = [s for s in sep if s > 0]
    return sum(s * s for s in out) ** 0.5 if out else max(sep)


def pairs(boxes: list, margin: float = 0.0) -> list:
    """Index pairs (i, j) whose boxes, grown by `margin`, overlap. Sweep and prune along the longest axis."""
    if not boxes:
        return []
    span = [max(b[i + 3] for b in boxes) - min(b[i] for b in boxes) for i in range(3)]
    ax = span.index(max(span))
    order = sorted(range(len(boxes)), key=lambda k: boxes[k][ax])
    out, active = [], []
    for k in order:
        lo = boxes[k][ax] - margin
        active = [a for a in active if boxes[a][ax + 3] + margin > lo]
        bk = boxes[k]
        for a in active:
            ba = boxes[a]
            if all(ba[i] - margin < bk[i + 3] + margin and bk[i] - margin < ba[i + 3] + margin for i in range(3)):
                out.append((a, k) if a < k else (k, a))
        active.append(k)
    return out


def _rel(a, b) -> list:
    from ..core.frames import inverse, mul
    return mul(inverse(a.world or IDENTITY), b.world or IDENTITY)


def _memo(design, a, b, memo: dict, compute):
    """`compute(shape_a, shape_b)` with b placed in a's frame, once per (shapes, relative placement)."""
    rel = _rel(a, b)
    key = (compute.__name__, a.shape_key, b.shape_key, tuple(round(v, 6) for v in rel))
    if key not in memo:
        from ..core.frames import to_location
        memo[key] = compute(design.shape(a).wrapped, design.shape(b).moved(to_location(rel)).wrapped)
    return memo[key]


def _common(sa, sb) -> tuple:
    """(volume, area, box of the common solid in a's frame or None, its thinnest side in mm) of
    two shapes."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    common = BRepAlgoAPI_Common(sa, sb).Shape()
    v, s = GProp_GProps(), GProp_GProps()
    BRepGProp.VolumeProperties_s(common, v)
    BRepGProp.SurfaceProperties_s(common, s)
    box, thin = None, 0.0
    if abs(v.Mass()) > 0:
        from OCP.Bnd import Bnd_Box, Bnd_OBB
        from OCP.BRepBndLib import BRepBndLib
        bb = Bnd_Box()
        BRepBndLib.AddOptimal_s(common, bb, False, False)
        if not bb.IsVoid():
            p, q = bb.CornerMin(), bb.CornerMax()
            box = (p.X(), p.Y(), p.Z(), q.X(), q.Y(), q.Z())
        # the overlap's thinnest side: least of its extent in a's frame, in b's frame and its
        # oriented box (which can tie on a wedge and turn the wrong way)
        sides = [min(box[i + 3] - box[i] for i in range(3))] if box else []
        ob = Bnd_OBB()
        BRepBndLib.AddOBB_s(common, ob, False, True, False)
        if not ob.IsVoid():
            sides.append(2 * min(ob.XHSize(), ob.YHSize(), ob.ZHSize()))
        from OCP.TopLoc import TopLoc_Location
        back = common.Moved(TopLoc_Location(sb.Location().Transformation().Inverted()))
        bb = Bnd_Box()
        BRepBndLib.AddOptimal_s(back, bb, False, False)
        if not bb.IsVoid():
            p, q = bb.CornerMin(), bb.CornerMax()
            sides.append(min(q.X() - p.X(), q.Y() - p.Y(), q.Z() - p.Z()))
        thin = min(sides) if sides else 0.0
    return abs(v.Mass()), abs(s.Mass()), box, thin


def _dist(sa, sb) -> float:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    d = BRepExtrema_DistShapeShape(sa, sb)
    return float(d.Value()) if d.IsDone() else float("nan")


def common(shape_a, shape_b) -> tuple[float, float]:
    """(volume mm3, area mm2) of what two placed shapes (build123d or OCC) have in common."""
    return _common(getattr(shape_a, "wrapped", shape_a), getattr(shape_b, "wrapped", shape_b))[:2]


def overlap(design, a, b, memo: dict) -> tuple[float, float]:
    """(volume mm3, area mm2) of the common solid of two leaves: exact, an OCC boolean."""
    return _memo(design, a, b, memo, _common)[:2]


def common_box(design, a, b, memo: dict) -> tuple | None:
    """The box of two leaves' common solid in the design frame (corners of a's-frame box moved)."""
    box = _memo(design, a, b, memo, _common)[2]
    if not box:
        return None
    from ..core.frames import apply
    pts = [apply(a.world or IDENTITY, (x, y, z)) for x in (box[0], box[3]) for y in (box[1], box[4])
           for z in (box[2], box[5])]
    return tuple(min(p[i] for p in pts) for i in range(3)) + tuple(max(p[i] for p in pts) for i in range(3))


def depth(design, a, b, memo: dict) -> float:
    """How deep two leaves overlap, mm: their common solid's thinnest side, in either one's frame."""
    return _memo(design, a, b, memo, _common)[3]


def distance(design, a, b, memo: dict) -> float:
    """Smallest distance between two leaves in mm, 0 when they touch or overlap."""
    return _memo(design, a, b, memo, _dist)
