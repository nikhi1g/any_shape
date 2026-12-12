"""Electronics: net list, power tree and checks. Pure data: no geometry kernel is loaded."""
from __future__ import annotations

import pytest

from anyshape import elec
from anyshape.elec.checks import electrical
from anyshape.model import IDENTITY, Design, Node

BATTERY = {"capacity_mah": 2200, "v_nom": 14.8, "pins": {
    "out": {"type": "power_out", "v": [13.2, 16.8], "i_max": 40.0},
    "gnd": {"type": "gnd"}}}
BEC = {"efficiency": 0.9, "pins": {
    "vin": {"type": "power_in", "v": [7, 26], "i_typ": 0.01},
    "gnd": {"type": "gnd"},
    "out": {"type": "power_out", "v": [4.9, 5.1], "i_max": 3.0}}}
FC = {"pins": {
    "vin": {"type": "power_in", "v": [4.5, 5.5], "i_typ": 0.25, "i_max": 0.5, "pos": [10, 0, 5]},
    "gnd": {"type": "gnd"},
    "m1": {"type": "signal", "v": [0, 3.3]}}}
ESC = {"pins": {
    "vbat": {"type": "power_in", "v": [7, 26], "i_typ": 5.0, "i_max": 25.0},
    "gnd": {"type": "gnd"},
    "sig": {"type": "signal", "v": [0, 5.0]}}}


def T(x: float, y: float, z: float) -> list:
    m = list(IDENTITY)
    m[3], m[7], m[11] = x, y, z
    return m


def make(wires: list, nodes: dict | None = None, sub: bool = False) -> Design:
    nodes = nodes if nodes is not None else {"battery": BATTERY, "bec": BEC, "fc": FC, "esc": ESC}
    kids = [Node(n, n, "bought", meta=dict(m), world=T(i * 100.0, 0, 0)) for i, (n, m) in enumerate(nodes.items())]
    if sub:
        inner = Node("pod", "pod", "assembly", children=[Node(f"pod/{k.name}", k.name, "bought", meta=k.meta,
                                                                  world=k.world) for k in kids])
        root = Node("", "d", "assembly", meta={"wires": wires}, children=[inner])
    else:
        root = Node("", "d", "assembly", meta={"wires": wires}, children=kids)
    return Design(None, root)


GOOD = [
    {"a": "battery.out", "b": "bec.vin"}, {"a": "battery.out", "b": "esc.vbat"},
    {"a": "bec.out", "b": "fc.vin"},
    {"a": "battery.gnd", "b": "bec.gnd"}, {"a": "bec.gnd", "b": "fc.gnd"}, {"a": "battery.gnd", "b": "esc.gnd"},
    {"a": "fc.m1", "b": "esc.sig", "signal": "MOTOR1"},
]


def codes(fs, sev=None):
    return sorted(f.code for f in fs if sev is None or f.severity == sev)


def test_nets_group_pins_across_wires():
    ns = {n["name"]: n for n in elec.nets(make(GOOD))}
    assert set(ns) == {"GND", "battery.out", "bec.out", "MOTOR1"}
    assert ns["GND"]["pins"] == ["battery.gnd", "bec.gnd", "esc.gnd", "fc.gnd"]
    assert ns["battery.out"]["kind"] == "power" and ns["battery.out"]["v"] == [13.2, 16.8]
    assert ns["MOTOR1"]["kind"] == "signal"


def test_nested_assembly_paths_resolve():
    ns = {n["name"]: n for n in elec.nets(make([{"a": "pod/battery.out", "b": "pod/esc.vbat"}], sub=True))}
    assert ns["pod/battery.out"]["pins"] == ["pod/battery.out", "pod/esc.vbat"]


