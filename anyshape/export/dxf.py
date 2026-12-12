"""DXF for cutting: the outline of a plate (a part of constant thickness), or any planar face.

A plate is found by its faces, not its name: a planar face sets the normal `n`; the part
is a plate when its faces facing `+n` and `-n` have the same area `S`, the thickness `t` is the
part's extent along `n`, its volume is `S * t`, and it is no thicker than it is wide. Every through-hole and slot is then a cut, and
the outline is what a laser or waterjet follows.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

TOL = 0.005  # relative: areas and volume agree to 0.5%


def _up(n: Any) -> Any:
    """Of a normal and its opposite, the one that looks down from above (+Z, else +Y, else +X), so a
    plate's DXF is its top view, as in the model, and never its mirror image."""
    for c in (n.Z, n.Y, n.X):
        if abs(c) > 1e-9:
            return n if c > 0 else -n
    return n


def plate(shape: Any) -> dict | None:
    """`{"faces": [top faces], "normal": Vector, "t": thickness}` when `shape` is a plate, else None.

    Each direction normal to a planar face is tried, largest face first; the first that passes wins.
    """
    from build123d import GeomType
    faces = shape.faces()
    planar = sorted((f for f in faces if f.geom_type == GeomType.PLANE), key=lambda f: -f.area)
    vol = shape.volume
    pts = [(v.X, v.Y, v.Z) for v in shape.vertices()]
    tried: list = []
    for f in planar:
        n = _up(f.normal_at().normalized())
        if any(abs(n.dot(m)) > 1 - 1e-6 for m in tried):
            continue
        tried.append(n)
        hit = _along(faces, pts, vol, n)
        if hit or len(tried) >= 6:
            return hit
    return None


def _along(faces: list, pts: list, vol: float, n: Any) -> dict | None:
    from build123d import GeomType
    along = [x * n.X + y * n.Y + z * n.Z for x, y, z in pts]
    lo, hi = min(along), max(along)
    t = hi - lo
    if t <= 1e-6:
        return None
    top, bottom, side = [], [], []
    for f in faces:
        if f.geom_type == GeomType.PLANE:
            d = f.normal_at().normalized().dot(n)
            h = f.center().dot(n)
            if d > 1 - 1e-6 and abs(h - hi) < 1e-4:
                top.append(f)
                continue
            if d < -1 + 1e-6 and abs(h - lo) < 1e-4:
                bottom.append(f)
                continue
        side.append(f)
    s_top = sum(f.area for f in top)
    s_bot = sum(f.area for f in bottom)
    if not top or abs(s_top - s_bot) > TOL * s_top or abs(vol - s_top * t) > TOL * vol:
        return None
    # ponytail: side walls are sampled at 9 points each, not proven straight; a wall that is
    # normal to `n` at those points but bulges between them passes. Upgrade: test the surface type
    # (plane, or cylinder/extrusion whose direction is `n`) when such a part shows up.
    for f in side:
        for u in (0.1, 0.5, 0.9):
            for v in (0.1, 0.5, 0.9):
                if abs(f.normal_at(u, v).normalized().dot(n)) > 1e-3:
                    return None
    plane = _plane(top[0], n)
    box = plane.to_local_coords(top[0].fuse(*top[1:]) if len(top) > 1 else top[0]).bounding_box()
    if t > min(box.size.X, box.size.Y) + 1e-6:
        return None  # thicker than it is wide: a bar or a bolt seen end on, not a plate to cut
    return {"faces": top, "normal": n, "t": t}


def flat(shape: Any) -> dict | None:
    """A part that is only flat faces in one plane (a gasket, a shim, a sketch to cut): its faces as
    drawn, thickness 0 (the stock's). None when it has a solid or is not flat."""
    from build123d import GeomType
    faces = shape.faces()
    if shape.solids() or not faces or any(f.geom_type != GeomType.PLANE for f in faces):
        return None
    n = _up(faces[0].normal_at().normalized())
    h = faces[0].center().dot(n)
    if any(abs(abs(f.normal_at().normalized().dot(n)) - 1) > 1e-6 or abs(f.center().dot(n) - h) > 1e-4
           for f in faces):
        return None
    return {"faces": list(faces), "normal": n, "t": 0.0}


LEVELS = 12  # most height intervals sectioned when looking for a plate with countersinks or pockets


