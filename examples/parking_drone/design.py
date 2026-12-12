"""parking_drone: a quadcopter under 250 g with a camera that looks down at parking lots.

The user's prompt: "a drone which weighs 250 grams and has a camera on it because the purpose of it
is to look at parking lots to see which are available." Budget 350 USD.

A 4 in quad on 4S: a printed PETG frame (arms 12 x 6 mm), printed TPU motor pads and a TPU camera
cradle tilted down at the lot, four 1404 2750 KV motors on 4 in two-blade props, a 20 A 4-in-1
flight controller, a 4S 850 mAh pack under the frame, an analog camera and video transmitter, a
GPS for position hold and return, and an ELRS receiver. On the ground: a radio and a 5.8 GHz video
receiver that shows the picture on an Android phone.

Every bought number below is read from a listing on 2026-12-12 (supplier pages named in the offers,
`anyshape source list`) unless it says estimate.

Why 850 mAh: the listed 1100 mAh pack weighs 113 g against 73 g, so hover_endurance gives 17.9 min
against 18.0 (anyshape set battery_mah=1100); the extra 40 g buys nothing.

`anyshape config load guarded` mounts a printed guard around each prop (lib.features.prop_guard); the
check's what_the_guards_cost says what they cost in mass, hover time, money and picture. It sets reach=88:
the front hoops then clear the camera cradle by about 2 mm; at 85 by under 0.5 mm, and at 84 they touch.

settings.elec.peak_s = 10: full throttle lasts seconds (a climb to survey height), so the 16 AWG pack
leads are judged on 24 A for 10 s, not continuously; a sustained 24 A would need 14 AWG.
"""
import math

from anyshape import Assembly, P, assembly, buy, part, ref, requirement
from anyshape.model import Finding

# -- the world ---------------------------------------------------------------------------------
G = 9.80665
PROP_IN = 4.0  # Gemfan Hurricane 4024, 2 blade, 1.5 mm shaft: 1.58 g per prop (listing, 3.16 g a pair)
PROP_MM = PROP_IN * 25.4
MAX_A = 5.9  # A per motor at full throttle, 1404 2750 KV on 4S with a Gemfan 4024 (a retailer's
#              bench table for the Happymodel EX1404 2750 KV, same stator and KV: estimate for ours)
BENCH_THRUST_G = 255.0  # that bench table's top row, for the cross-check in thrust_to_weight
FM = 0.6  # figure of merit, 4 in prop at hover (estimate); with EFF_DRIVE it gives 0.39 overall,
EFF_DRIVE = 0.65  # which matches the bench's low-throttle rows (88.7 g at 1 A, 139 g at 2 A, 14.8 V)
AVIONICS_W = 2.0 + 0.6 + 0.25 + 0.25 + 0.5  # VTX at 350 mW (5 V x 0.4 A, listing), camera, GPS,
#                                              receiver (estimates), flight controller (estimate)
HARDWARE_G = 12.0  # screws, battery strap, wires, XT30 pigtail, antenna ties (estimate)
MASS_LIMIT_G = 250.0  # the user's number; also the line above which many countries require registration

LISTED = {"mass_kind": "datasheet", "mass_src": "the offer's listing, read 2026-12-12"}  # masses read from listings

PACKS = {850: (60, 73.0), 1100: (75, 113.0)}  # 4S packs with a listing: mAh -> (C rating, grams); GNB 850, Pyrodrone Graphene 1100

PAD_R = 11.0  # motor pad radius: the 12 x 12 mm M2 pattern reaches 9.6 mm, plus two nozzle widths

