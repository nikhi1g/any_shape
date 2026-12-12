"""cart_tug: leans a 96 gallon trash cart back onto its wheels and drives it to the street.

Ported from oh_my_trash `cad/model.py` (draft 2 of the chosen machine). Millimetres; x runs from
the cart's axle toward the base, y to the side, z up from the ground. A 2x4 lumber frame on two
used wheelchair gear motors with their 13 in tires and one 10 in swivel caster; an actuator on two
posts hooks the cart's handle while a printed nose holds its axle, so the cart leans `tilt` deg.

Numbers marked [S] are from a listing or a standard, [E] are estimates to replace by measuring.
"""
from math import asin, atan2, cos, degrees, hypot, radians, sin, tan

from anyshape import Assembly, P, assembly, buy, continuous, part, ref, requirement, slider

T, W = 38.0, 89.0  # 2x4 lumber, 1.5 x 3.5 in [S]
AX, CAS = 650.0, 1107.0  # drive axle, caster pivot
R_T, TIRE = 165.0, 50.0  # 13 x 2 in tire [S]
CAS_H, CAS_R = 311.0, 127.0  # caster height [E], wheel 10 in [S]
CAS_UP = 20.0  # the caster mounts this far up, so it hangs clear of the ground with the cart hitched
CAS_Z = CAS_H + CAS_UP  # its top plate
R_C, H_X, H_Z = 127.0, 80.0, 1030.0  # cart wheel [S], handle position [E]
ACT_SHUT, STROKE, HOOK = 355.0, 250.0, 80.0  # actuator shut [E]; stroke [S] 10 in = 254 mm, 250 used as in cad/model.py (4 mm short, the safe side); rod eye to handle
TILT = 15.8  # all that a 250 mm stroke gives
RAIL_IN = 216.0  # 17 in clear between the rails
RAIL_OUT = RAIL_IN + T
RAIL_Z = (82.0, 82.0 + W)  # rails and tongue on edge, tongue at the cart axle's height
DECK = RAIL_Z[1]
PLATE, GEAR = 16.0, 80.0  # printed motor plate; gearbox width [E]
WHEEL_Y = RAIL_OUT + PLATE + GEAR + 4 + TIRE / 2
CART_KG = 45.4  # the design load: 100 lb, cart and contents (oh_my_trash docs/requirements.md)
CART_COM = (-330.0, 0.0, 480.0)  # loaded cart's centre of mass, upright, from its axle's foot [E]
SLOPE = degrees(atan2(8, 100))  # 8% grade = 4.57 deg
MOTOR_NM = 25.0  # rated output torque of one motor [E]: 200 W at 60 rpm times 0.8
MOTOR_DEG_S = 87.0  # wheel speed with the knob at a quarter: 0.25 m/s on a 165 mm tire


def handle(t):
    a = radians(t)
    return H_X * cos(a) + (H_Z - R_C) * sin(a), R_C + (H_Z - R_C) * cos(a) - H_X * sin(a)


_h0, _h1 = handle(0), handle(TILT)
PULL = atan2(_h0[1] - _h1[1], _h1[0] - _h0[0])  # slope of the pull
PIV = (_h1[0] + (ACT_SHUT + HOOK) * cos(PULL), _h1[1] - (ACT_SHUT + HOOK) * sin(PULL))
FP = (523.0, 523.0 + W)  # front posts along x
BP = (PIV[0] - W / 2, PIV[0] + W / 2)  # back posts
_at_front = PIV[1] + (PIV[0] - (FP[0] + W / 2)) * tan(PULL)
F_TOP, B_TOP = _at_front - 20 - 25 - T, PIV[1] - 40 - T
C1, C2 = (FP[1], BP[0]), (BP[1], BP[1] + W)
RAIL_X = (440.0, 440.0 + 914.0)
TONGUE = (60.0, 879.0)


BOM_READ = "2026-12-12"
# Electrical pins. Motor: 9 A each up 8% (docs/design.md, estimate), 16.7 A at its 200 W title rating
# (200 W / 12 V, the seller's figure). Actuator: 12 V, 3 A (docs/design.md, seller's figure).
MOTOR_PINS = {"vplus": {"type": "power_in", "v": [10, 14], "i_typ": 9.0, "i_max": 16.7, "kind": "estimate"},
              "gnd": {"type": "gnd"}}
ACTUATOR_PINS = {"vplus": {"type": "power_in", "v": [10, 14], "i_typ": 3.0, "i_max": 3.0, "kind": "estimate"},
                 "gnd": {"type": "gnd"}}
PASS_PINS = {"in": {"type": "power_in", "v": [0, 40], "i_typ": 0.02, "i_max": 0.05},
             "out": {"type": "power_out", "i_max": 40}, "gnd": {"type": "gnd"}}  # speed control, relays
