"""Joints, rigid groups (links), degrees of freedom, forward kinematics and joint sweeps.

A movable joint (revolute, continuous, slider) turns about or slides along the Z axis of its
attachment frame `node.joint["frame"]`, given in the parent node's coordinates. Every node joined
to its parent without a movable joint belongs to the parent's rigid group, so the groups are the
links of the mechanism and the joints connect them as a tree. Reference objects take part in
clash tests where they sit, and are fixed world bodies in the exported models.

Matrices are 4x4 numpy arrays here; `Node.local` and `Node.world` are row-major lists of 16.
"""
from __future__ import annotations

import math
import weakref
from dataclasses import dataclass, field

import numpy as np

from ..model import Finding

MOVING = ("revolute", "continuous", "slider")
# A joint with several values is a serial chain of single motions in its own frame, in the order
# of its values (api.MULTI): cylindrical Rz*Tz, planar Tx*Ty*Rz, ball Rx*Ry*Rz. Each motion is a
# joint `PATH:LABEL` here, and every reader (export, simulation, sweep, inverse kinematics) sees
# single joints only; the chain composed with the built frames is exact.
ELEMENTS = {"cylindrical": (("hinge", "z", "turn"), ("slide", "z", "slide")),
            "planar": (("slide", "x", "x"), ("slide", "y", "y"), ("hinge", "z", "turn")),
            "ball": (("hinge", "x", "rx"), ("hinge", "y", "ry"), ("hinge", "z", "rz"))}
_CACHE: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()  # Design -> Kin; dies with it


def mat(m) -> np.ndarray:
    return np.asarray(m, dtype=float).reshape(4, 4)


def _to_axis(ax: str) -> np.ndarray:
    """A turn that takes Z to the axis `ax`."""
    t = np.eye(4)
    if ax == "x":
        t[:3, :3] = [[0, 0, 1], [0, 1, 0], [-1, 0, 0]]  # Ry(90)
    elif ax == "y":
        t[:3, :3] = [[1, 0, 0], [0, 0, 1], [0, -1, 0]]  # Rx(-90)
    return t


def motion(kind: str, value) -> np.ndarray:
    """The joint's own motion: a turn about Z in degrees, or a slide along Z in millimetres; for a
    joint with several values, their chain."""
    if kind in ELEMENTS:
        t = np.eye(4)
        for (typ, ax, _), v in zip(ELEMENTS[kind], value):
            a = _to_axis(ax)
            t = t @ a @ motion("slider" if typ == "slide" else "revolute", float(v)) @ a.T
        return t
    t = np.eye(4)
    if kind == "slider":
        t[2, 3] = value
    else:
        a = math.radians(value)
        c, s = math.cos(a), math.sin(a)
        t[:2, :2] = [[c, -s], [s, c]]
    return t


@dataclass
class Link:
    """A rigid group: the nodes that move together."""

    name: str
    root: str  # the jointed node that starts the group, or "" for the base
    nodes: list = field(default_factory=list)  # every path in the group, assemblies included
    leaves: list = field(default_factory=list)  # made and bought leaves: what has mass
    refs: list = field(default_factory=list)  # reference leaves that ride on this group
    parent: str | None = None  # parent link name
    joint: str | None = None  # path of the jointed node (the link's root)


@dataclass
class JointInfo:
    path: str
    kind: str
    lo: float | None
    hi: float | None
    value: float  # the pose the design was built at
    effort: float | None
    velocity: float | None
    parent: str  # path of the parent node
    frame: np.ndarray  # attachment frame in the parent node
    world: np.ndarray  # attachment frame in the design, at the built pose
    link: str  # the link this joint moves
    parent_link: str
    leader: str | None = None  # a coupled joint follows: value = ratio * leader + offset
    ratio: float = 1.0
    offset: float = 0.0

    @property
    def unit(self) -> str:
        return "mm" if self.kind == "slider" else "deg"

    def turn(self, d: float) -> np.ndarray:
        """The displacement (design frame) of moving this joint by `d` from its built value."""
        if not d:
            return np.eye(4)
        return self.world @ motion(self.kind, d) @ np.linalg.inv(self.world)

    def range(self) -> tuple[float, float]:
        if self.kind == "continuous" or self.lo is None or self.hi is None:
            return (self.value - 180.0, self.value + 180.0)
        return (self.lo, self.hi)

    def to_dict(self) -> dict:
        ax = self.world[:3, 2]
        return {"path": self.path, "kind": self.kind, "lo": self.lo, "hi": self.hi,
                "value": round(self.value, 4), "unit": self.unit, "effort": self.effort,
                "velocity": self.velocity, "link": self.link, "parent_link": self.parent_link,
                "leader": self.leader, "ratio": self.ratio if self.leader else None,
                "axis": [round(float(x), 4) for x in ax],
                "origin": [round(float(x), 3) for x in self.world[:3, 3]]}


