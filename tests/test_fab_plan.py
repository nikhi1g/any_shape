"""fab.plan and the `make` and `print` verbs."""
import json

import pytest

from anyshape.model import Design

bd = pytest.importorskip("build123d")

DESIGN = '''
from anyshape import Assembly, assembly, part

@part(material="PETG", process="fdm")
def bracket(w=40.0):
    from build123d import Box
    return Box(w, 20, 5)

@part(material="aluminium")
def plate():
    from build123d import Box, Cylinder, Pos
    return Box(80, 40, 3) - Pos(20, 0, 0) * Cylinder(4, 3)

@part(material="PLA")
def lump():
    from build123d import Sphere
    return Sphere(15)

@assembly
def main():
    a = Assembly()
    a.add("b1", bracket())
    a.add("b2", bracket(), at=(0, 50, 0))
    a.add("plate", plate(), at=(0, 0, 20))
    a.add("lump", lump(), at=(100, 0, 0))
    return a
'''


def test_plan_recommends_compares_and_links():
    from anyshape.fab.plan import make_plan
    d = Design.of({"plate": (bd.Box(80, 40, 3) - bd.Cylinder(4, 3), {"material": "aluminium"}),
                   "cube": (bd.Box(20, 20, 20), {"material": "PETG", "process": "fdm"})})
    plan = {p["path"]: p for p in make_plan(d)}
    plate, cube = plan["plate"], plan["cube"]
    assert {a["process"] for a in plate["alternatives"]} | {plate["process"]} == {"cnc", "laser", "sheet"}
    assert plate["process"] == "laser" and plate["why"].startswith("cheapest of 3 that pass")
    assert cube["process"] == "fdm" and cube["why"].startswith("the design names fdm")
    assert all(s["url"].startswith("https://") for s in plate["services"])
    assert plate["local"]["url"] == "https://www.google.com/maps/search/laser+cutting+service"
    assert [f["format"] for f in plate["files"]] == ["dxf"]


@pytest.fixture
def project(tmp_path):
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "demo", "root": "design:main", "budget_usd": 100}))
    (tmp_path / "design.py").write_text(DESIGN)
    return tmp_path


def run(project, *argv):
    from anyshape.cli import main
    import contextlib, io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(["-C", str(project), "--no-daemon", "--json", *argv])
    return code, [json.loads(l) for l in out.getvalue().splitlines() if l.startswith("{")]


def test_make_verb(project):
    code, rows = run(project, "make")
    makes = {r["path"]: r for r in rows if r["_"] == "make"}
    assert set(makes) == {"b1", "plate", "lump"}  # b2 is b1's twin
    assert makes["b1"]["qty"] == 2 and makes["b1"]["process"] == "fdm"
    assert makes["plate"]["process"] == "laser"
    assert makes["lump"]["process"] in ("fdm", "sla", "sls")
    files = [r for r in rows if r["_"] == "file"]
    assert any(f["file"].endswith(".3mf") and not f.get("missing") for f in files)
    total = [r for r in rows if r["_"] == "total"][0]
    assert total["usd"] > 0 and total["kind"] == "estimate" and (total["parts"], total["distinct"]) == (4, 3)
    assert set(makes["plate"]["alt"]) == {"cnc", "sheet"}
    assert not [r for r in rows if r["_"] == "alt"]  # many parts: alternatives fold into the make row
    assert code == 0
    _, one = run(project, "make", "plate", "--no-files")
    assert {r["process"] for r in one if r["_"] == "alt"} == {"cnc", "sheet"}
    assert not [r for r in one if r["_"] == "file"]  # --no-files lists none


