"""Wire gauge from current and length, harness lengths from pin positions, fuses, connectors, and
the bill of wires.

Sources and kinds:
- Conductor diameter: ASTM B258, d = 0.127 mm * 92 ** ((36 - AWG) / 39). Computed.
- Resistance: annealed copper, 1.724e-8 ohm m at 20 C (IEC 60028). Computed.
- Ampacity: the "chassis wiring" column of the AWG table in the Handbook of Electronic Tables and
  Formulas, as reproduced at https://www.powerstream.com/Wire_Size.htm: one conductor in free
  air. Estimate: bundles and heat derate it, silicone insulation carries more.
- Short peaks (setting `elec.peak_s`): a first-order thermal model of a conductor in still air,
  tau = rho c A / (h pi D), copper 3.45 MJ/(m3 K), h 12 W/(m2 K) and a 0.4 mm wall (estimates);
  a peak held t seconds heats like sqrt(I_t^2 + (I_p^2 - I_t^2)(1 - exp(-t / tau))) held for good.
  Computed from those estimates; without the setting a peak is taken as continuous.
- Voltage drop: at most 3 % of the supply over the round trip, so 1.5 % per conductor. Estimate:
  the 3 % figure is the branch-circuit recommendation of NFPA 70 (NEC) 210.19(A), informational note.
- Fuse: the smallest SAE J2077 (or, above 40 A, J1888 maxi) blade rating that carries the peak and
  1.25 times the typical load (a load runs at most at 80 % of its fuse), and no more than the
  thinnest wire it protects carries. Estimate.
- Connector ratings: makers' published continuous ratings (JST PH 2 A, JST XH 3 A, Amass XT30 15 A,
  XT60 30 A, XT90 40 A). Estimate until read from the datasheet of the exact part bought.
"""
from __future__ import annotations

import math
from typing import Any

from . import analyse, emeta, pin_world, power

RHO = 1.724e-8  # ohm m, annealed copper at 20 C, IEC 60028
AMPACITY = {4: 135, 5: 118, 6: 101, 7: 89, 8: 73, 9: 64, 10: 55, 11: 47, 12: 41, 13: 35, 14: 32, 15: 28, 16: 22, 17: 19, 18: 16, 19: 14, 20: 11,
            21: 9, 22: 7, 23: 4.7, 24: 3.5, 25: 2.7, 26: 2.2, 27: 1.7, 28: 1.4, 29: 1.2, 30: 0.86}
AMPACITY_SOURCE = "https://www.powerstream.com/Wire_Size.htm (chassis wiring)"
THICKEST = 4  # the table's end; past it, parallel conductors or a bus bar
DROP = 0.015  # per conductor: half of a 3 % round trip
FUSES = (1, 2, 3, 4, 5, 7.5, 10, 15, 20, 25, 30, 35, 40,  # SAE J2077 blade ratings, A
         50, 60, 70, 80, 100, 120)  # SAE J1888 maxi blade ratings, A
CONNECTORS = ((2.0, "JST PH 2.0 mm"), (3.0, "JST XH 2.5 mm"), (15.0, "XT30"), (30.0, "XT60"), (40.0, "XT90"))
THREE = ((15.0, "MR30"), (30.0, "MR60"))  # three-position (a brushless motor's phases): Amass continuous ratings
KEYS = {"JST PH 2.0 mm": "jst_ph_2", "JST XH 2.5 mm": "jst_xh_2", "XT30": "xt30", "XT60": "xt60", "XT90": "xt90",
        "MR30": "mr30", "MR60": "mr60", "2.54 mm pin header": "header_254"}
LEADS = {"servo": "2.54 mm pin header"}  # a module that ends in its own plug: the part that mates with it
PTC_MAX = 5.0  # A: up to this a resettable polyfuse (PTC) serves better than a blade fuse; radial PTCs hold
# up to about 9 A (Littelfuse RUEF series). Estimate.
ONE_FUSE_A = 10.0  # A: a net fused at or below this has its wires sized to the fuse instead of branch fuses
SIGNAL_A = 0.02  # estimate: a logic or servo signal line, when the pins give no current
SLACK_MM = 25.0  # estimate: per end, for the strip, the crimp and a service loop
JOINT_LOOP_MM = 100.0  # estimate: a service loop for each moving joint a wire crosses
COLORS = {"gnd": "black", "power": "red", "signal": "white"}


