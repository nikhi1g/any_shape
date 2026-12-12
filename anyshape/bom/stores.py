"""Search links on the stores hardware people buy from, ranked by the kind of part sought.

Nothing is fetched and nothing is bought: a person (or an agent with a browser) opens a link, reads
the listing and records it with `anyshape source add KEY --supplier S --price X --pn P --url U`.

Kinds: fastener, bearing, motor, electronics, stock (raw stock), fpv. A kind comes from the catalog
category, else from the query's words; each kind ranks the stores that carry it best first.
"""
from __future__ import annotations

import re
from urllib.parse import quote, quote_plus

# The search URL of each store, read 2026-12-12 (measured: the status each answered a script for
# "M3 screw", or the store's own result page in a search index). {q} the query in a query string
# ("+" for space), {p} as one path segment ("/" escaped), {d} words joined by "-". 403: refuses
# scripts, opens in a browser. Bolt Depot (403) from its result page
# https://boltdepot.com/search?q=3.5mm+x+30mm+screw;
# GetFPV (403) is Magento, whose search is /catalogsearch/result/?q= (estimate: not opened). VXB
# and Zoro are where the offer library buys bearings (14 offers) and metric fasteners (24).
# (name, the category it suits, URL)
STORES = (
    ("Amazon", "general", "https://www.amazon.com/s?k={q}"),  # 200
    ("McMaster-Carr", "mechanical", "https://www.mcmaster.com/{p}/"),  # 200, also with %2F
    ("Bolt Depot", "mechanical", "https://www.boltdepot.com/search?q={q}"),  # 403
    ("Zoro", "mechanical", "https://www.zoro.com/search?q={q}"),  # 403
    ("VXB", "mechanical", "https://vxb.com/search?q={q}"),  # 200
    ("Misumi", "mechanical", "https://us.misumi-ec.com/vona2/result/?Keyword={q}"),  # 302 to results
    ("Grainger", "mechanical", "https://www.grainger.com/search?searchQuery={q}"),  # 200
    ("Home Depot", "stock", "https://www.homedepot.com/s/{p}"),  # 403
    ("SendCutSend", "stock", None),  # no search: a material page, see _sendcutsend
    ("DigiKey", "electronic", "https://www.digikey.com/en/products/result?keywords={q}"),  # 403
    ("Mouser", "electronic", "https://www.mouser.com/c/?q={q}"),  # 200
    ("LCSC", "electronic", "https://www.lcsc.com/search?q={q}"),  # 200
    ("Adafruit", "electronic", "https://www.adafruit.com/search?q={q}"),  # 200
    ("SparkFun", "electronic", "https://www.sparkfun.com/catalogsearch/result/?q={q}"),  # 200
    ("Pololu", "hobby", "https://www.pololu.com/search?query={q}"),  # 200
    ("ServoCity", "hobby", "https://www.servocity.com/search.php?search_query={q}"),  # 200
    ("RobotShop", "hobby", "https://www.robotshop.com/search?q={q}"),  # 403
    ("GetFPV", "fpv", "https://www.getfpv.com/catalogsearch/result/?q={q}"),  # 403
    ("RaceDayQuads", "fpv", "https://www.racedayquads.com/search?q={q}&type=product"),  # 200
    ("AliExpress", "general", "https://www.aliexpress.us/w/wholesale-{d}.html"),  # 302 to results
    ("eBay", "general", "https://www.ebay.com/sch/i.html?_nkw={q}"),  # 403
)
NAMES = tuple(s[0] for s in STORES)
_CAT = {s[0]: s[1] for s in STORES}
_URL = {s[0]: s[2] for s in STORES}

# Best store first for each kind; the first five are what `source find` shows.
RANK = {
    "fastener": ("McMaster-Carr", "Bolt Depot", "Zoro", "Misumi", "Amazon", "AliExpress", "Grainger",
                 "Home Depot"),
    "bearing": ("McMaster-Carr", "VXB", "Misumi", "Amazon", "AliExpress", "Zoro", "ServoCity", "Grainger",
                "Pololu"),
    "motor": ("Pololu", "ServoCity", "Amazon", "AliExpress", "DigiKey", "RobotShop", "Adafruit", "McMaster-Carr"),
    "electronics": ("DigiKey", "Mouser", "Adafruit", "SparkFun", "Amazon", "LCSC", "AliExpress", "Pololu"),
    "stock": ("McMaster-Carr", "SendCutSend", "Misumi", "Amazon", "Home Depot", "AliExpress", "Grainger"),
    "fpv": ("GetFPV", "RaceDayQuads", "AliExpress", "Amazon", "eBay"),
    None: ("Amazon", "McMaster-Carr", "DigiKey", "Pololu", "AliExpress", "Misumi", "Mouser", "ServoCity"),
}
KINDS = tuple(k for k in RANK if k)
_ALIAS = {"fasteners": "fastener", "hardware": "fastener", "bearings": "bearing", "motion": "bearing",
          "motors": "motor", "electronic": "electronics", "elec": "electronics", "raw": "stock",
          "raw stock": "stock", "raw_stock": "stock", "material": "stock", "materials": "stock", "drone": "fpv"}

