"""Sketch solver: a hand sketch made exact, and the extrude op that takes one."""
import math

import pytest

from anyshape.direct import ops
from anyshape.direct import sketch_solve as S

QUAD = [[0.7, -0.4], [41.2, 1.1], [38.9, 21.3], [-0.8, 19.2]]  # drawn by hand: roughly 40 x 20
RECT = ["horizontal 0", "vertical 1", "horizontal 2", "vertical 3", "distance 0 40", "distance 1 20"]
SHAKY = [[0.2, -0.1], [10.3, 9.8], [9.9, 0.2], [0.1, 10.2]]  # a bow tie: its first and third lines cross
BOW = "fixed 0 0 0, vertical 1, horizontal 0 2, distance 1 10, horizontal 1 3, distance 0 2 10, vertical 3"


def near(a, b, tol=1e-9):
    return all(abs(x - y) <= tol for p, q in zip(a, b) for x, y in zip(p, q))


def length(pts, a, b):
    return math.dist(pts[a], pts[b])


# -- the solver -------------------------------------------------------------------------------
def test_a_rough_quadrilateral_becomes_an_exact_40_by_20_rectangle():
    r = S.solve(QUAD, None, RECT + ["fixed 0 0 0"])
    assert r.ok and r.conflicts == [] and r.dof == 0 and r.free == [] and r.residual < 1e-9
    assert near(r.points, [[0, 0], [40, 0], [40, 20], [0, 20]])


def test_what_no_constraint_holds_stays_nearest_where_it_was_drawn():
    r = S.solve(QUAD, None, RECT)
    assert r.ok and r.dof == 2 and r.free == [0, 1, 2, 3]  # it may still slide in x and y
    # the nearest 40 x 20 rectangle to the drawn corners: the mean of what each corner says the origin is
    assert near(r.points, [[0, 0.3], [40, 0.3], [40, 20.3], [0, 20.3]])
    free = S.solve(QUAD)
    assert free.points == QUAD and free.dof == 8 and free.ok
    # the left side pinned, the bottom squared and sized: only the top right corner is loose
    part = S.solve(QUAD + [[60, 60]], [[0, 1], [1, 2], [2, 3], [3, 0]], "fixed 0, fixed 3, horizontal 0, distance 0 40")
    assert part.ok and part.dof == 4 and part.free == [2, 4] and part.points[1] == pytest.approx([40.7, -0.4], abs=1e-9)


def test_an_over_constrained_sketch_names_the_conflict():
    r = S.solve(QUAD, None, ["distance 0 40", "vertical 1", "distance 0 50"])
    assert not r.ok and r.conflicts == [0, 2] and r.residual == pytest.approx(5, abs=1e-3)
    # opposite sides of a rectangle, 40 and 50 long: the height (5) and the anchor (7) have no part in it
    cons = RECT + ["distance 2 50", "fixed 0"]
    r = S.solve(QUAD, None, cons)
    named = [S.words(S.clean(QUAD, None, cons)[2][i]) for i in r.conflicts]
    assert "distance 0 40" in named and "distance 2 50" in named
    assert "distance 1 20" not in named and "fixed 0" not in named
    for i in r.conflicts:  # a smallest set: without any one of them the rest hold
        rest = [c for j, c in enumerate(cons) if j in r.conflicts and j != i]
        assert S.solve(QUAD, None, rest).ok
    assert max(abs(c) for p in r.points for c in p) < 60  # the nearest miss, not somewhere far away


def test_a_conflict_that_takes_every_constraint_names_them_all():
    # 60 links of 2 mm in a straight row between two pins 100 mm apart: 120 mm will not fit, and no one link is to blame
    n = 60
    pts = [[100 * i / n, 0.3 * (i % 2)] for i in range(n + 1)]
    lines = [[i, i + 1] for i in range(n)]
    cons = ["fixed 0 0 0", f"fixed {n} 100 0"] + [f"distance {i} 2" for i in range(n)] + [f"horizontal {i}" for i in range(n)]
    r = S.solve(pts, lines, cons)
    assert not r.ok and r.conflicts == list(range(len(cons)))
    assert S.solve(pts, lines, cons[:2] + cons[3:]).ok  # one link let go and the rest hold
    f = []
    ops.build([{"id": "a1", "op": "extrude", "h": 2, "points": pts + [[50, 30]], "lines": lines + [[n, n + 1], [n + 1, 0]],
                "constraints": cons}], ".", f)
    assert "[7] distance 5 2 and 114 more" in f[0].msg and len(f[0].msg) < 300


