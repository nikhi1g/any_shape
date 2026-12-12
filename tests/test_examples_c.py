"""The examples rc_car and sensor_board, driven only through their commands.

Each test copies one example to a temporary folder (nothing in `examples/` changes), runs the verbs
an agent would, and asserts what the design promises: the car steers lock to lock clear, its
motors are sized, its wiring is clean and it drives over the lip ahead of it; the board is
40 x 30 mm with clean nets and a price from `make`, and its case clears it.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

EX = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def example(tmp_path):
    def copy(name: str) -> Path:
        dst = tmp_path / name
        shutil.copytree(EX / name, dst, ignore=shutil.ignore_patterns("out", ".anyshape", "__pycache__"))
        return dst
    return copy


def rows(out: list[str]) -> list[dict]:
    return [json.loads(line) for line in out if line.startswith("{")]


def ok(run, d, verb: str, *argv: str) -> list[dict]:
    code, out, err = run(d, verb, *argv, json_mode=True)
    assert code == 0, (verb, argv, err, out[-8:])
    return rows(out)


def verdicts(found: list[dict]) -> dict:
    return {f["msg"].split(":", 1)[0]: f["code"] for f in found if str(f.get("code", "")).startswith("requirement.")}


def test_rc_car_steers_clear_is_wired_clean_and_climbs_the_kerb(run, example):
    d = example("rc_car")
    found = ok(run, d, "check")
    assert [f for f in found if f["_"] in ("error", "warn") and not f.get("code", "").startswith("safety.")] == []
    v = verdicts(found)
    assert v == {"steering_sweeps_clear": "requirement.ok", "drives_over_the_kerb": "requirement.ok",
                 "within_budget": "requirement.ok"}, v

    joints = {r["path"]: r for r in ok(run, d, "sim", "joints") if r["_"] == "joint"}
    assert joints["steering/arm"]["drive"] == "motor"
    for p in ("steering/knuckle_l", "steering/knuckle_r", "steering/tie_rod"):
        assert joints[p]["drive"] == "coupled" and joints[p]["leader"] == "steering/arm"
    assert {joints[p]["drive"] for p in ("wheel_rl", "wheel_rr")} == {"wheel"}

    sweep = ok(run, d, "sim", "sweep", "steering/arm")
    assert "clear -20 to 20 deg" in sweep[-1]["msg"]

    code, out, err = run(d, "wire", "check", json_mode=True)
    assert code == 0 and [r for r in rows(out) if r["_"] in ("error", "warn")] == [], out

    drive = [r for r in ok(run, d, "sim", "drive", "--seconds", "3") if r["_"] == "drive"][0]
    assert drive["distance_mm"] > 160 + 150 + 50 and drive["tipped"] is False

    total = [r for r in ok(run, d, "bom") if r["_"] == "total"][0]
    assert float(total["total"]) <= 150 and "unknown" not in total

    rep = [r for r in ok(run, d, "report") if r["_"] == "report"][0]
    assert rep["gaps"] == 0 and rep["errors"] == 0


def test_rc_car_drive_motor_is_sized_by_calc(run, example):
    d = example("rc_car")
    need = ok(run, d, "calc", "wheel_drive", "m=0.4", "slope=10", "r=32.5", "crr=0.03", "a=0.5", "v=0.8",
              "n_driven=2", "driven_load=0.55", "mu=0.8")[0]
    assert need["slips"] is False and need["T_wheel"] < 0.078 / 3  # under a third of the TT stall torque
    at = ok(run, d, "calc", "motor_torque_speed", f"T={need['T_wheel'] * 1.2:.4f}", "T_stall=0.078", "n0=250",
            "V=6", "I_stall=1.5", "I0=0.15")[0]
    assert at["load_fraction"] < 0.5 and at["current"] < 1.5  # the L298N channel carries 2 A
    up = [r for r in ok(run, d, "set", ".kerb_mm=0") + ok(run, d, "sim", "drive", "--seconds", "3", "--slope", "10")
          if r["_"] == "drive"][0]
    assert up["distance_mm"] > 1000 and up["slip"] < 0.3 and up["tipped"] is False  # the sim agrees with calc


def test_rc_car_steering_follows_one_servo(run, example):
    d = example("rc_car")
    ok(run, d, "pose", "steering/arm=15")
    tree = {r["path"]: r for r in ok(run, d, "sim", "joints") if r["_"] == "joint"}
    assert tree["steering/knuckle_l"]["value"] == pytest.approx(15)
    assert tree["steering/tie_rod"]["value"] == pytest.approx(-15)
    clamp = ok(run, d, "pose", "steering/arm=40")[0]
    assert clamp["value"] == 20 and clamp["clamped"] is True  # the lock, not the servo's travel


def test_sensor_board_is_40_by_30_priced_and_its_case_clears_it(run, example):
    d = example("sensor_board")
    found = ok(run, d, "check")
    assert [f for f in found if f["_"] == "error"] == []
    v = verdicts(found)
    assert set(v.values()) == {"requirement.ok"} and len(v) == 4, v

    board = [r for r in ok(run, d, "measure", "board") if r["_"] == "measure"][0]
    assert board["size"][:2] == pytest.approx([40, 30], abs=0.01)

    code, out, err = run(d, "wire", "check", json_mode=True)
    assert code == 0 and [r for r in rows(out) if r["_"] in ("error", "warn")] == [], out
    net = [r for r in ok(run, d, "wire", "kicad") if r["_"] == "file"][0]
    assert net["nets"] == 5 and (d / net["path"]).read_text().count("(net ") == 5

    made = [r for r in ok(run, d, "make", "board") if r["_"] == "make"][0]
    assert made["process"] == "pcb" and 0 < made["usd"] < 20

    lid = ok(run, d, "sim", "sweep", "lid")
    assert "0 pairs collide" in lid[-1]["msg"]

    on = ok(run, d, "wire", "board", "--on", "board")
    assert {r["path"]: r["on"] for r in on if r["_"] == "module"} == {"mcu": "yes", "imu": "yes", "temp": "yes"}

    bom = ok(run, d, "bom")
    total = [r for r in bom if r["_"] == "total"][0]
    assert float(total["total"]) <= 40 and "unknown" not in total
    assert not [r for r in bom if r["_"] == "wire" or str(r.get("key", "")).startswith("jst")]  # traces, not a harness

    rep = [r for r in ok(run, d, "report") if r["_"] == "report"][0]
    assert rep["gaps"] == 0 and rep["errors"] == 0


def test_rc_car_chassis_slices_and_fits_the_printer(run, example):
    d = example("rc_car")
    p = [r for r in ok(run, d, "print", "chassis") if r["_"] == "print"][0]
    assert p["fits"] is True and 10 < p["g"] < 60  # one piece, sliced: 28 g, 2.9 h on 2026-12-12
    assert (d / "out" / "print" / "rc_car-chassis.gcode").exists()


def test_rc_car_cannot_climb_a_real_kerb(run, example):
    "A 15 mm lip is what it climbs; a 100 mm street kerb, three wheel radii, stops it."
    d = example("rc_car")
    ok(run, d, "set", ".kerb_mm=100")
    drive = [r for r in ok(run, d, "sim", "drive", "--seconds", "3") if r["_"] == "drive"][0]
    assert drive["distance_mm"] < 160 and drive["tipped"] is False

def test_rc_car_stops_at_a_step_above_its_wheel_radius(run, example):
    "40 mm is above the 32.5 mm wheel radius: the wheels spin at the step, the car does not climb it."
    d = example("rc_car")
    ok(run, d, "set", ".kerb_mm=40")
    drive = [r for r in ok(run, d, "sim", "drive", "--seconds", "3") if r["_"] == "drive"][0]
    assert drive["distance_mm"] < 250 and drive["slip"] > 0.5 and drive["tipped"] is False, drive
