"""The example desk_lamp, driven only through its commands, and the agent tutorial built on it.

The example is copied to a temporary folder (nothing in `examples/` changes). It builds and checks
with no error and no warning, its bill is priced in full within its budget, its four requirements pass, two
fail when their cause is removed (the weight plate; a strip too long for USB), and its report has no
gap. The tutorial's token table adds up.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"


def rows(out: list[str]) -> list[dict]:
    return [json.loads(line) for line in out if line.startswith("{")]


def ok(run, d, verb: str, *argv: str) -> list[dict]:
    code, out, err = run(d, verb, *argv, json_mode=True)
    assert code == 0, (verb, argv, err, out[-8:])
    return rows(out)


def lamp(tmp_path) -> Path:
    d = tmp_path / "desk_lamp"
    shutil.copytree(EX / "desk_lamp", d, ignore=shutil.ignore_patterns("out", ".anyshape", "__pycache__"))
    return d


def failing(run, d) -> list[dict]:
    """`check --only requirements` that is expected to fail: exit 1 and the failing rows."""
    code, out, err = run(d, "check", "--only", "requirements", json_mode=True)
    assert code == 1, (code, err, out[-8:])
    return rows(out)


def requirement(found: list[dict], name: str) -> dict:
    return next(r for r in found if r.get("code", "").startswith("requirement.") and name in r.get("msg", ""))


def test_desk_lamp_checks_clean_is_within_budget_and_reports_no_gap(run, tmp_path):
    d = lamp(tmp_path)
    budget = json.loads((d / "anyshape.json").read_text())["budget_usd"]

    assert [r for r in ok(run, d, "build") if r["_"] == "error"] == []
    found = ok(run, d, "check")
    assert [r for r in found if r["_"] in ("error", "warn")] == [], found
    assert requirement(found, "does_not_tip_with_the_arm_level")["code"] == "requirement.ok"
    assert requirement(found, "led_current_within_usb")["code"] == "requirement.ok"
    assert requirement(found, "post_holds_the_press")["code"] == "requirement.ok"
    hinge = requirement(found, "hinge_holds_the_arm")
    assert hinge["code"] == "requirement.ok" and 0.03 < float(hinge["value"]) < 0.06, hinge  # 0.044 N m by hand

    bill = ok(run, d, "bom")
    total = [r for r in bill if r["_"] == "total"][0]
    assert float(total["total"]) <= budget and "unknown" not in total, total
    dowels = [r for r in bill if r.get("key") == "design:dowel"]
    assert len(dowels) == 1 and dowels[0]["qty"] == 1, dowels  # post and arm cut from one 36 in dowel

    sweep = [r for r in ok(run, d, "sim", "sweep", "arm") if r.get("code") == "sim.sweep"][0]
    assert "clear 0 to 60 deg" in sweep["msg"] and "0 pairs collide" in sweep["msg"], sweep  # the whole tilt

    rep = [r for r in ok(run, d, "report", "--no-pdf") if r["_"] == "report"][0]
    assert rep["gaps"] == 0 and rep["errors"] == 0, rep


def test_desk_lamp_tips_without_its_weight(run, tmp_path):
    d = lamp(tmp_path)
    ok(run, d, "set", ".plate=0")
    found = failing(run, d)
    assert requirement(found, "does_not_tip_with_the_arm_level")["code"] == "requirement.fail", found


def test_desk_lamp_refuses_a_strip_over_the_usb_limit(run, tmp_path):
    d = lamp(tmp_path)
    ok(run, d, "set", "arm.strip=400")  # 400 mm at 6 W/m and 5 V: 480 mA, over 500 mA / 1.2
    found = failing(run, d)
    r = requirement(found, "led_current_within_usb")
    assert r["code"] == "requirement.fail" and abs(float(r["value"]) - 0.48) < 1e-6, r


def test_tutorial_token_table_adds_up():
    text = (ROOT / "docs" / "tutorial_agent.md").read_text()
    steps = [int(m.replace(",", "")) for m in re.findall(r"^\| \d+ \| .* \| ([\d,]+) \|$", text, re.M)]
    total = re.search(r"^\| \| \*\*Total\*\* \| \*\*([\d,]+)\*\* \|$", text, re.M)
    assert steps and total and sum(steps) == int(total.group(1).replace(",", "")), (steps, total)
    for verb in ("guide --short", "new desk_lamp", "check", "bom", "source add", "draw --all",
                 "make --package", "report", "open --sheet"):
        assert f"anyshape {verb}" in text, verb
