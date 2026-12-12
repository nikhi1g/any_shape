"""desk_lamp: a desk lamp with a weighted base and a 300 mm arm that tilts, an LED strip powered
from USB, under $35.

A printed base holds a 2.5 lb cast iron weight plate on a boss through its hole; a 3/4 in oak dowel
stands in the boss's bore as the post. A printed hinge block caps the post; the printed fork at the
end of the arm straddles it on an M5 bolt with a nylon insert nut, tightened until the arm holds its
angle (level to 60 degrees up). The arm is a 300 mm piece of the same dowel; a 5 V LED strip with its
own USB lead sticks under it and plugs into a USB port.

Millimetres. The base stands on Z=0; the arm reaches along +X.
"""
import math

from anyshape import Assembly, P, assembly, buy, part, requirement, revolute

PLATE = {"d": 165.0, "t": 20.0, "hole": 26.2, "mass_g": 1134.0}
# CAP Barbell 2.5 lb standard plate: mass 2.5 lb (datasheet, the listing's rating); 6.5 in (165 mm)
# across and 0.79 in (20 mm) thick from a retailer listing (estimate); 1 in bar hole (estimate).
DOWEL_D = 19.05  # 3/4 in oak dowel (datasheet: the listing's size)
OAK_G_CM3 = 0.75  # red oak, air dry (estimate; USDA Wood Handbook gives 0.63 to 0.75)
GAP = 0.15  # radial clearance of a dowel in a printed bore (design)
FLOOR, BORE_Z, COLLAR = 3.0, 1.5, 25.0  # base floor, bore bottom, collar above the plate (mm)
TAB_W, CHEEK = 16.0, 5.0  # hinge tab width and each fork cheek's thickness (mm)
STRIP = {"w_per_m": 6.0, "v": 5.0, "width": 10.0, "pitch": 50.0, "g_per_m": 25.0}
# 5 V SMD2835 LED strip, 60 LEDs/m: 6 W/m, a cut mark every 50 mm, 10 mm wide and about 25 g/m are
# typical listing values for this type, not read from a datasheet or weighed (estimate).
USB_A = 0.5  # a USB 2.0 port supplies 5 unit loads of 100 mA (USB 2.0 specification, 7.2.1; datasheet)
ROOT = 40.0  # pivot to the arm dowel's end: 25 mm and more from the hinge, so no finger gap (ISO 13854)
PRESS_N = 2.0  # a hand pressing on the end of the arm to tilt it (estimate: the hinge's hold over 300 mm)


def _on():
    from build123d import Align
    return (Align.CENTER, Align.CENTER, Align.MIN)


@part(material="PETG", process="fdm", color="#768390")
def base(diameter=P(175.0, 170, 210, "mm", "the plate's 165 mm plus walls; the printer bed (210 mm) caps it")):
    "Printed foot: a dish for the weight plate, a boss through its hole and a collar with the post's bore. On Z=0."
    from build123d import Cylinder, Pos
    top = FLOOR + PLATE["t"]
    body = Cylinder(diameter / 2, top, align=_on())
    body -= Pos(0, 0, FLOOR) * Cylinder(PLATE["d"] / 2 + 1.0, PLATE["t"] + 1, align=_on())
    body += Pos(0, 0, FLOOR) * Cylinder(PLATE["hole"] / 2 - 0.2, PLATE["t"], align=_on())
    body += Pos(0, 0, top) * Cylinder(PLATE["hole"] / 2 - 0.2, COLLAR, align=_on())  # as wide as the boss: no overhang
    body -= Pos(0, 0, BORE_Z) * Cylinder(DOWEL_D / 2 + GAP, top + COLLAR, align=_on())
    return body, {"seat": Pos(0, 0, FLOOR), "bore": Pos(0, 0, BORE_Z)}


@part(bought=True, mass_g=PLATE["mass_g"], mass_kind="datasheet", solid=False,  # a thin web in a rim,
      color="#444c56")  # drawn as its envelope
def weight_plate():
    "2.5 lb standard (1 in) cast iron weight plate, flat on Z=0."
    from build123d import Cylinder
    return Cylinder(PLATE["d"] / 2, PLATE["t"], align=_on()) - Cylinder(PLATE["hole"] / 2, PLATE["t"], align=_on())


def oak_g(length):
    return round(math.pi / 4 * DOWEL_D ** 2 * length * OAK_G_CM3 / 1000, 1)


@part(bought=True, mass_kind="estimate", color="#c69026")
def dowel(length=P(260.0, 50, 914, "mm", "cut from a 36 in dowel")):
    "3/4 in oak dowel cut to length, along Z from Z=0."
    from build123d import Cylinder, Pos
    return Cylinder(DOWEL_D / 2, length, align=_on()), {"top": Pos(0, 0, length)}


