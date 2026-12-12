"""Can each made part be made the way the design says? `printability` and `dfm`, each `fn(design)`.

Limits are settings with defaults from published design guides (kind estimate: a guide's
recommendation, not a law). The geometry they are compared with is computed from the part.
"""
from __future__ import annotations

import math
from collections import defaultdict

import numpy as np

from anyshape.model import Finding

from . import common
from .geo import BED_MIN_MM2, BED_TALL, steady

PRINT_WALL = {"sla": 0.4, "sls": 0.7}  # mm; fdm is two nozzle widths. Formlabs and EOS design guides (estimate)
CNC = {  # settings.cnc defaults; Hubs (Protolabs Network) CNC machining design guide (estimate)
    "tool_d": 3.0,  # smallest end mill assumed, mm
    "min_wall_metal": 0.8, "min_wall_plastic": 1.5,  # recommended minimum wall, mm
    "hole_depth_d": 6.0,  # deepest hole worth drilling, in diameters
    "pocket_depth_w": 4.0,  # deepest cavity worth milling, in widths
}
LASER = {"max_thickness": 12.7}  # mm, settings.laser: 1/2 in, the thickest common online laser stock (estimate)


def _f(sev, code, node, msg, data=None, **kw) -> Finding:
    return Finding(sev, code, node.path, msg, **kw, data=data or {})


# -- printing --------------------------------------------------------------------------------
def printability(design) -> list[Finding]:
    """Each printed part stood on its best of six faces: fit in the build volume, overhang area, walls under two nozzle widths, bed contact, holes too near an edge."""
    out = []
    for g in common.groups(design, [n for n in common.made_nodes(design) if common.process_of(n) in common.PRINTED]):
        out += _once(g, _material(g["node"], "print.material") + for_process(design, g["node"], common.process_of(g["node"])))
    return out


def _material(node, code: str) -> list[Finding]:
    """A material the library does not know: weighed and priced as its class, which may be far off."""
    if not node.material or common.known_material(node.material):
        return []
    hint = "anyshape lib --kind materials"
    try:
        from anyshape.lib import materials
        materials.get(node.material)
    except KeyError as e:  # the library's own words, with the nearest keys when it has them
        hint = str(e.args[0]) if e.args else hint
    except Exception:
        pass
    return [_f("warn", code, node, f"material {node.material!r} is unknown; weighed and priced as "
               f"{common.material_class(node.material)}", hint=hint)]


def _once(group: dict, findings: list[Finding]) -> list[Finding]:
    """Findings of one of identical parts, said once: the copies are named in the message."""
    more = group["paths"][1:]
    if more:
        tail = f"; the same for {', '.join(more[:3])}" + (f" and {len(more) - 3} more" if len(more) > 3 else "")
        for f in findings:
            f.msg += tail
    return findings


