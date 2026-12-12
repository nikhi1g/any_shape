"""fab: print preparation, printability and DFM checks, cost models, the make plan."""
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest

from anyshape.model import Design

bd = pytest.importorskip("build123d")


def T_shape():
    """A T lying on its back: printed as modeled, the bar overhangs; flipped, it prints clean."""
    return bd.Pos(0, 0, 25) * bd.Box(60, 20, 10) + bd.Pos(0, 0, 10) * bd.Box(10, 20, 20)


def design(**parts):
    return Design.of({k: (v[0], v[1]) if isinstance(v, tuple) else v for k, v in parts.items()})


def test_orientation_picks_least_overhang_then_height(tmp_path):
    from anyshape.fab import printing
    d = design(tee=(T_shape(), {"material": "PLA", "process": "fdm"}))
    r, = printing.prepare(d, slice=False, out=tmp_path)
    # -Z (bar on the bed) and +-Y (on the T's profile) both leave no overhang; +-Y is lower
    assert r["up"] in ("+Y", "-Y")
    assert r["overhang_mm2"] == 0
    assert r["fits"] and r["size"][2] == pytest.approx(20, abs=0.01)
    from anyshape.fab.geo import analyse
    stands = {s["up"]: s for s in analyse(T_shape()).best()}
    assert stands["+Z"]["overhang_mm2"] == pytest.approx(2 * 25 * 20, rel=0.01)
    assert stands["-Z"]["overhang_mm2"] == 0
    assert r["kind"] == "estimate" and r["grams"] > 0 and r["time_h"] > 0


def test_stl_and_3mf_are_the_measured_mesh(tmp_path):
    from anyshape.fab import printing
    d = design(block=(bd.Box(30, 20, 10), {"process": "fdm"}))
    r, = printing.prepare(d, slice=False, out=tmp_path)
    data = Path(r["stl"]).read_bytes()
    n = int(np.frombuffer(data[80:84], "<u4")[0])
    assert len(data) == 84 + 50 * n
    tri = np.frombuffer(data[84:], dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])["v"]
    assert tri[..., 2].min() == pytest.approx(0, abs=1e-4)  # on the bed
    assert tri[..., 0].min() == pytest.approx(250 / 2 - 15, abs=1e-3)  # centred on a 250 mm bed
    with zipfile.ZipFile(r["3mf"]) as z:
        assert "3D/3dmodel.model" in z.namelist()
        assert z.read("3D/3dmodel.model").count(b"<triangle ") == n


def test_turns_about_z_to_fit_and_plans_a_split(tmp_path):
    from anyshape.fab import printing
    diag = bd.Rot(0, 0, 40) * bd.Box(280, 20, 10)  # longer than the bed, fits on a diagonal turn
    big = bd.Box(600, 100, 10)
    d = design(diag=(diag, {"process": "fdm"}), big=(big, {"process": "fdm"}))
    rows = {r["path"]: r for r in printing.prepare(d, slice=False, out=tmp_path)}
    assert rows["diag"]["fits"] and rows["diag"]["size"][0] <= 250 + 1e-6 and rows["diag"]["size"][1] <= 210
    assert not rows["big"]["fits"] and rows["big"]["split"]["pieces"] == 3
    pieces = rows["big"]["pieces"]
    assert len(pieces) == 3 and all(pc["fits"] and Path(pc["3mf"]).exists() for pc in pieces)
    pins = rows["big"]["pins"]
    assert len(pins) == 4 and {p["axis"] for p in pins} == {"X"}  # two dowels on each of two cuts
    hole = 3.14159 * (pins[0]["hole_d"] / 2) ** 2 * 2 * pins[0]["depth"]
    assert sum(pc["volume_mm3"] for pc in pieces) == pytest.approx(600 * 100 * 10 - 4 * hole, rel=1e-3)


def test_split_plan_uses_the_best_axis_mapping():
    from anyshape.fab.printing import split_plan
    # 300 x 100 x 230: stood on its side (300 on the 220 axis is too tall; 230 on 250 fits)
    assert split_plan([300, 100, 230], [250, 210, 220])["pieces"] == 2
    assert split_plan([200, 100, 50], [250, 210, 220])["pieces"] == 1


