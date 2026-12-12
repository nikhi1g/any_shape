"""Mirror images: parts flipped across an axis of their parent, the middle of their box staying.

No placement can mirror a body, so its frame L becomes H L T: H the reflection in the parent, T one in
the part's own frame. A body that is its own image under T is only placed anew; a hand shape's body
is reflected by T, with a `mirror keep=false` op at its end.
"""
from __future__ import annotations

from typing import Any

from ..core import frames as F
from . import arrange, edit, ops
from .edit import EditError

PLANE = ("YZ", "XZ", "XY")  # the plane square to each axis
FACES_MAX = 400  # past this a body is not compared with its image: the boolean takes seconds


def across(axis: int, at: float = 0.0) -> list:
    """The reflection x -> 2 at - x along one axis, as a frame."""
    m = F.identity()
    m[5 * axis] = -1.0
    m[4 * axis + 3] = 2.0 * at
    return m


def mirror(project: Any, design: Any, paths: list[str], axis: str) -> list:
    ns = arrange.nodes(design, paths)
    arrange.siblings(ns)
    i = "xyz".index(axis)
    boxes = [arrange.solid_box(design, n) for n in ns]
    mid = (min(b[i] for b in boxes) + max(b[i + 3] for b in boxes)) / 2
    rows = []
    for n in ns:
        edit.unlocked(project, n.path, inside=True)
        arrange.movable(project, n)
        arrange._unheld(project, {n.path})
        made = _node(project, design, n, across(i, mid))
        rows.append(("mirrored", {"path": n.path, "axis": axis, "shape": ",".join(made) or None}))
    return rows


def _node(project: Any, design: Any, n: Any, H: list) -> list[str]:
    """Reflect part N by H in its parent's frame; the hand shapes that were reflected."""
    if n.kind == "assembly":
        raise EditError("PATH", "a part; an assembly is mirrored part by part", n.path)
    made: list[str] = []
    item = edit.child(project, n.path)[1]
    T = _own(design.provider.shape(n.shape_key) if n.shape_key else None, n.local, H)
    if T is None:
        if not str(n.definition).startswith("shape:"):
            raise EditError("PATH", f"a hand shape, or a part that is its own mirror image; {n.definition} comes in one hand",
                            n.path, hint="leave it out, or turn it with place PATH rot=")
        name = n.definition[6:]
        if len(edit.users(project, name)) > 1:  # the others stay as they are
            name = edit.copy_deep(project, name)
            swaps = project.data.get("swap") or {}
            if n.path in swaps:
                swaps[n.path] = f"shape:{name}"
            else:
                item["use"] = f"shape:{name}"
        a = _along(n.local, H)
        shape(project, name, a)
        T = across(a)
        made.append(name)
    at = F.mul(H, n.local, T)
    item["pos"] = [arrange._r(x) for x in F.origin(at)]
    rot = [arrange._r(x) for x in F.to_euler(at)]
    item.pop("rot", None)
    if any(rot):
        item["rot"] = rot
    (project.data.get("place") or {}).pop(n.path, None)  # the new place holds the move that was on top
    return made


def _along(L: list, H: list) -> int:
    """The own axis of a part placed by L that lies nearest the one H reflects: then the part turns least."""
    i = next(k for k in range(3) if H[5 * k] < 0)
    return max(range(3), key=lambda a: (round(abs(L[4 * i + a]), 9), -a))


def _own(body: Any, L: list, H: list) -> list | None:
    """A reflection in the body's own frame that leaves it as it is, the axis along H first; or None."""
    if body is None or len(body.faces()) > FACES_MAX:
        return None
    from build123d import Plane, mirror as image
    first = _along(L, H)
    b, c, vol = body.bounding_box(), body.center(), body.volume
    for a in sorted(range(3), key=lambda k: k != first):
        k = "XYZ"[a]
        mid, size = (getattr(b.min, k) + getattr(b.max, k)) / 2, getattr(b.size, k)
        if abs(getattr(c, k) - mid) > 1e-4 * max(size, 1.0):
            continue  # its weight lies to one side
        about = Plane(origin=[mid if j == a else 0 for j in range(3)], z_dir=[float(j == a) for j in range(3)])
        try:
            there = image(body, about=about)
            if abs((body & there).volume - vol) <= 1e-5 * vol:
                return across(a, mid)
        except Exception:  # noqa: BLE001 - a comparison the kernel cannot make proves nothing
            continue
    return None


def shape(project: Any, name: str, axis: int) -> None:
    """Hand shape NAME turned into its image across its own AXIS, about its origin. A group stays one:
    its members are turned each, so it still comes apart."""
    spec = edit.get(project, name)
    list_ = spec["ops"]
    T = across(axis)
    if spec.get("group") and all(o.get("op") == "shape" for o in list_):
        for o in list_:
            M = F.from_place(o)
            a = _along(M, T)
            body = ops.build(edit.whole(project, o["use"])["ops"], project.dir)
            own = _own(body, M, T)
            if own is None:
                if len(edit.users(project, o["use"])) > 1:
                    o["use"] = edit.copy_deep(project, o["use"])
                shape(project, o["use"], a)
                own = across(a)
            at = F.mul(T, M, own)
            edit.edit_op(project, name, o["id"], {"pos": [arrange._r(x) for x in F.origin(at)],
                                                  "rot": [arrange._r(x) for x in F.to_euler(at)]})
        for m in spec["group"].values():
            m.pop("mate", None)  # the face it was held by is on the other side now
    elif list_ and list_[-1].get("op") == "mirror" and list_[-1].get("keep") is False and list_[-1].get("plane") == PLANE[axis]:
        list_.pop()  # back as it was drawn
    else:
        edit.add_op(project, name, "mirror", {"plane": PLANE[axis], "keep": False})
    for p in (spec.get("ports") or {}).values():
        at = F.mul(T, F.from_place(p), T)
        p.update(pos=[arrange._r(x) for x in F.origin(at)], rot=[arrange._r(x) for x in F.to_euler(at)])
