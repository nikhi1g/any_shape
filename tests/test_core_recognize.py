"""core.recognize: holes, outer planes, the stock box and sheet bodies, read from B-rep faces alone,
on coded parts whose every feature is known; and `measure PATH --features`."""
from __future__ import annotations

import math

import pytest

from anyshape.core.recognize import annotate, holes, planes, prism, recognize, sheet, table_rows
from conftest import rows

# The coded plate: 80 x 60 x 10 about the origin (z -5 to 5), six holes, each known exactly. The same
# text runs here and as the design of the command test.
PLATE = '''
import math


def coded_plate():
    from build123d import Box, Cone, Cylinder, Pos
    point = 2 / math.tan(math.radians(59))  # height of a 118 degree point on a 4 mm drill
    return (Box(80, 60, 10)
            - Pos(-25, -15, 0) * Cylinder(3, 10)  # through, 6
            - Pos(-25, 15, 2) * Cylinder(2.5, 6)  # blind from the top, 5 x 6 deep, flat bottom
            - Pos(0, -15, 0) * Cylinder(3.3, 10) - Pos(0, -15, 5 - 3.25) * Cylinder(5.5, 6.5)  # cbore 11 x 6.5
            - Pos(0, 15, 0) * Cylinder(2.25, 10) - Pos(0, 15, 2.75 + 3.25 / 2) * Cone(2.25, 5.5, 3.25)  # csk 9 x 90
            - Pos(25, 15, -1) * Cylinder(2, 8) - Pos(25, 15, 3 + point / 2) * Cone(2, 0, point)  # blind from below
            - Pos(25, -15, 0) * Cylinder(1.5, 10))  # through, 3
'''
exec(PLATE)  # defines coded_plate

@pytest.fixture(scope="module")
def plate():
    return coded_plate()


def by_xy(found):
    return {(round(h["at"][0], 6), round(h["at"][1], 6)): h for h in found}


def test_the_coded_plate_holes_count_diameters_and_depths_exact(plate):
    hs = holes(plate)
    assert len(hs) == 6
    assert sorted(h["diameter"] for h in hs) == pytest.approx([3, 4, 4.5, 5, 6, 6.6], abs=1e-9)
    h = by_xy(hs)
    thru6, blind5, cb, csk, pointed, thru3 = (h[(-25, -15)], h[(-25, 15)], h[(0, -15)], h[(0, 15)], h[(25, 15)],
                                              h[(25, -15)])
    for t in (thru6, cb, csk, thru3):
        assert t["kind"] == "through" and t["axis"] == pytest.approx([0, 0, -1]) and t["at"][2] == pytest.approx(5)
        assert t["length"] == pytest.approx(10, abs=1e-9)
    assert thru6["depth"] == pytest.approx(10, abs=1e-9) and thru3["depth"] == pytest.approx(10, abs=1e-9)
    assert (blind5["kind"], blind5["bottom"]) == ("blind", "flat")
    assert blind5["depth"] == pytest.approx(6, abs=1e-9) and blind5["axis"] == pytest.approx([0, 0, -1])
    assert cb["diameter"] == pytest.approx(6.6) and cb["depth"] == pytest.approx(3.5, abs=1e-9)
    assert cb["cbore"] == pytest.approx({"diameter": 11, "depth": 6.5}, abs=1e-9) and "csk" not in cb
    assert csk["csk"] == pytest.approx({"diameter": 9, "angle": 90}, abs=1e-9) and "cbore" not in csk
    assert csk["depth"] == pytest.approx(7.75, abs=1e-9)
    # entered from below: the axis points up into the material, the point is not part of the depth
    assert (pointed["kind"], pointed["bottom"]) == ("blind", "point")
    assert pointed["axis"] == pytest.approx([0, 0, 1]) and pointed["at"] == pytest.approx([25, 15, -5])
    assert pointed["depth"] == pytest.approx(8, abs=1e-9) and pointed["point_angle"] == pytest.approx(118)
    for x in hs:  # the face numbers are the ones measure --face reads
        assert x["faces"] and all(isinstance(i, int) for i in x["faces"])


