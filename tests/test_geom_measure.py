"""geom: shape_props, fill (Node.props), distance, describe, and the measure command."""
from __future__ import annotations

import math

import numpy as np
import pytest

from anyshape.core import frames as F
from anyshape.core.measure import describe, distance, fill, nearest, overlap, shape_props
from anyshape.model import Design, Node, StaticProvider
from conftest import rows


@pytest.fixture(scope="module")
def plate():
    from build123d import Box, Cylinder, Pos
    return Box(20, 10, 5) - Pos(3, 0, 0) * Cylinder(2, 10)


def test_shape_props_are_exact(plate):
    from build123d import Box
    p = shape_props(plate)
    assert p["volume_mm3"] == pytest.approx(20 * 10 * 5 - math.pi * 4 * 5, rel=1e-9)
    assert p["area_mm2"] == pytest.approx(2 * (200 - 4 * math.pi) + 2 * (100 + 50) + 2 * math.pi * 2 * 5, rel=1e-9)
    assert p["bbox"] == pytest.approx([-10, -5, -2.5, 10, 5, 2.5], abs=1e-9)
    assert p["size"] == pytest.approx([20, 10, 5])
    assert (p["faces"], p["edges"], p["solids"]) == (7, 15, 1)
    # the hole at x=3 moves the centre of mass to -x by (hole volume * 3) / volume
    assert p["com"][0] == pytest.approx(-(math.pi * 4 * 5 * 3) / p["volume_mm3"], rel=1e-9)
    b = shape_props(Box(20, 10, 4))  # a box about its centre: V (b^2 + c^2) / 12
    v = 800
    assert np.diag(b["inertia_mm5"]) == pytest.approx([v * (100 + 16) / 12, v * (400 + 16) / 12, v * (400 + 100) / 12])
    import json
    json.dumps(p)  # the provider keeps it on disk as JSON


def test_shape_props_of_a_sheet_and_of_nothing():
    from build123d import Rectangle
    p = shape_props(Rectangle(10, 4))
    assert p["volume_mm3"] == pytest.approx(0, abs=1e-9) and p["area_mm2"] == pytest.approx(40)
    assert p["com"] == pytest.approx([0, 0, 0], abs=1e-9) and p["inertia_mm5"] is None
    assert shape_props(None)["bbox"] is None


def M(x=0.0, y=0.0, z=0.0, rz=0.0):
    return F.mul(F.translate(x, y, z), F.rot_z(rz))


def node(path, kind="made", **kw):
    return Node(path, path.rsplit("/", 1)[-1], kind, **kw)


def tree(shapes):
    """root: a (PETG fdm), b (6061 at x=100), sub (assembly x2 qty: motor bought, car reference,
    ties loose with mass, broken leaf), bare (no material)."""
    from build123d import Box
    shapes.update({"k10": Box(10, 10, 10), "k20": Box(20, 20, 20), "k4": Box(4, 4, 4)})
    root = node("", "assembly", children=[
        node("a", material="PETG", process="fdm", shape_key="k10"),
        node("b", material="6061", process="cnc", shape_key="k10", world=M(100)),
        node("sub", "assembly", qty=2, world=M(0, 50), children=[
            node("sub/motor", "bought", shape_key="k20", world=M(0, 50), meta={"mass_g": 55.0, "mass_kind": "datasheet"}),
            node("sub/car", "reference", shape_key="k20", world=M(500), meta={"mass_g": 1.5e6}),
            node("sub/ties", "bought", qty=20, meta={"mass_g": 0.5, "loose": True}),
            node("sub/broken", "made", material="PLA", process="fdm")]),
        node("bare", shape_key="k4", world=M(0, 0, 30))])
    return root


