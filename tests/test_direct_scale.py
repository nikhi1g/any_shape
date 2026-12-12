"""`shape scale NAME K`: the numbers of a hand shape change, so the part still says its true sizes."""
import json

import pytest

from anyshape import cli
from anyshape.context import Ctx
from anyshape.project import Project


@pytest.fixture
def run(tmp_path):
    Project(tmp_path, {"name": "p"}).save()

    def go(*argv):
        out, err = [], []
        code = cli.dispatch(["--json", *argv], Ctx(project_dir=str(tmp_path), out=out.append, err=err.append))
        return code, [json.loads(x) for x in out], err
    go.ops = lambda name: {o["id"]: o for o in Project.load(tmp_path).data["shapes"][name]["ops"]}
    return go


def test_scale_doubles_lengths_and_leaves_the_rest(run):
    for argv in ("new s", "add s box size=40,20,5 pos=3,0,0 rot=0,0,30", "add s hole size=M3 pos=3,0,5",
                 "add s prism n=6 d=8 h=10 pos=0,0,5", "add s fillet r=1 edges=vertical"):
        code, _, err = run("shape", *argv.split())
        assert code == 0, err
    code, rows, err = run("shape", "scale", "s", "2")
    assert code == 0, err
    o = list(run.ops("s").values())
    assert o[0]["size"] == [80, 40, 10] and o[0]["pos"] == [6, 0, 0] and o[0]["rot"] == [0, 0, 30]
    assert o[1]["size"] == "M3" and o[1]["pos"] == [6, 0, 10]  # a screw is a screw at any size
    assert o[2]["n"] == 6 and o[2]["d"] == 16 and o[3]["r"] == 2
    size = next(r for r in rows if r["_"] == "shape")["size"]
    assert [round(float(x)) for x in (size if isinstance(size, list) else size.split(","))][2] == 30
    assert run("undo")[0] == 0 and list(run.ops("s").values())[0]["size"] == [40, 20, 5]


def test_scale_keeps_a_sketch_solved(run):
    pts = json.dumps([[0, 0], [30, 0], [30, 20], [0, 20]])
    assert run("shape", "new", "k")[0] == 0
    code, _, err = run("shape", "add", "k", "extrude", "h=5", f"points={pts}", 'constraints=["distance 0 30","angle 0 1 90","fixed 0"]')
    assert code == 0, err
    assert run("shape", "scale", "k", "0.5")[0] == 0
    (o,) = run.ops("k").values()
    assert o["h"] == 2.5 and [round(x, 3) for x in o["points"][2]] == [15, 10]
    assert "distance 0 15" in o["constraints"] and "angle 0 1 90" in o["constraints"]


def test_scale_refuses_what_is_no_factor(run):
    run("shape", "new", "s")
    run("shape", "add", "s", "sphere", "d=10")
    for k in ("0", "-1", "nan", "big"):
        code, _, err = run("shape", "scale", "s", k)
        assert code == 2 and "factor" in err[0]
    assert run("shape", "scale", "nope", "2")[0] == 2


def test_a_group_scales_its_members(run):
    for n, x in (("a", 0), ("b", 10)):
        for argv in (f"shape new {n}", f"shape add {n} box size=20,20,10", f"add / {n} shape:{n} pos={x},0,0"):
            code, _, err = run(*argv.split())
            assert code == 0, err
    assert run("shape", "set", "b", "hole=true")[0] == 0
    code, rows, err = run("group", "a", "b", "name=g")
    assert code == 0, err
    code, rows, err = run("shape", "scale", "g", "2")
    assert code == 0, err
    assert [o["size"] for n in "ab" for o in run.ops(n).values()] == [[40, 40, 20]] * 2
    gap = [o["pos"][0] for o in run.ops("g").values()]
    assert abs(gap[1] - gap[0]) == 20  # 10 apart, now 20
    size = next(r for r in rows if r["_"] == "shape")["size"]
    assert [round(float(x)) for x in (size if isinstance(size, list) else size.split(","))] == [20, 40, 20]
    assert run("add", "/", "a2", "shape:a")[0] == 0  # a member used on its own as well: scaling it would change that part
    code, _, err = run("shape", "scale", "g", "2")
    assert code == 2 and "used elsewhere" in err[0]


def test_a_locked_part_keeps_its_size(run):
    for argv in ("shape new s", "shape add s box size=20,20,10", "add / s shape:s", "lock s"):
        assert run(*argv.split())[0] == 0
    code, _, err = run("shape", "scale", "s", "2")
    assert code == 2 and "locked" in err[0] and next(iter(run.ops("s").values()))["size"] == [20, 20, 10]