def test_support_volume_of_a_bridge():
    from anyshape.fab.geo import analyse
    # a 40 x 20 slab held 20 mm up by a 10 mm post: support fills under the two wings
    shape = bd.Pos(0, 0, 25) * bd.Box(40, 20, 10) + bd.Pos(0, 0, 10) * bd.Box(10, 20, 20)
    p = analyse(shape)
    stand = p.stand("+Z")
    assert p.support_mm3(stand) == pytest.approx(2 * 15 * 20 * 20, rel=0.02)


@pytest.mark.skipif(not Path("/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer").exists(),
                    reason="no PrusaSlicer on this machine")
def test_slices_with_prusaslicer(tmp_path):
    from anyshape.fab import printing
    d = design(block=(bd.Box(20, 20, 10), {"material": "PETG", "process": "fdm"}))
    r, = printing.prepare(d, slice=True, out=tmp_path)
    assert r["kind"] == "computed", r.get("slicer")
    assert Path(r["gcode"]).exists() and r["layers"] == 50
    # 4 cm3 at 20 % infill and 2 perimeters: between a fifth of solid and solid, in PETG grams
    assert 4 * 1.27 * 0.2 < r["grams"] < 4 * 1.27 and 0 < r["time_h"] < 1


@pytest.mark.skipif(not Path("/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer").exists(),
                    reason="no PrusaSlicer on this machine")
def test_slices_solid_at_full_infill(tmp_path, monkeypatch):
    from anyshape.fab import printing
    monkeypatch.setitem(printing.PRINTER, "infill", 100)  # the slicer's default pattern refuses 100 %
    d = design(block=(bd.Box(20, 20, 10), {"material": "PLA", "process": "fdm"}))
    r, = printing.prepare(d, slice=True, out=tmp_path)
    assert r["kind"] == "computed", r.get("slicer")
    assert r["grams"] == pytest.approx(4 * 1.24, rel=0.1)  # solid PLA


@pytest.mark.skipif(not Path("/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer").exists(),
                    reason="no PrusaSlicer on this machine")
def test_estimate_tracks_the_slicer(tmp_path):
    from anyshape.fab import printing
    tube = bd.Cylinder(20, 60) - bd.Cylinder(17, 60)  # one of the five the time model was fitted to
    d = design(tube=(tube, {"material": "PLA", "process": "fdm"}))
    est, = printing.prepare(d, slice=False, out=tmp_path)
    real, = printing.prepare(d, slice=True, out=tmp_path)
    assert real["kind"] == "computed"
    assert 0.8 < est["grams"] / real["grams"] < 1.25
    assert 0.8 < est["time_h"] / real["time_h"] < 1.25


@pytest.mark.skipif(not Path("/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer").exists(),
                    reason="no PrusaSlicer on this machine")
def test_flat_parts_estimate_skins_not_walls(tmp_path):
    """A plate lying flat is mostly top and bottom skin (three layers), not two perimeters thick."""
    from anyshape.fab import printing
    fin = bd.Box(100, 3, 100)  # stands up as modeled, prints lying down
    d = design(fin=(fin, {"material": "PLA", "process": "fdm"}))
    est, = printing.prepare(d, slice=False, out=tmp_path)
    real, = printing.prepare(d, slice=True, out=tmp_path)
    assert real["kind"] == "computed" and "skins 3 layers" in est["basis"]
    assert 0.9 < est["grams"] / real["grams"] < 1.1


