"""Export: every file is read back and compared with the design it came from."""
from __future__ import annotations

import hashlib
import json
import struct
import zipfile

import pytest

from anyshape.model import IDENTITY, Design, Node, StaticProvider


def T(x=0.0, y=0.0, z=0.0):
    m = list(IDENTITY)
    m[3], m[7], m[11] = x, y, z
    return m


def mul(a, b):
    return [sum(a[r * 4 + k] * b[k * 4 + c] for k in range(4)) for r in range(4) for c in range(4)]


@pytest.fixture(scope="module")
def shapes():
    from build123d import Box, Cylinder, Pos, Sphere, fillet, Axis
    plate = Box(100, 60, 5) - Pos(20, 0, 0) * Cylinder(6, 10)
    link = Box(10, 10, 40)
    link = fillet(link.edges().filter_by(Axis.Z), 2)  # still a prism along Z: a plate on its end
    knob = Sphere(8)
    return {"plate": plate, "link": link, "knob": knob}


def tree(shapes, n_links=2):
    """bot/ plate, arm/ link1..N (one shared part), knob (bought, red)."""
    root = Node("", "bot", "assembly")
    plate = Node("plate", "plate", "made", definition="design:plate", shape_key="plate", material="6061-T6",
                 meta={"color": "#768390"}, local=T(0, 0, 2.5))
    arm = Node("arm", "arm", "assembly", local=T(0, 0, 5))
    for i in range(n_links):
        arm.children.append(Node(f"arm/link{i + 1}", f"link{i + 1}", "made", definition="design:link",
                                 shape_key="link", meta={"color": "#539bf5"}, local=T(-30 + 20 * i, 0, 20)))
    knob = Node("knob", "knob", "bought", definition="catalog:knob", shape_key="knob",
                meta={"color": (200, 60, 60), "pn": "KN-8"}, local=T(40, 20, 13))
    cart = Node("cart", "cart", "reference", shape_key="knob", local=T(500, 0, 0))
    root.children += [plate, arm, knob, cart]
    for parent in root.walk():
        for c in parent.children:
            c.world = mul(parent.world, c.local)
    return Design(None, root, StaticProvider(shapes), rev="r1")


@pytest.fixture(scope="module")
def design(shapes):
    return tree(shapes)


@pytest.fixture(scope="module")
def files(design, tmp_path_factory):
    from anyshape.export import export
    out = tmp_path_factory.mktemp("x") / "out"
    rows = export(design, "", ("all",), out)
    rows += export(design, "knob", ("stl", "3mf"), out)  # bought: printed only when asked by path
    return out, rows


def rows_of(rows, fmt):
    return [r for r in rows if r["format"] == fmt and "file" in r]


def test_no_errors_and_names(files):
    out, rows = files
    assert not [r for r in rows if "error" in r], rows
    names = {r["file"] for r in rows if "file" in r}
    assert "out/step/bot.step" in names and "out/step/bot-arm-link1.step" in names
    assert "out/stl/bot-plate.stl" in names and "out/gltf/bot.glb" in names
    assert not any("cart" in n for n in names), "reference objects are not exported"


def test_assembly_step_keeps_names_colours_hierarchy_and_places(files, design):
    from anyshape.export import read
    out, _ = files
    leaves = {lf.path: lf for lf in read.step(out / "step/bot.step")}
    assert set(leaves) == {"bot/plate", "bot/arm/link1", "bot/arm/link2", "bot/knob"}
    assert leaves["bot/arm/link1"].part == leaves["bot/arm/link2"].part != leaves["bot/plate"].part
    for p, rgb in (("bot/plate", (0x76 / 255, 0x83 / 255, 0x90 / 255)), ("bot/knob", (200 / 255, 60 / 255, 60 / 255)),
                   ("bot/arm/link2", (0x53 / 255, 0x9b / 255, 0xf5 / 255))):
        assert leaves[p].color == pytest.approx(rgb, abs=2e-3), p
    for p, lf in leaves.items():
        want = design.shape(p.split("/", 1)[1])
        assert lf.shape.volume == pytest.approx(want.volume, rel=1e-6)
        w = design.node(p.split("/", 1)[1]).world
        c = lf.shape.bounding_box().center()
        c0 = want.bounding_box().center()
        assert (c.X, c.Y, c.Z) == pytest.approx((c0.X + w[3], c0.Y + w[7], c0.Z + w[11]), abs=1e-4), p


def test_step_carries_material_density_and_header(files):
    from anyshape.export import read
    out, _ = files
    leaves = {lf.path: lf for lf in read.step(out / "step/bot.step")}
    assert leaves["bot/plate"].density_g_mm3 == pytest.approx(0.0027)  # 6061-T6: 2.7 g/cm3 in the library
    assert leaves["bot/knob"].density_g_mm3 == 0.0  # no material given
    text = (out / "step/bot-plate.step").read_text()
    assert "PROPERTY_DEFINITION('material property','material name'" in text
    assert "DESCRIPTIVE_REPRESENTATION_ITEM('6061-T6'" in text and "POSITIVE_RATIO_MEASURE(2.7)" in text
    head = text[:text.index("ENDSEC;")]
    assert "material 6061-T6" in head and "FILE_NAME('plate'" in head and "CASCADE" not in head
    assert "tolerance ISO 2768-1 m" in head  # the general tolerance of design.md 8, as the part gives none