def test_fill_leaves_and_rollup():
    shapes: dict = {}
    root = tree(shapes)
    d = Design(None, root, StaticProvider(shapes))
    fill(d)
    a, b = d.node("a").props, d.node("b").props
    assert a["mass_g"] == pytest.approx(1000 * 1.27e-3 * 0.5) and a["mass_kind"] == "estimate"
    assert b["mass_g"] == pytest.approx(1000 * 2.70e-3) and b["mass_kind"] == "computed"
    assert b["bbox"] == pytest.approx([95, -5, -5, 105, 5, 5]) and b["com"] == pytest.approx([100, 0, 0], abs=1e-9)
    assert b["size"] == pytest.approx([10, 10, 10]) and (b["faces"], b["edges"]) == (6, 12)
    assert d.node("sub/motor").props["mass_g"] == 55.0 and d.node("sub/motor").props["mass_kind"] == "datasheet"
    assert d.node("sub/ties").props == {"mass_g": 0.5, "mass_kind": "datasheet"}
    assert d.node("sub/broken").props == {}
    assert d.node("bare").props["mass_g"] is None and "mass_kind" not in d.node("bare").props
    sub = d.node("sub").props
    assert sub["mass_g"] == pytest.approx(55 + 20 * 0.5)  # the car is a reference; loose ties are in the mass
    assert sub["loose_g"] == pytest.approx(20 * 0.5)  # the ties have no place: weighed apart
    assert sub["parts"] == 22 and sub["unknown_mass"] == 1
    assert sub["bbox"] == pytest.approx([-10, 40, -10, 10, 60, 10])
    r = d.root.props
    assert r["parts"] == 2 + 2 * 22 + 1 and r["unknown_mass"] == 2 * 1 + 1 and r["loose_g"] == pytest.approx(20)
    m = [0.635, 2.7, 2 * 55.0]
    assert r["mass_g"] == pytest.approx(sum(m) + 20) and r["mass_kind"] == "estimate"
    assert r["com"] == pytest.approx(list((2.7 * np.array([100, 0, 0]) + 110 * np.array([0, 50, 0])) / sum(m)))
    assert r["bbox"] == pytest.approx([-10, -5, -10, 105, 60, 32])
    assert r["volume_mm3"] == pytest.approx(1000 + 1000 + 2 * 8000 + 64)


def test_fill_measures_each_shape_once_through_the_provider():
    from build123d import Box
    calls = []

    class P(StaticProvider):
        def props(self, key):
            calls.append(key)
            return shape_props(self.shapes[key])

    root = node("", "assembly", children=[node(f"p{i}", material="PETG", shape_key="k", world=M(10 * i))
                                          for i in range(5)])
    d = Design(None, root, P({"k": Box(1, 2, 3)}))
    fill(d)
    assert len(calls) == 5  # the provider caches per key; fill asks it, it does not keep its own copy
    assert d.root.props["size"] == pytest.approx([41, 2, 3]) and d.root.props["parts"] == 5


def test_fill_turned_parts_and_a_leaf_root():
    from build123d import Box
    d = Design(None, node("", shape_key="k", material="6061", world=M(rz=90)), StaticProvider({"k": Box(20, 10, 2)}))
    fill(d)
    assert d.root.props["bbox"] == pytest.approx([-5, -10, -1, 5, 10, 1])  # a square turn is exact
    assert d.root.props["size"] == pytest.approx([20, 10, 2])  # its own box
    d = Design(None, node("", shape_key="k", world=M(rz=30)), StaticProvider({"k": Box(20, 10, 2)}))
    fill(d)
    bb = d.root.props["bbox"]
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    assert bb[3] == pytest.approx(10 * c + 5 * s) and bb[4] == pytest.approx(10 * s + 5 * c)  # corners: exact here


def test_fill_reports_a_shape_it_cannot_measure_and_goes_on():
    from build123d import Box

    class Bad(StaticProvider):
        def props(self, key):
            if key == "bad":
                raise RuntimeError("kernel said no")
            return shape_props(self.shapes[key])

    root = node("", "assembly", children=[node("x", shape_key="bad"), node("y", shape_key="ok", material="PLA"),
                                          node("x2", shape_key="bad")])
    d = Design(None, root, Bad({"ok": Box(1, 1, 1)}))
    fill(d)
    assert [f.code for f in d.findings] == ["build.measure"] and d.findings[0].path == "x"  # once per part
    assert d.root.props["mass_g"] == pytest.approx(1.24e-3) and d.root.props["unknown_mass"] == 2


def test_fill_factor_setting():
    from build123d import Box

    class Proj:
        def setting(self, k, default=None):
            return 0.2 if k == "print.fill_factor" else default

    d = Design(Proj(), node("", shape_key="k", material="PETG", process="fdm"), StaticProvider({"k": Box(10, 10, 10)}))
    fill(d)
    assert d.root.props["mass_g"] == pytest.approx(1000 * 1.27e-3 * 0.2)


def test_design_of_fills():
    from build123d import Box
    d = Design.of({"a": (Box(10, 10, 10), {"material": "PLA"})})
    assert d.node("a").props["mass_g"] == pytest.approx(1.24) and d.root.props["mass_g"] == pytest.approx(1.24)