def for_process(design, node, proc: str) -> list[Finding]:
    """The findings of one part as if made by `proc`: what `make` compares alternatives with."""
    if proc not in common.PRINTED:
        try:
            shape, part = design.shape(node), common.part_of(design, node)
        except Exception as e:
            return [_f("info", "dfm.skipped", node, f"no geometry to check: {e}")]
        if part.volume <= 1e-9:
            return [_f("error", "dfm.not_solid", node, "no solid here (a face, a wire or an open shell): nothing to make",
                       hint="give it thickness, e.g. extrude the face")]
        fn = {"cnc": _cnc, "laser": _laser, "sheet": _sheet, "pcb": lambda *a: []}.get(proc)
        if fn is None:
            return [_f("info", "dfm.unknown_process", node, f"no checks for process {proc!r}")]
        out = _size(node, part, proc) + fn(design, node, shape, part)
        if proc == "pcb":
            return out
        return out + hole_edges(design, node, shape, part, "dfm.hole_edge", _min_wall(design, node, part, proc))
    from .printing import orient, overhang_deg, printer
    cfg = printer(design)
    out = []
    try:
        part = common.part_of(design, node)
    except Exception as e:
        return [_f("info", "print.skipped", node, f"no geometry to check: {e}")]
    if part.volume <= 1e-9:
        return [_f("error", "print.not_solid", node, "no solid here (a face, a wire or an open shell): nothing to print",
                   hint="give it thickness, e.g. extrude the face")]
    o = orient(part, cfg, proc)
    rho, kind, _ = common.density(node.material)
    out.append(_f("info", "print.volume", node, f"{part.volume / 1000:.1f} cm3, about "
                  f"{part.volume / 1000 * rho:.0f} g solid", value=round(part.volume, 1), unit="mm3"))
    if not o["fits"]:
        from .printing import split_plan
        size = (part.hi - part.lo).round(1).tolist()
        sp = split_plan(size, cfg["volume"])
        # A warning, not an error: `print` cuts it into pieces that fit, with dowel holes to join them.
        out.append(_f("warn", "print.fit", node, f"{size} mm does not fit the {cfg['volume']} mm build volume; "
                      f"printed as {sp['pieces']} pieces of about {sp['piece_mm']} mm joined on dowels",
                      hint="anyshape print splits it and writes each piece; or set printer.volume, or make it smaller"))
    if proc != "sls" and o["overhang_mm2"] > cfg["max_overhang_mm2"]:
        sup = part.support_mm3(o)
        out.append(_f("warn", "print.overhang", node,
                      f"{o['overhang_mm2']:.0f} mm2 overhangs past {overhang_deg(cfg, proc):g} deg standing {o['up']}; "
                      f"about {sup / 1000:.1f} cm3 of support", value=round(o["overhang_mm2"], 1),
                      limit=cfg["max_overhang_mm2"], unit="mm2", hint="chamfer the overhangs to 45 deg or accept supports",
                      data=_overhang_faces(design, node, o["up"], overhang_deg(cfg, proc))))
    wall = PRINT_WALL.get(proc, 2 * cfg["nozzle"])
    out += _thin(node, part, wall, "print.thin_wall", f"two nozzle widths" if proc == "fdm" else f"the {proc} guide")
    try:
        out += hole_edges(design, node, design.shape(node), part, "print.hole_edge", wall)
    except Exception as e:  # nobody knows these holes hold; the other findings stand
        out.append(_f("error", "print.skipped", node, f"hole edge distance not checked: {type(e).__name__}: {e}",
                      hint="reproduce with `anyshape check --only printability`"))
    if proc == "fdm" and o["fits"] and not steady(o):
        bed = o["bed_mm2"]
        out.append(_f("warn", "print.bed", node, f"{bed:.0f} mm2 on the bed for {o['height']:.0f} mm of height",
                      value=round(bed, 1), limit=BED_MIN_MM2, unit="mm2",
                      hint=f"add a brim or a flat face to stand on (rule of thumb: {BED_MIN_MM2:g} mm2, "
                           f"height under {BED_TALL:g} x sqrt(contact))"))
    return out


def _overhang_faces(design, node, up: str, deg: float) -> dict | None:
    """{"faces": ids in the part's ASM1 mesh, "up": the part's own direction that prints upward}: the
    faces of the stand the finding names, on the mesh the window draws. None when there is no mesh."""
    from .geo import UPS
    from .overhang import overhangs
    u = [int(round(x)) for x in UPS[up][2]]
    try:
        faces = overhangs(design.mesh(node), u, deg)["faces"]
    except Exception:  # no mesh to name faces on: the finding stands on its area alone
        return None
    return {"faces": faces, "up": u}


LIB_PROCESS = {"cnc": "cnc_mill", "laser": "laser_cut", "sheet": "sheet_metal", "pcb": "pcb"}


def _size(node, part, proc: str) -> list[Finding]:
    """A part larger than the usual machine for its process (the library's `max_size_mm`), any way round."""
    try:
        from anyshape.lib import processes
        rec = processes.get(LIB_PROCESS[proc])
        lim, fact = [float(v) for v in rec["max_size_mm"]], rec.get("facts", {}).get("max_size_mm", {})
    except Exception:
        return []
    kind, src = fact.get("kind", "estimate"), fact.get("source", "process library")
    size = sorted((part.hi - part.lo).tolist(), reverse=True)
    if all(a <= b + 1e-6 for a, b in zip(size, sorted(lim, reverse=True))):
        return []
    return [_f("warn", "dfm.size", node, f"{[round(v, 1) for v in size]} mm is larger than {lim} mm, the usual "
               f"{proc} machine ({kind}, {src}); few shops take it", value=round(size[0], 1),
               limit=float(max(lim)), unit="mm", hint="split it into parts that fit, or ask for a larger machine")]