def test_shared_part_is_one_body(files):
    out, rows = files
    text = (out / "step/bot.step").read_text()
    assert text.count("MANIFOLD_SOLID_BREP") == 3  # plate, link, knob: two links share one body
    link = [r for r in rows_of(rows, "step") if r["path"] == "arm/link1"][0]
    assert link["paths"] == ["arm/link1", "arm/link2"]
    assert "FILE_NAME('KN-8'" in (out / "step/bot-knob.step").read_text()


def test_part_step_and_brep_and_iges_round_trip(files, design):
    from build123d import import_brep, import_step
    out, _ = files
    for name, key in (("plate", "plate"), ("arm-link1", "link"), ("knob", "knob")):
        v = design.provider.shape(key).volume
        assert import_step(out / f"step/bot-{name}.step").volume == pytest.approx(v, rel=1e-6)
        assert import_brep(out / f"brep/bot-{name}.brep").volume == pytest.approx(v, rel=1e-9)
    from OCP.IGESControl import IGESControl_Reader
    from build123d import Shape
    r = IGESControl_Reader()
    head = (out / "iges/bot-plate.igs").read_text()[:800]
    assert ",2HMM," in head and __import__("getpass").getuser() not in head  # mm; no login name
    assert r.ReadFile(str(out / "iges/bot-plate.igs")) == 1
    r.TransferRoots()
    assert Shape.cast(r.OneShape()).volume == pytest.approx(design.provider.shape("plate").volume, rel=1e-4)


def _stl(path):
    import numpy as np
    b = path.read_bytes()
    n = struct.unpack("<I", b[80:84])[0]
    rec = np.frombuffer(b[84:], dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    assert len(b) == 84 + 50 * n and len(rec) == n
    return b[:80], rec["v"].astype(float)


def _volume(tri):
    import numpy as np
    return float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6)


def test_stl_binary_with_units_and_volume(files, design):
    out, _ = files
    head, tri = _stl(out / "stl/bot-plate.stl")
    assert b"units=mm" in head and not head.startswith(b"solid")
    assert _volume(tri) == pytest.approx(design.provider.shape("plate").volume, rel=2e-3)


def test_3mf_units_colour_and_volume(files, design):
    import xml.etree.ElementTree as ET
    from collections import Counter
    import numpy as np
    out, _ = files
    with zipfile.ZipFile(out / "3mf/bot-knob.3mf") as z:
        assert {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"} <= set(z.namelist())
        model = z.read("3D/3dmodel.model").decode()
    assert 'unit="millimeter"' in model and 'displaycolor="#C83C3CFF"' in model and 'partnumber="KN-8"' in model
    ns = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
    root = ET.fromstring(model)
    v = np.array([[float(e.get(k)) for k in "xyz"] for e in root.iterfind(".//m:vertex", ns)])
    f = np.array([[int(e.get(k)) for k in ("v1", "v2", "v3")] for e in root.iterfind(".//m:triangle", ns)])
    edges = Counter(tuple(sorted(e)) for t in f for e in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])))
    assert set(edges.values()) == {2}  # closed: every edge has two triangles
    assert _volume(v[f]) == pytest.approx(design.provider.shape("knob").volume, rel=5e-3)


def _glb_json(path):
    b = path.read_bytes()
    assert b[:4] == b"glTF" and struct.unpack("<I", b[8:12])[0] == len(b)
    n, kind = struct.unpack("<II", b[12:20])
    assert kind == 0x4E4F534A  # JSON
    return json.loads(b[20:20 + n])


def test_glb_metres_y_up_and_shared_mesh(files):
    import trimesh
    out, _ = files
    scene = trimesh.load(out / "gltf/bot.glb")
    lo, hi = scene.bounds
    # design: x -50..50 (plate), z 0..45 (links top at 5+20+20); glTF: metres, +Y up
    assert lo[0] == pytest.approx(-0.05, abs=1e-4) and hi[0] == pytest.approx(0.05, abs=1e-4)
    assert lo[1] == pytest.approx(0.0, abs=1e-4) and hi[1] == pytest.approx(0.045, abs=1e-4)
    g = _glb_json(out / "gltf/bot.glb")
    # colours: sRGB in the design, linear in glTF (its specification): #768390 -> 0.181, 0.227, 0.279
    plate = next(m for m in g["meshes"] if m["name"] == "plate")["primitives"][0]["material"]
    rgb = g["materials"][plate]["pbrMetallicRoughness"]["baseColorFactor"][:3]
    assert rgb == pytest.approx([((c / 255 + 0.055) / 1.055) ** 2.4 for c in (0x76, 0x83, 0x90)], abs=2e-3)
    # plate, link, knob: the two links point at one copy of the vertex data
    assert len({p["attributes"]["POSITION"] for m in g["meshes"] for p in m["primitives"]}) == 3
    assert {nd.get("name") for nd in g["nodes"]} >= {"plate", "link1", "link2", "knob", "arm"}


