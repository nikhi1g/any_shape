"""Bill of materials: grouping, pricing by authority, packs, budget, sourcing, the commands.

Designs are built from `Node`s directly, so no geometry kernel loads and nothing waits on core.
"""
from __future__ import annotations

import csv
import json
import math
from datetime import date, timedelta

import pytest

from anyshape import bom
from anyshape.bom import checks, offers, search
from anyshape.context import Ctx, Host
from anyshape.model import Design, Node, Offer
from anyshape.project import Project

TODAY = date.today().isoformat()


def leaf(name, kind="bought", **kw):
    return Node(name, name, kind, **kw)


def make_design(tmp_path, children, **data):
    root = Node("", "root", "assembly", children=children)
    project = Project(tmp_path, {"name": "t", **data})
    project.save()
    return Design(project, root, rev="r1")


def fixed_cost(cost):
    def estimate(design, node):
        return {"cost_usd": cost, "process": node.process, "kind": "estimate", "basis": "test"}
    return estimate


@pytest.fixture(autouse=True)
def no_library(monkeypatch):
    """Tests own the library file's contents."""
    lib = {"offers": {}, "alternates": {}, "meta": {}}
    monkeypatch.setattr(offers, "library", lambda: lib)
    monkeypatch.setattr(bom, "_estimator", lambda: fixed_cost(2.5))
    return lib


def test_identical_items_group_and_qty_multiplies(tmp_path, no_library):
    no_library["offers"]["608zz"] = [{"supplier": "S", "price": 10.0, "pack": 10, "url": "u", "date": TODAY,
                                      "kind": "datasheet"}]
    wheel = Node("wheel", "wheel", "assembly", qty=2, children=[
        leaf("wheel/b1", key="608zz"), leaf("wheel/b2", key="608zz"),
        leaf("wheel/hub", "made", shape_key="k1", material="PETG", process="fdm")])
    d = make_design(tmp_path, [wheel, leaf("b3", key="608zz"),
                               leaf("hub2", "made", shape_key="k1", material="PETG", process="fdm"),
                               leaf("hub3", "made", shape_key="k1", material="PLA", process="fdm")])
    r = bom.rollup(d)
    by = {(l["kind"], l["key"], l.get("material")): l for l in r["lines"]}
    b = by[("bought", "608zz", None)]
    assert b["qty"] == 5 and b["packs"] == 1 and b["ext_usd"] == 10.0 and b["unit_usd"] == 1.0
    made = [l for l in r["lines"] if l["kind"] == "made"]
    assert sorted(l["qty"] for l in made) == [1, 3]  # PETG hubs merge; the PLA hub stays apart
    assert r["totals"]["made_usd"] == 10.0 and r["totals"]["bought_usd"] == 10.0
    assert r["totals"]["total_usd"] == 20.0 and r["totals"]["complete"]


def test_params_split_bought_lines(tmp_path, no_library):
    no_library["offers"]["screw"] = [
        {"supplier": "A", "price": 5.0, "pack": 100, "params": {"length": 10}},
        {"supplier": "B", "price": 9.0, "pack": 100, "params": {"length": 20}},
        {"supplier": "C", "price": 50.0, "pack": 1}]
    d = make_design(tmp_path, [leaf("s1", key="screw", params={"length": 10}),
                               leaf("s2", key="screw", params={"length": 20}),
                               leaf("s3", key="screw", params={"length": 30})])
    lines = {l["params"]["length"]: l for l in bom.rollup(d)["lines"]}
    assert lines[10]["supplier"] == "A" and lines[20]["supplier"] == "B"
    assert lines[30]["supplier"] == "C"  # only the generic offer matches a variant nobody listed


def test_authority_order_project_then_code_then_library(tmp_path, no_library):
    no_library["offers"]["m"] = [{"supplier": "Lib", "price": 1.0}]
    inline = {"inline": {"price": 3.0, "supplier": "Code", "url": "u", "date": TODAY}}
    d = make_design(tmp_path, [leaf("m", key="m", meta=inline)],
                    offers={"m": [{"supplier": "Mine", "price": 7.0, "date": TODAY}]})
    l = bom.rollup(d)["lines"][0]
    assert (l["supplier"], l["source"], l["offers"], l["suppliers"]) == ("Mine", "project", 3, 3)
    d.project.data["offers"] = {}
    l = bom.rollup(d)["lines"][0]
    assert (l["supplier"], l["source"], l["price_kind"]) == ("Code", "code", "datasheet")
    d.root.children[0].meta = {}
    d.rev = "r2"  # a design changes only with its rev
    l = bom.rollup(d)["lines"][0]
    assert (l["supplier"], l["source"], l["price_kind"]) == ("Lib", "library", "estimate")


def test_inline_offer_from_catalog_standin(tmp_path):
    d = make_design(tmp_path, [leaf("w", key="w", meta={"offer": {"price": 2.0, "supplier": "S"}, "inline": {"size": [1, 1, 1]}})])
    l = bom.rollup(d)["lines"][0]
    assert (l["source"], l["ext_usd"], l["price_kind"]) == ("code", 2.0, "estimate")


def test_best_offer_counts_packs_and_breaks(tmp_path, no_library):
    no_library["offers"]["nut"] = [
        {"supplier": "Big", "price": 6.0, "pack": 100},  # 120 needed: 2 packs = 12.00
        {"supplier": "Small", "price": 0.09, "pack": 1, "breaks": [[100, 0.05]]}]  # 120 x 0.05 = 6.00
    d = make_design(tmp_path, [leaf("n", key="nut", qty=120)])
    l = bom.rollup(d)["lines"][0]
    assert l["supplier"] == "Small" and l["ext_usd"] == 6.0
    assert offers.cost({"price": 6.0, "pack": 100}, 120) == {
        "pack": 100, "packs": 2, "pack_usd": 6.0, "ext_usd": 12.0, "unit_usd": 0.06}


def test_unknown_is_listed_never_guessed(tmp_path):
    d = make_design(tmp_path, [leaf("x", key="mystery")], budget_usd=10)
    r = bom.rollup(d)
    l = r["lines"][0]
    assert l["status"] == "unknown" and l["ext_usd"] is None and "source find mystery" in l["basis"]
    assert r["totals"]["unknown"] == 1 and not r["totals"]["complete"]
    codes = {f.code for f in checks.budget(d)}
    assert {"budget.ok", "budget.unknown"} <= codes
    assert [f.code for f in checks.sourcing(d)] == ["sourcing.no_offer"]


