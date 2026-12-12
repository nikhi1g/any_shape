"""Direct modeling: edits, the commands, and promotion to code."""
import json

import pytest

from anyshape.context import Ctx
from anyshape.direct import edit, ops
from anyshape.direct.code import code
from anyshape.project import Project


@pytest.fixture
def proj(tmp_path):
    p = Project(tmp_path, {"name": "t"})
    p.save()
    return p


def cmd(proj, verb, *argv):
    out, err = [], []
    ctx = Ctx(project_dir=str(proj.dir), out=out.append, err=err.append)
    mod = __import__(f"anyshape.commands.{verb}", fromlist=["run"])
    code_ = mod.run(list(argv), ctx)
    return code_, "\n".join(out), "\n".join(err)


# -- edit -------------------------------------------------------------------------------------
def test_ids_are_stable_and_never_reused(proj):
    edit.new(proj, "b", material="PETG")
    a = edit.add_op(proj, "b", "box", {"size": "40,20,5"})
    b = edit.add_op(proj, "b", "cylinder", {"d": 5, "h": 12, "hole": True})
    assert (a, b) == ("a1", "a2")
    edit.del_op(proj, "b", "a2")
    assert edit.add_op(proj, "b", "sphere", {"d": 3}) == "a3"
    edit.move_op(proj, "b", "a3", 0)
    assert [o["id"] for o in proj.data["shapes"]["b"]["ops"]] == ["a3", "a1"]
    edit.edit_op(proj, "b", "a1", {"size": [10, 10, 10], "pos": "1,2,3"})
    assert proj.data["shapes"]["b"]["ops"][1] == {"id": "a1", "op": "box", "size": [10, 10, 10], "pos": [1, 2, 3]}
    edit.edit_op(proj, "b", "a1", {"pos": None})
    assert "pos" not in proj.data["shapes"]["b"]["ops"][1]


def test_edit_errors_name_the_key_and_what_it_takes(proj):
    edit.new(proj, "b")
    cases = [
        (lambda: edit.add_op(proj, "b", "box", {"size": "1,2"}), "size", "3 numbers"),
        (lambda: edit.add_op(proj, "b", "cylinder", {"d": -1, "h": 2}), "d", "> 0"),
        (lambda: edit.add_op(proj, "b", "box", {"size": [1, 1, 1], "sise": 2}), "sise", "one of the keys"),
        (lambda: edit.add_op(proj, "x", "box", {}), "NAME", "b"),
        (lambda: edit.edit_op(proj, "b", "a9", {}), "ID", "op id"),
        (lambda: edit.new(proj, "b"), "NAME", "not used"),
        (lambda: edit.new(proj, "a b"), "NAME", "letters"),
        (lambda: edit.add_child(proj, "", "x", "shape:nope"), "NAME", "shape name"),
        (lambda: edit.remove_child(proj, "nope"), "PATH", "added by hand"),
        (lambda: edit.place(proj, "x", pos="1,2"), "pos", "3 numbers"),
    ]
    for fn, key, words in cases:
        with pytest.raises(ops.OpError) as e:
            fn()
        assert e.value.key == key and words in str(e.value), (key, str(e.value))
    assert proj.data["shapes"]["b"]["ops"] == []  # nothing half-written


def test_add_remove_place(proj):
    edit.new(proj, "b")
    edit.add_child(proj, "", "left", "shape:b", pos=[10, 0, 0], qty=2)
    edit.add_child(proj, "left", "inner", "design:knob", params={"d": 3})
    edit.place(proj, "left", rot=[0, 0, 90])
    edit.place(proj, "left/inner", pos=[1, 1, 1])
    assert proj.data["add"][""] == [{"name": "left", "use": "shape:b", "pos": [10, 0, 0], "qty": 2}]
    edit.remove_child(proj, "left")
    assert proj.data["add"] == {} and proj.data["place"] == {}


