"""glider: a small fixed-wing plane, 800 mm span, under 250 g, for $120.

A flat foam-board wing in two halves with dihedral (rudder and elevator only, so the dihedral
gives the roll), a printed PLA pod that carries the battery, ESC, receiver and two micro servos,
a carbon tube boom and a foam tail. One brushless motor pulls from the nose.

Millimetres. +X is forward (the nose), +Z up; the pod's floor is Z=0, its rear wall X=0.
"""
from anyshape import Assembly, P, assembly, buy, part, requirement, revolute

FOAM_G_CM3 = 0.06  # paper-faced foam board, 4.8 mm: about 110 g a 20 x 30 in sheet [estimate]
FOAM_T = 5.0
POD = (200.0, 36.0, 36.0)  # outside of the pod: length, width, height
WALL = 0.8
SG90_NM = 0.177  # 1.8 kg.cm at 4.8 V, the library's sg90 entry [estimate]
SG90_DEG_S = 600.0  # 0.1 s per 60 deg, the same entry [estimate]
HINGE_GAP = 3.0  # fixed surface to moving surface: a 5 mm sheet turning 25 deg needs it
ROOT_GAP = 1.0  # between the two wing halves at the root
BOOM_LEN = 400.0
STAB = (300.0, 60.0)  # span, chord
FIN_H = 120.0
SURF_CHORD = 30.0  # elevator and rudder
RUDDER_Z0 = 42.0  # above the elevator's full swing
CL_MAX = 0.8  # flat foam plate at low Reynolds number [estimate]
RHO = 1.225  # ISA sea level [datasheet: ISO 2533]


def _box(x0, x1, y0, y1, z0, z1):
    from build123d import Box, Pos
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def _foam(vol_mm3):
    return round(vol_mm3 / 1000 * FOAM_G_CM3, 2)


@part(material="foam_board", process="laser_cut", color="#c9d1d9")
def wing_half(span=P(400.0, 300, 600, "mm"), chord=P(150.0, 100, 250, "mm"), side=1.0):
    "One wing panel, a flat sheet: its leading edge on X=0, its root on Y=0, cut by laser or knife."
    y0, y1 = (ROOT_GAP, span) if side > 0 else (-span, -ROOT_GAP)
    return _box(-chord, 0, y0, y1, 0, FOAM_T)


@part(material="foam_board", process="laser_cut", color="#c9d1d9")
def stabilizer(span=P(STAB[0], 200, 400, "mm"), chord=P(STAB[1], 40, 100, "mm")):
    "The fixed horizontal tail: its trailing edge on X=0."
    return _box(-chord, 0, -span / 2, span / 2, 0, FOAM_T)


@part(material="foam_board", process="laser_cut", color="#c9d1d9")
def fin(height=P(FIN_H, 80, 200, "mm"), chord=P(STAB[1], 40, 100, "mm")):
    "The fixed vertical tail: its trailing edge on X=0, standing on Z=0."
    return _box(-chord, 0, -FOAM_T / 2, FOAM_T / 2, 0, height)


@part(material="foam_board", process="laser_cut", color="#adbac7")
def surface(length=P(STAB[0], 60, 400, "mm"), chord=P(SURF_CHORD, 15, 60, "mm")):
    "A control surface: the hinge line is Z, the surface trails along -X behind a 1 mm gap."
    return _box(-HINGE_GAP - chord, -HINGE_GAP, -FOAM_T / 2, FOAM_T / 2, 0, length)


@part(material="PLA", process="fdm", color="#768390")
def pod(length=P(POD[0], 150, 240, "mm"), width=P(POD[1], 30, 60, "mm"), height=P(POD[2], 30, 60, "mm")):
    "An open-top printed box: the wing is its lid. A 3 mm nose wall takes the motor's screws."
    from build123d import Pos, Rot
    p = _box(0, length, -width / 2, width / 2, 0, height)
    p -= _box(WALL, length - 3, -width / 2 + WALL, width / 2 - WALL, WALL, height + 1)
    return p, {"nose": Pos(length, 0, height / 2) * Rot(0, 90, 0), "tail": Pos(0, 0, height / 2),
               "top": Pos(0, 0, height)}


RX_PINS = {"vin": {"type": "power_in", "v": [4.0, 6.5], "i_typ": 0.04, "kind": "estimate"}, "gnd": {"type": "gnd"},
           **{f"ch{i}": {"type": "signal", "v": [0, 3.3], "dir": "out"} for i in range(1, 5)}}