def test_failing_estimate_is_unknown_with_reason(tmp_path, monkeypatch):
    def boom(design, node):
        raise RuntimeError("no shape")
    monkeypatch.setattr(bom, "_estimator", lambda: boom)
    d = make_design(tmp_path, [leaf("p", "made", shape_key="k")])
    l = bom.rollup(d)["lines"][0]
    assert l["status"] == "unknown" and "no shape" in l["basis"]


def test_stub_estimate_is_material_only_or_unknown():
    n = Node("p", "p", "made", material="NOPE", props={"mass_g": 100})
    e = bom._stub_estimate(None, n)
    assert e["cost_usd"] is None and e["kind"] == "estimate"


def test_budget_over_shipping_tax(tmp_path, no_library):
    no_library["offers"]["motor"] = [{"supplier": "A", "price": 40.0, "url": "u", "date": TODAY,
                                      "kind": "datasheet"}]
    d = make_design(tmp_path, [leaf("m", key="motor", qty=2)], budget_usd=90,
                    settings={"bom": {"shipping_usd": {"A": 8, "*": 5}, "tax_rate": 0.1}})
    t = bom.rollup(d)["totals"]
    assert (t["bought_usd"], t["shipping_usd"], t["tax_usd"], t["total_usd"]) == (80.0, 8.0, 8.0, 96.0)
    assert t["over"] and t["left_usd"] == -6.0
    f = [f for f in checks.budget(d) if f.code == "budget.over"][0]
    assert f.severity == "error" and f.value == 96.0 and f.limit == 90.0 and f.kind == "datasheet"
    assert f.hint == "dearest: m 80.00; swap one or raise the budget"


def test_no_budget_is_info(tmp_path):
    d = make_design(tmp_path, [])
    assert [f.code for f in checks.budget(d)] == ["budget.none"]


def test_sourcing_findings(tmp_path, no_library):
    old = (date.today() - timedelta(days=45)).isoformat()
    no_library["offers"].update({
        "a": [{"supplier": "S", "price": 1.0, "date": old, "kind": "datasheet"}],
        "b": [{"supplier": "S", "price": 1.0, "url": "u", "date": TODAY, "kind": "datasheet"},
              {"supplier": "T", "price": 2.0, "url": "u", "date": TODAY, "kind": "datasheet"}],
        "c": [{"supplier": "S", "price": 1.0, "url": "u", "kind": "estimate"}]})
    d = make_design(tmp_path, [leaf("a", key="a"), leaf("b", key="b"), leaf("c", key="c")])
    fs = checks.sourcing(d)
    got = {(f.path, f.code) for f in fs}
    assert got == {("a", "sourcing.no_link"), ("a", "sourcing.stale"), ("", "sourcing.single"),
                   ("c", "sourcing.undated"), ("c", "sourcing.estimate"),
                   ("a", "sourcing.general"), ("b", "sourcing.general"), ("c", "sourcing.general")}  # S is no known shop
    single = next(f for f in fs if f.code == "sourcing.single")  # several lines: one finding names them
    assert single.msg == "2 lines from one supplier only: a, c" and single.value == 2


def test_sourcing_hints_quote_keys_and_search_words(tmp_path, no_library):
    item = Node("hw", "hw", "bought", definition="design:hw", doc="Bolts, washers (M8). Origin on the axis.",
                meta={"inline": {"price": 4.0, "supplier": "store"}})
    d = make_design(tmp_path, [item])
    fs = {f.code: f for f in checks.sourcing(d)}
    assert fs["sourcing.no_link"].hint == "`anyshape source add design:hw --url URL ...`"
    assert fs["sourcing.single"].hint == "`anyshape source find 'Bolts, washers (M8)'` for a second"


def test_sourcing_skips_owned_and_points_harness_items_at_the_wired_assembly(tmp_path, no_library, monkeypatch):
    from anyshape.elec import wires
    monkeypatch.setattr(wires, "harness", lambda design: {"bill": [
        {"item": "w", "awg": 22, "color": "red", "length_mm": 500.0, "nets": ["a"]},
        {"item": "w", "awg": 22, "color": "black", "length_mm": 500.0, "nets": ["GND"]}]})
    dish = leaf("bot/dish", key="butter dish")
    bot = Node("bot", "bot", "assembly", children=[dish], meta={"wires": [{"a": "x.a", "b": "y.b"}]})
    d = make_design(tmp_path, [bot], offers={"butter dish": [{"supplier": "owned", "price": 0.0}]})
    got = [(f.path, f.code) for f in checks.sourcing(d)]
    assert got == [("bot", "sourcing.no_offer")]  # the owned dish is skipped; one gauge, one finding


def test_lead_time_against_needed_by(tmp_path, no_library):
    no_library["offers"]["slow"] = [{"supplier": "S", "price": 1.0, "ships_days": 30}]
    soon = (date.today() + timedelta(days=7)).isoformat()
    d = make_design(tmp_path, [leaf("s", key="slow")], settings={"bom": {"needed_by": soon}})
    l = bom.rollup(d)["lines"][0]
    assert l["late"] is True
    assert "sourcing.late" in {f.code for f in checks.sourcing(d)}


def test_an_offer_that_arrives_in_time_wins_over_a_cheaper_late_one(tmp_path, no_library):
    no_library["offers"]["part"] = [{"supplier": "Slow", "price": 1.0, "ships_days": 30},
                                    {"supplier": "Fast", "price": 3.0, "ships_days": 2}]
    soon = (date.today() + timedelta(days=7)).isoformat()
    d = make_design(tmp_path, [leaf("p", key="part")], settings={"bom": {"needed_by": soon}})
    l = bom.rollup(d)["lines"][0]
    assert (l["supplier"], l["late"]) == ("Fast", False)
    d.project.data["settings"] = {}
    d.rev = "no date"
    assert bom.rollup(d)["lines"][0]["supplier"] == "Slow"  # no date asked for: the cheapest


def test_alternate_prices_a_missing_item(tmp_path, no_library):
    no_library["offers"]["608-2rs"] = [{"supplier": "S", "price": 4.0, "pack": 4}]
    d = make_design(tmp_path, [leaf("b", key="608zz")], settings={"bom": {"alternates": {"608zz": ["608-2rs"]}}})
    l = bom.rollup(d)["lines"][0]
    assert (l["alternate"], l["source"], l["ext_usd"]) == ("608-2rs", "alternate", 4.0)
    assert "sourcing.alternate" in {f.code for f in checks.sourcing(d)}


