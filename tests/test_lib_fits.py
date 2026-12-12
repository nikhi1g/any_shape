"""lib.fits: ISO 286 limits held to the published tables, fits, printed allowances, the hole feature and
the drawing note."""
import pytest

from anyshape.lib import fits

# ISO 286-1:2010 Table 1, um, steps up to 3, 3-6, 6-10, 10-18, 18-30, 30-50, 50-80, 80-120 mm
IT = {5: [4, 5, 6, 8, 9, 11, 13, 15], 6: [6, 8, 9, 11, 13, 16, 19, 22], 7: [10, 12, 15, 18, 21, 25, 30, 35],
      8: [14, 18, 22, 27, 33, 39, 46, 54], 9: [25, 30, 36, 43, 52, 62, 74, 87],
      10: [40, 48, 58, 70, 84, 100, 120, 140], 11: [60, 75, 90, 110, 130, 160, 190, 220]}
IN_STEP = [2, 5, 8, 15, 25, 40, 60, 100]  # a size in each step
# ISO 286-2:2010, (upper, lower) deviation in um, one pair a step as above
PUBLISHED = {
    "H7": [(10, 0), (12, 0), (15, 0), (18, 0), (21, 0), (25, 0), (30, 0), (35, 0)],
    "H8": [(14, 0), (18, 0), (22, 0), (27, 0), (33, 0), (39, 0), (46, 0), (54, 0)],
    "H11": [(60, 0), (75, 0), (90, 0), (110, 0), (130, 0), (160, 0), (190, 0), (220, 0)],
    "g6": [(-2, -8), (-4, -12), (-5, -14), (-6, -17), (-7, -20), (-9, -25), (-10, -29), (-12, -34)],
    "h6": [(0, -6), (0, -8), (0, -9), (0, -11), (0, -13), (0, -16), (0, -19), (0, -22)],
    "k6": [(6, 0), (9, 1), (10, 1), (12, 1), (15, 2), (18, 2), (21, 2), (25, 3)],
    "p6": [(12, 6), (20, 12), (24, 15), (29, 18), (35, 22), (42, 26), (51, 32), (59, 37)],
    "f7": [(-6, -16), (-10, -22), (-13, -28), (-16, -34), (-20, -41), (-25, -50), (-30, -60), (-36, -71)],
    "e8": [(-14, -28), (-20, -38), (-25, -47), (-32, -59), (-40, -73), (-50, -89), (-60, -106), (-72, -126)],
    "m6": [(8, 2), (12, 4), (15, 6), (18, 7), (21, 8), (25, 9), (30, 11), (35, 13)],
    "n6": [(10, 4), (16, 8), (19, 10), (23, 12), (28, 15), (33, 17), (39, 20), (45, 23)],
    "K7": [(0, -10), (3, -9), (5, -10), (6, -12), (6, -15), (7, -18), (9, -21), (10, -25)],
    "M7": [(-2, -12), (0, -12), (0, -15), (0, -18), (0, -21), (0, -25), (0, -30), (0, -35)],
    "N7": [(-4, -14), (-4, -16), (-4, -19), (-5, -23), (-7, -28), (-8, -33), (-9, -39), (-10, -45)],
    "P7": [(-6, -16), (-8, -20), (-9, -24), (-11, -29), (-14, -35), (-17, -42), (-21, -51), (-24, -59)],
}


@pytest.mark.parametrize("n,cls,up,lo", [
    (10, "H7", 0.015, 0), (10, "g6", -0.005, -0.014), (10, "p6", 0.024, 0.015),
    (25, "H7", 0.021, 0), (25, "g6", -0.007, -0.020), (25, "p6", 0.035, 0.022)])
def test_published_values_at_10_and_25(n, cls, up, lo):
    lim = fits.limits(n, cls)
    assert (lim["upper"], lim["lower"]) == (pytest.approx(up), pytest.approx(lo))
    assert lim["max"] == pytest.approx(n + up) and lim["min"] == pytest.approx(n + lo)
    assert lim["kind"] == "computed" and "ISO 286" in lim["source"]


@pytest.mark.parametrize("grade", sorted(IT))
def test_tolerance_grades_match_table_1(grade):
    assert [fits.it(grade, n) for n in IN_STEP] == IT[grade]


@pytest.mark.parametrize("cls", sorted(PUBLISHED))
def test_every_class_matches_the_tables_in_every_step(cls):
    got = [tuple(round(v * 1000) for v in (fits.limits(n, cls)["upper"], fits.limits(n, cls)["lower"])) for n in IN_STEP]
    assert got == PUBLISHED[cls]


def test_the_formula_carries_most_cells():
    # the published tables override the rounded formula only where they depart from it
    assert len(fits._IT_TABLE) <= 13 and len(fits._FD_TABLE) <= 7
    assert sum(k != 0 for _, k in fits._FD_TABLE) <= 1  # all but n at 80 to 120 mm in the step up to 3 mm


def test_steps_include_their_upper_bound():
    assert fits.text(10, "H7") == fits.text(6.01, "H7") == "+0.015/0"
    assert fits.text(10.01, "H7") == "+0.018/0"
    assert fits.text(1, "g6") == fits.text(3, "g6") == "-0.002/-0.008"
    assert fits.text(120, "H7") == "+0.035/0"
    for bad in (0.5, 120.5, float("nan"), -3):
        with pytest.raises(ValueError, match="1 to 120 mm"):
            fits.limits(bad, "H7")