def test_good_design_has_no_errors_and_a_budget():
    fs = electrical(make(GOOD))
    assert codes(fs, "error") == [] and codes(fs, "warn") == ["elec.estop"]  # no switch
    lv = [f for f in fs if f.code == "elec.level"]  # 5 V into 3.3 V, if the ESC's pin drives: no dir, so an info
    assert [(f.severity, f.path) for f in lv] == [("info", "fc")] and "dir" in lv[0].hint
    budget = [f for f in fs if f.code == "elec.budget" and "battery.out" in f.msg][0]
    # ESC 5 A + BEC 0.01 A own + FC 0.25 A at 5 V through a 90 % converter from 14.8 V
    assert budget.value == pytest.approx(5.01 + 0.25 * 5.0 / (14.8 * 0.9), rel=1e-3)
    life = [f for f in fs if f.code == "elec.battery"][0]
    assert life.value == pytest.approx(2.2 * 0.8 / budget.value, rel=1e-2) and life.kind == "estimate"


def test_unknown_pin_and_node():
    fs = electrical(make(GOOD + [{"a": "fc.nope", "b": "ghost.x"}]))
    msgs = [f.msg for f in fs if f.code == "elec.pin"]
    assert any("no pin 'nope'" in m for m in msgs) and any("names no node 'ghost'" in m for m in msgs)


def test_voltage_outside_range():
    fs = electrical(make(GOOD[:2] + [{"a": "battery.out", "b": "fc.vin"}] + GOOD[3:]))
    v = [f for f in fs if f.code == "elec.voltage"]
    assert v and v[0].path == "fc" and v[0].value == 16.8 and v[0].limit == 5.5


def test_undervoltage():
    low = {"pins": {"out": {"type": "power_out", "v": [3.0, 4.2], "i_max": 2}, "gnd": {"type": "gnd"}}}
    fs = electrical(make([{"a": "cell.out", "b": "esc.vbat"}], {"cell": low, "esc": ESC}))
    assert [f.limit for f in fs if f.code == "elec.voltage"] == [7.0]


def test_power_input_with_no_source():
    fs = electrical(make([w for w in GOOD if w["b"] != "fc.vin"]))
    un = [f for f in fs if f.code == "elec.unpowered"]
    assert [f.path for f in un] == ["fc"] and "not wired" in un[0].msg


def test_optional_power_input_is_not_required():
    fc = {"pins": {**FC["pins"], "vin": {**FC["pins"]["vin"], "optional": True}}}
    fs = electrical(make([w for w in GOOD if w["b"] != "fc.vin"], {**{"battery": BATTERY, "bec": BEC, "esc": ESC}, "fc": fc}))
    assert "elec.unpowered" not in codes(fs)


def test_current_over_source_limit():
    small = {**BATTERY, "pins": {**BATTERY["pins"], "out": {**BATTERY["pins"]["out"], "i_max": 4.0}}}
    fs = electrical(make(GOOD, {"battery": small, "bec": BEC, "fc": FC, "esc": ESC}))
    cur = [f for f in fs if f.code == "elec.current"]
    assert cur[0].severity == "error" and cur[0].limit == 4.0
    mid = {**BATTERY, "pins": {**BATTERY["pins"], "out": {**BATTERY["pins"]["out"], "i_max": 10.0}}}
    fs = electrical(make(GOOD, {"battery": mid, "bec": BEC, "fc": FC, "esc": ESC}))
    assert [f.severity for f in fs if f.code == "elec.current"] == ["warn"]  # 25 A peak > 10 A


def test_short_to_ground_and_conflicting_sources():
    fs = electrical(make([{"a": "battery.out", "b": "esc.gnd"}]))
    assert "elec.short" in codes(fs, "error")
    fs = electrical(make([{"a": "battery.out", "b": "bec.out"}]))
    assert "elec.short" in codes(fs, "error")


def test_ground_not_wired_warns():
    fs = electrical(make([w for w in GOOD if "gnd" not in w["a"]]))
    assert {f.path for f in fs if f.code == "elec.ground"} == {"bec", "esc", "fc"}


