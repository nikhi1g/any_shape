"""Write a KiCad 7 .kicad_pcb s-expression for a design's own board.

`kicad_pcb(outline, holes, modules, nets)` takes plain data, in KiCad's frame (mm, Y down):
  outline: [(x, y), ...] closed polygon on Edge.Cuts
  holes:   [(x, y, d), ...] non-plated mounting holes
  modules: [{"name", "ref", "x", "y", "size": (w, h), "pads": [(number, net, dx, dy, pad d, drill d)]}];
           a pad's dx, dy are from the module's origin; drill 0 is a surface pad
  nets:    [net_name, ...] (net 0 is the unnamed net, as KiCad requires)
`from_board(design, b)` feeds it from `outputs.board()`: the board's outline and holes, each placed
module with the pads `outputs.pads()` places, and each pad's net from the net list. Board Y up becomes
KiCad Y down by a flip, never a mirror, so a top-side module keeps its pin order.
Not read back by KiCad here: kicad-cli is not installed on this machine.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

LAYERS = ((0, "F.Cu", "signal"), (31, "B.Cu", "signal"), (34, "B.Paste", "user"), (35, "F.Paste", "user"),
          (36, "B.SilkS", "user"), (37, "F.SilkS", "user"), (38, "B.Mask", "user"), (39, "F.Mask", "user"),
          (44, "Edge.Cuts", "user"), (47, "F.CrtYd", "user"), (49, "F.Fab", "user"))  # KiCad 7 layer numbers
FONT = "(effects (font (size 1 1) (thickness 0.15)))"


def _q(s) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _f(v: float) -> str:
    """A number as KiCad reads it: plain decimals to 0.1 um, never an exponent, never -0."""
    s = f"{float(v):.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def kicad_pcb(outline, holes, modules, nets, thickness: float = 1.6) -> str:
    names = list(dict.fromkeys(n for n in nets if n))
    code = {n: i + 1 for i, n in enumerate(names)}
    out = ['(kicad_pcb (version 20221018) (generator any_shape)',
           f'  (general (thickness {_f(thickness)}))', '  (paper "A4")',
           '  (layers ' + " ".join(f'({i} "{n}" {k})' for i, n, k in LAYERS) + ')',
           '  (net 0 "")']
    out += [f'  (net {code[n]} {_q(n)})' for n in names]
    pts = list(outline)
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        out.append(f'  (gr_line (start {_f(x1)} {_f(y1)}) (end {_f(x2)} {_f(y2)}) '
                   f'(stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))')
    for i, (x, y, d) in enumerate(holes):
        out.append(f'  (footprint "MountingHole:H{_f(d)}" (layer "F.Cu") (at {_f(x)} {_f(y)})'
                   f' (fp_text reference "H{i + 1}" (at 0 {_f(-d)}) (layer "F.SilkS") {FONT})'
                   f' (pad "" np_thru_hole circle (at 0 0) (size {_f(d)} {_f(d)}) (drill {_f(d)})'
                   f' (layers "*.Cu" "*.Mask")))')
    for m in modules:
        out.append(f'  (footprint {_q("any_shape:" + str(m["name"]))} (layer "F.Cu") (at {_f(m["x"])} {_f(m["y"])})')
        out.append(f'    (fp_text reference {_q(m.get("ref") or m["name"])} (at 0 -1) (layer "F.SilkS") {FONT})')
        out.append(f'    (fp_text value {_q(m["name"])} (at 0 -2.5) (layer "F.Fab") {FONT})')
        if m.get("size"):
            w, h = m["size"]
            out.append(f'    (fp_rect (start 0 0) (end {_f(w)} {_f(h)}) (stroke (width 0.05) (type solid))'
                       f' (fill none) (layer "F.CrtYd"))')
        for num, net, dx, dy, d, drill in m.get("pads", []):
            n = f' (net {code[net]} {_q(net)})' if net in code else ''
            if drill > 0:
                out.append(f'    (pad {_q(num)} thru_hole circle (at {_f(dx)} {_f(dy)}) (size {_f(d)} {_f(d)})'
                           f' (drill {_f(drill)}) (layers "*.Cu" "*.Mask"){n})')
            else:
                out.append(f'    (pad {_q(num)} smd circle (at {_f(dx)} {_f(dy)}) (size {_f(d)} {_f(d)})'
                           f' (layers "F.Cu" "F.Paste" "F.Mask"){n})')
        out.append('  )')
    out.append(')')
    return "\n".join(out) + "\n"


def from_board(design: Any, b: dict, a: dict | None = None) -> dict:
    """The arguments of `kicad_pcb` for board `b` (from `outputs.board`), plus `unplaced`: pins of
    placed modules with no `pos` inside their footprint, which `outputs.pads` leaves off too."""
    from . import _pins, analyse
    from .outputs import PIN_DRILL, PIN_PAD, PCB_T, _footprint, refs
    a = a or analyse(design)
    W, H = float(b["size"][0]), float(b["size"][1])
    rf = refs(design, a)
    modules, unplaced = [], []
    for path, (x0, y0) in b["place"].items():
        node = a["index"].get(path)
        w, h = _footprint(node)
        w, h = float(w), float(h)
        pads = []
        for name, info in sorted(_pins(node).items()):  # as outputs.pads() walks them
            pos = info.get("pos")
            if pos and 0 <= float(pos[0]) <= w and 0 <= float(pos[1]) <= h:
                # module origin at its top-left corner in KiCad: board (x0, y0 + h) flipped
                pads.append((info.get("num", name), a["net_of"].get(f"{path}.{name}"), float(pos[0]),
                             h - float(pos[1]), float(info.get("pad", PIN_PAD)), float(info.get("drill", PIN_DRILL))))
            else:
                unplaced.append(f"{path}.{name}")
        modules.append({"name": path, "ref": rf.get(path), "x": float(x0), "y": H - (float(y0) + h),
                        "size": (w, h), "pads": pads})
    holes = [(float(o["pos"][0]), H - float(o["pos"][1]), float(o["d"])) for o in b["shape"]["ops"] if o.get("hole")]
    return {"outline": [(0, 0), (W, 0), (W, H), (0, H)], "holes": holes, "modules": modules,
            "nets": [n["name"] for n in a["nets"]], "thickness": float(b["size"][2] if len(b["size"]) > 2 else PCB_T),
            "unplaced": unplaced}


def write(path, outline, holes, modules, nets, thickness: float = 1.6) -> str:
    text = kicad_pcb(outline, holes, modules, nets, thickness)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text)
    return text


def parse(text: str):
    """Minimal s-expression reader: nested lists of atoms (strings)."""
    stack, i = [[]], 0
    while i < len(text):
        c = text[i]
        if c == '"':
            j, buf = i + 1, []
            while text[j] != '"':
                if text[j] == "\\":
                    j += 1
                buf.append(text[j])
                j += 1
            stack[-1].append("".join(buf))
            i = j + 1
            continue
        if c == "(":
            stack.append([])
        elif c == ")":
            if len(stack) < 2:
                raise ValueError("unbalanced ')'")
            node = stack.pop()
            stack[-1].append(node)
        elif not c.isspace():
            j = i
            while j < len(text) and not text[j].isspace() and text[j] not in '()"':
                j += 1
            stack[-1].append(text[i:j])
            i = j
            continue
        i += 1
    if len(stack) != 1:
        raise ValueError("unbalanced '('")
    return stack[0]