# A store the kind ranks moves to the top when the query names what it is best at (a swivel plate
# caster stays a motor-kind part, not a SendCutSend plate); `used` moves eBay up for any kind.
_SPECIAL = {
    "Home Depot": {"lumber", "plywood", "2x4", "2x6", "2x8", "4x4", "osb", "paver", "pavers", "concrete",
                   "drywall", "deck", "decking", "dowel", "mdf"},
    "SendCutSend": {"sheet", "plate", "laser", "waterjet"},
    "Misumi": {"extrusion", "2020", "2040", "3030", "4040", "mgn", "mgn9", "mgn12", "mgn15", "shaft"},
    "eBay": {"used", "refurbished"},
}

# Catalog categories (anyshape/lib/catalog.json) and harness categories to a kind.
_OF_CATEGORY = {
    "fastener": "fastener", "spring": "fastener",
    "bearing": "bearing", "motion": "bearing", "magnet": "bearing", "transmission": "bearing",
    "motor": "motor", "servo": "motor", "wheel": "motor",
    "structure": "stock",
    "propeller": "fpv", "flight": "fpv", "radio": "fpv",
    "battery": "electronics", "charger": "electronics", "microcontroller": "electronics",
    "sensor": "electronics", "computer": "electronics",
    "foot": "electronics", "camera": "electronics", "power": "electronics", "switch": "electronics", "connector": "electronics",
    "wire": "electronics", "driver": "electronics",
}

# Words that say the kind when no catalog entry does. Ties go to the earlier kind: an XT60
# connector is bought from FPV shops, a threaded rod is a fastener.
_WORDS = {
    "fpv": {"fpv", "drone", "quad", "quadcopter", "vtx", "elrs", "crsf", "betaflight", "inav", "esc", "4in1",
            "propeller", "propellers", "prop", "props", "lipo", "lipos", "whoop", "cinewhoop", "goggles",
            "xt30", "xt60", "xt90", "mr30", "receiver", "brushless", "outrunner", "kv", "crossfire",
            # the brands FPV parts are sold under, as offer keys name them (hglrc_m100_mini)
            "betafpv", "caddx", "eachine", "emax", "flywoo", "foxeer", "gemfan", "happymodel", "hglrc", "hqprop",
            "iflight", "matek", "radiomaster", "runcam", "skyzone", "speedybee", "tbs", "walksnail"},
    "bearing": {"bearing", "bearings", "bushing", "bushings", "pillow", "rail", "carriage", "leadscrew", "pulley",
                "gt2", "belt", "coupler", "coupling", "collar", "mgn", "slewing", "thrust", "magnet", "magnets", "zz",
                "2rs"},
    "fastener": {"bolt", "bolts", "screw", "screws", "nut", "nuts", "washer", "washers", "standoff", "standoffs",
                 "insert", "inserts", "rivet", "rivets", "shcs", "bhcs", "fhcs", "threaded", "hex", "countersunk",
                 "locknut", "nyloc"},
    "motor": {"motor", "motors", "gearmotor", "stepper", "servo", "servos", "actuator", "wheel", "wheels",
              "caster", "casters", "gearbox", "n20", "tt", "tire", "tyre", "hub"},
    "electronics": {"resistor", "capacitor", "led", "leds", "pcb", "connector", "header", "jst", "relay", "fuse",
                    "sensor", "module", "esp32", "arduino", "pico", "raspberry", "rpi", "regulator", "buck",
                    "boost", "mosfet", "transistor", "diode", "microcontroller", "breakout", "switch", "button",
                    "display", "oled", "lcd", "wire", "awg", "cable", "usb", "battery", "18650", "charger",
                    "imu", "gps", "lidar", "camera", "driver", "l298n", "tmc2209", "a4988", "drv8833", "supply",
                    "psu", "adapter", "rocker", "toggle", "knob", "potentiometer", "encoder", "terminal"},
    "stock": {"sheet", "plate", "rod", "bar", "tube", "tubing", "pipe", "extrusion", "angle", "channel", "lumber",
              "plywood", "wood", "dowel", "2x4", "2x6", "4x4", "aluminum", "aluminium", "6061", "5052", "7075",
              "steel", "stainless", "brass", "copper", "acrylic", "polycarbonate", "delrin", "acetal", "hdpe",
              "uhmw", "g10", "fr4", "carbon", "foam", "mdf", "paver", "concrete", "stock", "titanium"},
}
_PATTERNS = (  # word shapes no list holds: M3x10, 1/4-20, 6-32; 608zz, 6202-2rs, lm8uu; nema17; 2207 1750kv
    ("fastener", re.compile(r"m\d{1,2}(\.\d+)?(-\d*\.\d+)?(x\d+(\.\d+)?(mm)?)?"
                            r"|\d+/\d+-\d+(x[\d./]+)?|#?\d{1,2}-\d{2}")),
    ("bearing", re.compile(r"(mr)?\d{2,4}(zz|2rs|rs)|\d{3,4}-?2rs|lm\d+(uu|luu)|kfl\d+|kp\d+")),
    ("motor", re.compile(r"nema\d+")),
    ("fpv", re.compile(r"\d+kv|\d+mw")),  # 1750kv motor, 350mw video transmitter
)