def test_distance_touch_overlap_inside():
    from build123d import Box, Pos
    assert distance(Box(1, 1, 1), Pos(5, 0, 0) * Box(1, 1, 1)) == pytest.approx(4)
    got = nearest(Box(2, 2, 2), Pos(0, 0, 5) * Box(2, 2, 2))
    assert got["distance"] == pytest.approx(3) and got["a"][2] == pytest.approx(1) and got["b"][2] == pytest.approx(4)
    assert distance(Box(2, 2, 2), Pos(2, 0, 0) * Box(2, 2, 2)) == pytest.approx(0, abs=1e-9)
    assert overlap(Box(2, 2, 2), Pos(1, 0, 0) * Box(2, 2, 2)) == pytest.approx(4)
    inside = nearest(Box(10, 10, 10), Box(1, 1, 1))  # no boundary meets; the kernel alone says 4.5
    assert inside["distance"] == 0 and inside["inside"]
    assert nearest(Box(1, 1, 1), Box(10, 10, 10))["inside"]


def test_describe_faces_and_edges(plate):
    from build123d import Cylinder
    kinds = [describe(plate, face=i) for i in range(7)]
    hole = [k for k in kinds if k["type"] == "cylinder"][0]
    assert hole["radius"] == pytest.approx(2) and hole["hole"] is True
    assert hole["axis"] == pytest.approx([0, 0, 1]) or hole["axis"] == pytest.approx([0, 0, -1])
    assert hole["at"] == pytest.approx([3, 0, 0], abs=1e-9)
    top = [k for k in kinds if k["type"] == "plane" and k["centre"][2] > 2][0]
    assert top["normal"] == pytest.approx([0, 0, 1]) and top["area_mm2"] == pytest.approx(200 - 4 * math.pi)
    boss = [describe(Cylinder(3, 5), face=i) for i in range(3)]
    assert [b["hole"] for b in boss if b["type"] == "cylinder"] == [False]
    edges = [describe(plate, edge=i) for i in range(15)]
    circles = [e for e in edges if e["type"] == "circle"]
    assert len(circles) == 2 and all(e["radius"] == pytest.approx(2) and e["angle_deg"] == pytest.approx(360) for e in circles)
    assert sorted(round(e["length"], 6) for e in edges if e["type"] == "line") == [5] * 5 + [10] * 4 + [20] * 4  # the hole has a seam
    with pytest.raises(IndexError, match="7 faces"):
        describe(plate, face=7)
    assert describe(plate)["faces"] == 7


SRC = '''
from anyshape import Assembly, assembly, buy, part


@part(material="PETG", process="fdm")
def block(w=20.0):
    from build123d import Box, Cylinder, Pos
    return Box(w, w, 10) - Pos(0, 0, 0) * Cylinder(3, 10)


@assembly
def main():
    a = Assembly()
    a.add("left", block())
    a.add("right", block(), at=(50, 0, 0))
    return a
'''


@pytest.fixture
def proj(make_project):
    return make_project({"design.py": SRC}, root="design:main")


def test_measure_command(proj, run, parse):
    code, out, err = run(proj, "measure", "left")
    assert code == 0, err
    r = parse(out)[0]
    assert r["_"] == "measure" and r["size"] == "20,20,10" and r["material"] == "PETG"
    assert float(r["mass_g"]) == pytest.approx((4000 - math.pi * 90) * 1.27e-3 * 0.5, rel=1e-3)
    assert r["mass_kind"] == "estimate"
    code, out, _ = run(proj, "measure", "/")
    r = parse(out)[0]
    assert r["parts"] == "2" and r["size"] == "70,20,10" and r["kind"] == "assembly"
    code, out, _ = run(proj, "measure", "left", "right")
    r = parse(out)[0]
    assert r["_"] == "distance" and float(r["mm"]) == pytest.approx(30) and r["delta"] == "50,0,0"
    assert r["at_a"] == "10,-10,-5" or float(r["at_a"].split(",")[0]) == pytest.approx(10)
    code, out, _ = run(proj, "measure", "right", "--face", "6")
    r = parse(out)[0]
    assert r["_"] == "face" and r["type"] == "cylinder" and r["hole"] == "true" and r["radius"] == "3"
    assert r["at"].split(",")[0] == "50"  # in the design frame
    code, out, _ = run(proj, "measure", "right", "--edge", "0")
    assert parse(out)[0]["_"] == "edge" and parse(out)[0]["type"] == "line"