def test_dxf_plate_outline(files):
    import ezdxf
    from ezdxf import bbox
    out, rows = files
    dx = {r["path"]: r for r in rows if r["format"] == "dxf"}
    assert dx["plate"]["thickness_mm"] == pytest.approx(5.0)
    assert dx["arm/link1"]["skipped"] == "not a plate or a bent sheet"  # a bar: 40 thick, 10 wide
    assert "knob" not in dx  # bought: an assembly export does not offer it for cutting, nor say so
    doc = ezdxf.readfile(out / "dxf/bot-plate.dxf")
    assert doc.header["$INSUNITS"] == 4  # millimetres
    msp = doc.modelspace()
    layers = {e.dxf.layer for e in msp}
    assert layers == {"OUTLINE", "HOLES"}
    ext = bbox.extents(e for e in msp if e.dxf.layer == "OUTLINE")
    assert sorted([ext.size.x, ext.size.y]) == pytest.approx([60, 100], abs=1e-6)
    assert (ext.extmin.x, ext.extmin.y) == pytest.approx((0, 0), abs=1e-6)
    hole = bbox.extents(e for e in msp if e.dxf.layer == "HOLES")
    assert hole.size.x == pytest.approx(12, abs=1e-6)


def test_not_a_plate_is_skipped(shapes, tmp_path):
    from build123d import Box, Pos
    from anyshape.export import export
    from build123d import Cylinder
    step = Box(40, 40, 10) + Pos(0, 0, 10) * Box(20, 20, 10)
    bolt = Cylinder(6, 150)
    rows = export(Design.of({"stepped": step, "ball": shapes["knob"], "bolt": bolt, "disc": Cylinder(20, 3)}),
                  "", ("dxf",), tmp_path / "out")
    no = "not a plate or a bent sheet"
    assert {r["path"]: r.get("skipped") for r in rows} == {"stepped": no, "ball": no, "bolt": no, "disc": None}


def test_dxf_of_a_chosen_face(shapes, tmp_path):
    import ezdxf
    from ezdxf import bbox
    from build123d import Axis, Box, Pos
    from anyshape.export import export
    step = Box(40, 40, 10) + Pos(0, 0, 10) * Box(20, 30, 10)
    top = step.faces().sort_by(Axis.Z)[-1]
    index = step.faces().index(top) if hasattr(step.faces(), "index") else list(step.faces()).index(top)
    rows = export(Design.of({"stepped": step}), "stepped", ("dxf",), tmp_path / "out", face=index)
    assert rows[0]["face"] == index and rows[0]["file"].endswith(f"stepped-face{index}.dxf")
    ext = bbox.extents(ezdxf.readfile(tmp_path / rows[0]["file"]).modelspace())
    assert sorted([ext.size.x, ext.size.y]) == pytest.approx([20, 30], abs=1e-6)
    curved = [i for i, f in enumerate(shapes["knob"].faces())][0]
    with pytest.raises(ValueError, match="not planar"):
        export(Design.of({"ball": shapes["knob"]}), "ball", ("dxf",), tmp_path / "o2", face=curved)


def test_manifest_lists_every_file_with_hash(files):
    out, rows = files
    m = json.loads((out / "manifest.json").read_text())
    assert m["rev"] == "r1" and m["units"] == "mm"
    written = {r["file"].removeprefix("out/") for r in rows if "file" in r}
    assert set(m["files"]) == written
    for name, e in m["files"].items():
        b = (out / name).read_bytes()
        assert e["bytes"] == len(b) and e["sha256"] == hashlib.sha256(b).hexdigest() and e["rev"] == "r1"
        assert e["units"] == ("m" if name.endswith(".glb") else "mm")


def test_400_instances_stay_small_and_fast(shapes, tmp_path):
    import time
    from anyshape.export import export
    small = export(tree(shapes, 2), "", ("step",), tmp_path / "a")
    t = time.perf_counter()
    big = export(tree(shapes, 400), "", ("step",), tmp_path / "b")
    dt = time.perf_counter() - t
    size = {r["path"]: r["bytes"] for r in small if r.get("assembly")}[""]
    size_big = {r["path"]: r["bytes"] for r in big if r.get("assembly")}[""]
    assert size_big < size + 400 * 1500, (size, size_big)  # a placement costs bytes, not a body
    assert len([r for r in big if r["format"] == "step"]) == 4  # the assembly and 3 distinct parts
    assert dt < 20, dt


def test_400_instances_share_three_meshes_in_glb(shapes, tmp_path):
    import trimesh
    from anyshape.export import export
    export(tree(shapes, 400), "", ("gltf",), tmp_path / "out")
    g = _glb_json(tmp_path / "out/gltf/bot.glb")
    assert len(g["meshes"]) == 3 and len([nd for nd in g["nodes"] if "mesh" in nd]) == 402
    scene = trimesh.load(tmp_path / "out/gltf/bot.glb")
    assert len(scene.graph.nodes_geometry) == 402  # every instance still placed and drawn
    lo, hi = scene.bounds
    assert hi[0] == pytest.approx((-30 + 20 * 399 + 5) / 1000, abs=1e-4)  # the last link, in metres