def test_runtime_requirement():
    class P:
        def setting(self, k, d=None):
            return {"elec.min_runtime_h": 1.0}.get(k, d)
    d = make(GOOD)
    d.project = P()
    assert "elec.runtime" in codes(electrical(d), "warn")


def test_linear_regulator_passes_current_through():
    ldo = {**BEC, "regulator": "linear"}
    b = [x for x in elec.power(make(GOOD, {"battery": BATTERY, "bec": ldo, "fc": FC, "esc": ESC}))
         if x["net"] == "battery.out"][0]
    assert b["i_typ"] == pytest.approx(5.0 + 0.01 + 0.25)


def test_no_electronics_no_findings():
    d = Design(None, Node("", "d", "assembly", children=[Node("a", "a", "made")]))
    assert electrical(d) == [] and elec.nets(d) == []


def test_node_without_pins_warns_once_per_end():
    fs = electrical(make([{"a": "battery.out", "b": "lamp.vin"}], {"battery": BATTERY, "lamp": {}}))
    assert codes(fs, "warn") == ["elec.pins"]


def test_pin_world_uses_pin_position():
    """pos is from the outline's lower-left corner; the part frame is centred on the outline."""
    d = make(GOOD, {**dict(zip(("battery", "bec", "esc"), (BATTERY, BEC, ESC))),
                    "fc": {**FC, "board": {"size": [30.0, 20.0]}}})
    assert elec.pin_world(d, "fc.vin") == ([300.0 + 10 - 15, -10.0, 5.0], "computed")
    assert elec.pin_world(d, "esc.vbat")[1] == "estimate"
    assert elec.pin_world(make(GOOD), "fc.vin") == ([200.0, -10.0, 5.0], "estimate")  # no outline: 20 x 20 mm


def test_qty_multiplies_draw():
    d = make(GOOD)
    d.node("esc").qty = 4
    b = [x for x in elec.power(d) if x["net"] == "battery.out"][0]
    assert b["i_max"] == pytest.approx(4 * 25.0 + 0.01 + 0.5 * 5.0 / (14.8 * 0.9), rel=1e-3)


def test_unknown_pin_type_is_an_error():
    odd = {"pins": {"x": {"type": "power"}}}
    fs = electrical(make([{"a": "battery.out", "b": "odd.x"}], {"battery": BATTERY, "odd": odd}))
    assert any(f.code == "elec.pin" and "type 'power'" in f.msg for f in fs)


def test_parallel_sources_add_limits_and_capacity():
    fs = electrical(make([{"a": "b1.out", "b": "b2.out"}, {"a": "b1.out", "b": "esc.vbat"},
                          {"a": "b1.gnd", "b": "esc.gnd"}, {"a": "b2.gnd", "b": "esc.gnd"}],
                         {"b1": BATTERY, "b2": BATTERY, "esc": ESC}))
    assert codes(fs, "error") == []
    b = [f for f in fs if f.code == "elec.budget"][0]
    assert b.limit == 80.0
    life = [f for f in fs if f.code == "elec.battery"][0]
    assert life.value == pytest.approx(4.4 * 0.8 / 5.0, rel=1e-3)


def test_supply_loop_terminates():
    a = {"pins": {"in": {"type": "power_in", "v": [4, 6], "i_typ": 0.1}, "out": {"type": "power_out", "v": [5, 5], "i_max": 1}}}
    d = make([{"a": "r1.out", "b": "r2.in"}, {"a": "r2.out", "b": "r1.in"}], {"r1": a, "r2": dict(a)})
    assert {x["net"] for x in elec.power(d)} == {"r1.out", "r2.out"}


