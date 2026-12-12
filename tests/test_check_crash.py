"""A check that crashes must fail the command even if every other check passes."""
import json

import pytest

from anyshape import check
from anyshape.model import Finding


@pytest.mark.parametrize("failure", [ValueError("bad clearance"), SystemExit(3), AttributeError("bad node")])
def test_crash_fails_without_stopping_other_checks(make_project, run, monkeypatch, failure):
    def crash(design):
        raise failure

    def after(design):
        return Finding("info", "test.ran", "", "still ran")

    monkeypatch.setattr(check, "load", {"safety": crash, "budget": after}.__getitem__)
    status, out, err = run(make_project(), "check", "--only", "safety,budget", json_mode=True)
    assert status == 1 and not err
    error, ran, summary = map(json.loads, out)
    assert error["_"] == "error" and error["code"] == "check.crashed"
    assert error["msg"] == f"safety: {type(failure).__name__}: {failure}"
    assert "check --only safety" in error["hint"]
    assert ran["code"] == "test.ran"
    assert summary["errors"] == 1 and summary["warns"] == 0 and not summary.get("unavailable")


def test_missing_module_is_still_a_warning(make_project, run, monkeypatch):
    monkeypatch.setitem(check.REGISTRY, "extra", "anyshape.missing_tool:check")
    status, out, err = run(make_project(), "check", "--only", "extra", json_mode=True)
    warning, summary = map(json.loads, out)
    assert status == 0 and not err
    assert warning["_"] == "warn" and warning["code"] == "check.unavailable"
    assert summary["unavailable"] == summary["warns"] == 1 and summary["errors"] == 0


def test_crash_explanation(tmp_path, run):
    status, out, err = run(tmp_path, "check", "--explain", "check.crashed", json_mode=True)
    assert status == 0 and not err
    row = json.loads(out[0])
    assert row["name"] == "check.crashed" and row["severity"] == "error" and row["means"]


def test_part_sheet_never_counts_a_crashed_check_as_passing():
    from anyshape.report.spec import _checks
    findings = {"safety": [Finding("error", "check.crashed", "", "safety: ValueError: bad joint")],
                "budget": [Finding("warn", "check.unavailable", "", "missing module")],
                "clash": []}
    rows, passed = _checks({"by_check": findings}, ["arm/link"])
    assert passed == ["clash"]
    assert ["safety", "fails", "check.crashed: safety: ValueError: bad joint"] in rows


@pytest.mark.parametrize("fn", ["_pinch", "_energy"])
def test_partial_safety_crash_preserves_other_results(monkeypatch, fn):
    from anyshape.check import safety
    from anyshape.model import Design, Node

    def fail(design):
        raise RuntimeError("missing geometry")

    monkeypatch.setattr(safety, fn, fail)
    part = Node("lipo", "lipo", "bought", shape_key="battery")
    design = Design(None, Node("", "test", "assembly", children=[part]))
    results = check.run(design, only="safety")
    assert any(f.code == "safety.lithium" for f in results)
    assert any(f.code == "check.crashed" and f.severity == "error"
               and "RuntimeError: missing geometry" in f.msg for f in results)


@pytest.mark.parametrize("check_name, target, code", [
    ("mesh", "anyshape.fab.mesh.of_shape", "mesh.skipped"),
    ("printability", "anyshape.fab.checks.hole_edges", "print.skipped"),
    ("stability", "anyshape.sim.statics.stance", "stability.skipped"),
    ("stability", "anyshape.sim.statics.bodies", "stability.skipped")])
def test_a_calculation_that_fails_is_never_hidden(tmp_path, run, monkeypatch, check_name, target, code):
    """These were `info` rows, which a full run does not print: the part passed untested."""
    pytest.importorskip("build123d")
    import importlib

    def fail(*a, **k):
        raise RuntimeError("native library failed")

    status, _, err = run(tmp_path, "new", "p", "--from", "assembly")
    assert status == 0, err
    mod, name = target.rsplit(".", 1)
    monkeypatch.setattr(importlib.import_module(mod), name, fail)
    status, out, _ = run(tmp_path / "p", "check", "--only", check_name, json_mode=True)
    rows = [json.loads(x) for x in out]
    bad = [r for r in rows if r.get("code") == code]
    assert status == 1 and bad and {r["_"] for r in bad} == {"error"}
    assert "native library failed" in bad[0]["msg"] and check_name in bad[0]["hint"]


def test_a_part_that_cannot_be_placed_does_not_vanish_from_the_weight(monkeypatch):
    bd = pytest.importorskip("build123d")
    from anyshape.model import Design
    d = Design.of({"base": bd.Box(50, 50, 10), "mast": bd.Box(5, 5, 400)}, name="d")
    place = d.world_shape
    monkeypatch.setattr(d, "world_shape",
                        lambda n: place(n) if n.path != "mast" else (_ for _ in ()).throw(RuntimeError("no placement")))
    rows = check.run(d, only="stability")
    assert [(r.severity, r.code) for r in rows] == [("error", "stability.skipped")] and "no placement" in rows[0].msg


def test_nothing_to_weigh_is_not_a_failure():
    from anyshape.model import Design, Node
    d = Design(None, Node("", "d", "assembly"), None)
    assert not [r for r in check.run(d, only="stability") if r.severity == "error"]
