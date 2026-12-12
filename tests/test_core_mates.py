"""core: mates place a child by faces and holes (anyshape/core/mates.py). Positions to 1e-6 mm."""
from __future__ import annotations

import math

import pytest

from anyshape.core import build
from anyshape.core import frames as F
from anyshape.core import mates as mate

TOL = 1e-6


def close(a, b, tol=TOL):
    return len(a) == len(b) and all(abs(x - y) < tol for x, y in zip(a, b))


def where(loc):
    return F.origin(F.to_matrix(loc))


def axes(loc):
    m = F.to_matrix(loc)
    return [F.apply_dir(m, v) for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]


def box(shape):
    b = shape.bounding_box()
    return (b.min.X, b.min.Y, b.min.Z), (b.max.X, b.max.Y, b.max.Z)


@pytest.fixture(scope="module")
def s():
    from build123d import Box, Cylinder, Pos, Sphere

    class S:
        base = Box(40, 30, 10)  # top at z=5
        lid = Box(40, 30, 4)  # bottom at z=-2
        plate = Box(60, 40, 5) - Pos(20, 10, 0) * Cylinder(3, 5)  # one hole, at (20, 10)
        cover = Box(50, 30, 3) - Pos(-15, 5, 0) * Cylinder(3, 3)  # one hole, at (-15, 5)
        pin = Cylinder(3, 20)
        ball = Sphere(5)
    return S


# -- flush ----------------------------------------------------------------------------------------
def test_flush_puts_the_lid_on_the_base(s):
    loc = mate.flush(s.base, "top", "bottom").location(s.lid)
    assert close(where(loc), (0, 0, 7))
    assert all(close(a, b) for a, b in zip(axes(loc), ((1, 0, 0), (0, 1, 0), (0, 0, 1))))  # not turned
    lo, hi = box(s.lid.moved(loc))
    assert close(lo, (-20, -15, 5)) and close(hi, (20, 15, 9))


def test_offset_is_a_gap_along_the_face_normal(s):
    assert close(where((mate.flush(s.base, "top", "bottom") * mate.offset(2)).location(s.lid)), (0, 0, 9))
    assert close(where((mate.flush(s.base, "top", "bottom") * mate.offset(-1)).location(s.lid)), (0, 0, 6))
    assert close(where((mate.flush(s.base, "bottom", "top") * mate.offset(2)).location(s.lid)), (0, 0, -9))
    assert close(where((mate.flush(s.base, "+x", "-x") * mate.offset(1.5)).location(s.lid)), (41.5, 0, 0))
    with pytest.raises(ValueError, match="finite"):
        mate.offset(float("nan"))


def test_a_location_moves_the_child_in_the_face_frame(s):
    from build123d import Location
    loc = (mate.flush(s.base, "top", "bottom") * Location((3, -2, 0), (0, 0, 90))).location(s.lid)
    assert close(where(loc), (3, -2, 7))
    assert close(axes(loc)[0], (0, 1, 0)) and close(axes(loc)[2], (0, 0, 1))  # turned about the normal


def test_flush_on_a_side(s):
    assert close(where(mate.flush(s.base, "+x", "-x").location(s.lid)), (40, 0, 0))
    loc = mate.flush(s.base, "+x", "bottom").location(s.lid)  # the lid stands on the +x wall
    assert close(where(loc), (22, 0, 0)) and close(axes(loc)[2], (1, 0, 0))
    lo, hi = box(s.lid.moved(loc))
    assert abs(lo[0] - 20) < TOL and abs(hi[0] - 24) < TOL


def test_top_on_top_flips_the_child_about_x(s):
    loc = mate.flush(s.base, "top", "top").location(s.lid)
    assert close(where(loc), (0, 0, 7))
    assert all(close(a, b) for a, b in zip(axes(loc), ((1, 0, 0), (0, -1, 0), (0, 0, -1))))


