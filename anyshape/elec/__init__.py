"""Electronics: the net list and the power tree of a design.

Pins are declared by catalog entries in `Node.meta["pins"]`:
`{"name": {"type": "power_in|power_out|gnd|signal", "v": [min, max], "i_typ": A, "i_max": A,
"pos": [x, y, z], "num": "1", "optional": bool}}` (`pos`: mm from the module outline's lower-left
corner, z up from its underside; the catalog, the pads, the KiCad board and `pin_world` all read it
so), and also `dir` (in, out, io, passive: only out
and io drive the level check), `conductors` (3 for a brushless motor's phases), `drop_v` (a bridge's
loss), `lead` (the plug a module already ends in, e.g. servo). An assembly connects them with
`a.wire("battery.out", "fc.vbat")`; the evaluator copies the wires to `Node.meta["wires"]` on the
assembly node. An endpoint is `child.pin`, where `child` may be a nested path (`arm/servo.sig`).
Wire keywords: `signal` (the net's name), `awg`, `length` (mm), `color`, `join="solder"` (no
connector) or `join="trace"` (board copper, never bought), `v_max` (a firmware duty cap).
Settings `elec.*`: peak_s, fuses, connectors, min_awg, awg_stock, estop_above_a, usable_fraction,
min_runtime_h.

Pure Python: nothing here loads the geometry kernel.
"""
from __future__ import annotations

from typing import Any

PIN_TYPES = ("power_in", "power_out", "gnd", "signal")
EFFICIENCY = 0.85  # estimate: a switching regulator at moderate load, when the entry gives none
__all__ = ["PIN_TYPES", "analyse", "emeta", "nets", "power", "pin_world", "diagram"]


class _UF:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def _split(end: str) -> tuple[str, str]:
    child, dot, pin = str(end).strip().rpartition(".")
    return (child.strip("/"), pin) if dot else ("", str(end).strip())


def _join(base: str, child: str) -> str:
    return f"{base}/{child}" if base and child else (base or child)


KEYS = ("pins", "capacity_mah", "v_nom", "efficiency", "regulator", "board", "footprint", "ref", "role", "value",
        "r_ohm", "lead")


def emeta(node: Any) -> dict:
    """A node's electrical metadata: its meta, with these keys also read from `meta["params"]`,
    where a stand-in `buy(KEY, size=..., pins={...})` keeps keywords its shape does not take."""
    if node is None:
        return {}
    m = node.meta or {}
    extra = m.get("params") if isinstance(m.get("params"), dict) else {}
    return {**{k: extra[k] for k in KEYS if k in extra}, **m}


def _pins(node: Any) -> dict:
    p = emeta(node).get("pins") or {}
    return p if isinstance(p, dict) else {}


def _numeric(x: Any, pair: bool = False) -> bool:
    ok = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    return ok(x) or (pair and isinstance(x, (list, tuple)) and len(x) == 2 and all(ok(v) for v in x))


def num(x: Any) -> float | None:
    """A positive number from entry data, else None: data written by hand is not trusted to be one."""
    return float(x) if _numeric(x) and x > 0 else None


def nominal(info: dict, node: Any = None) -> float | None:
    """A pin's nominal voltage: its `v_nom`, the node's `v_nom`, else the middle of its range."""
    if info.get("v_nom") is not None:
        return float(info["v_nom"])
    if info.get("type") == "power_out" and _numeric(emeta(node).get("v_nom")):
        return float(emeta(node)["v_nom"])
    v = info.get("v")
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return (float(v[0]) + float(v[1])) / 2
    if isinstance(v, (int, float)):
        return float(v)
    return None


def vrange(info: dict) -> tuple[float, float] | None:
    v = info.get("v")
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return float(min(v)), float(max(v))
    if isinstance(v, (int, float)):
        return float(v), float(v)
    return None


