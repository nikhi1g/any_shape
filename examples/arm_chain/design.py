"""arm_chain: a serial arm of `dof` revolute joints, written once as a loop.

Joints alternate: odd joints turn about the arm's own axis (yaw), even joints bend it (pitch).
At zero pose the arm stands straight up. Each link is one printed part with a pocket for the servo
of the next joint; the base holds the first. With alternating joints there are only two distinct
links and one servo, so a 400 joint arm builds four shapes.
"""
from anyshape import Assembly, P, assembly, buy, part, requirement, revolute

SERVO_NM = 0.88  # MG996R stall, 9 kg.cm at 4.8 V, Waveshare listing SKU 15299, read 2026-12-12 [datasheet]
HOLD_SF = 2.0  # a servo holds a steady load at half its stall torque or less [estimate, common practice]
SERVO_BODY = (40.7, 19.7, 44.6)  # MG996R body L x W x H in mm, without the mounting ears [datasheet]
CLEAR = 0.5  # gap around the servo in its pocket, each side [estimate]
WALL = 1.2  # pocket wall: three 0.4 mm perimeters [estimate]
# The pocket in a link's own axes: the servo's height across the link (X), its width in the plane a
# pitch joint turns in (Y, where thickness costs travel), its length along the link (Z).
POCKET = (SERVO_BODY[2] + 2 * CLEAR, SERVO_BODY[1] + 2 * CLEAR, SERVO_BODY[0] + 2 * CLEAR)
# ponytail: the servo is its body's envelope (no ears, no spline) and its output is not on the axis
# of the joint it drives; the pocket opens on +Y and nothing holds the servo in. Upgrade when the
# arm is built for real: the spline on the joint axis, the ears screwed to the pocket rim.


@part(material="PETG", process="fdm", color="#768390")
def base(d=P(90.0, 64, 300, "mm"), h=P(24.0, 23, 100, "mm")):
    "Foot of the arm, bolted to a bench; the first servo lies flat in a pocket open to the bench."
    from build123d import Box, Cylinder, Pos, Rot
    px, py, pz = POCKET[2], POCKET[0], POCKET[1]  # the servo flat: its length X, its height Y, its width up
    s = Pos(0, 0, h / 2) * Cylinder(d / 2, h) - Pos(0, 0, (pz - 1) / 2) * Box(px, py, pz + 1)
    servo = Pos(0, SERVO_BODY[2] / 2, CLEAR + SERVO_BODY[1] / 2) * Rot(90, 0, 0)  # box Y up, box Z to -Y
    return s, {"tip": Pos(0, 0, h), "servo": servo}


@part(material="PETG", process="fdm", color="#539bf5")
def link(length=P(58.0, 58, 300, "mm"), d=P(24.0, 10, 100, "mm"), root_pitch=False, tip_pitch=False):
    """One link along its own +Z, root at Z=0, tip at Z=length: a box around a servo pocket at its
    tip end. A pitch end is a knuckle across X, centred on the joint and on one side (tip -X, root
    +X), so the two halves of a joint sit side by side; at zero pose the arm continues straight."""
    from build123d import Box, Cylinder, Pos, Rot
    r = d / 2
    px, py, pz = POCKET
    z0 = r + 1 if root_pitch else 0.5
    z1 = length - (r + 1 if tip_pitch else 0.5)
    if z1 - z0 < pz + 2 * WALL:
        raise ValueError(f"a {length:g} mm link is too short for its servo pocket: "
                         f"at least {pz + 2 * WALL + length - (z1 - z0):.1f} mm with d={d:g}")
    w, t = px + 2 * WALL, py + 2 * WALL
    zc = z1 - WALL - pz / 2
    s = Pos(0, 0, (z0 + z1) / 2) * Box(w, t, z1 - z0)
    s -= Pos(0, (t / 2 + 1 - py / 2) / 2, zc) * Box(px, py / 2 + t / 2 + 1, pz)  # open on +Y
    if root_pitch:  # knuckle on +X, no thicker than the link so it prints on its side, and a web up to the body
        s += Pos(r / 2 + 0.5, 0, 0) * Rot(0, 90, 0) * Cylinder(min(r, t / 2), r - 1)
        s += Pos(r / 2 + 0.5, 0, (z0 + 1) / 2) * Box(r - 1, r * 1.2, z0 + 1)
    if tip_pitch:  # knuckle on -X
        s += Pos(-r / 2 - 0.5, 0, length) * Rot(0, 90, 0) * Cylinder(min(r, t / 2), r - 1)
        s += Pos(-r / 2 - 0.5, 0, (z1 - 1 + length) / 2) * Box(r - 1, r * 1.2, length - z1 + 1)
    turn = Rot(0, 90, 0)  # port Z along the link's X
    return s, {"root": turn if root_pitch else Rot(0, 0, 0),
               "tip": Pos(0, 0, length) * (turn if tip_pitch else Rot(0, 0, 0)),
               "servo": Pos(-SERVO_BODY[2] / 2, 0, zc) * turn}  # box Z across X, box X along the link