FUSE_A = 25.0  # main fuse, docs/design.md (Control)
ACT_N = 1500.0  # the actuator's rated force, as its slider effort [seller's figure, from cad/model.py]
KEY_PINS = {"in": {"type": "power_in", "v": [0, 48]}, "out": {"type": "power_out", "i_max": 50}}  # 50 A [seller's title]  # oh_my_trash docs/bom.md, "Prices read 2026-12-12"
# Bought without a model: name, key, qty, price each, supplier, link, how read (P page, R search result, E estimate)
LOOSE = [
    ("wheel_keys", "keys and end bolts for the wheels", 1, 5.00, "McMaster-Carr",
     "https://www.mcmaster.com/products/din-6880-machine-keys/", "E"),
    ("drive_switches", "switches (ON)-OFF-(ON) spring return, 2 pack", 1, 9.99, "Walmart",  # sold as 4, 20 A
     "https://www.walmart.com/ip/Waterproof-Momentary-Toggle-Switch-12V-DC-20A-Heavy-Duty-Marine-SPDT-Switch-Rocker-3-Way-"
     "ON-Off-ON-250V-AC-15A-Weatherproof-Boot-Cap-Cover-Auto-Car-B/18056060912", "R"),
    ("actuator_rocker", "reversing rocker, spring return, 20 A", 1, 9.99, "Nilight",
     "https://www.nilight.com/products/6pin-momentary-polarity-reverse-switch-on-off-on-dpdt-3-position-20a-12vdc-125vac-"
     "motor-control-automatic-reset-for-boat-automotive-rv-jack-power-toggle-w-jumper-wire", "P"),
    ("fuse_holders", "fuse holders with fuses 15 to 40 A, 2 pack", 1, 16.99, "Nilight",  # sold as 5 holders, 240 fuses
     "https://www.nilight.com/products/nilight-120-pcs-standard-blade-fuses-5a-7-5a-10a-15a-20a-25a-30a-amp-assorted-set-"
     "puller-atc-ato-with-5-pack-12awg-atc-ato-inline-fuse-holder-with-5-pcs-30amp-fuses-2-years-warranty", "P"),
    ("battery_maintainer", "battery maintainer 12 V 0.5 A", 1, 9.99, "Harbor Freight",
     "https://www.harborfreight.com/05-amp-12v-automatic-battery-maintainer-59000.html", "P"),
    ("remote_cable", "cable 8 wires 18 AWG stranded, 10 ft", 1, 35.00, "McMaster-Carr",
     "https://www.mcmaster.com/products/cable/cable-awg~18-8/", "E"),
    ("swivel_hook", "swivel hook to fit the cart's handle", 1, 4.87, "Home Depot",
     "https://www.homedepot.com/p/Everbilt-1-in-x-4-1-4-in-Nickel-Plated-Swivel-Bolt-Snap-43994/205883005", "R"),
    ("hardware", "bolts, screws, steel strap, rubber strip", 1, 28.00, "McMaster-Carr",
     "https://www.mcmaster.com/products/hex-head-screws/thread-size~m8-2/", "E"),
    ("remote_fuse", "holder and 5 A fuse for the remote, plug", 1, 3.00, "McMaster-Carr",
     "https://www.mcmaster.com/products/inline-fuse-holders/", "E"),
    ("wiring", "12 AWG wire, terminals, diodes, boxes for the remote and the relays", 1, 17.00, "McMaster-Carr",
     "https://www.mcmaster.com/products/electrical-wire/ul-file-number~e49701/", "E"),
]
# Part number, and where a price that was not read on its listing (R, E) comes from
NO_PRICE = "its public pages show no price; "
LOOSE_PN = {
    "wheel_keys": ("92288A725", NO_PRICE + "an allowance for 5 x 5 mm key stock and two M8 bolts"),
    "drive_switches": ("item 18056060912", "sold as 4, 20 A at 12 V, brand Sekorm on a marketplace, seller not shown; price and in stock from a search result"),
    "actuator_rocker": ("90341A", "listing read, in stock"),
    "fuse_holders": ("812227031510", "sold as 5 holders on 12 AWG and 240 fuses, 5 to 30 A; listing read, in stock"),
    "battery_maintainer": ("59000", ""),
    "remote_cable": ("7081K39", NO_PRICE + "a like stranded cable is 3.50 a foot at 10 ft in a search result"),
    "swivel_hook": ("Everbilt 43994", "1 x 4-1/4 in, nickel plated; price from a search result, listing not opened"),
    "hardware": ("", NO_PRICE + "an allowance for the assortment, by size from the bolts the model shows"),
    "remote_fuse": ("8110K811", NO_PRICE + "an allowance"),
    "wiring": ("8054T28", NO_PRICE + "an allowance; the part number is the 12 AWG wire"),
}
# Mass of each loose line in g [E], with its basis. Copper is 8.96 g/cm3: 18 AWG (0.823 mm2) is 7.4 g/m,
# 12 AWG (3.31 mm2) is 29.7 g/m (ASTM B258 areas); insulation and jacket add about half again.
LOOSE_G = {
    "wheel_keys": (60, "two steel keys and two M8 end bolts with washers"),
    "drive_switches": (40, "two panel toggle switches, about 20 g each"),
    "actuator_rocker": (20, "one panel rocker switch"),
    "fuse_holders": (40, "two inline holders with 12 AWG leads and blade fuses, about 20 g each"),
    "battery_maintainer": (300, "a 0.5 A plug-in charger with leads"),
    "remote_cable": (280, "8 x 7.4 g/m copper over 3.05 m is 180 g, plus insulation and jacket"),
    "swivel_hook": (150, "a zinc plated steel swivel snap hook, about 100 mm long"),
    "hardware": (800, "bolts, screws, a 1 m steel strap and a rubber strip"),
    "remote_fuse": (15, "inline holder, 5 A blade fuse and plug"),
    "wiring": (500, "about 6 m of 12 AWG at 45 g/m with insulation, plus terminals, diodes and two small boxes"),
}


def actuator_pose(t):
    """Actuator length eye to eye minus the hook, and its slope, with the cart leaned t deg."""
    hx, hz = handle(t)
    return hypot(PIV[0] - hx, PIV[1] - hz) - HOOK, degrees(atan2(hz - PIV[1], PIV[0] - hx))


def _box(x0, x1, y0, y1, z0, z1):
    from build123d import Box, Pos
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def _cyl(r, h, at, axis="z"):
    from build123d import Cylinder, Pos, Rot
    turn = {"z": Rot(0, 0, 0), "x": Rot(0, 90, 0), "y": Rot(90, 0, 0)}[axis]
    return Pos(*at) * turn * Cylinder(r, h)


