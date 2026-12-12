"""clash: exact overlap, fasteners in holes, declared fits, reference objects, placement by frame."""
import pytest

bd = pytest.importorskip("build123d")

from anyshape import check  # noqa: E402
from anyshape.core.frames import translate  # noqa: E402
from anyshape.model import Design  # noqa: E402


def at(shape, x=0, y=0, z=0):
    return shape.moved(bd.Location((x, y, z)))


def run(parts):
    return check.run(Design.of(parts), only="clash")


def codes(fs):
    return sorted(f.code for f in fs)


PLATE = bd.Box(40, 40, 10)
SCREW = bd.Cylinder(1.5, 16) + at(bd.Cylinder(2.75, 3), z=9.5)  # M3 at nominal size, head above


def test_boxes_overlap_touch_and_part():
    fs = run({"a": bd.Box(10, 10, 10), "b": at(bd.Box(10, 10, 10), 8)})
    assert codes(fs) == ["clash.overlap"]
    f = fs[0]
    assert f.severity == "error" and f.value == pytest.approx(200, rel=1e-6)
    assert "2.0 mm along +X" in f.hint and 'fit="press" to add("b", ...)' in f.hint and "meta" not in f.hint
    assert codes(run({"a": bd.Box(10, 10, 10), "b": at(bd.Box(10, 10, 10), 10)})) == ["clash.ok"]
    assert codes(run({"a": bd.Box(10, 10, 10), "b": at(bd.Box(10, 10, 10), 30)})) == ["clash.ok"]


def test_box_overlap_but_no_solid_overlap():
    ring = bd.Cylinder(20, 5) - bd.Cylinder(15, 5)
    assert codes(run({"ring": ring, "pin": bd.Cylinder(5, 20)})) == ["clash.ok"]


def test_fastener_in_tapped_hole_is_not_a_clash():
    tapped = PLATE - bd.Cylinder(1.25, 10)  # M3 tap drill 2.5 mm
    clearance = PLATE - bd.Cylinder(1.7, 10)
    assert codes(run({"plate": tapped, "m3_screw": SCREW})) == ["clash.ok"]
    assert codes(run({"plate": clearance, "m3_screw": SCREW})) == ["clash.ok"]


def test_fastener_in_solid_material_is_a_clash():
    fs = run({"plate": PLATE, "m3_screw": SCREW})
    assert codes(fs) == ["clash.fastener"] and fs[0].path == "m3_screw" and "hole in plate" in fs[0].hint
    assert "3.4 mm clearance for M3" in fs[0].hint  # ISO 273 medium, from the library's table


def test_metric_size_is_read_from_the_size_or_the_name():
    from anyshape.check.clash import metric_size
    from anyshape.model import Node
    cases = {("m3_screw", ""): "M3", ("bolt", "M2.5"): "M2.5", ("screw_m10x20", ""): "M10",
             ("nema17_motor", ""): None, ("arm3", ""): None, ("bolt", "M8x1.25"): "M8"}
    for (name, size), want in cases.items():
        assert metric_size(Node(name, name, "bought", params={"size": size} if size else {})) == want, name


def test_fastener_by_meta_not_by_name():
    fs = run({"plate": PLATE, "peg": (SCREW, {"meta": {"fastener": True}})})
    assert codes(fs) == ["clash.fastener"]
    fs = run({"plate": PLATE - bd.Cylinder(1.25, 10), "m3_screw": (SCREW, {"meta": {"fastener": False}})})
    assert codes(fs) == ["clash.overlap"]