def test_the_coded_plate_outer_planes_stock_and_thickness(plate):
    ps = planes(plate)
    assert len(ps) == 6  # the counterbore floor and the blind floor face up but lie inside: not outer
    assert sorted(tuple(p["normal"]) for p in ps) == sorted(
        [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)])
    top = next(p for p in ps if p["normal"] == [0, 0, 1])
    assert top["centre"][2] == pytest.approx(5) and top["area"] < 4800  # less the hole mouths
    p = prism(plate)
    assert p["size"] == pytest.approx([80, 60, 10]) and p["min"] == pytest.approx([-40, -30, -5])
    assert p["fill"] == pytest.approx(p["volume"] / 48000) and 0.95 < p["fill"] < 1
    assert "extruded" not in p  # blind floors stand between top and bottom
    s = sheet(plate)
    assert s["thickness"] == pytest.approx(10) and s["bends"] == []
    r = recognize(plate)
    assert set(r) == {"holes", "planes", "prism", "sheet", "kind"} and r["kind"] == "computed"
    import json
    json.dumps(r)  # plain values only


def test_a_part_with_only_through_holes_is_an_extrusion_of_its_profile():
    from build123d import Box, Cylinder, Pos
    p = prism(Box(30, 20, 4) - Pos(5, 0, 0) * Cylinder(2, 4))
    assert p["extruded"] == {"axis": [0.0, 0.0, 1.0], "length": pytest.approx(4)}


def test_a_bent_sheet_has_its_thickness_area_and_bend():
    from build123d import Box, Cylinder, Pos, Rot
    bend = (Rot(90, 0, 0) * (Cylinder(4, 30) - Cylinder(2, 30))) & Pos(-2.5, 0, -2.5) * Box(5, 30, 5)
    L = Pos(20, 0, -3) * Box(40, 30, 2) + bend + Pos(-3, 0, 20) * Box(2, 30, 40)
    s = sheet(L)
    mid = 2 * 40 * 30 + math.pi / 2 * 3 * 30  # two flats and a quarter turn at the mid radius 3
    assert s["thickness"] == pytest.approx(2) and s["area"] == pytest.approx(mid, rel=1e-9)
    assert L.volume == pytest.approx(2 * s["area"], rel=1e-9)
    assert len(s["bends"]) == 1 and s["bends"][0]["inner_radius"] == pytest.approx(2)
    assert s["bends"][0]["angle"] == pytest.approx(90)
    assert prism(L)["extruded"]["axis"] == [0.0, 1.0, 0.0]


def test_a_block_is_not_a_sheet():
    from build123d import Box
    assert sheet(Box(20, 20, 10)) is None and sheet(Box(10, 10, 10)) is None
    assert sheet(Box(100, 50, 2))["thickness"] == pytest.approx(2)


def test_an_oblique_hole_is_found_on_its_own_axis():
    from build123d import Box, Cylinder, Rot
    hs = holes(Box(40, 40, 10) - Rot(0, 30, 0) * Cylinder(2, 60))
    assert len(hs) == 1 and hs[0]["kind"] == "through" and hs[0]["diameter"] == pytest.approx(4)
    ax = hs[0]["axis"]
    assert abs(ax[0]) == pytest.approx(math.sin(math.radians(30))) and abs(ax[2]) == pytest.approx(math.cos(math.radians(30)))
    assert ax[2] < 0  # entered from the upper end


def test_what_is_not_a_hole():
    from build123d import Box, Cylinder, Pos, Sphere, fillet, Axis
    boss = Box(30, 30, 4) + Pos(0, 0, 5) * Cylinder(3, 6)  # convex: a boss
    assert holes(boss) == []
    void = Box(30, 30, 30) - Cylinder(3, 10)  # closed at both ends: a void inside
    assert holes(void) == []
    ell = Box(20, 20, 4) + Pos(-8, 0, 10) * Box(4, 20, 16)
    ell = fillet(ell.edges().filter_by(Axis.Y).group_by(Axis.Z)[1].sort_by(Axis.X)[-1:], 2)  # concave quarter round
    assert holes(ell) == []
    assert holes(Box(10, 10, 10) - Sphere(2)) == []


def test_two_walls_on_one_axis_are_two_holes():
    from build123d import Box, Cylinder, Pos, Rot
    channel = Box(30, 20, 20) - Pos(0, 0, 2) * Box(30, 16, 20)  # a U: two 2 mm walls at y = +-9
    hs = holes(channel - Rot(90, 0, 0) * Cylinder(2, 40))
    assert len(hs) == 2 and all(h["kind"] == "through" and h["depth"] == pytest.approx(2) for h in hs)


def test_a_tube_is_one_thickness_with_no_bend():
    from build123d import Cylinder
    s = sheet(Cylinder(10, 100) - Cylinder(8, 100))
    assert s["thickness"] == pytest.approx(2) and s["bends"] == []
    assert s["area"] == pytest.approx(math.pi * 18 * 100, rel=1e-9)  # the mid radius 9 round, 100 long


