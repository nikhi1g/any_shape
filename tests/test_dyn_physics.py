"""Dynamics against closed-form physics."""
import math

import numpy as np

from test_dyn_designs import build, pos, rot


def pendulum(amplitude=3.0, L=200.0, w=10.0):
    from build123d import Box, Pos
    shapes = {"pivot": Box(20, 20, 20), "rod": Pos(0, L / 2, 0) * Box(w, L, w)}
    tree = {"pivot": {"shape": "pivot", "frame": pos(0, 0, 520)},
            "rod": {"shape": "rod", "frame": pos(0, 0, 500) @ rot("x", -90),
                    "joint": {"kind": "revolute", "lo": -90.0, "hi": 90.0, "value": amplitude}}}
    return build(tree, shapes, "pendulum")


def test_pendulum_period_within_2_percent_of_the_formula():
    from anyshape.sim.dynamics import Sim
    L, w = 200.0, 10.0
    sim = Sim(pendulum(3.0, L, w), base="fixed")
    t, q = [], []
    for _ in range(3000):
        sim.mj.mj_step(sim.model, sim.data)
        t.append(sim.data.time)
        q.append(sim.q("rod"))
    q = np.array(q)
    up = [t[i] for i in range(1, len(q)) if q[i - 1] < 0 <= q[i]]  # upward zero crossings
    measured = float(np.mean(np.diff(up)))
    Lm, wm, d = L / 1000, w / 1000, L / 2000
    i_pivot = (Lm ** 2 + wm ** 2) / 12 + d ** 2  # per unit mass
    formula = 2 * math.pi * math.sqrt(i_pivot / (9.81 * d))  # physical pendulum, small amplitude
    assert len(up) >= 2
    assert abs(measured - formula) / formula < 0.02, (measured, formula)


def block(mu=0.5):
    from build123d import Box
    return build({"block": {"shape": "b", "meta": {"friction": mu}}}, {"b": Box(100, 100, 50)}, "block")


def test_block_on_a_slope_slides_only_above_the_friction_angle():
    from anyshape.sim.dynamics import rollout
    mu = 0.5
    angle = math.degrees(math.atan(mu))  # 26.6 deg
    below = rollout(block(mu), seconds=1.0, slope_deg=angle - 6)
    above = rollout(block(mu), seconds=1.0, slope_deg=angle + 8)
    assert below["moved_mm"] < 3.0, below
    t = math.radians(angle + 8)
    expect = 0.5 * 9.81 * (math.sin(t) - mu * math.cos(t)) * 1000  # mm in 1 s from rest
    assert abs(above["moved_mm"] - expect) / expect < 0.05, (above["moved_mm"], expect)
    assert not above["tipped"]


def test_a_held_joint_follows_its_command_and_reports_its_torque():
    from anyshape.sim.dynamics import rollout
    from test_dyn_kinematics import arm_design
    r = rollout(arm_design(-90, 90), seconds=2.0, controls=lambda t: {"arm": -30.0 * min(t, 1.0)}, base="fixed")
    arm = r["joints"]["arm"]
    assert abs(arm["end"] + 30.0) < 1.0, arm
    static = (0.010 * 0.060 + 0.001 * 0.110) * 9.81 * math.cos(math.radians(30))
    assert static * 0.9 < arm["peak"] < 2.0 and not arm["saturated"], arm


def test_the_exported_model_holds_its_pose_from_the_keyframe():
    import mujoco
    from anyshape.sim import mjcf
    from test_dyn_kinematics import arm_design
    d = arm_design(-90, 90)
    for n in d.root.walk():
        if n.joint:
            n.joint["value"] = 20.0
    xml, files, _ = mjcf.build(d, base="fixed")
    m = mujoco.MjModel.from_xml_string(xml, files)
    data = mujoco.MjData(m)
    mujoco.mj_resetDataKeyframe(m, data, 0)
    mujoco.mj_step(m, data, nstep=1000)
    assert abs(math.degrees(data.qpos[0]) - 20.0) < 1.0


def test_simulator_warnings_stay_out_of_the_project_folder(tmp_path, monkeypatch):
    import mujoco
    from anyshape.sim.dynamics import Sim
    from test_dyn_kinematics import arm_design
    monkeypatch.chdir(tmp_path)
    sim = Sim(arm_design(), base="fixed")
    assert mujoco.get_mju_user_warning() is not None
    sim.data.qacc_warmstart[:] = float("nan")  # poison the solver: it warns and resets
    sim.data.qpos[:] = float("nan")
    sim.mj.mj_step(sim.model, sim.data)
    assert sim.unstable and not list(tmp_path.iterdir())


def test_an_edge_drop_falls_its_height_onto_the_edge():
    from anyshape.sim.dynamics import drop
    flat = drop(block(), height_mm=200)
    edge = drop(block(), height_mm=200, tilt_deg=30, axis=(1, 0, 0))
    corner = drop(block(), height_mm=200, tilt_deg=40, axis=(1, 1, 0))
    for r in (flat, edge, corner):
        assert abs(r["impact_speed_mm_s"] - r["expected_speed_mm_s"]) / r["expected_speed_mm_s"] < 0.03, r
        assert r["settled"] and not r["unstable"], r
    assert 25 < edge["tilt_deg"] or edge["tilt_deg"] < 5  # it ends on a face: the start one or the next


def test_a_drop_times_the_impact_on_the_floor_not_a_touching_reference():
    from anyshape.model import Design, Node
    from anyshape.sim.dynamics import drop
    from build123d import Box
    d = block()
    d.root.children.append(Node("wall", "wall", "reference", shape_key="wall",
                                world=[1, 0, 0, 75, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]))
    d.provider.shapes["wall"] = Box(50, 300, 400)  # a tall wall touching the block's +X face
    r = drop(Design(None, d.root, d.provider), height_mm=50)
    assert abs(r["impact_speed_mm_s"] - r["expected_speed_mm_s"]) / r["expected_speed_mm_s"] < 0.05, r


def test_urdf_of_a_part_turned_to_gimbal_lock_writes_no_warning(recwarn):
    from anyshape.sim import urdf
    from build123d import Box
    d = build({"p": {"shape": "b", "frame": rot("y", 90)}}, {"b": Box(10, 10, 10)}, "lock")
    urdf.build(d)
    assert not [w for w in recwarn if "Gimbal" in str(w.message)]