def test_harness_wires_and_fuses_are_lines(tmp_path, no_library, monkeypatch):
    from anyshape.elec import wires
    monkeypatch.setattr(wires, "harness", lambda design: {
        "bill": [{"item": "wire 18 AWG red", "awg": 18, "color": "red", "length_mm": 2310.0, "wires": 3,
                  "nets": ["vbat"]},
                 {"item": "wire 18 AWG black", "awg": 18, "color": "black", "length_mm": 90.0, "wires": 1,
                  "nets": ["GND"]}],
        "fuses": [{"net": "vbat", "rating_a": 10, "ok": False, "branch": "a-b", "branch_fuse_a": 3, "type": "blade"},
                  {"net": "v5", "rating_a": 2, "ok": True, "type": "ptc"}],
        "connectors": [{"between": ["bat", "esc"], "part": "XT60", "key": "xt60", "positions": 2, "count": 1},
                       {"between": ["esc", "fc"], "part": "XT60", "key": "xt60", "positions": 2, "count": 2},
                       {"between": ["fc", "gps"], "part": "JST PH 2.0 mm", "key": "jst_ph_2", "positions": 4,
                        "count": 1},
                       {"between": ["bat", "bus"], "part": "ring terminals, bolted", "key": None, "positions": 2,
                        "count": 1}]})
    no_library["offers"]["xt60"] = [{"supplier": "P", "price": 2.0}]
    no_library["offers"]["wire_18awg"] = [{"supplier": "W", "price": 5.0, "pack": 4, "url": "u", "date": TODAY,
                                           "kind": "datasheet"}]
    plug = Node("plug", "plug", "bought", key="XT60", params={"kind": "xt60"})  # the tree buys one more
    root = Node("", "root", "assembly", children=[plug], meta={"wires": [{"a": "b.out", "b": "m.vin"}]})
    d = Design(Project(tmp_path, {"name": "t"}), root, rev="w")
    r = bom.rollup(d)
    by = {l["key"]: l for l in r["lines"]}
    w = by["wire_18awg"]  # one line per gauge: 3 m of red and 1 m of black
    assert (w["kind"], w["unit"], w["qty"], w["ext_usd"]) == ("wire", "m", 4, 5.0)
    assert w["params"] == {"colors": {"red": 3, "black": 1}} and w["name"] == "wire 18 AWG red, black"
    assert w["query"] == "18 AWG stranded wire"
    assert (by["blade_fuse"]["qty"], by["blade_fuse"]["params"]) == (2, {"rating_a": [3, 10]})
    assert (by["ptc_fuse"]["qty"], by["ptc_fuse"]["status"]) == (1, "unknown")
    x = by["XT60"]  # the tree's plug and the harness leads share one line
    assert (x["qty"], x["ext_usd"], x["paths"], x["nets"]) == (4, 8.0, ["plug"], ["bat-esc", "esc-fc"])
    j = by["jst_ph_4"]  # a JST housing is keyed by its positions; bolted leads buy no plug
    assert j["status"] == "unknown" and j["query"] == "JST PH 2.0 mm 4 pin connector"
    assert len(r["lines"]) == 5 and r["totals"]["bought_usd"] == 13.0
    monkeypatch.setattr(wires, "harness", lambda design: 1 / 0)
    d.rev = "w2"
    l = {l["key"]: l for l in bom.rollup(d)["lines"]}["harness"]
    assert l["status"] == "unknown" and "ZeroDivisionError" in l["basis"]


def test_pack_first_fit_decreasing():
    bars, offcut = bom.pack([600, 600, 500, 400, 300], 1000, 3)
    assert bars == [[600, 300], [600], [500, 400]] and offcut == round(94 + 397 + 94, 1)
    assert bom.pack([1200], 1000, 3) is None


def test_design_defined_lumber_is_cut_from_boards(tmp_path):
    pieces = [Node(f"frame/p{i}", f"p{i}", "bought", definition="design:lumber", shape_key=f"k{i}",
                   params={"length": L}) for i, L in enumerate([900, 900, 1200, 1500, 600])]
    d = make_design(tmp_path, pieces, offers={"design:lumber": [
        {"supplier": "HD", "price": 3.75, "stock_mm": 2438, "url": "u", "date": TODAY, "kind": "datasheet"}]})
    l = bom.rollup(d)["lines"][0]
    assert (l["qty"], l["unit"], l["ext_usd"], l["pieces"]) == (3, "bar", 11.25, 5)
    assert sorted(l["paths"]) == [f"frame/p{i}" for i in range(5)]
    assert l["bars"] == [{"pieces": [1500, 900], "paths": ["frame/p3", "frame/p0"], "left_mm": 22.0},
                         {"pieces": [1200, 900], "paths": ["frame/p2", "frame/p1"], "left_mm": 322.0},
                         {"pieces": [600], "paths": ["frame/p4"], "left_mm": 1825.0}]  # 10 mm trimmed off each
    assert l["query"] == "lumber"  # the definition in words, never `design:lumber`
    out = run("bom", ["--cut"], tmp_path, d)[1]
    assert "bar key=design:lumber n=1 stock=2438 cut=1500,900 parts=frame/p3,frame/p0 left=22" in out
    d.project.data["settings"] = {"bom": {"trim_mm": 0}}
    d.rev = "no trim"
    assert bom.rollup(d)["lines"][0]["bars"][0]["left_mm"] == 32.0
    run("bom", ["--csv"], tmp_path, d)
    rows = list(csv.DictReader(open(tmp_path / "out" / "bom.csv")))
    bar = [x for x in rows if x["kind"] == "bar"][0]
    assert (bar["name"], bar["qty_unit"], bar["paths"]) == ("bar 1 of 3", "2438 mm", "frame/p3 frame/p0")
    assert bar["basis"] == "cut 1500, 900 mm; 32 mm left"


