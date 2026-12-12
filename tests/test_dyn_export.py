"""URDF and MJCF export: they load, and their mass, joints and limits are the design's."""
import math
import xml.etree.ElementTree as ET

import numpy as np

from test_dyn_designs import build, pos, rot
from test_dyn_kinematics import arm_design


def with_kerb():
    from build123d import Box, Pos
    d = arm_design(-90, 30)
    from anyshape.model import Node
    kerb = Node("kerb", "kerb", "reference", shape_key="kerb",
                world=[1, 0, 0, 300, 0, 1, 0, 0, 0, 0, 1, -40, 0, 0, 0, 1])
    d.root.children.append(kerb)
    d.provider.shapes["kerb"] = Box(100, 300, 20)
    return type(d)(None, d.root, d.provider, rev="test")


def test_urdf_links_joints_limits_and_mass(tmp_path):
    from anyshape.sim import urdf
    import mujoco
    d = with_kerb()
    path = urdf.export(d, tmp_path)
    assert path.name == "t.urdf" and (tmp_path / "meshes" / "t-post.stl").stat().st_size > 84
    r = ET.parse(path).getroot()
    links = {l.get("name") for l in r.findall("link")}
    assert {"base", "arm", "arm/tip", "world", "ref:kerb"} <= links
    j = {x.get("name"): x for x in r.findall("joint")}
    assert j["arm"].get("type") == "revolute" and j["arm/tip"].get("type") == "continuous"
    lim = j["arm"].find("limit")
    assert math.isclose(float(lim.get("lower")), math.radians(-90), rel_tol=1e-8) and float(lim.get("effort")) == 2.0
    assert j["base_free"].get("type") == "floating" and j["ref:kerb"].get("type") == "fixed"
    mass = sum(float(l.find("inertial/mass").get("value")) for l in r.findall("link") if l.find("inertial") is not None)
    expect = sum(n.props["mass_g"] for n in d.leaves(("made",))) / 1000
    assert math.isclose(mass, expect, rel_tol=1e-6)
    m = mujoco.MjModel.from_xml_path(str(path))  # an outside parser reads it
    assert m.njnt >= 2


def test_mjcf_loads_and_keeps_mass_and_the_world_kerb(tmp_path):
    from anyshape.sim import mjcf
    import mujoco
    d = with_kerb()
    path = mjcf.export(d, tmp_path)
    m = mujoco.MjModel.from_xml_path(str(path))
    expect = sum(n.props["mass_g"] for n in d.leaves(("made",))) / 1000
    assert math.isclose(float(m.body_mass.sum()), expect, rel_tol=1e-3)
    kerb = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, "kerb")
    assert m.geom_bodyid[kerb] == 0  # a static world body
    assert m.nu == 1 and m.actuator_forcerange[0][1] == 2.0


def test_a_drop_keeps_references_on_the_ground():
    from anyshape.sim import mjcf
    import mujoco
    d = with_kerb()
    for lift in (1.0, 300.0):
        xml, files, info = mjcf.build(d, lift_mm=lift)
        m = mujoco.MjModel.from_xml_string(xml, files)
        data = mujoco.MjData(m)
        mujoco.mj_forward(m, data)
        kerb = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, "kerb")
        base = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "base")
        assert abs(data.geom_xpos[kerb][2] - 0.011) < 1e-6  # 20 mm kerb, its bottom 1 mm up
        assert abs(data.xpos[base][2] - (lift + 50) / 1000) < 1e-6  # the post's bottom (z = -50) at `lift`


def test_urdf_and_mjcf_put_the_joints_where_kinematics_does(tmp_path):
    """The simulator's own parsers place every joint where `chain_fk` does, at a bent pose."""
    import mujoco
    from anyshape.sim import kinematics as kin, mjcf, urdf
    from test_dyn_reach import two_link
    d = two_link()
    q = {"a1": 30.0, "a1/a2": -45.0}
    _, axes = kin.chain_fk(d, "a1/a2/l2:tcp", q)
    for path in (urdf.export(d, tmp_path / "u"), mjcf.export(d, tmp_path / "m")):
        m = mujoco.MjModel.from_xml_path(str(path))
        data = mujoco.MjData(m)
        for p, v in q.items():
            data.qpos[m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, p)]] = math.radians(v)
        mujoco.mj_kinematics(m, data)
        lift = 0.0 if path.suffix == ".urdf" else data.xpos[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "base")][2]
        for p, _, a in axes:
            j = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, p)
            assert np.allclose(data.xanchor[j] - [0, 0, lift], a[:3, 3] / 1000, atol=1e-6), (path.suffix, p)
            assert np.allclose(data.xaxis[j], a[:3, 2], atol=1e-6), (path.suffix, p)


def test_link_inertia_matches_the_simulators_own_mesh_inertia():
    """Mass, centre and inertia of each link, rolled up from the solids, against MuJoCo computing
    them itself from the meshes at the same density (1 g/cm^3, what the test parts carry)."""
    import re
    import mujoco
    from anyshape.sim import mjcf
    from test_dyn_reach import two_link
    xml, files, _ = mjcf.build(two_link(), base="fixed")
    ours = mujoco.MjModel.from_xml_string(xml, files)
    theirs_xml = re.sub(r"\s*<inertial [^>]*/>", "", xml).replace('inertiafromgeom="false"', 'inertiafromgeom="true"')
    theirs_xml = theirs_xml.replace('type="mesh"', 'type="mesh" density="1000"')
    theirs = mujoco.MjModel.from_xml_string(theirs_xml, files)
    for b in range(1, ours.nbody):
        assert np.isclose(ours.body_mass[b], theirs.body_mass[b], rtol=1e-3)
        assert np.allclose(ours.body_ipos[b], theirs.body_ipos[b], atol=1e-6)
        assert np.allclose(sorted(ours.body_inertia[b]), sorted(theirs.body_inertia[b]), rtol=2e-3)