ESC_PINS = {"vbat": {"type": "power_in", "v": [6, 12.6], "i_typ": 0.05, "i_max": 0.1, "kind": "estimate"},  # its own draw; the motor is counted on its pins,
            "signal": {"type": "signal", "v": [3.3, 5], "dir": "in"},
            "bec_5v": {"type": "power_out", "v": [4.9, 5.1], "i_max": 2, "kind": "estimate"},
            "gnd": {"type": "gnd"},
            "motor": {"type": "power_out", "v": [0, 8.4], "i_max": 12, "conductors": 3}}
MOTOR_PINS = {"phases": {"type": "power_in", "v": [0, 12.6], "i_typ": 4.0, "i_max": 12, "kind": "estimate"}}


@assembly(tags=("aircraft",))
def glider(span=P(800.0, 600, 1000, "mm"), chord=P(150.0, 100, 250, "mm"), wing_x=P(95.0, 40, 180, "mm", "leading edge from the pod's rear"),
           dihedral=P(5.0, 0, 10, "deg"), battery_x=P(140.0, 118, 156, "mm"), throw=P(25.0, 10, 35, "deg")):
    "A foam-board plane on a printed pod: one motor, rudder and elevator on micro servos."
    from build123d import Location, Rot
    a = Assembly()
    pd = a.add("pod", pod())
    half = span / 2
    a.add("wing_r", wing_half(span=half, chord=chord, side=1.0), at=Location((wing_x, 0, POD[2]), (dihedral, 0, 0)),
          contact=True, mass_g=_foam(chord * (half - ROOT_GAP) * FOAM_T), mass_kind="estimate")
    a.add("wing_l", wing_half(span=half, chord=chord, side=-1.0), at=Location((wing_x, 0, POD[2]), (-dihedral, 0, 0)),
          contact=True, mass_g=_foam(chord * (half - ROOT_GAP) * FOAM_T), mass_kind="estimate")
    a.add("boom", buy("carbon tube 8 x 6 mm, 500 mm", size=(BOOM_LEN, 8, 8), mass_g=14.1, price=7.99,
                      supplier="Amazon", url="https://www.amazon.com/s?k=carbon+fiber+tube+8mm+6mm+500mm", date="2026-12-12"), at=(-BOOM_LEN / 2, 0, POD[2] / 2 - 4), contact=True)
    tail_x, tail_z = -BOOM_LEN, POD[2] / 2 + 4
    a.add("stab", stabilizer(), at=(tail_x + STAB[1], 0, tail_z), contact=True,
          mass_g=_foam(STAB[0] * STAB[1] * FOAM_T), mass_kind="estimate")
    a.add("fin", fin(), at=(tail_x + STAB[1], 0, tail_z + FOAM_T), contact=True,
          mass_g=_foam(FIN_H * STAB[1] * FOAM_T), mass_kind="estimate")
    sk = dict(effort=SG90_NM, velocity=SG90_DEG_S)
    a.add("elevator", surface(length=STAB[0]), at=Location((tail_x, -STAB[0] / 2, tail_z + FOAM_T / 2), (-90, 0, 0)),
          contact=True, joint=revolute(-throw, throw, **sk), mass_g=_foam(STAB[0] * SURF_CHORD * FOAM_T), mass_kind="estimate")
    rh = tail_z + FOAM_T + FIN_H - RUDDER_Z0
    a.add("rudder", surface(length=rh), at=(tail_x, 0, RUDDER_Z0), contact=True,
          joint=revolute(-throw, throw, **sk), mass_g=_foam(rh * SURF_CHORD * FOAM_T), mass_kind="estimate")
    m = a.add("motor", buy("outrunner 2204 2300 kV", size=(28, 28, 26), mass_g=25.0, price=12.99, supplier="Amazon", url="https://www.amazon.com/s?k=2204+2300kv+brushless+motor",
                           date="2026-12-12", pins=MOTOR_PINS), at=pd["nose"], contact=True)
    a.add("prop", buy("prop_7in", dia_in=6, pitch_in=4, blades=2, mass_g=5.0, price=2.5, supplier="Amazon", url="https://www.amazon.com/s?k=6x4+propeller",
                      date="2026-12-12"), at=Location((POD[0] + 27, 0, POD[2] / 2), (0, 90, 0)) * Rot(0, 0, 90), contact=True)  # blades level: it rests on the pod
    a.add("battery", buy("lipo_2s_1000"), at=(battery_x, 0, WALL), contact=True)
    a.add("esc", buy("brushless ESC 12 A, 2 to 3S", size=(30, 16, 6), mass_g=10.0, price=9.99, supplier="Amazon", url="https://www.amazon.com/s?k=12A+brushless+ESC+2S+3S", price_kind="estimate",
                     date="2026-12-12", pins=ESC_PINS), at=(62, 0, WALL), contact=True)
    a.add("rx", buy("4 channel PWM receiver", size=(30, 20, 8), mass_g=6.0, price=9.99, supplier="Amazon", url="https://www.amazon.com/s?k=4+channel+PWM+receiver",
                    date="2026-12-12", pins=RX_PINS), at=(62, 0, WALL + 9), contact=True)
    a.add("servo_elev", buy("sg90"), at=(20, 7.5, WALL), contact=True)
    a.add("servo_rud", buy("sg90"), at=(20, -7.5, WALL), contact=True)
    a.add("plug", buy("xt30", role="estop", regulator="pass", mass_g=1.8, price=0.99, supplier="Amazon", url="https://www.amazon.com/s?k=XT30+connector+pair", date="2026-12-12",
                      pins={"in": {"type": "power_in", "v": [0, 12.6]},
                            "out": {"type": "power_out", "v": [6.0, 8.4], "i_max": 15.0, "kind": "estimate"}}),
          at=(battery_x, 0, WALL + 16), contact=True)  # pulling the battery plug makes the plane safe
    a.wire("battery.out", "plug.in", awg=16)
    a.wire("plug.out", "esc.vbat", awg=16)
    a.wire("battery.gnd", "esc.gnd", awg=16)
    a.wire("esc.motor", "motor.phases", awg=16)
    for d, v in (("rx", "vin"), ("servo_elev", "vplus"), ("servo_rud", "vplus")):
        a.wire("esc.bec_5v", f"{d}.{v}", awg=26)
        a.wire("esc.gnd", f"{d}.gnd", awg=26)
    a.wire("rx.ch3", "esc.signal", signal="throttle")
    a.wire("rx.ch2", "servo_elev.signal", signal="elevator")
    a.wire("rx.ch4", "servo_rud.signal", signal="rudder")
    return a


