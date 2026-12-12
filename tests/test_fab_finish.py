import json

import pytest

from anyshape.fab import finish


def test_finish_rows():
    r = finish.rows([("a", {"finish": "anodized"}, 20000, 2), ("b", {"finish": "anodise"}, 10000, 1),
                     ("c", {}, 5000, 1)])
    assert [x["path"] for x in r] == ["finish:anodise", "a", "b"]
    assert r[0]["usd"] == 100.0 and r[1]["usd"] == round(0.40 * 2 * 2, 2) and r[1]["unit_usd"] == 0.8
    assert all(x["kind"] == "estimate" and x["source"] for x in r)
    assert finish.kind_of({"finish": "powder coat"}) == "powder_coat"
    unknown = finish.rows([("d", {"finish": "bead blast"}, None, 1)])[1]
    assert unknown["usd"] is None and "unknown" in unknown["note"]  # never priced as zero
    assert "plastic" in finish.rows([("e", {"finish": "anodise", "material": "PLA"}, 100, 1)])[1]["note"]
    both = finish.rows([("f", {"finish": "anodise", "material": "PLA"}, None, 1)])[1]["note"]
    assert "plastic" in both and "unknown" in both  # one note does not hide the other



def test_a_finish_with_no_rate_is_an_unpriced_row_not_nothing():
    """finish='anodized black' or 'paint' has no rate here: before the fix the part had no row, so the
    bill and the budget counted its finishing as free. Now it is a row priced as unknown, saying so."""
    r = finish.rows([("a", {"finish": "anodized black"}, 20000, 2), ("b", {"finish": "as machined"}, 100, 1),
                     ("c", {"finish": "Paint"}, None, 1)])
    assert [(x["path"], x["finish"], x["usd"]) for x in r] == [("a", "anodized black", None), ("c", "Paint", None)]
    assert all("area_dm2" in x and "not priced" in x["note"] and x["source"] for x in r)  # never a lot charge
    assert finish.asked({"finish": "anodise"}) is None and finish.asked({}) is None


DESIGN = '''
from anyshape import Assembly, assembly, part

@part(material="aluminium", finish="anodise")
def plate():
    from build123d import Box
    return Box(80, 40, 3)

@part(material="aluminium", process="cnc")
def clip():
    from build123d import Box
    return Box(10, 10, 10)

@part(material="PETG", process="fdm")
def knob():
    from build123d import Cylinder
    return Cylinder(6, 8)

@assembly
def main():
    a = Assembly()
    a.add("plate", plate())
    a.add("c1", clip(), at=(0, 50, 0), finish="bead blast")
    a.add("c2", clip(), at=(0, 80, 0))
    a.add("knob", knob(), at=(100, 0, 0), finish="anodised")
    return a
'''


def test_p_finish_plan_prices_finishing(tmp_path, monkeypatch):
    pytest.importorskip("build123d")
    from anyshape.core import build
    from anyshape.fab import plan as fp
    from anyshape.project import Project
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "fin", "root": "design:main", "budget_usd": 400}))
    (tmp_path / "design.py").write_text(DESIGN)
    d = build(Project.load(tmp_path))
    p = fp.make_plan(d, write=False)
    clips = next(e for e in p if "c2" in e["paths"])
    assert sorted(clips["paths"]) == ["c1", "c2"]  # one entry; only c1 is blasted
    rows = {(r["path"], r["finish"]): r for r in fp.finishes(d, p)}
    assert set(rows) == {("finish:anodise", "anodise"), ("plate", "anodise"), ("knob", "anodise"),
                         ("finish:bead_blast", "bead_blast"), (clips["path"], "bead_blast")}
    plate = rows[("plate", "anodise")]  # @part(finish=...): 2 (80x40 + 80x3 + 40x3) = 7120 mm2, exact
    assert plate["area_dm2"] == pytest.approx(0.712) and plate["usd"] == round(0.40 * 0.712, 2)
    assert rows[(clips["path"], "bead_blast")]["qty"] == 1  # add(..., finish=) on c1, not on c2
    assert rows[("finish:anodise", "anodise")]["usd"] == 100.0  # one lot for plate and knob
    assert "PETG is plastic" in rows[("knob", "anodise")]["note"] and "note" not in plate
    from anyshape.bom import rollup
    from anyshape.bom.checks import budget
    bill = rollup(d)  # the bill, and so the report's Made table and the budget check, carry the same rows
    fin = [l for l in bill["lines"] if l.get("process") in ("anodise", "bead_blast")]
    assert round(sum(l["ext_usd"] for l in fin), 2) == round(sum(r["usd"] for r in rows.values()), 2)
    assert next(f for f in budget(d) if f.code.startswith("budget.")).value == bill["totals"]["total_usd"]
    assert fp.finishes(d, [{"path": "x", "paths": ["no/such/part"]}]) == []
    ten = {(r["path"], r["finish"]): r for r in fp.finishes(d, fp.make_plan(d, write=False, units=10))}
    assert ten[("plate", "anodise")]["qty"] == 10 and ten[("plate", "anodise")]["usd"] == round(0.40 * 0.712 * 10, 2)
    assert ten[("finish:anodise", "anodise")]["usd"] == 100.0  # ten copies, one lot
    with_fin = {c["units"]: c["usd_each"] for c in fp.curve(d, p)}
    monkeypatch.setattr(fp, "finishes", lambda design, plan: [])
    bare = {c["units"]: c["usd_each"] for c in fp.curve(d, p)}
    area = sum(r["usd"] for r in rows.values() if "area_dm2" in r)
    for n in (1, 10, 100):  # the lots (100 + 30) shared over the run, the area paid by every copy
        assert with_fin[n] - bare[n] == pytest.approx(area + 130.0 / n, abs=0.02)


def test_lot_charges_are_not_below_the_one_published_figure():
    # numbers2: the only read figure is 100 to 500+ USD per batch for anodise, plate or powder coat
    # (docs/research/prices.md, RapidDirect, a third party's estimate); a 60 USD lot understated the bill
    for f in ("anodise", "powder_coat"):
        s = finish.FINISHES[f]
        assert 100.0 <= s["lot"] <= 500.0 and s["kind"] == "estimate" and "RapidDirect" in s["source"], f
    # by hand: a 100 x 50 x 3 plate is 2 * (5000 + 300 + 150) = 10900 mm2 = 1.09 dm2; x 0.40 = 0.44 USD
    lot, plate = finish.rows([("plate", {"finish": "anodise", "material": "aluminium 6061"}, 10900, 1)])
    assert (lot["usd"], plate["area_dm2"], plate["usd"]) == (100.0, 1.09, 0.44) and "note" not in plate


def test_p_integrate_make_shows_finishing_and_counts_it(make_project, run):
    pytest.importorskip("build123d")
    from conftest import rows as parse
    proj = make_project({"design.py": DESIGN}, root="design:main")
    code, out, _ = run(proj, "make", "--no-files")
    got = parse(out)
    fin = [r for r in got if r["_"] == "finish"]
    assert {r["path"] for r in fin} >= {"finish:anodise", "plate", "finish:bead_blast"}, out
    total = next(r for r in got if r["_"] == "total")
    made = (sum(float(r["usd"]) * int(r.get("qty", 1)) for r in got if r["_"] == "make" and "usd" in r)
            + sum(float(r["add_usd"]) for r in got if r["_"] == "order"))  # an order minimum's top-up
    assert float(total["usd"]) == pytest.approx(made + sum(float(r["usd"]) for r in fin if r.get("usd")), abs=0.05), out