def test_near_and_z_pick_the_same_face_as_top(s):
    want = (0, 0, 7)
    assert close(where(mate.flush(s.base, {"near": [3, 4, 5]}, {"near": [[1, 1, -2]]}).location(s.lid)), want)
    assert close(where(mate.flush(s.base, {"z": [4, 6]}, "-z").location(s.lid)), want)


def test_a_moved_and_a_tilted_parent(s):
    from build123d import Location
    loc = mate.flush(s.base.moved(Location((10, 20, 30), (0, 0, 90))), "top", "bottom").location(s.lid)
    assert close(where(loc), (10, 20, 37)) and close(axes(loc)[0], (1, 0, 0))  # the child is turned the least
    on_edge = s.base.moved(Location((0, 0, 0), (90, 0, 0)))  # its +y wall is now the top, at z=15
    assert close(where(mate.flush(on_edge, "top", "bottom").location(s.lid)), (0, 0, 17))
    tilted = s.base.moved(Location((0, 0, 0), (0, 30, 0)))
    n = (math.sin(math.radians(30)), 0.0, math.cos(math.radians(30)))
    loc = mate.flush(tilted, {"near": [5 * n[0], 0, 5 * n[2]]}, "bottom").location(s.lid)
    assert close(where(loc), tuple(7 * x for x in n)) and close(axes(loc)[2], n)
    with pytest.raises(ValueError, match="no flat face faces top; flat faces face .*-y"):
        mate.flush(tilted, "top", "bottom").location(s.lid)


def test_a_hole_does_not_move_a_face_centre(s):
    assert close(where(mate.flush(s.plate, "top", "bottom").location(s.lid)), (0, 0, 4.5))


# -- concentric -----------------------------------------------------------------------------------
def test_concentric_puts_the_pin_in_the_hole(s):
    loc = mate.concentric(s.plate, "top", "top").location(s.pin)
    assert close(where(loc), (20, 10, 0)) and close(axes(loc)[2], (0, 0, 1))
    assert close(where(mate.concentric(s.plate, {"near": [21, 9, 2.5]}, {"near": [0, 0, 0]}).location(s.pin)), (20, 10, 0))
    assert close(where((mate.concentric(s.plate, "top", "top") * mate.offset(4)).location(s.pin)), (20, 10, 4))
    assert close(where((mate.concentric(s.plate, "bottom", "top") * mate.offset(4)).location(s.pin)), (20, 10, -4))


def test_concentric_turns_a_pin_that_lies_along_x(s):
    from build123d import Cylinder, Pos
    lying = Pos(7, 0, 0) * Cylinder(3, 20, rotation=(0, 90, 0))  # x from -3 to 17
    loc = mate.concentric(s.plate, "top", "+x").location(lying)
    lo, hi = box(lying.moved(loc))
    assert close(lo, (17, 7, -10), 1e-5) and close(hi, (23, 13, 10), 1e-5)  # bounding boxes are loose by ~1e-7


def test_flush_and_concentric_together_in_either_order(s):
    a, b = {"near": [20, 10, 2.5]}, {"near": [-15, 5, 0]}
    one = mate.flush(s.plate, "top", "bottom").concentric(a, b).location(s.cover)
    two = mate.concentric(s.plate, a, b).flush("top", "bottom").location(s.cover)
    assert close(where(one), (35, 5, 4)) and close(where(two), (35, 5, 4))
    assert close(F.apply(F.to_matrix(one), (-15, 5, -1.5)), (20, 10, 2.5))  # hole on hole, face on face
    assert close(where((mate.flush(s.plate, "top", "bottom").concentric(a, b) * mate.offset(1)).location(s.cover)),
                 (35, 5, 5))


def test_round_faces_on_one_line_are_one_axis(s):
    from build123d import Box, Cylinder, Pos
    bored = Box(60, 40, 10) - Pos(20, 10, 0) * Cylinder(3, 10) - Pos(20, 10, 3) * Cylinder(6, 4)  # counterbore
    assert close(where(mate.concentric(bored, "top", "top").location(s.pin)), (20, 10, 0))
    clevis = bored - Pos(-20, -10, 0) * Cylinder(2, 10)
    with pytest.raises(ValueError, match=r'2 holes or shafts run along Z: middles at .*pick one with \{"near"'):
        mate.concentric(clevis, "top", "top").location(s.pin)
    assert close(where(mate.concentric(clevis, {"near": [-20, -10, 5]}, "top").location(s.pin)), (-20, -10, 0))
    with pytest.raises(ValueError, match="no holes or shafts run along X, 2 elsewhere"):
        mate.concentric(clevis, "+x", "top").location(s.pin)


