"""Read a request in plain words: the closest template, every quantity with a unit, the budget.

Deterministic: words and patterns, no model. `read(text)` gives the template, the quantities and
the budget; `stubs(quantities, taken)` writes one `@requirement` per quantity for design.py, each
failing until a person or an agent writes its body, so no number from the request passes silently.
Words that promise something without a number (does not tip or slide, holds, reaches, fits) are `needs`:
`need_stubs` writes each as a working check that fails until its named constants are filled in, and then
until the design meets it.
"""
from __future__ import annotations

import math
import re
from bisect import bisect_left
from dataclasses import dataclass, replace

# template -> words that name it. The earliest word in the request wins (the head noun of "a drone
# that films cars" is the drone); a compound is read before its parts ("robot arm" is an arm).
COMPOUNDS = (("arm", r"robot(?:ic)?\s+arms?"), ("car", r"rc\s+cars?"), ("plane", r"fixed[- ]wings?|flying\s+wings?"),
             ("drone", r"flying\s+cameras?"),
             ("board", r"(?:circuit|sensor|control)\s+boards?"))
WORDS = (("drone", r"drones?|quad(?:copter|rotor)?s?|multi(?:rotor|copter)s?|hexacopters?|octocopters?|"
                   r"copters?|uavs?|fpv"),
         ("car", r"cars?|trucks?|buggy|buggies|rovers?|go[- ]?karts?|vehicles?"),
         ("arm", r"arms?|manipulators?|grippers?"),
         ("board", r"boards?|pcbs?|circuits?|electronics|microcontrollers?|arduino|esp32|sensors?"),
         ("plane", r"planes?|airplanes?|aeroplanes?|gliders?|sailplanes?|aircraft|wings?"),
         ("robot", r"robots?|robotic|bots?|hexapods?|quadrupeds?|humanoids?"))