def test_unknown_format():
    from anyshape.export import formats_of
    assert formats_of(["--STP", "glb", "all"])[:2] == ["step", "gltf"]
    with pytest.raises(ValueError, match="unknown format"):
        formats_of(["obj"])


def test_flattened_names_do_not_collide(shapes, tmp_path):
    from anyshape.export import export
    root = Node("", "d", "assembly")
    a = Node("a", "a", "assembly")
    a.children.append(Node("a/b", "b", "made", shape_key="knob"))
    root.children += [a, Node("a-b", "a-b", "made", shape_key="link")]
    rows = export(Design(None, root, StaticProvider(shapes)), "", ("brep",), tmp_path / "out")
    assert sorted(r["file"] for r in rows) == ["out/brep/d-a-b.brep", "out/brep/d-a-b~2.brep"]


def test_a_part_that_fails_is_left_out_and_named(shapes, tmp_path):
    from anyshape.export import export, read

    class Broken(StaticProvider):
        def shape(self, key):
            if key == "knob":
                raise RuntimeError("boolean failed")
            return super().shape(key)

    d = tree(shapes)
    d.provider = Broken(shapes)
    rows = export(d, "", ("step",), tmp_path / "out")
    errors = [r for r in rows if "error" in r]
    assert {r["path"] for r in errors} == {"knob"} and "boolean failed" in errors[0]["error"]
    assert {lf.path for lf in read.step(tmp_path / "out/step/bot.step")} == {
        "bot/plate", "bot/arm/link1", "bot/arm/link2"}
    m = json.loads((tmp_path / "out/manifest.json").read_text())
    assert m["files"]["step/bot.step"]["key"] is None  # an incomplete file is never taken as current


def test_bent_sheet_flat_pattern(tmp_path):
    """The flange of docs/research/sheet_metal.md: T = R = 2, 40 x 30 with a 25 flange, one hole.

    Blank length by hand: 30 + 25 + BA, BA = pi/2 (R + K T): 59.712 at K = 0.5, 59.524 at 0.44.
    """
    import math
    import ezdxf
    from ezdxf import bbox
    from build123d import (Axis, BuildPart, BuildSheet, BuildSketch, Circle, Locations, Mode, Rectangle,
                           flange, thicken)
    from anyshape.export import export
    with BuildPart() as p:
        with BuildSheet(thickness=2.0, bend_radius=2.0, k_factor=0.5) as s:
            with BuildSketch():
                Rectangle(40, 30)
            flange(s.edges().sort_by(Axis.Y)[-1], length=25)
            with Locations((0, -5)):
                Circle(1.6, mode=Mode.SUBTRACT)
        thicken()
    for meta, k, kind in (({}, 0.44, "estimate"), ({"k_factor": 0.5}, 0.5, "design")):
        out = tmp_path / kind
        rows = export(Design.of({"bracket": (p.part, {"meta": meta})}), "", ("dxf",), out)
        r = rows[0]
        assert (r["bends"], r["thickness_mm"], r["k_factor"], r["k_kind"]) == (1, 2.0, k, kind)
        msp = ezdxf.readfile(out.parent / r["file"]).modelspace()
        ext = bbox.extents(e for e in msp if e.dxf.layer == "OUTLINE")
        assert sorted([ext.size.x, ext.size.y]) == pytest.approx([40, 55 + math.pi / 2 * (2 + k * 2)], abs=1e-3)
        assert {e.dxf.layer for e in msp} == {"OUTLINE", "HOLES", "BEND_UP"} or \
            {e.dxf.layer for e in msp} == {"OUTLINE", "HOLES", "BEND_DOWN"}


def test_flat_area_times_thickness_is_the_l_bracket_volume():
    """An L bracket, 50 x 30 base and a 20 flange, T = 1.5, R = 2: the blank developed at K = 0.5 (the
    mid-surface) times T gives back the solid's volume within 2%."""
    from build123d import Axis, BuildPart, BuildSheet, BuildSketch, Rectangle, flange, thicken
    from anyshape.export import dxf
    with BuildPart() as p:
        with BuildSheet(thickness=1.5, bend_radius=2.0, k_factor=0.5) as s:
            with BuildSketch():
                Rectangle(50, 30)
            flange(s.edges().sort_by(Axis.Y)[-1], length=20)
        thicken()
    r = dxf.sheet(p.part, 0.5)
    assert r is not None and len(r["bends"]) == 1 and r["t"] == pytest.approx(1.5)
    assert r["blank"].area * r["t"] == pytest.approx(p.part.volume, rel=0.02)


def test_k_factor_of_a_hand_built_sheet():
    from anyshape.export import k_factor
    from anyshape.project import Project
    proj = Project("/nonexistent", {"shapes": {"lid": {"ops": [{"id": "a1", "op": "sheet", "t": 2, "r": 2, "k": 0.38}]}}})
    d = Design(proj, Node("", "d", "assembly"))
    assert k_factor(d, Node("lid", "lid", "made", definition="shape:lid")) == 0.38
    assert k_factor(d, Node("x", "x", "made", definition="shape:other")) is None
    assert k_factor(d, Node("y", "y", "made", meta={"k_factor": 0.4})) == 0.4


