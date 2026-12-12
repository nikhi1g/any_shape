"""`shape scale NAME K`: every length of a hand shape times K, about the shape's own origin.

The numbers in the ops change, not a scale laid over them, so the part still says its true sizes.
Angles, counts and directions stay; so does a hole named by its screw (M5 is M5 at any size).
A group scales its members with it."""
from __future__ import annotations

import copy
import math

from . import ops as O
from .edit import EditError, get, users

# keys that hold a length or a point, whatever the op; a string under one of them (M5, all) is not a number
LENGTHS = {"size", "pos", "offset", "d", "d1", "d2", "h", "r", "t", "w", "x", "y", "depth", "points", "path", "step",
           "step2", "origin", "length", "width", "near"}
WALK = {"profile", "sections", "flanges", "hems", "edges", "faces", "open"}  # they hold dicts with lengths inside


def _times(v, k: float):
    if isinstance(v, bool) or isinstance(v, str) or v is None:
        return v
    if isinstance(v, (int, float)):
        f = round(v * k, 6)
        return int(f) if f == int(f) else f
    if isinstance(v, list):
        return [_times(x, k) for x in v]
    return _op(v, k)


def _op(o: dict, k: float) -> dict:
    out = {}
    for key, v in o.items():
        if key == "plane" and isinstance(v, dict):
            v = {**v, "origin": _times(v.get("origin", [0, 0, 0]), k)}  # its x and normal are directions
        elif key == "constraints" and v:
            v = _constraints(v, k)
        elif key in LENGTHS:
            v = _times(v, k)
        elif key in WALK:
            v = [_op(x, k) if isinstance(x, dict) else x for x in v] if isinstance(v, list) else _op(v, k) if isinstance(v, dict) else v
        out[key] = v
    return out


def _constraints(cons: list, k: float) -> list:
    from . import sketch_solve as ss
    out = []
    for c in cons:
        c = dict(ss._from_words(c, "constraints")) if isinstance(c, str) else dict(c)
        if c.get("type") != "angle" and "value" in c:
            c["value"] = _times(c["value"], k)
        if "at" in c:
            c["at"] = _times(c["at"], k)
        out.append(ss.words(c))
    return out


def scale(project, name: str, factor) -> float:
    """Scale the shape in the project file (not saved); the factor as a number."""
    try:
        k = float(factor)
    except (TypeError, ValueError):
        k = 0.0
    if not math.isfinite(k) or not 1e-3 <= k <= 1e3:
        raise EditError("K", "a factor from 0.001 to 1000, as in shape scale NAME 1.5", factor)
    specs, todo = {}, [name]  # the shape and, of a group, its members, each once
    while todo:
        n = todo.pop()
        if n in specs:
            continue
        specs[n] = get(project, n)
        for o in specs[n]["ops"]:
            if o.get("op") == "shape":
                todo.append(o.get("use"))
            elif o.get("op") == "import":  # a file has sizes of its own, which these numbers do not hold
                raise EditError("NAME", f"a shape whose sizes are its own numbers; {o.get('id', '?')} takes its size from {o.get('file')}", name)
    for n in specs:
        other = [u for u in users(project, n) if n != name and not any(u.startswith(f"shape del {g} ") for g in specs)]
        if other:
            raise EditError("NAME", f"a group whose members are its own; {n} is used elsewhere too", name)
    done = {n: [O.check(_op(copy.deepcopy(o), k)) for o in spec["ops"]] for n, spec in specs.items()}  # all checked before any is kept
    for n, spec in specs.items():
        spec["ops"][:] = done[n]
        for port in (spec.get("ports") or {}).values():
            if isinstance(port, dict) and "pos" in port:
                port["pos"] = _times(port["pos"], k)
    return k
