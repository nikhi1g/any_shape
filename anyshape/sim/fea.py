"""Linear static finite element analysis of one part: gmsh tetrahedra, scikit-fem, quadratic elements.

    fea.solve(design, "bracket", fixed="bottom",
              loads=[{"force": [0, 0, -200], "on": "top"}, {"gravity": 1}])

Faces are chosen by meaning, in the design frame: `"bottom"`, `"top"`, `"xmin"`, `"xmax"`, `"ymin"`,
`"ymax"` (the facets at that extreme), `{"near": [x, y, z]}` (the whole B-rep face closest to the
point; with `"r"`, only its patch within r mm), `{"port": NAME, "r": R}` (the same at a named port), `{"plane": {"point": [...], "normal": [...]}}` or `{"plane": "z=0"}` (facets lying in it),
`{"box": [x0, y0, z0, x1, y1, z1]}` (facets inside). A list of these is their union.

Loads: `{"force": [fx, fy, fz], "on": SEL}` spread evenly over the area (N);
`{"pressure": p, "on": SEL}` pushing into the surface (MPa); `{"torque": [mx, my, mz], "on": SEL}`
about the face's centroid (N*mm), as a traction growing with the distance from the axis;
`{"gravity": k}` k times standard
gravity downward, or `{"gravity": [gx, gy, gz]}` in m/s^2.

Units: mm, N, MPa. Material from the library (`modulus_mpa`, `poisson`, `yield_mpa`,
`density_g_cm3`), or a dict with those keys. Isotropic and linear: a printed part is anisotropic
and weaker between layers, so its safety factor is an upper bound.
"""
from __future__ import annotations

import ctypes
import math
import os
import signal
import tempfile
import threading

import numpy as np

G0 = 9.80665
MAX_TETS = 20000  # ponytail: a direct sparse solve stays in seconds below this; a finer mesh needs an
# iterative solver (conjugate gradients with algebraic multigrid) as the upgrade
_GMSH = threading.Lock()  # gmsh is one global state per process
_MESHER = None  # the queue of the one thread that ever calls gmsh (see _on_mesher)
CURVATURE = (36, 24, 12)  # elements per full turn of a curved face, finest first (see mesh_part)
FDM_LAYER_FACTOR = 0.5  # estimate: strength across printed layers over strength along them


def material_props(node, material=None) -> dict:
    """`{E, nu, yield, density, key, kind}` from a dict, a library key, or the node's material."""
    m = material if material is not None else node.material
    src = m
    if isinstance(m, str):
        from ..lib import materials
        src = materials.get(m)
    if not isinstance(src, dict):
        raise ValueError(f"fea: {node.path or 'the part'} has no material; pass material=KEY or a dict")
    try:
        E = float(src["modulus_mpa"])
    except (KeyError, TypeError):
        raise ValueError(f"fea: material {m!r} has no modulus_mpa") from None
    facts = src.get("facts", {})
    kinds = {facts.get(k, {}).get("kind", "datasheet") for k in ("modulus_mpa", "yield_mpa")}
    return {"E": E, "nu": float(src.get("poisson", 0.3)), "yield": src.get("yield_mpa"),
            "density": float(src.get("density_g_cm3", 0.0)), "key": src.get("key", m if isinstance(m, str) else ""),
            "kind": "estimate" if "estimate" in kinds else "datasheet"}


def mesh_part(shape, mesh_size: float | None = None, curvature: int | None = None) -> dict:
    """Tetrahedralise a shape, or a list of shapes bonded where they touch (one conforming mesh, cut
    into fragments at their interfaces). `{p (3, n), t (4, m), part (m,), faces: {surface tag: (node
    indices, bbox)}, size, curvature}`; `part` is the index of the shape each tetrahedron belongs to.

    `curvature` is the number of elements per full turn of a curved face. By default the finest of
    `CURVATURE` that stays within `MAX_TETS`: 36 brings the edge of a hole within 1 % of Heywood's Kt
    where 12 left it 6 % low (measured 2026-12-12), but on a long round shaft it costs ten times the
    tetrahedra, so such parts step down to 24 or 12. A size asked for that would exceed the budget
    first grows (up to 2.2 times), keeping the curvature, so a finer request never resolves a hole worse.
    """
    return _on_mesher(_mesh_part, shape, mesh_size, curvature)


def _ignore_broken_pipes() -> None:
    """Undo what starting gmsh does to this process: it gives SIGPIPE its default action back, so the
    next write to a program that has ended would end this one, silently. Python ignores the signal and
    raises BrokenPipeError. Through C, as `signal.signal` works on the main thread only."""
    if hasattr(signal, "SIGPIPE"):
        libc = ctypes.CDLL(None)
        libc.signal.argtypes, libc.signal.restype = [ctypes.c_int, ctypes.c_void_p], ctypes.c_void_p
        libc.signal(signal.SIGPIPE, int(signal.SIG_IGN))


def _on_mesher(fn, *args):
    """`fn(*args)` on one thread that lives as long as the process: the only thread that calls gmsh.

    gmsh carries its own OpenMP runtime, which shuts down when the thread that first used it ends and
    leaves gmsh's locks dangling; the next `gmsh.initialize` on another thread then kills the process
    (measured 2026-12-12: a requirement that meshes runs on its own short thread, and the mesh after
    it died in `__kmpc_critical_with_hint`). A daemon thread, so a hung mesh never blocks exit."""
    global _MESHER
    from concurrent.futures import Future
    with _GMSH:
        if _MESHER is None:
            import queue
            jobs = _MESHER = queue.SimpleQueue()

            def loop():
                while True:
                    fut, f, a = jobs.get()
                    try:
                        fut.set_result(f(*a))
                    except BaseException as e:  # the caller gets it, the thread lives on
                        fut.set_exception(e)

            threading.Thread(target=loop, name="gmsh", daemon=True).start()
    fut = Future()
    _MESHER.put((fut, fn, args))
    return fut.result()