def test_reference_objects_on_request(design, tmp_path):
    from anyshape.export import export, read
    rows = export(design, "", ("step",), tmp_path / "out", kinds=("made", "bought", "reference"))
    assert "bot/cart" in {lf.path for lf in read.step(tmp_path / "out/step/bot.step")}
    assert any(r["path"] == "knob" and r.get("paths") == ["knob", "cart"] for r in rows)  # one shape, two uses


SLICER = "/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer"


@pytest.mark.skipif(not __import__("os").path.exists(SLICER), reason="no slicer on this machine")
def test_a_slicer_reads_stl_and_3mf_as_manifold(files, design):
    """Outside proof: the slicer itself says the meshes are closed and gives their volume."""
    import subprocess
    out, _ = files
    for f in ("stl/bot-plate.stl", "3mf/bot-plate.3mf", "3mf/bot-knob.3mf"):
        info = subprocess.run([SLICER, "--info", str(out / f)], capture_output=True, text=True, timeout=120).stdout
        kv = dict(ln.split(" = ", 1) for ln in info.splitlines() if " = " in ln)
        assert kv["manifold"].strip() == "yes", (f, info)
        key = "knob" if "knob" in f else "plate"
        assert float(kv["volume"]) == pytest.approx(design.provider.shape(key).volume, rel=5e-3), f


def test_no_file_carries_the_login_name(files):
    import getpass
    out, _ = files
    me = getpass.getuser().encode()
    assert [p.name for p in out.rglob("*") if p.is_file() and me in p.read_bytes()] == []


def test_a_subassembly_is_written_in_its_own_frame(design, tmp_path):
    from anyshape.export import export, read
    rows = export(design, "arm", ("step",), tmp_path / "out")
    assert [r["file"] for r in rows] == ["out/step/bot-arm.step", "out/step/bot-arm-link1.step"]
    leaves = {lf.path: lf for lf in read.step(tmp_path / "out/step/bot-arm.step")}
    assert set(leaves) == {"bot-arm/link1", "bot-arm/link2"}
    c = leaves["bot-arm/link2"].shape.bounding_box().center()
    assert (c.X, c.Y, c.Z) == pytest.approx((-10, 0, 20), abs=1e-6)  # link2 at (-30 + 20, 0, 20) in arm


def test_rotated_placement_is_not_transposed(tmp_path):
    """rot_z(90) maps +X to +Y: a bar along +X from the origin ends up along +Y (row-major frames)."""
    from build123d import Align, Box
    from anyshape.core import frames as F
    from anyshape.export import export, read
    bar = Box(100, 10, 10, align=(Align.MIN, Align.MIN, Align.MIN))
    root = Node("", "r", "assembly")
    root.children.append(Node("bar", "bar", "made", shape_key="bar", local=F.mul(F.translate(50, 0, 0), F.rot_z(90))))
    export(Design(None, root, StaticProvider({"bar": bar})), "", ("step", "gltf"), tmp_path / "out")
    bb = read.step(tmp_path / "out/step/r.step")[0].shape.bounding_box()
    assert (bb.min.X, bb.max.X, bb.min.Y, bb.max.Y) == pytest.approx((40, 50, 0, 100), abs=1e-6)
    import trimesh
    lo, hi = trimesh.load(tmp_path / "out/gltf/r.glb").bounds  # metres, +Y up: design +Y is glTF -Z
    assert (lo[0], hi[0], lo[2], hi[2]) == pytest.approx((0.04, 0.05, -0.1, 0.0), abs=1e-6)


def test_printed_parts_are_not_offered_for_cutting(shapes, tmp_path):
    from anyshape.export import export
    disc = shapes["plate"]
    d = Design.of({"printed": (disc, {"process": "fdm"}), "cut": (disc, {"process": "laser_cut"})})
    assert [r["path"] for r in export(d, "", ("dxf",), tmp_path / "a")] == ["cut"]
    only = Design.of({"printed": (disc, {"process": "fdm"})})
    assert export(only, "", ("dxf",), tmp_path / "c") == [{"path": "", "format": "dxf", "skipped": "every made part is printed"}]
    assert export(d, "printed", ("dxf",), tmp_path / "b")[0]["thickness_mm"] == 5.0  # asked by path: written


def test_an_assembly_prints_and_cuts_only_made_parts(design, tmp_path):
    from anyshape.export import export
    rows = export(design, "", ("stl", "3mf", "dxf", "step"), tmp_path / "out")
    assert {r["path"] for r in rows if r["format"] in ("stl", "3mf")} == {"plate", "arm/link1"}
    assert "knob" in {r["path"] for r in rows if r["format"] == "step"}  # bought: in the STEP, for the fit
    assert export(design, "knob", ("dxf",), tmp_path / "o2") == [{"path": "knob", "format": "dxf", "skipped": "bought"}]
    bought = Design.of({"knob": (design.provider.shape("knob"), {"kind": "bought"})})
    assert [(r["format"], r.get("skipped")) for r in export(bought, "", ("stl", "dxf"), tmp_path / "o3")] == [
        ("stl", "no made parts"), ("dxf", "no made parts")]