# -- commands ---------------------------------------------------------------------------------
def test_shape_commands_round_trip(proj):
    assert cmd(proj, "shape", "new", "bracket", "--material", "PETG", "--process", "fdm")[0] == 0
    c, out, _ = cmd(proj, "shape", "add", "bracket", "box", "size=40,20,5")
    assert c == 0 and "ok id=a1" in out and "volume_mm3=4000" in out
    c, out, _ = cmd(proj, "shape", "add", "bracket", "hole", "size=M5", "kind=counterbore", "pos=10,0,5")
    assert c == 0 and "id=a2" in out
    c, out, _ = cmd(proj, "shape", "add", "bracket", "fillet", "r=40")
    assert c == 1 and "direct.op" in out and "a3 fillet" in out  # saved, and the failure is named
    assert cmd(proj, "shape", "del", "bracket", "a3")[0] == 0
    c, out, err = cmd(proj, "shape", "add", "bracket", "box", "size=1,2")
    assert c == 2 and "size: expected 3 numbers" in err
    c, out, _ = cmd(proj, "shape", "show", "bracket")
    assert c == 0 and out.count("\nop ") == 2 and "material=PETG" in out
    assert "name=bracket ops=2" in cmd(proj, "shape", "list")[1]
    data = json.loads((proj.dir / "anyshape.json").read_text())
    assert [o["id"] for o in data["shapes"]["bracket"]["ops"]] == ["a1", "a2"]
    c, out, _ = cmd(proj, "shape", "ops")
    assert c == 0 and len(out.splitlines()) < 40
    assert cmd(proj, "shape", "rm", "bracket")[0] == 0
    assert Project.load(proj.dir).undo()  # removal is one undo step away
    assert "bracket" in Project.load(proj.dir).data["shapes"]


def test_add_remove_place_commands(proj):
    cmd(proj, "shape", "new", "b")
    c, _, err = cmd(proj, "add", "", "foot", "shape:b", "height=3")
    assert c == 2 and "height: expected no parameters" in err
    c, out, _ = cmd(proj, "add", "", "foot", "shape:b", "pos=0,0,5", "rot=0,0,45")
    assert c == 0 and "added path=foot use=shape:b" in out
    c, out, _ = cmd(proj, "place", "foot", "pos=1,2,3")
    assert c == 0 and "placed path=foot pos=1,2,3" in out
    assert cmd(proj, "place", "foot", "--clear")[0] == 0
    assert cmd(proj, "place", "foot", "--clear")[0] == 1
    assert cmd(proj, "place", "foot", "size=1")[0] == 2
    data = json.loads((proj.dir / "anyshape.json").read_text())
    assert data["add"][""][0] == {"name": "foot", "use": "shape:b", "pos": [0, 0, 5], "rot": [0, 0, 45]}
    c, out, _ = cmd(proj, "remove", "foot")
    assert c == 0 and "shapes=b" in out and cmd(proj, "remove", "foot")[0] == 2
    assert "b" not in Project.load(proj.dir).data["shapes"]  # the shape left with its last user
    c, _, err = cmd(proj, "place", "fot", "pos=1,2,3")
    assert c == 2 and "PATH: expected a path of the design" in err
    cmd(proj, "shape", "new", "b")
    cmd(proj, "add", "", "foot", "shape:b")
    c, _, err = cmd(proj, "add", "foot", "toe", "shape:b")
    assert c == 2 and "PARENT: expected an assembly" in err


# -- shape code -------------------------------------------------------------------------------
EVERYTHING = [
    {"id": "a1", "op": "box", "size": [40, 30, 6], "rot": [0, 0, 5]},
    {"id": "a2", "op": "cylinder", "d": 8, "h": 10, "pos": [12, 8, 6]},
    {"id": "a3", "op": "extrude", "plane": "XY", "offset": 6, "h": 4,
     "profile": [{"shape": "rect", "w": 12, "h": 10, "x": -10}, {"shape": "circle", "d": 4, "x": -10}]},
    {"id": "a4", "op": "fillet", "r": 1, "edges": "vertical"},
    {"id": "a5", "op": "hole", "size": "M4", "kind": "countersink", "pos": [10, -8, 6]},
    {"id": "a6", "op": "pattern", "of": ["a5"], "count": 2, "step": [-8, 0, 0]},
    {"id": "a7", "op": "revolve", "plane": "XZ", "angle": 180, "profile": [{"shape": "circle", "d": 3, "x": 25, "y": 3}]},
    {"id": "a8", "op": "chamfer", "d": 0.5, "edges": {"z": [-0.1, 0.1]}},
    {"id": "a9", "op": "wedge", "size": [10, 10, 5], "pos": [-15, -10, 6]},
    {"id": "a10", "op": "fillet", "r": 99},
]


