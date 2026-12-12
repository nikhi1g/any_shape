"""Where the bill buys from: the table of standings, the choice between suppliers, a project's own
opinions, the `sourcing.general` check, and what the examples buy. No geometry kernel loads."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from anyshape import bom
from anyshape.bom import checks, offers, suppliers
from anyshape.check.meanings import means
from anyshape.model import Design, Node
from anyshape.project import Project

TODAY = date.today().isoformat()
EX = Path(__file__).resolve().parents[1] / "examples"
MAJOR = {"supplier": "DigiKey", "price": 9.0, "url": "https://www.digikey.com/p/1", "date": TODAY, "kind": "datasheet"}
SPECIALIST = {"supplier": "Pololu", "price": 5.0, "url": "https://www.pololu.com/product/1", "date": TODAY}
MAKER = {"supplier": "Waveshare", "price": 2.0, "url": "https://www.waveshare.com/x.htm", "date": TODAY}
GENERAL = {"supplier": "Racer.lt (Banggood)", "price": 1.0, "url": "https://www.racer.lt/item/1.html", "date": TODAY}


@pytest.fixture
def library(monkeypatch):
    lib = {"offers": {}, "alternates": {}, "meta": {}}
    monkeypatch.setattr(offers, "library", lambda: lib)
    return lib


def design(tmp_path, nodes, **data):
    project = Project(tmp_path, {"name": "t", **data})
    project.save()
    return Design(project, Node("", "root", "assembly", children=nodes), rev="r1")


def part(key="widget", **kw):
    return Node(key, key, "bought", key=key, **kw)


def line(d):
    (got,) = bom.rollup(d)["lines"]
    return got


def codes(d, code):
    return [f for f in checks.sourcing(d) if f.code == code]


# -- the table -----------------------------------------------------------------------------------
def test_table_is_sound():
    rows = json.loads(suppliers.TABLE.read_text())["suppliers"]
    for r in rows:
        assert set(r) == {"name", "domains", "country", "standing", "why"} and all(r.values()), r
        assert r["standing"] in suppliers.STANDINGS and len(r["country"]) == 2, r
        assert all(d == d.lower() and "/" not in d and not d.startswith("www.") for d in r["domains"]), r
    domains = [d for r in rows for d in r["domains"]]
    assert len(domains) == len(set(domains)) and len({suppliers._flat(r["name"]) for r in rows}) == len(rows)


@pytest.mark.parametrize("name, url, want", [
    ("Amazon", "", "major"),
    ("anything", "https://us.misumi-ec.com/vona2/", "major"),  # a subdomain is the store
    ("mcmaster carr", "", "major"),
    ("Walmart, third-party seller", "", "major"),  # the store, then who sells on it
    ("Adafruit", "https://adafruit.com/products/1970", "specialist"),
    ("Waveshare", "https://www.waveshare.com/SG90-Servo.htm", "maker"),
    ("eBay, teamxi", "https://www.ebay.com/itm/1", "general"),
    ("Amazon", "https://notamazon.com/x", "major"),  # the name, when the link's domain is unknown
    ("DigiKey", "https://www.ebay.com/itm/1", "general"),  # the link is where the money goes
    ("Racer.lt (Banggood)", "https://www.racer.lt/item/1.html", "general"),  # not in the table
    ("", "", "general"), (None, None, "general"), ("x", "http://[bad", "general")])
def test_standing(name, url, want):
    assert suppliers.standing({"supplier": name, "url": url}) == want


# -- the choice ----------------------------------------------------------------------------------
def test_best_standing_wins_and_price_decides_only_within_one(library, tmp_path):
    cheap_major = {**MAJOR, "supplier": "Mouser", "url": "https://www.mouser.com/p/1", "price": 8.0}
    want = [(MAJOR, "major"), (SPECIALIST, "specialist"), (MAKER, "maker"), (GENERAL, "general")]
    for i, (o, standing) in enumerate(want):
        library["offers"]["widget"] = [x for x, _ in reversed(want[i:])]
        got = line(design(tmp_path, [part()]))
        assert (got["supplier"], got["standing"]) == (o["supplier"], standing)
    library["offers"]["widget"] = [MAJOR, cheap_major, GENERAL]
    assert line(design(tmp_path, [part()]))["supplier"] == "Mouser"


def test_a_better_standing_in_the_library_wins_over_the_projects_general_shop(library, tmp_path):
    library["offers"]["widget"] = [MAJOR]
    got = line(design(tmp_path, [part()], offers={"widget": [GENERAL]}))
    assert (got["supplier"], got["source"]) == ("DigiKey", "library")
    # within one standing the project's own offer wins, dearer or not
    mine = {**MAJOR, "supplier": "Mouser", "url": "https://www.mouser.com/p/1", "price": 20.0}
    assert line(design(tmp_path, [part()], offers={"widget": [mine]}))["supplier"] == "Mouser"


def test_what_is_owned_is_not_bought(library, tmp_path):
    library["offers"]["widget"] = [MAJOR]
    got = line(design(tmp_path, [part()], offers={"widget": [{"supplier": "owned", "price": 0}]}))
    assert (got["supplier"], got["ext_usd"], got["standing"]) == ("owned", 0, None)


def test_general_gives_way_to_an_equivalent_the_design_declares(library, tmp_path):
    library["offers"].update(widget=[GENERAL], twin=[SPECIALIST], other=[MAJOR], worse=[{**GENERAL, "price": 0.5}])
    library["alternates"]["widget"] = ["other"]
    assert line(design(tmp_path, [part()]))["supplier"] == GENERAL["supplier"]  # the library's stand-in is not declared
    got = line(design(tmp_path, [part()], settings={"bom": {"alternates": {"widget": ["worse", "twin"]}}}))
    assert (got["supplier"], got["alternate"], got["standing"]) == ("Pololu", "twin", "specialist")
    library["offers"]["widget"] = [SPECIALIST]  # a better shop has the part itself: no alternate
    assert "alternate" not in line(design(tmp_path, [part()], settings={"bom": {"alternates": {"widget": ["other"]}}}))


def test_a_project_raises_lowers_and_excludes(library, tmp_path):
    library["offers"]["widget"] = [MAJOR, SPECIALIST, GENERAL]

    def buys(**opinion):
        got = line(design(tmp_path, [part()], settings={"bom": {"suppliers": opinion}}))
        return got.get("supplier"), got.get("standing")
    assert buys(**{"racer.lt": "major"}) == (GENERAL["supplier"], "major")  # by domain; now the cheapest major
    assert buys(**{"digikey": "general"}) == ("Pololu", "specialist")  # by name, any spelling
    assert buys(**{"DigiKey": "exclude", "pololu.com": "exclude"}) == (GENERAL["supplier"], "general")
    d = design(tmp_path, [part()], settings={"bom": {"suppliers": {
        "DigiKey": "exclude", "Pololu": "exclude", "www.racer.lt": "exclude"}}})
    got = line(d)
    assert got["status"] == "unknown" and "is excluded" in got["basis"]
    (f,) = codes(d, "sourcing.no_offer")
    assert "Pololu" in f.msg and "excluded" in f.msg


def test_shipping_never_moves_a_line_to_a_worse_standing(library, tmp_path):
    library["offers"].update(a=[MAJOR, {**GENERAL, "price": 1.0}], b=[GENERAL])
    d = design(tmp_path, [part("a"), part("b")], settings={"bom": {"shipping_usd": {"*": 50}}})
    assert [l["supplier"] for l in bom.rollup(d)["lines"]] == ["DigiKey", GENERAL["supplier"]]


def test_stock_bars_follow_standing(library, tmp_path):
    library["offers"]["rail"] = [{**GENERAL, "stock_mm": 1000}, {**MAJOR, "stock_mm": 1000}]
    got = line(design(tmp_path, [part("rail", params={"length": 400})]))
    assert (got["supplier"], got["standing"], got["unit"]) == ("DigiKey", "major", "bar")


# -- the check and the rows ----------------------------------------------------------------------
def test_general_warns_once_per_line_and_names_shop_and_date(library, tmp_path):
    library["offers"].update(a=[{**GENERAL, "date": TODAY}], b=[GENERAL], c=[MAJOR])
    found = codes(design(tmp_path, [part("a"), part("b"), part("c")]), "sourcing.general")
    assert [f.severity for f in found] == ["warn", "warn"] and [f.path for f in found] == ["a", "b"]
    assert "Racer.lt (Banggood)" in found[0].msg and TODAY in found[0].msg and "no better supplier" in found[0].msg
    assert means("sourcing.general")
    trusted = design(tmp_path, [part("a")], settings={"bom": {"suppliers": {"racer.lt": "specialist"}}})
    assert not codes(trusted, "sourcing.general")


def test_a_standing_that_is_not_one_is_reported(library, tmp_path):
    library["offers"]["c"] = [MAJOR]
    d = design(tmp_path, [part("c")], settings={"bom": {"suppliers": {"DigiKey": "great"}}})
    (f,) = codes(d, "sourcing.bad_standing")
    assert "great" in f.msg and line(d)["standing"] == "major" and means("sourcing.bad_standing")


def test_csv_carries_the_standing(library, tmp_path):
    library["offers"]["c"] = [MAJOR]
    text = bom.write_csv(tmp_path / "bom.csv", bom.rollup(design(tmp_path, [part("c")]))).read_text().splitlines()
    assert dict(zip(text[0].split(","), text[1].split(",")))["standing"] == "major"


# -- offers given in code ------------------------------------------------------------------------
def inline(tmp_path, meta=None, **offer):
    o = {"price": 4.0, "supplier": "Amazon", "url": "https://www.amazon.com/dp/B000000000", "date": TODAY, **offer}
    return line(design(tmp_path, [part(meta={"inline": o, **(meta or {})})]))


def test_an_offer_in_code_is_a_listing_only_when_one_was_read(library, tmp_path):
    assert inline(tmp_path)["price_kind"] == "datasheet"
    for url in ("https://www.amazon.com/s?k=widget", "https://www.homedepot.com/s/m5%20bolt",
                "https://www.ebay.com/sch/i.html?_nkw=relay", "https://www.digikey.com/en/products/result?keywords=4.7k"):
        assert inline(tmp_path, url=url)["price_kind"] == "estimate", url  # a results page
    for meta in ({"price_kind": "estimate"}, {"params": {"price_kind": "estimate"}}):  # on add(), and in buy()
        assert inline(tmp_path, {**meta, "note": "from a search result"})["price_kind"] == "estimate"
    assert inline(tmp_path, {"note": "from a search result"})["basis"] == "from a search result"


# -- the library and the examples ----------------------------------------------------------------
def test_the_library_leaves_to_general_shops_only_what_nobody_better_lists():
    book = offers.library()["offers"]
    only = {k for k, os in book.items() if all(suppliers.standing(o) == "general" for o in os)}
    assert only == {"hub_motor_6_5in", "lipo_4s_5000"}


@pytest.mark.parametrize("name", sorted(p.parent.name for p in EX.glob("*/anyshape.json")))
def test_example_offers_say_where_when_and_how(name):
    for key, os in (json.loads((EX / name / "anyshape.json").read_text()).get("offers") or {}).items():
        for o in os:
            assert o["supplier"] and o["date"] and o["kind"] in ("datasheet", "estimate"), (key, o)
            assert not o["price"] or o.get("url"), (key, o)  # a purchase has a link