def test_points_drawn_on_one_spot_can_be_pulled_apart():
    r = S.solve([[5, 5], [5, 5], [5, 5]], None, "fixed 0, distance 0 10, distance 1 10, distance 2 10")
    p = r.points
    assert r.ok and r.dof == 1 and [length(p, 0, 1), length(p, 1, 2), length(p, 2, 0)] == pytest.approx([10, 10, 10], abs=1e-9)


def test_more_constraints_than_needed_are_no_conflict_while_they_agree():
    r = S.solve(QUAD, None, RECT + ["parallel 0 2", "perpendicular 0 1", "equal 1 3", "distance 2 40", "angle 0 1 90"])
    assert r.ok and r.dof == 2 and length(r.points, 2, 3) == pytest.approx(40, abs=1e-9)


def test_parallel_perpendicular_equal_and_angle():
    r = S.solve(QUAD, None, ["parallel 0 2", "parallel 1 3", "perpendicular 0 1", "distance 0 1 40", "distance 1 2 20"])
    p = r.points
    assert r.ok and r.dof == 3  # a rigid rectangle: two slides and a turn
    assert [length(p, 0, 1), length(p, 1, 2), length(p, 2, 3), length(p, 3, 0)] == pytest.approx([40, 20, 40, 20], abs=1e-9)
    assert math.dist(p[0], p[2]) == pytest.approx(math.hypot(40, 20), abs=1e-9)
    # a rhombus: four equal sides of 30, the first along +X at 0 degrees, the next 60 degrees on from it
    r = S.solve(QUAD, None, ["equal 0 1", "equal 1 2", "equal 2 3", "distance 0 30", "angle 0 0", "angle 0 1 60", "fixed 0 0 0"])
    c, s = 30 * math.cos(math.radians(60)), 30 * math.sin(math.radians(60))
    assert r.ok and r.dof == 0 and near(r.points, [[0, 0], [30, 0], [30 + c, s], [c, s]])


def test_coincident_joins_separate_strokes_into_one_outline():
    # four strokes that do not quite meet, each with its own two ends
    pts = [[0, 0], [29, 1], [30, 0], [31, 19], [30, 20], [1, 21], [0, 20], [-1, 1]]
    lines = [[0, 1], [2, 3], [4, 5], [6, 7]]
    cons = ["coincident 1 2", "coincident 3 4", "coincident 5 6", "coincident 7 0", "fixed 0", "horizontal 0",
            "vertical 1", "horizontal 2", "vertical 3", "distance 0 30", "distance 1 20"]
    r = S.solve(pts, lines, cons)
    assert r.ok and r.dof == 0
    [outline] = S.loops(r.points, lines)
    assert len(outline) == 4 and near(outline, [[0, 0], [30, 0], [30, 20], [0, 20]])
    with pytest.raises(S.SketchError) as e:
        S.loops(pts, lines)  # as drawn the strokes are four loose lines
    assert e.value.key == "lines" and "joins 1" in str(e.value)


def test_lines_that_cross_are_found_and_corners_are_not():
    bow = [[0, 0], [10, 10], [10, 0], [0, 10]]
    assert S.crossing(bow) == (0, 2, [5, 5])
    assert S.crossing(QUAD) is None and S.crossing([[0, 0], [10, 0]]) is None
    tee = [[0, 0], [10, 0], [5, 0], [5, 8]]  # an end resting on another line touches it; it does not cross
    assert S.crossing(tee, [[0, 1], [2, 3]]) is None and S.crossing(tee, [[0, 1], [2, 3], [0, 3], [1, 3]]) is None
    inner = QUAD + [[30, 5], [50, 5], [50, 15], [30, 15]]  # a second outline through the first one's right side
    lines = [[i, (i + 1) % 4] for i in range(4)] + [[4 + i, 4 + (i + 1) % 4] for i in range(4)]
    i, j, at = S.crossing(inner, lines)
    assert (i, j) == (1, 4) and at[1] == pytest.approx(5)
    r = S.solve(SHAKY, None, BOW)
    assert r.ok and r.dof == 0 and S.crossing(r.points) == (0, 2, pytest.approx([5, 5]))  # exact, and still a bow tie