def test_code_builds_the_same_body():
    spec = {"material": "PETG", "process": "fdm", "ops": EVERYTHING, "ports": {"top": {"pos": [0, 0, 6]}}}
    f = []
    body = ops.build(EVERYTHING, ".", f)
    assert len(f) == 1  # a10 fails, and promotion leaves it out with a comment
    src = code("my-bracket", spec)
    assert "@part(material='PETG', process='fdm')" in src and "def my_bracket(a1_width=P(40, 10, 160, 'mm')" in src and "# left out: a10" in src
    ns = {}
    exec(compile(src, "promoted.py", "exec"), ns)  # noqa: S102
    shape, ports = ns["my_bracket"].fn(**ns["my_bracket"].resolve({}))
    assert shape.volume == pytest.approx(body.volume, rel=1e-9) and body.volume > 7000
    assert "top" in ports


def test_shape_code_command(proj):
    cmd(proj, "shape", "new", "b")
    cmd(proj, "shape", "add", "b", "prism", "n=6", "d=20", "h=5")
    c, out, _ = cmd(proj, "shape", "code", "b")
    assert c == 0 and "RegularPolygon(10, 6)" in out and out.count("\n") < 20


def test_shape_set_port_and_face(proj):
    cmd(proj, "shape", "new", "b")
    cmd(proj, "shape", "add", "b", "box", "size=20,20,10")
    assert cmd(proj, "shape", "set", "b", "material=PLA", "color=#768390")[0] == 0
    assert cmd(proj, "shape", "set", "b", "weight=3")[0] == 2
    assert cmd(proj, "shape", "port", "b", "top", "pos=0,0,10")[0] == 0
    assert cmd(proj, "shape", "port", "b", "top", "pos=0,0,10", "size=1")[0] == 2
    data = json.loads((proj.dir / "anyshape.json").read_text())["shapes"]["b"]
    assert data["material"] == "PLA" and data["ports"] == {"top": {"pos": [0, 0, 10]}}
    assert cmd(proj, "shape", "port", "b", "top", "--clear")[0] == 0
    assert cmd(proj, "shape", "port", "b", "top", "--clear")[0] == 2
    found = None
    for i in range(6):
        c, out, _ = cmd(proj, "shape", "face", "b", str(i))
        assert c == 0 and out.startswith(f"plane face={i} origin=")
        if "normal=0,0,1" in out:
            found = out
    assert found and "origin=0,0,10" in found
    c, _, err = cmd(proj, "shape", "face", "b", "6")
    assert c == 2 and "0 to 5" in err


def test_the_window_argv_is_accepted(proj):
    """The exact argv the viewport sends (agreed with the view owner)."""
    plane = '{"origin":[0,0,20],"x":[1,0,0],"normal":[0,0,1]}'
    for argv in [("shape", "new", "w"),
                 ("shape", "add", "w", "box", "size=20,20,20", "pos=1,2,0", "rot=0,0,15"),
                 ("shape", "add", "w", "extrude", "plane=XY", "offset=0", "h=12.5",
                  'profile=[{"shape":"rect","w":40,"h":30,"x":-130,"y":-85}]'),
                 ("shape", "add", "w", "extrude", f"plane={plane}", "h=2", 'profile=[{"shape":"circle","d":6}]'),
                 ("shape", "edit", "w", "a1", "pos=3,3,0", "rot=0,0,30"),
                 ("add", "/", "w1", "shape:w", "pos=10,0,0", "rot=0,0,90")]:
        c, out, err = cmd(proj, argv[0], *argv[1:])
        assert c == 0, (argv, out, err)
    assert "added path=w1" in out
    c, out, _ = cmd(proj, "shape", "show", "w")
    line = next(x for x in out.splitlines() if x.startswith("op a3 "))
    assert line == ('op a3 extrude plane={"origin":[0,0,20],"x":[1,0,0],"normal":[0,0,1]} h=2 '
                    'profile=[{"shape":"circle","d":6}]')
    assert "op a1 box size=20,20,20 pos=3,3,0 rot=0,0,30" in out