def test_measure_command_errors(proj, run, parse):
    code, out, _ = run(proj, "measure")  # no path: the root
    assert code == 0 and parse(out)[0]["path"] == "/"
    assert run(proj, "measure", "left", "--face")[0] == 2
    assert run(proj, "measure", "left", "right", "--face", "1")[0] == 2
    assert run(proj, "measure", "left", "--bogus")[0] == 2
    code, _, err = run(proj, "measure", "lefty")
    assert code == 2 and "did you mean left" in err[0]  # a path that names no node is a usage error
    code, _, err = run(proj, "measure", "left", "--face", "99")
    assert code == 1 and "faces" in err[0]
    code, _, err = run(proj, "measure", "/", "--face", "0")
    assert code == 1


def test_bought_parts_with_a_material_weigh_their_volume():
    from build123d import Box
    root = node("", "assembly", children=[
        node("board", "bought", definition="design:lumber", material="lumber", shape_key="k"),
        node("rod", "bought", definition="catalog:rod_8mm", material="6061", shape_key="k"),
        node("motor", "bought", definition="catalog:motor", shape_key="k")])
    d = Design(None, root, StaticProvider({"k": Box(100, 10, 10)}))
    fill(d)
    from anyshape.lib import materials
    rho = materials.get("lumber")["density_g_cm3"] / 1000
    assert d.node("board").props["mass_g"] == pytest.approx(10000 * rho)
    assert d.node("board").props["mass_kind"] in ("computed", "estimate")
    assert d.node("rod").props["mass_g"] == pytest.approx(27.0) and d.node("rod").props["mass_kind"] == "estimate"
    assert d.node("motor").props["mass_g"] is None and d.root.props["unknown_mass"] == 1


def test_measure_a_node_against_its_own_assembly(proj, run, parse):
    code, out, err = run(proj, "measure", "left", "/")
    assert code == 0, err
    r = parse(out)[0]
    assert float(r["mm"]) == pytest.approx(30) and "overlap_mm3" not in r  # left is not measured against itself
    assert run(proj, "measure", "left", "left")[0] == 2


def test_measure_a_loose_item(make_project, run):
    src = SRC.replace('    return a\n', '    a.add("ties", buy("cable ties", price=3.0, supplier="any"), qty=20)\n'
                      '    a.add("clips", buy("clips", price=2.0, supplier="any", mass_g=1.5), qty=4)\n    return a\n')
    p = make_project({"design.py": src}, root="design:main", name="loose")
    code, _, err = run(p, "measure", "ties")
    assert code == 1 and "loose item" in err[0]
    code, out, err = run(p, "measure", "clips")
    assert code == 0, err
    r = rows(out)[0]
    assert (r["qty"], r["mass_g"]) == ("4", "1.5")  # per item
    code, out, _ = run(p, "measure")
    assert float(rows(out)[0]["loose_g"]) == pytest.approx(6.0)


def test_section_properties():
    from build123d import Box, Cylinder, Pos
    from anyshape.core.measure import section
    s = section(Box(20, 10, 50), "z", 5)
    assert s["area_mm2"] == pytest.approx(200) and s["centroid"] == pytest.approx([0, 0, 5], abs=1e-9)
    assert s["ix_mm4"] == pytest.approx(20 * 10 ** 3 / 12) and s["iy_mm4"] == pytest.approx(10 * 20 ** 3 / 12)
    assert s["j_mm4"] == pytest.approx(s["ix_mm4"] + s["iy_mm4"]) and s["size"] == pytest.approx([20, 10])
    tube = Cylinder(10, 40) - Cylinder(8, 40)
    t = section(tube, "z", 0)
    assert t["area_mm2"] == pytest.approx(math.pi * (100 - 64), rel=1e-6)
    assert t["ix_mm4"] == pytest.approx(math.pi / 4 * (10 ** 4 - 8 ** 4), rel=1e-6) and t["regions"] == 1
    x = section(Box(20, 10, 50), "x", 3)  # a cut across x: moments about y and z
    assert x["area_mm2"] == pytest.approx(500) and x["iy_mm4"] == pytest.approx(10 * 50 ** 3 / 12)
    assert x["iz_mm4"] == pytest.approx(50 * 10 ** 3 / 12)
    two = section(Box(10, 10, 10) + Pos(30, 0, 0) * Box(10, 10, 10), "z", 0)
    assert two["regions"] == 2 and two["area_mm2"] == pytest.approx(200)
    assert section(Box(10, 10, 10), "z", 50) == {"axis": "z", "offset": 50.0, "area_mm2": 0.0}
    with pytest.raises(ValueError):
        section(Box(1, 1, 1), "w", 0)