def _flip(s, side):
    from build123d import Plane, mirror
    return s if side > 0 else mirror(s, about=Plane.XZ)


# ---- made parts ---------------------------------------------------------------------------------
@part(bought=True, material="lumber", color="#c9a36a", finish="paint or seal outdoors")
def lumber(length=P(900.0, 50, 2438, "mm", "cut from an 8 ft 2x4")):
    "A 2x4 cut to length from the boards bought: X along the board, 38 mm along Y, 89 mm along Z."
    from build123d import Box
    return Box(length, T, W)


@part(material="PETG", process="fdm", color="#f07f2e")
def motor_plate():
    "Printed plate between the rail and a gear motor: four M8 bolts to the rail, four to the motor."
    from build123d import Axis, fillet
    p = _box(-85, 85, 0, PLATE, RAIL_Z[0] - R_T, 250 - R_T)
    for x in (-65, 65):
        for z in (100, 152):
            p -= _cyl(4.2, 60, (x, 0, z - R_T), "y")
        for z in (125, 205):
            p -= _cyl(3.3, 60, (x * .55, 0, z - R_T), "y")
    p -= _cyl(22, 60, (0, 0, 0), "y")
    return fillet(p.edges().filter_by(Axis.Y), 6)


@part(material="PETG", process="fdm", color="#f07f2e")
def tire_guard(side=P(1, -1, 1)):
    "A cart wheel in a tight turn meets this, not the tire."
    from build123d import Plane, Polyline, extrude, make_face
    g = _box(440, 452, RAIL_OUT, WHEEL_Y + TIRE / 2, 88, 200) + _box(440, 484, RAIL_OUT, RAIL_OUT + 12, 88, 165)
    rib = Plane.XY.offset(120) * make_face(Polyline((452, RAIL_OUT + 12), (484, RAIL_OUT + 12), (452, RAIL_OUT + 90), close=True))
    g += extrude(rib, 12)
    for z in (105, 150):
        g -= _cyl(4.2, 60, (470, RAIL_OUT, z), "y")
    return _flip(g, side)


@part(material="PETG", process="fdm", color="#f07f2e")
def paver_clip(sx=P(1, -1, 1), sy=P(1, -1, 1)):
    "Holds a corner of the paver stack to the caster cross piece."
    z = CAS_Z + T
    cx, cy = CAS + sx * 152, sy * 152
    c = _box(min(cx + sx, cx - sx * 45), max(cx + sx, cx - sx * 45), min(cy + sy, cy + sy * 11), max(cy + sy, cy + sy * 11), z, z + 90)
    c += _box(min(cx - sx * 45, cx + sx), max(cx - sx * 45, cx + sx), min(cy + sy, cy + sy * 40), max(cy + sy, cy + sy * 40), z, z + 10)
    return c - _cyl(3, 60, (cx - sx * 22, cy + sy * 26, z))


@part(material="PETG", process="fdm", color="#f07f2e")
def battery_tray():
    "Holds the battery on the rear cross piece."
    bx, z = (C2[0] + C2[1]) / 2, DECK + T
    tray = _box(bx - 44.5, bx + 44.5, -97, 97, z, z + 55) - _box(bx - 39.5, bx + 39.5, -91.5, 91.5, z + 5, 400)
    for sy in (-1, 1):
        tray += _box(bx - 44.5, bx + 44.5, min(sy * 97, sy * 109), max(sy * 97, sy * 109), z, z + 8)
        tray -= _cyl(2.6, 60, (bx - 25, sy * 103, z)) + _cyl(2.6, 60, (bx + 25, sy * 103, z))
    return tray


E_BOX = ((C1[0] + C1[1]) / 2 - 80, (C1[0] + C1[1]) / 2 + 72, -105.0, 105.0)


@part(material="PETG", process="fdm", color="#f07f2e")
def electronics_box():
    "Speed control, five relays and fuses, on the middle cross piece. Cable glands on the front."
    ex, ez = (C1[0] + C1[1]) / 2, DECK + T
    E = E_BOX
    shell = _box(*E, ez, ez + 75) - _box(E[0] + 3, E[1] - 3, E[2] + 3, E[3] - 3, ez + 4, ez + 90)
    for y in (-70, -35, 0, 35, 70):
        shell -= _cyl(6, 20, (E[0], y, ez + 22), "x")
    for x in (-30, 22):
        shell -= _cyl(2.6, 20, (ex + x, -50, ez)) + _cyl(2.6, 20, (ex + x, 50, ez))
    return shell


@part(material="PETG", process="fdm", color="#f4a261")
def electronics_lid():
    "Lid with the speed knob's hole."
    ex, ez = (C1[0] + C1[1]) / 2, DECK + T
    E = E_BOX
    return (_box(*E, ez + 75, ez + 79) + _box(E[0] + 3.4, E[1] - 3.4, E[2] + 3.4, E[3] - 3.4, ez + 71, ez + 75)
            - _cyl(9, 20, (ex - 30, 60, ez + 76)))


@part(material="PETG", process="fdm", color="#f07f2e")
def tongue_nose():
    "Rounded in plan so the cart can swing round it, with a groove for the cart's axle."
    from build123d import Pos, Torus
    nx = 9.5 + 3
    nose = _cyl(45, W + 24, (nx + 45, 0, R_C)) - Pos(nx + 45, 0, R_C) * Torus(45 + 4, 13.5)
    nose += _box(nx + 45, TONGUE[0] + 70, -T / 2 - 8, T / 2 + 8, RAIL_Z[0] - 12, RAIL_Z[1] + 12)
    nose -= _box(TONGUE[0], 400, -T / 2 - .3, T / 2 + .3, RAIL_Z[0] - .3, RAIL_Z[1] + .3)
    for x in (95, 118):
        nose -= _cyl(4.2, 120, (x, 0, R_C), "y")
    return nose


