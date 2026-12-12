"""Mates: where a child goes, from faces and holes instead of ports or coordinates.

    from anyshape.core import mates as mate

    b = a.add("base", base())
    a.add("lid", lid(), at=mate.flush(b, "top", "bottom"))                    # the lid's bottom on the base's top
    a.add("cap", cap(), at=mate.flush(b, "top", "bottom") * mate.offset(2))   # the same, 2 mm clear of it
    a.add("pin", pin(), at=mate.concentric(b, {"near": [20, 10, 0]}, "top"))  # the pin's axis in that hole
    a.add("cover", cover(), at=mate.flush(b, "top", "bottom").concentric({"near": [20, 10, 5]}, "top"))

A selector is the one the direct ops use: `top`, `bottom`, `+x`, `-x`, `+y`, `-y` (and `+z`, `-z`),
`{"near": [x, y, z]}` or `{"z": [lo, hi]}`, each read in the part's own frame. The first is the
parent's face or hole, the second the child's.

- `flush` turns the child the least that makes the two flat faces look at each other, and puts the
  centre of one outline on the centre of the other (holes do not move a centre).
- `concentric` turns the child the least that lays its axis along the parent's, and puts the middle
  of one hole or shaft on the middle of the other. Round faces on one line are one axis.
- A mate chained to another (`.flush(...)`, `.concentric(...)`) only slides the child: a flush along
  the face normal, a concentric across the axis. A chain that cannot all hold is an error.
- `* Location` moves the child in the mate's frame: the origin at the parent's face centre (or the
  middle of its hole), Z out of the face (or along the axis), X the parent's X laid in that plane.
  `mate.offset(d)` is `d` along that Z: a gap for a flush, a slide along the axis for a concentric.

A mate is also data: `anyshape place lid flush=bottom,base:top offset=2` keeps
`{"mate": {"kind": "flush", "on": "base", "a": "top", "b": "bottom", "offset": 2}}` under `place` in
anyshape.json, and `from_data` reads it back for the same solver. `flip` turns the child half a turn
about the mate's X, so the two faces look the same way, or the child's axis runs the other way.

The parent is a child of the same assembly, as `a.add` returned it: the mate is solved while the
assembly is built, on the shapes as built, so a `set` on either part moves the mate with it. Given a
shape instead, `Mate.location(child_shape)` is the child's Location in that shape's frame.

Pure Python at import; the kernel is loaded only when a mate is solved.
"""
from __future__ import annotations

import math
import threading
from collections import OrderedDict
from typing import Any

from ..api import Instance, PortRef
from . import frames as F

DIRS = {"top": (0.0, 0.0, 1.0), "bottom": (0.0, 0.0, -1.0), "+x": (1.0, 0.0, 0.0), "-x": (-1.0, 0.0, 0.0),
        "+y": (0.0, 1.0, 0.0), "-y": (0.0, -1.0, 0.0), "+z": (0.0, 0.0, 1.0), "-z": (0.0, 0.0, -1.0)}
ANG = 1e-9  # 1 - cos: two directions this close are one (0.003 degrees)
LIN = 1e-6  # mm: two planes or axes this close are one
SOLVED_MAX = 1024  # solved mates kept, by the two shape keys and the mate
_solved: OrderedDict = OrderedDict()
_lock = threading.Lock()  # builds run on several threads in the daemon

KINDS = ("flush", "concentric")

__all__ = ["Mate", "concentric", "flush", "from_data", "offset", "steady"]


# -- vectors ------------------------------------------------------------------------------------
def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _add(a, b, s: float = 1.0) -> tuple:
    return (a[0] + s * b[0], a[1] + s * b[1], a[2] + s * b[2])


def _neg(a) -> tuple:
    return (-a[0], -a[1], -a[2])


def _unit(a) -> tuple:
    n = math.sqrt(_dot(a, a))
    return (a[0] / n, a[1] / n, a[2] / n)


def _across(z) -> tuple:
    """A unit vector square to `z`: the parent's X laid in the plane, its Y where `z` lies along X."""
    e = (0.0, 1.0, 0.0) if abs(z[0]) > 1 - ANG else (1.0, 0.0, 0.0)
    return _unit(_add(e, z, -_dot(e, z)))