def test_constraints_read_as_words_or_objects_and_say_what_is_wrong():
    _p, _l, cons = S.clean(QUAD, None, ["distance 0 1 40", {"type": "angle", "lines": [0, 1], "value": 90}, "fixed 2 5 6",
                                        "horizontal 0 1", {"type": "equal", "lines": [0, 2]}])
    assert cons == [{"type": "distance", "points": [0, 1], "value": 40}, {"type": "angle", "lines": [0, 1], "value": 90},
                    {"type": "fixed", "point": 2, "at": [5, 6]}, {"type": "horizontal", "points": [0, 1]},
                    {"type": "equal", "lines": [0, 2]}]
    assert [S.words(c) for c in cons] == ["distance 0 1 40", "angle 0 1 90", "fixed 2 5 6", "horizontal 0 1", "equal 0 2"]
    assert S.clean(QUAD, None, [S.words(c) for c in cons])[2] == cons
    for bad, key in [("tangent 0 1", "constraints[0]"), ("horizontal 9", "constraints[0].line"),
                     ("distance 0", "constraints[0]"), ("distance 0 -4", "constraints[0].value"),
                     ("parallel 1 1", "constraints[0].lines"), ({"type": "fixed", "line": 0}, "constraints[0]"),
                     ({"type": "distance", "line": 0}, "constraints[0].value"), ("coincident 0 x", "constraints[0]"),
                     ({"type": "horizontal", "line": 0, "value": 3}, "constraints[0]")]:
        with pytest.raises(S.SketchError) as e:
            S.clean(QUAD, None, [bad])
        assert e.value.key.startswith(key), (bad, e.value.key)
    with pytest.raises(S.SketchError) as e:
        S.clean(QUAD, [[0, 1], [1, 7]])
    assert e.value.key == "lines[1]"


def test_no_input_breaks_the_check():
    import random
    R = random.Random(7)
    junk = [None, True, -1, 0, 1, 2.5, 99, 1e300, float("inf"), float("nan"), "", "x", "horizontal", "fixed 0 inf 0",
            "distance 0 nan", "angle 0 1e300", [], [0], [0, 1], [[0, 1]], {}, {"type": [1]}, {"type": "fixed", "point": [0]},
            {"type": "angle", "lines": [0, None], "value": "9"}, {"type": "distance", "points": [0, 1], "value": [4]},
            {"type": "fixed", "point": 0, "at": [0, "y"]}, {"type": "equal", "lines": {"a": 1}}, "parallel 0 2", "fixed 1"]
    for _ in range(600):
        args = [R.choice([QUAD, R.choice(junk), [R.choice(junk) for _ in range(R.randint(0, 4))]]) for _ in range(3)]
        args[0] = QUAD if R.random() < 0.7 else args[0]
        try:
            S.solve(*args)
        except S.SketchError as e:
            assert e.key and e.expected
        o = {"id": "a1", "op": "extrude", "h": 5, **{k: v for k, v in zip(("points", "lines", "constraints"), args)}}
        try:
            ops.check(o)
        except ops.OpError as e:
            assert e.key and e.op_id == "a1"


def test_the_jacobian_is_the_slope_of_the_residuals():
    import numpy as np
    pts, lns, cons = S.clean(QUAD + [[10, 30]], None, [
        "coincident 0 4", "horizontal 0", "vertical 1", "parallel 0 2", "perpendicular 0 1", "equal 1 3", "distance 0 40",
        "distance 1 3 25", "angle 0 1 80", "angle 2 170", "fixed 2", "horizontal 1 3", "vertical 0 2", "angle 3 0 -100"])
    used, terms = S._terms(pts, lns, cons)
    x = np.array([pts[p] for p in used], dtype=float).ravel()
    res, rows, own = S._eval(x, terms)
    assert len(res) == len(rows) == len(own) == len(cons) + 2  # coincident and fixed are two equations each
    for i, row in enumerate(rows):
        for v in range(len(x)):
            h = np.zeros(len(x))
            h[v] = 1e-6
            slope = (S._eval(x + h, terms)[0][i] - S._eval(x - h, terms)[0][i]) / 2e-6
            assert row.get(v, 0.0) == pytest.approx(slope, abs=1e-6), (cons[own[i]], v)