class Kin:
    """The kinematic structure of one evaluated design. Get it with `structure(design)`.

    Each node moves with its carrier: the sibling it was placed on (`meta["on"]`, so a chain
    written as siblings is a serial chain), else its parent. A node's frame at any joint values is
    `G(node) @ world_built`, where `G` is its carrier's displacement, turned by its own joint.
    """

    def __init__(self, design):
        self.design = design
        self.parent: dict[str, str | None] = {design.root.path: None}
        self.carrier: dict[str, str | None] = {design.root.path: None}
        self.order: list = []  # every node, each after its carrier
        stack = [design.root]
        while stack:
            n = stack.pop()
            self.order.append(n)
            kids = self._sorted(n)
            stack.extend(reversed(kids))
        pose = {}
        proj = getattr(design, "project", None)
        if proj is not None and hasattr(proj, "data"):
            pose = proj.data.get("pose", {}) or {}
        self.joints: dict[str, JointInfo] = {}
        self.elements: dict[str, list[str]] = {}  # node path -> its joints (one, or one per value)
        self.links: dict[str, Link] = {"base": Link("base", "")}
        self.link_of: dict[str, str] = {}
        for node in self.order:
            c = self.carrier[node.path]
            link = self.links[self.link_of[c]] if c is not None else self.links["base"]
            j = node.joint or {}
            kind = j.get("kind")
            infos = ([self._joint(node, j, pose, link)] if node.path and kind in MOVING else
                     self._elements(node, j, pose, link) if node.path and kind in ELEMENTS else [])
            for i, info in enumerate(infos):
                name = node.path if i == len(infos) - 1 else info.path  # the last motion carries the node
                while name in self.links:
                    name += "_"
                info.parent_link = link.name
                link = Link(name, node.path, parent=link.name, joint=info.path)
                info.link = name
                self.links[name] = link
                self.joints[info.path] = info
            if infos:
                self.elements[node.path] = [x.path for x in infos]
            link.nodes.append(node.path)
            self.link_of[node.path] = link.name
            if node.is_leaf and node.kind != "hole":
                (link.refs if node.kind == "reference" else link.leaves).append(node.path)
        # links parents first, depth first: a link's subtree is a contiguous run
        kids: dict[str | None, list[str]] = {}
        for name, link in self.links.items():
            kids.setdefault(link.parent, []).append(name)
        ordered, stack = [], ["base"]
        while stack:
            name = stack.pop()
            ordered.append(name)
            stack.extend(reversed(kids.get(name, [])))
        self.links = {n: self.links[n] for n in ordered}
        self.link_kids = kids
        self._payload()
        # joint order follows the links, so parents come first
        self.joints = {self.links[n].joint: self.joints[self.links[n].joint] for n in ordered if self.links[n].joint}

    def _payload(self) -> None:
        """A reference the machine carries (a dish on a deck, a roll on its holder) is payload: it
        joins its link's leaves, with its mass. It is carried when `meta.payload` says so, when it
        rides on a moving link, when it sits on a part of the machine (`on`), or when it does not
        reach the floor. The rest (a table, a kerb, the road) stay where they are; a towed one is
        a body of its own."""
        floor = None
        for link in self.links.values():
            world = []
            for p in link.refs:
                n = self.design.node(p)
                meta = n.meta or {}
                carried = meta.get("payload")
                if meta.get("towed"):
                    carried = False
                elif carried is None and link.joint is not None:
                    carried = True
                elif carried is None and self.carrier[p] != self.parent[p]:
                    carried = self.design.node(self.carrier[p]).kind != "reference"
                elif carried is None:
                    # ponytail: "does not reach the floor" also takes a wall cabinet that nothing
                    # holds up; such a reference says `payload=False`
                    if floor is None:
                        zs = [z for x in self.design.leaves() if (z := lowest(self.design, x)) is not None]
                        floor = min(zs, default=0.0)
                    z = lowest(self.design, n)
                    carried = z is not None and z > floor + 2.0
                (link.leaves if carried else world).append(p)
            link.refs = world

    def _sorted(self, node) -> list:
        """Children of `node`, each after the sibling it sits on; records parent and carrier."""
        kids = list(node.children)
        paths = {c.path for c in kids}
        for c in kids:
            self.parent[c.path] = node.path
            on = (c.meta or {}).get("on")
            self.carrier[c.path] = on if on in paths and on != c.path else node.path
        out, done, pending = [], set(), kids
        while pending:
            rest = []
            for c in pending:
                on = self.carrier[c.path]
                if on == node.path or on in done:
                    out.append(c)
                    done.add(c.path)
                else:
                    rest.append(c)
            if len(rest) == len(pending):  # a loop of `on`: those sit on the parent
                for c in rest:
                    self.carrier[c.path] = node.path
                out += rest
                break
            pending = rest
        return out

    def _joint(self, node, j: dict, pose: dict, link: Link) -> JointInfo:
        kind = j["kind"]
        lo, hi = j.get("lo"), j.get("hi")
        value = float(pose.get(node.path, j.get("value", 0.0)))
        if kind != "continuous":
            value = min(max(value, lo if lo is not None else value), hi if hi is not None else value)
        parent = self.parent[node.path]
        pw = mat(self.design.node(parent).world)
        if "frame" in j:
            frame = mat(j["frame"])
        else:  # ponytail: without the frame, assume the child's port is its origin; core writes "frame"
            frame = mat(node.local) @ np.linalg.inv(motion(kind, value))
        return JointInfo(node.path, kind, lo, hi, value, j.get("effort"), j.get("velocity"), parent,
                         frame, pw @ frame, "", link.name, j.get("leader"), float(j.get("ratio", 1.0)),
                         float(j.get("offset", 0.0)))

    def _elements(self, node, j: dict, pose: dict, link: Link) -> list[JointInfo]:
        """A joint with several values as its chain of single motions, each in its own frame."""
        kind, els = j["kind"], ELEMENTS[j["kind"]]
        n = len(els)

        def seq(x):
            return list(x) if isinstance(x, (list, tuple)) else [x] * n
        lo, hi, built = seq(j.get("lo")), seq(j.get("hi")), seq(j.get("value", 0.0))
        try:
            vals = [float(v) for v in seq(pose.get(node.path, built))][:n]
        except (TypeError, ValueError):
            vals = [float(v) for v in built]
        vals = [min(max(v, a if a is not None else v), b if b is not None else v) for v, a, b in zip(vals, lo, hi)]
        parent = self.parent[node.path]
        pw = mat(self.design.node(parent).world)
        frame = mat(j["frame"]) if "frame" in j else mat(node.local) @ np.linalg.inv(motion(kind, vals))
        J, out, prefix = pw @ frame, [], np.eye(4)
        for (typ, ax, label), v, a, b in zip(els, vals, lo, hi):
            k = "slider" if typ == "slide" else "revolute" if a is not None and b is not None else "continuous"
            F = J @ prefix @ _to_axis(ax)
            out.append(JointInfo(f"{node.path}:{label}", k, a, b, v, j.get("effort"), j.get("velocity"), parent,
                                 np.linalg.inv(pw) @ F, F, "", link.name))
            prefix = prefix @ _to_axis(ax) @ motion(k, v) @ _to_axis(ax).T
        return out

    def joint(self, path: str) -> JointInfo:
        path = path.strip("/")
        if path not in self.joints:
            import difflib
            near = difflib.get_close_matches(path, list(self.joints), n=3)
            have = ", ".join(near or list(self.joints)[:6]) or "none"
            raise KeyError(f"no movable joint at {path!r}; joints: {have}")
        return self.joints[path]

    def carried(self, joint_path: str) -> set[str]:
        """Every node that the joint moves: its link and the links beyond it."""
        out, stack = set(), [self.joints[joint_path].link]
        while stack:
            name = stack.pop()
            out.update(self.links[name].nodes)
            stack.extend(self.link_kids.get(name, []))
        return out

    def chain(self, path: str) -> list[str]:
        """The jointed nodes that move `path`, root first: its carriers' joints."""
        out, p = [], path
        while p is not None:
            out.extend(reversed(self.elements.get(p, [])))
            p = self.carrier.get(p)
        return out[::-1]

    def coupled(self, values: dict | None) -> dict:
        """`values` with every follower set from its leader (followers of followers too)."""
        values = dict(values or {})
        for p in [p for p in values if p in self.elements and p not in self.joints]:  # PATH=[a, b, c]
            v = values.pop(p)
            for e, x in zip(self.elements[p], v if isinstance(v, (list, tuple)) else [v]):
                values.setdefault(e, float(x))
        for _ in range(len(self.joints)):
            changed = False
            for j in self.joints.values():
                if j.leader and j.leader in values and j.path not in values:
                    values[j.path] = j.ratio * float(values[j.leader]) + j.offset
                    changed = True
            if not changed:
                break
        return values

    def worlds(self, values: dict | None = None) -> dict[str, np.ndarray]:
        """Every node's frame in the design with the joints in `values` moved (others as built);
        a follower moves with its leader."""
        values = self.coupled(values)
        out: dict[str, np.ndarray] = {}
        G: dict[str | None, np.ndarray] = {None: np.eye(4)}  # each node's displacement from as built
        for node in self.order:
            g = G[self.carrier[node.path]]
            for e in self.elements.get(node.path, ()):
                if e in values:
                    info = self.joints[e]
                    g = g @ info.turn(float(values[e]) - info.value)
            G[node.path] = g
            out[node.path] = g @ mat(node.world)
        return out