MOTOR_PINS = {"phases": {"type": "power_in", "v": [0, 17.4], "i_typ": 0.45, "i_max": MAX_A, "kind": "estimate"}}
FC_PINS = {  # BetaFPV Toothpick F405 2-4S AIO 20A V4: 20 A per ESC channel, 2 to 4S (listing)
    "vbat": {"type": "power_in", "v": [6.0, 17.4], "i_typ": 0.1, "i_max": 0.3, "kind": "estimate"},  # its own draw
    "gnd": {"type": "gnd"},
    "5v": {"type": "power_out", "v": [4.9, 5.2], "i_max": 2.0, "kind": "estimate"},
    **{f"m{i}": {"type": "power_out", "v": [0, 17.4], "i_max": 20.0} for i in range(1, 5)},
    "cam_in": {"type": "signal"}, "vtx_out": {"type": "signal"},
    "uart1": {"type": "signal", "v": [0, 3.3]}, "uart2": {"type": "signal", "v": [0, 3.3]},
}
FIVE_V = {"type": "power_in", "v": [4.5, 5.5]}
CAM_PINS = {"vin": {**FIVE_V, "v": [3.7, 18.0], "i_typ": 0.12, "kind": "estimate"}, "gnd": {"type": "gnd"}, "video": {"type": "signal"}}
VTX_PINS = {"vin": {**FIVE_V, "i_typ": 0.4, "i_max": 0.4}, "gnd": {"type": "gnd"}, "video": {"type": "signal"}}
GPS_PINS = {"vcc": {**FIVE_V, "i_typ": 0.05, "kind": "estimate"}, "gnd": {"type": "gnd"}, "uart": {"type": "signal", "v": [0, 3.3]}}
RX_PINS = {"5v": {**FIVE_V, "i_typ": 0.05, "kind": "estimate"}, "gnd": {"type": "gnd"}, "crsf": {"type": "signal", "v": [0, 3.3]}}


# -- made parts --------------------------------------------------------------------------------
@part(material="PETG", process="fdm", color="#768390")
def frame(reach=P(85.0, 70, 110, "mm", "centre to motor axis"), arm_w=P(12.0, 8, 20, "mm"),
          arm_t=P(6.0, 3, 10, "mm"), plate_t=P(3.0, 2, 6, "mm")):
    "X frame printed solid: a centre plate with a 25.5 mm stack pattern and four arms with 12 x 12 M2 motor pads."
    from build123d import Align, Box, Cylinder, Pos, Rot
    on = (Align.CENTER, Align.CENTER, Align.MIN)
    body = Box(64, 34, plate_t, align=on)
    for k in range(4):
        a = 45 + 90 * k
        body += Rot(0, 0, a) * Pos((reach + 14) / 2, 0, 0) * Box(reach - 14, arm_w, arm_t, align=on)
        body += Rot(0, 0, a) * Pos(reach, 0, 0) * Cylinder(PAD_R, arm_t, align=on)
    for k in range(4):  # motor screws and the shaft's circlip
        a = math.radians(45 + 90 * k)
        cx, cy = reach * math.cos(a), reach * math.sin(a)
        body -= Pos(cx, cy, 0) * Cylinder(2.6, arm_t, align=on)
        for sx in (-6, 6):
            for sy in (-6, 6):
                body -= Pos(cx + sx, cy + sy, 0) * Cylinder(1.1, arm_t, align=on)
    for sx in (-12.75, 12.75):  # 25.5 mm flight controller pattern, M2
        for sy in (-12.75, 12.75):
            body -= Pos(sx, sy, 0) * Cylinder(1.1, plate_t, align=on)
    for sx in (-20.0, 20.0):  # battery strap slots
        body -= Pos(sx, 0, 0) * Box(3, 22, plate_t, align=on)
    ports = {f"m{k + 1}": Pos(reach * math.cos(math.radians(45 + 90 * k)), reach * math.sin(math.radians(45 + 90 * k)), arm_t)
             for k in range(4)}
    deck = arm_t + 0.5  # parts on the deck sit on 3 mm foam tape, clear of the arm roots
    ports.update(stack=Pos(0, 0, plate_t + 4.0), front=Pos(26, 0, deck), vtx=Pos(-23, 7.8, deck),
                 gps=Pos(-23, -9.5, deck), bottom=Pos(0, 0, 0))
    return body, ports


