import math

import pytest

from anyshape.model import Design


def _tower(w=100.0, d=60.0, h=300.0):
    from build123d import Box, Pos
    return Design.of({"tower": Pos(0, 0, h / 2) * Box(w, d, h)})


def test_box_on_level_ground_margin_is_half_the_short_side():
    from anyshape.sim.statics import tipping
    r = tipping(_tower())
    assert r["stable"] and r["margin_mm"] == pytest.approx(30.0, abs=0.1)
    assert r["critical_slope_deg"] == pytest.approx(math.degrees(math.atan(30 / 150)), abs=0.05)
    assert {p[1] for p in r["axis"]} in ({30.0}, {-30.0})


def test_h_research_tipping_states_its_validity_and_its_kind_is_its_masses():
    """A tipping result is no stronger than the masses it rests on, and says what it leaves out."""
    from anyshape.sim.statics import tipping
    r = tipping(_tower())
    assert r["kind"] == r["mass_kind"] and "static" in r["valid"] and "inertial" in r["valid"]


def test_slope_beyond_critical_tips_and_side_force_matches_hand_moment():
    from anyshape.sim.statics import tipping
    d = _tower()
    crit = math.degrees(math.atan(30 / 150))
    assert tipping(d, slope_deg=crit - 1)["stable"]
    assert not tipping(d, slope_deg=crit + 1)["stable"]
    r0 = tipping(d)
    W = r0["mass_g"] / 1000 * 9.80665
    F = W * 30 / 300  # at the top, 300 mm up: exactly the restoring moment W * 30
    assert tipping(d, force=F * 0.95, at=(0, 0, 300))["stable"]
    assert not tipping(d, force=F * 1.05, at=(0, 0, 300))["stable"]


def test_offset_mass_on_two_parts_and_lowest_contact_only():
    from build123d import Box, Pos
    from anyshape.sim.statics import tipping
    d = Design.of({"base": Pos(0, 0, 5) * Box(200, 200, 10),
                   "arm": Pos(150, 0, 15) * Box(100, 20, 10)})  # hangs over the +X edge, above ground
    r = tipping(d)
    assert r["polygon"] and max(p[0] for p in r["polygon"]) == pytest.approx(100, abs=0.01)
    assert r["com"][0] > 0 and r["stable"]
    heavy = Design.of({"base": Pos(0, 0, 5) * Box(200, 200, 10),
                       "arm": (Pos(150, 0, 15) * Box(100, 20, 10), {"meta": {"mass_g": 100000}})})
    assert not tipping(heavy)["stable"]


def test_stability_check_findings():
    from build123d import Box, Pos
    from anyshape.sim.checks import stability
    ok = stability(_tower())
    assert [f.code for f in ok] == ["stability.margin"]
    pencil = Design.of({"p": Pos(0, 0, 5) * Box(10, 10, 10),
                        "top": (Pos(35, 0, 15) * Box(60, 10, 10), {"meta": {"mass_g": 5000}})})  # touches p
    assert stability(pencil)[0].severity == "error"


def test_bolt_group_matches_the_circle_formula_and_hand_case():
    from anyshape.sim import calc
    from anyshape.sim.statics import bolt_group
    r = 50.0
    bolts = [(r * math.cos(a), r * math.sin(a)) for a in (0, math.pi / 2, math.pi, 3 * math.pi / 2)]
    g = bolt_group(bolts, force=(0, -1000), at=(200, 0), d=8)
    c = calc.run("bolt_group", F=1000, e=200, n=4, r=r, d=8)["out"]
    assert g["max_n"] == pytest.approx(c["F_max"], rel=1e-6)  # the bolt nearest the load: shears add
    assert g["worst"] == 0 and g["stress_mpa"] == pytest.approx(c["shear"], rel=1e-3)
    centred = bolt_group(bolts, force=(0, -1000))
    assert centred["loads"] == [250.0] * 4


def test_lifting_force_is_reported_not_infinite():
    from anyshape.sim.statics import tipping
    r = tipping(_tower(), force=(0, 0, 1e6))
    assert r["stable"] is False and r["margin_mm"] is None and "lifts" in r["msg"]


def test_stability_warns_on_the_project_slope():
    from anyshape.sim.checks import stability

    class _P:
        def setting(self, k, default=None):
            return 20.0 if k == "struct.slope_deg" else default
    d = _tower()
    d.project = _P()
    f = stability(d)
    assert [x.code for x in f] == ["stability.margin", "stability.slope"] and f[1].severity == "warn"