def structure(design) -> Kin:
    """The joints and links of `design`, computed once and kept while the design lives."""
    k = _CACHE.get(design)
    if k is None:
        k = _CACHE[design] = Kin(design)
    return k


def joints(design) -> list[dict]:
    """Every movable joint, parents first: path, kind, limits, value, axis and origin in the design."""
    return [j.to_dict() for j in structure(design).joints.values()]


def dof(design) -> int:
    """Degrees of freedom of the mechanism: one per movable joint that follows no other (a free
    base is not counted)."""
    return sum(1 for j in structure(design).joints.values() if not j.leader)


def links(design) -> list[Link]:
    return list(structure(design).links.values())


# -- clash ----------------------------------------------------------------------------------------

def _loc(m: np.ndarray):
    from build123d import Location
    from OCP.gp import gp_Trsf
    t = gp_Trsf()
    t.SetValues(*(float(x) for x in m[:3, :4].ravel()))
    return Location(t)


_BOX: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()  # Design -> {shape_key: corners}


def _corners(design, node) -> np.ndarray | None:
    """The 8 corners of a leaf's own bounding box, in its own frame."""
    boxes = _BOX.setdefault(design, {})
    key = node.shape_key
    if key not in boxes:
        try:
            bb = design.shape(node).bounding_box()
        except Exception:  # noqa: BLE001  a leaf without geometry has no clash
            boxes[key] = None
        else:
            lo, hi = (bb.min.X, bb.min.Y, bb.min.Z), (bb.max.X, bb.max.Y, bb.max.Z)
            boxes[key] = np.array([[(lo, hi)[i][0], (lo, hi)[j][1], (lo, hi)[k][2]]
                                   for i in (0, 1) for j in (0, 1) for k in (0, 1)], float)
    return boxes[key]


