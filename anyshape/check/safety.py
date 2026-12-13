"""`safety`: hazards to the person using the machine, each a warning with its source.

Exposed propellers (a prop part with no guard whose box encloses its disc, in the disc's own plane), lithium packs (the
charging and puncture note, once), stored energy in actuated joints (effort times range over
10 J), pinch points (a gap between links that a finger can enter, over 4 mm, at one pose and that is
under 25 mm at another, closing to nothing included, ISO 13854; a closed loop read only at the poses it
solves to, a part held inside another only where its holder leaves an opening) and moving energy (what a joint carries, over 4 J at its stated velocity, its own spin included).
Values are estimates from the declared joint effort, range and velocity.
"""
from __future__ import annotations

import math
import re

from ..model import Finding
from . import geo
from .joints import moving

_PROP = re.compile(r"(^|[^a-z])prop(eller)?s?([^a-z]|$)")
# duct and cage as words of their own: a product plate or a conductor is no guard
_GUARD = re.compile(r"guard|shroud|(^|[^a-z])(duct(ed|s)?|cages?)([^a-z]|$)")
_LITHIUM = re.compile(r"li[-_ ]?po|li[-_ ]?ion|lithium|lifepo|18650|21700")
STORED_J = 10.0


def _encloses(g, p) -> bool:
    """Guard box `g` holds prop box `p` across the disc and overlaps it along the disc's axis, which is
    the prop box's thinnest side: up for a lifting rotor, along the nose for a plane's. A box is
    (x0, y0, z0, x1, y1, z1), as `geo.world_box` gives it.

    ponytail: a disc tilted off the design's axes has no thin side in its world box, so its axis is
    the least wide of three wide sides. Trigger: a tilted rotor. Upgrade: the axis from the prop's joint."""
    ax = min(range(3), key=lambda i: p[i + 3] - p[i])
    return (all(g[i] <= p[i] and g[i + 3] >= p[i + 3] for i in range(3) if i != ax)
            and g[ax] <= p[ax + 3] and g[ax + 3] >= p[ax])


def _words(n) -> str:
    """A part's key (its last path segment when unset) and definition, lower case."""
    return f"{n.key or re.split(r'[/.]', n.path)[-1]} {n.definition}".lower()


def _boxes(design, nodes) -> list:
    return [(n, b) for n in nodes if (b := geo.world_box(design, n)) is not None]


def safety(design) -> list[Finding]:
    found: list[Finding] = []
    parts = geo.solids(design)
    props = [n for n in parts if _PROP.search(_words(n)) and not _GUARD.search(_words(n))]
    guards = _boxes(design, [n for n in parts if _GUARD.search(geo.text(n))])
    for n, b in _boxes(design, props):
        if not any(_encloses(g, b) for _, g in guards):
            found.append(Finding("warn", "safety.prop", n.path, "propeller disc has no guard around it",
                                 kind="estimate",
                                 hint="add a guard or duct part enclosing the disc (source: ISO 12100 "
                                      "guarding of moving parts)"))
    for n in parts:
        if _LITHIUM.search(_words(n)):
            found.append(Finding("warn", "safety.lithium", n.path,
                                 "lithium pack: charge on a fireproof surface, never unattended; "
                                 "protect it from puncture and crushing", kind="datasheet",
                                 hint="mount it in a rigid enclosure away from moving parts (source: "
                                      "IEC 62133-2, UN 38.3)"))
            break
    for n in moving(design):
        j = n.joint
        if j.get("effort") is None:
            continue
        try:
            effort, spans = abs(float(j["effort"])), _spans(j)
        except (TypeError, ValueError):  # one joint whose numbers cannot be read must not hide the other hazards
            found.append(Finding("warn", "safety.skipped", n.path,
                                 "joint effort or range is not a number: stored energy not estimated"))
            continue
        if not spans:
            continue
        label, span = max(spans, key=lambda t: t[1])
        e = effort * span
        if e > STORED_J:
            found.append(Finding("warn", "safety.stored", n.path,
                                 f"joint can do {e:.1f} J over its range" + (f" ({label})" if label else ""),
                                 value=round(e, 2), limit=STORED_J, unit="J", kind="estimate",
                                 hint="lower the effort limit or shorten the range, or guard the swept "
                                      "volume (source: effort x range, the most work the joint can do; the "
                                      "10 J limit is this check's own, an estimate: ISO 12100 names the "
                                      "hazard and gives no number)"))
    for what, fn in (("pinch points", _pinch), ("moving energy", _energy)):
        try:
            found += fn(design)
        except (Exception, SystemExit) as e:  # retain the other hazard findings
            found.append(_crashed(what, e))
    return found


