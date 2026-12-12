"""Reach, inverse kinematics and motor sizing on a planar two-link arm."""
import math

import numpy as np

from test_dyn_designs import build, pos, rot
from test_dyn_kinematics import arm_design


def two_link():
    from build123d import Box, Pos
    shapes = {"base": Box(20, 20, 40), "l1": Pos(50, 0, 0) * Box(100, 8, 8), "l2": Pos(40, 0, 0) * Box(80, 8, 8)}
    j = {"kind": "revolute", "lo": -180.0, "hi": 180.0, "value": 0.0, "effort": 1.0}
    tree = {"base": {"shape": "base"},
            "a1": {"frame": pos(0, 0, 50) @ rot("x", -90), "joint": dict(j),
                   "children": {"l1": {"shape": "l1"},
                                "a2": {"frame": pos(100, 0, 0), "joint": dict(j),
                                       "children": {"l2": {"shape": "l2", "ports": {"tcp": pos(80, 0, 0)}}}}}}}
    return build(tree, shapes, "two")


def test_ik_reaches_a_point_and_says_so_when_it_cannot():
    from anyshape.sim import kinematics as k
    d = two_link()
    target = (120.0, 0.0, 50.0 - 90.0)  # 150 mm from the shoulder: inside 20..180
    r = k.ik(d, "a1/a2/l2:tcp", target)
    assert r["reached"] and r["error_mm"] < 0.5, r
    p, _ = k.chain_fk(d, "a1/a2/l2:tcp", r["values"])
    assert np.allclose(p, target, atol=0.5)
    far = k.ik(d, "a1/a2/l2:tcp", (300.0, 0.0, 50.0))
    assert not far["reached"] and abs(far["error_mm"] - 120.0) < 1.0  # stretched toward it: 300 - 180


def test_reach_is_the_sum_of_the_links():
    from anyshape.sim import kinematics as k
    r = k.reach(two_link(), "a1/a2/l2:tcp", samples=3000)
    assert r["joints"] == ["a1", "a1/a2"] and 175.0 < r["max_mm"] <= 180.001 and r["min_mm"] < 40


def test_motor_sizing_matches_the_static_torque_at_horizontal():
    from anyshape.sim.dynamics import size_motors
    r = size_motors(arm_design(-90, 90))
    arm = r["joints"]["arm"]
    static = (0.010 * 0.060 + 0.001 * 0.110) * 9.81  # arm 10 g at 60 mm, tip 1 g at 110 mm
    assert abs(arm["peak"] - static) / static < 0.03, (arm, static)
    assert abs(arm["hold"] - static) / static < 0.03, (arm, static)  # built horizontal: it holds the same
    assert arm["ok"] and abs(arm["needed"] - max(arm["peak"], arm["hold"]) * 1.5) < 1e-3


def test_ik_and_motors_commands(tmp_path):
    import json
    from anyshape.commands import sim
    from anyshape.context import Ctx, Host
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "two"}))
    d = two_link()

    class H(Host):
        def design(self, project):
            return d

    def call(*argv):
        out = []
        code = sim.run(list(argv), Ctx(H(), str(tmp_path), json_mode=True, out=out.append, err=out.append))
        return code, [json.loads(x) if x.startswith("{") else x for x in out]

    code, rows = call("ik", "a1/a2/l2:tcp", "120,0,-40")
    assert code == 0 and rows[0]["reached"] and [r["path"] for r in rows[1:] if r["_"] == "pose"] == ["a1", "a1/a2"]
    assert rows[-1]["cmd"].startswith("anyshape pose a1=")
    code, rows = call("ik", "a1/a2/l2:nope", "1,2,3")
    assert code == 1 and "no port" in rows[0]
    code, rows = call("reach", "a1/a2/l2:tcp", "--samples", "200")
    assert code == 0 and rows[0]["max_mm"] <= 180.001
    code, rows = call("motors")
    assert rows[0]["_"] == "motors" and {r["path"] for r in rows[1:]} == {"a1", "a1/a2"}


def test_ik_leaves_a_straight_start_that_has_no_gradient():
    """A straight two-link arm aimed along itself: J^T e is 0 at the start, a restart solves it."""
    from anyshape.sim import kinematics as k
    d = two_link()
    for target in ((150.0, 0.0, 50.0), (100.0, 0.0, 50.0)):  # along the arm, inside its reach
        r = k.ik(d, "a1/a2/l2:tcp", target)
        assert r["reached"], (target, r)
