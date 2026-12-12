"""An assembly sheet: the isometric of the whole assembly, item balloons and a parts list."""
from __future__ import annotations

import json
import math

from .dl import Sheet, bounds
from .part import Placed, pick_scale
from .sheet import TB_H, TB_W, TOLERANCE, mass_text, new_sheet, scale_text, table, title_block
from .views import project, to_view

PARTS_COLS = [("ITEM", 10), ("QTY", 10), ("NAME", 40), ("NUMBER", 60), ("MATERIAL / SUPPLIER", 44), ("KIND", 16)]
PARTS_W = sum(w for _, w in PARTS_COLS)
BALLOON_R = 4.5
IDENTITY = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def placed_shape(design, n):
    """The leaf's shape where it sits in the design."""
    shape = design.shape(n)
    if [float(x) for x in n.world] == IDENTITY:
        return shape
    try:
        from ..core.frames import to_location
        return shape.moved(to_location(n.world))
    except ImportError:  # ponytail: until geom lands its frames module
        from build123d import Location
        from OCP.gp import gp_Trsf
        m = n.world
        t = gp_Trsf()
        t.SetValues(*m[:12])
        return shape.moved(Location(t))


def explode_offsets(design, node, nodes: list, k: float = 1.0) -> dict:
    """id(leaf) -> its (dx, dy, dz) in the exploded view: render's explode (removal order, each
    part along the axis its neighbours leave free, the first child of each assembly staying), run
    on the parts' meshes. A part whose mesh cannot be had stays where it is assembled."""
    import numpy as np

    from ..render.explode import explode

    meshes: dict = {}  # one per distinct part: explode caches its surface samples in it
    its = []
    for n in nodes:
        try:
            if n.shape_key not in meshes:
                m = design.mesh(n)
                meshes[n.shape_key] = {"pos": np.asarray(m.positions, np.float64).reshape(-1, 3),
                                       "tri": np.asarray(m.triangles, np.int64).reshape(-1, 3)}
            mesh = meshes[n.shape_key]
        except Exception:  # noqa: BLE001: a part without a mesh is drawn where it sits
            continue
        if not len(mesh["pos"]):
            continue
        w = np.array(n.world, np.float64).reshape(4, 4)
        pts = mesh["pos"] @ w[:3, :3].T + w[:3, 3]
        its.append({"node": n, "m": w, "t": w[:3, 3].copy(), "lo": pts.min(0), "hi": pts.max(0), "mesh": mesh})
    if len(its) > 1:
        explode(its, node.path, k)
    return {id(it["node"]): it["m"][:3, 3] - it["t"] for it in its}


def visible_grid(ents, cell: float) -> set:
    """Cells of a hash grid touched by the visible lines of a view: a point is in sight when its
    cell or a neighbour is touched. Linear in the length of the drawing."""
    cells = set()

    def run(pts):
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            n = max(1, int(math.dist((x0, y0), (x1, y1)) / (cell / 2)))
            for k in range(n + 1):
                cells.add((round((x0 + (x1 - x0) * k / n) / cell), round((y0 + (y1 - y0) * k / n) / cell)))

    for e in ents:
        if e[0] == "line":
            run([(e[1], e[2]), (e[3], e[4])])
        elif e[0] == "arc":
            _, cx, cy, r, a0, a1 = e
            n = max(8, int(r * math.radians(a1 - a0) / (cell / 2)))
            run([(cx + r * math.cos(math.radians(a0 + (a1 - a0) * k / n)),
                  cy + r * math.sin(math.radians(a0 + (a1 - a0) * k / n))) for k in range(n + 1)])
        else:
            run(e[1])
    return cells


def anchor(shape, grid: set, cell: float) -> tuple | None:
    """A point of `shape`'s own edges that is in sight in the iso view, near its middle."""
    bb = shape.bounding_box()
    mid = to_view("iso", ((bb.min.X + bb.max.X) / 2, (bb.min.Y + bb.max.Y) / 2, (bb.min.Z + bb.max.Z) / 2))
    def seen(q):
        i, j = round(q[0] / cell), round(q[1] / cell)
        return any((i + a, j + b) in grid for a in (-1, 0, 1) for b in (-1, 0, 1))

    best = None
    for e in shape.edges()[:400]:  # ponytail: very detailed parts sample their first 400 edges
        qs = [to_view("iso", tuple(e.position_at(t))) for t in (0.3, 0.5, 0.7)]
        if all(seen(q) for q in qs):  # a whole stretch in sight, not a crossing of another line
            d = math.dist(qs[1], mid)
            if best is None or d < best[0]:
                best = (d, qs[1])
    return best[1] if best else None


def item_key(n) -> str:
    return n.shape_key or f"{n.definition}|{n.key}|{json.dumps(n.params, sort_keys=True, default=str)}"


