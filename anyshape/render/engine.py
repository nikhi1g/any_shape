"""Offscreen pictures of a design with VTK.

One mesh per distinct part (`design.mesh`), one mapper per mesh, one actor per instance placed by
its world frame: fifty identical bolts cost one mesh. One render window serves every call and is
finalized at exit. VTK is imported inside functions so a command that never renders never pays.
"""
from __future__ import annotations

import atexit
import math
from collections import OrderedDict
from pathlib import Path
from typing import Any

import numpy as np

# GitHub Dark Dimmed, the theme of the window.
BG = (0x22, 0x27, 0x2E)
FG = (0xAD, 0xBA, 0xC7)
MUTED = (0x76, 0x83, 0x90)
EDGE = (0x1C, 0x21, 0x28)
KIND_COLOR = {"made": (0x53, 0x9B, 0xF5), "bought": (0xC6, 0x90, 0x26), "reference": (0x76, 0x83, 0x90)}
HIGHLIGHT = (0xF6, 0x9D, 0x50)
# The window's theme by default; "light" for paper (GitHub Light).
THEMES = {"dark": {"bg": BG, "fg": FG, "muted": MUTED, "edge": EDGE},
          "light": {"bg": (0xFF, 0xFF, 0xFF), "fg": (0x1F, 0x23, 0x28), "muted": (0x59, 0x63, 0x6E),
                    "edge": (0x1F, 0x23, 0x28)}}
T = dict(THEMES["dark"])  # the theme of the picture being drawn
SHADES = (1.0, 0.86, 1.12, 0.94, 1.06)

# Direction from the target to the eye, and the view up. Front looks along +Y, top down -Z,
# right along -X (docs/design.md, conventions).
VIEWS = {
    "iso": ((1.0, -1.0, 1.0), (0.0, 0.0, 1.0)),  # true isometric: 35.26 deg down, 45 deg round
    "front": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "back": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    "top": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    "bottom": ((0.0, 0.0, -1.0), (0.0, -1.0, 0.0)),
    "right": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "left": ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
}
SHEET = ("iso", "front", "top", "right")
MAX_MESHES = 512  # bounded by count and by bytes: the daemon lives long
MAX_BYTES = 256 << 20

_cache: "OrderedDict[Any, dict]" = OrderedDict()
_cache_bytes = [0]
_win: Any = None
_loaded = False


class RenderError(ValueError):
    pass


class RenderCrash(RenderError):
    """The renderer itself failed: not a request it can refuse, an error in what was delivered."""

    @property
    def finding(self):
        from ..model import Finding
        return Finding("error", "render.crashed", "", str(self),
                       hint="run it again from a terminal in a logged-in desktop session")


# -- geometry --------------------------------------------------------------------------------
def _arrays(design: Any, node: Any):
    """positions, normals, triangles and segments (s, 2, 3) of a leaf, in its own frame."""
    m = design.mesh(node)
    pos = np.asarray(m.positions, np.float32).reshape(-1, 3)
    nrm = np.asarray(m.normals, np.float32).reshape(-1, 3)
    return (pos, nrm if len(nrm) == len(pos) else None, np.asarray(m.triangles, np.int64).reshape(-1, 3),
            np.asarray(m.segments, np.float32).reshape(-1, 2, 3))


def load_vtk() -> None:
    """Register the OpenGL and font factories before any VTK object is made, and quiet the log.

    A mapper made before this renders nothing, silently.
    """
    global _loaded
    if _loaded:
        return
    from vtkmodules import vtkRenderingFreeType, vtkRenderingOpenGL2  # noqa: F401
    from vtkmodules.vtkCommonCore import vtkLogger, vtkObject
    vtkLogger.SetStderrVerbosity(vtkLogger.VERBOSITY_WARNING)
    vtkObject.GlobalWarningDisplayOff()
    _loaded = True


