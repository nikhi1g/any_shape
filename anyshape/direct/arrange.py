"""Parts handled by hand, as whole things: copied beside each other, dropped on the ground, lined up.

Each function edits `project.data` from where the parts are in the built design and returns the
rows its verb prints; `commands.by_hand` runs one as one undo step. Where a part sits is its box in its
parent's frame, so a turned part is lined up by what the eye sees.
"""
from __future__ import annotations

from collections import OrderedDict
from typing import Any

from ..core import frames as F
from . import edit
from .edit import EditError

GRID = 1.0  # mm: the window's snap step, the gap a copy is left beside its original


# -- where a part is --------------------------------------------------------------------------
def node(design: Any, path: str) -> Any:
    """The part or assembly at PATH; the root has no parent to be placed in."""
    try:
        n = design.node(path)
    except KeyError as e:
        near = str(e.args[0]).partition("; ")[2]  # did you mean ...
        raise EditError("PATH", "a path of the design" + (f" ({near})" if near else ""), path, hint="anyshape tree") from None
    if not n.path:
        raise EditError("PATH", "a part or assembly inside the design; the root has no parent", path)
    return n


def nodes(design: Any, paths: list[str]) -> list:
    """The nodes at `paths`, each once, in the order given."""
    return list({n.path: n for n in (node(design, p) for p in paths)}.values())


def box(design: Any, n: Any) -> list | None:
    """[x0, y0, z0, x1, y1, z1] of a node in its parent's frame, exact for a turned part; None when
    it has no geometry. An assembly's holes are not part of it."""
    from ..core.measure import _turned_box
    up = F.inverse(design.node(n.path.rpartition("/")[0]).world)
    out = None
    for x in n.walk():
        if not x.is_leaf or x.shape_key is None or (x.kind == "hole" and x is not n):
            continue
        m = F.mul(up, x.world)
        b = _turned_box(design, x, tuple(tuple(m[4 * i:4 * i + 3]) for i in range(3)), [1, OrderedDict()])
        if b is None:
            continue
        b = [v + m[4 * (i % 3) + 3] for i, v in enumerate(b)]
        out = b if out is None else [*map(min, out[:3], b[:3]), *map(max, out[3:], b[3:])]
    return out


def solid_box(design: Any, n: Any) -> list:
    b = box(design, n)
    if b is None:
        raise EditError("PATH", "a part with geometry; this one has none to measure", n.path, hint=f"anyshape show {n.path}")
    return b


def _r(x: float) -> float:
    """A coordinate as it is stored: a nanometre is past any machine, and 12.0 reads 12."""
    x = round(x, 6) + 0.0
    return int(x) if x == int(x) else x


def movable(project: Any, n: Any) -> None:
    """Refuse a locked part, and one held by a mate: the next build would take the move back."""
    edit.unlocked(project, n.path)
    held = (project.data.get("place") or {}).get(n.path)
    if isinstance(held, dict) and held.get("mate"):
        from ..core import mates
        raise EditError("PATH", f"a part that moves by hand; this one is held by a mate ({mates.says(held['mate'])})",
                        n.path, hint=f"anyshape place {n.path} --clear frees it")


def shift(project: Any, n: Any, by: list) -> list:
    """Move a node by `by` in its parent's frame; where its origin is then."""
    if any(abs(x) > 5e-7 for x in by):
        movable(project, n)
        cur = (project.data.get("place") or {}).get(n.path) or {}
        edit.place(project, n.path, pos=[_r(a + b) for a, b in zip(cur.get("pos") or (0, 0, 0), by)])
    return [_r(a + b) for a, b in zip(F.origin(n.local), by)]


def seat(project: Any, n: Any, item: dict) -> tuple[list, list | None]:
    """(pos, rot) of a child added by hand with the move on top of it taken in."""
    if (project.data.get("place") or {}).get(n.path):
        rot = F.to_euler(n.local)
        return [_r(x) for x in F.origin(n.local)], [_r(x) for x in rot] if any(rot) else None
    return list(item.get("pos") or (0, 0, 0)), item.get("rot")


