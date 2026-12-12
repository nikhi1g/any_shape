"""The examples cart_tug, pan_tilt_camera and arm_chain, driven only through their commands.

Each test copies one example to a temporary folder (nothing in `examples/` changes), runs the verbs
an agent would, and asserts what the design promises, or, for cart_tug's budget, what it honestly
fails: $452.39 bought from the best standing suppliers found is over $400 before any printing.
"""
from __future__ import annotations

import json
import shutil
import time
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
    assert code == 0, (verb, argv, err, out[-5:])
    return rows(out)


def check(run, d, *only: str) -> tuple[int, list[dict]]:
    argv = ["--only", ",".join(only)] if only else []
    code, out, err = run(d, "check", *argv, json_mode=True)
    return code, [r for r in rows(out) if r.get("_") in ("error", "warn", "info")]


def verdicts(findings: list[dict]) -> dict:
    """requirement name -> (code, message), from `requirement.*` findings."""
    return {f["msg"].split(":", 1)[0]: (f["code"], f["msg"]) for f in findings
            if str(f.get("code", "")).startswith("requirement.")}


def codes(findings: list[dict], level: str = "error") -> list[str]:
    return [f["code"] for f in findings if f["_"] == level]


# -- cart_tug ------------------------------------------------------------------------------------
def test_cart_tug_physics_holds_and_the_budget_fails_honestly(run, example):
    d = example("cart_tug")
    code, fs = check(run, d, "requirements")
    v = verdicts(fs)
    for name in ("stays_upright_on_8_percent", "motors_climb_8_percent", "drive_climbs_8_percent",
                 "crosses_the_lip_up_8_percent", "fuse_protects_the_wiring"):
        assert v[name][0] == "requirement.ok", v[name]
    hook = v["hook_holds_a_stalled_actuator"]  # judged across the printed layers, where it is weakest
    assert hook[0] == "requirement.fail" and "simulated" in hook[1] and "across printed layers" in hook[1], hook
    assert v["within_budget"][0] == "requirement.fail"
    assert "bought 452.39" in v["within_budget"][1]  # docs/sourcing.md decides where; read 2026-12-12
    assert code != 0


def test_cart_tug_bom_is_complete_and_leaves_only_the_used_drive_to_a_general_shop(run, example):
    d = example("cart_tug")
    lines = ok(run, d, "bom")
    assert {r["key"] for r in lines if r.get("standing") == "general"} == {
        "design:gear_motor", "design:drive_wheel", "design:actuator_body"}
    total = [r for r in lines if r["_"] == "total"][0]
    assert float(total["bought"]) == pytest.approx(452.39, abs=0.01)
    assert 60 < float(total["made"]) < 120  # printed parts at hobby rates [computed]
    assert total["over"] is True and total["budget"] == 400


def test_cart_tug_power_wiring_is_clean_and_priced_inside_the_source_list(run, example):
    d = example("cart_tug")
    code, out, err = run(d, "wire", "check", json_mode=True)
    assert code == 0 and [r for r in rows(out) if r["_"] in ("error", "warn")] == [], out
    h = ok(run, d, "wire", "harness")
    assert {r["awg"] for r in h if r["_"] == "wire"} == {12}
    assert max(r.get("drop_pct", 0) for r in h if r["_"] == "wire") < 3  # percent of 12 V


@pytest.mark.parametrize("tilt", [0, 4, 8, 12, 15.8])
def test_cart_tug_has_no_clash_through_the_tilt(run, example, tilt):
    d = example("cart_tug")
    ok(run, d, "set", f"tilt={tilt}")
    code, fs = check(run, d, "clash")
    assert "clash.overlap" not in codes(fs), fs


def test_cart_tug_battery_dropped_into_its_tray_is_caught(run, example):
    d = example("cart_tug")
    out = ok(run, d, "place", "battery", "at=835.8,0,190")  # 24 mm low, in its parent: into the tray
    assert [r for r in out if r["_"] == "placed"][0]["local"] in ([835.8, 0, 190], "835.8,0,190")
    code, fs = check(run, d, "clash")
    assert any(f["code"] == "clash.overlap" and "battery" in f["msg"] for f in fs), fs
    ok(run, d, "place", "battery", "--clear")
    code, fs = check(run, d, "clash")
    assert "clash.overlap" not in codes(fs)


def test_cart_tug_caster_swivels_clear_and_the_drive_climbs(run, example):
    d = example("cart_tug")
    sweep = [r for r in ok(run, d, "sim", "sweep", "caster/swivel", "--steps", "12") if r["_"] == "info"]
    assert "0 pairs collide" in sweep[0]["msg"], sweep
    for slope in ("4.57", "-4.57"):  # towing the cart up and down 8%
        drive = [r for r in ok(run, d, "sim", "drive", "--slope", slope, "--seconds", "1") if r["_"] == "drive"][0]
        assert drive["tipped"] in (False, "false") and drive["distance_mm"] > 50 and abs(drive["slip"]) < 0.1, drive