def _turn(u, v) -> list:
    """The smallest rotation taking unit vector `u` to `v`, as a frame. Half a turn is about
    `_across(u)`, so a part flipped top to bottom turns about X."""
    c = _dot(u, v)
    if c < -1 + 1e-6:  # all but opposite, where the least turn has no one axis: half a turn, then the rest
        k = _across(u)
        half = [2 * k[i] * k[j] - (i == j) for i in range(3) for j in range(3)]
        rest = _turn(_neg(u), v)
        return F.mul(rest, [half[0], half[1], half[2], 0.0, half[3], half[4], half[5], 0.0,
                            half[6], half[7], half[8], 0.0, 0.0, 0.0, 0.0, 1.0])
    w = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    k = (0.0, -w[2], w[1], w[2], 0.0, -w[0], -w[1], w[0], 0.0)
    s = 1.0 / (1.0 + c)
    r = [(i == j) + k[3 * i + j] + s * sum(k[3 * i + n] * k[3 * n + j] for n in range(3))
         for i in range(3) for j in range(3)]
    return [r[0], r[1], r[2], 0.0, r[3], r[4], r[5], 0.0, r[6], r[7], r[8], 0.0, 0.0, 0.0, 0.0, 1.0]


def _frame(o, z) -> list:
    """The mate's frame: origin `o`, Z along `z`, X from `_across`."""
    x = _across(z)
    y = (z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0])
    return [x[0], y[0], z[0], o[0], x[1], y[1], z[1], o[1], x[2], y[2], z[2], o[2], 0.0, 0.0, 0.0, 1.0]


def _xyz(v) -> tuple:
    return (v.X, v.Y, v.Z)


def _fmt(p) -> str:
    return "(" + ", ".join(f"{x + 0.0:.6g}" for x in p) + ")"


# -- selectors ----------------------------------------------------------------------------------
def _sel(v: Any, what: str) -> tuple:
    """A selector checked and frozen: ("dir", name), ("near", (x, y, z)) or ("z", (lo, hi))."""
    if isinstance(v, str) and v in DIRS:
        return ("dir", v)
    if isinstance(v, dict) and len(v) == 1:
        (k, p), = v.items()
        if k == "near" and isinstance(p, (list, tuple)) and len(p) == 1 and isinstance(p[0], (list, tuple)):
            p = p[0]  # the direct ops write a list of points; a mate takes one
        n = {"near": 3, "z": 2}.get(k)
        try:
            t = tuple(float(x) for x in p)
        except (TypeError, ValueError):
            t = ()
        if n and len(t) == n and all(math.isfinite(x) for x in t):
            return (k, t)
    raise ValueError(f'{what}: expected one of {", ".join(DIRS)}, {{"near": [x, y, z]}} or '
                     f'{{"z": [lo, hi]}}, got {v!r}')


def _faces(shape: Any):
    for s in shape if isinstance(shape, (list, tuple)) else (shape,):
        yield from s.faces()


def _plane(shape: Any, sel: tuple, what: str) -> tuple:
    """(centre, outward normal) of the flat face `sel` picks. The centre is that of the face's
    outline, holes ignored; flat faces in one plane are one face."""
    from build123d import CenterOf, Face, GeomType, Vertex
    kind, arg = sel
    flat = [(f, _xyz(f.normal_at())) for f in _faces(shape) if f.geom_type == GeomType.PLANE]
    if not flat:
        raise ValueError(f"{what}: the shape has no flat face")

    def outline(f):
        try:
            o = Face(f.outer_wire())
            return _xyz(o.center(CenterOf.MASS)), o.area
        except Exception:  # noqa: BLE001 -- an outline the kernel cannot fill: the face as it is
            return _xyz(f.center(CenterOf.MASS)), f.area

    if kind == "near":
        v = Vertex(*arg)
        picked = [min(flat, key=lambda fn: fn[0].distance_to(v))]
    else:
        if kind == "dir":
            d = DIRS[arg]
            hits = [fn for fn in flat if _dot(fn[1], d) > 1 - ANG]
            if not hits:
                have = [k for k, e in DIRS.items() if k[1:] != "z" and any(_dot(n, e) > 1 - ANG for _, n in flat)]
                raise ValueError(f"{what}: no flat face faces {arg}; flat faces face {', '.join(have) or 'no axis'}"
                                 f' (pick any with {{"near": [x, y, z]}})')
        else:
            hits = [fn for fn in flat if arg[0] <= _xyz(fn[0].center(CenterOf.MASS))[2] <= arg[1]]
            if not hits:
                raise ValueError(f"{what}: no flat face has its centre between z {arg[0]:g} and {arg[1]:g}")
        levels = [_dot(_xyz(f.center(CenterOf.MASS)), n) for f, n in hits]
        top = max(levels) if kind == "dir" else levels[0]
        picked = [fn for fn, lv in zip(hits, levels)
                  if abs(lv - top) < LIN and _dot(fn[1], hits[levels.index(top)][1]) > 1 - ANG]
        if kind == "z" and len(picked) != len(hits):
            raise ValueError(f"{what}: {len(hits)} flat faces lie between z {arg[0]:g} and {arg[1]:g}, in more "
                             f'than one plane; pick one with {{"near": [x, y, z]}}')
    n = picked[0][1]
    cs = [outline(f) for f, _ in picked]
    area = sum(a for _, a in cs)
    return tuple(sum(c[i] * a for c, a in cs) / area for i in range(3)), n


