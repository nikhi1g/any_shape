"""Engineering drawings: projection, holes, layout, dimensions, writers, assembly sheet, command."""
import json
import math
import xml.etree.ElementTree as ET

import pytest

bd = pytest.importorskip("build123d")

from anyshape.context import Ctx, Host  # noqa: E402
from anyshape.draw import draw, sheet_for  # noqa: E402
from anyshape.draw.dl import text_collisions  # noqa: E402
from anyshape.draw.sheet import SCALES  # noqa: E402
from anyshape.draw.views import cylinders, project  # noqa: E402
from anyshape.model import Design  # noqa: E402


def plate_shape():
    """120 x 80 x 12 plate, R8 corners, 4 x Ø8 through, a Ø20 pocket 6 deep, a Ø18 boss 20 tall."""
    p = bd.Box(120, 80, 12)
    p = bd.fillet(p.edges().filter_by(bd.Axis.Z), 8)
    for x, y in ((-45, -25), (45, -25), (-45, 25), (45, 25)):
        p -= bd.Pos(x, y, 0) * bd.Cylinder(4, 12)
    p -= bd.Pos(0, 0, 3) * bd.Cylinder(10, 6)
    p += bd.Pos(30, 0, 16) * bd.Cylinder(9, 20)
    return p


@pytest.fixture(scope="module")
def design():
    meta = {"finish": "anodize clear", "holes": {"8": "M8 clearance"}}
    return Design.of({"plate": (plate_shape(), {"material": "AL6061", "meta": meta})}, name="demo")


@pytest.fixture(scope="module")
def sheet(design):
    return sheet_for(design, "plate")


def test_front_view_has_hidden_holes_and_world_extents(design):
    vis, hid = project(design.shape("plate"), "front")
    xs = [v for e in vis if e[0] == "line" for v in (e[1], e[3])]
    ys = [v for e in vis if e[0] == "line" for v in (e[2], e[4])]
    assert (min(xs), max(xs), min(ys), max(ys)) == pytest.approx((-60, 60, -6, 26), abs=1e-6)
    # the through holes run top to bottom behind the front face: vertical dashed lines 12 long
    holes = [e for e in hid if e[0] == "line" and abs(e[1] - e[3]) < 1e-6 and abs(abs(e[2] - e[4]) - 12) < 1e-6]
    assert {round(e[1], 3) for e in holes} >= {-49.0, -41.0, 41.0, 49.0}


def test_top_view_shows_holes_as_circles(design):
    vis, _ = project(design.shape("plate"), "top")
    circles = {(round(e[1], 3), round(e[2], 3), round(e[3], 3)) for e in vis if e[0] == "arc" and e[5] - e[4] >= 360}
    assert {(-45, -25, 4), (45, 25, 4), (0, 0, 10), (30, 0, 9)} <= circles


def test_round_features(design):
    feats = cylinders(design.shape("plate"))
    holes = sorted((round(2 * g["r"], 3), g["through"], round(g["t1"] - g["t0"], 3)) for g in feats if g["hole"])
    assert holes == [(8, True, 12)] * 4 + [(20, False, 6)]
    bosses = [g for g in feats if not g["hole"] and g["full"]]
    assert [round(2 * g["r"], 3) for g in bosses] == [18]
    fillets = [g for g in feats if not g["full"]]
    assert len(fillets) == 4 and all(round(g["r"], 3) == 8 for g in fillets)


def test_hole_table(sheet):
    rows = sheet.info["holes"]
    assert [r[0] for r in rows] == ["A1", "B1", "B2", "B3", "B4"]
    a1 = rows[0]
    assert a1[1:7] == ["TOP", "60", "40", "Ø20", "6", "1"]
    b = rows[1]
    assert b[1:8] == ["TOP", "15", "15", "Ø8", "THRU", "1", "M8 CLEARANCE"]
    assert {(r[2], r[3]) for r in rows[1:]} == {("15", "15"), ("15", "65"), ("105", "15"), ("105", "65")}
    # h_standards: every row complete, as a shop reads one row at the machine (B2 to B4 were blank)
    assert all(r[4:8] == ["Ø8", "THRU", "1", "M8 CLEARANCE"] for r in rows[1:])
    texts = {t[4] for t in sheet.texts()}
    assert {"A1", "B1", "B2", "B3", "B4"} <= texts  # tags are drawn beside the holes


