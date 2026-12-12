"""Ops: the vocabulary of hand-built shapes, and the interpreter that builds them.

Each op becomes a few lines of plain build123d code acting on one variable, `body`; `build` runs
those lines one op at a time, and `anyshape.direct.code` prints the same lines as a `@part`
function. The interpreter and the promoted code are one text, so they cannot drift apart.

Every value is checked against VOCABULARY before it reaches the code, and only numbers, booleans
and `repr()` strings are ever written into it.

Rotation: `rot` [rx, ry, rz] in degrees is R = Rx * Ry * Rz (three.js Euler order "XYZ", which is
build123d's `Rot(rx, ry, rz)`, intrinsic XYZ). `rotation_matrix` is the same matrix in plain
Python, for the window and for the test that pins it.
"""
from __future__ import annotations

import copy
import math
import re
from collections import OrderedDict
from pathlib import Path
from typing import Any

from . import sketch_solve, standards

REQ = ...  # marks a required key
NUM_MAX = 1e6  # every number: mm, degrees, counts
COUNT_MAX = 1000  # copies of a pattern (count x count2), points of a polygon or path: past this one op takes minutes
TEXT_MAX = 200  # characters of text
PROFILE_MAX = 200  # closed shapes in one profile: which lies inside which is checked pair by pair
PLACE = {"pos": ("vec3", [0, 0, 0]), "rot": ("vec3", [0, 0, 0]), "hole": ("bool", False)}
SKETCH = {"plane": ("plane", "XY"), "offset": ("num", 0), "profile": ("profile", REQ), "hole": ("bool", False)}

# op -> (one line of help, {key: (type, default)})
VOCABULARY: dict[str, tuple[str, dict]] = {
    "box": ("box, centred on pos in X and Y, sitting on it", {"size": ("vec3+", REQ), **PLACE}),
    "cylinder": ("cylinder of diameter d, height h", {"d": ("num+", REQ), "h": ("num+", REQ), **PLACE}),
    "sphere": ("sphere of diameter d, centred on pos", {"d": ("num+", REQ), **PLACE}),
    "cone": ("cone from diameter d1 at the base to d2 at the top", {"d1": ("num0", REQ), "d2": ("num0", REQ), "h": ("num+", REQ), **PLACE}),
    "wedge": ("ramp: size x, y, z; tall at -X, sloping to +X", {"size": ("vec3+", REQ), **PLACE}),
    "prism": ("regular n-sided prism; d across the corners", {"n": ("int3", REQ), "d": ("num+", REQ), "h": ("num+", REQ), **PLACE}),
    "torus": ("ring of diameter d1, tube diameter d2, centred on pos", {"d1": ("num+", REQ), "d2": ("num+", REQ), **PLACE}),
    "text": ("text s, letters size high, h thick", {"s": ("str", REQ), "size": ("num+", REQ), "h": ("num+", REQ), **PLACE}),
    "extrude": ("profile pushed h along the plane normal", {
        **SKETCH, "h": ("num+", REQ), "both": ("bool", False), "taper": ("num", 0),
        "points": ("points", None), "lines": ("list", None), "constraints": ("words", None)}),
    "revolve": ("profile turned about the plane's x or y axis", {**SKETCH, "axis": ("axis", "y"), "angle": ("num+", 360)}),
    "fillet": ("round edges with radius r", {"r": ("num+", REQ), "edges": ("edges", "all")}),
    "chamfer": ("bevel edges by d (and d2 on the other face)", {"d": ("num+", REQ), "d2": ("num+", None), "edges": ("edges", "all")}),
    "shell": ("hollow to wall t, faces `open` removed", {"t": ("num+", REQ), "open": ("faces", "top")}),
    "stretch": ("the body so far made by x,y,z times its size about the shape's origin, then moved by pos", {
        "by": ("vec3+", REQ), "pos": ("vec3", [0, 0, 0])}),
    "mirror": ("mirror ops `of`, or add the body's image (fills holes); keep=false: image alone", {
        "plane": ("plane", "YZ"), "of": ("ids", []), "keep": ("bool", True)}),
    "pattern": ("repeat ops `of` or the body; count2 a grid", {
        "of": ("ids", []), "kind": (("linear", "polar"), "linear"), "count": ("int2", REQ),
        "step": ("vec3", [10, 0, 0]), "count2": ("int1", 1), "step2": ("vec3", [0, 10, 0]),
        "axis": ("vec3", [0, 0, 1]), "origin": ("vec3", [0, 0, 0]), "angle": ("num+", 360)}),
    "hole": ("drilled hole at pos along dir; size M3 or a diameter", {
        "size": ("size", REQ), "kind": (("clearance", "counterbore", "countersink", "tap", "insert"), "clearance"),
        "fit": (standards.FITS, "normal"), "depth": ("num+", None), "pos": ("vec3", [0, 0, 0]),
        "dir": ("vec3", [0, 0, -1])}),
    "import": ("STEP or STL file, relative to the project", {"file": ("file", REQ), **PLACE}),
    "shape": ("another hand shape, built whole, then joined or cut", {"use": ("str", REQ), **PLACE}),
    "sweep": ("profile carried along path, square to it at the start", {
        "path": ("points3", REQ), "smooth": ("bool", False), "profile": ("profile", REQ), "hole": ("bool", False)}),
    "loft": ("skin through sections [{offset, profile}] on one plane", {
        "plane": ("plane", "XY"), "sections": ("sections", REQ), "ruled": ("bool", False), "hole": ("bool", False)}),
    "draft": ("taper faces by angle about a neutral plane", {
        "angle": ("num", REQ), "faces": ("faces", "vertical"), "plane": ("plane", "XY"), "offset": ("num", 0)}),
    "rib": ("rib or gusset: closed outline points on plane, t thick", {
        "points": ("points", REQ), "t": ("num+", REQ), "plane": ("plane", "XZ"), "offset": ("num", 0)}),
    "sheet": ("flanges [{side length angle}], hems [{side width}]", {
        "profile": ("profile", REQ), "t": ("num+", REQ), "r": ("num+", None), "k": ("num0", 0.44),
        "flanges": ("flanges", []), "hems": ("hems", []), **PLACE}),
    "emboss": ("text s on a plane or picked face; hole engraves", {
        "s": ("str", REQ), "size": ("num+", REQ), "h": ("num+", REQ), "plane": ("plane", "XY"),
        "offset": ("num", 0), "hole": ("bool", False)}),
}
PROFILE = {  # 2D shapes of a sketch profile; x, y place them on the plane
    "rect": {"w": ("num+", REQ), "h": ("num+", REQ), "rot": ("num", 0)},
    "circle": {"d": ("num+", REQ)},
    "slot": {"w": ("num+", REQ), "h": ("num+", REQ), "rot": ("num", 0)},
    "polygon": {"points": ("points", REQ)},
}
SELECTORS = ("all", "vertical", "horizontal", "top", "bottom", "+x", "-x", "+y", "-y")
PLANES = ("XY", "XZ", "YZ")
AXIS_OF = {"YZ": 0, "XZ": 1, "XY": 2}  # the axis square to each
DRAWN = ("points", "lines", "constraints")  # an extrude's hand sketch, in place of its profile
TOOLS = {"box", "cylinder", "sphere", "cone", "wedge", "prism", "torus", "text", "extrude", "revolve", "hole",
         "import", "shape", "sweep", "loft", "rib", "emboss", "sheet"}


GOT_MAX = 200  # characters of a wrong value an error repeats


class OpError(ValueError):
    """A wrong op. `key` names the offending key, `expected` what it takes."""

    def __init__(self, key: str, expected: str, got: Any = None, op_id: str = ""):
        self.key, self.expected, self.op_id = key, expected, op_id
        said = "" if got is None else repr(got)
        self.got = f", got {said if len(said) <= GOT_MAX else said[:GOT_MAX] + ' ...'}" if said else ""
        super().__init__(key)

    def __str__(self) -> str:
        return f"{self.op_id + ' ' if self.op_id else ''}{self.key}: expected {self.expected}{self.got}"


# -- checking ---------------------------------------------------------------------------------
def _num(v: Any, key: str, what: str = "a number") -> float:
    if isinstance(v, bool):
        raise OpError(key, what, v)
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise OpError(key, what, v) from None
    if not math.isfinite(f):
        raise OpError(key, what, v)
    if abs(f) > NUM_MAX:  # a kilometre in mm: past it the scene's numbers overflow (com, bbox) and nothing is real
        raise OpError(key, f"{what}, within {NUM_MAX:g}", v)
    return int(f) if f == int(f) else f


