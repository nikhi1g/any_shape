"""A chain written as siblings (each placed on the one before, `meta["on"]`) is a serial chain,
and inverse kinematics moves a coupled follower with its leader."""
import math

import numpy as np

from test_dyn_designs import build, pos, rot


def sibling_arm(n=3, length=100.0):
    """`n` links side by side in one assembly, link i placed on link i-1's tip: at the built pose
    they stand in a line along +X, each turning about Y at its root."""
    from build123d import Box, Pos
    j = {"kind": "revolute", "lo": -120.0, "hi": 120.0, "value": 0.0, "effort": 2.0}
    tree = {"base": {"shape": "base", "frame": pos(0, 0, -20)}}
    for i in range(n):
        tree[f"j{i}"] = {"shape": "link", "frame": pos(i * length, 0, 0) @ rot("x", -90),
                         "joint": dict(j), "ports": {"tip": pos(length, 0, 0)},
                         "meta": {"on": f"j{i - 1}"} if i else {}}
    # a rigid tool placed on the last link, and a part placed on the base (not moving)
    tree["tool"] = {"shape": "tool", "frame": pos(n * length, 0, 0), "meta": {"on": f"j{n - 1}"}}
    tree["cover"] = {"shape": "tool", "frame": pos(0, 0, -40), "meta": {"on": "base"}}
    return build(tree, {"base": Box(40, 40, 20), "link": Pos(length / 2, 0, 0) * Box(length - 10, 8, 8),
                        "tool": Box(10, 10, 10)}, "sib")


def test_siblings_on_each_other_form_a_serial_chain(tmp_path):
    import mujoco
    from anyshape.sim import kinematics as k, mjcf, urdf
    d = sibling_arm()
    js = {j["path"]: j for j in k.joints(d)}
    assert [js[p]["parent_link"] for p in ("j0", "j1", "j2")] == ["base", "j0", "j1"]
    links = {l.name: l for l in k.links(d)}
    assert "tool" in links["j2"].leaves and "cover" in links["base"].leaves
    # turning j0 by 90 deg about its +Y axis swings the whole line, and the tool at its end, down
    w = k.structure(d).worlds({"j0": 90.0})
    assert np.allclose(w["tool"][:3, 3], [0, 0, -300], atol=1e-6)
    assert np.allclose(w["cover"], k.mat(d.node("cover").world))
    p, axes = k.chain_fk(d, "tool", {"j0": 90.0, "j1": -90.0})
    assert [a[0] for a in axes] == ["j0", "j1", "j2"] and np.allclose(p, [200, 0, -100], atol=1e-6)
    # the moving set of a sweep is the chain beyond the joint
    assert k.structure(d).carried("j1") == {"j1", "j2", "tool"}
    # the exported models nest the bodies the same way
    m = mujoco.MjModel.from_xml_path(str(mjcf.export(d, tmp_path)))
    body = lambda nm: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, nm)  # noqa: E731
    assert m.body_parentid[body("j2")] == body("j1") and m.body_parentid[body("j1")] == body("j0")
    u = mujoco.MjModel.from_xml_path(str(urdf.export(d, tmp_path)))
    assert u.njnt == 3


def test_ik_on_a_sibling_chain_reaches_the_point():
    from anyshape.sim import kinematics as k
    d = sibling_arm()
    target = (150.0, 0.0, -150.0)
    r = k.ik(d, "tool", target)
    assert r["reached"], r
    assert np.allclose(k.chain_fk(d, "tool", r["values"])[0], target, atol=0.5)


def test_ik_moves_a_follower_with_its_leader():
    """Two links on one gear train: the second turns at -1x the first. IK may move only the
    leader, and the point it reports is where the coupled pair puts the tip."""
    from build123d import Box, Pos
    from anyshape.sim import kinematics as k
    j = {"kind": "revolute", "lo": -170.0, "hi": 170.0, "value": 0.0, "effort": 1.0}
    d = build({"a": {"shape": "l", "frame": rot("x", -90), "joint": dict(j),
                     "children": {"b": {"shape": "l", "frame": pos(100, 0, 0),
                                        "joint": {**j, "leader": "a", "ratio": -1.0, "offset": 0.0},
                                        "ports": {"tip": pos(100, 0, 0)}}}}},
              {"l": Pos(50, 0, 0) * Box(90, 6, 6)}, "pair")
    # with b = -a the tip stays level: it reaches (100 + 100 cos a... ) at height -100 sin a
    a = 30.0
    target = (100 * math.cos(math.radians(a)) + 100, 0.0, -100 * math.sin(math.radians(a)))
    r = k.ik(d, "a/b:tip", target)
    assert r["reached"] and list(r["values"]) == ["a"] and abs(r["values"]["a"] - a) < 0.5, r
    assert k.reach(d, "a/b:tip", samples=200)["joints"] == ["a"]


def test_a_400_link_chain_written_as_siblings_nests_exports_and_steps():
    import time
    import mujoco
    from anyshape.sim import kinematics as k, mjcf
    d = sibling_arm(n=400, length=30.0)
    t = time.perf_counter()
    assert k.dof(d) == 400 and len(k.structure(d).chain("tool")) == 400
    xml, files, _ = mjcf.build(d, base="fixed")
    m = mujoco.MjModel.from_xml_string(xml, files)
    data = mujoco.MjData(m)
    mujoco.mj_step(m, data, nstep=20)
    assert np.isfinite(data.qpos).all() and time.perf_counter() - t < 5.0
    body = lambda nm: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, nm)  # noqa: E731
    assert m.body_parentid[body("j399")] == body("j398")