def _mesh_part(shape, mesh_size, curvature) -> dict:
    shapes = list(shape) if isinstance(shape, (list, tuple)) else [shape]
    boxes = [sh.bounding_box() for sh in shapes]
    lo = [min(getattr(b.min, a) for b in boxes) for a in "XYZ"]
    hi = [max(getattr(b.max, a) for b in boxes) for a in "XYZ"]
    dims = sorted(h - l for l, h in zip(lo, hi))
    vol = max(sum(sh.volume for sh in shapes), 1e-9)
    area = sum(sh.area for sh in shapes)
    curvs = [int(curvature)] if curvature else list(CURVATURE)
    grow = (1.0,) if mesh_size is None else (1.0, 1.3, 1.69, 2.2)
    coarse = None
    wall = 2 * vol / max(area, 1e-9)  # about the thickness of the thinnest walls that hold the volume
    thick = min(dims[0], 2 * wall)  # 2V/A is a plate's thickness but half a square bar's
    if mesh_size is None:
        # two quadratic layers through a wall when the budget allows (one reads a clamped plate's
        # bending stress 8 % low, review N23); else one, and `solve` says so
        one = min(math.dist(lo, hi) / 25, max(wall, dims[2] / 60))
        two = min(one, max(thick / 2, dims[2] / 60))
        mesh_size = two if 6 * vol / two ** 3 <= MAX_TETS else one  # 6 V/h^3: about what gmsh makes (review N23)
        coarse = one  # when small features make the two-layer mesh too big after all
    mesh_size = max(mesh_size, (6 * vol / MAX_TETS) ** (1 / 3))
    try:
        import gmsh
    except ModuleNotFoundError:
        raise ValueError("fea: this copy of Any Shape has no mesher (gmsh is GPL and does not ship in the "
                         "app), so it computes no stress or modes") from None
    from build123d import export_brep
    whole = shapes[0] if len(shapes) == 1 else _general_fuse(shapes)
    with _GMSH, tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "part.brep")
        export_brep(whole, path)
        gmsh.initialize([], readConfigFiles=False, interruptible=False)
        _ignore_broken_pipes()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("Mesh.Algorithm3D", 1)
            vols = [dt for dt in gmsh.model.occ.importShapes(path) if dt[0] == 3]
            gmsh.model.occ.synchronize()
            owner = {}  # volume tag -> part index, by which part holds the volume's centre
            if len(shapes) > 1:
                from build123d import Vector
                for _, tag in vols:
                    c = Vector(*gmsh.model.occ.getCenterOfMass(3, tag))
                    owner[tag] = next((k for k, sh in enumerate(shapes) if sh.is_inside(c)), 0)
            base = mesh_size
            steps = [(curvs[0], base * g) for g in grow] + [(c, base * grow[-1]) for c in curvs[1:]]
            if coarse and coarse > base:
                steps.append((curvs[-1], max(coarse, base)))
            for curv, mesh_size in steps:
                gmsh.option.setNumber("Mesh.CharacteristicLengthMax", mesh_size)
                gmsh.option.setNumber("Mesh.CharacteristicLengthMin", mesh_size / 4)
                gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", curv)
                gmsh.model.mesh.clear()
                gmsh.model.mesh.generate(3)
                blocks, part = [], []
                for _, tag in gmsh.model.getEntities(3):
                    types, _, conn = gmsh.model.mesh.getElements(3, tag)
                    for ty, c in zip(types, conn):
                        if ty == 4:
                            blocks.append(c.reshape(-1, 4))
                            part.append(np.full(len(blocks[-1]), owner.get(tag, 0), dtype=np.int64))
                tets = np.concatenate(blocks) if blocks else None
                if tets is None or len(tets) <= MAX_TETS:
                    break
            tags, xyz, _ = gmsh.model.mesh.getNodes()
            xyz = xyz.reshape(-1, 3)
            if tets is None or not len(tets):
                raise ValueError("fea: the mesher made no tetrahedra; is the part a closed solid?")
            used = np.unique(tets)
            index = np.full(int(tags.max()) + 1, -1, dtype=np.int64)
            index[tags.astype(np.int64)] = np.arange(len(tags))
            remap = np.full(len(tags), -1, dtype=np.int64)
            remap[index[used]] = np.arange(len(used))
            p = np.ascontiguousarray(xyz[index[used]].T)
            t = np.ascontiguousarray(remap[index[tets]].T)
            faces = {}
            for _, tag in gmsh.model.getEntities(2):
                ftags, _, _ = gmsh.model.mesh.getNodes(2, tag, includeBoundary=True)
                ids = remap[index[ftags.astype(np.int64)]]
                faces[tag] = (set(ids[ids >= 0].tolist()), gmsh.model.getBoundingBox(2, tag))
        finally:
            gmsh.finalize()
    return {"p": p, "t": t, "part": np.concatenate(part), "faces": faces, "size": mesh_size, "curvature": curv,
            "wall": thick}