# -- checks ---------------------------------------------------------------------------------------
def _mass(design):
    from anyshape.sim.statics import mass_points
    pts = mass_points(design)
    m = sum(p["mass_g"] for p in pts)
    return m, [sum(p["mass_g"] * p["com"][k] for p in pts) / m for k in range(3)]


def _wing(design):
    "Chord, span, leading edge X and area of the wing, from the root's parameters."
    p = design.node("").params
    return p["chord"], p["span"], p["wing_x"], p["chord"] * p["span"] / 1e6


@requirement
def under_250_g(design):
    "The plane flies at 250 g or less, everything on board."
    m, _ = _mass(design)
    return m <= 250.0, f"{m:.1f} g of 250"


@requirement
def balanced_at_quarter_chord(design):
    "The centre of mass sits between 20 and 30 percent of the chord behind the leading edge."
    c, _, le, _ = _wing(design)
    _, com = _mass(design)
    frac = (le - com[0]) / c
    return 0.20 <= frac <= 0.30, (f"centre of mass at {frac * 100:.1f} % chord, {com[0]:.1f} mm; the quarter "
                                  f"chord is at {le - c / 4:.1f} mm")


@requirement
def stalls_slow_enough_to_hand_launch(design):
    "Wing loading and stall speed by `calc wing_loading` and `calc stall_speed`; a hand launch reaches about 7 m/s [estimate]."
    from anyshape.sim import calc
    m, _ = _mass(design)
    _, _, _, s = _wing(design)
    wl = calc.run("wing_loading", m=m / 1000, S=s)["out"]["W_S_g_dm2"]
    v = calc.run("stall_speed", m=m / 1000, S=s, CL_max=CL_MAX, rho=RHO)["out"]["V_stall"]
    return v <= 7.0, f"wing loading {wl:.1f} g/dm2, stall {v:.2f} m/s at CL {CL_MAX} (computed)"


@requirement
def thrust_climbs(design):
    "Static thrust of the 6 in prop at 45 W shaft power is at least 0.6 of the weight, for a climb out of the hand."
    from anyshape.sim import calc
    m, _ = _mass(design)
    r = calc.run("static_thrust", P=45.0, D=152.4, FM=0.5)  # 60 W in, 75 % motor [estimate]; FM of a small prop [estimate]
    tw = r["out"]["thrust_g"] / m
    return tw >= 0.6, f"{r['out']['thrust_g']:.0f} g static thrust, {tw:.2f} of the weight"


@requirement
def surfaces_sweep_clear(design):
    "Elevator and rudder move through their whole throw without touching anything."
    from anyshape.sim.kinematics import sweep
    bad = [f for j in ("elevator", "rudder") for f in sweep(design, j, steps=12) if f.severity == "error"]
    return not bad, "; ".join(f.msg for f in bad) or "elevator and rudder clear over their throws, 12 steps each"


@requirement
def within_budget(design):
    "Everything bought, and the filament and machine time of the printed parts, within $120."
    from anyshape.bom import rollup
    t = rollup(design)["totals"]
    return t["complete"] and not t["over"], f"{t['total_usd']:.2f} USD of {t['budget_usd']:.0f}"
