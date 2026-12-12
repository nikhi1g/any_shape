"""Acceptance: electronics shaped like the first customer, a machine that takes a trash cart to the
street: a 12 V lead-acid battery, two wiper motors through a dual H-bridge, a linear actuator, and
a controller on a 5 V buck. The numbers are test inputs, not claims about any product."""
from __future__ import annotations

import pytest

from anyshape import elec
from anyshape.elec.checks import electrical
from anyshape.elec.svg import svg
from anyshape.elec.wires import harness
from test_elec import make

SLA = {"capacity_mah": 18000, "v_nom": 12.0, "r_ohm": 0.02,
       "pins": {"pos": {"type": "power_out", "v": [11.0, 13.8], "i_max": 54.0, "pos": [0, 0, 170]},
                "neg": {"type": "gnd", "pos": [20, 0, 170]}}}
HBRIDGE = {"regulator": "linear",  # an H-bridge passes its motor current through
           "pins": {"vm": {"type": "power_in", "v": [6, 24], "i_typ": 0.02},
                    "gnd": {"type": "gnd"},
                    "m1": {"type": "power_out", "v": [11.0, 13.8], "i_max": 30.0},
                    "m2": {"type": "power_out", "v": [11.0, 13.8], "i_max": 30.0},
                    "in1": {"type": "signal", "v": [0, 5.5]}, "in2": {"type": "signal", "v": [0, 5.5]}}}
WIPER = {"pins": {"p": {"type": "power_in", "v": [10, 14], "i_typ": 4.0, "i_max": 25.0},
                  "n": {"type": "gnd"}}}
ACT = {"pins": {"p": {"type": "power_in", "v": [10, 14], "i_typ": 1.0, "i_max": 5.0}, "n": {"type": "gnd"}}}
BUCK = {"efficiency": 0.9, "pins": {"vin": {"type": "power_in", "v": [6, 36], "i_typ": 0.005},
                                     "gnd": {"type": "gnd"},
                                     "out": {"type": "power_out", "v": [4.95, 5.05], "i_max": 3.0}}}
MCU = {"pins": {"5v": {"type": "power_in", "v": [4.5, 5.5], "i_typ": 0.05, "i_max": 0.2}, "gnd": {"type": "gnd"},
                "d5": {"type": "signal", "v": [0, 5], "num": "5"}, "d6": {"type": "signal", "v": [0, 5], "num": "6"}}}
NODES = {"battery": SLA, "driver": HBRIDGE, "motor_l": WIPER, "motor_r": WIPER, "actuator": ACT, "buck": BUCK,
         "mcu": MCU}
WIRES = [
    {"a": "battery.pos", "b": "driver.vm"}, {"a": "battery.pos", "b": "actuator.p"},
    {"a": "battery.pos", "b": "buck.vin"},
    {"a": "driver.m1", "b": "motor_l.p"}, {"a": "driver.m2", "b": "motor_r.p"},
    {"a": "buck.out", "b": "mcu.5v"},
    {"a": "battery.neg", "b": "driver.gnd"}, {"a": "battery.neg", "b": "actuator.n"}, {"a": "battery.neg", "b": "buck.gnd"},
    {"a": "driver.gnd", "b": "motor_l.n"}, {"a": "driver.gnd", "b": "motor_r.n"}, {"a": "buck.gnd", "b": "mcu.gnd"},
    {"a": "mcu.d5", "b": "driver.in1", "signal": "DRIVE_L"}, {"a": "mcu.d6", "b": "driver.in2", "signal": "DRIVE_R"},
]


def test_trash_mover_budget_and_battery_life():
    fs = electrical(make(WIRES, NODES))
    assert [f.code for f in fs if f.severity == "error"] == []
    main = [f for f in fs if f.code == "elec.budget" and f.path == "battery"][0]
    typ = 2 * 4.0 + 0.02 + 1.0 + 0.005 + 0.05 * 5.0 / (12.0 * 0.9)
    assert main.value == pytest.approx(typ, rel=1e-3)
    peak = [f for f in fs if f.code == "elec.current" and f.path == "battery"][0]
    assert peak.severity == "warn" and peak.value > 54.0  # both motors stalled at once exceed the pack
    life = [f for f in fs if f.code == "elec.battery"][0]
    assert life.value == pytest.approx(18.0 * 0.8 / typ, rel=1e-2)


