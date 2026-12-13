"""safety: exposed propellers, lithium packs and stored energy in joints."""
import pytest

bd = pytest.importorskip("build123d")

from anyshape import check  # noqa: E402
from anyshape.api import revolute  # noqa: E402
from anyshape.model import Design  # noqa: E402

BOX = bd.Box(10, 10, 10)
DISC = bd.Cylinder(50, 2)


def run(parts):
    fs = check.run(Design.of(parts), only="safety")
    assert not [f for f in fs if f.code in ("check.unavailable", "check.crashed")], fs
    return fs


def by(fs, code):
    return [f for f in fs if f.code == code]


def test_bare_propeller_warns_and_a_guard_clears_it():
    w = by(run({"base": BOX, "propeller": DISC}), "safety.prop")
    assert len(w) == 1 and w[0].severity == "warn" and "source" in w[0].hint
    ring = bd.Cylinder(60, 10) - bd.Cylinder(55, 10)
    assert not by(run({"base": BOX, "propeller": DISC, "prop_guard": ring}), "safety.prop")


def test_lithium_note_once():
    w = by(run({"lipo_a": BOX, "lipo_b": BOX.moved(bd.Location((30, 0, 0)))}), "safety.lithium")
    assert len(w) == 1 and "puncture" in w[0].msg and "source" in w[0].hint


def test_stored_energy_over_10_j():
    strong = {"joint": revolute(-90, 90, effort=5.0).to_dict()}
    weak = {"joint": revolute(-90, 90, effort=1.0).to_dict()}
    w = by(run({"base": BOX, "arm": (BOX.moved(bd.Location((20, 0, 0))), strong)}), "safety.stored")
    assert len(w) == 1 and w[0].value == pytest.approx(5 * 3.14159, rel=1e-3) and w[0].unit == "J"
    assert not by(run({"base": BOX, "arm": (BOX.moved(bd.Location((20, 0, 0))), weak)}), "safety.stored")


def test_pinch_gap_closing_to_a_finger_gap_warns():
    # arm turns about z at the origin; at 0 deg its near face is 10 mm from the post, at 90 deg far away
    j = {"joint": revolute(0, 90, effort=0.1).to_dict()}
    w = by(run({"post": BOX.moved(bd.Location((0, 30, 0))), "arm": (BOX.moved(bd.Location((0, 15, 0))), j)}),
           "safety.pinch")
    w = [f for f in w if "post" in f.msg]
    assert w and w[0].unit == "mm" and 4 <= w[0].value <= 25


def test_moving_energy_over_4_j():
    fast = {"joint": revolute(-90, 90, velocity=720.0).to_dict()}
    heavy = bd.Box(20, 20, 20).moved(bd.Location((300, 0, 0)))
    w = by(run({"base": BOX, "arm": (heavy, {**fast, "meta": {"mass_g": 5000}})}), "safety.energy")
    slow = {"joint": revolute(-90, 90, velocity=1.0).to_dict()}
    assert not by(run({"base": BOX, "arm": (heavy, slow)}), "safety.energy")
    # 5 kg at 300 mm from the axis, 720 deg/s: 0.5 * (5 * 0.3^2) * (4 pi)^2 = 35.53 J, and 0.03 J more
    # for the block's own inertia about its centre, 5 * (0.02^2 + 0.02^2) / 12
    assert len(w) == 1 and w[0].unit == "J" and w[0].value == pytest.approx(35.56, rel=0.002)


def test_a_rotor_balanced_on_its_axis_still_carries_its_spin_energy():
    from anyshape.api import continuous
    # a 2 kg disc of radius 100 mm at 3000 rpm (18000 deg/s): 0.5 * (0.5 * 2 * 0.1^2) * (100 pi)^2 = 493.5 J,
    # all of it about its own centre: its centre of mass sits on the axis
    j = {"joint": continuous(velocity=18000.0).to_dict(), "meta": {"mass_g": 2000}}
    (w,) = by(run({"base": BOX.moved(bd.Location((0, 0, -40))), "flywheel": (bd.Cylinder(100, 20), j)}), "safety.energy")
    assert w.value == pytest.approx(493.5, rel=0.01) and w.path == "flywheel"


def test_moving_energy_of_a_slider_is_half_m_v_squared():
    from anyshape.api import slider
    car = bd.Box(20, 20, 20).moved(bd.Location((300, 0, 0)))
    j = {"joint": slider(0, 100, velocity=3000.0).to_dict(), "meta": {"mass_g": 2000}}
    (w,) = by(run({"base": BOX, "car": (car, j)}), "safety.energy")
    assert w.value == pytest.approx(9.0, rel=0.01)  # 0.5 * 2 kg * (3 m/s)^2


