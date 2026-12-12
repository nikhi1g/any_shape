"""Full section A-A: the part cut on its XZ mid-plane and seen from the front, cut faces hatched."""
from __future__ import annotations

import math


def cut(shape, y: float):
    """(the half beyond the plane y, the cut faces as lists of segments in front-view (x, z))."""
    from build123d import Box, GeomType, Pos

    bb = shape.bounding_box()
    depth = bb.max.Y - y + 1.0
    keep = Pos((bb.min.X + bb.max.X) / 2, y + depth / 2, (bb.min.Z + bb.max.Z) / 2) * Box(
        bb.max.X - bb.min.X + 2.0, depth, bb.max.Z - bb.min.Z + 2.0)
    half = shape & keep
    faces = []
    for f in half.faces():
        if f.geom_type != GeomType.PLANE:
            continue
        c = f.center()
        n = f.normal_at(c)
        if abs(abs(n.Y) - 1.0) > 1e-6 or abs(c.Y - y) > 1e-6:
            continue
        segs = []
        for e in f.edges():
            k = 2 if e.geom_type == GeomType.LINE else max(8, int(e.length / 0.5))
            pts = [e.position_at(i / (k - 1)) for i in range(k)]
            segs += [((a.X, a.Z), (b.X, b.Z)) for a, b in zip(pts, pts[1:])]
        faces.append(segs)
    return half, faces


def hatch(segs: list, spacing: float, angle: float = 45.0) -> list:
    """Hatch lines filling the region bounded by `segs` (even-odd, so holes stay clear)."""
    a = math.radians(angle)
    c, s = math.cos(a), math.sin(a)
    rot = [((x1 * c + y1 * s, -x1 * s + y1 * c), (x2 * c + y2 * s, -x2 * s + y2 * c)) for (x1, y1), (x2, y2) in segs]
    if not rot:
        return []
    vs = [v for p, q in rot for v in (p[1], q[1])]
    out = []
    for k in range(math.ceil(min(vs) / spacing), math.floor(max(vs) / spacing) + 1):
        v = k * spacing
        us = sorted(p[0] + (v - p[1]) * (q[0] - p[0]) / (q[1] - p[1])
                    for p, q in rot if (p[1] <= v < q[1]) or (q[1] <= v < p[1]))
        for u0, u1 in zip(us[0::2], us[1::2]):
            out.append(((u0 * c - v * s, u0 * s + v * c), (u1 * c - v * s, u1 * s + v * c)))
    return out
