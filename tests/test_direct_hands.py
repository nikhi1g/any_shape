"""Handling parts by hand from the command line: holes, duplicate, drop, align, group, lock."""
import json

import pytest

from anyshape.context import Ctx
from anyshape.project import Project


@pytest.fixture
def proj(tmp_path):
    p = Project(tmp_path, {"name": "t", "budget_usd": 100})
    p.save()
    return p


def cmd(proj, verb, *argv):
    out, err = [], []
    ctx = Ctx(project_dir=str(proj.dir), out=out.append, err=err.append)
    mod = __import__(f"anyshape.commands.{verb}", fromlist=["run"])
    code = mod.run(list(argv), ctx)
    return code, "\n".join(out), "\n".join(err)


def ok(proj, verb, *argv):
    code, out, err = cmd(proj, verb, *argv)
    assert code == 0, (verb, argv, out, err)
    return out


def box(proj, name, size="20,20,20", pos="0,0,0", parent="", *more, **meta):
    """A hand shape NAME of one box, used once as PARENT/NAME."""
    ok(proj, "shape", "new", name, "--material", meta.get("material", "PETG"), "--process", "fdm")
    ok(proj, "shape", "add", name, "box", f"size={size}", *more)
    ok(proj, "add", parent, name, f"shape:{name}", f"pos={pos}")


def design(proj):
    return Ctx(project_dir=str(proj.dir)).design()


def data(proj):
    return Project.load(proj.dir).data


def steps(proj):
    return len([r for r in ok(proj, "undo", "--list", "200").splitlines() if r.startswith("undo")])


def bbox(d, path):
    return [round(x, 3) for x in d.node(path).props["bbox"]]


# -- a whole shape as a hole ------------------------------------------------------------------
def test_a_hole_is_carried_as_a_part_and_is_not_matter(proj):
    box(proj, "solid")
    box(proj, "cut", "10,10,40", "0,0,-10")
    before = design(proj).root.props
    out = ok(proj, "shape", "set", "cut", "hole=true")
    assert "hole=true" in out and data(proj)["shapes"]["cut"]["hole"] is True
    d = design(proj)
    n = d.node("cut")
    assert n.kind == "hole" and n.shape_key and n.props.get("mass_g") is None
    assert n.to_dict()["hole"] is True and "hole" not in d.node("solid").to_dict()
    assert d.root.props["mass_g"] == pytest.approx(d.node("solid").props["mass_g"]) and d.root.props["parts"] == 1
    assert before["mass_g"] > d.root.props["mass_g"]
    bill = ok(proj, "bom")
    assert "solid" in bill and "cut" not in bill
    found = cmd(proj, "check", "--all")[1]
    assert "clash" not in "".join(r for r in found.splitlines() if "cut" in r) and "path=cut" not in found
    ok(proj, "export", "--stl")
    assert [f.name for f in (proj.dir / "out" / "stl").glob("*cut*")] == []
    code, _, err = cmd(proj, "export", "cut", "--stl")
    assert code and "is a hole" in err
    ok(proj, "shape", "set", "cut", "hole=false")  # a solid again, with its material
    assert "hole" not in data(proj)["shapes"]["cut"]
    assert design(proj).root.props["mass_g"] == pytest.approx(before["mass_g"])


def test_a_hole_moves_like_a_part_and_hole_takes_true_or_false(proj):
    box(proj, "cut")
    ok(proj, "shape", "set", "cut", "hole=true")
    ok(proj, "place", "cut", "pos=5,0,0")
    assert bbox(design(proj), "cut")[0] == -5
    code, _, err = cmd(proj, "shape", "set", "cut", "hole=maybe")
    assert code == 2 and "true or false" in err
    assert cmd(proj, "shape", "set", "cut", "holes=true")[0] == 2


def test_a_hole_is_drawn_see_through(proj):
    box(proj, "solid")
    box(proj, "cut", "10,10,40", "0,0,-10")
    ok(proj, "shape", "set", "cut", "hole=true")
    ok(proj, "render", "--view", "iso", "--size", "200x150")
    ok(proj, "render", "--view", "iso", "--size", "200x150", "--explode", "1")
    for more in ([], ["--children"]):  # the part pictures of a report
        ok(proj, "render", "--thumbs", *more)
    assert [f.name for f in (proj.dir / "out").rglob("thumbs/*.png")] == ["t-solid.png"]