def test_four_hundred_servos_are_fast():
    import time
    servo = {"pins": {"vin": {"type": "power_in", "v": [4.8, 7.4], "i_typ": 0.15, "i_max": 1.8},
                      "gnd": {"type": "gnd"}, "sig": {"type": "signal", "v": [0, 5]}}}
    psu = {"pins": {"out": {"type": "power_out", "v": [5.9, 6.1], "i_max": 100.0}, "gnd": {"type": "gnd"}}}
    nodes = {"psu": psu, **{f"s{i}": servo for i in range(400)}}
    ws = [w for i in range(400) for w in ({"a": "psu.out", "b": f"s{i}.vin"}, {"a": "psu.gnd", "b": f"s{i}.gnd"})]
    d = make(ws, nodes)
    t = time.perf_counter()
    fs = electrical(d)
    from anyshape.elec.svg import svg
    s = svg(d)
    dt = time.perf_counter() - t
    assert dt < 2.0, dt
    assert [f.value for f in fs if f.code == "elec.budget"] == [pytest.approx(60.0)]
    assert [f.severity for f in fs if f.code == "elec.current"] == ["warn"]  # 720 A peak > 100 A
    assert len([f for f in fs if f.code == "elec.unpowered"]) == 0
    assert "s0 .. s399 (x400)" in s and s.count("<path") == 2 and s.count("<rect") == 1 + 2  # background, psu, servos


def test_given_gauge_too_thin_is_a_finding():
    g = [dict(x) for x in GOOD]
    g[1]["awg"] = 24  # battery to ESC at 25 A peak
    fs = [f for f in electrical(make(g)) if f.code == "elec.gauge"]
    assert len(fs) == 1 and fs[0].severity == "warn" and fs[0].limit == 14.0
    g[1]["awg"] = 15  # not stocked, but it carries 28 A and drops little over 350 mm: fine
    assert not [f for f in electrical(make(g)) if f.code == "elec.gauge"]
    big = {**ESC, "pins": {**ESC["pins"], "vbat": {**ESC["pins"]["vbat"], "i_max": 190.0}}}
    big_bat = {**BATTERY, "pins": {**BATTERY["pins"], "out": {**BATTERY["pins"]["out"], "i_max": 250.0}}}
    fs = electrical(make(GOOD, {"battery": big_bat, "bec": BEC, "fc": FC, "esc": big}))
    assert "elec.gauge" in codes(fs, "error")


def test_supply_sag_at_peak_through_internal_resistance():
    # 4 x 25 A ESCs on a 13.2 V minimum pack with 30 mohm: 100 A x 0.03 = 3 V, to 10.2 V
    soft = {**BATTERY, "r_ohm": 0.03}
    esc = {**ESC, "pins": {**ESC["pins"], "vbat": {**ESC["pins"]["vbat"], "v": [11, 26]}}}
    d = make(GOOD, {"battery": soft, "bec": BEC, "fc": FC, "esc": esc})
    d.node("esc").qty = 4
    sag = [f for f in electrical(d) if f.code == "elec.sag"]
    assert [f.path for f in sag] == ["esc"] and sag[0].value == pytest.approx(13.2 - 0.03 * 100.0, abs=0.05)
    assert not [f for f in electrical(make(GOOD, {"battery": soft, "bec": BEC, "fc": FC, "esc": esc}))
                if f.code == "elec.sag"]  # one ESC: 25 A x 0.03 = 0.75 V, still above 11 V


def test_signal_between_separate_grounds():
    split = [w for w in GOOD if (w["a"], w["b"]) != ("battery.gnd", "bec.gnd")]  # ESC ground apart from FC ground
    fs = [f for f in electrical(make(split)) if f.code == "elec.ground"]
    assert len(fs) == 2 and "MOTOR1" in fs[0].msg and "no way back" in fs[1].msg and fs[1].path == "bec"
    assert not [f for f in electrical(make(GOOD)) if f.code == "elec.ground"]


def test_malformed_wire_ends_are_clear_errors():
    fs = [f for f in electrical(make(GOOD + [{"a": "battery", "b": "esc.vbat"}, {"a": "fc.m1", "b": "fc.m1"}]))
          if f.code == "elec.pin"]
    assert sorted(f.msg for f in fs) == ["wire end 'battery' is not written child.pin",
                                         "wire end 'fc.m1' joins a pin to itself"]


