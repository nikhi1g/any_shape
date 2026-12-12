"""Where a bought item's offers come from, in order of authority.

1. the project's `offers` (what `anyshape source add` records, or a person typed),
2. the offer written in code (`buy(..., price=, supplier=, pn=, url=, date=)`),
3. the library's `offers.json`, read from supplier listings on the date each carries.

The supplier's standing decides first (`suppliers.py`: major, specialist, maker, then general),
across all three; within one standing the first source that has an offer wins, and within that the
cheapest for the quantity needed. Offers are plain dicts inside this module so the library file can carry
`params` (which variant it is for) and `breaks` (quantity prices); `offers_for` returns
`anyshape.model.Offer` objects for everyone else.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import fields
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..model import Offer
from .suppliers import is_search, rank as _rank

LIBRARY = Path(__file__).with_name("offers.json")
_OFFER_FIELDS = {f.name for f in fields(Offer)}
_INLINE = ("supplier", "price", "pack", "pn", "url", "date", "kind", "ships_days", "note")
_KINDS = ("listing", "datasheet", "estimate", "measured", "computed")  # what `price_kind=` may say


@lru_cache(maxsize=1)
def library() -> dict:
    """`offers.json` as `{"offers": {key: [offer]}, "alternates": {key: [key]}}`. Read once."""
    try:
        data = json.loads(LIBRARY.read_text())
    except FileNotFoundError:
        data = {}
    return {"offers": data.get("offers", {}), "alternates": data.get("alternates", {}),
            "meta": data.get("meta", {})}


def norm(key: str) -> str:
    """Keys compare without case or punctuation: `608ZZ`, `608zz` and `608-zz` are one item."""
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


@lru_cache(maxsize=2048)
def canonical(key: str) -> str:
    """The catalog's own key for an alias (`"M3 screw"` -> `m3_shcs`); the key itself without one.
    Cached: a miss costs the catalog a fuzzy search for suggestions."""
    try:
        from ..lib import catalog
        return catalog.lookup(key)["key"]
    except Exception:  # no catalog yet, or not an entry of it
        return key


def coverage() -> tuple[list[str], list[str]]:
    """Catalog entries a person can buy: (those the library prices, directly or by an alternate,
    those it does not). Two empty lists when the catalog has not landed."""
    try:
        from ..lib import catalog
        keys = catalog.keys()
    except Exception:
        return [], []
    have, missing = [], []
    for k in keys:
        try:
            e = catalog.lookup(k)
        except Exception:
            continue
        if str(e.get("model", "")).startswith("refs:") or e.get("category") == "reference":
            continue
        priced = lib_offers(k) or any(lib_offers(a) for a in library()["alternates"].get(k, []))
        (have if priced else missing).append(k)
    return have, missing


def lib_offers(key: str) -> list[dict]:
    """The library's offers for a key: exactly, else by `norm`, else through the catalog's aliases."""
    book = library()["offers"]
    if key in book:
        return book[key]
    n = norm(key)
    hit = next((v for k, v in book.items() if norm(k) == n), None)
    if hit is None and canonical(key) != key:
        return lib_offers(canonical(key))
    return hit or []


def book(project: Any) -> dict:
    """The project's own offers, `{key: [offer]}`; empty when missing or hand-damaged."""
    b = project.data.get("offers") if project is not None else None
    return {k: v for k, v in b.items() if isinstance(v, list)} if isinstance(b, dict) else {}


def item_key(node: Any) -> str:
    """The name offers are filed under: the catalog key, else the definition, else the node name."""
    return node.key or node.definition or node.name


