"""Read a STEP assembly back as placed, named, coloured solids: the proof that an export kept them."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Leaf:
    path: str  # names from the root down, joined by "/"
    name: str  # the part's own name; instances share it
    shape: Any  # build123d Solid or Compound, in the file's root frame
    color: tuple | None  # sRGB in 0..1
    part: int  # index of the distinct part; instances of one part share it
    density_g_mm3: float = 0.0  # from the file's material, as the kernel reads it; 0 when none


def step(path: Any) -> list[Leaf]:
    from build123d import Compound, Solid
    from OCP.IFSelect import IFSelect_ReturnStatus
    from OCP.Quantity import Quantity_Color
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.collections import Sequence_TDF_Label as TDF_LabelSequence
    from OCP.TDF import TDF_Label
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool, XCAFDoc_MaterialTool

    doc = TDocStd_Document(TCollection_ExtendedString("XCAF"))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.SetColorMode(True)
    if reader.ReadFile(str(path)) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise ValueError(f"cannot read STEP: {path}")
    reader.Transfer(doc)
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    colors = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    out: list[Leaf] = []
    index: dict = {}

    def name(label: Any) -> str:
        n = TDataStd_Name()
        return n.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(), n) else ""

    def color(label: Any) -> tuple | None:
        c = Quantity_Color()
        for kind in (XCAFDoc_ColorType.XCAFDoc_ColorSurf, XCAFDoc_ColorType.XCAFDoc_ColorGen):
            if colors.GetColor_s(label, kind, c):
                return c.Red(), c.Green(), c.Blue()
        return None

    def srgb(rgb: tuple | None) -> tuple | None:
        if rgb is None:
            return None
        return tuple(Quantity_Color.Convert_LinearRGB_To_sRGB_s(x) for x in rgb)

    def walk(label: Any, loc: Any, trail: list, inherited: tuple | None) -> None:
        ref = TDF_Label()
        own = name(label)
        if shapes.IsReference_s(label):
            loc = loc.Multiplied(shapes.GetLocation_s(label))
            shapes.GetReferredShape_s(label, ref)
        else:
            ref = label
        here = own or name(ref) or "unnamed"
        col = color(label) or color(ref) or inherited
        if shapes.IsAssembly_s(ref):
            kids = TDF_LabelSequence()
            shapes.GetComponents_s(ref, kids)
            for i in range(1, kids.Length() + 1):
                walk(kids.Value(i), loc, trail + [here], col)
            return
        s = shapes.GetShape_s(ref)
        key = ref.Tag()
        index.setdefault(key, len(index))
        placed = s.Moved(loc)
        wrap = Solid(placed) if placed.ShapeType() == TopAbs_ShapeEnum.TopAbs_SOLID else Compound(placed)
        out.append(Leaf("/".join(trail + [here]), name(ref), wrap, srgb(col), index[key],
                        XCAFDoc_MaterialTool.GetDensityForShape_s(ref)))

    free = TDF_LabelSequence()
    shapes.GetFreeShapes(free)
    for i in range(1, free.Length() + 1):
        walk(free.Value(i), TopLoc_Location(), [], None)
    return out


def sizes(path: Any) -> list[dict]:
    """The semantic sizes (AP242 PMI) of a STEP file: `{"type", "value", "upper", "lower"}` each."""
    from OCP.IFSelect import IFSelect_ReturnStatus
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.collections import Sequence_TDF_Label as TDF_LabelSequence
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_Dimension, XCAFDoc_DocumentTool

    doc = TDocStd_Document(TCollection_ExtendedString("XCAF"))
    reader = STEPCAFControl_Reader()
    reader.SetGDTMode(True)
    if reader.ReadFile(str(path)) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise ValueError(f"cannot read STEP: {path}")
    reader.Transfer(doc)
    labels = TDF_LabelSequence()
    XCAFDoc_DocumentTool.DimTolTool_s(doc.Main()).GetDimensionLabels(labels)
    out = []
    for i in range(1, labels.Length() + 1):
        # Set_s returns the attribute already on a dimension label; FindAttribute here fills a copy
        # that has no label, and its object cannot be read
        obj = XCAFDoc_Dimension.Set_s(labels.Value(i)).GetObject()
        out.append({"type": obj.GetType().name.rpartition("_")[2].lower(), "value": obj.GetValue(),
                    "upper": obj.GetUpperTolValue(), "lower": -obj.GetLowerTolValue()})  # kept as a magnitude
    return out
