"""Mass properties, distances, and what a clicked face or edge is.

    shape_props(shape) -> dict    one shape in its own frame; the provider keeps it per shape key
    fill(design)                  `Node.props` of every node (docs/design.md 3, "Node.props")
    distance(a, b) -> float       the gap between two shapes; 0 when they touch or overlap
    nearest(a, b), overlap(a, b)  the closest points; the volume two shapes share
    section(shape, "z", 10)       the cut at a plane: area, centroid, second moments of area
    describe(shape, face=N)       plane, cylinder, radius, normal, centre, wall behind it, length, ...

Mass of a leaf, first that applies: a mass stated in its metadata or given to buy(); the slicer's
grams for a printed part sliced at today's settings (fab.printing.sliced); volume times the
library density, times settings.print.fill_factor for fdm. Assemblies roll up placed parts;
items with no place weigh apart in `loose_g`; references count for nothing.

Volumes, areas and inertias come from the kernel's exact integration over the B-rep (not the
mesh). Units: mm, mm2, mm3, g; inertia per unit density in mm5 (times g/mm3 gives g*mm2).
"""
from __future__ import annotations

import math
import weakref
from collections import OrderedDict
from typing import Any

import numpy as np

PROPS_VERSION = 2  # of what shape_props returns; a cache of it keyed by shape alone goes stale when this changes
KIND_ORDER = ("measured", "computed", "datasheet", "estimate")  # strongest first
FILL_DEFAULT = 0.5  # settings.print.fill_factor: share of a printed part's volume that is plastic
_TINY = 1e-9


def _w(shape: Any) -> Any:
    return getattr(shape, "wrapped", shape)


RATIONAL_EPS = 1e-5  # of the volume: what the kernel integrates to on the faces `_open` names


def _open(w: Any) -> Any | None:
    """W with its closed faces cut in two, when a face is a rational spline (a stretched cylinder or ball), else
    None. On those the kernel's plain integral is off by up to 1 % and its box can miss a side of a closed face."""
    from OCP.BRep import BRep_Tool
    from OCP.Geom import Geom_BSplineSurface
    from OCP.ShapeUpgrade import ShapeUpgrade_ShapeDivideClosed
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    ex = TopExp_Explorer(w, TopAbs_FACE)
    while ex.More():
        s = BRep_Tool.Surface_s(TopoDS.Face(ex.Current()))
        if isinstance(s, Geom_BSplineSurface) and (s.IsURational() or s.IsVRational()):
            cut = ShapeUpgrade_ShapeDivideClosed(w)
            cut.SetNbSplitPoints(1)
            cut.Perform()
            return cut.Result() or w
        ex.Next()
    return None


# -- one shape --------------------------------------------------------------------------------------
def shape_props(shape: Any) -> dict:
    """`volume_mm3`, `area_mm2`, `bbox`, `size`, `com`, `inertia_mm5` (about the centre of mass, the
    shape's axes, per unit density), `faces`, `edges`, `solids`. Plain JSON values."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SOLID
    w = _w(shape)
    if w is None or w.IsNull():
        return {"volume_mm3": 0.0, "area_mm2": 0.0, "bbox": None, "size": None, "com": None,
                "inertia_mm5": None, "faces": 0, "edges": 0, "solids": 0}
    vp, sp = GProp_GProps(), GProp_GProps()
    spline = _open(w)
    if spline is None:
        BRepGProp.VolumeProperties_s(w, vp)
        BRepGProp.SurfaceProperties_s(w, sp)
    else:
        BRepGProp.VolumeProperties_s(spline, vp, RATIONAL_EPS)
        BRepGProp.SurfaceProperties_s(spline, sp, RATIONAL_EPS)
    vol, area = vp.Mass(), sp.Mass()
    sign = -1.0 if vol < 0 else 1.0  # a solid whose faces point inward integrates negative
    vol, area = abs(vol), abs(area)
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(w if spline is None else spline, box, False, False)
    bbox = None if box.IsVoid() else [*_xyz(box.CornerMin()), *_xyz(box.CornerMax())]
    if vol > _TINY:
        com, m = _xyz(vp.CentreOfMass()), vp.MatrixOfInertia()
        inertia = [[sign * m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)]
    else:  # a sheet or a wire: the centre of its area, else of its length, else of its box
        inertia = None
        if area > _TINY:
            com = _xyz(sp.CentreOfMass())
        else:
            lp = GProp_GProps()
            BRepGProp.LinearProperties_s(w, lp)
            if lp.Mass() > _TINY:
                com = _xyz(lp.CentreOfMass())
            else:
                com = None if bbox is None else [(bbox[i] + bbox[i + 3]) / 2 for i in range(3)]
    return {"volume_mm3": vol, "area_mm2": area, "bbox": bbox,
            "size": None if bbox is None else [bbox[3] - bbox[0], bbox[4] - bbox[1], bbox[5] - bbox[2]],
            "com": com, "inertia_mm5": inertia, "faces": _count(w, TopAbs_FACE),
            "edges": _count(w, TopAbs_EDGE), "solids": _count(w, TopAbs_SOLID)}


def _count(w: Any, kind: Any) -> int:
    """Distinct sub-shapes of a kind, as build123d's faces() and edges() count them."""
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IMap
    from OCP.TopExp import TopExp
    found = IMap()
    TopExp.MapShapes_s(w, kind, found)
    return found.Extent()