# -- any orientation ------------------------------------------------------------------------------
def test_parts_at_random_orientations_still_meet(s):
    import random
    from build123d import Location
    rnd = random.Random(7)

    def anywhere():
        return Location(tuple(rnd.uniform(-80, 80) for _ in range(3)), tuple(rnd.uniform(-180, 180) for _ in range(3)))

    def unit(v):
        n = math.sqrt(sum(x * x for x in v))
        return tuple(x / n for x in v)

    for _ in range(12):
        pl, cl = anywhere(), anywhere()
        pm, cm = F.to_matrix(pl), F.to_matrix(cl)
        # the plate's top on the cover's bottom, the hole of one on the hole of the other
        m = mate.flush(s.plate.moved(pl), {"near": F.apply(pm, (0, 0, 2.5))}, {"near": F.apply(cm, (0, 0, -1.5))})
        t = F.to_matrix(m.location(s.cover.moved(cl)))
        got = F.mul(t, cm)  # the cover's own frame, placed
        assert close(F.apply(got, (0, 0, -1.5)), F.apply(pm, (0, 0, 2.5)))  # centre on centre
        assert close(F.apply_dir(got, (0, 0, 1)), F.apply_dir(pm, (0, 0, 1)))  # bottom looks down into the top
        na, nb = F.apply_dir(pm, (0, 0, -1)), F.apply_dir(cm, (0, 0, -1))  # the least turn: the angle from nb to -na
        turn = math.degrees(math.acos(max(-1.0, min(1.0, (t[0] + t[5] + t[10] - 1) / 2))))
        least = math.degrees(math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(nb, na))))))
        assert abs(turn - least) < 1e-5
        both = m.concentric({"near": F.apply(pm, (20, 10, 0))}, {"near": F.apply(cm, (-15, 5, 0))})
        got = F.mul(F.to_matrix(both.location(s.cover.moved(cl))), cm)
        assert close(F.apply(got, (-15, 5, -1.5)), F.apply(pm, (20, 10, 2.5)))
        alone = mate.concentric(s.plate.moved(pl), {"near": F.apply(pm, (20, 10, 0))}, {"near": F.apply(cm, (-15, 5, 0))})
        got = F.mul(F.to_matrix(alone.location(s.cover.moved(cl))), cm)
        assert close(F.apply(got, (-15, 5, 0)), F.apply(pm, (20, 10, 0)))  # middle on middle
        d = sum(x * y for x, y in zip(unit(F.apply_dir(got, (0, 0, 1))), F.apply_dir(pm, (0, 0, 1))))
        assert abs(abs(d) - 1) < 1e-9  # axes in line, either way round


def test_builds_on_several_threads_agree(make_project):
    from concurrent.futures import ThreadPoolExecutor
    projects = [make_project({"design.py": SRC}, name=f"t{i}", root="design:moving") for i in range(4)]
    mate._solved.clear()
    with ThreadPoolExecutor(4) as pool:
        designs = list(pool.map(build, projects))
    for d in designs:
        assert not [f for f in d.findings if f.severity == "error"]
        assert close(F.origin(d.node("thick").world), (0, 0, 18)) and close(F.origin(d.node("pin").world), (-10, 20, 0))