def _vec(v: Any, key: str, n: int, positive: bool = False) -> list:
    given = v
    if isinstance(v, str):
        v = [x for x in v.replace(" ", ",").split(",") if x]
    what = f"{n} numbers{' > 0' if positive else ''} like {','.join(['10'] * n)}"
    if not isinstance(v, (list, tuple)) or len(v) != n:
        raise OpError(key, what, given)
    out = [_num(x, key, what) for x in v]
    if positive and min(out) <= 0:
        raise OpError(key, what, v)
    return out


def _value(t: Any, v: Any, key: str) -> Any:
    if isinstance(t, tuple):
        if v not in t:
            raise OpError(key, f"one of {', '.join(t)}", v)
        return v
    if t in ("num", "num+", "num0"):
        f = _num(v, key)
        if t == "num+" and f <= 0:
            raise OpError(key, "a number > 0", v)
        if t == "num0" and f < 0:
            raise OpError(key, "a number >= 0", v)
        return f
    if t in ("int1", "int2", "int3"):
        lo, hi = int(t[-1]), (360 if t == "int3" else COUNT_MAX)
        f = _num(v, key, f"a whole number from {lo} to {hi}")
        if f != int(f) or not lo <= f <= hi:
            raise OpError(key, f"a whole number from {lo} to {hi}", v)
        return int(f)
    if t in ("vec3", "vec3+"):
        return _vec(v, key, 3, t == "vec3+")
    if t == "bool":
        if isinstance(v, str) and v.lower() in ("true", "1", "yes", "false", "0", "no"):
            return v.lower() in ("true", "1", "yes")
        if not isinstance(v, bool):
            raise OpError(key, "true or false", v)
        return v
    if t in ("str", "file"):
        if not isinstance(v, str) or not v or len(v) > TEXT_MAX:
            raise OpError(key, f"text of 1 to {TEXT_MAX} characters" if t == "str" else "a .step, .stp or .stl path", v)
        if t == "file" and Path(v).suffix.lower() not in (".step", ".stp", ".stl"):
            raise OpError(key, "a .step, .stp or .stl path", v)
        if t == "file" and (Path(v).is_absolute() or ".." in Path(v).parts):
            raise OpError(key, "a path inside the project, relative to it (copy the file in first)", v)
        return v
    if t == "axis":
        if v in ("x", "y"):
            return v
        raise OpError(key, "x or y (the plane's own axis)", v)
    if t == "size":
        if isinstance(v, str) and v.upper() in standards.CLEARANCE:
            return v.upper()
        try:
            return _value("num+", v, key)
        except OpError:
            raise OpError(key, f"a diameter or one of {', '.join(standards.CLEARANCE)}", v) from None
    if t == "ids":
        if isinstance(v, str):
            v = [x for x in v.split(",") if x]
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise OpError(key, "op ids like a1,a2", v)
        return v
    if t == "plane":
        return _plane(v, key)
    if t == "profile":
        return _profile(v, key)
    if t in ("edges", "faces"):
        return _selector(v, key, t)
    if t == "points":
        if not isinstance(v, list) or not 3 <= len(v) <= COUNT_MAX:
            raise OpError(key, f"3 to {COUNT_MAX} [x, y] points", v if not isinstance(v, list) else f"{len(v)} points")
        return [_vec(p, key, 2) for p in v]
    if t in ("list", "words"):  # a sketch's lines and constraints: checked together with its points, in `_drawn`
        if not isinstance(v, list) and not (t == "words" and isinstance(v, str)):
            raise OpError(key, "a list like [[0, 1], [1, 2]]" if t == "list" else 'words like "horizontal 0, distance 0 40"', v)
        return v
    if t == "points3":
        if not isinstance(v, list) or not 2 <= len(v) <= COUNT_MAX:
            raise OpError(key, f"2 to {COUNT_MAX} [x, y, z] points", v if not isinstance(v, list) else f"{len(v)} points")
        return [_vec(p, key, 3) for p in v]
    if t == "flanges":
        if not isinstance(v, list) or not all(isinstance(x, dict) for x in v):
            raise OpError(key, '[{"side": "+y", "length": 20, "angle": 90}, ...]', v)
        out = [_fields({"side": (("+x", "-x", "+y", "-y"), REQ), "length": ("num+", REQ), "angle": ("num+", 90)},
                       x, f"{key}[{i}].") for i, x in enumerate(v)]
        if len({x["side"] for x in out}) < len(out):
            raise OpError(key, "one flange per side", [x["side"] for x in out])
        return out
    if t == "hems":
        if not isinstance(v, list) or not all(isinstance(x, dict) for x in v):
            raise OpError(key, '[{"side": "-x", "width": 6}, ...]; opening > 0 leaves a gap', v)
        out = [_fields({"side": (("+x", "-x", "+y", "-y"), REQ), "width": ("num+", REQ), "opening": ("num0", 0)},
                       x, f"{key}[{i}].") for i, x in enumerate(v)]
        if len({x["side"] for x in out}) < len(out):
            raise OpError(key, "one hem per side", [x["side"] for x in out])
        return out
    if t == "sections":
        if not isinstance(v, list) or not 2 <= len(v) <= 100 or not all(isinstance(x, dict) for x in v):
            raise OpError(key, '2 to 100 {"offset": z, "profile": [...]}', v)
        return [_fields({"offset": ("num", 0), "profile": ("profile", REQ)}, x, f"{key}[{i}].") for i, x in enumerate(v)]
    raise AssertionError(t)


def _plane(v: Any, key: str) -> Any:
    if isinstance(v, str) and v.upper() in PLANES:
        return v.upper()
    if isinstance(v, dict) and set(v) <= {"origin", "x", "normal"} and {"origin", "normal"} <= set(v):
        out = {"origin": _vec(v["origin"], key + ".origin", 3)}
        if "x" in v:
            out["x"] = _vec(v["x"], key + ".x", 3)
        out["normal"] = _vec(v["normal"], key + ".normal", 3)
        if not any(out["normal"]):
            raise OpError(key + ".normal", "a non-zero vector", v["normal"])
        return out
    raise OpError(key, 'XY, XZ, YZ or {"origin": [x,y,z], "x": [x,y,z], "normal": [x,y,z]} from a face', v)


def _profile(v: Any, key: str) -> list:
    if isinstance(v, dict):
        v = [v]
    if not isinstance(v, list) or not v or len(v) > PROFILE_MAX:
        raise OpError(key, f"a list of 1 to {PROFILE_MAX} closed shapes: {', '.join(PROFILE)}",
                      f"{len(v)} shapes" if isinstance(v, list) and v else v)
    out = []
    for i, s in enumerate(v):
        k = f"{key}[{i}]"
        if not isinstance(s, dict) or s.get("shape") not in PROFILE:
            raise OpError(k + ".shape", f"one of {', '.join(PROFILE)}", s.get("shape") if isinstance(s, dict) else s)
        out.append({"shape": s["shape"], **_fields(PROFILE[s["shape"]] | {"x": ("num", 0), "y": ("num", 0)},
                                                    {a: b for a, b in s.items() if a != "shape"}, k + ".")})
    return out


def _selector(v: Any, key: str, kind: str) -> Any:
    names = SELECTORS
    if isinstance(v, str) and v in names:
        return v
    if isinstance(v, dict) and len(v) == 1:
        if "near" in v:
            pts = v["near"]
            if isinstance(pts, list) and pts and not isinstance(pts[0], (list, tuple)):
                pts = [pts]
            if not isinstance(pts, list) or not pts:
                raise OpError(key + ".near", "a list of [x, y, z] points", pts)
            return {"near": [_vec(p, key + ".near", 3) for p in pts]}
        if "z" in v:
            return {"z": _vec(v["z"], key + ".z", 2)}
    raise OpError(key, f'one of {", ".join(names)}, {{"near": [[x, y, z]]}} or {{"z": [lo, hi]}}', v)


WORDS = {  # each value type in words, for an error about a missing key
    "num": "a number", "num+": "a number > 0", "num0": "a number >= 0", "int1": "a whole number >= 1",
    "int2": "a whole number >= 2", "int3": "a whole number >= 3", "vec3": "3 numbers like 0,0,10",
    "vec3+": "3 numbers > 0 like 40,20,5", "bool": "true or false", "str": "text", "file": "a .step, .stp or .stl path",
    "axis": "x or y", "size": "a diameter or a size such as M3", "ids": "op ids like a1,a2",
    "plane": "XY, XZ, YZ or a picked face's plane", "profile": 'closed shapes like [{"shape":"rect","w":40,"h":20}]',
    "edges": "an edge selector such as all", "faces": "a face selector such as top", "points": "3 or more [x, y] points",
    "points3": "2 or more [x, y, z] points", "flanges": '[{"side": "+y", "length": 20}]',
    "hems": '[{"side": "-x", "width": 6}]',
    "sections": '2 or more {"offset": z, "profile": [...]}',
}