@part(material="PETG", process="fdm", color="#f07f2e")
def skid():
    "Rounded skid under the tongue, 32 mm up: catches the base if a heavy cart lifts the caster."
    sk = _cyl(120, 60, (294, 0, 32 + 120), "y") & _box(214, 374, -40, 40, 0, RAIL_Z[0])
    sk += _box(234, 354, -T / 2 - 8, -T / 2 - .3, 60, 140) + _box(234, 354, T / 2 + .3, T / 2 + 8, 60, 140)
    for x in (260, 328):
        sk -= _cyl(4.2, 120, (x, 0, 115), "y")
    return sk


@part(material="PETG", process="fdm", color="#f07f2e")
def actuator_notch():
    "Cradle on the front bar that the actuator lies in."
    fx, fz = FP[0] + W / 2, F_TOP + T
    n = _box(fx - 40, fx + 40, -55, 55, fz, fz + 12) + _box(fx - 25, fx + 25, -34, -22, fz, fz + 62) + _box(fx - 25, fx + 25, 22, 34, fz, fz + 62)
    for sy in (-1, 1):
        n -= _cyl(4.2, 60, (fx, sy * 45, fz))
    return n


@part(material="PETG", process="fdm", color="#f07f2e")
def actuator_clevis():
    "Back clevis on the back bar: the actuator's pivot pin."
    bz = B_TOP + T
    c = _box(PIV[0] - 40, PIV[0] + 40, -55, 80, bz, bz + 12)
    for y in (-34, 64):
        c += _box(PIV[0] - 22, PIV[0] + 22, y, y + 12, bz, PIV[1] + 18)
    c -= _cyl(4.2, 300, (PIV[0], 0, PIV[1]), "y")
    for x, y in ((-30, -45), (30, -45), (-30, 45), (30, 45)):
        c -= _cyl(3, 60, (PIV[0] + x, y, bz))
    return c


@part(material="PETG", process="fdm", color="#f07f2e")
def key_switch_box():
    "Box for the battery key switch on the back post."
    kz = 640
    return (_box(BP[1], BP[1] + 45, RAIL_IN - T - 5, RAIL_IN + 5, kz, kz + 80)
            - _box(BP[1] - 1, BP[1] + 42, RAIL_IN - T - 2, RAIL_IN + 2, kz + 3, kz + 77)
            - _cyl(10, 30, (BP[1] + 44, RAIL_IN - T / 2, kz + 40), "x"))


@part(material="PETG", process="fdm", color="#f07f2e", infill=1.0)
def handle_hook():
    """Drops over the cart's handle bar from above; forked round the rod's end on an upright M8 pin,
    so the cart can swing. Actuator frame: origin at the rod's eye, -X toward the handle. Print solid,
    lying with the ring's axis (+Y) up, as `print` lays it, so the pull along X runs along the layers:
    across them the stalled actuator leaves a safety of only 1.03 (sim fea)."""
    # Thicker than cad/model.py (ring 29 -> 36 mm, 30 -> 44 mm wide; arm 30 x 40 -> 44 x 52): there a
    # stalled actuator's 1500 N took the printed hook past yield (sim fea: safety 0.92, 0.46 across layers).
    ring = _cyl(36, 44, (-HOOK, 0, 0), "y") - _cyl(16, 50, (-HOOK, 0, 0), "y")
    ring -= _box(-HOOK - 15, -HOOK + 15, -40, 40, -60, 0)  # open below
    arm = _box(-HOOK + 22, 12, -22, 22, -26, 26) + _cyl(15, 52, (10, 0, 0))
    arm -= _box(-18, 40, -30, 30, -11, 11)  # the rod's end sits here
    return ring + arm - _cyl(4.2, 80, (10, 0, 0))


# ---- bought parts, modelled -------------------------------------------------------------------
@part(bought=True, color="#9aa3ab", mass_g=6500, mass_kind="estimate", mass_src="cad/model.py [E]")
def gear_motor():
    "Used wheelchair gear motor, 60 rpm at 12 V, 17 mm keyed shaft. Origin on the axle at the plate face; +Y outward."
    from build123d import Axis, fillet
    gear = fillet(_box(-55, 60, 0, GEAR, -50, 50).edges().filter_by(Axis.Y), 18)
    return gear + _cyl(38, 170, (145, GEAR / 2, 0), "x") + _cyl(8.5, 35, (0, GEAR + 17.5, 0), "y")


@part(bought=True, color="#24262a", mass_g=2500, mass_kind="estimate", mass_src="cad/model.py: tire 1.5 kg, hub 1.0 kg [E]")
def drive_wheel():
    "Foam-filled 13 x 2 in tire on its hub, 17 mm bore. Axis Z, centred on its origin."
    from build123d import Rot, fillet
    tire = fillet(_cyl(R_T, TIRE, (0, 0, 0)).edges(), 14) - _cyl(95, 60, (0, 0, 0))
    hub = _cyl(95, TIRE - 14, (0, 0, 0)) - _cyl(8.6, 80, (0, 0, 0))
    for k in range(5):
        hub -= Rot(0, 0, 72 * k) * _cyl(17, 80, (58, 0, 0))
    return tire + hub


