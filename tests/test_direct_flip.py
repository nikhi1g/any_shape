"""`anyshape mirror`: a part becomes its mirror image where it stands."""
import pytest

from tests.test_direct_hands import bbox, box, cmd, data, design, ok, proj, steps  # noqa: F401


def solid(d, path):
    return d.world_shape(path)


def image_of(shape, axis, at):
    from build123d import Plane, mirror
    return mirror(shape, about=Plane(origin=[at if a == axis else 0 for a in "xyz"], z_dir=[float(a == axis) for a in "xyz"]))


def same(a, b):
    return (a & b).volume == pytest.approx(a.volume, rel=1e-4) and a.volume == pytest.approx(b.volume, rel=1e-6)


def foot(proj, name="foot", **kw):  # noqa: F811
    """A part with a hand: no plane takes it to itself."""
    box(proj, name, "30,20,10", **kw)
    ok(proj, "shape", "add", name, "box", "size=10,6,8", "pos=10,-7,10")
    ok(proj, "shape", "add", name, "hole", "size=4.5", "pos=-10,5,10")


@pytest.mark.parametrize("axis", "xyz")
@pytest.mark.parametrize("rot", ["0,0,0", "0,0,90", "20,-35,50"])
def test_a_part_becomes_its_image_in_place(proj, axis, rot):  # noqa: F811
    foot(proj, pos="40,5,3")
    ok(proj, "place", "foot", "pos=1,2,0", f"rot={rot}")
    d = design(proj)
    was, i = solid(d, "foot"), "xyz".index(axis)
    b = bbox(d, "foot")
    before = steps(proj)
    ok(proj, "mirror", "foot", axis)
    d = design(proj)
    assert same(solid(d, "foot"), image_of(was, axis, (b[i] + b[i + 3]) / 2)) and bbox(d, "foot") == pytest.approx(b, abs=2e-3)
    assert steps(proj) == before + 1
    ok(proj, "mirror", "foot", axis)
    assert same(solid(design(proj), "foot"), was) and len(data(proj)["shapes"]["foot"]["ops"]) == 3  # no trace is left


def test_a_part_that_is_its_own_image_only_moves(proj):  # noqa: F811
    foot(proj)
    box(proj, "peg", pos="50,0,0")
    ok(proj, "mirror", "foot", "peg", "x")  # together, about the middle of both
    assert bbox(design(proj), "peg") == [-15, -10, 0, 5, 10, 20] and bbox(design(proj), "foot")[0] == 30
    assert len(data(proj)["shapes"]["peg"]["ops"]) == 1
    ok(proj, "mirror", "peg", "x")  # alone it is its own image where it stands, off its origin or not
    assert bbox(design(proj), "peg") == [-15, -10, 0, 5, 10, 20] and len(data(proj)["shapes"]["peg"]["ops"]) == 1


def test_a_shape_two_parts_share_is_flipped_in_one_only(proj):  # noqa: F811
    foot(proj)
    ok(proj, "add", "", "other", "shape:foot", "pos=60,0,0")
    was = solid(design(proj), "other")
    ok(proj, "mirror", "foot", "x")
    assert same(solid(design(proj), "other"), was) and design(proj).node("foot").definition == "shape:foot-2"
    box(proj, "peg", pos="0,60,0")
    ok(proj, "swap", "peg", "shape:foot")
    ok(proj, "mirror", "peg", "x")
    assert same(solid(design(proj), "other"), was) and design(proj).node("peg").definition == "shape:foot-3"


def test_a_group_is_mirrored_and_still_comes_apart(proj):  # noqa: F811
    foot(proj)
    box(proj, "cut", "6,6,40", "-9,3,-5")
    ok(proj, "shape", "set", "cut", "hole=true")
    ok(proj, "group", "foot", "cut", "name=g")
    was, b = solid(design(proj), "g"), bbox(design(proj), "g")
    ok(proj, "mirror", "g", "y")
    assert same(solid(design(proj), "g"), image_of(was, "y", (b[1] + b[4]) / 2))
    ok(proj, "ungroup", "g")
    assert {n.name: n.kind for n in design(proj).root.children} == {"foot": "made", "cut": "hole"}


def test_what_comes_in_one_hand_is_refused(proj):  # noqa: F811
    foot(proj)
    ok(proj, "lock", "foot")
    assert cmd(proj, "mirror", "foot", "x")[0] == 2
    ok(proj, "add", "", "board", "arduino_uno", "pos=90,0,0")  # bought: no mirror image of it is for sale
    code, _, err = cmd(proj, "mirror", "board", "x")
    assert code == 2 and "comes in one hand" in err
    assert cmd(proj, "mirror", "foot")[0] == 2 and cmd(proj, "mirror", "nothing", "x")[0] == 2


def test_a_hole_is_called_out_on_the_side_it_went_to():
    from anyshape.direct import ops
    o = [{"op": "box", "size": [30, 20, 10]}, {"op": "hole", "size": "M4", "pos": [10, 0, 10]}, {"op": "mirror", "plane": "YZ", "keep": False}]
    assert ops.drilled(o)[0]["pos"] == [-10, 0, 10] and ops.fasteners(o)[0]["count"] == 1
