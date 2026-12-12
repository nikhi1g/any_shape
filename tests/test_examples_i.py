"""The example gripper, driven only through its commands.

The example is copied to a temporary folder (nothing in `examples/` changes). It builds and checks with
no error and no warning (the printed parts pass the print checks), its bill is priced in full within its
budget, its four requirements pass, the jaws follow the one servo, the empty gripper sweeps its whole
range with no collision, a weaker servo fails the grip, and its report has no gap.
"""
from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

EX = Path(__file__).resolve().parents[1] / "examples"


def rows(out: list[str]) -> list[dict]:
    return [json.loads(line) for line in out if line.startswith("{")]


def ok(run, d, verb: str, *argv: str) -> list[dict]:
    code, out, err = run(d, verb, *argv, json_mode=True)
    assert code == 0, (verb, argv, err, out[-8:])
    return rows(out)


def gripper(tmp_path) -> Path:
    d = tmp_path / "gripper"
    shutil.copytree(EX / "gripper", d, ignore=shutil.ignore_patterns("out", ".anyshape", "__pycache__"))
    return d


def requirement(found: list[dict], name: str) -> dict:
    return next(r for r in found if r.get("code", "").startswith("requirement.") and name in r.get("msg", ""))


def test_gripper_checks_clean_is_within_budget_and_reports_no_gap(run, tmp_path):
    d = gripper(tmp_path)
    budget = json.loads((d / "anyshape.json").read_text())["budget_usd"]

    found = ok(run, d, "check")
    assert [r for r in found if r["_"] in ("error", "warn")] == [], found
    grip = requirement(found, "holds_the_can")
    # By hand: 0.9 x 0.5 x 1.079 N m / (2 x 0.010 m) = 24.3 N a finger; 2 x 0.3 x 24.3 / (0.3 x 9.81) = 4.95
    assert grip["code"] == "requirement.ok" and abs(float(grip["value"]) - 4.95) < 0.01, grip
    opens = requirement(found, "opens_60_mm")
    assert opens["code"] == "requirement.ok" and abs(float(opens["value"]) - 60.0) < 0.01, opens
    assert requirement(found, "pinion_and_racks_mesh")["code"] == "requirement.ok"
    finger = requirement(found, "fingers_take_the_squeeze")
    # By hand: 0.9 x 1.079 / 0.02 = 48.6 N at 37 mm on a 16 x 6 mm section: 18.7 MPa, 47 / 18.7 = 2.51
    assert finger["code"] == "requirement.ok" and abs(float(finger["value"]) - 2.51) < 0.01, finger

    total = [r for r in ok(run, d, "bom") if r["_"] == "total"][0]
    assert float(total["total"]) <= budget and "unknown" not in total, total

    rep = [r for r in ok(run, d, "report", "--no-pdf") if r["_"] == "report"][0]
    assert rep["gaps"] == 0 and rep["errors"] == 0, rep


def test_gripper_jaws_follow_the_servo_and_sweep_clear_when_empty(run, tmp_path):
    d = gripper(tmp_path)
    ok(run, d, "set", ".can=0")
    ok(run, d, "pose", "pinion=50")
    jaws = {r["path"]: r for r in ok(run, d, "sim", "joints") if r.get("path", "").startswith("jaw_")}
    assert set(jaws) == {"jaw_a", "jaw_b"}, jaws
    for r in jaws.values():  # 50 deg of a 10 mm pitch radius: 8.73 mm of each rack
        assert abs(float(r["value"]) - 50 * math.pi * 10 / 180) < 0.01, r
    sweep = [r for r in ok(run, d, "sim", "sweep", "pinion") if r.get("code") == "sim.sweep"][0]
    assert "clear 0 to 97.4 deg" in sweep["msg"] and "0 pairs collide" in sweep["msg"], sweep


def test_gripper_drops_the_can_with_a_micro_servo(run, tmp_path):
    d = gripper(tmp_path)
    src = (d / "design.py").read_text()
    (d / "design.py").write_text(src.replace('SERVO = "mg996r"', 'SERVO = "sg90"'))
    code, out, err = run(d, "check", "--only", "requirements", json_mode=True)
    assert code == 1, (code, err, out[-8:])
    assert requirement(rows(out), "holds_the_can")["code"] == "requirement.fail"


def test_p_integrate_the_sweep_grows_from_the_built_pose_itself(run, tmp_path):
    d = gripper(tmp_path)  # the can in the grip: check finds no clash at 77.35 deg, the nearest step is into it
    code, out, err = run(d, "sim", "sweep", "pinion", json_mode=True)
    found = rows(out)
    s = next(r for r in found if r.get("code") == "sim.sweep")
    assert "clear 77.35 to 97.4 deg" in s["msg"], out
    assert all("limit pinion to 77.35..97.4 deg" in r["hint"] for r in found if r.get("code") == "sim.clash"), out
