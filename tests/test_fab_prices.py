"""fab.cost against published prices (docs/research/prices.md, read 2026-12-12).

The bands are what the comparison in anyshape/fab/prices.md found; a rate change that leaves them
should come with a new comparison.
"""
import pytest

from anyshape.model import Design

bd = pytest.importorskip("build123d")
IN = 25.4


def est(shape, process, rates="service", **fields):
    from anyshape.fab.cost import estimate
    return estimate(Design.of({"p": (shape, fields)}), "p", process=process, rates=rates)


def test_laser_plate_vs_sendcutsend():
    # 5052 aluminium, 0.250 in, 4 x 2 in, one part: 7.23 USD
    e = est(bd.Box(4 * IN, 2 * IN, 0.25 * IN), "laser", material="aluminium 5052")
    assert 0.6 < e["cost_usd"] / 7.23 < 1.4


def test_mjf_cube_vs_jlc3dp():
    # 0.275 USD/g PA12; a 30 mm cube is 27 cm3, 25.7 g: 7.05 USD before post-processing
    e = est(bd.Box(30, 30, 30), "sls", material="PA12")
    assert 1.0 < e["cost_usd"] / 7.05 < 2.0


def test_fdm_material_vs_waterloo():
    # a cost-recovery lab charges 0.06 USD per gram of PLA: the service model's material term
    e = est(bd.Box(50, 50, 30), "fdm", material="PLA")
    filament = next(b for b in e["breakdown"] if b["item"] == "filament")["usd"]
    assert filament == pytest.approx(0.06 * e["grams"], abs=0.01)


def test_cnc_bracket_within_published_range():
    # Protolabs: "can start around 100 USD"; RapidDirect: simple aluminium parts 350 USD each at 10
    part = (bd.Box(80, 50, 15) - bd.Pos(0, 0, 4) * bd.fillet(bd.Box(60, 30, 8).edges().filter_by(bd.Axis.Z), 4)
            - bd.Pos(30, 0, 0) * bd.Cylinder(3, 15) - bd.Pos(-30, 0, 0) * bd.Cylinder(3, 15))
    e = est(part, "cnc", material="aluminium")
    assert 100 <= e["cost_usd"] <= 350


def test_hobby_fdm_vs_material_and_power():
    # 100 g of PETG at 25.49 USD/kg is 2.55 USD; 80 W for the print is cents; wear is the rest
    e = est(bd.Box(50, 50, 30), "fdm", rates="hobby", material="PETG")
    from anyshape.fab.common import material_price
    lib = material_price("PETG")
    filament = next(b for b in e["breakdown"] if b["item"] == "filament")["usd"]
    assert filament == pytest.approx(e["grams"] / 1000 * (lib["v"] if lib else 25.49), abs=0.01)
    if lib:  # the library's price is within 25 % of the Prusament spool read by the scout
        assert 0.75 < lib["v"] / 25.49 < 1.25


def test_laser_thicker_costs_more():
    # SendCutSend: the same 304 stainless bracket costs 0.49 USD (14 %) more at 0.060 in than at 0.048 in;
    # the model gives about 0.2 USD (the gap in anyshape/fab/prices.md)
    a = est(bd.Box(100, 50, 0.048 * IN), "laser", material="stainless 304")
    b = est(bd.Box(100, 50, 0.060 * IN), "laser", material="stainless 304")
    assert 0.1 < b["cost_usd"] - a["cost_usd"] < 0.6


def test_cnc_quantity_curve_vs_rapiddirect():
    # RapidDirect: simple aluminium CNC parts about 9.05 USD each at 1,000 (estimate)
    from anyshape.fab.cost import estimate
    part = (bd.Box(80, 50, 15) - bd.Pos(0, 0, 4) * bd.fillet(bd.Box(60, 30, 8).edges().filter_by(bd.Axis.Z), 4)
            - bd.Pos(30, 0, 0) * bd.Cylinder(3, 15) - bd.Pos(-30, 0, 0) * bd.Cylinder(3, 15))  # the bracket above
    d = Design.of({"p": (part, {"material": "aluminium"})})
    one = estimate(d, "p", process="cnc", rates="service")
    many = estimate(d, "p", process="cnc", rates="service", units=1000)
    assert 0.5 < many["cost_usd"] / 9.05 < 2.0
    assert one["cost_usd"] / many["cost_usd"] > 10  # setups dominate one part


def test_cnc_bracket_equals_the_hand_sum_at_1_10_and_1000():
    # numbers2, by hand from rates.json (service): stock (80+6)(50+6)(15+6) = 101.136 cm3 of aluminium at
    # 2.70 g/cm3, 15.7 USD/kg, markup 1.5 = 6.43 USD; cutting (removed / 8 cm3/min + area / 15 cm2/min) at
    # 80 USD/h, times n^log2(0.9) over a batch of n; two setups of 0.5 h and 1 h of programming, 160 USD / n
    import math
    from anyshape.fab.cost import estimate
    part = (bd.Box(80, 50, 15) - bd.Pos(0, 0, 4) * bd.fillet(bd.Box(60, 30, 8).edges().filter_by(bd.Axis.Z), 4)
            - bd.Pos(30, 0, 0) * bd.Cylinder(3, 15) - bd.Pos(-30, 0, 0) * bd.Cylinder(3, 15))
    d = Design.of({"p": (part, {"material": "aluminium"})})
    stock_cm3 = 86 * 56 * 21 / 1000
    stock = stock_cm3 * 2.70 / 1000 * 15.7 * 1.5
    cut = ((stock_cm3 - part.volume / 1000) / 8 + part.area / 100 / 15) / 60 * 80
    for n, printed in ((1, 187.55), (10, 37.32), (1000, 13.98)):  # the figures anyshape/fab/prices.md states
        e = estimate(d, "p", process="cnc", rates="service", units=n)
        hand = stock + cut * n ** math.log2(0.9) + 160 / n
        assert e["cost_usd"] == pytest.approx(hand, abs=0.02) and hand == pytest.approx(printed, abs=0.05), n
        assert e["kind"] == "estimate"
