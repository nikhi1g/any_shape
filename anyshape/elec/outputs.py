"""Files for the next tool: a pin map for firmware, a KiCad net list, a carrier board outline.

- `pins_map(design)` -> the content of `out/pins.json`: `firmware`, each controller's signal nets
  mapped to its pin numbers (a controller has two or more wired signals, or numbered pins); then
  for each node with pins, each pin's net, type, voltage range and the pins it connects to.
- `kicad(design)` -> the text of a KiCad s-expression net list (export version "E", the format
  Eeschema writes and Pcbnew's Import Netlist reads). Each node is one component; a pin's KiCad
  number is its `num` when the entry gives one, else its name. Not yet read back by KiCad here:
  kicad-cli is not installed on this machine.
- `board(design, paths)` -> a carrier board as a direct-modeling shape (docs/design.md section 9):
  the modules' footprints packed in rows, an outline around them, and mounting holes.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import uuid
from pathlib import Path
from typing import Any

from . import analyse, emeta

PCB_T = 1.6  # mm: the usual FR-4 board (0.062 in nominal) most board houses default to. Estimate.
HOLE_D = 3.2  # mm: ISO 273 fine clearance hole for M3. Datasheet.
PIN_DRILL = 1.0  # mm: finished hole for a 0.64 mm square 2.54 mm header pin. Estimate.
PIN_PAD = 1.7  # mm: round pad for that hole, 0.35 mm annular ring. Estimate.
HOLE_INSET = 4.0  # mm from each edge to a corner hole's centre: an M3 head (5.5 mm) plus margin. Estimate.
PREFIX = {"battery": "BT", "connector": "J", "switch": "SW", "fuse": "F", "motor": "M", "led": "D"}


def pins_map(design: Any, a: dict | None = None) -> dict:
    a = a or analyse(design)
    pins = a["pins"]
    nets = {n["name"]: n for n in a["nets"]}
    out: dict[str, dict] = {}
    for pid in sorted(pins):
        p = pins[pid]
        net = a["net_of"].get(pid)
        e = {"type": p["type"], "net": net,
             "to": [q for q in nets[net]["pins"] if q != pid] if net else []}
        for k in ("num", "v", "i_typ", "i_max", "fn"):
            if p.get(k) is not None:
                e[k] = p[k]
        node = a["index"].get(p["path"])
        rec = out.setdefault(p["path"] or "(root)", {"key": getattr(node, "key", None), "pins": {}})
        rec["pins"][p["pin"]] = e
    firmware: dict[str, dict] = {}  # a controller's signal nets by name -> its pin number or name
    for path, rec in out.items():
        sig = {e["net"]: e.get("num", pin) for pin, e in rec["pins"].items() if e["type"] == "signal" and e["net"]}
        if len(sig) >= 2 or any(pins[f"{path}.{p}"].get("num") for p in rec["pins"] if f"{path}.{p}" in pins):
            if sig:
                firmware[path] = dict(sorted(sig.items()))
    return {"design": getattr(design.root, "name", ""), "firmware": firmware, "nodes": out,
            "nets": {n: {"kind": v["kind"], "v": v["v"], "pins": v["pins"]} for n, v in nets.items()}}


def _q(s: Any) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def refs(design: Any, a: dict | None = None) -> dict[str, str]:
    """A reference designator per node with pins: `meta["ref"]`, else a prefix by role and a number."""
    a = a or analyse(design)
    paths = sorted({p["path"] for p in a["pins"].values()})
    count: dict[str, int] = {}
    out = {}
    for path in paths:
        node = a["index"].get(path)
        meta = emeta(node)
        if meta.get("ref"):
            out[path] = str(meta["ref"])
            continue
        role = str(meta.get("role") or "")
        pre = PREFIX.get(role) or ("BT" if meta.get("capacity_mah") else "U")
        count[pre] = count.get(pre, 0) + 1
        out[path] = f"{pre}{count[pre]}"
    return out


def kicad(design: Any, a: dict | None = None, date: str | None = None) -> str:
    a = a or analyse(design)
    rf = refs(design, a)
    date = date or _dt.date.today().isoformat()
    name = getattr(design.root, "name", "design")
    L = ['(export (version "E")',
         f'  (design (source {_q(getattr(design.root, "name", "design"))}) (date {_q(date)}) (tool "Any Shape"))',
         "  (components"]
    for path, ref in sorted(rf.items(), key=lambda x: x[1]):
        node = a["index"].get(path)
        meta = emeta(node)
        value = meta.get("value") or getattr(node, "key", None) or (path.rsplit("/", 1)[-1] or "root")
        uid = uuid.uuid5(uuid.NAMESPACE_URL, f"anyshape:{name}:{path}")  # stable, so a re-import keeps links
        L.append(f"    (comp (ref {_q(ref)}) (value {_q(value)}) (footprint {_q(meta.get('footprint', ''))})")
        L.append(f'      (libsource (lib "anyshape") (part {_q(value)}) (description ""))')
        L.append(f'      (property (name "path") (value {_q(path)}))')
        L.append(f'      (sheetpath (names "/") (tstamps "/")) (tstamps {_q(uid)}))')
    L.append("  )")
    L.append("  (nets")
    for code, n in enumerate(a["nets"], 1):
        L.append(f"    (net (code {_q(code)}) (name {_q(n['name'])})")
        for pid in n["pins"]:
            p = a["pins"][pid]
            if p["path"] not in rf:
                continue
            L.append(f"      (node (ref {_q(rf[p['path']])}) (pin {_q(p.get('num', p['pin']))}) "
                     f"(pinfunction {_q(p['pin'])}) (pintype {_q(_kicad_type(p['type']))}))")
        L[-1] += ")"
    L.append("  )")
    L.append(")")
    return "\n".join(L) + "\n"


def _kicad_type(t: str) -> str:
    return {"power_in": "power_in", "power_out": "power_out", "gnd": "power_in", "signal": "bidirectional"}.get(t, "passive")


def outline(node: Any) -> tuple[list, bool]:
    """X and Y of a module's outline, and whether it is known: its `board` size, else its catalog
    board's outline (`parts:board`, no geometry kernel needed), else its built size, else its stand-in
    box or cylinder, else 20 x 20 mm (an estimate, not known). The part frame is centred on it in X
    and Y, so a pin's `pos`, measured from the lower-left corner, sits at pos - size / 2 in that frame."""
    if node is None:
        return [20.0, 20.0], False
    b = (emeta(node).get("board") or {}).get("size")
    if b:
        return [float(b[0]), float(b[1])], True
    p = node.params or {}
    from ..lib.parts import BOARDS
    if isinstance(p.get("code"), str) and p["code"] in BOARDS:
        t = BOARDS[p["code"]]
        return [float(t["x"]), float(t["y"])], True
    size = (node.props or {}).get("size")
    if size:
        return [float(size[0]), float(size[1])], True
    if "x" in p and "y" in p:
        return [float(p["x"]), float(p["y"])], True
    if "d" in p:
        return [float(p["d"]), float(p["d"])], True
    return [20.0, 20.0], False  # estimate


