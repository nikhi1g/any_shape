"""Joints with several values (cylindrical, planar, ball) as chains of single motions."""
import math

import numpy as np

from test_dyn_designs import build, pos


def stick(kind, value, lo=None, hi=None):
    from build123d import Box, Pos
    j = {"kind": kind, "value": value, "lo": lo, "hi": hi, "effort": 1.0}
    return build({"base": {"shape": "base", "frame": pos(0, 0, -10)},
                  "s": {"shape": "stick", "frame": pos(0, 0, 100), "joint": j, "ports": {"tip": pos(100, 0, 0)}}},
                 {"base": Box(40, 40, 20), "stick": Pos(50, 0, 0) * Box(100, 6, 6)}, kind)


def test_each_kind_moves_as_the_contract_says_and_counts_its_freedoms():
    from anyshape.sim import kinematics as k
    from anyshape.sim.kinematics import motion
    for kind, built, moved, n in (("cylindrical", [0, 0], [90, 20], 2), ("planar", [0, 0, 0], [10, 5, 90], 3),
                                  ("ball", [10, 0, 0], [30, 45, 60], 3)):
        d = stick(kind, built)
        assert k.dof(d) == n and len(k.joints(d)) == n, kind
        w = k.structure(d).worlds({"s": moved})["s"]
        want = pos(0, 0, 100) @ motion(kind, moved)  # the contract's motion from the attachment frame
        assert np.allclose(w, want, atol=1e-9), kind
        p, axes = k.chain_fk(d, "s:tip", {"s": moved})
        assert np.allclose(p, (want @ [100, 0, 0, 1])[:3], atol=1e-9) and len(axes) == n


def test_a_ball_joint_exports_simulates_and_solves():
    import mujoco
    from anyshape.sim import kinematics as k, mjcf, urdf
    from anyshape.sim.dynamics import Sim
    d = stick("ball", [0, 0, 0], lo=[-90, -90, -90], hi=[90, 90, 90])
    xml, files, _ = mjcf.build(d, base="fixed")
    m = mujoco.MjModel.from_xml_string(xml, files)
    assert m.njnt == 3 and m.nu == 3
    sim = Sim(d, base="fixed")
    sim.run(1.5, {"s:ry": 30.0})
    assert abs(sim.q("s:ry") - 30.0) < 2.0, sim.q("s:ry")
    assert mujoco.MjModel.from_xml_string(urdf.build(d)[0], urdf.build(d)[1]).njnt == 3
    h = 100.0 / math.sqrt(2)
    target = (0.0, h, 100.0 + h)  # the 100 mm stick turned 45 deg up, toward +Y
    r = k.ik(d, "s:tip", target)
    assert r["reached"] and set(r["values"]) <= {"s:rx", "s:ry", "s:rz"}, r


def test_ik_prints_one_pose_per_ball_joint(tmp_path):
    import json
    from anyshape.commands import sim
    from anyshape.context import Ctx, Host
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "ball"}))
    d = stick("ball", [0, 0, 0], lo=[-90, -90, -90], hi=[90, 90, 90])

    class H(Host):
        def design(self, project):
            return d

    out = []
    h = 100.0 / math.sqrt(2)
    code = sim.run(["ik", "s:tip", f"0,{h},{100 + h}"], Ctx(H(), str(tmp_path), json_mode=True, out=out.append, err=out.append))
    rows = [json.loads(x) for x in out]
    assert code == 0 and [r["path"] for r in rows[1:] if r["_"] == "pose"] == ["s"] and rows[1]["value"].count(",") == 2, rows
    out.clear()
    sim.run(["joints"], Ctx(H(), str(tmp_path), json_mode=True, out=out.append, err=out.append))
    assert [json.loads(x).get("path") for x in out][:3] == ["s:rx", "s:ry", "s:rz"]


def test_sweeping_a_ball_joint_by_its_node_sweeps_each_motion():
    from anyshape.sim import kinematics as k
    d = stick("ball", [0, 0, 0], lo=[-90, -90, -90], hi=[90, 90, 90])
    found = k.sweep(d, "s", steps=6)
    assert [f.path for f in found if f.code == "sim.sweep"] == ["s:rx", "s:ry", "s:rz"]
