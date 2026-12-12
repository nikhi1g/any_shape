"""core: joints with several values: cylindrical (deg, mm), planar (x, y, deg), ball (rx, ry, rz)."""
from __future__ import annotations

import json

import pytest

from anyshape.core import build
from anyshape.core import frames as F

SRC = '''
from anyshape import Assembly, assembly, ball, cylindrical, part, planar


@part
def puck(d=10.0):
    from build123d import Cylinder
    return Cylinder(d / 2, 4)


@assembly
def main():
    a = Assembly()
    a.add("slide", puck(), at=(100, 0, 0), joint=planar(value=(10, 20, 90)))
    a.add("wrist", puck(), at=(0, 100, 0), joint=ball(-120, 120, value=(0, 90, 0)))
    a.add("spindle", puck(), joint=cylindrical(lo=(None, 0), hi=(None, 10), value=(90, 15)))
    return a
'''


def close(a, b):
    return all(abs(x - y) < 1e-9 for x, y in zip(a, b))


@pytest.fixture
def proj(make_project):
    return make_project({"design.py": SRC}, root="design:main")


def test_each_kind_moves_its_child(proj):
    d = build(proj)
    slide, wrist, spindle = d.node("slide"), d.node("wrist"), d.node("spindle")
    assert close(F.origin(slide.world), (110, 20, 0))
    assert close(F.apply_dir(slide.world, (1, 0, 0)), (0, 1, 0))  # turned 90 about Z
    assert close(F.apply_dir(wrist.world, (0, 0, 1)), (1, 0, 0))  # Ry(90) takes Z to X
    assert wrist.joint["value"] == [0, 90, 0] and wrist.joint["lo"] == [-120, -120, -120]
    assert spindle.joint["value"] == [90, 10]  # 15 mm clamped to 10, the angle left alone
    assert close(F.origin(spindle.world), (0, 0, 10))
    limits = [f for f in d.findings if f.code == "joint.limit"]
    assert [f.path for f in limits] == ["spindle"] and "clamped to 90,10" in limits[0].msg


def test_pose_takes_one_number_per_value(proj, run, parse):
    code, out, err = run(proj, "pose", "wrist=0,45,200")
    assert code == 0, err
    assert parse(out)[0]["value"] == "0,45,120" and parse(out)[0]["clamped"] == "true"
    assert json.loads(proj.file.read_text())["pose"] == {"wrist": [0, 45, 120]}
    code, _, err = run(proj, "pose", "wrist=1,2")
    assert code == 2 and "takes 3 numbers (deg,deg,deg)" in err[0] and "wrist=0,0,0" in err[0]
    code, out, _ = run(proj, "pose")
    rows = {r["path"]: r for r in parse(out)}
    assert rows["spindle"]["units"] == "deg,mm" and rows["spindle"]["lo"] == "none,0"
    assert "lo" not in rows["slide"]  # no limits at all: nothing printed
    code, out, _ = run(proj, "show", "wrist")
    j = [r for r in parse(out) if r["_"] == "joint"][0]
    assert j["value"] == "0,45,120" and j["units"] == "deg,deg,deg"


def test_a_damaged_pose_and_a_coupled_ball_are_findings(make_project):
    src = SRC.replace("    return a\n", '    a.couple("wrist", "slide")\n    return a\n')
    p = make_project({"design.py": src}, root="design:main", pose={"slide": 5})
    d = build(p)
    assert {f.code for f in d.findings if f.severity != "info"} >= {"pose.invalid", "build.couple"}
    assert d.node("slide").joint["value"] == [10, 20, 90]


def test_constructors_check_their_lengths():
    from anyshape import ball, cylindrical
    assert cylindrical(value=3).value == (3.0, 3.0)
    with pytest.raises(ValueError, match="needs 2 numbers"):
        cylindrical(lo=(0, 1, 2))
    assert ball(-30, 30).hi == (30.0, 30.0, 30.0)
