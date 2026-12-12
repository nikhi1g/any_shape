"""The library's offers file: every offer is well formed, sourced, dated and honest about its kind."""
from __future__ import annotations

import re
from datetime import date

from anyshape import bom
from anyshape.bom import offers
from anyshape.model import Design, Node, Offer


def test_every_library_offer_is_sourced_and_dated():
    lib = offers.library()
    assert len(lib["offers"]) >= 25
    for key, offs in lib["offers"].items():
        assert offs, key
        for o in offs:
            assert o["supplier"] and o["price"] > 0 and o.get("pack", 1) >= 1, key
            assert o["kind"] in ("datasheet", "estimate"), key
            assert o["url"].startswith("https://"), key
            date.fromisoformat(o["date"])
            if o["kind"] == "estimate":
                assert o.get("note"), f"{key}: an estimate says why"
            for min_packs, price in o.get("breaks", []):
                assert min_packs > 1 and 0 < price < o["price"], key
            assert set(o) - {"breaks", "params", "stock_mm"} <= set(Offer.__dataclass_fields__), key
            if "stock_mm" in o:
                assert o["stock_mm"] > 0 and "params" not in o, key
    for key, alts in lib["alternates"].items():
        assert all(offers.lib_offers(a) for a in alts), key


def test_keys_match_without_case_or_punctuation():
    assert offers.lib_offers("608ZZ") == offers.lib_offers("608zz") != []
    assert offers.lib_offers("HC-SR04") == offers.lib_offers("hc_sr04") != []
    assert offers.lib_offers("no such thing") == []


def test_real_library_prices_a_small_robot():
    root = Node("", "bot", "assembly", children=[
        Node("drive", "drive", "bought", key="gearmotor_37mm", qty=2),
        Node("caster", "caster", "bought", key="ball_caster"),
        Node("servo", "servo", "bought", key="sg90", qty=10),
        Node("brain", "brain", "bought", key="pico"),
        Node("screws", "screws", "bought", key="m3_shcs", params={"length": 10}, qty=24),
        Node("long", "long", "bought", key="m3_shcs", params={"length": 40}, qty=4)])
    r = bom.rollup(Design(None, root, rev="x"))
    by = {(l["key"], (l.get("params") or {}).get("length")): l for l in r["lines"]}
    assert by[("gearmotor_37mm", None)]["ext_usd"] == 121.9
    assert "alternate" not in by[("sg90", None)] and by[("sg90", None)]["ext_usd"] == 16.9  # 10 x 1.69
    assert by[("m3_shcs", 10)]["ext_usd"] == 6.49 and by[("m3_shcs", 10)]["packs"] == 1
    assert by[("m3_shcs", 40)]["status"] == "unknown"  # only M3 x 10 was read; never priced as it
    assert r["totals"]["unknown"] == 1


def test_every_offer_key_attaches_somewhere():
    try:
        from anyshape.lib import catalog
        keys = set(catalog.keys())
    except (ImportError, AttributeError):
        import pytest
        pytest.skip("the catalog has not landed")
    lib = offers.library()
    targets = {a for alts in lib["alternates"].values() for a in alts}
    extra = set(lib["meta"].get("outside_catalog", []))
    harness = re.compile(r"wire_\d+awg|blade_fuse|ptc_fuse|jst_(ph|xh)_\d+|mr30|mr60|header_254")  # keys bom gives harness items
    loose = [k for k in lib["offers"] if k not in keys and k not in targets and k not in extra
             and not harness.fullmatch(k)]
    assert loose == [], "offers keyed to nothing: rekey them or list them in meta.outside_catalog"
    assert all(k in keys for k in lib["alternates"]), "an alternate is offered for a key the catalog lacks"


def test_common_parts_carry_dated_estimates():
    keys = ("bme280 ds18b20 xiao_rp2040 drv8833 tb6612 rc_receiver_elrs m2_shcs m8_shcs m2_nut "
            "m8_washer m2_insert m6_insert mr105zz prop_5in prop_15in lipo_4s_1500 lipo_6s_5000").split()
    _, missing = offers.coverage()
    for k in keys:
        assert k not in missing, k
        for o in offers.lib_offers(k):
            assert o["kind"] == "estimate" and o["date"] == "2026-12-12" and o["url"].startswith("https://")
            assert int(o["pack"]) >= 1 and float(o["price"]) > 0


def test_one_esc_buys_a_single_not_a_pack():
    b = offers.best(offers.lib_offers("esc_30a"), 1)
    assert b is not None and int(b["pack"]) == 1


def test_an_offer_no_page_was_read_for_is_an_estimate_with_a_search_link():
    """A price from general knowledge is never a datasheet price, and its link is a store search, not a
    listing that was not opened; the table's own doc says so."""
    import json
    from pathlib import Path
    t = json.loads((Path(bom.__file__).parent / "offers.json").read_text())
    assert "general knowledge" in t["meta"]["doc"]
    unread = [(k, o) for k, os in t["offers"].items() for o in os if "no page read" in (o.get("note") or "")]
    assert len(unread) >= 32
    for k, o in unread:
        assert o["kind"] == "estimate" and o.get("date"), k
        assert any(s in o["url"] for s in ("search", "/s?k=", "?q=", "query=")), (k, o["url"])
