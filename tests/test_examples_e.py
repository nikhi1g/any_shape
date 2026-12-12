"""The example butter_robot, driven only through its commands.

The test copies the example to a temporary folder (nothing in `examples/` changes) and runs the verbs
an agent would: it builds and checks with no error, its parts list totals within the budget in its
`anyshape.json`, and its report has no gap.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

EX = Path(__file__).resolve().parents[1] / "examples"


def rows(out: list[str]) -> list[dict]:
    return [json.loads(line) for line in out if line.startswith("{")]


def ok(run, d, verb: str, *argv: str) -> list[dict]:
    code, out, err = run(d, verb, *argv, json_mode=True)
    assert code == 0, (verb, argv, err, out[-8:])
    return rows(out)


def test_butter_robot_builds_checks_is_within_budget_and_reports_no_gap(run, tmp_path):
    d = tmp_path / "butter_robot"
    shutil.copytree(EX / "butter_robot", d, ignore=shutil.ignore_patterns("out", ".anyshape", "__pycache__"))
    budget = json.loads((d / "anyshape.json").read_text())["budget_usd"]

    assert [r for r in ok(run, d, "build") if r["_"] == "error"] == []
    assert [r for r in ok(run, d, "check") if r["_"] == "error"] == []

    total = [r for r in ok(run, d, "bom") if r["_"] == "total"][0]
    assert float(total["total"]) <= budget and "unknown" not in total, total

    rep = [r for r in ok(run, d, "report", "--no-pdf") if r["_"] == "report"][0]
    assert rep["gaps"] == 0 and rep["errors"] == 0, rep
