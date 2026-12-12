"""paper_towel_holder: a counter-top holder that does not tip when a sheet is torn off.

A printed base holds two cast iron weight plates on a boss that rises through their holes; a
3/4 in oak dowel stands in the boss's bore, so it is held 45 mm deep and does not lean in the
plates' loose holes; the roll drops over the dowel and stands on the plates; a printed cap covers
the dowel's cut end. The plates are what keep it upright: tearing a sheet pulls sideways at the top
of the roll, a long lever, and a printed holder alone weighs too little to resist it.

The zoom, by command:
    anyshape set roll_length=230              the root: post, roll and cap follow
    anyshape set base.diameter=205            one leaf: a wider base
    anyshape swap post design:tapered_post    a printed tapered post instead of the dowel
"""
import math

from anyshape import Assembly, P, assembly, part, ref, requirement

TEAR_N = 5.0  # sideways pull on the sheet when it is torn off (the user's requirement)
PLATE = {"d": 165.0, "t": 20.0, "hole": 26.2, "mass_g": 1134.0}
# CAP Barbell 2.5 lb standard plate: mass 2.5 lb (datasheet, the listing's rating); diameter 6.5 in
# (165 mm) from a retailer listing, thickness 0.79 in (20 mm) from the same listing (estimate:
# its labelling is inconsistent); hole 1 in standard bar, 1.03 in clearance (estimate).
DOWEL_D = 19.05  # 3/4 in oak dowel (datasheet: the listing's size)
BORE_GAP = 0.15  # radial clearance of the dowel in the boss's printed bore (design; printed holes come out tighter)
BOSS_D = PLATE["hole"] - 0.4  # boss through the plates' 1 in holes, 0.2 mm a side
OAK_G_CM3 = 0.75  # red oak, air dry (estimate; USDA Wood Handbook gives 0.63 to 0.75)
FLOOR = 6.0  # printed floor under the plates, mm
SOCKET = 5.0  # depth of the dowel socket in that floor, mm


@part(material="PETG", process="fdm", color="#768390")
def base(diameter=P(190.0, 170, 210, "mm", "the printer bed (210 mm) caps it"),
         rim=P(4.0, 2, 30, "mm", "rim above the plate seat; the boss centres the plates, so it only hides their edge"),
         plates=P(2, 1, 4, "", "plates the seat is cut for")):
    "Printed foot: a disc with a seat for the weight plates, a boss through their holes and a bore for the post. On Z=0."
    from build123d import Cylinder, Pos
    from build123d import Align
    on = (Align.CENTER, Align.CENTER, Align.MIN)
    h = FLOOR + rim
    body = Cylinder(diameter / 2, h, align=on)
    body -= Pos(0, 0, FLOOR) * Cylinder(PLATE["d"] / 2 + 1.0, rim + 1, align=on)
    boss = plates * PLATE["t"]
    body += Pos(0, 0, FLOOR) * Cylinder(BOSS_D / 2, boss, align=on)
    body -= Pos(0, 0, FLOOR - SOCKET) * Cylinder(DOWEL_D / 2 + BORE_GAP, SOCKET + boss + 1, align=on)
    return body, {"seat": Pos(0, 0, FLOOR), "socket": Pos(0, 0, FLOOR - SOCKET)}


@part(bought=True, mass_g=PLATE["mass_g"], mass_kind="datasheet", solid=False,  # a thin web in a rim,
      color="#444c56")  # drawn as its envelope
def weight_plate():
    "2.5 lb standard (1 in) cast iron weight plate, flat on Z=0."
    from build123d import Align, Cylinder, Pos
    on = (Align.CENTER, Align.CENTER, Align.MIN)
    body = Cylinder(PLATE["d"] / 2, PLATE["t"], align=on) - Cylinder(PLATE["hole"] / 2, PLATE["t"], align=on)
    return body, {"bottom": Pos(0, 0, 0), "top": Pos(0, 0, PLATE["t"])}