def _thin(node, part, limit: float, code: str, why: str, mask=None) -> list[Finding]:
    idx, d = part.thickness(mask)
    thin = np.isfinite(d) & (d < limit - 1e-3)
    area = float(part.area[idx][thin].sum())
    if area < 1.0:  # slivers where a fillet meets an edge are not walls
        return []
    return [_f("warn", code, node, f"walls down to {d[thin].min():.2f} mm over {area:.0f} mm2, under {limit:g} mm ({why})",
               value=round(float(d[thin].min()), 2), limit=limit, unit="mm", hint="thicken those walls")]


# -- B-rep features ----------------------------------------------------------------------
def cylinders(shape) -> list[dict]:
    """Concave cylinders (holes and inside fillets), faces on one axis and radius merged."""
    from build123d import GeomType
    groups = defaultdict(lambda: {"area": 0.0, "lo": math.inf, "hi": -math.inf, "notch": False})
    faces = shape.faces()
    faces_of = defaultdict(list)
    for f in faces:
        for e in f.edges():
            faces_of[hash(e)].append(f)
    for f in faces:
        if f.geom_type != GeomType.CYLINDER:
            continue
        ax, r = f.axis_of_rotation, f.radius
        o, d = ax.position, ax.direction
        p = f.position_at(0.5, 0.5)
        v = p - o
        radial = v - d * v.dot(d)
        if f.normal_at(p).dot(radial) >= 0:
            continue  # convex: a boss or an outside round
        dv = np.array([d.X, d.Y, d.Z])
        if dv[np.argmax(np.abs(dv))] < 0:
            dv = -dv
        ov = np.array([o.X, o.Y, o.Z])
        foot = ov - dv * ov.dot(dv)
        key = (round(r, 3), *np.round(dv, 3), *np.round(foot, 2))
        g = groups[key]
        g.update(r=r, axis=dv, foot=foot)
        g["area"] += f.area
        for e in f.edges():  # a fillet meets its neighbours tangent; a hole cut by an edge does not
            if e.geom_type != GeomType.LINE or abs(e.tangent_at(0.5).dot(d)) < 0.999:
                continue
            q = e.position_at(0.5)
            for o in faces_of[hash(e)]:
                if o is not f and not o.is_same(f) and abs(o.normal_at(q).dot(f.normal_at(q))) < 0.996:
                    g["notch"] = True
        for vt in f.vertices():
            t = np.array([vt.X, vt.Y, vt.Z]).dot(dv)
            g["lo"], g["hi"] = min(g["lo"], t), max(g["hi"], t)
    out = []
    for g in groups.values():
        depth = g["hi"] - g["lo"]
        if depth <= 0:
            continue
        frac = g["area"] / (2 * math.pi * g["r"] * depth)
        out.append({"d": 2 * g["r"], "r": g["r"], "depth": depth, "axis": g["axis"].tolist(),
                    "full": frac > 0.95, "notch": g["notch"] and frac <= 0.95, "span_deg": round(360 * min(frac, 1.0)),
                    "c": (g["foot"] + g["axis"] * (g["lo"] + g["hi"]) / 2).tolist(),
                    "at": (g["foot"] + g["axis"] * (g["lo"] + g["hi"]) / 2).round(1).tolist()})
    return out


LIGAMENT = {"d": 0.5, "cap": 2.0}  # settings.holes: material between a hole and an edge, at least d x 0.5 up to 2 mm,
# and never under the process's minimum wall (rule of thumb from fastener edge distances, estimate)


def hole_edges(design, node, shape, part, code: str, wall: float) -> list[Finding]:
    """Holes cut open by an edge, and holes with less material to the nearest edge (or the next
    hole) than half their diameter, capped at 2 mm, or than `wall`, the process's minimum wall."""
    cfg = {**LIGAMENT, **(common.setting(design, "holes", {}) or {})}
    out = []
    for h in cylinders(shape):
        if h["notch"]:
            hook = h["span_deg"] > 180  # material wraps past half the hole: a hook or a snap, likely on purpose
            out.append(_f("info" if hook else "warn", code, node,
                          f"hole {h['d']:.1f} mm at {h['at']} is cut open by an edge ({h['span_deg']} deg of it left)"
                          + ("; fine for a hook or a clip" if hook else ""), value=float(h["span_deg"]), unit="deg",
                          hint="move it inside the edge, or make the opening a slot"))
            continue
        if not h["full"]:
            continue
        a = np.array(h["axis"], float)
        u = np.cross(a, [1.0, 0, 0] if abs(a[0]) < 0.9 else [0, 1.0, 0])
        u /= np.linalg.norm(u)
        v = np.cross(a, u)
        ang = np.linspace(0, 2 * np.pi, 24, endpoint=False)
        dirs = np.outer(np.cos(ang), u) + np.outer(np.sin(ang), v)
        lig = part.ray_hits(np.array(h["c"], float) + dirs * (h["r"] + 1e-3), dirs)
        lig = lig[np.isfinite(lig)]
        if not len(lig):
            continue
        need = max(wall, min(cfg["d"] * h["d"], cfg["cap"]))
        if lig.min() < need - 1e-3:
            out.append(_f("warn", code, node, f"hole {h['d']:.1f} mm at {h['at']} has {lig.min():.1f} mm of material "
                          f"to an edge or the next hole, under {need:.1f} mm", value=round(float(lig.min()), 2),
                          limit=round(need, 2), unit="mm", hint="move it in or make it smaller (setting holes.d, holes.cap)"))
    return out