def test_shape_cp_and_two_distance_chamfer(proj):
    cmd(proj, "shape", "new", "a")
    cmd(proj, "shape", "add", "a", "box", "size=20,20,10")
    assert cmd(proj, "shape", "cp", "a", "b")[0] == 0 and cmd(proj, "shape", "cp", "a", "b")[0] == 2
    c, out, _ = cmd(proj, "shape", "add", "b", "chamfer", "d=2", "d2=4", 'edges={"near":[[10,0,10]]}')
    assert c == 0 and "volume_mm3=3920" in out  # 20 long, a 2 x 4 triangle off one edge
    assert len(Project.load(proj.dir).data["shapes"]["a"]["ops"]) == 1


# -- found driving the examples ---------------------------------------------------------------
def test_a_used_shape_is_not_removed_and_remove_leaves_nothing_stale(proj):
    cmd(proj, "shape", "new", "b")
    cmd(proj, "shape", "add", "b", "box", "size=10,10,10")
    cmd(proj, "add", "", "foot", "shape:b")
    c, _, err = cmd(proj, "shape", "rm", "b")
    assert c == 2 and "first run: remove foot" in err and "hint" not in err
    proj = Project.load(proj.dir)
    proj.data["set"].update({"foot.h": 3, "foot/toe.d": 2, "footing.h": 1, "h": 9})
    proj.data["swap"].update({"foot/toe": "design:x"})
    proj.data["pose"].update({"foot": 10})
    proj.data["place"].update({"foot": {"pos": [1, 0, 0]}})
    proj.save()
    assert cmd(proj, "remove", "foot")[0] == 0
    data = json.loads((proj.dir / "anyshape.json").read_text())
    assert data["set"] == {"footing.h": 1, "h": 9} and data["swap"] == {} and data["pose"] == {}
    assert data["place"] == {} and data["add"] == {}
    assert "b" not in data["shapes"] and cmd(proj, "shape", "rm", "b")[0] == 2  # gone with its last user
    assert Project.load(proj.dir).undo()  # one step brings the child and its shape back
    data = json.loads((proj.dir / "anyshape.json").read_text())
    assert "b" in data["shapes"] and data["add"][""][0]["name"] == "foot"
    cmd(proj, "add", "", "hand", "shape:b")
    c, out, _ = cmd(proj, "remove", "foot")
    assert c == 0 and "shapes=" not in out  # another child still uses it: the shape stays
    c, out, _ = cmd(proj, "remove", "hand")
    assert c == 0 and "shapes=b" in out
    c, _, err = cmd(proj, "remove", "nope")
    assert c == 2 and "a child added by hand (there are none)" in err


def test_bad_indices_and_hints_name_what_to_run(proj):
    cmd(proj, "shape", "new", "b")
    cmd(proj, "shape", "add", "b", "box", "size=10,10,10")
    c, _, err = cmd(proj, "shape", "mv", "b", "a1", "x")
    assert c == 2 and "INDEX: expected a whole number, got 'x'" in err and "shape ops" not in err
    c, _, err = cmd(proj, "shape", "add", "b", "box", "size=1,1,1", "--at", "first")
    assert c == 2 and "INDEX" in err
    c, _, err = cmd(proj, "shape", "face", "b", "9")
    assert c == 2 and "shape face NAME lists" in err
    c, _, err = cmd(proj, "shape", "edit", "b", "a7", "size=1,1,1")
    assert c == 2 and "shape show NAME" in err


