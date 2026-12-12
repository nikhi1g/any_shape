"""A part far from convex collides as the hulls of its slabs, not as its own hull."""
import re

import numpy as np

from test_dyn_kinematics import arm_design


def u_design():
    from build123d import Box, Pos
    from anyshape.model import Node
    d = arm_design(-90, 30)
    u = Node("u", "u", "reference", shape_key="u", world=[1, 0, 0, 1000, 0, 1, 0, 0, 0, 0, 1, 20, 0, 0, 0, 1])
    d.root.children.append(u)
    d.provider.shapes["u"] = Box(60, 20, 40) - Pos(0, 0, 5) * Box(30, 22, 30)  # slot 30 wide, 30 deep
    return type(d)(None, d.root, d.provider, rev="test")


def test_a_ball_drops_into_a_u_slot(tmp_path):
    import mujoco
    from anyshape.sim import mjcf
    path = mjcf.export(u_design(), tmp_path)
    text = path.read_text()
    assert set(re.findall(r'name="([^"]*):hull\d+"', text)) == {"u"}  # convex parts stay one geom
    assert 2 <= text.count('name="u:hull') <= 8
    ball = ('<body name="ball"><freejoint/><inertial pos="0 0 0" mass="0.01" diaginertia="2.6e-7 2.6e-7 2.6e-7"/>'
            '<geom type="sphere" size="0.008" contype="2" conaffinity="1"/></body></worldbody>')
    path.write_text(text.replace("</worldbody>", ball, 1))
    m = mujoco.MjModel.from_xml_path(str(path))
    d = mujoco.MjData(m)
    mujoco.mj_forward(m, d)
    g = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, "u")
    assert m.geom_contype[g] == 0 and m.geom_conaffinity[g] == 0  # the U's own mesh is only seen
    jb = m.body_jntadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "ball")]
    a, dv = m.jnt_qposadr[jb], m.jnt_dofadr[jb]
    d.qpos[a: a + 7] = [-5, 0, 0, 1, 0, 0, 0]  # out of the way while the machine settles
    for _ in range(int(1.0 / m.opt.timestep)):
        mujoco.mj_step(m, d)
    d.qpos[a: a + 7] = [*d.geom_xpos[g][:2], d.geom_xpos[g][2] + 0.06, 1, 0, 0, 0]
    d.qvel[dv: dv + 6] = 0
    for _ in range(int(1.0 / m.opt.timestep)):
        mujoco.mj_step(m, d)
    k = m.geom_dataid[g]  # the U's corners where it is now: the machine it is on may settle and tip
    v = m.mesh_vert[m.mesh_vertadr[k]: m.mesh_vertadr[k] + m.mesh_vertnum[k]] @ d.geom_xmat[g].reshape(3, 3).T
    v = v + d.geom_xpos[g]
    z = d.qpos[a + 2]
    # in the slot: above its floor (18 mm over the bottom), below the rims (on the U's hull: 8 mm above them)
    assert v[:, 2].min() + 0.01 < z < v[:, 2].max() - 0.01, (z, v[:, 2].min(), v[:, 2].max())


def test_a_face_that_ends_on_a_cut_does_not_send_the_part_back_to_its_hull():
    # two blocks 40 mm apart as one part: the slab after the first block holds only that block's end face
    from build123d import Box, Pos
    from anyshape.model import Design
    from anyshape.sim import mjcf
    d = Design.of({"posts": Box(10, 10, 10) + Pos(50, 0, 0) * Box(10, 10, 10)})
    hulls = mjcf._slabs(d, d.node("posts"))
    assert len(hulls) == 2  # one hull a block, none across the gap
    import io

    import trimesh
    spans = sorted(tuple(trimesh.load(io.BytesIO(b), file_type="stl").bounds[:, 0].round(3)) for b in hulls)
    assert spans == [(-5.0, 5.0), (45.0, 55.0)]