def _inline(node: Any) -> list[dict]:
    """The offer given in code: `meta["inline"]` from the evaluator, `meta["offer"]` from the
    catalog's stand-in, or flat in meta."""
    meta = node.meta or {}
    src = next((d for d in (meta.get("inline"), meta.get("offer"), meta)
                if isinstance(d, dict) and d.get("price") is not None), None)
    if src is None:
        return []
    o = {k: src[k] for k in _INLINE if src.get(k) not in (None, "")}
    o.setdefault("supplier", "")
    # what buy() does not know stays with the item's parameters or its metadata
    rest = [d for d in (src, meta, meta.get("params"), node.params) if isinstance(d, dict)]
    if why := next((d["note"] for d in rest if d.get("note")), None):
        o["note"] = str(why)
    said = next((v for v in (*(d.get("price_kind") for d in rest), src.get("kind")) if v in _KINDS), None)
    read = o.get("url") and o.get("date") and not is_search(o["url"])  # a results page is no listing
    o["kind"] = {"listing": "datasheet"}.get(said, said) if said else "datasheet" if read else "estimate"
    return [o]


def _same(a: Any, b: Any) -> bool:
    try:
        return float(a) == float(b)  # 10, 10.0 and "10" are one length
    except (TypeError, ValueError):
        return str(a).lower() == str(b).lower()


def _matches(offer: dict, params: dict) -> bool:
    want = offer.get("params") or {}
    return all(k in params and _same(params[k], v) for k, v in want.items())


def _sound(o: Any) -> bool:
    """A hand-edited offer with a price that is not a number, or a pack under one, is skipped."""
    try:
        return isinstance(o, dict) and float(o["price"]) >= 0 and int(o.get("pack") or 1) >= 1
    except (KeyError, TypeError, ValueError):
        return False


def _specific(offers: list[dict], params: dict) -> list[dict]:
    """Offers whose `params` agree with the node's, most specific first."""
    hit = [o for o in offers if _sound(o) and _matches(o, params)]
    if not hit:
        return []
    top = max(len(o.get("params") or {}) for o in hit)
    return [o for o in hit if len(o.get("params") or {}) == top]


def sources(design: Any, node: Any) -> list[tuple[str, list[dict]]]:
    """Every source with its matching offers, in order of authority. Empty sources are kept."""
    key = item_key(node)
    project = getattr(design, "project", None)
    mine = book(project).get(key, [])
    params = node.params or {}
    return [("project", _specific(mine, params)),
            ("code", _inline(node)),
            ("library", _specific(lib_offers(key), params))]


def alternates(design: Any, key: str) -> list[str]:
    """Keys that may stand in for `key`: the project's `settings.bom.alternates`, then the library's."""
    project = getattr(design, "project", None)
    mine = project.setting("bom.alternates", {}) if project is not None else {}
    mine = mine.get(key, []) if isinstance(mine, dict) else []
    mine = mine if isinstance(mine, list) else []
    lib = library()["alternates"]
    theirs = lib.get(key) or next((v for k, v in lib.items() if norm(k) == norm(key)), None)
    if theirs is None:
        theirs = lib.get(canonical(key), [])
    return list(dict.fromkeys([*mine, *theirs]))


def pack_price(offer: dict, packs: int) -> float:
    """Price of one pack when buying `packs` of them: the best quantity break reached, else `price`."""
    price = float(offer["price"])
    for min_packs, p in offer.get("breaks") or ():
        if packs >= min_packs:
            price = min(price, float(p))
    return price


def cost(offer: dict, qty: int) -> dict:
    """What buying `qty` units through `offer` takes: whole packs, the pack price reached, the total."""
    pack = max(int(offer.get("pack") or 1), 1)
    packs = math.ceil(qty / pack) if qty > 0 else 0
    each = pack_price(offer, packs)
    return {"pack": pack, "packs": packs, "pack_usd": each, "ext_usd": round(packs * each, 2),
            "unit_usd": each / pack}


def _standing_key(o: dict, project: Any, by: date | None) -> tuple:
    """(standing, late): what is settled before price. An offer without `ships_days` is not known to
    be late."""
    late = by is not None and _days(o) is not None and date.today().toordinal() + _days(o) > by.toordinal()
    return _rank(o, project), late


