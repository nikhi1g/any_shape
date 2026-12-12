"""Plain geometry helpers for part functions: shapes to add or to cut.

A cutter has its top at Z=0 and goes down -Z, so `plate - Pos(x, y, top) * counterbore("M3", 6)`
cuts into a face at height `top`. Something to add sits on Z=0 and grows up +Z. Sizes come from
the tables in `parts` (ISO clearance, heads, inserts, bearings, NEMA, servos).

    from anyshape.lib.features import holes, grid, counterbore, safe_fillet
    plate = Box(60, 40, 6) - Pos(0, 0, 3) * holes(3.4, 6, grid(2, 2, 50, 30))
"""
from __future__ import annotations

import math

from .parts import BEARINGS, METRIC, NEMA, SERVOS, _box, _cyl

__all__ = ["bearing_seat", "clearance", "counterbore", "countersink", "enclosure", "grid", "frame", "heat_set_boss",
           "holes", "polar", "prop_guard", "rib", "safe_fillet", "servo_mount", "slot", "snap_hook", "standoff",
           "stepper_mount"]


def _union(shapes):
    from build123d import Part
    out = None
    for s in shapes:
        out = s if out is None else out + s
    return out if out is not None else Part()


def grid(nx: int, ny: int, dx: float, dy: float) -> list[tuple[float, float]]:
    """Points of an nx by ny grid centred on the origin."""
    return [((i - (nx - 1) / 2) * dx, (j - (ny - 1) / 2) * dy) for i in range(nx) for j in range(ny)]


def polar(n: int, r: float, start_deg: float = 0.0) -> list[tuple[float, float]]:
    """n points evenly on a circle of radius r."""
    return [(r * math.cos(math.radians(start_deg + 360.0 * i / n)), r * math.sin(math.radians(start_deg + 360.0 * i / n)))
            for i in range(n)]


def holes(d: float, depth: float, points, fit: str | float | None = None) -> object:
    """Cutter: round holes of diameter d and depth at each (x, y).

    `fit` an ISO 286 hole class ("H7") keeps the nominal d and checks the class; name it in
    `@part(holes={"10": "H7"})` too and the drawing prints Ø10 H7 with its limits. `fit` "press",
    "slide" or "loose" widens a printed hole by its allowance (`fits.PRINTED`, estimates); a number
    of mm widens it by that."""
    from .fits import hole_d
    d = hole_d(d, fit)
    return _union(_cyl(d, depth, (x, y, -depth)) for x, y in points)


def clearance(size: str) -> float:
    """ISO 273 medium clearance hole diameter for a metric size, as M3 -> 3.4."""
    return METRIC[size]["clear"]


def counterbore(size: str = "M3", depth: float = 10.0, head_depth: float | None = None) -> object:
    """Cutter: clearance hole with a counterbore deep enough to sink a socket head flush."""
    t = METRIC[size]
    hd = t["k"] + 0.3 if head_depth is None else head_depth
    return _cyl(t["clear"], depth, (0, 0, -depth)) + _cyl(t["dk"] + 0.6, hd, (0, 0, -hd))


def countersink(size: str = "M3", depth: float = 10.0) -> object:
    """Cutter: clearance hole with a 90 degree countersink for an ISO 10642 flat head."""
    from build123d import Align, Cone, Pos
    t = METRIC[size]
    dk = 2 * t["d"] + 0.4
    h = dk / 2 - t["clear"] / 2
    return _cyl(t["clear"], depth, (0, 0, -depth)) + Pos(0, 0, -h) * Cone(t["clear"] / 2, dk / 2, h, align=(Align.CENTER, Align.CENTER, Align.MIN))


def heat_set_boss(size: str = "M3", height: float = 8.0, wall: float = 2.0) -> tuple:
    """(boss to add, hole to cut) for a heat-set insert. The boss sits on Z=0; cut the hole at its top."""
    t = METRIC[size]
    od = t["iod"] + 2 * wall
    hole = _cyl(t["ihole"], t["il"] + 1.0, (0, 0, -(t["il"] + 1.0)))
    return _cyl(od, height), hole


def stepper_mount(frame: str = "17", depth: float = 6.0) -> object:
    """Cutter for a NEMA motor plate: pilot hole for the boss and four clearance holes."""
    t = NEMA[frame]
    bolt = 3.4 if t["hd"] <= 3.0 else 5.5
    return _cyl(t["pd"] + 0.5, depth, (0, 0, -depth)) + holes(bolt, depth, grid(2, 2, t["s"], t["s"]))


def servo_mount(size: str = "standard", depth: float = 6.0) -> object:
    """Cutter for a servo through a plate: the body opening and the two tab screw holes."""
    t = SERVOS[size]
    screw = 2.0 if size == "micro" else 4.2
    return _box(t["x"] + 0.6, t["y"] + 0.6, depth, (0, 0, -depth)) + holes(screw, depth, [(t["holes"] / 2, 0), (-t["holes"] / 2, 0)])


