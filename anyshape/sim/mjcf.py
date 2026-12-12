"""MJCF (MuJoCo) model of a design: one body per rigid group, mesh geoms, joints, actuators.

SI units in the file (metres, kilograms, radians); meshes stay in millimetres with scale 0.001.
Joint `ref` is the built pose, so `qpos` reads the real joint value. Reference objects are static
world bodies. Self-collision is off (robot geoms collide with the floor and the references only):
clearance between moving parts is the sweep's job.
"""
from __future__ import annotations

import math
from pathlib import Path
from xml.sax.saxutils import quoteattr

import numpy as np

from . import kinematics as kin
from . import loops

FRICTION = 0.8  # estimate: rubber or plastic on dry concrete, 0.6 to 0.85 (Engineering ToolBox,
# "Friction and Friction Coefficients"); per part `meta.friction`, per project `sim.friction`
HOLD_DEG = 2.0  # a position actuator reaches its effort at this error
HOLD_MM = 2.0
SPEED_SLACK = 0.1  # a velocity actuator reaches its effort 10% below its target speed


def _f(*xs) -> str:
    return " ".join(f"{float(x):.9g}" for x in xs)


def _setting(design, key: str, default):
    p = getattr(design, "project", None)
    return p.setting(key, default) if p is not None else default


def name_of(design) -> str:
    p = getattr(design, "project", None)
    return (p.name if p is not None else "") or design.root.name or "design"


def _towed(design, path: str) -> bool:
    """A reference marked `towed` (meta) moves: a cart pulled by a hook, a load on a fork."""
    return bool((design.node(path).meta or {}).get("towed"))


ROLLING = 0.02  # estimate: rolling resistance of a hard cart tyre on pavement (Gillespie, "Fundamentals of
# Vehicle Dynamics", ch. 4); per towed reference `meta.rolling`. A jointed wheel rolls against it.