# -- the verbs --------------------------------------------------------------------------------
def duplicate(project: Any, design: Any, path: str, pos: Any = None) -> list:
    """A second PATH beside it (or at `pos` in its parent), its own hand shapes copied with it."""
    n = node(design, path)
    path = n.path
    kids, item = edit.child(project, path)
    parent, _, name = path.rpartition("/")
    taken = {c.name for c in design.node(parent).children} | {c["name"] for c in kids}
    at, rot = seat(project, n, item)
    if pos is not None:
        at = edit._vec3(pos, "pos")
    else:
        b = box(design, n)
        at = [_r(at[0] + (b[3] - b[0] if b else 0.0) + GRID), *at[1:]]
    new = edit.fresh(name, taken)
    to = f"{parent}/{new}" if parent else new
    made: dict = {}
    own = lambda use: (f"shape:{edit.copy_deep(project, use[6:], made)}"  # noqa: E731
                       if isinstance(use, str) and use.startswith("shape:") and use[6:] in edit.shapes(project) else use)
    copy = {**edit.json.loads(edit.json.dumps(item)), "name": new, "use": own(item["use"]), "pos": at}
    copy.pop("rot", None)
    if rot:
        copy["rot"] = list(rot)
    kids.insert(kids.index(item) + 1, copy)
    _carry(project, path, to, own)
    return [("duplicated", {"path": to, "from": path, "pos": at,
                            "shapes": ",".join(made.values()) or None})]


def _carry(project: Any, old: str, new: str, own) -> None:
    """Give NEW the opinions stored at and under OLD (parameters, swaps, poses, children, moves), but
    not OLD's own move, which the copy's `pos` and `rot` hold already."""
    from ..project import split_target
    moved = lambda p: new + p[len(old):]  # noqa: E731
    for key in ("add", "place", "swap", "pose", "set"):
        d = project.data.get(key) or {}
        for k in list(d):
            p = split_target(k)[0] if key == "set" else k.strip("/")
            if (p != old and not p.startswith(old + "/")) or (key == "place" and p == old):
                continue
            v = edit.json.loads(edit.json.dumps(d[k]))
            if key == "add":
                v = [{**c, "use": own(c.get("use"))} if isinstance(c, dict) else c for c in v]
            elif key == "swap":
                v = own(v)
            elif key == "place" and isinstance(v.get("mate"), dict):
                on = str(v["mate"].get("on") or "")
                v["mate"]["on"] = moved(on) if on == old or on.startswith(old + "/") else on
            d[f"{moved(p)}.{split_target(k)[1]}" if key == "set" else moved(p)] = v


def drop(project: Any, design: Any, paths: list[str]) -> list:
    """The lowest point of each part comes to rest on the ground plane (z = 0) of its parent."""
    rows = []
    for n in nodes(design, paths):
        by = -solid_box(design, n)[2]
        rows.append(("dropped", {"path": n.path, "by": _r(by), "local": shift(project, n, [0, 0, by])}))
    return rows


SIDES = {"min": lambda lo, hi: lo, "mid": lambda lo, hi: (lo + hi) / 2, "max": lambda lo, hi: hi}


def align(project: Any, design: Any, paths: list[str], sides: dict, to: str | None = None) -> list:
    """Bring the same side (or the middle) of each part's box to one line per axis: that of `to`, or
    of the box around all of them."""
    for k, v in sides.items():
        if v not in SIDES:
            raise EditError(k, "min, mid or max", v)
    ns = nodes(design, paths)
    pin = node(design, to) if to is not None else None
    every = ns + ([pin] if pin is not None and all(x is not pin for x in ns) else [])
    if len(every) < 2:
        raise EditError("PATH", "two or more parts, or one part and to=PATH", paths[0] if paths else None)
    siblings(every)
    boxes = {n.path: solid_box(design, n) for n in every}
    ref = boxes[pin.path] if pin is not None else [
        *(min(b[i] for b in boxes.values()) for i in range(3)), *(max(b[i] for b in boxes.values()) for i in range(3, 6))]
    rows = []
    for n in ns:
        if n is pin:
            continue
        b = boxes[n.path]
        by = [SIDES[sides[a]](ref[i], ref[i + 3]) - SIDES[sides[a]](b[i], b[i + 3]) if a in sides else 0.0
              for i, a in enumerate("xyz")]
        rows.append(("aligned", {"path": n.path, "by": [_r(x) for x in by], "local": shift(project, n, by)}))
    return rows


