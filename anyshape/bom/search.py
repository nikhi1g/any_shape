"""Ready search links on the suppliers people buy parts from. No network call is made here.

A person (or an agent with a browser) opens a link, reads the listing, and records it with
`anyshape source add KEY --supplier S --price X --pn P --url U`.
"""
from __future__ import annotations

from urllib.parse import quote, quote_plus

# (supplier, category, search URL: {q} the query with "+", {p} with "%20", {d} with "-"). Checked
# 2026-12-12: each answers 200 or redirects to results; Home Depot, DigiKey, RobotShop and eBay refuse
# scripts (403) and open in a browser.
SUPPLIERS = (
    ("Amazon", "general", "https://www.amazon.com/s?k={q}"),
    ("McMaster-Carr", "mechanical", "https://www.mcmaster.com/{p}"),
    ("Home Depot", "mechanical", "https://www.homedepot.com/s/{p}"),
    ("Misumi", "mechanical", "https://us.misumi-ec.com/vona2/result/?Keyword={q}"),
    ("Grainger", "mechanical", "https://www.grainger.com/search?searchQuery={q}"),
    ("DigiKey", "electronic", "https://www.digikey.com/en/products/result?keywords={q}"),
    ("Mouser", "electronic", "https://www.mouser.com/c/?q={q}"),
    ("LCSC", "electronic", "https://www.lcsc.com/search?q={q}"),
    ("Adafruit", "electronic", "https://www.adafruit.com/search?q={q}"),
    ("SparkFun", "electronic", "https://www.sparkfun.com/catalogsearch/result/?q={q}"),
    ("Pololu", "hobby", "https://www.pololu.com/search?query={q}"),
    ("ServoCity", "hobby", "https://www.servocity.com/search.php?search_query={q}"),
    ("RobotShop", "hobby", "https://www.robotshop.com/search?q={q}"),
    ("AliExpress", "general", "https://www.aliexpress.us/w/wholesale-{d}.html"),
    ("eBay", "general", "https://www.ebay.com/sch/i.html?_nkw={q}"),
)
CATEGORIES = ("mechanical", "electronic", "hobby", "general")
# Which suppliers carry a catalog category; "general" stores carry everything. An unknown category
# gets every supplier.
CARRIES = {
    "fastener": ("mechanical",), "bearing": ("mechanical",), "structure": ("mechanical",),
    "motion": ("mechanical", "hobby"), "spring": ("mechanical",), "magnet": ("mechanical",),
    "wheel": ("mechanical", "hobby"), "motor": ("hobby", "electronic"), "servo": ("hobby",),
    "propeller": ("hobby",), "flight": ("hobby",), "battery": ("hobby", "electronic"),
    "connector": ("electronic", "hobby"), "wire": ("electronic", "hobby"), "microcontroller": ("electronic",),
    "sensor": ("electronic", "hobby"), "switch": ("electronic",), "driver": ("electronic", "hobby"),
    "computer": ("electronic",), "camera": ("electronic", "hobby"), "power": ("electronic",),
}


def categories_for(category: str | None) -> tuple | None:
    """Supplier categories for a catalog category, general stores included; None means all."""
    got = CARRIES.get(str(category or "").lower())
    return (*got, "general") if got else None


# Words that say what kind of thing is sought when no catalog entry does.
_WORDS = {
    "electronic": {"awg", "wire", "mah", "volt", "resistor", "capacitor", "led", "pcb", "connector", "header",
                   "jst", "xt30", "xt60", "xt90", "mr30", "relay", "fuse", "sensor", "module", "board", "esp32",
                   "arduino", "pico", "raspberry", "regulator", "buck", "boost", "switch", "battery", "charger"},
    "mechanical": {"lumber", "plywood", "2x4", "2x6", "board", "wood", "dowel", "bolt", "screw", "nut", "washer",
                   "bearing", "rod", "tube", "pipe", "bracket", "hinge", "spring", "paver", "concrete", "steel",
                   "aluminum", "aluminium", "extrusion", "caster", "strap", "hook", "rubber", "insert"},
    "hobby": {"servo", "propeller", "prop", "lipo", "esc", "fpv", "drone", "quad", "rc", "gearmotor", "motor",
              "wheel", "caster", "camera", "vtx", "receiver", "elrs"},
}


# Keys bom gives harness items (`anyshape.bom`): the words a supplier knows them by, and their category.
HARNESS = (
    (r"wire_(\d+)awg", "{0} AWG stranded wire", "wire"),
    (r"jst_(ph|xh)_(\d+)", "JST {0} {1} pin connector", "connector"),
    (r"ptc_fuse", "PTC resettable fuse", "power"),
    (r"blade_fuse", "blade fuse assortment", "power"),
    (r"(mr30|mr60)", "Amass {0} connector", "connector"),
    (r"header_254", "2.54 mm pin header", "connector"),
)


def harness_words(key: str) -> tuple[str, str] | None:
    """(search words, catalog category) for a harness key such as `jst_ph_6`; None for anything else."""
    import re
    k = str(key).strip().lower()
    for pattern, words, category in HARNESS:
        m = re.fullmatch(pattern, k)
        if m:
            return words.format(*(g.upper() for g in m.groups())), category
    return None


def categories_from_words(query: str) -> tuple | None:
    """Supplier categories named by the query's words (`M8 bolt`: mechanical), general stores
    included; None when no word says."""
    import re
    words = set(re.findall(r"[a-z0-9]+", query.lower()))
    words |= {"bolt"} if any(re.fullmatch(r"m\d+(x\d+)?", w) for w in words) else set()
    words |= {"volt"} if any(re.fullmatch(r"\d+v", w) for w in words) else set()
    hit = [c for c, ws in _WORDS.items() if words & ws]
    return (*hit, "general") if hit else None


def pick(query: str, categories: tuple | list | None, most: int = 5) -> list[dict]:
    """At most `most` links, so an agent reads few lines: the suppliers of each category in turn,
    then one general store (eBay first for a used item)."""
    got = links(query, categories)
    order = [c for c in (categories or CATEGORIES) if c != "general"]
    queues = [[l for l in got if l["cat"] == c] for c in order]
    first: list[dict] = []
    while any(queues) and len(first) < most - 1:
        for q in queues:
            if q and len(first) < most - 1:
                first.append(q.pop(0))
    general = [l for l in got if l["cat"] == "general"]
    if "used" in query.lower().split():
        general.sort(key=lambda l: l["supplier"] != "eBay")
    return first + general[:most - len(first)]


def links(query: str, categories: tuple | list | None = None) -> list[dict]:
    """One search link per supplier: `{"supplier", "cat", "url"}`, optionally only some categories."""
    query = " ".join(str(query).split())
    if not query:
        return []
    enc = {"q": quote_plus(query), "p": quote(query), "d": quote(query.replace(" ", "-"))}
    return [{"supplier": s, "cat": c, "url": u.format(**enc)}
            for s, c, u in SUPPLIERS if not categories or c in categories]
