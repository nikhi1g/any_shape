"""Wire gauge, harness, fuses, bill of wires, and the wiring diagram."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest

from anyshape import elec
from anyshape.elec import wires
from anyshape.elec.checks import electrical
from test_elec import GOOD, make


def test_awg_diameter_and_resistance_match_the_standard():
    assert wires.diameter_mm(18) == pytest.approx(1.024, abs=0.002)  # ASTM B258 table
    assert wires.diameter_mm(10) == pytest.approx(2.588, abs=0.003)
    assert wires.ohm_per_m(18) == pytest.approx(0.02095, rel=0.01)  # 20.9 mohm/m, 6.385 ohm/kft


def test_gauge_by_current_and_by_drop():
    assert wires.gauge(0.02, 200)["awg"] == 26  # handling minimum
    assert wires.gauge(10.0, 200)["awg"] == 20  # 11 A chassis rating
    assert wires.gauge(12.0, 200)["awg"] == 18  # 19 AWG would do; it is not stocked
    assert wires.gauge(12.0, 200, stock=tuple(range(10, 31)))["awg"] == 19
    long = wires.gauge(10.0, 3000, volts=12.0)  # 3 m at 12 V: drop decides
    assert long["awg"] < 20 and long["drop_v"] <= 0.015 * 12.0 + 1e-9
    assert wires.gauge(80.0, 100)["awg"] == 6 and wires.gauge(200.0, 100)["over"]


def test_fuse_and_connector():
    assert wires.fuse_for(6.0, 16)["rating_a"] == 7.5 and wires.fuse_for(6.0, 16)["ok"]
    assert not wires.fuse_for(20.0, 16)["ok"]  # 25 A fuse would not protect 16 A wire
    assert wires.connector_for(1.0) == "JST PH 2.0 mm" and wires.connector_for(25.0) == "XT60"


def test_harness_currents_lengths_and_bill():
    h = wires.harness(make(GOOD))
    w = {(r["a"], r["b"]): r for r in h["wires"]}
    esc = w[("battery.out", "esc.vbat")]
    assert esc["current_a"] == 25.0 and esc["awg"] == 14  # 15 AWG carries 28 A but is not stocked
    conn = {(tuple(c["between"]), c["part"]): c for c in h["connectors"]}
    assert conn[(("battery", "esc"), "XT60")]["count"] == 1  # power and ground on one XT60
    assert conn[(("esc", "fc"), "JST PH 2.0 mm")]["positions"] == 2  # one signal wire, on the smallest housing sold
    fc = w[("bec.out", "fc.vin")]
    assert fc["current_a"] == 0.5 and fc["length_kind"] == "estimate"
    assert fc["length_mm"] == pytest.approx(110 + 5 + 2 * wires.SLACK_MM)  # bec origin x=100; fc pin at 210, z 5
    gnd = w[("battery.gnd", "esc.gnd")]
    assert gnd["current_a"] == 25.0 and gnd["color"] == "black"
    assert w[("bec.gnd", "fc.gnd")]["current_a"] == 0.5  # the FC's 5 V return, not the BEC's 14.8 V draw
    assert h["fuses"][0]["net"] == "battery.out" and h["fuses"][0]["rating_a"] >= h["fuses"][0]["peak_a"]
    total = sum(r["length_mm"] for r in h["wires"]) * 1.1
    assert sum(b["length_mm"] for b in h["bill"]) == pytest.approx(total)


def test_given_gauge_too_thin_is_flagged():
    g = [dict(x) for x in GOOD]
    g[1]["awg"] = 24
    r = [x for x in wires.harness(make(g))["wires"] if x["b"] == "esc.vbat"][0]
    assert r["awg"] == 24 and r["too_thin"]


def test_diagram_is_valid_svg_with_every_block_and_net(tmp_path):
    p = elec.diagram(make(GOOD), tmp_path / "wiring.svg")
    root = ET.parse(p).getroot()
    text = " ".join(t.text or "" for t in root.iter("{http://www.w3.org/2000/svg}text"))
    for n in ("battery", "bec", "fc", "esc", "GND", "MOTOR1", "AWG", "fuse 30 A"):  # 1.25 x 25.2 A peak
        assert n in text
    paths = list(root.iter("{http://www.w3.org/2000/svg}path"))
    assert len(paths) == len(GOOD)
    strokes = {p.get("stroke") for p in paths}
    assert len(strokes) == 4  # one colour per net


def test_diagram_columns_follow_power_flow():
    from anyshape.elec.svg import _ranks
    a = elec.analyse(make(GOOD))
    r = _ranks(a, ["battery", "bec", "esc", "fc"])
    assert r["battery"] == 0 and r["bec"] == 1 and r["esc"] == 1 and r["fc"] == 2


def test_diagram_without_electronics():
    from anyshape.elec.svg import svg
    from anyshape.model import Design, Node
    assert "no electronics" in svg(Design(None, Node("", "d", "assembly")))


def test_gauges_outside_the_table():
    assert wires.ampacity(8) == 73 and wires.ampacity(2) == 135 and wires.ampacity(32) == 0.86
    g = [dict(x) for x in GOOD]
    g[1]["awg"] = 2
    h = wires.harness(make(g))
    assert [r["too_thin"] for r in h["wires"] if r["b"] == "esc.vbat"] == [False] and h["fuses"]


def test_wire_across_a_moving_joint_gets_a_loop():
    from anyshape.model import Design, Node
    from test_elec import BATTERY, ESC, T
    esc = Node("arm/elbow/esc", "esc", "bought", meta=ESC, world=T(300, 0, 0))
    elbow = Node("arm/elbow", "elbow", "assembly", joint={"kind": "revolute", "lo": -90, "hi": 90}, children=[esc])
    arm = Node("arm", "arm", "assembly", joint={"kind": "fixed"}, children=[elbow])
    bat = Node("battery", "battery", "bought", meta=BATTERY)
    root = Node("", "d", "assembly", meta={"wires": [{"a": "battery.out", "b": "arm/elbow/esc.vbat"}]},
                children=[bat, arm])
    r = wires.harness(Design(None, root))["wires"][0]
    assert r["joints"] == ["arm/elbow"]
    assert r["length_mm"] == pytest.approx(300 + 2 * wires.SLACK_MM + wires.JOINT_LOOP_MM)
    assert wires.crossed({}, "a/b", "a/c") == []
    from anyshape.elec.checks import electrical
    assert [f.path for f in electrical(Design(None, root)) if f.code == "elec.flex"] == ["arm/elbow"]


def test_columns_are_ordered_to_cut_crossings():
    from anyshape.elec.svg import _order
    cols = {0: ["a", "b"], 1: ["x", "y"]}
    _order(cols, {"x": {"b"}, "y": {"a"}, "a": {"y"}, "b": {"x"}})
    assert cols[1] == ["y", "x"]  # y talks to a (top), x to b (bottom)


def test_example_builder_feedback():
    from anyshape.elec.checks import electrical
    from test_elec import BATTERY, BEC, ESC, FC
    esc_in = {**ESC, "pins": {**ESC["pins"], "sig": {**ESC["pins"]["sig"], "dir": "in"}}}
    nodes = {"battery": BATTERY, "bec": BEC, "fc": FC, "esc": esc_in}
    assert not [f for f in electrical(make(GOOD, nodes)) if f.code == "elec.level"]  # an input drives nothing
    h = wires.harness(make(GOOD))
    assert [f["net"] for f in h["fuses"]] == ["battery.out"]  # the BEC limits its own current: no fuse
    assert wires.fuse_for(1.0)["type"] == "ptc" and wires.fuse_for(10.0)["type"] == "blade"
    assert {c["key"] for c in h["connectors"]} >= {"xt60", "jst_ph_2"}
    soldered = [{**w, "join": "solder"} for w in GOOD]
    assert wires.harness(make(soldered))["connectors"] == []

    class P:
        def setting(self, k, d=None):
            return {"elec.fuses": False, "elec.connectors": False}.get(k, d)
    d = make(GOOD)
    d.project = P()
    h = wires.harness(d)
    assert h["fuses"] == [] and h["connectors"] == []


def test_small_robot_gets_one_polyfuse_and_wires_that_carry_it():
    """review_agent: a 2S 1000 mAh robot with two TT motors (1.5 A stall each) got two blade fuses."""
    pack = {"capacity_mah": 1000, "v_nom": 7.4, "pins": {"out": {"type": "power_out", "v": [6.0, 8.4], "i_max": 20.0},
                                                         "gnd": {"type": "gnd"}}}
    tt = {"pins": {"p": {"type": "power_in", "v": [3, 9], "i_typ": 0.2, "i_max": 1.5}, "n": {"type": "gnd"}}}
    buck = {"efficiency": 0.9, "pins": {"vin": {"type": "power_in", "v": [6, 24], "i_typ": 0.005}, "gnd": {"type": "gnd"},
                                        "out": {"type": "power_out", "v": [4.9, 5.1], "i_max": 1.0}}}
    mcu = {"pins": {"5v": {"type": "power_in", "v": [4.5, 5.5], "i_typ": 0.05}, "gnd": {"type": "gnd"}}}
    ws = [{"a": "pack.out", "b": "left.p"}, {"a": "pack.out", "b": "right.p"}, {"a": "pack.out", "b": "buck.vin"},
          {"a": "pack.gnd", "b": "left.n"}, {"a": "pack.gnd", "b": "right.n"}, {"a": "pack.gnd", "b": "buck.gnd"},
          {"a": "buck.out", "b": "mcu.5v"}, {"a": "buck.gnd", "b": "mcu.gnd"}]
    h = wires.harness(make(ws, {"pack": pack, "left": tt, "right": tt, "buck": buck, "mcu": mcu}))
    assert [(f["type"], f["rating_a"], f["ok"], f.get("branch")) for f in h["fuses"]] == [("ptc", 4, True, None)]
    w = {(r["a"], r["b"]): r["awg"] for r in h["wires"]}
    assert w[("pack.out", "buck.vin")] == 22 and w[("pack.gnd", "buck.gnd")] == 22  # 7 A carries the 4 A fuse
    assert w[("buck.out", "mcu.5v")] == 26  # past the buck, the fuse is not what limits the current


def test_motor_phases_have_three_conductors_and_a_servo_its_own_plug():
    """bom: a brushless motor got a 2 position XT30; examples_b: a servo lead asked for a 1 pin JST."""
    from test_elec import DRONE, DRONE_W
    h = wires.harness(make(DRONE_W, DRONE))
    m1 = [r for r in h["wires"] if r["a"] == "fc.m1"][0]
    assert m1["conductors"] == 3
    bill = {b["awg"]: b for b in h["bill"] if b["nets"] == ["fc.m1", "fc.m2", "fc.m3", "fc.m4"]}
    assert sum(b["wires"] for b in bill.values()) == 12
    c = [c for c in h["connectors"] if c["between"] == ["fc", "motor1"]][0]
    assert (c["part"], c["key"], c["positions"], c["count"]) == ("MR30", "mr30", 3, 1)
    pico = {"pins": {"gp14": {"type": "signal", "v": [0, 3.3], "dir": "io"}}}
    servo = {"category": "servo", "pins": {"signal": {"type": "signal", "v": [3.3, 5.0], "dir": "in"}}}
    h = wires.harness(make([{"a": "pico.gp14", "b": "pan.signal"}], {"pico": pico, "pan": servo}))
    assert [(c["part"], c["key"], c["positions"]) for c in h["connectors"]] == [("2.54 mm pin header", "header_254", 3)]


def test_diagram_wire_that_skips_a_column_goes_under_the_block_between():
    """The drone's battery ground ran behind the plug, at the plug's input pin, as if joined to it."""
    from anyshape.elec.svg import svg
    from test_elec import DRONE, DRONE_W
    text = svg(make(DRONE_W, DRONE))
    gnd = re.search(r'<path d="([^"]+)"[^>]*><title>GND: battery.gnd to fc.gnd', text).group(1)
    assert gnd.count("V") == 2  # down under the plug, across, up into the pin
    plug = re.search(r'<path d="([^"]+)"[^>]*><title>battery.out: battery.out to plug.in', text).group(1)
    assert plug.count("V") == 1
    colours = {re.search(rf'stroke="(#[0-9a-f]+)"[^>]*><title>fc.m{i}:', text).group(1) for i in range(1, 5)}
    assert len(colours) == 1  # four motor leads at one voltage share a colour
    assert ">fc.m1 .. m4 (4) 0-16.8 V<" in text  # and one legend row


def test_a_short_peak_heats_a_wire_less_than_a_continuous_one():
    """The drone's 16 AWG pack lead carries 24 A for a burst; its continuous rating is 22 A."""
    assert 50 < wires.tau_s(16) < 65 and wires.tau_s(22) < wires.tau_s(16) < wires.tau_s(10)
    assert wires.heating_a(24.1, 2.15, None, 16) == 24.1  # no setting: the peak is continuous
    assert wires.heating_a(24.1, 2.15, 10, 16) == pytest.approx(9.9, abs=0.3)
    assert wires.heating_a(24.1, 2.15, 1e6, 16) == pytest.approx(24.1)
    from test_elec import DRONE, DRONE_W

    class P:  # a project with only the setting
        def __init__(self, **kv):
            self.kv = kv

        def setting(self, key, default=None):
            return self.kv.get(key, default)

    fat = [dict(w, awg=16) if w["a"] in ("battery.out", "plug.out") else w for w in DRONE_W]
    d = make(fat, DRONE)
    lead = lambda: [r for r in wires.harness(d)["wires"] if r["a"] == "battery.out"][0]  # noqa: E731
    assert lead()["too_thin"] and lead()["awg_needed"] == 14
    d.project = P(**{"elec.peak_s": 10})
    assert not lead()["too_thin"]


