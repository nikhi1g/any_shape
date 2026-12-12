"""Static stability: will the design tip over?

The support polygon is the convex hull, in plan, of every point of the made and bought parts
within `tol` of the lowest one. Gravity acts at the centre of mass. A slope tilts gravity in the
design's frame; a side force acts at a point. For each hull edge the net moment about that edge
says whether the design rotates over it. Moments are N*mm, lengths mm, forces N.
"""
from __future__ import annotations

import math

G0 = 9.80665  # m/s^2, ISO 80000-3
DENSITY_FALLBACK = 1.0  # g/cm3: an estimate used only when a part has neither mass nor material


def _density(material: str | None) -> tuple[float | None, str]:
    """g/cm3 and its kind, from the library when it is there."""
    if not material:
        return None, "estimate"
    try:
        from ..lib import materials
        m = materials.get(material)
    except Exception:  # library not landed, or an unknown key
        return None, "estimate"
    for k in ("density_g_cm3", "density", "rho"):
        v = m.get(k) if isinstance(m, dict) else None
        if isinstance(v, dict):
            v = v.get("value")
        if v:
            v = float(v)
            fact = (m.get("facts") or {}).get(k) or {}
            kind = fact.get("kind") or m.get("kind") or "datasheet"
            return (v / 1000 if v > 100 else v), "estimate" if kind == "estimate" else "computed"  # kg/m3 or g/cm3
    return None, "estimate"


class NothingStands(ValueError):
    """No made or bought part to weigh: not a failure, there is nothing to judge."""


def mass_points(design, path: str = "", kinds=("made", "bought")) -> list[dict]:
    """Mass, centre of mass and world shape of every leaf: `[{node, mass_g, com, kind, shape}]`.

    Mass comes from `Node.props` (core.measure); without it, a stated `meta["mass_g"]` with its
    `mass_kind`, else volume times the material's density (scaled by the fill factor when printed).
    A leaf with `qty` N weighs N times one item, at the one place it is modeled, as the roll-up does.
    """
    from build123d import CenterOf
    out = []
    starts = [path] if isinstance(path, str) else list(path)
    for n in (x for st in starts for x in design.leaves(kinds, start=st)):
        if n.shape_key is None:  # its build failed; the evaluator already reported it
            continue
        shape = design.world_shape(n)  # a part that cannot be placed ends this: its weight must not vanish
        if shape.volume <= 1e-9 and not shape.faces():  # an empty part: nothing to stand on or weigh
            continue
        m, kind, com = n.props.get("mass_g"), n.props.get("mass_kind"), n.props.get("com")
        if m is None and n.meta.get("mass_g") is not None:
            m, kind = float(n.meta["mass_g"]), n.meta.get("mass_kind") or "datasheet"
        if com is None or m is None:
            vol = shape.volume
            com = list(shape.center(CenterOf.MASS)) if vol > 1e-9 else list(shape.center())
            if m is None:
                rho, kind = _density(n.material)
                if rho is None:
                    rho, kind = DENSITY_FALLBACK, "estimate"
                m = vol * rho / 1000
                if n.process == "fdm":  # as core.measure does (docs/design.md 3): infill is an estimate
                    proj = design.project
                    m *= float(proj.setting("print.fill_factor", 0.5)) if proj is not None else 0.5
                    kind = "estimate"
        q = max(int(n.qty if n.qty is not None else 1), 0)
        out.append({"node": n, "mass_g": float(m) * q, "com": [float(c) for c in com], "kind": kind or "estimate",
                    "shape": shape})
    return out


def _hull(pts):
    """Counter-clockwise convex hull of 2D points (monotone chain)."""
    pts = sorted(set(pts))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, hi = [], []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 1e-9:
            lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], p) <= 1e-9:
            hi.pop()
        hi.append(p)
    return lo[:-1] + hi[:-1]