@part(material="PETG", process="fdm", color="#768390")
def hinge_block():
    "Printed cap over the post's top: a socket 25 mm deep and a round tab with the M5 pivot hole. Origin at the post's top."
    from build123d import Box, Cone, Cylinder, Pos, Rot
    r = DOWEL_D / 2 + GAP
    body = Pos(0, 0, -25) * Cylinder(14.0, 30.0, align=_on())
    body += Pos(0, 0, 11) * Box(22.0, TAB_W, 12.0)  # inside the socket's top face: no overhang
    body += Pos(0, 0, 17) * Rot(90, 0, 0) * Cylinder(11.0, TAB_W)
    body -= Pos(0, 0, -25) * Cylinder(r, 25.0, align=_on()) + Cone(r, 0.5, 1.2 * r, align=_on())  # roof at 50 deg
    body -= Pos(0, 0, 17) * Rot(90, 0, 0) * Cylinder(2.75, TAB_W + 2)  # M5 clearance, ISO 273 medium
    return body, {"pivot": Pos(0, 0, 17) * Rot(90, 0, 0), "post": Pos(0, 0, 0)}


@part(material="PETG", process="fdm", color="#768390")
def fork():
    "Printed fork at the arm's root: two cheeks on the pivot and a block with the arm's socket along +X. Pivot at the origin, axis Z."
    from build123d import Box, Cylinder, Pos, Rot
    z0 = TAB_W / 2 + 0.2  # 0.2 mm each side of the tab
    body = None
    for s in (-1, 1):
        zc = s * (z0 + CHEEK / 2)
        cheek = Pos(0, 0, zc) * Cylinder(11.0, CHEEK) + Pos(ROOT / 2, 0, zc) * Box(ROOT, 22.0, CHEEK)
        body = cheek if body is None else body + cheek
    body += Pos(ROOT + 12, 0, 0) * Box(24.0, 28.0, 2 * (z0 + CHEEK))
    body -= Pos(ROOT, 0, 0) * Rot(0, 90, 0) * Cylinder(DOWEL_D / 2 + GAP, 25.0, align=_on())
    body -= Cylinder(2.75, 2 * (z0 + CHEEK) + 2)  # M5 clearance
    return body, {"arm": Pos(ROOT, 0, 0) * Rot(0, 90, 0)}


@assembly
def arm(length=P(300.0, 150, 600, "mm", "the brief: 300 mm"),
        strip=P(250.0, 50, 550, "mm", "LED strip length, cut at a 50 mm mark")):
    "The tilting arm: fork, dowel and the LED strip under it. Pivot at the origin; X along the arm, Y up."
    from build123d import Pos, Rot
    a = Assembly()
    f = a.add("fork", fork())
    a.add("dowel", dowel(length=length), at=f["arm"], contact=True, mass_g=oak_g(length))
    a.add("strip", buy("usb_led_strip_5v", size=(strip, STRIP["width"], 2.0), mass_g=round(strip / 1000 * STRIP["g_per_m"], 1)),
          at=Pos(ROOT + length - 10 - strip / 2, -DOWEL_D / 2, 0) * Rot(90, 0, 0), contact=True)
    return a


@assembly
def desk_lamp(plate=P(1, 0, 1, "", "the 2.5 lb plate in the base; 0 shows what it is for")):
    "Weighted base, post, hinge and the tilting arm. The strip's own USB lead runs down the post to a USB port: nothing to wire."
    a = Assembly()
    b = a.add("base", base())
    if plate:
        a.add("plate", weight_plate(), at=b["seat"], contact=True)
    post = a.add("post", dowel(length=260.0), at=b["bore"], contact=True, mass_g=oak_g(260.0))
    h = a.add("hinge", hinge_block(), at=post["top"], port="post", contact=True)
    # ponytail: 0 to 60 deg is the range of use, not a stop: friction holds the arm, and nothing in the
    # geometry stops it below level (tipping is checked at level, the longest reach, so it stays the
    # worst case). Trigger: an arm that should rest at level by itself. Upgrade: a lug between the
    # fork's cheeks that lands on the hinge's tab at level, swept with `anyshape sim sweep arm`.
    a.add("arm", arm(), at=h["pivot"], contact=True, joint=revolute(0.0, 60.0))  # `anyshape pose arm=30`
    a.add("bolt", buy("M5 x 35 bolt and nyloc nut", dia=5, length=35, mass_g=8.0, loose=True))
    return a


# -- requirements -------------------------------------------------------------------------------
def _arm_tip(design):
    n = design.node("arm/dowel")
    w, L = n.world, n.params.get("length", 300.0)
    return w[3] + w[2] * L, w[7] + w[6] * L, w[11] + w[10] * L


@requirement
def does_not_tip_with_the_arm_level(design):
    "Does not tip with the arm level, with a hand pressing 2 N down on the end of the arm."
    from anyshape.model import Finding
    from anyshape.sim import statics
    tip = _arm_tip(design)
    # By hand: moment of the arm about the post (fork, dowel, strip) plus 2 N at the tip, against the
    # whole weight about the base's edge on the arm's side. The check below sums every part.
    r = statics.tipping(design, force=(0.0, 0.0, -PRESS_N), at=tip, payload=False)
    ok = r["stable"]
    return Finding("info" if ok else "error", "requirement.ok" if ok else "requirement.fail", "",
                   f"does_not_tip_with_the_arm_level: arm end at {tip[0]:.0f} mm, {PRESS_N:g} N down on it; "
                   f"line of action {r['margin_mm']:.1f} mm inside the base's edge; mass {r['mass_g']:.0f} g ({r['mass_kind']})",
                   value=r["margin_mm"], limit=0.0, unit="mm", kind=r["mass_kind"],
                   hint="" if ok else "a wider base (set base.diameter=N) or a shorter arm")


