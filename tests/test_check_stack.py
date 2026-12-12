from pytest import approx, raises

from anyshape.check.stack import iso2768_m, stack


def test_stack_against_hand_calculation():
    # Housing bore 50 +0.1/-0.1 holds two parts 20 +/-0.05 and 29.8 +/-0.05.
    # Hand: gap nominal 50 - 20 - 29.8 = 0.2.
    # Worst case: 0.2 +/- (0.1 + 0.05 + 0.05) = 0.0 .. 0.4.
    # RSS: 0.2 +/- sqrt(0.1^2 + 0.05^2 + 0.05^2) = 0.2 +/- 0.122474 = 0.077526 .. 0.322474.
    g = stack([(50, 0.1, 0.1), (-20, 0.05, 0.05), (-29.8, 0.05, 0.05)])
    assert g["nominal"] == approx(0.2)
    assert g["worst_case"] == approx((0.0, 0.4))
    assert g["rss"] == approx((0.077526, 0.322474), abs=1e-6)
    assert "ISO 2768" not in g["source"]


def test_iso2768_m_defaults():
    # Hand: 50 is over 30 to 120, +/-0.3; 20 is over 6 to 30, +/-0.2. Gap 30 +/- 0.5 worst case.
    assert iso2768_m(50) == 0.3 and iso2768_m(20) == 0.2 and iso2768_m(3) == 0.1
    g = stack([(50,), (-20, None, None)])
    assert g["worst_case"] == approx((29.5, 30.5))
    assert g["rss"] == approx((30 - 0.360555, 30 + 0.360555), abs=1e-6)
    assert g["iso2768_m_defaults"] == [0, 1] and "ISO 2768-1" in g["source"]
    with raises(ValueError):
        iso2768_m(0.2)


def test_asymmetric_decreasing_dimension():
    # 10 +0.2/-0 minus 4 +0.1/-0.3: max 10.2 - 3.7 = 6.5, min 10 - 4.1 = 5.9.
    g = stack([(10, 0.2, 0.0), (-4, 0.1, 0.3)])
    assert g["worst_case"] == approx((5.9, 6.5))


# -- the text `calc stack` reads, and the requirement helper (p_stack) ---------------------------
from anyshape.check.requirements import requirements  # noqa: E402
from anyshape.check.stack import parse, stack_gap  # noqa: E402
from anyshape.model import Design, Node  # noqa: E402
from anyshape.sim import calc  # noqa: E402


def test_parse_reads_symmetric_asymmetric_subtracted_and_bare_dimensions():
    assert parse("10+-0.1, 20+0.05-0, -29.8") == [(10, 0.1, 0.1), (20, 0.05, 0), (-29.8,)]
    # a shaft 20 g6 is 20 -0.007/-0.020: both deviations below nominal, either order
    assert parse("20-0.007-0.020; 20-0.020-0.007") == [(20, -0.007, 0.02)] * 2
    assert parse(" 5 +/- 0.1 , 3 ± 0.05 ,") == [(5, 0.1, 0.1), (3, 0.05, 0.05)]
    g = stack(parse("20+0.021-0, -20-0.007-0.020"))  # H7/g6 at 20: clearance 0.007 to 0.041
    assert g["worst_case"] == approx((0.007, 0.041))
    for bad, said in [("20+0.05", "both deviations"), ("10 20", "no spaces"), ("x", "cannot read"),
                      ("", "no dimensions"), ("10-0.2+-0.1", "cannot read")]:
        with raises(ValueError, match=said):
            parse(bad)
    with raises(ValueError, match="upper limit"):
        stack([(10, -0.2, 0.1)])


def test_calc_stack_against_hand_numbers():
    # 10 +-0.1, 20 +0.05/-0, minus 29.8 with no tolerance: ISO 2768-1 m over 6 to 30 is +-0.2.
    # Nominal 10 + 20 - 29.8 = 0.2. Worst case: max 0.2 + 0.1 + 0.05 + 0.2 = 0.55,
    # min 0.2 - 0.1 - 0 - 0.2 = -0.1. RSS: centre 0.2 + 0.025 = 0.225,
    # half sqrt(0.1^2 + 0.025^2 + 0.2^2) = sqrt(0.050625) = 0.225, so 0 to 0.45.
    r = calc.run("stack", dims="10+-0.1, 20+0.05-0, -29.8")
    assert (r["nominal"], r["wc_min"], r["wc_max"]) == approx((0.2, -0.1, 0.55))
    assert (r["rss_min"], r["rss_max"]) == approx((0.0, 0.45))
    assert r["iso2768_m"] == "3" and "ISO 2768-1" in r["source"] and r["kind"] == "computed"
    assert calc.run("stack", dims=[(50, 0.1, 0.1), (-20, 0.05, 0.05)])["iso2768_m"] is None
    with raises(calc.OutOfRange):
        calc.run("stack", dims="1e308+-1, 1e308+-1")


def _design(**extra_meta):
    root = Node("", "box_and_lid", "assembly")
    root.children = [
        Node("box", "box", "made", process="fdm", params={"inner_w": 60.0}),
        Node("lid", "lid", "made", process="cnc", params={"width": 56.5}),
        Node("shim", "shim", "made", process="laser", params={"t": 3.0}, meta=dict(extra_meta)),
        Node("bearing", "bearing", "bought", params={"B": 7.0}),
    ]
    return Design(None, root)


