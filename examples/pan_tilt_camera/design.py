"""pan_tilt_camera: a Wi-Fi camera on two micro servos, for a shelf, under $60.

The ESP32-CAM streams video; its free pins are few and its timers serve the camera, so a
Raspberry Pi Pico drives the two SG90 servos and takes commands from it over a UART. One 5 V
supply feeds everything. Printed in PETG: the base (with the Pico inside), the pan bracket that
carries the tilt servo, and the camera head.

Millimetres. +X is where the camera looks at zero pan, +Z up; the base stands on Z=0.
"""
from anyshape import Assembly, P, assembly, buy, part, requirement, revolute

SG90_NM = 0.196  # 2.0 kg.cm at 4.8 V, Waveshare SG90 page (SKU 15286), read 2026-12-12 [datasheet]
SG90_DEG_S = 500.0  # about 0.12 s per 60 deg at 4.8 V [estimate]
BASE = (70.0, 50.0, 32.0)  # outside of the base box
WALL = 2.4
SERVO = dict(x=22.5, y=12.2, tz=15.9, ox=6.0, horn=28.7, holes=27.8)  # the library's micro servo
TILT_AXIS = 16.0  # tilt axis above the pan horn
TILT_LO, TILT_HI = -60.0, 90.0  # up 60, down 90: the post lifts the head clear of the base
POST = 40.0  # height of the post the pan servo stands on
UP_Y = -6.0  # the bracket's upright: its face the tilt servo's tabs sit on