def test_dimensions_and_callouts(sheet):
    texts = [t[4] for t in sheet.texts()]
    for v in ("120", "80", "32"):
        assert texts.count(v) >= 1
    assert "Ø18" in texts  # the boss
    assert "4X R8" in texts  # the corner radii, counted once
    assert texts.count("120") == 1  # each extent stated once


def test_scale_is_standard_and_drawing_inside_frame(sheet):
    assert sheet.info["scale"] in SCALES
    fr = sheet.info["frame"]
    for it in sheet.items:
        pts = []
        if it[0] == "line":
            pts = [it[2:4], it[4:6]]
        elif it[0] == "arc":
            pts = [(it[2] - it[4], it[3] - it[4]), (it[2] + it[4], it[3] + it[4])]
        elif it[0] == "poly":
            pts = it[2]
        if it[1] == "frame":
            continue
        for x, y in pts:
            assert fr[0] - 1e-6 <= x <= fr[2] + 1e-6 and fr[1] - 1e-6 <= y <= fr[3] + 1e-6, it


def test_no_overlapping_text(sheet):
    assert text_collisions(sheet) == []


def test_title_block(sheet):
    texts = {t[4] for t in sheet.texts()}
    for label in ("TITLE", "NUMBER", "MATERIAL", "FINISH", "MASS", "SCALE", "UNITS", "GENERAL TOLERANCES",
                  "DATE", "SHEET", "REV", "THIRD ANGLE", "OWNER", "QTY", "SIZE"):
        assert label in texts
    assert sheet.info["sheet"] in texts  # h_standards: the sheet size is in the block (ISO 7200)
    assert "DEMO" in texts  # the legal owner is the project, never a person (ISO 7200)
    assert {"PLATE", "DEMO-PLATE", "AL6061", "ANODIZE CLEAR", "ISO 2768-1 m, ISO 22081", "mm", "1/1", "1:1"} <= texts


def test_third_angle_layout(sheet):
    """Top above front sharing X, right beside front sharing Z (ASME Y14.3)."""
    vb = sheet.views  # front, top, right, iso in that order
    front, top, right = vb[0], vb[1], vb[2]
    assert top[1] > front[3] and abs(top[0] - front[0]) < 1e-6 and abs(top[2] - front[2]) < 1e-6
    assert right[0] > front[2] and abs(right[1] - front[1]) < 1e-6 and abs(right[3] - front[3]) < 1e-6


@pytest.mark.parametrize("size", ["A4", "A3", "ANSI-B", "b"])
def test_sheet_sizes(design, size):
    sh = sheet_for(design, "plate", size)
    assert text_collisions(sh) == []
    assert sh.info["scale"] in SCALES


def test_unknown_sheet(design):
    with pytest.raises(ValueError):
        sheet_for(design, "plate", "Z9")


def test_writers(design, tmp_path):
    files = draw(design, "plate", out=tmp_path)
    assert [f.name for f in files] == ["demo-plate.pdf", "demo-plate.svg", "demo-plate.dxf"]
    assert files[0].read_bytes()[:5] == b"%PDF-"
    root = ET.parse(files[1]).getroot()
    assert root.get("viewBox") == "0 0 420.0 297.0"
    assert {g.get("id") for g in root} >= {"visible", "hidden", "center", "dim", "text"}
    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.readfile(files[2])
    layers = {e.dxf.layer for e in doc.modelspace()}
    assert {"visible", "hidden", "center", "dim", "text", "frame"} <= layers
    assert doc.layers.get("hidden").dxf.linetype != "CONTINUOUS"
    assert doc.layers.get("center").dxf.linetype != "CONTINUOUS"
    assert sum(1 for e in doc.modelspace() if e.dxftype() == "TEXT" and e.dxf.text == "B1") == 2  # tag and table row


def test_formats_subset_and_bad_format(design, tmp_path):
    assert [f.suffix for f in draw(design, "plate", out=tmp_path, formats=("svg",))] == [".svg"]
    with pytest.raises(ValueError):
        draw(design, "plate", out=tmp_path, formats=("png",))


def _moved(x, y, z):
    return [1.0, 0, 0, x, 0, 1.0, 0, y, 0, 0, 1.0, z, 0, 0, 0, 1.0]