# -- duplicate --------------------------------------------------------------------------------
def test_duplicate_copies_the_shape_and_stands_beside(proj):
    box(proj, "boss", "20,10,5", "3,0,0")
    ok(proj, "place", "boss", "pos=0,4,0", "rot=0,0,90")
    n = steps(proj)
    out = ok(proj, "duplicate", "boss")
    assert "duplicated path=boss-2 from=boss" in out and steps(proj) == n + 1
    d = design(proj)
    a, b = bbox(d, "boss"), bbox(d, "boss-2")
    assert b[0] - a[3] == 1 and a[1:3] == b[1:3] and a[4:] == b[4:]  # turned: its width along x is 10
    assert b[3] - b[0] == 10
    ok(proj, "shape", "edit", "boss-2", "a1", "size=50,50,50")  # its own shape
    assert bbox(design(proj), "boss") == a
    assert "path=boss-3" in ok(proj, "duplicate", "boss-2", "pos=100,0,0")
    assert design(proj).node("boss-3").local[3] == 100
    ok(proj, "remove", "boss-2")
    assert sorted(data(proj)["shapes"]) == ["boss", "boss-3"]


def test_duplicate_keeps_use_and_parameters(proj):
    (proj.dir / "parts.py").write_text(
        "from anyshape import *\n@part\ndef knob(d=P(10, 2, 40, 'mm')):\n    from build123d import Cylinder\n    return Cylinder(d / 2, 5)\n"
        "@assembly\ndef rig():\n    a = Assembly()\n    a.add('k', knob())\n    return a\n")
    ok(proj, "add", "", "knob", "parts:knob", "d=12")
    ok(proj, "add", "", "rig", "parts:rig")
    ok(proj, "shape", "new", "tab")
    ok(proj, "shape", "add", "tab", "box", "size=4,4,4")
    ok(proj, "add", "rig", "tab", "shape:tab", "pos=0,9,0")
    ok(proj, "set", "knob.d=20", "rig/k.d=8")
    ok(proj, "duplicate", "knob")
    ok(proj, "duplicate", "rig")
    d = design(proj)
    assert d.node("knob-2").definition == "parts:knob" and d.node("knob-2").params["d"] == 20
    assert d.node("rig-2/k").params["d"] == 8 and d.node("rig-2/tab").definition == "shape:tab-2"
    assert data(proj)["shapes"].keys() == {"tab", "tab-2"}
    code, _, err = cmd(proj, "duplicate", "rig/k")
    assert code == 2 and "comes from code" in err and "swap rig/k" in err


def test_duplicate_misuse(proj):
    box(proj, "boss")
    n = steps(proj)
    for argv in ([], ["nope"], [""], ["boss", "at=1,2,3"], ["boss", "pos=1,2"], ["boss", "pos=1,2,3", "x"]):
        code, out, err = cmd(proj, "duplicate", *argv)
        assert code == 2 and "hint=" in err or "expected" in err, argv
        assert code == 2 and not out
    assert steps(proj) == n


# -- drop and align ---------------------------------------------------------------------------
def test_drop_rests_turned_and_nested_parts_on_the_ground(proj):
    box(proj, "a", "20,20,20", "0,0,35")
    box(proj, "b", "20,20,20", "50,0,-7")
    ok(proj, "place", "a", "pos=0,0,0", "rot=45,0,0")
    n = steps(proj)
    out = ok(proj, "drop", "a", "b")
    assert out.count("dropped path=") == 2 and steps(proj) == n + 1
    d = design(proj)
    assert bbox(d, "a")[2] == 0 and bbox(d, "b")[2] == 0 and d.node("b").local[3] == 50
    ok(proj, "drop", "a")  # already there: nothing to save
    assert steps(proj) == n + 1
    assert cmd(proj, "drop")[0] == 2 and cmd(proj, "drop", "nope")[0] == 2 and cmd(proj, "drop", "/")[0] == 2


def test_align_by_boxes_pinned_or_to_all(proj):
    box(proj, "a", "20,20,20", "0,0,0")
    box(proj, "b", "10,10,10", "50,30,4")
    n = steps(proj)
    ok(proj, "align", "a", "b", "x=mid", "y=max", "z=min", "to=a")
    d = design(proj)
    assert steps(proj) == n + 1
    assert bbox(d, "a") == [-10, -10, 0, 10, 10, 20] and bbox(d, "b") == [-5, 0, 0, 5, 10, 10]
    ok(proj, "place", "b", "at=50,0,0")
    ok(proj, "align", "a", "b", "x=min")  # the box of both starts at a's side
    assert bbox(design(proj), "b")[0] == -10
    ok(proj, "align", "b", "to=a", "x=max")
    assert bbox(design(proj), "b")[3] == 10


