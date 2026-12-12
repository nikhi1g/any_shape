"""What a made part costs to make, by process: `estimate(design, node) -> dict`.

One model per process, every coefficient named in `rates.json` with its unit, kind and basis.
The geometry is computed; the rates are estimates, so every result is `kind: estimate`.
`rates` picks the coefficient set: `hobby` (own machine, own time) or `service` (an online
service or a shop). The default is the project's `settings.fab.rates`, else `service`.
"""
from __future__ import annotations

import math

import numpy as np

from . import common

DEFAULT_FOR_CLASS = {"plastic": "fdm", "wood": "laser"}  # everything else: cnc


def default_process(node) -> str:
    return common.process_of(node) or DEFAULT_FOR_CLASS.get(common.material_class(node.material), "cnc")


def units_made(design, n: int | None = None) -> int:
    """How many of the whole design are made: `n`, else `settings.fab.units`, else 1."""
    try:
        return max(1, int(n or common.setting(design, "fab.units", 1) or 1))
    except (TypeError, ValueError):
        return 1


def estimate(design, node, process: str | None = None, rates: str | None = None, units: int | None = None) -> dict:
    """The cost of one copy of a made part. Setups and order handling are shared by every copy
    made at once: the identical parts of the design times `units` (`settings.fab.units`)."""
    node = design.node(node) if isinstance(node, str) else node
    process = common.ALIASES.get((process or "").lower(), process)
    if not process:
        process = common.process_of(node)
    if not process:  # the design names none: price what `anyshape make` recommends
        from .plan import recommend
        process = recommend(design, node) or default_process(node)
    which = rates or common.rate_set(design)
    part = common.part_of(design, node)
    batch = max(1, common.group_of(design, node)["qty"]) * units_made(design, units)
    fn = MODELS[process]
    res = fn(design, node, part, which, batch=batch)
    other = "hobby" if which == "service" else "service"
    res2 = fn(design, node, part, other, batch=batch)
    res.update(process=process, rates=which, kind="estimate", alt={other: round(float(res2["cost_usd"]), 2)}, batch=batch)
    res["cost_usd"] = round(float(res["cost_usd"]), 2)
    res["time_h"] = round(float(res["time_h"]), 3)
    return res


def _out(cost: float, time_h: float, basis: str, items: list) -> dict:
    return {"cost_usd": cost, "time_h": time_h, "basis": basis,
            "breakdown": [{"item": n, "usd": round(v, 2), **({"coef": c} if c else {})} for n, v, c in items]}


def _coefs(process: str, which: str, *names) -> list:
    return [common.entry(process, n, which) for n in names]


def fdm(design, node, part, which, batch: int = 1) -> dict:
    from .printing import estimate as est, orient, printer, sliced
    e = sliced(design, node)  # the slicer's grams and hours once `print` has run, else an estimate
    if e is None:
        cfg = printer(design)
        o = orient(part, cfg)
        e = est(design, part, part.support_mm3(o), cfg, node.material, o["up"])
    r = lambda n: common.rate(design, "fdm", n, which)  # noqa: E731
    lib = common.material_price(node.material) if which == "hobby" else None
    usd_kg = lib["v"] if lib else r("filament_usd_per_kg")
    mat = e["grams"] / 1000 * usd_kg
    mach = e["time_h"] * r("machine_usd_per_h")
    return _out(mat + mach + r("setup_usd"), e["time_h"], e["basis"], [
        ("filament", mat, [lib] if lib else _coefs("fdm", which, "filament_usd_per_kg")),
        ("machine", mach, _coefs("fdm", which, "machine_usd_per_h")
         + [common.entry("fdm", "flow_mm3_per_s"), common.entry("fdm", "surface_s_per_mm2")]),
        ("setup", r("setup_usd"), _coefs("fdm", which, "setup_usd"))]) | {"grams": e["grams"], "print_kind": e["kind"]}


def sla(design, node, part, which, batch: int = 1) -> dict:
    from .printing import orient, printer
    r = lambda n: common.rate(design, "sla", n, which)  # noqa: E731
    height = orient(part, printer(design), "sla")["height"]
    litres = part.volume * r("support_factor") / 1e6
    time_h = math.ceil(height / r("layer_mm")) * r("layer_s") / 3600
    resin, mach = litres * r("resin_usd_per_l"), time_h * r("machine_usd_per_h")
    return _out(resin + mach + r("setup_usd"), time_h, f"{height:.0f} mm tall, {litres * 1000:.1f} ml with supports", [
        ("resin", resin, _coefs("sla", which, "resin_usd_per_l", "support_factor")),
        ("machine", mach, _coefs("sla", which, "machine_usd_per_h", "layer_mm", "layer_s")),
        ("setup", r("setup_usd"), _coefs("sla", which, "setup_usd"))])