def ampacity(awg: int) -> float:
    """Chassis rating of a gauge; beyond the table, the nearest end of it (conservative below 4 AWG)."""
    return AMPACITY[min(30, max(THICKEST, int(awg)))]


def diameter_mm(awg: int) -> float:
    return 0.127 * 92 ** ((36 - awg) / 39)


def ohm_per_m(awg: int) -> float:
    d = diameter_mm(awg) / 1000.0
    return RHO / (math.pi * d * d / 4)


STOCK = (4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30)  # estimate: hook-up and silicone wire sells in even gauges


VOL_HEAT = 3.45e6  # J/(m3 K): copper, 8.96 g/cm3 x 0.385 J/(g K). Computed from handbook values
H_AIR = 12.0  # W/(m2 K): a wire in still air, convection and radiation together. Estimate
INSUL_MM = 0.4  # insulation wall of hook-up wire. Estimate


def tau_s(awg: int) -> float:
    """Thermal time constant of a conductor in still air: its copper's heat capacity over the heat
    its surface sheds per kelvin (a first-order, lumped model; the insulation's own heat capacity is
    left out, which shortens it, so it errs safe)."""
    d = diameter_mm(awg)
    return VOL_HEAT * math.pi * (d / 1000) ** 2 / 4 / (H_AIR * math.pi * (d + 2 * INSUL_MM) / 1000)


def heating_a(peak_a: float, typ_a: float | None, peak_s: float | None, awg: int) -> float:
    """The steady current that heats a wire as much as `peak_a` held for `peak_s` seconds after a
    long run at `typ_a`: sqrt(I_t^2 + (I_p^2 - I_t^2)(1 - exp(-t/tau))). Without `peak_s` the peak
    is taken as continuous."""
    if not peak_s or typ_a is None or typ_a >= peak_a:
        return peak_a
    f = 1.0 - math.exp(-float(peak_s) / tau_s(awg))
    return math.sqrt(typ_a ** 2 + (peak_a ** 2 - typ_a ** 2) * f)


def gauge(current_a: float, length_mm: float, volts: float | None = None, min_awg: int = 26,
          stock: tuple = STOCK, typ_a: float | None = None, peak_s: float | None = None) -> dict:
    """The thinnest stocked copper conductor that carries `current_a` and drops at most 1.5 % of
    `volts` over `length_mm`. `min_awg` is the thinnest allowed for handling (26 by default). With
    `peak_s`, heat is judged on a peak that lasts that long after `typ_a` (`heating_a`); the drop is
    always judged at the peak."""
    pick = None
    for awg in sorted((g for g in stock if THICKEST <= int(g) <= min(30, int(min_awg))), reverse=True):
        r = ohm_per_m(awg) * length_mm / 1000.0
        if AMPACITY[awg] < heating_a(current_a, typ_a, peak_s, awg):
            continue
        if volts and current_a * r > DROP * volts:
            continue
        pick = awg
        break
    over = pick is None
    awg = THICKEST if over else pick
    r = ohm_per_m(awg) * length_mm / 1000.0
    heat = AMPACITY[THICKEST] < heating_a(current_a, typ_a, peak_s, THICKEST)
    return {"awg": awg, "ampacity_a": AMPACITY[awg], "r_ohm": r, "drop_v": current_a * r,
            "drop_pct": (100.0 * current_a * r / volts) if volts else None, "over": over,
            "why": None if not over else "ampacity" if heat else "drop",
            "basis": f"ampacity {AMPACITY_SOURCE}; drop <= {DROP:.1%} per conductor; copper {RHO} ohm m"}


def fuse_for(peak_a: float, wire_ampacity: float | None = None, typ_a: float | None = None) -> dict:
    """The smallest rating that carries the peak (a blade fuse holds its rating indefinitely and
    135 % for seconds, SAE J2077) and 1.25 x the typical load (it runs at most at 80 % of its fuse),
    and no more than the wire it protects carries. Without `typ_a`, 1.25 x the peak."""
    need = max(peak_a, 1.25 * typ_a) if typ_a is not None else 1.25 * peak_a
    rating = next((f for f in FUSES if f >= need), None)
    ok = rating is not None and (wire_ampacity is None or rating <= wire_ampacity)
    return {"rating_a": rating, "ok": ok, "type": "ptc" if rating is not None and rating <= PTC_MAX else "blade",
            "basis": "SAE J2077 rating >= peak and >= 1.25 x typical, <= wire ampacity; estimate"}