@pytest.fixture(scope="module")
def rig():
    base = bd.Box(200, 100, 10)
    post = bd.Cylinder(10, 120)
    return Design.of({
        "base": (base, {"material": "PLY", "world": _moved(0, 0, 5)}),
        "post_l": (post, {"shape_key": "post", "material": "AL6061", "world": _moved(-70, 0, 70)}),
        "post_r": (post, {"shape_key": "post", "material": "AL6061", "world": _moved(70, 0, 70)}),
        "motor": (bd.Box(40, 40, 40), {"kind": "bought", "shape_key": "motor", "world": _moved(0, 0, 30),
                                       "meta": {"pn": "NEMA17-48"}}),
    }, name="rig")


def test_assembly_sheet(rig):
    sh = sheet_for(rig, "")
    its = sh.info["items"]
    assert [(i["item"], i["name"], i["qty"]) for i in its] == [(1, "base", 1), (2, "post_l", 2), (3, "motor", 1)]
    texts = [t[4] for t in sh.texts()]
    assert "NEMA17-48" in texts and "SEE PARTS LIST" in texts
    assert "RIG-BASE" in texts and "RIG-POST_L" in texts  # made items: the number of their part sheet
    balloons = [it for it in sh.items if it[0] == "arc" and it[1] == "dim" and abs(it[4] - 4.5) < 1e-9]
    assert len(balloons) == 3
    centres = [(b[2], b[3]) for b in balloons]
    assert min(math.dist(a, b) for i, a in enumerate(centres) for b in centres[i + 1:]) >= 9.0
    assert text_collisions(sh) == []


class _Host(Host):
    def __init__(self, design):
        self._d = design

    def design(self, project):
        return self._d


def _ctx(tmp_path, design):
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "rig"}))
    out = []
    return Ctx(_Host(design), project_dir=str(tmp_path), out=out.append, err=out.append), out


def test_command_all(rig, tmp_path):
    from anyshape.commands import draw as cmd
    ctx, out = _ctx(tmp_path, rig)
    assert cmd.run(["--all", "--pdf", "--sheet", "A4"], ctx) == 0
    heads = [o.split()[0] for o in out]
    assert heads == ["drawing"] * 3  # the assembly and the two distinct made parts
    assert (tmp_path / "out/drawings/rig.pdf").is_file()
    assert (tmp_path / "out/drawings/rig-post_l.pdf").is_file()
    assert "scale=" in out[1] and "files=out/drawings/rig-base.pdf" in out[1]


def test_command_errors(rig, tmp_path):
    from anyshape.commands import draw as cmd
    ctx, out = _ctx(tmp_path, rig)
    assert cmd.run(["--sheet", "Z9"], ctx) == 2
    assert cmd.run(["--bogus"], ctx) == 2
    assert cmd.run(["nope"], ctx) == 2
    assert "no_node" in out[-1] and "'nope'" in out[-1]  # the message keeps both quotes


def test_section_view(design):
    plain = sheet_for(design, "plate")
    sh = sheet_for(design, "plate", section=True)
    assert sh.info["section"] and not plain.info["section"]
    texts = [t[4] for t in sh.texts()]
    assert "SECTION A-A" in texts and texts.count("A") == 3  # two cutting-plane letters and REV
    hatch = [i for i in sh.items if i[1] == "hatch"]
    assert len(hatch) > 20
    f = sh.views[0]
    inside = lambda i: f[0] <= min(i[2], i[4]) and max(i[2], i[4]) <= f[2] and f[1] <= min(i[3], i[5]) and max(i[3], i[5]) <= f[3]
    assert all(inside(i) for i in hatch)  # hatching stays in the sectioned front view
    hidden_front = [i for i in sh.items if i[1] == "hidden" and i[0] == "line" and inside(i)]
    assert not hidden_front  # a section shows no hidden lines
    assert text_collisions(sh) == []


def test_hatch_keeps_holes_clear():
    from anyshape.draw.section import hatch
    sq = lambda a, b: [((a, a), (b, a)), ((b, a), (b, b)), ((b, b), (a, b)), ((a, b), (a, a))]
    lines = hatch(sq(0, 10) + sq(3, 7), 0.5)
    total = sum(math.dist(p, q) for p, q in lines)
    assert total == pytest.approx((100 - 16) / 0.5, rel=0.05)
    for p, q in lines:
        m = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        assert not (3 < m[0] < 7 and 3 < m[1] < 7)


