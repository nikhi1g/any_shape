"""gripper: a two-finger parallel gripper for a small robot arm, one servo, opens 60 mm, holds a
300 g can, under $45.

One MG996R servo turns a printed module 1, 20 tooth pinion. Two printed racks mesh on opposite sides
of it, so both jaws slide out together as it turns: the rack on +Y moves -X, the rack on -Y moves +X
(`a.couple`, 0.1745 mm a degree each). Each jaw is a rack with a printed finger screwed to its end; the
fingers rise above the racks and close on the can between them. The racks slide on a printed palm
between two guide walls; the palm stands on the servo's tabs on two legs.

The gripper is modeled pointing up, palm at Z=0 and the can above it; on the arm it points wherever the
wrist turns it. The arm's flange screws to the servo's free tab holes (not modeled).

Millimetres. The pinion's axis is Z through the origin; the fingers close along X.
"""
import math

from anyshape import Assembly, P, assembly, buy, part, ref, requirement, revolute, slider
from anyshape.lib import gears

M, Z, FACE = 1.0, 20, 10.0  # pinion module, teeth and face width (design); module 1 racks
R = M * Z / 2  # pitch radius, 10 mm (computed: d = m z, ISO 21771)
MM_PER_DEG = math.pi * R / 180  # rack travel a degree of pinion, 0.1745 mm (computed: s = r theta)
BACKLASH = 0.15  # pinion tooth thinned for running clearance (design)
RACK_H = 6.0  # rack back to its pitch line (design)
RACK_L, RACK_C = 32.0, 2.5 * math.pi  # rack length; its centre a half pitch off a tooth: a space faces the pinion
F0 = 13.0  # pinion axis to each finger's gripping face, jaws home (design): 26 mm closed
OPEN = 60.0  # the brief: opens 60 mm
TRAVEL = (OPEN / 2 - F0)  # each jaw's stroke, 17 mm (computed)
ZP = 2.0  # top of the palm: racks and pinion run from here up FACE
FINGER = {"t": 6.0, "w": 32.0, "top": 72.0, "tab": 16.0}  # thickness, width across Y, top above the palm's top,
# the tab's width across Y from the rack's back to the can's axis (design)

CAN = {"d": 53.0, "h": 134.0, "mass_g": 300.0}
# A slim 250 ml can: 53 mm across and 134 mm tall (estimate: typical slim can sizes, not measured);
# 300 g is the brief's own number. A 355 ml can is 66 mm across and does not fit in a 60 mm opening.
SERVO = "mg996r"
HOLD = 0.5  # share of the stall torque the servo holds the grip at (estimate: a hobby servo held at
# stall draws its stall current and overheats; half stall is a common sizing rule, not a datasheet value)
ETA = 0.9  # rack and pinion efficiency, printed, dry (estimate; cut steel spur gears reach 0.98)
MU = 0.3  # PETG on a painted aluminium can, dry (estimate: no measured value found; plastics on metal 0.2 to 0.4)
SF = 2.0  # the brief's can must not slip: safety factor on friction (design)
G = 9.81  # m/s2


def _on():
    from build123d import Align
    return (Align.CENTER, Align.CENTER, Align.MIN)


def _box(x0, x1, y0, y1, z0, z1):
    from build123d import Align, Box, Pos
    return Pos(x0, y0, z0) * Box(x1 - x0, y1 - y0, z1 - z0, align=(Align.MIN, Align.MIN, Align.MIN))


SERVO_X, TAB_X = -10.0, 49.5 / 2  # the servo's body centre from its spline (catalog model), its tab holes from the centre
TAB_TOP = -(44.6 - 26.6 - 2.6)  # top of the servo's tabs with its spline top at Z=0: -15.4 (catalog model)
LEGS = (SERVO_X - TAB_X, SERVO_X + TAB_X)  # standoffs on the tab holes, clear of the servo's body


@part(material="PETG", process="fdm", color="#768390")
def palm(length=P(72.0, 66, 120, "mm"), width=P(40.0, 40, 60, "mm")):
    "Printed palm: a plate with the horn's hole, two guide walls for the racks and the screw holes over the servo's tabs."
    from build123d import Cylinder, Pos
    x0, x1 = -40.0, length - 40.0
    body = _box(x0, x1, -width / 2, width / 2, ZP - 4, ZP)
    y = 10 + RACK_H + 0.3  # guide walls, 0.3 mm outside each rack's back
    body += _box(x0, x1, y, width / 2, ZP, ZP + FACE) + _box(x0, x1, -width / 2, -y, ZP, ZP + FACE)
    for x in LEGS:
        body -= Pos(x, 0, ZP - 5) * Cylinder(1.7, 6, align=_on())  # M3 clearance, ISO 273 medium
    body -= Pos(0, 0, ZP - 5) * Cylinder(11.0, 6, align=_on())  # the round horn (about 20 mm across, estimate) turns in here
    return body, {"under": Pos(0, 0, ZP - 4)}