_HULL: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()  # Design -> {shape_key: points}


def hull(design, node) -> np.ndarray | None:
    """The corners of a leaf's convex hull (its mesh's, own frame, mm): what the simulator collides,
    and exact for a lowest point or a wheel's radius, where a turned bounding box is not."""
    pts = _HULL.setdefault(design, {})
    key = node.shape_key
    if key not in pts:
        try:
            v = np.asarray(design.mesh(node).positions, float).reshape(-1, 3)
        except Exception:  # noqa: BLE001  no mesh: the box corners
            v = _corners(design, node)
        if v is not None and len(v) == 0:
            v = None
        if v is not None and len(v) > 64:
            try:
                from scipy.spatial import ConvexHull
                v = v[ConvexHull(v).vertices]
            except Exception:  # noqa: BLE001  flat or degenerate: keep every point
                pass
        pts[key] = v
    return pts[key]


def lowest(design, node, world: np.ndarray | None = None) -> float | None:
    """Lowest point of a leaf in the design frame (mm), from its hull."""
    v = hull(design, node) if node.shape_key else None
    if v is None:
        return None
    w = mat(node.world) if world is None else world
    return float((v @ w[2, :3] + w[2, 3]).min())


def radius(design, joint_path: str) -> float:
    """How far the joint's own link reaches from its axis (mm): a wheel's rolling radius."""
    k = structure(design)
    j = k.joints[joint_path]
    a, o = j.world[:3, 2], j.world[:3, 3]
    r = 0.0
    for p in k.links[j.link].leaves:
        n = design.node(p)
        v = hull(design, n) if n.shape_key else None
        if v is None:
            continue
        w = mat(n.world)
        x = v @ w[:3, :3].T + (w[:3, 3] - o)
        x -= np.outer(x @ a, a)
        r = max(r, float(np.sqrt((x * x).sum(axis=1).max())))
    return r


def common_volume(shape_a, shape_b) -> float:
    """Exact common volume of two placed shapes in mm^3 (0 when they only touch or are apart)."""
    # used only when the check module is absent
    try:
        return float(abs((shape_a & shape_b).volume))
    except Exception:  # noqa: BLE001  a failed boolean is reported as no overlap measured
        return 0.0