def _mesh(design: Any, node: Any) -> dict:
    """The VTK form of a leaf's mesh, cached per distinct part and shared by its instances."""
    load_vtk()
    from ..model import StaticProvider
    prov = design.provider
    key = (id(prov), node.shape_key) if isinstance(prov, StaticProvider) else node.shape_key
    hit = _cache.get(key)
    if hit is not None:
        _cache.move_to_end(key)
        return hit
    pos, nrm, tri, seg = _arrays(design, node)
    surf = _polydata(pos, tri)
    if nrm is not None:  # the mesher's normals: smooth within a face, sharp between faces
        from vtkmodules.util.numpy_support import numpy_to_vtk
        arr = numpy_to_vtk(np.ascontiguousarray(nrm), deep=True)
        arr.SetName("Normals")
        surf.GetPointData().SetNormals(arr)
    else:
        from vtkmodules.vtkFiltersCore import vtkPolyDataNormals
        nf = vtkPolyDataNormals()
        nf.SetInputData(surf)
        nf.SetFeatureAngle(40)
        nf.Update()
        surf = nf.GetOutput()
    edges = _polydata(seg.reshape(-1, 3), np.arange(len(seg) * 2, dtype=np.int64).reshape(-1, 2))
    entry = {"pos": np.ascontiguousarray(pos, np.float32), "tri": tri, "surf": surf, "edges": edges,
             "prov": prov, "mappers": None,
             "bytes": len(pos) * 36 + len(tri) * 32 + len(seg) * 48}  # held here and by VTK
    _cache[key] = entry
    _cache_bytes[0] += entry["bytes"]
    while len(_cache) > 1 and (len(_cache) > MAX_MESHES or _cache_bytes[0] > MAX_BYTES):
        _cache_bytes[0] -= _cache.popitem(last=False)[1]["bytes"]
    return entry


def _polydata(points: np.ndarray, cells: np.ndarray):
    from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
    pts = vtkPoints()
    pts.SetData(numpy_to_vtk(np.ascontiguousarray(points, np.float32), deep=True))
    k = cells.shape[1] if cells.size else 2
    ca = vtkCellArray()
    ca.SetData(numpy_to_vtkIdTypeArray(np.arange(0, cells.size + 1, k, dtype=np.int64), deep=True),
               numpy_to_vtkIdTypeArray(np.ascontiguousarray(cells, np.int64).ravel(), deep=True))
    pd = vtkPolyData()
    pd.SetPoints(pts)
    if k == 3:
        pd.SetPolys(ca)
    else:
        pd.SetLines(ca)
    return pd


# -- the scene -------------------------------------------------------------------------------
def _under(path: str, roots: set) -> bool:
    return any(r == "" or path == r or path.startswith(r + "/") for r in roots)


def _norm(paths) -> set:
    if isinstance(paths, str):
        paths = [paths]
    return {p.strip().strip("/") for p in paths or () if p is not None}


def color_of(node: Any, i: int = 0, inherited: Any = None) -> tuple[float, float, float]:
    """`meta.color` (#rrggbb, or r, g, b in 0..1 or 0..255), else the nearest assembly's colour
    (`inherited`), else the colour of the node's kind."""
    c = (node.meta or {}).get("color") or inherited
    rgb = None
    if isinstance(c, str) and c.startswith("#") and len(c) in (4, 7):
        h = c[1:] if len(c) == 7 else "".join(ch * 2 for ch in c[1:])
        try:
            rgb = tuple(int(h[j:j + 2], 16) / 255 for j in (0, 2, 4))
        except ValueError:
            rgb = None
    elif isinstance(c, (list, tuple)) and len(c) >= 3:
        scale = 255.0 if max(c[:3]) > 1 else 1.0
        rgb = tuple(float(x) / scale for x in c[:3])
    if rgb is None:
        k = SHADES[i % len(SHADES)] if node.kind == "made" else 1.0
        rgb = tuple(min(1.0, x / 255 * k) for x in KIND_COLOR.get(node.kind, MUTED))
    return rgb


def _gap(rgb, bg) -> float:
    return max(abs(a - b) for a, b in zip(rgb, bg))


def legible(rgb, min_gap: float = 0.3) -> tuple:
    """`rgb` moved toward white on a dark ground (black on a light one) until one channel differs
    from the background's by `min_gap`: a charcoal part stays visible on the window, a red one
    stays red."""
    bg = [x / 255 for x in T["bg"]]
    if _gap(rgb, bg) >= min_gap:
        return tuple(rgb)
    target = 1.0 if sum(bg) < 1.5 else 0.0
    c = tuple(rgb)
    for k in np.linspace(0.05, 1.0, 20):
        c = tuple(x + (target - x) * k for x in rgb)
        if _gap(c, bg) >= min_gap:
            break
    return c