def support_polygon(items: list[dict], tol: float = 0.05) -> tuple[list, float]:
    """Plan polygon (CCW) of the lowest contact, and the contact height.

    Each touching part is cut by a slab `tol` thick at the ground, so a wheel's line contact comes
    out exact up to its sag: the patch is at most sqrt(2 r tol) wide (2.4 mm for r = 60 mm at the
    default), which overstates the margin by at most that much.
    """
    from build123d import Box, Pos
    boxes = [(it, it["shape"].bounding_box()) for it in items]
    zmin = min(b.min.Z for _, b in boxes)
    pts = []
    for it, b in boxes:
        if b.min.Z > zmin + tol:
            continue
        slab = Pos((b.min.X + b.max.X) / 2, (b.min.Y + b.max.Y) / 2, zmin + tol / 2 - 0.5) * \
            Box(b.size.X + 2, b.size.Y + 2, tol + 1)
        try:
            cut = it["shape"] & slab
            verts = [v for v in cut.vertices()] if cut.volume > 0 else []
            verts = [(v.X, v.Y) for v in verts]
            if cut.volume > 0:
                tv, _ = cut.tessellate(max(tol, 0.01), 0.1)
                verts += [(v.X, v.Y) for v in tv]
        except Exception:  # ponytail: a failed boolean falls back to tessellated points near the ground
            tv, _ = it["shape"].tessellate(0.1, 0.1)
            verts = [(v.X, v.Y) for v in tv if v.Z <= zmin + max(tol, 0.2)]
        pts += [(round(x, 4), round(y, 4)) for x, y in verts]
    return _hull(pts), zmin


def bodies(design, gap: float = 1.0) -> list[list[str]]:
    """The root's children grouped into separate machines: children whose boxes come within `gap`
    mm of each other stand together. One group when the root is a single part."""
    kids = [c for c in design.root.children if any(n.shape_key for n in design.leaves(("made", "bought"), start=c.path))]
    if len(kids) < 2:
        return [[design.root.path]]
    boxes = []
    for c in kids:
        bb = None
        for n in design.leaves(("made", "bought"), start=c.path):
            if n.shape_key is None:
                continue
            b = design.world_shape(n).bounding_box()
            lo, hi = [b.min.X, b.min.Y, b.min.Z], [b.max.X, b.max.Y, b.max.Z]
            bb = (lo, hi) if bb is None else ([min(a, b_) for a, b_ in zip(bb[0], lo)], [max(a, b_) for a, b_ in zip(bb[1], hi)])
        boxes.append(bb)
    group = list(range(len(kids)))

    def find(i):
        while group[i] != i:
            i = group[i]
        return i
    for i in range(len(kids)):
        for j in range(i + 1, len(kids)):
            (a0, a1), (b0, b1) = boxes[i], boxes[j]
            if all(a0[k] <= b1[k] + gap and b0[k] <= a1[k] + gap for k in range(3)):
                group[find(i)] = find(j)
    out: dict = {}
    for i, c in enumerate(kids):
        out.setdefault(find(i), []).append(c.path)
    return list(out.values())


def _touch(a, b, gap: float) -> bool:
    return (a.min.X <= b.max.X + gap and b.min.X <= a.max.X + gap and a.min.Y <= b.max.Y + gap
            and b.min.Y <= a.max.Y + gap and a.min.Z <= b.max.Z + gap and b.min.Z <= a.max.Z + gap)


def payloads(design, items: list[dict], tol: float = 0.05, gap: float = 1.0) -> list[dict]:
    """Reference objects that ride on the machine made of `items` (a dish on a robot's deck, a parcel
    on a drone), as mass points like `mass_points` gives. One counts when it has a known mass, is not
    `towed` (a hitched cart is a body of its own), stays above the machine's lowest contact (else it
    stands on the ground itself, or it is the ground: a table, a slope), and touches the machine or
    another payload within `gap` mm."""
    from build123d import CenterOf
    if not items:
        return []
    boxes = [i["shape"].bounding_box() for i in items]
    zmin = min(b.min.Z for b in boxes)
    cands = []
    for n in design.leaves(("reference",)):
        meta = n.meta or {}
        if n.shape_key is None or meta.get("towed"):
            continue
        m, kind = n.props.get("mass_g"), n.props.get("mass_kind")
        if m is None and isinstance(meta.get("mass_g"), (int, float)):
            m, kind = float(meta["mass_g"]), meta.get("mass_kind") or "datasheet"
        if m is None:
            continue
        try:
            shape = design.world_shape(n)
        except Exception:
            continue
        bb = shape.bounding_box()
        if bb.min.Z <= zmin + tol:
            continue
        cands.append((n, float(m), kind, shape, bb))
    out, grew = [], True
    while grew:  # a cup on a dish on the deck rides too
        grew = False
        for c in list(cands):
            if any(_touch(c[4], b, gap) for b in boxes):
                n, m, kind, shape, bb = c
                com = n.props.get("com")
                if com is None:
                    com = list(shape.center(CenterOf.MASS)) if shape.volume > 1e-9 else list(shape.center())
                q = max(int(n.qty if n.qty is not None else 1), 0)
                out.append({"node": n, "mass_g": m * q, "com": [float(x) for x in com], "kind": kind or "estimate",
                            "shape": shape, "payload": True})
                boxes.append(bb)
                cands.remove(c)
                grew = True
    return out