@part(bought=True, mass_g=round(math.pi / 4 * DOWEL_D ** 2 * 335 * OAK_G_CM3 / 1000, 1), mass_kind="estimate",
      color="#c69026")
def dowel(length=P(335.0, 100, 914, "mm", "cut from a 36 in dowel"),
          roll_seat=P(40.0, 0, 200, "mm", "height on the post where the roll stands")):
    "3/4 in oak dowel cut to length, standing on Z=0."
    from build123d import Align, Cylinder, Pos
    on = (Align.CENTER, Align.CENTER, Align.MIN)
    return Cylinder(DOWEL_D / 2, length, align=on), {"seat": Pos(0, 0, roll_seat), "top": Pos(0, 0, length)}


PIN = (12.0, 12.0)  # glued pin between the two printed post pieces: diameter, length (10 mm left a safety factor of 3.0, post_holds_the_pull)


@part(material="PETG", process="fdm", color="#768390")
def post_piece(d_bottom=P(38.0, 10, 41, "mm"), d_top=P(31.0, 10, 41, "mm"), h=P(150.0, 20, 215, "mm"),
               spigot=P(0.0, 0, 200, "mm", "dowel-sized spigot below the cone, in the base's bore; 0 for none"),
               tip=P(0.0, 0, 50, "mm", "straight end at d_top, for the cap's socket"), pin=True, socket=False):
    "One printed piece of the tapered post: optional spigot, a cone, a pin on top, a socket below. On Z=0."
    from build123d import Align, Cone, Cylinder, Pos
    on = (Align.CENTER, Align.CENTER, Align.MIN)
    flare = 1.5 * (d_bottom - DOWEL_D) / 2 if spigot > 0 else 0.0  # 56 deg from spigot to cone: no support
    body = Pos(0, 0, spigot + flare) * Cone(d_bottom / 2, d_top / 2, h - flare - tip, align=on)
    if tip > 0:
        body += Pos(0, 0, spigot + h - tip) * Cylinder(d_top / 2, tip, align=on)
    if spigot > 0:  # the flare starts above the seat, inside the roll's core, clear of the plates
        body += Cylinder(DOWEL_D / 2, spigot, align=on) + Pos(0, 0, spigot) * Cone(DOWEL_D / 2, d_bottom / 2, flare, align=on)
    top = spigot + h
    if pin:
        body += Pos(0, 0, top) * Cylinder(PIN[0] / 2, PIN[1], align=on)
    if socket:  # with a cone roof, so the piece prints standing on this end without support
        r = PIN[0] / 2 + 0.2
        body -= Cylinder(r, PIN[1] + 1, align=on) + Pos(0, 0, PIN[1] + 1) * Cone(r, 0.5, 1.2 * r, align=on)
    return body, {"bottom": Pos(0, 0, 0), "seat": Pos(0, 0, spigot), "top": Pos(0, 0, top)}


@assembly
def tapered_post(length=P(335.0, 100, 600, "mm"), roll_seat=P(40.0, 0, 200, "mm"),
                 d_low=P(38.0, 26, 41, "mm", "under the roll core's 42 mm"), d_high=P(DOWEL_D, 12, 40, "mm", "the cap's socket takes the dowel's size")):
    "Printed tapered post in two pieces that fit the printer, joined by a glued pin. Swaps for the dowel."
    from build123d import Pos
    a = Assembly()
    cone = length - roll_seat
    # The lower piece stands on its spigot, so it stays under 8 x sqrt(spigot area) tall with its pin
    # (the print check's rule for a part on a small footprint; 135 mm for 3/4 in); the upper takes the rest.
    tall = 8 * math.sqrt(math.pi / 4 * DOWEL_D ** 2) - 2
    low_h = min(cone / 2 + 20, tall - PIN[1] - roll_seat)
    d_mid = d_low + (d_high - d_low) * low_h / cone
    lower = a.add("lower", post_piece(d_bottom=d_low, d_top=d_mid, h=low_h, spigot=roll_seat, pin=True))
    a.add("upper", post_piece(d_bottom=d_mid, d_top=d_high, h=cone - low_h, tip=12.0, pin=False, socket=True),
          at=lower["top"], port="bottom")
    a.port("seat", Pos(0, 0, roll_seat))
    a.port("top", Pos(0, 0, length))
    return a