def _axis(shape: Any, sel: tuple, what: str) -> tuple:
    """(centre, direction) of the hole or shaft `sel` picks. Round faces on one line are one axis,
    and its centre is the middle of their whole length."""
    from build123d import GeomType
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    kind, arg = sel
    lines: dict = {}  # rounded (foot, direction) -> [foot, direction, lo, hi]
    for f in _faces(shape):
        if f.geom_type != GeomType.CYLINDER:
            continue
        s = BRepAdaptor_Surface(f.wrapped)
        ax = s.Cylinder().Axis()
        p, d = ax.Location(), ax.Direction()
        p, d = (p.X(), p.Y(), p.Z()), (d.X(), d.Y(), d.Z())
        lo, hi = sorted((s.FirstVParameter(), s.LastVParameter()))
        if next(x for x in d if abs(x) > 1e-6) < 0:  # one sense for a line, whichever way the face runs
            d, lo, hi = _neg(d), -hi, -lo
        t = _dot(p, d)
        foot = _add(p, d, -t)  # the point of the line nearest the origin
        e = lines.setdefault(tuple(round(x, 5) for x in foot + d), [foot, d, lo + t, hi + t])
        e[2], e[3] = min(e[2], lo + t), max(e[3], hi + t)
    if not lines:
        raise ValueError(f"{what}: the shape has no round hole or shaft")
    found = list(lines.values())

    def mid(e):
        return _add(e[0], e[1], (e[2] + e[3]) / 2)

    if kind == "near":
        def far(e):  # from the point to the axis, within its length
            return math.dist(arg, _add(e[0], e[1], min(max(_dot(arg, e[1]), e[2]), e[3])))
        e = min(found, key=far)
        return mid(e), e[1]
    if kind == "dir":
        want = DIRS[arg]
        hits = [e for e in found if abs(_dot(e[1], want)) > 1 - ANG]
        where = f"run along {arg[-1].upper() if arg[0] in '+-' else 'Z'}"
    else:
        want = None
        hits = [e for e in found if arg[0] <= mid(e)[2] <= arg[1]]
        where = f"have their middle between z {arg[0]:g} and {arg[1]:g}"
    if len(hits) != 1:
        at = "; ".join(_fmt(mid(e)) for e in (hits or found)[:6])
        raise ValueError(f"{what}: {len(hits) or 'no'} holes or shafts {where}"
                         f"{'' if hits else f', {len(found)} elsewhere'}: middles at {at}"
                         f'; pick one with {{"near": [x, y, z]}}')
    e = hits[0]
    return mid(e), (e[1] if want is None or _dot(e[1], want) > 0 else _neg(e[1]))