# -- the design -------------------------------------------------------------------------------------
def fill(design: Any) -> None:
    """Write `Node.props` on every node: leaves from their shape, assemblies rolled up.

    A leaf that cannot be measured gets a `warn` Finding `build.measure` and keeps what is known;
    the rest of the tree is still filled. Identical parts are measured once (per shape key)."""
    from ..model import Finding
    per_key = getattr(design.provider, "props", None)
    local: dict = {}

    failed: set = set()  # shape keys that could not be measured: one finding per part, not per copy

    def props_of(node: Any) -> dict | None:
        if node.shape_key in failed:
            return None
        try:
            if per_key is not None:
                return per_key(node.shape_key)
            if node.shape_key not in local:
                local[node.shape_key] = shape_props(design.shape(node))
            return local[node.shape_key]
        except Exception as e:  # noqa: BLE001 -- one bad shape must not lose the others
            failed.add(node.shape_key)
            design.findings.append(Finding("warn", "build.measure", node.path, f"{type(e).__name__}: {e}"))
            return None

    proj = getattr(design, "project", None)
    try:
        fill_factor = float(proj.setting("print.fill_factor", FILL_DEFAULT)) if proj is not None else FILL_DEFAULT
    except (TypeError, ValueError):
        fill_factor = FILL_DEFAULT
    if not 0.0 < fill_factor <= 1.0:  # a share of the solid; anything else is a typo, not a print
        design.findings.append(Finding("warn", "build.measure", "", f"print.fill_factor {fill_factor:g} is not "
                                       f"a share between 0 and 1; {FILL_DEFAULT:g} used",
                                       hint="anyshape project settings.print.fill_factor=0.4"))
        fill_factor = FILL_DEFAULT
    densities: dict = {}
    budget = [TURNED_PER_FILL, OrderedDict()]
    printed: dict = {}  # (shape key, material) -> grams the slicer reported, or None

    def sliced(n: Any) -> float | None:
        """A printed part's grams from its last slice at today's printer settings (fab), else None."""
        k = (n.shape_key, n.material)
        if k not in printed:
            try:
                from ..fab.printing import sliced as fab_sliced
                r = fab_sliced(design, n)
                printed[k] = float(r["grams"]) if r and r.get("grams") is not None else None
            except Exception:  # noqa: BLE001 -- no slicer record is the usual case, not a failure
                printed[k] = None
        return printed[k]

    def leaf(n: Any) -> dict:
        out: dict = {}
        if n.shape_key is not None:
            p = props_of(n)
            if p:
                out["size"] = p.get("size")
                w = n.world  # plain floats from here: numpy costs more than it saves on 3 x 3
                R = ((w[0], w[1], w[2]), (w[4], w[5], w[6]), (w[8], w[9], w[10]))
                t = (w[3], w[7], w[11])
                if not all(abs(x) < FAR_MM for x in (*t, *R[0], *R[1], *R[2])):  # nan fails too
                    design.findings.append(Finding("warn", "build.measure", n.path, "placed at "
                                                   f"{','.join(f'{x:g}' for x in t)} mm: too far to measure; "
                                                   "left out of sizes and centre of mass"))
                    p = {k: v for k, v in p.items() if k not in ("bbox", "com")}
                bb = p.get("bbox")
                try:
                    turned = None if bb is None or _square(R) else _turned_box(design, n, R, budget)
                except Exception:  # noqa: BLE001 -- the bound below still holds
                    turned = None
                if turned is not None:  # the turned shape's own exact box
                    out["bbox"] = [float(turned[i] + t[i % 3]) for i in range(6)]
                elif bb is not None:  # Arvo's box transform: exact for square turns, else a bound
                    c = [(bb[i] + bb[i + 3]) / 2 for i in range(3)]
                    h = [(bb[i + 3] - bb[i]) / 2 for i in range(3)]
                    wc = [r[0] * c[0] + r[1] * c[1] + r[2] * c[2] + t[k] for k, r in enumerate(R)]
                    wh = [abs(r[0]) * h[0] + abs(r[1]) * h[1] + abs(r[2]) * h[2] for r in R]
                    out["bbox"] = [float(x) for x in (wc[0] - wh[0], wc[1] - wh[1], wc[2] - wh[2],
                                                      wc[0] + wh[0], wc[1] + wh[1], wc[2] + wh[2])]
                out["volume_mm3"] = p.get("volume_mm3")
                out["area_mm2"] = p.get("area_mm2")
                com = p.get("com")
                if com is not None:
                    out["com"] = [float(r[0] * com[0] + r[1] * com[1] + r[2] * com[2] + t[k]) for k, r in enumerate(R)]
                out["faces"], out["edges"] = p.get("faces"), p.get("edges")
        m, kind = _leaf_mass(n, out.get("volume_mm3"), fill_factor, densities, sliced)
        if m is not None or n.shape_key is not None:
            out["mass_g"], out["mass_kind"] = m, kind
        if m is not None and out.get("com") is not None and p and p.get("inertia_mm5") and out.get("volume_mm3"):
            # ponytail: mass spread evenly over the volume (fdm infill too); trigger: a slicer per-voxel mass; upgrade: its tensor
            rho = m / out["volume_mm3"]
            I = np.array(R) @ np.array(p["inertia_mm5"]) @ np.array(R).T * rho  # about the leaf's centre, world axes
            out["inertia_g_mm2"] = I.tolist()
        return {k: v for k, v in out.items() if v is not None or k == "mass_g"}

    def visit(n: Any) -> None:
        if n.kind != "assembly":
            try:
                n.props = leaf(n)
            except Exception as e:  # noqa: BLE001 -- a damaged node (no frame, odd meta) loses only itself
                n.props = {}
                design.findings.append(Finding("warn", "build.measure", n.path, f"{type(e).__name__}: {e}"))
            return
        for c in n.children:
            visit(c)
        n.props = _rollup(n)

    visit(design.root)