# -- errors ---------------------------------------------------------------------------------------
def test_errors_name_what_is_wrong(s):
    with pytest.raises(ValueError, match="no flat face"):
        mate.flush(s.ball, "top", "bottom").location(s.lid)
    with pytest.raises(ValueError, match="no round hole or shaft"):
        mate.concentric(s.base, "top", "top").location(s.pin)
    with pytest.raises(ValueError, match="expected one of top, bottom"):
        mate.flush(s.base, "sideways", "bottom")
    with pytest.raises(ValueError, match="expected one of top"):
        mate.flush(s.base, "top", {"near": [1, 2]})
    with pytest.raises(TypeError, match=r"a child as a.add\(\) returned it .*got str"):
        mate.flush("base", "top", "bottom")
    with pytest.raises(TypeError, match="got Spec"):  # base() is the part, not the child placed in the assembly
        from anyshape import part
        mate.flush(part(lambda: None)(), "top", "bottom")
    with pytest.raises(TypeError, match="got PortRef"):  # a port is a frame already: at=b["socket"]
        from anyshape import Assembly, ref
        mate.flush(Assembly().add("roll", ref("paper_towel_roll"))["socket"], "top", "bottom")
    with pytest.raises(TypeError, match=r"mate \* X: X is a Location.*got Mate"):
        mate.flush(s.base, "top", "bottom") * mate.flush(s.base, "top", "bottom")
    assert close(where((mate.flush(s.base, "top", "bottom") * (1, 2, 3)).location(s.lid)), (1, 2, 10))
    with pytest.raises(ValueError, match=r"flush \(mate 2 of 2\) cannot hold.*do not look at each other"):
        mate.flush(s.base, "top", "bottom").flush("+x", "top").location(s.lid)
    with pytest.raises(ValueError, match="as at= of a.add"):
        mate.flush(s.base, "top", "bottom").offset  # outside a build there is no child to place


def test_importing_mates_does_not_load_the_kernel():
    import subprocess
    import sys
    code = "import sys; from anyshape.core import mates; sys.exit('OCP' in sys.modules or 'build123d' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


# -- in an assembly ---------------------------------------------------------------------------------
SRC = '''
from anyshape import Assembly, P, assembly, buy, part, revolute
from anyshape.core import mates as mate


@part
def base(thickness=P(10.0, 2, 50, "mm")):
    from build123d import Box, Cylinder, Pos
    return Box(60, 40, thickness) - Pos(20, 10, 0) * Cylinder(3, thickness)


@part
def lid(thickness=4.0):
    from build123d import Box
    return Box(60, 40, thickness)


@part
def pin():
    from build123d import Cylinder
    return Cylinder(3, 20)


@assembly
def pair():
    a = Assembly()
    a.add("lid", lid(), at=(0, 0, 50))
    a.add("pin", pin(), at=(10, 0, 0))
    return a


@assembly
def main():
    from build123d import Location
    a = Assembly()
    b = a.add("base", base(), at=Location((100, 0, 0), (0, 0, 90)))
    a.add("lid", lid(), at=mate.flush(b, "top", "bottom"))
    a.add("cap", lid(), at=mate.flush(b, "top", "bottom") * mate.offset(20))
    a.add("pin", pin(), at=mate.concentric(b, "top", "top"))
    a.add("motor", buy("gearmotor", size=(20, 20, 30), mass_g=50), at=mate.flush(b, "bottom", "top"))
    a.add("pair", pair(), at=mate.flush(b, "-x", "bottom"))
    a.add("lost", lid(), at=mate.flush(b, "top", "+z").flush("+x", "bottom"))
    a.port("nowhere", mate.flush(b, "top", "bottom"))
    return a


@assembly
def on_shape():
    from build123d import Box
    a = Assembly()
    a.add("lid", lid(), at=mate.flush(Box(10, 10, 10), "top", "bottom"))  # a mate on a shape: no parent node
    return a


@assembly
def moving():
    a = Assembly()
    b = a.add("base", base(), joint=revolute(-180, 180, value=90))
    m = mate.flush(b, "top", "bottom")  # one mate, two children: each is solved on its own shape
    a.add("lid", lid(), at=m)
    a.add("thick", lid(thickness=6.0), at=m * mate.offset(10))
    a.add("pin", pin(), at=mate.concentric(b.origin, "top", "top"), joint=revolute(-180, 180, value=90))
    return a


@assembly
def loose():
    a = Assembly()
    a.add("base", base(), joint=revolute(-180, 180, value=0))
    a.add("lid", lid(), at=(0, 0, 50))
    a.add("pin", pin(), at=(10, 0, 0))
    a.add("arm", pin(), at=(0, 0, 80), joint=revolute(-90, 90))
    return a
'''


