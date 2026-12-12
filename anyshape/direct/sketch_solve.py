"""Sketch solver: a hand sketch made exact.

A sketch is points `[[x, y], ...]`, lines `[[a, b], ...]` between them (left out: each point to the
next, closed) and constraints. The drawn positions are the first guess. `solve` moves the points
until every constraint holds (scipy.optimize.least_squares, then Gauss-Newton steps of least norm,
so what no constraint moves stays put and the rest stays near where it was drawn), counts the degrees of freedom left (two per
point, less the rank of the constraints' Jacobian) and, when the constraints cannot all hold, names
a set of them that cannot, with no spare member: the conflict.

A constraint is an object or the same thing in words; indices count from 0:

    {"type": "coincident", "points": [0, 4]}           coincident 0 4
    {"type": "horizontal", "line": 0}                  horizontal 0      (or points: horizontal 0 1)
    {"type": "vertical", "line": 1}                    vertical 1
    {"type": "parallel", "lines": [0, 2]}              parallel 0 2
    {"type": "perpendicular", "lines": [0, 1]}         perpendicular 0 1
    {"type": "equal", "lines": [0, 2]}                 equal 0 2         (equal length)
    {"type": "distance", "line": 0, "value": 40}       distance 0 40     (points: distance 0 1 40)
    {"type": "angle", "lines": [0, 1], "value": 90}    angle 0 1 90      (degrees, counterclockwise from
                                                                          the first line; angle 0 30 is
                                                                          line 0 from +X)
    {"type": "fixed", "point": 0}                      fixed 0           (where drawn; fixed 0 10 5 at 10,5)

Constraints may also be one text, the words with commas between: "horizontal 0, distance 0 40".

Importing this module loads neither the geometry kernel nor scipy; `solve` loads numpy and scipy.

ponytail: the solve is local, from the drawn positions. Measured (tests/test_direct_sketch_solve.py):
200 polygons of 3 to 9 sides, every length and angle given, corners drawn up to 15 mm off on sides of
12 to 94 mm, all solved, about 1 ms each. A sketch that stops short (points drawn on one spot, a shape
drawn inside out) is tried again from three shaken starts, the same every build; what solves only
then leaves its free points up to the shake from where they were drawn, and one that never solves is
reported as a conflict. Upgrade: pull the free directions back to the drawing, and a global method
(solving rigid clusters one by one) for sketches drawn far from every solution.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

TOL = 1e-6  # mm: a constraint further off than this does not hold (the kernel's own linear tolerance)
POINTS_MAX = 1000
NUM_MAX = 1e6  # mm or degrees, as for every number of an op
# ponytail: the Jacobian is dense and its rank comes from one SVD; measured 400 constraints on 400
# points solve in well under a second. Past CONSTRAINTS_MAX the sketch is refused. Upgrade: a sparse
# Jacobian (least_squares jac_sparsity, tr_solver="lsmr") and a sparse QR for the rank.
CONSTRAINTS_MAX = 400
CORE_MAX = 40  # ponytail: the smallest conflict costs one solve per suspect; past this many all are named

# type -> the references it takes, as (key, how many); a line is one index, a pair is two
FORMS: dict[str, tuple] = {
    "coincident": (("points", 2),),
    "horizontal": (("line", 1), ("points", 2)),
    "vertical": (("line", 1), ("points", 2)),
    "parallel": (("lines", 2),),
    "perpendicular": (("lines", 2),),
    "equal": (("lines", 2),),
    "distance": (("line", 1), ("points", 2)),
    "angle": (("line", 1), ("lines", 2)),
    "fixed": (("point", 1),),
}
VALUED = ("distance", "angle")


class SketchError(ValueError):
    """A wrong sketch. `key` names the offending item, `expected` what it takes."""

    def __init__(self, key: str, expected: str, got: Any = None):
        self.key, self.expected, self.got = key, expected, got
        super().__init__(f"{key}: expected {expected}" + ("" if got is None else f", got {got!r}"))


@dataclass
class Solved:
    points: list  # [[x, y], ...] where the constraints hold (the least-squares point when they conflict)
    dof: int  # degrees of freedom left: 0 is fully constrained
    conflicts: list  # indices of constraints that cannot all hold; empty when the sketch solved
    residual: float  # the largest error left in any constraint, mm
    free: list  # indices of the points that can still move

    @property
    def ok(self) -> bool:
        return not self.conflicts


# -- checking ---------------------------------------------------------------------------------
def _number(v: Any, key: str, what: str = "a number") -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > NUM_MAX:
        raise SketchError(key, f"{what}, within {NUM_MAX:g}", v)
    return int(v) if v == int(v) else float(v)


def _index(v: Any, key: str, count: int, what: str) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v < count or v != int(v):
        raise SketchError(key, f"the index of a {what}, 0 to {count - 1}" if count else f"a {what}; the sketch has none", v)
    return int(v)


def _from_words(s: str, key: str) -> dict:
    words = s.split()
    kind = words[0].lower() if words else ""
    if kind not in FORMS:
        raise SketchError(key, f"one of {', '.join(FORMS)}", s)
    try:
        nums = [float(w) for w in words[1:]]
    except ValueError:
        raise SketchError(key, f"numbers after {kind}, like {example(kind)}", s) from None
    c: dict = {"type": kind}
    if kind in VALUED and nums:
        c["value"] = nums.pop()
    if kind == "fixed" and len(nums) == 3:
        c["at"] = [nums.pop(1), nums.pop(1)]
    form = next((f for f in FORMS[kind] if f[1] == len(nums)), None)
    if form is None or (kind in VALUED and "value" not in c):
        raise SketchError(key, f"words like {example(kind)}", s)
    c[form[0]] = nums[0] if form[1] == 1 else nums
    return c


def example(kind: str) -> str:
    """One constraint of this type in words."""
    return {"coincident": "coincident 0 4", "distance": "distance 0 40", "angle": "angle 0 1 90", "fixed": "fixed 0",
            "horizontal": "horizontal 0", "vertical": "vertical 1"}.get(kind, f"{kind} 0 2")


def clean(points: Any, lines: Any = None, constraints: Any = None) -> tuple[list, list, list]:
    """(points, lines, constraints) checked: numbers as numbers, each constraint as an object, every
    index pointing at something. Raises SketchError naming the item."""
    if not isinstance(points, list) or not 1 <= len(points) <= POINTS_MAX:
        raise SketchError("points", f"1 to {POINTS_MAX} [x, y] points",
                          f"{len(points)} points" if isinstance(points, list) else points)
    pts = []
    for i, p in enumerate(points):
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            raise SketchError(f"points[{i}]", "[x, y]", p)
        pts.append([_number(c, f"points[{i}]") for c in p])
    n = len(pts)
    if lines is None:
        lns = [[i, (i + 1) % n] for i in range(n)] if n > 2 else [[0, 1]] if n == 2 else []
    else:
        if not isinstance(lines, list) or len(lines) > 2 * POINTS_MAX:
            raise SketchError("lines", "a list of [a, b]: the two points each line joins", lines)
        lns = []
        for i, ln in enumerate(lines):
            if not isinstance(ln, (list, tuple)) or len(ln) != 2:
                raise SketchError(f"lines[{i}]", "[a, b]: the two points it joins", ln)
            a, b = (_index(v, f"lines[{i}]", n, "point") for v in ln)
            if a == b:
                raise SketchError(f"lines[{i}]", "two different points", list(ln))
            lns.append([a, b])
    if constraints is None:
        constraints = []
    if isinstance(constraints, str):  # "horizontal 0, distance 0 40": the words, with commas between
        constraints = [w for w in (w.strip() for w in constraints.split(",")) if w]
    if not isinstance(constraints, list) or len(constraints) > CONSTRAINTS_MAX:
        raise SketchError("constraints", f"a list of up to {CONSTRAINTS_MAX} constraints like \"{example('distance')}\"",
                          f"{len(constraints)} constraints" if isinstance(constraints, list) else constraints)
    cons = []
    for i, c in enumerate(constraints):
        key = f"constraints[{i}]"
        if isinstance(c, str):
            c = _from_words(c, key)
        if not isinstance(c, dict) or not isinstance(c.get("type"), str) or c["type"] not in FORMS:
            raise SketchError(key + ".type", f"one of {', '.join(FORMS)}", c.get("type") if isinstance(c, dict) else c)
        kind = c["type"]
        refs = [f for f in FORMS[kind] if f[0] in c]
        extra = set(c) - {"type", *(f[0] for f in refs[:1])} - ({"value"} if kind in VALUED else set()) \
            - ({"at"} if kind == "fixed" else set())
        if len(refs) != 1 or extra:
            takes = " or ".join(f[0] for f in FORMS[kind]) + (" and value" if kind in VALUED else "")
            raise SketchError(key, f"{takes}, like \"{example(kind)}\"", {k: v for k, v in c.items() if k != "type"})
        name, count = refs[0]
        what, size = ("line", len(lns)) if name in ("line", "lines") else ("point", n)
        if count == 1:
            ref: Any = _index(c[name], f"{key}.{name}", size, what)
        else:
            ref = c[name]
            if not isinstance(ref, (list, tuple)) or len(ref) != 2:
                raise SketchError(f"{key}.{name}", f"two {what} indices", ref)
            ref = [_index(v, f"{key}.{name}", size, what) for v in ref]
            if ref[0] == ref[1]:
                raise SketchError(f"{key}.{name}", f"two different {what}s", ref)
        out = {"type": kind, name: ref}
        if kind in VALUED:
            if "value" not in c:
                raise SketchError(f"{key}.value", "a number: mm" if kind == "distance" else "a number: degrees")
            out["value"] = _number(c["value"], f"{key}.value")
            if kind == "distance" and out["value"] <= 0:
                raise SketchError(f"{key}.value", "a distance > 0 (coincident joins two points)", c["value"])
        if "at" in c:
            if not isinstance(c["at"], (list, tuple)) or len(c["at"]) != 2:
                raise SketchError(f"{key}.at", "[x, y]", c["at"])
            out["at"] = [_number(v, f"{key}.at") for v in c["at"]]
        cons.append(out)
    return pts, lns, cons


def words(c: dict) -> str:
    """A checked constraint in words: `distance 0 40`. `clean` reads the same words back."""
    name = next(f[0] for f in FORMS[c["type"]] if f[0] in c)
    ref = c[name] if isinstance(c[name], list) else [c[name]]
    return " ".join([c["type"], *(f"{v:.12g}" for v in [*ref, *c.get("at", []), *([c["value"]] if "value" in c else [])])])


# -- the equations ----------------------------------------------------------------------------
def _terms(pts: list, lns: list, cons: list) -> tuple[list, list]:
    """(the points the constraints move, one term per constraint). A term is (type, a, b, c, d,
    value, scale): a to d are the places in the unknowns of the x of up to four points (y is the next;
    c and d are -1 when the constraint is on one segment), and scale brings an angle or a product
    of two lengths to millimetres at the drawn size."""
    used: dict[int, int] = {}

    def var(p: int) -> int:
        return 2 * used.setdefault(p, len(used))

    def length(a: int, b: int) -> float:
        return math.dist(pts[a], pts[b])

    terms = []
    for c in cons:
        kind = c["type"]
        if "point" in c:
            p = c["point"]
            terms.append((kind, var(p), 0, 0, 0, c.get("at", pts[p]), 1.0))
            continue
        segs = [lns[c["line"]]] if "line" in c else [lns[i] for i in c["lines"]] if "lines" in c else [c["points"]]
        (a, b), (p, q) = segs[0], segs[-1]
        scale = math.sqrt(length(a, b) * length(p, q)) or 1.0
        value = math.radians(c["value"]) if kind == "angle" else c.get("value", 0.0)
        two = len(segs) == 2
        terms.append((kind, var(a), var(b), var(p) if two else -1, var(q) if two else -1, value, scale))
    return list(used), terms


def _put(row: dict, a: int, b: int, gx: float, gy: float) -> None:
    """Add the gradient (gx, gy) with respect to the segment a -> b to a Jacobian row."""
    for v, g in ((a, -gx), (a + 1, -gy), (b, gx), (b + 1, gy)):
        row[v] = row.get(v, 0.0) + g


def _unit(x: float, y: float) -> tuple[float, float, float]:
    """(length, unit x, unit y); a zero vector gets a direction, so a point can leave the singular spot."""
    d = math.hypot(x, y)
    return (d, x / d, y / d) if d > 1e-12 else (d, 1.0, 0.0)


def _eval(x: Any, terms: list) -> tuple[list, list, list]:
    """(residuals, Jacobian rows as {unknown: slope}, the term each row belongs to)."""
    res: list = []
    rows: list = []
    own: list = []
    for i, (kind, a, b, c, d, value, s) in enumerate(terms):
        row: dict = {}
        if kind == "fixed":
            res += [x[a] - value[0], x[a + 1] - value[1]]
            rows += [{a: 1.0}, {a + 1: 1.0}]
            own += [i, i]
            continue
        ux, uy = x[b] - x[a], x[b + 1] - x[a + 1]
        vx, vy = (x[d] - x[c], x[d + 1] - x[c + 1]) if c >= 0 else (0.0, 0.0)
        if kind == "coincident":
            res += [ux, uy]
            rows += [{a: -1.0, b: 1.0}, {a + 1: -1.0, b + 1: 1.0}]
            own += [i, i]
            continue
        if kind == "horizontal":
            r = uy
            _put(row, a, b, 0.0, 1.0)
        elif kind == "vertical":
            r = ux
            _put(row, a, b, 1.0, 0.0)
        elif kind == "distance":
            ln, ex, ey = _unit(ux, uy)
            r = ln - value
            _put(row, a, b, ex, ey)
        elif kind == "equal":
            lu, ex, ey = _unit(ux, uy)
            lv, fx, fy = _unit(vx, vy)
            r = lu - lv
            _put(row, a, b, ex, ey)
            _put(row, c, d, -fx, -fy)
        elif kind == "parallel":
            r = (ux * vy - uy * vx) / s
            _put(row, a, b, vy / s, -vx / s)
            _put(row, c, d, -uy / s, ux / s)
        elif kind == "perpendicular":
            r = (ux * vx + uy * vy) / s
            _put(row, a, b, vx / s, vy / s)
            _put(row, c, d, ux / s, uy / s)
        else:  # angle: of the one line from +X, or from the first line to the second
            uu, vv = ux * ux + uy * uy, vx * vx + vy * vy
            if c < 0:
                phi = math.atan2(uy, ux)
                if uu > 1e-24:
                    _put(row, a, b, -s * uy / uu, s * ux / uu)
            else:
                phi = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
                if uu > 1e-24 and vv > 1e-24:
                    _put(row, a, b, s * uy / uu, -s * ux / uu)
                    _put(row, c, d, -s * vy / vv, s * vx / vv)
            r = s * math.remainder(phi - value, 2 * math.pi)
        res.append(r)
        rows.append(row)
        own.append(i)
    return res, rows, own


def _fit(x0: Any, terms: list, anchor: float = 0.0) -> tuple[Any, Any, Any, list]:
    """The point near the drawn one where the terms hold best: (x, residuals, Jacobian, owners).
    `anchor` ties every unknown to its drawn value by that weight: constraints that conflict leave
    the free directions without a pull, and the fit would wander along them."""
    import numpy as np
    from scipy.optimize import least_squares
    n = len(x0)

    def both(x: Any) -> tuple[Any, Any, list]:
        res, rows, own = _eval(x, terms)
        m = len(res)
        jac = np.zeros((m + n if anchor else m, n))
        for i, row in enumerate(rows):
            for v, g in row.items():
                jac[i, v] = g
        if anchor:
            jac[m:] = anchor * np.eye(n)
            return np.concatenate([res, anchor * (x - x0)]), jac, own
        return np.array(res), jac, own

    fit = least_squares(lambda x: both(x)[0], x0, jac=lambda x: both(x)[1], method="trf",
                        xtol=1e-14, ftol=1e-14, gtol=1e-14, max_nfev=200)
    x = fit.x
    res, jac, own = both(x)
    if anchor:
        return x, res[:len(own)], jac[:len(own)], own
    for _ in range(8):  # to the last digit: Gauss-Newton steps of least norm, kept while they help
        if not len(res) or np.abs(res).max() < 1e-13:
            break
        step = x - np.linalg.lstsq(jac, res, rcond=None)[0]
        res2, jac2, _ = both(step)
        if not np.abs(res2).max() < np.abs(res).max():
            break
        x, res, jac = step, res2, jac2
    return x, res, jac, own


def solve(points: Any, lines: Any = None, constraints: Any = None) -> Solved:
    """The sketch with its constraints holding, from the drawn positions."""
    pts, lns, cons = clean(points, lines, constraints)
    if not cons:
        return Solved(pts, 2 * len(pts), [], 0.0, list(range(len(pts))))
    import numpy as np
    used, terms = _terms(pts, lns, cons)
    x0 = np.array([pts[p] for p in used], dtype=float).ravel()

    def worst(res: Any, own: list, count: int) -> list:
        out = [0.0] * count
        for r, i in zip(res, own):
            out[i] = max(out[i], abs(float(r)))
        return out

    def holds(idx: list) -> bool:
        _x, res, _j, _o = _fit(x0, [terms[i] for i in idx])
        return not len(res) or float(np.abs(res).max()) <= TOL

    x, res, jac, own = _fit(x0, terms)
    err = worst(res, own, len(cons))
    if max(err) > TOL:  # stuck, or truly impossible: three more starts, shaken a little further each time
        rng = np.random.default_rng(0)  # the same shake every build
        size = max([1.0, float(np.ptp(x0.reshape(-1, 2), axis=0).max())] + [abs(c["value"]) for c in cons if c["type"] == "distance"])
        for shake in (0.01, 0.05, 0.2):
            again = _fit(x0 + rng.normal(0.0, shake * size, len(x0)), terms)
            if max(worst(again[1], again[3], len(cons))) <= TOL:
                x, res, jac, own = again
                err = worst(res, own, len(cons))
                break
    conflicts: list = []
    if max(err) > TOL:
        # At a least-squares point the gradients of the constraints still in error cancel each
        # other (J^T r = 0), so those are a set that cannot all hold. A deletion filter then drops
        # each one the conflict survives without, the least in error first: what is left is a set
        # with no spare member, and it keeps the constraints that contradict each other outright.
        conflicts = [i for i, e in enumerate(err) if e > max(TOL, 1e-3 * max(err))]
        if holds(conflicts):  # a local minimum spread the error wrongly: search them all
            conflicts = list(range(len(cons)))
        if len(conflicts) <= CORE_MAX:
            for i in sorted(conflicts, key=lambda i: err[i]):
                rest = [j for j in conflicts if j != i]
                if rest and not holds(rest):
                    conflicts = rest
        x, res, jac, own = _fit(x0, terms, anchor=1e-3)  # the nearest miss, to show
        err = worst(res, own, len(cons))
    _u, sv, vt = np.linalg.svd(jac)
    rank = int((sv > 1e-7).sum())
    slack = (vt[rank:] ** 2).sum(axis=0)  # how far each unknown reaches into the directions nothing holds
    free = set(range(len(pts))) - set(used)
    out = [list(p) for p in pts]
    for k, p in enumerate(used):
        out[p] = [float(x[2 * k]), float(x[2 * k + 1])]
        if slack[2 * k] + slack[2 * k + 1] > 1e-12:
            free.add(p)
    return Solved(out, 2 * len(pts) - rank, conflicts, float(max(err)), sorted(free))


# -- what a rough drawing means ----------------------------------------------------------------
INFER_DEG = 5.0  # estimate: a line drawn within this of level, upright or square to its neighbour is meant so
INFER_NEAR = 0.03  # estimate: two points nearer than this share of the sketch's size are meant as one


def infer(points: Any, lines: Any = None, constraints: Any = None, anchor: bool = True) -> list:
    """The constraints a hand drawing means and does not have yet, as checked objects: horizontal
    and vertical for a line within INFER_DEG of an axis, perpendicular for two lines at a corner
    within INFER_DEG of square (unless the axes already say so), coincident for two points drawn on
    one spot, and with `anchor` the first point fixed where it was put, so dimensions can pin the rest."""
    pts, lns, cons = clean(points, lines, constraints)
    have = {words(c) for c in cons}
    out: list = []

    def add(c: dict) -> None:
        w = words(c)
        if w not in have:
            have.add(w)
            out.append(c)

    def has(kind: str, key: str, ref: Any) -> bool:
        return any(c["type"] == kind and c.get(key) == ref for c in cons + out)

    if anchor and pts and not any(c["type"] == "fixed" for c in cons):
        add({"type": "fixed", "point": 0})
    size = max([max(p[k] for p in pts) - min(p[k] for p in pts) for k in (0, 1)] + [1e-9])
    joined = {frozenset(ln) for ln in lns}
    for a in range(len(pts)):
        for b in range(a + 1, len(pts)):
            if math.dist(pts[a], pts[b]) <= INFER_NEAR * size and frozenset((a, b)) not in joined \
                    and not has("coincident", "points", [b, a]):
                add({"type": "coincident", "points": [a, b]})
    lim = math.sin(math.radians(INFER_DEG))
    axis: dict[int, str] = {c["line"]: c["type"] for c in cons if c["type"] in ("horizontal", "vertical") and "line" in c}
    unit = []
    for i, (a, b) in enumerate(lns):
        d, ux, uy = _unit(pts[b][0] - pts[a][0], pts[b][1] - pts[a][1])
        unit.append((ux, uy) if d > INFER_NEAR * size else None)
        if unit[i] and i not in axis and (abs(uy) <= lim or abs(ux) <= lim):
            axis[i] = "horizontal" if abs(uy) <= lim else "vertical"
            add({"type": axis[i], "line": i})
    at: dict[int, list] = {}  # point -> the lines that end on it: only lines that meet make a corner
    for i, ln in enumerate(lns):
        for p in ln:
            at.setdefault(p, []).append(i)
    said = {tuple(sorted(c["lines"])) for c in cons if c["type"] == "perpendicular"}
    for i, j in sorted({(i, j) for meet in at.values() for i in meet for j in meet if i < j} - said):
        if unit[i] and unit[j] and not (i in axis and j in axis) \
                and abs(unit[i][0] * unit[j][0] + unit[i][1] * unit[j][1]) <= lim:
            add({"type": "perpendicular", "lines": [i, j]})
    return out


def state(s: Solved) -> str:
    """The sketch in the words a person sees: conflict, fully defined or under-defined."""
    return "conflict" if s.conflicts else "fully defined" if s.dof == 0 else "under-defined"


# -- the outline ------------------------------------------------------------------------------
def crossing(points: list, lines: Any = None) -> tuple | None:
    """The first two lines that cross away from their ends, as (line, line, [x, y]); None when no
    two do. Lines that only meet at a corner do not cross."""
    import numpy as np
    pts, lns, _ = clean(points, lines)
    if len(lns) < 2:
        return None
    p, ln = np.array(pts, dtype=float), np.array(lns)
    a, b = p[ln[:, 0]], p[ln[:, 1]]
    d = b - a
    eps = 1e-9 * max(1.0, float(np.ptp(p, axis=0).max()) ** 2)  # an end this near the other line touches it

    def cross(u: Any, v: Any) -> Any:
        return u[..., 0] * v[..., 1] - u[..., 1] * v[..., 0]

    for i in range(len(lns) - 1):
        d1, d2 = cross(d[i], a[i + 1:] - a[i]), cross(d[i], b[i + 1:] - a[i])  # the later lines' ends, about line i
        d3, d4 = cross(d[i + 1:], a[i] - a[i + 1:]), cross(d[i + 1:], b[i] - a[i + 1:])  # line i's ends, about each
        hit = (d1 * d2 < 0) & (d3 * d4 < 0) & (np.minimum(np.minimum(abs(d1), abs(d2)), np.minimum(abs(d3), abs(d4))) > eps)
        if hit.any():
            j = int(np.argmax(hit))
            at = a[i] + d[i] * (d3[j] / (d3[j] - d4[j]))
            return i, i + 1 + j, [float(at[0]), float(at[1])]
    return None


def loops(points: list, lines: Any = None) -> list[list]:
    """The closed outlines the lines make, each a list of [x, y] in order. Points at one place
    (joined by `coincident`, or drawn there) are one corner; every corner must join exactly two lines."""
    pts, lns, _ = clean(points, lines)
    spot: dict = {}
    at = [spot.setdefault((round(x / TOL), round(y / TOL)), i) for i, (x, y) in enumerate(pts)]
    near: dict[int, list] = {}
    for a, b in lns:
        a, b = at[a], at[b]
        if a != b:  # a line shrunk to nothing is no edge
            near.setdefault(a, []).append(b)
            near.setdefault(b, []).append(a)
    odd = next((p for p, v in near.items() if len(v) != 2), None)
    if odd is not None or not near:
        raise SketchError("lines", "lines that close into outlines, each corner joining exactly two lines",
                          f"point {odd} joins {len(near[odd])}" if near else "no lines")
    out, seen = [], set()
    for start in near:
        if start in seen:
            continue
        loop, prev, cur = [], None, start
        while cur not in seen:
            seen.add(cur)
            loop.append(pts[cur])
            a, b = near[cur]
            prev, cur = cur, (b if a == prev else a)
        if len(loop) < 3:
            raise SketchError("lines", "outlines of three or more corners", f"{len(loop)} at {loop[0]}")
        out.append(loop)
    return out