# the library's mg996r (55 g, its datasheet mass) as its body's envelope, with the offer read
SERVO = buy("mg996r", size=SERVO_BODY, price=4.99, supplier="Waveshare", pn="15299",
            url="https://waveshare.com/MG996R-Servo.htm", date="2026-12-12")


@assembly
def arm_chain(dof=P(6, 1, 400, "", "number of joints"), length=P(58.0, 58, 300, "mm"),
              reach=P(150.0, 0, 180, "deg", "a yaw joint's travel either way"),
              fold=P(95.0, 0, 180, "deg", "a pitch joint's travel either way; past 100 a link folds onto the one below")):
    """A serial arm: one loop adds each link at the tip of the one before, on a revolute joint, and
    each joint's servo in the pocket of what it turns against (the base, then each link)."""
    a = Assembly()
    prev = a.add("base", base())
    for i in range(dof):
        pitch = i % 2 == 1
        lim = fold if pitch else reach
        a.add(f"s{i + 1}", SERVO, at=prev["servo"], contact=True, drives=[f"j{i + 1}"], actuator="servo")
        prev = a.add(f"j{i + 1}", link(length=length, root_pitch=pitch, tip_pitch=not pitch and i + 1 < dof),
                     at=prev["tip"], port="root", contact=True,
                     joint=revolute(-lim, lim, effort=SERVO_NM, velocity=300))
    return a


def held(design) -> list:
    """`(path, kg, lever mm)` for each pitch joint: the mass of everything beyond it (links and
    servos, each at its own centre of mass) and that mass's lever with the arm held out level."""
    from anyshape.sim.kinematics import leaf_mass
    place, pitch = {"base": 0}, {}  # link jK is at place K along the arm; a servo is where it sits
    for n in design.root.children:
        if n.name.startswith("j"):
            place[n.name] = int(n.name[1:])
            if n.params.get("root_pitch"):
                pitch[place[n.name]] = n
    sums = {}  # place -> (grams, grams times height in mm)
    for n in design.leaves():
        k = place.get(n.name, place.get(str((n.meta or {}).get("on") or "").strip("/")))
        if k is None:
            continue
        g, c, _, _ = leaf_mass(design, n)
        a, b = sums.get(k, (0.0, 0.0))
        sums[k] = (a + g, b + g * float(c[2]))
    out, g, gz = [], 0.0, 0.0
    for k in sorted(sums, reverse=True):  # from the tip down: what lies beyond each joint
        g, gz = g + sums[k][0], gz + sums[k][1]
        n = pitch.get(k)
        if n is not None and g:
            out.append((n.path, g / 1000, gz / g - float(n.world[11])))  # the joint's height, arm upright
    return out


@requirement
def joints_hold_the_arm_out_straight(design):
    "Every pitch joint holds what lies beyond it, servos included, with the arm held out level (worst case)."
    from anyshape.sim import calc
    worst = None
    for path, kg, lever in held(design):
        r = calc.run("servo_arm_torque", m=kg, L=lever, angle=0, T_rated=SERVO_NM, sf=HOLD_SF)
        if worst is None or r["out"]["torque"] > worst[1]["out"]["torque"]:
            worst = (path, r, kg, lever)
    if worst is None:
        return True, "no pitch joint"
    path, r, kg, lever = worst
    return bool(r["out"]["ok"]), (f"{path} needs {r['out']['torque']:.2f} N m of {SERVO_NM} (safety "
                                  f"{r['out']['sf_actual']:.2f}): {kg * 1000:.0f} g at {lever:.0f} mm")