def test_a_plate_with_countersinks_and_a_pocket_is_cut_at_its_through_holes(tmp_path):
    """The laser cuts the outline and the narrowest of each stepped hole; what opens on a face but
    does not go through (a countersink, a counterbore, a pocket) is drawn on SECONDARY, never cut."""
    import ezdxf
    from ezdxf import bbox
    from build123d import Align, Box, Cone, Cylinder, Pos
    from anyshape.export import export
    mn = (Align.CENTER, Align.CENTER, Align.MIN)
    p = Box(80, 50, 6, align=mn)
    p -= Pos(-25, 0, 0) * Cylinder(2.25, 20)  # M4 clearance, 90 degree countersink to 9 at the top
    p -= Pos(-25, 0, 6 - 2.25) * Cone(2.25, 4.5, 2.25, align=mn)
    p -= Pos(0, 0, 0) * Cylinder(2.75, 20)  # M5 clearance, counterbore 10 x 3 deep from the top
    p -= Pos(0, 0, 3) * Cylinder(5, 3, align=mn)
    p -= Pos(25, 0, 4) * Box(20, 10, 2, align=mn)  # a pocket 2 deep
    p -= Pos(25, 15, 0) * Cylinder(1.5, 20)  # M3 clearance, counterbored 6 x 2 deep from the bottom
    p -= Pos(25, 15, 0) * Cylinder(3, 2, align=mn)
    boss = Box(80, 50, 6, align=mn) + Pos(0, 0, 6) * Cylinder(5, 4, align=mn)
    d = Design.of({"cs": (p, {"process": "laser_cut"}), "boss": (boss, {"process": "laser_cut"})})
    rows = {r["path"]: r for r in export(d, "", ("dxf",), tmp_path / "out")}
    assert rows["boss"]["skipped"] == "not a plate or a bent sheet"
    assert (rows["cs"]["thickness_mm"], rows["cs"]["secondary"]) == (6.0, 4)
    msp = ezdxf.readfile(tmp_path / rows["cs"]["file"]).modelspace()
    out = bbox.extents(e for e in msp if e.dxf.layer == "OUTLINE")
    assert (out.size.x, out.size.y, out.extmin.x, out.extmin.y) == pytest.approx((80, 50, 0, 0), abs=1e-6)
    circles = {layer: sorted(round(2 * e.dxf.radius, 4) for e in msp if e.dxf.layer == layer
                             and e.dxftype() == "CIRCLE") for layer in ("HOLES", "SECONDARY", "SECONDARY_BACK")}
    assert circles == {"HOLES": [3.0, 4.5, 5.5], "SECONDARY": [9.0, 10.0], "SECONDARY_BACK": [6.0]}, circles
    pocket = bbox.extents(e for e in msp if e.dxf.layer == "SECONDARY" and e.dxftype() != "CIRCLE")
    assert (pocket.size.x, pocket.size.y) == pytest.approx((20, 10), abs=1e-6)


def test_general_tolerance_table_and_class():
    from anyshape.export import pmi
    assert [pmi.general(x) for x in (0.5, 3, 6, 6.01, 30, 120, 400, 1000, 2000, 4000)] == [
        0.1, 0.1, 0.1, 0.2, 0.2, 0.3, 0.5, 0.8, 1.2, 2.0]
    assert (pmi.general(25, "f"), pmi.general(25, "c"), pmi.general(2, "v"), pmi.general(0.4)) == (0.1, 0.5, None, None)
    assert [pmi.tolerance_class(t) for t in ("ISO 2768-1 f", "ISO 2768-cK", "iso 2768-v", "ISO 2768-1", None)] == [
        "f", "c", "v", "m", "m"]


def test_holes_are_full_inner_cylinders():
    from build123d import Align, Box, Cylinder, Pos, fillet, Axis
    from anyshape.export import pmi
    mn = (Align.CENTER, Align.CENTER, Align.MIN)
    p = Box(60, 40, 8, align=mn) - Pos(-15, 0, 0) * Cylinder(3, 20) - Pos(15, 0, 0) * Cylinder(4.25, 20)
    p += Pos(0, 12, 8) * Cylinder(5, 6, align=mn)  # a boss: outside, not a hole
    notch = Box(60, 40, 8, align=mn) - Pos(30, 20, 0) * Box(20, 20, 20)
    notch = fillet(notch.edges().filter_by(Axis.Z).sort_by(Axis.X)[-3:-2], 3)  # a concave round, a quarter
    assert sorted(round(d, 4) for _, d in pmi.holes(p)) == [6.0, 8.5]
    assert pmi.holes(notch) == []