@part(material="TPU95A", process="fdm", color="#57606a")
def motor_pad(d=P(22.0, 20, 26, "mm", "the 12 x 12 screws reach r = 9.6 mm"), t=P(1.5, 0.8, 3, "mm")):
    "Soft TPU pad under a motor: damps vibration on the way to the flight controller's gyro."
    from build123d import Align, Cylinder, Pos
    on = (Align.CENTER, Align.CENTER, Align.MIN)
    body = Cylinder(d / 2, t, align=on) - Cylinder(2.6, t, align=on)
    for sx in (-6, 6):
        for sy in (-6, 6):
            body -= Pos(sx, sy, 0) * Cylinder(1.1, t, align=on)
    return body, {"bottom": Pos(0, 0, 0), "top": Pos(0, 0, t)}


MOTOR_H = 13.7  # the library's 1404 envelope, base to prop seat (estimate); the prop's hub is 5.1 mm tall
GUARD_T = 1.6  # the guard's hub, between the arm and the motor pad


@part(material="PETG", process="fdm", color="#adbac7")
def prop_guard(gap=P(3.0, 2, 8, "mm", "blade tip to the hoop"), wall=P(1.0, 0.8, 2, "mm", "a curved 0.8 mm wall reads 0.7 in the print check"),
               top=P(GUARD_T + 1.5 + MOTOR_H + 5.1 + 1.0, 15, 40, "mm", "the hoop's top, 1 mm above the disc")):
    "Printed guard around a 4 in prop: hub on the arm under the motor pad, four ribs, a windowed hoop."
    from anyshape.lib.features import prop_guard as guard
    return guard(PROP_MM, top, mount=12.0, screw="M2", gap=gap, wall=wall, t=GUARD_T, hub_d=2 * PAD_R + 2)


@part(material="TPU95A", process="fdm", color="#57606a")
def camera_cradle(tilt=P(45.0, 0, 80, "deg", "camera pitched down below the horizon"),
                  pivot_h=P(20.0, 12, 30, "mm")):
    "TPU cradle for a 14 mm nano camera: a foot and two cheeks, the camera on M2 side screws at pivot_h."
    from build123d import Align, Box, Cylinder, Pos, Rot
    on = (Align.CENTER, Align.CENTER, Align.MIN)
    body = Box(20, 20, 2, align=on)
    for sy in (-8.2, 8.2):
        body += Pos(0, sy, 0) * Box(14, 2, pivot_h + 6, align=on)
    body -= Pos(0, 0, pivot_h) * Rot(90, 0, 0) * Cylinder(1.1, 24)
    return body, {"bottom": Pos(0, 0, 0), "cam": Pos(-4, 0, pivot_h) * Rot(0, 90 + tilt, 0)}