def bought_offers(design, path: str) -> dict:
    """node path -> the offer the bill chose for that bought part (supplier, pn), so the parts list
    and the bill name the same thing. Empty when the bill cannot be had."""
    try:
        from ..bom import rollup
        lines = rollup(design, path).get("lines", [])
    except Exception:  # noqa: BLE001: the drawing stands without the bill; the catalog key names it
        return {}
    return {p: ln for ln in lines if ln.get("kind") == "bought" and ln.get("pn") for p in ln.get("paths") or ()}


def items(design, node, project_name: str = "", offers: dict | None = None) -> list[dict]:
    """One line per distinct made or bought item below `node`, in tree order. A made item's
    number is its part drawing's number, so the parts list leads to the sheet that makes it; a
    bought item's is the supplier's part number of the bill's offer (`offers`), else its catalog key.
    `material` is a made item's material, a bought item's supplier."""
    out: dict = {}
    offers = offers or {}
    for n in design.leaves(("made", "bought"), start=node.path):
        if n.shape_key is None:  # its build failed: the finding says so; there is nothing to draw
            continue
        k = item_key(n)
        if k not in out:
            o = offers.get(n.path) or {}
            out[k] = {"item": len(out) + 1, "qty": 0, "nodes": [], "name": n.name, "kind": n.kind,
                      "material": (n.material if n.kind == "made" else o.get("supplier")) or "-",
                      "number": str(n.meta.get("number") or n.meta.get("pn") or (
                          "-".join(x for x in (project_name, n.path.replace("/", "-")) if x).upper() if n.kind == "made"
                          else o.get("pn") or n.key or n.definition or "-"))}
        out[k]["qty"] += n.qty
        out[k]["nodes"].append(n)
    return list(out.values())


def _crossing(p, q, r, t) -> bool:
    """Segments pq and rt cross at a point inside both."""
    o = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])  # noqa: E731
    return o(p, q, r) * o(p, q, t) < -1e-9 and o(r, t, p) * o(r, t, q) < -1e-9