def test_extrusions_are_cut_from_stock_bars(tmp_path, no_library):
    no_library["offers"]["1010"] = [
        {"supplier": "Long", "price": 43.2, "stock_mm": 3048, "url": "u", "date": TODAY, "kind": "datasheet"},
        {"supplier": "Short", "price": 35.59, "stock_mm": 1828.8, "url": "u", "date": TODAY, "kind": "datasheet"}]
    frame = [leaf(f"post{i}", key="1010", params={"length": 900}) for i in range(4)]
    frame += [leaf(f"rail{i}", key="1010", params={"length": 600}) for i in range(4)]
    d = make_design(tmp_path, frame, settings={"bom": {"kerf_mm": 3}})
    l = bom.rollup(d)["lines"][0]
    # FFD with a 3 mm kerf: 3048 mm bars need 3 (129.60), 1828.8 mm bars need 4 (142.36); the long bar wins
    assert (l["qty"], l["unit"], l["pieces"], l["supplier"], l["ext_usd"]) == (3, "bar", 8, "Long", 129.6)
    assert l["cut"] == {"900": 4, "600": 4} and l["source"] == "stock"
    d2 = make_design(tmp_path, [leaf("long", key="1010", params={"length": 4000})])
    assert bom.rollup(d2)["lines"][0]["status"] == "unknown"


def test_bolt_length_rule():
    assert bom.bolt_length("M3", 5) == 10.0  # 5 + 0.5 washer + 2.4 nut + 2 x 0.5 pitch = 8.9, up to 10
    assert bom.bolt_length("M3", 3) == 8.0
    assert bom.bolt_length("M7", 3) is None


def test_holes_imply_fasteners(tmp_path, no_library):
    no_library["offers"]["m3_washer"] = [{"supplier": "Z", "price": 4.55, "pack": 100}]
    ops = [{"id": "a1", "op": "box", "size": [40, 20, 5]},
           {"id": "h1", "op": "hole", "size": "M3", "kind": "clearance", "depth": 5, "pos": [10, 0, 5]},
           {"id": "h2", "op": "hole", "size": "M3", "kind": "insert", "depth": 6, "pos": [-10, 0, 5]},
           {"id": "p1", "op": "pattern", "of": ["h1"], "kind": "linear", "count": 2, "step": [0, 8, 0]}]
    root = Node("", "root", "assembly", children=[
        Node("plate", "plate", "made", definition="shape:plate", shape_key="s", qty=3),
        Node("nut", "nut", "bought", key="m3_nut")])
    p = Project(tmp_path, {"name": "t", "shapes": {"plate": {"ops": ops}}})
    lines = [l for l in bom.rollup(Design(p, root, rev="h"))["lines"] if l.get("implied")]
    got = {(l["key"], (l.get("params") or {}).get("length")): l["qty"] for l in lines}
    assert got == {("m3_insert", None): 3, ("m3_shcs", 10.0): 6, ("m3_washer", None): 6}  # m3_nut is bought
    w = [l for l in lines if l["key"] == "m3_washer"][0]
    assert w["ext_usd"] == 4.55 and w["basis"].startswith("implied by clearance holes")
    p.data["settings"] = {"bom": {"implied_fasteners": False}}
    assert not [l for l in bom.rollup(Design(p, root, rev="h2"))["lines"] if l.get("implied")]


def test_a_screw_of_unknown_length_is_priced_as_the_shortest_offered(tmp_path, no_library):
    no_library["offers"]["m3_shcs"] = [{"supplier": "Z", "price": 9.0, "pack": 100, "params": {"length": 16}},
                                       {"supplier": "Z", "price": 6.0, "pack": 100, "params": {"length": 10}}]
    ops = [{"id": "a1", "op": "box", "size": [40, 20, 5]},
           {"id": "h1", "op": "hole", "size": "M3", "kind": "counterbore", "depth": 5, "pos": [10, 0, 5]}]
    root = Node("", "root", "assembly", children=[Node("plate", "plate", "made", definition="shape:plate",
                                                       shape_key="s")])
    p = Project(tmp_path, {"name": "t", "shapes": {"plate": {"ops": ops}}})
    l = [l for l in bom.rollup(Design(p, root, rev="c"))["lines"] if l.get("implied")][0]
    assert (l["key"], l["ext_usd"], l["params"]) == ("m3_shcs", 6.0, {"length": 10})
    assert "length depends on the mating part, priced as M3 x 10 mm" in l["basis"]


def test_reference_objects_are_not_costed(tmp_path):
    d = make_design(tmp_path, [leaf("cart", "reference", key="cart_96gal")])
    assert bom.rollup(d)["lines"] == []


def test_rollup_is_cached_until_offers_change(tmp_path, no_library):
    d = make_design(tmp_path, [leaf("x", key="x")])
    r1 = bom.rollup(d)
    assert bom.rollup(d) is r1
    offers.add(d.project, "x", Offer("S", 2.0, url="u", kind="datasheet"))
    r2 = bom.rollup(d)
    assert r2 is not r1 and r2["lines"][0]["ext_usd"] == 2.0
    d.project.data.setdefault("settings", {})["fab"] = {"rate": 1}  # any setting may move a price
    assert bom.rollup(d) is not r2


def test_add_replaces_same_supplier_and_pn(tmp_path):
    p = Project(tmp_path, {"name": "t"})
    offers.add(p, "k", {"supplier": "S", "price": 1, "pn": "P1", "date": "2026-12-01"})
    offers.add(p, "k", {"supplier": "s", "price": 2, "pn": "P1"})
    offers.add(p, "k", {"supplier": "S", "price": 3, "pn": "P2"})
    saved = json.loads((tmp_path / "anyshape.json").read_text())["offers"]["k"]
    assert [(o["price"], o["pn"]) for o in saved] == [(2.0, "P1"), (3.0, "P2")]
    assert saved[0]["date"] == TODAY
    with pytest.raises(ValueError):
        offers.add(p, "k", {"supplier": "S", "price": 1, "date": "yesterday"})
    with pytest.raises(ValueError):
        offers.add(p, "k", {"price": 1})


def test_offers_for_returns_offer_objects(tmp_path, no_library):
    no_library["offers"]["k"] = [{"supplier": "L", "price": 1.0, "breaks": [[10, 0.5]]}]
    d = make_design(tmp_path, [leaf("k", key="k")])
    got = offers.offers_for(d, d.node("k"))
    assert got == [Offer("L", 1.0)]


def test_links_are_encoded_and_offline():
    got = search.links("M3 x 10 socket head")
    names = {l["supplier"] for l in got}
    assert {"Amazon", "McMaster-Carr", "DigiKey", "Pololu", "AliExpress"} <= names
    amazon = [l for l in got if l["supplier"] == "Amazon"][0]
    assert amazon["url"] == "https://www.amazon.com/s?k=M3+x+10+socket+head"
    assert all(" " not in l["url"] for l in got)
    assert search.links("  ") == []
    assert {l["cat"] for l in search.links("x", ["electronic"])} == {"electronic"}


