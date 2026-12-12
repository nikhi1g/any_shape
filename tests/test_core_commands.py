"""core verbs: show, set, unset, swap, pose, config, driven headless through `run(argv, ctx)`."""
from __future__ import annotations

import json

import pytest

SRC = '''
from anyshape import Assembly, P, assembly, part, revolute


@part(material="PETG", process="fdm")
def block(w=P(20.0, 5, 100, "mm", "width"), finish=P("matte", choices=("matte", "gloss"))):
    "A block with a top port."
    from build123d import Box, Pos, Align
    return Box(w, w, 10, align=(Align.CENTER, Align.CENTER, Align.MIN)), {"top": Pos(0, 0, 10)}


@part
def knob(d=12.0):
    from build123d import Cylinder
    return Cylinder(d / 2, 8)


@assembly
def main(height=P(10.0, 1, 50)):
    a = Assembly()
    b = a.add("base", block())
    a.add("arm", block(w=8), at=b["top"], joint=revolute(-45, 45))
    return a
'''


@pytest.fixture
def proj(make_project):
    return make_project({"design.py": SRC}, root="design:main")


def saved(proj):
    return json.loads((proj.dir / "anyshape.json").read_text())


def test_show(proj, run, parse):
    code, out, err = run(proj, "show", "base")
    assert code == 0, err
    r = {x["_"]: x for x in parse(out)}
    assert r["node"]["definition"] == "design:block" and r["node"]["material"] == "PETG"
    assert r["doc"]["text"] == "A block with a top port."
    assert r["port"]["name"] == "top" and r["port"]["at"] == "0,0,10"
    w = [x for x in parse(out) if x["_"] == "param" and x["name"] == "w"][0]
    assert (w["lo"], w["hi"], w["unit"], w["value"]) == ("5", "100", "mm", "20")
    code, out, _ = run(proj, "show", "arm")
    assert [x for x in parse(out) if x["_"] == "joint"][0]["lo"] == "-45"
    code, out, _ = run(proj, "show", "/")
    assert [x["name"] for x in parse(out) if x["_"] == "child"] == ["base", "arm"]
    assert not [x for x in parse(out) if x["_"] == "at"]  # the root's frame is the origin: not said
    code, _, err = run(proj, "show", "bse")
    assert code == 2 and "did you mean base" in err[0]


def test_set_validates_and_hints_the_range(proj, run, parse):
    code, out, err = run(proj, "set", "base.w=30", ".height=12")
    assert code == 0, err
    assert [(x["target"], x["value"]) for x in parse(out) if x["_"] == "set"] == [
        ("base.w", "30"), (".height", "12")]
    assert saved(proj)["set"] == {"base.w": 30.0, ".height": 12.0}
    code, out, err = run(proj, "set", "base.w=500")
    assert code == 2 and 'msg="base.w: 500 mm is above the maximum, 100 mm" hint="a number from 5 to 100 mm"' in err[0]
    code, out, err = run(proj, "set", ".height=0.5")
    assert code == 2 and 'msg="height: 0.5 is below the minimum, 1"' in err[0]  # the root: no leading dot
    code, out, err = run(proj, "set", "base.finish=shiny")
    assert code == 2 and "one of matte, gloss" in err[0]
    code, out, err = run(proj, "set", "base.nope=1")
    assert code == 2 and "parameters: w, finish" in err[0]
    code, out, err = run(proj, "set", "nowhere.w=1")
    assert code == 2 and "no node" in err[0]
    assert saved(proj)["set"] == {"base.w": 30.0, ".height": 12.0}  # nothing written on a failure
    code, out, err = run(proj, "show", "base")
    w = [x for x in parse(out) if x["_"] == "param" and x["name"] == "w"][0]
    assert w["value"] == "30" and w["set"] == "true" and w["default"] == "20"


def test_unset(proj, run, parse):
    run(proj, "set", "base.w=30", "base.finish=gloss", "arm.w=9")
    code, out, err = run(proj, "unset", "base.w")
    assert code == 0, err
    assert parse(out)[0] == {"_": "unset", "target": "base.w", "was": "30", "value": "20"}
    code, out, err = run(proj, "unset", "base.*")
    assert code == 0 and saved(proj)["set"] == {"arm.w": 9.0}
    code, out, err = run(proj, "unset", "base.w")
    assert code == 1 and "arm.w" in err[0]


def test_swap(proj, run, parse):
    code, out, err = run(proj, "swap", "arm", "design:knob")
    assert code == 0, err
    assert parse(out)[0]["definition"] == "design:knob"
    code, out, err = run(proj, "swap", "arm", "design:knb")
    assert code == 2 and "did you mean design:knob" in err[0]
    code, out, err = run(proj, "swap", "arm", "shape:none")
    assert code == 2 and "no shape" in err[0]
    code, out, err = run(proj, "swap", "arm", "--clear")
    assert code == 0 and parse(out)[0]["definition"] == "design:block" and saved(proj)["swap"] == {}


def test_pose_clamps(proj, run, parse):
    code, out, err = run(proj, "pose")
    assert parse(out) == [{"_": "joint", "path": "arm", "kind": "revolute", "value": "0", "lo": "-45", "hi": "45"}]
    code, out, err = run(proj, "pose", "arm=60")
    assert code == 0, err
    assert parse(out)[0] == {"_": "pose", "path": "arm", "value": "45", "asked": "60", "clamped": "true"}
    assert saved(proj)["pose"] == {"arm": 45.0}
    code, out, err = run(proj, "pose", "base=3")
    assert code == 2 and "fixed" in err[0] and "joints: arm" in err[0]
    code, out, err = run(proj, "pose", "--reset")
    assert code == 0 and saved(proj)["pose"] == {} and parse(out)[0]["value"] == "0"


