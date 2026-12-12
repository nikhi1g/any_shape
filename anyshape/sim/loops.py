"""Closed kinematic loops. A design closes a loop where it adds the part that ends it:
`a.add("coupler", ..., close=("rocker", "pin"))` pins the coupler's port `pin` (or a point (x, y, z) in mm in the
coupler's own frame) to the part `rocker`. The tree stays a tree; the simulator holds the pin with an equality connect.

`closures(design)` lists them as (body1, body2, anchor): the bodies named as `mjcf.build` names them (the link each part
moves with) and the anchor in metres in body1's frame. `connects(design)` is their MJCF lines; `close(xml, loops)`
adds such loops to MJCF text; `gap_mm(model, data)` measures how far each held pin has opened in a running model.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from xml.sax.saxutils import quoteattr

import numpy as np

from . import kinematics as kin

SOLREF = "0.002 1"  # time constant (s) and damping ratio of a held pin; MuJoCo's default 0.02 lets a four-bar's pin open
# 5.7 mm at one turn per second, this 0.25 mm (measured, examples/four_bar, 1 ms step); below 2 steps MuJoCo clamps it


def _other(design, node, other: str):
    """The part a closure names: a sibling of `node` first, then a path from the design's root."""
    parent = node.path.rpartition("/")[0]
    for p in ([f"{parent}/{other}"] if parent else []) + [other]:
        try:
            return design.node(p)
        except KeyError:
            continue
    return design.node(other)  # raises, naming the nearest paths


def _point(node, port) -> np.ndarray:
    """A port name of `node`, or (x, y, z) mm, as a point in its own frame."""
    if isinstance(port, str):
        if port not in (node.ports or {}):
            raise ValueError(f"{node.path}: close names no port {port!r}; it has "
                             f"{', '.join(sorted(node.ports or {})) or 'none'}")
        return kin.mat(node.ports[port])[:3, 3]
    p = np.asarray(port, float).ravel()
    if p.shape != (3,) or not np.isfinite(p).all():
        raise ValueError(f"{node.path}: close wants (other_path, port name or (x, y, z) mm), got {port!r}")
    return p


def closures(design) -> list[tuple[str, str, tuple[float, float, float]]]:
    """[(body1, body2, anchor m in body1's frame)] from every node whose meta has close=(other_path, port)."""
    k = kin.structure(design)
    frames = None
    out = []
    for n in k.order:
        c = (n.meta or {}).get("close")
        if not c:
            continue
        if not isinstance(c, (list, tuple)) or len(c) != 2:
            raise ValueError(f"{n.path}: close wants (other_path, port), got {c!r}")
        o = _other(design, n, str(c[0]))
        b1, b2 = k.link_of[n.path], k.link_of[o.path]
        if b1 == b2:
            raise ValueError(f"{n.path}: closes on {o.path}, which already moves with it; nothing to close")
        frames = frames or kin.link_frames(design)
        w = kin.mat(n.world) @ [*_point(n, c[1]), 1.0]  # design frame, mm, at the built pose
        a = np.linalg.inv(frames[b1]) @ w
        out.append((b1, b2, tuple(float(v) / 1000 for v in a[:3])))
    return out


def connects(design) -> list[str]:
    """One MJCF `<connect>` per closure, named `close:<body1>`; MuJoCo puts body2's anchor where body1's is at
    `qpos0`, which `mjcf.build` makes the built pose (each joint's `ref`)."""
    out, seen = [], set()
    for b1, b2, a in closures(design):
        name = f"close:{b1}"
        while name in seen:
            name += "_"
        seen.add(name)
        out.append(f'<connect name={quoteattr(name)} body1={quoteattr(b1)} body2={quoteattr(b2)} '
                   f'solref="{SOLREF}" anchor="{" ".join(f"{v:.9g}" for v in a)}"/>')
    return out


def close(xml, loops):
    """MJCF text with one equality connect per loop; unknown bodies raise ValueError naming them."""
    root = ET.fromstring(xml)
    bodies = {b.get("name") for b in root.iter("body")}
    eq = root.find("equality")
    if eq is None:
        eq = ET.SubElement(root, "equality")
    for b1, b2, anchor in loops:
        missing = [b for b in (b1, b2) if b not in bodies]
        if missing:
            raise ValueError(f"loop closure names no body: {', '.join(missing)}")
        ET.SubElement(eq, "connect", body1=b1, body2=b2, anchor=" ".join(f"{v:g}" for v in anchor))
    return ET.tostring(root, encoding="unicode")


def gap_mm(model, data) -> dict[str, float]:
    """{name: mm} for each `close:` connect: how far apart its two anchors are now (0 is a held loop)."""
    import mujoco
    out = {}
    for e in range(model.neq):
        name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_EQUALITY, e) or ""
        if model.eq_type[e] != mujoco.mjtEq.mjEQ_CONNECT or not name.startswith("close:"):
            continue
        b1, b2 = model.eq_obj1id[e], model.eq_obj2id[e]
        p1 = data.xpos[b1] + data.xmat[b1].reshape(3, 3) @ model.eq_data[e, 0:3]
        p2 = data.xpos[b2] + data.xmat[b2].reshape(3, 3) @ model.eq_data[e, 3:6]
        out[name] = float(np.linalg.norm(p1 - p2)) * 1000
    return out
