"""The examples doorstop, paper_towel_holder and parking_drone, driven only through their commands.

Each test copies one example to a temporary folder (so nothing in `examples/` changes), runs the
verbs an agent would, and asserts what the design promises: its requirements hold, its variants
hold, and a requirement fails when the design is broken on purpose.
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


def check(run, d, *only: str) -> tuple[int, list[dict]]:
    argv = ["--only", ",".join(only)] if only else []
    code, out, err = run(d, "check", *argv, json_mode=True)
    return code, [r for r in rows(out) if r.get("_") in ("error", "warn", "info")]


def verdicts(findings: list[dict]) -> dict:
    """requirement name -> finding code, from `requirement.*` findings."""
    out = {}
    for f in findings:
        if str(f.get("code", "")).startswith("requirement."):
            out[f["msg"].split(":", 1)[0]] = f["code"]
    return out


def ok(run, d, verb: str, *argv: str) -> list[dict]:
    code, out, err = run(d, verb, *argv, json_mode=True)
    assert code == 0, (verb, argv, err)
    return rows(out)


# -- doorstop ------------------------------------------------------------------------------------
@pytest.mark.parametrize("config", ["coded", "by_hand"])
def test_doorstop_requirements_hold_in_both_variants(run, example, config):
    d = example("doorstop")
    ok(run, d, "config", "load", config)
    code, fs = check(run, d, "requirements")
    assert verdicts(fs) == {"self_locking": "requirement.ok", "fits_every_gap": "requirement.ok",
                            "door_lands_on_slope": "requirement.ok"}, fs
    assert code == 0


def test_doorstop_hand_build_promotes_to_the_same_solid(run, example):
    from anyshape.direct import ops
    from anyshape.project import Project
    d = example("doorstop")
    code, out, err = run(d, "shape", "code", "wedge_by_hand")
    assert code == 0, err
    ns: dict = {}
    exec("\n".join(out), ns)  # the promoted @part, as `shape code` prints it today
    p = ns["wedge_by_hand"]  # sizes are P parameters: build at their defaults, as the evaluator does
    promoted = p.fn(**p.resolve({}))
    hand = ops.build(Project.load(d).data["shapes"]["wedge_by_hand"]["ops"], d)
    assert promoted.volume == pytest.approx(hand.volume, rel=1e-6)
    assert (d / "by_hand.py").read_text().strip() == "\n".join(out).strip(), "by_hand.py is stale: rerun shape code"
    ok(run, d, "config", "load", "by_hand")  # the promoted part as the design root, through `set`
    size = lambda: [r for r in ok(run, d, "measure", "/") if r["_"] == "measure"][0]["size"]  # noqa: E731
    assert size() == pytest.approx([120, 40, 25])
    ok(run, d, "set", "a1_height=4")  # a thicker base lifts the wedge that sits on it
    assert size() == pytest.approx([120, 40, 27])


def test_doorstop_steep_wedge_fails_self_locking(run, example):
    d = example("doorstop")
    ok(run, d, "set", "heel=45", "length=90")  # tan = 43/90 = 0.48 over the 0.27 limit
    code, fs = check(run, d, "requirements")
    assert verdicts(fs)["self_locking"] == "requirement.fail"
    assert code == 1


def test_doorstop_is_made_within_budget(run, example):
    d = example("doorstop")
    total = [r for r in ok(run, d, "bom") if r["_"] == "total"][0]
    assert total["total"] <= total["budget"] and not total.get("over")
    prints = [r for r in ok(run, d, "print", "--no-slice") if r["_"] == "print"]
    assert len(prints) == 1 and prints[0]["fits"] is True


# -- paper towel holder --------------------------------------------------------------------------
@pytest.mark.parametrize("config", ["standard", "short_roll", "wide_base", "tapered"])
def test_towel_holder_every_variant_passes_every_check(run, example, config):
    d = example("paper_towel_holder")
    ok(run, d, "config", "load", config)
    code, fs = check(run, d)
    assert verdicts(fs) == {"does_not_tip_when_torn": "requirement.ok", "roll_fits_post": "requirement.ok",
                            "does_not_slide_when_torn": "requirement.ok", "post_holds_the_pull": "requirement.ok"}
    assert code == 0 and not [f for f in fs if f["_"] in ("error", "warn")], [f for f in fs if f["_"] != "info"]


def test_towel_holder_one_plate_tips_when_torn(run, example):
    d = example("paper_towel_holder")
    ok(run, d, "set", "plates=1")
    code, fs = check(run, d, "requirements")
    assert verdicts(fs)["does_not_tip_when_torn"] == "requirement.fail"
    assert verdicts(fs)["does_not_slide_when_torn"] == "requirement.fail"


def test_towel_holder_zoom_reaches_root_leaf_and_swap(run, example):
    d = example("paper_towel_holder")
    ok(run, d, "config", "load", "tapered")
    tree = {r["path"]: r for r in ok(run, d, "tree") if r["_"] == "node"}
    assert tree["post"]["definition"] == "design:tapered_post" and "post/upper" in tree
    ok(run, d, "config", "load", "short_roll")
    def param(path, name):
        return [r for r in ok(run, d, "show", path) if r["_"] == "param" and r["name"] == name][0]["value"]
    assert param("roll", "length") == 230
    short_post = param("post", "length")
    ok(run, d, "config", "load", "standard")
    assert param("post", "length") - short_post == pytest.approx(280 - 230)  # the root parameter carries the post
    ok(run, d, "config", "load", "wide_base")
    assert param("base", "diameter") == 205 and param("post", "length") == pytest.approx(short_post + 50)


# -- parking drone -------------------------------------------------------------------------------
def test_drone_requirements_hold_and_rules_are_flagged(run, example):
    d = example("parking_drone")
    code, fs = check(run, d, "requirements")
    v = verdicts(fs)
    for name in ("mass_with_battery", "thrust_to_weight", "hover_endurance", "props_clear", "arm_stiff_enough",
                 "stands_when_landed", "arm_resonance_clear_of_hover", "can_tell_a_stall_is_taken"):
        assert v[name] == "requirement.ok", (name, fs)
    assert v["flying_rules"] == v["what_the_budget_assumes"] == "requirement.unverified"
    by = {f["msg"].split(":", 1)[0]: f for f in fs}
    assert by["mass_with_battery"]["value"] <= 250 and by["hover_endurance"]["value"] >= 10
    assert by["thrust_to_weight"]["value"] >= 2


def test_drone_heavier_battery_is_caught(run, example):
    d = example("parking_drone")
    ok(run, d, "set", "battery_mah=1300", "reach=90")
    code, fs = check(run, d, "requirements")
    by = {f["msg"].split(":", 1)[0]: f for f in fs}
    assert by["mass_with_battery"]["value"] > 200  # the mass follows the pack and the frame
    assert verdicts(fs)["props_clear"] == "requirement.ok"


def test_drone_wiring_checks_clean(run, example):
    d = example("parking_drone")
    code, out, err = run(d, "wire", "check", json_mode=True)
    assert code == 0, err
    assert not [r for r in rows(out) if r["_"] == "error"]


def test_drone_geometry_has_no_clash(run, example):
    d = example("parking_drone")
    code, fs = check(run, d, "clash")
    assert not [f for f in fs if f["_"] == "error"], fs


def test_drone_fits_the_budget_with_every_line_priced(run, example):
    d = example("parking_drone")
    lines = ok(run, d, "bom")
    total = [r for r in lines if r["_"] == "total"][0]
    assert total["total"] <= 350 and not total.get("over") and not total.get("unknown"), total
    bought = [r for r in lines if r["_"] == "bought"]
    assert all(r.get("supplier") and r.get("date") for r in bought), [r for r in bought if not r.get("supplier")]


def test_drone_arm_formula_is_conservative_against_fea(run, example):
    """Outside check of arm_stiff_enough: the beam formula (fixed at the centre) must not
    understate what a finite element run of the printed frame shows under full thrust."""
    d = example("parking_drone")
    code, fs = check(run, d, "requirements")
    calc_mm = {f["msg"].split(":", 1)[0]: f for f in fs}["arm_stiff_enough"]["value"]
    tree = {r["path"]: r for r in ok(run, d, "tree") if r["_"] == "node"}
    assert "quad/frame" in tree
    out = ok(run, d, "sim", "fea", "quad/frame", "--fixed", "box:-14,-14,0,14,14,100",
             "--load", "force:0,0,2.52@near:60.1,60.1,38.5", "--mesh", "4")
    fea = [r for r in out if r["_"] == "fea"][0]
    assert 0.3 * calc_mm < fea["disp_peak_mm"] <= calc_mm, (fea, calc_mm)
    assert fea["safety_factor"] >= 2


# -- every verb, every design ---------------------------------------------------------------------
VERBS = [("tree",), ("build",), ("measure", "/"), ("bom",), ("make",), ("print", "--no-slice"), ("draw",),
         ("export", "--step"), ("render", "--view", "iso", "--size", "400x300"), ("wire", "check"),
         ("sim", "list"), ("report",)]


@pytest.mark.parametrize("name", ["doorstop", "paper_towel_holder", "parking_drone"])
def test_every_verb_runs_on_every_design(run, example, name):
    d = example(name)
    failed = []
    for argv in VERBS:
        code, out, err = run(d, *argv, json_mode=True)
        if code != 0:
            failed.append((argv, err[-2:]))
    assert not failed, failed
    report = (d / "out" / "report.md").read_text()
    assert "| Checks | 0 fail" in report and "Mass | unknown" not in report


def test_doorstop_quick_start_from_new(run, tmp_path):
    """The quick start a user's agent follows: new with the gap and budget, the design file, check."""
    code, out, err = run(tmp_path, "new", "stop", "--from", "part", "--budget", "5",
                         "--gap", "A door blows shut; I need a doorstop wedge.")
    assert code == 0, err
    d = tmp_path / "stop"
    shutil.copy(EX / "doorstop" / "design.py", d / "design.py")
    ok(run, d, "project", "root=design:main", "settings.fab.rate_set=hobby")
    code, fs = check(run, d)
    assert code == 0 and set(verdicts(fs).values()) == {"requirement.ok"}, fs
    total = [r for r in ok(run, d, "bom") if r["_"] == "total"][0]
    assert total["budget"] == 5 and total["total"] <= 5