def test_measure_section_command(proj, run, parse):
    code, out, err = run(proj, "measure", "right", "--section", "z=0")
    assert code == 0, err
    r = parse(out)[0]
    assert r["_"] == "section" and (r["axis"], r["at"]) == ("z", "0") and float(r["area_mm2"]) == pytest.approx(400 - 9 * math.pi, rel=1e-4)
    assert r["centroid"].startswith("50,")  # in the design frame
    code, out, _ = run(proj, "measure", "/", "--section=x=50")
    assert float(parse(out)[0]["area_mm2"]) == pytest.approx(200 - 60, rel=1e-4)  # the right block, through its hole
    assert run(proj, "measure", "right", "--section", "q=1")[0] == 2
    assert run(proj, "measure", "right", "--section", "z")[0] == 2


def test_a_turned_round_part_has_its_exact_box(monkeypatch):
    from build123d import Cylinder
    from anyshape.core import measure
    shapes = {"cyl": Cylinder(5, 20)}
    d = Design(None, node("", shape_key="cyl", world=M(100, 0, 0, rz=45)), StaticProvider(shapes))
    fill(d)
    assert d.root.props["bbox"] == pytest.approx([95, -5, -10, 105, 5, 10], abs=1e-6)  # not 5 * sqrt(2)
    measure._TURNED.pop(d.provider, None)
    monkeypatch.setattr(measure, "TURNED_PER_FILL", 0)  # past the budget: Arvo's bound, never smaller
    fill(d)
    assert d.root.props["bbox"][3] == pytest.approx(100 + 5 * 2 ** 0.5)


def test_turned_boxes_contain_the_part_property():
    """Random parts at random turns: the box holds the moved shape's exact box and the centre of
    mass is the moved shape's own."""
    from build123d import Box, Cylinder, Pos
    rng = np.random.default_rng(7)
    for i in range(12):
        a, b, c = rng.uniform(2, 30, 3)
        shape = Box(a, b, c) - Pos(a / 4, 0, 0) * Cylinder(min(a, b) / 6, 2 * c)
        m = F.mul(F.translate(*rng.uniform(-50, 50, 3)), F.rot_z(rng.uniform(0, 360)),
                  F.rot_x(rng.uniform(0, 360)), F.rot_y(rng.uniform(0, 360)))
        d = Design(None, node("", shape_key="s", material="PLA", world=m), StaticProvider({"s": shape}))
        fill(d)
        moved = shape.moved(F.to_location(m))
        exact = moved.bounding_box(optimal=True)
        bb = d.root.props["bbox"]
        assert bb[:3] == pytest.approx(list(exact.min), abs=1e-6) and bb[3:] == pytest.approx(list(exact.max), abs=1e-6)
        from build123d import CenterOf
        assert d.root.props["com"] == pytest.approx(list(moved.center(CenterOf.MASS)), abs=1e-6)
        assert d.root.props["mass_g"] == pytest.approx(moved.volume * 1.24e-3, rel=1e-9)


def test_fill_speed_on_a_big_tree():
    """20 000 leaves of 10 shapes at 100 turns: props for all, every assembly rolled up."""
    import time
    from build123d import Box

    class P(StaticProvider):
        def __init__(self, shapes):
            super().__init__(shapes)
            self.cache = {}

        def props(self, key):
            if key not in self.cache:
                self.cache[key] = shape_props(self.shapes[key])
            return self.cache[key]

    root = node("", "assembly")
    for g in range(200):
        a = node(f"g{g}", "assembly")
        a.children = [node(f"g{g}/p{j}", material="PETG", process="fdm", shape_key=f"k{j % 10}",
                           world=F.mul(F.translate(g * 10, j, 0), F.rot_z(j * 7))) for j in range(100)]
        root.children.append(a)
    d = Design(None, root, P({f"k{i}": Box(1 + i, 2, 3) for i in range(10)}))
    fill(d)  # the first fill measures 10 shapes and 100 turned boxes
    t0 = time.perf_counter()
    fill(d)
    dt = time.perf_counter() - t0
    print(f"\nfill 20000 leaves: {dt * 1000:.0f} ms")
    assert d.root.props["parts"] == 20000 and d.root.props["mass_g"] == pytest.approx(
        200 * sum(10 * (1 + i) * 6 for i in range(10)) * 1.27e-3 * 0.5)
    assert dt < 1.0


