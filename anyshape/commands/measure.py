"""anyshape measure: size, volume, mass and centre of mass; the gap between two nodes; a face or edge.

    measure A                 one row: what `Node.props` holds for A (a part or an assembly)
    measure A B               the gap between A and B, the points that make it, the volume they share
    measure A --face N        what face N of part A is (`--edge N`: edge N); N as the window names it
    measure A --section z=10  the cut through A there: area, centroid, second moments of area
    measure A --features      what part A is made of, from its faces alone (an imported STEP too):
                              its stock box, a sheet's thickness, outer planes, holes with their
                              counterbores and countersinks (core.recognize)

Positions and directions are in the design frame; `/` is the root, and no path means the root.
"""
from __future__ import annotations

from . import design, node_or_fail, num as _num, shown

HELP = ("size, mass, centre of mass; with B the gap and overlap; a face, an edge, a cut (--section z=10) "
        "or the holes, planes and stock a part is made of (--features)")
USAGE = ("anyshape measure [A] [B] | measure A --face N | measure A --edge N | measure [A] --section x|y|z=MM"
         " | measure A --features")


def num(v):
    """Rounded as listings round, with no -0 (a direction of -0.0 reads as a sign that is not there)."""
    v = _num(v)
    if isinstance(v, list):
        return [x + 0.0 if isinstance(x, float) else x for x in v]
    return v + 0.0 if isinstance(v, float) else v


def run(argv: list, ctx) -> int:
    if argv and argv[0] in ("-h", "--help"):
        ctx.text(f"{USAGE}\n{HELP}")
        return 0
    paths, pick = [], None
    it = iter(argv)
    for a in it:
        if a in ("--face", "--edge"):
            v = next(it, None)
            if pick is not None or v is None or not v.lstrip("-").isdigit():
                return ctx.fail("usage", f"{a} takes one face or edge number (0 is the first)", USAGE, 2)
            pick = (a[2:], int(v))
        elif a == "--section" or a.startswith("--section="):
            v = a.partition("=")[2] if "=" in a else next(it, None)
            ax, _, off = (v or "").partition("=")
            try:
                if pick is not None or ax.lower() not in ("x", "y", "z"):
                    raise ValueError
                pick = ("section", (ax.lower(), float(off)))
            except ValueError:
                return ctx.fail("usage", "--section takes AXIS=MM, as in z=10", USAGE, 2)
        elif a == "--features":
            if pick is not None:
                return ctx.fail("usage", "--features takes no value and goes alone", USAGE, 2)
            pick = ("features", None)
        elif a.startswith("-") and a != "/":
            return ctx.fail("usage", f"unknown option {a}", USAGE, 2)
        else:
            paths.append("" if a == "/" else a.strip("/"))
    paths = paths or [""]  # no path: the whole design, as tree and render do
    if len(paths) > 2 or (pick and len(paths) != 1):
        return ctx.fail("usage", "measure takes one or two node paths, or one node and one of --face, --edge, "
                        "--section, --features", USAGE, 2)
    d = design(ctx)
    if d is None:
        return 1
    nodes = [node_or_fail(ctx, d, p) for p in paths]
    if None in nodes:
        return 2
    try:
        if pick and pick[0] == "features":
            return _features(ctx, d, nodes[0])
        if pick and pick[0] == "section":
            return _section(ctx, d, nodes[0], *pick[1])
        if pick:
            return _pick(ctx, d, nodes[0], *pick)
        if len(nodes) == 2:
            return _between(ctx, d, *nodes)
        return _one(ctx, d, nodes[0])
    except Exception as e:  # noqa: BLE001 -- the kernel refused (a damaged shape): say so, never a traceback
        return ctx.fail("measure.failed", f"{type(e).__name__}: {e}".strip(": "), "anyshape check")


def _one(ctx, d, n) -> int:
    p = dict(n.props or {})
    if n.is_leaf and not p and n.shape_key is not None:  # props were not filled: measure it here
        from ..core.measure import shape_props
        p = {k: v for k, v in shape_props(d.shape(n)).items() if k in ("size", "volume_mm3", "area_mm2")}
    if n.is_leaf and n.shape_key is None and not p:
        return _no_shape(ctx, d, n)
    p.pop("inertia_mm5", None)
    ctx.row("measure", path=shown(n.path), kind=n.kind, qty=n.qty if n.qty != 1 else None,  # props are per item
            material=n.material if n.kind == "made" else None, process=n.process if n.kind == "made" else None,
            **{k: num(v) for k, v in p.items() if not isinstance(v, dict)})
    return 0


def _between(ctx, d, a, b) -> int:
    from ..core.measure import nearest, overlap
    if a.path == b.path:
        return ctx.fail("usage", "measure A B takes two different nodes", USAGE, 2)
    sa, sb = _world(d, a, b.path), _world(d, b, a.path)  # a node inside the other is not part of it here
    if sa is None or sb is None:
        n, other = (a, b) if sa is None else (b, a)
        if _world(d, n) is not None:  # all of it lies inside the other node
            return ctx.fail("no_shape", f"{shown(n.path)} holds nothing outside {shown(other.path)}",
                            "anyshape tree " + shown(n.path))
        return _no_shape(ctx, d, n)
    got = nearest(sa, sb)
    shared = 0.0
    if got["distance"] <= 1e-6:
        try:
            shared = overlap(sa, sb)
        except ValueError:
            shared = None
    ca, cb = (a.props or {}).get("com"), (b.props or {}).get("com")
    delta = [cb[i] - ca[i] for i in range(3)] if ca and cb else None
    ctx.row("distance", a=shown(a.path), b=shown(b.path), mm=num(got["distance"]),
            touch=True if got["distance"] <= 1e-6 and not shared else None,
            overlap_mm3=num(shared) if shared else None, inside=True if got["inside"] else None,
            at_a=num(got["a"]) if got["a"] and got["distance"] > 1e-6 else None,
            at_b=num(got["b"]) if got["b"] and got["distance"] > 1e-6 else None,
            centres_mm=num(sum(x * x for x in delta) ** 0.5) if delta else None,
            delta=num(delta) if delta else None)
    return 0