def sls(design, node, part, which, batch: int = 1) -> dict:
    which = "service"  # no hobby SLS: the same rates either way
    r = lambda n: common.rate(design, "sls", n, which)  # noqa: E731
    box = float(np.prod(part.hi - part.lo)) / 1000
    vol = part.volume / 1000
    a, b = vol * r("part_usd_per_cm3"), box * r("box_usd_per_cm3")
    time_h = (part.hi - part.lo).min() / r("build_mm_per_h")
    return _out(a + b + r("setup_usd"), time_h, f"{vol:.1f} cm3 in a {box:.0f} cm3 box", [
        ("powder", a, _coefs("sls", which, "part_usd_per_cm3")),
        ("build space", b, _coefs("sls", which, "box_usd_per_cm3")),
        ("setup", r("setup_usd"), _coefs("sls", which, "setup_usd"))])


def setups(part) -> int:
    """Top and bottom, plus each side with a sunk face a cutter reaches from that side. An estimate."""
    if "setups" not in part.memo:
        part.memo["setups"] = _setups(part)
    return part.memo["setups"]


def _setups(part) -> int:
    n = 2
    for k in (0, 1):
        for s in (1, -1):
            dots = part.normal[:, k] * s
            reach = (part.V[:, k] * s).max()
            idx = part.sample(200, (dots > 0.99) & (part.centroid[:, k] * s < reach - 0.1))
            if len(idx):
                d = np.zeros((len(idx), 3))
                d[:, k] = s
                n += bool((~np.isfinite(part.ray_hits(part.centroid[idx] + d * 1e-3, d, skip=idx))).any())
    return n


def cnc(design, node, part, which, batch: int = 1) -> dict:
    r = lambda n: common.rate(design, "cnc", n, which)  # noqa: E731
    margin = common.rate(design, "cnc", "stock_margin_mm")
    stock_cm3 = float(np.prod(part.hi - part.lo + 2 * margin)) / 1000
    rho, _, _ = common.density(node.material)
    cls = common.material_class(node.material)
    usd_kg = common._rates()["cnc"]["stock_usd_per_kg"].get(cls) or common._rates()["cnc"]["stock_usd_per_kg"]["aluminium"]
    stock = stock_cm3 * rho / 1000 * usd_kg["v"] * r("stock_markup")
    removed = max(0.0, stock_cm3 - part.volume / 1000)
    n = setups(part)
    learn = batch ** math.log2(common.rate(design, "cnc", "learning_rate"))  # average over the batch
    cut_h = (removed / r("mrr_cm3_per_min") + part.area.sum() / 100 / r("finish_cm2_per_min")) / 60 * learn
    once_h = (n * r("setup_h") + r("program_h")) / batch  # setups and programming serve the whole batch
    time_h = cut_h + once_h
    mach = time_h * r("machine_usd_per_h")
    per = f", setup shared by {batch}" if batch > 1 else ""
    return _out(stock + mach, time_h, f"{stock_cm3:.0f} cm3 stock, {removed:.0f} cm3 removed, {n} setups{per}", [
        ("stock", stock, [{"name": f"stock_usd_per_kg.{cls}", **usd_kg}] + _coefs("cnc", which, "stock_markup")),
        ("cutting", cut_h * r("machine_usd_per_h"), _coefs("cnc", which, "mrr_cm3_per_min", "finish_cm2_per_min", "machine_usd_per_h")
         + [common.entry("cnc", "learning_rate")]),
        ("setups and programming", once_h * r("machine_usd_per_h"),
         _coefs("cnc", which, "setup_h", "program_h"))]) | {"setups": n}


def profile(design, node, part) -> dict:
    """Cut length, pierces and sheet size of a plate, from the faces on its top."""
    from .checks import plate
    p = plate(part)
    if p is None:  # not flat: the bounding box's smallest side as the sheet, an upper bound
        size = part.hi - part.lo
        k = int(np.argmin(size))
    else:
        k = p["axis"]
    t = float((part.hi - part.lo)[k])
    shape = design.shape(node)
    xyz = lambda v: (v.X, v.Y, v.Z)  # noqa: E731
    top = [f for f in shape.faces() if abs(xyz(f.normal_at(f.center()))[k]) > 0.999
           and abs(xyz(f.center())[k] - part.hi[k]) < 1e-3]
    length = sum(e.length for f in top for e in f.edges())
    pierces = sum(len(f.wires()) for f in top)
    plane = [i for i in range(3) if i != k]
    return {"t": t, "cut_mm": length, "pierces": pierces, "flat": p is not None,
            "plane_mm": [float((part.hi - part.lo)[i]) for i in plane]}