def test_align_misuse(proj):
    box(proj, "a")
    box(proj, "b")
    for argv in ([], ["a", "b"], ["a", "x=mid"], ["a", "b", "x=left"], ["a", "b", "w=mid"], ["a", "b", "to=a"],
                 ["a", "nope", "x=mid"], ["x=mid"]):
        assert cmd(proj, "align", *argv)[0] == 2, argv


def test_a_mated_part_does_not_move_by_hand(proj):
    box(proj, "a")
    box(proj, "b", "10,10,10", "40,0,50")
    ok(proj, "place", "b", "flush=bottom,a:top")
    code, _, err = cmd(proj, "drop", "b")
    assert code == 2 and "mate" in err and "--clear" in err
    assert cmd(proj, "align", "a", "b", "x=max")[0] in (0, 2)
    ok(proj, "align", "a", "x=mid", "to=b")  # the pinned part may be a mated one


# -- group and ungroup ------------------------------------------------------------------------
def volume(proj, path):
    return design(proj).node(path).props["volume_mm3"]


def test_a_hole_cuts_once_grouped_and_ungroup_gives_all_back(proj):
    box(proj, "red", "20,20,20", "0,0,0")
    box(proj, "grey", "20,20,20", "8,0,0")  # pictures 55 and 56: a hole box over a solid one
    ok(proj, "shape", "set", "grey", "hole=true")
    before, n = data(proj), steps(proj)
    out = ok(proj, "group", "grey", "red")
    assert "grouped path=group" in out and "holes=grey" in out and steps(proj) == n + 1
    d = design(proj)
    assert [c.path for c in d.root.children] == ["group"] and d.node("group").kind == "made"
    assert volume(proj, "group") == pytest.approx(8 * 20 * 20) and bbox(d, "group") == [-10, -10, 0, -2, 10, 20]
    assert d.node("group").to_dict()["meta"]["group"] is True and d.node("group").material == "PETG"
    assert d.node("group").props["mass_g"] > 0 and "group" in ok(proj, "bom")
    out = ok(proj, "ungroup", "group")
    assert "ungrouped path=red" in out and "ungrouped path=grey" in out and steps(proj) == n + 2
    assert data(proj)["shapes"] == before["shapes"] and data(proj)["add"] == before["add"]
    ok(proj, "undo")
    assert volume(proj, "group") == pytest.approx(3200)


def test_a_members_own_hole_cuts_only_that_member(proj):
    box(proj, "a", "20,20,10")
    ok(proj, "shape", "add", "a", "cylinder", "d=6", "h=10", "hole=true")
    box(proj, "b", "4,4,10")  # stands in a's hole: joined after a is whole, it stays whole
    ok(proj, "group", "a", "b", "name=c")
    assert volume(proj, "c") == pytest.approx(4000 - 3.14159265 * 9 * 10 + 160, rel=1e-6)


def test_ungroup_after_the_group_moved_and_turned(proj):
    box(proj, "a", "20,10,10", "0,0,0")
    box(proj, "b", "10,10,10", "15,0,0")
    ok(proj, "place", "b", "pos=0,0,2", "rot=90,0,0")
    was = design(proj)
    ok(proj, "group", "a", "b", "name=g")
    ok(proj, "place", "g", "pos=5,6,7", "rot=0,0,90")
    from anyshape.core import frames as F
    move = F.from_place({"pos": [5, 6, 7], "rot": [0, 0, 90]})
    ok(proj, "ungroup", "g")
    d = design(proj)
    for p in ("a", "b"):
        assert F.close(d.node(p).local, F.mul(move, was.node(p).local), 1e-5), p
    assert data(proj)["place"] == {}


