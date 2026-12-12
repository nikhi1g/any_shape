"""`rules`: the flying rules a person must confirm, for a design tagged aircraft.

A node whose metadata `tags` holds "aircraft" (`@assembly(tags=("aircraft",))`, or `tags=` on
`Assembly.add`) is an aircraft. Its take-off mass is its own roll-up (battery and loose items in,
reference objects out), so a ground station beside it does not count. For each aircraft and each
jurisdiction on file, one warning per rule: the take-off mass class, registration, remote
identification and flight over people. Each says what its source says for that mass class, with the
source and the date it was read, for a person to confirm before the first flight. None says that a
flight is legal. A design with no aircraft gets nothing, for the cost of one walk of the tree.

The rules are those of docs/research/rules_drones.md (US only), each read as a search excerpt; the
regulations' own text was not read, so every finding is an estimate.
"""
from __future__ import annotations

import re

from ..model import Finding

TAG = "aircraft"
KIND_ORDER = ("measured", "computed", "datasheet", "estimate")  # strongest first, as core.measure
NEAR = 0.10  # a modeled mass within 10 % of a line is too close to call before weighing (estimate)
_RID_PART = re.compile(r"remote[ _-]?id|dronetag|cube[ _-]?id")

# key -> (label, url, how and when it was read), as docs/research/rules_drones.md gives them.
SOURCES = {
    "aim": ("FAA AIM 11-2", "https://www.faa.gov/air_traffic/publications/atpubs/aim_html/chap11_section_2.html",
            "search excerpt read 2026-12-12"),
    "rid": ("FAA Remote ID", "https://www.faa.gov/uas/getting%5Fstarted/remote%5Fid",
            "search excerpt read 2026-12-12"),
    "ieee": ("IEEE Spectrum on the FAA rules", "https://spectrum.ieee.org/amp/faa-drone-rules-what-recreational-and-"
             "commercial-pilots-need-to-know-2652903968", "as reported in 2021, search excerpt read 2026-12-12"),
}

# Jurisdiction -> its mass line in grams as its source states it, and per rule (source, text by mass
# class): "light" at or under the line, "heavy" over it, "open" when the model cannot tell, "any"
# for every class. US: "over 250 g (0.55 lb)" (AIM 11-2); 0.55 lb is 249.5 g (computed), inside
# NEAR of 250 g, so a mass that close is reported open.
RULES = {
    "US (FAA)": {
        "line": ("aim", 250.0),
        "registration": ("aim", {
            "light": "recreational flight needs no registration at 250 g or under; any non-recreational flight "
                     "(Part 107) needs it at any mass",
            "heavy": "a drone over 250 g (0.55 lb) is registered, recreational or not",
            "open": "a recreational drone over 250 g (0.55 lb) is registered, and under Part 107 every drone is, "
                    "at any mass",
        }),
        "remote_id": ("rid", {
            "light": "unregistered recreational flight at 250 g or under needs no Remote ID; Part 107 flight "
                     "registers the drone at any mass, and a registered drone broadcasts Remote ID",
            "heavy": "a drone that must be registered broadcasts Remote ID, built in or from a broadcast module "
                     "with its own serial number; without it, flight only inside an FAA-Recognized "
                     "Identification Area, within visual line of sight",
            "open": "a drone that must be registered broadcasts Remote ID; without it, flight only inside an "
                    "FAA-Recognized Identification Area, within visual line of sight",
        }),
        "over_people": ("ieee", {
            "any": "flight over people falls in one of four categories, each with its own limits (the count is "
                   "from memory in the research); crossing over moving vehicles is permitted and sustained "
                   "flight over them is not, so plan a path that crosses a street rather than hovers over it",
        }),
    },
}


def _tags(n) -> set:
    t = (n.meta or {}).get("tags")
    if isinstance(t, str):
        t = re.split(r"[\s,]+", t)
    elif not isinstance(t, (list, tuple, set, frozenset)):
        t = () if t is None else (t,)
    return {str(x).strip().lower() for x in t}