@part(bought=True, color="#9aa3ab", mass_g=1300, mass_kind="estimate", mass_src="cad/model.py [E]")
def caster_fork(trail=P(55.0, 0, 100, "mm")):
    "Swivel fork of the 10 in caster. Origin on the swivel axis at the top plate; the axle trails along +X."
    top = -6.0
    f = _box(-65, 65, -60, 60, top, 0) + _cyl(38, 22, (0, 0, -17))
    f += _box(-35, 80, -50, 50, -34, -28)
    for s in (-1, 1):
        f += _box(trail - 22, trail + 22, s * 47 - 3, s * 47 + 3, CAS_R - CAS_H - 20, -28)
    return f + _cyl(8, 104, (trail, 0, CAS_R - CAS_H), "y")  # the axle


@part(bought=True, color="#24262a", mass_g=2200, mass_kind="estimate", mass_src="cad/model.py [E]")
def caster_wheel():
    "10 in pneumatic caster wheel on a 16 mm axle. Axis Z, centred."
    from build123d import fillet
    return fillet(_cyl(CAS_R, 70, (0, 0, 0)).edges(), 25) - _cyl(8.2, 104, (0, 0, 0))


@part(bought=True, color="#50565d", mass_g=1300, mass_kind="estimate", mass_src="cad/model.py [E]")
def actuator_body():
    "12 V linear actuator, 10 in stroke, 1500 N. Origin on the back pivot; -X toward the rod."
    b = _box(-ACT_SHUT + 28, 12, -20, 20, -20, 20) + _box(-150, -22, 20, 60, -22, 22)
    b -= _cyl(10.6, ACT_SHUT, (-ACT_SHUT / 2 - 20, 0, 0), "x")  # the rod's bore
    return b - _cyl(4.2, 60, (0, 0, 0), "y")


@part(bought=True, color="#dfe3e6", mass_g=300, mass_kind="estimate", mass_src="cad/model.py [E]")
def actuator_rod():
    "The actuator's rod. Actuator frame: origin at the rod's eye, the rod running back along +X."
    return _cyl(10, STROKE + 60, ((STROKE + 60) / 2, 0, 0), "x") - _cyl(4.2, 60, (10, 0, 0))