def _general_fuse(shapes):
    """The parts cut into one another at their contacts so they share faces there (OCCT's general
    fuse): meshed together, they bond into one conforming mesh. gmsh's own fragment crashed on two
    touching boxes in this build (segmentation fault, 2026-12-12), so the kernel does it here."""
    from build123d import Compound
    from OCP.BOPAlgo import BOPAlgo_Builder
    b = BOPAlgo_Builder()
    for sh in shapes:
        b.AddArgument(sh.wrapped)
    b.Perform()
    if b.HasErrors():
        raise ValueError("fea: the parts could not be joined at their contacts")
    return Compound(b.Shape())


def _facets(mesh, m: dict, sel) -> np.ndarray:
    """Indices of the boundary facets a selector names."""
    if isinstance(sel, list) and sel and not isinstance(sel[0], (int, float)):
        return np.unique(np.concatenate([_facets(mesh, m, s) for s in sel]))
    bf = mesh.boundary_facets()
    xyz = mesh.p[:, mesh.facets[:, bf]]  # (3 coords, 3 vertices, nf)
    lo, hi = mesh.p.min(axis=1), mesh.p.max(axis=1)
    tol = 1e-3 * float(np.linalg.norm(hi - lo)) + 1e-6
    axes = {"x": 0, "y": 1, "z": 2}
    named = {"bottom": ("z", "min"), "top": ("z", "max"), "xmin": ("x", "min"), "xmax": ("x", "max"),
             "ymin": ("y", "min"), "ymax": ("y", "max"), "zmin": ("z", "min"), "zmax": ("z", "max")}
    if isinstance(sel, str) and sel in named:
        a, side = named[sel]
        k = axes[a]
        v = lo[k] if side == "min" else hi[k]
        keep = np.all(np.abs(xyz[k] - v) < tol, axis=0)
        if not keep.any():  # no flat face at the extreme (a ridge, a dome): the outermost face facing that way
            keep = _facing_face(mesh, m, bf, xyz, k, 1.0 if side == "max" else -1.0)
    elif isinstance(sel, dict) and "near" in sel:
        q = [float(c) for c in sel["near"]]
        nodes = _nearest_face(m, q)
        keep = np.all(np.isin(mesh.facets[:, bf], list(nodes)), axis=0)
        if sel.get("r"):  # only the patch of that face within r of the point: a motor pad, a bolt head
            d = np.linalg.norm(xyz.mean(axis=1) - np.asarray(q)[:, None], axis=0)
            patch = keep & (d <= float(sel["r"]))
            keep = patch if patch.any() else keep & (d == d[keep].min())
    elif isinstance(sel, dict) and "plane" in sel:
        pl = sel["plane"]
        if isinstance(pl, str):
            a, _, v = pl.partition("=")
            n = np.eye(3)[axes[a.strip().lower()]]
            o = n * float(v)
        else:
            n = np.asarray(pl["normal"], float)
            n = n / np.linalg.norm(n)
            o = np.asarray(pl["point"], float)
        d = np.einsum("i,ijk->jk", n, xyz - o[:, None, None])
        keep = np.all(np.abs(d) < tol, axis=0)
    elif isinstance(sel, dict) and "box" in sel:
        b = np.asarray(sel["box"], float)
        inside = np.all((xyz >= b[:3, None, None] - tol) & (xyz <= b[3:, None, None] + tol), axis=0)  # (3 vertices, nf)
        c = xyz.mean(axis=1)
        keep = inside.any(axis=0) | np.all((c >= b[:3, None] - tol) & (c <= b[3:, None] + tol), axis=0)
        # a patch: any facet with a corner or its centre in the box, so a box smaller than a facet still holds
    else:
        raise ValueError(f"fea: unknown face selector {sel!r}; use bottom, top, xmin..ymax, "
                         "{near: [x,y,z]}, {plane: ...} or {box: [...]}")
    out = bf[keep]
    if not len(out):
        box = ", ".join(f"{a} {lo[i]:.1f}..{hi[i]:.1f}" for i, a in enumerate("xyz"))
        raise ValueError(f"fea: the selector {sel!r} names no face of the part, which spans {box} in the design frame")
    return out


def _facing_face(mesh, m: dict, bf, xyz, axis: int, sign: float) -> np.ndarray:
    """Mask over `bf`: the B-rep face whose facet reaches furthest along `sign * axis` while facing it."""
    a, b, c = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    n = np.cross((b - a).T, (c - a).T).T
    inside = mesh.p[:, mesh.t[:, mesh.f2t[0, bf]]].mean(axis=1)  # owner tetrahedron centroids
    n *= np.sign(np.einsum("ij,ij->j", n, a - inside))[None, :]  # outward
    n /= np.linalg.norm(n, axis=0, keepdims=True) + 1e-30
    facing = sign * n[axis] > 0.3
    if not facing.any():
        return facing
    reach = np.where(facing, sign * xyz[axis].mean(axis=0), -np.inf)
    tri = set(mesh.facets[:, bf[int(np.argmax(reach))]].tolist())
    for nodes, _ in m["faces"].values():
        if tri <= nodes:
            return np.all(np.isin(mesh.facets[:, bf], list(nodes)), axis=0) & facing
    return facing & (reach == reach.max())