def test_few_links_picked_by_what_is_sought():
    assert search.categories_from_words("2x4 lumber 8 ft") == ("mechanical", "general")
    assert search.categories_from_words("M8x55 hex bolt") == ("mechanical", "general")
    assert search.categories_from_words("16 AWG wire")[0] == "electronic"
    assert search.categories_from_words("zzz") is None
    got = search.pick("2x4 lumber", search.categories_from_words("2x4 lumber"))
    assert [l["supplier"] for l in got] == ["McMaster-Carr", "Home Depot", "Misumi", "Grainger", "Amazon"]
    mixed = search.pick("thing", None)  # nothing known: one supplier of each kind in turn
    assert [l["cat"] for l in mixed] == ["mechanical", "electronic", "hobby", "mechanical", "general"]
    assert search.pick("used gear motor", ("hobby", "general"))[-2]["supplier"] == "eBay"
    assert search.harness_words("jst_ph_6") == ("JST PH 6 pin connector", "connector")
    assert search.harness_words("wire_18awg") == ("18 AWG stranded wire", "wire")
    assert search.harness_words("m3_shcs") is None


# -- commands --------------------------------------------------------------------------------

class FixedHost(Host):
    def __init__(self, design):
        self.d = design
        self.events = []

    def design(self, project):
        return self.d

    def emit(self, event, data):
        self.events.append(event)


def run(verb, argv, tmp_path, design=None, json_mode=False):
    from importlib import import_module
    out, err = [], []
    host = FixedHost(design)
    ctx = Ctx(host, str(tmp_path), json_mode, out.append, err.append)
    code = import_module(f"anyshape.commands.{verb}").run(argv, ctx)
    return code, out, err, host


def test_bom_command_rows_and_csv(tmp_path, no_library):
    no_library["offers"]["608zz"] = [{"supplier": "S", "price": 10.0, "pack": 10, "pn": "P", "url": "https://x",
                                      "date": TODAY, "kind": "datasheet"}]
    d = make_design(tmp_path, [leaf("b", key="608zz", qty=4), leaf("q", key="mystery"),
                               leaf("p", "made", shape_key="k", process="fdm")], budget_usd=100)
    code, out, err, _ = run("bom", ["--csv"], tmp_path, d)
    assert code == 0 and not err
    assert out[0].startswith("made key=p qty=1 unit=2.5 ext=2.5")
    assert 'bought key=608zz name="608ZZ ball bearing" qty=4 unit=1 ext=10 pack=10 supplier=S standing=general pn=P' in out[1]
    assert "status=unknown" in out[2]
    assert out[3] == "total made=2.5 bought=10 total=12.5 budget=100 left=87.5 unknown=1"
    assert out[4] == "file path=out/bom.csv rows=3"
    rows = list(csv.DictReader(open(tmp_path / "out" / "bom.csv")))
    b = [r for r in rows if r["key"] == "608zz"][0]
    assert (b["supplier"], b["pn"], b["unit_usd"], b["ext_usd"], b["url"], b["date"], b["price_kind"]) == (
        "S", "P", "1.0", "10.0", "https://x", TODAY, "datasheet")
    assert [r for r in rows if r["key"] == "total"][0]["status"] == "lower bound"
    assert run("bom", ["--nope"], tmp_path, d)[0] == 2


def test_bom_command_json(tmp_path):
    d = make_design(tmp_path, [leaf("q", key="mystery")])
    code, out, _, _ = run("bom", [], tmp_path, d, json_mode=True)
    rows = [json.loads(o) for o in out]
    assert rows[0]["_"] == "bought" and rows[-1]["_"] == "total" and rows[-1]["unknown"] == 1


def test_source_add_list_find(tmp_path, no_library):
    make_design(tmp_path, [])
    code, out, err, host = run("source", ["add", "608zz", "--supplier", "Acme", "--price", "$7.50", "--pack=10",
                                          "--pn", "B-608", "--url", "https://acme.example/608", "--kind", "listing"],
                               tmp_path)
    assert code == 0 and not err and host.events == ["scene"]
    assert out[0].startswith("offer key=608zz supplier=Acme standing=general price=7.5 pack=10 pn=B-608 date=")
    saved = json.loads((tmp_path / "anyshape.json").read_text())["offers"]["608zz"][0]
    assert saved["kind"] == "datasheet" and saved["date"] == TODAY
    code, out, _, _ = run("source", ["list"], tmp_path)
    assert code == 0 and out[0].startswith("offer key=608zz")
    no_library["offers"]["608zz"] = [{"supplier": "L", "price": 9.0}]
    out = run("source", ["list", "608zz"], tmp_path)[1]  # a named key shows the library's offers too
    assert len(out) == 2 and out[1].startswith("offer key=608zz src=library supplier=L standing=general price=9")
    no_library["offers"].pop("608zz")
    for bad in ("2999-01-01", "yesterday"):
        code, _, err, _ = run("source", ["add", "k", "--supplier", "S", "--price", "1", "--date", bad], tmp_path)
        assert code == 2 and "not a past day" in err[0]
    assert run("source", ["add", "k", "--price", "x", "--supplier", "S"], tmp_path)[0] == 2
    assert run("source", ["add", "k", "--price", "1"], tmp_path)[0] == 2
    assert run("source", ["add", "k", "--bogus", "1"], tmp_path)[0] == 2
    assert run("source", ["nope"], tmp_path)[0] == 2
    code, out, _, _ = run("source", ["add", "screw", "--supplier", "Z", "--price", "6.49", "--pack", "100",
                                     "--params", "length=10"], tmp_path)
    assert code == 0 and "params={\"length\":\"10\"}" in out[0]
    assert "kind=estimate" in out[0]  # read on the listing only when the caller says so
    root = Node("", "root", "assembly", children=[leaf("s", key="screw", params={"length": 10.0}, qty=30)])
    d = Design(Project.load(tmp_path), root, rev="r")
    assert bom.rollup(d)["lines"][0]["ext_usd"] == 6.49  # "10" offered matches a 10.0 mm length
    code, out, _, host = run("source", ["rm", "608zz", "--supplier", "acme"], tmp_path)
    assert out == ["removed key=608zz offers=1"] and host.events == ["scene"]
    assert "608zz" not in json.loads((tmp_path / "anyshape.json").read_text())["offers"]
    run("source", ["add", "a", "--supplier", "S", "--price", "1"], tmp_path)
    run("source", ["add", "b", "--supplier", "S", "--price", "1"], tmp_path)
    code, out, _, _ = run("source", ["rm", "a", "b", "--supplier", "S"], tmp_path)  # several keys at once
    assert code == 0 and out == ["removed key=a offers=1", "removed key=b offers=1"]
    no_library["offers"]["608zz"] = [{"supplier": "S", "price": 4.0, "pack": 4, "note": "skate bearing"}]
    code, out, _, _ = run("source", ["find", "skate", "bearing"], tmp_path)
    assert code == 0
    assert any(o.startswith("match key=608zz offers=1 usd=4 pack=4") for o in out)
    assert 1 <= sum(o.startswith("link ") for o in out) <= 5


