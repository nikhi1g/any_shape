"""Sizes a machine reads from the STEP file itself (AP242 semantic PMI): each hole's diameter with
its tolerance, so a shop's CAM or inspection program finds the holes without the drawing.

A size the design does not tolerance is held to the general tolerance the part names (design.md 8:
ISO 2768-1 class m unless its `tolerance` metadata says f, c or v). The deviations are the
standard's table, kind datasheet.
"""
from __future__ import annotations

import math
import re
from typing import Any

SOURCE = "ISO 2768-1:1989 table 1, https://www.iso.org/standard/7748.html (datasheet)"
# Upper limit of each nominal size range in mm (0.5 up to 3, over 3 up to 6, ...), then the
# permissible deviation +- mm of each class in that range; None where the class gives none.
RANGES = (3, 6, 30, 120, 400, 1000, 2000, 4000)
GENERAL = {
    "f": (0.05, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5, None),
    "m": (0.1, 0.1, 0.2, 0.3, 0.5, 0.8, 1.2, 2.0),
    "c": (0.2, 0.3, 0.5, 0.8, 1.2, 2.0, 3.0, 4.0),
    "v": (None, 0.5, 1.0, 1.5, 2.5, 4.0, 6.0, 8.0),
}


def tolerance_class(text: Any) -> str:
    """The ISO 2768-1 class a part's tolerance names ("ISO 2768-1 f", "ISO 2768-mK", ...): m when none."""
    m = re.search(r"2768(?:-1)?[\s-]*([fmcv])", str(text or ""), re.IGNORECASE)
    return m.group(1).lower() if m else "m"


def general(size: float, cls: str = "m") -> float | None:
    """The +- deviation in mm ISO 2768-1 allows a linear size, or None outside its table."""
    if not 0.5 <= size <= RANGES[-1]:
        return None
    return GENERAL[cls][next(i for i, hi in enumerate(RANGES) if size <= hi)]


def holes(shape: Any) -> list[tuple[Any, float]]:
    """`(first face, diameter)` of each full cylindrical hole of `shape`. A hole the kernel split
    into several faces counts once; a concave fillet (part of a cylinder) is not a hole."""
    from build123d import Vector
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_SurfaceType
    groups: dict = {}
    for f in shape.faces():
        s = BRepAdaptor_Surface(f.wrapped)
        if s.GetType() != GeomAbs_SurfaceType.GeomAbs_Cylinder:
            continue
        cyl = s.Cylinder()
        r, o, d = cyl.Radius(), Vector(cyl.Axis().Location()), Vector(cyl.Axis().Direction())
        u0, u1, _, _ = BRepTools.UVBounds_s(f.wrapped)
        p = f.position_at(0.5, 0.5) - o
        radial = p - d * p.dot(d)
        if f.normal_at(0.5, 0.5).dot(radial) >= 0:
            continue  # the outward normal points away from the axis: a boss or a rounded outside
        foot = o - d * o.dot(d)  # the axis as a line: its point nearest the origin, the same for every face
        d = d if (round(d.X, 6), round(d.Y, 6), round(d.Z, 6)) > (0, 0, 0) else -d
        key = (round(r, 4), *(round(c, 3) for c in foot), *(round(c, 4) for c in d))
        g = groups.setdefault(key, [f, 0.0, r])
        g[1] += u1 - u0
    return [(face, 2 * r) for face, span, r in groups.values() if span >= 2 * math.pi - 1e-3]


def annotate(doc: Any, label: Any, shape: Any, tolerance: Any = None) -> int:
    """Add a diameter size with its +- tolerance to `label` (a part in `doc`) for each hole of
    `shape`. Returns how many were added."""
    from OCP.XCAFDimTolObjects import XCAFDimTolObjects_DimensionObject, XCAFDimTolObjects_DimensionType
    from OCP.XCAFDoc import XCAFDoc_Dimension, XCAFDoc_DocumentTool
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    dims = XCAFDoc_DocumentTool.DimTolTool_s(doc.Main())
    cls = tolerance_class(tolerance)
    n = 0
    for face, d in holes(shape):
        tol = general(d, cls)
        if tol is None:
            continue
        sub = shapes.AddSubShape(label, face.wrapped)
        if sub.IsNull():
            continue
        dl = dims.AddDimension()
        obj = XCAFDimTolObjects_DimensionObject()
        obj.SetType(XCAFDimTolObjects_DimensionType.XCAFDimTolObjects_DimensionType_Size_Diameter)
        obj.SetValue(round(d, 4))
        obj.SetUpperTolValue(tol)
        obj.SetLowerTolValue(tol)  # a magnitude: the writer stores -tol as the lower bound (run 04:20)
        XCAFDoc_Dimension.Set_s(dl).SetObject(obj)
        dims.SetDimension(sub, dl)
        n += 1
    return n