def laser(design, node, part, which, prof: dict | None = None, batch: int = 1) -> dict:
    r = lambda n: common.rate(design, "laser", n, which)  # noqa: E731
    p = prof or profile(design, node, part)
    m = common.rate(design, "laser", "sheet_margin_mm")
    from ..export.nest import share_m2
    nested = share_m2(design, node.path)  # its share of the whole sheets `export --nest` needs, if nested
    area_m2 = nested if nested is not None else (p["plane_mm"][0] + m) * (p["plane_mm"][1] + m) / 1e6
    cls = common.material_class(node.material)
    sheet_t = common._rates()["laser"]["sheet_usd_per_m2_per_mm"]
    e = sheet_t.get(cls) or sheet_t["plastic"]
    sheet = area_m2 * p["t"] * e["v"] * r("material_markup")
    ref = common.rate(design, "laser", "ref_thickness_mm")
    speed = r("cut_mm_per_s") * min(4.0, max(0.25, ref / max(p["t"], 1e-3)))
    time_h = (p["cut_mm"] / speed + p["pierces"] * r("pierce_s")) / 3600
    mach = time_h * r("machine_usd_per_h")
    setup = r("setup_usd") / batch  # order handling serves the whole batch
    handling = r("part_usd")
    return _out(sheet + mach + setup + handling, time_h,
                f"{p['cut_mm']:.0f} mm cut, {p['pierces']} pierces, {area_m2 * 1e4:.0f} cm2 of {p['t']:.1f} mm sheet"
                + ("" if p["flat"] else "; not flat, bounding box used")
                + ("; its share of the nested sheets" if nested is not None else ""), [
        ("sheet", sheet, [{"name": f"sheet_usd_per_m2_per_mm.{cls}", **e}, common.entry("laser", "sheet_margin_mm")]
         + _coefs("laser", which, "material_markup")),
        ("part handling", handling, _coefs("laser", which, "part_usd")),
        ("cutting", mach, _coefs("laser", which, "cut_mm_per_s", "pierce_s", "machine_usd_per_h")
         + [common.entry("laser", "ref_thickness_mm")]),
        ("setup", setup, _coefs("laser", which, "setup_usd"))])


def sheet(design, node, part, which, batch: int = 1) -> dict:
    from .checks import cylinders
    idx, d = part.thickness()
    ok = np.isfinite(d)
    t = float(np.median(d[ok])) if ok.any() else float((part.hi - part.lo).min())
    flat_mm2 = part.volume / t
    edge_mm2 = max(0.0, part.area.sum() - 2 * flat_mm2)
    cyl = cylinders(design.shape(node))
    bends = sum(1 for c in cyl if not c["full"] and not c["notch"])
    if not bends:  # sharp bends: count the distinct directions of large flat skins
        big = part.area > 0.02 * part.area.sum()
        dirs = {tuple(np.round(np.abs(n), 2)) for n in part.normal[big]}
        bends = max(0, len(dirs) - 2)
    side = math.sqrt(flat_mm2)
    prof = {"t": t, "cut_mm": edge_mm2 / t, "pierces": 1 + sum(1 for c in cyl if c["full"]),
            "flat": True, "plane_mm": [side, side]}
    cut = laser(design, node, part, which, prof, batch=batch)
    bend_usd = common.rate(design, "sheet", "bend_usd", which)
    bend_h = bends * common.rate(design, "sheet", "bend_s") / 3600
    cut["cost_usd"] += bends * bend_usd
    cut["time_h"] += bend_h
    cut["basis"] = f"flat pattern about {flat_mm2 / 100:.0f} cm2 of {t:.1f} mm, {bends} bends; " + cut["basis"]
    cut["breakdown"].append({"item": "bends", "usd": round(bends * bend_usd, 2),
                             "coef": [common.entry("sheet", "bend_usd", which), common.entry("sheet", "bend_s")]})
    return cut | {"bends": bends}


def pcb(design, node, part, which, batch: int = 1) -> dict:
    """A bare board from a board service: the order (at least `min_qty` boards, flat for small
    two-layer boards, else by area and layer pairs) plus shipping, shared by the boards needed."""
    e = lambda n: common.entry("pcb", n)  # noqa: E731
    r = lambda n: common.rate(design, "pcb", n)  # noqa: E731
    size = sorted((part.hi - part.lo).tolist())
    w, h = size[2], size[1]
    layers = int(node.meta.get("layers", 2) or 2)
    boards = max(int(r("min_qty")), batch)
    small = max(w, h) <= r("small_mm") and layers <= 2
    order = r("small_order_usd") * math.ceil(boards / r("min_qty")) if small else \
        w * h / 100 * r("usd_per_cm2") * math.ceil(layers / 2) * boards
    total = order + r("shipping_usd")
    each = total / batch
    return _out(each, 0.0, f"{w:.0f} x {h:.0f} mm, {layers} layers, {boards} boards ordered for {batch} needed"
                + (", small-board price" if small else ""), [
        ("boards", order / batch, [e("min_qty"), e("small_order_usd") if small else e("usd_per_cm2")]),
        ("shipping", r("shipping_usd") / batch, [e("shipping_usd")])]) | {"boards_ordered": boards}


MODELS = {"fdm": fdm, "sla": sla, "sls": sls, "cnc": cnc, "laser": laser, "sheet": sheet, "pcb": pcb}
