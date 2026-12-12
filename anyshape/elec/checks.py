"""`anyshape.elec.checks:electrical`: what is wrong with the wiring, and the power budget.

Codes: `elec.pin` (an endpoint names no node or no pin), `elec.wire` (a wire's length, awg or
v_max that is not a positive number), `elec.pins` (a wired node declares no
pins, so nothing about it can be checked), `elec.voltage` (a supply outside a pin's range),
`elec.level` (a signal driven above what a pin takes), `elec.short` (a source on ground, or two
sources that disagree), `elec.unpowered` (a power input with no source), `elec.ground` (a powered
node whose ground pin is not wired, or a signal between two grounds that are not joined), `elec.current` (load over a source's limit), `elec.budget`
and `elec.battery` (info: the numbers), `elec.runtime` (battery life under `elec.min_runtime_h`),
`elec.gauge` (a wire given too thin a gauge, or a current no single conductor carries), `elec.sag`
(a power input that drops out when the source's internal resistance `r_ohm` carries the peak),
`elec.flex` (info: wires that cross a moving joint), `elec.fuse` (a fuse that cannot protect a thin
branch), `elec.capped` (info: a net a wire's `v_max` holds below its supply), `elec.estop` (a battery feeding loads over
`elec.estop_above_a`, 5 A, with no switch, e-stop, relay or contactor in the path), `elec.pad` (a
plated pin's pad too small for its hole to keep a ring), `elec.stall` (a motor or servo whose drive
`stall_a` is above what its driver, its connector or its pack gives).
"""
from __future__ import annotations

from typing import Any

from ..model import Finding
from . import PIN_TYPES, analyse, emeta, num, power, vrange

USABLE = 0.8  # estimate: share of a battery's rated capacity used before cut-off
ESTOP_A = 5.0  # estimate: above this peak, a load on a battery wants a switch a person can reach
SWITCHES = ("estop", "switch", "relay", "contactor")
RING = 0.15  # mm: the least annular ring a plated pad keeps around its hole at a common board house. Estimate.


def _setting(design: Any, key: str, default: Any) -> Any:
    p = getattr(design, "project", None)
    return p.setting(f"elec.{key}", default) if p is not None else default


def _kind(*ps: dict, computed: bool = False) -> str:
    """estimate when any pin's numbers are; else datasheet, or computed for a sum of them."""
    if any((p or {}).get("kind") == "estimate" for p in ps):
        return "estimate"
    return "computed" if computed else "datasheet"


def _sag(net: dict, pins: dict, index: dict, budget: dict | None) -> tuple[float, float] | None:
    """(volts lost, amps) at the net's peak through its sources' internal resistance `r_ohm`
    (sources in parallel combine as conductances). None when a source gives no resistance."""
    if not budget or not budget["i_max"]:
        return None
    rs = [num(pins[s].get("r_ohm")) or num(emeta(index.get(pins[s]["path"])).get("r_ohm")) for s in net["sources"]]
    if not rs or not all(rs):
        return None
    r = 1.0 / sum(1.0 / x for x in rs)
    return budget["i_max"] * r, budget["i_max"]


DRIVES = ("out", "io", "bidir")  # a signal pin's `dir`; "in" and "passive" (a switch contact) drive nothing


def _levels(n: dict, pins: dict) -> list[Finding]:
    """Logic levels on a signal net. The highest driver's top against each other pin's range: above
    its top can damage it, below its bottom (an input's minimum high, as a servo's 3.3 V) is not
    read as high. A driver with no declared `dir` may be an input, so what rests on it is an info."""
    levels = [(pid, vrange(pins[pid])) for pid in n["pins"] if vrange(pins[pid])]
    drivers = [x for x in levels if pins[x[0]].get("dir") not in ("in", "passive")]
    if not drivers:
        return []
    top = max(drivers, key=lambda x: (x[1][1], pins[x[0]].get("dir") in DRIVES))
    sure = pins[top[0]].get("dir") in DRIVES
    hi = top[1][1]
    out = []
    for pid, r in levels:
        if pid == top[0] or pins[pid].get("dir") in ("out", "passive"):
            continue
        if hi > r[1]:
            msg, limit, fix = f"{pid} takes up to {r[1]:g} V; {top[0]} can drive {hi:g} V", r[1], "add a level shifter or a divider"
        elif r[0] > 0 and hi < r[0]:
            msg, limit, fix = f"{pid} reads high from {r[0]:g} V; {top[0]} drives {hi:g} V", r[0], "add a level shifter"
        else:
            continue
        if not sure:
            msg += " if it is an output"
            fix = 'give the pins a dir ("in", "out", "io" or "passive") to settle it'
        out.append(Finding("warn" if sure else "info", "elec.level", pins[pid]["path"], msg, value=hi, limit=limit,
                           unit="V", kind=_kind(pins[pid], pins[top[0]]), hint=fix))
    return out