def test_shape_face_lists_flat_faces_largest_first(proj):
    cmd(proj, "shape", "new", "b")
    cmd(proj, "shape", "add", "b", "box", "size=40,20,10")
    cmd(proj, "shape", "add", "b", "cylinder", "d=6", "h=5", "pos=0,0,10")
    c, out, _ = cmd(proj, "shape", "face", "b")
    rows = out.splitlines()
    assert c == 0 and len(rows) == 7 and all(r.startswith("face n=") for r in rows)  # 6 box + the top cap
    assert "normal=0,0,-1 area_mm2=800" in rows[0]  # the bottom, whole
    n = int(rows[0].split()[1][2:])
    assert cmd(proj, "shape", "face", "b", str(n))[0] == 0


def test_show_prints_ids_as_edit_takes_them(proj):
    cmd(proj, "shape", "new", "b")
    cmd(proj, "shape", "add", "b", "box", "size=40,20,5")
    cmd(proj, "shape", "add", "b", "hole", "size=M3", "pos=-10,0,5")
    cmd(proj, "shape", "add", "b", "pattern", "of=a2", "count=3", "step=10,0,0")
    out = cmd(proj, "shape", "show", "b")[1]
    assert "op a3 pattern of=a2 count=3 step=10,0,0" in out


def test_place_says_where_the_node_ends_up(proj):
    cmd(proj, "shape", "new", "b")
    cmd(proj, "shape", "add", "b", "box", "size=10,10,10")
    cmd(proj, "add", "", "foot", "shape:b", "pos=0,-30,3")
    c, out, _ = cmd(proj, "place", "foot", "pos=0,-28,3", "rot=0,0,90")
    assert c == 0 and "local=30,-28,6" in out  # the move is applied on top of where add put it
    c, out, _ = cmd(proj, "place", "foot", "pos=1,0,0")
    assert c == 0 and "rot=0,0,90 local=31,0,3" in out  # pos replaced, rot kept
    c, out, _ = cmd(proj, "place", "foot", "--clear")
    assert c == 0 and out.startswith("cleared path=foot local=0,-30,3")


def test_promoted_code_has_no_dead_lines():
    src = code("b", {"ops": [{"id": "a1", "op": "sphere", "d": 10}]})
    assert "body = None" not in src and "BASE" not in src and "Align" not in src
    ns = {}
    exec(compile(src, "p.py", "exec"), ns)  # noqa: S102
    assert ns["b"].fn(**ns["b"].resolve({})).volume == pytest.approx(523.6, rel=1e-3)
    src = code("e", {"ops": [{"id": "a1", "op": "fillet", "r": 1}]})  # nothing builds: still valid code
    exec(compile(src, "e.py", "exec"), ns)  # noqa: S102
    assert ns["e"].fn(**ns["e"].resolve({})) is None


def test_add_checks_what_it_uses(proj):
    (proj.dir / "design.py").write_text(
        "from anyshape import P, part\n\n\n@part\ndef knob(d=P(5.0, 2, 10, 'mm')):\n"
        "    from build123d import Cylinder\n    return Cylinder(d / 2, 4)\n")
    c, out, _ = cmd(proj, "add", "", "k1", "design:knob", "d=4")
    assert c == 0 and "use=design:knob" in out
    c, _, err = cmd(proj, "add", "", "k2", "design:knob", "d=40")
    assert c == 2 and "d: expected a float from 2 to 10 mm, got 40" in err
    c, _, err = cmd(proj, "add", "", "k3", "design:knob", "e=1")
    assert c == 2 and "e: expected a parameter of design:knob: d" in err
    c, _, err = cmd(proj, "add", "", "k4", "design:knbo")
    assert c == 2 and "USE: expected a definition of the project, such as design:knob" in err
    c, out, _ = cmd(proj, "add", "", "s1", "catalog:mg996r")
    assert c == 0 and "use=mg996r" in out and "warn" not in out  # the tree's name for a key works too
    c, _, err = cmd(proj, "add", "", "s2", "mg996r", "size=enormous")
    assert c == 2 and "size" in err
    c, out, _ = cmd(proj, "add", "", "z1", "zip ties")
    assert c == 0 and "warn code=add.unresolved" in out and "source add" in out
    kids = json.loads((proj.dir / "anyshape.json").read_text())["add"][""]
    assert [k["name"] for k in kids] == ["k1", "s1", "z1"]