# provider -> {(shape key, turn): box of the turned shape about its origin}. Per provider, as a key
# names geometry only within its provider (a test's StaticProvider calls any part "k").
_TURNED: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
TURNED_MAX = 4096  # boxes kept between builds, per provider
FAR_MM = 1e15  # a place farther out (6.7 times the sun's distance) is a typo; mass times it would overflow
# ponytail: past TURNED_PER_FILL new turns in one build, a part turned by an odd angle gets Arvo's
# bound, up to sqrt(3) too big per axis; trigger: designs with thousands of distinct turns;
# upgrade: bound the turned convex hull of the part's mesh.
TURNED_PER_FILL = 256


def _square(R: tuple) -> bool:
    """True when a turn only swaps or flips axes: Arvo's box transform is then exact."""
    return all(abs(x) < 1e-9 or abs(abs(x) - 1) < 1e-9 for r in R for x in r)


def _turned_box(design: Any, n: Any, R: tuple, budget: list) -> list | None:
    """The exact box of a leaf's shape turned by R (no shift), kept per shape key and turn."""
    k = (n.shape_key, tuple(round(float(x), 9) for r in R for x in r))
    try:
        boxes = _TURNED.setdefault(design.provider, OrderedDict())
    except TypeError:  # a provider that takes no weak reference: kept for this fill only
        boxes = budget[1]
    hit = boxes.get(k)
    if hit is not None:
        boxes.move_to_end(k)
        return hit
    if budget[0] <= 0:
        return None
    budget[0] -= 1
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from .frames import to_location
    m = [*R[0], 0.0, *R[1], 0.0, *R[2], 0.0, 0.0, 0.0, 0.0, 1.0]
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(_w(design.shape(n)).Moved(to_location(m).wrapped), box, False, False)
    if box.IsVoid():
        return None
    got = [*_xyz(box.CornerMin()), *_xyz(box.CornerMax())]
    boxes[k] = got
    while len(boxes) > TURNED_MAX:
        boxes.popitem(last=False)
    return got