def sharp_inside_edges(shape, axis=(0, 0, 1)) -> list[list[float]]:
    """Midpoints of concave straight edges along `axis` between two flat faces: corners a
    cutter turning about that axis cannot make."""
    from build123d import GeomType, Vector
    faces_of = defaultdict(list)
    for f in shape.faces():
        if f.geom_type == GeomType.PLANE:
            for e in f.edges():
                faces_of[hash(e)].append((f, e))
    out, eps = [], 0.01
    a = Vector(*axis)
    for pairs in faces_of.values():
        if len(pairs) != 2:
            continue
        (f1, e), (f2, _) = pairs
        if e.geom_type != GeomType.LINE or abs(e.tangent_at(0.5).dot(a)) < 0.999:
            continue
        p = e.position_at(0.5)
        n1, n2 = f1.normal_at(p), f2.normal_at(p)
        if abs(n1.dot(n2)) > 0.999:
            continue
        if shape.is_inside(p - n1 * eps + n2 * eps):
            out.append([round(p.X, 1), round(p.Y, 1), round(p.Z, 1)])
    return out


def hidden_share(part, k: int) -> float:
    """Share of the surface a cutter along axis k reaches from neither end: its rays both way hit."""
    if ("hidden", k) not in part.memo:
        part.memo[("hidden", k)] = _hidden_share(part, k)
    return part.memo[("hidden", k)]


def _hidden_share(part, k: int) -> float:
    idx = part.sample(800)
    o = part.centroid[idx] + part.normal[idx] * 1e-3
    d = np.zeros((len(idx), 3))
    d[:, k] = 1.0
    blocked = np.isfinite(part.ray_hits(o, d, skip=idx)) & np.isfinite(part.ray_hits(o, -d, skip=idx))
    return float(part.area[idx][blocked].sum() / part.area[idx].sum())


def pockets(part, ratio: float) -> list[dict]:
    """Cavities open to +Z deeper than `ratio` times their narrowest width."""
    top = part.hi[2]
    floor = (part.normal[:, 2] > 0.99) & (part.centroid[:, 2] < top - 0.1)
    idx = part.sample(400, floor)
    if not len(idx):
        return []
    o = part.centroid[idx] + np.array([0, 0, 0.01])
    up = part.ray_hits(o, np.tile([0.0, 0, 1], (len(idx), 1)))
    open_ = ~np.isfinite(up)
    w = {}
    for k, d in {"x": (1.0, 0, 0), "y": (0, 1.0, 0)}.items():
        dv = np.tile(d, (len(idx), 1))
        w[k] = part.ray_hits(o, dv) + part.ray_hits(o, -dv)
    width = np.minimum(w["x"], w["y"])
    depth = top - part.centroid[idx, 2]
    bad = open_ & np.isfinite(width) & (depth > ratio * width)
    if not bad.any():
        return []
    i = np.argmax(np.where(bad, depth / np.where(width > 0, width, 1e-9), 0))
    return [{"depth": float(depth[i]), "width": float(width[i]), "at": part.centroid[idx[i]].round(1).tolist()}]


def plate(part) -> dict | None:
    """The thin axis and thickness when the part is one flat plate of constant thickness."""
    size = part.hi - part.lo
    k = int(np.argmin(size))
    t = float(size[k])
    nk = part.normal[:, k]
    flat = np.abs(nk) > 0.999
    side = np.abs(nk) < 1e-3
    if not (flat | side).all():
        return None
    ck = part.centroid[:, k]
    on_face = np.isclose(ck, part.lo[k], atol=1e-3) | np.isclose(ck, part.hi[k], atol=1e-3)
    if not on_face[flat].all():
        return None
    return {"axis": k, "t": t, "side": side}