@part(material="PETG", process="fdm", color="#768390")
def cap(d=P(36.0, 30, 60, "mm"), h=P(30.0, 28, 60, "mm")):
    "Printed knob over the post's top end; its socket takes the post. On Z=0."
    from build123d import Align, Axis, Cone, Cylinder, Pos, fillet
    on = (Align.CENTER, Align.CENTER, Align.MIN)
    r = DOWEL_D / 2 + 0.2
    body = Cylinder(d / 2, h, align=on)
    body = fillet(body.edges().group_by(Axis.Z)[-1], radius=min(d / 4, h / 2))
    body -= Cylinder(r, 10.0, align=on) + Pos(0, 0, 10.0) * Cone(r, 0.5, 1.2 * r, align=on)  # roof at 50 deg: no support
    return body, {"socket": Pos(0, 0, 10.0), "top": Pos(0, 0, h)}


@assembly
def main(roll_length=P(280.0, 150, 330, "mm", "11 in kitchen roll"), roll_d=P(140.0, 90, 170, "mm"),
         plates=P(2, 1, 4, "", "cast iron plates in the base")):
    "Base, weight plates, post, cap, and the roll it holds."
    a = Assembly()
    b = a.add("base", base(plates=plates))
    seat = FLOOR + plates * PLATE["t"]  # the roll stands on the top plate
    for i in range(plates):
        a.add(f"plate{i + 1}", weight_plate(), at=(0, 0, FLOOR + i * PLATE["t"]))
    length = seat - (FLOOR - SOCKET) + roll_length + 10.0
    post = a.add("post", dowel(length=length, roll_seat=seat - (FLOOR - SOCKET)), at=b["socket"])
    a.add("cap", cap(), at=post["top"], port="socket")
    a.add("roll", ref("paper_towel_roll", d=roll_d, length=roll_length), at=post["seat"])
    return a


# -- requirements -------------------------------------------------------------------------------
def _roll_top(design):
    roll = design.node("roll")
    return roll.world[11] + roll.params.get("length", 280.0)


@requirement
def does_not_tip_when_torn(design):
    "Does not tip when a sheet is torn off: 5 N sideways at the top of the roll, every direction."
    from anyshape.model import Finding
    from anyshape.sim import statics
    z = _roll_top(design)
    # The empty roll is the worst case, so the roll is left out. By hand, standard config: margin =
    # R - F z / (M g) = 95 - 5 x 326 / (2.484 x 9.807) = 95 - 66.9 = 28.1 mm (the check gives 28.07).
    r = statics.tipping(design, force=TEAR_N, at=(0.0, 0.0, z), payload=False)
    ok = r["stable"]
    return Finding("info" if ok else "error", "requirement.ok" if ok else "requirement.fail", "",
                   f"does_not_tip_when_torn: {TEAR_N:g} N at {z:.0f} mm; line of action {r['margin_mm']:.1f} mm "
                   f"inside the edge; mass {r['mass_g']:.0f} g ({r['mass_kind']}), roll left out (empty roll)",
                   value=r["margin_mm"], limit=0.0, unit="mm", kind=r["mass_kind"],
                   hint="" if ok else "add a plate (set plates=N) or widen the base (set base.diameter=N)")


