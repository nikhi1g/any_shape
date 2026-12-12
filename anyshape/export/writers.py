"""File writers. Each takes an XCAF document or a shape and a path, and writes one file."""
from __future__ import annotations

import struct
from pathlib import Path
from typing import Any


def _quiet() -> None:
    from OCP.Message import Message, Message_Gravity
    for printer in Message.DefaultMessenger_s().Printers():
        printer.SetTraceLevel(Message_Gravity.Message_Fail)


SCHEMAS = {"ap214": "AP214IS", "ap203": "AP203", "ap242": "AP242DIS"}


def step(doc: Any, path: Path, *, name: str = "", author: str = "", org: str = "",
         description: str = "", system: str = "Any Shape", schema: str = "ap214") -> None:
    """STEP in millimetres, with names, colours and the assembly tree of `doc`.

    AP214 by default: what SOLIDWORKS and most CAM read with colours (docs/research of the sibling
    project, `geometry_stack.md`); `ap242` and `ap203` on request.
    """
    if schema.lower() not in SCHEMAS:
        raise ValueError(f"STEP schema {schema!r}: one of {', '.join(SCHEMAS)}")
    from OCP.APIHeaderSection import APIHeaderSection_MakeHeader
    from OCP.IFSelect import IFSelect_ReturnStatus
    from OCP.Interface import Interface_Static
    from OCP.STEPCAFControl import STEPCAFControl_Controller, STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_Controller, STEPControl_StepModelType
    from OCP.TCollection import TCollection_HAsciiString
    from OCP.XSControl import XSControl_WorkSession

    _quiet()
    STEPCAFControl_Controller.Init_s()
    STEPControl_Controller.Init_s()
    Interface_Static.SetCVal_s("write.step.schema", SCHEMAS[schema.lower()])
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    Interface_Static.SetIVal_s("write.surfacecurve.mode", 1)
    writer = STEPCAFControl_Writer(XSControl_WorkSession(), False)
    writer.SetColorMode(True)
    writer.SetNameMode(True)
    writer.SetLayerMode(True)
    writer.SetMaterialMode(True)
    writer.SetDimTolMode(True)  # sizes and tolerances in the document: written in AP242 only
    writer.Transfer(doc, STEPControl_StepModelType.STEPControl_AsIs)
    header = APIHeaderSection_MakeHeader(writer.Writer().Model())
    if not header.IsDone():
        header = APIHeaderSection_MakeHeader(0)
        header.Apply(writer.Writer().Model())
    h = TCollection_HAsciiString
    if name:
        header.SetName(h(name))
    header.SetAuthorValue(1, h(author))  # replaces the kernel's placeholders
    header.SetOrganizationValue(1, h(org or system))
    if description:
        header.SetDescriptionValue(1, h(description))
    header.SetOriginatingSystem(h(system))
    header.SetPreprocessorVersion(h(system))
    if writer.Write(str(path)) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise RuntimeError(f"STEP writer failed: {path}")


def iges(doc: Any, path: Path) -> None:
    """IGES 5.3 in millimetres, BRep mode (solids as MSBO), with names and colours."""
    from OCP.IGESCAFControl import IGESCAFControl_Writer
    from OCP.IGESControl import IGESControl_Controller
    from OCP.Interface import Interface_Static
    from OCP.TCollection import TCollection_HAsciiString

    _quiet()
    IGESControl_Controller.Init_s()
    Interface_Static.SetCVal_s("write.iges.unit", "MM")
    Interface_Static.SetIVal_s("write.iges.brep.mode", 1)
    writer = IGESCAFControl_Writer()
    writer.SetColorMode(True)
    writer.SetNameMode(True)
    if not writer.Transfer(doc):
        raise RuntimeError(f"IGES writer failed: {path}")
    # the kernel fills the author with the login name and the system with its own name: a file that
    # goes to a shop carries neither
    model = writer.Model()
    gs = model.GlobalSection()
    h = TCollection_HAsciiString
    gs.SetAuthorName(h(""))
    for setter in (gs.SetCompanyName, gs.SetSystemId, gs.SetInterfaceVersion, gs.SetSendName):
        setter(h("Any Shape"))
    gs.SetFileName(h(Path(path).name))
    model.SetGlobalSection(gs)
    if not writer.Write(str(path)):
        raise RuntimeError(f"IGES writer failed: {path}")