def lock(project: Any, design: Any, paths: list[str], on: bool) -> list:
    """Keep the parts at `paths`, and all under them, from hand edits; or let them go again."""
    ns, held = nodes(design, paths), edit.locks(project)
    for n in ns:
        over = next((p for p in held if n.path.startswith(p + "/")), None)
        if not on and over is not None and n.path not in held:
            raise EditError("PATH", f"a part locked by itself; this one is locked with {over}", n.path,
                            hint=f"anyshape unlock {over}")
    mine = [n.path for n in ns]
    project.data["locked"] = held + [p for p in mine if p not in held] if on else [p for p in held if p not in mine]
    return [("locked" if on else "unlocked", {"path": p}) for p in mine]


def siblings(ns: list) -> str:
    """The parent the nodes share."""
    up = [n.path.rpartition("/")[0] for n in ns]
    for n, p in zip(ns, up):
        if p != up[0]:
            raise EditError("PATH", f"parts in one assembly; {ns[0].path} is in {up[0] or 'the root'}", n.path)
    return up[0]


# -- groups -----------------------------------------------------------------------------------
def group(project: Any, design: Any, paths: list[str], name: str | None = None) -> list:
    """One hand shape made of the parts at `paths`, each where it is: the solids joined, then each
    hole cut out. The shape keeps its members by name, so `ungroup` gives them back."""
    ns = nodes(design, paths)
    if len(ns) < 2:
        raise EditError("PATH", "two or more parts", paths[0] if paths else None)
    parent = siblings(ns)
    kids = edit.child(project, ns[0].path)[0]
    ns.sort(key=lambda n: next((i for i, c in enumerate(kids) if c["name"] == n.name), 0))  # the tree's order
    inside = {n.path for n in ns}
    places = project.data.get("place") or {}
    parts = []
    for n in ns:
        _kids, item = edit.child(project, n.path)
        edit.unlocked(project, n.path)
        if not str(n.definition).startswith("shape:"):
            raise EditError("PATH", f"hand shapes; this one is {n.definition}, which a group cannot cut or join", n.path,
                            hint="draw it as a shape, or leave it beside the group")
        if n.definition != item["use"]:
            raise EditError("PATH", f"a part that is what was added; this one is swapped to {n.definition}", n.path,
                            hint=f"anyshape swap {n.path} --clear, or add {n.definition} as a part")
        if n.qty != 1:
            raise EditError("PATH", f"one part each; this one stands for {n.qty}", n.path)
        if n.shape_key is None:
            raise EditError("PATH", "a part with a body; this one has none", n.path, hint=f"anyshape shape show {n.definition[6:]}")
        mate = (places.get(n.path) or {}).get("mate")
        parts.append((n, *seat(project, n, item), mate))
    _unheld(project, inside)
    solid = [x for x in parts if x[0].kind != "hole"]
    cut = [x for x in parts if x[0].kind == "hole"] if solid else []
    boxes = [solid_box(design, x[0]) for x in solid or parts]
    lo, hi = [min(b[i] for b in boxes) for i in range(3)], [max(b[i] for b in boxes) for i in range(3, 6)]
    origin = [round((lo[0] + hi[0]) / 2, 3), round((lo[1] + hi[1]) / 2, 3), round(lo[2], 3)]  # it sits on its place, like a box
    taken = set(edit.shapes(project)) | {c.name for c in design.node(parent).children if c.path not in inside}
    if name is None:
        name = "group" if "group" not in taken else edit.fresh("group", taken)
    elif name in taken:
        raise EditError("name", "a name not used yet", name)
    first = edit.get(project, (solid or parts)[0][0].definition[6:])
    edit.new(project, name, *(first.get(k) for k in ("material", "process", "color")))
    members = {n.name: n for n in ns}
    for n, at, rot, mate in (solid or parts) + cut:
        kv = {"use": n.definition[6:], "pos": [_r(a - b) for a, b in zip(at, origin)], "rot": rot,
              "hole": True if n.kind == "hole" and solid else None}
        members[n.name] = {"op": edit.add_op(project, name, "shape", kv), **({"mate": mate} if mate else {})}
    spec = edit.get(project, name)
    spec["group"] = members  # in the tree's order, which `ungroup` puts back
    if not solid:  # holes alone make a hole of their own
        spec["hole"] = True
    at = next(i for i, c in enumerate(kids) if c["name"] == ns[0].name)
    for n in ns:
        edit.detach(project, n.path)
    edit.add_child(project, parent, name, f"shape:{name}", pos=[_r(x) for x in origin])
    kids = project.data["add"][parent]
    kids.insert(at, kids.pop())
    return [("grouped", {"path": f"{parent}/{name}" if parent else name, "shape": name,
                         "members": ",".join(n.name for n in ns), "holes": ",".join(x[0].name for x in cut) or None,
                         "hole": None if solid else True})]