def test_a_step_import_reads_as_the_part_it_was(plate, tmp_path):
    from build123d import export_step, import_step
    export_step(plate, str(tmp_path / "plate.step"))
    back = holes(import_step(str(tmp_path / "plate.step")))
    want = [(h["kind"], round(h["diameter"], 6), round(h["depth"], 6), h.get("bottom")) for h in holes(plate)]
    assert [(h["kind"], round(h["diameter"], 6), round(h["depth"], 6), h.get("bottom")) for h in back] == want
    assert next(h for h in back if h.get("csk"))["csk"] == pytest.approx({"diameter": 9, "angle": 90}, abs=1e-6)


def test_an_stl_import_has_its_planes_as_sides_not_triangles(tmp_path):
    from build123d import Box, Compound, Mesher, Pos, export_stl
    export_stl(Box(40, 30, 6) - Pos(0, 0, 2) * Box(20, 10, 2), str(tmp_path / "tray.stl"))
    mesh = Compound(Mesher().read(str(tmp_path / "tray.stl")))  # as the import op reads an STL
    ps = planes(mesh)
    assert len(ps) == 6 and all(len(p["faces"]) >= 2 for p in ps)  # each side is two triangles or more
    top = next(p for p in ps if p["normal"] == pytest.approx([0, 0, 1]))
    assert top["area"] == pytest.approx(40 * 30 - 20 * 10) and top["centre"][2] == pytest.approx(3)
    assert prism(mesh)["size"] == pytest.approx([40, 30, 6]) and holes(mesh) == []


def test_an_stl_import_has_its_bores(tmp_path):
    from build123d import Box, Compound, Cylinder, Mesher, Pos, export_stl
    part = (Box(60, 40, 10) - Pos(-15, 0, 0) * Cylinder(3, 10) - Pos(0, 0, 2) * Cylinder(2.5, 6)
            - Pos(15, 0, 0) * Cylinder(3.3, 10) - Pos(15, 0, 5 - 3.25) * Cylinder(5.5, 6.5))
    export_stl(part, str(tmp_path / "p.stl"), tolerance=0.01, angular_tolerance=0.1)
    mesh = Compound(Mesher().read(str(tmp_path / "p.stl")))
    assert all(f.geom_type.name == "PLANE" for f in mesh.faces())  # triangles only
    h = by_xy(holes(mesh))
    assert set(h) == {(-15, 0), (0, 0), (15, 0)}
    thru, blind, cb = h[(-15, 0)], h[(0, 0)], h[(15, 0)]
    # the corners lie on the true bore, so the circle through them is the bore within the mesh's round-off
    assert (thru["kind"], thru["depth"]) == ("through", pytest.approx(10, abs=1e-4))
    assert thru["diameter"] == pytest.approx(6, abs=1e-3)
    assert (blind["kind"], blind["bottom"], blind["depth"]) == ("blind", "flat", pytest.approx(6, abs=1e-4))
    assert blind["diameter"] == pytest.approx(5, abs=1e-3) and blind["axis"] == pytest.approx([0, 0, -1])
    assert cb["diameter"] == pytest.approx(6.6, abs=1e-3) and cb["depth"] == pytest.approx(3.5, abs=1e-4)
    assert cb["cbore"]["diameter"] == pytest.approx(11, abs=1e-3) and cb["cbore"]["depth"] == pytest.approx(6.5, abs=1e-4)
    assert len(thru["faces"]) >= 16  # a ring of facets, each a triangle of the mesh


def test_the_coded_plate_from_an_stl(plate, tmp_path):
    from build123d import Compound, Mesher, export_stl
    export_stl(plate, str(tmp_path / "plate.stl"), tolerance=0.01, angular_tolerance=0.1)
    hs = holes(Compound(Mesher().read(str(tmp_path / "plate.stl"))))
    got = sorted((round(h["diameter"], 2), h["kind"], round(h["depth"], 3), h.get("bottom")) for h in hs)
    assert got == [(3, "through", 10, None), (4, "blind", 8, "point"), (4.5, "through", 7.75, None),
                   (5, "blind", 6, "flat"), (6, "through", 10, None), (6.6, "through", 3.5, None)]
    pointed = next(h for h in hs if h.get("bottom") == "point")
    assert pointed["axis"] == pytest.approx([0, 0, 1]) and pointed["point_angle"] == pytest.approx(118, abs=1e-3)
    csk = next(h for h in hs if h.get("csk"))  # cones of facets, fitted on the bore's axis
    assert csk["csk"] == pytest.approx({"diameter": 9, "angle": 90}, abs=1e-3) and csk["diameter"] == pytest.approx(4.5, abs=1e-3)


