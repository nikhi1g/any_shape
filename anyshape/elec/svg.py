"""The wiring diagram: one SVG, blocks in columns by power flow, pins on their sides, wires
coloured by net and labelled with their gauge.

Columns: a source with no power input is column 0; a node sits one column right of whatever feeds
it. Power outputs face right, power inputs and grounds face left, a signal faces its peers.
"""
from __future__ import annotations

import re
from html import escape
from pathlib import Path
from typing import Any

from . import analyse

BG, PANEL, BORDER, TEXT, MUTED = "#22272e", "#2d333b", "#444c56", "#adbac7", "#768390"
POWER = ("#f47067", "#e0823d", "#c69026", "#daaa3f")
SIGNAL = ("#539bf5", "#57ab5a", "#b083f0", "#39c5cf", "#e275ad", "#6cb6ff", "#8ddb8c", "#dcbdfb")
W, HEAD, PITCH, VGAP, PAD = 170, 24, 18, 28, 30


def _ranks(a: dict, nodes: list[str]) -> dict[str, int]:
    pins = a["pins"]
    feeders: dict[str, set] = {n: set() for n in nodes}
    for net in a["nets"]:
        src = {pins[s]["path"] for s in net["sources"]}
        for p in net["pins"]:
            if pins[p]["type"] == "power_in":
                feeders[pins[p]["path"]] |= src - {pins[p]["path"]}
    rank: dict[str, int] = {}

    def r(n: str, seen: tuple) -> int:
        if n in rank:
            return rank[n]
        if n in seen:
            return 0
        rank[n] = v = 1 + max((r(f, seen + (n,)) for f in feeders.get(n, ()) if f in feeders), default=-1)
        return v
    for n in nodes:
        r(n, ())
    for n in nodes:  # signal-only nodes go one column right of what they talk to
        if feeders[n] or any(pins[p]["type"] == "power_out" for p in a["by_path"].get(n, ())):
            continue
        near = [rank[pins[q]["path"]] for p in a["by_path"].get(n, ()) if a["net_of"].get(p)
                for q in a["by_name"][a["net_of"][p]]["pins"] if pins[q]["path"] != n and pins[q]["path"] in rank]
        if near:
            rank[n] = max(near) + 1
    return rank


def _facing(sa: list, sb: list) -> tuple:
    """The anchor of each end that faces the other end, when a pin is drawn on both sides."""
    xa, xb = sa[0][0], sb[0][0]
    pa = next((s for s in sa if (s[2] > 0) == (xb > xa)), sa[0])
    pb = next((s for s in sb if (s[2] > 0) == (pa[0] > xb)), sb[0])
    return pa, pb


def _adjacency(a: dict, shown: set) -> dict[str, set]:
    """Which shown blocks share a net. Ground is left out (it joins everything); a net of more
    than 20 pins joins its sources to the rest, not every pair."""
    pins = a["pins"]
    adj: dict[str, set] = {}
    for net in a["nets"]:
        if net["kind"] == "gnd":
            continue
        ps = sorted({pins[p]["path"] for p in net["pins"]} & shown)
        hubs = sorted({pins[p]["path"] for p in net["sources"]} & shown) if len(ps) > 20 else ps
        for x in hubs:
            for y in ps:
                if x != y:
                    adj.setdefault(x, set()).add(y)
                    adj.setdefault(y, set()).add(x)
    return adj


def _order(cols: dict[int, list[str]], adj: dict[str, set]) -> None:
    """Order each column by the mean position of its neighbours in the columns to its left
    (the barycentre heuristic of layered drawing, Sugiyama et al. 1981), so fewer wires cross."""
    pos: dict[str, float] = {}
    for c in sorted(cols):
        def key(n: str) -> tuple:
            near = [pos[m] for m in adj.get(n, ()) if m in pos]
            return (sum(near) / len(near) if near else float("inf"), n)
        cols[c].sort(key=key)
        for i, n in enumerate(cols[c]):
            pos[n] = i


GROUP = 6  # this many identical modules on the same supply draw as one block with a count


def _groups(a: dict, nodes: list[str], rank: dict) -> dict[str, list[str]]:
    """Identical modules (same entry, same pins, same power and ground nets, same column) that
    repeat at least GROUP times: the first path -> all of them."""
    pins = a["pins"]
    by: dict[tuple, list[str]] = {}
    for n in nodes:
        node = a["index"].get(n)
        tags = []
        for p in a["by_path"].get(n, ()):
            net = a["by_name"].get(a["net_of"].get(p))
            tag = net["name"] if net and net["kind"] != "signal" else ("signal" if net else None)
            tags.append((pins[p]["pin"], pins[p]["type"], tag))
        ident = getattr(node, "key", None) or getattr(node, "definition", "") or ""
        by.setdefault((ident, tuple(tags), rank[n]), []).append(n)
    natural = lambda s: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]  # noqa: E731
    groups = [sorted(g, key=natural) for g in by.values() if len(g) >= GROUP]
    return {g[0]: g for g in groups}


