"""Bought parts as light models: true outer envelope, mounting features and ports, no threads.

Every definition here is an ordinary `@part(bought=True)`: the catalog binds a key such as
`608ZZ` or `nema17` to one of these with its parameters. Unless a doc says otherwise a part sits
on Z=0, centred in X and Y; a mounting face is at Z=0 with the body below it and the output
(shaft, horn, lens) pointing +Z. Ports are build123d Locations in the part's own frame.
Kernel imports stay inside the functions.

Dimensions in the tables are nominal values from the standard or the maker's drawing named in
`SOURCES`; every one is `datasheet` unless its row says `"kind": "estimate"`.
"""
from __future__ import annotations

import math

from ..api import P, part

SOURCES = {
    "iso4762": "ISO 4762 socket head cap screws (dk, k); ISO 7380 button heads; ISO 10642 countersunk",
    "iso4032": "ISO 4032 hex nuts (s, m); ISO 7089 washers (d1, d2, h); ISO 273 clearance holes, medium",
    "insert": "Heat-set insert makers' tables for 3D printed parts (OD, length, hole): estimate",
    "iso15": "ISO 15 radial bearing boundary dimensions (d, D, B)",
    "nema": "NEMA ICS 16 frame sizes 14, 17, 23 (flange, bolt spacing, pilot, shaft)",
    "servo": "Hobby servo maker drawings, micro 9 g and standard size: estimate",
    "boards": "Board makers' mechanical drawings (outline, hole positions)",
    "hiwin_mgn": "HIWIN MG series miniature linear guide catalogue (MGN9, MGN12, MGN15)",
}

# -- fasteners ----------------------------------------------------------------------------------
# d, dk/k socket head, button dk/k, nut s/m, washer d2/h, clearance (medium), tap drill,
# heat-set insert od/len/hole.
METRIC = {
    "M2": dict(d=2, dk=3.8, k=2, bdk=3.5, bk=1.3, s=4, m=1.6, wd=5, wh=0.3, clear=2.4, tap=1.6, iod=3.6, il=4.0, ihole=3.2),
    "M2.5": dict(d=2.5, dk=4.5, k=2.5, bdk=4.7, bk=1.5, s=5, m=2, wd=6, wh=0.5, clear=2.9, tap=2.05, iod=4.6, il=5.7, ihole=4.0),
    "M3": dict(d=3, dk=5.5, k=3, bdk=5.7, bk=1.65, s=5.5, m=2.4, wd=7, wh=0.5, clear=3.4, tap=2.5, iod=4.6, il=5.7, ihole=4.0),
    "M4": dict(d=4, dk=7, k=4, bdk=7.6, bk=2.2, s=7, m=3.2, wd=9, wh=0.8, clear=4.5, tap=3.3, iod=6.3, il=8.1, ihole=5.6),
    "M5": dict(d=5, dk=8.5, k=5, bdk=9.5, bk=2.75, s=8, m=4.7, wd=10, wh=1, clear=5.5, tap=4.2, iod=7.1, il=9.5, ihole=6.4),
    "M6": dict(d=6, dk=10, k=6, bdk=10.5, bk=3.3, s=10, m=5.2, wd=12, wh=1.6, clear=6.6, tap=5.0, iod=8.7, il=12.7, ihole=8.0),
    "M8": dict(d=8, dk=13, k=8, bdk=14, bk=4.4, s=13, m=6.8, wd=16, wh=1.6, clear=9.0, tap=6.8, iod=10.1, il=12.7, ihole=9.7),
    "M10": dict(d=10, dk=16, k=10, bdk=17.5, bk=5.5, s=16, m=8.4, wd=20, wh=2, clear=11.0, tap=8.5, iod=13, il=12.7, ihole=12.5),
    "M12": dict(d=12, dk=18, k=12, bdk=21, bk=6.6, s=18, m=10.8, wd=24, wh=2.5, clear=13.5, tap=10.2, iod=15, il=15, ihole=14.5),
}
SIZES = tuple(METRIC)


def _z(shape, z):
    from build123d import Pos
    return Pos(0, 0, z) * shape


def _box(x, y, z, at=(0, 0, 0)):
    from build123d import Align, Box, Pos
    return Pos(*at) * Box(x, y, z, align=(Align.CENTER, Align.CENTER, Align.MIN))


def _cyl(d, h, at=(0, 0, 0), axis="Z"):
    from build123d import Align, Cylinder, Pos, Rot
    c = Cylinder(d / 2, h, align=(Align.CENTER, Align.CENTER, Align.MIN))
    if axis == "X":
        c = Rot(0, 90, 0) * c
    elif axis == "Y":
        c = Rot(-90, 0, 0) * c
    return Pos(*at) * c


def _tube(od, idia, h, at=(0, 0, 0)):
    if not 0 < idia < od:
        raise ValueError(f"the bore ({idia:g} mm) must be above 0 and under the outside diameter ({od:g} mm)")
    return _cyl(od, h, at) - _cyl(idia, h, at)


AXES = {"+Z": (0, 0, 0), "-Z": (180, 0, 0), "+Y": (-90, 0, 0), "-Y": (90, 0, 0), "+X": (0, 90, 0), "-X": (0, -90, 0)}


def _ports(**xyz):
    """Ports from `name=(x, y, z)`, or `name=((x, y, z), "+Y")` for a port whose Z axis (the mating
    direction: what attaches there sits along it) is not +Z."""
    from build123d import Pos, Rot
    out = {}
    for k, v in xyz.items():
        pos, axis = (v[0], v[1]) if isinstance(v[1], str) else (v, "+Z")
        out[k] = Pos(*pos) * Rot(*AXES[axis])
    return out