def _no_shape(ctx, d, n) -> int:
    if any(f.path == n.path and f.severity == "error" for f in d.findings):
        why = "did not build"
    elif n.is_leaf and (n.meta or {}).get("loose"):
        why = "is a loose item: no shape" + ("" if (n.props or {}).get("mass_g") is not None else " and no stated mass")
    else:
        why = "has no geometry"
    return ctx.fail("no_shape", f"{shown(n.path)} {why}", "anyshape show " + shown(n.path))


def _world(d, n, skip: str = ""):
    """A leaf's shape where it sits, or a compound of the made and bought leaves under an assembly
    (references are context, as in its props) but those under `skip`; None without any."""
    leaves = [n] if n.is_leaf else d.leaves(("made", "bought"), start=n.path)
    inside = (lambda p: p == skip or p.startswith(skip + "/")) if skip else (lambda p: False)
    shapes = [d.world_shape(x) for x in leaves if x.shape_key is not None and not inside(x.path)]
    if not shapes:
        return None
    if len(shapes) == 1:
        return shapes[0]
    from build123d import Compound
    return Compound(children=shapes)


def _pick(ctx, d, n, what: str, i: int) -> int:
    from ..core import frames as F
    from ..core.measure import describe
    if not n.is_leaf or n.shape_key is None:
        return ctx.fail("no_shape", f"{shown(n.path)} is not a part with geometry; faces belong to parts",
                        "anyshape tree " + shown(n.path))
    try:
        got = describe(d.shape(n), **{what: i})
    except IndexError as e:
        return ctx.fail("no_" + what, str(e), f"anyshape measure {shown(n.path)}", 1)
    m = n.world
    for k in ("centre", "at", "start", "end"):
        if got.get(k) is not None:
            got[k] = list(F.apply(m, got[k]))
    for k in ("normal", "axis", "direction"):
        if got.get(k) is not None:
            got[k] = list(F.apply_dir(m, got[k]))
    head = got.pop(what)
    ctx.row(what, path=shown(n.path), n=head, **{k: num(v) for k, v in got.items()})
    return 0


def _section(ctx, d, n, axis: str, offset: float) -> int:
    from ..core.measure import section
    shape = _world(d, n)
    if shape is None:
        return _no_shape(ctx, d, n)
    got = section(shape, axis, offset)
    got.pop("axis"), got.pop("offset")
    ctx.row("section", path=shown(n.path), axis=axis, at=num(float(offset)), **{k: num(v) for k, v in got.items()})
    return 0


def _features(ctx, d, n) -> int:
    """One row for the stock, one for a sheet, one per outer plane and per hole; positions and
    directions in the design frame, numbers computed from the part's exact faces."""
    from ..core import frames as F
    from ..core.recognize import recognize
    if not n.is_leaf or n.shape_key is None:
        return ctx.fail("no_shape", f"{shown(n.path)} is not a part with geometry; features belong to parts",
                        "anyshape tree " + shown(n.path))
    got = recognize(d.shape(n))
    m, at = n.world, shown(n.path)
    pt, di = (lambda v: num(list(F.apply(m, v)))), (lambda v: num(list(F.apply_dir(m, v))))
    p, s = got["prism"], got["sheet"]
    ex = p.get("extruded") or {}
    ctx.row("prism", path=at, size=num(p.get("size")), fill=num(p.get("fill")), volume_mm3=num(p.get("volume")),
            extruded=di(ex["axis"]) if ex else None, extruded_mm=num(ex.get("length")), holes=len(got["holes"]),
            planes=len(got["planes"]), kind=got["kind"])
    if s:
        radii = sorted({round(b["inner_radius"], 3) for b in s["bends"]})
        ctx.row("sheet", path=at, thickness_mm=num(s["thickness"]), area_mm2=num(s["area"]),
                bends=len(s["bends"]) or None, bend_radius=num(radii) if radii else None)
    for f in got["planes"]:
        ctx.row("plane", path=at, face=f["face"], coplanar=len(f["faces"]) if len(f["faces"]) > 1 else None,
                normal=di(f["normal"]), centre=pt(f["centre"]), area_mm2=num(f["area"]))
    for i, h in enumerate(got["holes"], 1):
        cb, ck = h.get("cbore") or {}, h.get("csk") or {}
        ctx.row("hole", path=at, n=i, kind=h["kind"], diameter=num(h["diameter"]), depth=num(h["depth"]),
                length=num(h["length"]) if abs(h["length"] - h["depth"]) > 1e-6 else None,
                axis=di(h["axis"]), at=pt(h["at"]), cbore=num(cb.get("diameter")), cbore_depth=num(cb.get("depth")),
                csk=num(ck.get("diameter")), csk_angle=num(ck.get("angle")), bottom=h.get("bottom"),
                point_angle=num(h.get("point_angle")),
                faces=",".join(map(str, h["faces"])) if len(h["faces"]) <= 4 else None,  # a mesh's: hundreds
                facets=len(h["faces"]) if len(h["faces"]) > 4 else None)
    return 0