def test_switch_passes_voltage_and_current_through():
    estop = {"regulator": "pass", "pins": {"in": {"type": "power_in", "i_typ": 0.0},
                                           "out": {"type": "power_out", "i_max": 30.0}}}
    low = {**ESC, "pins": {**ESC["pins"], "vbat": {**ESC["pins"]["vbat"], "v": [7, 12]}}}
    ws = [{"a": "battery.out", "b": "estop.in"}, {"a": "estop.out", "b": "esc.vbat"},
          {"a": "battery.gnd", "b": "esc.gnd"}]
    d = make(ws, {"battery": BATTERY, "estop": estop, "esc": low})
    ns = {n["name"]: n for n in elec.nets(d)}
    assert ns["estop.out"]["v"] == [13.2, 16.8]
    fs = electrical(d)
    assert [f.path for f in fs if f.code == "elec.voltage"] == ["esc"]  # 16.8 V through the switch to a 12 V input
    b = [x for x in elec.power(d) if x["net"] == "battery.out"][0]
    assert b["i_max"] == 25.0


def test_finding_kind_follows_the_pins():
    fs = electrical(make(GOOD))
    assert {f.kind for f in fs if f.code == "elec.budget"} == {"computed"}
    est = {**BATTERY, "pins": {**BATTERY["pins"], "out": {**BATTERY["pins"]["out"], "kind": "estimate"}}}
    fs = electrical(make(GOOD, {"battery": est, "bec": BEC, "fc": FC, "esc": ESC}))
    assert [f.kind for f in fs if f.code == "elec.budget" and f.path == "battery"] == ["estimate"]


def test_pins_but_no_wires_yet_is_one_info():
    fs = electrical(make([]))
    assert [(f.severity, f.code) for f in fs] == [("info", "elec.unwired")] and fs[0].msg.startswith("3 power inputs")


def test_non_numeric_values_are_warned_not_fatal():
    odd = {"pins": {**ESC["pins"], "vbat": {**ESC["pins"]["vbat"], "i_max": "25A", "v": "7-26"}}}
    fs = electrical(make(GOOD, {"battery": BATTERY, "bec": BEC, "fc": FC, "esc": odd}))
    bad = sorted(f.msg for f in fs if f.code == "elec.pins")
    assert len(bad) == 2 and "i_max '25A' is not a number" in bad[0]
    assert any(f.code == "elec.budget" for f in fs)


def test_two_inputs_charge_the_outputs_once():
    fc2 = {"pins": {"vbat": {"type": "power_in", "v": [7, 26], "i_typ": 0.0},
                    "vin": {"type": "power_in", "v": [4.5, 5.5], "i_typ": 0.1},
                    "gnd": {"type": "gnd"}, "aux": {"type": "power_out", "v": [3.2, 3.4], "i_max": 1.0}}}
    led = {"pins": {"p": {"type": "power_in", "v": [3, 3.6], "i_typ": 0.5}, "n": {"type": "gnd"}}}
    ws = [{"a": "battery.out", "b": "fc.vbat"}, {"a": "battery.out", "b": "bec.vin"}, {"a": "bec.out", "b": "fc.vin"},
          {"a": "fc.aux", "b": "led.p"}]
    tree = {b["net"]: b for b in elec.power(make(ws, {"battery": BATTERY, "bec": BEC, "fc": fc2, "led": led}))}
    led_w = 0.5 * 3.3 / 0.85
    # fc.vbat sorts before fc.vin, so the LED is charged to the battery net, and not again through the BEC
    assert tree["battery.out"]["i_typ"] == pytest.approx(led_w / 14.8 + 0.01 + 0.1 * 5.0 / (14.8 * 0.9), rel=1e-3)
    assert tree["bec.out"]["i_typ"] == pytest.approx(0.1)