def test_a_servo_gets_one_mate_for_its_plug_whoever_feeds_it():
    """pan_tilt_camera: each servo got two headers, one from the board and one from the supply."""
    psu = {"pins": {"out": {"type": "power_out", "v": [4.9, 5.1], "i_max": 2.5}, "gnd": {"type": "gnd"}}}
    pico = {"pins": {"gp14": {"type": "signal", "v": [0, 3.3], "dir": "io"}, "vsys": {"type": "power_in", "v": [1.8, 5.5],
                     "i_typ": 0.1}, "gnd": {"type": "gnd"}}}
    servo = {"lead": "servo", "pins": {"signal": {"type": "signal", "v": [3.3, 5.0], "dir": "in"}, "gnd": {"type": "gnd"},
                                       "vplus": {"type": "power_in", "v": [4.8, 6.0], "i_typ": 0.15, "i_max": 0.65}}}
    ws = [{"a": "psu.out", "b": "pico.vsys"}, {"a": "psu.gnd", "b": "pico.gnd"}, {"a": "psu.out", "b": "pan.vplus"},
          {"a": "psu.gnd", "b": "pan.gnd"}, {"a": "pico.gp14", "b": "pan.signal"}]
    cs = wires.harness(make(ws, {"psu": psu, "pico": pico, "pan": servo}))["connectors"]
    assert [(c["between"], c["part"], c["positions"], len(c["wires"])) for c in cs] == [
        (["pico", "psu"], "JST PH 2.0 mm", 2, 2), (["pan", "pico", "psu"], "2.54 mm pin header", 3, 3)]