@part(material="PETG", process="fdm", color="#768390")
def standoff():
    "Printed standoff between the palm and a servo tab, with the screw's hole. Top on Z=0, down -Z."
    from build123d import Cylinder, Pos
    h = ZP - 4 - TAB_TOP
    return _box(-4, 4, -9.85, 9.85, -h, 0) - Pos(0, 0, -h) * Cylinder(1.7, h, align=_on())


@part(material="PETG", process="fdm", color="#539bf5")
def pinion():
    "Printed module 1, 20 tooth pinion, screwed to the servo's round horn. On Z=0, axis Z, a tooth on +X."
    return gears.make_spur(M, Z, FACE, bore=3.0, backlash=BACKLASH)


@part(material="PETG", process="fdm", color="#539bf5")
def rack():
    "Printed module 1 rack with an end block for its finger. Pitch line on Y=0, teeth toward -Y, the finger's end at -X."
    from build123d import Pos, Rot
    r = Pos(RACK_C, 0, 0) * Rot(0, 0, 180) * gears.make_rack(M, RACK_L, FACE, RACK_H)
    return r + _box(-F0, RACK_C - RACK_L / 2 + 0.2, -1.0, RACK_H, 0, FACE)


@part(material="PETG", process="fdm", color="#c69026")
def finger(height=P(FINGER["top"], 40, 120, "mm", "top of the finger above the palm")):
    "Printed finger: a tab screwed to its rack's end and a plate rising above the racks. Gripping face on X=0 facing +X."
    t, w = FINGER["t"], FINGER["w"]
    tab = _box(-t, 0, RACK_H - FINGER["tab"], RACK_H, 0, FACE + 2)  # clear of the pinion: 13 mm and more from its axis
    plate = _box(-t, 0, -10 - w / 2, -10 + w / 2, FACE + 2, height)  # centred on the can's axis, 10 mm off the rack's
    return tab + plate


@assembly
def jaw():
    "A rack and its finger, in the frame the slider moves along Z: X is the rack's -Z here."
    from build123d import Pos, Rot
    a = Assembly()
    a.add("rack", rack(), at=Rot(0, 90, 0))
    a.add("finger", finger(), at=Rot(0, 90, 0) * Pos(-F0, 0, 0), contact=True)  # screwed to the rack's end
    a.add("screws", buy("M3 x 10 screw", dia=3, length=10, mass_g=1.0, loose=True), qty=2)
    return a


@assembly
def gripper(can=P(1, 0, 1, "", "1: the can in the grip; 0: empty, the whole range clear")):
    "Servo, pinion, two jaws on the palm, and the can held between the fingers."
    from build123d import Pos, Rot
    a = Assembly()
    a.add("servo", buy(SERVO), at=Pos(0, 0, 0), port="horn")
    a.add("palm", palm(), contact=True)
    for i, x in enumerate(LEGS):  # the palm stands on the servo's tabs; a screw through each, nut under the tab
        a.add(f"standoff_{i + 1}", standoff(), at=Pos(x, 0, ZP - 4), contact=True)
    a.add("tab_screws", buy("M3 x 25 screw and nut", dia=3, length=25, mass_g=1.5, loose=True), qty=2)
    hi = TRAVEL / MM_PER_DEG  # 97.4 deg opens 60 mm
    grip = (CAN["d"] / 2 - F0) / MM_PER_DEG  # 77.3 deg: fingers on the can
    hold = catalog_drive(SERVO)
    a.add("pinion", pinion(), at=Pos(0, 0, ZP), contact=True,  # meshes both racks: gears.mesh checks it
          joint=revolute(0.0, round(hi, 2), round(grip, 2) if can else 0.0, effort=hold["stall_nm"], velocity=hold["deg_s"]))
    for name, turn in (("jaw_a", 0), ("jaw_b", 180)):  # jaw_b is jaw_a turned half a turn about the pinion
        a.add(name, jaw(), at=Rot(0, 0, turn) * Pos(0, R, ZP) * Rot(0, -90, 0), joint=slider(0.0, TRAVEL), contact=True)
        a.couple(name, "pinion", ratio=MM_PER_DEG)  # both open as the pinion turns +Z
    if can:
        a.add("can", ref("drinks_can", d=CAN["d"], h=CAN["h"], mass_g=CAN["mass_g"]), at=Pos(0, 0, ZP + FACE + 1), contact=True)
    return a