@part(bought=True)
def box(x=P(20.0, 0.01, 1e5, "mm"), y=P(20.0, 0.01, 1e5, "mm"), z=P(20.0, 0.01, 1e5, "mm")):
    "A bought item as its outer envelope: a box on Z=0, centred in X and Y."
    return _box(x, y, z), _ports(bottom=(0, 0, 0), top=(0, 0, z), center=(0, 0, z / 2))


FORMS = ("box", "camera", "gps", "battery", "radio", "board")


@part(bought=True)
def envelope(x=P(20.0, 0.01, 1e5, "mm"), y=P(20.0, 0.01, 1e5, "mm"), z=P(20.0, 0.01, 1e5, "mm"), form=P("box", choices=FORMS)):
    "A bought item given by its size, drawn as what it is inside exactly that box (on Z=0, centred in X and Y): camera (lens up +Z), gps (patch up), battery, radio (sticks and antenna up), board."
    from build123d import Plane, RectangleRounded, extrude
    m = min(x, y)
    if form == "camera":
        shape = _box(x, y, z * 0.6) + _cyl(m * 0.7, z * 0.4, (0, 0, z * 0.6))
    elif form == "gps":
        shape = _box(x, y, z * 0.25) + _box(m * 0.7, m * 0.7, z * 0.75, (0, 0, z * 0.25))
    elif form == "battery":
        shape = extrude(Plane(origin=(-x / 2, 0, z / 2), x_dir=(0, 1, 0), z_dir=(1, 0, 0)) * RectangleRounded(y, z, min(y, z) * 0.2), x)
    elif form == "radio":
        shape = _box(x, y, z * 0.55)
        for sx in (-0.25, 0.25):
            shape = shape + _cyl(max(1.0, x * 0.05), z * 0.45, (sx * x, -0.1 * y, z * 0.55))
        shape = shape + _cyl(max(1.0, x * 0.04), z * 0.45, (0.4 * x, 0.4 * y, z * 0.55))
    elif form == "board":
        shape = _box(x, y, z * 0.2) + _box(x * 0.7, y * 0.7, z * 0.8, (0, 0, z * 0.2))
    else:
        shape = _box(x, y, z)
    ports = dict(bottom=(0, 0, 0), top=(0, 0, z), center=(0, 0, z / 2))
    if form == "camera":
        ports["lens"] = (0, 0, z)
    return shape, _ports(**ports)


@part(bought=True)
def cylinder(d=P(20.0, 0.01, 1e5, "mm"), h=P(20.0, 0.01, 1e5, "mm")):
    "A bought item as its outer envelope: a cylinder on Z=0, axis Z."
    return _cyl(d, h), _ports(bottom=(0, 0, 0), top=(0, 0, h), center=(0, 0, h / 2))


@part(bought=True)
def screw(size=P("M3", choices=SIZES), length=P(10.0, 2, 200, "mm"),
          head=P("socket", choices=("socket", "button", "flat"))):
    "Metric screw, no thread. Underside of the head (top of a flat head) at Z=0, shank down -Z."
    from build123d import Align, Cone
    t = METRIC[size]
    d = t["d"]
    if head == "flat":  # ISO 10642: head inside the length, 90 degree countersink
        dk = 2 * d
        hk = (dk - d) / 2
        shape = _z(Cone(d / 2, dk / 2, hk, align=(Align.CENTER, Align.CENTER, Align.MIN)), -hk) + _cyl(d, length - hk, (0, 0, -length))
        top = 0.0
    else:
        dk, k = (t["dk"], t["k"]) if head == "socket" else (t["bdk"], t["bk"])
        shape = _cyl(dk, k) + _cyl(d, length, (0, 0, -length))
        top = k
    return shape, _ports(seat=(0, 0, 0), tip=(0, 0, -length), top=(0, 0, top))


@part(bought=True)
def nut(size=P("M3", choices=SIZES), kind=P("hex", choices=("hex", "nyloc"))):
    "ISO 4032 hex nut (nyloc 1.3x taller), no thread, on Z=0."
    from build123d import RegularPolygon, extrude
    t = METRIC[size]
    m = t["m"] * (1.3 if kind == "nyloc" else 1)
    hexa = extrude(RegularPolygon(t["s"] / 2, 6, major_radius=False), m)
    return hexa - _cyl(t["d"], m), _ports(bottom=(0, 0, 0), top=(0, 0, m))


@part(bought=True)
def washer(size=P("M3", choices=SIZES)):
    "ISO 7089 plain washer on Z=0."
    t = METRIC[size]
    return _tube(t["wd"], t["clear"] - 0.1 * t["d"], t["wh"]), _ports(bottom=(0, 0, 0), top=(0, 0, t["wh"]))


@part(bought=True)
def heat_set_insert(size=P("M3", choices=SIZES)):
    "Heat-set insert for printed parts, top flush at Z=0, body down -Z. `hole` meta: see METRIC."
    t = METRIC[size]
    return _tube(t["iod"], t["d"], t["il"], (0, 0, -t["il"])), _ports(top=(0, 0, 0), bottom=(0, 0, -t["il"]))