def test_print_verb(project):
    code, rows = run(project, "print", "--no-slice")
    prints = {r["path"]: r for r in rows if r["_"] == "print"}
    assert set(prints) == {"b1", "lump"} and prints["b1"]["qty"] == 2  # b2 is b1's twin: one file
    assert prints["b1"]["also"] == ["b2"] and "also" not in prints["lump"]
    assert all(r["fits"] for r in prints.values())
    total = [r for r in rows if r["_"] == "total"][0]
    assert total["kind"] == "estimate" and total["parts"] == 3  # --no-slice
    assert total["g"] == pytest.approx(2 * prints["b1"]["g"] + prints["lump"]["g"], abs=0.2)
    assert (project / "out" / "print" / "demo-b1.3mf").exists()
    code2, rows2 = run(project, "print", "nowhere")
    assert code2 == 2


def test_hobby_rates_make_it_yourself(project):
    data = json.loads((project / "anyshape.json").read_text())
    data["settings"] = {"fab": {"rate_set": "hobby"}}
    (project / "anyshape.json").write_text(json.dumps(data))
    code, rows = run(project, "make", "--no-files")
    total = [r for r in rows if r["_"] == "total"][0]
    assert total["by"] == "own machine" and total["rates"] == "hobby"  # said once, not per part
    assert not [r for r in rows if r["_"] == "make" and "by" in r]
    assert not [r for r in rows if r["_"] == "service"]
    code, rows = run(project, "make", "--no-files", "--links")
    assert [r for r in rows if r["_"] == "service"]


def test_one_bad_part_leaves_the_rest(tmp_path):
    from anyshape.fab.plan import make_plan
    from anyshape.fab.printing import prepare
    d = Design.of({"good": (bd.Box(10, 10, 10), {"material": "PLA", "process": "fdm"}),
                   "bad": (bd.Compound([]), {"material": "PLA", "process": "fdm"})})
    plan = {p["path"]: p for p in make_plan(d)}
    assert plan["good"]["process"] == "fdm" and plan["bad"]["process"] is None
    rows = {r["path"]: r for r in prepare(d, slice=False, out=tmp_path)}
    assert rows["good"]["fits"] and "error" in rows["bad"]


@pytest.mark.parametrize("material,cls,procs", [
    ("ti_grade5", "titanium", {"cnc", "laser"}), ("copper", "copper", {"cnc", "laser", "sheet"}),
    ("FR4", "composite", {"cnc"}), ("lumber", "wood", {"laser", "cnc"}), ("PETG", "plastic", {"fdm", "sla", "sls", "cnc"}),
    ("TPU95A", "plastic", {"fdm", "sls"}),
])
def test_material_classes_choose_processes(material, cls, procs):
    from anyshape.fab.common import material_class
    from anyshape.fab.plan import make_plan
    assert material_class(material) == cls
    p, = make_plan(Design.of({"p": (bd.Box(60, 40, 3), {"material": material})}))
    assert {p["process"]} | {a["process"] for a in p["alternatives"]} == procs
    assert p["cost_usd"] > 0



def test_make_rates_flag(project):
    _, hobby = run(project, "make", "--no-files", "--hobby")
    _, service = run(project, "make", "--no-files", "--service")
    th = [r for r in hobby if r["_"] == "total"][0]["usd"]
    ts = [r for r in service if r["_"] == "total"][0]["usd"]
    assert [r for r in hobby if r["_"] == "total"][0]["rates"] == "hobby"
    assert th < ts