def test_cart_tug_fuse_fits_between_its_load_and_its_wire():
    """examples_b: a 36.5 A peak on 12 AWG (41 A) got a 50 A fuse that cannot protect it."""
    from test_elec import BATTERY
    sla = {**BATTERY, "pins": {**BATTERY["pins"], "out": {"type": "power_out", "v": [11.0, 13.8], "i_max": 200.0}}}
    pair = {"pins": {"p": {"type": "power_in", "v": [10, 14], "i_typ": 10.0, "i_max": 36.5}, "n": {"type": "gnd"}}}
    ws = [{"a": "battery.out", "b": "motors.p", "awg": 12}, {"a": "battery.gnd", "b": "motors.n", "awg": 12}]
    f = wires.harness(make(ws, {"battery": sla, "motors": pair}))["fuses"][0]
    assert (f["rating_a"], f["ok"]) == (40, True)  # carries the peak, under the wire's 41 A

    class P:
        def setting(self, key, default=None):
            return {"elec.peak_s": 5}.get(key, default)

    thin = [dict(w, awg=14) for w in ws]  # 32 A wire: carries a 5 s peak, but no fuse fits under it
    d = make(thin, {"battery": sla, "motors": pair})
    d.project = P()
    f = wires.harness(d)["fuses"][0]
    assert f["branch_ok"] is False and f["branch_awg"] == 12
    fs = [x for x in electrical(d) if x.code == "elec.fuse"]
    assert [(x.severity, x.hint) for x in fs] == [("warn", "make that wire 12 AWG or thicker")]