def polygon(seed, shake):
    """(the true corners, the corners as a shaky hand drew them, constraints that pin the true shape)."""
    import random
    R = random.Random(seed)
    n = R.randint(3, 9)
    true = []
    for i in range(n):  # a star-shaped outline: one corner in each sector, 25 to 50 mm out
        a, d = 2 * math.pi * (i + R.uniform(0.2, 0.8)) / n, R.uniform(25, 50)
        true.append([d * math.cos(a), d * math.sin(a)])
    drawn = [[x + R.uniform(-shake, shake), y + R.uniform(-shake, shake)] for x, y in true]
    side = [[b[0] - a[0], b[1] - a[1]] for a, b in zip(true, true[1:] + true[:1])]
    cons = [f"fixed 0 {true[0][0]!r} {true[0][1]!r}", f"angle 0 {math.degrees(math.atan2(side[0][1], side[0][0]))!r}"]
    for i, (u, v) in enumerate(zip(side, side[1:] + side[:1])):  # every side's length and every corner's turn
        turn = math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]))
        cons += [f"distance {i} {math.hypot(*u)!r}", f"angle {i} {(i + 1) % n} {turn!r}"]
    return true, drawn, cons


def test_polygons_drawn_up_to_15_mm_off_all_solve():
    import time
    t = time.perf_counter()
    for seed in range(200):
        true, drawn, cons = polygon(seed, 15)
        r = S.solve(drawn, None, cons)
        assert r.ok and r.dof == 0 and near(r.points, true, 1e-7), seed
    assert (time.perf_counter() - t) / 200 < 0.05  # measured: about 1 ms each


def test_polygons_with_no_dimension_to_spare_all_solve():
    # every length but only as many angles as close the shape: some are nearly singular (seed 150 is), and a
    # solver that stops short there would call a sound sketch a conflict
    for seed in range(200):
        true, drawn, cons = polygon(seed, 4)
        n = len(true)
        few = [c for c in cons if not (c.startswith("angle") and len(c.split()) == 4 and int(c.split()[1]) >= n - 3)]
        assert len(few) == 2 + n + max(0, n - 3)
        r = S.solve(drawn, None, few)
        assert r.ok and r.residual < 1e-9, seed


@pytest.mark.parametrize("seed", range(24))
def test_a_roughly_drawn_polygon_takes_its_dimensions(seed):
    true, drawn, cons = polygon(seed, 1.5)
    n = len(true)
    side = [[b[0] - a[0], b[1] - a[1]] for a, b in zip(true, true[1:] + true[:1])]
    r = S.solve(drawn, None, cons)
    assert r.ok and r.dof == 0 and r.free == [] and near(r.points, true, 1e-8), (n, r.residual)
    loose = S.solve(drawn, None, cons[2:])  # not pinned: the same shape, free to slide and turn
    assert loose.ok and loose.dof == 3
    for i in range(n):
        for j in range(i):
            assert math.dist(loose.points[i], loose.points[j]) == pytest.approx(math.dist(true[i], true[j]), abs=1e-8)
    one_off = cons + [f"distance 0 {math.hypot(*side[0]) + 3!r}"]  # the first side asked to be two lengths
    bad = S.solve(drawn, None, one_off)
    assert not bad.ok and bad.conflicts == [2, len(one_off) - 1]  # the two that contradict, not all that imply one


def test_a_big_sketch_solves_in_bounded_time():
    import time
    n = 100  # a comb of 100 teeth drawn roughly: 400 points, every line squared up and the first sizes set
    pts = []
    for i in range(n):
        pts += [[10 * i + 0.3, 0.2], [10 * i + 0.1, 8.1], [10 * i + 5.2, 7.9], [10 * i + 4.8, -0.1]]
    pts += [[10 * n, -20.3], [0.2, -19.8]]
    cons = [("horizontal" if i % 2 else "vertical") + f" {i}" for i in range(len(pts) - 2)][:S.CONSTRAINTS_MAX - 2]
    t = time.perf_counter()
    r = S.solve(pts, None, cons + ["fixed 0", "distance 0 8"])
    assert r.ok and time.perf_counter() - t < 5
    assert r.points[1] == pytest.approx([0.3, 8.2], abs=1e-9)
    with pytest.raises(S.SketchError):
        S.solve(pts, None, ["horizontal 1"] * (S.CONSTRAINTS_MAX + 1))


# -- the extrude op ---------------------------------------------------------------------------
def sketched(**kw):
    return {"id": "a1", "op": "extrude", "h": 5, "points": QUAD, **kw}