def _tris(stl: bytes) -> np.ndarray:
    """Triangles (k, 3, 3) of a binary STL."""
    rec = np.frombuffer(stl, dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")], offset=84)
    return rec["v"].astype(float)


def _stl(tri: np.ndarray) -> bytes:
    """Binary STL of triangles (k, 3, 3), mm."""
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
    rec = np.zeros(len(tri), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = nrm, tri
    return b"anyshape stl".ljust(80, b" ") + np.uint32(len(tri)).tobytes() + rec.tobytes()


def _axis_frame(centre, axis) -> np.ndarray:
    """A 4x4 frame at `centre` whose Z is `axis`."""
    a = np.asarray(axis, float)
    a /= np.linalg.norm(a)
    e = np.array([1.0, 0, 0]) if abs(a[0]) < 0.9 else np.array([0, 1.0, 0])
    x = e - (e @ a) * a
    x /= np.linalg.norm(x)
    f = np.eye(4)
    f[:3, :3] = np.column_stack([x, np.cross(a, x), a])
    f[:3, 3] = centre
    return f


def jointed(design, n) -> list[dict]:
    """The parts of reference `n` that turn on their own (`lib.refs.JOINTED`), each cut out of its
    mesh: `name`, `frame` (own frame of the reference, Z the axis, mm), `radius`, `width` (mm),
    `mass_g` and its `kind`, `tris` (the part's triangles in its frame); then, named None, the
    reference's other triangles (its own frame). A triangle goes with a part when its corners lie in
    the part's cylinder (0.5 mm slack). [] for a reference with no such parts."""
    from ..lib.refs import JOINTED, JOINTED_SOURCES
    rows = JOINTED.get(n.key or "", [])
    if not rows or n.shape_key is None:
        return []
    tri = _tris(kin.stl_bytes(design, n))
    left = np.ones(len(tri), bool)
    out = []
    for name, _kind, c, ax, (dia, wid), mg in rows:
        f = _axis_frame(c, ax)
        loc = (tri - f[:3, 3]) @ f[:3, :3]  # in the part's frame
        inside = ((np.abs(loc[..., 2]) <= wid / 2 + 0.5) & (np.hypot(loc[..., 0], loc[..., 1]) <= dia / 2 + 0.5)).all(axis=1)
        out.append({"name": name, "frame": f, "radius": dia / 2, "width": wid, "mass_g": float(mg),
                    "kind": JOINTED_SOURCES.get(n.key, ("estimate",))[0], "tris": loc[inside & left]})
        left &= ~inside
    return out + [{"name": None, "tris": tri[left]}]


def _split_mass(mg: float, com: np.ndarray, inertia: np.ndarray, parts: list[dict]):
    """The body's own (g, com mm, inertia g*mm^2 about it) once each part (a uniform cylinder of its
    mass about its frame's Z) is taken out of a whole of `mg`, `com`, `inertia` (one frame)."""
    def shift(d):
        return (d @ d) * np.eye(3) - np.outer(d, d)
    J = inertia + mg * shift(com)  # about the origin
    mb, mc = mg, mg * com
    for p in parts:
        m, r, w, f = p["mass_g"], p["radius"], p["width"], p["frame"]
        own = np.diag([m * (3 * r * r + w * w) / 12] * 2 + [m * r * r / 2])
        J = J - f[:3, :3] @ own @ f[:3, :3].T - m * shift(f[:3, 3])
        mb, mc = mb - m, mc - m * f[:3, 3]
    if mb <= 0:
        raise ValueError(f"the turning parts weigh {mg - mb:.0f} g, the whole only {mg:.0f} g")
    c = mc / mb
    return mb, c, J - mb * shift(c)


def _disc(design, n, m: np.ndarray) -> tuple[float, float, float] | None:
    """(radius, z0, z1) in mm when leaf `n`, placed by `m` in a link whose Z is its joint axis, is
    round about that axis (its outline across the axis fills the circle); else None. A polygonal
    mesh of a wheel rolls with a ripple and meets an edge with a facet's normal; a cylinder does not."""
    v = kin.hull(design, n)
    if v is None or len(v) < 8:
        return None
    p = v @ m[:3, :3].T + m[:3, 3]
    rho = np.hypot(p[:, 0], p[:, 1])
    r = float(rho.max())
    if r <= 0:
        return None
    try:
        from scipy.spatial import ConvexHull
        area = ConvexHull(p[:, :2]).volume  # in 2D, `volume` is the area
    except Exception:  # noqa: BLE001  flat or degenerate outline
        return None
    if area < 0.97 * math.pi * r * r:  # a 32-gon fills 99.4 %; an off-centre or square part far less
        return None
    return r, float(p[:, 2].min()), float(p[:, 2].max())


def _hung(design, k) -> list[tuple[str, float, np.ndarray]]:
    """(holding link, kg, hitch point in mm) for each hitch of each towed reference, its mass shared."""
    out = []
    for link in k.links.values():
        for p in link.refs:
            n = design.node(p)
            if not _towed(design, p):
                continue
            pts = [(kin.mat(n.world) @ [*a, 1.0])[:3] for a in hitch_points(design, n)]
            mg = float((n.meta or {}).get("mass_g") or kin.leaf_mass(design, n, guess=True)[0])
            for pt in pts:
                out.append((holder(design, pt) or link.name, mg * 1e-3 / len(pts), pt))
    return out


def holder(design, point) -> str | None:
    """The link whose part is nearest to `point` (design frame, mm): what holds a towed reference
    there (a hook on an actuator holds the handle; the frame's nose holds the axle)."""
    from scipy.spatial import ConvexHull
    k = kin.structure(design)
    best, out = math.inf, None
    for name, link in k.links.items():
        for p in link.leaves:
            x = design.node(p)
            v = kin.hull(design, x) if x.shape_key and x.kind != "reference" else None
            if v is None:
                continue
            w = kin.mat(x.world)
            pts = v @ w[:3, :3].T + w[:3, 3]
            try:  # signed distance to the hull's faces: negative inside
                eq = ConvexHull(pts).equations
                d = float((eq[:, :3] @ point + eq[:, 3]).max())
            except Exception:  # noqa: BLE001  a flat part: its nearest corner
                d = float(np.linalg.norm(pts - point, axis=1).min())
            if d < best:
                best, out = d, name
    return out


def hitch_points(design, n) -> list[np.ndarray]:
    """Where a towed reference is held, in its own frame (mm): each port named by `meta.hitch` (a
    name or a list: `["handle", "axle"]` is a hook at the handle and a nose against the axle), else
    the port it was added by (`meta.port`), else its origin. One point is a ball joint; two hold it
    like a hinge."""
    names = (n.meta or {}).get("hitch") or (n.meta or {}).get("port")  # else the port it was added by
    names = [names] if isinstance(names, str) else list(names or [])
    bad = [x for x in names if x not in (n.ports or {})]
    if bad:
        raise ValueError(f"{n.path}: hitch names no port {', '.join(map(repr, bad))}; "
                         f"it has {', '.join(sorted(n.ports or {})) or 'none'}")
    if names:
        return [kin.mat(n.ports[x])[:3, 3] for x in names]
    k = kin.structure(design)
    parent = design.node(k.parent[n.path])
    hw = kin.mat(parent.world) @ kin.mat(n.joint["frame"]) if (n.joint or {}).get("frame") else kin.mat(n.world)
    return [(np.linalg.inv(kin.mat(n.world)) @ hw[:, 3])[:3]]


def base_mode(design, base: str = "auto") -> bool:
    """True when the base is free: `base` free|fixed, or auto (free when any joint is continuous)."""
    base = _setting(design, "sim.base", base) if base == "auto" else base
    if base == "auto":
        k = kin.structure(design)
        return any(j.kind == "continuous" for j in k.joints.values()) or not k.joints
    return base == "free"


def axis_inertias(design, masses: dict, frames: dict) -> dict[str, float]:
    """Inertia (kg*m^2, or kg for a slider) that each joint carries about its axis, at the built pose.

    Links are listed parents first, depth first, so a link's subtree is a contiguous run.
    """
    k = kin.structure(design)
    names = list(k.links)
    idx = {n: i for i, n in enumerate(names)}
    size = [1] * len(names)
    for n in reversed(names):
        p = k.links[n].parent
        if p is not None:
            size[idx[p]] += size[idx[n]]
    M = np.array([masses[n]["mass_g"] for n in names]) * 1e-3
    C = np.array([frames[n][:3, :3] @ masses[n]["com"] + frames[n][:3, 3] for n in names]) * 1e-3
    I = np.array([frames[n][:3, :3] @ masses[n]["inertia"] @ frames[n][:3, :3].T for n in names]) * 1e-9
    out = {}
    for j in k.joints.values():
        sl = slice(idx[j.link], idx[j.link] + size[idx[j.link]])
        if j.kind == "slider":
            out[j.path] = float(M[sl].sum())
        else:
            a, o = j.world[:3, 2], j.world[:3, 3] * 1e-3
            r = np.cross(C[sl] - o, a)
            out[j.path] = float(np.einsum("i,nij,j->", a, I[sl], a) + (M[sl] * (r * r).sum(axis=1)).sum())
    return out


def _slabs(design, n, count: int = 6, ratio: float = 1.3) -> list[bytes]:
    """Binary STLs (own frame, mm) of the convex hulls of `count` slabs of a part cut along its longest
    axis, when its hull's volume is above `ratio` times its own; [] for a part close to convex."""
    # ponytail: slabs along one axis, not a convex decomposition: a part concave along that axis (a
    # tube lying along it) still collides as its hull, and so does a mesh that is not closed. Trigger:
    # a block or a support the geometry does not explain. Upgrade: a convex decomposition (CoACD).
    # A slab's hull is the hull of the corners inside it and of the points where the mesh's edges
    # cross its two planes: exact, and with no slicer (trimesh's needs shapely, not installed).
    try:
        import io

        import trimesh
        tm = trimesh.load(io.BytesIO(kin.stl_bytes(design, n)), file_type="stl")
        if not tm.is_volume or tm.volume <= 0 or tm.convex_hull.volume <= ratio * tm.volume:
            return []
        lo, hi = tm.bounds
        ax = int(np.argmax(hi - lo))
        cuts = np.linspace(lo[ax], hi[ax], count + 1)
        v = tm.vertices
        a, b = v[tm.edges_unique[:, 0]], v[tm.edges_unique[:, 1]]

        def crossing(t):
            k = (np.minimum(a[:, ax], b[:, ax]) < t) & (np.maximum(a[:, ax], b[:, ax]) > t)
            f = (t - a[k, ax]) / (b[k, ax] - a[k, ax])
            return a[k] + f[:, None] * (b[k] - a[k])

        out = []
        for t0, t1 in zip(cuts[:-1], cuts[1:]):
            p = np.vstack([v[(v[:, ax] >= t0) & (v[:, ax] <= t1)], crossing(t0), crossing(t1)])
            if len(p) < 4 or np.linalg.matrix_rank(p - p[0], tol=1e-6 * float(np.ptp(v))) < 3:
                continue  # nothing in this slab, or only a face that ends on its plane
            h = trimesh.convex.convex_hull(p)
            if h.volume > 1e-3 * tm.volume:
                out.append(h.export(file_type="stl"))
        return out
    except Exception:  # noqa: BLE001  no trimesh or a degenerate mesh: the part's own hull
        return []


def build(design, *, base: str = "auto", lift_mm: float = 1.0, mesh_dir: str = "meshes",
          gravity=(0.0, 0.0, -9.80665), timestep: float = 0.001, reserve: float = 1.0) -> tuple[str, dict, dict]:
    """The MJCF text, its mesh files `{relative path: bytes}`, and facts about the model.

    The scene is shifted up so the lowest part sits `lift_mm` above the floor (z = 0).
    `reserve` multiplies every actuator's force limit (sizing runs use a large one).
    """
    k = kin.structure(design)
    frames = kin.link_frames(design)
    masses = {n: kin.link_mass(design, l, frames[n]) for n, l in k.links.items()}
    free = base_mode(design, base)
    project = name_of(design)
    fr_default = float(_setting(design, "sim.friction", FRICTION))

    # lowest point of the scene at the built pose, from the leaves' own boxes
    zs, zr = [], []  # lowest points of every leaf, and of the machine's own leaves
    for n in design.leaves():
        z = kin.lowest(design, n)
        if z is not None:
            zs.append(z)
            if n.kind != "reference":
                zr.append(z)
    scene = min(zs) if zs else 0.0
    # as built, the scene's lowest point sits `lift_mm` up; lifted higher (a drop), the machine's
    # lowest point is at `lift_mm` and the references stay on the ground
    ground = min(lift_mm, 1.0) - scene
    shift = ground if lift_mm <= 1.0 else lift_mm - (min(zr) if zr else scene)
    up = kin.mat(kin.motion("slider", shift))  # a shift along design Z
    up_ref = kin.mat(kin.motion("slider", ground))

    assets, mesh_names, files = [], {}, {}

    def mesh(n) -> str:
        if n.shape_key not in mesh_names:
            nm = f"m{len(mesh_names)}"
            fn = f"{mesh_dir}/{project}-{n.path.replace('/', '-')}.stl"
            mesh_names[n.shape_key] = nm
            files[fn] = kin.stl_bytes(design, n)
            assets.append(f'<mesh name="{nm}" file={quoteattr(fn)} scale="0.001 0.001 0.001"/>')
        return mesh_names[n.shape_key]

    def part_mesh(n, part: str, tris: np.ndarray) -> str:
        """A piece of a leaf's mesh (a jointed part, or what is left without them), in its own frame."""
        key = (n.shape_key, part)
        if key not in mesh_names:
            nm = f"m{len(mesh_names)}"
            fn = f"{mesh_dir}/{project}-{n.path.replace('/', '-')}-{part}.stl"
            mesh_names[key] = nm
            files[fn] = _stl(tris)
            assets.append(f'<mesh name="{nm}" file={quoteattr(fn)} scale="0.001 0.001 0.001"/>')
        return mesh_names[key]

    slab_names: dict = {}

    def slabs(n) -> list[str]:
        if n.shape_key not in slab_names:
            slab_names[n.shape_key] = []
            for i, b in enumerate(_slabs(design, n)):
                nm, fn = f"h{len(assets)}", f"{mesh_dir}/{project}-{n.path.replace('/', '-')}-hull{i}.stl"
                files[fn] = b
                assets.append(f'<mesh name="{nm}" file={quoteattr(fn)} scale="0.001 0.001 0.001"/>')
                slab_names[n.shape_key].append(nm)
        return slab_names[n.shape_key]

    def geoms(link: kin.Link, frame: np.ndarray, ind: str, robot: bool) -> list[str]:
        # the simulator collides each mesh as its convex hull; a part far from convex collides as the
        # hulls of its slabs instead (`_slabs`), and its mesh is then only seen
        out = []
        inv = np.linalg.inv(frame)
        spins = robot and link.joint is not None and k.joints[link.joint].kind == "continuous"
        for p in (link.leaves if robot else [r for r in link.refs if not _towed(design, r)]):
            n = design.node(p)
            if n.shape_key is None or kin.hull(design, n) is None:  # no geometry (an empty part): nothing to collide
                continue
            m = inv @ kin.mat(n.world)
            mu = float((n.meta or {}).get("friction", fr_default))
            col = 'contype="1" conaffinity="2"' if robot else 'contype="2" conaffinity="1"'
            fr = f'friction="{_f(mu, 0.005, 0.0001)}"'
            disc = _disc(design, n, m) if spins else None
            if disc is not None:  # a round part on a spinning joint rolls on a true cylinder about the axis
                r, z0, z1 = disc
                out.append(f'{ind}<geom name={quoteattr(p + ":roll")} type="cylinder" size="{_f(r / 1000, (z1 - z0) / 2000)}" '
                           f'pos="0 0 {(z0 + z1) / 2000:.9g}" {fr} {col}/>')
                col = 'contype="0" conaffinity="0" group="1"'  # the mesh is then only seen
            at = f'pos="{_f(*m[:3, 3] / 1000)}" quat="{_f(*kin.mat_quat(m))}"'
            hulls = slabs(n) if disc is None else []
            for i, h in enumerate(hulls):
                out.append(f'{ind}<geom name={quoteattr(f"{p}:hull{i}")} type="mesh" mesh="{h}" {at} {fr} {col}/>')
            if hulls:
                col = 'contype="0" conaffinity="0" group="1"'
            out.append(f'{ind}<geom name={quoteattr(p)} type="mesh" mesh="{mesh(n)}" {at} {fr} {col}/>')
        return out

    inertias = axis_inertias(design, masses, frames)
    loaded = dict(inertias)  # with the towed loads that hang on each joint: damping only, so the
    # stiffness stays the link's own (a compliant hold, as tyres and a lead screw give) and does not ring
    for lk, kg, at in _hung(design, k):
        for j in k.joints.values():
            if lk in k.carried(j.path) or lk == j.link:
                if j.kind == "slider":
                    loaded[j.path] += kg
                else:
                    r = np.cross(at - j.world[:3, 3], j.world[:3, 2]) * 1e-3
                    loaded[j.path] += kg * float(r @ r)
    w_max = 0.2 / timestep  # rad/s: a position loop stiffer than this would not be stable at this step
    actuators, act_info = [], {}
    children: dict[str | None, list[str]] = {}
    for name, link in k.links.items():
        children.setdefault(link.parent, []).append(name)

    def body(name: str, parent_frame: np.ndarray, depth: int) -> list[str]:
        link = k.links[name]
        frame = frames[name]
        ind = "  " * depth
        rel = np.linalg.inv(parent_frame) @ frame
        out = [f'{ind}<body name={quoteattr(name)} pos="{_f(*rel[:3, 3] / 1000)}" quat="{_f(*kin.mat_quat(rel))}">']
        m = masses[name]
        moving = link.joint is not None or (name == "base" and free)
        if m["mass_g"] > 0 or moving:
            # ponytail: 1 g for a massless moving link, 1 mg between the motions of a ball or planar joint
            least = 1.0 if link.leaves or link.name == link.root else 1e-3
            mass = max(m["mass_g"], least) * 1e-3
            inertia = m["inertia"] * 1e-9 if m["mass_g"] > 0 else np.eye(3) * least * 1e-9
            out.append(f'{ind}  <inertial pos="{_f(*m["com"] / 1000)}" mass="{mass:.6g}" fullinertia="'
                       f'{_f(inertia[0, 0], inertia[1, 1], inertia[2, 2], inertia[0, 1], inertia[0, 2], inertia[1, 2])}"/>')
        if name == "base" and free:
            out.append(f'{ind}  <freejoint name="base"/>')
        if link.joint is not None:
            j = k.joints[link.joint]
            slide = j.kind == "slider"
            conv = (lambda v: v / 1000) if slide else math.radians
            attrs = f'name={quoteattr(j.path)} type="{"slide" if slide else "hinge"}" axis="0 0 1" ref="{conv(j.value):.9g}"'
            if j.kind != "continuous" and j.lo is not None and j.hi is not None:
                attrs += f' range="{conv(j.lo):.9g} {conv(j.hi):.9g}"'
            damping = float(_setting(design, "sim.damping", 0.0))
            out.append(f'{ind}  <joint {attrs} damping="{damping:.6g}"/>')
            if j.effort and not j.leader:  # a follower is moved by its coupling, never by a motor
                e = float(j.effort)
                ia = max(inertias[j.path], 1e-9)
                if j.kind == "continuous":
                    if j.velocity:
                        kv = e / (SPEED_SLACK * math.radians(j.velocity))
                        actuators.append(f'<velocity name={quoteattr(j.path)} joint={quoteattr(j.path)} kv="{kv:.6g}" '
                                         f'forcerange="{-e * reserve:.6g} {e * reserve:.6g}"/>')
                        act_info[j.path] = "velocity"
                    else:
                        actuators.append(f'<motor name={quoteattr(j.path)} joint={quoteattr(j.path)} '
                                         f'ctrlrange="{-e:.6g} {e:.6g}"/>')
                        act_info[j.path] = "motor"
                else:
                    kp = min(e / (HOLD_MM / 1000 if slide else math.radians(HOLD_DEG)), ia * w_max ** 2)
                    kv = 2 * math.sqrt(kp * max(loaded[j.path], ia))  # critical damping at the built pose
                    actuators.append(f'<position name={quoteattr(j.path)} joint={quoteattr(j.path)} kp="{kp:.6g}" '
                                     f'kv="{kv:.6g}" forcerange="{-e * reserve:.6g} {e * reserve:.6g}"/>')
                    act_info[j.path] = "position"
        out += geoms(link, frame, ind + "  ", True)
        for c in children.get(name, []):
            out += body(c, frame, depth + 1)
        out.append(f"{ind}</body>")
        return out

    tree = body("base", np.linalg.inv(up), 2)
    refs, hitches = [], []
    towed = {}  # towed body -> its mass (g) and kind, and those of its turning parts
    for name, link in k.links.items():
        if link.refs:
            refs += geoms(link, np.linalg.inv(up_ref), "    ", False)
        for p in link.refs:
            if not _towed(design, p):
                continue
            # a towed reference: a free body with its own mass, hitched to the link that carries it
            # by a ball joint where it attaches; it meets the floor and fixed references, not the machine.
            # Its parts in lib.refs.JOINTED (a cart's wheels) are child bodies on hinges, cut out of its
            # mesh and its mass, each rolling on a true cylinder against `meta.rolling` (else ROLLING)
            n = design.node(p)
            w = up @ kin.mat(n.world)
            m0, com, inertia, kind = kin.leaf_mass(design, n, np.eye(4), guess=True)  # a free body needs a mass
            mg = float((n.meta or {}).get("mass_g", m0))
            inertia = inertia * (mg / max(m0, 1e-9))
            mu = float((n.meta or {}).get("friction", fr_default))
            parts = jointed(design, n)
            turning = parts[:-1]
            if turning:
                mg, com, inertia = _split_mass(mg, com, inertia, turning)
            geom = part_mesh(n, "body", parts[-1]["tris"]) if turning else mesh(n)
            inertia = inertia * 1e-9
            refs += [f'    <body name={quoteattr("ref:" + p)} pos="{_f(*w[:3, 3] / 1000)}" quat="{_f(*kin.mat_quat(w))}">',
                     '      <freejoint/>',
                     f'      <inertial pos="{_f(*com / 1000)}" mass="{mg / 1000:.9g}" fullinertia="'
                     f'{_f(inertia[0, 0], inertia[1, 1], inertia[2, 2], inertia[0, 1], inertia[0, 2], inertia[1, 2])}"/>',
                     f'      <geom name={quoteattr(p)} type="mesh" mesh="{geom}" friction="{_f(mu, 0.005, 0.0001)}" '
                     'contype="4" conaffinity="2"/>']
            crr = float((n.meta or {}).get("rolling", ROLLING))
            order = ("computed", "measured", "datasheet", "estimate")  # what is left is as weak as the weakest
            kind = max([(n.meta or {}).get("mass_kind") or kind, *(q["kind"] for q in turning)],
                       key=lambda x: order.index(x) if x in order else len(order))
            towed["ref:" + p] = {"mass_g": round(mg, 3), "kind": kind,
                                 "parts": {f"ref:{p}/{q['name']}": {"mass_g": q["mass_g"], "kind": q["kind"]} for q in turning}}
            for q in turning:
                r, hw, mw = q["radius"], q["width"] / 2, q["mass_g"]
                ixx, izz = mw * (3 * r * r + 4 * hw * hw) / 12 * 1e-9, mw * r * r / 2 * 1e-9
                nm = f"ref:{p}/{q['name']}"
                refs += [f'      <body name={quoteattr(nm)} pos="{_f(*q["frame"][:3, 3] / 1000)}" '
                         f'quat="{_f(*kin.mat_quat(q["frame"]))}">',
                         f'        <inertial pos="0 0 0" mass="{mw / 1000:.9g}" diaginertia="{_f(ixx, ixx, izz)}"/>',
                         f'        <joint name={quoteattr(nm)} type="hinge" axis="0 0 1"/>',
                         f'        <geom name={quoteattr(nm + ":roll")} type="cylinder" size="{_f(r / 1000, hw / 1000)}" '
                         f'friction="{_f(fr_default, 0.005, crr * r / 1000)}" condim="6" contype="4" conaffinity="2"/>']
                if len(q["tris"]):
                    refs.append(f'        <geom name={quoteattr(nm)} type="mesh" mesh="{part_mesh(n, q["name"], q["tris"])}" '
                                'contype="0" conaffinity="0" group="1"/>')
                refs.append('      </body>')
            refs.append('    </body>')
            for i, anchor in enumerate(hitch_points(design, n)):
                held = holder(design, (kin.mat(n.world) @ [*anchor, 1.0])[:3]) or name
                hitches.append(f'<connect name={quoteattr(f"hitch:{p}" + (f":{i}" if i else ""))} '
                               f'body1={quoteattr("ref:" + p)} body2={quoteattr(held)} anchor="{_f(*anchor / 1000)}"/>')
    # the controls that hold the built pose: `mj_resetDataKeyframe(model, data, 0)` applies them
    hold = [0.0 if kind != "position" else
            (k.joints[p].value / 1000 if k.joints[p].kind == "slider" else math.radians(k.joints[p].value))
            for p, kind in act_info.items()]
    # a follower: f - f0 = a0 + ratio (l - l0) about the built values (the joints' refs), in SI
    equalities = list(hitches) + loops.connects(design)  # closed loops: close=(other_path, port)
    for j in k.joints.values():
        if j.leader and j.leader in k.joints:
            lead = k.joints[j.leader]
            si = lambda jj, v: v / 1000 if jj.kind == "slider" else math.radians(v)  # noqa: E731
            r = j.ratio * si(j, 1.0) / si(lead, 1.0)
            a0 = si(j, j.ratio * lead.value + j.offset - j.value)
            equalities.append(f'<joint name={quoteattr("couple:" + j.path)} joint1={quoteattr(j.path)} '
                              f'joint2={quoteattr(lead.path)} polycoef="{_f(a0, r, 0, 0, 0)}"/>')
    g = _f(*gravity)
    xml = "\n".join([
        f'<mujoco model={quoteattr(project)}>',
        '  <compiler angle="radian" inertiafromgeom="false" autolimits="true"/>',
        f'  <option timestep="{timestep:.6g}" gravity="{g}" cone="elliptic" integrator="implicitfast"/>',
        '  <asset>', *("    " + a for a in assets), '  </asset>',
        '  <worldbody>',
        '    <geom name="sim:floor" type="plane" size="0 0 1" contype="2" conaffinity="1" friction="0.0001 0.005 0.0001"/>',
        *refs, *tree,
        '  </worldbody>',
        *(['  <equality>', *("    " + e for e in equalities), '  </equality>'] if equalities else []),
        '  <actuator>', *("    " + a for a in actuators), '  </actuator>',
        *(['  <keyframe>', f'    <key name="built" ctrl="{_f(*hold)}"/>', '  </keyframe>'] if hold else []),
        '</mujoco>', ""])
    info = {"free": free, "shift_mm": shift, "actuators": act_info, "links": list(k.links),
            "joints": list(k.joints), "masses": masses, "frames": frames, "towed": towed}
    return xml, files, info


def export(design, out=None) -> Path:
    """Write `<project>.xml` and its meshes into `out` (default `out/sim/` of the project)."""
    xml, files, _ = build(design)
    return _write(design, out, "xml", xml, files)


def _write(design, out, ext: str, text: str, files: dict) -> Path:
    name = name_of(design)
    if out is None:
        p = getattr(design, "project", None)
        out = (p.out if p is not None else Path("out")) / "sim"
    out = Path(out)
    path = out if out.suffix == f".{ext}" else out / f"{name}.{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    for rel, data in files.items():
        f = path.parent / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    path.write_text(text)
    return path
