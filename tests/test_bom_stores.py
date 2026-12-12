"""Store search links: encoded from the query, never fetched, ranked by the kind of part.

Pure Python: no geometry kernel loads.
"""
from __future__ import annotations

import shlex
import socket
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from anyshape.bom import offers, stores
from anyshape.context import Ctx, Host
from anyshape.project import Project

ASKED = ("Amazon", "McMaster-Carr", "DigiKey", "Mouser", "Adafruit", "SparkFun", "Pololu", "AliExpress",
         "GetFPV", "RaceDayQuads", "ServoCity", "Misumi", "Bolt Depot", "SendCutSend")
NASTY = '1/4-20 x 1" hex bolt & nut #8 100%'


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Nothing is fetched: any connection fails the test."""
    def refuse(*a, **k):
        raise AssertionError("a store link was fetched")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def test_every_store_asked_for_has_a_category_and_an_https_link():
    assert set(ASKED) <= set(stores.NAMES) and len(set(stores.NAMES)) == len(stores.NAMES)
    for link in stores.ranked("M3 screw", None, None):
        assert link["url"].startswith("https://") and " " not in link["url"]
        assert link["cat"] in {"general", "mechanical", "stock", "electronic", "hobby", "fpv"}
    every = {name for names in stores.RANK.values() for name in names}
    assert every <= set(stores.NAMES)  # a ranking names no store without a link


def test_the_query_survives_encoding_on_every_store():
    for name, _, template in stores.STORES:
        url = stores.url(name, NASTY)
        parts = urlsplit(url)
        assert " " not in url and parts.scheme == "https" and not parts.fragment, url
        if template is None:  # SendCutSend: a material page, not a search
            continue
        if "{q}" in template:  # the query string gives back the query, nothing split off at & or #
            assert NASTY in sum(parse_qs(parts.query).values(), []), url
        elif "{p}" in template:  # one path segment: the "/" of 1/4-20 is escaped
            seg = parts.path.rstrip("/").rsplit("/", 1)[1]
            assert unquote(seg) == NASTY and "/" not in seg, url
        else:  # AliExpress: words joined by "-"
            seg = parts.path.rsplit("/", 1)[1]
            assert unquote(seg) == "wholesale-" + NASTY.replace(" ", "-") + ".html", url
    assert stores.url("Amazon", "  M3   x 10  ") == "https://www.amazon.com/s?k=M3+x+10"
    assert stores.url("McMaster-Carr", "1/4-20 bolt") == "https://www.mcmaster.com/1%2F4-20%20bolt/"
    assert stores.url("AliExpress", "m3 screw") == "https://www.aliexpress.us/w/wholesale-m3-screw.html"
    assert stores.url("Bolt Depot", "m3 x 10") == "https://www.boltdepot.com/search?q=m3+x+10"
    assert stores.ranked("   ") == []
    for q in ("Ø8 mm rod", "10 µF capacitor", "&&&", "x" * 300):  # any text: ASCII links that give it back
        for link in stores.ranked(q, None, None):
            assert link["url"].isascii() and " " not in link["url"], link
        assert q in parse_qs(urlsplit(stores.url("Amazon", q)).query)["k"]


def test_sendcutsend_opens_the_material_the_query_names():
    page = "https://sendcutsend.com/materials/"
    assert stores.url("SendCutSend", "6061 aluminum plate 3mm") == page + "6061-aluminum/"
    assert stores.url("SendCutSend", "Carbon Fiber sheet 2 mm") == page + "carbon-fiber/"
    assert stores.url("SendCutSend", "316 stainless steel") == page + "stainless-steel-316/"
    assert stores.url("SendCutSend", "spring steel") == page + "1075-blue-temper-spring-steel/"
    assert stores.url("SendCutSend", "aluminium sheet") == page + "5052-aluminum/"
    assert stores.url("SendCutSend", "unobtainium") == page


@pytest.mark.parametrize("query, kind", [
    ("M3 x 10 socket head screw", "fastener"), ("1/4-20 bolt", "fastener"), ("#6-32 nut", "fastener"),
    ("m2.5x6", "fastener"), ("M3x10mm", "fastener"), ("M3-0.5x10", "fastener"), ("1/4-20x1", "fastener"),
    ("threaded rod", "fastener"), ("aluminum standoff", "fastener"),
    ("608zz", "bearing"), ("6202-2rs", "bearing"), ("6202 2rs", "bearing"), ("lm8uu linear bearing", "bearing"),
    ("gt2 pulley", "bearing"),
    ("NEMA17 stepper", "motor"), ("12v gear motor", "motor"), ("mg996r servo", "motor"),
    ("esp32 dev board", "electronics"), ("16 AWG wire", "electronics"), ("10k resistor", "electronics"),
    ("switches (ON)-OFF-(ON) spring return, 2 pack", "electronics"), ("relays 12 V 40 A with sockets", "electronics"),
    ("5 V 10 A power supply", "electronics"), ("Sealed lead acid battery 12 V 18 Ah", "electronics"),
    ("Foam-filled 13 x 2 in tire on its hub", "motor"),
    ("6061 aluminum plate", "stock"), ("2x4 lumber 8 ft", "stock"), ("2020 extrusion", "stock"),
    ("Ø8 mm steel rod", "stock"),
    ("hglrc_m100_mini", "fpv"), ("caddx_ant", "fpv"), ("radiomaster_rp1_v2", "fpv"),
    ("betafpv_literadio_4_neo", "fpv"),
    ("hglrc_zeus_nano_350mw", "fpv"), ("outrunner 2204 2300 kV", "fpv"), ("m100", None),
    ("2207 1750kv motor", "fpv"), ("xt60 connector", "fpv"), ("4s lipo 1500", "fpv"), ("5 inch props", "fpv"),
    ("zzz", None),
])
def test_the_words_say_the_kind(query, kind):
    assert stores.kind_of_words(query) == kind


def test_kinds_by_name_and_category():
    assert [stores.kind(k) for k in ("Fasteners", "raw stock", "raw-stock", "electronic", "FPV", "nope", None)] == [
        "fastener", "stock", "stock", "electronics", "fpv", None, None]
    assert stores.kind_of_category("servo") == "motor" and stores.kind_of_category("structure") == "stock"
    assert stores.kind_of_category("connector") == "electronics" and stores.kind_of_category("reference") is None
    assert stores.kind_of_category("battery") == "electronics"  # a LiPo goes to FPV shops by its name
    assert stores.part_kind("LiPo 4S 1500 mAh", "battery") == "fpv"
    assert stores.part_kind("Sealed lead acid battery 12 V", "battery") == "electronics"
    assert stores.part_kind("Brushless outrunner 2207", "motor") == "fpv"
    assert stores.part_kind("M3 standoff", "sensor") == "electronics"  # the category over other words
    assert stores.part_kind("M3 standoff", "reference") == "fastener"  # no kind for it: the words


def test_every_catalog_and_harness_category_has_a_kind():
    from anyshape.bom import search
    from anyshape.lib import catalog
    cats = {(catalog.lookup(k) or {}).get("category") for k in catalog.keys()} | {h[2] for h in search.HARNESS}
    assert cats - {"reference"} and not {c for c in cats - {"reference"} if not stores.kind_of_category(c)}
    for kind, names in stores.RANK.items():
        assert len(set(names)) == len(names), kind


def test_each_kind_ranks_its_own_stores_first():
    top = {k: [l["supplier"] for l in stores.ranked("part", k)] for k in stores.KINDS}
    assert top["fastener"][:2] == ["McMaster-Carr", "Bolt Depot"]
    assert top["bearing"][:2] == ["McMaster-Carr", "VXB"]
    assert top["motor"][:2] == ["Pololu", "ServoCity"]
    assert top["electronics"][:4] == ["DigiKey", "Mouser", "Adafruit", "SparkFun"]
    assert top["stock"][:2] == ["McMaster-Carr", "SendCutSend"]
    assert top["fpv"][:2] == ["GetFPV", "RaceDayQuads"]
    for k, names in top.items():
        assert len(names) == 5 == len(set(names)), k
        assert {"Amazon", "AliExpress"} & set(names), k  # a general store is always among the five
    assert "McMaster-Carr" not in top["electronics"] + top["fpv"]
    assert [l["supplier"] for l in stores.ranked("part", "unknown kind")] == list(stores.RANK[None][:5])
    every = [l["supplier"] for l in stores.ranked("part", "fpv", None)]
    assert every[:2] == ["GetFPV", "RaceDayQuads"] and sorted(every) == sorted(stores.NAMES)


def test_a_store_named_for_its_specialty_moves_up():
    assert [l["supplier"] for l in stores.ranked("2x4 lumber", "stock")][:2] == ["Home Depot", "McMaster-Carr"]
    assert stores.ranked("used servo", "motor")[0]["supplier"] == "eBay"
    assert stores.ranked("3 mm aluminum sheet", "stock")[0]["supplier"] == "SendCutSend"
    assert stores.ranked("2020 extrusion", "stock")[0]["supplier"] == "Misumi"
    assert stores.ranked("used 6061 plate", "stock")[0]["supplier"] == "SendCutSend"  # the kind's own first
    assert [l["supplier"] for l in stores.ranked("used 6061 plate", "stock")][:2] == ["SendCutSend", "eBay"]
    caster = [l["supplier"] for l in stores.ranked("Swivel plate caster, 50 mm wheel", "motor", None)]
    assert caster[0] == "Pololu" and caster.index("SendCutSend") > 5  # a word, not the store's trade
    assert [l["supplier"] for l in stores.ranked("2x4 lumber", "electronics")][0] == "DigiKey"


# -- source find --------------------------------------------------------------------------------

class _Host(Host):
    def design(self, project):
        return None

    def emit(self, event, data):
        pass


def find(tmp_path, monkeypatch, argv, entries=()):
    from anyshape.commands import source
    from anyshape.lib import catalog
    monkeypatch.setattr(catalog, "search", lambda q: list(entries), raising=False)
    monkeypatch.setattr(offers, "library", lambda: {"offers": {}, "alternates": {}, "meta": {}})
    Project(tmp_path, {"name": "t"}).save()
    out, err = [], []
    code = source.run(["find", *argv], Ctx(_Host(), str(tmp_path), False, out.append, err.append))
    links = [shlex.split(o)[1].split("=", 1)[1] for o in out if o.startswith("link ")]
    return code, out, err, links


def test_source_find_ranks_by_the_words_when_the_catalog_has_nothing(tmp_path, monkeypatch):
    assert find(tmp_path, monkeypatch, ["2207", "1750kv", "motor"])[3][:2] == ["GetFPV", "RaceDayQuads"]
    assert find(tmp_path, monkeypatch, ["M8x55", "hex", "bolt"])[3][:2] == ["McMaster-Carr", "Bolt Depot"]
    assert find(tmp_path, monkeypatch, ["608zz"])[3][0] == "McMaster-Carr"
    assert find(tmp_path, monkeypatch, ["6061", "round", "bar"])[3][:2] == ["McMaster-Carr", "SendCutSend"]
    assert find(tmp_path, monkeypatch, ["6061", "plate"])[3][0] == "SendCutSend"  # plate: cut to shape
    code, out, _, links = find(tmp_path, monkeypatch, ["jst_ph_6"])  # a harness key: the words a store knows
    assert links[0] == "DigiKey" and any("keywords=JST+PH+6+pin+connector" in o for o in out)


def test_source_find_takes_the_catalog_category_and_fpv_words_over_it(tmp_path, monkeypatch):
    servo = [{"key": "mg996r", "name": "MG996R metal gear servo", "category": "servo"}]
    assert find(tmp_path, monkeypatch, ["mg996r"], servo)[3][:2] == ["Pololu", "ServoCity"]
    esc = [{"key": "esc_30a", "name": "30 A brushless ESC", "category": "driver"}]
    code, out, _, links = find(tmp_path, monkeypatch, ["esc_30a"], esc)
    assert links[0] == "GetFPV" and any("q=30+A+brushless+ESC" in o for o in out)
    lipo = [{"key": "lipo_4s_1500", "name": "LiPo 4S 1500 mAh 100C", "category": "battery"}]
    assert find(tmp_path, monkeypatch, ["lipo_4s_1500"], lipo)[3][0] == "GetFPV"
    sla = [{"key": "sla_12v_18ah", "name": "Sealed lead acid battery 12 V 18 Ah", "category": "battery"}]
    assert find(tmp_path, monkeypatch, ["sla_12v_18ah"], sla)[3][0] == "DigiKey"
    mixed = [{"key": "a", "name": "A", "category": "fastener"}, {"key": "b", "name": "B", "category": "sensor"}]
    assert find(tmp_path, monkeypatch, ["xt60", "lead"], mixed)[3][0] == "GetFPV"  # no agreement: the words


def test_stores_already_offering_go_last(tmp_path, monkeypatch):
    names = [l["supplier"] for l in stores.ranked("xt30", "fpv", have=["getfpv", "Race Day Quads"])]
    assert names == ["AliExpress", "Amazon", "eBay", "GetFPV", "RaceDayQuads"]
    assert stores.ranked("m3", "fastener", have=["McMaster"])[0]["supplier"] == "Bolt Depot"
    xt30 = [{"key": "xt30", "name": "XT30 connector pair", "category": "connector"}]
    monkeypatch.setattr(offers, "book", lambda project: {"xt30": [{"supplier": "GetFPV", "price": 1.0}]})
    assert find(tmp_path, monkeypatch, ["xt30"], xt30)[3][0] == "RaceDayQuads"  # a second supplier
    assert find(tmp_path, monkeypatch, ["xt30", "pair"], xt30)[3][0] == "GetFPV"  # words: no key, no change


def test_source_find_kind_option_and_all(tmp_path, monkeypatch):
    code, _, _, links = find(tmp_path, monkeypatch, ["m3", "screw", "--kind", "raw stock"])
    assert code == 0 and links[:2] == ["McMaster-Carr", "SendCutSend"]
    assert find(tmp_path, monkeypatch, ["m3", "screw", "--kind=fpv"])[3][0] == "GetFPV"
    code, _, _, links = find(tmp_path, monkeypatch, ["m3", "screw", "--all"])
    assert code == 0 and links[:2] == ["McMaster-Carr", "Bolt Depot"] and len(links) == len(stores.NAMES)
    code, out, err, _ = find(tmp_path, monkeypatch, ["m3", "--kind", "bogus"])
    assert code == 2 and "fastener, bearing, motor, electronics, stock, fpv" in " ".join(out + err)
    assert find(tmp_path, monkeypatch, ["m3", "--kind"])[0] == 2
    assert find(tmp_path, monkeypatch, ["--kind", "fpv"])[0] == 2  # a kind and no query


@pytest.mark.parametrize("arg", ["", "x" * 10_000, "--", "-h", "../x", "nan", "é中\U0001f600", "a b/c d", "--all"])
def test_source_find_takes_hostile_words_and_kinds(arg, tmp_path, monkeypatch):
    for argv in ([arg], ["m3", arg], ["m3", "--kind", arg], [f"--kind={arg}", "m3"]):
        code, out, err, links = find(tmp_path, monkeypatch, argv)
        assert code in (0, 2) and len(" ".join(err)) < 2000, argv
        assert all(l.isascii() for l in out if l.startswith("link ")), argv