def test_sls_stands_lowest_and_sla_tolerates_shallower_overhangs(tmp_path):
    """SLS needs no support, so a tall post lies down; resin holds a 35 deg slope that FDM supports."""
    from anyshape.fab import printing
    from anyshape.fab.geo import analyse
    post = bd.Box(20, 20, 120) + bd.Pos(0, 0, -62.5) * bd.Box(60, 60, 5)  # FDM stands it on its foot
    d = design(post=(post, {"material": "PA12", "process": "sls"}), fdm=(post, {"material": "PLA", "process": "fdm"}))
    rows = {r["path"]: r for r in printing.prepare(d, slice=False, out=tmp_path)}
    assert rows["post"]["size"][2] == pytest.approx(60, abs=0.01) and rows["post"]["support_mm3"] == 0
    assert rows["fdm"]["size"][2] == pytest.approx(125, abs=0.01) and rows["fdm"]["overhang_mm2"] == 0
    p = analyse(bd.Rot(0, 35, 0) * bd.Box(40, 20, 5))  # underside 35 deg from flat
    cfg = printing.printer(None)
    assert p.stand("+Z", printing.overhang_deg(cfg, "fdm"))["overhang_mm2"] > 0
    assert p.stand("+Z", printing.overhang_deg(cfg, "sla"))["overhang_mm2"] == 0


def test_a_slice_is_reused_for_the_same_file_and_settings(tmp_path, monkeypatch):
    """Reuse is judged by the file's bytes and the settings alone. A stand-in slicer keeps the test
    free of the real one, which can fail under load or beside another print job (seen once in the
    full suite: the first slice fell back to an estimate, so nothing was there to reuse)."""
    import subprocess
    import sys
    from anyshape.fab import printing
    calls = []

    def slicer(cmd, **k):
        calls.append(cmd)
        Path(cmd[cmd.index("-o") + 1]).write_text(
            "; total filament used [g] = 4.20\n; estimated printing time (normal mode) = 1h 3m 0s\n"
            ";LAYER_CHANGE\n;LAYER_CHANGE\n")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setitem(printing.PRINTER, "slicer", sys.executable)  # any file that exists: the stand-in runs
    monkeypatch.setattr(printing.subprocess, "run", slicer)
    d = design(block=(bd.Box(20, 20, 10), {"material": "PLA", "process": "fdm"}))
    real, = printing.prepare(d, slice=True, out=tmp_path)
    assert real["kind"] == "computed" and real["grams"] == 4.2 and real["time_h"] == 1.05, real.get("slicer")
    again, = printing.prepare(d, slice=False, out=tmp_path)  # what the report calls
    assert again["kind"] == "computed" and again["grams"] == real["grams"] and again["time_h"] == real["time_h"]
    printing.prepare(d, slice=True, out=tmp_path)  # same bytes, same settings, gcode there: not sliced again
    assert len(calls) == 1
    real["gcode"].unlink()
    printing.prepare(d, slice=True, out=tmp_path)  # the gcode is gone: sliced again
    assert len(calls) == 2
    monkeypatch.setitem(printing.PRINTER, "infill", 40)
    other, = printing.prepare(d, slice=False, out=tmp_path)
    assert other["kind"] == "estimate"  # other settings: the old slice does not answer


def test_a_tie_on_overhang_goes_to_the_steady_stand(tmp_path):
    """A tall cone prints on its wide end: no more overhang than on its tip, and it keeps its footing."""
    from anyshape.fab import printing
    cone = bd.Cone(16.5, 9.5, 214)  # wide end down as modeled; flipped, the tip carries it
    d = design(post=(bd.Rot(180, 0, 0) * cone, {"material": "PETG", "process": "fdm"}))
    r, = printing.prepare(d, slice=False, out=tmp_path)
    assert r["overhang_mm2"] == 0 and r["bed_mm2"] == pytest.approx(3.14159 * 16.5 ** 2, rel=0.02)


def test_resin_and_powder_parts_weigh_solid(tmp_path):
    from anyshape.fab import printing
    cube = bd.Box(20, 20, 20)  # 8 cm3
    d = design(r=(cube, {"material": "resin", "process": "sla"}), s=(bd.Pos(50, 0, 0) * cube, {"material": "PA12", "process": "sls"}))
    from anyshape.fab.common import density
    rows = {r["path"]: r for r in printing.prepare(d, slice=False, out=tmp_path)}
    assert rows["s"]["grams"] == pytest.approx(8 * density("PA12")[0], rel=0.02)  # no infill: solid
    assert rows["r"]["grams"] == pytest.approx(8 * density("resin")[0] * 1.2, rel=0.02) and rows["r"]["time_h"] > 0