# -- assemblies --------------------------------------------------------------------------------
@assembly(tags=("aircraft",))
def quad(reach=P(85.0, 79, 90, "mm", "79 keeps 10 mm between the props, 90 keeps the arms under 2 mm of bending"), cam_tilt=P(45.0, 0, 80, "deg"), battery_mah=P(850.0, 450, 1300, "mAh"),
         guards=P(False, doc="a printed guard around each prop")):
    "The aircraft."
    from build123d import Pos
    a = Assembly()
    f = a.add("frame", frame(reach=reach))
    for i in range(1, 5):
        seat = a.add(f"guard{i}", prop_guard(), at=f[f"m{i}"])["top"] if guards else f[f"m{i}"]
        pad = a.add(f"pad{i}", motor_pad(), at=seat)
        mot = a.add(f"motor{i}", buy("outrunner_1404", mass_g=8.7, pins=MOTOR_PINS, **LISTED), at=pad["top"], port="base")
        a.add(f"prop{i}", buy("propeller", dia_in=PROP_IN, pitch_in=2.4, blades=2, mass_g=1.58, **LISTED), at=mot["prop"])
    a.add("fc", buy("fc_20x20", mass_g=5.76, pins=FC_PINS, **LISTED), at=f["stack"])
    # The rear guards' hoops cross the deck where the video transmitter and the GPS sit side by side, so with
    # guards the transmitter goes on top of the flight controller's stack (it takes 16, 20 and 25.5 mm
    # patterns: listing), the receiver above it, and the GPS alone in the middle of the rear deck.
    vtx_z = 22.0  # 0.5 mm over the library's 20 x 20 stack on its 4 mm standoffs (estimate)
    a.add("rx", buy("radiomaster_rp1_v2", size=(13, 11, 3), mass_g=2.2, pins=RX_PINS, form="board", **LISTED),
          at=(0, 0, vtx_z + 6.5 if guards else 25.0))
    cradle = a.add("cam_cradle", camera_cradle(tilt=cam_tilt), at=f["front"])
    a.add("camera", buy("caddx_ant", size=(14, 14, 16), mass_g=2.0, pins=CAM_PINS, form="camera", **LISTED), at=cradle["cam"])
    a.add("vtx", buy("hglrc_zeus_nano_350mw", size=(18.6, 13.6, 6), mass_g=2.4, pins=VTX_PINS, form="board", **LISTED),
          at=(0, 0, vtx_z) if guards else f["vtx"])
    a.add("gps", buy("hglrc_m100_mini", size=(18.5, 18.5, 7.1), mass_g=2.6, pins=GPS_PINS, form="gps", **LISTED),
          at=f["gps"] * Pos(0, 9.5, 0) if guards else f["gps"])
    pack_h = 32.0  # the library's 4S pack: four 8 mm cells stacked
    listed = PACKS.get(int(battery_mah))
    c, g = listed or (60, 73.0 * battery_mah / 850)  # unlisted sizes: the 850 pack's grams per mAh (estimate)
    a.add("battery", buy("lipo", cells=4, capacity_mah=battery_mah, c_rating=c, mass_g=g, **(LISTED if listed else {})),
          at=(0, 0, -pack_h - 0.5))
    a.add("plug", buy("xt30", role="estop", regulator="pass", mass_g=1.8,
                      pins={"in": {"type": "power_in", "v": [0, 17.4]},
                            "out": {"type": "power_out", "v": [12.0, 16.8], "i_max": 30.0, "kind": "estimate"}}),
          at=(-43, 0, -16))  # clear of the 1300 mAh pack's end; pulling the battery plug is how a person makes the quad safe
    # what the model does not draw, in the take-off mass that check's rules.mass and mass_with_battery both read
    # the pigtail's connector and wire are priced on their own lines (xt30, wire_16awg)
    a.add("hardware", buy("screws, battery strap, wires, XT30 pigtail, antenna ties", mass_g=HARDWARE_G, loose=True,
                          price=7.48, supplier="McMaster-Carr", pn="92855A838 (M2 x 6 screws, 10) + 4561N21 (10 in straps, 3)",
                          url="https://www.mcmaster.com/products/low-profile-head-socket-cap-screws/", date="2026-12-12"),
          price_kind="estimate", note="its public pages show no price; priced as like parts read at RaceDayQuads the same "
                                      "day: ten M2 bolts 2.49, two 250 mm straps 4.99")
    a.wire("battery.out", "plug.in", awg=16)
    a.wire("plug.out", "fc.vbat", awg=16)
    a.wire("battery.gnd", "fc.gnd", awg=16)
    for i in range(1, 5):
        a.wire(f"fc.m{i}", f"motor{i}.phases", awg=22)
    for dev, vin in (("camera", "vin"), ("vtx", "vin"), ("gps", "vcc"), ("rx", "5v")):
        a.wire("fc.5v", f"{dev}.{vin}", awg=28)
        a.wire("fc.gnd", f"{dev}.gnd", awg=28)
    a.wire("camera.video", "fc.cam_in", signal="video", awg=30)
    a.wire("fc.vtx_out", "vtx.video", signal="video", awg=30)
    a.wire("rx.crsf", "fc.uart1", signal="CRSF", awg=30)
    a.wire("gps.uart", "fc.uart2", signal="GPS", awg=30)
    return a