# SendCutSend has no search; its material pages, read 2026-12-12 from https://sendcutsend.com/materials/.
_SCS = "https://sendcutsend.com/materials/"
_SCS_PAGES = (  # (words that must all appear, page): the first that fits wins
    (("spring", "steel"), "1075-blue-temper-spring-steel"), (("316",), "stainless-steel-316"),
    (("stainless",), "stainless-steel"), (("4130",), "4130-chromoly"), (("chromoly",), "4130-chromoly"),
    (("5052",), "5052-aluminum"), (("6061",), "6061-aluminum"), (("7075",), "7075-aluminum"),
    (("2024",), "laser-cut-2024-aluminum"), (("carbon", "fiber"), "carbon-fiber"), (("g10",), "g10-fr4"),
    (("fr4",), "g10-fr4"), (("delrin",), "delrin"), (("acetal",), "delrin"), (("pom",), "delrin"),
    (("acrylic",), "acrylic"), (("polycarbonate",), "polycarbonate"), (("hdpe",), "hdpe"), (("uhmw",), "uhmw"),
    (("abs",), "abs-plastic"), (("plywood",), "baltic-birch-plywood"), (("mdf",), "mdf"), (("brass",), "brass"),
    (("copper",), "copper"), (("titanium",), "titanium"), (("neoprene",), "neoprene"),
    (("polypropylene",), "polypropylene"), (("steel",), "mild-steel"), (("aluminum",), "5052-aluminum"),
    (("aluminium",), "5052-aluminum"),
)


def _words(query: str) -> set[str]:
    """Tokens whole (`m3x10`, `1/4-20`) and split, each plural with its singular (`relays`, `switches`)."""
    q = str(query).lower()
    w = set(re.findall(r"[a-z0-9#][a-z0-9./#-]*[a-z0-9]|[a-z0-9]", q)) | set(re.findall(r"[a-z0-9]+", q))
    return w | {t[:-1] for t in w if t.endswith("s") and len(t) > 3} | {t[:-2] for t in w if t.endswith("es")}


def _flat(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _sendcutsend(query: str) -> str:
    """The material page the query names, else the list of materials."""
    w = _words(query)
    return next((_SCS + page + "/" for need, page in _SCS_PAGES if all(n in w for n in need)), _SCS)


def url(store: str, query: str) -> str:
    """The search link for `query` on `store` (a name in NAMES)."""
    query = " ".join(str(query).split())
    if store == "SendCutSend":
        return _sendcutsend(query)
    return _URL[store].format(q=quote_plus(query), p=quote(query, safe=""),
                              d="-".join(quote(w, safe="") for w in query.split()))


def kind(value: str | None) -> str | None:
    """A kind from a name or alias (`fasteners`, `raw stock`, `electronic`); None when it is not one."""
    v = " ".join(str(value or "").lower().replace("-", " ").split())
    v = _ALIAS.get(v, v)
    return v if v in KINDS else None


def kind_of_category(category: str | None) -> str | None:
    """The kind of a catalog or harness category (`fastener`, `servo`, `connector`); None if unknown."""
    return _OF_CATEGORY.get(str(category or "").lower())


def kind_of_words(query: str) -> str | None:
    """The kind the query's words name most often (`M3 x 10 screw`: fastener); None when none does."""
    w = _words(query)
    score = {k: len(w & ws) for k, ws in _WORDS.items()}
    for k, pattern in _PATTERNS:
        score[k] += sum(1 for t in w if pattern.fullmatch(t))
    best = max(score.values())
    return next(k for k in _WORDS if score[k] == best) if best else None


def part_kind(query: str, category: str | None = None) -> str | None:
    """The kind of part sought: its catalog category's, else its words'. FPV words win over a
    category of electronics or motor (a LiPo, an ESC, an FPV camera, a 2207 outrunner)."""
    part, said = kind_of_category(category), kind_of_words(query)
    return said if part is None or (said == "fpv" and part in ("electronics", "motor")) else part


def ranked(query: str, sought: str | None = None, most: int | None = 5, have=()) -> list[dict]:
    """Search links, best store for the kind `sought` first: `{"supplier", "cat", "url"}`. A store the
    query names the specialty of moves up (`2x4 lumber`: Home Depot; `used`: eBay); the stores in
    `have` (suppliers already offering it, any spelling) move last, so the links find a second one.
    `most=None`: every store, the kind's own first."""
    query = " ".join(str(query).split())
    if not query:
        return []
    order = list(RANK[sought if sought in RANK else None])
    w = _words(query)
    first = [s for s in [*order, "eBay"] if _SPECIAL.get(s, set()) & w]
    order = [*dict.fromkeys(first), *(s for s in order if s not in first)]
    if most is None:
        order += [s for s in NAMES if s not in order]
    held = {_flat(h) for h in have}
    order.sort(key=lambda s: _flat(s) in held or _flat(s.split("-")[0]) in held)
    return [{"supplier": s, "cat": _CAT[s], "url": url(s, query)} for s in order[:most]]
