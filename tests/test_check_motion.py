"""motion: each joint swept through its range; a pair that collides anywhere in it is an error."""
import pytest

pytest.importorskip("build123d")

SRC = """
from anyshape import assembly, part, revolute, P

@part
def bar(length=P(60.0, 10, 200, "mm")):
    from build123d import Box, Pos
    return Pos(length / 2, 0, 0) * Box(length, 10, 10)

@part
def post():
    from build123d import Box, Pos
    return Pos(45, 0, 0) * Box(10, 10, 10)

@assembly
def main(length=P(60.0, 10, 200, "mm")):
    from anyshape import Assembly
    a = Assembly()
    a.add("post", post())
    a.add("arm", bar(length=length), joint=revolute(-90, 90, value=90))
    return a
"""


def rows(out):
    return [line.split()[0] + " " + line.split()[1] for line in out]


def test_a_collision_inside_the_range_is_found_where_the_built_pose_is_clear(make_project, run):
    proj = make_project({"design.py": SRC}, root="design:main")
    code, out, _ = run(proj, "check", "--only", "clash,motion")
    heads = rows(out)
    assert "info code=clash.ok" in heads, out  # at 90 deg the arm points away from the post
    assert "error code=sim.clash" in heads and code == 1, out
    swept = [line for line in out if "motion.swept" in line][0]
    assert "1 of 1 joint motions" in swept and "1 collide" in swept


def test_a_clear_range_passes_and_a_full_run_skips_motion(make_project, run):
    proj = make_project({"design.py": SRC}, root="design:main", set={".length": 30.0})
    code, out, _ = run(proj, "check", "--only", "motion")
    assert code == 0 and "0 collide" in [line for line in out if "motion.swept" in line][0], out
    from anyshape import check
    assert "motion" not in check.names() and check.names("motion,motion") == ["motion"]


def test_no_joints_says_so():
    from anyshape import check
    from anyshape.model import Design, Node
    fs = check.run(Design(None, Node("", "d", "assembly")), only="motion")
    assert [f.code for f in fs] == ["motion.none"]


ZONE = SRC.replace('a.add("post", post())', 'a.add("hand", ref("hand_space", size=(10, 10, 10)), at=(45, 0, 0), keepout=True)').replace(
    "from anyshape import assembly, part, revolute, P", "from anyshape import assembly, part, ref, revolute, P")


def test_a_joint_that_sweeps_through_a_keep_out_zone_fails(make_project, run):
    proj = make_project({"design.py": ZONE}, root="design:main")
    code, out, _ = run(proj, "check", "--only", "clash,motion")
    assert code == 1 and "info code=clash.ok" in rows(out), out
    hit = [line for line in out if "sim.clash" in line]
    assert hit and "hand" in hit[0], out
    code, out, _ = run(proj, "build")
    assert not [line for line in out if "build.meta" in line], out


MULTI = """
from anyshape import assembly, part, ref, ball, cylindrical, planar, P

@part
def bar():
    from build123d import Box, Pos
    return Pos(30, 0, 0) * Box(60, 10, 10)

@assembly
def main():
    from anyshape import Assembly
    a = Assembly()
    a.add("hand", ref("hand_space", size=(10, 10, 10)), at=(0, 45, 0), keepout=True)
    a.add("wrist", bar(), at=(0, 0, 100), joint=ball(-90, 90))
    a.add("quill", bar(), at=(0, 0, 200), joint=cylindrical((-90, 0), (90, 10)))
    a.add("table", bar(), at=(0, 0, 300), joint=planar((-5, -5, -90), (5, 5, 90)))
    a.add("arm", bar(), joint=ball((0, 0, -90), (0, 0, 90)))
    return a
"""


def test_every_motion_of_a_multi_value_joint_is_swept(make_project, run):
    proj = make_project({"design.py": MULTI}, root="design:main")
    code, out, _ = run(proj, "check", "--only", "clash,motion")
    swept = [line for line in out if "motion.swept" in line][0]
    assert "11 of 11 joint motions" in swept, out  # 3 + 2 + 3 + 3, none skipped
    assert not [line for line in out if "motion.skipped" in line], out
    hits = [line for line in out if "sim.clash" in line]
    assert code == 1 and hits and all("hand" in h for h in hits), out  # arm:rz swings into the hand


def test_failed_sweep_is_an_error_but_not_a_collision(make_project, run, monkeypatch):
    from anyshape.sim import kinematics

    def crash(*args, **kwargs):
        raise RuntimeError("bad trajectory")

    monkeypatch.setattr(kinematics, "sweep", crash)
    p = make_project({"design.py": SRC}, root="design:main")
    status, out, _ = run(p, "check", "--only", "motion")
    assert status == 1
    assert any(r.startswith("error ") and "RuntimeError: bad trajectory" in r for r in out)
    assert any("0 of 1 joint motions" in r and "0 collide" in r for r in out)