def test_stored_energy_of_a_slider_is_force_times_travel_in_metres():
    from anyshape.api import slider
    car = BOX.moved(bd.Location((300, 0, 0)))
    (w,) = by(run({"base": BOX, "car": (car, {"joint": slider(0, 500, effort=50.0).to_dict()})}), "safety.stored")
    assert w.value == pytest.approx(25.0)  # 50 N over 0.5 m


@pytest.mark.parametrize("post_y, closes_to", [(25, 0.0), (27, 1.4)])
def test_pinch_gap_closing_all_the_way_warns(post_y, closes_to):
    # the arm's far face is at y = 20 at 0 deg and its corner swings out to 20.6 at 14 deg; the post's near
    # face is at post_y - 5: the gap closes to nothing (or to 1.4 mm) and is wide open at 90 deg, so a
    # finger in it is crushed
    j = {"joint": revolute(0, 90, effort=0.1).to_dict()}
    w = by(run({"post": BOX.moved(bd.Location((0, post_y, 0))), "arm": (BOX.moved(bd.Location((0, 15, 0))), j)}),
           "safety.pinch")
    w = [f for f in w if "post" in f.msg]
    assert len(w) == 1 and w[0].value == pytest.approx(closes_to, abs=0.2) and "or more elsewhere" in w[0].msg


def test_no_pinch_where_a_finger_never_fits_or_the_gap_stays_wide():
    j = {"joint": revolute(0, 90, effort=0.1).to_dict()}
    # a pin turning in place 2 mm from a wall: the gap never opens to 4 mm
    pin = bd.Cylinder(5, 10)
    assert not by(run({"wall": BOX.moved(bd.Location((0, 12, 0))), "pin": (pin, j)}), "safety.pinch")
    # a post 60 mm away: never under 25 mm
    assert not by(run({"post": BOX.moved(bd.Location((0, 85, 0))), "arm": (BOX.moved(bd.Location((0, 15, 0))), j)}),
                  "safety.pinch")


def test_lithium_is_known_by_more_than_one_name():
    for name in ("lithium_pack", "cell_18650", "li-po_3s", "battery_li_ion"):
        assert len(by(run({name: BOX}), "safety.lithium")) == 1, name
    assert not by(run({"lipstick_holder": BOX}), "safety.lithium")


def test_a_part_with_duct_inside_another_word_is_no_guard():
    plate = bd.Box(200, 200, 10)  # holds the disc in plan and overlaps it in height, as a guard would
    for name in ("product_plate", "conductor_plate"):
        assert len(by(run({"propeller": DISC, name: plate}), "safety.prop")) == 1, name
    for name in ("duct", "ducted_shell", "prop_cage", "propguard", "blade_shroud"):
        assert not by(run({"propeller": DISC, name: plate}), "safety.prop"), name


def test_each_limit_names_where_it_comes_from():
    # numbers2: 25 mm is ISO 13854's finger gap and 4 mm ISO 13857's fingertip slot; the 10 J and 4 J
    # limits are in neither nor in ISO 12100, so the hint says they are the check's own estimate
    j = {"joint": revolute(0, 90, effort=10.0, velocity=720.0).to_dict(), "meta": {"mass_g": 5000}}
    fs = run({"post": BOX.moved(bd.Location((0, 335, 0))), "arm": (BOX.moved(bd.Location((0, 315, 0))), j)})
    (p,) = [f for f in by(fs, "safety.pinch") if "post" in f.msg]
    assert "ISO 13854" in p.hint and "ISO 13857" in p.hint and p.kind == "estimate"
    for code in ("safety.stored", "safety.energy"):  # 10 N*m over 90 deg; 5 kg at 315 mm, 720 deg/s
        (f,) = by(fs, code)
        assert "this check's own" in f.hint and f.kind == "estimate", code


def test_a_joint_of_several_motions_or_unreadable_numbers_does_not_lose_the_other_hazards():
    from anyshape.api import ball, cylindrical
    arm = BOX.moved(bd.Location((20, 0, 0)))
    slide = cylindrical(lo=(None, 0), hi=(None, 400), effort=50.0).to_dict()
    for j in (ball(-30, 30, effort=5.0).to_dict(), slide, {**revolute(-90, 90).to_dict(), "effort": "5 N*m"}):
        fs = run({"lipo": BOX, "arm": (arm, {"joint": j})})
        assert by(fs, "safety.lithium"), j
    # An invalid limit currently stops the pinch calculation. The battery hazard must survive.
    bad = {**revolute(-90, 90, effort=5.0).to_dict(), "hi": "ninety"}
    fs = check.run(Design.of({"lipo": BOX, "arm": (arm, {"joint": bad})}), only="safety")
    assert by(fs, "safety.lithium") and any(f.severity == "error" for f in fs)
    (w,) = by(run({"base": BOX, "arm": (arm, {"joint": slide})}), "safety.stored")
    assert w.value == pytest.approx(20.0) and "slide" in w.msg  # 50 N over 0.4 m of slide
    assert not by(run({"base": BOX, "arm": (arm, {"joint": ball(-30, 30, effort=5.0).to_dict()})}), "safety.stored")  # 5.2 J
    told = by(run({"base": BOX, "arm": (arm, {"joint": {**revolute(-90, 90).to_dict(), "effort": "5 N*m"}})}), "safety.skipped")
    assert told and told[0].path == "arm" and told[0].severity == "warn"  # R28: not estimated is no pass


