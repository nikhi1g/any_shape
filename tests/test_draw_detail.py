import math

import pytest

from anyshape.draw.detail import detail


def test_detail_counts_clipped_edges():
    # Square 0..20; circle at a corner (0, 0) r 5 cuts the two edges that meet there.
    sq = [[(0, 0), (20, 0), (20, 20), (0, 20), (0, 0)]]
    body, mark, cut = detail(sq, (0, 0), 5, scale=2, label="B", at=(100, 100))
    assert cut == 2
    assert body.count("<line") == 2
    assert "DETAIL B (2:1)" in body and 'r="10"' in body
    assert 'r="5"' in mark and ">B<" in mark
    with pytest.raises(ValueError):
        detail(sq, (0, 0), 5, scale=3)


def test_clip_arc_keeps_the_inside_and_joins_across_zero():
    from anyshape.draw.detail import _clip_arc
    # a unit circle at the origin cut by a circle of r 1 at (1, 0): the piece from -60 to 60 deg
    keep, cut = _clip_arc(0, 0, 1, 0.0, 360.0, (1, 0), 1)
    assert cut and len(keep) == 1
    assert abs(keep[0][0] - 300.0) < 1e-6 and abs(keep[0][1] - 420.0) < 1e-6
    assert _clip_arc(0, 0, 1, 0.0, 360.0, (0, 0), 5) == ([(0.0, 360.0)], False)  # wholly inside, uncut
    assert _clip_arc(0, 0, 1, 0.0, 360.0, (9, 0), 1) == ([], False)


def test_parse_detail():
    from anyshape.commands.draw import parse_detail
    assert parse_detail("10,-5,3") == ("top", 10.0, -5.0, 3.0, None)
    assert parse_detail("front:1.5,2,4,5:1") == ("front", 1.5, 2.0, 4.0, 5.0)
    assert parse_detail("right:0,0,2,1:2")[4] == 0.5
    for bad in ("1,2", "a,b,c", "1,2,0", "1,2,3,4,5", "1,2,3,x"):
        with pytest.raises(ValueError):
            parse_detail(bad)


@pytest.fixture(scope="module")
def plate():
    """160 x 100 x 8 plate: an M4 tapped hole 6 deep at (-40, 20) and a 1 mm wide, 1 mm deep groove at x=40."""
    bd = pytest.importorskip("build123d")
    from anyshape.direct import ops
    from anyshape.model import Design
    o = [{"id": "a1", "op": "box", "size": [160, 100, 8], "pos": [0, 0, 0]},
         {"id": "a2", "op": "hole", "size": "M4", "kind": "tap", "pos": [-40, 20, 8], "depth": 6}]
    shape = ops.build(o) - bd.Pos(40, 0, 7.5) * bd.Box(1, 100, 1)
    return Design.of({"plate": (shape, {"process": "cnc", "material": "6061", "meta": {"ops": o}})}, name="demo")


def _inside(it, c, R):
    pts = [it[2:4], it[4:6]] if it[0] == "line" else [it[2:4]]
    return all(math.dist(p, c) <= R + 1e-6 for p in pts)


def test_a_groove_smaller_than_2mm_gets_a_detail(plate):
    from anyshape.draw import sheet_for
    from anyshape.draw.dl import text_collisions
    sh = sheet_for(plate, "plate")
    s = sh.info["scale"]
    assert 1.0 * s < 2.0  # the groove is drawn under 2 mm wide
    (d,) = sh.info["details"]
    assert d["auto"] and d["label"] == "A" and d["scale_text"] == "5:1" and d["view"] == "front"
    assert abs(d["at"][0] - 40) < 1e-3 and abs(d["at"][1] - 7.5) < 1e-3
    at, R = d["sheet_at"], d["r"] * d["scale"]
    assert [i for i in sh.items if i[0] == "arc" and i[1] == "thin" and abs(i[4] - R) < 1e-6 and i[2:4] == at]
    assert "DETAIL A (5:1)" in [t[4] for t in sh.texts()] and "A" in [t[4] for t in sh.texts()]
    walls = sorted({round(i[2], 3) for i in sh.items if i[0] == "line" and i[1] == "visible" and abs(i[2] - i[4]) < 1e-9
                    and _inside(i, at, R)})
    assert len(walls) == 2 and abs(walls[1] - walls[0] - 5.0) < 1e-3  # the 1 mm groove, five times
    assert text_collisions(sh) == []
    fr = sh.info["frame"]
    assert fr[0] < at[0] - R and at[0] + R < fr[2] and fr[1] < at[1] - R and at[1] + R < fr[3]
    others = sh.views[:-1]  # the detail stays clear of every view
    assert not any(b[0] < at[0] + R and at[0] - R < b[2] and b[1] < at[1] + R and at[1] - R < b[3] for b in others)


def test_asked_detail_of_the_tapped_hole(plate):
    from anyshape.draw import sheet_for
    from anyshape.draw.dl import text_collisions
    sh = sheet_for(plate, "plate", section=True, details=[("top", -40, 20, 4, 5)])
    b, c = sh.info["details"]
    assert (b["label"], b["auto"], c["label"], c["auto"]) == ("B", False, "C", True)  # A is the section
    at, k = b["sheet_at"], 5 / sh.info["scale"]
    near = [i for i in sh.items if i[0] == "arc" and math.dist(i[2:4], at) < 1e-6]
    assert [i[5:7] for i in near if i[1] == "thin" and abs(i[4] - 2.0 * 5) < 1e-6] == [(90.0, 360.0)]
    assert [i for i in near if i[1] == "visible" and abs(i[4] - 3.242 / 2 * k * sh.info["scale"]) < 1e-3]
    assert text_collisions(sh) == []


def test_detail_errors(plate):
    from anyshape.draw import sheet_for
    with pytest.raises(ValueError, match="no room"):
        sheet_for(plate, "plate", details=[("top", 0, 0, 60, 5)])
    with pytest.raises(ValueError, match="off the top view"):
        sheet_for(plate, "plate", details=[("top", 500, 0, 2, 5)])
    with pytest.raises(ValueError, match="enlarge"):
        sheet_for(plate, "plate", details=[("top", 0, 0, 2, 1)])
    with pytest.raises(ValueError, match="no right view"):
        sheet_for(plate, "plate", details=[("right", 0, 0, 2, 5)])