def test_declared_press_fit():
    hub = bd.Cylinder(10, 10) - bd.Cylinder(3.95, 10)
    shaft = bd.Cylinder(4.0, 30)
    assert codes(run({"hub": hub, "shaft": shaft})) == ["clash.overlap"]
    assert codes(run({"hub": (hub, {"meta": {"fit": "press"}}), "shaft": shaft})) == ["clash.ok"]
    assert codes(run({"hub": hub, "shaft": (shaft, {"meta": {"fit": {"with": "hub"}}})})) == ["clash.ok"]
    assert codes(run({"hub": hub, "shaft": (shaft, {"meta": {"fit": {"with": "other"}}})})) == ["clash.overlap"]
    loose = bd.Cylinder(10, 10) - bd.Cylinder(2, 10)  # 2 mm of interference is not a press fit
    fs = run({"hub": (loose, {"meta": {"fit": ["shaft"]}}), "shaft": shaft})
    assert codes(fs) == ["clash.fit", "clash.ok"] and fs[0].severity == "warn"
    assert "fit={'kind': 'press', 'max': 1.72}" in fs[0].hint


def test_reference_objects_count_and_the_part_moves():
    fs = run({"cart": (bd.Box(100, 100, 100), {"kind": "reference"}), "hook": at(bd.Box(10, 10, 10), 52)})
    assert codes(fs) == ["clash.overlap"] and fs[0].path == "hook" and "+X" in fs[0].hint


def test_placement_comes_from_the_world_frame():
    box = bd.Box(10, 10, 10)
    fs = run({"a": box, "b": (box, {"shape_key": "a", "world": translate(5, 0, 0)})})
    assert codes(fs) == ["clash.overlap"] and fs[0].value == pytest.approx(500, rel=1e-6)
    fs = run({"a": box, "b": (box, {"shape_key": "a", "world": translate(0, 0, 12)})})
    assert codes(fs) == ["clash.ok"]


def test_build_failure_is_said():
    from anyshape.model import Node
    d = Design.of({"a": bd.Box(1, 1, 1)})
    d.root.children.append(Node("broken", "broken", "made", shape_key="nope"))
    d._index["broken"] = d.root.children[-1]
    assert codes(check.run(d, only="clash")) == ["clash.ok", "clash.skipped"]


def test_public_pair_judge_for_the_sweep():
    from anyshape.check import geo
    from anyshape.check.clash import judge
    from anyshape.model import Node
    a, b = Node("a", "a", "made"), Node("b", "b", "made")
    vol, area = geo.common(bd.Box(10, 10, 10), at(bd.Box(10, 10, 10), 9))
    assert vol == pytest.approx(100, rel=1e-6)
    f = judge(a, b, vol, area)
    assert f.code == "clash.overlap" and "move one of them" in f.hint
    assert judge(a, b, 0.001, 1.0) is None
    a.meta["fit"] = "press"
    assert judge(a, b, vol, area) is not None and judge(a, b, 1.0, 40.0) is None


def test_odd_fit_values_never_raise():
    from anyshape.check.clash import judge
    from anyshape.model import Node
    b = Node("b", "b", "made")
    for v in (None, 0, 3, "", ["a", None, 3], {"with": 5}, {"kind": None}, {"max": "big"}, {"with": ["a", 3]}, True):
        a = Node("a", "a", "made", meta={"fit": v, "fastener": v}, props={"size": "x"})
        f = judge(a, b, 10.0, 20.0, (0, 0, 0, 1, 1, 1), (0, 0, 0, 1, 1, 1))
        assert f is None or f.code.startswith("clash."), v
    f = judge(Node("a", "a", "made", meta={"fit": {"kind": None}}), b, 10.0, 2.0)
    assert f is not None and "press fit" in f.msg


def test_keep_out_zone_is_space_no_part_may_enter():
    zone = {"kind": "reference", "meta": {"keepout": True}}
    fs = run({"plate": bd.Box(10, 10, 10), "hand": (at(bd.Box(10, 10, 10), 6), zone)})
    assert codes(fs) == ["clash.keepout"] and fs[0].path == "plate" and fs[0].severity == "error"
    assert "keep-out zone hand" in fs[0].msg and "move plate" in fs[0].hint
    screw = (bd.Cylinder(1.5, 10), {"meta": {"fastener": True, "fit": "press"}})
    assert codes(run({"m3_screw": screw, "hand": (bd.Box(10, 10, 10), zone)})) == ["clash.keepout"]
    world = {"kind": "reference"}
    assert codes(run({"cart": (bd.Box(10, 10, 10), world), "hand": (at(bd.Box(10, 10, 10), 6), zone),
                      "lid": (at(bd.Box(10, 10, 10), 3), zone)})) == ["clash.ok"]