def parse_section(section: Any) -> tuple[int, float, float] | None:
    """`"x=10"`, `"-z=5"`, `"x"`, `("y", 3)` or `{"axis": "x", "offset": 10}` -> (axis index,
    offset, side). An axis alone (`"x"`, `"x=mid"`) gives offset None: the caller cuts through the
    middle of what it draws.

    The cut removes the side that faces the iso camera (+X, -Y, +Z), so the cut face shows in iso
    and in the matching standard view; a leading `-` keeps the other side.
    """
    if section in (None, "", ()):
        return None
    if isinstance(section, dict):
        axis, off = section.get("axis"), section.get("offset")
    elif isinstance(section, str):
        axis, sep, off = section.partition("=")
        if not sep or off.strip().lower() in ("", "mid"):
            off = None
    else:
        axis, off = section
    axis = str(axis).strip().lower()
    flip = axis.startswith("-")
    axis = axis.lstrip("-+")
    if axis not in ("x", "y", "z"):
        raise RenderError(f"section axis {axis!r}: use x, y or z")
    if off is not None:
        try:
            off = float(off)
        except (TypeError, ValueError):
            raise RenderError(f"section offset {off!r} is not a number; write x=10, or x for the middle") from None
        if not math.isfinite(off):
            raise RenderError(f"section offset {off}: give a finite number, such as x=10, or x for the middle")
    i = "xyz".index(axis)
    side = (-1.0, 1.0, -1.0)[i] * (-1.0 if flip else 1.0)  # the kept side's normal sign
    return i, off, side


class use_theme:
    """`with use_theme("light"):` draws on paper colours, then restores the window's."""

    def __init__(self, name: str):
        if name not in THEMES:
            raise RenderError(f"background {name!r}: use {' or '.join(THEMES)}")
        self.name = name

    def __enter__(self):
        self.saved = dict(T)
        T.update(THEMES[self.name])
        return T

    def __exit__(self, *exc):
        T.update(self.saved)


def _matrix(m16):
    from vtkmodules.vtkCommonMath import vtkMatrix4x4
    m = vtkMatrix4x4()
    m.DeepCopy([float(x) for x in m16])
    return m


def scene(design: Any, path: str = "", hide=(), explode: float = 0.0, skipped: list | None = None) -> list[dict]:
    """The visible instances under `path`: node, mesh entry, 4x4 world matrix, world bounds.

    A leaf whose mesh cannot be had, or is empty, is left out and named in `skipped`.
    """
    hidden = _norm(hide)
    root = design.node(path)
    above = None  # the colour root inherits from its assemblies
    parts = root.path.split("/") if root.path else []
    for k in range(len(parts)):
        above = (design.node("/".join(parts[:k])).meta or {}).get("color") or above
    colors = {root.path: (root.meta or {}).get("color") or above}
    items = []
    i = -1
    for n in root.walk():
        if n is not root:
            colors[n.path] = (n.meta or {}).get("color") or colors.get(n.path.rpartition("/")[0])
        if not n.is_leaf or n.shape_key is None:
            continue
        i += 1
        if hidden and _under(n.path, hidden):
            continue
        try:
            mesh = _mesh(design, n)
        except Exception as e:  # one bad part must not cost the picture of the rest
            if skipped is not None:
                skipped.append((n.path, f"{type(e).__name__}: {e}"[:120]))
            continue
        pts = mesh["pos"]
        if not len(pts):
            if skipped is not None:
                skipped.append((n.path, "empty mesh"))
            continue
        m = np.array(n.world, np.float64).reshape(4, 4)
        w = pts @ m[:3, :3].T + m[:3, 3]
        lo, hi = w.min(0), w.max(0)
        items.append({"node": n, "i": i, "mesh": mesh, "m": m, "lo": lo, "hi": hi, "color": colors[n.path]})
    if explode and items:
        from .explode import explode as spread
        spread(items, root.path, float(explode))
    return items


def _bounds(items) -> tuple[np.ndarray, np.ndarray]:
    if not items:
        return np.zeros(3), np.zeros(3)
    return (np.min([i["lo"] for i in items], 0), np.max([i["hi"] for i in items], 0))