# -- per process ---------------------------------------------------------------------------
def dfm(design) -> list[Finding]:
    """Each cut or machined part against its process: CNC walls, hole depth, inside corners and pockets; laser flatness and kerf; sheet thickness, bend radius and holes; holes too near an edge."""
    out = []
    for g in common.groups(design, [n for n in common.made_nodes(design) if common.process_of(n) not in common.PRINTED]):
        node, proc = g["node"], common.process_of(g["node"])
        if proc is None:
            out += _once(g, _material(node, "dfm.material")
                         + [_f("info", "dfm.no_process", node, "no process given; `anyshape make` recommends one")])
            continue
        out += _once(g, _material(node, "dfm.material") + for_process(design, node, proc))
    return out


def _min_wall(design, node, part, proc: str) -> float:
    """The thinnest wall the process makes: CNC by material class, laser and sheet the sheet itself."""
    if proc == "cnc":
        c = {**CNC, **(common.setting(design, "cnc", {}) or {})}
        metal = common.material_class(node.material) not in ("plastic", "wood")
        return c["min_wall_metal"] if metal else c["min_wall_plastic"]
    return float((part.hi - part.lo).min())  # laser and sheet: hole to edge at least the thickness


def _cnc(design, node, shape, part) -> list[Finding]:
    c = {**CNC, **(common.setting(design, "cnc", {}) or {})}
    metal = common.material_class(node.material) not in ("plastic", "wood")
    wall = c["min_wall_metal"] if metal else c["min_wall_plastic"]
    out = _thin(node, part, wall, "dfm.thin_wall", "machining design guide, " + ("metal" if metal else "plastic"))
    tool_r = c["tool_d"] / 2
    # The cutter's axis: of the six directions, the one that leaves the fewest corner and pocket
    # problems (ties go to +Z, the part as modeled).
    from .geo import UPS
    best = None
    for k in (2, 0, 1):  # ties keep Z, the part as modeled
        sharp_k = sharp_inside_edges(shape, tuple(np.eye(3)[k]))
        pk = []  # the part is flipped on its axis, so both ends count
        for up in ("+-"[i] + "XYZ"[k] for i in (0, 1)):
            R = UPS[up]
            key = ("pockets", up, c["pocket_depth_w"])
            if key not in part.memo:
                part.memo[key] = pockets(part.rotated(R), c["pocket_depth_w"])
            pk += [{**q, "at": (R.T @ np.array(q["at"])).round(1).tolist()} for q in part.memo[key]]
        score = (round(hidden_share(part, k) * 20), len(sharp_k) + len(pk))  # unreachable area first, 5 % steps
        if best is None or score < best[0]:
            best = (score, k, sharp_k, pk)
    _, k, sharp, pk = best
    side = f"with the cutter along {'XYZ'[k]}"
    for h in cylinders(shape):
        if h["full"] and h["depth"] > c["hole_depth_d"] * h["d"]:
            out.append(_f("warn", "dfm.hole_depth", node, f"hole {h['d']:.1f} mm x {h['depth']:.0f} mm deep at {h['at']}",
                          value=round(h["depth"] / h["d"], 1), limit=c["hole_depth_d"], unit="diameters",
                          hint="make it shallower, wider, or through from both sides"))
        if not h["full"] and not h["notch"] and h["r"] < tool_r - 1e-6 and abs(h["axis"][k]) > 0.999:
            out.append(_f("warn", "dfm.corner", node, f"inside radius {h['r']:.2f} mm at {h['at']} is under the "
                          f"{c['tool_d']:g} mm cutter {side}", value=round(h["r"], 2), limit=tool_r, unit="mm",
                          hint=f"round inside corners to at least {tool_r:g} mm (setting cnc.tool_d)"))
    if sharp:
        out.append(_f("warn", "dfm.corner", node, f"{len(sharp)} sharp inside corners {side}, first at {sharp[0]}; "
                      f"a cutter leaves {tool_r:g} mm", value=0.0, limit=tool_r, unit="mm",
                      hint=f"fillet inside edges along {'XYZ'[k]} to at least {tool_r:g} mm"))
    for p in pk:
        out.append(_f("warn", "dfm.pocket", node, f"cavity {p['depth']:.1f} mm deep and {p['width']:.1f} mm wide at {p['at']} {side}",
                      value=round(p["depth"] / p["width"], 1), limit=c["pocket_depth_w"], unit="depth/width",
                      hint="widen or shallow the pocket, or open it from another side"))
    return out


