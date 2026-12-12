"""laundry_arm: a five joint arm on a low table that picks a sock off the floor and drops it in a basket, for $300.

Yaw, shoulder, elbow and wrist on hobby servos, and a gripper whose finger slides on a micro
servo. The arm stands on a steel plate so it does not tip when held out. The floor, table, sock
and basket are modeled as reference objects: they set the targets and count in fit, never in cost.

Millimetres. +Z up, the floor is Z=0, the table is centred on the origin. Each link's own frame
has X along the link and Z on its joint's axis; at zero pose the arm is held out level along +X.
"""
from anyshape import Assembly, P, assembly, buy, part, ref, requirement, revolute, slider

DS3218_NM = 1.765  # 18 kg.cm at 5 V, the supply here (21.5 at 6.8 V), DS3218 listings [estimate]
MG996R_NM = 1.079  # 11 kg.cm at 6 V, the library's mg996r drive [datasheet]
MG90S_NM = 0.177  # 1.8 kg.cm at 4.8 V (2.2 at 6 V), MG90S listings [estimate]
SG90_NM = 0.177  # the library's sg90 drive [estimate]
SOCK = (250.0, 90.0, 20.0)  # one adult sock, laid flat [estimate]
SOCK_G = 40.0  # the library's sock [estimate]
BASKET = (300.0, 240.0, 250.0)  # a small laundry basket [estimate]
SHOULDER_UP = 80.0  # shoulder axis above the turret's bottom
BASE_H = 50.0
PLATE = (160.0, 160.0, 6.0)  # steel ballast plate
GAP = 0.5
SERVO_OFF = 13.0  # a servo's horn face off the link's centre plane


def _box(x0, x1, y0, y1, z0, z1):
    from build123d import Box, Pos
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def _cyl(r, z0, z1):
    from build123d import Align, Cylinder, Pos
    return Pos(0, 0, z0) * Cylinder(r, z1 - z0, align=(Align.CENTER, Align.CENTER, Align.MIN))


def _axis(x=0.0, y=0.0, z=0.0):
    "A joint frame at (x, y, z) of an upright part, its Z on the horizontal axis (world -Y at zero yaw)."
    from build123d import Pos, Rot
    return Pos(x, y, z) * Rot(90, 0, 0)


@part(material="PLA", process="fdm", color="#768390")
def base(d=P(150.0, 100, 220, "mm"), h=P(BASE_H, 30, 80, "mm")):
    "A round foot with a pocket the yaw servo drops into, horn up at the centre."
    b = _cyl(d / 2, 0, h) - _box(-38, 18, -11, 11, 2, h + 1)
    from build123d import Pos
    return b, {"top": Pos(0, 0, h + GAP), "servo": Pos(-10, 0, 2)}


@part(material="PLA", process="fdm", color="#539bf5")
def turret(w=P(60.0, 40, 100, "mm")):
    "Turns on the yaw servo; carries the shoulder servo on a side cheek."
    t = _box(-w / 2, w / 2, -w / 2, w / 2, 0, 20)
    t += _box(-w / 2, 20, -w / 2 - 6, -w / 2, 0, SHOULDER_UP + 12)  # cheek the shoulder servo screws to
    return t, {"shoulder": _axis(0, 0, SHOULDER_UP), "servo": _axis(0, 0, SHOULDER_UP) * _off()}


def _off():
    from build123d import Pos
    return Pos(0, 0, -SERVO_OFF)


@part(material="PLA", process="fdm", color="#539bf5")
def link(length=P(280.0, 120, 400, "mm"), h=P(20.0, 16, 40, "mm"), t=P(20.0, 12, 30, "mm")):
    """A straight link: a round knuckle on the joint at its root, a bar to the next joint at its tip.
    The bar 20 mm deep, not 28: the 5 V shoulder servo holds the arm out level at safety 1.5 only this
    light. The knuckle keeps r 16 for the horn, and the bar stops 1 mm short of the next knuckle."""
    from build123d import Pos
    k = _cyl(16, -t / 2, t / 2)
    bar = _box(h / 2 + 1, length - 17, -h / 2, h / 2, -t / 2, t / 2)
    return k + bar, {"root": Pos(0, 0, 0), "tip": Pos(length, 0, 0), "servo": Pos(length, 0, 0) * _off()}