def test_extrude_solves_its_sketch_before_building():
    f = []
    body = ops.build([sketched(constraints=RECT + ["fixed 0 0 0"])], ".", f)
    assert not f, f
    bb = body.bounding_box()
    assert body.volume == pytest.approx(40 * 20 * 5, rel=1e-12)
    assert [bb.min.X, bb.min.Y, bb.min.Z, bb.max.X, bb.max.Y, bb.max.Z] == pytest.approx([0, 0, 0, 40, 20, 5], abs=1e-7)
    drawn = ops.build([sketched()], ".", f)  # no constraints: the outline as drawn
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(QUAD, QUAD[1:] + QUAD[:1])) / 2  # shoelace: 801.41
    assert not f and drawn.volume == pytest.approx(5 * area, rel=1e-9)


def test_extrude_says_how_free_its_sketch_is():
    f = []
    body = ops.build([sketched(constraints=RECT)], ".", f)
    assert body.volume == pytest.approx(4000, rel=1e-12)
    assert [(x.severity, x.code, x.value) for x in f] == [("info", "direct.sketch", 2)]
    assert "2 degrees of freedom left: every point can still move" in f[0].msg
    assert ops.sketch(ops.full(sketched(constraints=RECT))).dof == 2
    f = []
    ops.build([sketched(constraints="fixed 0, fixed 1, fixed 3")], ".", f)
    assert "2 degrees of freedom left: point 2 can still move, and stays near where drawn" in f[0].msg
    f = []
    ops.build([sketched(constraints=RECT + ["fixed 0 0 0", "fixed 5"], points=QUAD + [[3, 3], [5, 5], [7, 3]],
                        lines=[[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 4]])], ".", f)
    assert "4 degrees of freedom left: points 4 6 can still move, and stay near where drawn" in f[0].msg
    f = []
    ops.build([sketched(constraints="fixed 0, fixed 1, fixed 2, horizontal 2")], ".", f)
    assert "1 degree of freedom left: point 3 can still move" in f[0].msg
    assert f[0].hint == "more constraints, such as distance 2 MM on line 2, which ends at point 3"  # h_usability
    f = []
    ops.build([sketched(constraints=RECT)], ".", f)
    assert f[0].hint == "more constraints, such as fixed 0"  # nothing fixed yet


def test_extrude_with_conflicting_constraints_fails_by_name_and_keeps_the_body():
    box = {"id": "a0", "op": "box", "size": [10, 10, 10]}
    bad = sketched(constraints=RECT + ["distance 2 50"])
    f = []
    body = ops.build([box, bad], ".", f)
    assert body.volume == pytest.approx(1000)
    assert len(f) == 1 and f[0].severity == "error" and f[0].code == "direct.op"
    assert "[4] distance 0 40, [6] distance 2 50" in f[0].msg and "distance 1 20" not in f[0].msg
    with pytest.raises(ops.OpError) as e:
        ops.build([bad])
    assert e.value.key == "constraints" and e.value.op_id == "a1"


def test_extrude_sketch_input_is_checked():
    given = [{"type": "distance", "line": 0, "value": 40}, "angle 0 1  90.0", {"type": "fixed", "point": 0, "at": [0, 0.5]}]
    assert ops.check(sketched(constraints=given))["constraints"] == ["distance 0 40", "angle 0 1 90", "fixed 0 0 0.5"]
    assert ops.check(sketched(constraints="horizontal 0, distance 0 40"))["constraints"] == ["horizontal 0", "distance 0 40"]
    for bad, key in [(sketched(profile=[{"shape": "circle", "d": 3}]), "profile"),
                     ({"op": "extrude", "h": 5, "constraints": ["horizontal 0"]}, "points"),
                     (sketched(constraints=["horizontal 4"]), "constraints[0].line"),
                     (sketched(lines=[[0, 9]]), "lines[0]"), (sketched(constraints=7), "constraints"),
                     (sketched(lines="0 1"), "lines"), (sketched(constraints="horizontal 0, upright 1"), "constraints[1]"),
                     ({"op": "extrude", "h": 5}, "profile"), ({"op": "revolve", "points": QUAD}, "points")]:
        with pytest.raises(ops.OpError) as e:
            ops.check(bad)
        assert e.value.key == key, bad
    f = []
    assert ops.build([sketched(lines=[[0, 1], [1, 2], [2, 3]])], ".", f) is None  # an open chain is no outline
    assert len(f) == 1 and "close into outlines" in f[0].msg
    f = []
    assert ops.build([sketched(points=[[0, 0], [10, 10], [10, 0], [0, 10]])], ".", f) is None  # a bow tie
    assert len(f) == 1 and "lines 0 and 2 cross at 5,5" in f[0].msg and "once solved" not in f[0].msg
    f = []
    ops.build([sketched(points=SHAKY, constraints=BOW)], ".", f)
    assert len(f) == 1 and "lines 0 and 2 cross at 5,5 once solved" in f[0].msg