def _footprint(node: Any) -> list:
    """X and Y of a module (`outline`)."""
    return outline(node)[0]


def board(design: Any, paths: list[str] | None = None, margin: float = 3.0, gap: float = 2.0,
          hole_d: float = HOLE_D, material: str = "FR4", process: str = "pcb") -> dict:
    """A carrier board for the modules at `paths` (default: every node with signal pins).

    A module's footprint is `meta["board"] = {"size": [w, h], "holes": [[x, y, d], ...]}` (holes
    from the module's lower-left corner), else the X and Y of `props["size"]` or of its stand-in,
    else 20 x 20 mm (an estimate). Rows are packed tallest first (shelf packing). Returns `{"shape": ..., "place":
    {path: [x, y]}, "size": [w, h]}`; `shape` drops into `anyshape.json` `shapes`.
    """
    a = analyse(design)
    if paths is None:
        paths = sorted({p["path"] for p in a["pins"].values() if p["type"] == "signal"})
    mods = []
    for path in paths:
        node = a["index"].get(path)
        meta = emeta(node)
        b = meta.get("board") or {}
        size = b.get("size") or _footprint(node)
        mods.append((path, float(size[0]), float(size[1]), b.get("holes") or []))
    mods.sort(key=lambda m: (-m[2], m[0]))
    total_area = sum(m[1] * m[2] for m in mods) or 1.0
    row_w = max([m[1] for m in mods] + [(total_area * 1.6) ** 0.5])  # rows about 1.6 : 1, wide boards
    edge = max(margin, HOLE_INSET + hole_d / 2 + gap)  # keep corner holes clear of the modules
    place: dict[str, list] = {}
    holes: list[tuple] = []
    x = y = 0.0
    row_h = width = 0.0
    for path, w, h, mh in mods:
        if x > 0 and x + w > row_w:
            x, y, row_h = 0.0, y + row_h + gap, 0.0
        place[path] = [x + edge, y + edge]
        for hx, hy, *d in mh:
            holes.append((x + edge + float(hx), y + edge + float(hy), float(d[0]) if d else hole_d))
        x += w + gap
        row_h = max(row_h, h)
        width = max(width, x - gap)
    W = round(width + 2 * edge, 2)
    H = round(y + row_h + 2 * edge, 2)
    for cx in (HOLE_INSET, W - HOLE_INSET):
        for cy in (HOLE_INSET, H - HOLE_INSET):
            holes.append((cx, cy, hole_d))
    ops = [{"id": "b1", "op": "box", "size": [W, H, PCB_T], "pos": [W / 2, H / 2, 0], "rot": [0, 0, 0]}]
    for i, (hx, hy, d) in enumerate(holes, 1):
        ops.append({"id": f"h{i}", "op": "cylinder", "d": d, "h": PCB_T, "pos": [round(hx, 2), round(hy, 2), 0],
                    "hole": True})
    ports = {}
    for path, w, h, _ in mods:  # where each module sits, on the top face, for `at=` in an assembly
        x0, y0 = place[path]
        ports[re.sub(r"[^A-Za-z0-9_\-]", "_", path)] = {"pos": [round(x0 + w / 2, 2), round(y0 + h / 2, 2), PCB_T],
                                                         "rot": [0, 0, 0]}
    shape = {"material": material, "process": process, "color": "#347d39", "ports": ports, "ops": ops,
             "seq": len(ops)}
    return {"shape": shape, "place": place, "size": [W, H, PCB_T]}


