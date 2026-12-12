"""Single-layer Manhattan router on a grid (default 0.5 mm), and its adapter from a design's board.

`route(nets, size, grid=0.5, clearance=0.5, width=0.25, pad=1.7, edge=0.3, holes=())`: `nets` maps a
net name to its pads, each (x, y) or (x, y, pad diameter) in mm; `size` is the board (w, h) mm;
`width` is the trace width, one for all or {net: mm}. Each net is joined pad by pad (nearest unjoined
pad to the routed tree) with A-star on the grid, shortest nets first; if some fail, the failed nets go
first on a second and third try and the try with fewest failures is kept. `clearance` is copper to
copper: a trace keeps it from another net's pad edge and trace edge and from a hole (x, y, d), and
keeps `edge` from the board edge. A net whose own pad sits in another's clearance fails (a placement
fault). Returns `{"segments": {net: [((x0, y0), (x1, y1)), ...]}, "failed": [net, ...], "why": {net:
pad index or None}}`, `why` naming for a failed net the first pad with no room for its trace, None when
there is room at every pad but no path; segments
are merged straight runs of trace centre line from grid point to grid point, plus a short stub from
a pad's centre to its grid point when that point lies outside the pad.

`route_board(design, b)` routes the pads `outputs.placed()` puts on board `b` (from `outputs.board()`),
each net with a trace as wide as IPC-2221 asks for its current; `findings(design)` says which nets do
not route, for `wire check`.
"""
from __future__ import annotations

import heapq
import math
from typing import Any

__all__ = ["route", "trace_width", "currents", "board_nets", "route_board", "findings"]

# IPC-2221 section 6.2, the curve fit of its conductor sizing chart (Figure 6-4) as trace calculators
# quote it: I = k * dT^0.44 * A^0.725, I in A, dT in deg C, A the cross-section in square mils. The chart
# runs to 35 A; above that the width is extrapolated. The standard's own page was not read here: the
# constants are the fit the calculators publish, the same in each, so an estimate of the chart.
K_EXT = 0.048  # outer layer; an inner layer is 0.024. Estimate (the calculators' fit to IPC-2221 6.2)
DT_RISE = 10.0  # deg C a trace may warm above ambient. Estimate: the usual design choice
CU_UM = 35.0  # um, nominal 1 oz/ft2 copper, the usual outer layer (28.35 g over 929 cm2 at 8.96 g/cm3 is 34 um). Computed
WIDTH = 0.25  # mm: a signal trace most board houses make at their base price (their minimum is near 0.13). Estimate.
TRACE_MIN = WIDTH  # the narrowest trace route_board draws
CLEARANCE = 0.2  # mm copper to copper: the clearance of KiCad's default net class. Estimate (a default)
EDGE = 0.3  # mm: copper to a routed board edge, a common board-house minimum. Estimate.
TURN = 0.25  # grid steps a bend costs: fewer corners for a little length. A choice


def _astar(starts, goal, blocked, lo, hi, turn: float = TURN):
    """Shortest grid path from any of `starts` to `goal`, a step costing 1 and a bend `turn` more, so
    of two paths of a length the one with fewer bends wins. A state is (cell, heading)."""
    gx, gy = goal
    h = lambda c: abs(c[0] - gx) + abs(c[1] - gy)  # noqa: E731
    dist = {(s, -1): 0.0 for s in starts}
    prev: dict = {}
    pq = [(h(s), 0.0, s, -1) for s in starts]
    heapq.heapify(pq)
    while pq:
        _, d, c, k = heapq.heappop(pq)
        if c == goal:
            path, st = [c], (c, k)
            while st in prev:
                st = prev[st]
                path.append(st[0])
            return path[::-1]
        if d > dist.get((c, k), math.inf):
            continue
        x, y = c
        for k2, (dx, dy) in enumerate(((1, 0), (-1, 0), (0, 1), (0, -1))):
            n = (x + dx, y + dy)
            if not (lo[0] <= n[0] <= hi[0] and lo[1] <= n[1] <= hi[1]) or n in blocked:
                continue
            nd = d + 1 + (turn if k not in (-1, k2) else 0.0)
            if nd < dist.get((n, k2), math.inf):
                dist[(n, k2)] = nd
                prev[(n, k2)] = (c, k)
                heapq.heappush(pq, (nd + h(n), nd, n, k2))
    return None