def test_source_add_warns_when_no_line_reads_the_key(tmp_path, no_library):
    d = make_design(tmp_path, [leaf("r", definition="design:radio", kind="bought"), leaf("b", key="608zz")])
    code, out, _, _ = run("source", ["add", "design:raido", "--supplier", "S", "--price", "5"], tmp_path, d)
    assert code == 0 and out[1].startswith("warn msg=\"no line of the bill is filed under design:raido")
    assert 'hint="nearest: design:radio"' in out[1]
    out = run("source", ["add", "608ZZ", "--supplier", "S", "--price", "5"], tmp_path, d)[1]
    assert len(out) == 1  # the same item, written another way


def test_source_find_lists_catalog_matches_with_their_offers(tmp_path, no_library, monkeypatch):
    from anyshape.lib import catalog
    monkeypatch.setattr(catalog, "search", lambda q: [
        {"key": "m3_shcs", "name": "M3 socket head cap screw", "category": "fastener"},
        {"key": "m3_bhcs", "name": "M3 button head cap screw", "category": "fastener"}], raising=False)
    no_library["offers"]["m3_shcs"] = [{"supplier": "Z", "price": 6.49, "pack": 100, "note": "M3 screw"}]
    make_design(tmp_path, [])
    code, out, _, _ = run("source", ["find", "m3", "screw"], tmp_path)
    assert code == 0
    assert out[0] == 'match key=m3_shcs name="M3 socket head cap screw" cat=fastener offers=1 usd=6.49 pack=100'
    assert out[1] == 'match key=m3_bhcs name="M3 button head cap screw" cat=fastener offers=0'
    assert out[2].startswith("link supplier=McMaster-Carr")  # the library offer is not listed twice
    links = [o for o in out if o.startswith("link ")]  # fasteners: mechanical and general stores only
    assert links and all("cat=mechanical" in o or "cat=general" in o for o in links)
    monkeypatch.setattr(catalog, "search", lambda q: [{"key": "esp32_cam", "name": "ESP32-CAM module",
                                                       "category": "camera"}], raising=False)
    out = run("source", ["find", "esp32_cam"], tmp_path)[1]
    assert any('url="https://www.amazon.com/s?k=ESP32-CAM+module"' in o for o in out)  # the name, not the key
    assert not any("McMaster" in o for o in out)
    assert any("McMaster" in o for o in run("source", ["find", "esp32_cam", "--all"], tmp_path)[1])


def test_source_list_missing_reports_catalog_coverage(tmp_path, no_library, monkeypatch):
    from anyshape.lib import catalog
    table = {"608zz": {"model": "parts:bearing"}, "sg90": {"model": "parts:servo"},
             "nema17": {"model": "parts:stepper"}, "kerb": {"model": "refs:kerb"}}
    monkeypatch.setattr(catalog, "keys", lambda: list(table), raising=False)
    monkeypatch.setattr(catalog, "lookup", lambda k: {"key": k, **table[k]}, raising=False)
    no_library["offers"].update({"608zz": [{"supplier": "S", "price": 1.0}], "sg92r": [{"supplier": "A", "price": 5.0}]})
    no_library["alternates"]["sg90"] = ["sg92r"]
    make_design(tmp_path, [])
    code, out, _, _ = run("source", ["list", "--missing"], tmp_path)
    assert code == 0 and out == ["missing key=nema17", "coverage priced=2 of=3"]


def test_malformed_settings_and_offers_do_not_break_the_bill(tmp_path, no_library):
    d = make_design(tmp_path, [leaf("x", key="x")], settings={"bom": {"needed_by": "soon"}},
                    offers={"x": [{"supplier": "A", "price": "cheap"}, {"supplier": "B", "price": 2, "pack": -1},
                                  {"supplier": "C", "price": 3.0}]})
    l = bom.rollup(d)["lines"][0]
    assert (l["supplier"], l["ext_usd"], l["offers"]) == ("C", 3.0, 1)
    assert "sourcing.bad_date" in {f.code for f in checks.sourcing(d)}


def test_source_add_breaks_and_stock(tmp_path, no_library):
    make_design(tmp_path, [])
    code, out, err, _ = run("source", ["add", "1010", "--supplier", "S", "--price", "43.2", "--stock", "3048",
                                       "--breaks", "10:40,5:41.5"], tmp_path)
    assert code == 0 and not err
    saved = json.loads((tmp_path / "anyshape.json").read_text())["offers"]["1010"][0]
    assert saved["breaks"] == [[5, 41.5], [10, 40.0]] and saved["stock_mm"] == 3048.0
    assert run("source", ["add", "k", "--supplier", "S", "--price", "1", "--breaks", "ten:1"], tmp_path)[0] == 2


def test_query_from_doc_and_unit_to_the_cent(tmp_path, no_library):
    dowel = Node("dowel", "dowel", "bought", definition="design:dowel", doc="1 in hardwood dowel.\nCut to length.",
                 shape_key="d", qty=2)
    d = make_design(tmp_path, [dowel, leaf("s", key="screw", qty=3)],
                    offers={"screw": [{"supplier": "S", "price": 14.99, "pack": 4, "url": "u", "date": TODAY}]})
    by = {l["key"]: l for l in bom.rollup(d)["lines"]}
    assert by["design:dowel"]["basis"] == "no offer: run `anyshape source find '1 in hardwood dowel'`"
    assert by["screw"]["unit_usd"] == 3.75 and by["screw"]["ext_usd"] == 14.99
    f = [f for f in checks.sourcing(d) if f.code == "sourcing.no_offer"][0]
    assert f.hint == "`anyshape source find '1 in hardwood dowel'`, then `anyshape source add design:dowel ...`"


