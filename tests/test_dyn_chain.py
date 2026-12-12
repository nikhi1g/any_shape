"""A 400-joint chain: structure, export and stepping stay fast and stable."""
import time

import numpy as np

from test_dyn_designs import build, pos, rot


def chain(n=400):
    from build123d import Box, Pos
    tree, cur = {}, None
    cur = tree
    for i in range(n):
        node = {"frame": pos(30, 0, 0) if i else pos(0, 0, 100) @ rot("x", -90),
                "joint": {"kind": "revolute", "lo": -30.0, "hi": 30.0, "value": 0.0, "effort": 5.0},
                "children": {"seg": {"shape": "seg"}}}
        cur[f"j{i}"] = node
        cur = node["children"]
    return build(tree, {"seg": Pos(15, 0, 0) * Box(30, 8, 8)}, "chain")


def test_400_joint_chain_exports_and_steps(tmp_path):
    import mujoco
    from anyshape.sim import kinematics as kin, mjcf, urdf
    d = chain(400)
    t = time.perf_counter()
    assert kin.dof(d) == 400
    p = mjcf.export(d, tmp_path)
    u = urdf.export(d, tmp_path)
    assert time.perf_counter() - t < 3.0
    assert len(list((tmp_path / "meshes").iterdir())) == 1  # one mesh for 400 identical segments
    m = mujoco.MjModel.from_xml_path(str(p))
    assert m.njnt == 400 and m.nu == 400
    data = mujoco.MjData(m)
    mujoco.mj_step(m, data, nstep=20)
    assert np.isfinite(data.qpos).all() and np.abs(data.qacc).max() < 1e6
    assert mujoco.MjModel.from_xml_path(str(u)).njnt == 400
    tip = kin.structure(d).worlds({"j0": 30.0})[d.leaves()[-1].path][:3, 3]
    assert np.isfinite(tip).all() and tip[2] < 100 - 1000  # the whole chain turned down 30 deg
