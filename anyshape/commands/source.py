"""`anyshape source find QUERY | add KEY --supplier S --price X [...] | list [KEY] | rm KEY [KEY ...]`.

find: catalog entries and library offers that match, then search links on the stores that sell
that kind of part, best first. No network call: a person reads a listing and records it with `add`.
"""
from __future__ import annotations

from datetime import date

HELP = "find parts to buy, record an offer (supplier, part number, price, link, date), list offers"
USAGE = ("anyshape source find QUERY [--all] [--kind fastener|bearing|motor|electronics|stock|fpv] | add KEY --supplier S --price X [--pn P --url U --date D --pack N "
         "--kind listing|estimate (listing is kept as kind datasheet: the seller's own figure) --ships DAYS --note T --params k=v,k=v --breaks PACKS:USD,... --stock MM] | list [KEY|--missing] | rm KEY [KEY ...] [--supplier S --pn P]")
_ADD = {"--supplier": "supplier", "--price": "price", "--pn": "pn", "--url": "url", "--date": "date",
        "--pack": "pack", "--kind": "kind", "--ships": "ships_days", "--note": "note", "--params": "params",
        "--breaks": "breaks", "--stock": "stock_mm"}


def run(argv: list[str], ctx) -> int:
    if "--json" in argv:  # the global flag, typed after the verb
        ctx.json, argv = True, [a for a in argv if a != "--json"]
    if not argv or argv[0] not in ("find", "add", "list", "rm"):
        return ctx.fail("usage", "source needs find, add, list or rm", USAGE, status=2)
    verb, rest = argv[0], argv[1:]
    if verb == "find":
        return _find_args(rest, ctx)
    if verb == "list":
        return _list(rest, ctx)
    if verb == "rm":
        return _rm(rest, ctx)
    return _add(rest, ctx)


def _find_args(rest: list[str], ctx) -> int:
    from ..bom import stores
    words, want, i = [], None, 0
    while i < len(rest):
        a = rest[i]
        if a == "--kind" or a.startswith("--kind="):
            given = a.split("=", 1)[1] if "=" in a else (rest[i + 1] if i + 1 < len(rest) else "")
            i += 1 if "=" in a else 2
            want = stores.kind(given)
            if want is None:
                return ctx.fail("usage", f"kind {given[:40] or '(none)'} is not one of {', '.join(stores.KINDS)}",
                                "anyshape source find QUERY --kind KIND", status=2)
        else:
            if a != "--all":
                words.append(a)
            i += 1
    return _find(" ".join(words), ctx, every="--all" in rest, want=want)


def _find(query: str, ctx, every: bool = False, want: str | None = None) -> int:
    """Catalog entries and library offers that match, then five search links (`--all`: every store),
    best store for the part's kind first. The links search for the catalog entry's name when the
    query is its key. The kind is `want`, else `stores.part_kind` of the entry's category when the
    query names it or the best matches agree, and of the words."""
    from ..bom import offers, search, stores
    if not query.strip():
        return ctx.fail("usage", "find needs a query", USAGE, status=2)
    lib = offers.library()["offers"]
    words = query.lower().split()
    try:
        from ..lib import catalog
        found = catalog.search(query)
    except (ImportError, AttributeError):  # the catalog has not landed, or lacks search
        found = None
        ctx.row("info", msg="catalog not available; library offers and links only")
    seen = set()
    say, category, exact = query, None, False
    if found:  # the query names an entry, or the best matches agree on a category
        top = found[0]
        exact = offers.norm(top.get("key", "")) == offers.norm(query)
        if exact:
            say = top.get("name") or query
        if exact or len({e.get("category") for e in found[:3]}) == 1:
            category = top.get("category")
    h = None if found and exact else search.harness_words(query)
    if h:  # a harness key (jst_ph_6, ptc_fuse): the words a supplier knows it by
        say, category = h
    for e in (found or [])[:10]:
        k = e.get("key")
        seen.add(k)
        mine = offers.lib_offers(k)
        best = offers.best(mine, 1)
        seen.add(offers.norm(k))
        ctx.row("match", key=k, name=e.get("name"), cat=e.get("category"),
                offers=len(mine), usd=best and offers.cost(best, 1)["ext_usd"], pack=_pack(best))
    for k, offs in lib.items():
        hay = " ".join([k, *(o.get("note", "") + " " + o.get("pn", "") for o in offs)]).lower()
        if offers.norm(k) not in seen and all(w in hay for w in words):
            best = offers.best(offs, 1)
            ctx.row("match", key=k, offers=len(offs), usd=best and offers.cost(best, 1)["ext_usd"], pack=_pack(best))
    have = ()
    if found and exact:  # the stores that already offer it go last: the links are for another
        k = found[0].get("key", "")
        have = [o.get("supplier") for o in offers.lib_offers(k) + offers.book(_project(ctx)).get(k, [])]
    for link in stores.ranked(say, want or stores.part_kind(say, category), None if every else 5, have):
        ctx.row("link", supplier=link["supplier"], cat=link["cat"], url=link["url"])
    return 0