def _crashed(what, error):
    return Finding("error", "check.crashed", "", f"safety: {what}: {type(error).__name__}: {error}",
                   hint="reproduce with `anyshape check --only safety`")


def _spans(j: dict) -> list[tuple[str, float]]:
    """(motion, range) for each motion of a joint that has both limits: radians for a turn, metres for
    a slide. A cylindrical, planar or ball joint has several motions and gives its limits as lists."""
    from ..sim.kinematics import ELEMENTS
    kind = j.get("kind")
    els = ELEMENTS.get(kind) or (("slide" if kind == "slider" else "hinge", "z", ""),)

    def seq(x):
        return list(x) if isinstance(x, (list, tuple)) else [x] * len(els)
    out = []
    for (typ, _, label), lo, hi in zip(els, seq(j.get("lo")), seq(j.get("hi"))):
        if lo is None or hi is None:
            continue
        span = abs(float(hi) - float(lo))
        out.append((label, span / 1000.0 if typ == "slide" else math.radians(span)))
    return out


# mm: a finger is crushed in a gap under 25 mm (ISO 13854 table 1, finger 25 mm); a slot of 4 mm or
# less admits no fingertip (ISO 13857 table 4, opening e <= 4 mm), which is the other standard
FINGER = (4.0, 25.0)
# faces of one part times faces of the other. Over this the pinch sweep reads the pair on its two
# tessellations (`near.gap`, within 0.2 mm) and not exactly: the exact distance tries every face and
# edge of one against every one of the other whose boxes overlap, and a 223 face gear inside the box
# of a 57 face body took 23 s a pose, an 8 face wheel beside that body 0.1 s (measured, docs/review/speed.md)
HEAVY = 400
MOVING_J = 4.0


def _box(c, w) -> tuple:
    import numpy as np
    p = (w[:3, :3] @ c.T).T + w[:3, 3]
    return p.min(axis=0), p.max(axis=0)