def test_the_drawing_rows_get_their_countersink(plate):
    from anyshape.draw.part import head_seats
    from anyshape.draw.views import cylinders
    rows_ = head_seats([g for g in cylinders(plate) if g["hole"] and g["full"]])  # as the part sheet takes them
    annotate(plate, rows_)
    marked = [g for g in rows_ if g.get("csk")]
    assert len(marked) == 1 and marked[0]["csk"] == pytest.approx((9, 90))
    assert marked[0]["at"][:2] == pytest.approx((0, 15)) and marked[0]["r"] == pytest.approx(2.25)
    into = {(round(g["at"][0], 6), round(g["at"][1], 6), round(2 * g["r"], 6)): g.get("into") for g in rows_}
    assert into[(25, 15, 4)] == (0, 0, 1)  # drilled from below: the far side in the top view
    assert into[(-25, 15, 5)] == into[(0, -15, 6.6)] == into[(0, 15, 4.5)] == (0, 0, -1)
    assert into[(-25, -15, 6)] is None and into[(25, -15, 3)] is None  # a plain through hole has no side
    assert (0, -15, 11) not in into  # the counterbore is the drill's head, not a row of its own


def test_an_stl_part_gets_hole_table_rows(plate, tmp_path):
    from build123d import Compound, Mesher, export_stl
    from anyshape.draw.part import head_seats
    from anyshape.draw.views import cylinders
    export_stl(plate, str(tmp_path / "plate.stl"), tolerance=0.01, angular_tolerance=0.1)
    mesh = Compound(Mesher().read(str(tmp_path / "plate.stl")))
    assert cylinders(mesh) == []  # the drawing finds no round face in a mesh
    want = {(g["at"], round(2 * g["r"], 2), g["through"], round(g["t1"] - g["t0"], 3), g["open"])
            for g in head_seats([g for g in cylinders(plate) if g["hole"] and g["full"]])}
    rows_ = table_rows(mesh)
    assert {(g["at"], round(2 * g["r"], 2), g["through"], round(g["t1"] - g["t0"], 3), g["open"]) for g in rows_} == want
    cb = next(g for g in rows_ if g.get("cbore"))
    assert cb["cbore"] == pytest.approx((11, 6.5), abs=1e-3) and cb["into"] == (0, 0, -1)
    assert next(g for g in rows_ if g["at"][:2] == (25, 15))["into"] == (0, 0, 1)


def test_a_shape_with_no_faces():
    from build123d import Compound
    r = recognize(Compound([]))
    assert r["holes"] == [] and r["planes"] == [] and r["sheet"] is None and r["prism"] == {}


SRC = """
from anyshape import Assembly, assembly, part
""" + PLATE + """

@part(material="6061", process="cnc")
def plate():
    return coded_plate()


@assembly
def main():
    a = Assembly()
    a.add("plate", plate(), at=(100, 0, 0))
    return a
"""


def test_measure_features_command(make_project, run):
    proj = make_project({"design.py": SRC}, root="design:main")
    code, out, err = run(proj, "measure", "plate", "--features")
    assert code == 0, err
    got = rows(out)
    heads = [r["_"] for r in got]
    assert heads.count("hole") == 6 and heads.count("plane") == 6 and heads[:2] == ["prism", "sheet"]
    p = got[0]
    assert p["size"] == "80,60,10" and (p["holes"], p["planes"]) == ("6", "6") and p["kind"] == "computed"
    hs = [r for r in got if r["_"] == "hole"]
    cb = next(r for r in hs if r.get("cbore"))
    assert (cb["diameter"], cb["depth"], cb["cbore"], cb["cbore_depth"], cb["length"]) == ("6.6", "3.5", "11", "6.5", "10")
    assert cb["at"] == "100,-15,5"  # in the design frame: the part sits at x=100
    ck = next(r for r in hs if r.get("csk"))
    assert (ck["csk"], ck["csk_angle"], ck["kind"]) == ("9", "90", "through")
    pt = next(r for r in hs if r.get("bottom") == "point")
    assert (pt["axis"], pt["point_angle"], pt["depth"]) == ("0,0,1", "118", "8")
    face = int(cb["faces"].split(",")[0])
    code, out, _ = run(proj, "measure", "plate", "--face", str(face))
    assert rows(out)[0]["hole"] == "true"  # the face numbers are measure's own
    assert run(proj, "measure", "/", "--features")[0] == 1  # an assembly has no faces of its own
    assert all("facets" not in r for r in hs)  # an exact part's holes list their few faces
    assert run(proj, "measure", "plate", "--features", "--face", "1")[0] == 2
    assert run(proj, "measure", "plate", "plate", "--features")[0] == 2