def _unheld(project: Any, paths: set) -> None:
    """No part outside `paths` is mated to one of them: it would lose the face it is held to."""
    for p, v in (project.data.get("place") or {}).items():
        on = str((v.get("mate") or {}).get("on") or "") if isinstance(v, dict) else ""
        if p not in paths and any(on == x or on.startswith(x + "/") for x in paths):
            raise EditError("PATH", f"parts nothing else is mated to; {p} is held to this one", on,
                            hint=f"anyshape place {p} --clear frees it")


def ungroup(project: Any, design: Any, path: str) -> list:
    """Give back the members of the group at PATH, each where it is now, and take the group out."""
    n = node(design, path)
    path = n.path
    kids, item = edit.child(project, path)
    name = str(item["use"])[6:] if str(item["use"]).startswith("shape:") else None
    spec = edit.shapes(project).get(name) if name else None
    ops = [o for o in (spec or {}).get("ops") or [] if isinstance(o, dict) and o.get("op") == "shape"]
    tree = [m.get("op") for m in ((spec or {}).get("group") or {}).values()]
    ops.sort(key=lambda o: tree.index(o.get("id")) if o.get("id") in tree else len(tree))
    if not ops or n.definition != item["use"]:
        raise EditError("PATH", "a group", path, hint="anyshape group PATH PATH... makes one")
    edit.unlocked(project, path)
    _unheld(project, {path})
    pos, rot = seat(project, n, item)
    frame = F.from_place({"pos": pos, "rot": rot})
    members = {m.get("op"): (name_, m) for name_, m in (spec.get("group") or {}).items()}
    lost = [str(o.get("id")) for o in spec["ops"] if not any(o is x for x in ops)]
    parent = path.rpartition("/")[0]
    at = kids.index(item)
    taken = {c.name for c in design.node(parent).children if c.path != path}
    used = edit.detach(project, path)[1]
    rows, back, mates = [], [], {}
    for o in ops:
        new, was = members.get(o.get("id")) or (o["use"], {})
        new = edit.fresh(new, taken) if new in taken else new
        taken.add(new)
        here = {"name": new, "use": f"shape:{o['use']}"}
        if rot:
            m = F.mul(frame, F.from_place(o))
            here.update(pos=[_r(x) for x in F.origin(m)], rot=[_r(x) for x in F.to_euler(m)])
        else:
            here.update(pos=[_r(a + b) for a, b in zip(pos, o.get("pos") or (0, 0, 0))], **({"rot": o["rot"]} if o.get("rot") else {}))
        if item.get("qty"):
            here["qty"] = item["qty"]
        back.append(here)
        to = f"{parent}/{new}" if parent else new
        if was.get("mate"):
            mates[to] = was["mate"]
        rows.append(("ungrouped", {"path": to, "use": here["use"], "pos": here["pos"], "rot": here.get("rot"),
                                   "hole": True if (edit.shapes(project).get(o["use"]) or {}).get("hole") else None}))
    kids = project.data.setdefault("add", {}).setdefault(parent, [])
    kids[at:at] = back
    for to, mate in mates.items():  # it holds again, unless what it was held to is gone
        if str(mate.get("on") or "")[len(parent) + 1 if parent else 0:].split("/")[0] in taken:
            project.data.setdefault("place", {})[to] = {"mate": mate}
    edit.free(project, used)
    if lost:
        rows.append(("left", {"ops": ",".join(lost), "msg": f"made on the group itself, gone with it: {name}",
                              "hint": "anyshape undo brings the group back"}))
    return rows