def awg_for(amps: float, stock: tuple = STOCK) -> int | None:
    """The thinnest stocked gauge that carries `amps` continuously."""
    return max((int(g) for g in stock if THICKEST <= int(g) <= 30 and AMPACITY[int(g)] >= amps), default=None)


def connector_for(current_a: float, positions: int = 2) -> str | None:
    table = THREE if positions == 3 else CONNECTORS
    return next((name for limit, name in table if current_a <= limit), None)


def conductors(*ends: dict) -> int:
    """Copper conductors in one written wire: a pin's `conductors`, else 3 for a motor's `phases` pin
    (a brushless motor has three), else 1."""
    given = [int(e["conductors"]) for e in ends if isinstance(e.get("conductors"), (int, float)) and e["conductors"] >= 1]
    if given:
        return max(given)
    return 3 if any(e.get("pin") == "phases" and e.get("type") == "power_in" for e in ends) else 1


def _lead(node: Any, pin: dict) -> str | None:
    """The plug a module already ends in: the pin's `lead`, else its node's, else "servo" for a servo."""
    m = emeta(node)
    return pin.get("lead") or m.get("lead") or ("servo" if m.get("category") == "servo" else None)


def crossed(index: dict, pa: str, pb: str) -> list[str]:
    """The moving joints (any joint but fixed) between two nodes: on the tree path from each up to
    their common assembly. A wire across them flexes, so it needs a loop and stranded wire."""
    A, B = pa.split("/") if pa else [], pb.split("/") if pb else []
    k = 0
    while k < min(len(A), len(B)) and A[k] == B[k]:
        k += 1
    out = []
    for parts in (A, B):
        for j in range(k + 1, len(parts) + 1):
            node = index.get("/".join(parts[:j]))
            jt = getattr(node, "joint", None) or {}
            if jt.get("kind") not in (None, "fixed"):
                out.append(node.path)
    return out


