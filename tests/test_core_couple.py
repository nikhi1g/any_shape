"""core: couplings: a joint that follows another (gears, belts, lead screws)."""
from __future__ import annotations

from anyshape.core import build
from anyshape.project import Project
from anyshape.core import frames as F

SRC = '''
from anyshape import Assembly, assembly, part, revolute, slider


@part
def gear(teeth=20):
    from build123d import Cylinder
    return Cylinder(teeth / 2, 5)


@assembly
def main():
    a = Assembly()
    a.add("a", gear(), joint=revolute(-180, 180, value=30))
    a.add("b", gear(teeth=40), at=(30, 0, 0), joint=revolute(-180, 180))
    a.add("c", gear(teeth=10), at=(55, 0, 0), joint=revolute(-180, 180))
    a.add("nut", gear(teeth=8), at=(0, 50, 0), joint=slider(0, 100))
    a.couple("b", "a", ratio=-0.5)
    a.couple("c", "b", ratio=-4.0)
    a.couple("nut", "a", ratio=2 / 360, offset=10)  # a 2 mm lead screw
    a.couple("ghost", "a")
    return a
'''


def test_gear_train_and_lead_screw(make_project, run, parse):
    proj = make_project({"design.py": SRC}, root="design:main")
    d = build(proj)
    assert d.node("b").joint["value"] == -15 and d.node("b").joint["leader"] == "a"
    assert d.node("c").joint["value"] == 60
    assert abs(d.node("nut").joint["value"] - (10 + 30 * 2 / 360)) < 1e-12
    assert F.close(d.node("b").local, F.mul(F.translate(30, 0, 0), F.rot_z(-15)))
    assert d.root.meta["couplings"][0] == {"follower": "b", "leader": "a", "ratio": -0.5, "offset": 0.0}
    assert [(f.code, f.path) for f in d.findings if f.severity != "info"] == [("build.couple", "")]
    code, out, err = run(proj, "pose", "a=90")
    assert code == 0, err
    proj = Project.load(proj.dir)
    d = build(proj)
    assert d.node("b").joint["value"] == -45 and d.node("c").joint["value"] == 180
    code, out, err = run(proj, "pose")
    assert {r["path"]: r.get("leader") for r in parse(out)} == {"a": None, "b": "a", "c": "b", "nut": "a"}
    code, out, err = run(proj, "show", "c")
    assert [r for r in parse(out) if r["_"] == "joint"][0]["leader"] == "b"
    code, out, err = run(proj, "pose", "b=10")
    assert code == 2 and "follows a" in err[0] and "anyshape pose a=VALUE" in err[0]
    proj.data["pose"] = {"a": 90, "b": 10}
    d = build(proj)
    assert ("pose.coupled", "b") in {(f.code, f.path) for f in d.findings}
    assert d.node("b").joint["value"] == -45