# -- bearings -----------------------------------------------------------------------------------
BEARINGS = {  # code: (bore d, outside D, width B), ISO 15
    "MR63": (3, 6, 2.5), "MR85": (5, 8, 2.5), "MR105": (5, 10, 4), "623": (3, 10, 4), "624": (4, 13, 5),
    "625": (5, 16, 5), "626": (6, 19, 6), "608": (8, 22, 7), "688": (8, 16, 5), "6800": (10, 19, 5),
    "6801": (12, 21, 5), "6802": (15, 24, 5), "6803": (17, 26, 5), "6804": (20, 32, 7),
    "6000": (10, 26, 8), "6001": (12, 28, 8), "6002": (15, 32, 9), "6003": (17, 35, 10),
    "6004": (20, 42, 12), "6005": (25, 47, 12), "6200": (10, 30, 9), "6201": (12, 32, 10),
    "6202": (15, 35, 11), "6203": (17, 40, 12), "6204": (20, 47, 14), "6205": (25, 52, 15),
}


@part(bought=True)
def ball_bearing(code=P("608", choices=tuple(BEARINGS))):
    "Deep groove ball bearing as its envelope (two rings and seals), axis Z, on Z=0."
    d, D, B = BEARINGS[code]
    ring = (D - d) / 2
    shape = _tube(D, d, B) - _tube(D - 0.3 * ring, d + 0.3 * ring, 0.3, (0, 0, B - 0.3))  # seal recess shows the rings
    return shape, _ports(bottom=(0, 0, 0), center=(0, 0, B / 2), top=(0, 0, B))


# -- motion -------------------------------------------------------------------------------------
NEMA = {  # flange a, bolt spacing, pilot d x h, shaft d x len, hole d, hole depth (0: through)
    "14": dict(a=35.2, s=26.0, pd=22.0, ph=2.0, sd=5.0, sl=24.0, hd=3.0, hdep=4.5, L=34.0),
    "17": dict(a=42.3, s=31.0, pd=22.0, ph=2.0, sd=5.0, sl=24.0, hd=3.0, hdep=4.5, L=40.0),
    "23": dict(a=56.4, s=47.14, pd=38.1, ph=1.6, sd=6.35, sl=21.0, hd=5.1, hdep=0.0, L=56.0),
}


@part(bought=True)
def stepper(frame=P("17", choices=tuple(NEMA)), length=P(0.0, 0, 150, "mm", "body length; 0 is the frame's common length")):
    "NEMA stepper motor. Mounting face at Z=0, body down -Z, shaft up +Z. Ports at the bolt holes."
    t = NEMA[frame]
    L = length or t["L"]
    body = _box(t["a"], t["a"], L, (0, 0, -L))
    h = t["s"] / 2
    dep = t["hdep"] or L
    for x, y in ((h, h), (-h, h), (h, -h), (-h, -h)):
        body = body - _cyl(t["hd"], dep, (x, y, -dep))
    shape = body + _cyl(t["pd"], t["ph"]) + _cyl(t["sd"], t["sl"], (0, 0, t["ph"]))
    return shape, _ports(face=(0, 0, 0), shaft=(0, 0, t["ph"] + t["sl"]), back=(0, 0, -L),
                         hole1=(h, h, 0), hole2=(-h, h, 0), hole3=(-h, -h, 0), hole4=(h, -h, 0))


SERVOS = {  # body x, y, z; tab span, tab z (underside), tab t; hole spacing; shaft offset x; spline d, h
    "micro": dict(x=22.5, y=12.2, z=22.7, span=32.5, tz=15.9, tt=2.5, holes=27.8, ox=6.0, sd=4.8, sh=4.0),
    "standard": dict(x=40.7, y=19.7, z=37.0, span=54.0, tz=26.6, tt=2.6, holes=49.5, ox=10.0, sd=5.9, sh=5.6),
}


@part(bought=True)
def servo(size=P("standard", choices=tuple(SERVOS))):
    "Hobby servo. Bottom on Z=0, output spline up +Z offset along +X. Port `mount` under the tabs."
    t = SERVOS[size]
    shape = (_box(t["x"], t["y"], t["z"]) + _box(t["span"], t["y"], t["tt"], (0, 0, t["tz"]))
             + _cyl(t["sd"] * 2.2, 2, (t["ox"], 0, t["z"])) + _cyl(t["sd"], t["sh"], (t["ox"], 0, t["z"] + 2)))
    for x in (t["holes"] / 2, -t["holes"] / 2):
        shape = shape - _cyl(2.2 if size == "micro" else 4.6, t["tt"], (x, 0, t["tz"]))
    return shape, _ports(bottom=(0, 0, 0), mount=(0, 0, t["tz"]), horn=(t["ox"], 0, t["z"] + 2 + t["sh"]))


GEARMOTORS = {  # cylinder or box body: d or (x, y), body length, shaft d, shaft length, mount PCD, mount hole
    "n20": dict(x=12.0, y=10.0, L=24.0, sd=3.0, sl=10.0),
    "25mm": dict(d=25.0, L=52.0, sd=4.0, sl=12.0, pcd=17.0, hd=3.0),
    "37mm": dict(d=37.0, L=57.0, sd=6.0, sl=15.0, pcd=31.0, hd=3.0),
    "tt": dict(x=22.0, y=18.0, L=70.0, sd=5.4, sl=9.0, side=True),  # Adafruit 3777: 70 x 22 x 18 mm
}


