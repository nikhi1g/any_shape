"""One XCAF document per export: the design tree with names, colours and shared part shapes.

Every distinct `shape_key` becomes one part label; each node that uses it is a component that
references that label with its own placement. A 400-joint arm made of 6 distinct parts therefore
writes 6 bodies and 400 placements, in STEP and in glTF alike.
"""
from __future__ import annotations

from typing import Any

KINDS = ("made", "bought")  # reference objects (a cart, a kerb) are never made: not exported


def _hex(c: Any) -> tuple[float, float, float] | None:
    """`"#768390"`, `(r, g, b)` in 0..1 or 0..255: sRGB in 0..1, or None."""
    if c is None:
        return None
    if isinstance(c, str):
        s = c.lstrip("#")
        if len(s) in (6, 8):
            try:
                return tuple(int(s[i:i + 2], 16) / 255 for i in (0, 2, 4))
            except ValueError:
                return None
        return None
    try:
        rgb = [float(x) for x in list(c)[:3]]
    except (TypeError, ValueError):
        return None
    if len(rgb) != 3:
        return None
    return tuple(x / 255 for x in rgb) if max(rgb) > 1 else tuple(rgb)


def location(m: list) -> Any:
    """A row-major 4x4 (16 floats, child to parent) as an OCCT TopLoc_Location."""
    from OCP.gp import gp_Trsf
    from OCP.TopLoc import TopLoc_Location
    t = gp_Trsf()
    t.SetValues(*[float(x) for x in m[:12]])
    return TopLoc_Location(t)


def _unlocated(shape: Any) -> Any:
    """The TopoDS shape with an identity location at its top, so XCAF stores it as a plain part."""
    s = getattr(shape, "wrapped", shape)
    if s.Location().IsIdentity():
        return s
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    c = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(c)
    b.Add(c, s)
    return c


BOUGHT = "#c69026"  # the window's colour for an unpainted bought part (render.engine.KIND_COLOR)


def color_of(node: Any) -> tuple | None:
    """`meta.color`; a bought part with none gets the window's bought colour, so every part of a
    STEP file arrives coloured (a catalog part rarely carries one)."""
    rgb = _hex(node.meta.get("color")) if node.meta else None
    return rgb or (_hex(BOUGHT) if getattr(node, "kind", None) == "bought" else None)


def density(material: str | None) -> tuple[str, float] | None:
    """(library key, g/cm3) of a material the library knows, else None."""
    if not material:
        return None
    try:
        from ..lib import materials
        m = materials.get(material)
        return str(m.get("key") or material), float(m["density_g_cm3"])
    except (ImportError, KeyError, TypeError, ValueError):
        return None


def build(design: Any, top: Any, kinds: tuple = KINDS, name: str | None = None,
          pmi: bool = False) -> tuple[Any, dict, list, int]:
    """The XCAF document of the subtree at `top` (a Node), in `top`'s own frame.

    Returns `(doc, labels, failed, sizes)`: `labels` maps shape_key to its part label; `failed` lists
    `(path, message)` for leaves whose shape could not be had, which are left out. With `pmi`, each
    hole of a made part carries its diameter and tolerance (`pmi.annotate`); `sizes` counts them.
    """
    from OCP.Quantity import Quantity_Color, Quantity_TypeOfColor
    from OCP.TCollection import TCollection_ExtendedString, TCollection_HAsciiString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool

    # Built directly and never opened in the application, so nothing stays open after the export.
    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    XCAFApp_Application.GetApplication_s().InitDocument(doc)
    XCAFDoc_DocumentTool.SetLengthUnit_s(doc, 0.001)
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    colors = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    mats = XCAFDoc_DocumentTool.MaterialTool_s(doc.Main())
    shapes.SetAutoNaming_s(False)
    surf = XCAFDoc_ColorType.XCAFDoc_ColorSurf
    labels: dict = {}
    failed: list = []
    painted: dict = {}  # shape_key -> the colour on its part label
    sizes = [0]

    def named(label: Any, text: str) -> None:
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(text))

    def paint(label: Any, rgb: tuple | None) -> None:
        if rgb:
            colors.SetColor(label, Quantity_Color(*rgb, Quantity_TypeOfColor.Quantity_TOC_sRGB), surf)

    def part(node: Any) -> Any:
        if node.shape_key not in labels:
            label = shapes.AddShape(_unlocated(design.shape(node)), False, False)
            named(label, node.definition.rpartition(":")[2] or node.name if node.definition else node.name)
            painted[node.shape_key] = color_of(node)
            paint(label, painted[node.shape_key])
            d = density(node.material)
            if d:  # written as MATERIAL_DESIGNATION with its density, so a receiving CAD gets the mass
                h = TCollection_HAsciiString
                mats.SetMaterial(label, h(d[0]), h(f"{node.material}, density {d[1]} g/cm3 from the library"),
                                 d[1], h("density"), h("POSITIVE_RATIO_MEASURE"))
            if pmi and node.kind == "made":
                from . import pmi as semantic
                sizes[0] += semantic.annotate(doc, label, design.shape(node), node.meta.get("tolerance"))
            labels[node.shape_key] = label
        return labels[node.shape_key]

    def wanted(node: Any) -> bool:
        return node.kind in kinds and node.shape_key is not None if node.is_leaf else any(
            wanted(c) for c in node.children)

    def add(parent: Any, node: Any) -> None:
        if node.is_leaf:
            try:
                ref = part(node)
            except Exception as e:  # noqa: BLE001: a part that failed to build is left out, named
                failed.append((node.path, f"{type(e).__name__}: {e}"))
                return
        else:
            ref = shapes.NewShape()
            named(ref, node.name)
            for c in node.children:
                if wanted(c):
                    add(ref, c)
        comp = shapes.AddComponent(parent, ref, location(node.local))
        named(comp, node.name)
        rgb = color_of(node)
        if node.is_leaf and rgb and rgb != painted.get(node.shape_key):
            paint(comp, rgb)  # this instance differs from its part's own colour

    if top.is_leaf:
        part(top)
    else:
        root = shapes.NewShape()
        named(root, name or top.name)
        for c in top.children:
            if wanted(c):
                add(root, c)
    shapes.UpdateAssemblies()
    return doc, labels, failed, sizes[0]