def test_wheels_lying_on_their_sides_give_a_line_contact_polygon():
    from build123d import Box, Cylinder, Pos, Rot
    from anyshape.sim.statics import tipping
    parts = {"chassis": Pos(0, 0, 80) * Box(400, 300, 40)}
    for i, (x, y) in enumerate([(-150, -170), (150, -170), (-150, 170), (150, 170)]):
        parts[f"wheel{i}"] = Pos(x, y, 60) * Rot(90, 0, 0) * Cylinder(60, 30)  # axle along Y, touches z=0
    r = tipping(Design.of(parts))
    xs = sorted({p[0] for p in r["polygon"]})
    ys = sorted({p[1] for p in r["polygon"]})
    patch = (2 * 60 * 0.05) ** 0.5 + 0.01  # the slab sag allowance, plus the rounding of the output
    assert xs[0] == pytest.approx(-150, abs=patch) and xs[-1] == pytest.approx(150, abs=patch)
    assert ys[0] == pytest.approx(-185, abs=0.01) and ys[-1] == pytest.approx(185, abs=0.01)  # outer tyre edges
    assert r["stable"] and 150 <= r["margin_mm"] <= 150 + patch


def test_stability_push_setting():
    from anyshape.sim.checks import stability

    class _P:
        def __init__(self, push):
            self.push = push

        def setting(self, k, default=None):
            return self.push if k == "struct.push_n" else default
    d = _tower()
    W = 100 * 60 * 300 / 1000 * 9.80665 / 1000  # the fallback density of 1 g/cm3
    d.project = _P(W * 30 / 300 * 0.9)
    assert [f.code for f in stability(d)] == ["stability.margin"]
    d.project = _P(W * 30 / 300 * 1.1)
    assert [f.code for f in stability(d)] == ["stability.margin", "stability.push"]


def test_two_separate_machines_are_judged_one_by_one():
    from build123d import Box, Pos
    from anyshape.sim.checks import stability
    from anyshape.sim.statics import bodies
    d = Design.of({"station": Pos(0, 0, 50) * Box(200, 200, 100),
                   "quad": Pos(400, 0, 1050) * Box(80, 80, 30)})  # hovering a metre up, 400 mm away
    assert sorted(map(tuple, bodies(d))) == [("quad",), ("station",)]
    f = stability(d)
    assert {x.path for x in f} == {"quad", "station"} and all(x.severity == "info" for x in f)


def test_mass_points_keep_the_stated_kind_and_the_material_fact_kind():
    # review N5: a stated estimate stays an estimate; lumber's density is itself an estimate
    from build123d import Box, Pos
    from anyshape.sim.statics import mass_points
    d = Design.of({"motor": (Pos(0, 0, 50) * Box(100, 100, 100),
                             {"kind": "bought", "meta": {"mass_g": 6500, "mass_kind": "estimate"}}),
                   "spec": (Pos(300, 0, 50) * Box(100, 100, 100), {"kind": "bought", "meta": {"mass_g": 900}}),
                   "beam": (Pos(0, 300, 20) * Box(400, 89, 38), {"material": "lumber"}),
                   "plate": (Pos(300, 300, 5) * Box(100, 100, 10), {"material": "mild_steel"})})
    for n in d.leaves():
        n.props = {}  # the fallback path, as before mass properties are filled
    got = {i["node"].path: (i["mass_g"], i["kind"]) for i in mass_points(d)}
    assert got["motor"] == (6500.0, "estimate") and got["spec"] == (900.0, "datasheet")
    assert got["beam"][1] == "estimate" and got["plate"] == (pytest.approx(785.0), "computed")


def test_tipping_mass_equals_the_rolled_up_mass_and_counts_qty():
    from build123d import Box, Pos
    from anyshape.sim.statics import tipping
    d = Design.of({"base": (Pos(0, 0, 5) * Box(200, 200, 10), {"material": "mild_steel"}),
                   "weights": (Pos(0, 0, 15) * Box(20, 20, 10), {"material": "mild_steel", "qty": 3})})
    r = tipping(d)
    one = 20 * 20 * 10 * 7.85 / 1000
    assert r["mass_g"] == pytest.approx(200 * 200 * 10 * 7.85 / 1000 + 3 * one, rel=1e-4)
    if d.root.props.get("mass_g") is not None:
        assert r["mass_g"] == pytest.approx(d.root.props["mass_g"], rel=1e-4)