def test_a_guard_clears_only_the_propeller_it_holds():
    ring = bd.Cylinder(60, 10) - bd.Cylinder(55, 10)
    far = bd.Location((300, 0, 0))
    fs = run({"propeller": DISC, "prop_guard": ring, "propeller_b": DISC.moved(far)})
    assert [f.path for f in by(fs, "safety.prop")] == ["propeller_b"]  # the guard is round the first one only
    assert len(by(run({"propeller": DISC, "prop_guard": ring.moved(far)}), "safety.prop")) == 1  # a guard elsewhere
    low = bd.Cylinder(60, 4).moved(bd.Location((0, 0, -30)))  # under the disc, not round it
    assert len(by(run({"propeller": DISC, "prop_guard": low}), "safety.prop")) == 1


def test_a_guard_is_judged_across_the_disc_whatever_way_the_propeller_faces():
    # sprint_check_sim R22: a plane's nose propeller turns about x; a ring lying flat holds its box in
    # plan (x, y) and overlaps it in height, which cleared it, though it guards nothing of the disc
    nose = bd.Rot(0, 90, 0)
    ring = bd.Cylinder(60, 10) - bd.Cylinder(55, 10)
    assert len(by(run({"propeller": nose * DISC, "prop_guard": ring}), "safety.prop")) == 1
    assert not by(run({"propeller": nose * DISC, "prop_guard": nose * ring}), "safety.prop")
    assert not by(run({"propeller": DISC, "prop_guard": ring}), "safety.prop")  # a lifting rotor as before


def test_a_closed_loop_is_read_at_the_poses_it_solves_to_and_said_indicative_only_when_it_does_not():
    # numbers2 D13: on examples/four_bar the coupler and rocker, pinned together, read "0.5 mm from 96 mm"
    # because one joint of the loop turned with the rest still. Now the loop is solved at each pose: a pin
    # on the joint's own axis holds at every pose, so the gap is real; a pin off the axis locks the loop,
    # which then does not solve, and only then is a turned joint said to be indicative
    j = {"joint": revolute(0, 90, effort=0.1).to_dict()}
    post, arm = BOX.moved(bd.Location((0, 35, 0))), BOX.moved(bd.Location((0, 15, 0)))
    (opened,) = [f for f in by(run({"post": post, "arm": (arm, j)}), "safety.pinch") if "post" in f.msg]
    assert "loop" not in opened.msg
    on_axis = {**j, "meta": {"close": ("post", (0, 0, 0))}}
    (f,) = [f for f in by(run({"post": post, "arm": (arm, on_axis)}), "safety.pinch") if "post" in f.msg]
    assert "loop solved" in f.msg and "indicative" not in f.msg and f.value == opened.value
    locked = {**j, "meta": {"close": ("post", (0, 15, 0))}}
    (f,) = [f for f in by(run({"post": post, "arm": (arm, locked)}), "safety.pinch") if "post" in f.msg]
    assert "did not solve" in f.msg and "indicative" in f.msg


def _held(holder_at):
    """An arm on a hinge at the origin swinging a 10 mm ring (1 mm walls) off a post it touches at 0 deg,
    and a 6 mm servo riding on the arm at (0, 15): inside the ring when it is there too."""
    ring = bd.Box(10, 10, 10) - bd.Box(8, 8, 10)
    j = {"joint": revolute(0, 90, effort=0.1).to_dict()}
    return {"post": BOX.moved(bd.Location((0, 25, 0))), "holder": (ring.moved(bd.Location(holder_at)), j),
            "servo": (bd.Box(6, 6, 6).moved(bd.Location((0, 15, 0))), {"meta": {"on": "holder"}})}


def test_a_part_held_inside_another_is_no_pinch_where_its_holder_shuts_the_opening():
    # the servo's gap to the post closes to under 2 mm, but the ring round it meets the post first: no
    # finger reaches the servo. The ring's own gap closes to nothing and still warns
    w = by(run(_held((0, 15, 0))), "safety.pinch")
    assert [(f.path, "post" in f.msg) for f in w] == [("holder", True)], w
    assert w[0].value == pytest.approx(0.0, abs=0.1)
    # the ring 30 mm above the servo holds nothing: the servo's own open gap warns
    w = {f.path: f for f in by(run(_held((0, 15, 30))), "safety.pinch")}
    assert "servo" in w and "post" in w["servo"].msg and 0.5 < w["servo"].value < 4, w