@part(bought=True)
def gearmotor(kind=P("37mm", choices=tuple(GEARMOTORS))):
    "DC gearmotor. Gearbox face at Z=0, body down -Z, output shaft +Z (the TT motor's shaft is on its side, +Y)."
    t = GEARMOTORS[kind]
    L = t["L"]
    if "d" in t:
        body = _cyl(t["d"], L, (0, 0, -L))
        for i in range(6):
            a = math.radians(60 * i)
            body = body - _cyl(t["hd"], 5, (t["pcd"] / 2 * math.cos(a), t["pcd"] / 2 * math.sin(a), -5))
    else:
        body = _box(t["x"], t["y"], L, (0, 0, -L))
    if t.get("side"):
        z = -11.0
        shape = body + _cyl(t["sd"], t["sl"], (0, t["y"] / 2, z), axis="Y")
        return shape, _ports(face=(0, 0, 0), shaft=((0, t["y"] / 2 + t["sl"], z), "+Y"), back=(0, 0, -L))
    shape = body + _cyl(t["sd"], t["sl"])
    return shape, _ports(face=(0, 0, 0), shaft=(0, 0, t["sl"]), back=(0, 0, -L))


def _stator(stator: str) -> tuple[float, float]:
    s = "".join(c for c in str(stator) if c.isdigit())
    if len(s) != 4:
        raise ValueError(f"stator {stator!r}: give four digits, diameter then height in mm, as 2207")
    return float(s[:2]), float(s[2:])


@part(bought=True)
def outrunner(stator=P("2207", doc="stator diameter then height, mm, four digits: any size; the catalog has 1104, 1404, 2207, 2212, 2306, 2806, 3508, 4114, 5010")):
    "Brushless outrunner. Base mounting face at Z=0, bell and shaft up +Z. Envelope from stator size: estimate."
    sd, sh = _stator(stator)
    bell = sd + 6.0
    base_h = 3.0 + sd * 0.05
    bell_h = sh + 6.0
    shaft = 3.0 if sd < 20 else 5.0
    m = 9.0 if sd < 14 else 16.0 if sd < 25 else 25.0 if sd < 40 else 30.0
    shape = _cyl(bell * 0.9, base_h) + _cyl(bell, bell_h, (0, 0, base_h)) + _cyl(shaft, 8.0, (0, 0, base_h + bell_h))
    top = base_h + bell_h
    return shape, _ports(base=(0, 0, 0), prop=(0, 0, top), shaft=(0, 0, top + 8.0), hole1=(m / 2, 0, 0), hole2=(-m / 2, 0, 0))


@part(bought=True)
def propeller(dia_in=P(5.0, 1, 40, "in"), pitch_in=P(4.0, 1, 30, "in"), blades=P(3, 2, 6), bore=P(5.0, 0, 20, "mm")):
    "Propeller: hub on Z=0, axis Z, shaft bore; tapered blades twisted to the pitch angle, inside the hub's height. The disc is dia_in across."
    from build123d import Plane, Rectangle, Rot, loft
    D = dia_in * 25.4
    R = D / 2
    hub_d, hub_h = max(8.0, D * 0.08), max(5.0, D * 0.05)
    t0 = max(1.0, D * 0.01)
    secs = []
    for f, chord, thick in ((hub_d * 0.35 / R, 0.10, t0), (0.55, 0.085, 0.7 * t0), (0.98, 0.045, 0.45 * t0)):
        r, c = f * R, max(3.0, chord * D)
        pitch = math.degrees(math.atan2(pitch_in * 25.4, 2 * math.pi * r))  # blade angle at radius r
        fit = math.degrees(math.asin(min(1.0, max(0.0, (hub_h * 0.95 - thick) / c))))  # stays within the hub height
        a = min(pitch, fit)
        plane = Plane(origin=(r, 0, hub_h / 2), x_dir=(0, 1, 0), z_dir=(1, 0, 0))
        secs.append(plane * Rectangle(c, thick, rotation=a))
    blade = loft(secs)
    shape = _cyl(hub_d, hub_h)
    for i in range(blades):
        shape = shape + Rot(0, 0, 360.0 * i / blades) * blade
    if bore > 0:
        shape = shape - _cyl(min(bore, hub_d - 2), hub_h)
    return shape, _ports(hub=(0, 0, 0), top=(0, 0, hub_h))


# -- power and electronics ----------------------------------------------------------------------
@part(bought=True)
def lipo(cells=P(4, 1, 14), capacity_mah=P(1500.0, 100, 50000, "mAh"), c_rating=P(50.0, 1, 200, "C")):
    "LiPo pack on Z=0, long side X, its long edges rounded, the power lead out of +X. Size from 250 Wh/L, 8 mm per cell stacked in Z: estimate."
    from build123d import Plane, RectangleRounded, extrude
    wh = 3.7 * cells * capacity_mah / 1000.0
    vol = wh / 0.25 * 1000.0  # mm3: 250 Wh/L
    rows = 1 if cells <= 6 else 2
    z = 8.0 * cells / rows
    xy = vol / z
    y = math.sqrt(xy / 2.2)
    x = xy / y
    r = min(y, z) * 0.2
    pack = extrude(Plane(origin=(-x / 2, 0, z / 2), x_dir=(0, 1, 0), z_dir=(1, 0, 0)) * RectangleRounded(y, z, r), x)
    w = min(3.0, z * 0.3, y * 0.15)  # the two power wires leave the +X end as short stubs
    for sy in (-1, 1):
        pack = pack + _cyl(w, min(8.0, x * 0.2), (x / 2, sy * w * 0.6, z / 2), axis="X")
    return pack, _ports(bottom=(0, 0, 0), top=(0, 0, z), lead=((x / 2, 0, z / 2), "+X"))