def _mapper(src, surface: bool = False):
    """A mapper of polydata or of a filter's output. Colour comes from the actor, never from
    scalars a filter left behind (a clip leaves its distances, which a lookup table would paint)."""
    from vtkmodules.vtkRenderingCore import vtkPolyDataMapper
    m = vtkPolyDataMapper()
    if hasattr(src, "GetOutputPort"):
        m.SetInputConnection(src.GetOutputPort())
    else:
        m.SetInputData(src)
    m.ScalarVisibilityOff()
    if surface:
        m.SetResolveCoincidentTopologyToPolygonOffset()
    return m


def _mappers(mesh: dict):
    if mesh["mappers"] is None:
        mesh["mappers"] = (_mapper(mesh["surf"], True), _mapper(mesh["edges"]))
    return mesh["mappers"]


def _actors(items, highlight=(), section=None, edges: bool = True) -> list:
    """Actors for every instance. Without a section, instances share their part's mappers."""
    from vtkmodules.vtkRenderingCore import vtkActor
    lit = _norm(highlight)
    cut = parse_section(section)
    out = []
    for it in items:
        n = it["node"]
        hot = bool(lit) and _under(n.path, lit)
        rgb = tuple(x / 255 for x in HIGHLIGHT) if hot else legible(color_of(n, it.get("i", 0), it.get("color")))
        ref = n.kind in ("reference", "hole") and not hot  # see-through
        opacity = 0.3 if ref else (0.35 if lit and not hot else 1.0)
        parts = None if cut is None else _section_mappers(it, cut)
        placed = parts is None
        if placed:
            smap, emap = _mappers(it["mesh"])
            parts = [(smap, "surf"), (emap, "edge")]
        for mapper, what in parts:
            if what == "edge" and (not edges or ref):
                continue
            a = vtkActor()
            a.SetMapper(mapper)
            if placed:
                a.SetUserMatrix(_matrix(it["m"].ravel()))
            p = a.GetProperty()
            if what == "edge":
                p.SetColor(*(x / 255 for x in T["edge"]))
                p.SetLineWidth(1.2)
                p.LightingOff()
                p.SetOpacity(min(1.0, opacity * 1.5))
            else:
                c = tuple(x * 0.75 for x in rgb) if what == "cap" else rgb
                p.SetColor(*c)
                if what == "cap":
                    p.LightingOff()
                p.SetAmbient(0.22)
                p.SetDiffuse(0.78)
                p.SetSpecular(0.08)
                p.SetOpacity(opacity)
            out.append(a)
    return out


def silhouettes(items, view, highlight=(), limit: int = 400, max_instances: int = 2000) -> list:
    """Outline actors for one view direction: where a curved surface turns away from the eye.

    The mesh's own edges show the B-rep edges; a cylinder seen side on has none at its sides.
    Under a parallel camera the outline depends only on the view direction in the part's frame,
    so instances with the same rotation share one outline.
    """
    from vtkmodules.vtkFiltersHybrid import vtkPolyDataSilhouette
    from vtkmodules.vtkRenderingCore import vtkActor
    eye, _, _ = _basis(view)
    lit = _norm(highlight)
    groups: dict = {}
    for it in items:
        if it["node"].kind not in ("reference", "hole"):
            key = (id(it["mesh"]), tuple(np.round(it["m"][:3, :3], 4).ravel()))
            groups.setdefault(key, []).append(it)
    if len(groups) > limit or len(items) > max_instances:
        # ponytail: past these counts a picture is drawn without outlines. Measured 04:40 on this
        # machine under fleet load, one bolt shape: 1000 instances 0.42 s iso, 0.90 s sheet; 2000
        # instances 0.83 s, 1.97 s. A glyph mapper (one draw call per outline) would lift the bound.
        return []
    out = []
    for its in groups.values():
        rot = its[0]["m"][:3, :3]
        v = np.linalg.solve(rot, eye)  # the eye direction in the part's frame
        f = vtkPolyDataSilhouette()
        f.SetInputData(its[0]["mesh"]["surf"])
        f.SetDirectionToSpecifiedVector()
        f.SetVector(*v)
        f.BorderEdgesOff()
        f.SetEnableFeatureAngle(0)
        f.Update()
        if not f.GetOutput().GetNumberOfLines():
            continue
        m = _mapper(f.GetOutput())
        for it in its:
            a = vtkActor()
            a.SetMapper(m)
            a.SetUserMatrix(_matrix(it["m"].ravel()))
            p = a.GetProperty()
            p.SetColor(*(x / 255 for x in T["edge"]))
            p.SetLineWidth(1.2)
            p.LightingOff()
            if lit and not _under(it["node"].path, lit):
                p.SetOpacity(0.5)
            out.append(a)
    return out