def sweep(design, joint_path: str, steps: int = 24, tol_mm3: float | None = None) -> list[Finding]:
    """Move one joint through its range and test every pair that moves relative to each other.

    Pairs are (a leaf carried by the joint, a leaf not carried by it), references included.
    Bounding boxes first, exact common volume after. One `error` Finding `sim.clash` per pair that
    collides, with the joint values where it does, and one `info` Finding `sim.sweep` with the
    clear range around the built pose.
    """
    k = structure(design)
    els = k.elements.get(joint_path.strip("/"), [])
    if len(els) > 1:  # a ball, planar or cylindrical joint: each of its motions in turn
        return [f for e in els for f in sweep(design, e, steps, tol_mm3)]
    info = k.joint(joint_path)
    if tol_mm3 is None:
        proj = design.project
        tol_mm3 = float(proj.setting("sim.clash_mm3", 1.0)) if proj is not None else 1.0
    lo, hi = info.range()
    n = max(2, int(steps))
    qs = (np.linspace(lo, hi, n, endpoint=False) if info.kind == "continuous"
          else np.linspace(lo, hi, n + 1))
    if lo <= info.value <= hi:  # the built pose is a step itself, not the step nearest it
        qs = np.unique(np.append(qs, info.value))
    moving = k.carried(info.path)
    coupled = [j.path for j in k.joints.values() if j.leader and j.path in k.coupled({info.path: 0.0})]
    for f in coupled:  # followers of this joint move with it
        moving |= k.carried(f)
    # a towed reference is pushed and pulled by the machine: it moves out of the way, it is no clash
    leaves = [x for x in design.leaves() if x.shape_key is not None and not (x.meta or {}).get("towed")]
    mov = [x for x in leaves if x.path in moving]
    sta = [x for x in leaves if x.path not in moving]
    mov = [(x, c) for x in mov if (c := _corners(design, x)) is not None]
    sta = [(x, c) for x in sta if (c := _corners(design, x)) is not None]
    if not mov or not sta:
        return [Finding("info", "sim.sweep", info.path, f"nothing to collide with; range {lo:g} to {hi:g} {info.unit}")]

    def world_boxes(items, ws=None):
        ws = ws or [mat(x.world) for x, _ in items]
        pts = np.stack([(w[:3, :3] @ c.T).T + w[:3, 3] for (_, c), w in zip(items, ws)])
        return pts.min(axis=1), pts.max(axis=1)

    try:
        from ..check.clash import judge
        from ..check.geo import common
    except ImportError:
        judge = common = None
    slo, shi = world_boxes(sta)
    A = info.world
    Ainv = np.linalg.inv(A)
    hits: dict[tuple[str, str], list] = {}
    zones: set = set()  # pairs where one is a keep-out zone (meta keepout), as the check judged
    clear = []
    st_shapes: dict[str, object] = {}
    for q in qs:
        if coupled:  # followers move too: the whole pose, coupling included
            W = k.worlds({info.path: float(q)})
            wm = [W[x.path] for x, _ in mov]
        else:
            g = A @ motion(info.kind, float(q) - info.value) @ Ainv
            wm = [g @ mat(x.world) for x, _ in mov]
        mlo, mhi = world_boxes(mov, wm)
        cand = np.argwhere(np.all(mlo[:, None, :] <= shi[None, :, :], axis=2)
                           & np.all(mhi[:, None, :] >= slo[None, :, :], axis=2))
        ok = True
        for i, j in cand:
            a, b = mov[i][0], sta[j][0]
            if b.path not in st_shapes:
                st_shapes[b.path] = design.shape(b).moved(_loc(mat(b.world)))
            sa = design.shape(a).moved(_loc(wm[i]))
            if judge is not None:  # the check owner's verdict: fasteners in holes and declared fits pass
                v, area = common(sa, st_shapes[b.path])
                verdict = judge(a, b, v, area, (*mlo[i], *mhi[i]), (*slo[j], *shi[j])) if v > tol_mm3 else None
                bad = verdict is not None
                if bad and verdict.code == "clash.keepout":
                    zones.add((a.path, b.path))
            else:
                v = common_volume(sa, st_shapes[b.path])
                bad = v > tol_mm3
            if bad:
                ok = False
                hits.setdefault((a.path, b.path), []).append((float(q), v))
        clear.append(ok)
    # the clear interval around the built pose
    i0 = int(np.argmin(np.abs(qs - info.value)))
    a = b = i0
    if clear[i0]:
        while a > 0 and clear[a - 1]:
            a -= 1
        while b < len(qs) - 1 and clear[b + 1]:
            b += 1
    out = []
    for (pa, pb), hs in hits.items():
        q1, q2 = min(h[0] for h in hs), max(h[0] for h in hs)
        vmax = max(h[1] for h in hs)
        if (pa, pb) in zones:
            out.append(Finding("error", "sim.clash", pa, f"{info.path} enters the keep-out zone {pb} at {q1:g} to {q2:g} {info.unit}",
                               value=round(vmax, 1), limit=tol_mm3, unit="mm3",
                               hint=(f"limit {info.path} to {qs[a]:g}..{qs[b]:g} {info.unit} or move the zone" if clear[i0]
                                     else "the zone holds it at the built pose already; move the zone")))
            continue
        if not clear[i0]:
            hint = "they collide at the built pose already; move one of them"
        elif a == b:
            hint = (f"clear only at the built pose: they touch there and overlap as {info.path} moves; make room, "
                    "or if one pushes the other, make the pushed one a towed reference")
        else:
            hint = f"limit {info.path} to {qs[a]:g}..{qs[b]:g} {info.unit}, or make room"
        out.append(Finding("error", "sim.clash", pa, f"hits {pb} when {info.path} is {q1:g} to {q2:g} {info.unit}",
                           value=round(vmax, 1), limit=tol_mm3, unit="mm3", hint=hint))
    span = ("not clear at the built pose" if not clear[i0] else "clear only at the built pose" if a == b
            else "clear all the way round" if info.kind == "continuous" and all(clear)
            else f"clear {qs[a]:g} to {qs[b]:g} {info.unit}")
    pairs = f"{len(hits)} pair{'' if len(hits) == 1 else 's'} collide{'s' if len(hits) == 1 else ''}"
    out.append(Finding("info", "sim.sweep", info.path,
                       f"{len(qs)} steps over {lo:g} to {hi:g} {info.unit}; {span}; {pairs}"))
    return out