def _stalls(a: dict, tree: dict, hs: dict) -> list[Finding]:
    """A motor or servo whose drive `stall_a` is above what feeds it: each source up the chain (its
    driver, then the driver's own supply, to the pack) and the connector on its wires. A stepper is
    left out: its driver limits the coil current."""
    from .wires import CONNECTORS, THREE
    pins, index = a["pins"], a["index"]
    rated = {part: amps for amps, part in (*CONNECTORS, *THREE)}
    conn = {wk: c for c in hs.get("connectors") or [] for wk in c["wires"]}
    out = []
    for path, node in index.items():
        dv = emeta(node).get("drive")
        if not isinstance(dv, dict) or "holding_nm" in dv or not num(dv.get("stall_a")):
            continue
        stall, short = float(dv["stall_a"]), []
        for pid in a["by_path"].get(path, ()):
            if pins[pid]["type"] != "power_in":
                continue
            net, seen = a["net_of"].get(pid), set()
            while net in tree and net not in seen:  # up the chain: a driver's output, its supply, the pack
                seen.add(net)
                b = tree[net]
                src = pins[b["sources"][0]]["path"]
                if b["limit"] is not None and b["limit"] < stall - 1e-9:
                    short.append(f"{src} gives {b['limit']:g} A on net {net}")
                up = [a["net_of"].get(q) for q in a["by_path"].get(src, ()) if pins[q]["type"] == "power_in"]
                net = next((u for u in up if u in tree), None)
            for w in hs["wires"]:
                c = conn.get(f"{w['a']}-{w['b']}") if pid in (w["a"], w["b"]) else None
                if c and rated.get(c["part"], stall) < stall - 1e-9:
                    short.append(f"its {c['part']} connector carries {rated[c['part']]:g} A")
        if short:
            kind = dv.get("stall_a_kind") or dv.get("kind") or "estimate"
            out.append(Finding("warn", "elec.stall", path, f"stalls at {stall:g} A ({kind}); " + "; ".join(dict.fromkeys(short)),
                               value=stall, unit="A", kind=kind,
                               hint="a driver, connector and pack rated for the stall current, or a current limit"
                                    " in the driver"))
    return out