# -- the mate -----------------------------------------------------------------------------------
class Mate(PortRef):
    """A child's place, from its faces and holes and its parent's. Give it as `at=` of `a.add`."""

    def __init__(self, parent: Any, steps: tuple, post: tuple = ()):
        if type(parent) is PortRef and parent.port is None and parent.offset is None:
            parent = parent.instance  # `b.origin` is `b`
        if not isinstance(parent, Instance) and not all(hasattr(p, "faces") for p in (
                parent if isinstance(parent, (list, tuple)) and parent else (parent,))):
            raise TypeError("mate: the parent is a child as a.add() returned it (b = a.add(...)), or a shape; "
                            f"got {type(parent).__name__}")
        self.instance = parent if isinstance(parent, Instance) else None
        self.port = None
        self._shape = None if isinstance(parent, Instance) else parent
        self._steps = steps  # (("flush" | "concentric", parent selector, child selector), ...)
        self._post = post  # Locations applied in the mate's frame, in order

    __hash__ = object.__hash__

    def __eq__(self, other: Any) -> bool:
        return self is other

    def __repr__(self) -> str:
        on = self.instance.name if self.instance is not None else "shape"
        return f"<mate on {on}: {', '.join(k for k, _, _ in self._steps)}>"

    def _with(self, kind: str, a: Any, b: Any) -> "Mate":
        step = (kind, _sel(a, f"mate.{kind} parent selector"), _sel(b, f"mate.{kind} child selector"))
        return Mate(self.instance if self.instance is not None else self._shape, self._steps + (step,), self._post)

    def flush(self, a: Any, b: Any) -> "Mate":
        """And these two flat faces in one plane: the child slides along the parent's normal."""
        return self._with("flush", a, b)

    def concentric(self, a: Any, b: Any) -> "Mate":
        """And these two axes in line: the child slides across the parent's axis."""
        return self._with("concentric", a, b)

    def __mul__(self, loc: Any) -> "Mate":
        """Move the child by `loc` in the mate's frame (Z out of the parent's face, or along its axis)."""
        if not (hasattr(loc, "wrapped") or (isinstance(loc, (list, tuple)) and len(loc) in (3, 16))):
            raise TypeError(f"mate * X: X is a Location, mate.offset(d) or (x, y, z); got {type(loc).__name__}")
        return Mate(self.instance if self.instance is not None else self._shape, self._steps, self._post + (loc,))

    def location(self, child: Any, parent: Any = None) -> Any:
        """The child's Location in the parent's frame, from the two shapes."""
        parent = self._shape if parent is None else parent
        if parent is None:
            raise ValueError("mate.location: this mate is on a child of an assembly; give parent=SHAPE")
        return F.to_location(self._place(*self._solve(parent, child)))

    # -- solving ----------------------------------------------------------------------------------
    def _solve(self, parent: Any, child: Any) -> tuple:
        """(child to parent frame, the mate's frame), before any `* Location`."""
        t = first = None
        held = []
        for i, (kind, a, b) in enumerate(self._steps):
            pick = _plane if kind == "flush" else _axis
            ca, da = pick(parent, a, f"mate.{kind}: parent")
            cb, db = pick(child, b, f"mate.{kind}: child")
            if t is None:
                want = _neg(da) if kind == "flush" else (da if _dot(db, da) >= 0 else _neg(da))
                t, first = _turn(db, want), _frame(ca, da)
            gap = _add(ca, F.apply(t, cb), -1.0)
            if i:  # a later mate slides only: along the normal, or across the axis
                along = (da[0] * _dot(gap, da), da[1] * _dot(gap, da), da[2] * _dot(gap, da))
                gap = along if kind == "flush" else _add(gap, along, -1.0)
            t = F.mul(F.translate(*gap), t)
            held.append((kind, ca, da, cb, db))
        for i, (kind, ca, da, cb, db) in enumerate(held):
            gap = _add(ca, F.apply(t, cb), -1.0)
            c = _dot(F.apply_dir(t, db), da)
            if kind == "flush":
                ok, miss = c < -1 + ANG, abs(_dot(gap, da))
                why = "the faces do not look at each other" if not ok else f"the faces are {miss:.4g} mm apart"
            else:
                ok, miss = abs(c) > 1 - ANG, math.sqrt(max(_dot(gap, gap) - _dot(gap, da) ** 2, 0.0))
                why = "the axes are not parallel" if not ok else f"the axes are {miss:.4g} mm apart"
            if not ok or miss > LIN:
                raise ValueError(f"mate: {kind} (mate {i + 1} of {len(held)}) cannot hold with the others: {why}")
        return t, first

    def _place(self, t: list, first: list) -> list:
        if not self._post:
            return t
        from .evaluate import frame
        return F.mul(first, *(frame(p) for p in self._post), F.inverse(first), t)

    @property
    def offset(self) -> Any:  # the evaluator calls solve() with the child; read alone there is none to place
        raise ValueError("a mate places a child: give it as at= of a.add(), or call .location(child_shape)")

    def solve(self, ev: Any, pnode: Any, child: Any) -> list:
        """The child's frame in the parent's, from the two nodes as the evaluator `ev` built them.
        `pnode` is None for a mate on a shape."""
        key = (pnode.shape_key, child.shape_key, self._steps) if pnode is not None else None
        keep = bool(key and key[0] and key[1])  # two parts, each with a shape of its own
        with _lock:
            hit = _solved.get(key) if keep else None
            if hit is not None:
                _solved.move_to_end(key)
        if hit is None:
            parent = self._shape if pnode is None else _node_shape(ev, pnode)
            hit = self._solve(parent, _node_shape(ev, child))
            if keep:
                with _lock:
                    _solved[key] = hit
                    while len(_solved) > SOLVED_MAX:
                        _solved.popitem(last=False)
        return self._place(*hit)


