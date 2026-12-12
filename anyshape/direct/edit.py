"""Edits of the hand-built data in a project: shapes and their ops, children added by hand, moves.

Each function changes `project.data` and checks what it writes; the caller saves. Errors are
EditError (or ops.OpError) naming the key and what it takes. Pure Python: no geometry kernel.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any

from . import ops
from .ops import VOCABULARY, OpError, _value, check

NAME = re.compile(r"^[A-Za-z0-9_\-]+$")


class EditError(OpError):
    """A wrong edit; `hint`, when given, is the command that gets past it."""

    def __init__(self, key: str, expected: str, got: Any = None, hint: str = ""):
        super().__init__(key, expected, got)
        self.hint = hint


def fresh(name: str, taken) -> str:
    """The first of NAME-2, NAME-3, ... that `taken` does not hold (`boss-2` goes on to `boss-3`)."""
    stem, _, n = name.rpartition("-")
    stem, i = (stem, int(n)) if stem and n.isdecimal() else (name, 1)
    while True:
        i += 1
        if f"{stem}-{i}" not in taken:
            return f"{stem}-{i}"


def parse_value(s: str) -> Any:
    """A command-line value: JSON when it parses (numbers, true, [..], {..}), else the text."""
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        if isinstance(s, str) and s[:1] in "[{":
            raise EditError("value", "valid JSON (check the brackets and quotes)", s[:60]) from None
        return s


def parse_kv(args: list[str]) -> dict:
    """`["size=40,20,5", "hole=true", 'profile=[{...}]']` -> a dict; `k=` with nothing unsets k."""
    out = {}
    for a in args:
        k, eq, v = a.partition("=")
        if not eq or not k:
            raise EditError(a, "key=value")
        try:
            out[k] = None if v == "" else parse_value(v)
        except EditError as e:
            e.key = k
            raise
    return out


def _vec3(v: Any, key: str) -> list:
    from .ops import _vec
    return _vec(v, key, 3)


# -- shapes -----------------------------------------------------------------------------------
def shapes(project) -> dict:
    s = project.data.setdefault("shapes", {})
    if not isinstance(s, dict):
        raise EditError("shapes", "an object of shapes in anyshape.json; fix it, or anyshape undo", type(s).__name__)
    return s


def get(project, name: str) -> dict:
    s = shapes(project)
    if name not in s:
        raise EditError("NAME", f"a shape name: {', '.join(s) or 'none yet; shape new NAME'}", name)
    if not isinstance(s[name], dict) or not isinstance(s[name].setdefault("ops", []), list):
        raise EditError("NAME", "a shape with an ops list; this one is damaged: fix anyshape.json, or anyshape undo", name)
    return s[name]


def new(project, name: str, material: str | None = None, process: str | None = None,
        color: str | None = None) -> dict:
    if not NAME.match(name or ""):
        raise EditError("NAME", "letters, digits, _ and - only", name)
    if name in shapes(project):
        raise EditError("NAME", "a name not used yet", name)
    spec = {"material": material, "process": process, "color": color, "ports": {}, "ops": [], "seq": 0}
    shapes(project)[name] = {k: v for k, v in spec.items() if v is not None}
    return shapes(project)[name]


# What a shape with no material is drawn in, so neighbours tell apart on the dark window; blue marks the
# selection and red a fault, so neither is here.
COLORS = ("#d98a4b", "#57ab5a", "#986ee2", "#d4b13f", "#c4628f", "#3fa3a8", "#a0785a", "#8fbf6a")


def next_color(project) -> str:
    """The colour of COLORS the fewest shapes have, the first of them in order."""
    used = [s.get("color") for s in shapes(project).values() if isinstance(s, dict)]
    return min(COLORS, key=used.count)


def copy(project, name: str, new_name: str) -> dict:
    """A new shape with the same ops, ids and settings, to vary on its own."""
    src = get(project, name)
    if not NAME.match(new_name or ""):
        raise EditError("NEW", "letters, digits, _ and - only", new_name)
    if new_name in shapes(project):
        raise EditError("NEW", "a name not used yet", new_name)
    shapes(project)[new_name] = json.loads(json.dumps(src))
    return shapes(project)[new_name]


def whole(project, name: str) -> dict:
    """Shape NAME with the ops of every shape it uses carried in its own: what a build takes."""
    spec = get(project, name)
    return {**spec, "ops": ops.whole(shapes(project), spec["ops"], (name,))}


def _uses(project, name: str, o: dict) -> dict:
    """The op as it was, when the shape it uses exists and does not hold shape NAME."""
    if o["op"] == "shape":
        have = shapes(project)
        if o["use"] not in have:
            raise EditError("use", f"a shape name: {', '.join(k for k in have if k != name) or 'none yet; shape new NAME'}", o["use"])
        todo, seen = [o["use"]], set()
        while todo:
            at = todo.pop()
            if at == name:
                raise EditError("use", f"a shape that does not hold {name} itself", o["use"])
            seen.add(at)
            todo += [x["use"] for x in (have.get(at) or {}).get("ops") or []
                     if isinstance(x, dict) and x.get("op") == "shape" and x.get("use") not in seen]
    return o


def copy_deep(project, name: str, made: dict | None = None) -> str:
    """A copy of shape NAME under a fresh name, with copies of the shapes it is grouped from, so an
    edit of one reaches nothing of the other. `made` maps what this call has copied already."""
    made = {} if made is None else made
    if name not in made:
        spec = json.loads(json.dumps(get(project, name)))
        made[name] = new_name = fresh(name, shapes(project))
        shapes(project)[new_name] = spec
        for o in spec["ops"]:
            if isinstance(o, dict) and o.get("op") == "shape" and o.get("use") in shapes(project):
                o["use"] = copy_deep(project, o["use"], made)
    return made[name]


def users(project, name: str) -> list[str]:
    """What uses `shape:NAME` in the project data, each as the command that stops it: children added
    by hand, swaps, shapes it is grouped in, the root."""
    ref = f"shape:{name}"
    out = [f"remove {p + '/' if p else ''}{c.get('name')}" for p, cs in (project.data.get("add") or {}).items()
           for c in (cs if isinstance(cs, list) else []) if isinstance(c, dict) and c.get("use") == ref]
    out += [f"swap {p or '/'} --clear" for p, v in (project.data.get("swap") or {}).items() if v == ref]
    out += [f"shape del {g} {o.get('id')}" for g, s in shapes(project).items() if g != name and isinstance(s, dict)
            for o in (s.get("ops") if isinstance(s.get("ops"), list) else [])
            if isinstance(o, dict) and o.get("op") == "shape" and o.get("use") == name]
    if project.data.get("root") == ref:
        out.append("project root=R")
    return out


def rm(project, name: str) -> dict:
    get(project, name)
    used = users(project, name)
    if used:
        raise EditError("NAME", f"a shape nothing uses; first run: {'; '.join(used)}", name)
    return shapes(project).pop(name)


def set_meta(project, name: str, kv: dict) -> dict:
    """material, process, color and hole of a shape; a value of None removes it."""
    spec = get(project, name)
    if kv.get("material") and "color" not in kv and spec.get("color") in COLORS:
        spec.pop("color")  # it stood in for a material's
    for k, v in kv.items():
        if k not in ("material", "process", "color", "hole"):
            raise EditError(k, "one of material, process, color, hole")
        if k == "hole":
            v = _value("bool", v, k) if v is not None else None  # a solid keeps no key
        if v is None or v is False:
            spec.pop(k, None)
        elif k == "hole":
            spec[k] = True
        elif not isinstance(v, str) or not v:
            raise EditError(k, "a name, such as PETG, fdm or #768390", v)
        else:
            spec[k] = v
    return spec


def set_port(project, name: str, port: str, pos=None, rot=None) -> dict | None:
    """A named frame on the shape where other things attach; pos and rot None removes it."""
    spec = get(project, name)
    if not NAME.match(port or ""):
        raise EditError("PORT", "letters, digits, _ and - only", port)
    ports = spec.setdefault("ports", {})
    if pos is None and rot is None:
        if port not in ports:
            raise EditError("PORT", f"a port of {name}: {', '.join(ports) or 'none'}", port)
        ports.pop(port)
        return None
    frame = dict(ports.get(port, {}))
    if pos is not None:
        frame["pos"] = _vec3(pos, "pos")
    if rot is not None:
        frame["rot"] = _vec3(rot, "rot")
    ports[port] = frame
    return frame


def _index(spec: dict, op_id: str) -> int:
    for i, o in enumerate(spec["ops"]):
        if o.get("id") == op_id:
            return i
    raise EditError("ID", f"an op id of this shape: {', '.join(o.get('id', '?') for o in spec['ops']) or 'none'}", op_id)


def add_op(project, name: str, op: str, kv: dict, index: int | None = None) -> str:
    """Append (or insert at `index`) one op; return its id. Ids are never reused."""
    spec = get(project, name)
    seq = max([spec.get("seq", 0)] + [int(o["id"][1:]) for o in spec["ops"]
                                       if str(o.get("id", ""))[1:].isdigit()]) + 1
    op_id = f"a{seq}"
    try:
        o = _uses(project, name, check({"id": op_id, "op": op, **{k: v for k, v in kv.items() if v is not None}}))
    except OpError as e:
        e.op_id = op if op in VOCABULARY else ""  # no id yet: the op is not added
        raise
    spec["ops"].insert(len(spec["ops"]) if index is None else index, o)
    spec["seq"] = seq
    return op_id


def edit_op(project, name: str, op_id: str, kv: dict) -> dict:
    """Change keys of one op; a value of None removes the key (back to its default)."""
    spec = get(project, name)
    i = _index(spec, op_id)
    if "id" in kv or "op" in kv:
        raise EditError("id" if "id" in kv else "op", "no change; delete the op and add another")
    merged = {**spec["ops"][i], **kv}
    spec["ops"][i] = _uses(project, name, check({k: v for k, v in merged.items() if v is not None}))
    return spec["ops"][i]


def del_op(project, name: str, op_id: str) -> dict:
    spec = get(project, name)
    return spec["ops"].pop(_index(spec, op_id))


def out_of_order(project, name: str) -> list[str]:
    """Patterns and mirrors of shape NAME that repeat an op placed after them: `a3 repeats a5`."""
    ops_ = [o for o in get(project, name)["ops"] if isinstance(o, dict)]
    seen, out = set(), []
    for o in ops_:
        of = o.get("of") if isinstance(o.get("of"), list) else [x for x in str(o.get("of") or "").split(",") if x]
        late = [x for x in of if x not in seen and any(str(q.get("id")) == x for q in ops_)]
        if late:
            out.append(f"{o.get('id')} repeats {', '.join(late)}")
        seen.add(str(o.get("id")))
    return out


def repeaters(project, name: str, op_id: str) -> list[str]:
    """Ids of the patterns and mirrors of shape NAME that repeat op `op_id`."""
    return [str(o.get("id")) for o in get(project, name)["ops"]
            if isinstance(o, dict) and op_id in (o.get("of") if isinstance(o.get("of"), list) else
                                                 str(o.get("of") or "").split(","))]


def move_op(project, name: str, op_id: str, index: int) -> None:
    spec = get(project, name)
    i = _index(spec, op_id)
    if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(spec["ops"]):
        raise EditError("INDEX", f"a position 0 to {len(spec['ops']) - 1}", index)
    spec["ops"].insert(index, spec["ops"].pop(i))


# -- children added by hand, and moves ---------------------------------------------------------
def add_child(project, parent: str, name: str, use: str, pos=None, rot=None, params: dict | None = None,
              qty: int = 1) -> dict:
    parent = parent.strip("/")
    if not NAME.match(name or ""):
        raise EditError("NAME", "letters, digits, _ and - only", name)
    if not use or not isinstance(use, str):
        raise EditError("USE", "shape:NAME, module:function, or a catalog or library key", use)
    if use.startswith("shape:"):
        get(project, use[6:])
    kids = project.data.setdefault("add", {}).setdefault(parent, [])
    if any(c["name"] == name for c in kids):
        raise EditError("NAME", f"a name not used under {parent or '(root)'}", name)
    if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1:
        raise EditError("qty", "a whole number >= 1", qty)
    child = {"name": name, "use": use}
    if pos is not None:
        child["pos"] = _vec3(pos, "pos")
    if rot is not None:
        child["rot"] = _vec3(rot, "rot")
    if params:
        for k, v in params.items():  # the project file is JSON: no NaN or infinity in it
            if isinstance(v, (int, float)) and not isinstance(v, bool) and not (math.isfinite(v) and abs(v) <= 1e6):
                raise EditError(k, "a finite number within 1e+06", v)
        child["params"] = dict(params)
    if qty != 1:
        child["qty"] = qty
    kids.append(child)
    return child


def locks(project) -> list[str]:
    """The locked paths, as the project file holds them."""
    v = project.data.get("locked")
    return [p for p in v if isinstance(p, str)] if isinstance(v, list) else []


def unlocked(project, path: str, inside: bool = False) -> None:
    """Refuse when PATH or what holds it is locked; with `inside`, when anything in it is."""
    path = path.strip("/")
    for p in locks(project):
        if path == p or path.startswith(p + "/") or (inside and p.startswith(path + "/")):
            raise EditError("PATH", "a part that is not locked", path, hint=f"anyshape unlock {p}")


def editable(project, name: str) -> None:
    """Refuse an edit of shape NAME while a locked part is made of it, by itself or in a group."""
    if not locks(project):
        return
    refs, todo = set(), [name]
    while todo:
        n = todo.pop()
        refs.add(f"shape:{n}")
        todo += [g for g, s in shapes(project).items() if f"shape:{g}" not in refs and isinstance(s, dict) and any(
            isinstance(o, dict) and o.get("op") == "shape" and o.get("use") == n for o in s.get("ops") or [])]
    at = [f"{p}/{c.get('name')}" if p else str(c.get("name")) for p, cs in (project.data.get("add") or {}).items()
          for c in (cs if isinstance(cs, list) else []) if isinstance(c, dict) and c.get("use") in refs]
    for path in at + [p for p, v in (project.data.get("swap") or {}).items() if v in refs]:
        try:
            unlocked(project, path)
        except EditError as e:
            raise EditError("NAME", f"a shape no locked part is made of; {path} is", name, hint=e.hint) from None


def child(project, path: str) -> tuple[list, dict]:
    """The children added by hand beside PATH, and PATH's own entry among them."""
    parent, _, name = path.strip("/").rpartition("/")
    kids = (project.data.get("add") or {}).get(parent) or []
    for c in kids:
        if c["name"] == name:
            return kids, c
    raise EditError("PATH", "a part added by hand; this one comes from code", path,
                    hint=f"change the code that adds it, or anyshape swap {path} shape:NAME")