def _joined(starts, goal, blocked, lo, hi) -> bool:
    """Whether `goal` can reach `starts` at all: a flood from each side, the smaller grown first, so a
    pad shut in a pocket fails at the pocket's size, not the board's."""
    seen = [set(starts), {goal}]
    edge = [list(starts), [goal]]
    while edge[0] and edge[1]:
        i = 0 if len(seen[0]) <= len(seen[1]) else 1
        nxt = []
        for x, y in edge[i]:
            for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if n in seen[i] or n in blocked or not (lo[0] <= n[0] <= hi[0] and lo[1] <= n[1] <= hi[1]):
                    continue
                if n in seen[1 - i]:
                    return True
                seen[i].add(n)
                nxt.append(n)
        edge[i] = nxt
    return bool(seen[0] & seen[1])


def _runs(path, g):
    segs, i = [], 0
    while i < len(path) - 1:
        j = i + 1
        dx, dy = path[j][0] - path[i][0], path[j][1] - path[i][1]
        while j + 1 < len(path) and (path[j + 1][0] - path[j][0], path[j + 1][1] - path[j][1]) == (dx, dy):
            j += 1
        a, b = path[i], path[j]
        segs.append(((a[0] * g, a[1] * g), (b[0] * g, b[1] * g)))
        i = j
    return segs


def _stamp(blocked: set, x: float, y: float, r: float, g: float) -> None:
    """Block every grid point closer than `r` mm to (x, y) mm."""
    cx, cy, R2 = x / g, y / g, (r / g) ** 2 - 1e-9
    R = r / g
    for i in range(math.floor(cx - R), math.ceil(cx + R) + 1):
        for j in range(math.floor(cy - R), math.ceil(cy + R) + 1):
            if (i - cx) ** 2 + (j - cy) ** 2 < R2:
                blocked.add((i, j))


def _once(order, nets, size, g, clearance, width, pad, keepout, edge):
    pads = {n: [(float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else pad) for p in nets[n]] for n in nets}
    cells = {n: [(round(x / g), round(y / g)) for x, y, _ in pads[n]] for n in nets}
    # a trace starts at its pad's grid point; where that lies outside the pad, a stub joins them
    stub = {n: [math.hypot(c[0] * g - x, c[1] * g - y) > d / 2 for (x, y, d), c in zip(pads[n], cells[n])]
            for n in nets}
    # how far a net's own copper reaches round each pad centre: the pad, or the stub to its grid point
    reach = {n: [math.hypot(c[0] * g - x, c[1] * g - y) + width.get(n, 0.0) / 2 if s else d / 2
                 for (x, y, d), c, s in zip(pads[n], cells[n], stub[n])] for n in nets}
    used: dict = {}  # net -> grid points its trace holds
    segments: dict = {}
    failed: list = []
    why: dict = {}  # failed net -> index of a pad with no room for its trace, or None: no path
    for name in order:
        w = width.get(name, 0.0)
        half = w / 2
        lo = (math.ceil((half + edge) / g - 1e-9),) * 2
        hi = (math.floor((size[0] - half - edge) / g + 1e-9), math.floor((size[1] - half - edge) / g + 1e-9))
        blocked: set = set()
        # a point off the grid: a unit grid step can pass up to half a step closer than its ends, so widen
        off = lambda r: math.sqrt(r * r + (g / 2) ** 2)  # noqa: E731
        for other in nets:
            if other == name:
                continue
            for (x, y, _), r in zip(pads[other], reach[other]):
                _stamp(blocked, x, y, off(r + half + clearance), g)
        for x, y, d in keepout:
            _stamp(blocked, float(x), float(y), off(float(d) / 2 + half + clearance), g)
        for other, pts in used.items():  # grid point to grid point is exact for unit steps
            r = width.get(other, 0.0) / 2 + half + clearance
            for c in pts:
                _stamp(blocked, c[0] * g, c[1] * g, r, g)
        own = cells[name]
        cramped = next((i for i, c in enumerate(own)
                        if c in blocked or not (lo[0] <= c[0] <= hi[0] and lo[1] <= c[1] <= hi[1])), None)
        ok = bool(own) and cramped is None
        tree = set(own[:1])
        todo = list(dict.fromkeys(own[1:]))
        segs = []
        while ok and todo:
            todo.sort(key=lambda c: min(abs(c[0] - t[0]) + abs(c[1] - t[1]) for t in tree))
            goal = todo.pop(0)
            if goal in tree:
                continue
            path = _astar(tree, goal, blocked, lo, hi) if _joined(tree, goal, blocked, lo, hi) else None
            if path is None:
                ok = False
                break
            tree.update(path)
            segs += _runs(path, g)
        if not ok:
            failed.append(name)
            why[name] = cramped
            continue
        for (x, y, _), c, s in zip(pads[name], own, stub[name]):  # pad centre to its grid point, x then y
            if not s:
                continue
            gx, gy = c[0] * g, c[1] * g
            if abs(gx - x) > 1e-9:
                segs.append(((x, y), (gx, y)))
            if abs(gy - y) > 1e-9:
                segs.append(((gx, y), (gx, gy)))
        used[name] = tree
        segments[name] = segs
    return segments, failed, why