def test_groups_nest_share_and_free(proj):
    for i, nm in enumerate("abc"):
        box(proj, nm, "10,10,10", f"{i * 10},0,0")
    ok(proj, "group", "a", "b", "name=ab")
    ok(proj, "group", "ab", "c", "name=abc")
    assert volume(proj, "abc") == pytest.approx(3000)
    ok(proj, "shape", "edit", "a", "a1", "size=10,10,20")  # a member's change reaches the group
    assert volume(proj, "abc") == pytest.approx(4000)
    code, _, err = cmd(proj, "shape", "rm", "a")
    assert code == 2 and "shape del ab a1" in err
    ok(proj, "duplicate", "abc")  # all the way down: an edit of one leaves the other
    ok(proj, "shape", "edit", "a", "a1", "size=10,10,10")
    assert volume(proj, "abc") == pytest.approx(3000) and volume(proj, "abc-2") == pytest.approx(4000)
    out = ok(proj, "remove", "abc")
    assert set(data(proj)["shapes"]) == {"a-2", "b-2", "c-2", "ab-2", "abc-2"} and "shapes=abc,ab,c,a,b" in out
    ok(proj, "ungroup", "abc-2")
    assert {c.name for c in design(proj).root.children} == {"ab", "c"}


def test_holes_alone_make_a_hole(proj):
    box(proj, "a", "10,10,10")
    box(proj, "b", "10,10,10", "10,0,0")
    for x in "ab":
        ok(proj, "shape", "set", x, "hole=true")
    assert "hole=true" in ok(proj, "group", "a", "b", "name=slot")
    assert design(proj).node("slot").kind == "hole"
    box(proj, "plate", "60,60,5")
    ok(proj, "group", "plate", "slot", "name=p")
    assert volume(proj, "p") == pytest.approx(60 * 60 * 5 - 20 * 10 * 5)
    ok(proj, "ungroup", "p")
    ok(proj, "ungroup", "slot")
    assert design(proj).node("a").kind == design(proj).node("b").kind == "hole"


def test_mates_inside_a_group_come_back_and_outside_ones_refuse(proj):
    box(proj, "a", "20,20,10")
    box(proj, "b", "10,10,10", "40,0,50")
    ok(proj, "place", "b", "flush=bottom,a:top")
    box(proj, "c", "5,5,5", "40,0,50")
    ok(proj, "place", "c", "flush=bottom,a:top")
    code, _, err = cmd(proj, "group", "a", "b")
    assert code == 2 and "c is held to" in err
    ok(proj, "place", "c", "--clear")
    was = bbox(design(proj), "b")
    ok(proj, "group", "a", "b")
    ok(proj, "ungroup", "group")
    assert bbox(design(proj), "b") == was and data(proj)["place"]["b"]["mate"]["on"] == "a"


def test_group_misuse(proj):
    box(proj, "a")
    box(proj, "b", "5,5,5", "30,0,0")
    ok(proj, "add", "", "ball", "608ZZ")
    n = steps(proj)
    for argv in ([], ["a"], ["a", "a"], ["a", "nope"], ["a", "ball"], ["a", "b", "name=a"], ["a", "b", "name=x y"],
                 ["a", "b", "as=c"], ["a", "/"]):
        code, _, err = cmd(proj, "group", *argv)
        assert code == 2 and "code=" in err, argv
    for argv in ([], ["a"], ["nope"], ["a", "b"]):
        assert cmd(proj, "ungroup", *argv)[0] == 2, argv
    assert steps(proj) == n


def test_the_shape_op_by_hand_refuses_itself_and_unknown_names(proj):
    box(proj, "a", "10,10,10")
    ok(proj, "shape", "new", "two")
    ok(proj, "shape", "add", "two", "shape", "use=a")
    ok(proj, "shape", "add", "two", "shape", "use=a", "pos=10,0,0")
    ok(proj, "shape", "add", "two", "pattern", "of=a2", "count=3", "step=10,0,0")
    assert "volume_mm3=4000" in ok(proj, "shape", "show", "two")
    assert "shape" in ok(proj, "shape", "ops")
    for use in ("nope", "two"):
        code, _, err = cmd(proj, "shape", "add", "two", "shape", f"use={use}")
        assert code == 2 and "use" in err
    assert cmd(proj, "shape", "add", "a", "shape", "use=two")[0] == 2  # two holds a
    assert cmd(proj, "shape", "add", "two", "box", "size=1,1,1", "_ops=[]")[0] == 2
    p = Project.load(proj.dir)  # edited by hand into a ring: a finding by name, never a hang
    p.data["shapes"]["a"]["ops"].append({"id": "a9", "op": "shape", "use": "two"})
    p.save()
    d = design(proj)
    assert any(f.code == "direct.op" and "does not hold" in f.msg for f in d.findings)