def free(project, used: list) -> list[str]:
    """Take out each hand shape named in `used` (`shape:NAME`) that nothing uses any more, and the
    shapes only those were grouped from; their names."""
    freed, todo = [], list(used)
    while todo:
        use = todo.pop(0)
        n = use[6:] if isinstance(use, str) and use.startswith("shape:") else None
        if n and n in shapes(project) and not users(project, n):
            spec = shapes(project).pop(n)
            freed.append(n)
            todo += [f"shape:{o.get('use')}" for o in (spec.get("ops") if isinstance(spec, dict) else None) or []
                     if isinstance(o, dict) and o.get("op") == "shape"]
    return freed


def remove_child(project, path: str) -> dict:
    """Remove a child added by hand, with every opinion stored at or under it (add, place, set,
    swap, pose), and each hand shape that nothing uses once it is gone: nothing is left behind to
    go stale. The names of those shapes are the child's `freed`."""
    unlocked(project, path, inside=True)
    c, used = detach(project, path)
    return {**c, "freed": free(project, used)}


def detach(project, path: str) -> tuple[dict, list]:
    """Take a child added by hand out of its parent, with every opinion at or under it: the child, and
    what it and they used (`shape:NAME`, ...), for `free`."""
    from ..project import split_target
    path = path.strip("/")
    parent, _, name = path.rpartition("/")
    kids = project.data.get("add", {}).get(parent, [])
    under = lambda p: p == path or p.startswith(path + "/")  # noqa: E731
    for i, c in enumerate(kids):
        if c["name"] == name:
            kids.pop(i)
            if not kids:
                project.data["add"].pop(parent)
            used = [c.get("use")]  # what the removed tree used: itself, its children, its swaps
            for key in ("add", "place", "swap", "pose", "set"):
                d = project.data.get(key) or {}
                for p in [p for p in d if under(split_target(p)[0] if key == "set" else p.strip("/"))]:
                    v = d.pop(p)
                    if key == "add":
                        used += [k.get("use") for k in v if isinstance(k, dict)] if isinstance(v, list) else []
                    elif key == "swap":
                        used.append(v)
            if any(under(p) for p in locks(project)):
                project.data["locked"] = [p for p in locks(project) if not under(p)]
            return c, used
    hand = [f"{p + '/' if p else ''}{c['name']}" for p, cs in project.data.get("add", {}).items() for c in cs]
    raise EditError("PATH", f"a child added by hand ({', '.join(hand) or 'there are none'}); a part from code "
                    "is changed in its code, or with swap", path)


def place(project, path: str, pos=None, rot=None) -> dict:
    path = path.strip("/")
    if pos is None and rot is None:
        raise EditError("pos", "pos=x,y,z and/or rot=rx,ry,rz")
    cur = project.data.setdefault("place", {}).get(path, {})
    new = dict(cur)
    if pos is not None:
        new["pos"] = _vec3(pos, "pos")
    if rot is not None:
        new["rot"] = _vec3(rot, "rot")
    project.data["place"][path] = new
    return new


def unplace(project, path: str) -> bool:
    return project.data.setdefault("place", {}).pop(path.strip("/"), None) is not None