@part(material="PLA", process="fdm", color="#539bf5")
def hand(length=P(120.0, 80, 200, "mm")):
    "Wrist knuckle, a bar, and a fixed jaw under the moving finger. `grip` is between the jaws."
    from build123d import Pos, Rot
    j = length - 40
    h = _cyl(16, -10, 10) + _box(15, j, -12, 12, -10, 10)
    h += _box(j - 4, j, -30, 12, -10, 10) + _box(j - 4, length, -30, -24, -15, 15)  # web and fixed jaw
    return h, {"root": Pos(0, 0, 0), "finger": Pos(length - 20, -18, 0) * Rot(-90, 0, 0),
               "grip": Pos(length - 20, -21, 0), "servo": Pos(30, 0, 10) * Rot(0, 0, 0)}


@part(material="PLA", process="fdm", color="#adbac7")
def finger():
    "The moving jaw: slides away from the fixed jaw to open."
    return _box(-18, 18, -15, 15, 0, 6)


PSU_PINS = {"out": {"type": "power_out", "v": [5.0, 5.25], "i_max": 10.0, "kind": "estimate"}, "gnd": {"type": "gnd"}}
PLUG_PINS = {"in": {"type": "power_in", "v": [0, 5.25]},
             "out": {"type": "power_out", "v": [5.0, 5.25], "i_max": 10.0, "kind": "estimate"}}


@assembly
def laundry_arm(table_h=P(400.0, 300, 750, "mm"), at_x=P(320.0, 200, 380, "mm", "arm from the table's centre"),
                upper=P(280.0, 150, 400, "mm"), fore=P(280.0, 150, 400, "mm"),
                sock_x=P(560.0, 300, 900, "mm"), sock_y=P(120.0, -400, 400, "mm"),
                basket_x=P(560.0, 300, 900, "mm"), basket_y=P(-300.0, -600, 600, "mm")):
    "A sock picker: an arm on a low table, the sock on the floor beside it, the basket next to that."
    from build123d import Pos
    a = Assembly()
    a.add("floor", ref("floor", x=2000, y=1600))
    a.add("table", ref("table", x=800, y=500, height=table_h))
    a.add("sock", ref("sock", x=SOCK[0], y=SOCK[1], z=SOCK[2]), at=(sock_x, sock_y, 0), soft=8)  # the jaws may press 8 mm into it
    a.add("basket", ref("laundry_basket", x=BASKET[0], y=BASKET[1], h=BASKET[2]), at=(basket_x, basket_y, 0))
    pl = a.add("plate", buy("steel plate 160 x 160 x 6 mm", size=PLATE, mass_g=1206, price=14.99,
                            supplier="Amazon", url="https://www.amazon.com/s?k=steel+plate+6mm+160mm",
                            date="2026-12-12"), at=(at_x, 0, table_h), contact=True)
    b = a.add("base", base(), at=Pos(at_x, 0, table_h + PLATE[2]), contact=True)
    a.add("yaw_servo", buy("ds3218"), at=b["servo"], contact=True)
    t = a.add("turret", turret(), at=b["top"], contact=True,
              joint=revolute(-150, 150, effort=DS3218_NM, velocity=60))
    a.add("shoulder_servo", buy("ds3218"), at=t["servo"], port="horn", contact=True)
    u = a.add("upper", link(length=upper), at=t["shoulder"], port="root", contact=True,
              joint=revolute(-32, 90, effort=DS3218_NM, velocity=45))  # lower, the level arm meets the table: `sim sweep`
    a.add("elbow_servo", buy("mg996r"), at=u["servo"], port="horn", contact=True)
    f = a.add("fore", link(length=fore), at=u["tip"], port="root", contact=True,
              joint=revolute(-100, 100, effort=MG996R_NM, velocity=60))
    a.add("wrist_servo", buy("mg90s"), at=f["servo"], port="horn", contact=True)
    h = a.add("hand", hand(), at=f["tip"], port="root", contact=True,
              joint=revolute(-100, 100, effort=MG90S_NM, velocity=600))
    a.add("grip_servo", buy("sg90"), at=h["servo"], contact=True)
    a.add("finger", finger(), at=h["finger"], contact=True, joint=slider(0, 40, effort=5.0, velocity=60))
    a.add("psu", buy("5 V 10 A power supply", size=(160, 98, 42), mass_g=600, price=19.99, supplier="Amazon",
                     url="https://www.amazon.com/s?k=5V+10A+power+supply", date="2026-12-12", pins=PSU_PINS),
          at=(-200, 0, table_h), contact=True)
    a.add("plug", buy("dc_barrel_plug", role="estop", regulator="pass", mass_g=5, price=0.99,
                      supplier="Amazon", url="https://www.amazon.com/s?k=5.5x2.1+dc+barrel+plug",
                      date="2026-12-12"), pins=PLUG_PINS, at=(-100, 0, table_h), contact=True)
    a.add("pico", buy("pico"), at=(-50, 0, table_h), contact=True)
    a.wire("psu.out", "plug.in", awg=16)
    a.wire("psu.gnd", "pico.gnd", awg=16)
    servos = ("yaw_servo", "shoulder_servo", "elbow_servo", "wrist_servo", "grip_servo")
    for i, s in enumerate(servos):
        a.wire("plug.out", f"{s}.vplus", awg=18 if i < 3 else 22)
        a.wire("psu.gnd", f"{s}.gnd", awg=18 if i < 3 else 22)
        a.wire(f"pico.gp{10 + i}", f"{s}.signal", signal=f"{s.split('_')[0]} PWM")
    a.wire("plug.out", "pico.vsys", awg=22)
    return a