# ---- assemblies -----------------------------------------------------------------------------
def _lumber_at(a, name, x0, x1, y0, y1, z0, z1, *, rot=None):
    """Place a 2x4 piece filling the box; its long side, 38 and 89 mm sides are found from the box."""
    from anyshape.core.frames import to_location
    d = [x1 - x0, y1 - y0, z1 - z0]
    iL = max(range(3), key=lambda i: d[i])
    iT = min((i for i in range(3) if i != iL), key=lambda i: abs(d[i] - T))
    iW = 3 - iL - iT
    cols = [[1.0 if r == i else 0.0 for r in range(3)] for i in (iL, iT, iW)]
    det = (cols[0][0] * (cols[1][1] * cols[2][2] - cols[1][2] * cols[2][1]) - cols[0][1] * (cols[1][0] * cols[2][2] - cols[1][2] * cols[2][0])
           + cols[0][2] * (cols[1][0] * cols[2][1] - cols[1][1] * cols[2][0]))
    if det < 0:
        cols[1] = [-v for v in cols[1]]
    c = [(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2]
    m = [cols[0][0], cols[1][0], cols[2][0], c[0], cols[0][1], cols[1][1], cols[2][1], c[1],
         cols[0][2], cols[1][2], cols[2][2], c[2], 0, 0, 0, 1]
    return a.add(name, lumber(length=d[iL]), at=to_location(m))


@assembly
def frame():
    "The 2x4 frame: tongue, rails, posts with their diagonals, cross pieces and the two bars."
    from build123d import Box, Pos, Rot
    a = Assembly()
    _lumber_at(a, "tongue", *TONGUE, -T / 2, T / 2, *RAIL_Z)
    for s, side in ((1, "left"), (-1, "right")):
        y0, y1 = sorted((s * RAIL_IN, s * RAIL_OUT))
        _lumber_at(a, f"rail_{side}", *RAIL_X, y0, y1, *RAIL_Z)
        p0, p1 = sorted((s * (RAIL_IN - T), s * RAIL_IN))
        _lumber_at(a, f"front_post_{side}", *FP, p0, p1, RAIL_Z[0], F_TOP)
        _lumber_at(a, f"back_post_{side}", *BP, p0, p1, RAIL_Z[0], B_TOP)
        pa, pb = (FP[0] + 45, DECK + 95), (PIV[0], B_TOP - 55)
        L = hypot(pb[0] - pa[0], pb[1] - pa[1]) + 60
        ang = degrees(atan2(pb[1] - pa[1], pb[0] - pa[0]))
        a.add(f"diagonal_{side}", lumber(length=L),
              at=Pos((pa[0] + pb[0]) / 2, s * (RAIL_IN + T / 2), (pa[1] + pb[1]) / 2) * Rot(0, -ang, 0))
    for n, (x0, x1) in (("middle", C1), ("rear", C2)):
        _lumber_at(a, f"cross_{n}", x0, x1, -RAIL_OUT, RAIL_OUT, DECK, DECK + T)
    for n, x in (("front", CAS - 75), ("back", CAS + 75)):
        _lumber_at(a, f"caster_cross_{n}", x - W / 2, x + W / 2, -RAIL_OUT, RAIL_OUT, CAS_Z, CAS_Z + T)
        for s, side in ((1, "left"), (-1, "right")):  # risers: 2x4 on end, cut to the caster's height
            y0, y1 = sorted((s * RAIL_IN, s * RAIL_OUT))
            _lumber_at(a, f"caster_riser_{n}_{side}", x - W / 2, x + W / 2, y0, y1, DECK, CAS_Z)
    _lumber_at(a, "front_bar", *FP, -RAIL_OUT, RAIL_OUT, F_TOP, F_TOP + T)
    _lumber_at(a, "back_bar", *BP, -RAIL_OUT, RAIL_OUT, B_TOP, B_TOP + T)
    return a


@assembly
def drive_side():
    "One drive: printed plate, gear motor, wheel on its axle. Origin on the axle at the rail's outer face; +Y outward."
    from build123d import Pos, Rot
    a = Assembly()
    a.add("plate", motor_plate())
    a.add("motor", gear_motor(), at=(0, PLATE, 0), pins=MOTOR_PINS)
    a.add("wheel", drive_wheel(), at=Pos(0, WHEEL_Y - RAIL_OUT, 0) * Rot(-90, 0, 0),
          joint=continuous(effort=MOTOR_NM, velocity=MOTOR_DEG_S), contact=True)  # keyed on the motor's shaft
    return a


@assembly
def caster_swivel(trail=P(55.0, 0, 100, "mm")):
    "What turns on the caster's swivel: the fork and the wheel on its axle."
    from build123d import Pos, Rot
    a = Assembly()
    a.add("fork", caster_fork(trail=trail), contact=True)  # its plate bears on the cross piece
    a.add("wheel", caster_wheel(), at=Pos(trail, 0, CAS_R - CAS_H) * Rot(-90, 0, 0), joint=continuous(), contact=True)
    return a


@assembly
def caster():
    "10 in pneumatic swivel caster, 300 lb, trailing 55 mm."
    a = Assembly()
    a.add("swivel", caster_swivel(), joint=continuous(), contact=True)
    return a


@assembly
def rod_end():
    "The actuator's rod with the handle hook and its pin: what the stroke moves."
    from build123d import Pos, Rot
    a = Assembly()
    a.add("rod", actuator_rod(), at=Rot(0, 90, 0))
    a.add("hook", handle_hook(), at=Rot(0, 90, 0))
    a.add("pin", buy("M8x55 bolt and nyloc nut", dia=8, length=52, mass_g=30), at=Pos(0, 0, -10) * Rot(0, 90, 0),
          port="center")
    return a


@assembly
def actuator(extension=P(0.0, 0, STROKE, "mm")):
    "Linear actuator on its back pivot. Origin on the pivot; -X runs toward the cart's handle."
    from build123d import Pos, Rot
    a = Assembly()
    a.add("body", actuator_body(), pins=ACTUATOR_PINS)
    a.add("rod_end", rod_end(), at=Pos(-ACT_SHUT, 0, 0) * Rot(0, -90, 0),
          joint=slider(0, STROKE, extension, effort=ACT_N, velocity=5.7))
    a.add("pivot_pin", buy("M8x100 bolt and nyloc nut", dia=8, length=100, mass_g=50), at=Pos(0, 14, 0) * Rot(90, 0, 0),
          port="center")
    return a


@assembly
def main(tilt=P(TILT, 0, TILT, "deg", "how far the cart is leaned back"), cart=True,
         lip_mm=P(0.0, 0, 150, "mm", "a step up across the path ahead, for sim drive; 13 is the driveway lip"),
         lip_x=P(1500.0, 1400, 5000, "mm", "where that step is, ahead of the cart's axle")):
    "The tilting cart mover with a loaded 96 gallon cart leaned onto its wheels."
    from build123d import Pos, Rot
    a = Assembly()
    a.add("frame", frame())
    for s, side in ((1, "left"), (-1, "right")):
        at = Pos(AX, RAIL_OUT, R_T) if s > 0 else Pos(AX, -RAIL_OUT, R_T) * Rot(180, 0, 0)
        a.add(f"drive_{side}", drive_side(), at=at)
        a.add(f"tire_guard_{side}", tire_guard(side=s))
    a.add("caster", caster(), at=(CAS, 0, CAS_Z))
    z = CAS_Z + T
    for k in range(3):
        a.add(f"paver_{k + 1}", buy("concrete paver 12 x 12 in", size=(304, 304, 37.6), mass_g=6800),
              at=(CAS, 0, z + 38 * k))
    for sx in (-1, 1):
        for sy in (-1, 1):
            a.add(f"paver_clip_{'back' if sx > 0 else 'front'}_{'left' if sy > 0 else 'right'}", paver_clip(sx=sx, sy=sy))
    bx = (C2[0] + C2[1]) / 2
    a.add("battery", buy("sla_12v_18ah"), at=Pos(bx, 0, DECK + T + 5) * Rot(0, 0, 90))  # 181 mm across
    a.add("battery_tray", battery_tray())
    a.add("electronics_box", electronics_box())
    a.add("electronics_lid", electronics_lid())
    ex, ez = (C1[0] + C1[1]) / 2, DECK + T
    a.add("speed_control", buy("PWM speed control 12 V 40 A", size=(60, 50, 30), mass_g=150), at=(ex - 30, 60, ez + 4),
          pins=PASS_PINS, regulator="pass")
    a.add("relays", buy("relays 12 V 40 A with sockets, 5 pack", size=(60, 70, 40), mass_g=200), at=(ex + 30, -40, ez + 4),
          pins=PASS_PINS, regulator="pass")
    a.add("speed_knob", buy("speed knob", dia=17, length=20, mass_g=10), at=(ex - 30, 60, ez + 79))
    a.add("tongue_nose", tongue_nose())
    a.add("skid", skid())
    a.add("actuator_notch", actuator_notch())
    a.add("actuator_clevis", actuator_clevis())
    a.add("key_switch_box", key_switch_box())
    a.add("key_switch", buy("key switch that cuts the battery, 50 A", dia=19, length=50, mass_g=60),
          at=Pos(BP[1] + 38, RAIL_IN - T / 2, 680) * Rot(0, 90, 0), port="center", pins=KEY_PINS, regulator="pass",
          role="estop")  # on the back post: cuts everything (docs/design.md, Control)
    L, slope = actuator_pose(tilt)
    a.add("actuator", actuator(extension=round(min(max(L - ACT_SHUT, 0.0), STROKE), 2)),
          at=Pos(PIV[0], 0, PIV[1]) * Rot(0, slope, 0))
    for name, key, qty, price, supplier, url, kind in LOOSE:
        (g, why), (pn, note) = LOOSE_G[name], LOOSE_PN[name]
        a.add(name, buy(key, price=price, supplier=supplier, pn=pn or None, url=url, date=BOM_READ, mass_g=g), qty=qty,
              price_kind="datasheet" if kind == "P" else "estimate", note=note, mass_kind="estimate", mass_src=why)
    # ponytail: the five relay reversing bridge of docs/design.md (Control) is one pass-through pack and
    # the motors return to ground, so the check sees the current path and the gauges, not the switching
    # or the braking short. Upgrade: five relays and two buses.
    a.wire("battery.out", "key_switch.in", signal="battery 12 V")
    a.wire("key_switch.out", "speed_control.in", signal="switched 12 V")
    a.wire("key_switch.out", "actuator/body.vplus", signal="switched 12 V")  # through the rocker
    a.wire("speed_control.out", "relays.in", signal="bus A")
    for side in ("left", "right"):
        a.wire("relays.out", f"drive_{side}/motor.vplus", signal="motors")
        a.wire(f"drive_{side}/motor.gnd", "battery.gnd")
    a.wire("speed_control.gnd", "battery.gnd")
    a.wire("relays.gnd", "battery.gnd")  # the coils' return
    a.wire("actuator/body.gnd", "battery.gnd")
    if cart:
        hx, hz = handle(tilt)  # hitched at the handle, where the hook holds it; it tows on its own wheels
        a.add("cart", ref("trash_cart_96gal"), at=Pos(hx, 0, hz) * Rot(0, tilt, 0), port="handle",
              towed=True, hitch=["handle", "axle"], mass_g=CART_KG * 1000, mass_kind="estimate", rolling=0.02)
        # its wheels roll on their own axle (lib.refs.JOINTED) against a rolling resistance of 0.02
        # (hard tyre on pavement, Gillespie ch. 4, estimate)
    if lip_mm > 0:  # the driveway lip at the street: 1/2 in (13 mm), oh_my_trash docs/requirements.md (Albany OR).
        # A block on the ground, its near edge the lip: one convex solid collides with a square edge, where
        # ref("kerb"), road and step in one mesh, collides as its hull, a ramp from the road's far end
        a.add("lip", ref("box", x=2000, y=2000, z=lip_mm), at=(lip_x + 1000, 0, 0))
    return a


# ---- requirements -------------------------------------------------------------------------
@requirement
def within_budget(design):
    "Everything bought, and the filament and machine time of the printed parts, within the budget."
    from anyshape.bom import rollup
    t = rollup(design)["totals"]
    ok = t["complete"] and not t["over"]
    return ok, (f"{t['total_usd']:.2f} USD of {t['budget_usd']:.0f}: bought {t['bought_usd']:.2f}, "
                f"printed {t['made_usd']:.2f}" + ("" if t["complete"] else f", {t['unknown']} lines unpriced"))


@requirement
def hook_holds_a_stalled_actuator(design):
    """The printed hook holds the actuator's rated 1500 N (what it pulls when the cart jams and it
    stalls) with safety 2 by a linear static analysis, held at its pin, pulled at the ring's inner face.
    Judged on the weaker of in-plane and across the printed layers: the ring's bend crosses them."""
    import numpy as np
    from anyshape.sim import fea
    from anyshape.sim.kinematics import mat
    n = next(x for x in design.walk() if x.path == "actuator/rod_end/hook")
    w = mat(n.world)
    at = lambda x, y, z: (w @ np.array([x, y, z, 1.0]))[:3].tolist()
    pull = (w[:3, :3] @ np.array([ACT_N, 0.0, 0.0])).tolist()  # toward the pin, along the actuator
    r = fea.solve(design, n.path, fixed={"near": at(10, 0, 0)},
                  loads=[{"force": pull, "on": {"near": at(-HOOK - 16, 0, 0), "r": 10}}])
    sf, across = r["safety_factor"], r.get("sf_across_layers", r["safety_factor"] * 0.5)
    worst = min(sf, across)
    return worst >= 2, (f"simulated (linear static, isotropic solid with the layer strength derated, no fatigue "
                        f"or contact): safety {worst:.2f}, {across:.2f} across printed layers, {sf:.2f} in-plane, at "
                        f"{ACT_N:.0f} N, {r['disp_peak_mm']:.1f} mm"
                        + ("" if worst >= 2 else "; the layers split first: a forged steel hook or a print with "
                                                 "its layers along the pull is the fix"))


@requirement
def fuse_protects_the_wiring(design):
    """The 25 A main fuse (docs/design.md, Control) is under what the thinnest wire on the battery
    carries and over the two motors' draw up 8%. A blown fuse drops the relays, which short the motors."""
    from anyshape.elec.wires import ampacity, harness
    rows = [r for r in harness(design)["wires"] if r["net"] == "battery 12 V"]
    wire_a = min(ampacity(r["awg"]) for r in rows)
    climb_a = 2 * MOTOR_PINS["vplus"]["i_typ"]
    peak_a = max(r["current_a"] for r in rows)
    return climb_a < FUSE_A <= wire_a, (f"{FUSE_A:g} A fuse: {climb_a:g} A up 8% (E), {wire_a:g} A for "
                                        f"{min(r['awg'] for r in rows)} AWG (chassis); everything at its rating is {peak_a:g} A")


def _hitched(design, uphill):
    """The tug and the hitched cart as one body (the nose's groove holds the cart's axle, the hook its
    handle) on its drive wheels and the cart's wheels; the caster hangs CAS_UP clear. On 8%, facing
    uphill (+1) or down (-1): the base's mass and where the line of gravity through the joint centre
    of mass meets the ground, x from the cart's axle."""
    from anyshape.sim.statics import tipping
    base = tipping(design, support=["drive_left", "drive_right", "caster"], tol=CAS_UP + 1, payload=False)
    m, (bx, _, bz) = base["mass_g"] / 1000, base["com"]
    a = radians(TILT)
    cx, cz = CART_COM[0], CART_COM[2] - R_C  # the cart's, leaned TILT deg about its axle
    kx, kz = cx * cos(a) + cz * sin(a), R_C - cx * sin(a) + cz * cos(a)
    x, z = (m * bx + CART_KG * kx) / (m + CART_KG), (m * bz + CART_KG * kz) / (m + CART_KG)
    return m, x - uphill * z * tan(radians(SLOPE))


@requirement
def stays_upright_on_8_percent(design):
    """Does not tip on an 8% slope, up or down: alone on its drive wheels and caster, and with the
    loaded 100 lb cart hitched, tug and cart as one body on the drive wheels and the cart's wheels."""
    from anyshape.sim.statics import tipping
    alone = tipping(design, slope_deg=SLOPE, support=["drive_left", "drive_right", "caster"], tol=CAS_UP + 1,
                    payload=False)
    worst = min((min(xg, AX - xg), up) for up in (1, -1) for xg in [_hitched(design, up)[1]])
    ok = alone["stable"] and worst[0] > 0
    return ok, (f"hitched: line of gravity {worst[0]:.0f} mm inside the axles, worst facing "
                f"{'uphill' if worst[1] > 0 else 'downhill'}; alone: margin {alone['margin_mm']:.0f} mm; "
                f"base {alone['mass_g'] / 1000:.1f} kg ({alone['mass_kind']})")


@requirement
def motors_climb_8_percent(design):
    "Two gear motors give the torque to tow the loaded cart up 8% (calc wheel_drive)."
    from anyshape.sim import calc
    m, xg = _hitched(design, 1)
    on_drive = xg / AX  # moments about the cart's wheels: the share of the weight on the drive wheels
    r = calc.run("wheel_drive", m=m + CART_KG, slope=SLOPE, r=R_T, crr=0.02, v=0.25, n_driven=2,
                 driven_load=max(min(on_drive, 1.0), 0.0), mu=0.45)
    t, slips = r["out"]["T_wheel"], r["out"]["slips"]
    ok = t <= MOTOR_NM and not slips
    return ok, (f"needs {t:.1f} N m a wheel of {MOTOR_NM} N m (E); {on_drive:.3f} of the weight on the drive "
                f"wheels; slips on wet concrete: {bool(slips)}")


@requirement
def drive_climbs_8_percent(design):
    """Towing the loaded cart, held at its handle and axle, the tug drives up 8% in a rigid-body
    simulation. The cart rolls on its own wheels against a rolling resistance of 0.02 (estimate)."""
    from anyshape.sim import dynamics
    r = dynamics.drive(design, seconds=2.0, slope_deg=SLOPE)
    return (r["distance_mm"] > 100 and not r["tipped"],
            f"climbed {r['distance_mm']:.0f} mm in 2 s, slip {r['slip']}, max tilt {r['max_tilt_deg']} deg")


LIP_MM, LIP_X = 13.0, 1500.0  # the driveway lip at the street, 1/2 in (oh_my_trash docs/requirements.md)


@requirement
def crosses_the_lip_up_8_percent(design):
    """With the loaded cart hitched, the tug drives up 8% over the 13 mm lip, 1.5 m ahead of the cart's
    axle, until the cart's axle is past it, in a rigid-body simulation (sim drive). The caster hangs
    CAS_UP clear, so the driven wheels meet the lip first; a caster on the ground stalls: lifting it
    lifts the drive wheels off, the frame pivoting on the cart's wheels."""
    import json
    from anyshape.core import build
    from anyshape.project import Project
    from anyshape.sim import dynamics
    data = json.loads(json.dumps(design.project.data))
    data["set"] = {**data.get("set", {}), ".lip_mm": LIP_MM, ".lip_x": LIP_X, ".cart": True}
    r = dynamics.drive(build(Project(design.project.dir, data)), seconds=9.0, slope_deg=SLOPE)
    past = r["distance_mm"] - LIP_X  # the cart's axle beyond the lip's edge
    # From a crawl, the drive wheels roll onto the edge when the motors' torque about it beats their load's
    # lever (the axle's reach past the edge) and the drag's (its height over it): statics, computed
    m, xg = _hitched(design, 1)
    w, th = (m + CART_KG) * 9.80665, radians(SLOPE)
    crawl = (w * cos(th) * xg / AX * (LIP_MM * (2 * R_T - LIP_MM)) ** 0.5
             + w * (sin(th) + 0.02 * cos(th)) * (R_T - LIP_MM)) / 2000
    return (past > 0 and not r["tipped"],
            f"at {MOTOR_DEG_S * R_T * 3.1416 / 180 / 1000:.2f} m/s the cart's axle ends {past:.0f} mm past the lip, "
            f"{r['distance_mm']:.0f} mm in 9 s, slip {r['slip']}, max tilt {r['max_tilt_deg']} deg; from a crawl the "
            f"drive wheels need {crawl:.1f} N m each of {MOTOR_NM:g} (E), so it crosses by its speed")