def test_big_design_looks_each_distinct_item_up_once(tmp_path, no_library, monkeypatch):
    from anyshape.lib import catalog
    calls = []
    real = catalog.lookup
    monkeypatch.setattr(catalog, "lookup", lambda k: calls.append(k) or real(k))
    offers.canonical.cache_clear()
    no_library["offers"]["rod"] = [{"supplier": "S", "price": 5.0, "stock_mm": 1000}]
    kids = [leaf(f"p{i}", key=("rod", "608zz", "M3 screw", "nothing_known")[i % 4],
                 params={"length": 100 + i % 3} if i % 4 == 0 else {}) for i in range(4000)]
    r = bom.rollup(make_design(tmp_path, kids))
    assert sum(l["qty"] for l in r["lines"] if l.get("unit") != "bar") == 3000
    assert len(calls) < 40  # per distinct item, never per leaf


def test_orders_consolidate_when_shipping_is_per_supplier(tmp_path, no_library):
    no_library["offers"].update({
        "motor": [{"supplier": "Big", "price": 15.0}, {"supplier": "Small", "price": 14.0}],
        "plug": [{"supplier": "Big", "price": 2.0}, {"supplier": "Cheap", "price": 1.9}],
        "frame": [{"supplier": "Big", "price": 30.0}]})
    kids = [leaf("m", key="motor", qty=4), leaf("p", key="plug"), leaf("f", key="frame"),
            leaf("dish", key="dish")]
    d = make_design(tmp_path, kids, offers={"dish": [{"supplier": "owned", "price": 0.0}]},
                    settings={"bom": {"shipping_usd": {"Big": {"usd": 8, "free_over": 100}, "*": 6}}})
    r = bom.rollup(d)
    by = {l["key"]: l for l in r["lines"]}
    # cheapest per line is Small 56 + Cheap 1.9 + Big 30 = 87.9 plus 8 + 6 + 6 shipping = 107.9;
    # all from Big is 60 + 2 + 30 = 92 plus 8 = 100: one order, and owned items are no order
    assert {l["supplier"] for l in r["lines"] if l["ext_usd"]} == {"Big"}
    assert by["motor"]["consolidated"] and by["motor"]["basis"].startswith("with the rest of the Big order")
    t = r["totals"]
    assert (t["bought_usd"], t["shipping_usd"], t["total_usd"], t["suppliers"]) == (92.0, 8.0, 100.0, 1)
    d.project.data["settings"]["bom"]["shipping_usd"]["Big"]["free_over"] = 90  # free over 90: still Big
    d.rev = "free"
    assert bom.rollup(d)["totals"]["shipping_usd"] == 0.0
    d.project.data["settings"]["bom"]["shipping_usd"] = 5  # one number: nothing to consolidate
    d.rev = "flat"
    assert bom.rollup(d)["totals"]["total_usd"] == round(56 + 1.9 + 30 + 5, 2)


def test_pack_invariants_on_random_cut_lists():
    import random
    rng = random.Random(7)
    for _ in range(300):
        stock, kerf = rng.choice([1000.0, 2438.0, 3048.0]), rng.choice([0.0, 3.0])
        pieces = [round(rng.uniform(20, stock), 1) for _ in range(rng.randint(1, 30))]
        bars, offcut = bom.pack(pieces, stock, kerf)
        assert sorted(p for b in bars for p in b) == sorted(pieces)  # every piece cut, once
        for b in bars:  # a bar holds its pieces and the kerfs between them
            assert sum(b) + kerf * (len(b) - 1) <= stock + 1e-6
        lower = math.ceil(sum(pieces) / stock)
        assert len(bars) <= 11 / 9 * lower + 1  # FFD bound, kerfs aside the bound still holds here
        assert 0 <= offcut <= stock * len(bars)


def test_totals_are_the_sum_of_the_lines(tmp_path, no_library):
    import random
    rng = random.Random(3)
    for k in range(12):
        no_library["offers"][f"k{k}"] = [{"supplier": rng.choice("ABC"), "price": round(rng.uniform(0.5, 40), 2),
                                          "pack": rng.choice([1, 1, 4, 10, 100])}]
    kids = [leaf(f"p{i}", key=f"k{rng.randrange(14)}", qty=rng.randint(1, 5)) for i in range(200)]
    kids += [leaf(f"m{i}", "made", shape_key=f"s{i % 7}", material="PETG", process="fdm") for i in range(30)]
    r = bom.rollup(make_design(tmp_path, kids, budget_usd=500, settings={"bom": {"tax_rate": 0.08}}))
    t, lines = r["totals"], r["lines"]
    priced = [l for l in lines if l["ext_usd"] is not None]
    assert t["made_usd"] + t["bought_usd"] == pytest.approx(sum(l["ext_usd"] for l in priced), abs=0.01)
    assert t["total_usd"] == pytest.approx(t["made_usd"] + t["bought_usd"] + t["tax_usd"], abs=0.01)
    assert t["unknown"] == sum(l["status"] == "unknown" for l in lines) and t["unknown"] > 0  # k12, k13
    assert sum(l["qty"] for l in lines if l["kind"] == "bought") == sum(n.qty for n in kids if n.kind == "bought")
    for l in priced:
        if l["kind"] == "bought":  # whole packs, enough of them
            assert l["packs"] * l["pack"] >= l["qty"] > (l["packs"] - 1) * l["pack"]


def test_bom_of_a_subassembly(tmp_path, no_library):
    no_library["offers"]["608zz"] = [{"supplier": "S", "price": 1.0}]
    wheel = Node("wheel", "wheel", "assembly", qty=2, children=[leaf("wheel/b", key="608zz", qty=2),
                                                                 leaf("wheel/hub", "made", shape_key="h")])
    d = make_design(tmp_path, [wheel, leaf("b", key="608zz")], budget_usd=1)
    r = bom.rollup(d, "wheel")
    by = {l["key"]: l for l in r["lines"]}
    assert by["608zz"]["qty"] == 4 and by["wheel/hub"]["qty"] == 2  # the wheel's own qty counts
    assert r["totals"]["budget_usd"] is None and r["totals"]["over"] is None  # not held to the budget
    assert bom.rollup(d)["totals"]["over"] is True and bom.rollup(d, "wheel") is r
    out = run("bom", ["wheel/", "--csv"], tmp_path, d)[1]
    assert out[-1] == "file path=out/bom-wheel.csv rows=2"
    code, _, err, _ = run("bom", ["nowhere"], tmp_path, d)
    assert code == 2 and "no node nowhere" in err[0] and "code=no_node" in err[0]