BOARDS = {  # outline x, y, pcb t, component height, holes [(x, y)] from the outline's lower left, hole d
    "rpi4": dict(x=85.0, y=56.0, t=1.6, h=16.0, hd=2.7, holes=[(3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5)]),
    "rpi5": dict(x=85.0, y=56.0, t=1.6, h=16.0, hd=2.7, holes=[(3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5)]),
    "rpi_zero2w": dict(x=65.0, y=30.0, t=1.6, h=5.0, hd=2.7, holes=[(3.5, 3.5), (61.5, 3.5), (3.5, 26.5), (61.5, 26.5)]),
    "jetson_orin_nano": dict(x=100.0, y=79.0, t=1.6, h=28.0, hd=3.0, holes=[(7.0, 10.5), (93.0, 10.5), (7.0, 68.5), (93.0, 68.5)], kind="estimate"),
    "arduino_uno": dict(x=68.6, y=53.4, t=1.6, h=11.0, hd=3.2, holes=[(13.97, 2.54), (15.24, 50.8), (66.04, 7.62), (66.04, 35.56)]),
    "arduino_nano": dict(x=43.2, y=18.5, t=1.6, h=6.0, hd=1.8, holes=[(1.3, 1.3), (41.9, 1.3), (1.3, 17.2), (41.9, 17.2)], headers=True),
    "arduino_mega": dict(x=101.6, y=53.3, t=1.6, h=11.0, hd=3.2, holes=[(13.97, 2.54), (15.24, 50.8), (66.04, 7.62), (66.04, 35.56), (90.17, 50.8), (96.52, 2.54)]),
    "esp32_devkitc": dict(x=55.3, y=28.0, t=1.6, h=5.0, hd=0.0, holes=[], kind="estimate", headers=True),
    "pico": dict(x=51.0, y=21.0, t=1.0, h=3.0, hd=2.1, holes=[(2.0, 4.8), (2.0, 16.2), (49.0, 4.8), (49.0, 16.2)], headers=True),
    "teensy41": dict(x=61.0, y=18.0, t=1.6, h=4.0, hd=0.0, holes=[], headers=True),
    "stm32_bluepill": dict(x=53.0, y=22.5, t=1.6, h=5.0, hd=0.0, holes=[], kind="estimate", headers=True),
    "fc_20x20": dict(x=27.0, y=27.0, t=1.6, h=13.0, hd=2.0, holes=[(3.5, 3.5), (23.5, 3.5), (3.5, 23.5), (23.5, 23.5)], kind="estimate"),
    "fc_30x30": dict(x=36.0, y=36.0, t=1.6, h=16.0, hd=3.2, holes=[(2.75, 2.75), (33.25, 2.75), (2.75, 33.25), (33.25, 33.25)], kind="estimate"),
    "rpi_camera_v3": dict(x=25.0, y=24.0, t=1.0, h=11.5, hd=2.2, holes=[(2.0, 2.0), (23.0, 2.0), (2.0, 14.5), (23.0, 14.5)], lens=(12.5, 14.5, 8.5, 7.0)),
    "feather": dict(x=50.8, y=22.86, t=1.6, h=6.0, hd=2.5, holes=[(2.54, 2.54), (48.26, 2.54), (2.54, 20.32), (48.26, 20.32)], headers=True),
    "rpi_camera_v2": dict(x=25.0, y=24.0, t=1.0, h=9.0, hd=2.2, holes=[(2.0, 2.0), (23.0, 2.0), (2.0, 14.5), (23.0, 14.5)], lens=(12.5, 14.5, 8.5, 6.0)),
    "fpv_camera_micro": dict(x=19.0, y=19.0, t=1.0, h=20.0, hd=0.0, holes=[], kind="estimate", lens=(9.5, 9.5, 19.0, 14.0)),
    "esp32_cam": dict(x=27.0, y=40.5, t=1.6, h=12.0, hd=0.0, holes=[], kind="estimate", lens=(13.5, 28.0, 8.5, 8.0)),
    "vl53l0x": dict(x=21.0, y=18.0, t=1.6, h=3.0, hd=2.5, holes=[(2.5, 6.35), (15.3, 6.35)], kind="estimate", beam=(10.5, 9.0)),
    "vl53l1x": dict(x=25.4, y=17.8, t=1.6, h=3.0, hd=2.5, holes=[(2.5, 8.9), (22.9, 8.9)], kind="estimate", beam=(12.7, 8.9)),
    "mpu6050": dict(x=21.0, y=16.0, t=1.6, h=3.0, hd=3.0, holes=[(2.5, 13.5), (18.5, 13.5)], kind="estimate"),
    "bno055": dict(x=26.7, y=20.3, t=1.6, h=3.0, hd=2.5, holes=[(2.5, 2.5), (24.2, 2.5), (2.5, 17.8), (24.2, 17.8)], kind="estimate"),
    "hc_sr04": dict(x=45.0, y=20.0, t=1.6, h=15.0, hd=1.0, holes=[(1.0, 1.0), (44.0, 1.0), (1.0, 19.0), (44.0, 19.0)], beam=(22.5, 10.0), cans=(26.0, 16.0)),
    "gps_neo_m8n": dict(x=35.0, y=26.0, t=1.6, h=8.0, hd=3.0, holes=[(2.5, 2.5), (32.5, 2.5), (2.5, 23.5), (32.5, 23.5)], kind="estimate", patch=25.0),
    "gps_puck": dict(x=50.0, y=50.0, t=1.6, h=15.0, hd=0.0, holes=[], kind="estimate", patch=25.0),
    "motor_driver_l298n": dict(x=43.0, y=43.0, t=1.6, h=27.0, hd=3.0, holes=[(3.0, 3.0), (40.0, 3.0), (3.0, 40.0), (40.0, 40.0)], kind="estimate"),
    "stepper_driver_tmc2209": dict(x=20.3, y=15.2, t=1.6, h=12.0, hd=0.0, holes=[], kind="estimate"),
    "buck_converter": dict(x=43.0, y=21.0, t=1.6, h=14.0, hd=3.0, holes=[(6.0, 2.5), (37.0, 18.5)], kind="estimate"),
    "relay_module_1ch": dict(x=50.0, y=26.0, t=1.6, h=19.0, hd=3.0, holes=[(3.0, 3.0), (47.0, 3.0), (3.0, 23.0), (47.0, 23.0)], kind="estimate"),
}


