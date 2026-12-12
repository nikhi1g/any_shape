import pytest

bd = pytest.importorskip("build123d")

from anyshape.fab.overhang import overhangs


def test_t_shape_overhang_is_the_underside_of_the_bar():
    # Stem 10x10x20 on the bed, bar 30x10x5 on top: the bar's underside, 2 x 10x10, overhangs.
    stem = bd.Box(10, 10, 20, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    bar = bd.Pos(0, 0, 20) * bd.Box(30, 10, 5, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    t = stem + bar
    r = overhangs(t)
    assert r["total"] == pytest.approx(200.0, rel=1e-3)
    fl = t.faces()
    for i in r["faces"]:
        assert fl[i].normal_at().Z < -0.7
        assert fl[i].center().Z == pytest.approx(20.0)
    assert overhangs(t, up=(0, 0, -1))["total"] == pytest.approx(0.0, abs=1e-6)


def test_limit_is_from_horizontal_as_printing_overhang_deg():
    """A downward face 40 deg from horizontal: an overhang at the FDM limit (45, flatter than it),
    not at the resin limit (30, steeper than it). Before the fix the limit was read from vertical,
    so at 30 it was flagged, while fab.geo, reading printing's 30 from horizontal, did not."""
    import math
    rise = 10 * math.tan(math.radians(40))
    prof = bd.Polyline((0, 0), (10, 0), (20, rise), (20, 15), (0, 15), close=True)
    part = bd.extrude(bd.make_face(bd.Plane.XZ * prof), amount=10)
    assert overhangs(part, limit_deg=30)["faces"] == []
    r = overhangs(part, limit_deg=45)
    assert len(r["faces"]) == 1 and r["total"] == pytest.approx(10 * math.hypot(10, rise), rel=1e-3)


def test_a_45_deg_chamfer_is_left_as_the_hint_asks():
    # A block on 45 deg chamfers: what the overhang hint asks for prints without support at 45 deg
    # (and at the resin 30 deg), and overhangs once the limit is steeper than the chamfer.
    block = bd.chamfer(bd.Box(20, 20, 20).edges().group_by(bd.Axis.Z)[0], 3)
    fl = block.faces()
    assert overhangs(block)["faces"] == [] and overhangs(block, limit_deg=30)["faces"] == []
    steep = overhangs(block, limit_deg=46)
    assert len(steep["faces"]) == 4
    assert all(fl[i].normal_at().Z == pytest.approx(-(0.5 ** 0.5), abs=1e-6) for i in steep["faces"])


def test_the_finding_names_its_faces_and_up_on_the_window_mesh():
    import json

    from anyshape.fab.checks import printability
    from anyshape.model import Design
    cross = bd.Box(50, 10, 10) + bd.Box(10, 50, 10) + bd.Box(10, 10, 50)  # 800 mm2 overhang in every stand
    d = Design.of({"cross": (cross, {"process": "fdm", "material": "PLA"}),
                   "ok": (bd.Box(30, 30, 10), {"process": "fdm", "material": "PLA"})})
    f = [x for x in printability(d) if x.code == "print.overhang"]
    assert [x.path for x in f] == ["cross"]
    row = json.loads(json.dumps(f[0].to_dict()))  # what `check --json` sends the window
    up, faces = row["data"]["up"], row["data"]["faces"]
    assert sorted(map(abs, up)) == [0, 0, 1] and row["value"] == pytest.approx(800, rel=0.01)
    fl = cross.faces()
    for i in faces:
        n = fl[i].normal_at()
        assert n.X * up[0] + n.Y * up[1] + n.Z * up[2] == pytest.approx(-1, abs=1e-6)
    assert overhangs(d.mesh("cross"), up)["total"] == pytest.approx(row["value"], rel=0.01)
    assert "data" not in [x for x in printability(d) if x.path == "ok"][0].to_dict()