def test_cart_tug_crosses_the_driveway_lip_with_the_cart_up_8_percent(run, example):
    d = example("cart_tug")
    ok(run, d, "set", ".lip_mm=13")  # 1.5 m ahead of the cart's axle (lip_x)
    drive = [r for r in ok(run, d, "sim", "drive", "--slope", "4.57", "--seconds", "9") if r["_"] == "drive"][0]
    # the cart's axle ends past the lip: the caster hangs clear and the driven wheels meet it first
    assert drive["distance_mm"] > 1500 + 300 and drive["tipped"] in (False, "false") and abs(drive["slip"]) < 0.1, drive


def test_cart_tug_motor_torque_by_formula(run, example):
    d = example("cart_tug")
    out = ok(run, d, "calc", "wheel_drive", "m=113", "slope=4.57", "r=165", "crr=0.03", "n_driven=2", "mu=0.45")
    c = [r for r in out if r["_"] == "calc"][0]
    assert 5 < c["T_wheel"] < 25 and c["slips"] is False  # the gear motor's 25 N m [estimate]


# -- pan_tilt_camera -----------------------------------------------------------------------------
def test_pan_tilt_requirements_hold(run, example):
    d = example("pan_tilt_camera")
    code, fs = check(run, d)
    v = verdicts(fs)
    assert {k: c for k, (c, _) in v.items()} == {
        "within_budget": "requirement.ok", "both_joints_sweep_clear": "requirement.ok",
        "tilt_servo_holds_the_head": "requirement.ok"}, v
    assert codes(fs) == [], codes(fs)
    assert code == 0


def test_pan_tilt_wiring_is_clean_and_signals_are_separate_nets(run, example):
    d = example("pan_tilt_camera")
    code, out, err = run(d, "wire", "check", json_mode=True)
    assert code == 0 and [r for r in rows(out) if r["_"] == "error"] == [], out
    nets = [r for r in ok(run, d, "wire", "list") if r["_"] == "net"]
    assert len([n for n in nets if n["kind"] == "signal"]) == 4, nets


@pytest.mark.parametrize("pose", [("pan=0", "pan/tilt=-60"), ("pan=90", "pan/tilt=90")])
def test_pan_tilt_stands_at_its_extreme_poses(run, example, pose):
    d = example("pan_tilt_camera")
    ok(run, d, "pose", *pose)
    code, fs = check(run, d, "stability")
    m = [f for f in fs if f["code"] == "stability.margin"][0]
    assert m["msg"].startswith("stands") and float(m["value"]) > 10, m


def test_pan_tilt_two_joints_export_to_urdf(run, example):
    d = example("pan_tilt_camera")
    u = [r for r in ok(run, d, "sim", "urdf") if r["_"] == "urdf"][0]
    assert int(u["links"]) == 3 and int(u["dof"]) == 2


# -- arm_chain -----------------------------------------------------------------------------------
def test_arm_chain_six_joints_hold_and_do_not_clash(run, example):
    d = example("arm_chain")
    code, fs = check(run, d)
    assert codes(fs) == [], codes(fs)
    v = verdicts(fs)
    assert v["joints_hold_the_arm_out_straight"][0] == "requirement.ok", v


def test_arm_chain_every_joint_moves_clear_within_its_travel(run, example):
    d = example("arm_chain")
    for j in ("j1", "j2", "j3", "j4", "j5", "j6"):
        f = [r for r in ok(run, d, "sim", "sweep", j, "--steps", "12") if r["_"] in ("info", "error")]
        assert [r["code"] for r in f] == ["sim.sweep"] and "0 pairs collide" in f[0]["msg"], f
    ok(run, d, "set", "fold=150")
    code, out, err = run(d, "sim", "sweep", "j2", "--steps", "12", json_mode=True)
    assert "sim.clash" in [r.get("code") for r in rows(out)]


def test_arm_chain_servos_weigh_in_the_simulation(run, example):
    """Held level, the simulated hold on j2 matches the statics of every link and servo beyond it
    (0.307 against 0.306 N m [computed]), and four of the 55 g servos are in that mass."""
    d = example("arm_chain")
    code, fs = check(run, d, "requirements")
    msg = verdicts(fs)["joints_hold_the_arm_out_straight"][1]
    g, mm = (float(x) for x in msg.rsplit(": ", 1)[1].replace(" g at ", " ").split()[:2])
    assert g > 4 * 55  # s3 to s6 ride beyond j2
    ok(run, d, "pose", "j2=90")
    code, out, err = run(d, "sim", "motors", json_mode=True)  # fails: swinging from level overloads j2
    m = [r for r in rows(out) if r["_"] == "joint" and r["path"] == "j2"][0]
    statics = 9.80665 * g / 1000 * mm / 1000
    assert abs(float(m["hold"]) - statics) < 0.03 * statics, (m, statics)