def route(nets: dict, size, grid: float = 0.5, clearance: float = 0.5, width: float | dict = WIDTH,
          pad: float = 1.7, edge: float = EDGE, holes=()) -> dict:
    width = {n: float(width.get(n, WIDTH) if isinstance(width, dict) else width) for n in nets}

    def span(pads):
        if not pads:
            return 0
        xs, ys = [p[0] for p in pads], [p[1] for p in pads]
        return (max(xs) - min(xs)) + (max(ys) - min(ys))

    order = sorted(nets, key=lambda n: span(nets[n]))
    best = None
    for _ in range(3):  # ponytail: net order only, no rip-up of a routed net; upgrade: negotiated congestion
        segments, failed, why = _once(order, nets, size, grid, clearance, width, pad, holes, edge)
        if best is None or len(failed) < len(best[1]):
            best = (segments, failed, why)
        if not failed:
            break
        order = failed + [n for n in order if n not in failed]
    return {"segments": best[0], "failed": best[1], "why": best[2]}


def trace_width(amps: float, dt: float = DT_RISE, cu_um: float = CU_UM, k: float = K_EXT) -> float:
    """Outer-layer trace width in mm for `amps` (IPC-2221 6.2), at least TRACE_MIN, rounded up to 0.01 mm."""
    if not amps or amps <= 0:
        return TRACE_MIN
    area_mil2 = (amps / (k * dt ** 0.44)) ** (1 / 0.725)
    w = area_mil2 / (cu_um / 25.4) * 0.0254  # mils of width over mils of thickness, then mm
    return max(TRACE_MIN, math.ceil(w * 100 - 1e-9) / 100)


def currents(design: Any, a: dict | None = None) -> dict[str, tuple[float, str]]:
    """The current a net's trace must carry, and its kind: a supply net its peak draw (`elec.power`,
    computed); a signal the largest pin current it declares (datasheet), else 0; ground 0 here, as what
    it carries depends on the board (`route_board`)."""
    from . import analyse, power
    a = a or analyse(design)
    peak = {p["net"]: float(p["i_max"] or 0.0) for p in power(design, a)}
    out = {}
    for n in a["nets"]:
        if n["name"] in peak:
            out[n["name"]] = (peak[n["name"]], "computed")
        elif n["kind"] == "gnd":
            out[n["name"]] = (0.0, "estimate")
        else:
            i = [float(a["pins"][p].get("i_max") or a["pins"][p].get("i_typ") or 0.0) for p in n["pins"]]
            out[n["name"]] = (max(i, default=0.0), "datasheet")
    return out