def _pinch(design, steps: int = 12) -> list[Finding]:
    """A pair on different links whose gap is wide enough for a finger (over 4 mm) at one pose and
    narrower than one (under 25 mm) at another.

    Each joint is swept alone through its range, except the joints of a closed loop (a part with meta
    close=): those move together, so the loop's driver (its joint with an effort or velocity, else its
    first) is swept and the rest are solved at each pose to keep every closure shut; a pose the loop
    cannot reach is not read. A part held inside another on its own link (a servo in the pocket of
    its arm link) is reached only through its holder's opening: its gap is no pinch where the holder's
    own gap at that pose admits no finger (4 mm or less); the holder's gap is judged as a pair itself.

    A pair that touches at every pose (a lid and its box at the hinge line, the halves of a pair of
    pliers) reads 0 mm throughout, so on a hinge with stops it is read again at the moving part's far
    vertices, over half its reach from the joint's axis and level with the other part along it: a jaw
    that shuts there (to 4 mm or less) is a pinch.

    ponytail: far vertices, not the far surface: a round jaw with few vertices is read at its seams.
    Trigger: a curved lid reads wide where it shuts. Upgrade: sample its far faces. A loop's own links
    (a scissor at a pinned joint) get no far-edge reading."""
    import numpy as np
    from ..sim import kinematics as K
    k = K.structure(design)
    corners = {x.path: c for x in design.leaves() if x.shape_key is not None
               and (c := K._corners(design, x)) is not None}
    built = {p: K.mat(design.node(p).world) for p in corners}
    holder = _holders(k, corners, built)
    closures = _closures(design, k)
    looped = set().union(*(lj for _, _, _, _, lj in closures)) if closures else set()
    sweeps = []  # (joint swept, [(q, {joint: value} or None)], moved paths, note, loop links move apart)
    loop_done = False
    for jd in K.joints(design):
        if jd.get("leader") or jd["path"] in k.elements and len(k.elements[jd["path"]]) > 1:
            continue
        try:
            info = k.joint(jd["path"])
        except KeyError:  # a joint the kinematics cannot move is reported by `motion`
            continue
        if info.path in looped:
            if loop_done:
                continue
            loop_done = True
            try:
                drv, poses = _loop_poses(k, closures, looped, steps)
            except Exception:  # noqa: BLE001  an unsolvable loop falls back to turning each joint alone
                drv, poses = None, []
            if sum(v is not None for _, v in poses) >= 2:
                moved = set().union(*(k.carried(j) for j in looped))
                sweeps.append((drv, poses, moved, " (the loop solved at that pose)", True))
                continue
            for p in sorted(looped):  # the loop does not solve: each joint alone, said to be indicative
                if p in k.joints and not k.joints[p].leader:
                    lo, hi = k.joints[p].range()
                    sweeps.append((k.joints[p], [(float(q), {p: float(q)}) for q in np.linspace(lo, hi, steps + 1)],
                                   k.carried(p), "; the loop did not solve, so this turns one joint alone and the "
                                   "pose may never occur: indicative", False))
            continue
        lo, hi = info.range()
        sweeps.append((info, [(float(q), {info.path: float(q)}) for q in np.linspace(lo, hi, steps + 1)],
                       k.carried(info.path), "", False))
    out: list[Finding] = []
    memo: dict = {}  # face counts and triangles of the parts read on their tessellations, for every sweep
    for info, poses, moved, note, cross in sweeps:
        try:
            gaps = _gaps(design, k, poses, moved, corners, built, cross, memo)
        except (Exception, SystemExit) as e:
            out.append(_crashed(f"pinch gaps at {info.path}", e))
            continue
        cands = [(pa, pb, gs, False) for (pa, pb), gs in gaps.items()]
        if not cross and info.kind == "revolute":  # a hinge with stops; a wheel or rotor spins, it shuts on nothing
            touch = [pair for pair, gs in gaps.items() if max(x[1] for x in gs) <= 1.0]
            try:
                cands += [(pa, pb, gs, True) for (pa, pb), gs in _jaws(design, info, poses, touch, corners, built).items()]
            except (Exception, SystemExit) as e:
                out.append(_crashed(f"jaw sweep at {info.path}", e))
        for pa, pb, gs, jaw in cands:
            q, d = min(gs, key=lambda t: t[1])
            wide = max(x[1] for x in gs)  # exact up to 25 mm, a lower bound (the boxes' gap) beyond
            # a finger enters where the gap is over 4 mm and is trapped where it is under 25 mm: a gap
            # that closes all the way (a jaw, a lid, an arm folding onto its base) crushes it, so the
            # narrowest pose need not itself lie within 4 to 25 mm. A jaw's far edge counts where it
            # shuts (4 mm or less): one that only nears b may have a wall between them
            if not (d <= (FINGER[0] if jaw else FINGER[1]) and wide >= FINGER[0] and wide > d + 1.0):
                continue
            ha, hb = holder.get(pa, pa), holder.get(pb, pb)
            if (ha, hb) != (pa, pb):  # reached only through the holders' opening: is it shut at that pose?
                shut = dict(gaps.get((ha, hb)) or gaps.get((hb, ha)) or [])
                if shut.get(q, math.inf) <= FINGER[0]:
                    continue
            what = (f"far edge shuts on {pb} to {d:.1f} mm" if jaw else f"gap to {pb} closes to {d:.1f} mm"
                    + (" (read on the two meshes, within 0.2 mm)" if _heavy(design, pa, pb, memo) else ""))
            out.append(Finding("warn", "safety.pinch", pa,
                               f"{what} when {info.path} is {q:g} {info.unit}{note}, "
                               f"from {wide:.0f} mm or more elsewhere in its range"
                               + (", though the two touch at the hinge" if jaw else ""),
                               value=round(d, 1), limit=FINGER[1], unit="mm", kind="estimate",
                               hint="keep the gap over 25 mm or under 4 mm through the range, or "
                                    "guard it (source: ISO 13854 table 1, finger 25 mm; ISO 13857 table 4, "
                                    "a 4 mm slot admits no fingertip)"))
    return out


