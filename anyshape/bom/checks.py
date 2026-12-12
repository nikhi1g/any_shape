"""Checks over the bill of materials, registered with `anyshape check` by dotted name.

`budget`: the total against `budget_usd`. `sourcing`: every bought line has an offer, a link, a
price read within `settings.bom.stale_days` (30), more than one supplier, and arrives by
`settings.bom.needed_by` when that is set, is not bought in a pack ten times what it needs, and is
not left to a general shop (`sourcing.general`; `docs/sourcing.md`). A
line priced at zero (owned, or comes with another item) has nothing to buy and is skipped.
`sourcing` also runs `bonds`: a part added with `bond=` names a known adhesive, shares a face with
its partner, and is of a material the adhesive holds (`bond.kind`, `bond.none`, `bond.material`).
"""
from __future__ import annotations

import shlex
from datetime import date
from typing import Any

from ..model import Finding
from . import rollup, suppliers


def budget(design: Any) -> list[Finding]:
    """Sum every line of the bill of materials (made parts by the fab estimate, bought items by their best offer in whole packs, plus shipping and tax when set) and compare the total with budget_usd."""
    r = rollup(design)
    t = r["totals"]
    out: list[Finding] = []
    if t["budget_usd"] is None:
        return [Finding("info", "budget.none", msg=f"no budget set; total {t['total_usd']:.2f} USD",
                        value=t["total_usd"], unit="USD", hint="set budget_usd in anyshape.json")]
    kind = "datasheet" if t["estimate_usd"] == 0 else "estimate"
    lower = " at least" if t["unknown"] else ""
    if t["over"]:
        out.append(Finding("error", "budget.over", value=t["total_usd"], limit=float(t["budget_usd"]), unit="USD",
                           kind=kind, msg=f"total is{lower} {t['total_usd']:.2f} USD, "
                                          f"{-t['left_usd']:.2f} over the budget",
                           hint=_dearest(r["lines"])))
    else:
        out.append(Finding("info", "budget.ok", value=t["total_usd"], limit=float(t["budget_usd"]), unit="USD",
                           kind=kind, msg=f"total{lower} {t['total_usd']:.2f} USD, {t['left_usd']:.2f} left"))
    if t["unknown"]:
        out.append(Finding("warn", "budget.unknown", value=float(t["unknown"]), unit="lines",
                           msg=f"{t['unknown']} lines have no price, so the total is a lower bound",
                           hint="`anyshape bom` lists them; `anyshape source add` prices them"))
    if t["shipping_usd"] is None or t["tax_usd"] is None:
        missing = " and ".join(k for k in ("shipping", "tax") if t[f"{k}_usd"] is None)
        out.append(Finding("info", "budget.extras", msg=f"{missing} not included",
                           hint="set settings.bom.shipping_usd and settings.bom.tax_rate"))
    return out


def sourcing(design: Any) -> list[Finding]:
    """For every bought line, require an offer with a link, read within stale_days, from more than one supplier, arriving by needed_by, and from a supplier better than a general shop."""
    from . import number
    stale = int(number(_setting(design, "stale_days"), 30))
    today = date.today()
    out: list[Finding] = []
    needed = _setting(design, "needed_by")
    if needed:
        try:
            date.fromisoformat(str(needed))
        except ValueError:
            out.append(Finding("warn", "sourcing.bad_date", msg=f"settings.bom.needed_by {needed!r} is not a date",
                               hint="write it as YYYY-MM-DD"))
    for who, said in suppliers.opinions(getattr(design, "project", None)).items():
        if said not in (*suppliers.STANDINGS, suppliers.EXCLUDE):
            out.append(Finding("warn", "sourcing.bad_standing", msg=f"settings.bom.suppliers: {who} is {said!r}",
                               hint=f"one of {', '.join(suppliers.STANDINGS)}, {suppliers.EXCLUDE}"))
    estimates: list = []  # (path, key, query, name): many such lines read as one finding each kind
    singles: list = []
    big: list = []  # packs ten times what is needed, costing 5 USD or more
    for l in rollup(design)["lines"]:
        if l["kind"] == "made" or l.get("unit_usd") == 0:  # made, owned, or comes with another item
            continue
        path = next((p for p in l["paths"] if p), l.get("wired") or "")
        what = l["key"]
        q, k = shlex.quote(l.get("query") or what), shlex.quote(what)
        if l["status"] == "unknown":
            barred = l.get("offers") and l.get("basis", "").split(":")[0]  # offers, none of them allowed
            out.append(Finding("warn", "sourcing.no_offer", path, f"{what}: {barred or 'no offer'}",
                               hint=f"`anyshape source find {q}`, then `anyshape source add {k} ...`"))
            continue
        if l.get("alternate"):
            out.append(Finding("info", "sourcing.alternate", path,
                               f"{what}: priced by its alternate {l['alternate']}",
                               hint=f"confirm the alternate fits, or `anyshape source add {k} ...`"))
        if l.get("standing") == "general":
            shop = l.get("supplier") or "a shop it does not name"
            when = f"on {l['date']}" if l.get("date") else "on no recorded date"
            out.append(Finding("warn", "sourcing.general", path,
                               f"{what}: bought from {shop}, a general shop; no better supplier was found {when}",
                               hint=f"`anyshape source find {q}`, then `anyshape source add {k} ...`; trust the "
                                    "shop in settings.bom.suppliers, or name an equivalent in settings.bom.alternates"))
        if not l.get("url"):
            out.append(Finding("warn", "sourcing.no_link", path, f"{what}: the offer has no link",
                               hint=f"`anyshape source add {k} --url URL ...`"))
        try:
            age = (today - date.fromisoformat(l.get("date") or "")).days
        except ValueError:
            out.append(Finding("warn", "sourcing.undated", path, f"{what}: the price has no date it was read"))
        else:
            if age > stale:
                out.append(Finding("warn", "sourcing.stale", path, f"{what}: price read {age} days ago",
                                   value=float(age), limit=float(stale), unit="days",
                                   hint="read the listing again and `source add` it"))
        name = next((p for p in l["paths"] if p), "") or what  # a harness item by its key
        if l.get("price_kind") != "datasheet":
            estimates.append((path, what, q, name))
        if l["suppliers"] <= 1:
            singles.append((path, what, q, name))
        if (l.get("pack") or 1) >= 10 * max(l["qty"], 1) and (l.get("ext_usd") or 0) >= 5 and l.get("unit") != "bar":
            big.append((path, what, q, f"{name} ({l['pack'] * l.get('packs', 1)} for {l['qty']}, {l['ext_usd']:.2f} USD)"))
        if l.get("late"):
            out.append(Finding("warn", "sourcing.late", path,
                               f"{what}: arrives {l['arrives']}, after {_setting(design, 'needed_by')}",
                               value=float(l["ships_days"]), unit="days",
                               hint="pick a faster supplier or move settings.bom.needed_by"))
    out += _many("sourcing.estimate", estimates, "the price is an estimate", "priced by an estimate",
                 "read a real listing, then `anyshape source add {k} ...`", kind="estimate")
    out += _many("sourcing.single", singles, "one supplier only", "from one supplier only",
                 "`anyshape source find {q}` for a second")
    out += _many("sourcing.pack", big, "bought in a pack ten times what is needed",
                 "bought in packs ten times what is needed",
                 "`anyshape source find {q}` for a smaller pack, if the spares are not wanted")
    return out + bonds(design)