def bearing_seat(code: str = "608", fit: float | str = -0.05, through: float = 0.0) -> object:
    """Cutter for a bearing pocket: diameter D + fit (negative presses it in), depth B, and a
    through hole for the shaft side when `through` > 0 (its depth). `fit` may name a fit as `holes`
    takes it: "press" for a printed part, or an ISO 286 hole class such as "H7"."""
    from .fits import hole_d
    d, D, B = BEARINGS[code]
    cut = _cyl(hole_d(D, fit), B, (0, 0, -B))
    if through > 0:
        cut = cut + _cyl(d + (D - d) * 0.35, through, (0, 0, -B - through))
    return cut


def slot(length: float, width: float, depth: float) -> object:
    """Cutter: an obround slot along X, `length` end to end."""
    s = length - width
    return _box(s, width, depth, (0, 0, -depth)) + _cyl(width, depth, (s / 2, 0, -depth)) + _cyl(width, depth, (-s / 2, 0, -depth))


def rib(length: float, height: float, thickness: float = 2.0) -> object:
    """A stiffening rib along X: a right triangle standing on Z=0, tall end at X=0."""
    from build123d import Plane, Polygon, extrude
    tri = Plane.XZ * Polygon((0, 0), (length, 0), (0, height), align=None)
    return extrude(tri, thickness / 2, both=True)


def snap_hook(length: float = 12.0, thickness: float = 1.6, width: float = 6.0, catch: float = 1.0) -> object:
    """A cantilever snap hook standing on Z=0, the catch pointing +X at the top.
    Size it with `anyshape calc` before trusting it: the strain at the root must stay under the material's limit."""
    from build123d import Plane, Polygon, extrude
    beam = _box(thickness, width, length, (thickness / 2, 0, 0))
    lip = Plane.XZ * Polygon((thickness, length - 3 * catch), (thickness + catch, length - catch),
                             (thickness, length), align=None)
    return beam + extrude(lip, width / 2, both=True)


def standoff(size: str = "M3", height: float = 6.0, od: float | None = None) -> object:
    """A round standoff on Z=0 with a tap-drill hole through it."""
    t = METRIC[size]
    od = od or t["d"] * 2.2
    return _cyl(od, height) - _cyl(t["tap"], height)


def enclosure(x: float, y: float, z: float, wall: float = 2.0, lid: float = 2.0, lip: float = 2.0,
              gap: float = 0.2) -> tuple:
    """(box, lid): an open-top box on Z=0 of outside size x, y, z, and a lid with a locating lip.
    The lid sits on Z=0 top face down; turn it over (`Rot(180, 0, 0)`) and lift it by z to close."""
    body = _box(x, y, z) - _box(x - 2 * wall, y - 2 * wall, z - wall, (0, 0, wall))
    inner_x, inner_y = x - 2 * wall - 2 * gap, y - 2 * wall - 2 * gap
    top = _box(x, y, lid) + (_box(inner_x, inner_y, lip, (0, 0, lid)) - _box(inner_x - 2 * wall, inner_y - 2 * wall, lip, (0, 0, lid)))
    return body, top