def featured(shape: Any) -> dict | None:
    """A plate with features that do not go through (countersinks, counterbores, pockets):
    `{"faces": [cut faces on XY], "secondary": [wires], "back": [wires], "normal": +Z, "t"}`, else None:
    `secondary` opens on the face drawn (the top), `back` on the far face.

    Along the normal of its largest flat face, the part is cut by planes between each pair of its
    vertex heights. The union of those sections is what a laser or waterjet cuts through: its outer
    outline and its holes (the narrowest of a stepped hole). The part is a plate only when every
    section has the same outer outline, so nothing stands proud of the faces. A hole of the top or
    bottom section that is not a through hole is a secondary operation, drawn where it opens.
    """
    from build123d import Face, GeomType, Plane, Pos, Vector
    planar = sorted((f for f in shape.faces() if f.geom_type == GeomType.PLANE), key=lambda f: -f.area)
    if not planar:
        return None
    n = _up(planar[0].normal_at().normalized())
    heights = sorted({round(v.X * n.X + v.Y * n.Y + v.Z * n.Z, 6) for v in shape.vertices()})
    lo, hi = heights[0], heights[-1]
    t = hi - lo
    if t <= 1e-6 or len(heights) - 1 > LEVELS:
        return None
    x = Vector(1, 0, 0) if abs(n.X) < 0.9 else Vector(0, 1, 0)
    x = (x - n * x.dot(n)).normalized()
    size = shape.bounding_box().size
    big = 4 * max(size.X, size.Y, size.Z)  # a cutting plane wider than the part
    base = Plane(origin=n * lo, x_dir=x, z_dir=n)

    def section(h: float) -> list:
        cut = shape & Face.make_rect(big, big, Plane(origin=n * h, x_dir=x, z_dir=n))
        return [Pos(0, 0, -(h - lo)) * base.to_local_coords(f) for f in cut.faces()]

    eps = min(1e-3, t / 100)
    levels = []
    for a, b in zip(heights, heights[1:]):
        e = min(eps, (b - a) / 4)
        levels += [a + e, (a + b) / 2, b - e]
    cuts = [section(h) for h in levels]
    if not all(cuts):
        return None  # a level crosses no material: the part is two bodies or not a plate

    def outer(faces: list) -> float:
        return sum(Face(f.outer_wire()).area for f in faces)

    flat = [f for c in cuts for f in c]
    shadow = flat[0].fuse(*flat[1:]).clean().faces() if len(flat) > 1 else flat
    area = outer(shadow)
    if any(abs(outer(c) - area) > TOL * area for c in cuts):
        return None  # something stands proud of the faces or the sides are not square: not a plate
    box = Face.fuse(*shadow).bounding_box() if len(shadow) > 1 else shadow[0].bounding_box()
    if t > min(box.size.X, box.size.Y) + 1e-6:
        return None
    through = [(Face(w).area, Face(w).center()) for f in shadow for w in f.inner_wires()]

    def is_through(w: Any) -> bool:
        a, c = Face(w).area, Face(w).center()
        return any(abs(a - a2) <= TOL * a2 and (c - c2).length < 1e-3 for a2, c2 in through)

    def opening(at: float) -> list:
        """Wires of what opens on the face at height `at` and does not go through."""
        ends = [Pos(0, 0, -round(f.center().dot(n) - lo, 6)) * base.to_local_coords(f) for f in planar
                if abs(abs(f.normal_at().normalized().dot(n)) - 1) < 1e-6 and abs(f.center().dot(n) - at) < 1e-4]
        return [w for f in ends for w in f.inner_wires() if not is_through(w)]

    return {"faces": shadow, "secondary": opening(hi), "back": opening(lo), "normal": Vector(0, 0, 1), "t": t}


def _plane(face: Any, n: Any = None) -> Any:
    from build123d import Plane, Vector
    n = n or face.normal_at().normalized()
    x = Vector(1, 0, 0) if abs(n.X) < 0.9 else Vector(0, 1, 0)
    x = (x - n * x.dot(n)).normalized()
    return Plane(origin=face.center(), x_dir=x, z_dir=n)