def _jaws(design, info, poses, pairs, corners, built) -> dict:
    """{(a, b): [(q, mm)]} for pairs that touch at every pose, as a lid and its box do at the hinge
    line: the least distance from a's far vertices (over half its reach from the joint's axis) to b, so a
    lid or a jaw that shuts on b is read at its far edge, where a finger is caught."""
    import numpy as np
    from build123d import Compound, Vertex
    from .geo import _dist
    o, z = info.world[:3, 3], info.world[:3, 2]
    out = {}
    for a, b in pairs:
        v = np.array([(p.X, p.Y, p.Z) for p in design.shape(design.node(a)).vertices()], float)
        if not len(v):
            continue
        pts = (built[a][:3, :3] @ v.T).T + built[a][:3, 3]
        rel = pts - o
        r = np.linalg.norm(rel - np.outer(rel @ z, z), axis=1)
        if r.max() < FINGER[1]:  # reaches under a finger's width from its axis (a link rolling on its own
            continue  # axis): its corners turn past b, they close no opening a finger is in
        # far from the axis, and level with b along it: a jaw shuts on what lies beside it in its plane
        # of turn, not on the end of the link it rolls on
        hb = (corners[b] @ built[b][:3, :3].T + built[b][:3, 3] - o) @ z
        far = pts[(r >= 0.5 * r.max()) & (rel @ z >= hb.min() - 0.5) & (rel @ z <= hb.max() + 0.5)]
        if not len(far):
            continue
        sb = design.world_shape(design.node(b)).wrapped
        gs = []
        for q, _ in poses:
            g = info.turn(q - info.value)
            p = (g[:3, :3] @ far.T).T + g[:3, 3]
            gs.append((q, _dist(Compound([Vertex(*x) for x in p]).wrapped, sb)))
        out[(a, b)] = gs
    return out


def _heavy(design, a: str, b: str, memo: dict) -> bool:
    """Whether a pair has too many faces to be measured exactly at every pose (`HEAVY`)."""
    def faces(p):
        n = design.node(p)
        if ("faces", n.shape_key) not in memo:
            from ..core.mesh import faces as of
            memo["faces", n.shape_key] = len(of(design.shape(n)))
        return memo["faces", n.shape_key]
    return faces(a) * faces(b) > HEAVY


def _tris(design, p: str, memo: dict):
    n = design.node(p)
    if ("tris", n.shape_key) not in memo:
        from .near import Tris
        m = design.mesh(n)
        memo["tris", n.shape_key] = Tris(m.positions, m.triangles)
    return memo["tris", n.shape_key]


