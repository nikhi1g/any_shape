"""The catalog's drive facts and module pin positions: every servo and motor has its torque (force for a
linear actuator), speed and stall current with kind and source; every hover pair its static thrust; the
ESP32-CAM, L298N and VL53L0X their pins placed on the outline; `lib KEY` and a servo's spec sheet show them."""
from __future__ import annotations

import json
import math
import re

import pytest

from anyshape.lib import catalog
from anyshape.model import FACT_KINDS

DRIVEN = [k for k in catalog.keys() if catalog.lookup(k)["category"] in ("servo", "motor")]
MODULES = ("esp32_cam", "motor_driver_l298n", "vl53l0x")


def _ok(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def _known(d: dict, k: str) -> tuple[str, str]:
    stem = k.rpartition("_")[0]
    return (d.get(f"{k}_kind") or d.get(f"{stem}_kind") or d["kind"],
            d.get(f"{k}_src") or d.get(f"{stem}_src") or d["source"])


def _sourced(kind: str, src: str, what: str) -> None:
    assert kind in FACT_KINDS, (what, kind)
    assert len(src) > 20, (what, src)
    if kind == "datasheet":  # read on the maker's or seller's page: its link and the date read
        assert re.search(r"https?://\S+", src) and ("read 20" in src or "read" in src and "20" in src), (what, src)
    assert "—" not in src, what


@pytest.mark.parametrize("key", DRIVEN)
def test_every_servo_and_motor_has_its_torque_speed_and_stall_current(key):
    e = catalog.lookup(key)
    d = e.get("drive")
    assert isinstance(d, dict), f"{key}: no drive facts"
    assert _ok(d.get("at_v")), key
    linear = e["model"] == "parts:linear_actuator"
    stepper = e["model"] == "parts:stepper"
    torque = "force_n" if linear else "holding_nm" if stepper else "stall_nm"
    assert _ok(d.get(torque)), (key, torque, d)
    assert _ok(d.get("stall_a")), key
    if not stepper:  # a stepper's speed is its step rate
        assert _ok(d.get("no_load_mm_s" if linear else "no_load_rpm")), key
    for k in (torque, "stall_a"):
        _sourced(*_known(d, k), f"{key}.{k}")
    if e["category"] == "servo":  # a hobby servo stalls between 0.1 and 3 N.m at 0.05 to 0.3 A per kg.cm
        assert 0.1 < d["stall_nm"] < 3 and 4.8 <= d["at_v"] <= 7.4, d
    if not linear and not stepper and d.get("kv"):  # a brushless motor: the torque constant from its KV
        assert d["stall_nm"] == pytest.approx(60 / (2 * math.pi * d["kv"]) * d["stall_a"], rel=0.01)
        assert d["no_load_rpm"] == pytest.approx(d["kv"] * d["at_v"], rel=0.01)


def test_datasheet_torque_is_what_the_page_says():
    """kg.cm and oz.in from the pages, converted: 1 kg.cm = 0.0980665 N.m, 1 oz.in = 0.00706 N.m."""
    d = {k: catalog.lookup(k)["drive"] for k in ("sg90", "sg92r", "mg996r", "n20_gearmotor", "gearmotor_37mm", "nema17_48")}
    assert d["sg90"]["stall_nm"] == pytest.approx(2.0 * 0.0980665, abs=1e-3) and d["sg90"]["no_load_rpm"] == pytest.approx(111.1)
    assert d["sg92r"]["stall_nm"] == pytest.approx(2.5 * 0.0980665, abs=1e-3)
    assert d["mg996r"]["stall_nm"] == pytest.approx(11 * 0.0980665, abs=1e-3) and d["mg996r"]["at_v"] == 6.0
    assert d["n20_gearmotor"]["stall_a"] == 1.6 and d["n20_gearmotor"]["no_load_rpm"] == 310
    assert catalog.lookup("n20_gearmotor")["pins"]["mplus"]["i_max"] == 1.6  # its lead carries the stall current
    assert d["gearmotor_37mm"]["stall_nm"] == pytest.approx(8.5 * 0.0980665, abs=1e-3)
    assert d["nema17_48"]["holding_nm"] == pytest.approx(44 * 0.00706, abs=1e-3)
    assert d["sg90"]["kind"] == "datasheet" and d["sg90"]["stall_a_kind"] == "estimate"  # the page gives no current


def test_every_hover_pair_has_its_static_thrust_at_the_pack_voltage():
    props = {k for k in catalog.keys() if catalog.lookup(k)["category"] == "propeller"}
    paired = set()
    for k in DRIVEN:
        d = catalog.lookup(k)["drive"]
        if not d.get("prop"):
            continue
        assert d["prop"] in props, (k, d["prop"])
        paired.add(d["prop"])
        assert _ok(d.get("thrust_g")) and _ok(d.get("thrust_a")) and d["thrust_a"] <= d["stall_a"], (k, d)
        _sourced(*_known(d, "thrust_g"), f"{k}.thrust_g")
        assert d["at_v"] == pytest.approx(3.7 * round(d["at_v"] / 3.7), abs=0.05), (k, d["at_v"])  # a LiPo pack, nominal
        # momentum theory caps thrust at a figure of merit of 1: T <= (P sqrt(2 rho A))^(2/3) with P = V I
        dia = catalog.lookup(d["prop"])["params"]["dia_in"] * 0.0254
        ideal = (d["at_v"] * d["thrust_a"] * math.sqrt(2 * 1.225 * math.pi * dia ** 2 / 4)) ** (2 / 3) / 9.80665 * 1000
        assert 0.3 * ideal < d["thrust_g"] < ideal, (k, d["thrust_g"], ideal)
    assert paired == props, props - paired  # each catalog propeller is some motor's hover pair
    assert catalog.lookup("outrunner_2212")["drive"]["thrust_g"] == pytest.approx(810, rel=0.3)  # A2212 on 10 x 4.5 in, 3S


def _outline(key):
    from anyshape.lib.parts import BOARDS
    return BOARDS[catalog.lookup(key)["params"]["code"]]


@pytest.mark.parametrize("key", MODULES)
def test_module_pins_sit_on_the_outline(key):
    e = catalog.lookup(key)
    b = _outline(key)
    assert len(e.get("pos_src", "")) > 40, key
    pads = []
    for name, pin in e["pins"].items():
        pos = pin.get("pos")
        assert isinstance(pos, list) and len(pos) == 3 and all(isinstance(c, (int, float)) for c in pos), (key, name)
        assert pin.get("pos_kind") in FACT_KINDS, (key, name)
        assert 0 < pos[0] < b["x"] and 0 < pos[1] < b["y"] and pos[2] == 0, (key, name, pos)
        pads.append((name, pos[0], pos[1]))
    for i, (a, ax, ay) in enumerate(pads):  # one pad per pin, a header pitch apart at least
        for n, bx, by in pads[i + 1:]:
            assert math.hypot(ax - bx, ay - by) >= 2.54 - 1e-6, (key, a, n)
        for hx, hy in b["holes"]:  # a 1.7 mm pad clear of the mounting holes
            assert math.hypot(ax - hx, ay - hy) > b["hd"] / 2 + 0.85, (key, a)


def test_header_pins_are_on_the_2_54_mm_grid():
    e = catalog.lookup("esp32_cam")
    rows: dict = {}
    for name, pin in e["pins"].items():
        rows.setdefault(pin["pos"][0], []).append(pin["pos"][1])
    assert sorted(rows) == pytest.approx([2.07, 24.93]) and len(rows[2.07]) == 8
    for ys in rows.values():
        assert all(abs((y - 2.54) / 2.54 - round((y - 2.54) / 2.54)) < 1e-6 for y in ys)
    v = catalog.lookup("vl53l0x")["pins"]
    assert [n for n, _ in sorted(v.items(), key=lambda kv: kv[1]["pos"][0])] == ["vin", "gnd", "scl", "sda"]


def test_drive_facts_for_a_spec_sheet():
    f = catalog.lookup("sg90")["facts"]
    assert f["stall torque at 4.8 V"] == {"value": 0.196, "unit": "N.m", "kind": "datasheet",
                                          "source": catalog.lookup("sg90")["drive"]["source"]}
    assert f["stall current at 4.8 V"]["kind"] == "estimate" and "no current" in f["stall current at 4.8 V"]["source"]
    t = catalog.lookup("outrunner_1404")["facts"]["static thrust at 14.8 V on prop_3in"]
    assert t["unit"] == "g" and t["kind"] == "estimate" and "momentum theory" in t["source"]
    assert "facts" not in catalog.lookup("m3_shcs")


def test_a_servo_spec_sheet_shows_its_torque():
    """The Datasheet table of a servo's sheet, as anyshape spec writes it."""
    from types import SimpleNamespace

    from anyshape.report.gather import Gaps
    from anyshape.report.spec import _datasheet
    n = SimpleNamespace(key="mg996r", meta={}, params={"size": "standard"})
    rows = _datasheet(n, Gaps())["facts"]
    row = next(r for r in rows if r[0] == "stall torque at 6 V")
    assert row[1] == "1.08 N.m" and row[2] == "datasheet" and "waveshare.com" in row[3]
    assert any(r[0] == "no-load speed at 6 V" and r[1] == "55.6 rpm" for r in rows)


def test_lib_shows_drive_and_pin_positions(run, tmp_path):
    code, out, err = run(tmp_path, "lib", "sg90", json_mode=True)
    assert code == 0, err
    rows = [json.loads(x) for x in out]
    d = next(r for r in rows if r["_"] == "drive")
    assert d["stall_nm"] == 0.196 and d["kind"] == "datasheet" and "waveshare" in d["source"].lower()
    code, out, err = run(tmp_path, "lib", "esp32_cam", json_mode=True)
    assert code == 0, err
    pins = {r["name"]: r for r in map(json.loads, out) if r["_"] == "pin"}
    assert pins["5v_in"]["pos"] == [2.07, 2.54, 0.0] and pins["5v_in"]["pos_kind"] == "estimate"


def test_butter_robot_board_places_every_module_pin(run, tmp_path):
    """The example's camera, driver and edge sensor: each of their 29 pins a pad on the KiCad board, none unplaced."""
    import shutil
    from pathlib import Path
    proj = tmp_path / "butter_robot"
    shutil.copytree(Path(__file__).resolve().parents[1] / "examples" / "butter_robot", proj,
                    ignore=shutil.ignore_patterns("out", ".anyshape", "__pycache__"))
    code, out, err = run(proj, "wire", "board", "--kicad")
    assert code == 0, err
    row = next(x for x in out if "kicad_pcb" in x)
    n = sum(len(catalog.lookup(k)["pins"]) for k in MODULES)
    assert f"pads={n}" in row and "unplaced=" not in row, row


def test_motor_and_servo_pins_carry_their_stall_current():
    """A DC motor's or servo's supply pin takes what the drive block says it stalls at (a stepper's
    driver limits its coil current, so steppers are left out)."""
    low = []
    for key in catalog.keys():
        e = catalog.lookup(key)
        dv = e.get("drive") or {}
        if "stall_a" not in dv or "holding_nm" in dv:
            continue
        for name, pin in (e.get("pins") or {}).items():
            if pin.get("type") == "power_in" and float(pin.get("i_max") or 0) < float(dv["stall_a"]) - 1e-9:
                low.append((key, name, pin.get("i_max"), dv["stall_a"]))
    assert low == []
    assert catalog.lookup("actuator_50mm")["pins"]["mplus"]["i_max"] == 7.0