def test_extrude_sketch_with_an_inner_outline_is_a_hole_and_promotes_to_the_same_code():
    from anyshape.direct.code import code
    pts = QUAD + [[10.2, 4.9], [20.1, 5.2], [19.8, 15.1], [9.9, 14.8]]
    lines = [[i, (i + 1) % 4] for i in range(4)] + [[4 + i, 4 + (i + 1) % 4] for i in range(4)]
    cons = RECT + ["fixed 0 0 0", "horizontal 4", "vertical 5", "horizontal 6", "vertical 7", "distance 4 10", "equal 4 5",
                   "fixed 4 10 5"]
    o = sketched(points=pts, lines=lines, constraints=cons, plane="XZ", both=True)
    f = []
    body = ops.build([o], ".", f)
    assert not f and body.volume == pytest.approx((40 * 20 - 10 * 10) * 10, rel=1e-12)
    src = code("plate", {"ops": [o]})
    assert "Polygon((0, 0), (40, 0), (40, 20), (0, 20), align=None) - Polygon((10, 5), (20, 5), (20, 15), (10, 15)" in src
    ns = {}
    exec(compile(src, "plate.py", "exec"), ns)  # noqa: S102
    assert ns["plate"].fn(**ns["plate"].resolve({})).volume == pytest.approx(body.volume, rel=1e-12)


@pytest.mark.parametrize("seed", range(8))
def test_random_sketched_extrudes_build_their_exact_area_and_promote_alike(seed):
    import random
    from anyshape.direct.code import code
    R = random.Random(100 + seed)
    true, drawn, cons = polygon(seed, 1.5)
    area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(true, true[1:] + true[:1]))) / 2
    h = R.choice([2, 7.5, 12])
    o = {"id": "a1", "op": "extrude", "h": h, "points": drawn, "constraints": cons, "plane": R.choice(["XY", "XZ", "YZ"]),
         "offset": R.choice([0, 3]), "both": R.random() < 0.5}
    seq = [o] + ([{"id": "a2", "op": "fillet", "r": 0.5, "edges": "vertical"}] if R.random() < 0.5 else [])
    f = []
    body = ops.build(seq[:1], ".", f)
    assert not f and body.volume == pytest.approx(area * h * (2 if o["both"] else 1), rel=1e-9)
    body = ops.build(seq, ".", f)
    ns = {}
    exec(compile(code("z", {"ops": seq}), "z.py", "exec"), ns)  # noqa: S102
    assert ns["z"].fn(**ns["z"].resolve({})).volume == pytest.approx(body.volume, rel=1e-9)


def test_a_sketched_extrude_through_the_command_words():
    from anyshape.direct import edit
    for cons in ('["horizontal 0","vertical 1","horizontal 2","vertical 3","distance 0 40","distance 1 20"]',
                 "horizontal 0, vertical 1, horizontal 2, vertical 3, distance 0 40, distance 1 20"):
        kv = edit.parse_kv(["h=5", "points=[[0.7,-0.4],[41.2,1.1],[38.9,21.3],[-0.8,19.2]]", "constraints=" + cons])
        o = ops.check({"id": "a1", "op": "extrude", **kv})
        assert o["constraints"] == RECT and ops.build([o]).volume == pytest.approx(4000, rel=1e-12)
    assert any(x.startswith("sketch ") for x in ops.help_lines())


# -- what a rough drawing means, and the sketch through `shape sketch` -------------------------
ROUGH = [[0, 0], [40.6, 1.2], [41, 29], [0.8, 30.4]]