def test_parts_modeled_in_place_are_grouped_when_congruent():
    """Four corner clips modeled where they sit (each its own shape) are one part, qty 4; a mirror
    image is a different part."""
    from anyshape.fab.common import groups, made_nodes
    clip = bd.Box(40, 10, 30) + bd.Pos(-15, 15, -10) * bd.Box(10, 20, 10) - bd.Pos(10, 0, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(3, 10)
    parts = {f"c{i}": (bd.Pos(200 * (i % 2), 200 * (i // 2), 0) * bd.Rot(0, 0, 90 * i) * clip,
                        {"material": "PETG", "process": "fdm"}) for i in range(4)}
    parts["m"] = (bd.mirror(clip, bd.Plane.YZ), {"material": "PETG", "process": "fdm"})
    parts["other"] = (bd.Pos(0, 0, 100) * clip, {"material": "PLA", "process": "fdm"})
    d = Design.of(parts)
    gs = {tuple(g["paths"]): g["qty"] for g in groups(d, made_nodes(d))}
    assert gs == {("c0", "c1", "c2", "c3"): 4, ("m",): 1, ("other",): 1}


def test_a_part_that_fits_as_modeled_is_not_turned():
    import numpy as np
    from anyshape.fab.geo import fit_xy
    sq = np.array([[0, 0, 0], [148, 0, 0], [148, 148, 0], [0, 148, 0], [74, 150, 0]], float)
    assert fit_xy(sq, (250, 210)) == 0.0
    assert fit_xy(sq[:, [1, 0, 2]] * [1.6, 1, 1], (250, 210)) == 0.0  # 237 x 148 fits as is
    assert fit_xy(sq * [1, 1.6, 1], (250, 210)) == 90.0  # 148 x 240: a quarter turn


def test_every_service_link_was_opened():
    from anyshape.fab.plan import services
    s = services()
    rows = [e for k, v in s.items() if isinstance(v, list) for e in v]
    assert rows and all(e["url"].startswith("https://") and e["checked"] and e["status"] in (200, 403) for e in rows)


def test_units_share_setups_and_small_orders_meet_the_minimum(project):
    _, one = run(project, "make", "--no-files", "--service")
    _, ten = run(project, "make", "--no-files", "--service", "--units", "10")
    m1 = {r["path"]: r for r in one if r["_"] == "make"}
    m10 = {r["path"]: r for r in ten if r["_"] == "make"}
    assert m10["b1"]["qty"] == 20 and m10["plate"]["qty"] == 10
    assert m10["plate"]["usd"] < m1["plate"]["usd"]  # the laser order's handling spread over ten
    order = [r for r in one if r["_"] == "order"]
    assert order and order[0]["process"] == "laser" and order[0]["min_usd"] == 29
    assert order[0]["add_usd"] == pytest.approx(29 - m1["plate"]["usd"], abs=0.01)
    t1 = [r for r in one if r["_"] == "total"][0]["usd"]
    assert t1 == pytest.approx(sum(r["usd"] * r.get("qty", 1) for r in m1.values()) + order[0]["add_usd"], abs=0.02)
    assert run(project, "make", "--units", "0")[0] == 2


def test_per_unit_cost_falls_with_units(project):
    _, rows = run(project, "make", "--no-files", "--service")
    pu, = [r for r in rows if r["_"] == "per_unit"]
    total = [r for r in rows if r["_"] == "total"][0]["usd"]
    assert pu["units"] == [1, 10, 100] and pu["usd"][0] == pytest.approx(total, abs=0.05)
    assert pu["usd"][0] > pu["usd"][1] > pu["usd"][2] > 0


def test_bad_printer_settings_and_unknowns_are_said_plainly(project):
    data = json.loads((project / "anyshape.json").read_text())
    data["settings"] = {"printer": {"volume": [220, 220]}}
    (project / "anyshape.json").write_text(json.dumps(data))
    import contextlib, io
    from anyshape.cli import main
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = main(["-C", str(project), "--no-daemon", "print", "--no-slice"])
    assert code == 2 and "settings.printer.volume must be three sizes" in err.getvalue()
    from anyshape.fab.plan import make_plan
    p, = make_plan(Design.of({"p": (bd.Box(20, 20, 5), {"material": "unobtainium", "process": "injection"})}))
    assert p["why"].startswith("no cost model for injection") and "unobtainium is unknown" in p["why"]


@pytest.mark.skipif(not __import__("pathlib").Path("/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer").exists(),
                    reason="no PrusaSlicer on this machine")
def test_sliced_grams_are_kept_by_shape_key(project):
    from anyshape.core import build
    from anyshape.fab.printing import prepare, sliced
    from anyshape.project import Project
    d = build(Project.load(project))
    assert sliced(d, "b1") is None
    rows = {r["path"]: r for r in prepare(d, "b1", slice=True)}
    got = sliced(d, "b2")  # b2 is b1's twin: the same shape key
    assert got and got["kind"] == "computed" and got["grams"] == rows["b1"]["grams"]
    data = json.loads((project / "anyshape.json").read_text())
    data["settings"] = {"printer": {"infill": 40}}
    (project / "anyshape.json").write_text(json.dumps(data))
    from anyshape.fab.cost import estimate
    e = estimate(d, "b2", rates="hobby")
    assert e["grams"] == rows["b1"]["grams"] and e["print_kind"] == "computed" and e["basis"].startswith("PrusaSlicer")
    assert sliced(build(Project.load(project)), "b1") is None  # other settings: not this slice


def test_congruence_under_random_turns_and_not_mirrors():
    """Property: any turn and shift of a chiral part is the same part; its mirror never is."""
    import numpy as np
    from anyshape.fab.common import congruent
    from anyshape.fab.geo import analyse
    base = bd.Box(30, 20, 8) + bd.Pos(-10, 12, 6) * bd.Box(6, 6, 6) - bd.Pos(8, -4, 0) * bd.Cylinder(2.5, 8)
    a = analyse(base)
    rng = np.random.default_rng(7)
    for _ in range(6):
        rx, ry, rz = rng.uniform(-180, 180, 3)
        moved = bd.Pos(*rng.uniform(-200, 200, 3)) * bd.Rot(rx, ry, rz) * base
        assert congruent(base, a, moved, analyse(moved))
        mirrored = bd.mirror(moved, bd.Plane.XZ)
        assert not congruent(base, a, mirrored, analyse(mirrored))
    longer = bd.Box(30.5, 20, 8) + bd.Pos(-10, 12, 6) * bd.Box(6, 6, 6) - bd.Pos(8, -4, 0) * bd.Cylinder(2.5, 8)
    assert not congruent(base, a, longer, analyse(longer))


def test_a_circuit_board_is_priced_as_a_board_order():
    from anyshape.fab.cost import estimate
    from anyshape.fab.plan import make_plan
    board = bd.Box(80, 60, 1.6)
    d = Design.of({"board": (board, {"material": "FR4", "process": "pcb"})})
    p, = make_plan(d)
    assert p["process"] == "pcb" and p["why"] == "the design names pcb"
    assert p["cost_usd"] == pytest.approx(2.0 + 10.0)  # five small boards at the flat price, plus shipping
    assert [f["format"] for f in p["files"]] == ["gerber", "drl"]
    assert p["services"][0]["name"] == "JLCPCB"
    big = estimate(Design.of({"b": (bd.Box(200, 150, 1.6), {"material": "FR4", "process": "pcb"})}), "b")
    assert big["cost_usd"] > 12 and big["boards_ordered"] == 5


def test_a_bad_rate_set_is_named(project):
    data = json.loads((project / "anyshape.json").read_text())
    data["settings"] = {"fab": {"rate_set": "cheap"}}
    (project / "anyshape.json").write_text(json.dumps(data))
    assert run(project, "make", "--no-files")[0] == 2
    assert run(project, "make", "--no-files", "--hobby")[0] == 0  # a flag overrides the setting


@pytest.mark.parametrize("proc,material", [("fdm", "PETG"), ("sla", "resin"), ("sls", "PA12"), ("cnc", "aluminium"),
                                           ("laser", "aluminium"), ("sheet", "aluminium"), ("pcb", "FR4")])
def test_cost_each_never_rises_with_units(proc, material):
    from anyshape.fab.cost import estimate
    shape = bd.Box(60, 40, 3) - bd.Pos(10, 0, 0) * bd.Cylinder(4, 3)
    d = Design.of({"p": (shape, {"material": material, "process": proc})})
    each = [estimate(d, "p", units=n)["cost_usd"] for n in (1, 2, 5, 10, 100, 1000)]
    assert all(b <= a + 1e-9 for a, b in zip(each, each[1:])) and each[-1] > 0
