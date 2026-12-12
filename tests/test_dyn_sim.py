"""Drive and drop on a four-wheeled cart, and the `sim` command end to end."""
import json

from test_dyn_designs import build, pos, rot


def cart(effort=2.0, velocity=180.0, load_g=0.0):
    from build123d import Box, Cylinder
    shapes = {"chassis": Box(300, 200, 40), "wheel": Cylinder(50, 20), "load": Box(40, 40, 600)}
    tree = {"chassis": {"shape": "chassis", "frame": pos(0, 0, 80)}}
    if load_g:
        tree["load"] = {"shape": "load", "frame": pos(0, 0, 400), "mass_g": load_g}
    for name, x, y, side in (("fl", 100, 125, -90), ("fr", 100, -125, 90), ("rl", -100, 125, -90), ("rr", -100, -125, 90)):
        tree[name] = {"shape": "wheel", "frame": pos(x, y, 50) @ rot("x", side), "meta": {"friction": 0.9},
                      "joint": {"kind": "continuous", "value": 0.0, "effort": effort, "velocity": velocity}}
    return build(tree, shapes, "cart")


def test_drive_plan_mirrors_the_right_side():
    from anyshape.sim.dynamics import drive_plan
    fwd, signs = drive_plan(cart())
    assert abs(abs(fwd[0]) - 1) < 1e-9
    assert signs["fl"] == signs["rl"] == -signs["fr"] == -signs["rr"]


def test_drive_flat_rolls_without_slip_and_uphill_slower():
    from anyshape.sim.dynamics import drive
    flat = drive(cart(), seconds=2.0)
    assert not flat["tipped"]
    rated = 3.14159 * 50  # mm/s at 180 deg/s on a 50 mm wheel
    assert 0.8 * rated * 2 < flat["distance_mm"] < 1.02 * rated * 2, flat
    assert abs(flat["slip"]) < 0.05 and abs(flat["drift_mm"]) < 10, flat
    # holding on 25 deg takes m g sin(25) r / 4 = 0.157 N*m per wheel (3.03 kg, r = 50 mm)
    weak = drive(cart(effort=0.1), seconds=2.0, slope_deg=25)
    strong = drive(cart(effort=0.3), seconds=2.0, slope_deg=25)
    assert weak["distance_mm"] < 0 < 0.8 * flat["distance_mm"] < strong["distance_mm"], (weak, strong)
    assert all(w["peak"] >= 0.099 for w in weak["wheels"].values())


def test_drop_lands_with_the_free_fall_speed():
    from anyshape.sim.dynamics import drop
    r = drop(cart(), height_mm=200)
    assert abs(r["impact_speed_mm_s"] - r["expected_speed_mm_s"]) / r["expected_speed_mm_s"] < 0.03, r
    assert r["peak_force_n"] > r["mass_g"] / 1000 * 9.81 and not r["tipped"] and r["peak_g"] > 1


def test_sim_command(tmp_path):
    from anyshape.context import Ctx, Host
    from anyshape.commands import sim
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "cart"}))
    d = cart()

    class H(Host):
        def design(self, project):
            return d

    def call(*argv):
        out = []
        ctx = Ctx(H(), str(tmp_path), json_mode=True, out=out.append, err=out.append)
        return sim.run(list(argv), ctx), [json.loads(x) if x.startswith("{") else x for x in out]

    code, rows = call("joints")
    assert code == 0 and rows[-1] == {"_": "dof", "n": 4} and rows[0]["kind"] == "continuous"
    code, rows = call("list")
    assert rows[0]["name"] == "base" and rows[0]["parts"] == 1
    code, rows = call("urdf")
    assert code == 0 and rows[0]["file"] == "out/sim/cart.urdf" and (tmp_path / rows[0]["file"]).is_file()
    code, rows = call("mjcf")
    assert (tmp_path / "out/sim/cart.xml").is_file()
    code, rows = call("drive", "--seconds", "1")
    assert code == 0 and rows[0]["_"] == "drive" and rows[0]["distance_mm"] > 50 and len(rows) == 5
    code, rows = call("sweep", "fll")
    assert code == 1 and "fl" in rows[0]
    code, rows = call("reach", "fl", "--samples", "10")
    assert code == 0 and rows[0]["joints"] == ["fl"]
    code, _ = call("bogus")
    assert code == 2


def cart_and_kerb(h, mu=0.5):
    """The cart facing a kerb of height `h` (a reference object, so a fixed world body).

    Friction 0.5 everywhere: at 0.9 a four-wheel drive can climb the face itself, as the rear
    wheels press the front ones on it and its friction lifts them (up to mu^2 W > W / 2)."""
    from build123d import Box
    from anyshape.model import Design, Node
    d = cart()
    for n in d.root.children:
        n.meta["friction"] = mu
    kerb = Node("kerb", "kerb", "reference", shape_key="kerb", meta={"friction": mu},
                world=[1, 0, 0, 350, 0, 1, 0, 0, 0, 0, 1, h / 2, 0, 0, 0, 1])
    d.root.children.append(kerb)
    d.provider.shapes["kerb"] = Box(200, 600, h)
    return Design(None, d.root, d.provider, rev="kerb")


