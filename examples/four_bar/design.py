"""four_bar: a crank-rocker linkage on a bench plate, turned by a small gearmotor, the rocker sweeping to and fro.

A crank-rocker four-bar (Grashof: the crank is the shortest link and turns fully; the rocker swings between
two dead points). The crank, coupler and rocker are flat printed bars in two layers: the crank and the rocker
on the plate, the coupler above them. The loop is closed where the coupler's far end pins to the rocker's tip:
the design tree stays a tree (base, crank, coupler; base, rocker) and `close=("rocker", "tip_under")` tells
the simulator to hold that pin.

Millimetres. The hinge axes are vertical (+Z); the plate stands on the bench at Z=0, the crank's pivot is at
the origin and the rocker's at +X.
"""
import math

from anyshape import Assembly, P, assembly, buy, continuous, part, requirement, revolute

GROUND = 100.0  # crank pivot to rocker pivot
CRANK, COUPLER, ROCKER = 30.0, 90.0, 70.0  # pin to pin
CRANK_AT = 90.0  # deg: the crank's built angle, from +X
SWING_DEG = 50.0  # the rocker must swing through at least this
T, W = 5.0, 12.0  # bar thickness and width
WASHER = 0.5  # an M3 washer between bars that turn on each other [estimate: DIN 125 M3 is 0.5 mm thick]
H = 40.0  # top of the plate above the bench
PIN = 3.2  # clearance hole for an M3 pin screw
BORE = 5.6  # the motor's 5.4 mm shaft (Adafruit 3777, in the catalog) with 0.2 mm of play
TT_STALL_NM = 0.078  # TT gearmotor at 6 V, Adafruit 3777 product page (catalog `tt_motor`) [datasheet]
TT_RPM = 250.0  # no-load speed at 6 V, same source [datasheet]
TT_NM = TT_STALL_NM / 2  # a DC motor's peak power point: half stall torque [computed]
TT_DEG_S = TT_RPM / 2 * 6  # its speed there, on the straight torque-speed line: 125 rpm [computed]


def pose(crank_deg: float, a=GROUND, b=CRANK, c=COUPLER, d=ROCKER) -> tuple[float, float]:
    """(coupler, rocker) angles in degrees from +X for a crank angle, on the branch with the rocker above the
    ground line: the coupler's far end is where a circle of radius c about the crank pin meets one of radius d
    about the rocker's pivot."""
    t = math.radians(crank_deg)
    bx, by = b * math.cos(t), b * math.sin(t)
    dx, dy = a - bx, -by
    r = math.hypot(dx, dy)
    along = (c * c - d * d + r * r) / (2 * r)
    h = math.sqrt(max(c * c - along * along, 0.0))
    ux, uy = dx / r, dy / r
    cx, cy = bx + along * ux - h * uy, by + along * uy + h * ux
    return math.degrees(math.atan2(cy - by, cx - bx)), math.degrees(math.atan2(cy, cx - a))


def swing(a: float, b: float, c: float, d: float) -> float | None:
    """Degrees the rocker turns between its two dead points (crank and coupler in line, folded and stretched),
    by the law of cosines; None when the linkage is not a crank-rocker (Grashof with the crank shortest)."""
    s, l = min(a, b, c, d), max(a, b, c, d)
    if b != s or s + l > a + b + c + d - s - l:
        return None
    folded = math.acos((a * a + d * d - (c - b) ** 2) / (2 * a * d))  # rocker to ground line, at each dead point
    stretched = math.acos((a * a + d * d - (c + b) ** 2) / (2 * a * d))
    return math.degrees(stretched - folded)


def _box(x0, x1, y0, y1, z0, z1):
    from build123d import Box, Pos
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def _cyl(d, h, at=(0, 0, 0)):
    from build123d import Align, Cylinder, Pos
    return Pos(*at) * Cylinder(d / 2, h, align=(Align.CENTER, Align.CENTER, Align.MIN))


@part(material="PETG", process="fdm", color="#768390")
def bar(length=P(60.0, 15, 200, "mm", "pin to pin"), bore=P(PIN, 2, 8, "mm", "the near hole")):
    """A flat bar with a round end and a hole at each pin. Origin: the near hole's centre on the underside, X
    along the bar. `tip` is the far pin on top of a washer (the next bar's underside sits there), `tip_under` the
    same pin underneath."""
    from build123d import Pos
    b = _box(0, length, -W / 2, W / 2, 0, T) + _cyl(W, T) + _cyl(W, T, (length, 0, 0))
    b = b - _cyl(bore, T + 2, (0, 0, -1)) - _cyl(PIN, T + 2, (length, 0, -1))
    return b, {"tip": Pos(length, 0, T + WASHER), "tip_under": Pos(length, 0, 0)}