# review_numbers N14: a speed controller's motor lead is switched, not regulated to the middle of its range
LIPO4 = {"capacity_mah": 850, "v_nom": 14.8, "pins": {"out": {"type": "power_out", "v": [12.0, 16.8], "i_max": 51.0},
                                                       "gnd": {"type": "gnd"}}}
PLUG = {"regulator": "pass", "role": "estop", "pins": {"in": {"type": "power_in", "v": [0, 17.4]},
                                                        "out": {"type": "power_out", "v": [12.0, 16.8], "i_max": 30.0}}}
AIO = {"pins": {"vbat": {"type": "power_in", "v": [6.0, 17.4], "i_typ": 0.1, "i_max": 0.3}, "gnd": {"type": "gnd"},
                "5v": {"type": "power_out", "v": [4.9, 5.2], "i_max": 2.0},
                **{f"m{i}": {"type": "power_out", "v": [0, 17.4], "i_max": 20.0} for i in range(1, 5)}}}
BLDC = {"pins": {"phases": {"type": "power_in", "v": [0, 17.4], "i_typ": 0.45, "i_max": 5.9}}}
VTX = {"pins": {"vin": {"type": "power_in", "v": [4.5, 5.5], "i_typ": 0.62, "i_max": 0.62}, "gnd": {"type": "gnd"}}}
DRONE = {"battery": LIPO4, "plug": PLUG, "fc": AIO, "vtx": VTX, **{f"motor{i}": BLDC for i in range(1, 5)}}
DRONE_W = [{"a": "battery.out", "b": "plug.in"}, {"a": "plug.out", "b": "fc.vbat"}, {"a": "battery.gnd", "b": "fc.gnd"},
           {"a": "fc.5v", "b": "vtx.vin"}, {"a": "fc.gnd", "b": "vtx.gnd"},
           *({"a": f"fc.m{i}", "b": f"motor{i}.phases"} for i in range(1, 5))]


def test_speed_controller_passes_current_at_the_battery_voltage():
    d = make(DRONE_W, DRONE)
    ns = {n["name"]: n for n in elec.nets(d)}
    assert ns["plug.out"]["v_nom"] == 14.8  # through the plug, the pack's own nominal, not the middle of 12 to 16.8
    assert ns["fc.m1"]["v"] == [0.0, 16.8] and ns["fc.m1"]["v_nom"] == 14.8
    tree = {b["net"]: b for b in elec.power(d)}
    five = 0.62 * 5.05 / (14.8 * 0.85)
    assert tree["battery.out"]["i_max"] == pytest.approx(4 * 5.9 + 0.3 + five, rel=1e-6)
    assert tree["battery.out"]["i_typ"] == pytest.approx(4 * 0.45 + 0.1 + five, rel=1e-6)
    life = [f for f in electrical(d) if f.code == "elec.battery"][0]
    assert life.value == pytest.approx(0.85 * 0.8 / (4 * 0.45 + 0.1 + five), abs=1e-3)  # 19 min, not 25


def test_a_pins_own_nominal_wins_over_the_switched_rule():
    aio = {"pins": {**AIO["pins"], "m1": {**AIO["pins"]["m1"], "v_nom": 7.4}}}
    ns = {n["name"]: n for n in elec.nets(make(DRONE_W, {**DRONE, "fc": aio}))}
    assert ns["fc.m1"]["v_nom"] == 7.4 and ns["fc.m2"]["v_nom"] == 14.8


def _sig(**dirs):
    """Two signal pins on one net: a 5 V board, a 3.3 V board, and a servo input that reads high from 3.5 V."""
    pins = {"a5": {"type": "signal", "v": [0, 5.0]}, "b3": {"type": "signal", "v": [0, 3.3]},
            "srv": {"type": "signal", "v": [3.5, 5.0]}}
    nodes = {k: {"pins": {"p": {**v, **({"dir": dirs[k]} if k in dirs else {})}}} for k, v in pins.items()}
    return nodes