def analyse(design: Any) -> dict:
    """Everything the checks, the diagram and the outputs read, computed once.

    Returns `{"pins": {id: {...}}, "nets": [net], "net_of": {id: net name}, "problems": [...],
    "index": {path: Node}, "by_path": {path: [pin id]}, "by_name": {net name: net}}`.
    A pin id is `path.pin`. A problem is an endpoint that names no node or no declared pin.
    """
    index = {n.path: n for n in design.root.walk()}
    pins: dict[str, dict] = {}
    problems: list[dict] = []
    for n in index.values():
        for name, info in _pins(n).items():
            info = dict(info) if isinstance(info, dict) else {}
            for k in ("i_typ", "i_max", "r_ohm", "v_nom", "v"):
                if k in info and not _numeric(info[k], pair=k == "v"):
                    problems.append({"code": "bad_value", "path": n.path, "pin": name, "key": k, "value": info.pop(k)})
            pins[f"{n.path}.{name}"] = {"id": f"{n.path}.{name}", "path": n.path, "pin": name,
                                        "type": info.get("type", "signal"), **info}
    uf = _UF()
    wires: list[dict] = []
    for n in index.values():
        for i, w in enumerate((n.meta or {}).get("wires") or []):
            ends = []
            bad = [str(w.get(side, "")) for side in ("a", "b") if "." not in str(w.get(side, "")).strip(".")]
            if bad or str(w.get("a", "")).strip() == str(w.get("b", "")).strip():
                problems.append({"code": "syntax", "end": bad[0] if bad else w.get("a"), "at": n.path,
                                 "path": n.path, "pin": "", "self": not bad})
                continue
            for side in ("a", "b"):
                child, pin = _split(w.get(side, ""))
                path = _join(n.path, child)
                pid = f"{path}.{pin}"
                ends.append(pid)
                if pid in pins:
                    continue
                if path not in index:
                    problems.append({"code": "no_node", "end": w.get(side), "at": n.path, "path": path, "pin": pin})
                else:
                    declared = _pins(index[path])
                    problems.append({"code": "no_pin" if declared else "no_pins", "end": w.get(side),
                                     "at": n.path, "path": path, "pin": pin, "has": sorted(declared)})
                pins[pid] = {"id": pid, "path": path, "pin": pin, "type": "unknown"}
            uf.union(*ends)
            w = dict(w)
            for k in ("length", "awg", "v_max"):  # a value that is not a positive number is dropped, and said
                if k in w and w[k] is not None and not (_numeric(w[k]) and w[k] > 0):
                    problems.append({"code": "bad_wire", "path": n.path, "pin": "", "end": f"{w.get('a')}-{w.get('b')}",
                                     "key": k, "value": w.pop(k)})
            wires.append({**w, "a": ends[0], "b": ends[1], "at": n.path, "i": i})
    groups: dict[str, list[str]] = {}
    for pid in list(uf.parent):
        groups.setdefault(uf.find(pid), []).append(pid)
    by_root: dict[str, list[dict]] = {}
    for w in wires:
        by_root.setdefault(uf.find(w["a"]), []).append(w)
    nets_out: list[dict] = []
    used: set[str] = set()
    nsig: dict[str, int] = {}  # signal pins per node
    for q in pins.values():
        if q["type"] == "signal":
            nsig[q["path"]] = nsig.get(q["path"], 0) + 1
    for root in sorted(groups):
        ids = sorted(groups[root])
        types = {pins[p]["type"] for p in ids}
        ws = by_root.get(root, [])
        named = sorted({str(w["signal"]) for w in ws if w.get("signal")})
        sources = [p for p in ids if pins[p]["type"] == "power_out"]
        kind = "gnd" if "gnd" in types else "power" if types & {"power_in", "power_out"} else "signal"
        # an unnamed signal is named after its peripheral end (driver.in1), not the controller's pin (cam.gpio12):
        # the end whose node has the fewest signal pins
        far = min(ids, key=lambda p: (nsig.get(pins[p]["path"], 0), p))
        name = named[0] if named else "GND" if kind == "gnd" else sources[0] if sources else far if kind == "signal" else ids[0]
        base, k = name, 2
        while name in used:
            name, k = f"{base}_{k}", k + 1
        used.add(name)
        supply = [vrange(pins[p]) for p in sources if vrange(pins[p])]
        v = [min(s[0] for s in supply), max(s[1] for s in supply)] if supply else None
        vn = [nominal(pins[p], index.get(pins[p]["path"])) for p in sources]
        vn = [x for x in vn if x is not None]
        net = {"name": name, "kind": kind, "pins": ids, "sources": sources, "v": v,
               "v_nom": vn[0] if vn else None, "wires": ws, "switched": False}
        caps = [float(w["v_max"]) for w in ws if _numeric(w.get("v_max"))]
        if caps:  # a firmware limit written on a wire: a.wire("driver.out1", "motor.p", v_max=6)
            net["v_cap"] = min(caps)
        nets_out.append(_capped(net))
    net_of = {p: net["name"] for net in nets_out for p in net["pins"]}
    _pass_through(nets_out, pins, index, net_of)
    by_path: dict[str, list[str]] = {}
    for pid in sorted(pins):
        by_path.setdefault(pins[pid]["path"], []).append(pid)
    return {"pins": pins, "nets": nets_out, "net_of": net_of, "problems": problems, "index": index,
            "by_path": by_path, "by_name": {n["name"]: n for n in nets_out}}


