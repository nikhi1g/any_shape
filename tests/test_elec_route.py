import math

import pytest

from anyshape.elec.route import TRACE_MIN, route, trace_width


def test_three_nets():
    nets = {
        "A": [(1.0, 1.0), (9.0, 1.0)],
        "B": [(5.0, 0.0), (5.0, 5.0)],   # must cross A's straight line: goes round
        "C": [(1.0, 8.0), (9.0, 8.0), (5.0, 9.0)],
    }
    out = route(nets, (10.0, 10.0))
    assert out["failed"] == [] or set(out["failed"]) <= {"A", "B"}
    cells = {}
    for n, segs in out["segments"].items():
        assert segs
        for (x0, y0), (x1, y1) in segs:
            assert x0 == x1 or y0 == y1  # Manhattan
            for k in range(int(round((abs(x1 - x0) + abs(y1 - y0)) / 0.5)) + 1):
                t = k * 0.5
                p = (x0 + t * (x1 > x0) - t * (x1 < x0), y0 + t * (y1 > y0) - t * (y1 < y0))
                assert cells.setdefault(p, n) == n  # no shorts between nets
    assert "C" in out["segments"]
    assert len(out["failed"]) <= 1


def test_unroutable_reported():
    # B's pads sit inside a wall of A's clearance: B cannot get out.
    nets = {"A": [(0.0, 2.0), (4.0, 2.0)], "B": [(2.0, 0.0), (2.0, 4.0)]}
    out = route(nets, (4.0, 4.0), clearance=0.5)
    assert set(out["failed"]) | set(out["segments"]) == {"A", "B"}
    assert out["failed"]


def _points(segs, step=0.05):
    for (x0, y0), (x1, y1) in segs:
        n = max(1, int(round(max(abs(x1 - x0), abs(y1 - y0)) / step)))
        for k in range(n + 1):
            yield x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n


def test_clearance_is_copper_to_copper():
    """Clearance is kept from another net's pad edge and trace edge, and from the board edge and holes.
    Before the fix B ran 1.0 mm from the centre of A's 1.7 mm pad: 0.15 mm from its copper."""
    import math
    import random
    out = route({"A": [(5.0, 5.0), (5.0, 20.0)], "B": [(3.0, 6.0), (7.0, 6.0)]}, (20.0, 25.0))
    assert out["failed"] == [] and min(math.dist(p, (5.0, 5.0)) for p in _points(out["segments"]["B"])) >= \
        1.7 / 2 + 0.5 + 0.25 / 2 - 1e-9
    rng = random.Random(7)
    W, H, cl, w, d, e, holes = 30.0, 20.0, 0.3, 0.25, 1.7, 0.3, [(15.0, 10.0, 3.2)]
    for _ in range(6):
        spots: list = []  # pads at least a 2.54 mm header pitch apart: a placement that is not itself a fault
        while len(spots) < 13:
            p = (rng.uniform(3, 27), rng.uniform(3, 17))
            if all(math.dist(p, q) >= 2.54 for q in spots) and math.dist(p, holes[0][:2]) >= 4:
                spots.append(p)
        cut = [0, 3, 6, 9, 11, 13]
        nets = {f"N{i}": spots[cut[i]:cut[i + 1]] for i in range(5)}
        out = route(nets, (W, H), clearance=cl, width=w, pad=d, holes=holes)
        assert set(out["failed"]) | set(out["segments"]) == set(nets)
        pts = {n: list(_points(s)) for n, s in out["segments"].items()}
        for n, ps in pts.items():
            for x, y in ps:
                assert min(x, y, W - x, H - y) >= e + w / 2 - 1e-9
                assert math.dist((x, y), holes[0][:2]) >= 3.2 / 2 + cl + w / 2 - 1e-9
                for m, pads in nets.items():
                    if m != n:
                        assert min(math.dist((x, y), p) for p in pads) >= d / 2 + cl + w / 2 - 1e-9
            for m, qs in pts.items():
                if m < n and ps and qs:
                    gap = min(math.dist(p, q) for p in ps[::2] for q in qs[::2])
                    assert gap >= w + cl - 1e-9, (n, m, gap)

def _pt_seg(p, a, b):
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L))
    return math.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy)


def _cross(a, b, c, d):
    o = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])  # noqa: E731
    return o(a, b, c) * o(a, b, d) < 0 and o(c, d, a) * o(c, d, b) < 0