def aircraft(design) -> list:
    """The outermost nodes tagged aircraft: one tagged inside another is part of that one. A
    reference object is never one: the design works with it and does not fly it."""
    out: list = []
    stack = [design.root]
    while stack:
        n = stack.pop()
        if n.kind == "reference":
            continue
        if TAG in _tags(n):
            out.append(n)
        else:
            stack.extend(reversed(n.children))
    return out


def _weakest(kinds) -> str:
    rank = {k: i for i, k in enumerate(KIND_ORDER)}
    return max(kinds, key=lambda k: rank.get(k, len(rank)), default="estimate")


def take_off(n) -> tuple:
    """(grams known, kind, items without a mass) of a node: core.measure's roll-up when it ran, else
    the stated `mass_g` of its leaves times their qty. References weigh nothing."""
    p = n.props or {}
    if p.get("mass_g") is not None:
        return float(p["mass_g"]), p.get("mass_kind") or "estimate", int(p.get("unknown_mass") or 0)
    if n.kind in ("reference", "hole"):
        return 0.0, None, 0
    if n.is_leaf:
        meta = n.meta or {}
        m = meta.get("mass_g")
        if m is None and isinstance(meta.get("inline"), dict):  # buy(..., mass_g=M): a loose item's stated mass
            m = meta["inline"].get("mass_g")
        return (0.0, None, 1) if m is None else (float(m), meta.get("mass_kind") or "estimate", 0)
    grams, kinds, unknown = 0.0, [], 0
    for c in n.children:
        q = max(int(c.qty if c.qty is not None else 1), 0)
        g, k, u = take_off(c)
        grams, unknown = grams + q * g, unknown + q * u
        if q and k:
            kinds.append(k)
    return grams, _weakest(kinds), unknown


def mass_class(grams: float, kind: str, unknown: int, line: float) -> tuple:
    """(class, what to say). Missing masses only add, so a known mass over the line is over it; a
    mass not from a scale within NEAR of the line, or one under it with items missing, is open."""
    if kind != "measured" and abs(grams - line) <= line * NEAR:
        return "open", f"within 10 % of {line:g} g, too close to call before weighing"
    if grams > line:
        return "heavy", f"over {line:g} g"
    if unknown:
        return "open", f"{line:g} g or under for what has a mass, but {unknown} item(s) have none"
    return "light", f"{line:g} g or under"


def _rid_parts(n) -> list:
    return [c.path for c in n.walk() if c is not n and _RID_PART.search(f"{c.name} {c.key or ''} {c.definition}".lower())]


def _cite(key: str) -> str:
    label, _, read = SOURCES[key]
    return f"{label}, {read}"


def rules(design) -> list[Finding]:
    """Flying rules to confirm for each part tagged aircraft: mass class, registration, Remote ID and
    flight over people, each with its source and the date it was read."""
    found: list[Finding] = []
    for n in aircraft(design):
        grams, kind, unknown = take_off(n)
        for place, r in RULES.items():
            src, line = r["line"]
            cls, said = mass_class(grams, kind, unknown, line)
            found.append(Finding(
                "warn", "rules.mass", n.path, f"{place}: to confirm: take-off mass {grams:.0f} g is {said} "
                f"({_cite(src)})", value=round(grams, 1), limit=line, unit="g", kind=kind,
                hint=f"weigh it ready to fly, battery in; rules on file: {', '.join(RULES)}; elsewhere read the "
                     "local rules"))
            for rule in ("registration", "remote_id", "over_people"):
                src, text = r[rule]
                msg = text.get(cls) or text["any"]
                if rule == "remote_id" and cls != "light":
                    rid = _rid_parts(n)
                    msg += (f"; {', '.join(rid)} looks like a Remote ID module: confirm it has its own serial number"
                            if rid else "; no part here is a Remote ID module")
                found.append(Finding("warn", f"rules.{rule}", n.path, f"{place}: to confirm: {msg} ({_cite(src)})",
                                     kind="estimate", hint=f"read it at {SOURCES[src][1]} before the first flight"))
    return found


__all__ = ["RULES", "SOURCES", "aircraft", "mass_class", "rules", "take_off"]
