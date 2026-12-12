"""check.run, the registry, the command, params and requirements. No geometry kernel needed."""
import json

import pytest

from anyshape import check
from anyshape.api import requirement
from anyshape.context import Ctx, Host
from anyshape.model import Design, Finding, Node
from anyshape.project import Project


def flat(project=None, findings=(), requirements=(), nodes=()):
    root = Node("", "d", "assembly", children=list(nodes))
    return Design(project, root, findings=list(findings), requirements=list(requirements))


def codes(fs):
    return [(f.severity, f.code) for f in fs]


# -- run and the registry ------------------------------------------------------------------
@pytest.fixture
def fake(monkeypatch):
    """A module `fake_checks` holding this file's helper checks."""
    import sys
    import types
    m = types.ModuleType("fake_checks")
    m._boom, m._mix = _boom, _mix
    monkeypatch.setitem(sys.modules, "fake_checks", m)
    return m


def test_missing_check_warns_and_raising_check_fails(monkeypatch, fake):
    monkeypatch.setitem(check.REGISTRY, "ghost", "anyshape.nothing_here:fn")
    monkeypatch.setitem(check.REGISTRY, "boom", "fake_checks:_boom")
    fs = check.run(flat(), only=["ghost", "boom"])
    assert codes(fs) == [("error", "check.crashed"), ("warn", "check.unavailable")]
    assert "boom: ZeroDivisionError" in fs[0].msg and "ghost" in fs[1].msg


def _boom(design):
    return 1 / 0


def test_unknown_name_is_usage_error():
    with pytest.raises(ValueError, match="clash"):
        check.run(flat(), only="clsah")


def test_sorted_by_severity(monkeypatch, fake):
    monkeypatch.setitem(check.REGISTRY, "mix", "fake_checks:_mix")
    fs = check.run(flat(), only="mix")
    assert [f.severity for f in fs] == ["error", "warn", "info"]


def _mix(design):
    return [Finding("info", "x.c"), {"severity": "error", "code": "x.a"}, Finding("warn", "x.b")]


def test_registry_names_every_contract_check():
    refs = set(check.REGISTRY.values())
    for ref in ("anyshape.bom.checks:budget", "anyshape.bom.checks:sourcing", "anyshape.fab.checks:printability",
                "anyshape.fab.checks:dfm", "anyshape.sim.checks:stability", "anyshape.elec.checks:electrical",
                "anyshape.sim.dynamics:edge"):
        assert ref in refs


def test_run_all_never_raises_on_empty_design():
    fs = check.run(flat())
    assert all(isinstance(f, Finding) for f in fs)
    assert not [f for f in fs if f.severity == "error"]


# -- build and params ----------------------------------------------------------------------
def test_build_errors_pass_through_and_params_are_split():
    fs = [Finding("error", "build.error", "arm", "design.py:12 boom"),
          Finding("warn", "params.stale", "", "nope: no such parameter"),
          Finding("warn", "joint.limit", "arm", "clamped")]
    d = flat(findings=fs)
    assert codes(check.run(d, only="build")) == [("error", "build.error")]
    assert codes(check.run(d, only="params")) == [("warn", "params.stale")]


def test_params_finds_stale_set_swap_and_pose(tmp_path):
    p = Project(tmp_path, {"set": {"base.width": 3, "ghost.x": 1, "base.nope": 2},
                           "swap": {"ghost": "design:x"}, "pose": {"base": 10, "gone": 5}})
    base = Node("base", "base", "made", params={"width": 1}, param_spec=[{"name": "width"}])
    fs = check.run(flat(project=p, nodes=[base]), only="params")
    msgs = " | ".join(f.msg for f in fs)
    assert len(fs) == 5, msgs
    assert all(f.code == "params.stale" and f.hint for f in fs)
    assert "base.nope" in msgs and "ghost.x" in msgs and "swap ghost" in msgs and "no moving joint" in msgs


def test_params_does_not_repeat_the_evaluators_finding(tmp_path):
    p = Project(tmp_path, {"set": {"ghost.x": 1}})
    d = flat(project=p, findings=[Finding("warn", "params.stale", "ghost", "x: no node")])
    assert len(check.run(d, only="params")) == 1


