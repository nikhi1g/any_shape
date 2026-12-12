"""A real design file, built by the evaluator, driven through `anyshape wire`. Loads the kernel."""
from __future__ import annotations

import json
import re

DESIGN = '''
from anyshape import Assembly, assembly, buy

BAT = {"out": {"type": "power_out", "v": [10.5, 12.6], "i_max": 20.0, "pos": [50, 0, 15]},
       "gnd": {"type": "gnd", "pos": [50, 5, 15]}}
MCU = {"vin": {"type": "power_in", "v": [4.75, 5.25], "i_typ": 0.08, "i_max": 0.3}, "gnd": {"type": "gnd"},
       "pwm": {"type": "signal", "v": [0, 3.3], "num": "D9"}}
BUCK = {"vin": {"type": "power_in", "v": [6, 24], "i_typ": 0.005}, "gnd": {"type": "gnd"},
        "out": {"type": "power_out", "v": [4.9, 5.1], "i_max": 3.0}}
DRV = {"vm": {"type": "power_in", "v": [6, 16], "i_typ": 2.0, "i_max": 8.0}, "gnd": {"type": "gnd"},
       "in": {"type": "signal", "v": [0, 5.0]}}


@assembly
def rover(volts=12.6):
    a = Assembly()
    bat = dict(BAT, out=dict(BAT["out"], v=[10.5, volts]))
    a.add("battery", buy("3s_lipo", size=(105, 35, 25), mass_g=180, pins=bat, capacity_mah=2200, v_nom=11.1))
    a.add("buck", buy("buck_5v", size=(22, 17, 4), mass_g=4, pins=BUCK, efficiency=0.9), at=(0, 60, 0))
    a.add("mcu", buy("mcu_board", size=(53, 18, 8), mass_g=7, pins=MCU), at=(0, 120, 0))
    a.add("driver", buy("motor_driver", size=(43, 43, 27), mass_g=30, pins=DRV), at=(80, 60, 0))
    a.wire("battery.out", "buck.vin")
    a.wire("battery.out", "driver.vm")
    a.wire("buck.out", "mcu.vin")
    a.wire("battery.gnd", "buck.gnd")
    a.wire("battery.gnd", "driver.gnd")
    a.wire("buck.gnd", "mcu.gnd")
    a.wire("mcu.pwm", "driver.in", signal="PWM_L")
    return a
'''


def test_rover_through_every_wire_verb(make_project, run, parse):
    proj = make_project({"design.py": DESIGN}, name="rover", root="design:rover")
    code, out, err = run(proj, "wire", "list")
    assert code == 0, err
    assert {r["name"] for r in parse(out)} == {"GND", "battery.out", "buck.out", "PWM_L"}
    code, out, _ = run(proj, "wire", "check")
    assert code == 0 and not any("elec.budget" in l for l in out) and "hidden=" in out[-1]  # infos as check hides them
    code, out, _ = run(proj, "wire", "check", "--all")
    assert code == 0 and any("elec.level" in l for l in out)
    line = [l for l in out if "elec.budget" in l and "path=battery" in l][0]
    value = float(re.search(r" value=([0-9.]+)", line).group(1))
    assert abs(value - (2.005 + 0.08 * 5.0 / (11.1 * 0.9))) < 1e-3
    for verb in ("diagram", "pins", "kicad", "harness"):
        assert run(proj, "wire", verb)[0] == 0
    pins = json.loads((proj.out / "pins.json").read_text())
    assert pins["nodes"]["mcu"]["pins"]["pwm"]["num"] == "D9"
    code, out, _ = run(proj, "wire", "board", "mcu", "driver")
    b = json.loads((proj.out / "board.json").read_text())
    (dx, dy), (mx, my) = b["place"]["driver"], b["place"]["mcu"]
    assert my >= dy + 43 or mx >= dx + 43  # the stand-in sizes are used, so nothing overlaps


def test_overvoltage_set_from_the_project_file_is_an_error(make_project, run):
    proj = make_project({"design.py": DESIGN}, name="rover", root="design:rover", set={".volts": 25.2})
    code, out, _ = run(proj, "wire", "check")
    assert code == 1 and any(l.startswith("error code=elec.voltage path=driver") for l in out)


QUAD = '''
from anyshape import Assembly, assembly, buy

ESC = {"vbat": {"type": "power_in", "v": [7, 26], "i_typ": 5.0, "i_max": 25.0}, "gnd": {"type": "gnd"}}


@assembly
def quad():
    a = Assembly()
    a.add("pack", buy("lipo_3s_2200"))
    for i in range(4):
        a.add(f"esc{i}", buy("esc_30a", size=(30, 15, 5), mass_g=8, pins=ESC), at=(40 * i, 50, 0))
        a.wire("pack.out", f"esc{i}.vbat")
        a.wire("pack.gnd", f"esc{i}.gnd")
    return a
'''


def test_catalog_battery_drives_budget_sag_and_life(make_project, run):
    proj = make_project({"design.py": QUAD}, name="quad", root="design:quad")
    code, out, err = run(proj, "wire", "check")
    assert code == 0, err
    text = "\n".join(out)
    assert "code=elec.current path=pack" in text and "warn code=elec.current" in text  # 100 A peak on a 66 A pack
    assert "warn code=elec.sag path=esc0" in text  # 9.0 V minus 100 A through about 21 mOhm is under 7 V
    life = float(re.search(r"code=elec.battery .* value=([0-9.]+)", text).group(1))
    assert abs(life - 2.2 * 0.8 / 20.0) < 1e-3


QUAD_ESTOP = QUAD.replace('''    a.add("pack", buy("lipo_3s_2200"))''', '''    a.add("pack", buy("lipo_3s_2200"))
    a.add("stop", buy("emergency_stop"), at=(0, -60, 0))
    a.wire("pack.out", "stop.in")''').replace('a.wire("pack.out", f"esc{i}.vbat")', 'a.wire("stop.out", f"esc{i}.vbat")')


def test_catalog_estop_clears_the_warning_and_shows_its_own_limit(make_project, run):
    proj = make_project({"design.py": QUAD_ESTOP}, name="quad", root="design:quad")
    code, out, err = run(proj, "wire", "check")
    text = "\n".join(out)
    assert "elec.estop" not in text and "elec.unpowered" not in text, text
    assert "error code=elec.current path=stop" in text  # 20 A typical through a 10 A contact block
    assert "relay or contactor" in [l for l in out if "elec.current path=stop" in l][0]
    nets = run(proj, "wire", "list")[1]
    assert any(l.startswith("net name=stop.out kind=power v=9,12.6") for l in nets)