def _nearest_face(m: dict, q) -> set:
    """Node indices of the B-rep face with a mesh node closest to q."""
    best, best_d = None, math.inf
    p = m["p"]
    for tag, (nodes, _) in m["faces"].items():
        if not nodes:
            continue
        pts = p[:, list(nodes)]
        d = float(np.min(np.linalg.norm(pts - np.asarray(q)[:, None], axis=0)))
        if d < best_d - 1e-9:
            best, best_d = nodes, d
    if best is None:
        raise ValueError("fea: no face found near the point")
    lo, hi = p.min(axis=1), p.max(axis=1)
    if best_d > max(2 * m.get("size", 0.0), 0.02 * float(np.linalg.norm(hi - lo)), 2.0):
        box = ", ".join(f"{a} {lo[i]:.1f}..{hi[i]:.1f}" for i, a in enumerate("xyz"))
        raise ValueError(f"fea: the point {[round(float(c), 1) for c in q]} is {best_d:.0f} mm from the part, which "
                         f"spans {box} in the design frame")
    return best


def at_ports(design, path: str, sel):
    """A selector with `{"port": NAME, "r": R}` (or `"port:NAME"`) turned into `{"near": the port's
    place in the design frame, "r": R}`. NAME is a port of the node at `path`, or `CHILD.PORT` for a
    port of a node under it; failing both, the first part under `path` with a port of that name."""
    if isinstance(sel, list):
        return [at_ports(design, path, s) for s in sel]
    if isinstance(sel, str) and sel.startswith("port:"):
        sel = {"port": sel[5:]}
    if not (isinstance(sel, dict) and "port" in sel):
        return sel
    name = str(sel["port"])
    node, port = design.node(path), name
    if "." in name:
        child, port = name.rsplit(".", 1)
        node = design.node(f"{path.strip('/')}/{child}".strip("/"))
    if port not in (node.ports or {}):
        node = next((n for n in design.walk(node.path) if port in (n.ports or {})), None)
        if node is None:
            raise ValueError(f"fea: no port {name!r} under {path or 'the root'}")
    W = np.asarray(node.world, float).reshape(4, 4)
    P = np.asarray(node.ports[port], float).reshape(4, 4)
    out = {"near": [float(c) for c in (W @ P)[:3, 3]]}
    if sel.get("r"):
        out["r"] = float(sel["r"])
    return out


def target(design, path: str, material=None):
    """The node and its shape in the design frame. An assembly's parts are bonded where they touch:
    of one material (or with `material` given) they are fused into one body; of several, the shape is
    the list of their shapes and the node's `meta["parts"]` the list of their nodes."""
    node = design.node(path)
    if node.shape_key is not None:
        return node, design.world_shape(node)
    # made parts, and bought ones that name a material (lumber, a steel bar): bought items without one
    # (motors, boards) carry no load in the model
    leaves = [n for n in design.leaves(("made", "bought"), start=node.path)
              if n.shape_key is not None and (n.kind == "made" or n.material)]
    if not leaves:
        raise ValueError(f"fea: {node.path or 'the root'} has no parts with geometry")
    mats = {n.material for n in leaves}
    if len(mats) > 1 and material is None:  # bonded parts of several materials: one conforming mesh
        merged = type(node)(node.path, node.name, "made", meta={"parts": leaves})
        return merged, [design.world_shape(n) for n in leaves]
    body = design.world_shape(leaves[0])
    for n in leaves[1:]:
        body = body.fuse(design.world_shape(n))
    solids = body.solids()
    if len(solids) > 1:
        raise ValueError(f"fea: the parts of {node.path or 'the root'} form {len(solids)} separate bodies; "
                         "only touching parts are bonded")
    merged = type(node)(node.path, node.name, "made", material=leaves[0].material,
                        process=leaves[0].process if len({n.process for n in leaves}) == 1 else None)
    return merged, solids[0]


def _elasticity_form():
    from skfem import BilinearForm
    from skfem.helpers import ddot, sym_grad, trace

    @BilinearForm
    def form(u, v, w):  # isotropic Hooke's law with Lame parameters that vary by element
        eu, ev = sym_grad(u), sym_grad(v)
        return 2 * w.mu * ddot(eu, ev) + w.lam * trace(eu) * trace(ev)
    return form


def _one_body(mesh, where: str) -> None:
    """Parts that do not touch would float free: say so instead of a singular solve."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    nv, ne = mesh.p.shape[1], mesh.t.shape[1]
    inc = coo_matrix((np.ones(4 * ne), (mesh.t.ravel(), np.tile(np.arange(ne), 4))), shape=(nv, ne)).tocsr()
    n, _ = connected_components(inc @ inc.T, directed=False)
    if n > 1:
        raise ValueError(f"fea: the parts of {where or 'the root'} form {n} separate bodies; only touching parts are bonded")


def _lu(A):
    """Sparse LU of a symmetric stiffness matrix: symmetric mode with minimum degree ordering on
    A^T + A runs about four times faster than the default here (measured 1.8 s against 6.9 s at
    54,000 unknowns, 2026-12-12)."""
    from scipy.sparse.linalg import splu
    return splu(A.tocsc(), permc_spec="MMD_AT_PLUS_A", options={"SymmetricMode": True})


def _stress(grad, lam, mu):
    """Cauchy stress (3, 3, ...) from the displacement gradient (3, 3, ...), isotropic Hooke's law."""
    eps = 0.5 * (grad + np.swapaxes(grad, 0, 1))
    s = 2 * mu * eps
    tr_e = eps[0, 0] + eps[1, 1] + eps[2, 2]
    for i in range(3):
        s[i, i] = s[i, i] + lam * tr_e
    return s


def _vm(s):
    return np.sqrt(0.5 * ((s[0, 0] - s[1, 1]) ** 2 + (s[1, 1] - s[2, 2]) ** 2 + (s[2, 2] - s[0, 0]) ** 2)
                   + 3 * (s[0, 1] ** 2 + s[1, 2] ** 2 + s[2, 0] ** 2))


