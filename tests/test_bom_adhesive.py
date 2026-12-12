"""Adhesive: bond= on add(), contact area from the model, bill lines in grams, cure notes, checks."""
import math

import pytest

from anyshape.bom.adhesive import bond_of, rows, unsuited
from anyshape.model import Node


def test_adhesive_rows_and_cure_notes():
    bill, notes = rows([
        {"a": "lid", "b": "box", "bond": "epoxy", "area_mm2": 1000},
        {"a": "tab", "b": "box", "bond": "epoxy", "area_mm2": 500},
        {"a": "pin", "b": "lid", "bond": "ca", "area_mm2": 100},
    ])
    epoxy = next(r for r in bill if r["item"] == "adhesive: epoxy")
    assert epoxy["qty_g"] == pytest.approx(1500 * 0.2 * 1.15 / 1000 * 2, rel=1e-3)
    assert epoxy["source"] and epoxy["kind"] == "estimate"
    # bought in whole packs: 0.69 g of epoxy is one 28.75 g syringe, not 17 cents of it
    assert (epoxy["packs"], epoxy["price_usd"]) == (1, round(28.75 * 0.25, 2))
    (big,), _ = rows([{"a": "x", "b": "y", "bond": "ca", "area_mm2": 200000}])  # 21.2 g: two 20 g bottles
    assert big["packs"] == 2 and big["price_usd"] == round(2 * 20 * 0.25, 2)
    assert len(bill) == 2 and len(notes) == 3 and "24 h" in notes[0]
    with pytest.raises(ValueError):
        rows([{"a": "x", "b": "y", "bond": "glue", "area_mm2": 10}])
    with pytest.raises(ValueError):
        rows([{"a": "x", "b": "y", "bond": "ca", "area_mm2": 0}])


def test_an_adhesive_that_will_not_hold_the_material_is_named():
    assert "low surface energy" in unsuited("epoxy", "HDPE") and "primer" in unsuited("ca", "PP")
    assert unsuited("epoxy", "PETG") is None and unsuited("ca", None) is None and unsuited("epoxy", "aluminium") is None
    assert "solvent cement" in unsuited("solvent", "PLA") and unsuited("solvent", "ABS") is None
    assert unsuited("solvent", "cast acrylic") is None and unsuited("epoxy", "pipe") is None  # words, not letters


def test_bond_names_its_partner_or_takes_any():
    box, lid, tab = (Node(n, n, "made") for n in ("box", "lid", "tab"))
    assert bond_of(Node("p", "p", "made", meta={"bond": "ca"}), box) == "ca"
    pick = Node("p", "p", "made", meta={"bond": {"kind": "solvent", "with": "lid"}})
    assert bond_of(pick, lid) == "solvent" and bond_of(pick, box) is None
    listed = Node("p", "p", "made", meta={"bond": ["box", "tab"]})
    assert bond_of(listed, tab) == "epoxy" and bond_of(listed, lid) is None
    assert bond_of(box, lid) is None


# --- with the kernel -------------------------------------------------------------------------

def _design(parts):
    bd = pytest.importorskip("build123d")
    from anyshape.model import Design
    return bd, Design.of(parts)


def test_contact_area_is_the_faces_on_or_in_the_partner():
    bd = pytest.importorskip("build123d")
    from anyshape.bom.adhesive import joints
    from anyshape.model import Design
    base = bd.Box(40, 40, 10)
    lid = bd.Pos(10, 0, 10) * bd.Box(20, 20, 10)     # sits on base: 20 x 20 = 400 mm2 shared
    side = bd.Pos(30, 0, 0) * bd.Box(20, 10, 10)     # butts base's +X face: 10 x 10 = 100 mm2
    far = bd.Pos(0, 0, 40) * bd.Box(5, 5, 5)         # touches nothing
    d = Design.of({"base": base, "lid": (lid, {"meta": {"bond": "epoxy"}}),
                   "side": (side, {"meta": {"bond": {"kind": "ca", "with": "base"}}}),
                   "far": far})
    js = {(j["a"], j["b"]): j for j in joints(d)}  # `a` is the part that declares the bond
    assert js[("lid", "base")]["area_mm2"] == pytest.approx(400, rel=1e-6) and js[("lid", "base")]["bond"] == "epoxy"
    assert js[("side", "base")]["area_mm2"] == pytest.approx(100, rel=1e-6) and js[("side", "base")]["bond"] == "ca"
    assert not any("far" in k for k in js) and len(js) == 2
    # a pin glued in a hole of its own diameter: the cylinder they share, 2 pi r h, plus 4 pi gap^2
    # the extrapolation leaves of the end faces' rings (0.8 mm2 here)
    hole = bd.Box(30, 30, 20) - bd.Cylinder(5, 20)
    d = Design.of({"block": hole, "pin": (bd.Cylinder(5, 20), {"meta": {"bond": "epoxy"}})})
    (j,) = joints(d)
    assert j["area_mm2"] == pytest.approx(2 * math.pi * 5 * 20, rel=2e-3)
    # modeled with 0.2 mm interference: the lid's faces inside the base, 400 + 4 * 20 * 0.2
    d = Design.of({"base": base, "lid": (bd.Pos(0, 0, 9.8) * bd.Box(20, 20, 10), {"meta": {"bond": "ca"}})})
    (j,) = joints(d)
    assert j["area_mm2"] == pytest.approx(416, rel=1e-3)