def test_a_groups_code_builds_the_same_body(proj):
    box(proj, "a", "20,20,10")
    ok(proj, "shape", "add", "a", "cylinder", "d=6", "h=10", "hole=true")
    box(proj, "b", "4,4,10")
    box(proj, "cut", "40,2,40", "0,8,0")
    ok(proj, "shape", "set", "cut", "hole=true")
    ok(proj, "group", "a", "b", "cut", "name=g")
    ns = {}
    exec(ok(proj, "shape", "code", "g"), ns)  # noqa: S102 - the tool's own output
    body = ns["g"]().definition.fn()
    assert (body[0] if isinstance(body, tuple) else body).volume == pytest.approx(volume(proj, "g"), rel=1e-9)


def test_a_groups_holes_call_for_screws(proj):
    box(proj, "a", "40,20,5")
    ok(proj, "shape", "add", "a", "hole", "size=M3", "kind=counterbore", "pos=10,0,5")
    box(proj, "b", "10,10,10", "25,0,0")
    n = [r for r in ok(proj, "bom").splitlines() if "m3" in r.lower()]
    ok(proj, "group", "a", "b")
    assert len([r for r in ok(proj, "bom").splitlines() if "m3" in r.lower()]) == len(n) > 0


# -- lock and unlock --------------------------------------------------------------------------
def test_a_locked_part_refuses_hand_edits_and_says_how_to_unlock(proj):
    box(proj, "a", "20,20,20", "0,0,5")
    box(proj, "b", "5,5,5", "40,0,5")
    n = steps(proj)
    assert "locked path=a" in ok(proj, "lock", "a") and steps(proj) == n + 1
    assert data(proj)["locked"] == ["a"]
    d = design(proj)
    assert d.node("a").to_dict()["locked"] is True and "locked" not in d.node("b").to_dict()
    for verb, *argv in (("place", "a", "pos=1,0,0"), ("place", "a", "at=1,0,0"), ("place", "a", "--clear"), ("remove", "a"),
                        ("shape", "edit", "a", "a1", "size=1,1,1"), ("shape", "add", "a", "box", "size=1,1,1"),
                        ("shape", "del", "a", "a1"), ("shape", "set", "a", "hole=true"), ("drop", "a"), ("drop", "b", "a"),
                        ("align", "a", "b", "x=mid", "to=b"), ("group", "a", "b")):
        code, _, err = cmd(proj, verb, *argv)
        assert code == 2 and "locked" in err and "anyshape unlock a" in err, (verb, argv, err)
    assert steps(proj) == n + 1
    ok(proj, "align", "a", "b", "x=mid", "to=a")  # others may come to it
    ok(proj, "shape", "edit", "b", "a1", "size=6,6,6")
    ok(proj, "duplicate", "a")
    assert "locked" not in design(proj).node("a-2").to_dict()
    assert "unlocked path=a" in ok(proj, "unlock", "a")
    ok(proj, "place", "a", "pos=1,0,0")
    ok(proj, "remove", "a")
    assert data(proj)["locked"] == []


def test_a_locked_part_refuses_swap_and_set(proj):
    (proj.dir / "parts.py").write_text(
        "from anyshape import *\n@part\ndef knob(d=P(10, 2, 40, 'mm')):\n    from build123d import Cylinder\n    return Cylinder(d / 2, 5)\n"
        "@assembly\ndef rig(w=5.0):\n    a = Assembly()\n    a.add('k', knob())\n    return a\n")
    ok(proj, "add", "", "rig", "parts:rig")
    ok(proj, "add", "", "free", "parts:knob")
    ok(proj, "set", "rig/k.d=12")
    ok(proj, "lock", "rig/k")
    n, was = steps(proj), data(proj)
    for verb, *argv in (("set", "rig/k.d=20"), ("set", "free.d=20", "rig/k.d=20"), ("unset", "rig/k.d"), ("unset", "rig/k.*"),
                        ("swap", "rig/k", "608ZZ"), ("swap", "rig/k", "--clear"), ("swap", "rig", "parts:knob")):
        code, out, err = cmd(proj, verb, *argv)
        assert code == 2 and not out and "expected a part that is not locked" in err and "anyshape unlock rig/k" in err, (verb, argv, err)
    assert steps(proj) == n and data(proj) == was
    ok(proj, "set", "free.d=20", "rig.w=6")  # the rest of the design still changes
    ok(proj, "unlock", "rig/k")
    ok(proj, "set", "rig/k.d=20")
    ok(proj, "swap", "rig/k", "608ZZ")


