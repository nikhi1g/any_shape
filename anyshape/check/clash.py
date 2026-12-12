"""`clash`: solids that occupy the same space.

Boxes first (sweep and prune), then the exact common volume of each pair whose boxes overlap.
Reference objects count: a design that passes through the cart it carries is wrong.

Not clashes:
- a fastener in its hole. A thread modeled at nominal size in a tapped hole overlaps as a thin
  sleeve; a fastener in solid material overlaps as a full core. The test is the overlap's
  thickness, 2 * volume / area, against 15 % of the fastener's smallest size (a sleeve is about
  7 %, a core about 50 %);
- a declared fit, `meta["fit"]` on either part: `"press"` (any partner), `{"with": "hub", "kind":
  "press", "max": 0.1}`, or a list of partner names. An overlap thicker than the fit allows
  (`max`, else `settings.check.fit_max_mm`, 0.5 mm) is a warning: that is not a press fit;
- a bonded joint, `bond=` on either part (`anyshape.bom.adhesive`): an overlap up to the same
  thickness is the glue line; thicker is `clash.bond`, a warning.

A keep-out zone is a reference with `keepout=True` (`a.add("hand", ref("hand", size=(90, 40, 120)),
keepout=True)`): space no made or bought part may enter, a fastener or a fit included. Zones may
overlap each other and the world's objects. `motion` judges the whole range the same way.

A soft real-world object gives: a reference added with `soft=MM` (`a.add("sock", ref("sock", ...),
soft=8)`, or `soft=True` for `settings.check.soft_mm`, 5 mm) may be squeezed that deep by a part, a
gripper's finger in a sock. Deeper is a clash.
"""
from __future__ import annotations

import re

from ..model import Finding
from . import geo

AXES = "XYZ"


def _setting(design, key: str, default):
    p = design.project
    return p.setting(key, default) if p is not None and hasattr(p, "setting") else default


def _matches(node, names) -> bool:
    names = [names] if isinstance(names, str) else list(names) if isinstance(names, (list, tuple, set)) else []
    return any(node.path == n or node.name == n or node.path.endswith("/" + n) for n in names if isinstance(n, str))


def fit_of(node, other):
    """The fit `node` declares with `other`: a dict with `kind` and maybe `max`, or None."""
    f = node.meta.get("fit")
    if not f:
        return None
    if isinstance(f, str):
        return {"kind": f}
    if isinstance(f, dict):
        return dict(f, kind=f.get("kind") or "press") if f.get("with") is None or _matches(other, f["with"]) else None
    if isinstance(f, (list, tuple)):
        return {"kind": "press"} if _matches(other, f) else None
    return {"kind": "press"}


def push(a: tuple, b: tuple) -> tuple[str, float]:
    """The shortest move of box b, along one axis, that takes it clear of box a: ("+X", 3.2)."""
    best = None
    for i, ax in enumerate(AXES):
        for sign, d in (("+", a[i + 3] - b[i]), ("-", b[i + 3] - a[i])):
            if best is None or d < best[1]:
                best = (sign + ax, d)
    return best


def _vol(bx: tuple) -> float:
    return (bx[3] - bx[0]) * (bx[4] - bx[1]) * (bx[5] - bx[2])


def _size(n, box) -> float | None:
    s = n.props.get("size") if n.props else None
    dims = s if isinstance(s, (list, tuple)) and len(s) == 3 else ([box[i + 3] - box[i] for i in range(3)] if box else None)
    return min(dims) if dims else None


def squeeze(a, b, soft_max: float = 5.0):
    """(reference, part, depth mm it gives) when one of two leaves is a soft reference and the other
    a part, else None. `meta["soft"]` is the depth in mm, or True for `soft_max`."""
    for ref_, part in ((a, b), (b, a)):
        v = ref_.meta.get("soft") if ref_.kind == "reference" else None
        if v is True:
            v = soft_max
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 and part.kind != "reference":
            return ref_, part, float(v)
    return None


_METRIC = re.compile(r"(?<![a-z0-9])m(\d+(?:\.\d)?)(?![0-9.])")


def metric_size(node) -> str | None:
    """"M3" for a metric fastener, from its `size` parameter or its name; None when unknown."""
    s = node.params.get("size") if isinstance(node.params, dict) else None
    m = _METRIC.search(str(s).lower()) if isinstance(s, str) else None
    m = m or _METRIC.search(geo.text(node))
    return f"M{m.group(1)}" if m else None


def _hole_hint(f, other) -> str:
    size = metric_size(f)
    try:
        from ..lib.features import clearance
        clear = clearance(size) if size else None
    except (ImportError, KeyError):
        clear = None
    if clear is None:
        return f"cut a clearance or tap-drill hole in {other.path} where {f.name} goes"
    return (f"cut a hole in {other.path} where {f.name} goes: {clear:g} mm clearance for {size} (ISO 273 "
            f"medium, anyshape.lib.features.clearance(\"{size}\")), or a tap-drill or insert hole")