def test_a_glued_pin_counts_its_socket_across_the_glue_gap():
    # the paper towel holder's post: a 12 mm pin in a 12.4 mm socket (0.2 mm gap), on a shoulder
    bd = pytest.importorskip("build123d")
    from anyshape.bom.adhesive import joints
    from anyshape.model import Design
    on = (bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)
    lower = bd.Cone(19, 16, 100, align=on) + bd.Pos(0, 0, 100) * bd.Cylinder(6, 12, align=on)
    sock = bd.Cylinder(6.2, 13, align=on) + bd.Pos(0, 0, 13) * bd.Cone(6.2, 0.5, 7.44, align=on)
    upper = bd.Pos(0, 0, 100) * (bd.Cone(16, 9.5, 150, align=on) - sock)
    d = Design.of({"lower": (lower, {"meta": {"bond": "epoxy"}}), "upper": upper})
    (j,) = joints(d)
    want = math.pi * (16 ** 2 - 6.2 ** 2) + 2 * math.pi * 6 * 12  # shoulder ring and pin side
    assert j["area_mm2"] == pytest.approx(want, rel=0.02), j
    (j,) = joints(Design.of({"lower": (lower, {"meta": {"bond": "ca"}}), "upper": upper}))
    assert j["area_mm2"] == pytest.approx(math.pi * (16 ** 2 - 6.2 ** 2), rel=0.02)  # thin CA fills no 0.2 mm gap
    # two plates 0.2 mm apart: epoxy fills it, CA does not
    plates = {"a": bd.Box(30, 30, 3), "b": (bd.Pos(0, 0, 3.2) * bd.Box(20, 20, 3), {"meta": {"bond": "epoxy"}})}
    (j,) = joints(Design.of(plates))  # low by the edge length times the gap, 80 x 0.2 (see `area`)
    assert j["area_mm2"] == pytest.approx(400 - 80 * 0.2, rel=1e-3)
    plates["b"][1]["meta"]["bond"] = "ca"
    assert [j["area_mm2"] for j in joints(Design.of(plates))] == [0.0]


def test_a_bond_that_touches_nothing_is_an_error_and_an_unknown_kind_too():
    bd = pytest.importorskip("build123d")
    from anyshape.bom.checks import bonds
    from anyshape.model import Design
    base = bd.Box(40, 40, 10)
    d = Design.of({"base": base, "lid": (bd.Pos(0, 0, 30) * bd.Box(10, 10, 10), {"meta": {"bond": "epoxy"}}),
                   "tab": (bd.Pos(25, 0, 0) * bd.Box(10, 10, 10), {"meta": {"bond": "glue"}})})
    fs = {f.code: f for f in bonds(d)}
    assert fs["bond.none"].path == "lid" and "touches nothing" in fs["bond.none"].msg
    assert fs["bond.kind"].path == "tab" and fs["bond.kind"].severity == "error" and "glue" in fs["bond.kind"].msg
    # a named partner it does not touch
    d = Design.of({"base": base, "far": bd.Pos(100, 0, 0) * bd.Box(5, 5, 5),
                   "lid": (bd.Pos(0, 0, 10) * bd.Box(10, 10, 10), {"meta": {"bond": {"kind": "ca", "with": "far"}}})})
    fs = bonds(d)
    assert [f.code for f in fs] == ["bond.none"] and "lid" in fs[0].msg and "none of far" in fs[0].msg
    # on an assembly it glues nothing, and says so
    from anyshape.model import Node
    sub = Node("sub", "sub", "assembly", meta={"bond": "epoxy"})
    d.root.children.append(sub)
    assert "bond.assembly" in [f.code for f in bonds(d)]
    # glued, but to polypropylene: a warning that names the material
    d = Design.of({"tub": (base, {"material": "PP"}),
                   "lid": (bd.Pos(0, 0, 10) * bd.Box(10, 10, 10), {"material": "PETG", "meta": {"bond": "ca"}})})
    fs = {f.code: f for f in bonds(d)}
    assert fs["bond.material"].severity == "warn" and "PP" in fs["bond.material"].msg
    assert fs["bond.material"].kind == "estimate" and "bond.ok" in fs