def test_level_check_follows_pin_directions():
    lv = lambda ws, nodes: [(f.severity, f.path, f.limit) for f in electrical(make(ws, nodes)) if f.code == "elec.level"]
    ab = [{"a": "a5.p", "b": "b3.p", "signal": "S"}]
    assert lv(ab, _sig(a5="io", b3="io")) == [("warn", "b3", 3.3)]  # a 5 V GPIO into a 3.3 V one
    assert lv(ab, _sig(a5="in", b3="out")) == []  # the review's case: a 3.3 V output into a 5 V tolerant input
    assert lv(ab, _sig(a5="passive", b3="io")) == []  # a switch contact drives nothing
    assert lv(ab, _sig()) == [("info", "b3", 3.3)]  # no direction: said, not warned
    sb = [{"a": "b3.p", "b": "srv.p", "signal": "S"}]
    assert lv(sb, _sig(b3="out", srv="in")) == [("warn", "srv", 3.5)]  # 3.3 V is not a high to it


def _bridge(out1: dict):
    """review_agent's butter robot: a 2S pack into an L298N-like bridge with its own 5 V regulator."""
    pack = {"capacity_mah": 1000, "v_nom": 7.4, "pins": {"out": {"type": "power_out", "v": [6.0, 8.4], "i_max": 20.0},
                                                         "gnd": {"type": "gnd"}}}
    drv = {"regulator": "pass", "pins": {"vs": {"type": "power_in", "v": [5, 46], "i_typ": 0.04}, "gnd": {"type": "gnd"},
                                         "5v_out": {"type": "power_out", "v": [4.9, 5.1], "i_max": 0.5},
                                         "out1": {"type": "power_out", "i_max": 2.0, **out1}}}
    cam = {"pins": {"5v_in": {"type": "power_in", "v": [4.75, 5.25], "i_typ": 0.2}, "gnd": {"type": "gnd"}}}
    tt = {"pins": {"p": {"type": "power_in", "v": [3, 6], "i_typ": 0.2, "i_max": 1.5}}}
    return {"pack": pack, "driver": drv, "cam": cam, "motor": tt}


BRIDGE_W = [{"a": "pack.out", "b": "driver.vs"}, {"a": "pack.gnd", "b": "driver.gnd"},
            {"a": "driver.5v_out", "b": "cam.5v_in"}, {"a": "driver.gnd", "b": "cam.gnd"}, {"a": "driver.out1", "b": "motor.p"}]


def test_a_pass_parts_own_regulator_keeps_its_range_and_the_bridge_drops():
    fs = electrical(make(BRIDGE_W, _bridge({"drop_v": 1.8})))
    volt = [(f.path, f.value) for f in fs if f.code == "elec.voltage"]
    assert volt == [("motor", pytest.approx(6.6))]  # 8.4 V less the bridge's 1.8 V; the camera's 5 V is fine
    capped = [dict(w, v_max=6) if w["a"] == "driver.out1" else w for w in BRIDGE_W]
    fs = electrical(make(capped, _bridge({"drop_v": 1.8})))
    assert not [f for f in fs if f.code == "elec.voltage"]
    cap = [f for f in fs if f.code == "elec.capped"][0]
    assert cap.severity == "info" and cap.value == 6 and "91%" in cap.hint  # 6 / 6.6
    fs = electrical(make(capped, _bridge({"v": [0, 46], "drop_v": 1.8})))  # a switched output: 0 V is off, not low
    assert not [f for f in fs if f.code == "elec.voltage"]


def test_a_pass_part_whose_outputs_carry_its_load_is_not_unknown():
    fs = electrical(make(DRONE_W, DRONE))
    assert "no current given" not in [f for f in fs if f.code == "elec.budget" and f.path == "battery"][0].msg