def judge(a, b, volume: float, area: float, box_a: tuple | None = None, box_b: tuple | None = None,
          min_vol: float = 0.01, fit_max: float = 0.5, soft_max: float = 5.0,
          deep: float | None = None, common_box: tuple | None = None) -> Finding | None:
    """Whether two leaves sharing `volume` mm3 (with `area` mm2 of surface) clash: None when they do
    not (too small, a fastener in its hole, a declared fit), else `clash.overlap`, `clash.fastener`,
    `clash.keepout` or `clash.fit`. The boxes, (x0, y0, z0, x1, y1, z1) in one frame, sharpen the hint.
    """
    if volume <= min_vol:
        return None
    za, zb = bool(a.meta.get("keepout")), bool(b.meta.get("keepout"))
    if za or zb:
        zone, part, zbox, pbox = (a, b, box_a, box_b) if za else (b, a, box_b, box_a)
        if part.kind == "reference" or part.meta.get("keepout"):
            return None  # zones are drawn over the world and each other
        move = ""
        if zbox and pbox:
            ax, d = push(zbox, pbox)
            move = f"move {part.path} {d:.1f} mm along {ax} (clears the zone's box) or "
        return Finding("error", "clash.keepout", part.path,
                       f"{part.path} enters the keep-out zone {zone.path}: {volume:.1f} mm3",
                       round(volume, 3), min_vol, "mm3",
                       hint=f"{move}trim {part.name} out of it; the zone is space that must stay free")
    thick = 2 * volume / area if area > 0 else 0.0
    soft = squeeze(a, b, soft_max)
    if soft:  # `deep`, the overlap's smallest extent, is how far the part enters. Without it the mean
        # thickness 2V/A stands in, which is a third of a compact overlap's side (a cube: s/3), so it
        # understates the press: a finger 9.19 mm into a sock has a mean thickness of 3.13 mm.
        ref_, part, gives = soft
        d = thick if deep is None else deep
        said = "the overlap's mean thickness, 2V/A" if deep is None else "the overlap's thinnest side"
        if d <= gives:
            return None  # a grip on a soft object; `clash` says how deep
        return Finding("error", "clash.overlap", part.path,
                       f"{part.path} squeezes the soft {ref_.path} {d:.2f} mm deep ({said}), "
                       f"more than the {gives:g} mm it gives",
                       round(d, 3), gives, "mm",
                       hint=f"open the grip by {d - gives:.2f} mm, or soft={round(d + 0.5, 1):g} on "
                            f"add(\"{ref_.name}\", ...) if it really gives that much")
    fit = fit_of(a, b) or fit_of(b, a)
    if fit:
        lim = fit.get("max", fit_max)
        lim = float(lim) if isinstance(lim, (int, float)) and not isinstance(lim, bool) else fit_max
        if thick <= lim:
            return None
        return Finding("warn", "clash.fit", a.path,
                       f"{a.path} and {b.path} are a declared {fit['kind']} fit but overlap {thick:.2f} mm thick",
                       round(thick, 3), lim, "mm",
                       hint=f"size the fit to under {lim:g} mm of interference, or allow more with "
                            f"fit={{'kind': '{fit['kind']}', 'max': {round(thick + 0.05, 2):g}}} in its add(...)")
    from ..bom.adhesive import bond_of
    glued, bond = (a, bond_of(a, b)) if bond_of(a, b) else (b, bond_of(b, a))
    if bond:  # bonded by design: a glue line modeled as a thin overlap is intended
        if thick <= fit_max:
            return None
        other = b if glued is a else a
        return Finding("warn", "clash.bond", glued.path,
                       f"{glued.path} is bonded to {other.path} ({bond}) but they overlap {thick:.2f} mm thick",
                       round(thick, 3), fit_max, "mm",
                       hint=f"move {glued.name} until its face meets {other.name}'s; glue fills a gap, it makes no room")
    fa, fb = geo.is_a(a, "fastener"), geo.is_a(b, "fastener")
    if fa or fb:
        f, other, fbox = (a, b, box_a) if fa else (b, a, box_b)
        size = _size(f, fbox)
        if size is not None and thick <= 0.15 * size:
            return None  # a thread in its hole
        return Finding("error", "clash.fastener", f.path,
                       f"{f.path} sits in solid material of {other.path}: {volume:.1f} mm3, {thick:.2f} mm thick",
                       round(volume, 3), min_vol, "mm3",
                       hint=_hole_hint(f, other))
    # move the smaller, non-reference part out of the other one
    swap = (b.kind == "reference" and a.kind != "reference") or (
        box_a and box_b and (a.kind == "reference") == (b.kind == "reference") and _vol(box_a) < _vol(box_b))
    mover, still, mb, sb = (a, b, box_a, box_b) if swap else (b, a, box_b, box_a)
    move = ""
    if mb and sb:
        ax, d = push(sb, mb)
        move = f"move {mover.path} {d:.1f} mm along {ax} (clears their boxes), "
        thin = _thin(common_box, mb)
        if thin and thin[1] < d:
            move = f"move {mover.path} {thin[1]:.2f} mm along {thin[0]} (the overlap is thinnest that way), "
    return Finding("error", "clash.overlap", mover.path,
                   f"{mover.path} and {still.path} overlap: {volume:.1f} mm3, {thick:.2f} mm thick",
                   round(volume, 3), min_vol, "mm3",
                   hint=f"{move or 'move one of them, '}resize one of them, "
                        f"or add fit=\"press\" to add(\"{mover.name}\", ...) if it is meant to be a press fit")


