"""`anyshape place PATH flush=|concentric=`: a mate kept in anyshape.json, through the verbs."""
from __future__ import annotations

import pytest

from anyshape.project import Project

SRC = """
from anyshape import Assembly, P, assembly, part, revolute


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
def main():
    a = Assembly()
    a.add("base", base())
    a.add("lid", lid(), at=(0, 0, 50))
    a.add("pin", pin(), at=(10, 0, 0))
    a.add("arm", pin(), at=(0, 0, 80), joint=revolute(-90, 90))
    return a
"""


@pytest.fixture
def proj(make_project):
    return make_project({"design.py": SRC}, root="design:main")


def row(lines, head):
    return next((line for line in lines if line.startswith(head + " ")), None)


def test_place_flush_keeps_the_mate_and_the_part_follows(proj, run):
    code, out, err = run(proj, "place", "lid", "flush=bottom,base:top", "offset=2")
    assert code == 0, err
    assert out == ["mated path=lid kind=flush on=base face=bottom other_face=top offset=2"]
    assert Project.load(proj.dir).data["place"] == {
        "lid": {"mate": {"kind": "flush", "on": "base", "a": "top", "b": "bottom", "offset": 2}}}
    _, out, _ = run(proj, "show", "lid")
    assert row(out, "at").startswith("at pos=0,0,9 ")
    assert row(out, "mate") == "mate kind=flush on=base face=bottom other_face=top offset=2 holds=true"
    code, out, _ = run(proj, "tree")
    assert code == 0 and 'mate="flush on base, 2 mm off"' in row(out, "node path=lid")
    assert "mate=" not in row(out, "node path=base")
    assert run(proj, "set", "base.thickness=20")[0] == 0  # the base grows: the lid rides up with its top
    assert row(run(proj, "show", "lid")[1], "at").startswith("at pos=0,0,14 ")


def test_place_concentric_by_a_point_and_offset_or_flip_alone_change_it(proj, run):
    code, out, err = run(proj, "place", "pin", "concentric=top,base:20,10,0")
    assert code == 0, err
    assert out == ["mated path=pin kind=concentric on=base face=top other_face=20,10,0"]
    assert row(run(proj, "show", "pin")[1], "at").startswith("at pos=20,10,0 ")
    assert run(proj, "place", "pin", "offset=-4")[0] == 0
    assert row(run(proj, "show", "pin")[1], "at").startswith("at pos=20,10,-4 ")
    code, out, _ = run(proj, "place", "pin", "flip=true")
    assert code == 0 and out[0].endswith("offset=-4 flip=true")
    assert run(proj, "place", "pin", "flip=false", "offset=0")[0] == 0
    code, out, _ = run(proj, "place", "pin", "flush=top,base:top")  # h_usability: one mate per part, said
    assert code == 0 and out[0].endswith('replaced="concentric on base"'), out
    run(proj, "place", "pin", "concentric=top,base:20,10,0")
    assert Project.load(proj.dir).data["place"]["pin"]["mate"] == {
        "kind": "concentric", "on": "base", "a": {"near": [20.0, 10.0, 0.0]}, "b": "top"}


def test_a_mated_part_does_not_move_by_hand_and_clear_frees_it(proj, run):
    assert run(proj, "place", "lid", "flush=bottom,base:top")[0] == 0
    for move in ("pos=5,0,0", "at=5,0,0", "rot=0,0,30"):
        code, out, err = run(proj, "place", "lid", move)
        assert code == 1 and "held by a mate (flush on base)" in err[0] and "place lid --clear" in err[0], err
    code, out, _ = run(proj, "place", "lid", "--clear")
    assert code == 0 and out == ["cleared path=lid"]  # no local: the mated design does not say where the code puts it
    assert "place" not in Project.load(proj.dir).data or "lid" not in Project.load(proj.dir).data["place"]
    out = run(proj, "show", "lid")[1]
    assert row(out, "at").startswith("at pos=0,0,50 ") and row(out, "mate") is None
    assert run(proj, "place", "lid", "pos=5,0,0")[0] == 0  # free again


@pytest.mark.parametrize("args, says", [
    (["flush=bottom,base"], "FACE,OTHER:FACE"),
    (["flush=bottom,base:roof"], "top, bottom, +x"),
    (["flush=bottom,nobody:top"], "OTHER as a path of the design"),
    (["flush=bottom,lid:top"], "another part"),
    (["flush=bottom,pin:top"], "comes after it"),
    (["concentric=top,base:+x"], "no holes or shafts run along X"),
    (["concentric=top,base:top"], "the shape has no round hole or shaft"),  # the lid has no hole
    (["flush=bottom,base:top", "pos=1,2,3"], "a mate or a move, not both"),
    (["flush=bottom,base:top", "concentric=top,base:top"], "one mate for a part"),
    (["flush=bottom,base:top", "offset=far"], "a distance in mm"),
    (["offset=2"], "has none"),
])
def test_a_mate_that_cannot_hold_is_refused_and_nothing_is_saved(proj, run, args, says):
    code, out, err = run(proj, "place", "lid", *args)
    assert code == 2 and not out and says in err[0], err
    assert err[0].startswith("error code=bad_value")
    assert "place" not in Project.load(proj.dir).data or not Project.load(proj.dir).data["place"]


def test_a_jointed_part_is_not_mated(proj, run):
    code, _, err = run(proj, "place", "arm", "flush=bottom,base:top")
    assert code == 2 and "revolute joint" in err[0]


def test_a_face_that_goes_away_later_is_a_finding_with_a_hint(proj, run):
    assert run(proj, "place", "pin", "concentric=top,base:20,10,0")[0] == 0
    (proj.dir / "design.py").write_text(SRC.replace(" - Pos(20, 10, 0) * Cylinder(3, thickness)", ""))  # the hole is gone
    code, out, err = run(proj, "show", "pin")
    assert code == 1, (out, err)
    assert row(out, "mate").endswith("holds=false")
    bad = row(out, "error")
    assert "code=place.mate" in bad and "concentric on base does not hold" in bad and "no round hole or shaft" in bad
    assert "place pin --clear" in bad
    assert row(out, "at").startswith("at pos=10,0,0 ")  # where the code puts it
    assert 'mate="concentric on base, broken"' in row(run(proj, "tree")[1], "node path=pin")


def test_a_point_on_an_outer_face_is_kept_by_the_faces_name(proj, run):
    """A click gives a point; the name it stands for follows the face when the part grows."""
    code, out, err = run(proj, "place", "lid", "flush=3,-2,-2,base:10,5,5")
    assert code == 0 and out == ["mated path=lid kind=flush on=base face=bottom other_face=top"], (out, err)
    assert Project.load(proj.dir).data["place"]["lid"]["mate"] == {"kind": "flush", "on": "base", "a": "top", "b": "bottom"}
    assert run(proj, "set", "base.thickness=30")[0] == 0
    assert row(run(proj, "show", "lid")[1], "at").startswith("at pos=0,0,17 ")
    assert run(proj, "place", "lid", "offset=1.5")[0] == 0 and run(proj, "place", "lid", "offset=")[0] == 0
    assert "offset" not in Project.load(proj.dir).data["place"]["lid"]["mate"]
