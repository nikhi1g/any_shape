"""Hand-built jointed designs for the dyn tests, made the way the evaluator places nodes:
local = frame(at) * joint_motion(value) * inverse(port), with the port at the child's origin."""
from __future__ import annotations

import math

import numpy as np

from anyshape.model import Design, Node, StaticProvider
from anyshape.sim.kinematics import motion


def rot(axis: str, deg: float) -> np.ndarray:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    r = np.eye(4)
    i, j = {"x": (1, 2), "y": (2, 0), "z": (0, 1)}[axis]
    r[i, i], r[i, j], r[j, i], r[j, j] = c, -s, s, c
    return r


def pos(x: float, y: float, z: float) -> np.ndarray:
    t = np.eye(4)
    t[:3, 3] = (x, y, z)
    return t


def flat(m: np.ndarray) -> list:
    return [float(v) for v in np.asarray(m).ravel()]


def build(tree: dict, shapes: dict, name: str = "t") -> Design:
    """`tree` is {name: {"shape": key, "kind", "frame": 4x4, "joint": {...}, "children": {...},
    "mass_g": g, "meta": {...}}}; shapes maps key to a build123d shape."""
    root = Node("", name, "assembly")

    def add(parent: Node, pw: np.ndarray, spec: dict) -> None:
        for cname, s in spec.items():
            path = f"{parent.path}/{cname}" if parent.path else cname
            frame = s.get("frame", np.eye(4))
            j = s.get("joint")
            local = frame @ (motion(j["kind"], j.get("value", 0.0)) if j else np.eye(4))
            world = pw @ local
            kind = s.get("kind", "made" if "shape" in s else "assembly")
            n = Node(path, cname, kind, local=flat(local), world=flat(world),
                     shape_key=s.get("shape"), meta=dict(s.get("meta", {})),
                     joint={**j, "frame": flat(frame)} if j else None,
                     ports={k: flat(v) for k, v in s.get("ports", {}).items()})
            if "shape" in s:
                shp = shapes[s["shape"]]
                n.props = {"mass_g": s.get("mass_g", shp.volume * 1e-3), "mass_kind": "estimate",
                           "volume_mm3": shp.volume}
            parent.children.append(n)
            add(n, world, s.get("children", {}))

    add(root, np.eye(4), tree)
    return Design(None, root, StaticProvider(shapes), rev="test")
