"""clearance: the smallest gap between solids on different links, at the pose as built."""
import pytest

bd = pytest.importorskip("build123d")

from anyshape import check  # noqa: E402
from anyshape.api import revolute  # noqa: E402
from anyshape.model import Design  # noqa: E402

BOX = bd.Box(10, 10, 10)
HINGE = {"joint": revolute(-90, 90).to_dict()}


def at(x=0, y=0, z=0, shape=BOX):
    return shape.moved(bd.Location((x, y, z)))


def run(parts):
    return check.run(Design.of(parts), only="clearance")


def by(fs, code):
    return [f for f in fs if f.code == code]


def test_tight_gap_between_moving_parts():
    fs = run({"base": BOX, "arm": (at(10.2), HINGE)})
    t = by(fs, "clearance.tight")
    assert len(t) == 1 and t[0].path == "arm" and t[0].value == pytest.approx(0.2, abs=1e-6)
    assert "0.30 mm" in t[0].hint and "sim sweep arm" in t[0].hint and "contact=True to add(" in t[0].hint
    assert by(fs, "clearance.min")[0].value == pytest.approx(0.2, abs=1e-6)


def test_enough_gap_is_reported_not_warned():
    fs = run({"base": BOX, "arm": (at(13), HINGE)})
    assert not by(fs, "clearance.tight") and by(fs, "clearance.min")[0].value == pytest.approx(3, abs=1e-6)


def test_parts_on_one_link_are_not_compared():
    from anyshape.model import Node, StaticProvider
    assert [f.code for f in run({"a": BOX, "b": at(10.1)})] == ["clearance.none"]
    arm = Node("arm", "arm", "assembly", joint=HINGE["joint"], children=[
        Node("arm/a", "a", "made", shape_key="a"), Node("arm/b", "b", "made", shape_key="b")])
    base = Node("base", "base", "made", shape_key="base")
    d = Design(None, Node("", "d", "assembly", children=[base, arm]),
               StaticProvider({"a": BOX, "b": at(10.1), "base": at(-12)}))
    fs = check.run(d, only="clearance")
    assert by(fs, "clearance.min")[0].value == pytest.approx(2, abs=1e-6)  # base to a, not a to b
    fs = run({"base": at(-50), "a": (BOX, HINGE), "b": at(10.1)})
    assert by(fs, "clearance.tight")[0].value == pytest.approx(0.1, abs=1e-6)  # b rides on the base


def test_smallest_of_many_candidates_wins():
    parts = {"base": BOX, "arm": (at(14), HINGE), "far": (at(0, 11), {"joint": revolute().to_dict()})}
    fs = run(parts)
    assert by(fs, "clearance.min")[0].value == pytest.approx(1, abs=1e-6)
    assert by(fs, "clearance.tight") == []


def test_bearing_and_declared_contact_are_left_out():
    shaft = bd.Cylinder(4, 30)
    bearing = bd.Cylinder(11, 7) - bd.Cylinder(4, 7)
    fs = run({"bearing_608": bearing, "shaft": (shaft, HINGE)})
    assert not by(fs, "clearance.tight")
    fs = run({"base": BOX, "arm": (at(10.1), {**HINGE, "meta": {"contact": True}})})
    assert not by(fs, "clearance.tight")


def test_rotated_link_uses_its_world_frame():
    from anyshape.core.frames import mul, rot_z, translate
    fs = run({"base": BOX, "arm": (BOX, {**HINGE, "shape_key": "base", "world": mul(translate(10.25, 0, 0), rot_z(90))})})
    assert by(fs, "clearance.tight")[0].value == pytest.approx(0.25, abs=1e-6)


def test_a_sibling_placed_on_a_moving_link_rides_with_it():
    # grip is written beside arm but placed on it (meta on): it moves against the base, not the arm
    fs = run({"base": BOX, "arm": (at(20), HINGE), "grip": (at(0, 10.2), {"meta": {"on": "arm"}})})
    t = by(fs, "clearance.tight")
    assert len(t) == 1 and t[0].value == pytest.approx(0.2, abs=1e-6) and "grip" in t[0].msg and "base" in t[0].msg
    fs = run({"base": at(-30), "arm": (at(20), HINGE), "grip": (at(30.2), {"meta": {"on": "arm"}})})
    assert not by(fs, "clearance.tight")  # grip and arm are one rigid link


def test_contacts_left_out_are_counted():
    fs = run({"base": BOX, "arm": (at(10.1), {**HINGE, "meta": {"contact": True}})})
    assert "1 link pairs in contact by design left out" in by(fs, "clearance.min")[0].msg


def test_a_keep_out_zone_is_not_a_solid_to_keep_clear_of():
    zone = {"kind": "reference", "meta": {"keepout": True}}
    fs = run({"base": BOX, "arm": (at(30), HINGE), "hand": (at(10.1), zone)})
    assert not by(fs, "clearance.tight")