def test_stack_gap_takes_each_part_its_process_tolerance():
    # box FDM 60 +-0.2 (estimate), lid CNC 56.5 under ISO 2768-1 m (30 to 120: +-0.3, datasheet),
    # shim laser 3 +-0.1 (estimate). Gap 60 - 56.5 - 3 = 0.5. Worst case 0.5 +- 0.6 = -0.1 to 1.1.
    # RSS 0.5 +- sqrt(0.04 + 0.09 + 0.01) = 0.5 +- 0.374166 = 0.125834 to 0.874166.
    d = _design()
    links = [("box", "inner_w"), ("lid", "width"), ("shim", "t")]
    g = stack_gap(d, links)
    assert g.nominal == approx(0.5) and g.worst_case == approx((-0.1, 1.1))
    assert g.rss == approx((0.125834, 0.874166), abs=1e-6)
    ok, msg = g
    assert ok is False and "worst case -0.1 to 1.1" in msg and "box.inner_w 60 +-0.2 (estimate)" in msg
    tol = {r["path"]: (r["plus"], r["kind"], r["source"]) for r in g.chain}
    assert tol["box"][:2] == (0.2, "estimate") and "FDM" in tol["box"][2]
    assert tol["lid"][:2] == (0.3, "datasheet") and "ISO 2768-1" in tol["lid"][2]
    assert tol["shim"][:2] == (0.1, "estimate") and "laser" in tol["shim"][2].lower()
    assert stack_gap(d, links, method="rss")[0] is True
    assert stack_gap(d, links, sign="+--", min_gap=0.2, method="rss")[0] is False
    # the same chain written the other way round: the lid and shim stand out of the box
    assert stack_gap(d, links, sign=[-1, 1, 1], min_gap=None, max_gap=0.0).worst_case == approx((-1.1, 0.1))


def test_stack_gap_inside_a_requirement():
    d = _design()

    def lid_fits(design):
        """The lid and shim go into the box at every tolerance."""
        return stack_gap(design, [("box", "inner_w"), ("lid", "width"), ("shim", "t")])

    def lid_fits_statistically(design):
        return stack_gap(design, [("box", "inner_w"), ("lid", "width"), ("shim", "t")], method="rss")

    d.requirements = [lid_fits, lid_fits_statistically]
    fail, ok = requirements(d)
    assert fail.code == "requirement.fail" and fail.msg.startswith("lid_fits: gap 0.5 mm, worst case -0.1")
    assert ok.code == "requirement.ok" and "RSS 0.1258 to 0.8742" in ok.msg


def test_stack_gap_tolerance_from_the_part_or_the_link_and_clear_refusals():
    # a stated tolerance wins over the process: +0.05/-0 on the shim, or ISO 2768-1 f (3 mm: +-0.05)
    g = stack_gap(_design(tolerance="+0.05-0"), [("box", "inner_w"), ("shim", "t")])
    assert g.chain[1][("plus")] == 0.05 and g.chain[1]["minus"] == 0 and g.chain[1]["kind"] == "datasheet"
    assert g.worst_case == approx((57 - 0.2 - 0.05, 57 + 0.2))
    g = stack_gap(_design(tolerance="ISO 2768-1 f"), [("box", "inner_w"), ("shim", "t")])
    assert g.chain[1]["plus"] == 0.05 and "class f" in g.chain[1]["source"]
    # a bought part names no process: the link gives its tolerance (608 bearing width 7 -0.12, estimate)
    with raises(ValueError, match="names no process"):
        stack_gap(_design(), [("box", "inner_w"), ("bearing", "B")])
    g = stack_gap(_design(), [("box", "inner_w"), ("bearing", "B", "+0-0.12")])
    assert g.worst_case == approx((53 - 0.2, 53 + 0.2 + 0.12))
    assert stack_gap(_design(), [("box", "inner_w"), ("bearing", "B", (0.0, 0.12))]).worst_case == g.worst_case
    with raises(KeyError, match="no parameter 'depth'; it has inner_w"):
        stack_gap(_design(), [("box", "depth")])
    with raises(ValueError, match="one \\+ or - per link"):
        stack_gap(_design(), [("box", "inner_w"), ("lid", "width")], sign="+")


def test_stack_gap_takes_a_size_the_part_keeps_no_parameter_for_and_free_dimensions():
    # the case's inner width 41.2 is no parameter: ("box", 41.2) still takes the box's FDM +-0.2.
    # The CNC lid's 30 is in ISO 2768-1 m's 6 to 30 row: +-0.2. A 608 bearing 7 +0/-0.12 (estimate
    # here) and a bare 3 (ISO 2768-1 m: +-0.1, datasheet). Gap 41.2 - 30 - 7 - 3 = 1.2;
    # worst case max 1.2 + 0.2 + 0.2 + 0.12 + 0.1 = 1.82, min 1.2 - 0.2 - 0.2 - 0 - 0.1 = 0.7.
    g = stack_gap(_design(), [("box", 41.2), ("lid", 30.0), "7+0-0.12", 3])
    assert g.nominal == approx(1.2) and g.worst_case == approx((0.7, 1.82))
    assert [r["kind"] for r in g.chain] == ["estimate", "datasheet", "estimate", "datasheet"]
    assert g.chain[1]["plus"] == 0.2
    assert g[1].endswith("- 7 +0/-0.12 (estimate) - 3 +-0.1 (datasheet)") and "box 41.2 +-0.2" in g[1]
    with raises(ValueError, match="one dimension per link"):
        stack_gap(_design(), [("box", 41.2), "1, 2"])