def test_ap242_step_carries_each_hole_with_its_tolerance(tmp_path):
    """Read back from the file: a 6 mm hole at ISO 2768-1 m is 6 +-0.1, an 8.5 mm hole at f is 8.5 +-0.1."""
    from types import SimpleNamespace
    from build123d import Align, Box, Cylinder, Pos
    from anyshape.export import export, read
    mn = (Align.CENTER, Align.CENTER, Align.MIN)
    a = Box(60, 40, 8, align=mn) - Pos(-15, 0, 0) * Cylinder(3, 20)
    b = Box(60, 40, 8, align=mn) - Pos(15, 0, 0) * Cylinder(4.25, 20)
    d = Design.of({"a": a, "b": (b, {"meta": {"tolerance": "ISO 2768-1 f"}})})
    d.project = SimpleNamespace(name="p", out=tmp_path / "out", dir=tmp_path,
                                setting=lambda k, v=None: "ap242" if k == "export.step_schema" else v)
    rows = {(r["path"], r["format"]): r for r in export(d, "", ("step",), tmp_path / "out")}
    assert rows[("", "step")]["sizes"] == 2 and rows[("a", "step")]["sizes"] == 1
    got = sorted((s["type"], round(s["value"], 4), s["upper"], s["lower"]) for s in read.sizes(tmp_path / "out/step/p.step"))
    assert got == [("diameter", 6.0, 0.1, -0.1), ("diameter", 8.5, 0.1, -0.1)], got
    text = (tmp_path / "out/step/p-b.step").read_text()
    assert "DIMENSIONAL_SIZE" in text and "PLUS_MINUS_TOLERANCE" in text and "AP242" in text[:2000]
    import re
    lo, hi = re.search(r"TOLERANCE_VALUE\((#\d+),(#\d+)\)", text).groups()  # (lower bound, upper bound)
    bound = {k: float(re.search(rf"^{k} = MEASURE_WITH_UNIT\(([-\d.E]+),", text, re.M).group(1)) for k in (lo, hi)}
    assert (bound[lo], bound[hi]) == (-0.1, 0.1)
    plain = export(Design.of({"a": a}), "", ("step",), tmp_path / "o2")  # AP214: no sizes, none claimed
    assert "sizes" not in plain[0] and read.sizes(tmp_path / "o2/step/design.step") == []


def test_file_names_any_shop_and_shell_take(tmp_path):
    from build123d import Box
    from anyshape.export import export, file_name
    d = Design.of({'bracket ø8 "x" <y>: é?': Box(20, 10, 3)}, name="my design")
    assert file_name(d, 'bracket ø8 "x" <y>: é?') == "my_design-bracket_8_x_y_e"
    assert file_name(d, "") == "my_design"
    files = [r["file"] for r in export(d, "", ("step", "stl"), tmp_path / "out")]
    assert files == ["out/step/my_design.step", "out/step/my_design-bracket_8_x_y_e.step",
                     "out/stl/my_design-bracket_8_x_y_e.stl"]


def test_a_face_or_a_wire_is_not_printed_and_a_flat_face_is_cut(tmp_path):
    import ezdxf
    from ezdxf import bbox
    from build123d import Box, Edge, Face
    from anyshape.export import export
    d = Design.of({"gasket": Face.make_rect(20, 10), "wire": Edge.make_line((0, 0, 0), (10, 0, 0)), "box": Box(5, 5, 5)})
    rows = {(r["path"], r["format"]): r for r in export(d, "", ("stl", "3mf", "dxf", "step"), tmp_path / "out")}
    for p in ("gasket", "wire"):
        assert rows[(p, "stl")]["skipped"] == rows[(p, "3mf")]["skipped"] == "not a solid: nothing to print"
        assert "file" in rows[(p, "step")]
    assert rows[("wire", "dxf")]["skipped"] == "not a plate or a bent sheet"
    g = rows[("gasket", "dxf")]
    assert "thickness_mm" not in g or g["thickness_mm"] is None
    ext = bbox.extents(e for e in ezdxf.readfile(tmp_path / g["file"]).modelspace() if e.dxf.layer == "OUTLINE")
    assert sorted([ext.size.x, ext.size.y]) == pytest.approx([10, 20], abs=1e-6)
    from build123d import Pos, Rot
    down = Rot(180, 0, 0) * Face.make_rect(20, 10) - Pos(4, 2, 0) * Face.make_rect(2, 2)  # facing -Z, a notch off centre
    r = export(Design.of({"g": down}), "g", ("dxf",), tmp_path / "down")[0]
    hole = bbox.extents(e for e in ezdxf.readfile(tmp_path / r["file"]).modelspace() if e.dxf.layer == "HOLES")
    assert (hole.center.x, hole.center.y) == pytest.approx((10 + 4, 5 + 2), abs=1e-6)  # seen from above: not mirrored


def _rotation(axis, deg, t):
    """Row-major 4x4 of a rotation by `deg` about the unit `axis` (Rodrigues), then a move by `t`."""
    import math
    import numpy as np
    k = np.asarray(axis, float) / np.linalg.norm(axis)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    a = math.radians(deg)
    R = np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = R, t
    return m


