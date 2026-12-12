"""lib.features: each helper gives a valid shape that adds or cuts as its doc says."""
import pytest

from anyshape.lib import features as f


def _plate():
    from build123d import Align, Box
    return Box(80, 80, 10, align=(Align.CENTER, Align.CENTER, Align.MAX))  # top face at Z=0


@pytest.mark.parametrize("cutter", [
    lambda: f.holes(3.4, 10, f.grid(2, 3, 20, 15)), lambda: f.holes(3.4, 10, f.polar(6, 25)),
    lambda: f.counterbore("M4", 10), lambda: f.countersink("M3", 10), lambda: f.stepper_mount("17", 10),
    lambda: f.servo_mount("micro", 10), lambda: f.bearing_seat("608", 0.1, 3), lambda: f.slot(30, 6, 10),
    lambda: f.heat_set_boss("M3")[1]], ids=["grid", "polar", "cbore", "csink", "nema", "servo", "bearing", "slot", "insert"])
def test_cutters_remove_material_below_zero(cutter):
    c = cutter()
    assert c.is_valid and c.bounding_box().max.Z == pytest.approx(0, abs=1e-6)
    plate = _plate()
    cut = plate - c
    assert cut.is_valid and 0 < cut.volume < plate.volume


@pytest.mark.parametrize("adder", [
    lambda: f.rib(30, 20, 2), lambda: f.snap_hook(), lambda: f.standoff("M3", 6), lambda: f.heat_set_boss("M3")[0],
    lambda: f.enclosure(60, 40, 30)[0], lambda: f.enclosure(60, 40, 30)[1]], ids=["rib", "snap", "standoff", "boss", "box", "lid"])
def test_adders_sit_on_zero(adder):
    a = adder()
    assert a.is_valid and a.volume > 0 and a.bounding_box().min.Z == pytest.approx(0, abs=1e-6)


def test_counts_and_sizes():
    assert len(f.grid(3, 2, 10, 10)) == 6 and f.clearance("M5") == 5.5
    c = f.holes(5, 4, f.grid(2, 2, 10, 10))
    assert c.volume == pytest.approx(4 * 3.14159265 * 2.5 ** 2 * 4, rel=1e-6)
    assert f.bearing_seat("608", -0.05).bounding_box().size.X == pytest.approx(21.95)


def test_safe_fillet_falls_back():
    from build123d import Box
    b = Box(10, 10, 10)
    out, r = f.safe_fillet(b, r=1)
    assert r == 1 and out.volume < b.volume
    out, r = f.safe_fillet(Box(10, 10, 1), r=20, tries=2)  # 20 and 10 both fail on a 1 mm plate
    assert r == 0 and out.volume == pytest.approx(100)
    out, r = f.safe_fillet(Box(10, 10, 1), r=1.6, tries=4)  # 1.6 fails, 0.8 or less works
    assert 0 < r < 1.6 and out.is_valid


def test_frame_members_and_cut_list():
    from anyshape.lib.features import frame
    shape, cuts = frame([(0, 0, 0), (400, 0, 0), (400, 300, 0), (0, 300, 0)], closed=True)
    assert cuts == [(0, 400.0), (1, 300.0), (2, 400.0), (3, 300.0)] and shape.is_valid
    bb = shape.bounding_box()
    assert bb.size.X == pytest.approx(420, abs=0.5) and bb.size.Y == pytest.approx(320, abs=0.5)
    shape, cuts = frame([(0, 0, 0), (0, 0, 500)], profile=("square", 25, 2))
    assert cuts == [(0, 500.0)] and shape.bounding_box().size.Z == pytest.approx(500)
    for bad in ([(0, 0, 0)], [(0, 0, 0), (0, 0, 0)]):
        with pytest.raises(ValueError, match="must"):
            frame(bad)
    with pytest.raises(ValueError, match="must be"):
        frame([(0, 0, 0), (1, 0, 0)], profile="9999")