def test_config(proj, run, parse):
    run(proj, "set", "base.w=30")
    code, out, err = run(proj, "config", "save", "wide")
    assert code == 0, err
    run(proj, "unset", "base.w")
    run(proj, "pose", "arm=10")
    code, out, err = run(proj, "config", "load", "wide")
    assert code == 0, err
    assert saved(proj)["set"] == {"base.w": 30.0} and saved(proj)["pose"] == {}
    code, out, _ = run(proj, "config", "list")
    assert parse(out) == [{"_": "config", "name": "wide", "set": "1", "swap": "0", "pose": "0", "place": "0",
                           "shapes": "0", "add": "0", "current": "true"}]
    code, out, err = run(proj, "config", "rm", "wide")
    assert code == 0 and saved(proj)["configs"] == {}
    code, out, err = run(proj, "config", "load", "wide")
    assert code == 1 and "no config" in err[0]


def test_json_mode(proj, run):
    code, out, err = run(proj, "tree", json_mode=True)
    assert code == 0 and json.loads(out[0])["_"] == "node" and json.loads(out[1])["path"] == "base"


def test_swap_to_a_catalog_key(proj, run, parse):
    code, out, err = run(proj, "swap", "arm", "608ZZ")
    assert code == 0, err
    assert parse(out)[0]["definition"] == "catalog:608ZZ"
    code, out, err = run(proj, "swap", "arm", "nonsense_key_x")
    assert code == 2 and "no catalog entry" in err[0]


def test_set_names_an_unknown_parameter_once(proj, run):
    code, _, err = run(proj, "set", "base.fnish=gloss")
    assert code == 2
    assert "has no parameter fnish; did you mean finish?" in err[0]
    assert err[0].count("w, finish") == 1  # the parameter list is in the hint only


def test_tree_says_when_a_mass_total_leaves_parts_out(proj, run, parse):
    code, out, _ = run(proj, "tree")
    root = parse(out)[0]
    assert "unknown_mass" not in root
    # a part without a material weighs nothing known: the assembly's total says how many are missing
    proj.data["swap"] = {"arm": "design:knob"}
    proj.save()
    code, out, _ = run(proj, "tree")
    root = parse(out)[0]
    assert root["unknown_mass"] == "1" and float(root["mass_g"]) > 0


def test_numbers_print_without_negative_zero_or_exponents():
    from anyshape.model import line
    assert line("x", a=-0.0, b=1632745.8, c=0.000012, d=-2.5) == "x a=0 b=1632746 c=1.2e-05 d=-2.5"


def test_set_on_a_part_without_parameters_points_up(make_project, run):
    src = SRC.replace('a.add("arm", block(w=8)', 'a.add("knob", knob, at=(0, 0, 40))\n    a.add("arm", block(w=8)')
    src = src.replace("def knob(d=12.0):", "def knob():").replace("Cylinder(d / 2, 8)", "Cylinder(6, 8)")
    p = make_project({"design.py": src}, root="design:main")
    code, _, err = run(p, "set", "knob.height=5")
    assert code == 2 and "takes no parameters" in err[0] and "anyshape set .height=VALUE" in err[0]
    code, _, err = run(p, "set", "knob.d=5")
    assert code == 2 and "/ takes height" in err[0]


def test_pose_says_when_there_are_no_joints(make_project, run):
    p = make_project({"design.py": SRC.replace(", joint=revolute(-45, 45)", "")}, root="design:main")
    code, out, _ = run(p, "pose")
    assert code == 0 and out == ['none msg="no joints in this design"']


def test_config_keeps_a_hand_built_design(make_project, run):
    box = {"ops": [{"id": "a1", "op": "box", "size": [10, 10, 10]}]}
    p = make_project(shapes={"b": box}, add={"": [{"name": "b1", "use": "shape:b"}]})
    assert run(p, "config", "save", "v1")[0] == 0
    data = json.loads(p.file.read_text())
    data["shapes"]["b"]["ops"] = []
    data["add"] = {}
    data["configs"]["old"] = {"set": {}, "swap": {}, "pose": {}, "place": {}}  # saved before shapes were kept
    p.file.write_text(json.dumps(data))
    assert run(p, "config", "load", "v1")[0] == 0
    assert saved(p)["shapes"] == {"b": box} and saved(p)["add"] == {"": [{"name": "b1", "use": "shape:b"}]}
    assert run(p, "config", "load", "old")[0] == 0
    assert saved(p)["shapes"] == {"b": box}  # an older config leaves the hand-built shapes alone


def test_a_record_may_have_a_key_named_head():
    from anyshape.context import Ctx, HeadlessHost
    from anyshape.model import line
    assert line("port", head="a") == "port head=a"
    out = []
    Ctx(HeadlessHost(), ".", False, out.append, out.append).row("port", head="a")
    assert out == ["port head=a"]


def test_config_names_are_plain(proj, run):
    for bad in ("", "../../evil", "a b"):
        assert run(proj, "config", "save", bad)[0] == 2
    assert saved(proj)["configs"] == {}