def _von_mises(grad, lam, mu):
    return _vm(_stress(grad, lam, mu))


def nodal_von_mises(mesh, basis, u, lam, mu, part=None) -> np.ndarray:
    """Von Mises stress at each element's corners (nel, 4): every element's stress evaluated at its own
    corners, the tensors averaged over the elements of the same part that share the corner, as
    averaged nodal stress is in commercial codes (stress jumps where materials meet, so parts are not
    averaged together). The quadrature points lie inside the elements, so their peak misses the
    surface where a stress concentration peaks (6 % low at a hole's edge, review N17)."""
    from skfem import Basis
    corners = np.array([[0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]])  # reference tet
    vb = Basis(mesh, basis.elem, quadrature=(corners, np.full(4, 1 / 24)))
    s = _stress(vb.interpolate(u).grad, lam, mu)  # (3, 3, nel, 4): corner j of element e is mesh.t[j, e]
    nv = mesh.p.shape[1]
    key = mesh.t.T + (0 if part is None else np.asarray(part)[:, None] * nv)  # (nel, 4)
    size = int(key.max()) + 1
    count = np.bincount(key.ravel(), minlength=size)
    avg = np.zeros((3, 3) + key.shape)
    for i in range(3):
        for j in range(i, 3):
            acc = np.bincount(key.ravel(), weights=s[i, j].ravel(), minlength=size) / np.maximum(count, 1)
            avg[i, j] = avg[j, i] = acc[key]
    return _vm(avg)


_MEMO: "OrderedDict" = None  # (geometry, setup) -> result; bounded, so the daemon does not grow
MEMO_SIZE = 32


def _memo_key(design, path, fixed, loads, mesh_size, material, curvature):
    """What the answer depends on: each loaded part's shape key, placement and material, and the setup.
    None when it cannot be told: a node without a shape key, or a test design whose shape keys are
    names rather than hashes of the geometry (`Design.of`, rev "static")."""
    if getattr(design, "rev", None) == "static":
        return None
    node = design.node(path)
    nodes = [node] if node.shape_key is not None else [
        n for n in design.leaves(("made", "bought"), start=node.path) if n.shape_key is not None and (n.kind == "made" or n.material)]
    if not nodes:
        return None
    geo = tuple((n.path, n.shape_key, tuple(round(float(x), 6) for x in n.world), str(n.material), str(n.process))
                for n in nodes)
    ports = tuple((n.path, repr(sorted((n.ports or {}).items()))) for n in design.walk(node.path))
    return geo, ports, repr(fixed), repr(loads), mesh_size, repr(material), curvature


def solve(design, path: str, fixed, loads, mesh_size: float | None = None, *, material=None,
          fields: bool = False, curvature: int | None = None) -> dict:
    """Linear static analysis of the part at `path`, placed as in the design.

    Returns `stress_peak_mpa`, `stress_at` (where), `disp_peak_mm`, `disp_at`, `yield_mpa`,
    `safety_factor`, `nodes`, `tets`, `mesh_size`, `material`, `kind`, `method`. `fields=True` adds
    `mesh` (the scikit-fem mesh), `u` (nodal displacement, 3 x n) and `vm` (element peak von Mises).
    The same question on the same geometry is answered from a bounded memo (a requirement that runs
    fea at every check pays once until the part changes).
    """
    global _MEMO
    import copy
    from collections import OrderedDict
    if _MEMO is None:
        _MEMO = OrderedDict()
    key = None if fields else _memo_key(design, path, fixed, loads, mesh_size, material, curvature)
    if key is not None and key in _MEMO:
        _MEMO.move_to_end(key)
        return copy.deepcopy(_MEMO[key])
    out = _solve(design, path, fixed, loads, mesh_size, material=material, fields=fields, curvature=curvature)
    if key is not None:
        _MEMO[key] = copy.deepcopy(out)
        while len(_MEMO) > MEMO_SIZE:
            _MEMO.popitem(last=False)
    return out


