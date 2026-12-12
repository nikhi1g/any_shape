"""Tessellation and the ASM1 mesh format (docs/design.md section 7).

Face and edge indices are 0-based positions in `faces(shape)` and `edges(shape)`: the same order
as build123d's `shape.faces()` and `shape.edges()`, so `tri_face[i] == 3` means `shape.faces()[3]`.

The kernel's triangulation is read face by face, straight from memory; numpy then joins the
corners of each face again and makes smooth normals. Python touches each node and triangle once
(about 1 us each); everything after that is array work.
"""
from __future__ import annotations

import json
import struct
from typing import Any, Iterable, Sequence

import numpy as np

MAGIC = b"ASM1"


class Mesh:
    """Triangles with the B-rep face behind each, and edge polylines with the edge behind each."""

    __slots__ = ("positions", "normals", "triangles", "tri_face", "segments", "seg_edge", "faces", "edges")

    def __init__(self, positions=None, normals=None, triangles=None, tri_face=None, segments=None,
                 seg_edge=None, faces: int = 0, edges: int = 0):
        self.positions = _arr(positions, np.float32, 3)
        self.normals = _arr(normals, np.float32, 3)
        self.triangles = _arr(triangles, np.uint32, 3)
        self.tri_face = _arr(tri_face, np.uint32, 0)
        self.segments = _arr(segments, np.float32, 6)
        self.seg_edge = _arr(seg_edge, np.uint32, 0)
        self.faces = int(faces)
        self.edges = int(edges)

    # -- sizes ---------------------------------------------------------------------------
    @property
    def nv(self) -> int:
        return len(self.positions)

    @property
    def nt(self) -> int:
        return len(self.triangles)

    @property
    def ns(self) -> int:
        return len(self.segments)

    @property
    def nbytes(self) -> int:
        return sum(getattr(self, k).nbytes for k in ("positions", "normals", "triangles", "tri_face",
                                                     "segments", "seg_edge"))

    @property
    def bbox(self) -> list:
        """[x0, y0, z0, x1, y1, z1] over triangle and edge points; zeros when empty."""
        pts = [a for a in (self.positions, self.segments.reshape(-1, 3)) if len(a)]
        if not pts:
            return [0.0] * 6
        p = np.concatenate(pts) if len(pts) > 1 else pts[0]
        return [float(x) for x in (*p.min(0), *p.max(0))]

    def __repr__(self) -> str:
        return f"Mesh(v={self.nv}, t={self.nt}, s={self.ns}, faces={self.faces}, edges={self.edges})"

    # -- ASM1 ----------------------------------------------------------------------------
    def to_bytes(self) -> bytes:
        head = json.dumps({"v": self.nv, "t": self.nt, "s": self.ns, "faces": self.faces,
                           "edges": self.edges, "bbox": [round(x, 6) for x in self.bbox]},
                          separators=(",", ":")).encode()
        head += b" " * (-len(head) % 4)
        return b"".join([MAGIC, struct.pack("<I", len(head)), head,
                         self.positions.astype("<f4", copy=False).tobytes(),
                         self.normals.astype("<f4", copy=False).tobytes(),
                         self.triangles.astype("<u4", copy=False).tobytes(),
                         self.tri_face.astype("<u4", copy=False).tobytes(),
                         self.segments.astype("<f4", copy=False).tobytes(),
                         self.seg_edge.astype("<u4", copy=False).tobytes()])

    @classmethod
    def from_bytes(cls, b: bytes) -> "Mesh":
        """Decode ASM1. Anything damaged (cut short, a bad header, an index past the end) raises
        ValueError, so a cache can drop the file and mesh again."""
        if b[:4] != MAGIC:
            raise ValueError("not an ASM1 mesh")
        try:
            (h,) = struct.unpack_from("<I", b, 4)
            head = json.loads(b[8:8 + h])
            nv, nt, ns = (int(head[k]) for k in ("v", "t", "s"))
            faces, edges = int(head["faces"]), int(head["edges"])
        except (struct.error, ValueError, KeyError, TypeError) as e:
            raise ValueError(f"damaged ASM1 header: {e}") from None
        off = 8 + h
        if min(nv, nt, ns) < 0 or off + 4 * (6 * nv + 4 * nt + 7 * ns) != len(b):
            raise ValueError(f"ASM1 length {len(b)} does not match its header")
        out = []
        for dtype, n in (("<f4", nv * 3), ("<f4", nv * 3), ("<u4", nt * 3), ("<u4", nt),
                         ("<f4", ns * 6), ("<u4", ns)):
            out.append(np.frombuffer(b, dtype, n, off))
            off += 4 * n
        if nt and int(out[2].max()) >= nv:
            raise ValueError("ASM1 triangle names a vertex past the end")
        return cls(*out, faces=faces, edges=edges)

    # -- moving and joining --------------------------------------------------------------
    def transformed(self, m: Sequence) -> "Mesh":
        """This mesh moved by the frame `m` (16 floats, row-major)."""
        a = np.asarray(m, dtype=np.float64).reshape(4, 4)
        r, t = a[:3, :3], a[:3, 3]
        nrm = self.normals @ np.linalg.inv(r)  # inverse transpose, applied to row vectors
        ln = np.linalg.norm(nrm, axis=1, keepdims=True)
        nrm = np.divide(nrm, ln, out=np.zeros_like(nrm), where=ln > 0)
        seg = (self.segments.reshape(-1, 3) @ r.T + t).reshape(-1, 6)
        return Mesh(self.positions @ r.T + t, nrm, self.triangles, self.tri_face, seg, self.seg_edge,
                    self.faces, self.edges)