# -- mass and meshes of the links -----------------------------------------------------------------

_GPROP: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()  # Design -> {shape_key: props}
DENSITY_ESTIMATE = 1.0e-3  # g/mm^3 (1 g/cm^3), estimate, used only when a leaf has no mass


def _gprop(design, node) -> tuple[float, np.ndarray, np.ndarray]:
    """Volume (mm^3), centre (own frame, mm) and inertia per unit density (mm^5) of a leaf's solid."""
    cache = _GPROP.setdefault(design, {})
    if node.shape_key not in cache:
        got = None
        try:  # the evaluator's own, kept on disk per shape key (geom): no kernel call on a rebuild
            pr = design.provider.props(node.shape_key)
            if pr.get("inertia_mm5") is not None and pr.get("com") is not None:
                got = (float(pr["volume_mm3"]), np.asarray(pr["com"], float), np.asarray(pr["inertia_mm5"], float))
        except Exception:  # noqa: BLE001  a provider without props (tests): the kernel below
            got = None
        if got is None:
            from OCP.BRepGProp import BRepGProp
            from OCP.GProp import GProp_GProps
            shape = design.shape(node)
            p = GProp_GProps()
            BRepGProp.VolumeProperties_s(getattr(shape, "wrapped", shape), p)
            c, m = p.CentreOfMass(), p.MatrixOfInertia()
            sign = -1.0 if p.Mass() < 0 else 1.0  # a reversed solid has negative volume and inertia
            got = (abs(p.Mass()), np.array([c.X(), c.Y(), c.Z()]),
                   sign * np.array([[m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)]))
        cache[node.shape_key] = got
    return cache[node.shape_key]


def leaf_mass(design, node, world: np.ndarray | None = None, guess: bool = False) -> tuple[float, np.ndarray, np.ndarray, str]:
    """Mass (g), centre of mass (design frame, mm), inertia about it (design axes, g*mm^2), kind.

    Mass is `props.mass_g` (its kind is `props.mass_kind`), else `meta.mass_g`, else the volume
    times the material's library density (times the print fill factor for fdm), else 1 g/cm^3;
    the distribution is the solid's, uniform. A reference object with none of these (a paper towel
    roll is mostly air) has mass 0 and kind `unknown`, unless `guess` asks for 1 g/cm^3.
    """
    w = mat(node.world) if world is None else world
    vol, c, inertia = _gprop(design, node)
    m = (node.props or {}).get("mass_g")
    kind = (node.props or {}).get("mass_kind") or "estimate"
    if m is None and (node.meta or {}).get("mass_g") is not None:
        m, kind = float(node.meta["mass_g"]), "datasheet"
    if m is None and node.material:
        try:  # volume times the library density; a printed part at the default fill (an estimate)
            from ..lib.materials import density_g_mm3
            fill = 0.5 if node.process == "fdm" else 1.0
            proj = getattr(design, "project", None)
            if node.process == "fdm" and proj is not None:
                fill = float(proj.setting("print.fill_factor", 0.5))
            m, kind = vol * density_g_mm3(node.material) * fill, "estimate"
        except (ImportError, KeyError, ValueError):
            m = None
    if m is None and node.kind == "reference" and not guess:
        m, kind = 0.0, "unknown"
    if m is None:
        m, kind = vol * DENSITY_ESTIMATE, "estimate"
    rho = m / vol if vol > 0 else 0.0
    r = w[:3, :3]
    return float(m), r @ c + w[:3, 3], r @ (rho * inertia) @ r.T, kind