def bonds(design: Any) -> list[Finding]:
    """For every part added with bond=, require a known adhesive and a face it shares with its partner."""
    root = getattr(design, "root", None)
    if root is None or not any((getattr(n, "meta", None) or {}).get("bond") for n in root.walk()):
        return []
    from .adhesive import BONDS, GAP, joints, unsuited
    out: list[Finding] = [Finding("warn", "bond.assembly", n.path, f"{n.path} is an assembly: bond= on it glues nothing",
                                  hint="put bond= on the add() of the part that is glued")
                          for n in root.walk() if n.kind == "assembly" and (n.meta or {}).get("bond")]
    good = []
    for j in joints(design):
        if j["bond"] not in BONDS:
            out.append(Finding("error", "bond.kind", j["a"], f"{j['a']}: bond {j['bond']!r} is not a known adhesive",
                               hint=f"bond= one of {', '.join(sorted(BONDS))}"))
        elif j["area_mm2"] <= 0:
            other = j["b"] or (f"none of {', '.join(j['names'])}" if j.get("names") else "nothing")
            out.append(Finding("error", "bond.none", j["a"],
                               f"{j['a']} is bonded with {j['bond']} but touches {other}: no face within the "
                               f"{GAP[j['bond']]:g} mm gap it fills", 0.0, unit="mm2",
                               hint="move it onto its partner until their faces meet, or drop bond="))
        else:
            good.append(j)
            for p in dict.fromkeys((j["a"], j["b"])):
                why = unsuited(j["bond"], getattr(design.node(p), "material", None))
                if why:
                    out.append(Finding("warn", "bond.material", j["a"], f"{j['a']} to {j['b']}: {why}, "
                                                                        "by the general selection rule",
                                       kind="estimate", hint="glue with another adhesive (bond=\"epoxy\"), prime "
                                                             "the surface, or fasten the parts instead"))
    if good:
        mm2 = sum(j["area_mm2"] for j in good)
        out.append(Finding("info", "bond.ok", "", f"{len(good)} bonded joint{'s' * (len(good) != 1)}, "
                                                  f"{mm2:.0f} mm2 of contact computed from the model",
                           round(mm2, 3), unit="mm2"))
    return out


def _many(code: str, rows: list, one: str, many: str, hint: str, kind: str | None = None) -> list[Finding]:
    """One info finding for one line; for several, one finding that names them, so a long bill of
    materials does not bury the warnings under a line of info each."""
    if not rows:
        return []
    kw = {"kind": kind} if kind else {}
    if len(rows) == 1:
        path, what, q, name = rows[0]
        said = name if code == "sourcing.pack" else what  # the pack finding's name carries its numbers
        return [Finding("info", code, path, f"{said}: {one}", hint=hint.format(k=shlex.quote(what), q=q), **kw)]
    names = [r[3] for r in rows]
    shown = ", ".join(names[:8]) + (f" and {len(names) - 8} more" if len(names) > 8 else "")
    return [Finding("info", code, "", f"{len(rows)} lines {many}: {shown}", value=float(len(rows)), unit="lines",
                    hint=hint.format(k="KEY", q="QUERY") + "; `anyshape bom` lists them", **kw)]


def _setting(design: Any, key: str, default: Any = None) -> Any:
    project = getattr(design, "project", None)
    return project.setting(f"bom.{key}", default) if project is not None else default


def _name(line: dict) -> str:
    """A bill line by its part, or a fastener a hole implies by its key and that part."""
    if line.get("implied") and line["paths"][0]:
        return f"{line['key']} for {line['paths'][0]}"
    return line["paths"][0] or line["key"]


def _dearest(lines: list[dict], n: int = 3) -> str:
    """The lines that cost most, named, so the next edit is obvious."""
    top = sorted((l for l in lines if l.get("ext_usd")), key=lambda l: -l["ext_usd"])[:n]
    names = ", ".join(f"{_name(l)} {l['ext_usd']:.2f}" for l in top)
    return f"dearest: {names}; swap one or raise the budget" if names else "raise the budget"