def _seg_seg(a, b, c, d):
    if _cross(a, b, c, d):
        return 0.0
    return min(_pt_seg(a, c, d), _pt_seg(b, c, d), _pt_seg(c, a, b), _pt_seg(d, a, b))


def copper_ok(nets, out, size, width, clearance, keepout=(), edge=0.0):
    """From the geometry alone: each net's pads and traces are one piece of copper; copper of two
    nets, and copper and a keepout, stay `clearance` apart edge to edge; copper stays `edge` inside
    the board. Returns the smallest gap found between two nets."""
    gap = math.inf
    shapes = []  # (net, kind, geometry, half width)
    for n, pads in nets.items():
        w = width.get(n, 0.0)
        segs = out["segments"][n]
        for p in pads:
            shapes.append((n, "pad", (p[0], p[1]), p[2] / 2))
        for a, b in segs:
            assert a[0] == b[0] or a[1] == b[1]  # Manhattan
            shapes.append((n, "seg", (a, b), w / 2))
            for x, y in (a, b):
                assert w / 2 + edge - 1e-6 <= x <= size[0] - w / 2 - edge + 1e-6
                assert w / 2 + edge - 1e-6 <= y <= size[1] - w / 2 - edge + 1e-6
        # one piece: union the segments that touch, and each pad with a segment through it
        parent = list(range(len(segs) + len(pads)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for i, (a, b) in enumerate(segs):
            for j, (c, d) in enumerate(segs[:i]):
                if _seg_seg(a, b, c, d) < 1e-9:
                    parent[find(i)] = find(j)
            for k, p in enumerate(pads):
                if _pt_seg(p, a, b) <= p[2] / 2 + 1e-9:
                    parent[find(i)] = find(len(segs) + k)
        assert len({find(len(segs) + k) for k in range(len(pads))}) == 1, f"{n} is not one piece"
    for x, y, d in keepout:
        shapes.append((None, "pad", (x, y), d / 2))
    for i, (n, k, g, r) in enumerate(shapes):
        for m, k2, g2, r2 in shapes[:i]:
            if n == m:
                continue
            if k == "pad" and k2 == "pad":
                if n is None or m is None:
                    continue  # a hole and a pad are placement, not routing
                dist = math.hypot(g[0] - g2[0], g[1] - g2[1])
            elif k == "pad":
                dist = _pt_seg(g, *g2)
            elif k2 == "pad":
                dist = _pt_seg(g2, *g)
            else:
                dist = _seg_seg(*g, *g2)
            between = dist - r - r2
            assert between >= clearance - 1e-6, f"{n} and {m} {between:.3f} mm apart"
            gap = min(gap, between)
    return gap


def test_all_nets_route_and_no_two_touch():
    # 40 x 30 mm, corner holes; a 1 mm feed across the middle that one signal must go round, a signal
    # whose straight line is barred by another net's pad, and a three-pad ground.
    size = (40.0, 30.0)
    nets = {
        "VBAT": [(4.0, 15.0, 2.0), (36.0, 15.0, 2.0)],
        "SIG1": [(20.0, 3.0, 1.7), (20.0, 27.0, 1.7)],
        "SIG2": [(10.0, 3.0, 1.7), (30.0, 3.0, 1.7)],
        "GND": [(8.0, 25.0, 1.7), (32.0, 25.0, 1.7), (32.0, 20.0, 1.7)],
        "OFF": [(13.27, 9.13, 1.2), (24.61, 7.77, 1.2)],  # off the 0.5 mm grid, which lies inside the pads
        "SMD": [(22.8, 12.2, 0.4), (27.3, 11.8, 0.4)],  # small pads off the grid: a stub to the grid point
    }
    width = {"VBAT": 1.0, "GND": 0.5, "SIG1": 0.25, "SIG2": 0.25, "OFF": 0.3, "SMD": 0.25}
    holes = [(2.5, 2.5, 3.2), (37.5, 2.5, 3.2), (2.5, 27.5, 3.2), (37.5, 27.5, 3.2)]
    out = route(nets, size, clearance=0.2, width=width, holes=holes, edge=0.3)
    assert out["failed"] == []
    assert set(out["segments"]) == set(nets)
    gap = copper_ok(nets, out, size, width, 0.2, holes, 0.3)
    assert gap >= 0.2 - 1e-6
    assert ((22.8, 12.2), (23.0, 12.2)) in out["segments"]["SMD"]  # the stub, x then y
    # SIG1 cannot cross VBAT on one layer: it goes round an end of it
    xs = [x for a, b in out["segments"]["SIG1"] for x, _ in (a, b)]
    assert min(xs) < 4.0 - 1.0 or max(xs) > 36.0 + 1.0


def test_wide_trace_needs_room():
    # two holes leave a 4 mm gap edge to edge across the board: 0.25 mm passes, 5 mm does not
    nets = {"P": [(4.0, 10.0, 1.0), (16.0, 10.0, 1.0)]}
    holes = [(10.0, 4.0, 8.0), (10.0, 16.0, 8.0)]
    thin = route(nets, (20.0, 20.0), clearance=0.2, width={"P": 0.25}, holes=holes)
    assert thin["failed"] == []
    copper_ok(nets, thin, (20.0, 20.0), {"P": 0.25}, 0.2, holes)
    wide = route(nets, (20.0, 20.0), clearance=0.2, width={"P": 5.0}, holes=holes)
    assert wide["failed"] == ["P"] and wide["why"] == {"P": None}  # room at both pads, no way between
    edge = route({"P": [(2.0, 10.0, 1.0), (16.0, 10.0, 1.0)]}, (20.0, 20.0), clearance=0.2, width={"P": 5.0})
    assert edge["why"] == {"P": 0}  # 2.5 mm half width and 0.3 mm to the edge: no room at the first pad


def test_ipc2221_width():
    # by hand: A = (1 / (0.048 * 10^0.44))^(1/0.725) = 16.3 mil2; / 1.378 mil (1 oz) = 11.8 mil = 0.300 mm
    assert 0.30 <= trace_width(1.0) <= 0.31
    assert trace_width(0) == trace_width(0.1) == TRACE_MIN
    # 10 A: A = (10 / 0.1322)^(1/0.725) = 390.5 mil2, / 1.378 = 283.4 mil = 7.20 mm
    assert trace_width(10.0) == pytest.approx(7.20, abs=0.01)
    assert trace_width(2.0) < trace_width(3.0) < trace_width(10.0)


def test_fewest_bends_among_shortest():
    # in open board a diagonal pair joins with one bend, not a staircase
    out = route({"A": [(2.0, 2.0, 1.0), (14.0, 9.0, 1.0)]}, (16.0, 11.0))
    assert len(out["segments"]["A"]) == 2
    (a, b), (c, d) = out["segments"]["A"]
    assert b == c and abs(b[0] - a[0]) + abs(b[1] - a[1]) + abs(d[0] - c[0]) + abs(d[1] - c[1]) == 12.0 + 7.0


def test_random_boards_mixed_widths():
    """Random boards, pads of 0.4 to 2 mm off the grid, nets of two or three pads and 0.25 to 2 mm
    traces: what routes is one piece per net and keeps every clearance; most nets route."""
    import random
    failed = total = 0
    for seed in range(30):
        rng = random.Random(seed)
        W, H = rng.uniform(20, 80), rng.uniform(20, 60)
        holes = [(4, 4, 3.2), (W - 4, 4, 3.2), (4, H - 4, 3.2), (W - 4, H - 4, 3.2)]
        spots: list = []
        for _ in range(5000):
            if len(spots) == 12:
                break
            d = rng.choice([0.4, 0.6, 1.2, 1.7, 2.0])
            p = (round(rng.uniform(2, W - 2), 2), round(rng.uniform(2, H - 2), 2), d)
            if all(math.dist(p[:2], q[:2]) >= (p[2] + q[2]) / 2 + 1.5 for q in spots + holes) and \
                    min(p[0], p[1], W - p[0], H - p[1]) >= d / 2 + 1.0:
                spots.append(p)
        nets = {f"N{i}": spots[i * 3:i * 3 + 2 + i % 2] for i in range(4)}
        width = {n: rng.choice([0.25, 0.5, 1.0, 2.0]) for n in nets}
        out = route(nets, (W, H), clearance=0.2, width=width, holes=holes, edge=0.3)
        assert set(out["failed"]) | set(out["segments"]) == set(nets)
        copper_ok({n: nets[n] for n in out["segments"]}, out, (W, H), width, 0.2,
                  holes + [p for n in out["failed"] for p in nets[n]], 0.3)
        failed, total = failed + len(out["failed"]), total + len(nets)
    assert failed <= total // 10