def link_mass(design, link: Link, frame: np.ndarray, worlds: dict | None = None) -> dict:
    """Rolled-up mass of a link in its own frame: `mass_g`, `com` (mm), `inertia` (g*mm^2, about
    the com, link axes), `kind` (the weakest kind of its leaves), `unknown` (leaves of unknown mass,
    left out)."""
    ms, cs, Is, kinds = [], [], [], []
    lost = 0  # leaves of unknown mass
    for p in link.leaves:
        n = design.node(p)
        if n.shape_key is None:
            continue
        m, c, inertia, kind = leaf_mass(design, n, None if worlds is None else worlds[p])
        if kind == "unknown":
            lost += 1
            continue
        ms.append(m), cs.append(c), Is.append(inertia), kinds.append(kind)
    if not ms or sum(ms) <= 0:
        return {"mass_g": 0.0, "com": np.zeros(3), "inertia": np.zeros((3, 3)), "kind": "estimate",
                "unknown": len(link.leaves)}
    M = float(sum(ms))
    com = sum(m * c for m, c in zip(ms, cs)) / M
    tot = np.zeros((3, 3))
    for m, c, inertia in zip(ms, cs, Is):
        d = c - com
        tot += inertia + m * (d @ d * np.eye(3) - np.outer(d, d))
    inv = np.linalg.inv(frame)
    r = inv[:3, :3]
    order = ("computed", "measured", "datasheet", "estimate")
    return {"mass_g": M, "com": r @ com + inv[:3, 3], "inertia": r @ tot @ r.T,
            "kind": max(kinds, key=order.index), "unknown": lost}


def link_frames(design) -> dict[str, np.ndarray]:
    """Each link's frame in the design at the built pose: the joint frame, or the root's for the base."""
    k = structure(design)
    out = {"base": np.eye(4)}
    for j in k.joints.values():
        out[j.link] = j.world
    return out