def placed(design: Any, b: dict, a: dict | None = None) -> list[tuple]:
    """(pin id, x, y, pad d, drill d) on board `b` for each pin with a `pos` (x, y from its module's
    lower-left corner, as footprint holes are); drill 0 is a surface pad."""
    from . import _pins
    a = a or analyse(design)
    out = []
    for path, (x0, y0) in b["place"].items():
        node = a["index"].get(path)
        w, h = _footprint(node)
        for name, info in sorted(_pins(node).items()):
            pos = info.get("pos")
            # ponytail: a pin outside its footprint is left off; upgrade: report it as a problem
            if pos and 0 <= float(pos[0]) <= w and 0 <= float(pos[1]) <= h:
                out.append((f"{path}.{name}", round(x0 + float(pos[0]), 3), round(y0 + float(pos[1]), 3),
                            float(info.get("pad", PIN_PAD)), float(info.get("drill", PIN_DRILL))))
    return out


def pads(design: Any, b: dict) -> list[list]:
    """[x, y, pad d, drill d] of each placed pin (`placed`). For `fab_files(..., pads=)`."""
    return [list(p[1:]) for p in placed(design, b)]


def write(design: Any, what: str, out: Any = None) -> Path:
    """Write `pins` (out/pins.json), `kicad` (out/<name>.net) or `board` (out/board.json)."""
    proj = getattr(design, "project", None)
    base = Path(out) if out is not None else (proj.out if proj is not None else Path("out"))
    name = proj.name if proj is not None else getattr(design.root, "name", "design")
    if what == "pins":
        path, text = base / "pins.json", json.dumps(pins_map(design), indent=1) + "\n"
    elif what == "kicad":
        path, text = base / f"{name}.net", kicad(design)
    elif what == "board":
        path, text = base / "board.json", json.dumps(board(design), indent=1) + "\n"
    else:
        raise ValueError(f"unknown output {what!r}; pins, kicad or board")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def on_board(design: Any, board_path: str, paths: list[str] | None = None, tol: float = 0.1) -> list[dict]:
    """Whether each module (default: every node with signal pins) sits within the board part's
    outline in X and Y, from both bounding boxes in the design frame. `off` is how far, in mm, the
    module reaches past the board's edge; None when a box is unknown (build first)."""
    a = analyse(design)
    bb = (getattr(a["index"].get(board_path), "props", None) or {}).get("bbox")
    if paths is None:
        paths = sorted({p["path"] for p in a["pins"].values() if p["type"] == "signal"} - {board_path})
    out = []
    for path in paths:
        mb = (getattr(a["index"].get(path), "props", None) or {}).get("bbox")
        if not bb or not mb:
            out.append({"path": path, "on": None, "off": None})
            continue
        off = max(bb[0] - mb[0], bb[1] - mb[1], mb[3] - bb[3], mb[4] - bb[4], 0.0)
        out.append({"path": path, "on": off <= tol, "off": round(off, 2)})
    return out