def test_add_errors_read_plainly(proj):
    cmd(proj, "shape", "new", "b")
    c, _, err = cmd(proj, "shape", "add", "b", "box")
    assert c == 2 and "box size: expected 3 numbers > 0 like 40,20,5; it is required" in err and "a1" not in err
    c, _, err = cmd(proj, "shape", "add", "b", "box", "size=1,2,3,4")
    assert "got '1,2,3,4'" in err
    c, _, err = cmd(proj, "shape", "add", "b", "extrude", "h=3", 'profile=[{"shape":"rect","w":10,"h":5')
    assert c == 2 and "profile: expected valid JSON" in err
    cmd(proj, "shape", "add", "b", "box", "size=10,10,10")
    c, _, err = cmd(proj, "shape", "edit", "b", "a1", "size=0,1,1")
    assert c == 2 and "a1 size: expected 3 numbers > 0" in err


def test_a_damaged_project_file_is_named_by_every_verb(tmp_path):
    (tmp_path / "anyshape.json").write_text('{"name": "x",,}')
    for verb, argv in [("shape", ["list"]), ("add", ["", "a", "shape:b"]), ("remove", ["a"]), ("place", ["a", "pos=1,2,3"])]:
        out, err = [], []
        c = __import__(f"anyshape.commands.{verb}", fromlist=["run"]).run(
            argv, Ctx(project_dir=str(tmp_path), out=out.append, err=err.append))
        assert c != 0 and "project.damaged" in "\n".join(err), (verb, err)


def test_damaged_shape_data_is_named_never_a_crash(proj):
    for bad in (None, 5, {"a": 1}):
        f = []
        assert ops.build(bad, ".", f) is None and f[0].code == "direct.op" and "expected a list of ops" in f[0].msg
        assert ops.fasteners(bad) == []
    proj.data["shapes"] = {"ok": {"ops": []}, "bad": "x", "worse": {"ops": "x"}}
    proj.save()
    c, out, _ = cmd(proj, "shape", "list")
    assert c == 0 and "name=bad damaged=true" in out and "name=worse damaged=true" in out and "name=ok ops=0" in out
    c, _, err = cmd(proj, "shape", "show", "worse")
    assert c == 2 and "damaged" in err
    proj.data["shapes"] = []
    proj.save()
    c, _, err = cmd(proj, "shape", "list")
    assert c == 2 and "shapes: expected an object of shapes" in err


def test_sizes_that_would_hang_are_refused_at_input(proj):
    import time
    cmd(proj, "shape", "new", "b")
    cmd(proj, "shape", "add", "b", "box", "size=10,10,10")
    t = time.time()
    for argv, words in [(["prism", "n=1000000", "d=10", "h=5"], "n: expected a whole number from 3 to 360"),
                        (["pattern", "of=a1", "count=100000", "step=1,0,0"], "count: expected a whole number from 2 to 1000"),
                        (["pattern", "count=100", "count2=100"], "count2: expected count x count2 up to 1000"),
                        (["text", "s=" + "x" * 500, "size=5", "h=1"], "s: expected text of 1 to 200 characters"),
                        (["import", "file=/nonexistent.step"], "file: expected a path inside the project"),
                        (["import", "file=../other/x.stl"], "file: expected a path inside the project"),
                        (["box", "size=NaN,1,1"], "size: expected 3 numbers > 0"),
                        (["cylinder", "d=Infinity", "h=1"], "d: expected a number")]:
        c, _, err = cmd(proj, "shape", "add", "b", *argv)
        assert c == 2 and words in err, (argv, err)
    assert time.time() - t < 10
    for verb, argv in [("place", ["x", "pos=NaN,0,0"]), ("add", ["", "y", "shape:b", "rot=0,Infinity,0"])]:
        if verb == "place":
            cmd(proj, "add", "", "x", "shape:b")
        c, _, err = cmd(proj, verb, *argv)
        assert c == 2 and "expected 3 numbers" in err, (verb, err)
    (proj.dir / "design.py").write_text("from anyshape import P, part\n\n\n@part\ndef k(d=P(5.0, 2, 10)):\n"
                                        "    from build123d import Box\n    return Box(d, d, d)\n")
    c, _, err = cmd(proj, "add", "", "k1", "design:k", "d=NaN")
    assert c == 2 and "d: expected" in err
    c, _, err = cmd(proj, "add", "", "z1", "some loose thing", "w=NaN")
    assert c == 2 and "w: expected a finite number" in err
    c, _, err = cmd(proj, "add", "", "z2", "some loose thing", "w=1e308")
    assert c == 2 and "within 1e+06" in err
    assert json.loads((proj.dir / "anyshape.json").read_text())["shapes"]["b"]["ops"][1:] == []


