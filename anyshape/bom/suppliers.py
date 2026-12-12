"""Who sells it, and how far down the list to go for them: the standing of a supplier.

`suppliers.json` names each supplier with its web domains, country, standing and one line of why:
`major` (large general stores and component distributors), `specialist` (established trade shops),
`maker` (the manufacturer's own store), `general` (everything else). One the table does not name is
`general`. A project moves or bars a supplier, by name or domain, in its own `anyshape.json`:
`settings.bom.suppliers = {"eBay": "specialist", "example.com": "exclude"}`.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

TABLE = Path(__file__).with_name("suppliers.json")
STANDINGS = ("major", "specialist", "maker", "general")  # the order they are bought from
EXCLUDE = "exclude"
OWNED = -1  # an offer at no cost (owned, or comes with another item) goes before any purchase


def _flat(name: Any) -> str:
    """`McMaster-Carr`, `mcmaster carr`: one name. What follows a comma or a bracket is the seller
    on a marketplace (`eBay, teamxi`), not the store."""
    return re.sub(r"[^a-z0-9]", "", re.split(r"[,(]", str(name or "").lower(), maxsplit=1)[0])


def domain(url: Any) -> str:
    try:
        host = (urlsplit(str(url or "")).hostname or "").lower()
    except ValueError:  # a malformed link names no store
        return ""
    return host.removeprefix("www.")


def is_search(url: Any) -> bool:
    """The link opens a store's search results, so no one listing was read there."""
    return bool(re.search(r"/(s|search|sch|searchquery|catalogsearch)(/|\?|\.|$)|[?&](k|_nkw|keywords?|searchquery)=",
                          str(url or "").lower()))


@lru_cache(maxsize=1)
def table() -> tuple[dict, dict]:
    """(domain -> supplier, flat name -> supplier) from `suppliers.json`. Read once."""
    rows = json.loads(TABLE.read_text())["suppliers"]
    return ({d: r for r in rows for d in r["domains"]}, {_flat(r["name"]): r for r in rows})


def _parents(host: str) -> list[str]:
    """`us.misumi-ec.com` is also `misumi-ec.com`."""
    parts = host.split(".")
    return [".".join(parts[i:]) for i in range(len(parts) - 1)]


def find(name: Any, url: Any = "") -> dict | None:
    """The table's row for an offer: by the link's domain, since that is where the money goes, else
    by the name."""
    by_domain, by_name = table()
    return next((by_domain[d] for d in _parents(domain(url)) if d in by_domain), None) or by_name.get(_flat(name))


def opinions(project: Any) -> dict:
    """The project's own standings `{name or domain: standing}`; {} without any."""
    got = project.setting("bom.suppliers", {}) if project is not None else {}
    return got if isinstance(got, dict) else {}


def standing(offer: dict, project: Any = None) -> str:
    """`major`, `specialist`, `maker`, `general` or `exclude` for an offer: the project's opinion of
    its supplier, else the table's, else `general`."""
    name, url = offer.get("supplier"), offer.get("url")
    row = find(name, url)
    said = opinions(project)
    if said:
        names = {_flat(name), _flat(row["name"]) if row else ""} - {""}
        hosts = {*_parents(domain(url)), *(row["domains"] if row else ())}
        for k, v in said.items():
            if (str(k).lower().removeprefix("www.") in hosts or _flat(k) in names) and v in (*STANDINGS, EXCLUDE):
                return v
    return row["standing"] if row else "general"


def rank(offer: dict, project: Any = None) -> int | None:
    """Where an offer stands in the order of buying: lower is sooner, None is barred by the project."""
    s = standing(offer, project)
    if s == EXCLUDE:
        return None
    return OWNED if not float(offer.get("price") or 0) else STANDINGS.index(s)