def prop_guard(prop_d: float, top: float, mount=12.0, screw: str = "M2", gap: float = 4.0, wall: float = 1.0,
               band: float = 7.0, spokes: int = 4, rib_h: float = 3.0, t: float = 1.6, hub_d: float = 0.0,
               bore: float = 5.2, start_deg: float = 0.0) -> tuple:
    """Propeller guard (prop guard) that prints flat with no support: a hub, ribs and a hoop round the disc.

    A hub on Z=0, `spokes` ribs and a hoop of inside diameter prop_d + 2 x gap standing up to `top`
    (set it above the disc).

    The hub (thickness t, diameter hub_d, 0 for the screw circle plus two rims) takes the motor's
    square `mount` pattern (a side, or (x, y)) in `screw` clearance holes and a `bore` for the shaft's
    circlip. The ribs stand on edge (wall wide, `rib_h` tall at the hoop, twice that at the hub, where a
    cantilever's stiffness is) so they block little of the downwash. The hoop's top `band` mm is solid
    where the blade tips pass; below it, windows with upright sides and 45 degree roofs lighten it.
    Returns (shape, ports): `bottom` at Z=0, `top` at Z=t for the motor or its pad.
    ponytail: no strength check of the hoop or the ribs; size them with `anyshape calc` or `sim fea`.
    """
    from build123d import Box, Pos, Rot
    mx, my = (float(mount), float(mount)) if isinstance(mount, (int, float)) else (float(mount[0]), float(mount[1]))
    c = clearance(screw)
    hub_r = hub_d / 2 if hub_d > 0 else math.hypot(mx, my) / 2 + c / 2 + 2 * wall
    r_in = prop_d / 2 + gap
    r_out = r_in + wall
    if not (0 < t < top and r_in > hub_r + 2 and 0 < band <= top - t):
        raise ValueError(f"the hoop (inside r {r_in:g} mm, top {top:g} mm) must clear the hub (r {hub_r:g} mm, "
                         f"t {t:g} mm) and hold its band ({band:g} mm)")
    body = _cyl(2 * hub_r, t) - _cyl(bore, t)
    for x, y in grid(2, 2, mx, my):
        body -= _cyl(c, t, (x, y, 0))
    body += _cyl(2 * r_out, top) - _cyl(2 * r_in, top)
    length = r_in + wall / 2 - (hub_r - 0.5)
    spoke = _box(length, wall + 0.4, rib_h, (length / 2, 0, 0)) + rib(length, 2 * rib_h, wall + 0.4)
    for a in (start_deg + 360.0 * i / spokes for i in range(spokes)):
        body += Rot(0, 0, a) * Pos(hub_r - 0.5, 0, 0) * spoke
    z0, z1 = max(t, rib_h) + 1.0, top - band  # a rail above the ribs, then the windows, then the band
    h = z1 - z0
    if h >= 4.0:  # windows with upright sides and a 45 degree roof, 2 mm struts between them
        w = 0.7 * h
        n = spokes * max(1, int(2 * math.pi * (r_in + wall / 2) / (w + 2.0)) // spokes)
        d = 4 * wall + 2
        cut = Pos(0, 0, z0 + (h - w / 2) / 2) * Box(d, w, h - w / 2) \
            + Pos(0, 0, z1 - w / 2) * Rot(45, 0, 0) * Box(d, w / math.sqrt(2), w / math.sqrt(2))
        for i in range(n):
            body -= Rot(0, 0, start_deg + 360.0 * (i + 0.5) / n) * Pos(r_in + wall / 2, 0, 0) * cut
    return body, {"bottom": Pos(0, 0, 0), "top": Pos(0, 0, t)}


def safe_fillet(shape, edges=None, r: float = 1.0, tries: int = 3) -> tuple:
    """Fillet `edges` (all edges when None) at radius r; when the kernel refuses, retry at half the
    radius up to `tries` times, then give the shape back unchanged. Returns (shape, radius used, 0 if none)."""
    from build123d import fillet
    edges = shape.edges() if edges is None else edges
    radius = r
    for _ in range(max(1, tries)):
        try:
            out = fillet(edges, radius)
            if out.is_valid:
                return out, radius
        except Exception:  # noqa: BLE001 (the kernel raises many kinds; the fallback is the point)
            pass
        radius /= 2
    return shape, 0.0


def frame(points, profile="2020", closed: bool = False) -> tuple:
    """A frame of straight members between successive `points` (x, y, z), and its cut list.

    `profile` is an extrusion size ("2020", "3030", ...), ("tube", od, wall), ("square", od, wall) or
    ("rod", d). Returns `(shape, cuts)`, cuts one `(member, length_mm)` a member, ready for the bill's
    cut list. ponytail: members butt at the nodes through each other's ends (no mitre, no joint plate).
    """
    from build123d import Location, Plane, Vector
    from . import parts
    if isinstance(profile, str):
        if profile not in parts.EXTRUSIONS:
            raise ValueError(f"profile {profile!r} must be one of {', '.join(parts.EXTRUSIONS)} or (tube|square, od, wall) or (rod, d)")
        model, base = parts.extrusion, {"profile": profile}
    elif profile[0] in ("tube", "square") and len(profile) == 3:
        model, base = parts.tube, {"od": profile[1], "wall": profile[2], "square": profile[0] == "square"}
    elif profile[0] == "rod" and len(profile) == 2:
        model, base = parts.rod, {"d": profile[1]}
    else:
        raise ValueError(f"profile {profile!r} must be an extrusion size, (tube|square, od, wall) or (rod, d)")
    pts = [Vector(*p) for p in points]
    if len(pts) < 2:
        raise ValueError("a frame must have at least two points")
    pairs = list(zip(pts, pts[1:])) + ([(pts[-1], pts[0])] if closed and len(pts) > 2 else [])
    shapes, cuts = [], []
    for i, (a, b) in enumerate(pairs):
        length = (b - a).length
        if length < 1:
            raise ValueError(f"member {i} must be at least 1 mm long; points {i} and {i + 1} coincide")
        z = (b - a).normalized()
        x = Vector(1, 0, 0) if abs(z.X) < 0.9 else Vector(0, 1, 0)
        member = model.fn(**model.resolve({**base, "length": length}))[0]
        shapes.append(Location(Plane(origin=a, x_dir=x - z * x.dot(z), z_dir=z)) * member)
        cuts.append((i, round(length, 1)))
    return _union(shapes), cuts