def test_trash_mover_harness():
    h = harness(make(WIRES, NODES))
    w = {(r["a"], r["b"]): r for r in h["wires"]}
    assert w[("driver.m1", "motor_l.p")]["current_a"] == 25.0 and w[("driver.m1", "motor_l.p")]["awg"] <= 14
    assert w[("battery.pos", "driver.vm")]["current_a"] == pytest.approx(50.02)
    assert w[("battery.pos", "driver.vm")]["awg"] == 10 and not w[("battery.pos", "driver.vm")]["over"]  # 50 A of 55
    main = [f for f in h["fuses"] if f["net"] == "battery.pos"][0]
    assert main["peak_a"] == pytest.approx(50.02 + 5.0 + 0.005 + 0.2 * 5.0 / (12.0 * 0.9), rel=1e-3)
    assert main["rating_a"] == 60  # carries the 55.1 A peak, a maxi blade
    assert not main["ok"] and main["branch"] == "battery.pos-buck.vin"  # the thin buck lead needs its own fuse
    conn = {tuple(c["between"]): c["part"] for c in h["connectors"] if c["positions"] == 2 and c["current_a"] > 3}
    assert conn[("battery", "driver")] == "ring terminals, bolted"  # 50 A is past an XT90's 40 A
    assert conn[("actuator", "battery")] == "XT30" and conn[("driver", "motor_l")] == "XT60"
    assert w[("driver.gnd", "motor_l.n")]["current_a"] == 25.0  # the motor's return only
    assert w[("battery.neg", "driver.gnd")]["current_a"] == pytest.approx(50.02)


def test_trash_mover_diagram_and_outputs():
    d = make(WIRES, NODES)
    s = svg(d)
    for n in NODES:
        assert f">{n}<" in s
    from anyshape.elec.outputs import kicad, pins_map
    assert pins_map(d)["nodes"]["mcu"]["pins"]["d5"]["to"] == ["driver.in1"]
    assert kicad(d, date="x").count("(comp ") == len(NODES)
    ranks = {n: r for n, r in __import__("anyshape.elec.svg", fromlist=["_ranks"])._ranks(
        elec.analyse(d), sorted(NODES)).items()}
    assert ranks["battery"] == 0 and ranks["motor_l"] == ranks["driver"] + 1


def test_trash_mover_firmware_map():
    from anyshape.elec.outputs import pins_map
    fw = pins_map(make(WIRES, NODES))["firmware"]
    assert fw["mcu"] == {"DRIVE_L": "5", "DRIVE_R": "6"}
    assert fw["driver"] == {"DRIVE_L": "in1", "DRIVE_R": "in2"}


def test_trash_mover_wants_an_estop_until_it_has_one():
    fs = electrical(make(WIRES, NODES))
    e = [f for f in fs if f.code == "elec.estop"]
    assert len(e) == 1 and e[0].path == "battery" and e[0].value == pytest.approx(50.02)
    estop = {"role": "estop", "regulator": "pass", "pins": {"in": {"type": "power_in", "v": [0, 60]},
                                                            "out": {"type": "power_out", "i_max": 80.0}}}
    ws = [{"a": "battery.pos", "b": "estop.in"}] + [
        {**w, "a": "estop.out"} if w["a"] == "battery.pos" else w for w in WIRES]
    fs = electrical(make(ws, {**NODES, "estop": estop}))
    assert not [f for f in fs if f.code == "elec.estop"]
    assert not [f for f in fs if f.severity == "error"]
    assert {n["name"]: n["v"] for n in elec.nets(make(ws, {**NODES, "estop": estop}))}["estop.out"] == [11.0, 13.8]


def test_a_fuse_that_cannot_protect_a_branch_is_said():
    """examples_b: harness said ok=false for the main fuse, but the check said nothing."""
    fs = [f for f in electrical(make(WIRES, NODES)) if f.code == "elec.fuse"]
    assert [(f.severity, f.path) for f in fs] == [("info", "battery")] and "battery.pos-buck.vin" in fs[0].msg
