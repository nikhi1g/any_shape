"""Promote a hand-built shape to code: the equivalent `@part` function, in plain build123d."""
from __future__ import annotations

import re
from pathlib import Path

from .ops import n, namespace, run, shape_var, tup


def _params(done: list) -> tuple[list, list]:
    """Box and cylinder sizes as `P` parameters; a z position equal to an earlier height references it,
    so whatever sits on a box (a wedge, a boss, a hole in its top) follows when the height morphs."""
    prims = [o for o, _l in done if o["op"] in ("box", "cylinder")]
    params, heights, out, taken = [], [], [], set()
    for i, (o, lines) in enumerate(done):
        pos = o.get("pos") or [0, 0, 0]
        ref = next((nm for nm, v in heights if any(pos) and pos[2] == v), None)
        if ref:
            lines = [ln.replace(f"Pos{tup(pos)}", f"Pos({n(pos[0])}, {n(pos[1])}, {ref})", 1) for ln in lines]
        if o in prims:
            pre = ""
            if len(prims) > 1:  # an id is any text ("base-plate", "boss 1", a repeat): a name is a Python identifier, once
                pre = re.sub(r"\W", "_", str(o.get("id") or f"op{i}"), flags=re.ASCII) + "_"
                if not pre[:1].isalpha():
                    pre = "op_" + pre
                while pre in taken:
                    pre = f"{pre}{i}_"
                taken.add(pre)
            if o["op"] == "box":
                dims = list(zip(("width", "depth", "height"), o["size"]))
                old, new = f"Box{tup(o['size'])[:-1]}, ", "Box(" + ", ".join(pre + k for k, _v in dims) + ", "
            else:
                dims = [("diameter", o["d"]), ("height", o["h"])]
                old = f"Cylinder({n(o['d'] / 2)}, {n(o['h'])}, "
                new = f"Cylinder({pre}diameter / 2, {pre}height, "
            lines = [ln.replace(old, new, 1) for ln in lines]
            for k, v in dims:
                params.append(f"{pre}{k}=P({n(v)}, {n(v / 4)}, {n(v * 4)}, 'mm')")
            heights.append((pre + "height", dims[-1][1]))
        out.append((o, lines))
    return params, out


def _inside(done: list, base_dir: str | Path, pad: str = "") -> list[str]:
    """A function for each shape the ops in `done` use, which their lines call by name."""
    out = []
    for o, _lines in done:
        if o["op"] == "shape":
            inner = run(o["_ops"], base_dir, [])[1]
            out += [f"{pad}def {shape_var(o)}():  # the hand-built shape {o['use']}"]
            out += _inside(inner, base_dir, pad + "    ")
            out += [f"{pad}    {ln}" for _o, lines in inner for ln in lines] + [f"{pad}    return body", ""]
    return out


def code(name: str, spec: dict, base_dir: str | Path = ".") -> str:
    """Python source of `@part def NAME(): ...` that builds what `spec["ops"]` builds.

    The lines are the interpreter's own, so the two agree by construction; ops that fail are left
    out with a comment naming the failure.
    """
    findings: list = []
    _body, done = run(spec.get("ops", []), base_dir, findings)
    params, done = _params(done)
    meta = [f"{k}={spec[k]!r}" for k in ("material", "process", "color") if spec.get(k)]
    fn = name.replace("-", "_")
    if not fn.isidentifier():
        fn = "shape_" + fn
    sig = f"def {fn}("
    for i, p in enumerate(params):  # one line while it fits, then aligned under the parenthesis
        if i and len(sig.rsplit("\n", 1)[-1]) + len(p) > 100:
            sig = sig.rstrip() + "\n" + " " * (len(fn) + 5)
        sig += p + (", " if i < len(params) - 1 else "")
    out = ["from anyshape import P, part" if params else "from anyshape import part", "", "",
           f"@part({', '.join(meta)})" if meta else "@part",
           sig + "):",
           f'    "Promoted from the hand-built shape {name}."',
           "    from build123d import NAMES",
           "    BASE = (Align.CENTER, Align.CENTER, Align.MIN)  # centred in X and Y, sitting on Z = 0",
           "    TOP = (Align.CENTER, Align.CENTER, Align.MAX)",
           "    body = None"]
    inside = _inside(done, base_dir)
    if not any("TOP" in ln for ln in [*inside, *(ln for _o, lines in done for ln in lines)]):
        out.remove("    TOP = (Align.CENTER, Align.CENTER, Align.MAX)")
    if not any("BASE" in ln for ln in [*inside, *(ln for _o, lines in done for ln in lines)]):
        out.remove("    BASE = (Align.CENTER, Align.CENTER, Align.MIN)  # centred in X and Y, sitting on Z = 0")
    if done:  # the first op that worked makes the body
        out.remove("    body = None")
    out += ["    " + ln if ln else "" for ln in inside]
    for o, lines in done:
        what = f"{o['size']} {o['kind']}, through" if o["op"] == "hole" and o.get("depth") is None else ""
        out.append(f"    # {o.get('id', '')} {o['op']}{' ' + what if what else ''}")
        out += ["    " + ln for ln in lines]
    for f in findings:
        said = "left out" if f.severity == "error" else f.severity
        out.append(f"    # {said}: {f.msg.splitlines()[0][:120]}")
    ports = spec.get("ports") or {}
    if ports:
        items = []
        for k, p in ports.items():
            loc = f"Pos{tup(p.get('pos', [0, 0, 0]))}"
            if any(p.get("rot", [0])):
                loc += f" * Rot{tup(p['rot'])}"
            items.append(f"{k!r}: {loc}")
        out.append("    return body, {" + ", ".join(items) + "}")
    else:
        out.append("    return body")
    code_lines = [ln for ln in out[5:] if not ln.lstrip().startswith(("#", '"'))]
    used = {w for ln in code_lines for w in re.findall(r"(?<![\w.])[A-Za-z_]\w*", ln)}
    names = sorted(used & {k for k in namespace() if k not in ("BASE", "TOP")})
    imp, row = [], "    from build123d import ("
    for k in names:
        if len(row) + len(k) > 96:
            imp.append(row.rstrip())
            row = "        "
        row += k + ", "
    imp.append(row.rstrip(", ") + ")")
    if not names:  # nothing was built: nothing to import
        imp = []
    i = out.index("    from build123d import NAMES")
    out[i:i + 1] = imp
    return "\n".join(out) + "\n"