def test_board_traces_are_not_bought_as_wire():
    """examples_c: every a.wire() on a carrier board was billed as harness with JST housings."""
    ws = [dict(w, join="trace") if w.get("signal") or w["a"].startswith("bec.") else w for w in GOOD]
    h = wires.harness(make(ws))
    assert {(r["a"], r["b"]) for r in h["traces"]} == {("fc.m1", "esc.sig"), ("bec.out", "fc.vin"), ("bec.gnd", "fc.gnd")}
    assert not any(r["net"] == "MOTOR1" for b in h["bill"] for r in [b] if "MOTOR1" in b["nets"])
    assert not any("fc" in c["between"] for c in h["connectors"])
    assert wires.harness(make([dict(w, trace=True) for w in GOOD]))["wires"] == []


def test_wire_check_warns_when_a_stall_is_above_driver_connector_or_pack():
    """The 50 mm actuator stalls at 7 A (its datasheet): an L298N output gives 2 A, so the driver is
    named; straight on a 5 A pack the pack is; on a 40 A pack nothing is short."""
    from anyshape.elec.checks import electrical
    from anyshape.lib import catalog
    from test_elec import make
    act = {k: catalog.lookup("actuator_50mm")[k] for k in ("pins", "drive", "category")}
    drv = {"pins": catalog.lookup("motor_driver_l298n")["pins"]}
    pack = lambda amps: {"capacity_mah": 2200, "v_nom": 12.0, "pins": {  # noqa: E731
        "out": {"type": "power_out", "v": [11.0, 12.6], "i_max": amps}, "gnd": {"type": "gnd"}}}
    via = [{"a": "bat.out", "b": "drv.vs"}, {"a": "bat.gnd", "b": "drv.gnd"},
           {"a": "drv.out1", "b": "act.mplus"}, {"a": "drv.out2", "b": "act.mminus"}]
    stall = [f for f in electrical(make(via, {"bat": pack(40.0), "drv": drv, "act": act})) if f.code == "elec.stall"]
    assert len(stall) == 1 and stall[0].path == "act" and stall[0].severity == "warn"
    assert "drv gives 2 A" in stall[0].msg and "bat" not in stall[0].msg and stall[0].value == 7.0
    assert stall[0].kind == "datasheet"
    direct = [{"a": "bat.out", "b": "act.mplus"}, {"a": "bat.gnd", "b": "act.mminus"}]
    stall = [f for f in electrical(make(direct, {"bat": pack(5.0), "act": act})) if f.code == "elec.stall"]
    assert len(stall) == 1 and "bat gives 5 A" in stall[0].msg
    assert [f for f in electrical(make(direct, {"bat": pack(40.0), "act": act})) if f.code == "elec.stall"] == []
    jst = [f for f in electrical(make(direct, {"bat": pack(40.0), "act": {**act, "pins": {
        **act["pins"], "mplus": {**act["pins"]["mplus"], "i_max": 2.5}}}})) if f.code == "elec.stall"]
    assert len(jst) == 1 and "connector carries 3 A" in jst[0].msg  # a pin rated below its stall gets a JST XH