def _leaf_mass(n: Any, volume: float | None, fill_factor: float, densities: dict, sliced: Any = None) -> tuple:
    """(mass_g, mass_kind) of one item of a leaf: a stated mass wins, then a printed part's slice,
    else volume times density.

    A bought part with a material and no stated mass (a 2x4 cut to length) weighs its volume
    too; from the catalog that volume may be a stand-in envelope, so it is an estimate there."""
    meta = n.meta or {}
    stated, kind = meta.get("mass_g"), meta.get("mass_kind")
    inline = meta.get("inline")
    if stated is None and isinstance(inline, dict):  # buy(..., mass_g=M) of a loose item: given in the design
        stated, kind = inline.get("mass_g"), inline.get("mass_kind") or "estimate"
    if isinstance(stated, (int, float)) and not isinstance(stated, bool) and math.isfinite(stated):
        return float(stated), kind if kind in KIND_ORDER else "datasheet"
    if n.kind not in ("made", "bought") or not volume or not n.material:
        return None, None
    if n.kind == "made" and n.process == "fdm" and sliced is not None:
        g = sliced(n)
        if g is not None:  # the slicer weighed walls, infill and support: no fill factor to guess
            return g, "computed"
    if n.material not in densities:
        try:
            from ..lib import materials
            rec = materials.get(n.material)
            densities[n.material] = (float(rec["density_g_cm3"]) / 1000.0,
                                     rec.get("facts", {}).get("density_g_cm3", {}).get("kind", "datasheet"))
        except Exception:  # noqa: BLE001 -- an unknown material is an unknown mass, not a failure
            densities[n.material] = None
    got = densities[n.material]
    if got is None:
        return None, None
    rho, rho_kind = got
    m = volume * rho
    kind = "estimate" if rho_kind == "estimate" else "computed"
    if n.kind == "bought" and (n.definition or "").startswith("catalog:"):
        kind = "estimate"
    if n.kind == "made" and n.process == "fdm":  # infill and walls: an estimate until the slicer has run
        m *= fill_factor
        kind = "estimate"
    return m, kind


