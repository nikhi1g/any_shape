"""References the machine carries, towed references held at several points, and wheel radius."""
import pytest

from test_dyn_designs import flat, pos
from test_dyn_sim import cart


def with_ref(d, name, shape, at, meta=None, ports=None):
    from anyshape.model import Design, Node
    d.root.children.append(Node(name, name, "reference", shape_key=name, world=flat(at), local=flat(at),
                                meta=dict(meta or {}), ports={k: flat(v) for k, v in (ports or {}).items()}))
    d.provider.shapes[name] = shape
    return Design(None, d.root, d.provider, rev=name)


def test_a_reference_resting_on_the_machine_is_payload_and_the_ground_stays():
    from build123d import Box
    from anyshape.sim import kinematics as kin
    d = with_ref(cart(), "dish", Box(100, 100, 50), pos(0, 0, 125), {"mass_g": 2000})  # on the chassis top
    d = with_ref(d, "kerb", Box(200, 600, 40), pos(500, 0, 20))  # on the floor
    base = kin.structure(d).links["base"]
    assert "dish" in base.leaves and base.refs == ["kerb"]
    m = kin.link_mass(d, base, kin.link_frames(d)["base"])
    assert abs(m["mass_g"] - (300 * 200 * 40 * 1e-3 + 2000)) < 1.0
    d.node("dish").meta["payload"] = False  # said so: it stays a fixed world body
    assert "dish" in kin.Kin(d).links["base"].refs


def test_payload_on_a_moving_link_and_on_a_part_of_the_machine():
    from build123d import Box
    from anyshape.sim import kinematics as kin
    d = with_ref(cart(), "cup", Box(20, 20, 20), pos(0, 0, 0), {"on": "chassis"})  # on the floor, but on a part
    assert "cup" in kin.structure(d).links["base"].leaves


def test_a_towed_reference_held_at_two_ports():
    from build123d import Box
    from anyshape.sim import mjcf
    d = with_ref(cart(), "trailer", Box(250, 200, 80), pos(-300, 0, 40),
                 {"towed": True, "mass_g": 2000, "hitch": ["front", "low"]},
                 {"front": pos(150, 0, 40), "low": pos(150, 0, -20)})
    xml, _, _ = mjcf.build(d)
    assert xml.count("<connect ") == 2 and 'anchor="0.15 0 -0.02"' in xml
    d.node("trailer").meta["hitch"] = "nose"
    with pytest.raises(ValueError, match="no port 'nose'.*front, low"):
        mjcf.build(d)


def test_a_wheel_radius_is_its_geometry_not_the_axle_height():
    from anyshape.sim import kinematics as kin
    d = cart()
    assert abs(kin.radius(d, "fl") - 50.0) < 0.5
    from test_dyn_designs import rot
    tilted = kin.mat(d.node("fl").world) @ rot("z", 45)  # turned about its axle: its box corner dips 21 mm
    assert abs(kin.lowest(d, d.node("fl"), tilted)) < 0.5


def test_a_sweep_pushes_a_towed_reference_but_hits_a_fixed_one():
    from build123d import Box, Pos
    from anyshape.sim import kinematics as kin
    from test_dyn_designs import build
    tree = {"post": {"shape": "post"},
            "ram": {"shape": "ram", "frame": pos(0, 0, 50), "joint": {"kind": "revolute", "lo": -90.0, "hi": 90.0,
                                                                      "value": 0.0, "effort": 1.0}}}
    d = build(tree, {"post": Box(10, 10, 80), "ram": Pos(40, 0, 0) * Box(80, 10, 10)}, "push")
    d = with_ref(d, "bin", Box(40, 40, 40), pos(0, 60, 50), {"towed": True})
    assert not [f for f in kin.sweep(d, "ram", steps=12) if f.code == "sim.clash"]
    d.node("bin").meta["towed"] = False
    hit = [f for f in kin.sweep(d, "ram", steps=12) if f.code == "sim.clash"]
    assert hit and "bin" in hit[0].msg, hit


def test_a_towed_reference_is_held_by_the_port_it_was_added_by():
    from build123d import Box
    from anyshape.sim import mjcf
    d = with_ref(cart(), "trailer", Box(250, 200, 80), pos(-300, 0, 40), {"towed": True, "mass_g": 2000, "port": "front"},
                 {"front": pos(150, 0, 40)})
    xml = mjcf.build(d)[0]
    assert xml.count("<connect ") == 1 and 'anchor="0.15 0 0.04"' in xml


def test_a_hook_holds_the_weight_of_what_hangs_on_it():
    """A slider lifts a hook; a 1 kg towed load hangs from it. The hitch goes to the hook's link
    (the part nearest the hitch point), so sizing the slider counts the load's weight."""
    from build123d import Box
    from anyshape.sim.dynamics import size_motors
    from test_dyn_designs import build
    tree = {"post": {"shape": "post", "frame": pos(200, 0, 0)},
            "lift": {"shape": "hook", "frame": pos(0, 0, 200),
                     "joint": {"kind": "slider", "lo": -50.0, "hi": 50.0, "value": 0.0, "effort": 50.0}}}
    d = build(tree, {"post": Box(40, 40, 400), "hook": Box(20, 20, 20)}, "crane")
    d = with_ref(d, "load", Box(50, 50, 50), pos(0, 0, 150), {"towed": True, "mass_g": 1000, "hitch": "top"},
                 {"top": pos(0, 0, 25)})
    lift = size_motors(d)["joints"]["lift"]
    weight = (1000 + 8) * 1e-3 * 9.80665  # the load and the 8 g hook
    assert abs(lift["hold"] - weight) / weight < 0.05, lift