# -- requirements --------------------------------------------------------------------------
@pytest.mark.parametrize("ret,want", [
    (True, [("info", "requirement.ok")]),
    (None, [("info", "requirement.ok")]),
    (False, [("error", "requirement.fail")]),
    ("too heavy", [("error", "requirement.fail")]),
    ((True, "fine"), [("info", "requirement.ok")]),
    ((False, "tips at 9 deg"), [("error", "requirement.fail")]),
    (Finding("warn", "req.custom"), [("warn", "req.custom")]),
    ([Finding("error", "req.a"), Finding("info", "req.b")], [("error", "req.a"), ("info", "req.b")]),
    ([], [("info", "requirement.ok")]),
    (3.5, [("error", "requirement.error")]),
])
def test_requirement_return_forms(ret, want):
    @requirement
    def holds(design):
        "Stays upright on a 10 degree slope."
        return ret
    assert codes(check.run(flat(requirements=[holds]), only="requirements")) == want


@pytest.mark.parametrize("ret,kind", [
    ((True, "needs 9.1 N m a wheel of 25.0 N m (E)"), "estimate"),
    ((True, "base 67.8 kg (estimate)"), "estimate"),
    ((False, "an estimated 30 N short"), "estimate"),
    ("tips at 9 deg (estimate)", "estimate"),
    ((True, "18.6 mm between discs"), "computed"),
    ((True, "the estimator converges"), "computed"),
])
def test_h_research_a_result_on_an_estimate_is_an_estimate(ret, kind):
    """The weakest kind of a result's inputs is its kind: a requirement whose own message marks a
    number as an estimate is not reported as computed."""
    @requirement
    def holds(design):
        return ret
    (f,) = check.run(flat(requirements=[holds]), only="requirements")
    assert f.kind == kind


def test_requirement_message_and_exception():
    @requirement(name="climbs_kerb")
    def r1(design):
        return False, "needs 120 mm, has 80 mm"

    @requirement
    def r2(design):
        return {}["missing"]

    def r3(design):  # a plain function works too
        yield Finding("info", "req.gen")

    fs = check.run(flat(requirements=[r1, r2, r3]), only="requirements")
    by = {f.code: f for f in fs}
    assert by["requirement.fail"].msg == "climbs_kerb: needs 120 mm, has 80 mm"
    assert "r2: raised KeyError" in by["requirement.error"].msg and "test_check.py:" in by["requirement.error"].msg
    assert "req.gen" in by


# -- the command ---------------------------------------------------------------------------
class FixedHost(Host):
    def __init__(self, design):
        self.d = design

    def design(self, project):
        return self.d


def run_cmd(tmp_path, design, *argv, json_mode=False):
    from anyshape.commands import check as cmd
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "t"}))
    out, err = [], []
    ctx = Ctx(FixedHost(design), str(tmp_path), json_mode, out.append, err.append)
    return cmd.run(list(argv), ctx), out, err


def test_summary_counts_the_checks_that_did_not_run(tmp_path, monkeypatch, fake):
    monkeypatch.setattr(check, "REGISTRY", {"boom": "fake_checks:_boom", "ghost": "anyshape.nothing_here:fn",
                                            "params": "anyshape.check.params:params"})
    code, out, _ = run_cmd(tmp_path, flat())
    assert code == 1 and [o.split()[0] for o in out] == ["error", "warn", "summary"], out
    assert out[-1].startswith("summary errors=1 warns=1 infos=0 unavailable=1 checks=3"), out[-1]
    code, out, _ = run_cmd(tmp_path, flat(), "--only", "params")
    assert "unavailable" not in out[-1], out[-1]  # every check ran: nothing to count


def test_command_rows_summary_and_exit(tmp_path):
    d = flat(findings=[Finding("warn", "params.stale", "a", "x"), Finding("error", "build.error", "b", "y")])
    code, out, _ = run_cmd(tmp_path, d, "--only", "build,params")
    assert code == 1
    assert out[0].startswith("error code=build.error") and out[1].startswith("warn code=params.stale")
    assert out[-1].startswith("summary errors=1 warns=1 infos=0 checks=2")


def test_command_ok_json_and_usage(tmp_path):
    code, out, _ = run_cmd(tmp_path, flat(), "--only=params", json_mode=True)
    assert code == 0 and json.loads(out[-1])["_"] == "summary"
    code, _, err = run_cmd(tmp_path, flat(), "--only", "nope")
    assert code == 2 and "usage" in err[0]
    code, out, _ = run_cmd(tmp_path, flat(), "--list")
    rows = [ln for ln in out if ln.startswith("check ")]
    assert code == 0 and len(rows) == len(check.REGISTRY)
    listed = [ln.split()[1] for ln in out if ln.startswith("code ")]  # every code a finding carries, once
    assert len(listed) == len(set(listed)) > 80
    assert any(ln.startswith("code name=clash.overlap severity=error in=check/clash.py means=") for ln in out)
    assert "name=check.unavailable" in " ".join(listed)
    from anyshape.commands import check as cmd
    assert cmd.HELP