def test_notes_for_machined_parts_only():
    cnc = Design.of({"block": (bd.Box(40, 30, 20), {"process": "cnc", "meta": {"roughness": "Ra 1.6"}})}, name="n")
    fdm = Design.of({"block": (bd.Box(40, 30, 20), {"process": "fdm"})}, name="n")
    t1 = [t[4] for t in sheet_for(cnc, "block").texts()]
    t2 = [t[4] for t in sheet_for(fdm, "block").texts()]
    assert "NOTES" in t1 and any("Ra 1.6" in t for t in t1)
    assert not any("DEBURR" in t or "Ra " in t for t in t2)
    assert any("UNDIMENSIONED GEOMETRY PER 3D MODEL n-block.step" in t for t in t2)  # ASME Y14.41


def test_hole_through_a_sloped_face_and_a_wedge_tip_height():
    """examples/doorstop: a vertical hole entering a slope is a hole; the thin end's height is stated."""
    with bd.BuildPart() as p:
        with bd.BuildSketch(bd.Plane.XZ):
            bd.Polygon((-60, 0), (60, 0), (60, 25), (-60, 2), align=None)
        bd.extrude(amount=20, both=True)
        with bd.Locations((49, 0, 0)):
            bd.Cylinder(5, 75, mode=bd.Mode.SUBTRACT)
    sh = sheet_for(Design.of({"wedge": p.part}, name="d"), "wedge")
    assert [r[4:7] for r in sh.info["holes"]] == [["Ø10", "THRU", "1"]]
    texts = [t[4] for t in sh.texts()]
    assert "2" in texts and "25" in texts and sh.info["heights"] == ["2"]
    rim = [i for i in sh.items if i[0] == "arc" and i[1] == "visible" and abs(i[4] - 5 * sh.info["scale"]) < 1e-6]
    assert len(rim) == 1 and rim[0][6] - rim[0][5] == 360.0  # one true circle, not a polygon
    assert text_collisions(sh) == []