def _solve(design, path: str, fixed, loads, mesh_size: float | None = None, *, material=None,
           fields: bool = False, curvature: int | None = None) -> dict:
    from skfem import (Basis, ElementTetP1, ElementTetP2, ElementVector, FacetBasis, Functional, LinearForm,
                       MeshTet, asm, condense)
    from skfem.models.elasticity import lame_parameters, linear_elasticity

    fixed = at_ports(design, path, fixed)
    loads = [{**ld, "on": at_ports(design, path, ld["on"])} if "on" in ld else ld for ld in loads or []]
    node, shape = target(design, path, material)
    parts = node.meta.get("parts") if isinstance(shape, list) else None
    mats = [material_props(n) for n in parts] if parts else [material_props(node, material)]
    mat = mats[0]
    m = mesh_part(shape, mesh_size, curvature)
    mesh = MeshTet(m["p"], m["t"])
    e = ElementVector(ElementTetP2())
    basis = Basis(mesh, e)
    pe = m["part"] if parts else np.zeros(mesh.t.shape[1], dtype=np.int64)  # material index per tetrahedron
    if parts:
        _one_body(mesh, node.path)
    lm = np.array([lame_parameters(x["E"], x["nu"]) for x in mats])
    lam, mu = lm[pe, 0][:, None], lm[pe, 1][:, None]  # (nel, 1): broadcast over quadrature points
    if parts:
        nq = basis.X.shape[1]
        K = asm(_elasticity_form(), basis, lam=np.repeat(lam, nq, axis=1), mu=np.repeat(mu, nq, axis=1))
    else:
        K = asm(linear_elasticity(float(lm[0, 0]), float(lm[0, 1])), basis)
    fixed_facets = _facets(mesh, m, fixed)
    held_nodes = np.unique(mesh.facets[:, fixed_facets])
    f = np.zeros(basis.N)
    for ld in loads or []:
        if "gravity" in ld:
            g = ld["gravity"]
            gv = np.array([0.0, 0.0, -G0 * float(g)]) if isinstance(g, (int, float)) else np.asarray(g, float)
            if not all(x["density"] for x in mats):
                raise ValueError("fea: gravity needs the material's density")
            rho = np.array([x["density"] for x in mats])[pe] * 1e-6  # N/mm3 per (m/s2) from g/cm3

            @LinearForm
            def grav(v, w):
                return w.rho * (gv[0] * v[0] + gv[1] * v[1] + gv[2] * v[2])
            f += asm(grav, basis, rho=np.repeat(rho[:, None], basis.X.shape[1], axis=1))
            continue
        sel = _facets(mesh, m, ld.get("on"))
        if np.isin(mesh.facets[:, sel], held_nodes).all():
            raise ValueError(f"fea: the load on {ld.get('on')!r} falls on the held faces, so it would carry nothing; "
                             "move the load or the hold")
        fb = FacetBasis(mesh, e, facets=sel)
        if "force" in ld:
            F = np.asarray(ld["force"], float)
            tr = F / float(Functional(lambda w: 1.0 + 0.0 * w.x[0]).assemble(FacetBasis(mesh, ElementTetP1(), facets=sel)))

            @LinearForm
            def trac(v, w):
                return tr[0] * v[0] + tr[1] * v[1] + tr[2] * v[2]
            f += asm(trac, fb)
        elif "torque" in ld:  # N*mm about the face's centroid, linear in the distance from the axis
            Mv = np.asarray(ld["torque"], float)
            Mn = float(np.linalg.norm(Mv))
            if Mn == 0:
                continue
            ax = Mv / Mn
            p1 = FacetBasis(mesh, ElementTetP1(), facets=sel)
            A = float(Functional(lambda w: 1.0 + 0.0 * w.x[0]).assemble(p1))
            c = np.array([float(Functional(lambda w, i=i: w.x[i]).assemble(p1)) / A for i in range(3)])

            def _arm(x):
                r = [x[i] - c[i] for i in range(3)]
                return [ax[1] * r[2] - ax[2] * r[1], ax[2] * r[0] - ax[0] * r[2], ax[0] * r[1] - ax[1] * r[0]]
            Ip = float(Functional(lambda w: sum(t ** 2 for t in _arm(w.x))).assemble(p1))

            @LinearForm
            def twist(v, w):
                t = _arm(w.x)
                return Mn / Ip * (t[0] * v[0] + t[1] * v[1] + t[2] * v[2])
            f += asm(twist, fb)
        elif "pressure" in ld:
            pr = float(ld["pressure"])

            @LinearForm
            def press(v, w):
                return -pr * (w.n[0] * v[0] + w.n[1] * v[1] + w.n[2] * v[2])
            f += asm(press, fb)
        else:
            raise ValueError(f"fea: a load is force, pressure, torque or gravity, got {ld!r}")
    D = basis.get_dofs(facets=fixed_facets).all()
    A, rhs, u, free = condense(K, f, D=D)
    from . import itersolve
    u[free] = itersolve.factor(A, basis=basis, free=free).solve(rhs)  # direct LU when small, else two-level CG
    vm = _von_mises(basis.interpolate(u).grad, lam, mu)  # (nel, nqp) at the quadrature points
    vc = nodal_von_mises(mesh, basis, u, lam, mu, pe if parts else None)  # (nel, 4) at the corners
    X = np.asarray(basis.global_coordinates())  # (3, nel, nqp)
    per = []  # each material region: its peak, where, and safety factor
    for i, x in enumerate(mats):
        els = np.flatnonzero(pe == i)
        if not len(els):
            continue
        ec, cc = np.unravel_index(int(np.argmax(vc[els])), (len(els), 4))
        eq, qq = np.unravel_index(int(np.argmax(vm[els])), (len(els), vm.shape[1]))
        if vc[els[ec], cc] >= vm[els[eq], qq]:
            pk, at = float(vc[els[ec], cc]), mesh.p[:, mesh.t[cc, els[ec]]]
        else:
            pk, at = float(vm[els[eq], qq]), X[:, els[eq], qq]
        y_i = x["yield"]
        per.append({"i": i, "peak": pk, "at": at, "yield": y_i,
                    "sf": float(y_i) / pk if y_i and pk > 0 else math.inf if y_i else None})
    crit = min(per, key=lambda r: (r["sf"] is None, r["sf"] if r["sf"] is not None else -r["peak"]))
    peak, where, mat = crit["peak"], crit["at"], mats[crit["i"]]
    vn = np.zeros(mesh.p.shape[1])
    np.maximum.at(vn, mesh.t.T, vc)  # each vertex's highest corner value, for the picture and the hold test
    un = u[basis.nodal_dofs]  # (3, nverts)
    dmag = np.linalg.norm(un, axis=0)
    k = int(np.argmax(dmag))
    y = mat["yield"]
    out = {"path": node.path, "stress_peak_mpa": round(peak, 3), "stress_at": [round(float(c), 2) for c in where],
           "disp_peak_mm": round(float(dmag[k]), 5), "disp_at": [round(float(c), 2) for c in mesh.p[:, k]],
           "yield_mpa": y, "safety_factor": round(crit["sf"], 3) if crit["sf"] not in (None, math.inf) else None,
           "nodes": int(mesh.p.shape[1]), "tets": int(mesh.t.shape[1]), "mesh_size": round(m["size"], 3),
           "curvature": m["curvature"], "material": mat["key"], "material_kind": mat["kind"], "kind": "computed",
           "method": "linear static, quadratic tetrahedra (gmsh, scikit-fem), isotropic, small strain"}
    span = sorted((mesh.p.max(axis=1) - mesh.p.min(axis=1)).tolist())
    warn = []
    if peak / mat["E"] > 0.02:
        warn.append(f"peak strain about {peak / mat['E']:.2g}: beyond small strain, the stress is only indicative")
    if dmag[k] > 0.1 * span[2]:
        warn.append("displacement over 10 % of the part's length: large deflection, stiffening not modeled")
    if y and peak > float(y):
        warn.append("over yield: past this point the answer is not elastic")
    if m["size"] > 0.75 * m["wall"]:
        warn.append(f"one element through walls about {m['wall']:.2g} mm thick: bending stress there may read up to "
                    "10 % low; --converge shows how much")
    held = np.zeros(mesh.p.shape[1], bool)
    held[np.unique(mesh.facets[:, fixed_facets])] = True
    if held.any() and not held.all() and float(np.min(np.linalg.norm(mesh.p[:, held] - np.asarray(where)[:, None], axis=0))) \
            < 0.5 * m["size"]:
        off = float(vn[~held].max())
        out["stress_off_fixed_mpa"] = round(off, 3)
        if off < 0.9 * peak:
            warn.append(f"the peak sits on a fixed face, where a rigid hold overstates stress; one element off it "
                        f"the peak is {off:.3g} MPa")
    if parts:
        nv = mesh.p.shape[1]
        seen = np.zeros((len(mats), nv), bool)
        seen[np.repeat(pe, 4), mesh.t.T.ravel()] = True
        bond = seen.sum(axis=0) > 1  # vertices where two materials meet
        if bond.any() and float(np.min(np.linalg.norm(mesh.p[:, bond] - np.asarray(where)[:, None], axis=0))) \
                < 0.5 * m["size"]:
            mine = (pe == crit["i"])[:, None] & ~bond[mesh.t.T]  # this part's corners off the bond
            off = float(vc[mine].max()) if mine.any() else peak
            out["stress_off_bond_mpa"] = round(off, 3)
            if off < 0.9 * peak:
                warn.append(f"the peak sits where two materials meet, and a sharp edge of a bond overstates stress; "
                            f"one element off it the peak is {off:.3g} MPa")
        out["critical"] = parts[crit["i"]].path
        out["parts"] = [{"path": parts[r["i"]].path, "material": mats[r["i"]]["key"],
                         "stress_peak_mpa": round(r["peak"], 3),
                         "safety_factor": round(r["sf"], 3) if r["sf"] not in (None, math.inf) else None}
                        for r in per]
        out["method"] += ", parts of several materials bonded where they touch"
        node = parts[crit["i"]]
    if node.process == "fdm" and out["safety_factor"]:
        # estimate: layer bonds carry about half the in-plane strength (Ahn et al., Anisotropic material
        # properties of fused deposition modeling ABS, Rapid Prototyping Journal 8(4), 2002)
        out["safety_factor_layers"] = round(out["safety_factor"] * FDM_LAYER_FACTOR, 3)
    out["warn"] = warn
    if fields:
        out.update(mesh=mesh, u=un, vm=vm.max(axis=1), vm_nodes=vn, basis=basis, u_full=u)
    return out


