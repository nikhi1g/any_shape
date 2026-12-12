"""The examples glider and laundry_arm, driven only through their commands, as a user's agent would.

Each test copies one example to a temporary folder (so nothing in `examples/` changes), runs the
verbs, and asserts what the design promises: its requirements hold in every saved config, its
wiring passes, and a requirement fails when the design is broken on purpose.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

EX = Path(__file__).resolve().parents[1] / "examples"
GLIDER = {"under_250_g", "balanced_at_quarter_chord", "stalls_slow_enough_to_hand_launch", "thrust_climbs",
          "surfaces_sweep_clear", "within_budget"}
ARM = {"reaches_sock_and_basket", "servos_hold_the_arm_out_level", "stands_with_the_arm_out", "within_budget"}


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
    assert code == 0, (verb, argv, err, out[-5:])
    return rows(out)


def check(run, d, *only: str) -> tuple[int, list[dict]]:
    code, out, _ = run(d, "check", "--only", ",".join(only), json_mode=True)
    return code, [r for r in rows(out) if r.get("_") in ("error", "warn", "info")]


def verdicts(findings: list[dict]) -> dict:
    return {f["msg"].split(":", 1)[0]: f["code"] for f in findings if str(f.get("code", "")).startswith("requirement.")}


def msg(findings: list[dict], name: str) -> str:
    return next(f["msg"] for f in findings if f["msg"].startswith(name + ":"))


# -- glider --------------------------------------------------------------------------------------
@pytest.mark.parametrize("config", ["base", "carbon_gear_servos", "span_900"])
def test_glider_requirements_hold_in_every_config(run, example, config):
    d = example("glider")
    ok(run, d, "config", "load", config)
    code, fs = check(run, d, "requirements", "clash", "electrical", "budget")
    assert verdicts(fs) == {k: "requirement.ok" for k in GLIDER}, fs
    assert code == 0, [f for f in fs if f["_"] == "error"]


def test_glider_numbers_are_the_physics(run, example):
    "Wing loading and stall speed follow W/S and sqrt(2W / (rho S CL)) from the computed mass."
    d = example("glider")
    _, fs = check(run, d, "requirements")
    m = float(msg(fs, "under_250_g").split()[1])
    assert 150 < m <= 250
    s = 0.8 * 0.15
    words = msg(fs, "stalls_slow_enough_to_hand_launch").replace(",", "").split()
    wl, v = float(words[words.index("loading") + 1]), float(words[words.index("stall") + 1])
    assert wl == pytest.approx(m / (s * 100), rel=0.01)
    assert v == pytest.approx((2 * m / 1000 * 9.80665 / (1.225 * s * 0.8)) ** 0.5, rel=0.01)


def test_glider_wiring_passes_wire_check(run, example):
    d = example("glider")
    code, out, err = run(d, "wire", "check", json_mode=True)
    assert code == 0, err
    assert not [r for r in rows(out) if r.get("_") == "error"]
    summary = next(r for r in rows(out) if r.get("_") == "summary")
    assert int(summary["errors"]) == 0 and int(summary["nets"]) >= 8, summary


def test_glider_surfaces_sweep_and_hold_a_pose(run, example):
    d = example("glider")
    sweep = ok(run, d, "sim", "sweep", "elevator", "rudder", "--steps", "12")
    assert {r["path"] for r in sweep if r.get("code") == "sim.sweep"} == {"elevator", "rudder"}
    assert all("0 pairs collide" in r["msg"] for r in sweep if r.get("code") == "sim.sweep")
    ok(run, d, "pose", "elevator=25", "rudder=-25")
    code, fs = check(run, d, "clash")
    assert code == 0, fs


def test_glider_foam_parts_export_as_flat_patterns(run, example):
    d = example("glider")
    for p in ("wing_r", "stab", "fin", "elevator", "rudder"):
        files = [r for r in ok(run, d, "export", p, "--dxf") if r.get("_") == "file"]
        assert files and (d / files[0]["file"]).stat().st_size > 1000, p


def test_glider_tail_heavy_fails_the_balance(run, example):
    d = example("glider")
    ok(run, d, "set", "wing_x=125")  # the wing forward: the centre of mass falls behind 30 % chord
    code, fs = check(run, d, "requirements")
    assert verdicts(fs)["balanced_at_quarter_chord"] == "requirement.fail", fs
    assert code == 1


def test_glider_metal_gear_servos_break_the_budget(run, example):
    d = example("glider")
    ok(run, d, "swap", "servo_elev", "mg90s")
    ok(run, d, "swap", "servo_rud", "mg90s")
    _, fs = check(run, d, "requirements")
    assert verdicts(fs)["within_budget"] == "requirement.fail", fs


# -- laundry_arm ---------------------------------------------------------------------------------
@pytest.mark.parametrize("config", ["base", "pick", "drop", "elbow_ds3218", "sock_further"])
def test_arm_requirements_hold_in_every_config(run, example, config):
    d = example("laundry_arm")
    ok(run, d, "config", "load", config)
    code, fs = check(run, d, "requirements", "clash", "electrical", "budget")
    assert verdicts(fs) == {k: "requirement.ok" for k in ARM}, fs
    assert code == 0, [f for f in fs if f["_"] == "error"]


@pytest.mark.parametrize("target,config", [("560,120,42", "pick"), ("560,-300,400", "drop")])
def test_arm_ik_solution_is_the_saved_pose(run, example, target, config):
    """`sim ik` reaches the target, and the saved config puts the jaws there (measured)."""
    d = example("laundry_arm")
    r = ok(run, d, "sim", "ik", "hand:grip", target)
    ik = next(x for x in r if x.get("_") == "ik")
    assert ik["reached"] in (True, "true")
    ok(run, d, "config", "load", config)
    from anyshape.project import Project
    poses = Project.load(d).data["pose"]
    for p in (x for x in r if x.get("_") == "pose"):
        assert float(poses[p["path"]]) == pytest.approx(float(p["value"]), abs=0.01), p


def test_arm_reach_covers_both_targets(run, example):
    d = example("laundry_arm")
    r = ok(run, d, "sim", "reach", "hand:grip")[0]
    o = [float(x) for x in r["origin"]] if isinstance(r["origin"], list) else [float(x) for x in str(r["origin"]).split(",")]
    for t in ((560, 120, 42), (560, -300, 400)):
        dist = sum((a - b) ** 2 for a, b in zip(t, o)) ** 0.5
        assert dist < float(r["max_mm"]), (t, r)


def test_arm_every_joint_sweeps_clear(run, example):
    "Each joint, the others at zero, moves through its whole range touching nothing: table, floor or itself."
    d = example("laundry_arm")
    r = [x for x in ok(run, d, "sim", "sweep", "--steps", "24") if x.get("code") == "sim.sweep"]
    assert {x["path"] for x in r} == {"turret", "upper", "fore", "hand", "finger"}
    assert all("0 pairs collide" in x["msg"] for x in r), r


def test_arm_taller_table_misses_the_sock(run, example):
    "A 450 mm table puts the floor out of reach within the shoulder's clear range: the limit of this arm."
    d = example("laundry_arm")
    ok(run, d, "set", "table_h=450")
    _, fs = check(run, d, "requirements")
    assert verdicts(fs)["reaches_sock_and_basket"] == "requirement.fail", fs
    assert "sock missed" in msg(fs, "reaches_sock_and_basket")


def test_arm_servos_drive_it_at_its_speeds(run, example):
    "The dynamic sim moves each joint through its range at its rated speed: every servo keeps up, factor 1.5."
    d = example("laundry_arm")
    j = [x for x in ok(run, d, "sim", "motors") if x.get("_") == "joint"]
    assert {x["path"] for x in j} == {"turret", "upper", "fore", "hand", "finger"}
    assert all(x["ok"] in (True, "true") for x in j), j


def test_arm_weak_shoulder_servo_fails_torque(run, example):
    d = example("laundry_arm")
    ok(run, d, "swap", "shoulder_servo", "mg996r")  # 1.079 N m against about 1.23 needed level
    code, fs = check(run, d, "requirements")
    assert verdicts(fs)["servos_hold_the_arm_out_level"] == "requirement.fail", fs
    assert "shoulder_servo" in msg(fs, "servos_hold_the_arm_out_level")


def test_arm_tips_without_its_ballast(run, example):
    d = example("laundry_arm")
    src = (d / "design.py").read_text()
    assert "mass_g=1206" in src
    (d / "design.py").write_text(src.replace("mass_g=1206", "mass_g=300"))  # a light plate, not the steel one
    _, fs = check(run, d, "requirements")
    assert verdicts(fs)["stands_with_the_arm_out"] == "requirement.fail", fs


@pytest.mark.parametrize("name", ["glider", "laundry_arm"])
def test_report_has_no_gaps(run, example, name):
    d = example(name)
    r = ok(run, d, "report")
    head = next(x for x in r if x.get("_") == "report")
    assert int(head["gaps"]) == 0 and int(head["errors"]) == 0, r