def test_a_jaw_that_touches_at_its_hinge_is_read_at_its_far_edge():
    # sprint_check_sim R21: a 40 mm jaw hinged at the origin lies shut on its base at 0 deg and opens to
    # 90 deg; the two touch at the hinge at every pose, so the least gap is 0 throughout and said nothing
    j = {"joint": revolute(0, 90, effort=0.1).to_dict()}
    base = bd.Box(40, 5, 10).moved(bd.Location((20, -2.5, 0)))
    jaw = bd.Box(40, 5, 10).moved(bd.Location((20, 2.5, 0)))
    (w,) = [f for f in by(run({"base": base, "jaw": (jaw, j)}), "safety.pinch") if "base" in f.msg]
    assert "far edge" in w.msg and "hinge" in w.msg and w.value == pytest.approx(0.0, abs=0.1)
    assert "from 40 mm" in w.msg  # the far edge stands 40 mm off the base at 90 deg
    # a ring turning on its axle touches it all round, the same at every pose: no jaw
    ring, axle = bd.Cylinder(20, 5) - bd.Cylinder(2, 5), bd.Cylinder(2, 30)
    assert not by(run({"axle": axle, "ring": (ring, j)}), "safety.pinch")


@pytest.mark.parametrize("name", ["arm_chain", "four_bar", "gripper", "parking_drone"])
def test_h_perf2_broad_phase_finds_what_every_pair_finds(tmp_path, monkeypatch, name):
    # the pinch sweep's broad phase (sort and sweep on one axis) gives the same findings as testing
    # every moving box against every staying box at every pose
    import shutil
    from pathlib import Path
    import numpy as np
    from anyshape.check import safety
    from anyshape.core import build
    from anyshape.core.cache import Provider
    from anyshape.project import Project
    dst = tmp_path / name
    shutil.copytree(Path(__file__).parent.parent / "examples" / name, dst,
                    ignore=shutil.ignore_patterns("out", "__pycache__"))
    d = build(Project.load(dst), Provider(None))
    key = lambda fs: [(f.severity, f.code, f.path, f.msg, f.value) for f in fs]  # noqa: E731
    fast = key(safety._pinch(d))
    every = lambda self, ml, mh: (np.repeat(np.arange(len(ml)), self.n), np.tile(np.arange(self.n), len(ml)))  # noqa: E731
    monkeypatch.setattr(safety._Near, "__call__", every)
    assert key(safety._pinch(d)) == fast


@pytest.mark.parametrize("routine", ["_gaps", "_jaws"])
def test_a_failed_pinch_sweep_cannot_erase_a_hazard_silently(monkeypatch, routine):
    from anyshape.check import safety

    j = {"joint": revolute(0, 90, effort=0.1).to_dict()}
    base = bd.Box(40, 5, 10).moved(bd.Location((20, -2.5, 0)))
    jaw = bd.Box(40, 5, 10).moved(bd.Location((20, 2.5, 0)))
    design = Design.of({"base": base, "jaw": (jaw, j)})
    assert by(check.run(design, only="safety"), "safety.pinch")

    def broken(*args):
        raise RuntimeError("interrupted")

    monkeypatch.setattr(safety, routine, broken)
    failures = by(check.run(design, only="safety"), "check.crashed")
    assert any(f.severity == "error" and "jaw" in f.msg and "RuntimeError: interrupted" in f.msg
               for f in failures)


def test_a_pair_of_many_faces_is_swept_on_its_meshes_and_the_finding_says_so(monkeypatch):
    # a 147 face gear lifts off a plate, 2 mm to 32 mm: 882 face pairs, so no pose asks for the exact
    # distance (23 s a pose in a real design, docs/review/speed.md)
    from anyshape.api import slider
    from anyshape.check import geo
    from anyshape.lib.gears import make_spur
    asked = []
    monkeypatch.setattr(geo, "_dist", lambda *shapes: asked.append(shapes) or 0.0)
    gear = make_spur(3, 24, 24, 16, backlash=0.2).moved(bd.Location((0, 0, 3)))
    plate = bd.Box(100, 100, 2)  # its top is at z = 1
    (w,) = by(run({"plate": plate, "gear": (gear, {"joint": slider(0, 30, effort=5.0).to_dict()})}), "safety.pinch")
    assert not asked
    assert w.path == "gear" and w.value == pytest.approx(2.0, abs=0.2)
    assert "read on the two meshes, within 0.2 mm" in w.msg and "from 32 mm or more" in w.msg
