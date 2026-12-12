"""rc_car: a 1:18 radio-controlled camera car, rear-wheel drive, front steering, under $150.

The radio is Wi-Fi: the ESP32-CAM streams video and takes commands from a phone, drives the
steering servo and the motor driver. Two TT gearmotors drive the rear wheels, one each, so the
car needs no differential. A micro servo steers the front wheels through a centre-arm linkage:
the servo arm, the two knuckle arms and the tie rod form parallelograms, so every arm turns by
the same angle and the tie rod slides sideways (parallel steering, no Ackermann).

Millimetres. +X forward, +Y left, +Z up; the wheels stand on Z=0. Wheelbase 170 mm: a 3 m car at
1:18 is 167 mm [computed].
"""
from anyshape import Assembly, P, assembly, buy, continuous, part, ref, requirement, revolute

R_WHEEL = 32.5  # wheel_65mm, Adafruit 3766 [datasheet]
W_WHEEL = 26.0
AXLE_Z = R_WHEEL
REAR_X, FRONT_X = -85.0, 85.0
KING_Y = 24.0  # kingpin, each side
STUB = 21.0  # kingpin to front wheel centre
ARM = 15.0  # steering arm length, knuckles and servo alike
LOCK = 20.0  # steering lock each way, degrees
PLATE_Z = (18.5, 21.5)  # chassis plate: ground clearance 18.5 mm
TT_NM = 0.078  # TT gearmotor stall at 6 V, Adafruit 3777 [datasheet]
TT_DEG_S = 250 * 6.0  # 250 rpm no load at 6 V, Adafruit 3777 [datasheet], as deg/s
MG90S_NM = 0.18  # 1.8 kg.cm at 4.8 V, typical MG90S listing [estimate]
MG90S_DEG_S = 600.0  # 0.1 s per 60 deg at 4.8 V, typical listing [estimate]


def _box(x0, x1, y0, y1, z0, z1):
    from build123d import Box, Pos
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def _cyl(d, z0, z1, x=0.0, y=0.0):
    from build123d import Cylinder, Pos
    return Pos(x, y, (z0 + z1) / 2) * Cylinder(d / 2, z1 - z0)


@part(material="PETG", process="fdm", color="#768390")
def chassis(t=P(3.0, 2, 6, "mm"), post_h=P(40.0, 20, 60, "mm")):
    """One printed plate: narrow at the axles so the wheels turn clear, wide between them for the
    battery and the driver, ears for the kingpins, and an upright post the camera screws to.
    Printed flat, the post standing up: no support."""
    z0, z1 = PLATE_Z[1] - t, PLATE_Z[1]
    p = _box(-120, 108, -15, 15, z0, z1)  # spine
    p += _box(-25, 40, -42, 42, z0, z1)  # centre deck, between the wheels
    p += _box(40, 50, -24, 24, z0, z1)  # narrower ahead of it, where the front wheels swing in
    p += _box(FRONT_X - 4, FRONT_X + 4, -KING_Y - 3.5, KING_Y + 3.5, z0, z1)  # kingpin ears
    for s in (1, -1):
        p -= _cyl(3.2, z0 - 1, z1 + 1, FRONT_X, s * KING_Y)  # M3 kingpin screw
    return p + _box(50, 53, -14, 14, z1, z1 + post_h)  # camera post


@part(material="PETG", process="fdm", color="#768390")
def knuckle(side=P(1, -1, 1, "", "1 left, -1 right", (1, -1))):
    """Kingpin boss, stub axle out to the wheel, steering arm back to the tie rod. Origin on the
    kingpin axis at axle height."""
    from build123d import Location, Pos, Rot
    k = _cyl(8, -8, 8)
    from build123d import Cylinder
    stub = Pos(0, side * STUB / 2, 0) * Rot(90, 0, 0) * Cylinder(2.5, STUB)
    k += stub + _box(-ARM, 0, -3, 3, 5, 9)
    k += _cyl(6, 5, 9, -ARM)
    k -= _cyl(3.2, -9, 9)  # kingpin screw
    k -= _cyl(2.2, 4, 10, -ARM)  # tie rod pin
    return k, {"axle": Location((0, side * STUB, 0), (-90 * side, 0, 0)), "arm_end": Pos(-ARM, 0, 9)}


@part(material="PETG", process="fdm", color="#768390")
def tie_rod(span=P(2 * KING_Y, 30, 80, "mm")):
    "A bar from the left knuckle arm to the right one; the servo arm pins to its middle. Origin at its left end."
    r = _box(-3, 3, -span - 3, 3, 0, 3)
    for y in (0, -span / 2, -span):
        r -= _cyl(2.2, -1, 4, 0, y)
    return r


@part(material="PETG", process="fdm", color="#768390")
def servo_arm(drop=P(8.7, 0, 20, "mm")):
    "On the servo horn: an arm to the tie rod's middle and a pin down into it."
    return _box(-3, ARM + 3, -3, 3, 0, 3) + _cyl(1.8, -drop, 0, ARM)  # +X: the servo is turned to face back