def _rollup(n: Any) -> dict:
    """An assembly's props from its children's: references count for nothing; `qty` multiplies.
    Mass is what has a place in the design; items without one (a charger, cable ties: listed, never
    placed) weigh apart in `loose_g`, so mass and centre of mass agree with the simulations."""
    inf = float("inf")
    lo, hi = [inf, inf, inf], [-inf, -inf, -inf]
    mass, moment, placed, volume, loose = 0.0, [0.0, 0.0, 0.0], 0.0, 0.0, 0.0  # placed: mass with a centre
    parts = unknown = 0
    kinds: set = set()
    has_mass = has_volume = False
    bodies: list = []  # (mass, com, inertia about that com or None) of what has a place
    for c in n.children:
        p = c.props or {}
        q = max(int(c.qty if c.qty is not None else 1), 0)
        if c.kind in ("reference", "hole") or q == 0:
            continue
        bb = p.get("bbox")
        if bb is not None:
            for i in range(3):
                lo[i], hi[i] = min(lo[i], bb[i]), max(hi[i], bb[i + 3])
        if c.kind == "assembly":
            parts += q * p.get("parts", 0)
            unknown += q * p.get("unknown_mass", 0)
            loose += q * p.get("loose_g", 0.0)
        else:
            parts += q
            unknown += q * (p.get("mass_g") is None)
            if c.shape_key is None:  # no place in the design: in the mass, not in the centre or inertia
                if p.get("mass_g") is not None:
                    has_mass = True
                    loose += q * p["mass_g"]
                    kinds.add(p.get("mass_kind") or "estimate")  # mass_g holds it, so its kind does too
                continue
        if p.get("volume_mm3") is not None:
            volume += q * p["volume_mm3"]
            has_volume = True
        m = p.get("mass_g")
        if m is not None and c.kind == "assembly":
            m -= p.get("loose_g", 0.0)  # its loose share is counted in `loose` above
        if m is not None:
            has_mass = True
            mass += q * m
            kinds.add(p.get("mass_kind") or "estimate")
            com = p.get("com")
            if com is None and bb is not None:
                com = [(bb[i] + bb[i + 3]) / 2 for i in range(3)]
            if com is not None:
                for i in range(3):
                    moment[i] += q * m * com[i]
                placed += q * m
                bodies.append((q * m, com, p.get("inertia_g_mm2"), q,
                               p.get("inertia_kind") or p.get("mass_kind") or "estimate"))
    out: dict = {"parts": parts, "unknown_mass": unknown}
    if lo[0] != inf:
        out["bbox"] = [*lo, *hi]
        out["size"] = [hi[i] - lo[i] for i in range(3)]
    if has_volume:
        out["volume_mm3"] = volume
    out["mass_g"] = mass + loose if has_mass else None  # the whole mass: what a scale reads
    if has_mass:
        out["mass_kind"] = max(kinds or {"estimate"}, key=lambda k: KIND_ORDER.index(k) if k in KIND_ORDER else len(KIND_ORDER))
        if placed > 0:
            out["com"] = [x / placed for x in moment]
            out["inertia_g_mm2"], out["inertia_kind"] = _compose(bodies, out["com"])
    if loose:
        out["loose_g"] = loose
    return out


def _compose(bodies: list, c: list) -> tuple:
    """Inertia (g*mm2) about centre c in world axes: each body's own tensor moved by the parallel
    axis theorem, I + m (|d|^2 E - d d^T). A body with no tensor counts as a point mass: an estimate.
    The kind is the weakest of the placed bodies' (a sub-assembly's own inertia_kind included);
    loose items have no place, so they weigh in mass_kind and not here."""
    tot, kinds = np.zeros((3, 3)), set()
    for m, com, own, q, kind in bodies:
        d = np.asarray(com, float) - np.asarray(c, float)
        tot += m * (d @ d * np.eye(3) - np.outer(d, d))
        if own is None:
            kinds.add("estimate")
        else:
            tot += q * np.asarray(own, float)
            kinds.add(kind)
    return tot.tolist(), max(kinds or {"estimate"}, key=lambda k: KIND_ORDER.index(k) if k in KIND_ORDER else len(KIND_ORDER))


# -- two shapes -------------------------------------------------------------------------------------
def distance(shape_a: Any, shape_b: Any) -> float:
    """The smallest distance between two shapes in mm; 0 when they touch, cross or one holds the other."""
    return nearest(shape_a, shape_b)["distance"]