def modes(design, path: str, fixed=None, n: int = 3, mesh_size: float | None = None, *, material=None) -> dict:
    """The lowest `n` natural frequencies (Hz) of the part, held at `fixed`. Free (`fixed` None), a body
    has six rigid-body modes at 0 Hz: they are left out and counted in `rigid_modes`.
    `{freqs_hz, rigid_modes, tets, mesh_size, material, kind, method}`."""
    from scipy.sparse.linalg import eigsh
    from skfem import Basis, BilinearForm, ElementTetP2, ElementVector, MeshTet, asm
    from skfem.models.elasticity import lame_parameters, linear_elasticity

    fixed = at_ports(design, path, fixed)
    node, shape = target(design, path, material)
    if isinstance(shape, list):  # ponytail: modes of bonded mixed materials need per-element mass and
        # stiffness as solve has; trigger: a mixed assembly whose resonance matters; upgrade: share solve's forms
        raise ValueError(f"fea: modes of {node.path or 'the root'}, whose parts are of several materials, are not "
                         "modeled; pass material=KEY to treat them as one")
    mat = material_props(node, material)
    if not mat["density"]:
        raise ValueError("fea: modes need the material's density")
    m = mesh_part(shape, mesh_size)
    mesh = MeshTet(m["p"], m["t"])
    basis = Basis(mesh, ElementVector(ElementTetP2()))
    lam, mu = lame_parameters(mat["E"], mat["nu"])
    rho = mat["density"] * 1e-9  # tonne/mm3: with mm, N and MPa the frequencies come out in 1/s

    @BilinearForm
    def mass(u, v, w):
        return rho * (u[0] * v[0] + u[1] * v[1] + u[2] * v[2])
    K, M = asm(linear_elasticity(lam, mu), basis), asm(mass, basis)
    keep = basis.complement_dofs(basis.get_dofs(facets=_facets(mesh, m, fixed)).all()) if fixed else np.arange(basis.N)
    from scipy.sparse.linalg import LinearOperator
    Kc, Mc = K[keep][:, keep], M[keep][:, keep]
    lu = _lu(Kc + Mc)  # the shift-invert operator for sigma = -1
    rigid = 0 if fixed else 6
    vals = eigsh(Kc, k=n + rigid, M=Mc, sigma=-1.0, which="LM", return_eigenvectors=False,
                 OPinv=LinearOperator(Kc.shape, matvec=lu.solve, dtype=float))
    f = (np.sqrt(np.clip(np.sort(vals), 0, None)) / (2 * math.pi))[rigid:]
    return {"path": node.path, "freqs_hz": [round(float(x), 2) for x in f], "rigid_modes": rigid,
            "tets": int(mesh.t.shape[1]),
            "mesh_size": round(m["size"], 3), "material": mat["key"], "material_kind": mat["kind"], "kind": "computed",
            "method": "generalized eigenproblem K x = w^2 M x, consistent mass, quadratic tetrahedra"}