def _gaps(design, k, poses, moved, corners, built, cross: bool = False, memo: dict | None = None) -> dict:
    """{(moving path, other path): [(q, mm)]} over the poses: every moving leaf against every leaf
    that stays and, with `cross` (a loop, whose links move against each other), against every moving
    leaf on another link. Boxes first: a box gap is never more than the true gap, so a pair is measured
    only under 25 mm: exactly, or on its two tessellations where it is `_heavy`, and those read
    27 mm for anything more."""
    import numpy as np
    from ..sim import kinematics as K
    from .geo import _dist
    from .near import gap
    memo = {} if memo is None else memo
    reach = FINGER[1] + 2.0  # over 25 mm and over the 1 mm a gap must close by: all a finding asks of a wide pose
    mov = [p for p in corners if p in moved]
    sta = [p for p in corners if p not in moved]
    cross = [(a, b) for i, a in enumerate(mov) for b in mov[i + 1:] if k.link_of[a] != k.link_of[b]] if cross else []
    # every pair's box gap at a pose is one array operation: a chain of N links swept joint by joint
    # was N^3 calls of `_gap` (400 joints: minutes; docs/review/speed.md)
    fl, fh = _moved_boxes(_stack([corners[p] for p in sta]), [built[p] for p in sta])
    cm = _stack([corners[p] for p in mov])
    wm = np.array([built[p] for p in mov], float).reshape(-1, 4, 4)
    ca = np.array([mov.index(a) for a, _ in cross], int)
    cb = np.array([mov.index(b) for _, b in cross], int)
    sb: dict = {}
    near = _Near(fl, fh, FINGER[1])
    table: list = []  # (q, moving boxes (mins, maxes), box gaps of the cross pairs)
    exact: dict = {}  # (i, j) or ("x", n) -> {pose index: mm}, the pairs under 25 mm by their boxes
    for q, values in poses:
        if values is None:
            continue
        if len(values) == 1:  # one joint alone: the carried parts turn as one, no full walk of the tree
            (j, v), = values.items()
            info = k.joints[j]
            g = info.turn(v - info.value)
            ws = g @ wm
        else:
            allw = k.worlds(values)
            ws = [allw[p] for p in mov]
        ml, mh = _moved_boxes(cm, ws)
        t = len(table)
        ii, jj = near(ml, mh)  # broad phase: only pairs whose boxes come within 25 mm on one axis
        gm = _pair_gaps(ml[ii], mh[ii], fl[jj], fh[jj])
        gx = np.linalg.norm(np.maximum(0.0, np.maximum(ml[ca] - mh[cb], ml[cb] - mh[ca])), axis=-1) if len(ca) else np.zeros(0)
        table.append((q, (ml, mh), gx))
        shp: dict = {}

        def moved_shape(i):
            if i not in shp:
                shp[i] = design.shape(design.node(mov[i])).moved(K._loc(ws[i])).wrapped
            return shp[i]

        for i, j in zip(ii[gm <= FINGER[1]], jj[gm <= FINGER[1]]):
            i, b = int(i), sta[j]
            if _heavy(design, mov[i], b, memo):
                d = gap(_tris(design, mov[i], memo), ws[i], _tris(design, b, memo), built[b], reach)
            else:
                if b not in sb:
                    sb[b] = design.world_shape(design.node(b)).wrapped
                d = _dist(moved_shape(i), sb[b])
            exact.setdefault((i, int(j)), {})[t] = d
        for n in np.nonzero(gx <= FINGER[1])[0]:
            i, j = int(ca[n]), int(cb[n])
            exact.setdefault(("x", int(n)), {})[t] = (
                gap(_tris(design, mov[i], memo), ws[i], _tris(design, mov[j], memo), ws[j], reach)
                if _heavy(design, mov[i], mov[j], memo) else _dist(moved_shape(i), moved_shape(j)))
    # a pair over 25 mm apart by its boxes at every pose is never a finding (one needs under 25 mm
    # somewhere): only pairs that come near are kept, in the order of the full walk
    gaps: dict = {}
    for key in sorted((x for x in exact if x[0] != "x")) + sorted(x for x in exact if x[0] == "x"):
        got = exact[key]
        if key[0] == "x":
            pair, col = (mov[ca[key[1]]], mov[cb[key[1]]]), (lambda r, n=key[1]: r[2][n])
        else:
            pair, col = (mov[key[0]], sta[key[1]]), (lambda r, i=key[0], j=key[1]: _pair_gaps(
                r[1][0][i:i + 1], r[1][1][i:i + 1], fl[j:j + 1], fh[j:j + 1])[0])
        gaps[pair] = [(r[0], got[t] if t in got else float(col(r))) for t, r in enumerate(table)]
    return gaps


def _stack(cs: list):
    """Corner sets as one n x k x 3 array when they are all k points (the usual 8), else the list."""
    import numpy as np
    return np.asarray(cs, float) if cs and len({c.shape for c in cs}) == 1 else cs


def _moved_boxes(cs, ws):
    """(mins, maxes), n x 3 each, of each corner set `cs[i]` moved by the 4 x 4 `ws[i]`."""
    import numpy as np
    if not len(cs):
        return np.zeros((0, 3)), np.zeros((0, 3))
    if isinstance(cs, np.ndarray):
        w = np.asarray(ws, float)
        p = np.einsum("nij,nkj->nki", w[:, :3, :3], cs) + w[:, None, :3, 3]
        return p.min(axis=1), p.max(axis=1)
    b = [_box(c, w) for c, w in zip(cs, ws)]
    return np.array([x[0] for x in b]), np.array([x[1] for x in b])


def _box_gaps(al, ah, bl, bh):
    """The `_gap` of every box a against every box b, len(a) x len(b)."""
    import numpy as np
    return np.linalg.norm(np.maximum(0.0, np.maximum(al[:, None] - bh[None], bl[None] - ah[:, None])), axis=-1)


def _pair_gaps(al, ah, bl, bh):
    """The `_gap` of box a[n] against box b[n], for each n: the same arithmetic as `_box_gaps`."""
    import numpy as np
    return np.linalg.norm(np.maximum(0.0, np.maximum(al - bh, bl - ah)), axis=-1)