def balloon_places(anchors: list, ring: tuple) -> list:
    """Balloon centres for leaders to `anchors`, spread evenly round the box (cx, cy, rx, ry) about
    the view. The anchors, in angular order about the centre, take the balloons in the same order
    round the box, turned to the start that makes the leaders shortest together. Where two leaders
    still cross (anchors near the centre), their balloons are swapped: that shortens both together
    (the triangle inequality), so the swaps end, with no two leaders crossing."""
    cx, cy, rx, ry = ring
    n = len(anchors)
    gap = 2 * BALLOON_R + 2.0
    per = 4 * (rx + ry)
    sides = [((cx + rx, cy - ry), (0, 1), 2 * ry), ((cx + rx, cy + ry), (-1, 0), 2 * rx),
             ((cx - rx, cy + ry), (0, -1), 2 * ry), ((cx - rx, cy - ry), (1, 0), 2 * rx)]

    def at(s):  # the point `s` along the box, anticlockwise from its lower right corner
        s %= per
        for (x0, y0), (dx, dy), L in sides:
            if s <= L:
                return (x0 + dx * s, y0 + dy * s)
            s -= L
        return sides[0][0]

    m = max(n, int(per // gap))
    slots: list = []
    for k in range(m):  # a balloon apart along the box; one too near a corner's other side is dropped
        q = at(per * (k + 0.5) / m)
        if all(math.dist(q, p) >= gap - 1e-9 for p in slots):
            slots.append(q)
    if len(slots) < n:  # ponytail: more items than the ring holds overlap; a second ring when one needs it
        slots = [at(per * (k + 0.5) / n) for k in range(n)]
    order = sorted(range(n), key=lambda j: math.atan2(anchors[j][1] - cy, anchors[j][0] - cx))
    M = len(slots)
    best = None
    for o in range(M):
        pick = [slots[(o + (k * M) // n) % M] for k in range(n)]
        cost = sum(math.dist(anchors[j], q) for j, q in zip(order, pick))
        if best is None or cost < best[0]:
            best = (cost, pick)
    out = [None] * n
    for j, q in zip(order, best[1]):
        out[j] = q
    for _ in range(n * n):
        swap = next(((i, j) for i in range(n) for j in range(i + 1, n)
                     if _crossing(out[i], anchors[i], out[j], anchors[j])), None)
        if swap is None:
            break
        i, j = swap
        out[i], out[j] = out[j], out[i]
    return out


def assembly_sheet(design, node, sheet: str = "A3", project_name: str = "", explode: float = 1.0) -> Sheet:
    """The exploded isometric (`explode` 0 draws it assembled), a balloon and leader per distinct
    part, keyed to the parts list over the title block."""
    from build123d import Compound, Location

    sh, fr = new_sheet(sheet)
    its = items(design, node, project_name, bought_offers(design, node.path))
    if not its:
        raise ValueError(f"nothing to draw under {node.path or '/'}: no made or bought part with a shape")
    nodes = [n for it in its for n in it["nodes"]]
    off = explode_offsets(design, node, nodes, explode) if explode else {}
    shapes = {}
    for n in nodes:
        s = placed_shape(design, n)
        d = off.get(id(n))
        if d is not None and any(abs(x) > 1e-9 for x in d):
            s = s.moved(Location(tuple(float(x) for x in d)))
        shapes[id(n)] = s
    vis, _ = project(Compound(list(shapes.values())), "iso", hidden=False)
    b = bounds(vis) or (0, 0, 1, 1)
    w, h = b[2] - b[0], b[3] - b[1]

    th = (len(its) + 1) * 6.0
    band = TB_H + 4 + th
    ring = 22.0  # room for balloons round the view
    # the view goes over the parts list and title block, or beside them: whichever draws it larger
    best = None
    for area in ((fr[0], fr[1] + band, fr[2], fr[3]), (fr[0], fr[1], fr[2] - max(TB_W, PARTS_W) - 4, fr[3])):
        aw, ah = area[2] - area[0], area[3] - area[1]
        sc = pick_scale(w, h, 2 * ring, 2 * ring, aw, ah) if aw > 2 * ring and ah > 2 * ring else 0.0
        if best is None or (sc, aw * ah) > best[:2]:
            best = (sc, aw * ah, area)
    s, _, area = best
    s = s or 1 / 1000
    aw, ah = area[2] - area[0], area[3] - area[1]
    ox = area[0] + (aw - s * w) / 2
    oy = area[1] + (ah - s * h) / 2
    pl = Placed(ox, oy, s, b[0], b[1], w, h)
    pl.draw(sh, vis, "visible")
    vb = pl.box
    sh.views.append(vb)

    # balloons: each item's anchor is a point of its first instance in sight; balloons sit on a ring
    # outside the view, a balloon apart, each at the place that makes the leaders shortest together
    cx, cy = (vb[0] + vb[2]) / 2, (vb[1] + vb[3]) / 2
    rx, ry = (vb[2] - vb[0]) / 2 + ring / 2 + 2, (vb[3] - vb[1]) / 2 + ring / 2 + 2
    cell = max(w, h) / 500
    grid = visible_grid(vis, cell)
    marks = []
    for it in its:
        q = None
        for n in it["nodes"]:  # the first instance in sight
            q = anchor(shapes[id(n)], grid, cell)
            if q:
                break
        if q is None:  # hidden behind other parts: point at its centre
            bb = shapes[id(it["nodes"][0])].bounding_box()
            q = to_view("iso", ((bb.min.X + bb.max.X) / 2, (bb.min.Y + bb.max.Y) / 2, (bb.min.Z + bb.max.Z) / 2))
        marks.append((pl.p(*q), it["item"]))
    sh.info["balloons"] = []
    for (bx, by), ((ax, ay), num) in zip(balloon_places([a for a, _ in marks], (cx, cy, rx, ry)), marks):
        sh.info["balloons"].append({"item": num, "at": (bx, by), "to": (ax, ay)})
        d = math.dist((bx, by), (ax, ay)) or 1.0
        ex, ey = bx + (ax - bx) * BALLOON_R / d, by + (ay - by) * BALLOON_R / d
        sh.line(ex, ey, ax, ay, "dim")
        sh.poly([(ax + 0.6 * math.cos(k * math.pi / 4), ay + 0.6 * math.sin(k * math.pi / 4)) for k in range(8)],
                "dim", closed=True, fill=True)
        sh.arc(bx, by, BALLOON_R, layer="dim")
        sh.text(bx, by - 1.75, str(num), 3.5, "middle")

    rows = [[str(it["item"]), str(it["qty"]), it["name"], it["number"], it["material"], it["kind"]] for it in its]
    table(sh, fr[2], fr[1] + TB_H + 4, PARTS_COLS, rows, header_top=False)
    p = node.props or {}
    mass = p.get("mass_g")
    meta = node.meta or {}
    title_block(sh, fr, {
        "title": (node.name or project_name or "ASSEMBLY").replace("_", " ").upper(),
        "number": str(meta.get("number") or "-".join(x for x in (project_name, node.path.replace("/", "-")) if x) or "-").upper(),
        "material": "SEE PARTS LIST",
        "finish": meta.get("finish", "-"),
        "mass": mass_text(mass, p.get("mass_kind")),
        "owner": (project_name or "-").replace("_", " ").upper(),
        "qty": str(getattr(node, "qty", 1) or 1),
        "tolerance": meta.get("tolerance", TOLERANCE),
        "scale": scale_text(s),
        "rev": meta.get("rev", "A"),
    })
    sh.info.update(title=node.name or project_name, scale=s, scale_text=scale_text(s), views=["iso"], exploded=explode,
                   items=[{k: v for k, v in it.items() if k != "nodes"} for it in its])
    return sh
