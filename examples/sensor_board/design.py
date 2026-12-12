"""sensor_board: a 40 x 30 mm carrier board with a microcontroller module, an IMU and a temperature
sensor, powered from USB, in a printed case with a snap lid, under $40.

The board is FR-4, two layers, made by an online board service; a person solders three parts to
it by hand: a XIAO RP2040 module (its USB-C is the power input), a GY-521 MPU-6050 IMU breakout on
I2C, and a DS18B20 temperature sensor in TO-92 on one-wire with a 4.7 kOhm pull-up. Four M2 holes
3 mm in from the corners screw it to four bosses in the case. The lid snaps on with two
cantilever hooks into windows in the long walls.

Millimetres. The case stands on Z=0; +X runs from the USB end to the IMU end.
"""
from anyshape import Assembly, P, assembly, buy, part, requirement, slider

BOARD = (40.0, 30.0, 1.6)  # the brief: 40 x 30 mm; 1.6 mm FR-4, the board houses' default [estimate]
HOLE = (17.0, 12.0, 2.2)  # hole centres at (+-17, +-12), M2 clearance 2.2 mm (ISO 273 medium) [datasheet]
GAP = 0.6  # board edge to case wall, each side
WALL, FLOOR = 2.0, 1.6
BOSS_H = 3.0  # under the board: room for the through-hole leads
INNER_H = 14.0  # floor top to lid underside: the hooks end above the board
HOOK = dict(L=8.0, t=1.2, b=8.0, y=0.8)  # snap hook: length, thickness, width, undercut

XIAO_PINS = {
    "5v": {"type": "power_out", "v": [4.75, 5.25], "i_max": 0.5},  # from the USB-C, the board's only power
    "3v3": {"type": "power_out", "v": [3.2, 3.4], "i_max": 0.5},
    "gnd": {"type": "gnd"},
    "sda": {"type": "signal", "v": [0, 3.3], "dir": "io"},
    "scl": {"type": "signal", "v": [0, 3.3], "dir": "io"},
    "d0": {"type": "signal", "v": [0, 3.3], "dir": "io"},
}




def _box(x0, x1, y0, y1, z0, z1):
    from build123d import Box, Pos
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def _cyl(d, z0, z1, x=0.0, y=0.0):
    from build123d import Cylinder, Pos
    return Pos(x, y, (z0 + z1) / 2) * Cylinder(d / 2, z1 - z0)


def _holes():
    return [(sx * HOLE[0], sy * HOLE[1]) for sx in (-1, 1) for sy in (-1, 1)]


@part(material="FR4", process="pcb", color="#347d39")
def board(w=P(BOARD[0], 20, 100, "mm"), h=P(BOARD[1], 20, 100, "mm"), t=P(BOARD[2], 0.8, 2.4, "mm")):
    "The carrier board: outline, four M2 mounting holes, and the through holes of the parts."
    from build123d import Pos
    b = _box(-w / 2, w / 2, -h / 2, h / 2, 0, t)
    for x, y in _holes():
        b -= _cyl(HOLE[2], -1, t + 1, x, y)
    return b, {"top": Pos(0, 0, t), "bottom": Pos(0, 0, 0),
               "xiao": Pos(-8.5, 0, t), "imu": Pos(10.5, 0, t), "temp": Pos(-8, 12, t)}


@part(material="PETG", process="fdm", color="#768390")
def case(inner_h=P(INNER_H, 12, 30, "mm")):
    """Open box: four bosses the board screws to, a USB-C opening in the -X wall, a window in each
    long wall for the lid's hooks. Printed open side up: no support."""
    from build123d import Pos
    ix, iy = BOARD[0] / 2 + GAP, BOARD[1] / 2 + GAP
    ox, oy = ix + WALL, iy + WALL
    top = FLOOR + inner_h
    c = _box(-ox, ox, -oy, oy, 0, top) - _box(-ix, ix, -iy, iy, FLOOR, top + 1)
    for x, y in _holes():
        c += _cyl(5.0, FLOOR - 0.1, FLOOR + BOSS_H, x, y) - _cyl(1.7, FLOOR, FLOOR + BOSS_H + 1, x, y)  # M2 self-tapping
    usb_z = FLOOR + BOSS_H + BOARD[2] + 1.6  # the XIAO's USB-C centre above its board
    c -= _box(-ox - 1, -ix + 1, -5.5, 5.5, usb_z - 3, usb_z + 3)
    for s in (1, -1):  # hook windows, under the rim
        y0, y1 = sorted((s * (iy - 1), s * (oy + 1)))
        c -= _box(-HOOK["b"] / 2 - 0.4, HOOK["b"] / 2 + 0.4, y0, y1, top - HOOK["L"] - 0.2, top - HOOK["L"] + 2.2)
    return c, {"board": Pos(0, 0, FLOOR + BOSS_H), "lid": Pos(0, 0, top)}