def _node_shape(ev: Any, node: Any) -> Any:
    """The built shape of a node in its own frame; for an assembly, the shapes of its parts."""
    hit = ev.provider.get(node.shape_key) if node.shape_key else None
    if hit is not None and hit[0] is not None:
        return hit[0]
    parts: list = []

    def walk(n: Any, m: list) -> None:
        for c in n.children:
            mc = F.mul(m, c.local)
            got = ev.provider.get(c.shape_key) if c.shape_key else None
            if got is not None and got[0] is not None:
                parts.append(got[0].moved(F.to_location(mc)))
            walk(c, mc)
    walk(node, F.identity())
    if not parts:
        raise ValueError(f"mate: {node.path or node.name} has no shape to mate with")
    return parts


def flush(parent: Any, a: Any, b: Any) -> Mate:
    """The child's flat face `b` on the parent's flat face `a`, looking at each other, centre on centre."""
    return Mate(parent, ())._with("flush", a, b)


def concentric(parent: Any, a: Any, b: Any) -> Mate:
    """The child's hole or shaft `b` in line with the parent's `a`, middle on middle."""
    return Mate(parent, ())._with("concentric", a, b)


def offset(distance: float) -> Any:
    """`distance` mm along the mate's Z, as a Location: `mate.flush(b, "top", "bottom") * mate.offset(2)`."""
    d = float(distance)
    if not math.isfinite(d):
        raise ValueError(f"mate.offset: {distance!r} is not a finite distance")
    return F.to_location((0.0, 0.0, d))


def from_data(d: Any) -> Mate:
    """The mate a `place` opinion keeps: `{"kind": "flush" | "concentric", "on": PATH, "a": selector on
    that part, "b": selector on this one, "offset": mm, "flip": bool}`. `on` names the other part and
    is the evaluator's to find; the rest is checked here."""
    if not isinstance(d, dict) or d.get("kind") not in KINDS:
        raise ValueError(f"a mate is flush or concentric, got {d.get('kind') if isinstance(d, dict) else d!r}")
    kind = d["kind"]
    try:
        off = float(d.get("offset") or 0.0)
    except (TypeError, ValueError):
        off = math.nan
    if not math.isfinite(off):
        raise ValueError(f"offset {d.get('offset')!r} is not a finite distance in mm")
    m = object.__new__(Mate)  # no parent yet: solve() is handed the two nodes
    m.instance = m.port = m._shape = None
    m._steps = ((kind, _sel(d.get("a"), f"mate.{kind} parent selector"), _sel(d.get("b"), f"mate.{kind} child selector")),)
    flip = bool(d.get("flip"))
    m._post = ((F.mul(F.translate(0.0, 0.0, off), F.rot_x(180.0)) if flip else F.translate(0.0, 0.0, off)),) \
        if off or flip else ()
    return m


def steady(shape: Any, kind: str, sel: Any) -> Any:
    """A flat face picked by a point, as the name that picks the same face (`top`, `-x`), when one
    does: a name follows the face when the part changes size, a point stays where it was clicked.
    Any other selector comes back as it is."""
    if kind != "flush" or not isinstance(sel, dict) or "near" not in sel:
        return sel
    try:
        c, n = _plane(shape, _sel(sel, "selector"), "face")
        for name in ("top", "bottom", "+x", "-x", "+y", "-y"):
            if _dot(n, DIRS[name]) > 1 - ANG and math.dist(c, _plane(shape, ("dir", name), "face")[0]) < LIN:
                return name
    except ValueError:  # no such face: the solver says so, in its own words
        pass
    return sel


def says(d: Any) -> str:
    """A stored mate in a few words: `flush on base, 2 mm off`."""
    if not isinstance(d, dict):
        return "mate"
    off = d.get("offset")
    return (f"{d.get('kind')} on {d.get('on')}" + (f", {off:g} mm off" if isinstance(off, (int, float)) and off else "")
            + (", flipped" if d.get("flip") else "") + (", broken" if d.get("broken") else ""))