def test_arm_chain_long_links_overload_the_servos(run, example):
    d = example("arm_chain")
    ok(run, d, "set", "length=200")
    code, fs = check(run, d, "requirements")
    assert verdicts(fs)["joints_hold_the_arm_out_straight"][0] == "requirement.fail"


def test_arm_chain_scales_to_400_joints(run, example):
    d = example("arm_chain")
    ok(run, d, "config", "load", "joints_400")
    t = time.perf_counter()
    b = [r for r in ok(run, d, "build") if r["_"] == "build"][0]
    built_s = time.perf_counter() - t
    assert int(b["shapes"]) == 4 and int(b["parts"]) >= 801  # base, 400 links, 400 servos
    t = time.perf_counter()
    ok(run, d, "tree", "--depth", "0")
    assert time.perf_counter() - t < 1.0  # warm tree; measured 0.1 s [computed]
    assert built_s < 30  # measured 0.9 s with the shapes cached [computed]
    js = ok(run, d, "sim", "joints")
    assert int([r for r in js if r["_"] == "dof"][0]["n"]) == 400
    parents = {r["path"]: r["parent_link"] for r in js if r["_"] == "joint"}
    assert parents["j1"] == "base" and parents["j400"] == "j399"  # a chain, not a star
    u = [r for r in ok(run, d, "sim", "urdf") if r["_"] == "urdf"][0]
    assert int(u["links"]) == 401
    s = [r for r in ok(run, d, "sim", "settle", "--seconds", "0.001") if r["_"] == "settle"][0]
    assert s["unstable"] in (False, "false")


def test_arm_chain_servos_in_their_pockets_are_no_pinch_points(run, example):
    """Each servo rides in the pocket of its link, and at the pose its gap to the next servo closes (5.6 mm
    at j2 = -95 deg) the two links' own gap is under 4 mm: no finger reaches the servos, so no pinch."""
    d = example("arm_chain")
    _, fs = check(run, d, "safety")
    assert not [f for f in fs if f["code"] in ("safety.pinch", "check.unavailable", "check.crashed")], fs


# -- four_bar ------------------------------------------------------------------------------------
def test_four_bar_pinch_points_are_read_at_poses_the_loop_takes(run, example):
    """numbers2 D13: the crank is swept and the coupler and rocker solved so the pin stays shut, so each
    pinch is at a pose the linkage takes; the solved rocker matches the law of cosines (design.pose)."""
    import importlib.util
    import math

    from anyshape.check import safety
    from anyshape.context import Ctx
    from anyshape.sim import kinematics as K
    d = example("four_bar")
    _, fs = check(run, d, "safety")
    pinch = [f for f in fs if f["code"] == "safety.pinch"]
    assert sorted((f["path"], f["msg"].split()[2]) for f in pinch) == [("coupler", "motor"), ("rocker", "motor")], pinch
    assert all("loop solved" in f["msg"] and "indicative" not in f["msg"] for f in pinch), pinch
    assert "two warnings" in (d / "README.md").read_text()  # the README states the count
    spec = importlib.util.spec_from_file_location("four_bar_design", d / "design.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    design = Ctx(None, str(d)).design()
    k = K.structure(design)
    closures = safety._closures(design, k)
    drv, poses = safety._loop_poses(k, closures, set().union(*(c[4] for c in closures)), 12)
    assert drv.path == "crank" and all(v is not None for _, v in poses), poses  # a crank turns all the way
    for q, v in poses:
        th3, th4 = mod.pose(q)
        assert v["rocker"] == pytest.approx(th4, abs=0.05), (q, v)
        assert math.remainder(v["coupler"] - (th3 - q), 360.0) == pytest.approx(0.0, abs=0.05), (q, v)


# -- every design through every output verb ------------------------------------------------------
VERBS = [("bom",), ("make",), ("print",), ("draw", "--all"), ("export", "--all"), ("sim", "urdf"),
         ("sim", "mjcf"), ("wire", "pins"), ("render", "--view", "iso")]


@pytest.mark.parametrize("name", ["cart_tug", "pan_tilt_camera", "arm_chain"])
def test_every_output_verb_runs_and_the_report_has_no_gaps(run, example, name):
    d = example(name)
    for argv in VERBS:
        code, out, err = run(d, *argv, json_mode=True)
        assert code == 0, (name, argv, err[-3:], out[-3:])
    code, out, err = run(d, "report", json_mode=True)
    rep = [r for r in rows(out) if r["_"] == "report"][0]
    assert rep["gaps"] == 0
    assert (code == 0) == (rep["errors"] == 0)  # cart_tug: the budget, honestly