def merge(meshes: Iterable[Mesh]) -> Mesh:
    """One mesh from many. Face and edge ids are offset so each source keeps its own range."""
    meshes = list(meshes)
    if not meshes:
        return Mesh()
    nv = np.cumsum([0] + [m.nv for m in meshes])[:-1]
    nf = np.cumsum([0] + [m.faces for m in meshes])[:-1]
    ne = np.cumsum([0] + [m.edges for m in meshes])[:-1]
    cat = np.concatenate
    return Mesh(cat([m.positions for m in meshes]), cat([m.normals for m in meshes]),
                cat([m.triangles + np.uint32(o) for m, o in zip(meshes, nv)]),
                cat([m.tri_face + np.uint32(o) for m, o in zip(meshes, nf)]),
                cat([m.segments for m in meshes]),
                cat([m.seg_edge + np.uint32(o) for m, o in zip(meshes, ne)]),
                int(sum(m.faces for m in meshes)), int(sum(m.edges for m in meshes)))


# -- the kernel side ---------------------------------------------------------------------
def _wrapped(shape: Any) -> Any:
    return getattr(shape, "wrapped", shape)


def _indexed(shape: Any, kind: str) -> list:
    """Distinct sub-shapes in first-seen order: the order of build123d's faces() and edges()."""
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IMap
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    found = IMap()
    w = _wrapped(shape)
    if w is None or w.IsNull():
        return []
    TopExp.MapShapes_s(w, TopAbs_FACE if kind == "face" else TopAbs_EDGE, found)
    cast = TopoDS.Face if kind == "face" else TopoDS.Edge
    return [cast(found.FindKey(i)) for i in range(1, found.Extent() + 1)]


def faces(shape: Any) -> list:
    """The TopoDS faces of `shape`, indexed as `tri_face` indexes them."""
    return _indexed(shape, "face")


def edges(shape: Any) -> list:
    """The TopoDS edges of `shape`, indexed as `seg_edge` indexes them."""
    return _indexed(shape, "edge")


def tessellate(shape: Any, tolerance: float = 0.1, angular: float = 0.3) -> Mesh:
    """Mesh a shape in its own frame. `tolerance` is the chord deviation in mm, `angular` in radians."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    w = _wrapped(shape)
    if w is None or w.IsNull():
        return Mesh()
    # A copy without triangles (0.3 ms): the kernel keeps a finer mesh made earlier (an export at
    # 0.01) instead of the one asked for, and meshing in place would change a shape others share.
    w = BRepBuilderAPI_Copy(w, True, False).Shape()
    BRepMesh_IncrementalMesh(w, float(tolerance), False, float(angular), True)
    fl, el = faces(w), edges(w)
    corners, tri_face = _corners(fl)
    positions, normals, triangles = _weld(corners, tri_face)
    segments, seg_edge = _edge_polylines(el, fl)
    return Mesh(positions, normals, triangles, tri_face, segments, seg_edge, len(fl), len(el))


def _corners(fl: list) -> tuple:
    """(nt, 3, 3) float32 corners of every face's triangles, wound outward, and the face of each.

    Read from the triangulation in memory. The kernel's STL writer did this in one C++ pass, but
    through a temporary file whose create, open and unlink cost 0.1 to 0.5 s a part when the disk
    is busy (measured 03:36 by render); the per-node reads here cost about 20 ms per 25 000
    triangles and do not depend on the disk."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location
    out, ids = [], []
    for i, f in enumerate(fl):
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        if tri is None or tri.NbTriangles() == 0:
            continue
        node = tri.Node
        p = np.array([node(k).Coord() for k in range(1, tri.NbNodes() + 1)], np.float64)
        triangle = tri.Triangle
        t = np.array([triangle(k).Get() for k in range(1, tri.NbTriangles() + 1)], np.int64) - 1
        if not loc.IsIdentity():
            tr = loc.Transformation()
            m = np.array([[tr.Value(r, c) for c in (1, 2, 3, 4)] for r in (1, 2, 3)])
            p = p @ m[:, :3].T + m[:, 3]
        if f.Orientation() == TopAbs_REVERSED:  # the face's material is on the other side
            t = t[:, ::-1]
        out.append(p[t])
        ids.append(np.full(len(t), i, np.uint32))
    if not out:
        return np.zeros((0, 3, 3), np.float32), np.zeros(0, np.uint32)
    return np.concatenate(out).astype(np.float32), np.concatenate(ids)