def _section_mappers(it: dict, cut) -> list | None:
    """The instance moved to the world, clipped, with its cut face filled (capped)."""
    from vtkmodules.vtkCommonDataModel import vtkPlane
    from vtkmodules.vtkCommonTransforms import vtkTransform
    from vtkmodules.vtkFiltersCore import vtkCleanPolyData, vtkClipPolyData, vtkCutter
    from vtkmodules.vtkFiltersGeneral import vtkContourTriangulator, vtkTransformPolyDataFilter
    axis, off, side = cut
    if not (it["lo"][axis] < off < it["hi"][axis]):
        # Untouched by the plane: whole (None, so it keeps its shared mappers), or gone.
        keep = (it["hi"][axis] <= off) if side < 0 else (it["lo"][axis] >= off)
        return None if keep else []
    plane = vtkPlane()
    o = [0.0, 0.0, 0.0]
    o[axis] = off
    nrm = [0.0, 0.0, 0.0]
    nrm[axis] = side
    plane.SetOrigin(*o)
    plane.SetNormal(*nrm)
    tf = vtkTransform()
    tf.SetMatrix(_matrix(it["m"].ravel()))
    out = []
    for key in ("surf", "edges"):
        t = vtkTransformPolyDataFilter()
        t.SetTransform(tf)
        t.SetInputData(it["mesh"][key])
        c = vtkClipPolyData()
        c.SetInputConnection(t.GetOutputPort())
        c.SetClipFunction(plane)
        out.append((_mapper(c, key == "surf"), "surf" if key == "surf" else "edge"))
        if key == "surf" and it["lo"][axis] < off < it["hi"][axis]:
            cu = vtkCutter()
            cu.SetCutFunction(plane)
            cu.SetInputConnection(t.GetOutputPort())
            cl = vtkCleanPolyData()
            cl.SetInputConnection(cu.GetOutputPort())
            cl.SetTolerance(1e-5)
            tri = vtkContourTriangulator()
            tri.SetInputConnection(cl.GetOutputPort())
            out.append((_mapper(tri), "cap"))
            out.append((_mapper(cl), "edge"))
            out.append((_mapper(_hatch(tri, axis, it)), "edge"))
    return out


def _hatch(cap, axis: int, it: dict):
    """Section lining at 45 degrees across a cap: the cap's triangles cut by a family of planes,
    spaced by the part's size, so adjacent parts read apart (ASME Y14.3 style)."""
    from vtkmodules.vtkCommonDataModel import vtkPlane
    from vtkmodules.vtkFiltersCore import vtkCutter
    u, v = [j for j in range(3) if j != axis]
    h = np.zeros(3)
    h[u] = h[v] = math.sqrt(0.5)
    corners = np.array([[x, y, z] for x in (it["lo"][0], it["hi"][0]) for y in (it["lo"][1], it["hi"][1])
                        for z in (it["lo"][2], it["hi"][2])]) @ h
    size = float(np.linalg.norm(it["hi"] - it["lo"]))
    step = min(max(size / 14, 0.4), 25.0)
    plane = vtkPlane()
    plane.SetOrigin(0, 0, 0)
    plane.SetNormal(*h)
    c = vtkCutter()
    c.SetCutFunction(plane)
    c.SetInputConnection(cap.GetOutputPort())
    n = min(400, int((corners.max() - corners.min()) / step) + 1)
    c.GenerateValues(n, corners.min() + step / 2, corners.min() + step / 2 + step * (n - 1))
    return c


# -- cameras, labels ---------------------------------------------------------------------------
def _nice(x: float) -> float:
    """The largest 1, 2 or 5 times a power of ten not above `x`."""
    if x <= 0:
        return 1.0
    e = math.floor(math.log10(x))
    for m in (5, 2, 1):
        if m * 10 ** e <= x:
            return m * 10 ** e
    return 10 ** e