def harness(design: Any, a: dict | None = None) -> dict:
    """Every wire with its current, length, gauge, drop and connector; fuses per source; the
    bill of wires grouped by gauge and colour for the bill of materials. A wire written with
    `join="trace"` (or `trace=True`) is copper on a board: listed in `traces`, never bought."""
    a = a or analyse(design)
    pins = a["pins"]
    proj = getattr(design, "project", None)
    min_awg = int(proj.setting("elec.min_awg", 26)) if proj is not None else 26
    stock = tuple(proj.setting("elec.awg_stock", STOCK)) if proj is not None else STOCK
    tree = power(design, a)
    peak_s = proj.setting("elec.peak_s", None) if proj is not None else None
    peak_s = float(peak_s) if isinstance(peak_s, (int, float)) and not isinstance(peak_s, bool) and peak_s > 0 else None
    load = {x["pin"]: x for b in tree for x in b["loads"]}
    net_peak = {b["net"]: b["i_max"] for b in tree}
    net_typ = {b["net"]: b["i_typ"] for b in tree}
    draw: dict[str, float] = {}
    draw_t: dict[str, float] = {}
    for b in tree:
        for x in b["loads"]:
            path = pins[x["pin"]]["path"]
            draw[path] = draw.get(path, 0.0) + x["i_max"]
            draw_t[path] = draw_t.get(path, 0.0) + x["i_typ"]
    feeds = {(pins[s]["path"], pins[p]["path"]) for n in a["nets"] for s in n["sources"] for p in n["pins"]
             if pins[p]["type"] == "power_in"}
    rows = []
    for n in a["nets"]:
        for w in n["wires"]:
            ea, eb = pins.get(w["a"], {}), pins.get(w["b"], {})
            if n["kind"] == "power":
                ins = [load[e["id"]] for e in (ea, eb) if e.get("type") == "power_in" and e["id"] in load]
                if len(ins) == 1:
                    i, it = ins[0]["i_max"], ins[0]["i_typ"]
                else:
                    i = net_peak.get(n["name"], max([x["i_max"] for x in ins] or [0.0]))
                    it = net_typ.get(n["name"], max([x["i_typ"] for x in ins] or [0.0]))
            elif n["kind"] == "gnd":  # the return of the end that the other end feeds; else the larger
                pa_, pb_ = ea.get("path"), eb.get("path")
                if (pa_, pb_) in feeds:
                    i, it = draw.get(pb_, 0.0), draw_t.get(pb_, 0.0)
                elif (pb_, pa_) in feeds:
                    i, it = draw.get(pa_, 0.0), draw_t.get(pa_, 0.0)
                else:
                    i, it = max(draw.get(pa_, 0.0), draw.get(pb_, 0.0)), max(draw_t.get(pa_, 0.0), draw_t.get(pb_, 0.0))
            else:
                i = it = max([float(e.get("i_max") or 0) for e in (ea, eb)] + [SIGNAL_A])
            (pa, ka), (pb, kb) = pin_world(design, w["a"], a), pin_world(design, w["b"], a)
            if w.get("length"):
                length, lkind = float(w["length"]), "given"
            else:
                length = sum(abs(p - q) for p, q in zip(pa, pb)) + 2 * SLACK_MM
                lkind = "computed" if ka == kb == "computed" else "estimate"
            moving = crossed(a["index"], ea.get("path", ""), eb.get("path", ""))
            if not w.get("length"):
                length += JOINT_LOOP_MM * len(moving)
            g = gauge(i, length, n["v_nom"] if n["kind"] == "power" else None, min_awg, stock, it, peak_s)
            given = int(w["awg"]) if w.get("awg") else None
            volts = n["v_nom"] if n["kind"] == "power" else None
            thin = bool(given) and (ampacity(given) < heating_a(i, it, peak_s, given) or bool(
                volts and i * ohm_per_m(given) * length / 1000.0 > DROP * volts))
            rows.append({"a": w["a"], "b": w["b"], "net": n["name"], "kind": n["kind"], "current_a": i, "typ_a": it,
                         "length_mm": length, "length_kind": lkind, "awg": given or g["awg"],
                         "awg_needed": g["awg"], "too_thin": thin, "awg_given": given is not None,
                         "drop_v": g["drop_v"], "drop_pct": g["drop_pct"], "over": g["over"], "why": g["why"],
                         "color": w.get("color") or COLORS[n["kind"]], "joints": moving, "conductors": conductors(ea, eb),
                         **({"join": "trace" if w.get("trace") else w["join"]} if w.get("join") or w.get("trace") else {})})
    traces = [r for r in rows if r.get("join") == "trace"]  # copper on a board: checked as a net, not bought as wire
    rows = [r for r in rows if r.get("join") != "trace"]
    fuses = []
    want_fuses = proj.setting("elec.fuses", True) if proj is not None else True
    for b in tree:
        if not b["capacity_mah"] or not want_fuses:  # a regulated supply limits its own current
            continue
        on = [r for r in rows if r["net"] == b["net"]]
        rating = fuse_for(b["i_max"], typ_a=b["i_typ"])["rating_a"]
        if rating is not None and rating <= ONE_FUSE_A:
            # ponytail: a small net is protected by its one fuse, so its wires (and the returns of what it
            # feeds) are sized to carry the fuse, not their own load: a few cm of thicker wire beats a fuse
            # and holder per branch. Above ONE_FUSE_A thin branches get their own fuse. Upgrade: price both.
            fed = {pins[p]["path"] for p in a["by_name"][b["net"]]["pins"]}
            carry = max((g for g in stock if THICKEST <= int(g) <= 30 and AMPACITY[int(g)] >= rating), default=None)
            for r in rows:
                ends = {pins.get(r["a"], {}).get("path"), pins.get(r["b"], {}).get("path")}
                mine = r["net"] == b["net"] or (r["kind"] == "gnd" and ends <= fed)
                if mine and carry is not None and not r.get("awg_given") and ampacity(r["awg"]) < rating:
                    r["awg"] = r["awg_needed"] = carry
        thin = min(on, key=lambda r: ampacity(r["awg"]), default=None)
        f = fuse_for(b["i_max"], ampacity(thin["awg"]) if thin else None, b["i_typ"])
        if not f["ok"] and thin:  # the branch the main fuse cannot protect gets its own
            bf = fuse_for(thin["current_a"], ampacity(thin["awg"]), thin.get("typ_a"))
            f["branch"] = f"{thin['a']}-{thin['b']}"
            f["branch_fuse_a"] = bf["rating_a"]
            if not bf["ok"]:  # no fuse fits between the branch's load and its wire: name the wire that would
                f["branch_ok"], f["branch_awg"] = False, awg_for(bf["rating_a"] or thin["current_a"], stock)
        fuses.append({"net": b["net"], "source": b["sources"][0], "peak_a": b["i_max"], **f})
    bill: dict[tuple, dict] = {}
    for r in rows:
        k = (r["awg"], r["color"])
        e = bill.setdefault(k, {"item": f"wire {r['awg']} AWG {r['color']}", "awg": r["awg"], "color": r["color"],
                                "length_mm": 0.0, "wires": 0, "nets": []})
        e["length_mm"] += r["length_mm"] * r["conductors"] * 1.1  # estimate: 10 % for cutting and routing
        e["wires"] += r["conductors"]
        if r["net"] not in e["nets"]:
            e["nets"].append(r["net"])
    want_conn = proj.setting("elec.connectors", True) if proj is not None else True
    joined = [r for r in rows if r.get("join") != "solder"]
    return {"wires": rows, "traces": traces, "fuses": fuses,
            "connectors": connectors(joined, pins, a["index"]) if want_conn else [],
            "bill": sorted(bill.values(), key=lambda e: (e["awg"], e["color"]))}