@requirement
def roll_fits_post(design):
    "The roll's core slides over the post and the post reaches at least 3/4 up the roll."
    roll = design.node("roll")
    post = design.node("post")
    core = roll.params.get("core_d", 42.0)
    widest = post.params.get("d_low", DOWEL_D)  # the dowel, or the tapered post's widest
    reach = (post.world[11] + post.params["length"]) - roll.world[11]
    need = 0.75 * roll.params.get("length", 280.0)
    ok = widest < core - 2 and reach >= need
    return ok, f"post {widest:.1f} mm in a {core:.0f} mm core; reaches {reach:.0f} mm of the roll (needs {need:.0f})"


MU_COUNTER = 0.3  # static friction, printed PETG on a dry laminate or stone counter (estimate, not measured)


@requirement
def does_not_slide_when_torn(design):
    "Does not slide either: friction under the base holds the 5 N pull with 1.2 to spare."
    from anyshape.model import Finding
    from anyshape.sim import statics
    items = statics.mass_points(design)
    w = sum(i["mass_g"] for i in items) / 1000 * statics.G0
    hold = MU_COUNTER * w
    ok = hold >= 1.2 * TEAR_N
    return Finding("info" if ok else "error", "requirement.ok" if ok else "requirement.fail", "",
                   f"does_not_slide_when_torn: friction {hold:.1f} N against {TEAR_N:g} N "
                   f"(friction coefficient {MU_COUNTER} estimate, weight {w:.1f} N)",
                   value=round(hold / TEAR_N, 2), limit=1.2, kind="estimate",
                   hint="" if ok else "add a plate, or stick rubber feet under the base")


OAK = {"E": 12500.0, "mor": 99.0}  # northern red oak at 12 % moisture, MPa (USDA Wood Handbook FPL-GTR-282, Table 5-3a; datasheet)
LAYERS = 0.5  # share of PETG strength left when bending pulls printed layers apart (estimate)


@requirement
def post_holds_the_pull(design):
    "The roll's top sways under 3 mm with the 5 N pull (lean in the bore plus bending), and the weakest section keeps a safety factor of 3."
    from anyshape.lib import materials
    from anyshape.sim import calc
    post = design.node("post")
    top = _roll_top(design)
    root = design.node("roll").world[11]  # the boss holds the post up to the roll's seat
    held = root - post.world[11]  # depth of the bore that holds it
    lean = BORE_GAP + 2 * BORE_GAP / held * (top - root)  # tilt across the bore, then out to the roll's top
    tapered = "d_low" in post.params
    if tapered:  # printed post: strength at the glued pin, layers pulled apart
        pet = materials.get("PETG")
        e = pet["modulus_mpa"]
        joint = design.node("post/upper").world[11]
        stress = TEAR_N * (top - joint) / calc.run("section_round", d=PIN[0])["out"]["Z"]
        sf, where = pet["yield_mpa"] * LAYERS / stress, f"the {PIN[0]:.0f} mm pin at {joint:.0f} mm, layers pulled (estimate)"
    else:
        e = OAK["E"]
        stress = TEAR_N * (top - root) / calc.run("section_round", d=DOWEL_D)["out"]["Z"]
        sf, where = OAK["mor"] / stress, "the oak dowel at the boss's top"
    # Tip deflection of a cantilever of varying section: the integral of F (L - x)^2 / (E I(x)) along it.
    span, n, bend = top - root, 200, 0.0
    for k in range(n):
        x = (k + 0.5) * span / n
        d = DOWEL_D
        if tapered:
            cone = post.params["length"] - post.params["roll_seat"]
            d = post.params["d_low"] + (post.params["d_high"] - post.params["d_low"]) * min(x / cone, 1.0)
        bend += TEAR_N * (span - x) ** 2 / (e * math.pi * d ** 4 / 64) * span / n  # I of a round section (Roark Table A.1)
    sway = lean + bend
    ok = sway <= 3.0 and sf >= 3.0
    return ok, (f"sways {sway:.2f} mm at the roll's top: {lean:.2f} leaning in the bore ({BORE_GAP} mm a side over "
                f"{held:.0f} mm) and {bend:.2f} bending; {stress:.1f} MPa in {where}, safety factor {sf:.1f}")