@assembly
def ground():
    "What stays with the person: the radio, and a video receiver that plugs into an Android phone."
    a = Assembly()
    # ELRS 2.4 GHz at up to 100 mW, built-in 1000 mAh cell, 172.5 x 118.5 x 72.5 mm, about 210 g (listing)
    a.add("radio", buy("betafpv_literadio_4_neo", size=(172.5, 118.5, 72.5), mass_g=210.0, **LISTED))
    # an equivalent of the ROTG02, which the better shops read list as out of stock; size and mass are the ROTG02's
    a.add("video_rx", buy("eachine_rotg02", size=(62, 35, 14), mass_g=30.0, price=29.99, supplier="Walmart",
                          pn="FPV Mini 5.8G 150CH UVC receiver, item 10888670447", date="2026-12-12",
                          url="https://www.walmart.com/ip/FPV-Mini-5-8G-150CH-UVC-Receiver-Video-For-Android-Phone-PC-Monitor-"
                              "White/10888670447"), at=(0, 90, 0),
          price_kind="estimate", note="5.8 GHz, 150 channels, video over USB to an Android phone; brand Tzilke on a marketplace, "
                                      "seller not shown; price and in stock from a search result, the page refuses to be read")
    a.add("phone", ref("phone"), at=(0, 200, 0))
    return a


@assembly
def parking_drone(reach=P(85.0, 79, 90, "mm", "frame size: centre to motor axis"),
                  cam_tilt=P(45.0, 0, 80, "deg", "camera below the horizon"),
                  battery_mah=P(850.0, 450, 1300, "mAh"), guards=P(False, doc="a printed guard around each prop")):
    "Quadcopter and its ground station."
    a = Assembly()
    a.add("quad", quad(reach=reach, cam_tilt=cam_tilt, battery_mah=battery_mah, guards=guards), at=(0, 0, 32.5))  # landed on its pack
    a.add("ground", ground(), at=(400, 0, 0))
    return a


# -- requirements ------------------------------------------------------------------------------
def _quad_mass(design):
    """The quad's take-off mass and its kind: the one roll-up check's rules.mass reports, loose hardware in."""
    from anyshape.check.rules import take_off
    grams, kind, _ = take_off(design.node("quad"))
    return grams, kind


def _result(name, ok, msg, value, limit, unit, kind):
    return Finding("info" if ok else "error", "requirement.ok" if ok else "requirement.fail", "quad",
                   f"{name}: {msg}", value=round(value, 3), limit=limit, unit=unit, kind=kind,
                   hint="" if ok else f"change the quad until {name} holds")


@requirement
def mass_with_battery(design):
    "Take-off mass, battery included, at most 250 g."
    m, kind = _quad_mass(design)
    return _result("mass_with_battery", m <= MASS_LIMIT_G,
                   f"{m:.1f} g with battery and {HARDWARE_G:g} g of hardware (estimate), the take-off mass rules.mass "
                   "reports", m, MASS_LIMIT_G, "g", kind)


@requirement
def thrust_to_weight(design):
    "Full-throttle thrust at least twice the weight (calc static_thrust, then thrust_to_weight)."
    from anyshape.sim import calc
    m, _ = _quad_mass(design)
    v = 14.8
    shaft = MAX_A * v * EFF_DRIVE
    t = calc.run("static_thrust", P=shaft, D=PROP_MM, FM=0.5)["out"]["thrust"]
    r = calc.run("thrust_to_weight", thrust=t, n=4, m=m / 1000)["out"]
    return _result("thrust_to_weight", r["ratio"] >= 2,
                   f"{t / G * 1000:.0f} g per motor from {shaft:.0f} W of shaft power (bench says {BENCH_THRUST_G:.0f} g); "
                   f"hover needs {100 * r['hover_thrust_fraction']:.0f} % of full thrust, about "
                   f"{100 * r['hover_throttle_est']:.0f} % throttle (estimate)",
                   r["ratio"], 2.0, "", "estimate")


def _hover_minutes(m, mah, eff):
    """(minutes, watts) hovering at m grams on 80 % of the pack (calc hover_power, then battery_endurance).
    Hover draws about 0.4 A a motor, under the bench's lowest row (1 A), where a small motor's no-load
    current costs more: the requirement judges on the drive derated by 0.65 x 0.75 (estimate)."""
    from anyshape.sim import calc
    rotor = calc.run("hover_power", T=m / 1000 * G / 4, D=PROP_MM, FM=FM, eff_drive=eff)["out"]
    p = 4 * rotor["P_elec"] + AVIONICS_W
    return calc.run("battery_endurance", Ah=mah / 1000, V=14.8, P=p, usable=0.8, eff=1.0)["out"]["minutes"], p