def test_holes_mirror_their_shafts():
    assert fits.text(10, "F7") == "+0.028/+0.013" and fits.text(10, "G7") == "+0.020/+0.005"
    assert fits.text(25, "E8") == "+0.073/+0.040"
    # special rule to IT8 (P to IT7), general rule past it
    assert [fits.text(25, c) for c in ("K6", "K8", "M6", "M8", "N6", "N8", "P6", "P8")] == [
        "+0.002/-0.011", "+0.010/-0.023", "-0.004/-0.017", "+0.004/-0.029", "-0.011/-0.024", "-0.003/-0.036",
        "-0.018/-0.031", "-0.022/-0.055"]


@pytest.mark.parametrize("cls", ["J7", "js6", "K5", "N9", "x6", "H12", "H", "7", "", "H7/g6"])
def test_unknown_classes_are_refused(cls):
    with pytest.raises(ValueError, match="must be a hole"):
        fits.limits(10, cls)


def test_fit_clearance_and_type():
    f = fits.fit(25, "H7/g6")
    assert (f["min_clearance"], f["max_clearance"], f["type"]) == (pytest.approx(0.007), pytest.approx(0.041), "clearance")
    assert f["hole"]["class"] == "H7" and f["shaft"]["class"] == "g6" and f["kind"] == "computed"
    p = fits.fit(25, "H7/p6")
    assert (p["min_clearance"], p["max_clearance"], p["type"]) == (pytest.approx(-0.035), pytest.approx(-0.001), "interference")
    k = fits.fit(10, "H7 / k6")
    assert (k["min_clearance"], k["max_clearance"], k["type"]) == (pytest.approx(-0.010), pytest.approx(0.014), "transition")
    h = fits.fit(10, "H7/h6")  # the extreme case: no clearance at the least is still a clearance fit
    assert (h["min_clearance"], h["type"]) == (0, "clearance")
    assert fits.fit(100, "H11/e8")["max_clearance"] == pytest.approx(0.346)
    for bad in ("g6/H7", "H7", "H7/g6/h6", "h7/g6"):
        with pytest.raises(ValueError, match="hole class over a shaft"):
            fits.fit(25, bad)


def test_limits_read_as_a_drawing_writes_them():
    assert fits.text(10, "H7") == "+0.015/0" and fits.text(10 + 1e-9, "H7") == "+0.015/0"
    assert fits.text(25, "p6") == "+0.035/+0.022" and fits.text(25, "h6") == "0/-0.013"


def test_printed_allowances_are_sourced_estimates():
    sizes = [fits.printed(k)["allowance"] for k in ("press", "slide", "loose")]
    assert sizes == sorted(sizes) and sizes[0] > 0
    for k in fits.PRINTED:
        p = fits.printed(k)
        assert p["kind"] == "estimate" and p["source"].count("https://") == 2 and fits.READ in p["source"]
    with pytest.raises(ValueError, match="press, slide, loose"):
        fits.printed("snug")


def test_hole_diameter_for_each_fit():
    assert fits.hole_d(10, None) == 10 and fits.hole_d(10, "H7") == 10
    assert fits.hole_d(10, "slide") == pytest.approx(10.4) and fits.hole_d(8, "press") == pytest.approx(8.1)
    assert fits.hole_d(22, -0.05) == pytest.approx(21.95) and fits.hole_d(10, 0.2) == pytest.approx(10.2)
    with pytest.raises(ValueError, match="shaft class"):
        fits.hole_d(10, "g6")
    with pytest.raises(ValueError, match="1 to 120 mm"):
        fits.hole_d(200, "H7")


# -- the kernel: the hole feature and the drawing -----------------------------------------------

def test_hole_feature_takes_a_fit():
    from anyshape.lib import features
    assert features.holes(10, 4, [(0, 0)], fit="H7").bounding_box().size.X == pytest.approx(10)
    assert features.holes(10, 4, [(0, 0)], fit="loose").bounding_box().size.X == pytest.approx(10.8)
    assert features.holes(10, 4, [(0, 0)]).bounding_box().size.X == pytest.approx(10)
    with pytest.raises(ValueError, match="shaft class"):
        features.holes(10, 4, [(0, 0)], fit="p6")
    assert features.bearing_seat("608", "press").bounding_box().size.X == pytest.approx(22.1)
    assert features.bearing_seat("608", "H7").bounding_box().size.X == pytest.approx(22)
    assert features.bearing_seat("608", -0.05).bounding_box().size.X == pytest.approx(21.95)


def test_drawing_prints_the_class_with_its_limits():
    import build123d as bd
    from anyshape.draw import sheet_for
    from anyshape.lib import features
    from anyshape.model import Design
    plate = bd.Box(40, 30, 10) - bd.Pos(0, 0, 5) * features.holes(10, 10, [(0, 0)], fit="H7")
    rows = lambda cls: [r[4:8] for r in sheet_for(Design.of({"p": (plate, {"meta": {"holes": {"10": cls}}})}, name="f"), "p").info["holes"]]  # noqa: E731
    assert rows("H7") == [["Ø10 H7", "THRU", "1", "+0.015/0"]]
    assert rows("JS9") == [["Ø10 JS9", "THRU", "1", ""]]  # a class lib.fits does not hold: the class alone