def test_recess_with_a_socket_in_its_floor_is_blind():
    """examples/paper_towel_holder base: a recess whose floor a smaller socket was cut into."""
    base = bd.Cylinder(95, 16, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    base -= bd.Pos(0, 0, 6) * bd.Cylinder(83.5, 10, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    base -= bd.Pos(0, 0, 1) * bd.Cylinder(12.9, 5, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    sh = sheet_for(Design.of({"base": base}, name="t"), "base")
    assert [r[4:6] for r in sh.info["holes"]] == [["Ø167", "10"], ["Ø25.8", "5"]]
    assert sh.info["views"] == ["front", "top", "iso"]  # a disc looks the same from the front and right


def _block_ops(t=20):
    return [{"id": "a1", "op": "box", "size": [40, 30, t], "pos": [0, 0, 0]},
            {"id": "a2", "op": "hole", "size": "M4", "kind": "tap", "pos": [-10, 0, t], "depth": 10},
            {"id": "a3", "op": "hole", "size": "M5", "kind": "counterbore", "pos": [10, 0, t]}]


def test_counterbore_and_tapped_hole_read_as_one_row_each():
    """A counterbore is a head seat on its drill, not a hole of its own; a tap names its thread."""
    from anyshape.direct import ops
    shape = ops.build(_block_ops())
    d = Design.of({"block": (shape, {"process": "cnc", "material": "6061", "meta": {"ops": _block_ops()}})}, name="b")
    rows = sheet_for(d, "block").info["holes"]
    assert rows[0][4:8] == ["Ø5.5", "THRU", "1", "CBORE Ø10 DEEP 5.4"]
    assert rows[1][4:7] == ["M4x0.7-6H", "10", "1"]  # the thread depth, from the op
    # numbers2: the drill's depth is the full diameter's, as a shop reads a depth (ASME Y14.5 1.8.10): the
    # thread plus 0.7 x 4 mm of lead, 12.8. The model's flat hole is 13.79 deep, to where the 118 degree
    # point ends (3.3 / 2 / tan 59 deg = 0.99 more); printed as the depth it had the shop drill 1 mm too far
    assert rows[1][7] == "TAP DRILL Ø3.3 DEEP 12.8"
    plain = sheet_for(Design.of({"block": shape}, name="b"), "block").info["holes"]  # no ops: geometry only
    assert [r[4:8] for r in plain] == [["Ø5.5", "THRU", "1", "CBORE Ø10 DEEP 5.4"], ["Ø3.3", "13.79", "1", ""]]
    thin = ops.build(_block_ops(12))  # a drill run out through the floor: the thread stays 10 deep
    rows = sheet_for(Design.of({"block": (thin, {"meta": {"ops": _block_ops(12)}})}, name="b"), "block").info["holes"]
    tap = [r for r in rows if r[4].startswith("M4")][0]
    assert tap[5] == "10" and tap[7] in ("TAP DRILL Ø3.3 THRU", "TAP DRILL Ø3.3 DEEP 10")


def test_flat_plate_with_many_holes_draws_full_size():
    """examples/parking_drone frame: a long hole table must not shrink the views to 1:5."""
    plate = bd.Box(142, 142, 6)
    for x in (-66, -54, 54, 66):
        for y in (-66, -54, 54, 66):
            plate -= bd.Pos(x, y, 0) * bd.Cylinder(1.1, 6)
    for x, y in ((-60, -60), (-60, 60), (60, -60), (60, 60)):
        plate -= bd.Pos(x, y, 0) * bd.Cylinder(2.6, 6)
    for x, y in ((-12.75, -12.75), (-12.75, 12.75), (12.75, -12.75), (12.75, 12.75)):
        plate -= bd.Pos(x, y, 1.5) * bd.Cylinder(1.1, 3)
    sh = sheet_for(Design.of({"frame": plate}, name="q"), "frame")
    assert sh.info["scale"] == 1 and len(sh.info["holes"]) == 24
    assert sh.info["views"] == ["front", "top", "iso"]  # a flat plate's right view repeats its front
    assert text_collisions(sh) == []


def test_boss_diameter_and_plate_thickness_are_stated():
    """docs/review/numbers.md N10: a Ø10 boss 8 tall on a 12 mm plate."""
    body = bd.Pos(40, 25, 6) * bd.Box(80, 50, 12)
    body -= bd.Pos(65, 38, 6) * bd.Cylinder(3.3, 12)
    body += bd.Pos(20, 15, 16) * bd.Cylinder(5, 8)
    sh = sheet_for(Design.of({"plate": (body, {"process": "cnc"})}, name="r"), "plate")
    texts = [t[4] for t in sh.texts()]
    assert {"12", "20", "80", "50"} <= set(texts)
    assert sh.info["bosses"] == [["B1", "TOP", "20", "15", "Ø10", "", "1", "BOSS 8 HIGH"]]  # where it stands
    assert "HOLE AND BOSS TABLE X, Y FROM THE LOWER LEFT CORNER OF THE TOP VIEW" in " ".join(texts)
    assert "VIEW" not in texts  # every row is in the top view: the column would say it each time
    assert text_collisions(sh) == []


def test_assembly_title_block_mass_owner_qty(rig):
    rig.root.props = {**(rig.root.props or {}), "mass_g": 51900.0}
    texts = [t[4] for t in sheet_for(rig, "").texts()]
    assert "51.9 kg" in texts and "RIG" in texts and "1" in texts


def test_owner_wraps_instead_of_cutting():
    d = Design.of({"base": bd.Box(40, 30, 10)}, name="paper_towel_holder")
    texts = [t[4] for t in sheet_for(d, "base").texts()]
    assert "PAPER TOWEL" in texts and "HOLDER" in texts
    assert not any(t.endswith("…") for t in texts)


def test_fit_from_metadata_goes_with_the_size():
    plate = bd.Box(40, 30, 10) - bd.Cylinder(4, 10)
    d = Design.of({"p": (plate, {"meta": {"holes": {"8": "H7"}}})}, name="f")
    assert [r[4:8] for r in sheet_for(d, "p").info["holes"]] == [["Ø8 H7", "THRU", "1", "+0.015/0"]]


def test_nothing_to_draw_says_so():
    with pytest.raises(ValueError, match="nothing to draw"):
        sheet_for(Design.of({}, name="empty"), "")


def test_long_hole_table_on_a4_keeps_a_usable_scale():
    """The 24-hole frame on A4: the table runs on tighter rows in a column, no 1:1000 sheet, and an
    isometric with no room is left out rather than drawn as a dot under the table."""
    plate = bd.Box(142, 142, 6)
    for x in (-66, -54, 54, 66):
        for y in (-66, -54, 54, 66):
            plate -= bd.Pos(x, y, 0) * bd.Cylinder(1.1, 6)
    for x, y in ((-60, -60), (-60, 60), (60, -60), (60, 60), (0, 30), (0, -30), (30, 0), (-30, 0)):
        plate -= bd.Pos(x, y, 0) * bd.Cylinder(2.6, 6)
    sh = sheet_for(Design.of({"frame": plate}, name="q"), "frame", "A4")
    assert sh.info["scale"] >= 0.5 and len(sh.info["holes"]) == 24
    assert text_collisions(sh) == []
    fr = sh.info["frame"]
    assert all(fr[0] <= t[2] <= fr[2] and fr[1] <= t[3] <= fr[3] for t in sh.texts())


def test_balloons_of_a_tall_narrow_assembly_do_not_touch():
    """examples/paper_towel_holder: cap and post meet at the top of a narrow view."""
    d = Design.of({
        "base": (bd.Cylinder(95, 16), {"world": _moved(0, 0, 8)}),
        "post": (bd.Cylinder(12, 300), {"kind": "bought", "world": _moved(0, 0, 166)}),
        "cap": (bd.Cylinder(15, 20), {"world": _moved(0, 0, 316)}),
        "ring": (bd.Cylinder(14, 4), {"world": _moved(0, 0, 318)}),
    }, name="tall")
    sh = sheet_for(d, "")
    balloons = [(i[2], i[3]) for i in sh.items if i[0] == "arc" and i[1] == "dim" and abs(i[4] - 4.5) < 1e-9]
    assert len(balloons) == 4
    assert min(math.dist(a, b) for i, a in enumerate(balloons) for b in balloons[i + 1:]) >= 9.0


def test_section_passes_through_the_holes():
    """A cutting plane off the middle when the features are: the counterbored row at Y=10."""
    from anyshape.direct import ops
    o = [{"id": "a1", "op": "box", "size": [60, 40, 15], "pos": [0, 0, 0]},
         {"id": "a2", "op": "hole", "size": "M5", "kind": "counterbore", "pos": [-15, 10, 15]},
         {"id": "a3", "op": "hole", "size": "M5", "kind": "counterbore", "pos": [15, 10, 15]}]
    sh = sheet_for(Design.of({"b": ops.build(o)}, name="s"), "b", section=True)
    t = sh.views[1]  # the top view; the cutting plane is drawn across it at the holes' Y
    y_line = [i for i in sh.items if i[0] == "line" and i[1] == "center" and abs(i[3] - i[5]) < 1e-9
              and i[2] < t[0] and i[4] > t[2]]
    assert len(y_line) == 1 and abs((y_line[0][3] - t[1]) / sh.info["scale"] - 30.5) < 1.0
    assert [r[7] for r in sh.info["holes"]][:1] == ["CBORE Ø10 DEEP 5.4"]


def test_tapped_hole_shows_its_thread():
    """ISO 6410-1: a thin three-quarter circle at the major diameter of a tapped hole."""
    from anyshape.direct import ops
    o = _block_ops()
    sh = sheet_for(Design.of({"block": (ops.build(o), {"meta": {"ops": o}})}, name="b"), "block", section=True)
    s = sh.info["scale"]
    thread = [i for i in sh.items if i[0] == "arc" and i[1] == "thin" and abs(i[4] - 2.0 * s) < 1e-6]
    assert len(thread) == 1 and thread[0][5:7] == (90.0, 360.0)  # open in the upper right quadrant
    minor = [i for i in sh.items if i[0] == "arc" and i[1] == "visible" and abs(i[4] - 3.242 / 2 * s) < 1e-3]
    assert len(minor) == 1 and not [i for i in sh.items if i[0] == "arc" and abs(i[4] - 1.65 * s) < 1e-6]  # D1, not the drill rim
    assert len([i for i in sh.items if i[0] == "line" and i[1] == "thin" and abs(abs(i[3] - i[5]) - 10 * s) < 1e-6]) == 2
    limit = [i for i in sh.items if i[0] == "line" and i[1] == "visible" and abs(abs(i[2] - i[4]) - 4 * s) < 1e-6
             and abs(i[3] - i[5]) < 1e-9]
    assert len(limit) == 1  # the thick thread limit across the major diameter, 10 deep


def test_coded_part_names_its_tap_in_a_hole_note():
    """A part built in code has no hole op: a note "M4 tap" on its Ø3.3 hole makes it a thread."""
    plate = bd.Box(40, 30, 8) - bd.Pos(0, 0, 0) * bd.Cylinder(1.65, 8)
    d = Design.of({"p": (plate, {"meta": {"holes": {"3.3": "M4 tap"}}})}, name="c")
    sh = sheet_for(d, "p")
    assert [r[4:6] for r in sh.info["holes"]] == [["M4x0.7-6H", "THRU"]]
    assert sh.info["holes"][0][7] == "TAP DRILL Ø3.3 THRU"
    s = sh.info["scale"]
    assert [i[5:7] for i in sh.items if i[0] == "arc" and i[1] == "thin" and abs(i[4] - 2.0 * s) < 1e-6] == [(90.0, 360.0)]
    xs = {round(i[2], 3) for i in sh.items if i[0] == "line" and i[1] == "hidden" and abs(i[2] - i[4]) < 1e-9
          and abs(abs(i[3] - i[5]) - 8 * s) < 1e-6}  # from the front the thread is hidden: dashed at Ø4
    assert any(abs(b - a - 4.0 * s) < 1e-3 for a in xs for b in xs)
    assert text_collisions(sh) == []


def test_socket_ending_in_a_drill_point_is_blind():
    """examples/paper_towel_holder cap: a socket closed by a cone reads blind, not THRU."""
    cap = bd.Cylinder(18, 30, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    cap -= bd.Cylinder(9.725, 12, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    cap -= bd.Pos(0, 0, 12) * bd.Cone(9.725, 0, 9.725, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    cs = bd.Box(10, 10, 4) - bd.Pos(0, 0, 2) * bd.Cone(1.5, 3, 1.5, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MAX))
    cs -= bd.Cylinder(1.5, 4)
    rows = sheet_for(Design.of({"cap": cap}, name="c"), "cap").info["holes"]
    assert [r[4:6] for r in rows] == [["Ø19.45", "12"]]
    rows = sheet_for(Design.of({"cs": cs}, name="c"), "cs").info["holes"]  # a countersink stays open
    assert [r[5] for r in rows] == ["THRU"]


@pytest.mark.parametrize("name", ["step_along_y", "slot_in_right_face", "cross_hole"])
def test_right_view_kept_when_it_shows_something_new(name):
    """The right view is left out only when it repeats the front, never when it shows more."""
    block = bd.Box(60, 40, 30)
    shape = {
        "step_along_y": block - bd.Pos(0, 10, 10) * bd.Box(62, 20, 10),  # which half is high: only the side says
        "slot_in_right_face": block - bd.Pos(28, 0, 7.5) * bd.Box(6, 10, 15),  # its floor shows from the side
        "cross_hole": block - bd.Rot(0, 90, 0) * bd.Cylinder(5, 70),  # seen end-on only from the right
    }[name]
    assert "right" in sheet_for(Design.of({name: shape}, name="k"), name).info["views"]


def test_wrap_and_fit_never_overflow():
    """Any text put in a cell or a notes column stays inside its width."""
    import random
    from anyshape.draw.dl import text_width
    from anyshape.draw.sheet import fit_text, wrap
    rng = random.Random(7)
    for _ in range(300):
        words = ["".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789.Ø") for _ in range(rng.randint(1, 30)))
                 for _ in range(rng.randint(1, 8))]
        width, h = rng.uniform(8, 120), rng.choice((1.8, 2.5, 3.5, 5.0))
        for line, hh in wrap(" ".join(words), width, h, lines=rng.randint(1, 4)):
            assert text_width(line, hh) <= width + 1e-6 and 1.8 - 1e-9 <= hh <= h
        line, hh = fit_text(" ".join(words), width, h)
        assert text_width(line, hh) <= width + 1e-6


def test_part_without_a_shape_says_why():
    d = Design.of({"block": bd.Box(10, 10, 10)}, name="x")
    d.node("block").shape_key = None
    with pytest.raises(ValueError, match="no shape to draw"):
        sheet_for(d, "block")


def test_tangent_edges_of_a_filleted_block_are_thin():
    from anyshape.draw.views import tangent_split
    b = bd.fillet(bd.Box(40, 30, 20).edges().filter_by(bd.Axis.Z), 5)
    vis, _ = project(b, "top", hidden=False)
    hard, tan = tangent_split(b, "top", vis)
    assert len(tan) == 0  # seen down Z the fillet joins are on the outline: silhouettes stay wide
    vis, _ = project(b, "iso", hidden=False)
    hard, tan = tangent_split(b, "iso", vis)
    assert len(tan) >= 3 and len(hard) + len(tan) == len(vis)
    from anyshape.draw import views
    d = Design.of({"blk": (b, {"material": "AL6061"})}, name="t")

    def count(mode, layer):
        views.TANGENT = mode
        try:
            return sum(1 for x in sheet_for(d, "blk").items if x[1] == layer)
        finally:
            views.TANGENT = "thin"
    full_thin, full_vis = count("full", "thin"), count("full", "visible")
    assert count("thin", "thin") - full_thin == full_vis - count("thin", "visible") >= len(tan)
    assert count("none", "thin") == full_thin and count("none", "visible") < full_vis


def test_plate_with_a_tapped_hole_and_a_groove_writes_its_thread_and_detail(tmp_path):
    """An M4 tapped hole and a 1 mm groove on a 160 x 100 x 8 plate, written as SVG, PDF and DXF."""
    from anyshape.direct import ops
    o = [{"id": "a1", "op": "box", "size": [160, 100, 8], "pos": [0, 0, 0]},
         {"id": "a2", "op": "hole", "size": "M4", "kind": "tap", "pos": [-40, 20, 8], "depth": 6}]
    shape = ops.build(o) - bd.Pos(40, 0, 7.5) * bd.Box(1, 100, 1)
    d = Design.of({"plate": (shape, {"process": "cnc", "meta": {"ops": o}})}, name="demo")
    info: dict = {}
    files = draw(d, "plate", out=tmp_path, info=info)
    assert [r[4] for r in info["holes"]] == ["M4x0.7-6H"] and [x["label"] for x in info["details"]] == ["A"]
    svg = (tmp_path / "demo-plate.svg").read_text()
    assert "DETAIL A (5:1)" in svg and svg.count("<path") >= 1  # the thread's three-quarter arc
    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.readfile(str(tmp_path / "demo-plate.dxf"))
    assert any(e.dxf.layer == "thin" for e in doc.modelspace().query("ARC"))
    assert all(f.stat().st_size > 0 for f in files)


def test_command_detail(rig, tmp_path):
    from anyshape.commands import draw as cmd
    ctx, out = _ctx(tmp_path, rig)
    assert cmd.run(["base", "--detail", "0,0,5,2", "--svg"], ctx) == 0
    assert "details=A(2:1)" in out[-1]
    assert cmd.run(["base", "--detail", "1,2"], ctx) == 2 and "usage" in out[-1]
    assert cmd.run(["--all", "--detail", "0,0,5"], ctx) == 2 and "one part" in out[-1]
    assert cmd.run(["base", "--detail", "top:900,0,5,2", "--svg"], ctx) == 1 and "off the top view" in out[-1]


def test_h_standards_dash_elements_follow_iso_128_20():
    """Dash 12d, gap 3d, long dash 24d, dot 0.5d of the line's own width d (ISO 128-20 table 3)."""
    from anyshape.draw.dl import LAYERS
    d, dash = LAYERS["hidden"][:2]
    assert dash == pytest.approx((12 * d, 3 * d))
    d, dash = LAYERS["center"][:2]
    assert dash == pytest.approx((24 * d, 3 * d, 0.5 * d, 3 * d))
    assert LAYERS["visible"][0] == 2 * LAYERS["hidden"][0]  # ISO 128-24 line group: wide to narrow 2:1


def test_h_standards_finish_cell_states_the_bare_surface_when_none_is_named():
    from anyshape.draw.part import finish_text
    assert finish_text({}, "fdm") == "AS PRINTED"
    assert finish_text({}, "cnc_mill") == "AS MACHINED"
    assert finish_text({}, "laser_cut") == "AS CUT"
    assert finish_text({"finish": "anodize clear"}, "cnc_mill") == "ANODIZE CLEAR"
    assert finish_text({}, None) == "-"