def test_a_towed_reference_rolls_on_its_jointed_wheels(monkeypatch):
    """A trolley, one solid of a box, an axle and two wheels, lists its wheels in lib.refs.JOINTED.
    Towed, each wheel is cut out of its mesh and its mass onto a child body on a hinge, and turns
    as the trolley is pulled: the arc it rolls is the way it went."""
    import math

    import numpy as np
    from build123d import Box, Cylinder, Pos, Rot
    from anyshape.lib import refs
    from anyshape.sim import mjcf
    from anyshape.sim.dynamics import Sim, drive_plan
    monkeypatch.setitem(refs.JOINTED, "trolley", [(f"wheel_{s}", "continuous", (0.0, y, 40.0), (0, 1, 0), (80.0, 20.0), 300.0)
                                                  for s, y in (("left", 90.0), ("right", -90.0))])
    wheel = Rot(90, 0, 0) * Cylinder(40, 20)
    shape = (Pos(50, 0, 60) * Box(140, 140, 60) + Pos(0, 0, 40) * Rot(90, 0, 0) * Cylinder(8, 200)
             + Pos(0, 90, 40) * wheel + Pos(0, -90, 40) * wheel)
    d = with_ref(cart(), "trolley", shape, pos(-300, 0, 0), {"towed": True, "mass_g": 3000, "hitch": "front"},
                 {"front": pos(150, 0, 80)})  # the chassis' rear face
    d.node("trolley").key = "trolley"
    xml, files, info = mjcf.build(d)
    assert info["towed"]["ref:trolley"] == {"mass_g": 2400.0, "kind": "estimate", "parts": {
        f"ref:trolley/wheel_{s}": {"mass_g": 300.0, "kind": "estimate"} for s in ("left", "right")}}
    assert xml.count('<joint name="ref:trolley/wheel_') == 2 and 'name="ref:trolley/wheel_left:roll" type="cylinder"' in xml
    cut = mjcf.jointed(d, d.node("trolley"))
    assert [p["name"] for p in cut] == ["wheel_left", "wheel_right", None]
    for p in cut[:2]:  # each wheel's triangles, and only those, in its own frame: Z the axle
        t = p["tris"]
        assert len(t) and np.abs(t[..., 2]).max() <= 10.5 and np.hypot(t[..., 0], t[..., 1]).max() <= 40.5
    assert len(cut[2]["tris"]) and np.abs(cut[2]["tris"][..., 1]).min() < 70.5  # the box stays with the body
    assert any(k.endswith("-trolley-body.stl") for k in files) and any(k.endswith("-trolley-wheel_left.stl") for k in files)
    sim = Sim(d, base="free")
    m, mj = sim.model, sim.mj
    body = mj.mj_name2id(m, mj.mjtObj.mjOBJ_BODY, "ref:trolley")
    wheels = [mj.mj_name2id(m, mj.mjtObj.mjOBJ_BODY, f"ref:trolley/wheel_{s}") for s in ("left", "right")]
    assert abs(m.body_mass[body] - 2.4) < 1e-9 and all(abs(m.body_mass[w] - 0.3) < 1e-9 for w in wheels)
    hinge = mj.mj_name2id(m, mj.mjtObj.mjOBJ_JOINT, "ref:trolley/wheel_left")
    assert m.jnt_type[hinge] == mj.mjtJoint.mjJNT_HINGE
    sim.run(0.3, {})
    x0, q0 = sim.data.xpos[body][0], sim.data.qpos[m.jnt_qposadr[hinge]]
    sim.run(1.0, {p: s * 180 for p, s in drive_plan(d)[1].items()})
    moved = (sim.data.xpos[body][0] - x0) * 1000
    rolled = abs(sim.data.qpos[m.jnt_qposadr[hinge]] - q0) * 40.0
    assert moved > 80 and abs(rolled - moved) < 0.1 * moved, (moved, rolled, math.degrees(rolled / 40))


def test_turning_parts_heavier_than_the_whole_are_refused():
    import numpy as np
    from anyshape.sim import mjcf
    part = {"mass_g": 600.0, "radius": 40.0, "width": 20.0, "frame": np.eye(4)}
    mb, com, inertia = mjcf._split_mass(1000.0, np.zeros(3), np.eye(3) * 1e6, [part])
    assert mb == 400.0 and np.allclose(com, 0)
    with pytest.raises(ValueError, match="turning parts weigh 1200 g, the whole only 1000 g"):
        mjcf._split_mass(1000.0, np.zeros(3), np.eye(3) * 1e6, [part, part])