def _box(x0, x1, y0, y1, z0, z1):
    from build123d import Box, Pos
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def _cyl(d, h, at=(0, 0, 0), axis="z"):
    from build123d import Align, Cylinder, Pos, Rot
    c = Cylinder(d / 2, h, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return Pos(*at) * {"z": Rot(0, 0, 0), "x": Rot(0, 90, 0), "y": Rot(-90, 0, 0)}[axis] * c


@part(material="PETG", process="fdm", color="#768390")
def base(x=P(BASE[0], 60, 150, "mm"), y=P(BASE[1], 40, 150, "mm"), z=P(BASE[2], 28, 80, "mm")):
    """A cover open underneath, standing on the shelf: the Pico hangs from four bosses under its top, a
    wire hole under the post, a cable slot at the back. Printed top down, it needs no support."""
    from build123d import Pos, Rot
    top = z - WALL  # underside of the top
    b = _box(-x / 2, x / 2, -y / 2, y / 2, 0, z) - _box(-x / 2 + WALL, x / 2 - WALL, -y / 2 + WALL, y / 2 - WALL, -1, top)
    b -= _cyl(12, 8, (-SERVO["ox"], 0, top - 1))  # the servo leads go down the post
    b -= _box(-x / 2 - 1, -x / 2 + WALL + 1, -6, 6, -1, 8)  # cable slot
    for px, py in ((-23.5, -5.7), (-23.5, 5.7), (23.5, -5.7), (23.5, 5.7)):  # Pico holes
        b += _cyl(5, 3, (px, py - 12, top - 3)) - _cyl(1.8, 3, (px, py - 12, top - 3))
    return b, {"post": Pos(-SERVO["ox"], 0, z), "pico": Pos(0, -12, top - 3) * Rot(180, 0, 0)}


@part(material="PETG", process="fdm", color="#768390")
def post(h=P(POST, 20, 120, "mm")):
    "Hollow post the pan servo drops into, so the head can look straight down past the base. Origin under the servo's centre."
    from build123d import Pos
    p = _box(-18, 18, -12, 12, 0, h) - _box(-18 + WALL, 18 - WALL, -12 + WALL, 12 - WALL, -1, h - WALL)
    p -= _box(-SERVO["x"] / 2 - .4, SERVO["x"] / 2 + .4, -SERVO["y"] / 2 - .4, SERVO["y"] / 2 + .4, h - WALL - 1, h + 1)
    for hx in (-SERVO["holes"] / 2, SERVO["holes"] / 2):
        p -= _cyl(1.8, 6, (hx, 0, h - 5))  # self-tapping M2 for the servo's tabs
    for dx in (-13, 13):
        p += _box(dx - 3, dx + 3, -12, 12, 0, 3) - _cyl(2.2, 3, (dx, 0, 0))  # feet, screwed to the base
    return p, {"servo": Pos(0, 0, h)}


@part(material="PETG", process="fdm", color="#768390")
def pan_bracket():
    "On the pan servo's horn: a floor plate and an upright that holds the tilt servo on its side."
    b = _box(-24, 24, -10, 10, 0, 3) + _cyl(20, 3)
    up = _box(-24, 12, UP_Y - 3, UP_Y, 0, TILT_AXIS + 14)  # behind the horn screw, so a driver reaches it
    sx = -SERVO["ox"]
    up -= _box(sx - SERVO["x"] / 2 - .4, sx + SERVO["x"] / 2 + .4, UP_Y - 5, UP_Y + 1, TILT_AXIS - SERVO["y"] / 2 - .4, TILT_AXIS + SERVO["y"] / 2 + .4)
    for hx in (-SERVO["holes"] / 2, SERVO["holes"] / 2):
        up -= _cyl(1.8, 10, (sx + hx, UP_Y - 5, TILT_AXIS), "y")
    return b + up - _cyl(2.2, 5, (0, 0, -1))  # the horn screw


@part(material="PETG", process="fdm", color="#768390")
def camera_head():
    "On the tilt servo's horn: an arm and a plate the camera board screws to. Frame: Z the tilt axis, X forward."
    from build123d import Pos
    o = 8.0  # the hub stands the head off the horn, clear of the pan bracket
    h = _cyl(20, 3 + o) + _box(-8, 30, -12, 12, o, o + 3) + _box(30, 33, -22, 22, o, o + 33)
    for y in (-16, 16):
        h -= _cyl(2.2, 10, (29, y, o + 18), "x")  # M2 screws into the board's corners
    return h - _cyl(2.2, 4, (0, 0, -1)) - _cyl(5, o, (0, 0, 3)), {"board": Pos(33, 0, o + 18)}


@assembly
def tilt_head():
    "What the tilt servo turns: the head and the camera on it."
    from build123d import Rot
    a = Assembly()
    h = a.add("head", camera_head(), contact=True)  # screwed to the horn
    a.add("camera", buy("esp32_cam"), at=h["board"] * Rot(0, 90, 0))
    return a


@assembly
def pan_head(tilt_lo=P(TILT_LO, -90, 0, "deg"), tilt_hi=P(TILT_HI, 0, 90, "deg")):
    "What the pan servo turns: the bracket, the tilt servo and the tilted head."
    from build123d import Pos, Rot
    a = Assembly()
    a.add("bracket", pan_bracket(), contact=True)  # screwed to the horn
    s = a.add("tilt_servo", buy("sg90"), at=Pos(-SERVO["ox"], UP_Y - SERVO["tz"], TILT_AXIS) * Rot(-90, 0, 0), contact=True)
    a.add("tilt", tilt_head(), at=s["horn"], contact=True,
          joint=revolute(tilt_lo, tilt_hi, effort=SG90_NM, velocity=SG90_DEG_S))
    return a


PSU_PINS = {"out": {"type": "power_out", "v": [5.0, 5.25], "i_max": 2.5}, "gnd": {"type": "gnd"}}


@assembly
def pan_tilt_camera(pan_range=P(90.0, 10, 90, "deg", "each way from straight ahead")):
    "A shelf camera: pan and tilt from two micro servos, video over Wi-Fi."
    a = Assembly()
    b = a.add("base", base())
    p = a.add("post", post(), at=b["post"], contact=True)
    pan = a.add("pan_servo", buy("sg90"), at=p["servo"], port="mount", contact=True)
    a.add("pan", pan_head(), at=pan["horn"], contact=True,
          joint=revolute(-pan_range, pan_range, effort=SG90_NM, velocity=SG90_DEG_S))
    a.add("pico", buy("pico"), at=b["pico"])
    a.add("psu", buy("usb power supply 5.25 V 2.5 A, micro USB", price=8.25, supplier="Adafruit", pn="1995",
                     url="https://www.adafruit.com/product/1995", date="2026-12-12"), pins=PSU_PINS)
    for s in ("pico.vsys", "pan_servo.vplus", "pan/tilt_servo.vplus", "pan/tilt/camera.5v_in"):
        a.wire("psu.out", s)
    for s in ("pico.gnd", "pan_servo.gnd", "pan/tilt_servo.gnd", "pan/tilt/camera.gnd"):
        a.wire("psu.gnd", s)
    a.wire("pico.gp14", "pan_servo.signal", signal="pan PWM")
    a.wire("pico.gp15", "pan/tilt_servo.signal", signal="tilt PWM")
    a.wire("pico.gp0", "pan/tilt/camera.u0r", signal="UART TX to the camera")
    a.wire("pico.gp1", "pan/tilt/camera.u0t", signal="UART RX from the camera")
    return a


@requirement
def within_budget(design):
    "Everything bought, and the filament and machine time of the printed parts, within $60."
    from anyshape.bom import rollup
    r = rollup(design)
    t = r["totals"]
    unpriced = [l["key"] for l in r["lines"] if l["status"] == "unknown"]
    return t["complete"] and not t["over"], (f"{t['total_usd']:.2f} USD of {t['budget_usd']:.0f}"
                                             + (f"; unpriced: {', '.join(unpriced)}" if unpriced else ""))


@requirement
def both_joints_sweep_clear(design):
    "Pan and tilt each move through their whole range without touching anything."
    from anyshape.sim.kinematics import sweep
    bad = [f for j in ("pan", "pan/tilt") for f in sweep(design, j, steps=36) if f.severity == "error"]
    return not bad, "; ".join(f.msg for f in bad) or "pan and tilt clear over their ranges, 36 steps each"


@requirement
def tilt_servo_holds_the_head(design):
    "The tilt servo holds the head and camera level with a safety factor of 1.5 or more."
    from anyshape.sim import calc
    from anyshape.sim.kinematics import leaf_mass
    tot, mx = 0.0, 0.0
    pan_w = design.node("pan").world
    for p in ("pan/tilt/head", "pan/tilt/camera"):
        n = design.node(p)
        mass, com, _, _ = leaf_mass(design, n)
        tot += mass
        mx += mass * float(com[0] - pan_w[3])  # forward reach from the tilt axis, which is over the pan axis
    lever = mx / tot if tot else 0.0
    r = calc.run("servo_arm_torque", m=tot / 1000, L=abs(lever), angle=0, T_rated=SG90_NM, sf=1.5)
    return bool(r["out"]["ok"]), (f"{tot:.0f} g at {abs(lever):.1f} mm needs {r['out']['torque']:.4f} N m of "
                                  f"{SG90_NM} (safety {r['out']['sf_actual']:.1f})")