@pytest.fixture
def proj(make_project):
    return make_project({"design.py": SRC}, root="design:main")


def test_mates_place_children_of_an_assembly(proj):
    d = build(proj)
    lid, cap, pin = d.node("lid"), d.node("cap"), d.node("pin")
    assert close(F.origin(lid.world), (100, 0, 7))  # on the base, which stands at x=100 turned 90 about Z
    assert close(F.apply_dir(lid.world, (1, 0, 0)), (0, 1, 0))  # and turned with it
    assert close(F.origin(cap.world), (100, 0, 27))
    assert close(F.origin(pin.world), (90, 20, 0))  # the hole at (20, 10) of the base, turned
    assert lid.meta["on"] == "base" and pin.meta["on"] == "base"
    assert not [f for f in d.findings if f.severity == "error" and f.path in ("lid", "cap", "pin", "motor", "pair")]
    lo, hi = box(d.world_shape("motor"))  # a bought stand-in hangs under the base
    assert abs(hi[2] + 5) < 1e-5 and abs(lo[2] + 35) < 1e-5
    lo, hi = box(d.world_shape("pair/pin"))  # an assembly mates by its lowest flat face: the pin's end
    assert abs(hi[1] + 30) < 1e-5 and abs(lo[1] + 50) < 1e-5  # on the base's -x wall, which looks along -y
    assert d.node("pair").meta["on"] == "base"


def test_a_mate_follows_a_set_on_either_part(make_project):
    d = build(make_project({"design.py": SRC}, root="design:main", set={"base.thickness": 20, "lid.thickness": 8}))
    assert close(F.origin(d.node("lid").world), (100, 0, 14))
    assert close(F.origin(d.node("cap").world), (100, 0, 32))  # the cap kept its own 4 mm


def test_a_mate_that_cannot_hold_is_a_finding_not_a_crash(proj):
    d = build(proj)
    errors = {(f.code, f.path): f.msg for f in d.findings if f.severity == "error"}
    assert "cannot hold with the others" in errors.pop(("build.at", "lost"))
    assert "a mate places a child" in errors.pop(("build.port", ""))
    assert not errors
    again = build(proj)  # solved mates are reused; the answer is the same
    assert close(F.origin(again.node("pin").world), (90, 20, 0))
    assert 0 < len(mate._solved) <= mate.SOLVED_MAX


def test_a_mated_child_moves_with_its_parent_and_on_its_own_joint(make_project):
    d = build(make_project({"design.py": SRC}, root="design:moving"))
    assert not [f for f in d.findings if f.severity == "error"]
    lid, thick, pin = d.node("lid"), d.node("thick"), d.node("pin")
    assert close(F.origin(lid.world), (0, 0, 7)) and close(F.apply_dir(lid.world, (1, 0, 0)), (0, 1, 0))
    assert close(F.origin(thick.world), (0, 0, 18))
    assert close(F.origin(pin.world), (-10, 20, 0))  # the hole at (20, 10), turned 90 with the base
    assert close(F.apply_dir(pin.world, (1, 0, 0)), (-1, 0, 0))  # and the pin turned 90 more about its axis
    d = build(make_project({"design.py": SRC}, name="posed", root="design:moving", pose={"base": 0, "pin": 0}))
    assert close(F.origin(d.node("pin").world), (20, 10, 0)) and close(F.apply_dir(d.node("lid").world, (1, 0, 0)), (1, 0, 0))