class _Near:
    """Broad phase of the pinch sweep: sort and sweep on one axis. The staying boxes are sorted once a
    sweep on each axis; at each pose the axis with the fewest overlaps (within `r`) is swept, and only
    those (moving, staying) pairs get the full box gap. A box gap within `r` is within `r` on every
    axis, so no pair under `r` is missed. Staying boxes longer than 4 times the median along the axis
    (a base plate) are paired with every moving box, so one long box does not widen every window."""

    def __init__(self, fl, fh, r: float):
        import numpy as np
        self.r = float(r) + 1e-6  # a margin over rounding in the norm
        self.n = len(fl)
        self.axes = []
        for a in range(3 if self.n else 0):
            ext = fh[:, a] - fl[:, a]
            long_ = ext > max(4.0 * float(np.median(ext)), self.r)
            short = np.nonzero(~long_)[0]
            o = short[np.argsort(fl[short, a], kind="stable")]
            self.axes.append((a, o, fl[o, a], float(ext[short].max()) if len(short) else 0.0,
                              np.nonzero(long_)[0], np.sort(fl[:, a]), np.sort(fh[:, a])))

    def __call__(self, ml, mh):
        import numpy as np
        m = len(ml)
        if not m or not self.n:
            return np.zeros(0, int), np.zeros(0, int)
        lo, hi = ml - self.r, mh + self.r
        # on each axis the pairs that overlap within r number #(fl <= hi) - #(fh < lo): pick the fewest
        best = min(self.axes, key=lambda x: int((np.searchsorted(x[5], hi[:, x[0]], "right")
                                                 - np.searchsorted(x[6], lo[:, x[0]], "left")).sum()))
        a, o, fls, span, long_ = best[:5]
        s = np.searchsorted(fls, lo[:, a] - span, "left")
        e = np.searchsorted(fls, hi[:, a], "right")
        cnt = np.maximum(e - s, 0)
        ii = np.repeat(np.arange(m), cnt)
        jj = o[np.arange(int(cnt.sum())) - np.repeat(np.cumsum(cnt) - cnt, cnt) + np.repeat(s, cnt)]
        if len(long_):
            ii = np.concatenate([ii, np.repeat(np.arange(m), len(long_))])
            jj = np.concatenate([jj, np.tile(long_, m)])
        return ii, jj


def _holders(k, corners, built, tol: float = 0.01) -> dict:
    """{part: the smallest other part on its own link whose box holds its box}, each box read in the
    holder's own frame (a servo in its link's pocket)."""
    import numpy as np
    out = {}
    by_link: dict = {}
    for p in corners:
        by_link.setdefault(k.link_of.get(p), []).append(p)
    for group in by_link.values():
        if len(group) < 2:
            continue
        size = {p: float(np.prod(np.ptp(corners[p], axis=0))) for p in group}
        for a in group:
            best = None
            for h in group:
                if h == a or size[h] <= size[a]:
                    continue
                inv = np.linalg.inv(built[h]) @ built[a]
                pts = (inv[:3, :3] @ corners[a].T).T + inv[:3, 3]
                lo, hi = corners[h].min(axis=0), corners[h].max(axis=0)
                if (pts >= lo - tol).all() and (pts <= hi + tol).all() and (best is None or size[h] < size[best]):
                    best = h
            if best is not None:
                out[a] = best
    return out


def _closures(design, k) -> list:
    """[(node, its point (4,), other, the same point in other's frame (4,), the loop's joints)] for each
    closure (meta close=, `anyshape/sim/loops.py`): the two points meet at the built pose and must meet
    at every pose the loop takes. The loop's joints are those that move one end and not the other."""
    import numpy as np
    from ..sim import kinematics as K
    from ..sim import loops
    out = []
    for n in k.order:
        c = (n.meta or {}).get("close")
        if not c or not isinstance(c, (list, tuple)) or len(c) != 2:
            continue
        o = loops._other(design, n, str(c[0]))
        wn, wo = K.mat(n.world), K.mat(o.world)
        p = wn @ np.array([*loops._point(n, c[1]), 1.0])
        lj = set(k.chain(n.path)) ^ set(k.chain(o.path))
        if lj:
            out.append((n.path, np.linalg.inv(wn) @ p, o.path, np.linalg.inv(wo) @ p, lj))
    return out


