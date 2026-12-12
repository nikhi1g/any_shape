"""fab.checks: printability and DFM per process, on parts with known faults."""
import pytest

from anyshape.model import Design

bd = pytest.importorskip("build123d")


def codes(findings, path=None):
    return {f.code for f in findings if path is None or f.path == path}


def cross():
    """Three crossed bars: overhang in every stand."""
    return bd.Box(60, 10, 10) + bd.Box(10, 60, 10) + bd.Box(10, 10, 60)


def test_printability():
    from anyshape.fab.checks import printability
    d = Design.of({
        "ok": (bd.Box(30, 30, 10), {"process": "fdm", "material": "PLA"}),
        "thin": (bd.Box(30, 30, 10) - bd.Pos(0, 0, 0.5) * bd.Box(29.4, 29.4, 10), {"process": "fdm"}),
        "huge": (bd.Box(400, 30, 300), {"process": "fdm"}),
        "cross": (cross(), {"process": "fdm"}),
        "pin": (bd.Cylinder(2, 60), {"process": "fdm"}),
        "milled": (bd.Box(10, 10, 10), {"process": "cnc"}),
    })
    f = printability(d)
    assert codes(f, "ok") == {"print.volume"}
    assert "print.thin_wall" in codes(f, "thin")
    fit = [x for x in f if x.path == "huge" and x.code == "print.fit"]
    assert fit and fit[0].severity == "warn" and "pieces" in fit[0].msg and "splits" in fit[0].hint
    assert "print.overhang" in codes(f, "cross")
    assert "print.bed" in codes(f, "pin") or "print.overhang" not in codes(f, "pin")
    assert not codes(f, "milled")


def test_cnc():
    from anyshape.fab.checks import dfm
    block = bd.Box(40, 40, 30)
    d = Design.of({
        "deep_hole": (block - bd.Pos(0, 0, 15) * bd.Cylinder(1.5, 60, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MAX)),
                      {"process": "cnc", "material": "aluminium"}),
        "sharp_pocket": (block - bd.Pos(0, 0, 10) * bd.Box(20, 20, 10), {"process": "cnc", "material": "aluminium"}),
        "round_pocket": (block - bd.Pos(0, 0, 10) * bd.fillet(bd.Box(20, 20, 10).edges().filter_by(bd.Axis.Z), 3),
                         {"process": "cnc", "material": "aluminium"}),
        "slot": (block - bd.Pos(0, 0, 5) * bd.Box(2.5, 30, 20), {"process": "cnc", "material": "aluminium"}),
        "foil": (bd.Box(40, 40, 0.5), {"process": "cnc", "material": "aluminium"}),
        "free": (bd.Box(10, 10, 10), {}),
    })
    f = dfm(d)
    assert "dfm.hole_depth" in codes(f, "deep_hole")
    assert "dfm.corner" in codes(f, "sharp_pocket")
    assert "dfm.corner" not in codes(f, "round_pocket")
    assert "dfm.pocket" in codes(f, "slot")
    assert "dfm.thin_wall" in codes(f, "foil")
    assert codes(f, "free") == {"dfm.no_process"}


def test_cnc_picks_the_cutter_axis():
    from anyshape.fab.checks import dfm
    # the same sharp-cornered pocket, modeled opening toward +X: still one finding, along X
    pocket = bd.Box(40, 40, 30) - bd.Pos(0, 0, 10) * bd.Box(20, 20, 10)
    side = bd.Rot(0, 90, 0) * pocket
    f = [x for x in dfm(Design.of({"p": (side, {"process": "cnc", "material": "aluminium"})})) if x.code == "dfm.corner"]
    assert len(f) == 1 and "X" in f[0].msg
    # a box with no inside corners at all: nothing to report from any side
    assert not [x for x in dfm(Design.of({"p": (bd.Box(30, 20, 10), {"process": "cnc", "material": "aluminium"})}))
                if x.code in ("dfm.corner", "dfm.pocket")]