def _thin(common: tuple | None, mover: tuple) -> tuple[str, float] | None:
    """The move that takes `mover` off a thin overlap: along the overlap box's thinnest axis, away
    from it, by its thickness. None when the overlap sits in the middle of the mover's box."""
    if not common:
        return None
    sizes = [common[i + 3] - common[i] for i in range(3)]
    i = sizes.index(min(sizes))
    side = (mover[i] + mover[i + 3]) / 2 - (common[i] + common[i + 3]) / 2
    if abs(side) < 1e-6 or sizes[i] * 4 > (mover[i + 3] - mover[i]):  # not a thin skin of the mover
        return None
    return ("+" if side > 0 else "-") + AXES[i], sizes[i]


def bodies(shape) -> tuple[int, float]:
    """(number of separate solids, smallest gap between two of them in mm; 0 when one)."""
    solids = list(shape.solids()) if hasattr(shape, "solids") else []
    if len(solids) < 2:
        return len(solids), 0.0
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    gap = min(BRepExtrema_DistShapeShape(a.wrapped, b.wrapped).Value()
              for i, a in enumerate(solids) for b in solids[i + 1:])
    return len(solids), float(gap)


def _disjoint(design, made) -> list[Finding]:
    """`part.disjoint`: a made part whose shape is separate bodies cannot be printed or cut as one."""
    out, seen = [], {}
    for n in made:
        if n.shape_key not in seen:
            try:
                seen[n.shape_key] = bodies(design.shape(n))
            except Exception:  # a shape the kernel cannot read is the build's to report
                seen[n.shape_key] = (1, 0.0)
        count, gap = seen[n.shape_key]
        if count > 1 and gap > 0.01:
            out.append(Finding("warn", "part.disjoint", n.path,
                               f"{n.path} is {count} separate bodies, {gap:.1f} mm apart at the closest",
                               round(gap, 3), 0.0, "mm",
                               hint=f"move its pieces until they touch and fuse them, or split it into {count} parts"))
    return out


def clash(design) -> list[Finding]:
    """Exact common volume (a boolean) of every pair of solids whose boxes overlap, references
    included, against `settings.check.clash_min_mm3` (0.01 mm3); fasteners in holes and fits pass."""
    out: list[Finding] = []
    nodes, boxes = [], []
    for n in geo.solids(design):
        b = geo.world_box(design, n)
        if b is None:
            out.append(Finding("info", "clash.skipped", n.path, "no shape to test",
                               hint="fix the build error at this path; it was left out of the clash test"))
            continue
        nodes.append(n)
        boxes.append(b)
    min_vol = float(_setting(design, "check.clash_min_mm3", 0.01))
    fit_max = float(_setting(design, "check.fit_max_mm", 0.5))
    soft_max = float(_setting(design, "check.soft_mm", 5.0))
    memo: dict = {}
    tested = clashes = 0
    for i, j in geo.pairs(boxes):
        tested += 1
        vol, area = geo.overlap(design, nodes[i], nodes[j], memo)
        soft = squeeze(nodes[i], nodes[j], soft_max) if vol > min_vol else None
        deep = geo.depth(design, nodes[i], nodes[j], memo) if soft else None
        f = judge(nodes[i], nodes[j], vol, area, boxes[i], boxes[j], min_vol, fit_max, soft_max, deep)
        if f is not None and f.code == "clash.overlap" and not soft:  # sharpen the move with the overlap's box
            f = judge(nodes[i], nodes[j], vol, area, boxes[i], boxes[j], min_vol, fit_max, soft_max, deep,
                      geo.common_box(design, nodes[i], nodes[j], memo))
        if soft and f is None:
            ref_, part, gives = soft
            f = Finding("info", "clash.squeeze", part.path,
                        f"{part.path} squeezes the soft {ref_.path} {deep:.2f} mm deep, the overlap's thinnest "
                        f"side (it gives {gives:g} mm)",
                        round(deep, 3), gives, "mm")
        if f is not None:
            out.append(f)
            clashes += f.severity == "error"
    out.extend(_disjoint(design, [n for n in nodes if n.kind == "made"]))
    if not clashes:
        out.append(Finding("info", "clash.ok", "",
                           f"no overlap among {len(nodes)} solid{'s' * (len(nodes) != 1)} "
                           f"({tested} pair{'s' * (tested != 1)} tested exactly)",
                           float(len(nodes)), unit="solids"))
    return out