def _laser(design, node, shape, part) -> list[Finding]:
    kerf = float(common.setting(design, "laser.kerf_mm", common.rate(design, "laser", "kerf_mm")))
    tmax = float(common.setting(design, "laser.max_thickness", LASER["max_thickness"]))
    p = plate(part)
    if p is None:
        return [_f("error", "dfm.not_flat", node, "not one flat plate of constant thickness",
                   hint="make it a profile extruded straight through, or choose cnc or fdm")]
    out = []
    if p["t"] > tmax:
        out.append(_f("error", "dfm.thickness", node, f"{p['t']:.1f} mm is thicker than lasers cut",
                      value=round(p["t"], 2), limit=tmax, unit="mm", hint="use waterjet or cnc (setting laser.max_thickness)"))
    for h in cylinders(shape):
        if h["full"] and h["d"] <= kerf:
            out.append(_f("error", "dfm.kerf", node, f"hole {h['d']:.2f} mm is not wider than the {kerf:g} mm kerf",
                          value=round(h["d"], 3), limit=kerf, unit="mm", hint="drill it after cutting, or omit it"))
        elif h["full"] and h["d"] < p["t"]:
            out.append(_f("warn", "dfm.hole_small", node, f"hole {h['d']:.2f} mm is smaller than the {p['t']:.1f} mm sheet",
                          value=round(h["d"], 2), limit=round(p["t"], 2), unit="mm",
                          hint="holes at least the sheet thickness cut round (rule of thumb)"))
    idx, d = part.thickness(p["side"])
    web = np.isfinite(d) & (d < kerf)
    if web.any():
        out.append(_f("error", "dfm.kerf", node, f"a web {d[web].min():.2f} mm wide is under the {kerf:g} mm kerf",
                      value=round(float(d[web].min()), 3), limit=kerf, unit="mm", hint="widen it past the kerf"))
    return out


def _sheet(design, node, shape, part) -> list[Finding]:
    idx, d = part.thickness()
    a = part.area[idx]
    ok = np.isfinite(d)
    if not ok.any():
        return [_f("info", "dfm.skipped", node, "could not measure the sheet thickness")]
    order = np.argsort(d[ok])
    cum = np.cumsum(a[ok][order])
    t = float(d[ok][order][np.searchsorted(cum, cum[-1] / 2)])  # area-weighted median
    near = np.abs(d - t) <= 0.1 * t
    # A sheet's two skins, each times the thickness, hold all of its volume; bends included.
    skin = a[near].sum() / a.sum() * part.area.sum()
    held = skin / 2 * t / part.volume
    out = []
    if abs(held - 1) > 0.1:
        out.append(_f("error", "dfm.not_sheet", node, f"thickness varies: a {t:.2f} mm sheet holds "
                      f"{100 * held:.0f} % of the volume", value=round(t, 2), unit="mm",
                      hint="one sheet thickness everywhere, or choose cnc or fdm"))
    tmax = float(common.setting(design, "sheet.max_thickness", 6.35))  # 1/4 in: common online bending limit (estimate)
    if t > tmax:
        out.append(_f("warn", "dfm.thickness", node, f"{t:.1f} mm is thicker than sheet services bend",
                      value=round(t, 2), limit=tmax, unit="mm", hint="use cnc or a welded plate"))
    for h in cylinders(shape):
        if not h["full"] and not h["notch"] and h["r"] < t - 1e-6:
            out.append(_f("warn", "dfm.bend_radius", node, f"inside bend radius {h['r']:.2f} mm is under the {t:.2f} mm sheet",
                          value=round(h["r"], 2), limit=round(t, 2), unit="mm", hint="bend radius at least the thickness"))
        elif h["full"] and h["d"] < t:
            out.append(_f("warn", "dfm.hole_small", node, f"hole {h['d']:.2f} mm is smaller than the {t:.2f} mm sheet",
                          value=round(h["d"], 2), limit=round(t, 2), unit="mm", hint="holes at least the sheet thickness"))
    return out
