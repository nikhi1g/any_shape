import numpy as np
import pytest

from test_dyn_designs import build, pos, rot


def arm_design(lo=-180.0, hi=180.0):
    from build123d import Box, Pos
    shapes = {"post": Box(20, 20, 100), "arm": Pos(60, 0, 0) * Box(100, 10, 10),
              "tip": Pos(0, 0, 0) * Box(10, 10, 10)}
    tree = {
        "post": {"shape": "post"},
        "arm": {"frame": pos(0, 0, 50) @ rot("x", -90),
                "joint": {"kind": "revolute", "lo": lo, "hi": hi, "value": 0.0, "effort": 2.0},
                "children": {"link": {"shape": "arm"},
                             "tip": {"shape": "tip", "frame": pos(110, 0, 0),
                                     "joint": {"kind": "continuous", "value": 0.0}}}},
    }
    return build(tree, shapes)


def test_joints_links_and_dof():
    from anyshape.sim import kinematics as k
    d = arm_design()
    js = k.joints(d)
    assert [j["path"] for j in js] == ["arm", "arm/tip"]
    assert js[0]["axis"] == [0.0, 1.0, 0.0] and js[0]["origin"] == [0.0, 0.0, 50.0]
    assert k.dof(d) == 2
    links = {l.name: l for l in k.links(d)}
    assert links["base"].leaves == ["post"]
    assert links["arm"].leaves == ["arm/link"] and links["arm"].parent == "base"
    assert links["arm/tip"].parent == "arm"
    with pytest.raises(KeyError, match="did|joints"):
        k.structure(d).joint("armm")


def test_forward_kinematics_turns_about_the_axis():
    from anyshape.sim import kinematics as k
    d = arm_design()
    w = k.structure(d).worlds({"arm": 90.0})
    tip = w["arm/tip"][:3, 3]
    assert np.allclose(tip, [0, 0, 50 - 110], atol=1e-9)  # +90 about +Y turns +X down


def test_sweep_finds_the_post_and_the_clear_range():
    from anyshape.sim import kinematics as k
    d = arm_design()
    f = k.sweep(d, "arm", steps=24)
    clash = [x for x in f if x.code == "sim.clash"]
    assert clash and all(x.severity == "error" for x in clash)
    assert {x.path for x in clash} <= {"arm/link", "arm/tip"}
    info = [x for x in f if x.code == "sim.sweep"][0]
    assert "clear" in info.msg and "not clear" not in info.msg
    # turning down (+) drives the arm into the post; turning up is clear
    assert "15 to 165 deg" in clash[0].msg and "clear -180 to 0 deg" in info.msg
    assert k.sweep(arm_design(-90, 0), "arm")[-1].msg.endswith("; 0 pairs collide")


def gears():
    from build123d import Cylinder
    shapes = {"g": Cylinder(20, 5), "base": Cylinder(5, 5)}
    j = {"kind": "revolute", "lo": -180.0, "hi": 180.0, "value": 0.0}
    return build({"base": {"shape": "base", "frame": pos(0, 0, -100)},
                  "a": {"shape": "g", "frame": pos(0, 0, 50), "joint": {**j, "effort": 1.0}},
                  "b": {"shape": "g", "frame": pos(60, 0, 50), "joint": {**j, "leader": "a", "ratio": -0.5, "offset": 0.0}}},
                 {"g": Cylinder(20, 5), "base": Cylinder(5, 5)}, "gears")


def test_a_coupled_joint_follows_and_takes_no_freedom(tmp_path):
    import math
    import xml.etree.ElementTree as ET
    from anyshape.sim import kinematics as k, urdf
    from anyshape.sim.dynamics import Sim
    d = gears()
    assert k.dof(d) == 1 and k.joints(d)[1]["leader"] == "a"
    w = k.structure(d).worlds({"a": 40.0})["b"]
    assert np.allclose(w[:3, 0], [math.cos(math.radians(-20)), math.sin(math.radians(-20)), 0], atol=1e-9)
    mimic = ET.parse(urdf.export(d, tmp_path)).getroot().find("joint[@name='b']/mimic")
    assert mimic.get("joint") == "a" and float(mimic.get("multiplier")) == -0.5
    sim = Sim(d, base="fixed")
    sim.run(1.0, {"a": 40.0})
    assert abs(sim.q("a") - 40) < 1.0 and abs(sim.q("b") + 20) < 1.0, (sim.q("a"), sim.q("b"))


def test_sweeping_a_leader_moves_its_follower_into_a_clash():
    from build123d import Box, Pos
    from anyshape.sim import kinematics as k
    j = {"kind": "revolute", "lo": -90.0, "hi": 90.0, "value": 0.0}
    d = build({"post": {"shape": "post", "frame": pos(0, 30, 0)},
               "a": {"shape": "bar", "frame": pos(0, 0, 0), "joint": {**j, "effort": 1.0}},
               "b": {"shape": "bar", "frame": pos(0, 0, 30), "joint": {**j, "leader": "a", "ratio": 1.0, "offset": 0.0}}},
              {"bar": Pos(25, 0, 0) * Box(50, 6, 6), "post": Box(10, 10, 100)}, "follow")
    f = k.sweep(d, "a", steps=18)
    hit = {x.path for x in f if x.code == "sim.clash"}
    assert "b" in hit and "a" in hit  # b turns with a into the post


def test_a_follower_has_no_motor_of_its_own():
    from anyshape.sim.dynamics import Sim
    d = gears()
    for n in d.root.walk():
        if n.path == "b":
            n.joint["effort"] = 1.0  # even when the design gives it one
    sim = Sim(d, base="fixed")
    assert list(sim.aid) == ["a"]
    sim.run(2.0, {"a": 30.0})
    assert abs(sim.q("b") / sim.q("a") + 0.5) < 0.01


def test_a_coupled_follower_is_not_sized_as_a_motor():
    from anyshape.sim.dynamics import size_motors
    r = size_motors(gears())
    assert set(r["joints"]) == {"a"}, r["joints"]