def duty(pin: dict) -> bool:
    """A `power_out` whose range starts at 0 is switched, not regulated: a speed controller or an
    H-bridge whose average output is duty x its input. Power through it is conserved at the input
    voltage, so its load current is already the current at the input."""
    r = vrange(pin)
    return pin.get("type") == "power_out" and r is not None and r[0] <= 0


def _capped(net: dict) -> dict:
    """Hold a net's range under its `v_cap`, keeping what the hardware could give in `v_hw`."""
    cap, v = net.get("v_cap"), net["v"]
    if cap is not None and v:
        net["v_hw"] = v[1]
        net["v"] = [min(v[0], cap), min(v[1], cap)]
        if net["v_nom"] is not None:
            net["v_nom"] = min(net["v_nom"], cap)
    return net


def _pass_through(nets_out: list, pins: dict, index: dict, net_of: dict) -> None:
    """A switch, fuse, connector, e-stop or bridge output (`regulator: "pass"`) gives its outputs the
    range and nominal of its input, less the pin's `drop_v`, along a chain. A pass part's output
    with its own `v` (a regulator on the same board) keeps it, taking the input's nominal only when
    it lies inside. A switched output (`duty`) ranges from 0 to its input's top at its input's
    nominal. A pin's own `v_nom` always wins; a wire's `v_max` caps the net."""
    byname = {n["name"]: n for n in nets_out}
    ins_of: dict[str, list[str]] = {}
    for q in sorted(pins):
        if pins[q]["type"] == "power_in" and q in net_of:
            ins_of.setdefault(pins[q]["path"], []).append(net_of[q])
    for _ in range(len(nets_out)):
        changed = False
        for n in nets_out:
            for s in n["sources"]:
                p = pins[s]
                passes = emeta(index.get(p["path"])).get("regulator") == "pass"
                if p.get("v_nom") is not None or not (passes or duty(p)):
                    continue
                ins = [byname[m] for m in ins_of.get(p["path"], ())]
                up = next((m for m in ins if m["v"] and m is not n), None)
                if not up:
                    continue
                drop = next((float(p[k]) for k in ("drop_v", "v_drop") if _numeric(p.get(k))), 0.0)
                top = max(0.0, up["v"][1] - drop)
                un = None if up["v_nom"] is None else max(0.0, up["v_nom"] - drop)
                own = vrange(p)
                if duty(p):
                    v, vn = [0.0, top], un
                elif own:
                    v, vn = list(own), (un if un is not None and own[0] <= un <= own[1] else nominal(p))
                else:
                    v, vn = [max(0.0, up["v"][0] - drop), top], un
                new = _capped({**n, "v": v, "v_nom": vn, "switched": duty(p)})
                if (n["v"], n["v_nom"]) != (new["v"], new["v_nom"]):
                    n.update(new)
                    changed = True
                break
        if not changed:
            return


def nets(design: Any) -> list[dict]:
    """The net list across the whole tree: `[{name, kind, pins, sources, v, v_nom, wires}]`.

    `kind` is gnd, power or signal. `pins` are ids `path.pin`; `wires` are as written, with both
    ends made absolute. A net takes the `signal` name of its wires, else GND, else its source pin.
    """
    return analyse(design)["nets"]