def test_a_soft_reference_may_be_squeezed_as_deep_as_it_gives():
    sock = (bd.Box(40, 40, 40), {"kind": "reference", "meta": {"soft": 8}})
    finger = at(bd.Box(10, 10, 10), 23)  # 2 mm into the sock's face
    fs = run({"sock": sock, "finger": finger})
    assert codes(fs) == ["clash.ok", "clash.squeeze"] and fs[1].severity == "info" and "finger" in fs[1].msg
    assert fs[1].value == pytest.approx(2, abs=1e-6)
    deep = at(bd.Box(10, 10, 10), 15)  # wholly inside, 10 mm deep (its mean thickness is only 3.3 mm)
    fs = run({"sock": sock, "finger": deep})
    assert codes(fs) == ["clash.overlap"] and "more than the 8 mm it gives" in fs[0].msg and "soft=" in fs[0].hint
    hard = (bd.Box(40, 40, 40), {"kind": "reference"})
    assert codes(run({"sock": hard, "finger": finger})) == ["clash.overlap"]
    from anyshape.check.clash import judge
    from anyshape.model import Node
    soft = Node("sock", "sock", "reference", meta={"soft": True})
    assert judge(soft, Node("f", "f", "made"), 100.0, 100.0) is None  # 2 mm, under the 5 mm default


def test_a_made_part_of_separate_bodies_is_said():
    floating = bd.Box(40, 60, 5) + bd.Pos(0, -10, 30) * bd.Cylinder(9, 45)  # 5 mm above the plate
    fs = run({"hook": floating})
    d = [f for f in fs if f.code == "part.disjoint"]
    assert len(d) == 1 and d[0].severity == "warn" and "2 separate bodies" in d[0].msg
    assert d[0].value == pytest.approx(5.0, abs=1e-6)
    fused = bd.Box(40, 60, 5) + bd.Pos(0, -10, 20) * bd.Cylinder(9, 45)  # overlaps the plate
    assert not [f for f in run({"hook": fused}) if f.code == "part.disjoint"]
    assert not [f for f in run({"hook": (floating, {"kind": "bought"})}) if f.code == "part.disjoint"]


def test_a_thin_overlap_is_cleared_along_its_thin_axis():
    chassis = bd.Box(100, 100, 10) + bd.Pos(0, 0, 20) * bd.Box(10, 10, 30)  # a plate, z to 5, and a post to 35
    camera = at(bd.Box(20, 20, 10) - bd.Box(10.4, 10.4, 10), 0, 0, 9.79)  # a collar on the post, 0.21 mm into the plate
    fs = run({"chassis": chassis, "camera": camera})
    assert codes(fs) == ["clash.overlap"]
    assert "move camera 0.21 mm along +Z (the overlap is thinnest that way)" in fs[0].hint, fs[0].hint
    fs = run({"a": bd.Box(10, 10, 10), "b": at(bd.Box(10, 10, 10), 8)})  # 2 of 10 mm: boxes say it right
    assert "2.0 mm along +X (clears their boxes)" in fs[0].hint


def test_squeeze_depth_does_not_depend_on_either_part_s_frame():
    # a finger turned 45 degrees pokes its edge 2 mm into the sock's face: the overlap is a wedge
    # 2 mm deep; a box square to the finger would read it 2.83 mm
    finger = (bd.Rot(0, 0, 45) * bd.Box(10, 10, 10)).moved(bd.Location((18 + 5 * 2 ** 0.5, 0, 0)))
    sock = (bd.Box(40, 40, 40), {"kind": "reference", "meta": {"soft": 8}})
    fs = run({"finger": finger, "sock": sock})  # the finger first: its frame is the one judged in
    sq = [f for f in fs if f.code == "clash.squeeze"]
    assert len(sq) == 1 and sq[0].value == pytest.approx(2.0, abs=0.05), fs