def test_near_picks_one_hole_of_a_grid(s):
    from build123d import Box, Cylinder, Pos
    grid = Box(80, 80, 4)
    for i in range(5):
        for j in range(5):
            grid -= Pos(-30 + 15 * i, -30 + 15 * j, 0) * Cylinder(2, 4)
    for x, y in ((-30, -30), (0, 15), (30, 0)):
        loc = mate.flush(grid, "top", "bottom").concentric({"near": [x + 0.4, y - 0.3, 2]}, "top").location(s.pin)
        assert close(where(loc), (x, y, 12))
    with pytest.raises(ValueError, match="25 holes or shafts run along Z"):
        mate.concentric(grid, "top", "top").location(s.pin)


def test_the_verbs_read_a_mated_design(proj, run):
    code, out, _ = run(proj, "show", "lid")
    assert code == 0 and any(line.startswith("at pos=100,0,7 ") for line in out)
    code, out, err = run(proj, "tree")  # exit 1: this design carries the two mates that cannot hold
    assert sum(line.startswith("node ") for line in out) == 10, (code, out, err)


def test_p_integrate_a_mate_on_a_shape_places_a_child(make_project):
    d = build(make_project({"design.py": SRC}, root="design:on_shape"))
    assert close(F.origin(d.node("lid").world), (0, 0, 7))  # the 4 mm lid on the 10 mm cube's top
    assert not [f for f in d.findings if f.severity == "error"], d.findings


# -- mates as data: the `place` opinion of anyshape.json ---------------------------------------------
LID = {"mate": {"kind": "flush", "on": "base", "a": "top", "b": "bottom"}}
PIN = {"mate": {"kind": "concentric", "on": "base", "a": {"near": [20, 10, 0]}, "b": "top", "offset": 3}}


def loose(make_project, name="loose", **data):
    return build(make_project({"design.py": SRC}, name=name, root="design:loose", **data))


def test_a_mate_kept_as_data_places_the_part(make_project):
    d = loose(make_project)
    assert close(F.origin(d.node("lid").world), (0, 0, 50)) and "mate" not in d.node("lid").meta  # as the code says
    d = loose(make_project, "mated", place={"lid": LID, "pin": PIN})
    assert not [f for f in d.findings if f.severity == "error"], d.findings
    lid, pin = d.node("lid"), d.node("pin")
    assert close(F.origin(lid.world), (0, 0, 7)) and close(F.origin(pin.world), (20, 10, 3))
    assert lid.meta["mate"]["kind"] == "flush" and lid.meta["on"] == "base" and pin.meta["mate"]["offset"] == 3
    assert close(lid.meta["mate"]["axis"], (0, 0, 1)) and close(pin.meta["mate"]["axis"], (0, 0, 1))  # the way offset moves each
    assert mate.says(lid.meta["mate"]) == "flush on base" and mate.says(pin.meta["mate"]) == "concentric on base, 3 mm off"


def test_a_data_mate_follows_a_set_and_a_pose_of_either_side(make_project):
    d = loose(make_project, place={"lid": LID, "pin": PIN}, pose={"base": 90},
              set={"base.thickness": 20, "lid.thickness": 8})
    lid, pin = d.node("lid"), d.node("pin")
    assert close(F.origin(lid.world), (0, 0, 14))  # 10 up to the thicker base's top, 4 to the thicker lid's middle
    assert close(F.apply_dir(lid.world, (1, 0, 0)), (0, 1, 0))  # turned with the base
    assert close(F.origin(pin.world), (-10, 20, 3))  # the hole at (20, 10), a quarter turn on


def test_a_data_mate_flips_and_offsets_in_the_other_parts_frame(make_project):
    d = loose(make_project, place={"lid": {"mate": {**LID["mate"], "flip": True, "offset": 1.5}}})
    lid = d.node("lid")
    assert close(F.origin(lid.world), (0, 0, 4.5))  # its bottom 1.5 above the base's top, looking the same way
    assert close(F.apply_dir(lid.world, (0, 0, 1)), (0, 0, -1))