def power(design: Any, a: dict | None = None) -> list[dict]:
    """The power tree: for each net with a source, the current drawn from it, typical and peak.

    A `power_in` pin's `i_typ`/`i_max` is that node's own draw. A node that also has `power_out`
    pins (a regulator, a speed controller, a flight controller's 5 V output) adds what its outputs
    deliver, converted by power: `I_in = I_out * V_out / (V_in * efficiency)`. With
    `meta["regulator"]` "linear" or "pass" (a switch, fuse or e-stop), or through a switched output
    (`duty`: a speed controller's motor lead), the current passes through. An input `i_max` at
    least what the part's outputs deliver is read as the total through it, not added to them.
    """
    a = a or analyse(design)
    pins, index = a["pins"], a["index"]
    byname = {n["name"]: n for n in a["nets"]}
    feeds: dict[str, list[str]] = {}  # node path -> nets its power_out pins feed
    for n in a["nets"]:
        for s in n["sources"]:
            feeds.setdefault(pins[s]["path"], []).append(n["name"])
    memo: dict[str, tuple[float, float, list]] = {}
    powered = {n["name"] for n in a["nets"] if n["sources"]}
    owner: dict[str, str] = {}  # a node's outputs load one input only: its first powered one
    for pid in sorted(pins):
        p = pins[pid]
        if p["type"] == "power_in" and a["net_of"].get(pid) in powered:
            owner.setdefault(p["path"], pid)

    # ponytail: recursive over the supply chain, so a chain of about 900 converters in series would
    # hit Python's recursion limit; real trees are a few deep. Upgrade: a topological order.
    def total(name: str, stack: tuple) -> tuple[float, float, list]:
        if name in memo:
            return memo[name]
        if name in stack:  # a loop of supplies: count each once
            return 0.0, 0.0, []
        net = byname[name]
        typ = peak = 0.0
        loads = []
        charged: set[str] = set()
        for pid in net["pins"]:
            p = pins[pid]
            if p["type"] != "power_in":
                continue
            node = index.get(p["path"])
            qty = max(1, int(getattr(node, "qty", 1) or 1))  # `qty` identical items share one node
            own_t = qty * float(p.get("i_typ") or 0.0)
            own_p = qty * float(p.get("i_max") or p.get("i_typ") or 0.0)
            down_t = down_p = 0.0
            if p["path"] not in charged and node is not None and owner.get(p["path"]) == pid:
                charged.add(p["path"])
                v_in = net["v_nom"]
                eff = num(emeta(node).get("efficiency")) or EFFICIENCY
                linear = emeta(node).get("regulator") in ("linear", "pass")
                for m in feeds.get(p["path"], []):
                    if m == name:
                        continue
                    t, pk, _ = total(m, stack + (name,))
                    v_out = byname[m]["v_nom"]
                    switched = any(duty(pins[s]) for s in byname[m]["sources"] if pins[s]["path"] == p["path"])
                    k = 1.0 if linear or switched or not (v_in and v_out) else v_out / (v_in * eff)
                    down_t += t * k
                    down_p += pk * k
            through = owner.get(p["path"]) == pid and any(m != name for m in feeds.get(p["path"], []))
            in_p = own_p + down_p
            if down_p > 0 and own_p >= down_p:
                # ponytail: an input whose i_max already covers what the part's outputs deliver (a speed
                # controller rated 12 A feeding a 12 A motor) is read as the total through it, not its own
                # draw on top; its own draw is then its i_typ. Limit: a part whose own draw truly exceeds
                # its load is undercounted to its own peak. Upgrade: an explicit i_rating key on the pin.
                in_p = max(own_p, qty * float(p.get("i_typ") or 0.0) + down_p)
            loads.append({"pin": pid, "i_typ": own_t + down_t, "i_max": in_p,
                          "own_typ": own_t, "own_max": own_p, "known": "i_typ" in p or "i_max" in p or through})
            typ += own_t + down_t
            peak += in_p
        memo[name] = (typ, peak, loads)
        return memo[name]

    out = []
    for n in a["nets"]:
        if n["kind"] != "power" or not n["sources"]:
            continue
        typ, peak, loads = total(n["name"], ())
        limits = [pins[s].get("i_max") for s in n["sources"]]
        limit = sum(float(x) for x in limits) if all(x is not None for x in limits) else None
        cap = None
        for s in n["sources"]:
            node = index.get(pins[s]["path"])
            c = num(pins[s].get("capacity_mah")) or num(emeta(node).get("capacity_mah"))
            if c:
                cap = (cap or 0.0) + c
        out.append({"net": n["name"], "v": n["v"], "v_nom": n["v_nom"], "sources": n["sources"],
                    "limit": limit, "i_typ": typ, "i_max": peak, "loads": loads, "capacity_mah": cap})
    return out


def pin_world(design: Any, pid: str, a: dict | None = None) -> tuple[list[float], str]:
    """Where a pin sits in the design frame and how that is known.

    A pin's `pos` is mm from its module outline's lower-left corner, as the pads and the KiCad board
    read it; the part frame is centred on that outline (`outputs.outline`), so the pin sits at
    pos - size / 2 there. `computed` when the entry gives `pos` and the outline is known; `estimate`
    (the node's origin, or a 20 x 20 mm outline) when not.
    """
    from .outputs import outline
    a = a or analyse(design)
    p = a["pins"].get(pid) or {}
    node = a["index"].get(p.get("path", pid.rpartition(".")[0]))
    m = node.world if node is not None else None
    pos = p.get("pos")
    has = isinstance(pos, (list, tuple)) and len(pos) in (2, 3)
    x = y = z = 0.0
    known = False
    if has:
        (w, h), known = outline(node)
        x, y, z = float(pos[0]) - w / 2, float(pos[1]) - h / 2, float(pos[2]) if len(pos) == 3 else 0.0
    if not m:
        return [x, y, z], "estimate"
    w = [m[0] * x + m[1] * y + m[2] * z + m[3], m[4] * x + m[5] * y + m[6] * z + m[7],
         m[8] * x + m[9] * y + m[10] * z + m[11]]
    return w, ("computed" if has and known else "estimate")


def diagram(design: Any, out: Any = None) -> Any:
    """Write the wiring diagram SVG (`out/wiring.svg` by default) and return its path."""
    from .svg import write
    return write(design, out)