@requirement
def led_current_within_usb(design):
    "The LED strip draws no more than a USB 2.0 port supplies (500 mA), with 20 % to spare."
    from anyshape.model import Finding
    length = design.node("arm").params["strip"]
    i, limit = STRIP["w_per_m"] * length / 1000 / STRIP["v"], USB_A  # I = P / V
    ok = i <= limit / 1.2
    return Finding("info" if ok else "error", "requirement.ok" if ok else "requirement.fail", "",
                   f"led_current_within_usb: {i * 1000:.0f} mA for {length:.0f} mm of strip at "
                   f"{STRIP['w_per_m']:g} W/m and {STRIP['v']:g} V (estimate), against {limit * 1000:.0f} mA "
                   f"(USB 2.0 specification 7.2.1)",
                   value=round(i, 3), limit=round(limit / 1.2, 3), unit="A", kind="estimate",
                   hint="" if ok else "a shorter strip (set arm.strip=N, a multiple of 50)")


MU_PETG = 0.2  # static friction, printed PETG on printed PETG (estimate: the low end of polymer pairs, not measured)
NUT_K = 0.2  # nut factor, torque = K F d, plain steel threads (datasheet: Shigley's Mechanical Engineering Design, 8-27)
FINGERS_NM = 0.5  # what fingers turn on a short hex key (estimate, not measured)


@requirement
def hinge_holds_the_arm(design):
    "The hinge's friction holds the arm level against its own weight, with the nut tightened by fingers alone."
    from anyshape.model import Finding
    from anyshape.sim import statics
    pivot = design.node("arm").world
    torque = sum(i["mass_g"] / 1000 * statics.G0 * (i["com"][0] - pivot[3]) for i in statics.mass_points(design, "arm")) / 1000
    ro, ri = 11.0, 2.75  # tab face against each cheek: outer radius, M5 clearance hole
    r_f = 2 / 3 * (ro ** 3 - ri ** 3) / (ro ** 2 - ri ** 2)  # friction radius of an annulus, uniform pressure
    clamp = torque / (MU_PETG * r_f / 1000 * 2)  # two faces
    nut = NUT_K * clamp * 0.005
    ok = nut <= FINGERS_NM / 2
    return Finding("info" if ok else "error", "requirement.ok" if ok else "requirement.fail", "",
                   f"hinge_holds_the_arm: the arm turns the pivot with {torque:.2f} N m; two faces "
                   f"(friction {MU_PETG} estimate, radius {r_f:.1f} mm) hold it with {clamp:.0f} N of clamp, "
                   f"{nut:.3f} N m on the M5 nut (nut factor {NUT_K}, Shigley); fingers give about {FINGERS_NM} N m (estimate)",
                   value=round(nut, 3), limit=FINGERS_NM / 2, unit="N m", kind="estimate",
                   hint="" if ok else "a lighter arm, or a spring washer under the nut")


OAK_MOR = 99.0  # northern red oak at 12 % moisture, MPa (USDA Wood Handbook FPL-GTR-282, Table 5-3a; datasheet)
LAYERS = 0.5  # share of PETG strength left when bending pulls printed layers apart (estimate)


@requirement
def post_holds_the_press(design):
    "The post and the base's printed collar keep a safety factor of 3 in bending with the arm level and 2 N on its end."
    from anyshape.lib import materials
    from anyshape.model import Finding
    from anyshape.sim import calc, statics
    x0 = design.node("post").world[3]
    # Vertical loads at a reach bend the post by the same moment at every height (simple bending).
    m = sum(i["mass_g"] / 1000 * statics.G0 * (i["com"][0] - x0) for i in statics.mass_points(design, "arm"))
    m += PRESS_N * (_arm_tip(design)[0] - x0)
    s_oak = m / calc.run("section_round", d=DOWEL_D)["out"]["Z"]
    D, d = PLATE["hole"] - 0.4, DOWEL_D + 2 * GAP  # the collar: an annulus around the post's bore
    s_petg = m / (math.pi * (D ** 4 - d ** 4) / (32 * D))  # Z of an annulus (Roark Table A.1)
    oak, petg = OAK_MOR / s_oak, materials.get("PETG")["yield_mpa"] * LAYERS / s_petg
    ok = min(oak, petg) >= 3.0
    return Finding("info" if ok else "error", "requirement.ok" if ok else "requirement.fail", "",
                   f"post_holds_the_press: {m / 1000:.2f} N m on the post; oak dowel {s_oak:.1f} MPa, safety factor "
                   f"{oak:.0f}; printed collar {s_petg:.1f} MPa, safety factor {petg:.0f} with layers pulled apart "
                   f"(half strength, estimate)", value=round(min(oak, petg), 1), limit=3.0, kind="estimate",
                   hint="" if ok else "a thicker collar, or a shorter arm")