def test_a_damaged_node_loses_only_itself():
    from build123d import Box
    root = node("", "assembly", children=[node("bad", shape_key="k", world=None),
                                          node("good", shape_key="k", material="PLA")])
    d = Design(None, root, StaticProvider({"k": Box(10, 10, 10)}))
    fill(d)
    assert d.node("bad").props == {} and [f.path for f in d.findings] == ["bad"]
    assert d.root.props["mass_g"] == pytest.approx(1.24) and d.root.props["unknown_mass"] == 1


def test_distance_is_symmetric_and_section_matches_volume_property():
    """Random blocks with a bore: distance(a, b) == distance(b, a); integrating the cut area over
    the height gives the volume."""
    from build123d import Box, Cylinder, Pos
    from anyshape.core.measure import section
    rng = np.random.default_rng(3)
    for _ in range(6):
        a, b, c = rng.uniform(5, 20, 3)
        r = min(a, b) / 5
        s = Box(a, b, c) - Pos(a / 5, 0, 0) * Cylinder(r, 2 * c)
        o = Pos(*rng.uniform(-30, 30, 3)) * Box(*rng.uniform(1, 8, 3))
        assert distance(s, o) == pytest.approx(distance(o, s), abs=1e-9)
        z = rng.uniform(-c / 2, c / 2)
        assert section(s, "z", z)["area_mm2"] * c == pytest.approx(shape_props(s)["volume_mm3"], rel=1e-6)


def test_an_assembly_is_measured_without_its_references(make_project, run, parse):
    src = SRC.replace('    return a\n', '    a.add("wall", ref("wall", size=(10, 100, 100)), at=(200, 0, 0))\n    return a\n')
    src = src.replace("import Assembly, assembly, buy, part", "import Assembly, assembly, buy, part, ref")
    p = make_project({"design.py": src}, root="design:main", name="refs")
    code, out, err = run(p, "measure", "--section", "z=0")
    assert code == 0, err
    assert parse(out)[0]["size"].split(",")[0] == "70"  # the wall is not cut
    code, out, _ = run(p, "measure", "wall", "/")
    assert float(parse(out)[0]["mm"]) == pytest.approx(200 - 5 - 60)  # the wall against the blocks


def test_describe_every_kind_of_surface_and_curve():
    from build123d import Circle, Cone, Ellipse, Pos, Rectangle, Sphere, Spline, Torus, loft
    cone = Cone(10, 5, 20)
    k = {d["type"]: d for d in (describe(cone, face=i) for i in range(len(cone.faces())))}
    assert k["cone"]["half_angle_deg"] == pytest.approx(math.degrees(math.atan(5 / 20)))
    assert k["cone"]["hole"] is False and k["cone"]["axis"] == pytest.approx([0, 0, 1])
    s = describe(Sphere(7), face=0)
    assert (s["type"], s["radius"], s["hole"]) == ("sphere", pytest.approx(7), False)
    t = describe(Torus(20, 4), face=0)
    assert (t["type"], t["radius"], t["minor_radius"]) == ("torus", pytest.approx(20), pytest.approx(4))
    lofted = loft([Circle(10).face(), Pos(0, 0, 20) * Rectangle(8, 8).face()])
    kinds = {describe(lofted, face=i)["type"] for i in range(len(lofted.faces()))}
    assert "plane" in kinds and kinds - {"plane"}  # the sides are free-form: named, not guessed
    e = describe(Ellipse(10, 4).edges()[0], edge=0)
    assert (e["type"], e["radius"], e["minor_radius"]) == ("ellipse", pytest.approx(10), pytest.approx(4))
    sp = describe(Spline((0, 0, 0), (5, 5, 0), (10, 0, 0)), edge=0)
    assert sp["type"] == "bspline" and sp["length"] > 14 and sp["end"] == pytest.approx([10, 0, 0])