def catalog_drive(key: str) -> dict:
    """The servo's stall torque and speed from the catalog's drive facts (datasheet, with their source)."""
    from anyshape.lib import catalog
    d = catalog.lookup(key)["drive"]
    return {"stall_nm": d["stall_nm"], "deg_s": round(d["no_load_rpm"] * 6, 1), "at_v": d["at_v"], "source": d["source"]}


# -- requirements -------------------------------------------------------------------------------
def _ok(name, ok, msg, value, limit, unit, kind, hint=""):
    from anyshape.model import Finding
    return Finding("info" if ok else "error", "requirement.ok" if ok else "requirement.fail", "",
                   f"{name}: {msg}", value=value, limit=limit, unit=unit, kind=kind, hint="" if ok else hint)


def grip_force_n(stall_nm: float) -> float:
    """Squeeze of each finger, N (computed): the pinion's torque T = r (F_a + F_b) with F_a = F_b."""
    return ETA * HOLD * stall_nm / (2 * R / 1000)


@requirement
def holds_the_can(design):
    "Friction of both fingers holds the can's weight twice over, the servo at half its stall torque."
    d = catalog_drive(SERVO)
    f = grip_force_n(d["stall_nm"])
    hold = 2 * MU * f  # two contact faces
    need = CAN["mass_g"] / 1000 * G
    sf = hold / need
    return _ok("holds_the_can", sf >= SF,
               f"{f:.1f} N a finger from {HOLD:g} x {d['stall_nm']:g} N m ({d['at_v']:g} V, datasheet) through a "
               f"{R:g} mm pinion at {ETA:g} efficiency; friction 2 x {MU:g} x {f:.1f} = {hold:.1f} N against "
               f"{need:.2f} N of can: {sf:.2f} times, {SF:g} needed", round(sf, 2), SF, "x", "estimate",
               "a larger servo, a smaller pinion or rubber finger pads (a higher friction coefficient)")


@requirement
def opens_60_mm(design):
    "The fingers open 60 mm at the pinion's top of range, and close to under the can's diameter."
    hi = float((design.node("pinion").joint or {}).get("hi", 0.0))
    gap = 2 * (F0 + MM_PER_DEG * hi)
    return _ok("opens_60_mm", gap >= OPEN - 0.01 and 2 * F0 < CAN["d"],
               f"{gap:.1f} mm open at {hi:.1f} deg, {2 * F0:g} mm closed; the can is {CAN['d']:g} mm",
               round(gap, 2), OPEN, "mm", "computed", "a longer stroke: more rack, or a larger pinion")


@requirement
def pinion_and_racks_mesh(design):
    "The pinion meshes both racks, and its teeth carry the stall torque at twice their yield margin."
    g = {"module": M, "teeth": Z, "width": FACE, "backlash": BACKLASH, "material": "PETG"}
    m = gears.mesh(g, {"module": M}, R)
    s = gears.strength(g, catalog_drive(SERVO)["stall_nm"] / 2)  # each rack takes half the torque
    ok = m["ok"] and s["ok"]
    return _ok("pinion_and_racks_mesh", ok,
               f"contact ratio {m.get('contact_ratio', 0):.2f}; tooth bending {s['stress_mpa']:g} MPa at half the stall "
               f"torque, {s['safety']:g} times the PETG yield", s["safety"], 2.0, "x", "computed",
               "; ".join(m["problems"] + s["problems"]))


@requirement
def fingers_take_the_squeeze(design):
    "Each finger takes the servo's full stall squeeze on the can at twice its yield margin, bending under 2 mm."
    from anyshape.lib import materials
    from anyshape.sim import calc
    pet = materials.get("PETG")
    f = ETA * catalog_drive(SERVO)["stall_nm"] / (2 * R / 1000)  # a servo driven past the can pushes at stall
    t, b = FINGER["t"], FINGER["tab"]
    arm = ZP + FACE + 2 + (FINGER["top"] - FACE - 2) / 2 - (ZP + FACE / 2)  # the can's contact centre over the tab's screws
    r = calc.run("beam_cantilever_point", F=f, L=arm, E=pet["modulus_mpa"], I=b * t ** 3 / 12, c=t / 2)["out"]
    sf = pet["yield_mpa"] / r["stress"]
    return _ok("fingers_take_the_squeeze", sf >= 2 and r["deflection"] <= 2,
               f"{f:.1f} N at {arm:.0f} mm over the {b:g} x {t:g} mm tab: {r['stress']:.1f} MPa, {sf:.2f} times the "
               f"{pet['yield_mpa']:g} MPa yield (printed on its back: the load runs along the layers), "
               f"{r['deflection']:.2f} mm", round(sf, 2), 2.0, "x", "computed",
               "a thicker finger (FINGER t) or a wider tab")