# -- checks ---------------------------------------------------------------------------------------
CHAIN = {  # joint: what it carries, the servo that drives it, and that servo's torque when the library lacks it
    "upper": (("upper", "elbow_servo", "fore", "wrist_servo", "hand", "grip_servo", "finger"), "shoulder_servo", DS3218_NM),
    "fore": (("fore", "wrist_servo", "hand", "grip_servo", "finger"), "elbow_servo", MG996R_NM),
    "hand": (("hand", "grip_servo", "finger"), "wrist_servo", MG90S_NM),
}


def _rated(design, servo, default):
    "The servo's stall torque from its library entry (so a swap counts), else the value written here."
    from anyshape.lib.catalog import lookup
    try:
        return float(lookup(design.node(servo).key)["drive"]["stall_nm"])
    except (KeyError, TypeError, ValueError):
        return default


def _targets(design):
    p = design.node("").params
    return {"sock": (p["sock_x"], p["sock_y"], SOCK[2] + 22), "basket": (p["basket_x"], p["basket_y"], BASKET[2] + 150)}


@requirement
def reaches_sock_and_basket(design):
    "The point between the jaws reaches 22 mm over the sock on the floor, and a drop point 150 mm over the basket."
    from anyshape.sim.kinematics import ik
    out, ok = [], True
    for name, xyz in _targets(design).items():
        r = ik(design, "hand:grip", xyz)
        ok &= r["reached"]
        out.append(f"{name} {'reached' if r['reached'] else 'missed by ' + str(r['error_mm']) + ' mm'}")
    return ok, "; ".join(out)


@requirement
def servos_hold_the_arm_out_level(design):
    """Each pitch servo holds what it carries, and the sock, with the arm held out level (the zero pose,
    the worst case) and a safety factor of 1.5: `calc servo_arm_torque`."""
    from anyshape.sim import calc
    from anyshape.sim.kinematics import leaf_mass
    worst, msgs = True, []
    for j, (carried, servo, fallback) in CHAIN.items():
        rated = _rated(design, servo, fallback)
        w = design.node(j).world
        m = mx = 0.0
        for p in carried:
            mass, com, _, _ = leaf_mass(design, design.node(p))
            m += mass
            mx += mass * ((com[0] - w[3]) ** 2 + (com[1] - w[7]) ** 2) ** 0.5
        tip = design.world_shape("hand").center()
        sock_l = ((tip.X - w[3]) ** 2 + (tip.Y - w[7]) ** 2) ** 0.5
        lever = (mx + SOCK_G * sock_l) / (m + SOCK_G)
        r = calc.run("servo_arm_torque", m=(m + SOCK_G) / 1000, L=lever, angle=0, T_rated=rated, sf=1.5)
        worst &= bool(r["out"]["ok"])
        msgs.append(f"{servo} {r['out']['torque']:.2f} of {rated} N m (safety {r['out']['sf_actual']:.1f})")
    return worst, "; ".join(msgs)


ARM = ["plate", "base", "yaw_servo", "turret", "shoulder_servo", "upper", "elbow_servo", "fore", "wrist_servo",
       "hand", "grip_servo", "finger"]


@requirement
def stands_with_the_arm_out(design):
    """The arm, standing on its plate, does not tip with the sock in its jaws: `tipping` with the plate as
    the support, so the jaws touching the floor do not count as a foot. Worst held out level, the zero pose."""
    from anyshape.sim.statics import tipping
    g = design.node("hand").world
    r = tipping(design, path=ARM, support="plate", force=(0, 0, -SOCK_G / 1000 * 9.80665), at=(g[3], g[7], g[11]),
                payload=False)
    return bool(r["stable"]), f"margin {r['margin_mm']:.0f} mm, {r['mass_g']:.0f} g ({r['kind']})"


@requirement
def within_budget(design):
    "Everything bought, and the filament and machine time of the printed parts, within $300."
    from anyshape.bom import rollup
    t = rollup(design)["totals"]
    return t["complete"] and not t["over"], f"{t['total_usd']:.2f} USD of {t['budget_usd']:.0f}"
