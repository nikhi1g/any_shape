"""Hole tables from the faces (core.recognize) for parts with no hole ops: a coded part, an STL
import, an oblique hole and a tapped hole marked by a note."""
from __future__ import annotations

import math

import pytest

bd = pytest.importorskip("build123d")

from anyshape.draw import sheet_for  # noqa: E402
from anyshape.draw.dl import text_collisions  # noqa: E402
from anyshape.model import Design  # noqa: E402


def coded_plate():
    """tests/test_core_recognize.py's plate: through 6, blind 5, cbore, csk, blind from below, through 3."""
    point = 2 / math.tan(math.radians(59))
    return (bd.Box(80, 60, 10)
            - bd.Pos(-25, -15, 0) * bd.Cylinder(3, 10)
            - bd.Pos(-25, 15, 2) * bd.Cylinder(2.5, 6)
            - bd.Pos(0, -15, 0) * bd.Cylinder(3.3, 10) - bd.Pos(0, -15, 5 - 3.25) * bd.Cylinder(5.5, 6.5)
            - bd.Pos(0, 15, 0) * bd.Cylinder(2.25, 10) - bd.Pos(0, 15, 2.75 + 3.25 / 2) * bd.Cone(2.25, 5.5, 3.25)
            - bd.Pos(25, 15, -1) * bd.Cylinder(2, 8) - bd.Pos(25, 15, 3 + point / 2) * bd.Cone(2, 0, point)
            - bd.Pos(25, -15, 0) * bd.Cylinder(1.5, 10))


def stl(shape, path):
    """The shape as the import op reads an STL: triangles, no round faces."""
    bd.export_stl(shape, str(path), tolerance=0.01, angular_tolerance=0.1)
    return bd.Compound(bd.Mesher().read(str(path)))


def holes_of(shape, meta=None):
    sh = sheet_for(Design.of({"p": (shape, {"meta": meta or {}})}, name="h"), "p")
    return sh, sh.info["holes"]


def test_p_drawholes_a_coded_part_gets_csk_and_far_side_from_its_faces():
    sh, rows = holes_of(coded_plate())
    by = {(r[2], r[3]): r for r in rows}  # X, Y from the lower left corner of the top view
    assert by[("40", "45")][4:] == ["Ø4.5", "THRU", "1", "CSK Ø9 × 90°"]
    assert by[("65", "45")][7] == "FAR SIDE" and by[("65", "45")][5] == "8"  # drilled from below
    assert by[("40", "15")][7] == "CBORE Ø11 DEEP 6.5"
    assert by[("15", "45")][7] == ""  # blind from the top, the side the top view sees
    assert len(rows) == 6 and text_collisions(sh) == []


def test_p_drawholes_an_stl_part_gets_the_exact_parts_hole_table(tmp_path):
    exact = holes_of(coded_plate())[1]
    mesh = holes_of(stl(coded_plate(), tmp_path / "plate.stl"))[1]
    assert sorted(mesh) == sorted(exact)


def test_p_drawholes_an_oblique_hole_gets_a_row_naming_its_axis():
    block = bd.Box(60, 40, 20) - bd.Pos(-15, 0, 0) * bd.Cylinder(3, 20)
    block -= bd.Pos(15, 0, 0) * bd.Rot(0, 30, 0) * bd.Cylinder(2.5, 60)
    sh, rows = holes_of(block)
    assert len(rows) == 2
    ob = next(r for r in rows if "AXIS" in r[7])
    assert ob[4:6] == ["Ø5", "THRU"] and ob[7].endswith("30° TO Z") and ob[1:4] == ["TOP", "50.77", "20"]
    assert ob[7].startswith("AXIS (0.5, 0, 0.87)") or ob[7].startswith("AXIS (-0.5, 0, -0.87)")


def test_p_drawholes_a_tapped_hole_from_an_stl_draws_its_thread(tmp_path):
    """A Ø3.3 bore is M4's tap drill: a note "tap" on it, or "M4" keyed, makes it a thread."""
    part = bd.Box(40, 30, 8) - bd.Cylinder(1.65, 8)
    for meta in ({"holes": {"3.3": "tap"}}, {"holes": {"M4": "tapped"}}):
        sh, rows = holes_of(stl(part, tmp_path / "t.stl"), meta)
        assert [r[4:8] for r in rows] == [["M4x0.7-6H", "THRU", "1", "TAP DRILL Ø3.3 THRU"]]
        s = sh.info["scale"]
        arcs = [i[5:7] for i in sh.items if i[0] == "arc" and i[1] == "thin" and abs(i[4] - 2.0 * s) < 1e-6]
        assert arcs == [(90.0, 360.0)]  # ISO 6410-1: the thin three-quarter major circle
    assert holes_of(part, {"holes": {"3.3": "ream"}})[1][0][4] == "Ø3.3"  # no tap word: a plain drill