def write(faces: list, path: Path, n: Any = None, secondary: Any = (), back: Any = ()) -> None:
    """Outer boundaries on layer `OUTLINE`, holes on `HOLES`, flat in XY, millimetres, the lower
    left corner of the outline on the origin, as nesting and cutting software expects. What is made
    after cutting and never cut (countersinks, counterbores, pockets) goes on `SECONDARY` when it
    opens on the face drawn, on `SECONDARY_BACK` when it opens on the far face."""
    from build123d import Compound, ExportDXF, Pos, Unit
    plane = _plane(faces[0], n)
    flats = [plane.to_local_coords(f) for f in faces]
    lo = Compound(flats).bounding_box().min
    move = Pos(-lo.X, -lo.Y, 0)
    flats = [move * f for f in flats]
    dxf = ExportDXF(unit=Unit.MM)
    for layer in ("OUTLINE", "HOLES", *(("SECONDARY",) if secondary else ()), *(("SECONDARY_BACK",) if back else ())):
        dxf.add_layer(layer)
    for flat in flats:
        dxf.add_shape(flat.outer_wire(), layer="OUTLINE")
        inner = flat.inner_wires()
        if inner:
            dxf.add_shape(inner, layer="HOLES")
    for layer, wires in (("SECONDARY", secondary), ("SECONDARY_BACK", back)):
        for w in wires:
            dxf.add_shape(move * plane.to_local_coords(w), layer=layer)
    dxf.write(str(path))


def face(shape: Any, index: int) -> Any:
    """Face `index` of `shape` (the order of `shape.faces()`), when it is planar."""
    from build123d import GeomType
    faces = shape.faces()
    if not 0 <= index < len(faces):
        raise ValueError(f"face {index} does not exist; the part has faces 0 to {len(faces) - 1}")
    f = faces[index]
    if f.geom_type != GeomType.PLANE:
        raise ValueError(f"face {index} is {f.geom_type.name.lower()}, not planar")
    return f


def sheet(shape: Any, k_factor: float) -> dict | None:
    """The flat pattern of a bent sheet: `{"blank": Face on XY, "bends": [(Edge, angle, up)], "t"}`.

    The solid is taken apart into its two sheet surfaces; the inner one is developed at the neutral
    radius `R + k_factor * t`. The part counts as sheet only when the blank developed at K = 0.5
    (the mid-surface, which keeps volume) times `t` gives back the part's volume within 0.5%.
    `k_factor` belongs to the shop's brake and the material: an estimate until the shop says.
    """
    import build123d as b
    from build123d import Align, Face, SheetMetalParameters, SheetSurface
    try:
        one, two, t = b.sheet_shells(shape)
    except Exception:  # noqa: BLE001: the kernel finds no two sheet surfaces: not sheet metal
        return None
    inner = min((one, two), key=lambda s: s.area)

    def develop(k: float):
        flat, faces = b.unfold(inner, SheetMetalParameters(thickness=t, k_factor=k,
                                                            sheet_surface=SheetSurface.INSIDE), align=Align.MIN)
        return flat, faces, Face.fuse(*flat.faces()).clean()

    try:
        _, _, mid = develop(0.5)
        if abs(mid.area * t - shape.volume) > TOL * shape.volume:
            return None
        flat, faces, blank = develop(k_factor)
    except Exception:  # noqa: BLE001: a shape the kernel cannot develop is not exported flat
        return None
    bends = [(faces[f].bend_line, faces[f].angle, faces[f].up) for f in flat.faces() if faces[f].is_bend]
    if not bends:
        return None  # a flat sheet is a plate, and the plate route already handles it
    return {"blank": blank, "bends": bends, "t": t}


def write_flat(blank: Any, bends: list, path: Path) -> None:
    """A flat pattern: `OUTLINE` and `HOLES` to cut, `BEND_UP` and `BEND_DOWN` lines for the brake."""
    from build123d import ExportDXF, Unit
    dxf = ExportDXF(unit=Unit.MM)
    for layer in ("OUTLINE", "HOLES", "BEND_UP", "BEND_DOWN"):
        dxf.add_layer(layer)
    for f in blank.faces():
        dxf.add_shape(f.outer_wire(), layer="OUTLINE")
        if f.inner_wires():
            dxf.add_shape(f.inner_wires(), layer="HOLES")
    for line, _angle, up in bends:
        dxf.add_shape(line, layer="BEND_UP" if up else "BEND_DOWN")
    dxf.write(str(path))