def fab_files(b: dict, stem: str, out: Any, pads: list | None = None, traces: dict | None = None) -> list[Path]:
    """A bare carrier board a board house can make from `board()`: the outline as a Gerber X2
    profile (RS-274X, mm, format 4.6) and the mounting holes as an Excellon drill file (mm,
    not plated), each written beside a zip of all. With `pads` (from `pads()`), also top copper with a
    pad per pin, a plated drill file for the through-hole pins, their pads on bottom copper, and a
    solder mask opening per pad on each side that has pads. With `traces` (from `route.route_board()`),
    the top copper also draws each routed net's segments at its width, under the net's name; the
    mask covers them."""
    import zipfile
    W, H = b["size"][0], b["size"][1]
    um = lambda v: str(int(round(float(v) * 1e6)))  # noqa: E731
    edge = ["%TF.GenerationSoftware,AnyShape,elec*%", "%TF.FileFunction,Profile,NP*%", "%FSLAX46Y46*%", "%MOMM*%",
            "%LPD*%", "%ADD10C,0.100000*%", "D10*", "G01*", "X0Y0D02*", f"X{um(W)}Y0D01*", f"X{um(W)}Y{um(H)}D01*",
            f"X0Y{um(H)}D01*", "X0Y0D01*", "M02*"]
    tools: dict[float, list] = {}
    for o in b["shape"]["ops"]:
        if o.get("hole"):
            tools.setdefault(round(float(o["d"]), 3), []).append(o["pos"][:2])
    drl = ["M48", "; #@! TF.FileFunction,NonPlated,1,2,NPTH", "; mounting holes, not plated", "FMAT,2", "METRIC"]
    drl += [f"T{i}C{d:.3f}" for i, d in enumerate(sorted(tools), 1)] + ["%", "G90", "G05"]
    for i, d in enumerate(sorted(tools), 1):
        drl.append(f"T{i}")
        drl += [f"X{x:.3f}Y{y:.3f}" for x, y in tools[d]]
    drl.append("M30")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    gm1, dr = out / f"{stem}-Edge_Cuts.gm1", out / f"{stem}-NPTH.drl"
    gm1.write_text("\n".join(edge) + "\n")
    dr.write_text("\n".join(drl) + "\n")
    files = [gm1, dr]
    pads = pads or []
    if pads:  # top copper, a pad per placed pin, and the plated holes of the through-hole pins
        def flashes(function: str, polarity: str, some: list, segs: dict | None = None) -> list[str]:
            aps = {d: 10 + i for i, d in enumerate(sorted({round(p[2], 3) for p in some}))}
            g = ["%TF.GenerationSoftware,AnyShape,elec*%", f"%TF.FileFunction,{function}*%",
                 f"%TF.FilePolarity,{polarity}*%", "%FSLAX46Y46*%", "%MOMM*%", "%LPD*%"]
            g += [f"%ADD{n}C,{d:.6f}*%" for d, n in aps.items()]
            for d, n in aps.items():
                g.append(f"D{n}*")
                g += [f"X{um(p[0])}Y{um(p[1])}D03*" for p in some if round(p[2], 3) == d]
            if segs:  # each routed net's draws at its width, under its name (a Gerber X2 object attribute)
                wide = {w: 10 + len(aps) + i for i, w in enumerate(sorted({round(traces["width"][n], 3) for n in segs}))}
                g += ["%TA.AperFunction,Conductor*%"] + [f"%ADD{n}C,{w:.6f}*%" for w, n in wide.items()] + ["%TD*%", "G01*"]
                for net in sorted(segs):
                    g += [f"%TO.N,{re.sub(r'[^A-Za-z0-9_.:/+-]', '_', net)}*%", f"D{wide[round(traces['width'][net], 3)]}*"]
                    for (x0, y0), (x1, y1) in segs[net]:
                        g += [f"X{um(x0)}Y{um(y0)}D02*", f"X{um(x1)}Y{um(y1)}D01*"]
                    g.append("%TD*%")
            return g + ["M02*"]
        tht = [p for p in pads if p[3] > 0]
        pt: dict[float, list] = {}
        for p in tht:
            pt.setdefault(round(p[3], 3), []).append(p[:2])
        # A through-hole pin is soldered on the far side, so its pad is on both copper layers, and each
        # pad has a mask opening of its own size (KiCad 7's default expansion, 0; the house sizes it).
        # Mask files are negative: what they draw is where the mask is not.
        layers = [("F_Cu.gtl", "Copper,L1,Top", "Positive", pads), ("F_Mask.gts", "Soldermask,Top", "Negative", pads)]
        if tht:
            layers += [("B_Cu.gbl", "Copper,L2,Bot", "Positive", tht), ("B_Mask.gbs", "Soldermask,Bot", "Negative", tht)]
        segs = {n: v for n, v in ((traces or {}).get("segments") or {}).items() if v}
        for name, function, polarity, some in layers[:1]:
            files.append(out / f"{stem}-{name}")
            files[-1].write_text("\n".join(flashes(function, polarity, some, segs)) + "\n")
        if pt:
            pth = ["M48", "; #@! TF.FileFunction,Plated,1,2,PTH", "FMAT,2", "METRIC"]
            pth += [f"T{i}C{d:.3f}" for i, d in enumerate(sorted(pt), 1)] + ["%", "G90", "G05"]
            for i, d in enumerate(sorted(pt), 1):
                pth.append(f"T{i}")
                pth += [f"X{x:.3f}Y{y:.3f}" for x, y in pt[d]]
            pth.append("M30")
            files.append(out / f"{stem}-PTH.drl")
            files[-1].write_text("\n".join(pth) + "\n")
        for name, function, polarity, some in layers[1:]:
            files.append(out / f"{stem}-{name}")
            files[-1].write_text("\n".join(flashes(function, polarity, some)) + "\n")
    z = out / f"{stem}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        for g in files:
            f.write(g, g.name)
    return [z, dr] + files[2:]