def _project(ctx):
    """The project when there is one: `find` also runs outside a project."""
    try:
        return ctx.project
    except Exception:  # ProjectError: no anyshape.json above the folder
        return None


def _pack(offer: dict | None) -> int | None:
    """How many the cheapest offer's price buys, when more than one."""
    n = int((offer or {}).get("pack") or 1)
    return n if n > 1 else None


def _opts(rest: list[str], allowed: dict) -> tuple[dict, str]:
    """`--flag value` and `--flag=value` pairs after the KEY; ({}, error) on a bad flag."""
    o, i = {}, 1
    while i < len(rest):
        flag = rest[i].split("=", 1)
        name = allowed.get(flag[0])
        if name is None:
            return {}, f"unknown option {flag[0]}"
        if len(flag) == 2:
            o[name], i = flag[1], i + 1
        elif i + 1 < len(rest):
            o[name], i = rest[i + 1], i + 2
        else:
            return {}, f"{flag[0]} needs a value"
    return o, ""


def _rm(rest: list[str], ctx) -> int:
    from ..bom import offers
    keys = [a for a in rest[:next((i for i, a in enumerate(rest) if a.startswith("--")), len(rest))]]
    if not keys:
        return ctx.fail("usage", "rm needs a KEY", USAGE, status=2)
    o, err = _opts(rest[len(keys) - 1:], {"--supplier": "supplier", "--pn": "pn"})
    if err:
        return ctx.fail("usage", err, USAGE, status=2)
    total = 0
    for key in keys:
        n = offers.remove(ctx.project, key, o.get("supplier", ""), o.get("pn", ""))
        ctx.row("removed", key=key, offers=n)
        total += n
    if total:
        ctx.emit("scene", {})
    return 0