def test_drone_guarded_keeps_every_requirement_and_clears_the_props(run, example):
    """config guarded mounts four printed guards: under 250 g, every requirement green, nothing clashes,
    the safety check runs and finds no bare prop, and the report says what the guards cost."""
    d = example("parking_drone")
    ok(run, d, "config", "load", "guarded")
    code, fs = run(d, "check", "--all", json_mode=True)[:2]
    fs = [r for r in rows(fs) if r.get("_") in ("error", "warn", "info")]
    assert not [f for f in fs if f["_"] == "error"], fs
    assert not [f for f in fs if f["code"] in ("check.unavailable", "check.crashed")], fs
    assert not [f for f in fs if f["code"] == "safety.prop"], fs
    on_guards = [f for f in fs if str(f.get("path", "")).startswith("quad/guard") and f["_"] != "info"]
    assert not on_guards, on_guards  # printable (no overhang or thin wall), no clash, nothing about them at all
    v = verdicts(fs)
    assert {v[n] for n in ("mass_with_battery", "thrust_to_weight", "hover_endurance", "props_clear", "arm_stiff_enough",
                           "stands_when_landed", "arm_resonance_clear_of_hover", "can_tell_a_stall_is_taken",
                           "what_the_guards_cost")} == {"requirement.ok"}, fs
    by = {f["msg"].split(":", 1)[0]: f for f in fs if f["code"].startswith("requirement.")}
    assert by["mass_with_battery"]["value"] <= 250 and by["hover_endurance"]["value"] >= 10
    cost = by["what_the_guards_cost"]
    assert 4 * 3 <= cost["value"] <= 4 * 10, cost
    assert all(w in cost["msg"] for w in ("hover falls from", "USD", "% of the picture")), cost
    tree = {r["path"]: r for r in ok(run, d, "tree") if r["_"] == "node"}
    assert [p for p in tree if p.startswith("quad/guard")] == [f"quad/guard{i}" for i in range(1, 5)]
    assert all(3 <= tree[f"quad/guard{i}"]["mass_g"] <= 10 for i in range(1, 5))  # a few grams each
    total = [r for r in ok(run, d, "bom") if r["_"] == "total"][0]
    assert 342 < total["total"] < 343 and not total.get("over"), total  # the guards cost $3.10
    run(d, "report")
    assert "what_the_guards_cost: 4 printed PETG guards add" in (d / "out" / "report.md").read_text()