def board_nets(design: Any, b: dict, a: dict | None = None) -> tuple[dict, list]:
    """The pads `outputs.placed()` puts on board `b`, grouped by net: `({net: [(x, y, d)]}, keepout)`;
    the keepout is the board's holes and the pads of pins on no net."""
    nets, _, keepout = _by_net(design, b, a)
    return nets, keepout


def _by_net(design: Any, b: dict, a: dict | None = None) -> tuple[dict, dict, list]:
    from . import analyse
    from .outputs import placed
    a = a or analyse(design)
    nets: dict[str, list] = {}
    ids: dict[str, list] = {}
    keepout = [(float(o["pos"][0]), float(o["pos"][1]), float(o["d"])) for o in b["shape"]["ops"] if o.get("hole")]
    for pid, x, y, d, _ in placed(design, b, a):
        net = a["net_of"].get(pid)
        if net is None:
            keepout.append((x, y, d))
        else:
            nets.setdefault(net, []).append((x, y, d))
            ids.setdefault(net, []).append(pid)
    return nets, ids, keepout


def route_board(design: Any, b: dict, a: dict | None = None, grid: float = 0.5) -> dict:
    """Route the nets with two or more pads on board `b`. Returns route()'s result plus `width`
    {net: mm}, `current` {net: [A, kind]} and `pins` {net: [pin id per pad]}; a net on one pad only is
    neither routed nor failed.
    Ground carries the return of the supply nets this board joins, else its largest signal's current
    (an estimate)."""
    from . import analyse
    a = a or analyse(design)
    nets, ids, keepout = _by_net(design, b, a)
    nets = {n: p for n, p in nets.items() if len(p) > 1}
    amps = currents(design, a)
    kind = {n: a["by_name"][n]["kind"] for n in nets}
    back = sum(amps[n][0] for n in nets if kind[n] == "power") or max(
        (amps[n][0] for n in nets if kind[n] == "signal"), default=0.0)
    for n in nets:
        if kind[n] == "gnd":
            amps[n] = (back, "estimate")
    width = {n: trace_width(amps[n][0]) for n in nets}
    r = route(nets, b["size"][:2], grid=grid, clearance=CLEARANCE, width=width, holes=keepout, edge=EDGE)
    r["width"] = width
    r["current"] = {n: [round(amps[n][0], 3), amps[n][1]] for n in nets}
    r["pins"] = {n: ids[n] for n in nets}
    return r


def findings(design: Any, a: dict | None = None, b: dict | None = None) -> list:
    """`elec.route` (warn): a net whose pads on the carrier board (`outputs.board`) do not join on its
    top copper at the IPC-2221 width for its current. None when no pin has a `pos` on the board."""
    from ..model import Finding
    from . import analyse
    from .outputs import board
    a = a or analyse(design)
    if not any(p.get("pos") for p in a["pins"].values()):
        return []
    b = b or board(design)
    r = route_board(design, b, a)
    out = []
    for n in r["failed"]:
        i, kind, w, k = *r["current"][n], r["width"][n], r["why"].get(n)
        if k is not None:  # a pad of it has no room for the trace: placement, or a current for a wire
            pid = r["pins"][n][k]
            msg = (f"net {n}: pad {pid} has no room for its {w} mm trace (for {i:.3g} A), {CLEARANCE} mm from "
                   f"other copper and {EDGE} mm from the board edge")
            hint = "move the pins apart or in from the edge, or carry this current by wire"
        else:
            pid = r["pins"][n][0]
            msg = (f"net {n}: no path on the carrier board's top copper for its {w} mm trace (for {i:.3g} A), "
                   f"{CLEARANCE} mm from other copper")
            hint = "move its modules closer, give the board room, or join it with a wire"
        out.append(Finding("warn", "elec.route", a["pins"][pid]["path"], msg, value=w, unit="mm", kind=kind,
                           hint=hint))
    return out