def _weld(corners: np.ndarray, tri_face: np.ndarray) -> tuple:
    """Share the corners of each face that sit on the same point; area-weighted smooth normals.
    Corners on different faces stay apart, so every face edge stays sharp."""
    nt = len(corners)
    if nt == 0:
        return np.zeros((0, 3), np.float32), np.zeros((0, 3), np.float32), np.zeros((0, 3), np.uint32)
    flat = np.ascontiguousarray(corners.reshape(-1, 3), dtype=np.float32)
    flat += np.float32(0.0)  # -0.0 becomes 0.0 so equal points have equal bits
    key = np.empty((nt * 3, 4), np.uint32)
    key[:, 0] = np.repeat(tri_face, 3)
    key[:, 1:] = flat.view(np.uint32)
    k64 = key.view(np.uint64)  # two words per corner: (face, x) and (y, z)
    order = np.lexsort((k64[:, 1], k64[:, 0]))
    ks = k64[order]
    new = np.empty(len(ks), bool)
    new[0] = True
    np.any(ks[1:] != ks[:-1], axis=1, out=new[1:])
    ids_sorted = np.cumsum(new) - 1
    inv = np.empty(nt * 3, np.int64)
    inv[order] = ids_sorted
    positions = flat[order[new]]
    triangles = inv.reshape(-1, 3)
    c = corners.astype(np.float64)
    fn = np.cross(c[:, 1] - c[:, 0], c[:, 2] - c[:, 0])  # length is twice the area: area weighting
    nv = len(positions)
    vn = np.stack([np.bincount(inv, np.repeat(fn[:, k], 3), nv) for k in range(3)], axis=1)
    ln = np.linalg.norm(vn, axis=1, keepdims=True)
    vn = np.divide(vn, ln, out=np.zeros_like(vn), where=ln > 0)
    return positions, vn.astype(np.float32), triangles.astype(np.uint32)


def _edge_polylines(el: list, fl: list) -> tuple:
    """Segments of every edge, from the polygon the mesher left on it, or sampled when it left none."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopLoc import TopLoc_Location
    from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as DMap
    from OCP.TopoDS import TopoDS, TopoDS_Compound
    from OCP.BRep import BRep_Builder
    parents = DMap()
    if fl:
        comp = TopoDS_Compound()
        bld = BRep_Builder()
        bld.MakeCompound(comp)
        for f in fl:
            bld.Add(comp, f)
        TopExp.MapShapesAndAncestors_s(comp, TopAbs_EDGE, TopAbs_FACE, parents)
    segs, ids = [], []
    for i, e in enumerate(el):
        if BRep_Tool.Degenerated_s(e):
            continue
        pts = None
        loc = TopLoc_Location()
        poly = BRep_Tool.Polygon3D_s(e, loc)
        if poly is not None:
            t, arr = loc.Transformation(), poly.Nodes()
            pts = [arr.Value(k).Transformed(t) for k in range(arr.Lower(), arr.Upper() + 1)]
        elif parents.Contains(e):
            for f in parents.FindFromKey(e):
                floc = TopLoc_Location()
                tri = BRep_Tool.Triangulation_s(TopoDS.Face(f), floc)
                if tri is None:
                    continue
                pot = BRep_Tool.PolygonOnTriangulation_s(e, tri, floc)
                if pot is None:
                    continue
                t = floc.Transformation()
                # by index: iterating the kernel's integer array costs about 1 ms an edge
                pts = [tri.Node(pot.Node(k)).Transformed(t) for k in range(1, pot.NbNodes() + 1)]
                break
        if pts is None:
            pts = _sample_edge(e)
        if len(pts) < 2:
            continue
        a = np.array([(p.X(), p.Y(), p.Z()) for p in pts], np.float32)
        segs.append(np.hstack([a[:-1], a[1:]]))
        ids.append(np.full(len(a) - 1, i, np.uint32))
    if not segs:
        return np.zeros((0, 6), np.float32), np.zeros(0, np.uint32)
    return np.concatenate(segs), np.concatenate(ids)


def _sample_edge(e: Any, n: int = 24) -> list:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    try:
        c = BRepAdaptor_Curve(e)
        t0, t1 = c.FirstParameter(), c.LastParameter()
        return [c.Value(t0 + (t1 - t0) * k / n) for k in range(n + 1)]
    except Exception:  # an edge the adaptor cannot read is left out of the picture, not fatal
        return []


def _arr(a: Any, dtype: Any, width: int) -> np.ndarray:
    if a is None:
        return np.zeros((0, width) if width else 0, dtype)
    a = np.asarray(a, dtype=dtype)
    return a.reshape(-1, width) if width else a.reshape(-1)