def test_wall_behind_a_face(plate):
    from build123d import Rectangle
    kinds = [describe(plate, face=i) for i in range(7)]
    top = [k for k in kinds if k["type"] == "plane" and k["centre"][2] > 2][0]
    assert top["wall_mm"] == pytest.approx(5) and "wall_max_mm" not in top  # the plate is 5 thick everywhere
    hole = [k for k in kinds if k["type"] == "cylinder"][0]
    assert 3 <= hole["wall_mm"] < 3.5 and hole["wall_max_mm"] == pytest.approx(11, abs=0.1)  # 3 to the sides, 11 to the far end
    side = [k for k in kinds if k["type"] == "plane" and k["normal"] == pytest.approx([0, -1, 0])][0]
    assert 3 <= side["wall_mm"] < 3.5 and side["wall_max_mm"] == pytest.approx(10)  # thinnest in front of the hole
    assert "wall_mm" not in describe(Rectangle(10, 4).faces()[0], face=0)  # a sheet has no wall behind it


def test_turned_boxes_are_kept_per_provider():
    """Tests name parts "k" in every design: one design's box must never answer for another's."""
    from build123d import Box
    for size in (10, 40):
        d = Design(None, node("", shape_key="k", world=M(rz=45)), StaticProvider({"k": Box(size, size, 1)}))
        fill(d)
        assert d.root.props["bbox"][3] == pytest.approx(size / 2 * 2 ** 0.5)


def test_a_fill_factor_out_of_range_is_a_finding():
    from build123d import Box

    class Proj:
        def setting(self, k, default=None):
            return 40 if k == "print.fill_factor" else default  # meant 40 %

    d = Design(Proj(), node("", shape_key="k", material="PETG", process="fdm"), StaticProvider({"k": Box(10, 10, 10)}))
    fill(d)
    assert d.root.props["mass_g"] == pytest.approx(1000 * 1.27e-3 * 0.5)
    assert [f.code for f in d.findings] == ["build.measure"] and "fill_factor" in d.findings[0].msg


def test_a_kernel_failure_is_a_clean_error(proj, run, monkeypatch):
    from anyshape.core import measure as M

    def boom(a, b):
        raise ValueError("the distance could not be computed")
    monkeypatch.setattr(M, "nearest", boom)
    code, out, err = run(proj, "measure", "left", "right")
    assert code == 1 and "measure.failed" in err[0] and "could not be computed" in err[0] and not out


def test_section_of_an_angle_has_principal_moments():
    """A 20 x 20 x 2 equal angle: principal moments from the textbook formula for an L section,
    the trace kept, and none for a symmetric cut."""
    from build123d import Box, Pos
    from anyshape.core.measure import section
    angle = Pos(10, 1, 0) * Box(20, 2, 50) + Pos(1, 11, 0) * Box(2, 18, 50)
    s = section(angle, "z", 0)
    assert s["area_mm2"] == pytest.approx(76)
    assert s["i_min_mm4"] + s["i_max_mm4"] == pytest.approx(s["ix_mm4"] + s["iy_mm4"])
    assert s["ix_mm4"] == pytest.approx(s["iy_mm4"])
    assert s["i_min_mm4"] < s["ix_mm4"] < s["i_max_mm4"]
    # equal angle: principal axes at 45 degrees, I = Ix -/+ |Ixy|; Ixy by parallel axes
    cx = (40 * 10 + 36 * 1) / 76
    ixy = 40 * (10 - cx) * (1 - cx) + 36 * (1 - cx) * (11 - cx)
    assert s["i_min_mm4"] == pytest.approx(s["ix_mm4"] - abs(ixy), rel=1e-6)
    assert "i_min_mm4" not in section(Box(20, 10, 5), "z", 0)


def test_a_sliced_part_weighs_what_the_slicer_said(monkeypatch):
    from build123d import Box
    from anyshape.fab import printing
    calls = []

    def sliced(design, node):
        calls.append(node.path)
        return {"grams": 11.37, "time_h": 0.95, "kind": "computed", "basis": "sliced"} if node.shape_key == "a" else None
    monkeypatch.setattr(printing, "sliced", sliced)
    root = node("", "assembly", children=[node(f"p{i}", shape_key="a", material="PETG", process="fdm") for i in range(3)]
                + [node("q", shape_key="b", material="PETG", process="fdm")])
    d = Design(None, root, StaticProvider({"a": Box(30, 30, 30), "b": Box(10, 10, 10)}))
    fill(d)
    assert d.node("p0").props["mass_g"] == 11.37 and d.node("p0").props["mass_kind"] == "computed"
    assert d.node("q").props["mass_g"] == pytest.approx(1000 * 1.27e-3 * 0.5) and d.node("q").props["mass_kind"] == "estimate"
    assert len(calls) == 2  # once per part, not per copy