def nearest(shape_a: Any, shape_b: Any) -> dict:
    """`distance`, and the closest points `a` and `b` (on each shape; the same point when they touch)."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    a, b = _w(shape_a), _w(shape_b)
    d = BRepExtrema_DistShapeShape(a, b)
    if not d.IsDone() or d.NbSolution() == 0:
        raise ValueError("the distance could not be computed")
    # The kernel sees a solid inside another only when given bare solids; parts are compounds.
    if d.InnerSolution() or (d.Value() > _TINY and (_holds(a, b) or _holds(b, a))):
        return {"distance": 0.0, "a": None, "b": None, "inside": True}
    pa, pb = d.PointOnShape1(1), d.PointOnShape2(1)
    return {"distance": float(d.Value()), "a": _xyz(pa), "b": _xyz(pb), "inside": False}


def _holds(outer: Any, inner: Any) -> bool:
    """True when a solid of `inner` lies inside a solid of `outer`. Only asked when the boundaries do
    not meet, so one vertex of each inner solid tells: inside one solid, inside it whole."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRep import BRep_Tool
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_SOLID, TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    def solids(s: Any) -> list:
        out, ex = [], TopExp_Explorer(s, TopAbs_SOLID)
        while ex.More():
            box = Bnd_Box()
            BRepBndLib.Add_s(ex.Current(), box)
            out.append((ex.Current(), box))
            ex.Next()
        return out

    outers = solids(outer)
    for s, box in solids(inner) if outers else ():
        ex = TopExp_Explorer(s, TopAbs_VERTEX)
        if not ex.More():
            continue
        p = BRep_Tool.Pnt_s(TopoDS.Vertex(ex.Current()))
        for o, obox in outers:
            if not obox.IsOut(p) and BRepClass3d_SolidClassifier(o, p, 1e-7).State() == TopAbs_IN:
                return True
    return False


def overlap(shape_a: Any, shape_b: Any) -> float:
    """Volume in mm3 that two shapes share (0 when they only touch)."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    op = BRepAlgoAPI_Common(_w(shape_a), _w(shape_b))
    if not op.IsDone():
        raise ValueError("the common volume could not be computed")
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(op.Shape(), p)
    return abs(p.Mass())


# -- a cut through a shape --------------------------------------------------------------------------
AXES = "xyz"


def section(shape: Any, axis: str = "z", offset: float = 0.0) -> dict:
    """The cut of a shape by the plane `axis = offset` (in the shape's frame): `area_mm2`, `centroid`,
    `size` of the cut, `regions`, and the second moments of area about the centroid: `i<a>_mm4`
    about the line along each in-plane axis `a` (`iy_mm4` and `iz_mm4` for a cut at x), the polar
    `j_mm4`, and for an unsymmetric cut the principal `i_min_mm4` and `i_max_mm4`. A beam's bending
    stiffness is E times these; an empty cut has area 0 and nothing else."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepGProp import BRepGProp
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_FACE
    axis = str(axis).lower()
    if axis not in AXES:
        raise ValueError(f"section axis {axis!r}: use x, y or z")
    k = AXES.index(axis)
    w = _w(shape)
    bb = shape_props(shape)["bbox"] if w is not None and not w.IsNull() else None
    out: dict = {"axis": axis, "offset": float(offset), "area_mm2": 0.0}
    if bb is None or not bb[k] - 1e-9 <= offset <= bb[k + 3] + 1e-9:
        return out
    centre = [(bb[i] + bb[i + 3]) / 2 for i in range(3)]
    centre[k] = float(offset)
    half = max(bb[i + 3] - bb[i] for i in range(3)) + 1.0
    normal = [0.0, 0.0, 0.0]
    normal[k] = 1.0
    face = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*centre), gp_Dir(*normal)), -half, half, -half, half).Face()
    op = BRepAlgoAPI_Common(w, face)
    if not op.IsDone():
        raise ValueError(f"the cut at {axis}={offset:g} could not be computed")
    cut = op.Shape()
    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(cut, g)
    area = abs(g.Mass())
    if area <= _TINY:
        return out
    m = g.MatrixOfInertia()
    sign = 1.0 if g.Mass() >= 0 else -1.0
    out["area_mm2"] = area
    out["centroid"] = _xyz(g.CentreOfMass())
    a, b = (i for i in range(3) if i != k)  # all of the cut lies in the plane: I_aa = integral of the other in-plane coordinate squared
    iaa, ibb, iab = (sign * m.Value(a + 1, a + 1), sign * m.Value(b + 1, b + 1), sign * m.Value(a + 1, b + 1))
    out[f"i{AXES[a]}_mm4"], out[f"i{AXES[b]}_mm4"] = iaa, ibb
    out["j_mm4"] = sign * m.Value(k + 1, k + 1)
    if abs(iab) > 1e-6 * (iaa + ibb):  # an unsymmetric cut (an angle): it bends most easily about a tilted axis
        mid, rad = (iaa + ibb) / 2, math.hypot((iaa - ibb) / 2, iab)
        out["i_min_mm4"], out["i_max_mm4"] = mid - rad, mid + rad
    cb = shape_props(cut)["bbox"]
    out["size"] = [cb[i + 3] - cb[i] for i in range(3) if i != k] if cb else None
    out["regions"] = _count(cut, TopAbs_FACE)
    return out