def test_laser_and_sheet():
    from anyshape.fab.checks import dfm
    plate = bd.Box(100, 50, 3)
    angle = bd.Box(40, 30, 2) + bd.Pos(-19, 0, 10) * bd.Box(2, 30, 20)
    d = Design.of({
        "plate": (plate - bd.Pos(20, 0, 0) * bd.Cylinder(4, 3), {"process": "laser", "material": "plywood"}),
        "pinhole": (plate - bd.Cylinder(1, 3), {"process": "laser", "material": "acrylic"}),
        "boss": (bd.Box(60, 40, 3) + bd.Pos(0, 0, 3) * bd.Box(10, 10, 6), {"process": "laser"}),
        "angle": (angle, {"process": "sheet", "material": "steel"}),
        "lump": (bd.Box(40, 30, 2) + bd.Box(10, 10, 12), {"process": "sheet", "material": "steel"}),
    })
    f = dfm(d)
    assert not codes(f, "plate")
    assert "dfm.hole_small" in codes(f, "pinhole")
    assert "dfm.not_flat" in codes(f, "boss")
    assert "dfm.not_sheet" not in codes(f, "angle")
    assert "dfm.not_sheet" in codes(f, "lump")


def test_laser_web_under_kerf_and_sheet_bend_radius():
    from anyshape.fab.checks import dfm
    # two slots leave a 0.1 mm web between them, under the 0.2 mm kerf
    webbed = bd.Box(60, 40, 3) - bd.Pos(-5.05, 0, 0) * bd.Box(10, 20, 3) - bd.Pos(5.05, 0, 0) * bd.Box(10, 20, 3)
    # a 2 mm sheet bent 90 degrees with a 0.5 mm inside radius, under the thickness
    t, r = 2.0, 0.5
    L = (bd.Box(40, 30, t, align=(bd.Align.MIN, bd.Align.CENTER, bd.Align.MIN))
         + bd.Box(t, 30, 40, align=(bd.Align.MIN, bd.Align.CENTER, bd.Align.MIN)))
    corner = [e for e in L.edges().filter_by(bd.Axis.Y) if abs(e.center().X - t) < 1e-6 and abs(e.center().Z - t) < 1e-6]
    bent = bd.fillet(corner, r)
    d = Design.of({"web": (webbed, {"process": "laser", "material": "acrylic"}),
                   "bent": (bent, {"process": "sheet", "material": "steel"})})
    f = dfm(d)
    web = [x for x in f if x.path == "web" and x.code == "dfm.kerf"]
    assert web and web[0].severity == "error" and web[0].value < 0.2
    assert "dfm.bend_radius" in codes(f, "bent")


def test_numbers_do_not_depend_on_an_earlier_finer_mesh():
    """The kernel keeps the finest mesh made on a shape; fab meshes a fresh copy every time."""
    from anyshape.fab.geo import tessellate
    s = bd.Cylinder(60, 40) - bd.Cylinder(20, 40)
    a = tessellate(s)
    s.tessellate(0.01, 0.1)  # an export at a fine tolerance, earlier in the same process
    b = tessellate(s)
    assert len(a.V) == len(b.V) and a.area.sum() == pytest.approx(b.area.sum(), rel=1e-9)
    assert a.volume == pytest.approx(s.volume, rel=1e-9)  # the exact solid's volume


def test_holes_near_or_through_an_edge():
    """A hole whose centre sits outside the plate is cut open by the edge; one with 0.5 mm of
    material to the edge is too close; 4.5 mm is fine; a filleted inside corner is not a hole."""
    from anyshape.fab.checks import cylinders, dfm, printability
    plate = bd.Box(80, 40, 3)
    breakout = plate - bd.Pos(-40 - 1.4, 0, 0) * bd.Cylinder(1.45 * 2, 3)
    near = plate - bd.Pos(37, 0, 0) * bd.Cylinder(2.5, 3)  # 0.5 mm of material to the end
    fine = plate - bd.Pos(33, 0, 0) * bd.Cylinder(2.5, 3)  # 4.5 mm
    d = Design.of({"breakout": (breakout, {"material": "aluminium", "process": "cnc"}),
                   "near": (near, {"material": "aluminium", "process": "laser"}),
                   "fine": (fine, {"material": "PLA", "process": "fdm"}),
                   "printed": (near, {"material": "PLA", "process": "fdm"})})
    fs = {(f.path, f.code) for f in dfm(d) + printability(d)}
    assert ("breakout", "dfm.hole_edge") in fs
    assert ("near", "dfm.hole_edge") in fs and ("printed", "print.hole_edge") in fs
    assert not [c for p, c in fs if p == "fine" and c.endswith("hole_edge")]
    rounded = bd.fillet((bd.Box(40, 40, 10) - bd.Pos(10, 10, 0) * bd.Box(20, 20, 10)).edges().filter_by(bd.Axis.Z)
                        .sort_by(lambda e: abs(e.center().X) + abs(e.center().Y))[0:1], 4)
    assert all(not h["notch"] for h in cylinders(rounded))