def test_the_bill_carries_adhesive_in_grams_with_cure_notes():
    bd = pytest.importorskip("build123d")
    from anyshape import bom
    from anyshape.bom.adhesive import notes
    from anyshape.model import Design
    base = bd.Box(40, 40, 10)
    d = Design.of({"base": base, "lid": (bd.Pos(10, 0, 10) * bd.Box(20, 20, 10), {"meta": {"bond": "epoxy"}}),
                   "tab": (bd.Pos(-15, 0, 10) * bd.Box(10, 10, 10), {"meta": {"bond": "epoxy"}})})
    r = bom.rollup(d)
    (glue,) = [l for l in r["lines"] if l["key"] == "adhesive_epoxy"]
    want = 500 * 0.2 * 1.15 / 1000 * 2  # 400 + 100 mm2 of contact
    assert glue["qty"] == pytest.approx(want, rel=1e-3) and glue["unit"] == "g"
    assert glue["ext_usd"] == pytest.approx(round(28.75 * 0.25, 2)) and glue["price_kind"] == "estimate"
    assert glue["packs"] == 1 and glue["pack"] == 28.75 and "1 pack" in glue["basis"]
    assert glue["paths"] == ["base", "lid", "tab"] and len(glue["notes"]) == 2 and "computed" in glue["basis"]
    assert r["totals"]["bought_usd"] >= glue["ext_usd"]
    ns = notes(d)
    assert {(n["a"], n["b"]) for n in ns} == {("lid", "base"), ("tab", "base")} and "24 h" in ns[0]["note"]
    from anyshape.bom.adhesive import attach  # the make plan: each note once, on the declaring part
    plan = attach(d, [{"path": "base", "paths": ["base"]}, {"path": "lid", "paths": ["lid", "tab"]}])
    assert "cure" not in plan[0] and len(plan[1]["cure"]) == 2 and "clamp 5 min" in plan[1]["cure"][0]
    plain = Design.of({"base": base, "lid": bd.Pos(10, 0, 10) * bd.Box(20, 20, 10)})
    assert not [l for l in bom.rollup(plain)["lines"] if l["key"].startswith("adhesive")]


SRC = """
from anyshape import assembly, part

@part(material="pla")
def plate():
    from build123d import Box
    return Box(40, 40, 4)

@part(material="pla")
def block():
    from build123d import Box, Pos
    return Pos(0, 0, 7) * Box(20, 20, 10)

@assembly
def main():
    from anyshape import Assembly
    a = Assembly()
    a.add("plate", plate())
    a.add("block", block(), bond="ca")
    return a
"""


def test_bond_on_add_lands_in_meta_and_reaches_the_bill(make_project, run):
    pytest.importorskip("build123d")
    from conftest import rows as parse
    proj = make_project({"design.py": SRC}, root="design:main")
    code, out, _ = run(proj, "build")
    assert not [line for line in out if "build.meta" in line], out
    code, out, _ = run(proj, "bom")
    glue = [r for r in parse(out) if r.get("key") == "adhesive_ca"]
    assert glue and glue[0]["per"] == "g" and float(glue[0]["qty"]) == pytest.approx(400 * 0.05 * 1.06 / 1000 * 2, rel=1e-2), out
    code, out, _ = run(proj, "check", "--only", "clash,sourcing")
    found = {r["code"]: r for r in parse(out) if "code" in r}
    assert "clash.ok" in found and "bond.ok" in found and "400 mm2" in found["bond.ok"]["msg"], out
    code, out, _ = run(proj, "make", "--no-files")  # make_plan attaches the cure notes; make shows them
    cure = [r for r in parse(out) if r["_"] == "cure"]
    assert cure and all("clamp" in r["note"] for r in cure), out


def test_clash_takes_a_bonded_glue_line_as_intended():
    bd = pytest.importorskip("build123d")
    from anyshape import check
    from anyshape.model import Design

    def codes(lid_z, meta):
        d = Design.of({"base": bd.Box(40, 40, 10), "lid": (bd.Pos(0, 0, lid_z) * bd.Box(20, 20, 10), {"meta": meta})})
        return {f.code: f for f in check.run(d, only="clash")}
    assert "clash.overlap" in codes(9.8, {})  # 0.2 mm overlap, not bonded: a clash
    assert set(codes(9.8, {"bond": "epoxy"})) == {"clash.ok"}  # bonded: the glue line
    assert set(codes(9.8, {"bond": {"kind": "ca", "with": "base"}})) == {"clash.ok"}
    assert "clash.overlap" in codes(9.8, {"bond": {"kind": "ca", "with": "other"}})  # bonded to something else
    deep = codes(8.0, {"bond": "epoxy"})["clash.bond"]  # 2 mm into the base is no glue line
    assert deep.severity == "warn" and deep.path == "lid"  # mean thickness 2V/A, as for a fit: 2 * 800 / 960
    assert deep.value == pytest.approx(2 * 800 / 960, abs=1e-3) and "1.67 mm" in deep.msg