def _loop_poses(k, closures, looped, steps: int, tol_mm: float = 0.05):
    """The loop's driver and [(its value, {joint: value} or None)] at `steps` + 1 values over its
    range: the other loop joints solved (damped Gauss-Newton, numerical Jacobian, within their limits)
    so every closure meets to `tol_mm`, continued in steps of at most 5 deg or 5 mm out from the built
    pose so the loop stays on its built branch. None where the loop cannot reach that value."""
    import numpy as np
    from ..sim.kinematics import _limits
    free = [p for p in sorted(looped) if p in k.joints and not k.joints[p].leader]
    acts = [p for p in free if k.joints[p].effort is not None or k.joints[p].velocity is not None]
    drv = k.joints[(acts or free)[0]]
    rest = [p for p in free if p != drv.path]
    lims = [_limits(k.joints[p]) for p in rest]

    def resid(vals):
        w = k.worlds(vals)
        return np.concatenate([(w[a] @ pa - w[b] @ pb)[:3] for a, pa, b, pb, _ in closures])

    def solve(vals, x):
        for _ in range(40):
            r = resid({**vals, **dict(zip(rest, x))})
            if float(np.linalg.norm(r)) <= tol_mm or not rest:
                break
            J = np.empty((len(r), len(rest)))
            for i in range(len(rest)):
                y = x.copy()
                y[i] += 1e-4
                J[:, i] = (resid({**vals, **dict(zip(rest, y))}) - r) / 1e-4
            JJ = J.T @ J
            dx = -np.linalg.solve(JJ + (1e-6 * np.trace(JJ) + 1e-12) * np.eye(len(rest)), J.T @ r)
            big = float(np.abs(dx).max())
            if big > 10.0:
                dx *= 10.0 / big
            x = np.clip(x + dx, [a for a, _ in lims], [b for _, b in lims])
        err = float(np.linalg.norm(resid({**vals, **dict(zip(rest, x))})))
        return x, err

    lo, hi = drv.range()
    grid = [float(q) for q in np.linspace(lo, hi, steps + 1)]
    found: dict = {}
    x0 = np.array([k.joints[p].value for p in rest], float)
    for run in (sorted(q for q in grid if q >= drv.value), sorted((q for q in grid if q < drv.value), reverse=True)):
        at, x = drv.value, x0.copy()
        for q in run:
            n = max(1, int(math.ceil(abs(q - at) / 5.0)))
            ok = True
            for v in np.linspace(at, q, n + 1)[1:]:
                x, err = solve({drv.path: float(v)}, x)
                if err > tol_mm:
                    ok = False
                    break
            if not ok:  # the loop locks here (a dead point, a limit): beyond it is out of reach too
                break
            found[q] = {drv.path: q, **{p: float(v) for p, v in zip(rest, x)}}
            at = q
    return drv, [(q, found.get(q)) for q in grid]


def _energy(design) -> list[Finding]:
    """Kinetic energy of what a joint carries at its stated velocity, over 4 J: 0.5 I w^2 about the
    joint's axis (0.5 m v^2 for a slider), I being the inertia the simulator gives that joint: each
    carried part's own inertia and its mass at its distance from the axis. A rotor balanced on its
    axis (a flywheel, a wheel, a propeller) has all of its energy in the first term."""
    from ..sim import kinematics as K
    from ..sim.mjcf import axis_inertias
    todo = [n for n in moving(design) if n.joint.get("velocity") is not None
            and n.joint.get("kind") in ("revolute", "continuous", "slider")]
    if not todo:
        return []
    k, frames = K.structure(design), K.link_frames(design)
    masses = {name: K.link_mass(design, link, frames[name]) for name, link in k.links.items()}
    inertia = axis_inertias(design, masses, frames)  # kg*m^2 about each joint's axis, kg for a slider
    out: list[Finding] = []
    for n in todo:
        try:
            info, v = k.joint(n.path), abs(float(n.joint["velocity"]))
        except (KeyError, TypeError, ValueError):  # a joint of several motions, or a velocity that is no number
            continue
        if info.path not in inertia or not math.isfinite(v):
            continue
        speed = v / 1000.0 if info.kind == "slider" else math.radians(v)
        e = 0.5 * inertia[info.path] * speed ** 2
        if e > MOVING_J:
            how = "0.5 m v^2" if info.kind == "slider" else "0.5 I w^2 about the joint axis"
            out.append(Finding("warn", "safety.energy", n.path,
                               f"moving link carries {e:.1f} J at {v:g} {info.unit}/s",
                               value=round(e, 2), limit=MOVING_J, unit="J", kind="estimate",
                               hint="slow the joint, lighten the link or guard its swept volume "
                                    f"(source: {how}; the 4 J limit is this check's own, an estimate: "
                                    "ISO 12100 names the hazard and gives no number)"))
    return out