@part(material="PETG", process="fdm", color="#768390")
def plate(ground=P(GROUND, 40, 200, "mm", "crank pivot to rocker pivot")):
    """The bench plate on two legs: a shaft hole for the motor at the crank's pivot, a pin hole at the rocker's.
    The motor hangs under it, held by two M3 screws through its gearbox."""
    from build123d import Pos, Rot
    p = _box(-30, ground + 30, -25, 25, H - 5, H)
    p += _box(-30, -24, -25, 25, 0, H - 5) + _box(ground + 24, ground + 30, -25, 25, 0, H - 5)
    p = p - _cyl(8, 7, (0, 0, H - 6)) - _cyl(PIN, 7, (ground, 0, H - 6))
    # the crank and the rocker ride 1 mm above the plate on a washer; the shaft's end sits 2 mm under the crank's
    # top, so the gearbox meets the plate's underside, its body running along +X under the plate
    return p, {"crank": Pos(0, 0, H + 1), "rocker": Pos(ground, 0, H + 1), "shaft": Pos(0, 0, H + 4) * Rot(0, 0, -90)}


@assembly
def four_bar(crank=P(CRANK, 10, 60, "mm"), coupler=P(COUPLER, 30, 200, "mm"), rocker=P(ROCKER, 30, 200, "mm"),
             ground=P(GROUND, 40, 200, "mm")):
    "A crank-rocker four-bar: a gearmotor turns the crank; the coupler drives the rocker to and fro."
    a = Assembly()
    th3, th4 = pose(CRANK_AT, ground, crank, coupler, rocker)
    b = a.add("base", plate(ground=ground))
    a.add("motor", buy("tt_motor"), at=b["shaft"], port="shaft", contact=True)
    c = a.add("crank", bar(length=crank, bore=BORE), at=b["crank"],
              joint=continuous(CRANK_AT, effort=TT_NM, velocity=TT_DEG_S))
    a.add("coupler", bar(length=coupler), at=c["tip"], joint=continuous(th3 - CRANK_AT),
          close=("rocker", "tip_under"))  # the loop: the coupler's far pin is held on the rocker's tip
    a.add("rocker", bar(length=rocker), at=b["rocker"], joint=revolute(85.0, 150.0, th4))
    a.add("pins", buy("m3_shcs", loose=True), qty=3)  # crank-coupler, coupler-rocker, rocker-plate
    a.add("nuts", buy("m3_nut", loose=True), qty=3)
    a.add("washers", buy("m3_washer", loose=True), qty=4)
    return a


def _links(design):
    """(ground, crank, coupler, rocker) pin-to-pin lengths in mm, measured in the built design's plane."""
    import numpy as np

    from anyshape.sim import kinematics as kin
    k = kin.structure(design)
    o2, b, o4 = (k.joints[p].world[:2, 3] for p in ("crank", "coupler", "rocker"))
    n = design.node("coupler")
    c = (kin.mat(n.world) @ [*kin.mat(n.ports["tip_under"])[:3, 3], 1.0])[:2]
    return tuple(float(np.linalg.norm(u - v)) for u, v in ((o4, o2), (b, o2), (c, b), (c, o4)))


@requirement
def rocker_swings_50_deg(design):
    "The rocker swings through at least 50 degrees each turn of the crank, and the crank turns all the way round."
    a, b, c, d = _links(design)
    s = swing(a, b, c, d)
    if s is None:
        return False, f"not a crank-rocker: links {a:.1f}, {b:.1f}, {c:.1f}, {d:.1f} mm; the crank cannot turn round"
    return s >= SWING_DEG, (f"the rocker swings {s:.1f} deg (needs {SWING_DEG:.0f}) [computed: law of cosines on the "
                            f"built links {a:.1f}, {b:.1f}, {c:.1f}, {d:.1f} mm]")


@requirement
def loop_closes_as_built(design):
    "The coupler's far pin lands on the rocker's tip in the built pose, so the closed loop is the drawn one."
    import numpy as np

    from anyshape.sim import kinematics as kin
    u, r = design.node("coupler"), design.node("rocker")
    p = (kin.mat(u.world) @ [*kin.mat(u.ports["tip_under"])[:3, 3], 1.0])[:3]
    q = (kin.mat(r.world) @ [*kin.mat(r.ports["tip"])[:3, 3], 1.0])[:3]
    gap = float(np.linalg.norm(p - q))
    return gap < 0.05, f"the coupler's pin is {gap:.3f} mm from the rocker's tip [computed]"