def fmt_mm(v: float) -> str:
    v = float(v)
    if abs(v) >= 100:
        return f"{v:.0f}"
    return f"{v:.1f}".rstrip("0").rstrip(".") if abs(v) >= 1 else f"{v:.3g}"


def _basis(view) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Unit vectors toward the eye, up and right for a view name or an (eye, up) pair."""
    eye, up = VIEWS[view] if isinstance(view, str) else view
    eye = np.array(eye, float)
    eye /= np.linalg.norm(eye)
    right = np.cross(-eye, np.array(up, float))
    right /= np.linalg.norm(right)
    return eye, np.cross(right, -eye), right


def _corners(lo, hi) -> np.ndarray:
    return np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])


def corners(items) -> np.ndarray:
    """The corners of every drawn part's own box: in iso they frame the parts far tighter than the
    corners of one box around them all, which reach out where no part is."""
    lo = np.array([i["lo"] for i in items])
    hi = np.array([i["hi"] for i in items])
    pick = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], bool)
    return np.where(pick[None, :, :], hi[:, None, :], lo[:, None, :]).reshape(-1, 3)


def fit_scale(lo, hi, view, aspect: float, margin: float = 1.12, pts=None) -> float:
    """The parallel scale (half the view height, mm) that frames the box, or the points `pts`, from
    `view`."""
    _, up, right = _basis(view)
    c = _corners(lo, hi) if pts is None else pts
    w, h = np.ptp(c @ right), np.ptp(c @ up)
    return max(h / 2, w / 2 / aspect, 1e-3) * margin


def _camera(r, lo, hi, view, aspect: float, margin: float = 1.12, scale: float | None = None, pts=None):
    """A parallel camera on the middle of what it frames (the box, or the points `pts`).
    Returns (scale, up, right, centre) for 2D overlays: `centre` is at the middle of the picture."""
    eye, up, right = _basis(view)
    scale = scale or fit_scale(lo, hi, view, aspect, margin, pts)
    c = (lo + hi) / 2
    if pts is not None and len(pts):  # move across the view to the middle of the points' outline
        pr, pu = pts @ right, pts @ up
        c = c + right * ((pr.min() + pr.max()) / 2 - c @ right) + up * ((pu.min() + pu.max()) / 2 - c @ up)
    diag = max(float(np.linalg.norm(hi - lo)), 1.0)
    cam = r.GetActiveCamera()
    cam.ParallelProjectionOn()
    cam.SetFocalPoint(*c)
    cam.SetPosition(*(c + eye * diag * 2))
    cam.SetViewUp(*up)
    cam.SetParallelScale(scale)
    r.ResetCameraClippingRange(lo[0], hi[0], lo[1], hi[1], lo[2], hi[2])
    return scale, up, right, c


def orbit(azimuth: float, elevation: float) -> tuple:
    """(eye, up) at `azimuth` degrees around +Z from the front toward the right, `elevation` up."""
    a, e = math.radians(azimuth - 90.0), math.radians(max(-89.9, min(89.9, elevation)))
    return (math.cos(a) * math.cos(e), math.sin(a) * math.cos(e), math.sin(e)), (0.0, 0.0, 1.0)


def parse_orbit(view: str) -> tuple | None:
    """`"30/20"`: azimuth 30, elevation 20 degrees. None when `view` is not of that form."""
    az, sep, el = str(view).partition("/")
    if not sep:
        return None
    try:
        a, e = float(az), float(el)
    except ValueError:
        return None
    return orbit(a, e) if math.isfinite(a) and math.isfinite(e) else None


def turntable(n: int = 8, elevation: float = 25.0) -> list[tuple[str, tuple]]:
    """`n` views around +Z at one elevation, starting from the front, turning toward the right."""
    return [(f"{360.0 * k / n:.0f} deg", orbit(360.0 * k / n, elevation)) for k in range(n)]


def _lines2d(r, segs, color=None, width: float = 1.5):
    """Line segments [(x0, y0, x1, y1)] in viewport pixels, drawn over the scene."""
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
    from vtkmodules.vtkRenderingCore import vtkActor2D, vtkCoordinate, vtkPolyDataMapper2D
    pts, lines = vtkPoints(), vtkCellArray()
    for x0, y0, x1, y1 in segs:
        i = pts.InsertNextPoint(x0, y0, 0)
        pts.InsertNextPoint(x1, y1, 0)
        lines.InsertNextCell(2)
        lines.InsertCellPoint(i)
        lines.InsertCellPoint(i + 1)
    pd = vtkPolyData()
    pd.SetPoints(pts)
    pd.SetLines(lines)
    coord = vtkCoordinate()
    coord.SetCoordinateSystemToViewport()
    m = vtkPolyDataMapper2D()
    m.SetInputData(pd)
    m.SetTransformCoordinate(coord)
    a = vtkActor2D()
    a.SetMapper(m)
    a.GetProperty().SetColor(*(v / 255 for v in color or T["fg"]))
    a.GetProperty().SetLineWidth(width)
    r.AddActor2D(a)
    return a


def spread(ys: list[float], gap: float, lo: float, hi: float) -> list[float]:
    """Positions for labels wanted at `ys` (sorted), each `gap` apart, kept in order and within
    [lo, hi], moved as little as a push up then a push down allows; packed evenly when they cannot fit."""
    n = len(ys)
    if not n:
        return []
    if (n - 1) * gap > hi - lo:
        step = (hi - lo) / max(n - 1, 1)
        return [lo + i * step for i in range(n)]
    y = [min(max(v, lo), hi) for v in ys]
    for i in range(1, n):
        y[i] = max(y[i], y[i - 1] + gap)
    y[-1] = min(y[-1], hi)
    for i in range(n - 2, -1, -1):
        y[i] = min(y[i], y[i + 1] - gap)
    return y


def leader_labels(r, targets, centre, up, right, scale: float, pw: float, ph: float,
                  gap: float = 18.0, box=None) -> list[tuple]:
    """Name each target [(text, xyz)] in two columns beside the drawing, each label as near the
    height of its point as the others allow, with a leader line to the point. Labels keep the
    order of their points' heights, so leaders on one side do not cross. Returns the placements
    (text, x, y, label x, label y)."""
    px = ph / (2 * scale)
    pts = []
    for text, p in targets:
        d = np.array([(p - centre) @ right, (p - centre) @ up]) * px
        pts.append([text, pw / 2 + d[0], ph / 2 + d[1]])
    if box is not None:  # (lo, hi), or points that outline the drawing
        cs = (np.asarray(box) if isinstance(box, np.ndarray) and box.ndim == 2 else _corners(*box)) - centre
        cx = pw / 2 + (cs @ right) * px
        x0, x1 = float(cx.min()), float(cx.max())
    else:
        xs = [q[1] for q in pts]
        x0, x1 = min(xs), max(xs)
    # Sides by where each point is, then balanced: the points nearest the middle cross over.
    order = sorted(pts, key=lambda q: q[1])
    n = len(order)
    k = min(max(sum(q[1] < pw / 2 for q in order), round(0.3 * n)), n - round(0.3 * n))
    char = 7.6  # px per character at 14 px
    placed = []
    for side, group in ((True, order[:k]), (False, order[k:])):
        if not group:
            continue
        group.sort(key=lambda q: q[2])
        wide = max(len(q[0]) for q in group) * char
        lx = max(x0 - 28, wide + 12) if side else min(x1 + 28, pw - wide - 12)
        for (text, x, y), ly in zip(group, spread([q[2] for q in group], gap, 44.0, ph - 48.0)):
            placed.append((text, x, y, lx, ly, side))
    _lines2d(r, [(x, y, lx + (6 if lt else -6), ly) for _, x, y, lx, ly, lt in placed], None, 1.0)
    _lines2d(r, [(x - 2, y, x + 2, y) for _, x, y, *_ in placed] + [(x, y - 2, x, y + 2) for _, x, y, *_ in placed], None, 3)
    for text, _, _, lx, ly, lt in placed:
        _text(r, text, lx, ly - 6, 14, None, right=lt)
    return [q[:5] for q in placed]


def _text(r, s: str, x: float, y: float, size: int = 16, color=None, right: bool = False):
    from vtkmodules.vtkRenderingCore import vtkTextActor
    t = vtkTextActor()
    t.SetInput(s)
    p = t.GetTextProperty()
    p.SetColor(*(v / 255 for v in color or T["fg"]))
    p.SetFontSize(size)
    p.SetFontFamilyToArial()
    if right:
        p.SetJustificationToRight()
    t.SetPosition(x, y)
    r.AddActor2D(t)
    return t


def _scale_bar(r, px_w: int, px_h: int, scale: float):
    """A bar of a round length at the bottom left of the viewport, with its length in mm."""
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
    from vtkmodules.vtkRenderingCore import vtkActor2D, vtkCoordinate, vtkPolyDataMapper2D
    px_per_mm = px_h / (2 * scale)
    length = _nice(0.22 * px_w / px_per_mm)
    L = length * px_per_mm
    x0, y0, tick = 16.0, 16.0, 6.0
    pts = vtkPoints()
    for p in ((x0, y0), (x0 + L, y0), (x0, y0 - tick / 2), (x0, y0 + tick), (x0 + L, y0 - tick / 2), (x0 + L, y0 + tick)):
        pts.InsertNextPoint(p[0], p[1], 0)
    lines = vtkCellArray()
    for a, b in ((0, 1), (2, 3), (4, 5)):
        lines.InsertNextCell(2)
        lines.InsertCellPoint(a)
        lines.InsertCellPoint(b)
    pd = vtkPolyData()
    pd.SetPoints(pts)
    pd.SetLines(lines)
    coord = vtkCoordinate()
    coord.SetCoordinateSystemToViewport()
    m = vtkPolyDataMapper2D()
    m.SetInputData(pd)
    m.SetTransformCoordinate(coord)
    a = vtkActor2D()
    a.SetMapper(m)
    a.GetProperty().SetColor(*(v / 255 for v in T["fg"]))
    a.GetProperty().SetLineWidth(2)
    r.AddActor2D(a)
    _text(r, f"{fmt_mm(length)} mm", x0 + L + 8, y0 - 6, 14)
    return length


# -- the window --------------------------------------------------------------------------------
def window(size: tuple[int, int]):
    """The one offscreen render window, made on first use and finalized at exit."""
    global _win
    load_vtk()
    from vtkmodules.vtkRenderingCore import vtkRenderWindow
    if _win is None:
        _win = vtkRenderWindow()
        _win.SetOffScreenRendering(1)
        _win.SetMultiSamples(4)
        _win.SetAlphaBitPlanes(1)
        atexit.register(close)
    rens = _win.GetRenderers()
    for r in [rens.GetItemAsObject(i) for i in range(rens.GetNumberOfItems())]:
        _win.RemoveRenderer(r)
    _win.SetSize(int(size[0]), int(size[1]))
    # Without a desktop session (a sandbox, a remote login) the window gets no graphics context, and
    # the first drawing call is a call to address 0 that ends the process.
    _win.Initialize()
    _win.MakeCurrent()
    if not _win.IsCurrent():
        _win = None
        raise RenderCrash("no graphics context: this process cannot reach the desktop session")
    return _win


def close() -> None:
    """Free the render window and the cached meshes."""
    global _win
    if _win is not None:
        rens = _win.GetRenderers()
        for r in [rens.GetItemAsObject(i) for i in range(rens.GetNumberOfItems())]:
            _win.RemoveRenderer(r)
        _win.Finalize()
        _win = None
    _cache.clear()
    _cache_bytes[0] = 0


def snapshot(win) -> np.ndarray:
    """The window's pixels as an (h, w, 3) uint8 array, top row first."""
    from vtkmodules.util.numpy_support import vtk_to_numpy
    from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter
    win.Render()
    f = vtkWindowToImageFilter()
    f.SetInput(win)
    f.SetInputBufferTypeToRGB()
    f.ReadFrontBufferOff()
    f.Update()
    img = f.GetOutput()
    w, h, _ = img.GetDimensions()
    a = vtk_to_numpy(img.GetPointData().GetScalars()).reshape(h, w, -1)[::-1]
    return np.ascontiguousarray(a[:, :, :3])


def write_png(rgb: np.ndarray, path: Path) -> Path:
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgb).save(path, optimize=False, compress_level=3)
    return path