@assembly
def steering(lock=P(LOCK, 5, 30, "deg")):
    """Servo, servo arm, two knuckles and the tie rod. The servo arm is the one actuated joint; the
    knuckles and the tie rod follow it through couplings, as the parallelograms make them."""
    from build123d import Pos, Rot
    a = Assembly()
    sv = a.add("servo", buy("mg90s"), at=Pos(FRONT_X + 6, 0, PLATE_Z[1]) * Rot(0, 0, 180), contact=True)
    a.add("arm", servo_arm(), at=sv["horn"] * Pos(0, 0, 1), contact=True,
          joint=revolute(-lock, lock, effort=MG90S_NM, velocity=MG90S_DEG_S))
    kl = a.add("knuckle_l", knuckle(side=1), at=(FRONT_X, KING_Y, AXLE_Z), contact=True, joint=revolute(-lock, lock))
    kr = a.add("knuckle_r", knuckle(side=-1), at=(FRONT_X, -KING_Y, AXLE_Z), contact=True, joint=revolute(-lock, lock))
    a.add("tie_rod", tie_rod(), at=kl["arm_end"], contact=True, joint=revolute(-lock, lock))
    a.add("wheel_fl", buy("wheel_65mm"), at=kl["axle"], port="axle", fit="press", joint=continuous())
    a.add("wheel_fr", buy("wheel_65mm"), at=kr["axle"], port="axle", fit="press", joint=continuous())
    a.couple("knuckle_l", "arm")
    a.couple("knuckle_r", "arm")
    a.couple("tie_rod", "arm", ratio=-1.0)
    return a


@assembly
def rc_car(kerb_mm=P(15.0, 0, 150, "mm", "height of the lip in front of the car, for sim drive"),
           kerb_x=P(160.0, 120, 2000, "mm")):
    "The car on a road, with a kerb ahead of it."
    from build123d import Pos, Rot
    a = Assembly()
    c = a.add("chassis", chassis())
    a.add("steering", steering(), contact=True)
    for side, s in (("l", 1), ("r", -1)):
        rot = Rot(0, -90, 0) if s > 0 else Rot(180, 0, 0) * Rot(0, -90, 0)
        m = a.add(f"motor_{side}", buy("tt_motor"), at=Pos(REAR_X - 11, s * 10, AXLE_Z) * rot, contact=True)
        a.add(f"wheel_r{side}", buy("wheel_65mm"), at=m["shaft"] * Pos(0, 0, 5), port="axle", fit="press",
              joint=continuous(effort=TT_NM, velocity=TT_DEG_S))
    a.add("battery", buy("lipo_2s_1000"), at=Pos(-10, -4, PLATE_Z[1]) * Rot(0, 0, 90), contact=True)
    a.add("buck", buy("buck_converter_5v"), at=Pos(-10, 0, PLATE_Z[1] + 16) * Rot(0, 0, 90), contact=True)
    a.add("driver", buy("motor_driver_l298n"), at=(26.5, 0, PLATE_Z[1]), contact=True)
    a.add("camera", buy("esp32_cam"), at=Pos(53.3, 0, PLATE_Z[1] + 21) * Rot(0, 90, 0) * Rot(0, 0, 90), contact=True)
    if kerb_mm > 0:
        a.add("kerb", ref("kerb", height=kerb_mm, depth=150, width=400, road=400), at=(kerb_x, 0, 0))
    # power: the pack feeds the driver directly and everything else through the 5 V buck
    a.wire("battery.out", "driver.vs", awg=22)
    a.wire("battery.out", "buck.in", awg=22)
    for g in ("driver.gnd", "buck.gnd"):
        a.wire("battery.gnd", g, awg=22)
    for p in ("camera.5v_in", "steering/servo.vplus"):
        a.wire("buck.out", p)
    for g in ("camera.gnd", "steering/servo.gnd"):
        a.wire("buck.gnd", g)
    # the firmware caps the duty at 90%: 7.4 V less the bridge's drop stays under the motors' 6 V
    a.wire("driver.out1", "motor_l.mplus", v_max=6)
    a.wire("driver.out2", "motor_l.mminus")
    a.wire("driver.out3", "motor_r.mplus", v_max=6)
    a.wire("driver.out4", "motor_r.mminus")
    for gpio, pin in (("gpio12", "in1"), ("gpio13", "in2"), ("gpio14", "in3"), ("gpio15", "in4")):
        a.wire(f"camera.{gpio}", f"driver.{pin}", signal="motor direction and PWM")
    a.wire("camera.gpio2", "steering/servo.signal", signal="steering PWM")
    return a


@requirement
def steering_sweeps_clear(design):
    "The front wheels turn lock to lock without touching the chassis, the servo or each other."
    from anyshape.sim.kinematics import sweep
    bad = [f for f in sweep(design, "steering/arm", steps=24) if f.severity == "error"]
    return not bad, "; ".join(f.msg for f in bad) or "steering clear over its whole range, 24 steps"


@requirement
def drives_over_the_kerb(design):
    "From rest, the rear motors carry the car up the lip ahead of it without tipping over."
    from anyshape.sim.dynamics import drive
    r = drive(design, seconds=3.0)
    far = design.node("").params["kerb_x"] + 150 + 50  # past the kerb's 150 mm top, with room
    ok = r["distance_mm"] > far and not r["tipped"]
    return ok, (f"{r['distance_mm']:.0f} mm in 3 s, tilt up to {r['max_tilt_deg']:.0f} deg, "
                + ("and it tipped" if r["tipped"] else "and it did not tip"))


@requirement
def within_budget(design):
    "Everything bought and printed, within $150."
    from anyshape.bom import rollup
    t = rollup(design)["totals"]
    return t["complete"] and not t["over"], f"{t['total_usd']:.2f} USD of {t['budget_usd']:.0f}"