def test_identical_parts_are_checked_once():
    from anyshape.fab.checks import printability
    thin = bd.Box(30, 30, 0.5)
    d = Design.of({f"t{i}": (bd.Pos(100 * i, 0, 0) * thin, {"material": "PLA", "process": "fdm"}) for i in range(5)})
    fs = [f for f in printability(d) if f.code == "print.thin_wall"]
    assert len(fs) == 1 and fs[0].path == "t0" and fs[0].msg.endswith("the same for t1, t2, t3 and 1 more")


def test_axis_rays_match_brute_force():
    """Rays along an axis take the culled path; it must find exactly what testing every triangle finds."""
    import numpy as np
    from anyshape.fab.geo import analyse
    s = (bd.Box(60, 40, 30) - bd.Pos(10, 0, 5) * bd.Box(20, 20, 20) - bd.Pos(-15, 5, 0) * bd.Cylinder(4, 30)
         + bd.Pos(0, 0, 25) * bd.Sphere(8))
    p = analyse(s)
    idx = p.sample(500)
    o = p.centroid[idx] + p.normal[idx] * 1e-3
    for k in range(3):
        for sgn in (1.0, -1.0):
            d = np.zeros((len(idx), 3))
            d[:, k] = sgn
            fast = p.ray_hits(o, d, skip=idx)
            slow = p._mt(o, d, np.arange(len(p.tri)), idx)
            assert ((np.isinf(fast) & np.isinf(slow)) | np.isclose(fast, slow)).all()


def test_mixed_rays_match_brute_force():
    import numpy as np
    from anyshape.fab.geo import analyse
    s = bd.Box(60, 40, 30) - bd.Pos(10, 0, 5) * bd.Box(20, 20, 20) + bd.Pos(0, 0, 25) * bd.Sphere(8)
    p = analyse(s)
    idx = p.sample(800)
    o, d = p.centroid[idx] - p.normal[idx] * 1e-4, -p.normal[idx]  # wall thickness rays, many along axes
    fast = p.ray_hits(o, d, skip=idx)
    slow = p._mt(o, d, np.arange(len(p.tri)), idx)
    assert ((np.isinf(fast) & np.isinf(slow)) | np.isclose(fast, slow)).all()


def test_an_unknown_material_is_said():
    from anyshape.fab.checks import dfm, printability
    d = Design.of({"a": (bd.Box(20, 20, 5), {"material": "unobtainium", "process": "fdm"}),
                   "b": (bd.Box(20, 20, 5), {"material": "unobtainium", "process": "cnc"}),
                   "c": (bd.Box(20, 20, 5), {"material": "PETG", "process": "fdm"})})
    fs = {(f.path, f.code) for f in printability(d) + dfm(d)}
    assert ("a", "print.material") in fs and ("b", "dfm.material") in fs
    assert not [c for p, c in fs if p == "c" and c.endswith("material")]


def test_no_solid_and_too_big_for_the_machine():
    from anyshape.fab.checks import dfm, printability
    d = Design.of({"face": (bd.Face.make_rect(20, 10), {"material": "PETG", "process": "fdm"}),
                   "flat": (bd.Face.make_rect(20, 10), {"material": "aluminium", "process": "laser"}),
                   "slab": (bd.Box(3000, 2000, 6), {"material": "aluminium", "process": "laser"}),
                   "block": (bd.Box(1200, 300, 200), {"material": "aluminium", "process": "cnc"}),
                   "fits": (bd.Box(400, 900, 200), {"material": "aluminium", "process": "cnc"}),
                   "board": (bd.Box(600, 100, 1.6), {"material": "FR4", "process": "pcb"})})
    f = printability(d) + dfm(d)
    sev = {(x.path, x.code): x.severity for x in f}
    assert sev[("face", "print.not_solid")] == "error" and sev[("flat", "dfm.not_solid")] == "error"
    assert ("slab", "dfm.size") in sev and ("block", "dfm.size") in sev and ("board", "dfm.size") in sev
    assert ("fits", "dfm.size") not in sev  # turned, it fits 1000 x 500 x 300