# -- a face or an edge ------------------------------------------------------------------------------
_SURFACES = ("plane", "cylinder", "cone", "sphere", "torus", "bezier", "bspline", "revolution",
             "extrusion", "offset", "other")
_CURVES = ("line", "circle", "ellipse", "hyperbola", "parabola", "bezier", "bspline", "offset", "other")


def describe(shape: Any, face: int | None = None, edge: int | None = None) -> dict:
    """What a face or edge (by its index in `shape.faces()` / `shape.edges()`, as in the mesh's
    `tri_face` and `seg_edge`) is, in the shape's frame; without either, the whole shape's props."""
    if face is not None:
        return _face(shape, int(face))
    if edge is not None:
        return _edge(shape, int(edge))
    return shape_props(shape)


def _pick(shape: Any, kind: str, i: int) -> Any:
    from .mesh import edges, faces
    items = faces(shape) if kind == "face" else edges(shape)
    if not 0 <= i < len(items):
        raise IndexError(f"{kind} {i}: the shape has {len(items)} {kind}s"
                         + (f" (0 to {len(items) - 1})" if items else ""))
    return items[i]


def _xyz(p: Any) -> list:
    return [p.X() + 0.0, p.Y() + 0.0, p.Z() + 0.0]  # + 0.0: no -0.0 in what people read


def _face(shape: Any, i: int) -> dict:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_REVERSED
    f = _pick(shape, "face", i)
    s = BRepAdaptor_Surface(f)
    t = int(s.GetType())
    kind = _SURFACES[t] if 0 <= t < len(_SURFACES) else "other"
    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(f, g)
    out: dict = {"face": i, "type": kind, "area_mm2": abs(g.Mass()), "centre": _xyz(g.CentreOfMass())}
    flip = f.Orientation() == TopAbs_REVERSED
    if kind == "plane":
        ax = s.Plane().Position()
        n = np.array(_xyz(ax.Direction())) * (1 if ax.Direct() else -1) * (-1 if flip else 1)
        out["normal"] = [float(x) + 0.0 for x in n]
    elif kind in ("cylinder", "cone", "sphere", "torus"):
        geo = {"cylinder": s.Cylinder, "cone": s.Cone, "sphere": s.Sphere, "torus": s.Torus}[kind]()
        pos = geo.Position()
        outward = pos.Direct() != flip  # the material is inside the round surface: a boss, not a hole
        if kind != "sphere":
            a = np.array(_xyz(pos.Location())), np.array(_xyz(pos.Direction()))
            out["axis"] = [float(x) for x in a[1]]
            c = np.array(out["centre"])  # the axis point level with the face's own centre
            out["at"] = [float(x) for x in a[0] + a[1] * float(np.dot(c - a[0], a[1]))]
        else:
            out["at"] = _xyz(pos.Location())
        if kind == "cylinder":
            out["radius"] = geo.Radius()
        elif kind == "sphere":
            out["radius"] = geo.Radius()
        elif kind == "cone":
            out["radius"] = geo.RefRadius()
            out["half_angle_deg"] = math.degrees(abs(geo.SemiAngle()))
        else:
            out["radius"], out["minor_radius"] = geo.MajorRadius(), geo.MinorRadius()
        if kind in ("cylinder", "sphere", "cone"):
            out["diameter"] = 2 * out["radius"]
        out["hole"] = not outward
    wall = _wall(shape, i)
    if wall is not None:
        out["wall_mm"] = wall[0]
        if wall[1] > wall[0] * 1.01 + 1e-6:
            out["wall_max_mm"] = wall[1]
    return out