def connectors(rows: list[dict], pins: dict, index: dict | None = None) -> list[dict]:
    """One connector per pair of modules a lead joins: the high-current wires (over 3 A) on a power
    connector, two positions a pair (three for a motor's phases), the rest together on one JST
    housing of at least two positions. A module that ends in its own plug (a servo) gets one mate
    for all its low-current wires, whichever modules they come from."""
    index = index or {}
    pairs: dict[tuple, list] = {}
    plugs: dict[str, tuple] = {}  # a module with its own plug -> (lead, its low-current wires)
    for r in rows:
        pa, pb = pins.get(r["a"], {}).get("path"), pins.get(r["b"], {}).get("path")
        if pa is None or pb is None or pa == pb:
            continue
        low = r["kind"] == "signal" or r["current_a"] <= 3.0
        lead = next(((path, x) for path, e in ((pa, r["a"]), (pb, r["b"]))
                     if (x := _lead(index.get(path), pins[e]))), None) if low else None
        if lead:
            plugs.setdefault(lead[0], (lead[1], []))[1].append(r)
            continue
        pairs.setdefault(tuple(sorted((pa, pb))), []).append(r)
    out = []
    for between, ws in sorted(pairs.items()):
        hi = [w for w in ws if w["kind"] != "signal" and w["current_a"] > 3.0]
        lo = [w for w in ws if w not in hi]
        for k, group in ((3, [w for w in hi if w.get("conductors", 1) == 3]), (2, [w for w in hi if w.get("conductors", 1) != 3])):
            if not group:
                continue
            i = max(w["current_a"] for w in group)
            part = connector_for(i, k) or ("bullet connectors, one a phase" if k == 3 else "ring terminals, bolted")
            out.append({"between": list(between), "part": part, "key": KEYS.get(part), "positions": k,
                        "count": len(group) if k == 3 else math.ceil(len(group) / 2), "current_a": i,
                        "wires": [f"{w['a']}-{w['b']}" for w in group]})
        if lo:
            part = connector_for(min(max(w["current_a"] for w in lo), 3.0))
            out.append({"between": list(between), "part": part, "key": KEYS.get(part),
                        "positions": max(2, sum(w.get("conductors", 1) for w in lo)), "count": 1,
                        "current_a": max(w["current_a"] for w in lo), "wires": [f"{w['a']}-{w['b']}" for w in lo]})
    for path, (lead, ws) in sorted(plugs.items()):
        others = sorted({pins[e]["path"] for w in ws for e in (w["a"], w["b"])} - {path})
        part = LEADS.get(lead, f"the mate of its {lead} plug")
        out.append({"between": [path, *others], "part": part, "key": KEYS.get(part),
                    "positions": 3 if lead == "servo" else max(2, len(ws)), "count": 1,
                    "current_a": max(w["current_a"] for w in ws), "wires": [f"{w['a']}-{w['b']}" for w in ws]})
    return out