def stance(design, path="", tol: float = 0.05, payload: bool = True, support=None) -> dict:
    """What tipping needs, computed once: `{items, polygon, z0}`. `path` is a node or a list of nodes
    standing together (see `bodies`); with `payload`, the reference objects riding on it count.
    `support` (a node or a list) names what stands on the ground, when the lowest contact of the
    whole is not it (an arm reaching below its base plate)."""
    items = mass_points(design, path)
    if not items:
        where = path if isinstance(path, str) else ",".join(path)
        raise NothingStands(f"tipping: no made or bought parts under {where or 'the root'}")
    feet = items if support is None else mass_points(design, support)
    if not feet:
        raise NothingStands(f"tipping: no made or bought parts under the support {support!r}")
    poly, z0 = support_polygon(feet, tol)
    if payload:
        items = items + payloads(design, items, tol)
    return {"items": items, "polygon": poly, "z0": z0}


TIPPING_VALID = ("static equilibrium of rigid bodies on rigid ground; no sliding, no inertial load from braking, "
                 "turning or a bump; the ground slope and any force are as given")


def tipping(design, slope_deg: float = 0.0, force=None, at=None, *, path="", tol: float = 0.05,
            slope_dir: float | None = None, payload: bool = True, stand: dict | None = None,
            support=None) -> dict:
    """Tipping margin of the design standing on its lowest contact.

    `slope_deg` tilts the ground; downhill points at `slope_dir` (degrees from +X in plan), or, when
    None, toward each edge in turn: the worst case. `force` is an (x, y, z) vector in newtons, or a
    magnitude pushed horizontally outward over each edge in turn; it acts at `at` (x, y, z), by
    default the centre of mass. Reference objects riding on the design count as payload unless
    `payload` is False. Returns `stable`, `margin_mm` (how far the line of action of the resultant
    lies inside the worst edge), `margin_nmm`, `axis` (that edge, two 3D points),
    `critical_slope_deg`, `com`, `mass_g`, `polygon`, `kind`, and `payload` (paths) when any.
    `stand` reuses a `stance(...)` across calls; `support` names what stands on the ground (see `stance`).
    """
    st = stand if stand is not None else stance(design, path, tol, payload, support)
    items, poly, z0 = st["items"], st["polygon"], st["z0"]
    if not payload:
        items = [i for i in items if not i.get("payload")]
    M = sum(i["mass_g"] for i in items)
    com = [sum(i["mass_g"] * i["com"][k] for i in items) / M for k in range(3)]
    W = M / 1000 * G0
    h = com[2] - z0
    th = math.radians(slope_deg)
    P = list(at) if at is not None else com
    mass_kind = "estimate" if any(i["kind"] == "estimate" for i in items) else "computed"
    base = {"com": [round(c, 2) for c in com], "mass_g": round(M, 1), "mass_kind": mass_kind,
            "height_mm": round(h, 2), "polygon": [[round(x, 2), round(y, 2)] for x, y in poly],
            "contact_z": round(z0, 3), "slope_deg": slope_deg, "kind": mass_kind, "valid": TIPPING_VALID}
    riding = [i["node"].path for i in items if i.get("payload")]
    if riding:
        base["payload"] = riding
    if len(poly) < 3:
        a = poly[0] if poly else (com[0], com[1])
        b = poly[-1] if poly else a
        return {**base, "stable": False, "margin_mm": 0.0, "margin_nmm": 0.0, "critical_slope_deg": 0.0,
                "axis": [[a[0], a[1], z0], [b[0], b[1], z0]],
                "msg": "the contact is a point or a line: it balances at best"}
    worst = None
    for i, a in enumerate(poly):
        b = poly[(i + 1) % len(poly)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy)
        if L < 1e-9:
            continue
        n = (dy / L, -dx / L)  # outward for a CCW polygon
        e = (-n[1], n[0], 0.0)  # rotating +e tips the top outward over this edge
        d_in = n[0] * (a[0] - com[0]) + n[1] * (a[1] - com[1])  # com inside: positive
        down = n if slope_dir is None else (math.cos(math.radians(slope_dir)), math.sin(math.radians(slope_dir)))
        g = (W * math.sin(th) * down[0], W * math.sin(th) * down[1], -W * math.cos(th))
        if force is None:
            F = (0.0, 0.0, 0.0)
        elif isinstance(force, (int, float)):
            F = (force * n[0], force * n[1], 0.0)
        else:
            F = tuple(float(f) for f in force)
        tau = _moment(e, a, z0, com, g) + _moment(e, a, z0, P, F)
        vert = W * math.cos(th) - F[2]
        crit = math.degrees(math.atan2(d_in, h)) if h > 0 else 90.0
        rec = {"margin_nmm": -tau, "margin_mm": -tau / vert if vert > 0 else None,
               "axis": [[a[0], a[1], z0], [b[0], b[1], z0]], "critical_slope_deg": crit, "edge": i}
        if worst is None or rec["margin_nmm"] < worst["margin_nmm"]:
            worst = rec
        base["critical_slope_deg"] = min(base.get("critical_slope_deg", 90.0), crit)
    crit = base.pop("critical_slope_deg")
    if worst["margin_mm"] is None:
        base["msg"] = "the force lifts it off the ground"
    stable = worst["margin_nmm"] > 0 and worst["margin_mm"] is not None
    return {**base, "stable": stable, "margin_mm": None if worst["margin_mm"] is None else round(worst["margin_mm"], 2),
            "margin_nmm": round(worst["margin_nmm"], 1), "critical_slope_deg": round(crit, 2),
            "axis": [[round(c, 2) for c in p] for p in worst["axis"]], "edge": worst["edge"]}