def _wall(shape: Any, i: int, grid: int = 5) -> tuple | None:
    """How thick the material is behind face i: rays from a grid of points on the face (exact, from
    its own surface), straight in along the inward normal, to where they leave the solid.
    (thinnest, thickest) in mm; None when no solid lies behind the face (a sheet, an open shell)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.BRepTools import BRepTools
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.TopAbs import TopAbs_IN, TopAbs_REVERSED
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt, gp_Pnt2d
    w = _w(shape)
    f = _pick(shape, "face", i)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
    sp = BRepLProp_SLProps(BRepAdaptor_Surface(f), 1, 1e-7)
    out_sign = -1.0 if f.Orientation() == TopAbs_REVERSED else 1.0
    hit = IntCurvesFace_ShapeIntersector()
    hit.Load(w, 1e-7)
    eps, got = 1e-4, []

    def ray(u: float, v: float) -> float | None:
        if BRepClass_FaceClassifier(f, gp_Pnt2d(u, v), 1e-7).State() != TopAbs_IN:
            return None
        sp.SetParameters(u, v)
        if not sp.IsNormalDefined():
            return None
        n, p = sp.Normal(), sp.Value()
        d = [-out_sign * n.X(), -out_sign * n.Y(), -out_sign * n.Z()]  # into the material
        o = gp_Pnt(p.X() + d[0] * eps, p.Y() + d[1] * eps, p.Z() + d[2] * eps)
        hit.Perform(gp_Lin(o, gp_Dir(*d)), 0.0, 1e9)
        if not hit.IsDone():
            return None
        ws = [x for x in (hit.WParameter(k) for k in range(1, hit.NbPnt() + 1)) if x > 1e-7]
        return min(ws) + eps if ws else None

    best = None
    steps = [(k + 0.5) / grid for k in range(grid)]
    for a in steps:
        for b in steps:
            u, v = u0 + (u1 - u0) * a, v0 + (v1 - v0) * b
            t = ray(u, v)
            if t is not None:
                got.append(t)
                if best is None or t < best[0]:
                    best = (t, u, v)
    if best is None:
        return None
    # the grid can straddle the thinnest line (a bore beside the face): a pattern search from the
    # thinnest sample, halving its step, finds it; over-reading the thinnest wall is the unsafe side
    t, u, v = best
    su, sv = (u1 - u0) / grid / 2, (v1 - v0) / grid / 2
    for _ in range(60):
        moved = False
        for du, dv in ((su, 0.0), (-su, 0.0), (0.0, sv), (0.0, -sv)):
            x = ray(u + du, v + dv)
            if x is not None and x < t - 1e-9:
                t, u, v, moved = x, u + du, v + dv, True
                break
        if not moved:
            su, sv = su / 2, sv / 2
            if su < (u1 - u0) * 1e-6 and sv < (v1 - v0) * 1e-6:
                break
    return min(t, min(got)), max(got)


def _edge(shape: Any, i: int) -> dict:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    e = _pick(shape, "edge", i)
    c = BRepAdaptor_Curve(e)
    t = int(c.GetType())
    kind = _CURVES[t] if 0 <= t < len(_CURVES) else "other"
    g = GProp_GProps()
    BRepGProp.LinearProperties_s(e, g)
    u0, u1 = c.FirstParameter(), c.LastParameter()
    out: dict = {"edge": i, "type": kind, "length": abs(g.Mass()), "start": _xyz(c.Value(u0)),
                 "end": _xyz(c.Value(u1))}
    if kind == "line":
        d = np.array(out["end"]) - np.array(out["start"])
        n = float(np.linalg.norm(d))
        if n > _TINY:
            out["direction"] = [float(x) for x in d / n]
    elif kind == "circle":
        circ = c.Circle()
        out["radius"] = circ.Radius()
        out["diameter"] = 2 * circ.Radius()
        out["centre"] = _xyz(circ.Location())
        out["axis"] = _xyz(circ.Axis().Direction())
        out["angle_deg"] = math.degrees(abs(u1 - u0))
    elif kind == "ellipse":
        el = c.Ellipse()
        out["radius"], out["minor_radius"] = el.MajorRadius(), el.MinorRadius()
        out["centre"] = _xyz(el.Location())
    return out