# unit pattern -> (quantity, canonical unit, factor to it). Longest first; case-insensitive unless
# the pattern says (?-i:...): A is amps but a is a word, S is cells but s is seconds.
UNITS = (  # pattern, quantity, project unit, factor to it, symbol for the stub's name
    (r"kg[*·.]?cm|kgf[*·.]?cm", "torque", "N*m", 0.0980665, "kgcm"),
    (r"n[*·.]?m|newton[- ]met(?:er|re)s?", "torque", "N*m", 1.0, "nm"),
    (r"km/h|kph|kmh|kilomet(?:er|re)s per hour", "speed", "km/h", 1.0, "kmh"),
    (r"mph|miles per hour", "speed", "km/h", 1.609344, "mph"),
    (r"m/s|met(?:er|re)s per second", "speed", "km/h", 3.6, "m_s"),
    (r"kilograms?|kilos?|kgs?", "mass", "g", 1000.0, "kg"),
    (r"grams?|grammes?|(?-i:g)", "mass", "g", 1.0, "g"),
    (r"pounds?|lbs?", "mass", "g", 453.59237, "lb"),
    (r"ounces?|oz", "mass", "g", 28.349523125, "oz"),
    (r"millimet(?:er|re)s?|mm", "length", "mm", 1.0, "mm"),
    (r"centimet(?:er|re)s?|cm", "length", "mm", 10.0, "cm"),
    (r"kilomet(?:er|re)s?|km", "length", "mm", 1e6, "km"),
    (r"met(?:er|re)s?|(?-i:m)", "length", "mm", 1000.0, "m"),
    # `in` only before a word that measures, so "3 in the box" is not inches
    (r"inch(?:es)?|\"|″|in(?=\s+(?:props?|propellers?|wheels?|tires?|tyres?|screens?|displays?|"
     r"wide|long|tall|high|deep|thick|across|diameter)\b)", "length", "mm", 25.4, "in"),
    (r"feet|foot|ft", "length", "mm", 304.8, "ft"),
    (r"hours?|hrs?|(?-i:h)", "time", "min", 60.0, "h"),
    (r"minutes?|mins?", "time", "min", 1.0, "min"),
    (r"(?-i:S)|cells?|s(?=\s*(?:lipo|li-po|li-ion|lion|battery|batteries|pack|quad|drone)\b)", "cells", "S", 1.0, "s"),
    (r"seconds?|secs?|(?-i:s)", "time", "min", 1 / 60, "s"),
    (r"dollars?|usd|bucks", "cost", "USD", 1.0, "usd"),
    (r"mah", "capacity", "mAh", 1.0, "mah"),
    (r"ah", "capacity", "mAh", 1000.0, "ah"),
    (r"kv", "motor_kv", "rpm/V", 1.0, "kv"),
    (r"volts?|v", "voltage", "V", 1.0, "v"),
    (r"milliamps?|ma", "current", "A", 0.001, "ma"),
    (r"amps?|amperes?|(?-i:A)", "current", "A", 1.0, "a"),
    (r"kilowatts?|kw", "power", "W", 1000.0, "kw"),
    (r"watts?|w", "power", "W", 1.0, "w"),
    (r"newtons?|(?-i:N)", "force", "N", 1.0, "n"),
    (r"°\s?c|degrees? c(?:elsius)?|celsius", "temperature", "C", 1.0, "c"),
    (r"degrees?(?!\s+of\s+freedom)|deg|°", "angle", "deg", 1.0, "deg"),
    (r"ghz", "frequency", "Hz", 1e9, "ghz"),
    (r"mhz", "frequency", "Hz", 1e6, "mhz"),
    (r"khz", "frequency", "Hz", 1e3, "khz"),
    (r"hz|hertz", "frequency", "Hz", 1.0, "hz"),
    (r"rpm", "rotation", "rpm", 1.0, "rpm"),
    (r"%|percent|per\s?cent", "share", "%", 1.0, "pct"),
    (r"gallons?|gal", "volume", "L", 3.785411784, "gal"),
    (r"millilit(?:er|re)s?|ml", "volume", "L", 0.001, "ml"),
    (r"lit(?:er|re)s?|(?-i:L)", "volume", "L", 1.0, "l"),
)
WORD_NUMBERS = {w: float(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty".split())}
WORD_NUMBERS.update(thirty=30.0, forty=40.0, fifty=50.0, sixty=60.0, ninety=90.0, hundred=100.0)
NUM = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+|" + "|".join(sorted(WORD_NUMBERS, key=len, reverse=True)) + ")"
SEP = r"\s*(?:x|×|by|-|–|to)\s*"
_UNIT = "|".join(f"(?P<u{i}>{p})" for i, (p, *_) in enumerate(UNITS))
QTY = re.compile(rf"(?<![\w.$])(?P<nums>(?:(?<![\w.])[-−])?{NUM}(?:{SEP}{NUM}){{0,2}})\s*-?\s*(?:{_UNIT})(?![\w/])", re.I)
DOLLAR = re.compile(rf"\$\s?(?P<nums>{NUM}(?:\s*(?:-|–|to)\s*\$?\s?{NUM})?)(?![\w])", re.I)
AT_MOST = re.compile(r"(?:under|below|less than|at most|max(?:imum)?(?: of)?|no more than|not more than|up to|"
                     r"within|lighter than|smaller than|shorter than|cheaper than|not (?:to )?exceed(?:ing)?)"
                     r"\s*(?:about|around|roughly|approximately|~)?\s*\$?$", re.I)
AT_LEAST = re.compile(r"(?:over|above|more than|at least|min(?:imum)?(?: of)?|no less than|not less than|"
                      r"longer than|faster than|heavier than|larger than|bigger than)"
                      r"\s*(?:about|around|roughly|approximately|~)?\s*\$?$", re.I)
AFTER_MOST = re.compile(r"\s*(?:or less|or under|or below|or fewer|or lighter|or cheaper|max(?:imum)?|at most|tops)\b",
                        re.I)
AFTER_LEAST = re.compile(r"\s*(?:or more|or longer|or above|or over|or faster|at least|minimum)\b", re.I)
BETWEEN = re.compile(rf"\bbetween\s+\$?({NUM})\s+and\s+\$?$", re.I)
STOP = re.compile(r"[;!?\n]|[.,](?!\d)")  # where a clause ends; not the point of 5.8 or 1,200
EACH = re.compile(r"\s*(?:each|apiece|a piece|per\b|/)", re.I)
HOW = {  # where a stub's body could start, per quantity: real helpers of this package
    "mass": 'design.node(PATH).props["mass_g"] is the mass in g of the part or assembly at PATH, "" the whole '
            'design with anything that does not fly or move with it; `anyshape tree` lists each one\'s mass',
    "length": 'design.node(PATH).props["size"] is the (x, y, z) in mm of the part or assembly at PATH, "" the '
              'whole design',
    "cost": "The bill's total is in `anyshape bom`; say which part of it this limit holds",
    "time": "`anyshape calc --list` names the formulas: battery_endurance for a flight or run time",
    "cells": "The pack's cell count, from its bought item or `anyshape wire list`",
    "voltage": "`anyshape wire check` reads every net's voltage",
    "current": "`anyshape wire check` reads the power budget",
    "capacity": "The pack's capacity, from its bought item in the design",
}


@dataclass(frozen=True)
class Quantity:
    """One number with a unit in the request, in the project's unit for its kind."""

    quantity: str  # mass, length, time, cost, cells, voltage, ...
    value: float  # in `unit`
    unit: str  # g, mm, min, USD, S, V, ...
    text: str  # the words as typed, "250 grams"
    typed: str  # the number and unit as typed, for the name: "250_g", "100_lb"
    said: str  # the clause they stand in, for the stub's docstring
    sense: str  # "<=", ">=" or "" when the request does not say
    each: bool = False  # "$5 each": a price per item, not a total
    near_budget: bool = False  # the word "budget" stands next to it

    @property
    def name(self) -> str:
        return re.sub(r"\W+", "_", f"{self.quantity}_{self.typed}".lower()).strip("_")


@dataclass(frozen=True)
class Need:
    """One promise of the request made in words: `about` names its check in NEEDS."""

    about: str  # stability, friction, load, reach or clearance
    text: str  # the words as typed, "does not tip"
    said: str  # the clause they stand in


_NOT = r"(?:\b(?:not|never|no|without|cannot|nor|avoid\w*|prevents?|resists?|anti|non)\b|n[\u2019']t\b)[\w\s,/-]{0,40}?"
_PUSH = ("    PUSH_N = None  # sideways force in use, N, with its kind and source\n"
         "    HEIGHT_MM = None  # the height it acts at, mm\n")
# about -> (requirement name, words that promise it, the quantities that already say it in the same
# clause, the constants to fill in, the check that runs once they are).
NEEDS = {
    "stability": ("does_not_tip", _NOT + r"\b(?:tip(?:s|ping)?|toppl(?:e|es|ing)|fall(?:s|ing)? over)\b|\btip[- ]?proof\b"
                                  r"|\b(?:stable|stability)\b", (),
                  _PUSH, ("PUSH_N", "HEIGHT_MM"),
                  "    from anyshape.sim import statics\n"
                  "    r = statics.tipping(design, force=PUSH_N, at=(0.0, 0.0, HEIGHT_MM), payload=False)\n"
                  "    return r[\"stable\"], (f\"{PUSH_N:g} N at {HEIGHT_MM:g} mm: the line of action is {r['margin_mm']:.1f} mm \"\n"
                  "                         f\"inside the feet, {r['mass_g']:.0f} g\")\n"),
    "friction": ("does_not_slide", _NOT + r"\b(?:slid(?:e|es|ing)|slip(?:s|ping)?|skid(?:s|ding)?|mov(?:e|es|ing) around)\b"
                                   r"|\b(?:non|anti)-?slip\b|\bstays? put\b", (),
                 "    PUSH_N = None  # sideways force in use, N, with its kind and source\n"
                 "    FRICTION = None  # coefficient between the feet and the surface, with its kind and source\n",
                 ("PUSH_N", "FRICTION"),
                 "    from anyshape.sim import statics\n"
                 "    hold = FRICTION * sum(i[\"mass_g\"] for i in statics.mass_points(design)) / 1000 * statics.G0\n"
                 "    return hold >= 1.5 * PUSH_N, f\"friction holds {hold:.1f} N against {PUSH_N:g} N, 1.5 to spare wanted\"\n"),
    "load": ("holds_the_load", r"(?<!\ba )(?<!\bthe )\b(?:holds?|holding|carry|carries|carrying|supports?|supporting|"
                               r"lifts?|lifting)\b", ("mass", "force"),
             "    PATH = None  # the made part that takes the load, as `anyshape tree` names it\n"
             "    LOAD_N = None  # the load in use, N (9.81 per kg), with its kind and source\n", ("PATH", "LOAD_N"),
             "    from anyshape.sim import fea\n"
             "    r = fea.solve(design, PATH, fixed=\"bottom\", loads=[{\"on\": \"top\", \"force\": [0, 0, -LOAD_N]}])\n"
             "    return r[\"safety_factor\"] >= 2, f\"{PATH} under {LOAD_N:g} N: safety factor {r['safety_factor']:.1f}, 2 wanted\"\n"),
    "reach": ("reaches", r"(?<!\bof )(?<!\bin )(?<!\bthe )\breach(?:es|ing)?\b", ("length",),
              "    PATH = None  # the part that has to get there, as `anyshape tree` names it\n"
              "    REACH_MM = None  # how far from the design's origin, mm\n", ("PATH", "REACH_MM"),
              "    b = design.node(PATH).props[\"bbox\"]\n"
              "    far = sum(max(abs(b[k]), abs(b[k + 3])) ** 2 for k in range(3)) ** 0.5\n"
              "    return far >= REACH_MM, f\"{PATH} gets {far:.0f} mm from the origin as posed, {REACH_MM:g} mm wanted\"\n"),
    "clearance": ("fits", r"(?<!\ba )(?<!\bthe )\bfits?\b", ("length",),
                  "    PART, OTHER = None, None  # the two that must fit; add what it fits as a ref() to the design\n"
                  "    GAP_MM = None  # the least gap between them, mm\n", ("PART", "OTHER", "GAP_MM"),
                  "    from anyshape.check import geo\n"
                  "    gap = geo.distance(design, design.node(PART), design.node(OTHER), {})\n"
                  "    return gap >= GAP_MM, f\"{PART} clears {OTHER} by {gap:.2f} mm, {GAP_MM:g} mm wanted\"\n"),
}


@dataclass(frozen=True)
class Brief:
    template: str  # one of drone car arm board plane robot, or scene
    because: str  # the word in the request that chose it ("" for scene)
    quantities: tuple[Quantity, ...]
    budget_usd: float | None  # a dollar total the request states, or None
    budget_text: str  # the words it came from
    needs: tuple[Need, ...] = ()  # what the words promise without a number


def number(t: str) -> float:
    t = t.strip().lower().replace("−", "-")
    return WORD_NUMBERS[t] if t in WORD_NUMBERS else float(t.replace(",", ""))


def template(text: str) -> tuple[str, str]:
    """The template whose word comes first in `text`, and that word; ("scene", "") for none."""
    low = text.lower()
    best = (len(low) + 1, "scene", "")
    masked = low
    for t, rx in COMPOUNDS:
        for m in re.finditer(rf"\b(?:{rx})\b", masked):
            best = min(best, (m.start(), t, m.group(0)))
            masked = masked[:m.start()] + " " * len(m.group(0)) + masked[m.end():]
    for t, rx in WORDS:
        m = re.search(rf"\b(?:{rx})\b", masked)
        if m:
            best = min(best, (m.start(), t, m.group(0)))
    return best[1], best[2]


def _sense(text: str, start: int, end: int) -> str:
    before = re.split(r"[.;!?\n]", text[max(0, start - 40):start])[-1]
    if AT_MOST.search(before.rstrip()) or AFTER_MOST.match(text, end):
        return "<="
    if AT_LEAST.search(before.rstrip()) or AFTER_LEAST.match(text, end):
        return ">="
    return ""


def _clause(text: str, start: int, end: int, stops: list[int], room: int = 40) -> str:
    """The clause around text[start:end] (`stops` are where clauses end, in order), at most `room`
    characters each side, cut at a word."""
    i, k = bisect_left(stops, start), bisect_left(stops, end)
    left = stops[i - 1] + 1 if i else 0
    right = stops[k] if k < len(stops) else len(text)
    a, b = text[max(left, start - room):start], text[end:min(right, end + room)]
    if start - left > room:
        a = a.split(" ", 1)[-1]
    if right - end > room:
        b = b.rsplit(" ", 1)[0]
    return " ".join((a + text[start:end] + b).split())


def quantities(text: str) -> list[Quantity]:
    """Every number with a unit in `text`, in order. "40 x 30 mm" is two lengths; "5-12 V" is a
    range, at least 5 V and at most 12 V; "$35" and "35 dollars" are both a cost."""
    hits = []
    for m in QTY.finditer(text):
        i = next(int(k[1:]) for k, v in m.groupdict().items() if k[0] == "u" and v is not None)
        raw = m.group("nums")
        sign = raw[0] if raw[0] in "-−" else ""  # -20 °C keeps its sign; 5-12 V is a range
        nums = re.split(SEP, raw[len(sign):], flags=re.I)
        hits.append((m.start(), m.end(), [sign + nums[0], *nums[1:]], *UNITS[i][1:]))
    starts = [h[0] for h in hits]  # in order, and never overlapping: one finditer
    for m in DOLLAR.finditer(text):
        j = bisect_left(starts, m.start() + 1) - 1
        if j < 0 or not hits[j][0] <= m.start() < hits[j][1]:
            nums = [n.strip(" $") for n in re.split(r"\s*(?:-|–|to)\s*", m.group("nums"), flags=re.I)]
            hits.append((m.start(), m.end(), nums, "cost", "USD", 1.0, "usd"))
    out, stops = [], [m.start() for m in STOP.finditer(text)]
    for start, end, nums, q, unit, f, sym in sorted(hits, key=lambda h: h[0]):
        typed = text[start:end].strip()
        low = BETWEEN.search(text, max(0, start - 40), start) if len(nums) == 1 else None
        if low:  # "between 5 and 12 V": the first number takes the second's unit ("$20" alone is dropped)
            nums, typed = [low.group(1), *nums], text[low.start():end].strip()
            out = [(st, q) for st, q in out if st < low.start()]
        ranged = len(nums) > 1 and (low or re.search(r"\d\s*(?:-|–|to)\s*\$?\s*\d|\bto\b", typed, re.I))
        sense = _sense(text, start, end)
        near = "budget" in text[max(0, start - 25):start].lower() or bool(
            re.match(r"\s*(?:budget|total)\b", text[end:], re.I))
        each = bool(EACH.match(text, end))
        said = _clause(text, start, end, stops)
        for k, n in enumerate(nums):
            try:
                v = number(n) * f
            except (ValueError, KeyError):
                continue
            if not math.isfinite(v):  # 1e400 g is no limit anything can be held to
                continue
            s = (">=" if k == 0 else "<=") if ranged else sense
            shown = f"{number(n):.12g}".replace(".", "p").replace("+", "").replace("-", "minus")
            out.append((start, Quantity(q, round(v, 6), unit, typed, f"{shown}_{sym}", said, s, each, near)))
    return [q for _, q in out]


def needs(text: str) -> list[Need]:
    """What the request promises in words, once each, in order; none where a number in the same clause
    already says it ("holds 5 kg" is the mass)."""
    out = []
    for about, (_, rx, covered, *_rest) in NEEDS.items():
        for m in re.finditer(rx, text, re.I):
            a = max((s.end() for s in STOP.finditer(text, 0, m.start())), default=0)
            end = STOP.search(text, m.end())
            clause = text[a:end.start() if end else len(text)]
            if not any(q.quantity in covered for q in quantities(clause)):
                out.append((m.start(), Need(about, " ".join(m.group(0).split()), " ".join(clause.split()))))
                break
    return [n for _, n in sorted(out, key=lambda x: x[0])]


def budget(qs) -> Quantity | None:
    """The dollar total of the request: the first amount next to the word "budget", else the
    largest that is not a price per item ("$5 each"), else None."""
    money = [q for q in qs if q.quantity == "cost" and not q.each]
    named = [q for q in money if q.near_budget]
    return named[0] if named else max(money, key=lambda q: q.value, default=None)


def merged(qs) -> list[Quantity]:
    """One quantity per kind, value and unit: a number said twice is one requirement, with the
    sense of the first mention that says at most or at least."""
    out: dict[tuple, Quantity] = {}
    for q in qs:
        k = (q.quantity, q.value, q.unit)
        if k not in out:
            out[k] = q
        elif q.sense and not out[k].sense:
            out[k] = replace(out[k], sense=q.sense)
    return list(out.values())


def read(text: str) -> Brief:
    t, because = template(text)
    qs = quantities(text)
    b = budget(qs)
    return Brief(t, because, tuple(merged(qs)), b.value if b else None, b.text if b else "",
                 tuple(needs(text)))


def _unique(name: str, taken: set[str]) -> str:
    n, k = name, 2
    while n in taken or not n.isidentifier():
        n, k = f"{name}_{k}", k + 1
    return n


CONST = re.compile(r"^([A-Z][A-Z0-9_]*)\s*=\s*([0-9][0-9_]*(?:\.[0-9]*)?)\b", re.M)


def held(q, src: str) -> str:
    """The name of a module constant in `src` that already holds q's limit (MASS_LIMIT_G = 250.0 for
    250 g of mass), or "": the template's own requirement then checks it, so the stub is redundant."""
    for name, v in CONST.findall(src):
        if q.quantity.upper() in name.split("_") and float(v.replace("_", "")) == q.value:
            return name
    return ""


def stubs(qs, taken: set[str], budget_text: str = "", src: str = "") -> tuple[str, list[str]]:
    """Python source of one failing `@requirement` per quantity, and their names. `taken` holds the
    names already used in the file, so a stub never shadows a definition; the cost typed as
    `budget_text` is the project's budget, which the budget check already holds the bill to; `src`
    is the file the stubs join, whose constants may already hold a limit."""
    taken = set(taken)
    names, blocks = [], []
    for q in qs:
        n = _unique(q.name, taken)
        taken.add(n)
        names.append(n)
        sense = {"<=": "at most ", ">=": "at least "}.get(q.sense, "")
        doc = f"{q.quantity.replace('_', ' ').capitalize()} {sense}{q.value:.12g} {q.unit}, from the request: {q.said!r}."
        how = HOW.get(q.quantity, "Compute it from the design with `anyshape calc` or anyshape.sim")
        if q.quantity == "cost" and q.text == budget_text:
            how = "This is budget_usd, which the budget check holds the bill to; remove this stub unless it means more"
        elif c := held(q, src):
            how = (f"{c} = {q.value:.12g} above already holds this limit in the requirement that uses it; "
                   f"remove this stub unless it means more")
        fail = f"TODO: not written yet; nothing is checked against {q.value:.12g} {q.unit}"
        blocks.append(
            f"@requirement\n"
            f"def {n}(design):\n"
            f"    {doc!r}\n"
            f"    LIMIT = {q.value!r}  # {q.unit}, from {q.text!r} in the request\n"
            f"    # TODO: write the check, or remove this stub if a requirement above holds this limit.\n"
            f"    # {how}.\n"
            f"    # Return (ok, message) with the value and its kind: measured, computed, datasheet or estimate.\n"
            f"    return False, {fail!r}\n")
    return "\n\n".join(blocks), names


def need_stubs(ns, taken: set[str]) -> tuple[str, list[tuple[str, tuple[str, ...]]]]:
    """Python source of one `@requirement` per need, and (name, the constants to fill in) of each."""
    taken, rows, blocks = set(taken), [], []
    for n in ns:
        name, _, _, consts, blanks, body = NEEDS[n.about]
        name = _unique(name, taken)
        taken.add(name)
        rows.append((name, blanks))
        doc = f"{n.about.capitalize()}, from the request: {n.said!r}."
        blocks.append(f"@requirement\ndef {name}(design):\n    {doc!r}\n{consts}"
                      f"    if None in ({', '.join(blanks)}):\n"
                      f"        return False, {f'TODO: nothing is checked until {_and(blanks)} are filled in'!r}\n{body}")
    return "\n\n".join(blocks), rows


def _and(words) -> str:
    return ", ".join(words[:-1]) + " and " + words[-1]