def svg(design: Any, a: dict | None = None, harness: dict | None = None) -> str:
    a = a or analyse(design)
    pins = a["pins"]
    nodes = sorted({p["path"] for p in pins.values()})
    if not nodes:
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="320" height="60"><rect width="100%" height="100%" '
                f'fill="{BG}"/><text x="16" y="36" fill="{MUTED}" font-family="sans-serif" font-size="13">'
                f'no electronics</text></svg>\n')
    if harness is None:
        from .wires import harness as h
        harness = h(design, a)
    gauge = {(w["a"], w["b"]): w for w in harness["wires"]}
    fuse = {f["net"]: f["rating_a"] for f in harness.get("fuses", ())}
    rank = _ranks(a, nodes)
    group_of = _groups(a, nodes, rank)
    hidden = {m for g in group_of.values() for m in g[1:]}
    nodes = [n for n in nodes if n not in hidden]
    shown = set(nodes)
    drawn = [net for net in a["nets"]
             if any(pins[w["a"]]["path"] in shown and pins[w["b"]]["path"] in shown for w in net["wires"])]
    cols: dict[int, list[str]] = {}
    for n in nodes:
        cols.setdefault(rank[n], []).append(n)
    _order(cols, _adjacency(a, shown))
    ncols = max(cols) + 1
    lanes = max(4, min(len(drawn), 24))
    gap = 60 + 9 * lanes
    colour: dict[str, str] = {}
    by_kin: dict[tuple, str] = {}  # sibling outputs of one source at one voltage share a colour: four motor leads
    isig = 0
    for net in drawn:
        if net["kind"] == "gnd":
            colour[net["name"]] = MUTED
        elif net["kind"] == "power":
            k = (tuple(sorted({pins[s]["path"] for s in net["sources"]})) or (net["name"],), tuple(net["v"] or ()))
            colour[net["name"]] = by_kin.setdefault(k, POWER[len(by_kin) % len(POWER)])
        else:
            colour[net["name"]], isig = SIGNAL[isig % len(SIGNAL)], isig + 1
    lane_of = {net["name"]: i for i, net in enumerate(drawn)}
    node_pins = {n: a["by_path"].get(n, []) for n in nodes}

    def side(pid: str) -> str:
        p = pins[pid]
        if p["type"] == "power_out":
            return "R"
        if p["type"] == "power_in":
            return "L"
        if p["type"] == "gnd":  # beside the power it returns; both sides on a block that takes and gives
            types = {pins[q]["type"] for q in node_pins[p["path"]]}
            return ("LR" if "power_in" in types else "R") if "power_out" in types else "L"
        net = a["by_name"].get(a["net_of"].get(pid))
        others = [rank[pins[q]["path"]] for q in (net["pins"] if net else []) if pins[q]["path"] != p["path"]]
        return "L" if others and sum(others) / len(others) < rank[p["path"]] else "R"

    box: dict[str, tuple] = {}
    anchor: dict[str, list] = {}
    height = 0
    for c, members in cols.items():
        x = PAD + c * (W + gap)
        y = PAD + 30
        for n in members:
            left = [p for p in node_pins[n] if "L" in side(p)]
            right = [p for p in node_pins[n] if "R" in side(p)]
            h = HEAD + PITCH * max(len(left), len(right), 1) + 8
            box[n] = (x, y, W, h)
            for i, p in enumerate(left):
                anchor.setdefault(p, []).append((x, y + HEAD + PITCH * i + PITCH / 2, -1))
            for i, p in enumerate(right):
                anchor.setdefault(p, []).append((x + W, y + HEAD + PITCH * i + PITCH / 2, 1))
            y += h + VGAP
        height = max(height, y)
    legend_y = height + 10
    width = max(PAD * 2 + ncols * W + ncols * gap, PAD * 2 + 3 * 240)
    legend: list = []  # sibling power nets of one source at one voltage share a legend row, as they share a colour
    row_of: dict = {}
    for net in drawn:
        k = ((tuple(sorted({pins[s]["path"] for s in net["sources"]})) or (net["name"],), tuple(net["v"] or ()))
             if net["kind"] == "power" else (net["name"],))
        if k in row_of:
            legend[row_of[k]][0].append(net["name"])
        else:
            row_of[k] = len(legend)
            legend.append(([net["name"]], net))
    total_h = legend_y + 22 * ((len(legend) + 2) // 3) + PAD
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{total_h:.0f}" '
         f'viewBox="0 0 {width:.0f} {total_h:.0f}" font-family="-apple-system, Helvetica, Arial, sans-serif">',
         f'<rect width="100%" height="100%" fill="{BG}"/>',
         f'<text x="{PAD}" y="{PAD + 6}" fill="{TEXT}" font-size="15" font-weight="600">'
         f'{escape(str(getattr(design.root, "name", "") or "wiring"))}: wiring</text>']
    # ponytail: wires are orthogonal routes through one lane per net. A wire whose last run would
    # cross a block in a column it skips drops under those blocks and comes back up; wires in one
    # lane may still overlap. Upgrade: route with a channel router.
    for net in drawn:
        col = colour[net["name"]]
        lane = lane_of[net["name"]] % lanes
        for w in net["wires"]:
            if w["a"] not in anchor or w["b"] not in anchor:
                continue
            (xa, ya, da), (xb, yb, db) = _facing(anchor[w["a"]], anchor[w["b"]])
            if xb < xa:
                (xa, ya, da), (xb, yb, db) = (xb, yb, db), (xa, ya, da)
            off = 18 + 9 * lane
            lx = xb - off if (da < 0 and db < 0 and xb > xa) else xa + da * off
            between = [b for b in box.values() if min(lx, xb) < b[0] and b[0] + b[2] < max(lx, xb)]
            if any(b[1] - 6 <= yb <= b[1] + b[3] + 6 for b in between):  # the last run would pass behind a block
                yc = max(b[1] + b[3] for b in between) + 8 + 3 * (lane % 6)
                lx2 = xb - off if db < 0 else xb + off
                route = f"M{xa:.1f},{ya:.1f} H{lx:.1f} V{yc:.1f} H{lx2:.1f} V{yb:.1f} H{xb:.1f}"
                lx = lx2
            else:
                route = f"M{xa:.1f},{ya:.1f} H{lx:.1f} V{yb:.1f} H{xb:.1f}"
            g = gauge.get((w["a"], w["b"]))
            sw = 1.5 if net["kind"] == "signal" else 2.5
            o.append(f'<path d="{route}" fill="none" stroke="{col}" '
                     f'stroke-width="{sw}" stroke-linejoin="round"><title>{escape(net["name"])}: '
                     f'{escape(w["a"])} to {escape(w["b"])}</title></path>')
            if g:  # on the last run into the pin, so each label sits by the wire it names
                long = abs(xb - lx) >= 44  # else beside the last bend, away from the block it enters
                tx = (lx + xb) / 2 if long else lx + (4 if lx > xb else -4)
                ta = "middle" if long else "start" if lx > xb else "end"
                o.append(f'<text x="{tx:.1f}" y="{yb - 4:.1f}" fill="{col}" font-size="10" '
                         f'text-anchor="{ta}">{g["awg"]} AWG</text>')
    for n, (x, y, w, h) in box.items():
        o.append(f'<rect x="{x}" y="{y:.1f}" width="{w}" height="{h:.1f}" rx="6" fill="{PANEL}" stroke="{BORDER}"/>')
        title = f"{n} .. {group_of[n][-1]} (x{len(group_of[n])})" if n in group_of else n
        o.append(f'<text x="{x + 10}" y="{y + 16:.1f}" fill="{TEXT}" font-size="12" font-weight="600">{escape(title)}</text>')
        for p, (ax, ay, d) in ((p, xyd) for p in node_pins[n] for xyd in anchor[p]):
            net = a["net_of"].get(p)
            col = colour.get(net, BORDER) if net else BORDER
            info = pins[p]
            v = info.get("v")
            label = info["pin"] + (f" {v[0]:g}-{v[1]:g} V" if isinstance(v, (list, tuple)) and len(v) == 2 else "")
            tx, anchor_txt = (ax + 8, "start") if d < 0 else (ax - 8, "end")
            fill = col if net else BG
            o.append(f'<circle cx="{ax}" cy="{ay:.1f}" r="3.5" fill="{fill}" stroke="{col}"/>')
            o.append(f'<text x="{tx}" y="{ay + 4:.1f}" fill="{TEXT if net else MUTED}" font-size="11" '
                     f'text-anchor="{anchor_txt}">{escape(label)}</text>')
    for i, (names, net) in enumerate(legend):
        x = PAD + (i % 3) * 240
        y = legend_y + 22 * (i // 3) + 10
        v = f" {net['v'][0]:g}-{net['v'][1]:g} V" if net["v"] else ""
        if fuse.get(net["name"]):
            v += f", fuse {fuse[net['name']]:g} A"
        label = names[0] if len(names) == 1 else f"{names[0]} .. {names[-1].rpartition('.')[2]} ({len(names)})"
        o.append(f'<line x1="{x}" y1="{y}" x2="{x + 22}" y2="{y}" stroke="{colour[net["name"]]}" stroke-width="3"/>')
        o.append(f'<text x="{x + 28}" y="{y + 4}" fill="{TEXT}" font-size="11">{escape(label)}{v}</text>')
    o.append("</svg>")
    return "\n".join(o) + "\n"


def write(design: Any, out: Any = None) -> Path:
    """Write `out/wiring.svg` (or `out` when given) and return the path."""
    if out is None:
        proj = getattr(design, "project", None)
        out = (proj.out if proj is not None else Path("out")) / "wiring.svg"
    out = Path(out)
    if out.suffix != ".svg":
        out = out / "wiring.svg"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(svg(design))
    return out