@part(material="PETG", process="fdm", color="#768390")
def lid(t=P(1.6, 1.2, 3, "mm")):
    """Flat lid with an inner lip that centres it and two cantilever hooks that click into the case
    windows. Printed upside down, hooks up: no support."""
    from build123d import Pos
    ix, iy = BOARD[0] / 2 + GAP, BOARD[1] / 2 + GAP
    ox, oy = ix + WALL, iy + WALL
    c = 0.2  # lip clearance to the wall
    l = _box(-ox, ox, -oy, oy, 0, t)
    l += _box(-ix + c, ix - c, -iy + c, iy - c, -2, 0) - _box(-ix + c + 1.2, ix - c - 1.2, -iy + c + 1.2, iy - c - 1.2, -3, 0)
    for s in (1, -1):
        y0 = s * (iy - c)  # the hook's outer face, on the lip's
        arm = _box(-HOOK["b"] / 2, HOOK["b"] / 2, min(y0, y0 - s * HOOK["t"]), max(y0, y0 - s * HOOK["t"]), -HOOK["L"], 0)
        bump = _box(-HOOK["b"] / 2, HOOK["b"] / 2, min(y0, y0 + s * HOOK["y"]), max(y0, y0 + s * HOOK["y"]), -HOOK["L"], -HOOK["L"] + 1.8)
        l += arm + bump
    return l, {"seat": Pos(0, 0, 0)}


@assembly
def sensor_board():
    "The board with its three parts, in the case, under the lid."
    from build123d import Rot
    a = Assembly()
    c = a.add("case", case())
    b = a.add("board", board(), at=c["board"], port="bottom", contact=True)
    a.add("mcu", buy("xiao_rp2040"), at=b["xiao"], pins=XIAO_PINS, contact=True)  # offer: anyshape.json
    a.add("imu", buy("mpu6050"), at=b["imu"] * Rot(0, 0, 90), contact=True)
    a.add("temp", buy("ds18b20"), at=b["temp"], contact=True)  # offer: anyshape.json
    a.add("pullup", buy("resistor 4.7 kOhm", price=0.10, supplier="DigiKey", loose=True,
                        url="https://www.digikey.com/en/products/result?keywords=4.7k%20resistor", date="2026-12-12"))
    a.add("screws", buy("m2_screw_plastic", loose=True), qty=4)  # offer: anyshape.json
    a.add("lid", lid(), at=c["lid"], port="seat", joint=slider(0, 40, value=0), contact=True, fit="snap")
    # every net is copper on the board: checked as a net, no wire or connector to buy
    a.wire("mcu.3v3", "imu.vcc", join="trace")
    a.wire("mcu.3v3", "temp.vdd", join="trace")
    a.wire("mcu.gnd", "imu.gnd", join="trace")
    a.wire("mcu.gnd", "temp.gnd", join="trace")
    a.wire("mcu.sda", "imu.sda", signal="I2C data", join="trace")
    a.wire("mcu.scl", "imu.scl", signal="I2C clock", join="trace")
    a.wire("mcu.d0", "temp.dq", signal="one-wire, 4.7 kOhm to 3.3 V", join="trace")
    return a


@requirement
def board_is_40_by_30(design):
    "The board is the size the brief asks for."
    s = design.node("board").props["size"]
    return abs(s[0] - 40) < 0.01 and abs(s[1] - 30) < 0.01, f"board {s[0]:.1f} x {s[1]:.1f} mm"


@requirement
def case_clears_the_board(design):
    "The board clears the case walls and the lid clears the tallest part, by 0.5 mm or more."
    from anyshape.core.measure import distance
    b, c = design.node("board").props["bbox"], design.node("case").props["bbox"]
    side = min(b[0] - (c[0] + WALL), (c[3] - WALL) - b[3], b[1] - (c[1] + WALL), (c[4] - WALL) - b[4])
    lid = design.world_shape("lid")
    over = {p: distance(lid, design.world_shape(p)) for p in ("board", "mcu", "imu", "temp")}
    worst = min(over, key=over.get)
    ok = side >= 0.5 and over[worst] >= 0.5
    return ok, f"board to wall {side:.2f} mm; lid to {worst} {over[worst]:.2f} mm"


@requirement
def snap_hooks_hold_and_survive(design):
    "The lid's hooks bend within PETG's allowed strain, by the cantilever snap-fit formula."
    from anyshape.sim.calc import run
    r = run("snap_fit_strain", y=HOOK["y"], h=HOOK["t"], L=HOOK["L"], b=HOOK["b"], E=1500, eps_allow=0.04)
    return bool(r["ok"]), f"strain {r['strain']:.3f} of 0.04, force {r['force']:.1f} N per hook"


@requirement
def within_budget(design):
    "Everything bought, the board, and the printing, within $40."
    from anyshape.bom import rollup
    r = rollup(design)
    t = r["totals"]
    unpriced = [l["key"] for l in r["lines"] if l["status"] == "unknown"]
    return t["complete"] and not t["over"], (f"{t['total_usd']:.2f} USD of {t['budget_usd']:.0f}"
                                             + (f"; unpriced: {', '.join(unpriced)}" if unpriced else ""))