def best(offers: list[dict], qty: int, by: date | None = None, project: Any = None) -> dict | None:
    """The offer of the supplier with the best standing; within one standing those that arrive by `by`
    first, then the cheapest for `qty`, then the most recently read. None when there is none, or the
    project excludes every supplier."""
    priced = [o for o in offers if o.get("price") is not None and _rank(o, project) is not None]
    return min(priced, key=lambda o: (*_standing_key(o, project, by), cost(o, qty)["ext_usd"],
                                      _neg_date(o.get("date"))), default=None)


def choose(srcs: list[tuple[str, list[dict]]], qty: int, by: date | None = None,
           project: Any = None) -> tuple[dict, str, list[dict]] | None:
    """(the offer to buy, its source, that source's offers of the same standing) over every source, in
    order of authority; a better standing in a later source wins over an earlier one."""
    picks = [(o, name, found) for name, found in srcs if (o := best(found, qty, by, project)) is not None]
    if not picks:
        return None
    o, name, found = min(picks, key=lambda p: _standing_key(p[0], project, by))  # ties keep the order of authority
    top = _rank(o, project)
    return o, name, [x for x in found if x.get("price") is not None and _rank(x, project) == top]


def _days(o: dict) -> int | None:
    try:
        return int(o["ships_days"]) if o.get("ships_days") is not None else None
    except (TypeError, ValueError):
        return None


def _neg_date(d: str | None) -> int:
    try:
        return -date.fromisoformat(d).toordinal()
    except (TypeError, ValueError):
        return 0


def to_offer(o: dict) -> Offer:
    return Offer(**{k: v for k, v in o.items() if k in _OFFER_FIELDS})


def offers_for(design: Any, node: Any) -> list[Offer]:
    """Every offer for a node, from all three sources in order of authority."""
    return [to_offer(o) for _, offers in sources(design, node) for o in offers]


def remove(project: Any, key: str, supplier: str = "", pn: str = "") -> int:
    """Drop the project's offers for `key`, or only one supplier's (and part number's). Saved, so
    `anyshape undo` brings them back. Returns how many were removed."""
    book = project.data.get("offers")
    if not isinstance(book, dict):
        return 0
    old = book.get(key, [])
    old = old if isinstance(old, list) else []
    kept = [o for o in old if not isinstance(o, dict)  # a damaged entry is not this command's to drop
            or (supplier and str(o.get("supplier", "")).lower() != supplier.lower())
            or (pn and o.get("pn", "") != pn)]
    if len(kept) == len(old):
        return 0
    if kept:
        book[key] = kept
    else:
        book.pop(key, None)
    project.save()
    return len(old) - len(kept)


def add(project: Any, key: str, offer: Offer | dict) -> dict:
    """Record an offer in the project file under `key` and save it.

    An offer from the same supplier with the same part number (and variant) replaces the old one,
    so reading a listing again updates its price and date. Returns the stored dict.
    """
    o = offer.to_dict() if isinstance(offer, Offer) else {k: v for k, v in offer.items() if v not in (None, "")}
    if not o.get("supplier") or o.get("price") is None:
        raise ValueError("an offer needs a supplier and a price")
    o["price"] = float(o["price"])
    if float(o["price"]) < 0:
        raise ValueError("price must not be negative")
    o["pack"] = max(int(o.get("pack") or 1), 1)
    o.setdefault("date", date.today().isoformat())
    date.fromisoformat(o["date"])  # raises ValueError on a malformed date
    if not isinstance(project.data.get("offers"), dict):  # hand-damaged: start a fresh book (undo restores)
        project.data["offers"] = {}
    book = project.data["offers"]
    if not isinstance(book.get(key, []), list):
        book[key] = []
    same = (o["supplier"].lower(), o.get("pn", ""), json.dumps(o.get("params") or {}, sort_keys=True))
    kept = [x for x in book.get(key, []) if not isinstance(x, dict)  # a damaged entry stays as it was
            or (str(x.get("supplier", "")).lower(), x.get("pn", ""),
                json.dumps(x.get("params") or {}, sort_keys=True)) != same]
    book[key] = [*kept, o]
    project.save()
    return o