def test_sourcing_names_packs_far_larger_than_needed(tmp_path, no_library):
    no_library["offers"]["fuse"] = [{"supplier": "S", "price": 8.91, "pack": 100, "url": "u", "date": TODAY,
                                     "kind": "datasheet"}, {"supplier": "T", "price": 9.0, "pack": 100}]
    no_library["offers"]["screw"] = [{"supplier": "S", "price": 1.0, "pack": 100, "url": "u", "date": TODAY,
                                      "kind": "datasheet"}, {"supplier": "T", "price": 2.0, "pack": 100}]
    d = make_design(tmp_path, [leaf("f", key="fuse", qty=2), leaf("s", key="screw", qty=2)])
    fs = [f for f in checks.sourcing(d) if f.code == "sourcing.pack"]
    assert len(fs) == 1 and fs[0].path == "f"  # the 1 USD pack of screws is not worth a word
    assert fs[0].msg == "f (100 for 2, 8.91 USD): bought in a pack ten times what is needed"


def test_hand_typed_quantities_do_not_break_the_bill(tmp_path, no_library):
    no_library["offers"]["x"] = [{"supplier": "S", "price": 1.0}]
    kids = [leaf("a", key="x", qty="2"), leaf("b", key="x", qty="lots"), leaf("c", key="x", qty=-3),
            leaf("d", key="x", qty=2.0)]
    assert bom.rollup(make_design(tmp_path, kids))["lines"][0]["qty"] == 2 + 1 + 0 + 2


@pytest.mark.parametrize("data", [
    {"offers": "x"}, {"offers": {"x": "str"}}, {"offers": {"x": [1, "a", {"price": "x"}, None]}},
    {"settings": {"bom": "x"}}, {"settings": {"bom": {"shipping_usd": "lots", "tax_rate": "x"}}},
    {"settings": {"bom": {"needed_by": 5, "alternates": []}}}, {"budget_usd": "lots"},
    {"settings": {"bom": {"kerf_mm": "x", "trim_mm": None, "stale_days": "x"}}},
    {"settings": {"bom": {"shipping_usd": {"S": {"usd": "x", "free_over": "y"}}}}}])
def test_damaged_project_data_never_breaks_the_bill(tmp_path, no_library, data):
    no_library["offers"]["rod"] = [{"supplier": "S", "price": 5.0, "stock_mm": 1000}]
    no_library["offers"]["x"] = [{"supplier": "S", "price": 1.0}]
    d = make_design(tmp_path, [leaf("a", key="x", qty=2), leaf("r", key="rod", params={"length": 300})], **data)
    r = bom.rollup(d)
    assert r["totals"]["bought_usd"] == 7.0
    checks.budget(d), checks.sourcing(d)
    offers.add(d.project, "x", {"supplier": "T", "price": 0.5})
    assert offers.remove(d.project, "x", "T") == 1


def test_json_flag_after_the_verb(tmp_path, no_library):
    d = make_design(tmp_path, [leaf("b", key="608zz")])
    out = run("bom", ["--json"], tmp_path, d)[1]
    assert json.loads(out[-1])["_"] == "total"
    assert json.loads(run("source", ["list", "--json"], tmp_path, d)[1][0])["_"] == "info"


def test_rows_name_what_a_key_is(tmp_path, no_library):
    motor = Node("m", "m", "bought", definition="design:gear_motor", doc="Used gear motor, 60 rpm. Origin on the axle.")
    d = make_design(tmp_path, [motor, leaf("plain", key="concrete paver")])
    out = run("bom", [], tmp_path, d)[1]
    assert out[0].startswith('bought key="concrete paver" qty=1')  # the key says it already
    assert out[1].startswith('bought key=design:gear_motor name="Used gear motor, 60 rpm" qty=1')


@pytest.mark.parametrize("bad", [["--url", "javascript:alert(1)"], ["--pack", "0"], ["--pack", "-1"],
                                 ["--pack", "2.5"], ["--pack", "1e9"]])
def test_source_add_refuses_bad_urls_and_packs(tmp_path, no_library, bad):
    d = make_design(tmp_path, [leaf("b", key="608zz")])
    code = run("source", ["add", "608zz", "--supplier", "S", "--price", "2", *bad], tmp_path, d)[0]
    assert code == 2 and not d.project.data.get("offers")


def test_an_offer_in_code_keeps_the_kind_it_is_given(tmp_path, no_library):
    n = Node("x", "x", "bought", key="xiao", meta={"inline": {"price": 5.4, "supplier": "S", "url": "https://s",
                                                             "date": TODAY, "price_kind": "estimate"}})
    assert bom.rollup(make_design(tmp_path, [n]))["lines"][0]["price_kind"] == "estimate"


def test_every_row_has_a_readable_name(tmp_path, no_library):
    no_library["offers"]["608zz"] = [{"supplier": "S", "price": 10.0, "pn": "608-2RS x10", "pack": 10}]
    d = make_design(tmp_path, [
        leaf("a", "made", definition="design:drive_wheel", shape_key="k1", material="PLA", process="fdm"),
        leaf("b", "made", definition="design:hub", doc="Hub for the wheel.\nOrigin on the axle.", shape_key="k2",
             material="PLA", process="fdm"),
        leaf("c", key="608zz")])
    names = {l["key"]: l["name"] for l in bom.rollup(d)["lines"]}
    assert names == {"design:drive_wheel": "drive wheel", "design:hub": "Hub for the wheel.", "608zz": "608ZZ ball bearing"}
    bom.write_csv(tmp_path / "bom.csv", bom.rollup(d))  # the part number keeps its own column
    row = next(r for r in csv.DictReader(open(tmp_path / "bom.csv")) if r["key"] == "608zz")
    assert (row["name"], row["pn"]) == ("608ZZ ball bearing", "608-2RS x10")


def test_p_integrate_dearest_names_an_implied_fastener_by_its_key_and_part():
    from anyshape.bom.checks import _dearest
    lines = [{"key": "m6_shcs", "paths": ["box1"], "ext_usd": 10.0, "implied": True},
             {"key": "plate", "paths": ["box1"], "ext_usd": 9.66},
             {"key": "m6_nut", "paths": ["box1"], "ext_usd": 8.0, "implied": True}]
    assert _dearest(lines) == "dearest: m6_shcs for box1 10.00, box1 9.66, m6_nut for box1 8.00; swap one or raise the budget"