def _guards(design):
    """The mass points of the prop guards mounted on the quad (none when `guards` is off)."""
    from anyshape.sim import statics
    return [i for i in statics.mass_points(design, "quad") if i["node"].path.startswith("quad/guard")]


def _picture_cells(design, local_pts: dict) -> set:
    """Cells of a 64 x 48 grid over the picture that points hit, `local_pts` mapping a node path to
    (N, 3) points in its own frame. Lens at the front of the camera's 16 mm body on its +Z axis, image
    across the camera's Y, equidistant projection at the picture's scale (PIXELS over SENSOR_MM at LENS_MM).
    ponytail: the 1.8 mm lens is taken as an equidistant fisheye (estimate); a real view would need its
    distortion table."""
    import numpy as np
    from anyshape.sim import kinematics as K
    cam = K.mat(design.node("quad/camera").world)
    axis, side, up = cam[:3, 2], cam[:3, 1], cam[:3, 0]
    lens = cam[:3, 3] + 16.0 * axis
    px_per_rad = LENS_MM / (SENSOR_MM[0] / PIXELS[0])
    out: set = set()
    for path, pts in local_pts.items():
        w = K.mat(design.node(path).world)
        v = (w[:3, :3] @ pts.T).T + w[:3, 3] - lens
        a, s, u = v @ axis, v @ side, v @ up
        r = px_per_rad * np.arctan2(np.hypot(s, u), a)  # pixels from the centre
        phi = np.arctan2(u, s)
        x, y = r * np.cos(phi) + PIXELS[0] / 2, r * np.sin(phi) + PIXELS[1] / 2
        inside = (x >= 0) & (x < PIXELS[0]) & (y >= 0) & (y < PIXELS[1])
        out |= set(zip((x[inside] // 10).astype(int).tolist(), (y[inside] // 10).astype(int).tolist()))
    return out


def _view_lost(design) -> float:
    """Share of the picture the guards' hoops hide that the bare props did not already cross (estimate)."""
    import numpy as np
    a = np.radians(np.arange(0, 360, 0.5))
    hoops, discs = {}, {}
    for i in range(1, 5):
        g = design.node(f"quad/guard{i}").params
        r = PROP_MM / 2 + g["gap"] + g["wall"]
        z = np.arange(0.0, g["top"], 0.5)
        hoops[f"quad/guard{i}"] = np.array([(r * np.cos(t), r * np.sin(t), h) for t in a[::2] for h in z])
        rr = np.arange(5.0, PROP_MM / 2, 1.0)
        discs[f"quad/prop{i}"] = np.array([(q * np.cos(t), q * np.sin(t), 2.5) for t in a for q in rr])
    hid = _picture_cells(design, hoops) - _picture_cells(design, discs)
    return len(hid) / (PIXELS[0] // 10 * PIXELS[1] // 10)


@requirement
def what_the_guards_cost(design):
    "What the prop guards cost in mass, hover time and money (`anyshape config load guarded` mounts them)."
    guards = _guards(design)
    if not guards:
        return Finding("info", "requirement.ok", "quad", "what_the_guards_cost: no guards on this variant; the four "
                       "props are bare (`anyshape config load guarded` mounts four)", kind="computed")
    from anyshape.bom import rollup
    m, _ = _quad_mass(design)
    g = sum(i["mass_g"] for i in guards)
    mah = design.node("quad").params["battery_mah"]
    now, _ = _hover_minutes(m, mah, EFF_DRIVE * 0.75)
    bare, _ = _hover_minutes(m - g, mah, EFF_DRIVE * 0.75)
    usd = sum(float(ln.get("ext_usd") or 0) for ln in rollup(design)["lines"]
              if any(str(p).startswith("quad/guard") for p in ln.get("paths") or []))
    return Finding("info", "requirement.ok", "quad",
                   f"what_the_guards_cost: {len(guards)} printed PETG guards add {g:.1f} g ({g / len(guards):.1f} g each, "
                   f"computed from the model), {m:.1f} g in all; hover falls from {bare:.1f} to {now:.1f} min "
                   f"({now - bare:+.1f}, estimate, derated drive); they add {usd:.2f} USD of print to the bill "
                   f"(estimate); the front hoops hide up to {100 * _view_lost(design):.0f} % of the picture, at its sides "
                   "(estimate: a fisheye lens, the windows taken as solid; the centre stays clear). Not counted: the downwash "
                   "the ribs block, about 1 % of thrust (estimate), and M2 motor screws 2 mm longer",
                   value=round(g, 1), unit="g", kind="estimate")


@requirement
def hover_endurance(design):
    "Hover for at least 10 minutes on one pack (calc hover_power, then battery_endurance)."
    m, _ = _quad_mass(design)
    mah = design.node("quad").params["battery_mah"]
    nominal, p = _hover_minutes(m, mah, EFF_DRIVE)
    low, p_low = _hover_minutes(m, mah, EFF_DRIVE * 0.75)
    return _result("hover_endurance", low >= 10,
                   f"{low:.1f} min at {p_low:.1f} W with the drive derated below the bench's range, {nominal:.1f} min at "
                   f"{p:.1f} W on the bench's efficiency; 80 % of {mah:.0f} mAh", low, 10.0, "min", "estimate")


@requirement
def props_clear(design):
    "Neighbouring propeller discs stay at least 10 mm apart."
    reach = design.node("quad/frame").params["reach"]
    gap = reach * math.sqrt(2) - PROP_MM
    return _result("props_clear", gap >= 10, f"{gap:.1f} mm between neighbouring 4 in discs", gap, 10.0, "mm", "computed")


@requirement
def arm_stiff_enough(design):
    "An arm bends at most 2 mm at full thrust (calc beam_cantilever_point, printed PETG modulus)."
    from anyshape.lib import materials
    from anyshape.sim import calc
    p = design.node("quad/frame").params
    E = materials.get("PETG")["modulus_mpa"]
    sec = calc.run("section_rect", b=p["arm_w"], h=p["arm_t"])["out"]
    t = calc.run("static_thrust", P=MAX_A * 14.8 * EFF_DRIVE, D=PROP_MM, FM=0.5)["out"]["thrust"]
    b = calc.run("beam_cantilever_point", F=t, L=p["reach"], E=E, I=sec["I"], c=sec["c"])["out"]
    return _result("arm_stiff_enough", b["deflection"] <= 2.0,
                   f"{b['deflection']:.2f} mm and {b['stress']:.1f} MPa at {t:.2f} N on a {p['reach']:.0f} mm arm",
                   b["deflection"], 2.0, "mm", "computed")


@requirement
def stands_when_landed(design):
    "Landed on its pack, the quad alone does not tip over (statics.tipping on quad)."
    from anyshape.sim import statics
    r = statics.tipping(design, path="quad")
    return _result("stands_when_landed", r["stable"], f"tips at {r['critical_slope_deg']:.0f} deg of ground slope",
                   r["margin_mm"], 0.0, "mm", r["mass_kind"])


@requirement
def flying_rules(design):
    """What `check rules` does not say: the video transmitter's licence. Mass class, registration,
    Remote ID and flight over people are the rules check's (quad is tagged aircraft)."""
    m, _ = _quad_mass(design)
    return Finding(
        "warn", "requirement.unverified", "quad",
        "flying_rules: not verified. The 350 mW analog video transmitter is commonly said to need an amateur "
        "radio licence in the US (estimate, not read from the FCC rules); `check rules` gives the mass class, "
        "registration, Remote ID and flight over people",
        value=round(m, 1), limit=MASS_LIMIT_G, unit="g", kind="estimate",
        hint="read the rules where it will fly before the first flight; docs/research/rules_drones.md")


@requirement
def what_the_budget_assumes(design):
    "The budget assumes tools the person already has; each is named so it can be bought if not."
    return Finding(
        "warn", "requirement.unverified", "",
        "what_the_budget_assumes: not in the bill: a 4S LiPo balance charger, a USB-C charger for the radio, an "
        "Android phone with USB OTG and UVC video (the receiver does not work with iPhones), a soldering iron, "
        "and a 3D printer with PETG and TPU 95A. Shipping and tax are not included either.",
        kind="estimate", hint="if any is missing, price it with `anyshape source add` and recheck the budget")


KV = 2750.0  # rpm per volt (listing)
LOADED = 0.75  # full-throttle rpm under a 4 in prop as a share of KV x V (estimate)


@requirement
def arm_resonance_clear_of_hover(design):
    "The arm's first bending frequency is at least 20 % away from the rotor and blade-pass frequencies at hover."
    from anyshape.lib import materials
    from anyshape.sim import calc
    p = design.node("quad/frame").params
    pet = materials.get("PETG")
    sec = calc.run("section_rect", b=p["arm_w"], h=p["arm_t"])["out"]
    guards = _guards(design)  # a guard's hub sits under the motor: its mass is at the tip too
    tip = 8.7 + 1.58 + 0.7 + 0.6 + (guards[0]["mass_g"] if guards else 0.0)  # motor, prop, pad, four M2 screws
    #                                                         (g; the screws an estimate), guard (computed)
    free = p["reach"] - 14  # the arm leaves the plate's corner 14 mm out
    f1 = calc.run("cantilever_frequency", L=free, E=pet["modulus_mpa"], I=sec["I"], A=sec["A"],
                  rho=pet["density_g_cm3"], m_tip=tip)["out"]["f1"]
    m, _ = _quad_mass(design)
    t_max = calc.run("static_thrust", P=MAX_A * 14.8 * EFF_DRIVE, D=PROP_MM, FM=0.5)["out"]["thrust"]
    f_rot = KV * 14.8 * LOADED / 60 * math.sqrt(m / 1000 * G / 4 / t_max)  # thrust goes as rpm squared
    near = min(abs(f1 - f) / f for f in (f_rot, 2 * f_rot))
    return _result("arm_resonance_clear_of_hover", near >= 0.2,
                   f"arm f1 {f1:.0f} Hz; rotor {f_rot:.0f} Hz and blade pass {2 * f_rot:.0f} Hz at hover (estimate); "
                   "the motors pass through f1 while spinning up, which the flight controller's filters must handle",
                   near, 0.2, "", "estimate")


SENSOR_MM = (4.8, 3.6)  # 1/3 in format active area (the camera's listing gives 1/3 in CMOS; format size by convention)
LENS_MM = 1.8  # the camera's lens (listing)
PIXELS = (640, 480)  # what the phone shows from the analog picture through the USB receiver (estimate)
SURVEY_M = 40.0  # survey height: a design choice, a third of the 120 m ceiling common to US and EU rules
STALL_M = (2.6, 5.5)  # a parking stall, width and length (estimate: 8.5 ft by 18 ft is a common US size)
MIN_PX = 8  # pixels across a stall for a person to tell a car from an empty stall (estimate, not tested)


@requirement
def can_tell_a_stall_is_taken(design):
    "From the survey height, a stall in the middle of the picture spans enough pixels to see whether a car is in it."
    tilt = math.radians(design.node("quad/cam_cradle").params["tilt"])  # down from the horizon
    if tilt < math.radians(5):
        return False, "the camera looks at the horizon, not down at the lot"
    slant = SURVEY_M / math.sin(tilt)
    px_per_rad = LENS_MM / (SENSOR_MM[0] / PIXELS[0])  # at the centre of the picture, any lens projection
    across = STALL_M[0] / slant * px_per_rad
    along = STALL_M[1] * math.sin(tilt) / slant * px_per_rad
    return _result("can_tell_a_stall_is_taken", min(across, along) >= MIN_PX,
                   f"a stall is {across:.0f} by {along:.0f} px at the picture's centre, seen from {slant:.0f} m "
                   f"({SURVEY_M:.0f} m up, camera {math.degrees(tilt):.0f} deg down); farther stalls get fewer",
                   min(across, along), MIN_PX, "px", "estimate")