def test_a_rough_drawing_means_level_upright_square_and_joined():
    said = [S.words(c) for c in S.infer(ROUGH)]
    assert said == ["fixed 0", "horizontal 0", "vertical 1", "horizontal 2", "vertical 3"]
    assert S.infer(ROUGH, None, said) == []  # nothing is said twice
    # a tilted box: no axis fits, the corners are square; an open chain drawn back onto its start is joined
    tilt = [[0, 0], [30, 12], [26, 22], [-4, 10]]
    assert [S.words(c) for c in S.infer(tilt, anchor=False)] == ["perpendicular 0 1", "perpendicular 0 3", "perpendicular 1 2",
                                                               "perpendicular 2 3"]
    chain = S.infer([[0, 0], [40, 0], [40, 30], [0.2, 0.3]], [[0, 1], [1, 2], [2, 3]])
    assert [S.words(c) for c in chain] == ["fixed 0", "coincident 0 3", "horizontal 0", "vertical 1"]
    # 12 degrees off level is a slope the person drew, not a level line
    assert "horizontal 0" not in [S.words(c) for c in S.infer([[0, 0], [40, 8.5], [40, 30], [0, 30]])]


def test_state_is_under_defined_fully_defined_or_conflict():
    cons = S.infer(ROUGH)
    assert S.state(S.solve(ROUGH, None, cons)) == "under-defined"
    full = cons + ["distance 0 40", "distance 1 30"]
    s = S.solve(ROUGH, None, full)
    assert S.state(s) == "fully defined" and near(s.points, [[0, 0], [40, 0], [40, 30], [0, 30]], 1e-9)
    s = S.solve(ROUGH, None, full + ["distance 2 50"])
    assert S.state(s) == "conflict" and 7 in s.conflicts


def _cli(tmp_path):
    from anyshape.cli import dispatch
    from anyshape.context import Ctx, HeadlessHost
    host = HeadlessHost()

    def run(*argv, d=tmp_path / "sk"):
        out, err = [], []
        code = dispatch([str(a) for a in argv], Ctx(host=host, project_dir=str(d), json_mode=True, out=out.append, err=err.append))
        import json
        return code, [json.loads(x) for x in "\n".join(out).splitlines() if x.startswith("{")], "\n".join(err)
    assert run("new", "sk", d=tmp_path)[0] == 0
    return run


def test_shape_sketch_solves_in_the_application_one_undo_step_an_edit(tmp_path):
    run = _cli(tmp_path)
    run("shape", "new", "plate")
    code, rows, err = run("shape", "add", "plate", "extrude", "h=5", "points=" + str(ROUGH).replace(" ", ""), "--infer")
    assert code == 0, err
    op = rows[0]["id"]
    code, rows, _ = run("shape", "sketch", "plate", op)
    sk = rows[0]
    assert code == 0 and sk["state"] == "under-defined" and sk["dof"] == 2 and "add" in sk["hint"]
    assert [r["words"] for r in rows[1:]] == ["fixed 0", "horizontal 0", "vertical 1", "horizontal 2", "vertical 3"]
    code, rows, _ = run("shape", "sketch", "plate", op, "add", "distance", "0", "40,", "distance", "1", "30")
    assert code == 0 and rows[0]["state"] == "fully defined" and rows[0]["points"] == [[0, 0], [40, 0], [40, 30], [0, 30]]
    assert rows[-1]["_"] == "shape" and rows[-1]["volume_mm3"] == 6000  # the edit rebuilt the body
    code, rows, _ = run("shape", "sketch", "plate", op, "set", 5, 45)  # a dimension changed: solved and built again
    assert code == 0 and rows[0]["points"][1] == [45, 0] and rows[-1]["volume_mm3"] == 6750
    code, rows, _ = run("shape", "sketch", "plate", op, "add", "distance 2 50")
    assert code == 1 and rows[0]["state"] == "conflict" and "distance 2 50" in rows[0]["conflict"] and "distance 0 45" in rows[0]["conflict"]
    assert [r["n"] for r in rows if r.get("conflict") is True] == [2, 4, 5, 7]
    code, rows, _ = run("shape", "sketch", "plate", op, "del", 7)
    assert code == 0 and rows[0]["state"] == "fully defined"
    assert run("undo")[0] == 0 and run("shape", "sketch", "plate", op)[1][0]["state"] == "conflict"  # one step back, one edit back
    assert run("undo")[0] == 0 and run("shape", "sketch", "plate", op)[1][0]["points"][1] == [45, 0]
    for bad in (["set", 0, 5], ["del", 9], ["add", "upright 1"], ["mend"], ["add", "fixed 0"]):  # a duplicate too
        code, _, err = run("shape", "sketch", "plate", op, *bad)
        assert code == 2 and "error" in err, (bad, err)
    run("shape", "add", "plate", "box", "size=5,5,5")
    assert run("shape", "sketch", "plate", "a2")[0] == 2  # a box has no sketch