def electrical(design: Any) -> list[Finding]:
    """Nets joined from every assembly's wires; each pin's voltage range against its supply and logic levels by pin direction; each source's limit against the typical and peak draw of its loads, regulators converted by power and switched outputs passed through; battery life from capacity; wire gauge by ampacity, a short peak's heating and voltage drop; fuses against the wires they protect."""
    a = analyse(design)
    pins, index = a["pins"], a["index"]
    if not a["nets"] and not any(p["type"] != "unknown" for p in pins.values()):
        return []
    out: list[Finding] = []
    if not a["nets"] and not a["problems"]:
        k = sum(p["type"] == "power_in" and not p.get("optional") for p in pins.values())
        return [Finding("info", "elec.unwired", "", f"{k} power input{'s' if k != 1 else ''} and no wires yet; "
                        "the electrical check runs once the design has wires",
                        hint='connect pins in an assembly: a.wire("battery.out", "esc.vbat")')]
    for pr in a["problems"]:
        if pr["code"] == "bad_value":
            out.append(Finding("warn", "elec.pins", pr["path"], f"pin {pr['pin']}: {pr['key']} {pr['value']!r} "
                               "is not a number, so it is ignored", hint="give volts and amps as numbers"))
        elif pr["code"] == "bad_wire":
            out.append(Finding("warn", "elec.wire", pr["path"], f"wire {pr['end']}: {pr['key']} {pr['value']!r} is not "
                               "a positive number, so it is ignored", hint="length in mm, awg and v_max as numbers"))
        elif pr["code"] == "syntax":
            what = "joins a pin to itself" if pr["self"] else "is not written child.pin"
            out.append(Finding("error", "elec.pin", pr["at"], f"wire end {pr['end']!r} {what}",
                               hint='a.wire("battery.out", "esc.vbat")'))
        elif pr["code"] == "no_node":
            out.append(Finding("error", "elec.pin", pr["at"], f"wire end {pr['end']!r} names no node {pr['path']!r}",
                               hint="write the end as child.pin, with the child's name in this assembly"))
        elif pr["code"] == "no_pin":
            out.append(Finding("error", "elec.pin", pr["path"], f"no pin {pr['pin']!r}; it has {', '.join(pr['has'])}",
                               hint="use one of the declared pins"))
        else:
            out.append(Finding("warn", "elec.pins", pr["path"], f"declares no pins, so {pr['pin']!r} is not checked",
                               hint="give its catalog entry a pins table"))
    for pid, p in sorted(pins.items()):
        if p.get("i_typ") is not None and p.get("i_max") is not None and float(p["i_typ"]) > float(p["i_max"]):
            out.append(Finding("warn", "elec.pins", p["path"], f"pin {pid}: typical {p['i_typ']} A is above its "
                               f"maximum {p['i_max']} A", hint="check the entry against its datasheet"))
        if p["type"] not in PIN_TYPES and p["type"] != "unknown":
            out.append(Finding("error", "elec.pin", p["path"], f"pin {pid} has type {p['type']!r}",
                               hint=f"use one of {', '.join(PIN_TYPES)}"))
        drill, pad = num(p.get("drill")), num(p.get("pad"))
        if drill and pad and pad < drill + 2 * RING:  # the board files draw this pad as given
            out.append(Finding("warn", "elec.pad", p["path"], f"pin {pid}: a {pad:g} mm pad on a {drill:g} mm hole "
                               f"leaves a {(pad - drill) / 2:.2f} mm ring; under {RING:g} mm the drill can cut it away",
                               value=round((pad - drill) / 2, 3), limit=RING, unit="mm",
                               hint=f"make the pad at least {drill + 2 * RING:g} mm"))
    on_net = {p for n in a["nets"] for p in n["pins"]}
    caps: dict[tuple, tuple] = {}
    tree = {b["net"]: b for b in power(design, a)}
    for n in a["nets"]:
        srcs = n["sources"]
        if n["kind"] == "gnd" and srcs:
            out.append(Finding("error", "elec.short", pins[srcs[0]]["path"],
                               f"power output {srcs[0]} is wired to ground", hint="move the wire off the ground net"))
            continue
        ranges = [vrange(pins[s]) for s in srcs]
        known = [r for r in ranges if r]
        if len(known) > 1 and max(r[0] for r in known) > min(r[1] for r in known):
            out.append(Finding("error", "elec.short", pins[srcs[0]]["path"],
                               f"net {n['name']}: sources at different voltages: {', '.join(srcs)}",
                               hint="give each source its own net"))
        if n.get("v_cap") is not None and n.get("v_hw", 0) > n["v_cap"]:
            src = pins[srcs[0]]["path"] if srcs else ""
            twin = caps.get((src, n["v_cap"], n["v_hw"]))
            if twin is not None:  # sibling outputs under one cap: one line names them all
                twin[1].append(n["name"])
                out[twin[0]].msg = f"nets {', '.join(twin[1])} held to {n['v_cap']:g} V by the firmware; the supply gives up to {n['v_hw']:g} V"
            else:
                caps[(src, n["v_cap"], n["v_hw"])] = (len(out), [n["name"]])
                out.append(Finding("info", "elec.capped", src,
                                   f"net {n['name']} held to {n['v_cap']:g} V by the firmware; the supply gives up to "
                                   f"{n['v_hw']:g} V", value=n["v_cap"], limit=n["v_hw"], unit="V", kind="estimate",
                                   hint=f"cap the PWM duty at {n['v_cap'] / n['v_hw']:.0%} in the firmware"))
        if n["v"]:
            lo, hi = n["v"]
            sag = _sag(n, pins, index, tree.get(n["name"]))
            for pid in n["pins"]:
                p = pins[pid]
                r = vrange(p)
                if p["type"] not in ("power_in", "signal") or not r:
                    continue
                if hi > r[1] and n.get("switched"):  # a speed controller or bridge: its duty sets the average
                    out.append(Finding("warn", "elec.voltage", p["path"],
                                       f"{pid} takes {r[0]:g} to {r[1]:g} V; switched net {n['name']} gives up to {hi:g} V at full duty",
                                       value=hi, limit=r[1], unit="V", kind=_kind(p, *(pins[x] for x in srcs)),
                                       hint=f"cap the duty at {r[1] / hi:.0%} in the firmware and say so on the wire "
                                            f"(v_max={r[1]:g}), or a lower supply"))
                elif hi > r[1]:
                    out.append(Finding("error", "elec.voltage", p["path"],
                                       f"{pid} takes {r[0]:g} to {r[1]:g} V; net {n['name']} gives up to {hi:g} V",
                                       value=hi, limit=r[1], unit="V", kind=_kind(p, *(pins[x] for x in srcs)),
                                       hint="add a regulator or pick a part rated for the supply"))
                elif lo < r[0] and not n.get("switched"):  # a switched output at 0 is off, not low
                    out.append(Finding("error", "elec.voltage", p["path"],
                                       f"{pid} needs at least {r[0]:g} V; net {n['name']} can fall to {lo:g} V",
                                       value=lo, limit=r[0], unit="V", kind=_kind(p, *(pins[x] for x in srcs)),
                                       hint="raise the supply or pick a part that runs lower"))
                elif sag and p["type"] == "power_in" and lo - sag[0] < r[0]:
                    out.append(Finding("warn", "elec.sag", p["path"],
                                       f"at {sag[1]:.3g} A peak the supply sags {sag[0]:.2g} V to {lo - sag[0]:.3g} V; "
                                       f"{pid} needs {r[0]:g} V", value=round(lo - sag[0], 3), limit=r[0], unit="V",
                                       kind="estimate", hint="a separate regulated rail, or a source with less resistance"))
        elif n["kind"] == "signal":
            out += _levels(n, pins)
    powered_nets = {n["name"] for n in a["nets"] if n["sources"] and n["kind"] == "power"}
    gnd_pins = {p for n in a["nets"] if n["kind"] == "gnd" for p in n["pins"]}
    for pid, p in sorted(pins.items()):
        if p["type"] != "power_in" or p.get("optional"):
            continue
        if a["net_of"].get(pid) not in powered_nets:
            why = "is not wired" if pid not in on_net else f"is on net {a['net_of'][pid]}, which has no source"
            out.append(Finding("error", "elec.unpowered", p["path"], f"power input {pid} {why}",
                               hint="wire it to a power output, or mark the pin optional"))
    for path, ids in a["by_path"].items():
        ps = {k: pins[k] for k in ids}
        if any(v["type"] == "power_in" and k in on_net for k, v in ps.items()):
            g = [k for k, v in ps.items() if v["type"] == "gnd"]
            if g and not any(k in gnd_pins for k in g):
                out.append(Finding("warn", "elec.ground", path, f"powered, but ground {g[0]} is not wired",
                                   hint="wire its ground to the source's ground"))
    gnd_of: dict[str, set] = {}
    for pid in gnd_pins:
        gnd_of.setdefault(pins[pid]["path"], set()).add(a["net_of"][pid])
    for n in a["nets"]:
        if n["kind"] != "signal":
            continue
        ends = sorted({pins[p]["path"] for p in n["pins"] if pins[p]["path"] in gnd_of})
        for i, x in enumerate(ends):
            y = next((y for y in ends[i + 1:] if not gnd_of[x] & gnd_of[y]), None)
            if y:
                out.append(Finding("warn", "elec.ground", x, f"signal {n['name']} joins {x} and {y}, "
                                   "whose grounds are not connected", hint="join the grounds, or isolate the signal"))
                break
    for n in a["nets"]:
        if n["kind"] != "power" or not n["sources"]:
            continue
        src = pins[n["sources"][0]]["path"]
        for pid in n["pins"]:
            p = pins[pid]
            if p["type"] == "power_in" and src in gnd_of and p["path"] in gnd_of and not gnd_of[src] & gnd_of[p["path"]]:
                out.append(Finding("warn", "elec.ground", p["path"], f"{pid} is fed by {src}, but their grounds "
                                   "are not connected, so the current has no way back", hint="join the grounds"))
    above = float(_setting(design, "estop_above_a", ESTOP_A))
    for b in tree.values():  # a battery straight into high-current loads: nothing a person can cut
        src = pins[b["sources"][0]]["path"]
        if not b["capacity_mah"] or emeta(index.get(src)).get("role") in SWITCHES:
            continue
        hot = [x for x in b["loads"] if x["i_max"] > above
               and emeta(index.get(pins[x["pin"]]["path"])).get("role") not in SWITCHES]
        if hot:
            out.append(Finding("warn", "elec.estop", src, f"{len(hot)} load{'s' if len(hot) > 1 else ''} up to "
                               f"{max(x['i_max'] for x in hot):.3g} A on net {b['net']} with no switch a person can reach",
                               value=round(max(x["i_max"] for x in hot), 2), limit=above, unit="A", kind="estimate",
                               hint='put an e-stop in the path (a pulled plug counts): an entry with role "estop" and regulator "pass"'))
    usable = float(_setting(design, "usable_fraction", USABLE))
    need_h = _setting(design, "min_runtime_h", None)
    siblings: dict[tuple, tuple] = {}
    for b in tree.values():
        path = pins[b["sources"][0]]["path"]
        w = (b["v_nom"] or 0.0) * b["i_typ"]
        unknown = [x["pin"] for x in b["loads"] if not x["known"]]
        switch = emeta(index.get(path)).get("role") in SWITCHES
        fix = "let it switch a relay or contactor rated for the load" if switch else None
        bk = "estimate" if unknown else _kind(*(pins[x] for x in a["by_name"][b["net"]]["pins"]), computed=True)
        up = [tree.get(a["net_of"].get(q)) for q in a["by_path"].get(path, ()) if pins[q]["type"] == "power_in"]
        same = emeta(index.get(path)).get("regulator") == "pass" and any(
            u and abs(u["i_typ"] - b["i_typ"]) < 1e-9 and abs(u["i_max"] - b["i_max"]) < 1e-9 for u in up)
        msg = f"net {b['net']}: {b['i_typ']:.3g} A typical, {b['i_max']:.3g} A peak"
        msg += f", {w:.3g} W" if w else ""
        msg += f"; no current given for {', '.join(unknown)}" if unknown else ""
        if not same or unknown:  # a switch in series carries what its input net already said
            k = (path, round(b["i_typ"], 6), round(b["i_max"], 6), b["limit"], bk, bool(unknown))
            twin = siblings.get(k)
            if twin is not None and not unknown:  # sibling outputs with the same numbers: one line for them all
                twin[1].append(b["net"])
                out[twin[0]].msg = (f"nets {', '.join(twin[1])}: each {b['i_typ']:.3g} A typical, {b['i_max']:.3g} A peak"
                                    + (f", {w:.3g} W" if w else ""))
            else:
                siblings[k] = (len(out), [b["net"]])
                out.append(Finding("info", "elec.budget", path, msg, value=round(b["i_typ"], 4),
                                   limit=b["limit"], unit="A", kind=bk))
        if b["limit"] is not None:
            if b["i_typ"] > b["limit"]:
                out.append(Finding("error", "elec.current", path,
                                   f"net {b['net']} draws {b['i_typ']:.3g} A typical; the source gives {b['limit']:.3g} A",
                                   value=round(b["i_typ"], 4), limit=b["limit"], unit="A", kind=bk,
                                   hint=fix or "a larger source, or split the load"))
            elif b["i_max"] > b["limit"]:
                out.append(Finding("warn", "elec.current", path,
                                   f"net {b['net']} peaks at {b['i_max']:.3g} A; the source gives {b['limit']:.3g} A",
                                   value=round(b["i_max"], 4), limit=b["limit"], unit="A", kind=bk,
                                   hint=fix or "a larger source, or limit the peak"))
        elif b["loads"]:
            out.append(Finding("info", "elec.current", path,
                               f"net {b['net']}: the source gives no current limit, so the load is not checked"))
        if b["capacity_mah"] and b["i_typ"] > 0:
            h = b["capacity_mah"] / 1000.0 * usable / b["i_typ"]
            hp = b["capacity_mah"] / 1000.0 * usable / b["i_max"] if b["i_max"] else h
            out.append(Finding("info", "elec.battery", path,
                               f"{b['capacity_mah']:g} mAh at {usable:.0%} usable: {h:.3g} h typical, {hp:.3g} h at peak",
                               value=round(h, 3), unit="h", kind="estimate"))
            if need_h is not None and h < float(need_h):
                out.append(Finding("warn", "elec.runtime", path, f"battery lasts {h:.3g} h; {need_h} h is required",
                                   value=round(h, 3), limit=float(need_h), unit="h", kind="estimate",
                                   hint="a larger battery or a lower draw"))
    from .wires import AMPACITY, DROP, JOINT_LOOP_MM, THICKEST, harness
    hs = harness(design, a)
    rows = hs["wires"]
    flex: dict[str, int] = {}
    for w in rows:
        for j in w["joints"]:
            flex[j] = flex.get(j, 0) + 1
    for j, k in sorted(flex.items()):
        out.append(Finding("info", "elec.flex", j, f"{k} wire{'s' if k > 1 else ''} cross this moving joint; "
                           f"each has a {JOINT_LOOP_MM:g} mm loop in its length", kind="estimate",
                           hint="stranded high-flex wire, routed close to the axis"))
    for f in hs["fuses"]:
        if f["ok"]:
            continue
        src = pins[f["source"]]["path"] if f["source"] in pins else ""
        main = f"the {f['rating_a']:g} A fuse" if f["rating_a"] else f"no blade fuse for {f['peak_a']:.3g} A"
        if f.get("branch") and f.get("branch_ok") is False:
            awg = f.get("branch_awg")
            out.append(Finding("warn", "elec.fuse", src, f"{main} on net {f['net']} cannot protect {f['branch']}, and "
                               f"a {f['branch_fuse_a']:g} A branch fuse, the least its load allows, is above what that wire carries",
                               value=f["branch_fuse_a"], unit="A", kind="estimate",
                               hint=f"make that wire {awg} AWG or thicker" if awg else "run conductors in parallel"))
        elif f.get("branch") and f.get("branch_fuse_a"):  # planned: the harness lists it and the bill buys it
            out.append(Finding("info", "elec.fuse", src, f"{main} on net {f['net']} cannot protect {f['branch']}, so "
                               f"the harness gives that branch its own {f['branch_fuse_a']:g} A fuse at the battery end",
                               value=f["branch_fuse_a"], unit="A", kind="estimate"))
        else:
            out.append(Finding("warn", "elec.fuse", src, f"{main} on net {f['net']} protects none of its wires",
                               value=f["rating_a"], unit="A", kind="estimate",
                               hint="split the load across fused branches, or a bus bar and a class T fuse"))
    out += _stalls(a, tree, hs)
    for w in rows:
        path = pins[w["a"]]["path"] if w["a"] in pins else ""
        if w["over"] and w.get("why") == "drop":
            out.append(Finding("warn", "elec.gauge", path,
                               f"{w['a']} to {w['b']}: {w['current_a']:.3g} A over {w['length_mm'] / 1000:.3g} m drops "
                               f"{w['drop_pct']:.3g} % of the supply even at {THICKEST} AWG",
                               value=round(w["drop_pct"], 2), limit=100 * DROP, unit="%", kind="estimate",
                               hint="a shorter run, a bus with a regulator near the loads, or a higher supply voltage"))
        elif w["over"]:
            out.append(Finding("error", "elec.gauge", path,
                               f"{w['a']} to {w['b']} carries {w['current_a']:.3g} A, more than {THICKEST} AWG takes",
                               value=round(w["current_a"], 3), limit=float(AMPACITY[THICKEST]), unit="A", kind="estimate",
                               hint="run conductors in parallel or use a bus bar"))
        elif w["too_thin"]:
            out.append(Finding("warn", "elec.gauge", path,
                               f"{w['a']} to {w['b']} is {w['awg']} AWG; {w['current_a']:.3g} A over "
                               f"{w['length_mm']:.0f} mm needs {w['awg_needed']} AWG",
                               value=float(w["awg"]), limit=float(w["awg_needed"]), unit="AWG", kind="estimate",
                               hint=f"use {w['awg_needed']} AWG or thicker" + ("" if _setting(design, "peak_s", None) else
                                    ", or set elec.peak_s to how many seconds the peak lasts")))
    return out