def test_a_switched_output_over_a_motors_range_is_a_duty_cap_warning():
    """scout: the butter robot's bridge output into a 6 V motor said 'add a regulator'."""
    fs = [f for f in electrical(make(BRIDGE_W, _bridge({"v": [0, 35], "v_drop": 1.8}))) if f.code == "elec.voltage"]
    assert [(f.severity, f.path, f.value) for f in fs] == [("warn", "motor", pytest.approx(6.6))]
    assert "91%" in fs[0].hint and "v_max=6" in fs[0].hint


def test_a_switch_in_series_does_not_repeat_the_budget():
    fs = electrical(make(DRONE_W, DRONE))
    assert [f.path for f in fs if f.code == "elec.budget"].count("plug") == 0  # the pack's line says it
    assert [f.path for f in fs if f.code == "elec.budget"].count("battery") == 1


def test_an_esc_rated_for_its_motor_is_not_counted_twice():
    """examples_d's glider: esc.vbat i_max 12 (the ESC's rating) feeding a 12 A motor read as 24 A."""
    esc = {"pins": {"vbat": {"type": "power_in", "v": [6, 17], "i_typ": 0.05, "i_max": 12.0}, "gnd": {"type": "gnd"},
                    "motor": {"type": "power_out", "v": [0, 17], "i_max": 12.0}}}
    mot = {"pins": {"phases": {"type": "power_in", "v": [0, 17], "i_typ": 3.0, "i_max": 12.0}}}
    d = make([{"a": "battery.out", "b": "esc.vbat"}, {"a": "esc.motor", "b": "motor.phases"}],
             {"battery": BATTERY, "esc": esc, "motor": mot})
    b = [x for x in elec.power(d) if x["net"] == "battery.out"][0]
    assert b["i_max"] == pytest.approx(12.05) and b["i_typ"] == pytest.approx(3.05)
    tree = {x["net"]: x for x in elec.power(make(DRONE_W, DRONE))}  # an FC's own 0.3 A still adds to its motors
    assert tree["battery.out"]["i_max"] == pytest.approx(4 * 5.9 + 0.3 + 0.62 * 5.05 / (14.8 * 0.85))


def test_sibling_outputs_with_one_load_make_one_budget_line():
    fs = [f for f in electrical(make(DRONE_W, DRONE)) if f.code == "elec.budget" and f.path == "fc"]
    assert len(fs) == 2 and any(f.msg.startswith("nets fc.m1, fc.m2, fc.m3, fc.m4: each 0.45 A typical") for f in fs)


def test_an_unnamed_signal_takes_its_peripherals_pin_name():
    mcu = {"pins": {f"gpio{i}": {"type": "signal", "v": [0, 3.3], "dir": "io"} for i in range(8)}}
    drv = {"pins": {"in1": {"type": "signal", "v": [0, 5], "dir": "in"}, "in2": {"type": "signal", "v": [0, 5], "dir": "in"}}}
    ns = elec.nets(make([{"a": "mcu.gpio5", "b": "driver.in1"}, {"a": "mcu.gpio6", "b": "driver.in2", "signal": "PWM"}],
                        {"mcu": mcu, "driver": drv}))
    assert sorted(n["name"] for n in ns) == ["PWM", "driver.in1"]  # for firmware: DRIVER_IN1 on gpio5


def test_two_outputs_under_one_cap_make_one_line():
    nodes = _bridge({"drop_v": 1.8})
    nodes["driver"] = {**nodes["driver"], "pins": {**nodes["driver"]["pins"], "out3": nodes["driver"]["pins"]["out1"]}}
    nodes["motor2"] = nodes["motor"]
    ws = [dict(w, v_max=6) if w["a"] == "driver.out1" else w for w in BRIDGE_W] + [
        {"a": "driver.out3", "b": "motor2.p", "v_max": 6}]
    cap = [f for f in electrical(make(ws, nodes)) if f.code == "elec.capped"]
    assert len(cap) == 1 and cap[0].msg.startswith("nets driver.out1, driver.out3 held to 6 V")