def converge(design, path: str, fixed, loads, sizes=None, *, material=None, tol: float = 0.05) -> dict:
    """Solve on three meshes, from twice the default size down to it, and say whether the answers settled.

    Peak displacement converges; peak stress at a sharp re-entrant corner or at the edge of a fixed
    face does not (the elastic solution is singular there), so judge stress away from such points.
    """
    first = solve(design, path, fixed, loads, sizes[-1] if sizes else None, material=material)
    if sizes is None:
        h = first["mesh_size"]
        sizes = [2 * h, 1.41 * h, h]
    # one curvature for every run, or a budget step down on the fine mesh would coarsen it at its holes
    runs = [solve(design, path, fixed, loads, s, material=material, curvature=first["curvature"])
            for s in sizes[:-1]] + [first]
    a, b = runs[-2], runs[-1]
    dd = abs(b["disp_peak_mm"] - a["disp_peak_mm"]) / max(abs(b["disp_peak_mm"]), 1e-30)
    ds = abs(b["stress_peak_mpa"] - a["stress_peak_mpa"]) / max(abs(b["stress_peak_mpa"]), 1e-30)
    return {"path": b["path"], "runs": [{k: r[k] for k in ("mesh_size", "tets", "disp_peak_mm", "stress_peak_mpa")}
                                        for r in runs],
            "disp_change": round(dd, 4), "stress_change": round(ds, 4), "converged": dd < tol,
            "stress_converged": ds < tol, "best": b, "kind": "computed"}


def stress_png(result: dict, path, size=(1100, 700), scale: float | None = None):
    """A picture of the deformed part coloured by von Mises stress, from `solve(..., fields=True)`.

    The deformation is exaggerated so the peak displacement is 5 % of the part's size, unless
    `scale` is given. Returns the path written.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    from pathlib import Path

    mesh, u, vm = result["mesh"], result["u"], result["vm"]
    bf = mesh.boundary_facets()
    owner = mesh.f2t[0, bf]
    span = float(np.linalg.norm(mesh.p.max(axis=1) - mesh.p.min(axis=1)))
    dmax = float(np.linalg.norm(u, axis=0).max())
    k = scale if scale is not None else (0.05 * span / dmax if dmax > 0 else 0.0)
    P = mesh.p + k * u
    tris = P[:, mesh.facets[:, bf]].transpose(2, 1, 0)  # (nf, 3 vertices, 3 coords)
    vn = result.get("vm_nodes")
    vals = vn[mesh.facets[:, bf]].mean(axis=0) if vn is not None else vm[owner]
    fig = plt.figure(figsize=(size[0] / 100, size[1] / 100), dpi=100, facecolor="#22272e")
    ax = fig.add_subplot(111, projection="3d", facecolor="#22272e")
    norm = matplotlib.colors.Normalize(vmin=0.0, vmax=float(vals.max()) or 1.0)
    cmap = matplotlib.colormaps["turbo"]
    ax.add_collection3d(Poly3DCollection(tris, facecolors=cmap(norm(vals)), edgecolors="none", linewidths=0))
    lo, hi = P.min(axis=1), P.max(axis=1)
    c, r = (lo + hi) / 2, float((hi - lo).max()) / 2
    ax.set_xlim(c[0] - r, c[0] + r)
    ax.set_ylim(c[1] - r, c[1] + r)
    ax.set_zlim(c[2] - r, c[2] + r)
    ax.set_box_aspect((1, 1, 1), zoom=1.5)
    ax.view_init(elev=25, azim=-60)
    ax.set_axis_off()
    sm = matplotlib.cm.ScalarMappable(norm=norm, cmap=cmap)
    cb = fig.colorbar(sm, ax=ax, shrink=0.7, pad=0.02)
    cb.set_label("von Mises stress, MPa", color="#adbac7")
    cb.ax.tick_params(colors="#adbac7")
    sf = result.get("safety_factor")
    ax.set_title(f"{result['path']}: peak {result['stress_peak_mpa']:.3g} MPa, displacement "
                 f"{result['disp_peak_mm']:.3g} mm (shown x{k:.3g})" + (f", safety factor {sf:.3g}" if sf else ""),
                 color="#adbac7", fontsize=10)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, facecolor=fig.get_facecolor())
    plt.close(fig)
    return path