def _add(rest: list[str], ctx) -> int:
    from ..bom import offers
    if not rest or rest[0].startswith("--"):
        return ctx.fail("usage", "add needs a KEY", USAGE, status=2)
    key = rest[0]
    o, err = _opts(rest, _ADD)
    if err:
        return ctx.fail("usage", err, USAGE, status=2)
    if "params" in o:
        try:
            o["params"] = dict(kv.split("=", 1) for kv in o["params"].split(",") if kv)
        except ValueError:
            return ctx.fail("usage", "params are k=v,k=v", USAGE, status=2)
    try:
        o["price"] = float(str(o.get("price", "")).lstrip("$"))
        for k in ("pack", "ships_days"):
            if k in o:
                o[k] = int(o[k])
        if "stock_mm" in o:
            o["stock_mm"] = float(o["stock_mm"])
        if "breaks" in o:  # 10:12.6,100:11.2 -> [[10, 12.6], [100, 11.2]]: from that many packs, that price each
            o["breaks"] = sorted([int(a), float(b.lstrip("$"))] for a, b in (x.split(":") for x in o["breaks"].split(",") if x))
    except ValueError:
        return ctx.fail("usage", "price, ships, stock and breaks must be numbers; pack a whole number", USAGE, status=2)
    if not 1 <= o.get("pack", 1) <= 1_000_000:
        return ctx.fail("bad_offer", f"pack {o['pack']} is not a count from 1", "how many the price buys", status=2)
    if "url" in o and not str(o["url"]).lower().startswith(("http://", "https://")):
        return ctx.fail("bad_offer", f"url {o['url']} is not an http or https link", "the listing's address", status=2)
    # Read on the listing itself is `--kind listing` (stored as datasheet); anything else, such as a
    # price seen in search results, stays an estimate.
    o["kind"] = {"listing": "datasheet"}.get(o.get("kind", "estimate"), o.get("kind", "estimate"))
    if o["kind"] not in ("datasheet", "estimate", "measured", "computed"):
        return ctx.fail("usage", f"kind {o['kind']} is not listing or estimate", USAGE, status=2)
    if "date" in o:  # the day the price was read: a real day, not one to come
        try:
            read = date.fromisoformat(str(o["date"]))
        except ValueError:
            read = None
        if read is None or read > date.today():
            return ctx.fail("bad_offer", f"date {o['date']} is not a past day",
                            "the date the price was read, YYYY-MM-DD", status=2)
    try:
        stored = offers.add(ctx.project, key, o)
    except ValueError as e:
        return ctx.fail("bad_offer", str(e), USAGE, status=2)
    ctx.row("offer", key=key, **_show(stored, ctx.project))
    _unused(key, ctx)
    ctx.emit("scene", {})
    return 0


def _unused(key: str, ctx) -> None:
    """A warn row when no line of the bill is filed under `key` (a typo stores an offer nothing
    reads), naming the nearest keys that are."""
    from difflib import get_close_matches
    from ..bom import offers, rollup
    try:
        lines = rollup(ctx.design())["lines"]
    except Exception:  # the design does not build: the offer is stored, there is nothing to compare
        return
    keys = sorted({l["key"] for l in lines if l["kind"] != "made"})
    if any(offers.norm(k) == offers.norm(key) or offers.norm(offers.canonical(k)) == offers.norm(key) for k in keys):
        return
    near = get_close_matches(key, keys, n=3, cutoff=0.5)
    ctx.row("warn", msg=f"no line of the bill is filed under {key}; the offer is kept for when one is",
            hint=("nearest: " + ", ".join(near)) if near else "`anyshape bom` lists the keys")


def _list(rest: list[str], ctx) -> int:
    if rest == ["--missing"]:  # the library's gaps: catalog entries without a recorded offer
        from ..bom import offers
        have, missing = offers.coverage()
        for k in missing:
            ctx.row("missing", key=k)
        ctx.row("coverage", priced=len(have), of=len(have) + len(missing))
        return 0
    from ..bom import offers as _o
    book = _o.book(ctx.project)
    keys = [k for k in book if not rest or k in rest]
    for k in keys:
        for o in book[k]:
            ctx.row("offer", key=k, **_show(o, ctx.project))
    shown = set(keys)
    for k in rest:  # a named key: the library's offers too, below the project's own, which win
        from ..bom import offers
        lib = offers.lib_offers(k)
        for o in lib:
            ctx.row("offer", key=k, src="library", **_show(o, ctx.project))
        if lib:
            shown.add(k)
    if not shown:
        ctx.row("info", msg="no offers recorded in this project" + (f" or the library for {rest[0]}" if rest else ""))
    return 0


def _show(o: dict, project=None) -> dict:
    from ..bom import suppliers
    return {"supplier": o.get("supplier"), "standing": suppliers.standing(o, project), "price": o.get("price"), "pack": o.get("pack"),
            "pn": o.get("pn") or None, "params": o.get("params") or None, "breaks": o.get("breaks"),
            "stock_mm": o.get("stock_mm"), "date": o.get("date"),
            "kind": o.get("kind"),
            "url": o.get("url") or None}