def glb(doc: Any, path: Path, shapes: list, tolerance: float, angular: float) -> None:
    """Binary glTF in metres, +Y up as the format requires; one mesh per distinct part."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.Message import Message_ProgressRange
    from OCP.RWGltf import RWGltf_CafWriter
    from OCP.RWMesh import RWMesh_CoordinateSystem
    from OCP.collections import IndexedDataMap_TCollection_AsciiString_TCollection_AsciiString as Meta
    from OCP.TCollection import TCollection_AsciiString

    _quiet()
    for s in shapes:
        BRepMesh_IncrementalMesh(s, tolerance, False, angular, True)
    try:
        w = RWGltf_CafWriter(TCollection_AsciiString(str(path)), True)
        w.SetMergeFaces(True)  # one primitive per part, not one per B-rep face: fewer draw calls
        cs = w.ChangeCoordinateSystemConverter()
        cs.SetInputLengthUnit(0.001)
        cs.SetInputCoordinateSystem(RWMesh_CoordinateSystem.RWMesh_CoordinateSystem_Zup)
        cs.SetOutputLengthUnit(1.0)
        cs.SetOutputCoordinateSystem(RWMesh_CoordinateSystem.RWMesh_CoordinateSystem_glTF)
        if not w.Perform(doc, Meta(), Message_ProgressRange()):
            raise RuntimeError(f"glTF writer failed: {path}")
    finally:
        for s in shapes:
            BRepTools.Clean_s(s)  # the shapes are shared with the cache: leave no mesh on them
    share_meshes(path)


def share_meshes(path: Path) -> int:
    """Point every node of a GLB whose mesh repeats another's primitives at that one mesh. The
    kernel's writer shares vertex data between instances but writes one mesh record per instance;
    a 400-joint arm then carries 400 records. Returns how many records were dropped."""
    import json
    b = Path(path).read_bytes()
    if len(b) < 20 or b[:4] != b"glTF":
        return 0
    n, kind = struct.unpack("<II", b[12:20])
    if kind != 0x4E4F534A:  # JSON
        return 0
    g = json.loads(b[20:20 + n])
    meshes = g.get("meshes") or []
    first: dict = {}
    keep: list = []
    remap: dict = {}
    for i, m in enumerate(meshes):
        k = json.dumps(m.get("primitives"), sort_keys=True)
        if k not in first:
            first[k] = len(keep)
            keep.append(m)
        remap[i] = first[k]
    if len(keep) == len(meshes):
        return 0
    g["meshes"] = keep
    for node in g.get("nodes", []):
        if "mesh" in node:
            node["mesh"] = remap[node["mesh"]]
    js = json.dumps(g, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)  # chunks are 4-byte aligned; JSON pads with spaces
    body = struct.pack("<II", len(js), kind) + js + b[20 + n:]
    Path(path).write_bytes(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body)
    return len(meshes) - len(keep)


def triangles(shape: Any, tolerance: float, angular: float):
    """(vertices float32 [n, 3], faces uint32 [m, 3]) of a shape in its own frame, welded.

    The kernel meshes each face on its own; vertices on a shared edge are merged here so the mesh
    is closed (every edge has two triangles), which slicers need, and degenerate triangles dropped.
    """
    import numpy as np
    verts, tris = shape.tessellate(tolerance, angular)
    v = np.array([(p.X, p.Y, p.Z) for p in verts], dtype=np.float32).reshape(-1, 3)
    f = np.array(tris, dtype=np.int64).reshape(-1, 3)
    v, inv = np.unique(v, axis=0, return_inverse=True)
    f = inv.reshape(-1)[f]
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
    return v, f.astype(np.uint32)


def stl(v: Any, f: Any, path: Path, name: str) -> None:
    """Binary STL. The format has no unit field, so the 80-byte header states it: `units=mm`."""
    import numpy as np
    tri = v[f]  # [m, 3, 3]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.divide(n, ln, out=np.zeros_like(n), where=ln > 0)
    rec = np.zeros(len(f), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = n, tri
    head = f"binary STL units=mm part={name}".encode("ascii", "replace")[:80].ljust(80, b" ")
    with open(path, "wb") as fh:
        fh.write(head + struct.pack("<I", len(f)))
        fh.write(rec.tobytes())


def threemf(v: Any, f: Any, path: Path, name: str, color: tuple | None = None, pn: str = "") -> None:
    """3MF core spec 1.3, unit millimeter, one object with its name, part number and colour."""
    import zipfile
    from xml.sax.saxutils import quoteattr
    vx = "".join(f'<vertex x="{x:.6g}" y="{y:.6g}" z="{z:.6g}"/>' for x, y, z in v.tolist())
    tx = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in f.tolist())
    res, pid = "", ""
    if color:
        hexc = "#" + "".join(f"{round(c * 255):02X}" for c in color) + "FF"
        res = f'<basematerials id="2"><base name={quoteattr(name)} displaycolor="{hexc}"/></basematerials>'
        pid = ' pid="2" pindex="0"'
    pnattr = f" partnumber={quoteattr(pn)}" if pn else ""
    model = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
        f'<metadata name="Application">Any Shape</metadata><resources>{res}'
        f'<object id="1" type="model" name={quoteattr(name)}{pnattr}{pid}>'
        f'<mesh><vertices>{vx}</vertices><triangles>{tx}</triangles></mesh></object></resources>'
        '<build><item objectid="1"/></build></model>')
    types = ('<?xml version="1.0" encoding="UTF-8"?>\n'
             '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
             '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", model)


def brep(shape: Any, path: Path) -> None:
    """OCCT's native text BREP: exact geometry, millimetres by convention (the format has no unit)."""
    from build123d import export_brep
    if not export_brep(shape, str(path)):
        raise RuntimeError(f"BREP writer failed: {path}")
