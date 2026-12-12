import pytest

from anyshape.model import Design

STEEL = {"key": "test_steel", "modulus_mpa": 200000, "poisson": 0.3, "yield_mpa": 250, "density_g_cm3": 7.85}
L, B, H, F = 200.0, 20.0, 20.0, 1000.0
I = B * H ** 3 / 12


def test_strength_runs_only_on_request():
    from anyshape import check
    assert "strength" in check.REGISTRY and "strength" not in check.names()
    assert check.names("strength") == ["strength"]


def _beam(load_n):
    from build123d import Box, Pos
    return Design.of({"beam": (Pos(L / 2, 0, 0) * Box(L, B, H),
                               {"material": STEEL, "meta": {"load_n": load_n, "load_on": "xmax", "fixed": "xmin"}})})


def test_cantilever_safety_factor_matches_closed_form():
    from anyshape import check
    (f,) = check.run(_beam(F), only="strength")
    sigma = F * L * (H / 2) / I  # 150 MPa at the root, Roark Table 8.1 case 1a
    assert f.code == "strength.low" and f.severity == "warn" and f.kind == "computed"
    assert f.value == pytest.approx(250 / sigma, rel=0.10)
    assert "mesh" in f.msg and "linear isotropic" in f.msg
    assert "simulated by linear static FEA" in f.msg and "small strain" in f.msg  # h_research: says what it is


def test_cantilever_past_yield_is_an_error():
    from anyshape import check
    (f,) = check.run(_beam(2 * F), only="strength")  # 300 MPa against 250
    assert f.code == "strength.yield" and f.severity == "error" and f.value < 1 and f.limit == 1.0


def test_unloaded_design_says_nothing_was_analysed():
    from build123d import Box
    from anyshape import check
    (f,) = check.run(Design.of({"box": Box(10, 10, 10)}), only="strength")
    assert f.code == "strength.none" and f.severity == "info"


def test_slider_effort_loads_the_part_it_drives():
    from build123d import Box, Pos
    from anyshape import check
    from anyshape.api import slider
    j = {**slider(0, 10, effort=F).to_dict(),
         "frame": [[1, 0, 0, L], [0, -1, 0, 0], [0, 0, -1, 0], [0, 0, 0, 1]]}  # at the free end, pushing down
    d = Design.of({"beam": (Pos(L / 2, 0, 0) * Box(L, B, H),
                            {"material": STEEL, "joint": j, "meta": {"fixed": "xmin"}})})
    (f,) = check.run(d, only="strength")
    assert "joint" in f.msg and f.kind == "computed"
    assert f.value == pytest.approx(250 / (F * L * (H / 2) / I), rel=0.15)


def test_a_load_that_cannot_be_read_is_an_error_for_that_part_and_the_others_are_still_judged():
    from build123d import Box, Pos
    from anyshape import check
    good = {"material": STEEL, "meta": {"load_n": F, "load_on": "xmax", "fixed": "xmin"}}
    for meta, word in (({"load_n": float("nan")}, "load_n"), ({"load_n": "heavy"}, "load_n"),
                       ({"load_n": float("inf")}, "load_n"), ({"load_n": F, "load_dir": [0, 0, 0]}, "load_dir"),
                       ({"load_n": F, "load_dir": [0, -1]}, "load_dir"), ({"load_n": F, "load_dir": 3}, "load_dir")):
        d = Design.of({"beam": (Pos(L / 2, 0, 0) * Box(L, B, H), good),
                       "bad": (Pos(L / 2, 100, 0) * Box(L, B, H), {"material": STEEL, "meta": meta})})
        fs = {f.path: f for f in check.run(d, only="strength")}
        assert (fs["bad"].severity, fs["bad"].code) == ("error", "strength.input") and word in fs["bad"].msg, meta
        assert "yield strength" not in fs["bad"].msg  # the material has one: the load is what is wrong
        assert fs["beam"].code == "strength.low", meta  # the readable part is still analysed


def test_revolute_effort_twists_the_part_it_drives_in_newton_metres():
    import math
    from build123d import Cylinder
    from anyshape import check
    from anyshape.api import revolute
    r, t = 4.0, 2.0  # a rod of radius 4 mm twisted by 2 N*m about its own axis, from its top face
    j = {**revolute(-90, 90, effort=t).to_dict(), "frame": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 30], [0, 0, 0, 1]]}
    d = Design.of({"rod": (Cylinder(r, 60), {"material": STEEL, "joint": j})})
    (f,) = check.run(d, only="strength")
    tau = 2 * t * 1000 / (math.pi * r ** 3)  # 19.9 MPa at the surface, T r / J for a round shaft
    assert f.kind == "computed" and "N*m" in f.msg and "on the face nearest the joint origin" in f.msg
    assert "the face on the far side of the part held" in f.msg and "mesh" in f.msg  # its bottom: no meta fixed
    assert f.value == pytest.approx(250 / (math.sqrt(3) * tau), rel=0.15)  # von Mises of pure shear