@part(bought=True)
def board(code=P("rpi4", choices=tuple(BOARDS))):
    "A circuit board with its mounting holes: PCB on Z=0, components as one envelope on top. Ports `hole1..`; a camera's `lens` and a range sensor's `beam` look +Z."
    t = BOARDS[code]
    x0, y0 = -t["x"] / 2, -t["y"] / 2
    pcb = _box(t["x"], t["y"], t["t"])
    for hx, hy in t["holes"]:
        pcb = pcb - _cyl(t["hd"], t["t"], (x0 + hx, y0 + hy, 0))
    if "lens" in t:  # a camera: sensor housing and lens barrel at the lens, up to the top
        lx, ly, body, lens_d = t["lens"]
        c = (x0 + lx, y0 + ly)
        pcb = pcb + _box(body, body, t["h"] * 0.5, (*c, t["t"])) + _cyl(lens_d, t["h"] * 0.5, (*c, t["t"] + t["h"] * 0.5))
    elif "cans" in t:  # an ultrasonic sensor: its two transducer cans, the beam between them
        pitch, can = t["cans"]
        for sx in (-1, 1):
            pcb = pcb + _cyl(can, t["h"], (sx * pitch / 2, 0, t["t"]))
    elif t.get("headers") and t["h"] > 0:  # a dev board: a pin header along each long edge, the chip between
        for sy in (-1, 1):
            pcb = pcb + _box(t["x"] * 0.8, 2.54, t["h"], (0, sy * (t["y"] / 2 - 1.27 - 0.6), t["t"]))
        pcb = pcb + _box(t["x"] * 0.3, t["y"] * 0.4, t["h"] * 0.4, (0, 0, t["t"]))
    elif "patch" in t:  # a GPS: the square ceramic patch antenna on top
        pcb = pcb + _box(t["patch"], t["patch"], t["h"], (0, 0, t["t"]))
    elif t["h"] > 0:  # components, kept clear of the holes
        m = max([t["hd"] * 2 + 1] + [0])
        pcb = pcb + _box(max(t["x"] - 2 * m, t["x"] * 0.5), max(t["y"] - 2 * m, t["y"] * 0.5), t["h"], (0, 0, t["t"]))
    ports = {f"hole{i + 1}": (x0 + hx, y0 + hy, 0) for i, (hx, hy) in enumerate(t["holes"])}
    if "lens" in t:  # a camera looks along +Z of its `lens` port; position from the outline: estimate
        ports["lens"] = (c[0], c[1], t["t"] + t["h"])
    if "beam" in t:  # a range sensor measures along +Z of its `beam` port; position from the outline: estimate
        ports["beam"] = (x0 + t["beam"][0], y0 + t["beam"][1], t["t"] + t["h"])
    return pcb, _ports(bottom=(0, 0, 0), top=(0, 0, t["t"] + t["h"]), **ports)


# -- structure and stock ------------------------------------------------------------------------
EXTRUSIONS = {"2020": (20, 20, 6.2, 4.2), "2040": (20, 40, 6.2, 4.2), "3030": (30, 30, 8.2, 6.8), "4040": (40, 40, 8.2, 8.0),
              "1010": (25.4, 25.4, 6.6, 5.3), "1020": (25.4, 50.8, 6.6, 5.3)}  # 10 series: 1 x 1 in and 1 x 2 in