def _robot(dish_z=110.0, **dish_meta):
    from build123d import Box, Pos
    return Design.of({"deck": (Pos(0, 0, 50) * Box(200, 120, 100), {"meta": {"mass_g": 300}}),
                      "dish": (Pos(0, 0, dish_z) * Box(100, 100, 20),
                               {"kind": "reference", "meta": {"mass_g": 450, **dish_meta}}),
                      "table": (Pos(0, 0, -10) * Box(1000, 1000, 20), {"kind": "reference"}),
                      "cart": (Pos(600, 0, 100) * Box(200, 200, 200),
                               {"kind": "reference", "meta": {"mass_g": 20000}})})


def test_a_reference_riding_on_the_design_is_payload_and_the_ground_is_not():
    # review_agent: a dish on the butter robot's deck counts; the table under it and a cart beside it do not
    from anyshape.sim.statics import tipping
    r = tipping(_robot())
    assert r["payload"] == ["dish"] and r["mass_g"] == pytest.approx(750)
    assert r["com"][2] == pytest.approx((300 * 50 + 450 * 110) / 750, abs=0.01)
    empty = tipping(_robot(), payload=False)
    assert "payload" not in empty and empty["mass_g"] == pytest.approx(300)
    assert empty["critical_slope_deg"] > r["critical_slope_deg"]
    towed = tipping(_robot(towed=True))
    assert "payload" not in towed and towed["mass_g"] == pytest.approx(300)
    floating = tipping(_robot(dish_z=300.0))  # 180 mm above the deck: not resting on it
    assert "payload" not in floating


def test_stability_judges_the_worse_of_loaded_and_empty():
    from build123d import Box, Pos
    from anyshape.sim.checks import stability
    loaded = stability(_robot())
    assert loaded[0].code == "stability.margin" and "carrying dish" in loaded[0].msg
    mast = Design.of({"plate": (Pos(0, 0, 5) * Box(200, 200, 10), {"meta": {"mass_g": 300}}),
                      "mast": (Pos(0, 0, 210) * Box(20, 20, 400), {"meta": {"mass_g": 300}}),
                      "load": (Pos(0, 0, 20) * Box(150, 150, 20), {"kind": "reference", "meta": {"mass_g": 5000}})})
    f = stability(mast)  # a heavy load low on the plate steadies it: the empty mast is the worse case
    assert f[0].code == "stability.margin" and "without load" in f[0].msg


def test_an_empty_part_does_not_stop_tipping():
    # review_robust: one empty leaf made the whole design fail with 'An empty Compound has no center'
    from build123d import Compound
    from anyshape.sim.statics import tipping
    d = Design.of({"tower": _tower().world_shape("tower"), "ghost": Compound([])})
    assert tipping(d)["margin_mm"] == pytest.approx(30.0, abs=0.1)


def test_support_names_what_stands_on_the_ground():
    # examples_d via dyn: an arm reaching below its base plate must not stand on its jaws
    from build123d import Box, Pos
    from anyshape.sim.statics import stance, tipping
    d = Design.of({"plate": (Pos(0, 0, 50) * Box(200, 200, 10), {"meta": {"mass_g": 2000}}),
                   "arm": (Pos(150, 0, 25) * Box(100, 20, 50), {"meta": {"mass_g": 300}})})  # reaches below the plate
    lowest = tipping(d)
    held = tipping(d, support="plate")
    assert lowest["contact_z"] == pytest.approx(0.0) and held["contact_z"] == pytest.approx(45.0)
    assert max(p[0] for p in held["polygon"]) == pytest.approx(100, abs=0.01) and held["mass_g"] == pytest.approx(2300)
    st = stance(d, support="plate")
    assert tipping(d, stand=st)["polygon"] == held["polygon"]


@pytest.mark.parametrize("dx,dy,dz", [(500.0, -300.0, 0.0), (-1234.5, 77.0, 250.0)])
def test_tipping_does_not_depend_on_where_the_design_sits(dx, dy, dz):
    from build123d import Box, Pos
    from anyshape.sim.statics import tipping
    here = tipping(_tower(), slope_deg=5.0, force=2.0, at=(0, 0, 300))
    there = tipping(Design.of({"tower": Pos(dx, dy, dz + 150) * Box(100, 60, 300)}), slope_deg=5.0, force=2.0,
                    at=(dx, dy, dz + 300))
    for k in ("margin_mm", "critical_slope_deg", "mass_g", "height_mm"):
        assert there[k] == pytest.approx(here[k], abs=0.02), k