def test_a_printed_part_is_judged_across_its_layers_and_that_factor_is_an_estimate():
    # numbers2: 20 N on the 200 mm PLA bar is 6 F L / (B H^2) = 3.0 MPa at the root; the library's PLA yields
    # at 50.8 MPa (datasheet), halved across printed layers (an estimate): 50.8 / 3.0 / 2 = 8.47
    from build123d import Box, Pos
    from anyshape import check
    from anyshape.lib import materials
    y = materials.get("PLA")["yield_mpa"]
    d = Design.of({"beam": (Pos(L / 2, 0, 0) * Box(L, B, H), {"material": "PLA", "process": "fdm", "meta": {
        "load_n": 20.0, "load_on": "xmax", "fixed": "xmin"}})})
    (f,) = check.run(d, only="strength")
    assert f.value == pytest.approx(y / (6 * 20.0 * L / (B * H ** 2)) / 2, rel=0.10)
    assert f.kind == "estimate" and "across printed layers" in f.msg
    assert "material datasheet" in f.msg and "material computed" not in f.msg


def test_a_steel_bar_keeps_a_computed_factor_and_names_its_material_kind():
    from anyshape import check
    (f,) = check.run(_beam(F), only="strength")
    assert f.kind == "computed" and "material datasheet" in f.msg


def test_a_joint_couple_on_a_part_wider_than_a_hub_reads_the_section_not_the_mesh():
    from build123d import Box, Pos
    from anyshape import check
    from anyshape.api import revolute
    # 100 N*m about y enters the beam's end face at x = 0 and is held at the far end: pure bending,
    # M c / I = 100e3 * 10 / 13333 = 75 MPa everywhere along it, factor 3.33
    j = {**revolute(-90, 90, effort=100.0).to_dict(), "frame": [[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]]}
    d = Design.of({"beam": (Pos(L / 2, 0, 0) * Box(L, B, H), {"material": STEEL, "joint": j, "meta": {"fixed": "xmax"}})})
    (f,) = check.run(d, only="strength")
    assert f.code == "strength.ok" and f.value == pytest.approx(250 / (100e3 * (H / 2) / I), rel=0.15)


def test_the_solver_s_own_doubts_ride_with_the_finding():
    from anyshape import check
    (f,) = check.run(_beam(2 * F), only="strength")  # 300 MPa against 250: past yield
    assert "note: " in f.msg and "over yield" in f.msg
    (g,) = check.run(_beam(F / 100), only="strength")  # 1.5 MPa: nothing to add
    assert g.code == "strength.ok" and "over yield" not in g.msg


def test_a_driven_part_with_no_stated_hold_is_held_on_its_far_side():
    from build123d import Box, Pos
    from anyshape import check
    from anyshape.api import revolute
    # the beam of the test above with no meta fixed: held where the line from the joint through its middle
    # leaves it, the far end, so it still reads M c / I; held by its underside it would read almost nothing
    j = {**revolute(-90, 90, effort=100.0).to_dict(), "frame": [[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]]}
    d = Design.of({"beam": (Pos(L / 2, 0, 0) * Box(L, B, H), {"material": STEEL, "joint": j})})
    (f,) = check.run(d, only="strength")
    assert "far side" in f.msg and f.value == pytest.approx(250 / (100e3 * (H / 2) / I), rel=0.15)


@pytest.mark.parametrize("driven", [False, True])
def test_solver_crash_is_an_error_for_the_part(monkeypatch, driven):
    from anyshape import check
    from anyshape.check import strength
    from anyshape.sim import fea

    def crash(*args, **kwargs):
        raise RuntimeError("solver stopped")

    d = _beam(F)
    if driven:
        beam = d.node("beam")
        del beam.meta["load_n"]
        monkeypatch.setattr(strength, "_driven", lambda design: [(beam, {"on": "top"}, "joint load")])
    monkeypatch.setattr(fea, "solve", crash)
    (f,) = check.run(d, only="strength")
    assert f.path == "beam" and f.severity == "error" and "RuntimeError: solver stopped" in f.msg