def _fields(spec: dict, given: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in given.items():
        if k not in spec:
            raise OpError(prefix + k, f"one of the keys {', '.join(spec)}", None)
        out[k] = _value(spec[k][0], v, prefix + k)
    for k, (_t, d) in spec.items():
        if d is REQ and k not in out:
            raise OpError(prefix + k, f"{WORDS.get(_t, _t) if isinstance(_t, str) else ' or '.join(_t)}; it is required")
    return out


def _drawn(given: dict) -> dict:
    """An extrude drawn by hand: its points, lines and constraints stand in for the profile and are
    checked together (docs in `sketch_solve`)."""
    if "profile" in given:
        raise OpError("profile", "a profile or a sketch (points, lines, constraints), not both")
    if "points" not in given:
        raise OpError("points", "the sketch's [x, y] points; lines and constraints refer to them by index")
    out = _fields({k: v for k, v in VOCABULARY["extrude"][1].items() if k != "profile"}, given)
    try:
        _pts, lines, cons = sketch_solve.clean(out["points"], out.get("lines"), out.get("constraints"))
    except sketch_solve.SketchError as e:
        raise OpError(e.key, e.expected, e.got) from None
    if "lines" in out:
        out["lines"] = lines
    if "constraints" in out:  # kept as words: a third of the text of the objects, and what a person types
        out["constraints"] = [sketch_solve.words(c) for c in cons]
    return out


def sketch(o: dict) -> "sketch_solve.Solved":
    """The solved sketch of an extrude drawn by hand: its points where the constraints hold, the
    degrees of freedom left, and the constraints that conflict."""
    return sketch_solve.solve(o["points"], o.get("lines"), o.get("constraints"))


def check(op: dict) -> dict:
    """The op with every given value checked and coerced (defaults are not filled in)."""
    if not isinstance(op, dict):
        raise OpError("op", "an object", op)
    name = op.get("op")
    if name not in VOCABULARY:
        raise OpError("op", f"one of {', '.join(VOCABULARY)}", name, op.get("id", ""))
    rest = {k: v for k, v in op.items() if k not in ("id", "op")}
    try:
        drawn = name == "extrude" and any(k in rest for k in DRAWN)
        out = _drawn(rest) if drawn else _fields(VOCABULARY[name][1], rest)
        if out.get("count", 1) * out.get("count2", 1) > COUNT_MAX:
            raise OpError("count2", f"count x count2 up to {COUNT_MAX}", out["count"] * out["count2"])
    except OpError as e:
        e.op_id = op.get("id", "")
        raise
    return {**({"id": op["id"]} if "id" in op else {}), "op": name, **out}


def full(op: dict) -> dict:
    """The checked op with defaults filled in."""
    inner = {}
    if isinstance(op, dict) and "_ops" in op:  # what `whole` put there, not a key a person gives
        inner, op = {"_ops": op["_ops"]}, {k: v for k, v in op.items() if k != "_ops"}
    op = check(op)
    spec = VOCABULARY[op["op"]][1]
    return {**{k: (list(d) if isinstance(d, list) else d) for k, (_t, d) in spec.items() if d is not REQ}, **op, **inner}


WHOLE_MAX = 5000  # ops of one shape with those of every shape inside it: past this a build takes hours


def whole(shapes: dict, ops: Any, above: tuple = (), left: list | None = None) -> Any:
    """`ops` with the ops of each shape they use carried in it (`_ops`), all the way down, so a build
    and its cache key depend on nothing else. A `shape` op that names no shape, one that holds this
    one, or more than fits stays bare and fails to build by name."""
    if not isinstance(ops, list) or not any(isinstance(o, dict) and o.get("op") == "shape" for o in ops):
        return ops
    left = [WHOLE_MAX] if left is None else left
    out = []
    for o in ops:
        use = o.get("use") if isinstance(o, dict) and o.get("op") == "shape" else None
        spec = shapes.get(use) if isinstance(use, str) and use not in above else None
        inner = spec.get("ops") if isinstance(spec, dict) else None
        if isinstance(inner, list) and left[0] >= len(inner):
            left[0] -= len(inner)
            o = {**o, "_ops": whole(shapes, inner, (*above, use), left)}
        out.append(o)
    return out


def drilled(ops: Any) -> list[dict]:
    """The `hole` ops of `ops` (as `whole` gives them) and of every solid inside, each with its `pos`
    and `dir` in the frame of the outer shape: what a drawing calls out. A stretch leaves no round hole before it;
    a whole body turned into its image takes its holes along."""
    out = []
    for raw in ops if isinstance(ops, list) else []:
        if isinstance(raw, dict) and raw.get("op") == "stretch":
            out = []
        if isinstance(raw, dict) and raw.get("op") == "mirror" and raw.get("keep") is False and raw.get("plane", "YZ") in PLANES:
            i = AXIS_OF[raw.get("plane", "YZ")]
            out = [{**h, **{k: [-x if j == i else x for j, x in enumerate(h[k])] for k in ("pos", "dir")}} for h in out]
        if not isinstance(raw, dict) or raw.get("op") not in ("hole", "shape"):
            continue
        try:
            o = full(raw)
        except OpError:
            continue
        if o["op"] == "hole":
            out.append(o)
        elif not o["hole"]:
            R = rotation_matrix(o["rot"])
            turn = lambda v, R=R: [round(sum(a * b for a, b in zip(r, v)), 9) + 0.0 for r in R]  # noqa: E731
            out += [{**h, "pos": [a + b for a, b in zip(turn(h["pos"]), o["pos"])], "dir": turn(h["dir"])}
                    for h in drilled(o.get("_ops"))]
    return out


def imported(ops: Any) -> list[str]:
    """The files `ops` import, those of the shapes inside them too."""
    out = []
    for o in ops if isinstance(ops, list) else []:
        if isinstance(o, dict) and o.get("op") == "import" and o.get("file"):
            out.append(str(o["file"]))
        elif isinstance(o, dict) and "_ops" in o:
            out += imported(o["_ops"])
    return out


# -- the code each op becomes -----------------------------------------------------------------
def n(x: float) -> str:
    """A number as code: 12, 12.5, 0.1."""
    if isinstance(x, int) or float(x).is_integer():
        return str(int(x))
    return f"{x:.6g}"


def tup(v) -> str:
    return "(" + ", ".join(n(x) for x in v) + ")"


def rotation_matrix(rot) -> list[list[float]]:
    """R = Rx * Ry * Rz for rot = [rx, ry, rz] degrees (three.js Euler "XYZ")."""
    a, b, c = (math.radians(x) for x in rot)
    ca, sa, cb, sb, cc, sc = math.cos(a), math.sin(a), math.cos(b), math.sin(b), math.cos(c), math.sin(c)
    return [[cb * cc, -cb * sc, sb],
            [ca * sc + sa * sb * cc, ca * cc - sa * sb * sc, -sa * cb],
            [sa * sc - ca * sb * cc, sa * cc + ca * sb * sc, ca * cb]]


def _placed(o: dict, expr: str) -> str:
    pre = ""
    if any(o.get("pos", [0])):
        pre += f"Pos{tup(o['pos'])} * "
    if any(o.get("rot", [0])):
        pre += f"Rot{tup(o['rot'])} * "
    return pre + expr if pre else expr


def plane_expr(p: Any, offset: float = 0) -> str:
    if isinstance(p, str):
        s = f"Plane.{p}"
    else:
        x = f", x_dir={tup(p['x'])}" if "x" in p else ""
        s = f"Plane(origin={tup(p['origin'])}{x}, z_dir={tup(p['normal'])})"
    return s + (f".offset({n(offset)})" if offset else "")


def _shape2d(s: dict, cutter: bool = False) -> str:
    k = s["shape"]
    rot = f", rotation={n(s['rot'])}" if s.get("rot") else ""
    if k == "rect":
        e = f"Rectangle({n(s['w'])}, {n(s['h'])}{rot})"
    elif k == "circle":
        e = f"Circle({n(s['d'] / 2)})"
    elif k == "slot":
        e = f"SlotOverall({n(s['w'])}, {n(s['h'])}{rot})"
    else:
        e = "Polygon(" + ", ".join(tup(p) for p in s["points"]) + ", align=None)"
    x, y = s.get("x", 0), s.get("y", 0)
    if cutter:  # builder mode, for a sheet: the shape cuts what is there
        e = e[:-1] + ", mode=Mode.SUBTRACT)"
        return f"with Locations(({n(x)}, {n(y)})): {e}" if (x or y) else e
    return f"Pos({n(x)}, {n(y)}) * {e}" if (x or y) else e


def _depths(profile: list, exprs: list, ns: dict) -> list[int]:
    """How many other shapes of the profile each one lies inside."""
    if len(exprs) == 1:
        return [0]
    faces = [eval(e, ns) for e in exprs]  # noqa: S307 - our own checked expression
    areas = [f.area for f in faces]
    boxes = [f.bounding_box() for f in faces]

    def holds(j: int, i: int) -> bool:  # shape j holds shape i: its box first, the boolean only then
        a, b = boxes[j], boxes[i]
        if not (a.min.X <= b.min.X + 1e-6 and a.min.Y <= b.min.Y + 1e-6 and a.max.X >= b.max.X - 1e-6
                and a.max.Y >= b.max.Y - 1e-6):
            return False
        return (faces[j] & faces[i]).area >= areas[i] * (1 - 1e-6)
    return [sum(1 for j in range(len(faces)) if i != j and areas[j] > areas[i] and holds(j, i))
            for i in range(len(faces))]


def profile_expr(profile: list, ns: dict) -> str:
    """The profile as one sketch expression. A shape inside another is cut from it; a shape inside
    that hole is material again (depth parity), so the order is by depth."""
    return _nested([_shape2d(s) for s in profile], ns)


def _nested(exprs: list, ns: dict) -> str:
    if len(exprs) == 1:
        return exprs[0]
    depth = _depths(exprs, exprs, ns)
    order = sorted(range(len(exprs)), key=lambda i: (depth[i], i))
    out = exprs[order[0]]
    for i in order[1:]:
        out += (" - " if depth[i] % 2 else " + ") + exprs[i]
    return out


def _exact(x: float) -> str:
    """A solved coordinate as code, to a nanometre: `n` keeps six digits, too few for a corner that
    must close."""
    r = round(x, 9) + 0.0
    return str(int(r)) if r == int(r) else repr(r)


def _drawn_exprs(o: dict, st: dict) -> list[str]:
    """The outlines of an extrude's hand sketch, solved, as polygons. Constraints that conflict fail
    the op by name; the degrees of freedom left go to `st` for a note."""
    try:
        s = sketch(o)
        if s.conflicts:
            cons = sketch_solve.clean(o["points"], o.get("lines"), o.get("constraints"))[2]
            more = f" and {len(s.conflicts) - 8} more" if len(s.conflicts) > 8 else ""
            raise OpError("constraints", "constraints that can all hold; solved from where it was drawn these cannot: " +
                          ", ".join(f"[{i}] {sketch_solve.words(cons[i])}" for i in s.conflicts[:8]) + more,
                          None, o.get("id", ""))
        hit = sketch_solve.crossing(s.points, o.get("lines"))
        if hit:  # the kernel would only say the solid is not valid
            raise OpError("lines", f"an outline that does not cross itself; lines {hit[0]} and {hit[1]} cross at "
                          f"{n(round(hit[2][0], 3))},{n(round(hit[2][1], 3))}" + (" once solved" if o.get("constraints") else ""),
                          None, o.get("id", ""))
        loops = sketch_solve.loops(s.points, o.get("lines"))
    except sketch_solve.SketchError as e:
        raise OpError(e.key, e.expected, e.got, o.get("id", "")) from None
    if o.get("constraints"):
        st["sketch"] = s
    return ["Polygon(" + ", ".join(f"({_exact(x)}, {_exact(y)})" for x, y in loop) + ", align=None)" for loop in loops]


def tool_expr(o: dict, st: dict) -> str:
    """The solid an adding or cutting op makes, as an expression."""
    k = o["op"]
    if k == "box":
        return _placed(o, f"Box{tup(o['size'])[:-1]}, align=BASE)")
    if k == "cylinder":
        return _placed(o, f"Cylinder({n(o['d'] / 2)}, {n(o['h'])}, align=BASE)")
    if k == "sphere":
        return _placed(o, f"Sphere({n(o['d'] / 2)})")
    if k == "cone":
        return _placed(o, f"Cone({n(o['d1'] / 2)}, {n(o['d2'] / 2)}, {n(o['h'])}, align=BASE)")
    if k == "wedge":
        x, y, z = o["size"]
        tri = f"Polygon({tup((-x / 2, 0))}, {tup((x / 2, 0))}, {tup((-x / 2, z))}, align=None)"
        return _placed(o, f"extrude(Plane.XZ * {tri}, {n(y / 2)}, both=True)")
    if k == "prism":
        return _placed(o, f"extrude(RegularPolygon({n(o['d'] / 2)}, {o['n']}), {n(o['h'])})")
    if k == "torus":
        return _placed(o, f"Torus({n(o['d1'] / 2)}, {n(o['d2'] / 2)})")
    if k == "text":
        return _placed(o, f"extrude(Text({o['s']!r}, {n(o['size'])}), {n(o['h'])})")
    if k == "import":
        base = Path(st["base_dir"]).resolve()
        path = (base / o["file"]).resolve()
        # ponytail: the promoted code names the file by its absolute path; moving the project
        # breaks it. Upgrade: core gives designs a project-relative path helper.
        if not path.is_relative_to(base):  # a link inside the project that leads out of it
            raise OpError("file", "a file inside the project (this one is a link that leads out of it)",
                          o["file"], o.get("id", ""))
        size = path.stat().st_size if path.is_file() else 0
        if size > IMPORT_MAX_BYTES:
            raise OpError("file", f"a file under {IMPORT_MAX_BYTES >> 20} MB; this one is {size >> 20} MB",
                          o["file"], o.get("id", ""))
        if path.suffix.lower() == ".stl":
            tris = _stl_triangles(path)
            if tris > STL_MAX:
                raise OpError("file", f"an STL under {STL_MAX} triangles; this one has about {tris}. Import "
                              "STEP, or reduce the mesh", o["file"], o.get("id", ""))
            e = f"Compound(Mesher().read({str(path)!r}))"  # sewn into valid solids
        else:
            e = f"import_step({str(path)!r})"
        return _placed(o, e)
    if k == "shape":
        if o.get("_ops") is None:
            raise OpError("use", "another hand shape of the project that does not hold this one", o["use"], o.get("id", ""))
        inner: list = []
        body = run(o["_ops"], st["base_dir"], inner)[0]  # whole before it joins or cuts, and kept like any shape
        if body is None:
            why = next((f" ({f.msg})" for f in inner if f.severity == "error"), "")
            raise OpError("use", f"a shape with a body; {o['use']} has none{why}", None, o.get("id", ""))
        st["inner"] = [f for f in inner if f.severity == "error" or not o["hole"]]  # a thin wall of a hole is no wall
        var = shape_var(o)
        _hold(st, var, body)
        return _placed(o, f"{var}()")
    if k in ("extrude", "revolve"):
        flat = _nested(_drawn_exprs(o, st), st["ns"]) if o.get("points") else profile_expr(o["profile"], st["ns"])
        face = f"{plane_expr(o['plane'], o['offset'])} * ({flat})"
        if k == "extrude":
            extra = (", both=True" if o["both"] else "") + (f", taper={n(o['taper'])}" if o["taper"] else "")
            return f"extrude({face}, {n(o['h'])}{extra})"
        pl = eval(plane_expr(o["plane"], o["offset"]), st["ns"])  # noqa: S307
        d = pl.y_dir if o["axis"] == "y" else pl.x_dir
        return f"revolve({face}, Axis({tup(pl.origin)}, {tup(d)}), {n(o['angle'])})"
    if k == "hole":
        return _hole_expr(o, st)
    if k == "sweep":
        pts = ", ".join(tup(p) for p in o["path"])
        path = f"Spline({pts})" if o["smooth"] and len(o["path"]) > 2 else f"Polyline({pts})"
        t0 = eval(path, st["ns"]).tangent_at(0)  # noqa: S307
        start = f"Plane(origin={tup(o['path'][0])}, z_dir={tup(round(c, 6) for c in t0)})"
        return (f"sweep({start} * ({profile_expr(o['profile'], st['ns'])}), path={path}, "
                "transition=Transition.ROUND)")
    if k == "loft":
        secs = ", ".join(f"{plane_expr(o['plane'], x.get('offset', 0))} * ({profile_expr(x['profile'], st['ns'])})"
                         for x in o["sections"])
        return f"loft([{secs}]{', ruled=True' if o['ruled'] else ''})"
    if k == "rib":
        poly = "Polygon(" + ", ".join(tup(p) for p in o["points"]) + ", align=None)"
        return f"extrude({plane_expr(o['plane'], o['offset'])} * {poly}, {n(o['t'] / 2)}, both=True)"
    if k == "sheet":
        # K-factor default 0.44: the middle of the 0.32 to 0.48 a bending service publishes for
        # aluminium, steel and stainless (docs/research/sheet_metal.md; estimate).
        var = "sheet_" + (re.sub(r"\W", "", str(o.get("id", ""))) or str(len(st["tools"]) + 1))
        r = o["r"] if o["r"] is not None else o["t"]
        depth = _depths(o["profile"], [_shape2d(x) for x in o["profile"]], st["ns"])
        outer = [x for x, d in zip(o["profile"], depth) if d == 0]
        holes = [x for x, d in zip(o["profile"], depth) if d % 2]  # a sheet has no islands in holes
        pre = [f"with BuildPart() as {var}:",
               f"    with BuildSheet(thickness={n(o['t'])}, bend_radius={n(r)}, k_factor={n(o['k'])}) as s:",
               "        with BuildSketch():",
               f"            insert({profile_expr(outer, st['ns'])})"]
        for fl in o["flanges"]:
            axis, end = ("Axis.X" if fl["side"][1] == "x" else "Axis.Y"), ("-1" if fl["side"][0] == "+" else "0")
            ang = f", angle={n(fl['angle'])}" if fl.get("angle", 90) != 90 else ""
            pre.append(f"        flange(s.edges().filter_by_position(Axis.Z, -0.001, 0.001).sort_by({axis})[{end}], "
                       f"length={n(fl['length'])}{ang})")
        taken = {fl["side"] for fl in o["flanges"]} & {h["side"] for h in o["hems"]}
        if taken:
            raise OpError("hems", "sides without a flange", sorted(taken), o.get("id", ""))
        for hm in o["hems"]:  # a free edge folded back flat on itself (or with a gap: open)
            axis, end = ("Axis.X" if hm["side"][1] == "x" else "Axis.Y"), ("-1" if hm["side"][0] == "+" else "0")
            kind = f"HemType.OPEN, width={n(hm['width'])}, opening={n(hm['opening'])}" if hm.get("opening") else \
                f"HemType.FLAT, width={n(hm['width'])}"
            pre.append(f"        hem(s.edges().filter_by_position(Axis.Z, -0.001, 0.001).sort_by({axis})[{end}], {kind})")
        pre += ["        " + _shape2d(x, cutter=True) for x in holes]
        pre.append("    thicken()")
        st["pre"] = pre
        return _placed(o, f"{var}.part")
    if k == "emboss":
        h = -o["h"] if o["hole"] else o["h"]
        return f"extrude({plane_expr(o['plane'], o['offset'])} * Text({o['s']!r}, {n(o['size'])}), {n(h)})"
    raise AssertionError(k)


def shape_var(o: dict) -> str:
    """The name of the function that makes the shape a `shape` op uses, in the code of its op."""
    return "shape_" + re.sub(r"\W", "_", f"{o.get('id', '')}_{o['use']}", flags=re.ASCII)


def _hold(st: dict, var: str, body: Any) -> None:
    """Let the op's code call `var()` for its own copy of `body`: a boolean may change its inputs."""
    st["subs"][var] = body
    st["ns"][var] = lambda: copy.deepcopy(body)


# ponytail: an STL becomes one B-rep face per triangle; measured here 32 000 triangles took 5 s
# to read and 4.5 s per boolean. Past STL_MAX the op fails with a finding. Upgrade: carry big
# meshes as a mesh-only body that is shown and measured but never cut.
STL_MAX = 20000
# ponytail: an import larger than this is refused before the kernel reads it (estimate: a STEP of
# this size takes minutes and gigabytes to read). Upgrade: read big files in a child process with a
# memory limit, so a bad file ends that process and not the application.
IMPORT_MAX_BYTES = 200 << 20


def _stl_triangles(path: Path) -> int:
    """Triangles in a binary STL from its header; an ASCII one estimated at 250 bytes a facet."""
    import struct
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            head = f.read(84)
    except OSError:
        return 0
    if len(head) == 84:
        n_bin = struct.unpack("<I", head[80:84])[0]
        if 84 + 50 * n_bin == size:
            return n_bin
    return size // 250


def _hole_size(o: dict) -> tuple:
    """(drill diameter, depth or None for through) of a hole op."""
    size, kind = o["size"], o["kind"]
    table = {"counterbore": standards.COUNTERBORE, "countersink": standards.COUNTERSINK,
             "insert": standards.INSERT}.get(kind, standards.CLEARANCE)
    plain = not isinstance(size, str) and kind == "clearance"  # a bare diameter
    if not plain and (not isinstance(size, str) or size not in table):
        raise OpError("size", f"one of {', '.join(table)} for a {kind} hole", size, o.get("id", ""))
    depth = o["depth"]
    if plain:
        d = size
    elif kind == "insert":
        d, blind = standards.insert(size)
        depth = depth or blind
    else:
        d = standards.tap_drill(size) if kind == "tap" else standards.clearance(size, o["fit"])
        if kind == "tap" and depth:  # `depth` is the thread; the drill runs on past it so a tap can cut it all
            depth = standards.tap_drill_depth(size, depth)
    return d, depth


def _hole_expr(o: dict, st: dict) -> str:
    kind = o["kind"]
    d, depth = _hole_size(o)
    dx, dy, dz = o["dir"]
    if not (dx or dy or dz):
        raise OpError("dir", "a non-zero direction", o["dir"], o.get("id", ""))
    body = st["ns"].get("body")
    through = depth is None
    if kind == "tap" and o["depth"] and body is not None and depth > o["depth"]:
        V = st["ns"]["Vector"]  # the run-out past the thread only where there is material for it
        if not body.is_inside(V(*o["pos"]) + V(dx, dy, dz).normalized() * (depth - 0.05)):
            depth = o["depth"]
            st["tap_short"] = o  # said once the op is built: the thread is drawn deeper than a tap cuts it
    if through:  # the whole line through pos, both ways: longer than anything the body holds
        bb = body.bounding_box() if body is not None else None
        depth = math.ceil(bb.diagonal + (bb.center() - st["ns"]["Vector"](*o["pos"])).length) + 1 if bb else 100
        parts = [f"Cylinder({n(d / 2)}, {n(2 * depth)})"]
    else:
        parts = [f"Pos(0, 0, 1) * Cylinder({n(d / 2)}, {n(depth + 1)}, align=TOP)"]
    if body is not None and (not through or kind in ("counterbore", "countersink")):
        # a blind hole or a head seat starts on the surface and goes into the material
        V = st["ns"]["Vector"]
        p, u = V(*o["pos"]), V(dx, dy, dz).normalized()
        if not body.is_inside(p + u * 0.05):
            if body.is_inside(p - u * 0.05):
                back = [n(round(-c, 6) + 0.0) for c in (dx, dy, dz)]
                raise OpError("dir", f"a direction into the body at pos; this one points out, try dir={','.join(back)}",
                              o["dir"], o.get("id", ""))
            raise OpError("pos", "a point on the body's surface where the hole starts", o["pos"], o.get("id", ""))
    if kind == "counterbore":
        cd, ch = standards.counterbore(o["size"])
        parts.append(f"Pos(0, 0, 1) * Cylinder({n(cd / 2)}, {n(ch + 1)}, align=TOP)")
    elif kind == "countersink":
        dk = standards.countersink(o["size"])
        parts.append(f"Cone({n(d / 2)}, {n(dk / 2)}, {n((dk - d) / 2)}, align=TOP)")
        parts.append(f"Pos(0, 0, 1) * Cylinder({n(dk / 2)}, 1, align=TOP)")
    tool = parts[0] if len(parts) == 1 else "(" + " + ".join(parts) + ")"
    if (dx, dy) == (0, 0) and dz < 0:
        return f"Pos{tup(o['pos'])} * {tool}"
    return f"Plane(origin={tup(o['pos'])}, z_dir={tup((-dx, -dy, -dz))}).location * {tool}"


SITTING = ("box", "cylinder", "cone", "wedge", "prism", "text")  # stand on pos, along their own +Z


def into_plane(o: dict) -> str | None:
    """The plane a cutter stands on (a primitive's base, an extrude's sketch plane), as code; None
    for cutters that do not stand on one. Mirrored about it, a cutter that was dropped on a face from
    outside goes into that face: the cut a person means when they mark it a hole."""
    if o["op"] in SITTING:
        if not any(o["rot"]):
            return f"Plane.XY.offset({n(o['pos'][2])})" if o["pos"][2] else "Plane.XY"
        z = [round(r[2], 9) + 0.0 for r in rotation_matrix(o["rot"])]
        return f"Plane(origin={tup(o['pos'])}, z_dir={tup(z)})"
    if o["op"] == "extrude" and not o["both"]:
        return plane_expr(o["plane"], o["offset"])
    return None


def select_expr(sel: Any, kind: str) -> str:
    base = f"body.{kind}()"
    if sel == "all":
        return base
    if sel == "vertical":  # edges along Z; faces whose normal is not along Z
        return f"{base}.filter_by(Axis.Z)" if kind == "edges" else f"{base}.filter_by(Axis.Z, reverse=True)"
    if sel == "horizontal":
        return f"{base}.filter_by(Plane.XY)" if kind == "edges" else f"{base}.filter_by(Axis.Z)"
    if sel == "top":
        return f"{base}.group_by(Axis.Z)[-1]"
    if sel == "bottom":
        return f"{base}.group_by(Axis.Z)[0]"
    if isinstance(sel, str) and sel[1:] in ("x", "y"):  # the side facing +x, -x, +y or -y
        return f"{base}.group_by(Axis.{sel[1].upper()})[{'-1' if sel[0] == '+' else '0'}]"
    if "near" in sel:
        pts = ", ".join(tup(p) for p in sel["near"])
        return f"[{base}.sort_by_distance(p)[0] for p in [{pts}]]"
    lo, hi = sel["z"]
    return f"{base}.filter_by_position(Axis.Z, {n(lo)}, {n(hi)})"


def emit(o: dict, st: dict) -> list[str]:
    """The code lines of one full (checked, defaulted) op. `st` carries the namespace and the
    tools made so far, which `pattern` repeats."""
    k = o["op"]
    has = st["ns"].get("body") is not None
    if k in TOOLS:
        st["pre"] = []
        tool = tool_expr(o, st)
        pre = st.pop("pre")
        cut = o.get("hole", False) or k == "hole"
        if o.get("_into"):  # a cutter that sits on the body from outside, turned into the face
            tool = f"mirror({tool}, about={o['_into']})"
        st["tools"][o.get("id", "")] = [(tool, cut)]
        if not has:
            if cut:
                raise OpError("hole", "a body to cut; add material first", None, o.get("id", ""))
            return pre + [f"body = {tool}"]
        return pre + [f"body = body {'-' if cut else '+'} {tool}"]
    if not has:
        raise OpError("op", f"a body before {k}; add material first", None, o.get("id", ""))
    if k == "fillet":
        return [f"body = fillet({select_expr(o['edges'], 'edges')}, radius={n(o['r'])})"]
    if k == "chamfer":
        d2 = f", length2={n(o['d2'])}" if o["d2"] else ""
        return [f"body = chamfer({select_expr(o['edges'], 'edges')}, length={n(o['d'])}{d2})"]
    if k == "shell":
        return [f"body = offset(body, amount={n(-o['t'])}, openings={select_expr(o['open'], 'faces')})"]
    if k == "stretch":
        rows = [[n(o["by"][i]) if i == j else n(o["pos"][i]) if j == 3 else "0" for j in range(4)] for i in range(3)]
        return ["body = body.transform_geometry(Matrix([" + ", ".join(f"[{', '.join(r)}]" for r in rows) + "]))"]
    if k == "draft":
        return [f"body = draft({select_expr(o['faces'], 'faces')}, {plane_expr(o['plane'], o['offset'])}, {n(o['angle'])})"]
    if k == "mirror":
        about = plane_expr(o["plane"])
        if not o["keep"]:
            if o["of"]:
                raise OpError("keep", "true when `of` names the ops to repeat", False, o.get("id", ""))
            return [f"body = mirror(body, about={about})"]
        if not o["of"]:
            return [f"body = body + mirror(body, about={about})"]
        made = _instances(o, st)
        st["tools"][o.get("id", "")] = made + [(f"mirror({t}, about={about})", cut) for t, cut in made]
        return [f"body = body {'-' if cut else '+'} mirror({t}, about={about})" for t, cut in made]
    if k == "pattern":
        c, c2 = o["count"], o["count2"]
        if c * c2 > COUNT_MAX:
            raise OpError("count2", f"count x count2 up to {COUNT_MAX}", c * c2, o.get("id", ""))
        if o["kind"] == "linear":
            def move(i: Any, j: Any) -> str:  # i, j: the loop's names, or numbers for one copy
                if not isinstance(i, str):
                    return f"Pos{tup([a * i + b * j for a, b in zip(o['step'], o['step2'])])} * "
                terms = [[f"{n(s)} * i"] if s else [] for s in o["step"]]
                for t, s in zip(terms, o["step2"]):
                    if s and c2 > 1:
                        t.append(f"{n(s)} * j")
                return "Pos(" + ", ".join(" + ".join(t) or "0" for t in terms) + ") * "

            def post(i: Any) -> str:
                return ""
        else:
            if c2 > 1:
                raise OpError("count2", "1 for a polar pattern (a grid is linear)", c2, o.get("id", ""))
            span = o["angle"] if o["angle"] < 360 else 360
            step = span / (c - 1) if span < 360 else span / c

            def move(i: Any, j: Any) -> str:
                return ""

            def post(i: Any) -> str:
                ang = f"{n(step)} * i" if isinstance(i, str) else n(step * i)
                return f".rotate(Axis({tup(o['origin'])}, {tup(o['axis'])}), {ang})"
        if c2 > 1:
            head, pad = [f"for i in range({c}):", f"    for j in range({c2}):", "        if i or j:"], "            "
        else:
            head, pad = [f"for i in range(1, {c})" + ":"], "    "
        if not o["of"]:
            return ["copy = body", *head, f"{pad}body = body + {move('i', 'j')}copy{post('i')}"]
        made = _instances(o, st)
        st["tools"][o.get("id", "")] = made + [(f"{move(i, j)}({t}){post(i)}", cut) for i in range(c) for j in range(c2)
                                               if i or j for t, cut in made]
        return head + [f"{pad}body = body {'-' if cut else '+'} {move('i', 'j')}({t}){post('i')}" for t, cut in made]
    raise AssertionError(k)


def _instances(o: dict, st: dict) -> list:
    """The tools that ops `of` made, in order: what a pattern or mirror repeats."""
    out = []
    for ref in o["of"]:
        if ref not in st["tools"]:
            raise OpError("of", f"ids of earlier adding, cutting, pattern or mirror ops: {', '.join(st['tools']) or 'none yet'}",
                          ref, o.get("id", ""))
        out += st["tools"][ref]
    return out


# -- running ----------------------------------------------------------------------------------
_NS: dict | None = None


def namespace() -> dict:
    """build123d's names plus the two alignments the code uses. Loaded once per process."""
    global _NS
    if _NS is None:
        import build123d
        ns = {k: getattr(build123d, k) for k in dir(build123d) if not k.startswith("_")}
        ns["BASE"] = (build123d.Align.CENTER, build123d.Align.CENTER, build123d.Align.MIN)
        ns["TOP"] = (build123d.Align.CENTER, build123d.Align.CENTER, build123d.Align.MAX)
        _NS = ns
    return _NS


PREFIX_MAX = 48  # bodies kept after each op, so an edit near the end rebuilds only the end
PREFIX_FACES = 60000  # and at most this many B-rep faces over all of them: big imports evict fast
_PREFIX: "OrderedDict[str, tuple]" = OrderedDict()
_held = [0]  # faces held now


def clear_cache() -> None:
    """Drop every kept body (the daemon may call this to free memory)."""
    _PREFIX.clear()
    _held[0] = 0


def _chain(ops: list, base_dir: str) -> list[str]:
    """keys[k] names the state after the first k ops: their JSON, and each imported file's stamp."""
    import hashlib
    import json
    keys = [hashlib.sha256(f"direct-v1:{Path(base_dir).resolve()}".encode()).hexdigest()]
    for raw in ops:
        h = hashlib.sha256(keys[-1].encode())
        h.update(json.dumps(raw, sort_keys=True, default=str).encode())
        for file in imported([raw]):
            try:
                st = (Path(base_dir) / file).stat()
                h.update(f"{st.st_mtime_ns}:{st.st_size}".encode())
            except OSError:
                pass
        keys.append(h.hexdigest())
    return keys


def run(ops: list, base_dir: str | Path = ".", findings: list | None = None) -> tuple[Any, list]:
    """Build `ops`; return (body, [(op, lines) for each op that worked]).

    An op that fails is a Finding `direct.op` in `findings` and the body stays as it was before
    it. With `findings` None the first failure raises OpError instead.
    """
    from ..model import Finding
    if not isinstance(ops, list):  # a hand-edited project file: say so, never crash the build
        if findings is None:
            raise OpError("ops", "a list of ops", ops)
        findings.append(Finding("error", "direct.op", msg=f"ops: expected a list of ops, got {type(ops).__name__}",
                                hint="fix the shape in anyshape.json, or anyshape undo"))
        return None, []
    ns = dict(namespace())
    ns["body"] = None
    st = {"ns": ns, "tools": {}, "subs": {}, "base_dir": str(base_dir)}
    done: list = []
    notes: list = []
    checked = [0]
    keys = _chain(ops, str(base_dir)) if findings is not None else []
    start = 0
    for k in range(len(keys) - 1, 0, -1):
        hit = _PREFIX.get(keys[k])
        if hit:
            _PREFIX.move_to_end(keys[k])
            ns["body"], tools, done, notes = hit[0], dict(hit[1]), list(hit[2]), list(hit[3])
            st["tools"], start = tools, k
            for var, sub in hit[5].items():
                _hold(st, var, sub)
            break
    for i in range(start, len(ops)):
        raw = ops[i]
        oid = raw.get("id", f"#{i}") if isinstance(raw, dict) else f"#{i}"
        before = ns["body"]
        try:
            o = full(raw)
            applied = o
            lines = _apply(o, st, oid)
            if lines is None:  # a cutter that misses: one standing on the body from outside goes in
                plane = into_plane(o) if o.get("hole") else None
                if plane and _touches(ns["body"], st["tools"][o.get("id", "")][0][0], ns):
                    applied = {**o, "_into": plane}
                    lines = _apply(applied, st, oid)
                if lines is None:
                    raise ValueError("the cut misses the body; nothing was removed. Check pos" if o["op"] not in
                                     ("pattern", "mirror") else "its copies remove nothing: they miss the body or "
                                     "land on cuts already made")
            done.append((o, lines))
            for f in st.pop("inner", []):  # what the shape inside said of itself
                notes.append(copy.copy(f))
                notes[-1].msg = f"{oid} shape {o['use']}: {f.msg}"
            short = st.pop("tap_short", None)
            if findings is not None and short is not None:
                pitch = standards.PITCH.get(short["size"], 0)
                notes.append(Finding("warn", "direct.tap", msg=(
                    f"{oid} hole: no material to drill past its {n(short['depth'])} mm {short['size']} thread, so a tap "
                    f"cuts the last 1.5 to 3 pitches ({n(round(1.5 * pitch, 2))} to {n(round(3 * pitch, 2))} mm) short: "
                    "the lead of a bottoming or form C tap (DIN 2197 chamfer forms; datasheet)"),
                    hint=f"a thread about {n(round(3 * pitch, 1))} mm shorter, a thicker part, or a through tapped hole"))
            sk = st.pop("sketch", None)
            if findings is not None and sk is not None and sk.dof:
                who = "every point" if len(sk.free) == len(o["points"]) else \
                    f"point{'s' if len(sk.free) > 1 else ''} {' '.join(map(str, sk.free[:12]))}{' ...' if len(sk.free) > 12 else ''}"
                notes.append(Finding("info", "direct.sketch", msg=f"{oid} extrude: the sketch has {sk.dof} degree{'s' if sk.dof > 1 else ''} of "
                                     f"freedom left: {who} can still move, and stay{'s' if len(sk.free) == 1 else ''} near where drawn",
                                     value=sk.dof, hint=_sketch_hint(o, sk)))
            if findings is not None and o["op"] == "pattern" and o["of"]:
                tight = _tight_pattern(o, ops[:i])
                if tight is not None:
                    notes.append(Finding("warn", "direct.thin", msg=f"{oid} pattern: its copies are {n(round(tight, 2))} mm "
                                         f"apart, leaving walls under {n(THIN)} mm between the holes",
                                         hint="a longer step, or a smaller hole"))
            if findings is not None and (o["op"] == "hole" or (o["op"] == "cylinder" and o["hole"])) \
                    and checked[0] < THIN_MAX:
                checked[0] += 1
                if _thin(applied, st, before):
                    notes.append(Finding("warn", "direct.thin", msg=f"{oid} {o['op']}: leaves a wall under {n(THIN)} mm, "
                                         "or breaks out of a side", hint="move it, or change its size"))
        except Exception as e:  # noqa: BLE001 - every failure becomes a Finding
            ns["body"] = before
            st["tools"].pop(oid, None)
            st.pop("tap_short", None)
            st.pop("sketch", None)
            st.pop("inner", None)
            if findings is None:
                raise e if isinstance(e, OpError) else OpError("op", f"{oid} to build", str(e), oid) from e
            name = raw.get("op", "?") if isinstance(raw, dict) else "?"
            fits = _max_fillet(raw, ns, before) if name == "fillet" else None
            name += f" {raw.get('use')}" if name == "shape" else ""
            notes.append(Finding("error", "direct.op", msg=f"{oid} {name}: {_short(e)}" +
                                 (f"; under {fits:g} mm fits" if fits else ""),
                                 hint="edit or delete this op; the body before it is shown"))
        if keys:
            w = len(ns["body"].faces()) if ns["body"] is not None else 1
            old = _PREFIX.pop(keys[i + 1], None)
            _held[0] += w - (old[4] if old else 0)
            _PREFIX[keys[i + 1]] = (ns["body"], dict(st["tools"]), list(done), list(notes), w, dict(st["subs"]))
            while len(_PREFIX) > PREFIX_MAX or (_held[0] > PREFIX_FACES and len(_PREFIX) > 1):
                _held[0] -= _PREFIX.popitem(last=False)[1][4]
    if findings is not None:
        findings.extend(copy.copy(f) for f in notes)
    return ns["body"], done


def _touches(body: Any, tool: str, ns: dict) -> bool:
    """The cutter `tool` (code) touches the body without entering it: it stands on a face."""
    try:
        return body.distance_to(eval(tool, ns)) < 1e-4  # noqa: S307 - our own checked expression
    except Exception:  # noqa: BLE001 - the kernel cannot say: no guess
        return False


THIN = 0.5  # mm: a wall thinner than this beside a drilled cut is a warning (estimate: two 0.4 mm print lines)
THIN_MAX = 40  # cuts checked per build. ponytail: two booleans each; past this many the rest go unchecked.
#                Upgrade: one distance query from all hole axes to the outer faces.


def _sketch_hint(o, sk) -> str:
    """A constraint the sketch lacks: fixed 0 until some point is fixed, then a distance on a line
    through the first free point (not fixed 0 again, which it already has)."""
    cons = o.get("constraints") or []
    said = cons.split(",") if isinstance(cons, str) else [c if isinstance(c, str) else sketch_solve.words(c) for c in cons]
    if not any(w.split()[:1] == ["fixed"] for w in said):
        return "more constraints, such as fixed 0"
    n = len(o["points"])
    lines = o.get("lines") or [[i, (i + 1) % n] for i in range(n)]
    p = sk.free[0] if sk.free else 0
    li = next((i for i, ln in enumerate(lines) if p in ln), 0)
    return f"more constraints, such as distance {li} MM on line {li}, which ends at point {p}"


def _tight_pattern(o: dict, earlier: list) -> float | None:
    """The spacing of a pattern's copies of a drilled hole when it leaves less than THIN between
    neighbours; None when it does not. Pure arithmetic on the ops: linear steps, or the chord
    between polar copies."""
    worst = None
    for raw in earlier:
        if not isinstance(raw, dict) or raw.get("id") not in o["of"]:
            continue
        try:
            h = full(raw)
            if h["op"] == "hole":
                d = _hole_size(h)[0]
            elif h["op"] == "cylinder" and h["hole"]:
                d = h["d"]
            else:
                continue
        except (OpError, KeyError, TypeError, ValueError):
            continue
        if o["kind"] == "linear":
            gaps = [math.dist(o["step"], (0, 0, 0))] + ([math.dist(o["step2"], (0, 0, 0))] if o["count2"] > 1 else [])
            gap = min(gaps)
        else:
            a = [c - q for c, q in zip(h["pos"], o["origin"])]
            ax = o["axis"]
            k = math.sqrt(sum(x * x for x in ax)) or 1.0
            ax = [x / k for x in ax]
            along = sum(x * y for x, y in zip(a, ax))
            r = math.sqrt(max(0.0, sum(x * x for x in a) - along * along))
            span = o["angle"] if o["angle"] < 360 else 360
            step = span / (o["count"] - 1) if span < 360 else span / o["count"]
            gap = 2 * r * math.sin(math.radians(step) / 2)
        if gap < d + THIN and (worst is None or gap < worst):
            worst = gap
    return worst


def _thin(o: dict, st: dict, before: Any) -> bool:
    """A drilled cut (a hole op, or a cylinder marked hole) leaves a wall under THIN mm or grazes out
    of a side: the ring of material THIN wide around it is not all there."""
    ns = st["ns"]
    after = ns["body"]
    try:
        ns["body"] = before  # the cutters are placed against the body as it was
        if o["op"] == "hole":
            d, depth = _hole_size(o)
            exprs = [_hole_expr({**o, "size": d + 2 * w, "kind": "clearance", "depth": depth}, st) for w in (0, THIN)]
        else:
            d = o["d"]
            exprs = [tool_expr({**o, "d": d + 2 * w}, st) for w in (0, THIN)]
            if o.get("_into"):
                exprs = [f"mirror({e}, about={o['_into']})" for e in exprs]
        t, tw = (eval(e, ns) for e in exprs)  # noqa: S307 - our own checked expressions
        inside = (before & t).volume
        ring = (before & tw).volume - inside
        expected = math.pi * ((d / 2 + THIN) ** 2 - (d / 2) ** 2) * inside / (math.pi * (d / 2) ** 2)
        return expected > 1e-6 and ring < 0.98 * expected
    except Exception:  # noqa: BLE001 - a check that cannot run says nothing
        return False
    finally:
        ns["body"] = after


def _apply(o: dict, st: dict, oid: str) -> list[str] | None:
    """Run one op on the body in `st`; its lines, or None (body unchanged) when a cut removes nothing."""
    ns = st["ns"]
    before = ns["body"]
    cutting = o.get("hole") or o["op"] == "hole" or (o["op"] in ("pattern", "mirror") and o["of"] and all(
        c for ref in o["of"] for _t, c in st["tools"].get(ref, [("", False)])))
    lines = emit(o, st)
    if before is not None:  # a boolean may change its inputs in place (seen: a torn torus turned inside out),
        ns["body"] = copy.deepcopy(before)  # so the op gets a copy; the kept and cached body stay whole
    exec(compile("\n".join(lines), f"<op {oid}>", "exec"), ns)  # noqa: S102 - checked values only
    body = ns["body"]
    if body is None or not body.is_valid or (body.volume <= 1e-9 and o["op"] != "import"):
        raise ValueError("the result is empty or not a valid solid")
    if cutting and before is not None and before.volume - body.volume <= 1e-9 * max(1.0, before.volume):
        ns["body"] = before
        return None
    return lines


def _max_fillet(raw: dict, ns: dict, before: Any) -> float | None:
    """The largest radius a failed fillet's edges take, to 0.1 mm (a bounded search), or None."""
    if before is None:
        return None
    try:
        o = full(raw)
        ns["body"] = before
        edges = eval(select_expr(o["edges"], "edges"), ns)  # noqa: S307 - our own checked expression
        r = before.max_fillet(list(edges), tolerance=0.1, max_iterations=30)
        return math.floor(r * 10) / 10 or None
    except Exception:  # noqa: BLE001 - no answer is better than a wrong one
        return None
    finally:
        ns["body"] = before


def _short(e: Exception) -> str:
    """The kernel's message without its list of every failing edge: few tokens, same meaning."""
    if isinstance(e, OpError):
        return f"{e.key}: expected {e.expected}{e.got}"
    msg = str(e).splitlines()[0] if str(e) else type(e).__name__
    msg = re.sub(r",? ?(try a smaller value )?or use max_fillet\(\)[^.]*", "", msg)  # a call the reader cannot make
    return msg.split(" (")[0][:160]


def fasteners(ops: list) -> list[dict]:
    """The screws the holes of `ops` call for, counted through patterns and mirrors. No kernel.

    One row per hole op with a metric size: `{"op", "size", "kind", "screw", "count"}`; `screw` is
    the standard head the hole is cut for (ISO 4762 socket head, ISO 10642 countersunk) or None.
    """
    rows: list[dict] = []
    members: dict = {}  # a pattern or mirror id -> the hole ids it repeats, through nested ones
    for raw in ops if isinstance(ops, list) else []:
        try:
            o = full(raw)
        except OpError:
            continue
        if o["op"] == "hole" and isinstance(o["size"], str):
            screw = {"counterbore": "ISO 4762", "countersink": "ISO 10642",
                     "insert": "heat-set insert"}.get(o["kind"])
            rows.append({"op": o.get("id", ""), "size": o["size"], "kind": o["kind"], "screw": screw, "count": 1,
                         **({"depth": o["depth"]} if o["depth"] else {})})
        elif o["op"] == "shape" and not o["hole"]:
            inner = [{**r, "op": f"{o.get('id', '')}/{r['op']}"} for r in fasteners(o.get("_ops"))]
            members[o.get("id", "")] = {r["op"] for r in inner}
            rows += inner
        elif o["op"] == "pattern" or (o["op"] == "mirror" and o["keep"]):
            # ponytail: a mirror without `of` adds the body's mirror image, which can fill the holes it
            # was meant to copy; it is counted as doubling them. Upgrade: count holes on the built body.
            times = o["count"] * o["count2"] if o["op"] == "pattern" else 2
            ids = set().union(*(members.get(x, {x}) for x in o["of"])) if o["of"] else None
            members[o.get("id", "")] = ids or set()
            for r in rows:
                if ids is None or r["op"] in ids:
                    r["count"] *= times
    return rows


def build(ops: list, base_dir: str | Path = ".", findings: list | None = None) -> Any:
    """The body `ops` make (a build123d shape), or None when nothing was built."""
    return run(ops, base_dir, findings)[0]


def plane_from_face(face: Any) -> dict:
    """A sketch plane on a picked face: `{"origin", "x", "normal"}`, for `extrude` and `revolve`."""
    from build123d import Plane
    pl = Plane(face)
    r = lambda v: [round(c, 6) + 0.0 for c in v]  # noqa: E731
    return {"origin": r(pl.origin), "x": r(pl.x_dir), "normal": r(pl.z_dir)}


def shape_key(spec: dict, base_dir: str | Path = ".") -> str:
    """A cache key for a hand-built shape: its ops, and the files it imports by content stamp."""
    import hashlib
    import json
    h = hashlib.sha256(json.dumps(spec.get("ops", []), sort_keys=True).encode())
    for o in spec.get("ops", []):
        if isinstance(o, dict) and o.get("op") == "import":
            p = Path(base_dir) / str(o.get("file", ""))
            try:
                s = p.stat()
                h.update(f"{p}:{s.st_mtime_ns}:{s.st_size}".encode())
            except OSError:
                h.update(str(p).encode())
    return "shape-" + h.hexdigest()[:20]


def help_lines() -> list[str]:
    """The vocabulary in a few lines: op, keys (required first), what it does."""
    out = []
    for name, (doc, spec) in VOCABULARY.items():
        placed = set(PLACE) <= set(spec)
        opt = [k for k, (_t, d) in spec.items() if d is not REQ and not (placed and k in PLACE) and k not in DRAWN]
        keys = [k for k, (_t, d) in spec.items() if d is REQ] + (["[" + " ".join(opt + (list(PLACE) if placed else [])) + "]"]
                                                                 if opt or placed else [])
        out.append(f"{name:<9}{' '.join(keys)}: {doc}")
    out.append("profile  rect w h [rot] | circle d | slot w h [rot] | polygon points; each with x y")
    out.append("sketch   extrude points [lines constraints] in place of profile: a hand sketch, solved, then built")
    out.append("         constraints, in words: horizontal L, vertical L, parallel L M, perpendicular L M, equal L M,")
    out.append("         distance L mm, angle L M deg, fixed P, coincident P Q (L M lines, P Q points, from 0)")
    out.append('edges    all vertical horizontal top bottom +x -x +y -y {"near":[[x,y,z]]} {"z":[lo,hi]}')
    out.append("plane    XY XZ YZ, or {origin x normal} from a picked face; rot R = Rx*Ry*Rz degrees")
    out.append("hole     true cuts; a cutter standing on a face from outside is mirrored into it")
    out.append("sizes    M1.6 to M24; clearance ISO 273 close|normal|loose; counterbore DIN 974-1")
    out.append("         countersink ISO 10642; tap drill ISO 261; insert: heat-set pilot")
    return out