def test_every_code_says_what_it_means_and_explain_prints_one(tmp_path):
    """Each code `check --list` prints has one line of meaning in check/meanings.py, and no line
    outlives its code."""
    from anyshape.check.meanings import MEANS
    codes = check.codes()
    assert not [c for c, r in codes.items() if not r["means"]], "codes with no meaning"
    assert set(MEANS) == set(codes), set(MEANS) ^ set(codes)
    assert all("\n" not in m and len(m) <= 110 for m in MEANS.values())
    code, out, _ = run_cmd(tmp_path, flat(), "--explain", "clash.overlap")
    assert code == 0 and len(out) == 1 and out[0].startswith("code name=clash.overlap") and "share volume" in out[0]
    code, _, err = run_cmd(tmp_path, flat(), "--explain", "clash.overlp")
    assert code == 2 and "did you mean clash.overlap" in err[0]


def test_help_names_every_check_and_every_own_check_says_its_method():
    from anyshape.commands import check as cmd
    for name in check.REGISTRY:
        assert name in cmd.HELP, name
    for name in ("build", "params", "requirements", "joints", "clash", "clearance"):
        doc = (check.load(name).__doc__ or "").strip()
        assert doc and len(doc.splitlines()[0]) > 20, name  # the report quotes the first line


def test_requirement_without_doc_says_its_name_once():
    @requirement
    def holds_a_roll(design):
        return None
    fs = check.run(flat(requirements=[holds_a_roll]), only="requirements")
    assert fs[0].msg == "holds_a_roll"


def _chatty(design):
    return ([Finding("info", f"x.note{i}") for i in range(20)]
            + [Finding("info", "requirement.ok", "", "holds"), Finding("info", "check.unavailable", "", "y"),
               Finding("info", "elec.capped", "m", "cap the duty at 90 %"), Finding("warn", "x.w")])


def test_full_run_hides_plain_infos_and_says_how_many(tmp_path, monkeypatch, fake):
    fake._chatty = _chatty
    monkeypatch.setattr(check, "REGISTRY", {"chatty": "fake_checks:_chatty"})
    code, out, _ = run_cmd(tmp_path, flat())
    assert code == 0 and len(out) == 5, out
    assert [o.split()[0] for o in out] == ["warn", "info", "info", "info", "summary"]
    assert "hidden=" in out[-1] and "20" in out[-1] and "--all" in out[-1] and "infos=23" in out[-1]
    for argv in (["--all"], ["--only", "chatty"]):
        code, out, _ = run_cmd(tmp_path, flat(), *argv)
        assert len(out) == 25 and "hidden" not in out[-1], argv


def test_params_says_nothing_the_evaluator_said(tmp_path):
    p = Project(tmp_path, {"swap": {"ghost": "design:x"}, "pose": {"base": 10, "gone": 5}})
    base = Node("base", "base", "made")
    ev = [Finding("warn", "pose.stale", "base", "pose base: the node is fixed"),
          Finding("warn", "pose.stale", "gone", "pose gone: no node there"),
          Finding("warn", "swap.stale", "ghost", "swap ghost: no node there")]
    d = flat(project=p, nodes=[base], findings=ev)
    assert check.run(d, only="params") == []
    assert codes(check.run(d, only="build,params")) == [("warn", "pose.stale")] * 2 + [("warn", "swap.stale")]


def test_a_requirement_that_exits_is_an_error_not_the_end():
    import sys

    @requirement
    def quits(design):
        sys.exit(3)

    @requirement
    def holds(design):
        return True
    fs = check.run(flat(requirements=[quits, holds]), only="requirements")
    assert codes(fs) == [("error", "requirement.error"), ("info", "requirement.ok")]
    assert "SystemExit" in fs[0].msg


def test_a_bare_only_says_what_it_needs(tmp_path):
    code, _, err = run_cmd(tmp_path, flat(), "--only")
    assert code == 2 and "needs the names" in err[0] and "--list" in err[0]