def test_describe_a_moved_solid_in_its_own_frame():
    """Faces of a located shape (Pos * Cylinder) are described where they are, walls included."""
    from build123d import Compound, Cylinder, Pos, Rot
    s = Compound([Pos(50, 0, 0) * Rot(90, 0, 0) * Cylinder(3, 10)])
    faces = [describe(s, face=i) for i in range(len(s.faces()))]
    side = [f for f in faces if f["type"] == "cylinder"][0]
    assert side["at"] == pytest.approx([50, 0, 0], abs=1e-9) and abs(side["axis"][1]) == pytest.approx(1)
    assert side["hole"] is False and side["wall_mm"] == pytest.approx(6, abs=0.3)  # across the rod
    ends = [f for f in faces if f["type"] == "plane"]
    assert sorted(round(f["centre"][1], 6) for f in ends) == [-5, 5] and all(f["wall_mm"] == pytest.approx(10) for f in ends)


def test_describe_speed():
    """A click is answered at once: every face of a filleted, drilled block, walls included."""
    import time
    from build123d import Box, Cylinder, Pos, fillet
    s = fillet(Box(40, 30, 20).edges(), 3)
    for x in (-10, 0, 10):
        s = s - Pos(x, 0, 0) * Cylinder(2.5, 30)
    n = len(s.faces())
    t0 = time.perf_counter()
    got = [describe(s, face=i) for i in range(n)]
    dt = time.perf_counter() - t0
    print(f"\ndescribe {n} faces with walls: {dt * 1000:.0f} ms")
    assert sum(1 for g in got if g.get("hole")) == 3 and all("wall_mm" in g for g in got)
    assert dt < 2.0


@pytest.mark.parametrize("argv", [["left", "--section", "z=abc"], ["left", "--face", "x"], ["/", "/"],
                                  ["left", "right", "/"], ["left", "--face", "1", "--edge", "2"],
                                  ["left", "--section", "z=1", "--face", "0"], ["--section=w=3"]])
def test_measure_bad_command_lines_are_usage_errors(proj, run, argv):
    code, out, err = run(proj, "measure", *argv)
    assert code == 2 and not out and err[0].startswith("error code=usage")


def test_measure_json_rows(proj, run):
    import json
    code, out, _ = run(proj, "measure", "left", "--face", "6", json_mode=True)
    r = json.loads(out[0])
    assert code == 0 and r["_"] == "face" and r["type"] == "cylinder" and r["radius"] == 3 and r["hole"] is True


def test_measure_a_node_against_all_it_holds(make_project, run):
    src = SRC.replace('    a.add("right", block(), at=(50, 0, 0))\n', '')
    p = make_project({"design.py": src}, root="design:main", name="one")
    code, _, err = run(p, "measure", "/", "left")
    assert code == 1 and "holds nothing outside left" in err[0]


def test_a_part_placed_absurdly_far_keeps_numbers_finite():
    """pos=1e308 (a typo) must not put Infinity in the scene: that part leaves size and centre out."""
    import json
    from build123d import Box
    far = node("far", shape_key="k", material="PETG", process="fdm")
    far.world = [1, 0, 0, 1e308, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    bad = node("bad", shape_key="k", material="PETG", process="fdm")
    bad.world = [float("nan")] * 3 + [0] + [0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    root = node("", "assembly", children=[node("near", shape_key="k", material="PETG", process="fdm"), far, bad])
    d = Design(None, root, StaticProvider({"k": Box(10, 10, 10)}))
    fill(d)
    json.dumps(d.root.props, allow_nan=False)
    assert d.root.props["com"] == pytest.approx([0, 0, 0]) and d.root.props["size"] == pytest.approx([10, 10, 10])
    assert d.root.props["mass_g"] == pytest.approx(3 * d.node("near").props["mass_g"])
    assert sorted(f.path for f in d.findings if f.code == "build.measure") == ["bad", "far"]


def test_wall_finds_the_thinnest_line_between_samples():
    """Scout's block: a 10 mm counterbore whose axis is 15 mm in from the -Y side leaves 10.0 mm
    of wall at its closest line, between the grid's samples; the reading must not be thicker."""
    from build123d import Box, Cylinder, Pos
    s = Box(40, 30, 12) - Pos(0, 0, 6 - 2.7) * Cylinder(5, 5.4)
    side = [i for i in range(len(s.faces())) if (lambda d: d["type"] == "plane" and d["normal"] == pytest.approx([0, -1, 0]))(describe(s, face=i))][0]
    assert describe(s, face=side)["wall_mm"] == pytest.approx(10.0, abs=1e-3)