def test_any_rotation_lands_where_the_frame_says_in_step_and_glb(tmp_path):
    """12 placements about random axes: each instance's centre of mass, read back from the STEP and
    from the GLB (metres, +Y up), is the frame applied to the part's own centre of mass."""
    import numpy as np
    import trimesh
    from build123d import Align, Box, CenterOf, Cylinder, Pos
    from anyshape.export import export, read
    rng = np.random.default_rng(7)
    part = Box(30, 10, 5, align=(Align.MIN, Align.MIN, Align.MIN)) - Pos(22, 5, 0) * Cylinder(3, 20)
    c = part.center(CenterOf.MASS)
    root = Node("", "r", "assembly")
    want = []
    for i in range(12):
        m = _rotation(rng.normal(size=3), rng.uniform(-180, 180), rng.uniform(-200, 200, 3))
        root.children.append(Node(f"p{i}", f"p{i}", "made", shape_key="p", local=list(m.reshape(-1))))
        want.append(m @ [c.X, c.Y, c.Z, 1])
    for n in root.children:
        n.world = n.local
    export(Design(None, root, StaticProvider({"p": part})), "", ("step", "gltf"), tmp_path / "out")
    want = np.array(want)[:, :3]
    got = {lf.path.rpartition("/")[2]: lf.shape.center(CenterOf.MASS) for lf in read.step(tmp_path / "out/step/r.step")}
    assert np.allclose([[got[f"p{i}"].X, got[f"p{i}"].Y, got[f"p{i}"].Z] for i in range(12)], want, atol=1e-6)
    meshes = trimesh.load(tmp_path / "out/gltf/r.glb").dump()
    glb = np.array(sorted(tuple(np.round(m.center_mass * 1000, 1)) for m in meshes))
    gl = np.array(sorted(tuple(np.round([x, z, -y], 1)) for x, y, z in want))  # design to glTF axes
    assert np.allclose(glb, gl, atol=0.2)


def test_random_plates_cut_to_their_volume(tmp_path):
    """Seeded random plates with random holes, some countersunk: outline area minus the cut circles
    is volume / thickness, each hole sits where the design put it, and countersinks are SECONDARY."""
    import math
    import numpy as np
    import ezdxf
    from ezdxf import bbox
    from build123d import Align, Box, Cone, Cylinder, Pos
    from anyshape.export import export
    rng = np.random.default_rng(11)
    mn = (Align.MIN, Align.MIN, Align.MIN)
    for case in range(5):
        w, h, t = rng.uniform(40, 200), rng.uniform(30, 120), rng.uniform(2, 8)
        p, holes = Box(w, h, t, align=mn), []
        while len(holes) < 4:
            r = rng.uniform(1.5, 5)
            x, y = rng.uniform(r + 3, w - r - 3), rng.uniform(r + 3, h - r - 3)
            if all(math.hypot(x - a, y - b) > r + rr + 6 for a, b, rr, _ in holes):
                sink = bool(rng.integers(2)) and t >= r  # a 90 degree countersink to 2r at the top
                holes.append((x, y, r, sink))
                p -= Pos(x, y, 0) * Cylinder(r, 3 * t)
                if sink:
                    p -= Pos(x, y, t - r) * Cone(r, 2 * r, r, align=(Align.CENTER, Align.CENTER, Align.MIN))
        rows = export(Design.of({"p": (p, {"process": "waterjet"})}), "p", ("dxf",), tmp_path / f"o{case}")
        assert rows[0]["thickness_mm"] == pytest.approx(t, abs=1e-4), rows
        msp = ezdxf.readfile(tmp_path / rows[0]["file"]).modelspace()
        ext = bbox.extents(e for e in msp if e.dxf.layer == "OUTLINE")
        cut = [e for e in msp if e.dxf.layer == "HOLES"]
        assert all(e.dxftype() == "CIRCLE" for e in cut) and len(cut) == 4
        area = ext.size.x * ext.size.y - sum(math.pi * e.dxf.radius ** 2 for e in cut)
        assert area == pytest.approx(Box(w, h, t).volume / t - sum(math.pi * r * r for *_, r, _ in holes), rel=1e-6)
        # the top view, as in the model: never mirrored, whichever face is largest
        got = sorted((round(e.dxf.center.x, 4), round(e.dxf.center.y, 4), round(e.dxf.radius, 4)) for e in cut)
        assert np.allclose(got, sorted((x, y, r) for x, y, r, _ in holes), atol=1e-3), (case, got)
        sinks = sorted(round(e.dxf.radius, 4) for e in msp if e.dxf.layer == "SECONDARY")
        assert sinks == sorted(round(2 * r, 4) for *_, r, s in holes if s), (case, sinks)


def test_share_meshes_leaves_other_files_alone(tmp_path):
    from anyshape.export.writers import share_meshes
    for i, data in enumerate((b"", b"glTF", b"solid x\nendsolid x\n" * 3)):
        f = tmp_path / f"{i}.glb"
        f.write_bytes(data)
        assert share_meshes(f) == 0 and f.read_bytes() == data


def test_h_standards_a_bought_part_without_a_colour_gets_the_windows_bought_colour():
    """h_standards: the drone's STEP had 15 of 21 leaves uncoloured, every one a bought part."""
    from types import SimpleNamespace as N
    from anyshape.export.xde import color_of
    assert color_of(N(meta={}, kind="bought")) == pytest.approx((0xC6 / 255, 0x90 / 255, 0x26 / 255))
    assert color_of(N(meta={"color": "#768390"}, kind="bought")) == pytest.approx((0x76 / 255, 0x83 / 255, 0x90 / 255))
    assert color_of(N(meta={}, kind="made")) is None  # a made part keeps what the design gives it