def test_place_at_puts_a_coded_node_where_it_is_asked(proj):
    (proj.dir / "design.py").write_text(
        "from anyshape import Assembly, assembly, part\nfrom build123d import Pos, Rot\n\n\n@part\ndef blk():\n"
        "    from build123d import Box\n    return Box(10, 4, 2)\n\n\n@assembly\ndef main():\n    a = Assembly()\n"
        "    a.add('battery', blk(), at=Pos(835.8, 0, 214) * Rot(0, 0, 90))\n    return a\n")
    proj.data["root"] = "design:main"
    proj.save()
    c, out, _ = cmd(proj, "place", "battery", "at=835.8,0,190")
    assert c == 0 and "local=835.8,0,190" in out, out  # the code's turn is kept
    c, out, _ = cmd(proj, "place", "battery", "at=835.8,0,190", "rot=0,0,90")
    assert c == 0 and "local=835.8,0,190" in out and "rot=0,0,0" in out, out  # already turned 90: no extra turn
    c, out, _ = cmd(proj, "place", "battery", "at=0,0,0", "rot=0,0,0")
    assert c == 0 and "local=0,0,0" in out and "rot=0,0,-90" in out, out
    c, _, err = cmd(proj, "place", "battery", "at=1,2,3", "pos=1,2,3")
    assert c == 2 and "not both" in err
    from anyshape.core import build
    d = build(Project.load(proj.dir))
    assert [round(x, 6) for x in d.node("battery").local] == pytest.approx(
        [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], abs=1e-6)


def test_deleting_a_repeated_op_names_its_repeaters(proj):
    cmd(proj, "shape", "new", "b")
    cmd(proj, "shape", "add", "b", "box", "size=40,20,5")
    cmd(proj, "shape", "add", "b", "hole", "size=M3", "pos=-10,0,5")
    cmd(proj, "shape", "add", "b", "pattern", "of=a2", "count=2", "step=20,0,0")
    c, out, _ = cmd(proj, "shape", "del", "b", "a2")
    assert c == 1 and 'hint="a3 repeated it; edit their of= or delete them too"' in out and "a3 pattern" in out
    c, out, _ = cmd(proj, "shape", "add", "b", "hole", "size=M3", "pos=10,0,5")
    cmd(proj, "shape", "add", "b", "mirror", "of=a4", "plane=YZ")
    c, out, _ = cmd(proj, "shape", "mv", "b", "a5", "1")
    assert 'hint="a5 repeats a4 placed after it; move it back, or move them"' in out


def test_numbers_past_a_kilometre_are_refused(proj):
    cmd(proj, "shape", "new", "b")
    c, _, err = cmd(proj, "add", "", "m1", "shape:b", "pos=1e308,0,0")
    assert c == 2 and "pos: expected 3 numbers like 10,10,10, within 1e+06" in err
    c, _, err = cmd(proj, "shape", "add", "b", "box", "size=1e7,1,1")
    assert c == 2 and "within 1e+06" in err
    cmd(proj, "add", "", "m1", "shape:b")
    c, _, err = cmd(proj, "place", "m1", "rot=1e9,0,0")
    assert c == 2 and "within" in err


def test_faces_of_an_empty_shape_say_so(proj):
    cmd(proj, "shape", "new", "e")
    c, out, err = cmd(proj, "shape", "face", "e")
    assert c == 1 and "e has no body yet" in err and out == ""