def test_a_lock_holds_for_groups_and_assemblies(proj):
    (proj.dir / "parts.py").write_text("from anyshape import *\n@assembly\ndef rig():\n    return Assembly()\n")
    ok(proj, "add", "", "rig", "parts:rig")
    box(proj, "a", "10,10,10", parent="rig")
    box(proj, "b", "10,10,10", "10,0,0", parent="rig")
    ok(proj, "lock", "rig")
    assert design(proj).node("rig/a").locked
    code, _, err = cmd(proj, "place", "rig/a", "pos=1,0,0")
    assert code == 2 and "anyshape unlock rig" in err
    code, _, err = cmd(proj, "unlock", "rig/a")
    assert code == 2 and "anyshape unlock rig" in err
    ok(proj, "unlock", "rig")
    ok(proj, "group", "rig/a", "rig/b", "name=g")
    ok(proj, "lock", "rig/g")
    assert cmd(proj, "ungroup", "rig/g")[0] == 2 and cmd(proj, "shape", "edit", "a", "a1", "size=1,1,1")[0] == 2
    assert cmd(proj, "remove", "rig")[0] == 2  # it holds a locked part
    ok(proj, "lock", "rig/g")  # again: no change, no step
    assert data(proj)["locked"] == ["rig/g"]
    for argv in ([], ["nope"], [""]):
        assert cmd(proj, "lock", *argv)[0] == 2 and cmd(proj, "unlock", *argv)[0] == 2


def test_every_hand_verb_has_help(capsys):
    from anyshape import cli
    for verb in ("duplicate", "drop", "align", "group", "ungroup", "lock", "unlock", "shape"):
        assert cli.main(["--no-daemon", verb, "--help"]) == 0
        assert f"usage: anyshape {verb} " in capsys.readouterr().out


def test_a_groups_drawing_calls_out_its_members_threads(proj):
    box(proj, "a", "40,20,10")
    ok(proj, "shape", "add", "a", "hole", "size=M4", "kind=tap", "pos=10,0,10")
    box(proj, "b", "10,10,10", "0,40,0")
    ok(proj, "place", "a", "pos=0,0,0", "rot=0,90,0")  # turned: the hole runs along x in the group
    ok(proj, "group", "a", "b", "name=g")
    from anyshape.direct import edit, ops
    (h,) = ops.drilled(edit.whole(Project.load(proj.dir), "g")["ops"])
    assert h["dir"] == [-1, 0, 0]
    ok(proj, "draw", "g", "--svg")
    assert "M4" in next((proj.dir / "out" / "drawings").glob("*g.svg")).read_text()


def test_a_hole_that_misses_is_named(proj):
    box(proj, "a")
    box(proj, "far", "5,5,5", "100,0,0")
    ok(proj, "shape", "set", "far", "hole=true")
    code, out, _ = cmd(proj, "group", "a", "far")
    assert code == 1 and "shape far: the cut misses" in out
    ok(proj, "ungroup", "group")
    assert design(proj).node("far").kind == "hole"


@pytest.mark.parametrize("seed", range(8))
def test_random_groups_come_back_where_they_were(proj, seed):
    """Boxes at random turns, some holes, some moved by `place`, grouped (and grouped again): every
    member comes back by name, kind and box, and no shape is left over."""
    import random

    from anyshape.direct import arrange
    r = random.Random(seed)
    names = [f"s{i}" for i in range(4)]
    for i, n in enumerate(names):
        box(proj, n, ",".join(str(r.randint(5, 20)) for _ in "xyz"), ",".join(f"{r.uniform(-9, 9):.4f}" for _ in "xyz"))
        ok(proj, "place", n, "pos=1.5,0,2", f"rot={r.uniform(-180, 180):.3f},{r.choice([0, 90])},{r.uniform(-90, 90):.3f}")
        if i and r.random() < 0.4:
            ok(proj, "shape", "set", n, "hole=true")

    def seen():
        d = design(proj)
        return {c.path: (c.kind, arrange.box(d, c)) for c in d.root.children}
    was = seen()
    pick = r.sample(names, 3)
    cmd(proj, "group", *pick, "name=g")  # a hole may miss: a finding, and the group is made
    cmd(proj, "group", "g", *(n for n in names if n not in pick), "name=gg")
    ok(proj, "ungroup", "gg")
    ok(proj, "ungroup", "g")
    now = seen()
    assert {k: v[0] for k, v in now.items()} == {k: v[0] for k, v in was.items()} and set(data(proj)["shapes"]) == set(names)
    for k in was:
        assert now[k][1] == pytest.approx(was[k][1], abs=2e-4), k