@part(bought=True)
def extrusion(profile=P("2020", choices=tuple(EXTRUSIONS)), length=P(300.0, 10, 6000, "mm")):
    "T-slot aluminium extrusion standing on Z=0, slots as plain grooves, centre bores open."
    w, h, slot, bore = EXTRUSIONS[profile]
    shape = _box(w, h, length)
    depth = 6.0 if w <= 20 else 7.5 if w < 30 else 9.0
    cells = int(h // w)
    for c in range(cells):
        cy = -h / 2 + w / 2 + c * w
        shape = shape - _cyl(bore, length, (0, cy, 0))
        for sx in (-1, 1):
            shape = shape - _box(depth, slot, length, (sx * (w / 2 - depth / 2), cy, 0))
    for sy in (-1, 1):
        shape = shape - _box(slot, depth, length, (0, sy * (h / 2 - depth / 2), 0))
    return shape, _ports(bottom=(0, 0, 0), top=(0, 0, length), center=(0, 0, length / 2))


@part(bought=True)
def rod(d=P(8.0, 0.5, 500, "mm"), length=P(300.0, 1, 6000, "mm"), material=P("304")):
    "Round bar or shaft standing on Z=0."
    return _cyl(d, length), _ports(bottom=(0, 0, 0), top=(0, 0, length), center=(0, 0, length / 2))


@part(bought=True)
def tube(od=P(20.0, 1, 500, "mm"), wall=P(2.0, 0.2, 50, "mm"), length=P(300.0, 1, 6000, "mm"),
         square=False, material=P("6061-T6")):
    "Round or square tube standing on Z=0."
    if not 0 < 2 * wall < od:
        raise ValueError(f"wall {wall:g} mm must be under half the outside size {od:g} mm")
    if square:
        shape = _box(od, od, length) - _box(od - 2 * wall, od - 2 * wall, length)
    else:
        shape = _tube(od, od - 2 * wall, length)
    return shape, _ports(bottom=(0, 0, 0), top=(0, 0, length), center=(0, 0, length / 2))


RAILS = {  # rail w, h; carriage W, L (H: block), H total from rail base, hole C x B
    "MGN9": dict(w=9.0, h=6.5, W=20.0, L=39.9, H=10.0, C=15.0, B=16.0, hd=2.0),
    "MGN12": dict(w=12.0, h=8.0, W=27.0, L=45.4, H=13.0, C=20.0, B=20.0, hd=3.0),
    "MGN15": dict(w=15.0, h=10.0, W=32.0, L=58.8, H=16.0, C=25.0, B=25.0, hd=3.0),
}


@part(bought=True)
def linear_rail(size=P("MGN12", choices=tuple(RAILS)), length=P(300.0, 20, 3000, "mm")):
    "Miniature linear guide rail along X, base on Z=0. Port `carriage` is where a carriage's base sits."
    t = RAILS[size]
    shape = _box(length, t["w"], t["h"])
    for i in range(int((length - 20) // 25) + 1):  # mounting holes every 25 mm from 10 mm in
        shape = shape - _cyl(3.5 if t["w"] >= 12 else 2.5, t["h"], (-length / 2 + 10 + 25 * i, 0, 0))
    return shape, _ports(bottom=(0, 0, 0), carriage=(0, 0, 0), start=(-length / 2, 0, 0), end=(length / 2, 0, 0))


@part(bought=True)
def rail_carriage(size=P("MGN12", choices=tuple(RAILS))):
    "Carriage for a miniature rail, its frame on the rail base (Z=0); top face at H. Ports at the holes."
    t = RAILS[size]
    shape = _box(t["L"], t["W"], t["H"] - 3.0, (0, 0, 3.0)) - _box(t["L"], t["w"] + 0.4, t["h"] - 3.0 + 0.2, (0, 0, 3.0))
    cx, cy = t["C"] / 2, t["B"] / 2
    for x, y in ((cx, cy), (-cx, cy), (cx, -cy), (-cx, -cy)):
        shape = shape - _cyl(t["hd"], 4.0, (x, y, t["H"] - 4.0))
    return shape, _ports(rail=(0, 0, 0), top=(0, 0, t["H"]), hole1=(cx, cy, t["H"]), hole2=(-cx, cy, t["H"]),
                         hole3=(-cx, -cy, t["H"]), hole4=(cx, -cy, t["H"]))


@part(bought=True)
def lead_screw(d=P(8.0, 4, 40, "mm"), length=P(300.0, 20, 2000, "mm"), lead=P(8.0, 0.5, 40, "mm")):
    "Trapezoidal lead screw as its major diameter, standing on Z=0."
    return _cyl(d, length), _ports(bottom=(0, 0, 0), top=(0, 0, length))


@part(bought=True)
def lead_nut(d=P(8.0, 4, 40, "mm")):
    "Flanged lead screw nut (T8 style): flange on Z=0, body up. Size scales from the T8: estimate."
    k = d / 8.0
    fl, bd = 22.0 * k, 10.2 * k
    shape = _tube(fl, d, 3.5 * k) + _tube(bd, d, 11.5 * k, (0, 0, 3.5 * k))
    r = 8.0 * k
    for i in range(4):
        a = math.radians(90 * i + 45)
        shape = shape - _cyl(3.5 * k, 3.5 * k, (r * math.cos(a), r * math.sin(a), 0))
    return shape, _ports(bottom=(0, 0, 0), top=(0, 0, 15.0 * k))


@part(bought=True)
def wheel(d=P(100.0, 10, 1500, "mm"), width=P(30.0, 3, 400, "mm"), bore=P(8.0, 1, 100, "mm")):
    "Wheel, axis Z, centred on the origin: tyre, a web recessed from both faces, hub. Port `axle` is its hub centre."
    shape = _tube(d, bore, width, (0, 0, -width / 2))
    rim, hub = d * 0.78, min(max(bore * 2.2, d * 0.22), d * 0.7)
    if width >= 4 and rim - hub > 2:  # the web: each face recessed a third of the width between hub and rim
        for z in (width / 2 - width / 3, -width / 2):
            shape = shape - _tube(rim, hub, width / 3, (0, 0, z))
    return shape, _ports(axle=(0, 0, 0), face=(0, 0, width / 2))


@part(bought=True)
def caster(d=P(50.0, 20, 300, "mm"), swivel=True):
    "Plate caster: wheel touches Z=0, mounting plate on top. Envelope from the wheel size: estimate."
    w = d * 0.4
    h = d * 1.3
    plate = d * 1.0
    shape = _cyl(d, w, (-w / 2, 0, d / 2), axis="X") + _box(w + 6, d * 0.6, h - d * 0.5 - 3, (0, 0, d * 0.5)) \
        + _box(plate, plate, 3.0, (0, 0, h - 3.0))
    hx = plate / 2 - 5
    return shape, _ports(floor=(0, 0, 0), mount=(0, 0, h), hole1=(hx, hx, h), hole2=(-hx, hx, h),
                         hole3=(-hx, -hx, h), hole4=(hx, -hx, h))


@part(bought=True)
def hub_motor(d_in=P(6.5, 4, 16, "in"), width=P(0.0, 0, 200, "mm", "0 is the common width for the size")):
    "Hub motor wheel, axis Z, centred on the origin; the axle stub sticks out both sides. Envelope: estimate."
    D = d_in * 25.4
    w = width or (45.0 + 2.0 * d_in)
    shape = _cyl(D, w, (0, 0, -w / 2)) + _cyl(12.0, w + 40.0, (0, 0, -w / 2 - 20.0))
    return shape, _ports(axle=(0, 0, 0), axle_a=(0, 0, w / 2 + 20.0), axle_b=(0, 0, -w / 2 - 20.0), floor=(0, -D / 2, 0))


@part(bought=True)
def linear_actuator(stroke=P(100.0, 10, 1000, "mm"), force_n=P(900.0, 10, 10000, "N")):
    "12 V linear actuator, retracted, along +Z: rear clevis at Z=0, rod end at the top. Envelope: estimate."
    base = stroke + 110.0
    shape = _box(32.0, 55.0, base) + _cyl(20.0, 30.0, (0, 0, base))
    return shape, _ports(base=(0, 0, 0), rod=(0, 0, base + 30.0), extended=(0, 0, base + 30.0 + stroke))


@part(bought=True)
def spring(od=P(10.0, 1, 300, "mm"), wire=P(1.0, 0.1, 30, "mm"), free_length=P(30.0, 1, 1000, "mm")):
    "Compression spring as its swept tube (no helix), standing on Z=0."
    return _tube(od, od - 2 * wire, free_length), _ports(bottom=(0, 0, 0), top=(0, 0, free_length))


@part(bought=True)
def magnet(d=P(10.0, 1, 100, "mm"), h=P(3.0, 0.5, 50, "mm")):
    "Neodymium disc magnet on Z=0."
    return _cyl(d, h), _ports(bottom=(0, 0, 0), top=(0, 0, h))


SWITCHES = {  # body x, y, z below the panel; bezel x, y (or d), t above; panel cutout x, y (or d)
    "micro_limit": dict(x=20.0, y=6.4, z=10.2, bx=0, by=0, bt=0, holes=9.5),
    "rocker": dict(x=19.0, y=13.0, z=20.0, bx=21.0, by=15.0, bt=3.0, cut=(19.0, 13.0)),
    "push_12mm": dict(d=12.0, z=20.0, bd=14.0, bt=2.0, cut=12.0),
    "push_16mm": dict(d=16.0, z=25.0, bd=19.0, bt=3.0, cut=16.0),
    "toggle": dict(x=13.0, y=8.0, z=10.0, d=6.0, bushing=9.0, cut=6.2),
    "emergency_stop": dict(d=22.0, z=35.0, bd=40.0, bt=25.0, cut=22.0),
}


@part(bought=True)
def switch(kind=P("rocker", choices=tuple(SWITCHES))):
    "Switch or button. Panel front face at Z=0, body behind it (-Z), actuator in front (+Z); micro switch sits on Z=0."
    t = SWITCHES[kind]
    if kind == "micro_limit":
        shape = _box(t["x"], t["y"], t["z"]) + _box(t["x"] * 0.9, 4.0, 0.5, (0, 0, t["z"]))
        for x in (-t["holes"] / 2, t["holes"] / 2):
            shape = shape - _cyl(2.3, t["y"], (x, -t["y"] / 2, 5.1), axis="Y")
        return shape, _ports(bottom=(0, 0, 0), lever=(0, 0, t["z"] + 0.5))
    if kind == "toggle":
        shape = _box(t["x"], t["y"], t["z"], (0, 0, -t["z"])) + _cyl(t["d"], t["bushing"]) + _cyl(3.0, 12.0, (0, 0, t["bushing"]))
        return shape, _ports(panel=(0, 0, 0), back=(0, 0, -t["z"]))
    if "d" in t:
        shape = _cyl(t["d"], t["z"], (0, 0, -t["z"])) + _cyl(t["bd"], t["bt"])
    else:
        shape = _box(t["x"], t["y"], t["z"], (0, 0, -t["z"])) + _box(t["bx"], t["by"], t["bt"])
    return shape, _ports(panel=(0, 0, 0), back=(0, 0, -t["z"]))


CONNECTORS = {  # x, y, z envelope of a mated pair half
    "xt30": (10.0, 5.2, 12.0), "xt60": (15.8, 8.2, 16.0), "xt90": (21.0, 10.0, 21.0),
    "barrel_5.5x2.1": (9.0, 14.0, 11.0), "usb_c": (9.0, 7.5, 3.3), "dc_jack_panel": (11.0, 11.0, 18.0),
    "jst_xh_2": (7.4, 5.75, 7.0), "jst_xh_3": (9.9, 5.75, 7.0), "jst_xh_4": (12.4, 5.75, 7.0),
    "jst_ph_2": (6.0, 4.5, 6.0), "dupont_1x4": (10.2, 2.54, 14.0), "terminal_block_2": (10.0, 7.5, 10.0),
}


@part(bought=True)
def connector(kind=P("xt60", choices=tuple(CONNECTORS))):
    "Connector housing on Z=0, mating face up +Z; the XT series shows its keyed D shape (two corners cut on -Y)."
    x, y, z = CONNECTORS[kind]
    if kind.startswith("xt"):
        from build123d import Polygon, extrude
        c = y * 0.3
        shape = extrude(Polygon((-x / 2, y / 2), (-x / 2, -y / 2 + c), (-x / 2 + c, -y / 2), (x / 2 - c, -y / 2),
                                (x / 2, -y / 2 + c), (x / 2, y / 2), align=None), z)  # counter-clockwise: extrudes +Z
    else:
        shape = _box(x, y, z)
    return shape, _ports(bottom=(0, 0, 0), mate=(0, 0, z))