def test_drone_guarded_on_short_arms_puts_the_hoops_through_the_camera_cradle(run, example):
    d = example("parking_drone")
    ok(run, d, "config", "load", "guarded")
    ok(run, d, "set", "reach=82")
    code, fs = check(run, d, "clash")
    hit = [f for f in fs if f["_"] == "error" and "quad/guard" in f["msg"]]
    assert code != 0 and any("cam_cradle" in f["msg"] for f in hit), fs


def test_prop_guard_encloses_its_disc_and_prints_flat():
    """The library guard sized from a 4 in prop and a 12 x 12 mm motor pattern: the hoop clears the
    disc by its gap, the hub takes the screws, and the part stands on one flat face at Z=0."""
    pytest.importorskip("build123d")
    from anyshape.lib.features import prop_guard
    shape, ports = prop_guard(101.6, 22.9, mount=12.0, gap=3.0)
    b = shape.bounding_box()
    assert b.min.Z == pytest.approx(0) and b.max.Z == pytest.approx(22.9)
    assert b.max.X == pytest.approx(101.6 / 2 + 3.0 + 1.0, abs=0.05)  # inside r = disc + gap, plus the wall
    assert 3000 < shape.volume < 8000  # mm3: 4 to 10 g of PETG at 1.27 g/cm3
    assert {"bottom", "top"} <= set(ports)
    with pytest.raises(ValueError, match="hoop"):
        prop_guard(15.0, 22.9, mount=12.0)  # a prop smaller than the hub cannot be guarded this way


def test_drone_camera_near_the_horizon_cannot_judge_stalls(run, example):
    d = example("parking_drone")
    ok(run, d, "set", "cam_tilt=10")
    code, fs = check(run, d, "requirements")
    assert verdicts(fs)["can_tell_a_stall_is_taken"] == "requirement.fail"


@pytest.mark.parametrize("kv", ["reach=79", "reach=90", "battery_mah=450", "battery_mah=1300", "cam_tilt=80"])
def test_drone_holds_at_the_ends_of_its_ranges(run, example, kv):
    d = example("parking_drone")
    ok(run, d, "set", kv)
    code, fs = check(run, d)
    assert not [f for f in fs if f["_"] == "error"], [f for f in fs if f["_"] == "error"]