def stl_bytes(design, node) -> bytes:
    """Binary STL of a leaf in its own frame, millimetres."""
    try:
        mesh = design.mesh(node)
        v = np.asarray(mesh.positions, np.float32).reshape(-1, 3)
        t = np.asarray(mesh.triangles, np.int64).reshape(-1, 3)
    except (ImportError, AttributeError):  # the mesh module is not there: the kernel's own tessellation
        vs, ts = design.shape(node).tessellate(0.1, 0.3)
        v = np.array([x.to_tuple() for x in vs], np.float32)
        t = np.array(ts, np.int64)
    tri = v[t]
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
    rec = np.zeros(len(t), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = nrm, tri
    return b"anyshape stl".ljust(80, b" ") + np.uint32(len(t)).tobytes() + rec.tobytes()


def mat_quat(r: np.ndarray) -> tuple[float, float, float, float]:
    """Rotation matrix to a unit quaternion (w, x, y, z)."""
    from scipy.spatial.transform import Rotation
    x, y, z, w = Rotation.from_matrix(r[:3, :3]).as_quat()
    return (float(w), float(x), float(y), float(z))


def mat_rpy(r: np.ndarray) -> tuple[float, float, float]:
    """Rotation matrix to URDF roll, pitch, yaw (fixed axes X, Y, Z) in radians."""
    import warnings
    from scipy.spatial.transform import Rotation
    with warnings.catch_warnings():  # at gimbal lock any one of the equivalent angle sets is right
        warnings.simplefilter("ignore", UserWarning)
        return tuple(float(a) for a in Rotation.from_matrix(r[:3, :3]).as_euler("xyz"))


# -- reach and inverse kinematics -----------------------------------------------------------------

def _tip(design, tip: str) -> tuple[object, np.ndarray]:
    """The tip node ("PATH" or "PATH:PORT") and the point in its own frame."""
    path, _, port = tip.partition(":")
    node = design.node(path)
    point = np.array([0.0, 0.0, 0.0, 1.0])
    if port:
        if port not in node.ports:
            raise KeyError(f"{node.path} has no port {port!r}; it has {sorted(node.ports) or 'none'}")
        point = mat(node.ports[port])[:, 3]
    return node, point


def chain_fk(design, tip: str, values: dict | None = None) -> tuple[np.ndarray, list]:
    """The tip point in the design (mm) with `values` applied, and each joint that moves it, root
    first, as (path, kind, world attachment frame at those values)."""
    k = structure(design)
    node, point = _tip(design, tip)
    values = k.coupled(values)
    g = np.eye(4)
    axes = []
    for p in k.chain(node.path):
        info = k.joints[p]
        axes.append((p, info.kind, g @ info.world))
        g = g @ info.turn(float(values.get(p, info.value)) - info.value)
    return (g @ mat(node.world) @ point)[:3], axes


def _free(k: Kin, path: str) -> tuple[str, float]:
    """The joint that drives `path` (itself, or its leader's leader ...) and d path / d that joint."""
    f, seen = 1.0, {path}
    while (lead := k.joints[path].leader) in k.joints and lead not in seen:
        f *= k.joints[path].ratio
        path = lead
        seen.add(path)
    return path, f


def _limits(info: JointInfo) -> tuple[float, float]:
    if info.kind == "continuous" or info.lo is None or info.hi is None:
        return (-math.inf, math.inf)
    return (info.lo, info.hi)


def ik(design, tip: str, target, start: dict | None = None, iters: int = 200, tol_mm: float = 0.5,
       restarts: int = 8) -> dict:
    """Joint values that bring `tip` to `target` (x, y, z in mm, design frame).

    Damped least squares on the analytic Jacobian (a x (p - o) for a turn, a for a slide), with
    the joint limits enforced at every step; from the built pose (or `start`), then from up to
    `restarts` seeded random poses when that stalls or stops short. Returns `reached`,
    `error_mm`, `values` and `iterations` (all tries).
    """
    k = structure(design)
    target = np.asarray(target, float)
    _, axes = chain_fk(design, tip)
    if not axes:
        raise ValueError(f"no movable joint between the root and {tip}")
    roots = {p: _free(k, p) for p, _, _ in axes}  # a follower's column adds into its leader's
    free = list(dict.fromkeys(r for r, _ in roots.values()))
    col = {p: i for i, p in enumerate(free)}
    def solve(q: dict) -> tuple[dict, float, int]:
        err, it = math.inf, 0
        for it in range(1, iters + 1):
            p, axes = chain_fk(design, tip, q)
            e = target - p
            err = float(np.linalg.norm(e))
            if err <= tol_mm:
                break
            J = np.zeros((3, len(free)))
            for path, kind, a in axes:
                z, o = a[:3, 2], a[:3, 3]
                r, f = roots[path]
                J[:, col[r]] += f * (z if kind == "slider" else np.cross(z, p - o) * (math.pi / 180))  # mm per unit
            JJ = J @ J.T
            lam2 = 1e-3 * np.trace(JJ) + 1e-9  # damping scaled to the arm, keeps steps sane near a singular pose
            dq = J.T @ np.linalg.solve(JJ + lam2 * np.eye(3), e)
            big = float(np.abs(dq).max())
            if big < 1e-6:  # stalled: a straight arm aimed along itself has no gradient
                break
            if big > 10.0:  # at most 10 deg or 10 mm a step: the linearization holds
                dq *= 10.0 / big
            for path, d in zip(free, dq):
                lo, hi = _limits(k.joints[path])
                q[path] = min(max(q[path] + float(d), lo), hi)
        return q, err, it

    rng = np.random.default_rng(0)  # restarts are seeded: the same question gets the same answer
    q, err, it = solve({p: float((start or {}).get(p, k.joints[p].value)) for p in free})
    total = it
    for _ in range(restarts):
        if err <= tol_mm:
            break
        q2, e2, it2 = solve({p: float(rng.uniform(*k.joints[p].range())) for p in free})
        total += it2
        if e2 < err:
            q, err = q2, e2
    it = total
    p, _ = chain_fk(design, tip, q)
    err = float(np.linalg.norm(target - p))
    return {"reached": err <= tol_mm, "error_mm": round(err, 3), "iterations": it,
            "values": {k_: round(v, 4) for k_, v in q.items()}, "point": [round(float(x), 3) for x in p]}


def reach(design, tip: str, samples: int = 2000, seed: int = 0) -> dict:
    """The workspace of `tip`: random poses within the joint limits (a seeded sample, so repeatable).

    Returns `max_mm` and `min_mm` from the first joint's axis origin, the box of reached points,
    and the joints that move the tip.
    """
    k = structure(design)
    _, axes = chain_fk(design, tip)
    if not axes:
        raise ValueError(f"no movable joint between the root and {tip}")
    rng = np.random.default_rng(seed)
    o = axes[0][2][:3, 3]
    free = list(dict.fromkeys(_free(k, p)[0] for p, _, _ in axes))  # followers follow
    pts = []
    for _ in range(int(samples)):
        v = {p: rng.uniform(*k.joints[p].range()) for p in free}
        pts.append(chain_fk(design, tip, v)[0])
    pts = np.array(pts)
    r = np.linalg.norm(pts - o, axis=1)
    return {"joints": free, "samples": int(samples), "origin": [round(float(x), 2) for x in o],
            "max_mm": round(float(r.max()), 2), "min_mm": round(float(r.min()), 2),
            "box": [round(float(x), 1) for x in (*pts.min(axis=0), *pts.max(axis=0))], "kind": "computed"}