def _moment(e, a, z0, p, f) -> float:
    r = (p[0] - a[0], p[1] - a[1], p[2] - z0)
    m = (r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0])
    return e[0] * m[0] + e[1] * m[1] + e[2] * m[2]


def bolt_group(bolts, force, at=(0.0, 0.0), d: float | None = None) -> dict:
    """Shear in each bolt of a group under an in-plane force acting at a point.

    `bolts` [(x, y)] in mm, `force` (fx, fy) in N, `at` its point of action. Each bolt takes an equal
    share of the force (primary shear) plus a share of the moment about the group centroid in
    proportion to its distance (secondary shear), added as vectors: Shigley's Mechanical
    Engineering Design, 10th ed., Sec. 8-12, Eqs. 8-56 and 8-57. With `d`, the shear stress on the
    unthreaded shank. Returns `{loads: [N], max_n, worst: index, centroid, moment_nmm, stress_mpa}`.
    """
    n = len(bolts)
    if n == 0:
        raise ValueError("bolt_group: no bolts")
    cx = sum(b[0] for b in bolts) / n
    cy = sum(b[1] for b in bolts) / n
    fx, fy = float(force[0]), float(force[1])
    M = (at[0] - cx) * fy - (at[1] - cy) * fx  # about the centroid, counter-clockwise positive
    r2 = sum((b[0] - cx) ** 2 + (b[1] - cy) ** 2 for b in bolts)
    loads = []
    for x, y in bolts:
        rx, ry = x - cx, y - cy
        sx, sy = (-M * ry / r2, M * rx / r2) if r2 > 0 else (0.0, 0.0)  # perpendicular to r, along M
        loads.append(math.hypot(fx / n + sx, fy / n + sy))
    k = max(range(n), key=loads.__getitem__)
    out = {"loads": [round(v, 2) for v in loads], "max_n": round(loads[k], 2), "worst": k,
           "centroid": [round(cx, 3), round(cy, 3)], "moment_nmm": round(M, 1), "kind": "computed"}
    if d:
        out["stress_mpa"] = round(loads[k] / (math.pi * d * d / 4), 3)
    if r2 == 0 and abs(M) > 1e-9:
        raise ValueError("bolt_group: one bolt position cannot carry a moment")
    return out