def test_a_data_mate_on_a_part_inside_a_sibling(make_project):
    src = SRC + """

@assembly
def nested():
    a = Assembly()
    a.add("pair", pair(), at=(0, 0, 100))
    a.add("lid2", lid(), at=(0, 0, 0))
    return a
"""
    place = {"lid2": {"mate": {"kind": "flush", "on": "pair/lid", "a": "top", "b": "bottom"}}}
    d = build(make_project({"design.py": src}, root="design:nested", place=place))
    assert not [f for f in d.findings if f.severity == "error"], d.findings
    assert close(F.origin(d.node("lid2").world), (0, 0, 154))  # pair at 100, its lid at 50, 2 + 2 of the two lids
    assert "on" not in d.node("lid2").meta  # it sits on no sibling of its own


@pytest.mark.parametrize("bad, says", [
    ({"kind": "concentric", "on": "base", "a": "+x", "b": "top"}, "no holes or shafts run along X"),  # no such hole
    ({"kind": "flush", "on": "base", "a": {"z": [90, 99]}, "b": "bottom"}, "no flat face"),  # the face is gone
    ({"kind": "flush", "on": "gone", "a": "top", "b": "bottom"}, "gone is not a part added before lid"),
    ({"kind": "flush", "on": "pin", "a": "top", "b": "bottom"}, "not a part added before lid"),
    ({"kind": "flush", "on": "lid", "a": "top", "b": "bottom"}, "another part"),
    ({"kind": "weld", "on": "base", "a": "top", "b": "bottom"}, "flush or concentric"),
    ({"kind": "flush", "on": "base", "a": "top", "b": "bottom", "offset": "far"}, "not a finite distance"),
    ("flush", "flush or concentric"),
])
def test_a_data_mate_that_cannot_hold_is_a_finding_with_a_hint(make_project, bad, says):
    d = loose(make_project, place={"lid": {"mate": bad}})
    (f,) = [f for f in d.findings if f.code == "place.mate"]
    assert f.severity == "error" and f.path == "lid" and says in f.msg, f.msg
    assert "place lid --clear" in f.hint
    assert close(F.origin(d.node("lid").world), (0, 0, 50))  # left where the code puts it
    assert d.node("lid").meta["mate"]["broken"] is True


def test_a_data_mate_does_not_hold_a_jointed_part_still(make_project):
    d = loose(make_project, place={"arm": {"mate": {**LID["mate"], "b": "bottom"}}})
    (f,) = [f for f in d.findings if f.code == "place.mate"]
    assert "moves on a joint" in f.msg and close(F.origin(d.node("arm").world), (0, 0, 80))


def test_a_move_beside_a_mate_is_applied_on_top(make_project):
    d = loose(make_project, place={"lid": {**LID, "pos": [5, 0, 0]}})  # written by hand: the verb keeps one or the other
    assert close(F.origin(d.node("lid").world), (5, 0, 7))


def test_the_package_gives_mate_beside_the_other_design_helpers(make_project):
    import anyshape
    assert anyshape.mate is mate and "mate" in anyshape.__all__
    src = SRC.replace("from anyshape.core import mates as mate\n", "").replace(
        "from anyshape import Assembly, P, assembly, buy, part, revolute", "from anyshape import *")
    d = build(make_project({"design.py": src}, name="star", root="design:main"))
    assert close(F.origin(d.node("lid").world), (100, 0, 7))


def test_a_point_on_an_outer_face_has_the_faces_name(s):
    from build123d import Box, Pos
    assert mate.steady(s.base, "flush", {"near": [3, 2, 5]}) == "top"
    assert mate.steady(s.base, "flush", {"near": [-20, 1, 0]}) == "-x"
    step = Box(40, 30, 10) + Pos(10, 0, 10) * Box(20, 30, 10)  # a low step at z=5 beside a high one at z=15
    assert mate.steady(step, "flush", {"near": [-15, 0, 5]}) == {"near": [-15, 0, 5]}  # not the top: it stays a point
    assert mate.steady(step, "flush", {"near": [10, 0, 15]}) == "top"
    assert mate.steady(s.plate, "concentric", {"near": [20, 10, 0]}) == {"near": [20, 10, 0]} and mate.steady(s.base, "flush", "top") == "top"