def test_drive_climbs_a_low_lip_and_stops_at_a_kerb_taller_than_the_wheel():
    from anyshape.sim.dynamics import drive
    low = drive(cart_and_kerb(10), seconds=3.0)
    high = drive(cart_and_kerb(80), seconds=3.0)
    face = 350 - 100 - 100  # the front axle travels this far to reach the kerb face
    assert low["distance_mm"] > face + 100 and not low["tipped"], low  # front axle well onto the kerb
    assert high["distance_mm"] < face and high["slip"] > 0.5, high  # stopped below it, wheels spinning


def test_across_a_slope_it_tips_where_statics_says():
    """Across the slope it tips over the downhill wheels' outer edges once
    tan(slope) > half track / height of the centre of mass (wheels grip: mu 0.9)."""
    import math
    from anyshape.sim import kinematics as kin
    from anyshape.sim.dynamics import rollout
    d = cart(load_g=5000)
    m = {p: kin.link_mass(d, l, kin.link_frames(d)[p]) for p, l in kin.structure(d).links.items()}
    tot = sum(x["mass_g"] for x in m.values())
    z = sum(x["mass_g"] * (kin.link_frames(d)[p][:3, :3] @ x["com"] + kin.link_frames(d)[p][:3, 3])[2]
            for p, x in m.items()) / tot
    limit = math.degrees(math.atan(135.0 / z))  # outer wheel edge at 125 + 10 mm
    assert 20 < limit < 35
    stays = rollout(d, seconds=1.5, slope_deg=limit - 4, heading_deg=90)
    tips = rollout(d, seconds=1.5, slope_deg=limit + 4, heading_deg=90)
    assert not stays["tipped"] and stays["max_tilt_deg"] < 3, stays
    assert tips["tipped"], tips


def test_wheel_motors_sized_from_an_uphill_rollout():
    """Holding speed on 15 deg takes m g sin(15) r in all, shared by every wheel (four wheels held
    at one speed without slip split it as their contacts give, so no wheel is asserted to carry
    more). The peak sits above the cruise (it accelerates), and the sizing covers the peak."""
    import math
    from anyshape.sim.dynamics import size_motors
    r = size_motors(cart(), slope_deg=15)
    mass = (300 * 200 * 40 + 4 * math.pi * 50 ** 2 * 20) * 1e-6  # kg at 1 g/cm^3
    hold = mass * 9.81 * math.sin(math.radians(15)) * 0.050 / 4
    wheels = [r["joints"][p] for p in ("fl", "fr", "rl", "rr")]
    total = sum(w["cruise"] for w in wheels)
    assert 0.9 * 4 * hold < total < 1.3 * 4 * hold and all(w["ok"] for w in wheels), (wheels, hold)
    assert all(0.15 * total < w["cruise"] < 0.35 * total for w in wheels), wheels
    assert all(w["peak"] >= w["cruise"] and abs(w["needed"] - 1.5 * w["peak"]) < 1e-3 for w in wheels)


def test_a_towed_reference_follows_the_hitch():
    from build123d import Box
    from anyshape.model import Design, Node
    from anyshape.sim.dynamics import Sim, drive_plan
    d = cart()
    # a 2 kg trailer behind the chassis, hitched at the chassis' rear face (x = -150, z = 80)
    d.root.children.append(Node("trailer", "trailer", "reference", shape_key="trailer", meta={"towed": True, "mass_g": 2000, "friction": 0.05},
                                world=[1, 0, 0, -300, 0, 1, 0, 0, 0, 0, 1, 40, 0, 0, 0, 1],
                                joint={"kind": "fixed", "frame": [1, 0, 0, -150, 0, 1, 0, 0, 0, 0, 1, 80, 0, 0, 0, 1]}))
    d.provider.shapes["trailer"] = Box(250, 200, 80)
    D = Design(None, d.root, d.provider)
    sim = Sim(D, base="free")
    tb = sim.mj.mj_name2id(sim.model, sim.mj.mjtObj.mjOBJ_BODY, "ref:trailer")
    assert sim.model.body_mass[tb] == 2.0
    sim.run(0.3, {})
    x0, c0 = sim.data.xpos[tb][0], sim.com()[0]
    sim.run(1.0, {p: s * 180 for p, s in drive_plan(D)[1].items()})
    moved_trailer = (sim.data.xpos[tb][0] - x0) * 1000
    assert moved_trailer > 80 and abs(moved_trailer - (sim.com()[0] - c0)) < 30, (moved_trailer, sim.com()[0] - c0)
