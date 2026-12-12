"""Bill of materials: what to buy and what to make, priced, and the total against the budget.

`rollup(design) -> {"lines": [...], "totals": {...}}`.

- Identical items share a line: a bought item by catalog key and parameters, anything else by its
  shape key with material and process. `qty` multiplies down the tree.
- A made part is priced by `anyshape.fab.cost.estimate`, once per line.
- A bought part is priced by the offer of the supplier with the best standing (`suppliers.py`,
  `offers.py`), rounded up to whole packs; the line names the supplier and its `standing`.
- Wires, fuses and connectors come from the electrical harness (`anyshape.elec.wires.harness`) when
  the design has wires: one wire line per gauge in whole metres of each colour (`unit=m`) under the
  key `wire_<awg>awg`; one fuse line per type (`blade_fuse`, `ptc_fuse`) with its `rating_a` listed;
  a connector by its catalog key (`xt30`, `jst_ph_3`). A harness item the tree also buys with the
  same parameters shares the tree's line; `wired` names the assembly whose wires call for it.
- A bought item with a `length` whose offers sell stock bars (`stock_mm`) becomes a cut list: its
  pieces are packed into bars first-fit decreasing with one kerf per cut, and the line buys bars;
  `bars` lists each bar's pieces, the parts they are, and what is left.
- A hand-built shape's hole ops imply their fasteners (`anyshape.direct.ops.fasteners`): screws,
  and for a clearance hole a washer and a nut, `implied=true`, unless the design already buys that
  key. `settings.bom.implied_fasteners=false` turns this off.
- A part added with `bond="epoxy"|"ca"|"solvent"` adds one line per adhesive, in grams (`unit=g`),
  sized by the contact area computed from the model (`adhesive.py`); its `notes` are the cure notes.
- An item without a price is `status=unknown` and counted in `totals.unknown`: the total is then a
  lower bound, and says so. Nothing is guessed silently.

Settings (`settings.bom`): `shipping_usd` (one number for the whole order, or per supplier
`{supplier: usd | {"usd", "free_over"}, "*": usd}`; per supplier, lines move to suppliers already in
the order when that saves more shipping than it costs),
`tax_rate` (a fraction, on bought goods), `kerf_mm` (3, an estimate of one saw cut), `trim_mm` (10, an
estimate of squaring a bar's end, taken off each bar before it is cut), `needed_by` (ISO date, against each offer's
`ships_days`), `alternates` (`{key: [key]}`), `stale_days` (30), `suppliers` (`{name or domain: standing
or "exclude"}`, this project's opinion over `suppliers.json`).
"""
from __future__ import annotations

import json
import math
import re
import shlex
import weakref
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

from . import offers as _offers
from . import suppliers as _suppliers

__all__ = ["rollup"]

_CACHE: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()  # design -> {path: (token, result)}


def _setting(design: Any, key: str, default: Any = None) -> Any:
    project = getattr(design, "project", None)
    return project.setting(f"bom.{key}", default) if project is not None else default


def number(v: Any, default: Any) -> Any:
    """A setting as a float, or `default` when it is missing or not a number."""
    try:
        return float(v) if v is not None and not isinstance(v, bool) else default
    except (TypeError, ValueError):
        return default


def _num(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("inf")


def _qty(q: Any) -> int:
    """A node's quantity as a whole number of at least zero; one when it is missing or not a number
    (a hand-typed `"2"` is two)."""
    try:
        return max(int(float(q)), 0) if q is not None else 1
    except (TypeError, ValueError):
        return 1


def inside(p: str, path: str) -> bool:
    """`p` is the node at `path` or below it; everything is inside the root ("")."""
    return not path or p == path or p.startswith(path + "/")


def _items(design: Any, path: str = "") -> list[tuple[Any, int]]:
    """(leaf, count) for every made and bought leaf at or below `path`; an assembly's `qty`
    multiplies its children, the ancestors' included."""
    out: list = []

    def walk(n: Any, mult: int) -> None:
        if not (inside(n.path, path) or path.startswith(n.path + "/") or not n.path):
            return
        m = mult * _qty(n.qty)
        if n.kind == "assembly":
            for c in n.children:
                walk(c, m)
        elif n.kind in ("made", "bought") and inside(n.path, path):
            out.append((n, m))

    walk(design.root, 1)
    return out


def group_key(n: Any, canon: Any = None) -> tuple:
    """Bought items by catalog key (an alias and its canonical key are one) and parameters; anything
    else by shape key, material and process."""
    if n.kind == "bought" and n.key:
        key = _offers.norm(canon(n.key) if canon else n.key)
        return ("bought", key, json.dumps(n.params or {}, sort_keys=True, default=str))
    return (n.kind, n.shape_key or n.definition or n.path, n.material or "", n.process or "")


def _stub_estimate(design: Any, node: Any) -> dict:
    """Material cost only, used while `anyshape.fab` is absent. Unknown without mass or a price."""
    # ponytail: material only, no machine time or labour; trigger: fab.cost lands; upgrade: delete.
    mass = (node.props or {}).get("mass_g")
    per_kg = None
    try:
        from ..lib import materials
        m = materials.get(node.material) if node.material else None
    except Exception:
        m = None
    for k in ("price_usd_kg", "price_usd_per_kg", "price_per_kg", "usd_per_kg"):
        v = (m or {}).get(k)
        v = v.get("value") if isinstance(v, dict) else v
        if isinstance(v, (int, float)):
            per_kg = float(v)
            break
    if mass is None or per_kg is None:
        return {"cost_usd": None, "process": node.process, "kind": "estimate",
                "basis": "no fab estimate; material " + ("price unknown" if mass is not None else "mass unknown")}
    return {"cost_usd": round(mass / 1000 * per_kg, 2), "process": node.process, "kind": "estimate",
            "basis": "material only, no machine time: fab estimate not available"}


def _estimator():
    try:
        from ..fab.cost import estimate
        return estimate
    except ImportError:
        return _stub_estimate


def _made_line(design: Any, n: Any, qty: int, estimate) -> dict:
    try:
        e = estimate(design, n) or {}
    except Exception as ex:  # a failing estimate leaves the line unknown, with the reason
        e = {"cost_usd": None, "basis": f"estimate failed: {type(ex).__name__}: {ex}"}
    unit = e.get("cost_usd")
    line = {"unit_usd": None if unit is None else round(float(unit), 2),
            "ext_usd": None if unit is None else round(float(unit) * qty, 2),
            "price_kind": None if unit is None else e.get("kind", "estimate"), "source": "fab", "basis": e.get("basis", ""),
            "process": e.get("process") or n.process}
    if e.get("time_h") is not None:
        line["time_h"] = e["time_h"]
    return line


_FRAME_WORDS = ("origin", "axis", "z=", "z =", "+x", "-x", "+y", "-y", "+z", "-z", "centred", "centered",
                "standing on", "flat on", "along x", "along y", "along z")


def query_for(n: Any) -> str:
    """Words to search suppliers with: those given with the item, else the catalog entry's name,
    else the key in words, else the first sentence of the definition's doc without the clauses
    about its frame ("Origin on the axle"), else the definition's name in words."""
    if getattr(n, "query", None):
        return n.query
    if n.key:
        try:
            from ..lib import catalog
            e = catalog.lookup(n.key)
            if e.get("name"):
                return str(e["name"])
        except Exception:  # not a catalog entry: the key itself, in words
            pass
        return " ".join(str(n.key).replace("_", " ").split())
    doc = (getattr(n, "doc", "") or "").strip().splitlines()
    if not doc:  # the definition's own name in words (`design:drive_wheel`: drive wheel), else the node's
        d = str(getattr(n, "definition", "") or "")
        return d.split(":", 1)[1].replace("_", " ") if ":" in d and not d.startswith("shape:") else n.name
    first = doc[0].split(". ")[0].split(";")[0].split(": ")[0].rstrip(".")
    keep = [c for c in first.split(", ") if not any(w in c.lower() for w in _FRAME_WORDS)]
    return ", ".join(keep) or n.name


def _readable(n: Any, line: dict) -> str:
    """A row's name a person reads; the part number has its own column. Made: the definition's doc
    first line, else its function name in words. Bought: what the item is (`what`); a fuse or wire of
    the harness keeps the name that states its ratings."""
    if line["kind"] == "made":
        doc = (getattr(n, "doc", "") or "").strip().splitlines()
        if doc:
            return doc[0].strip()
        d = str(getattr(n, "definition", "") or "")
        return d.split(":", 1)[-1].replace("_", " ").strip()
    if line.get("wired") is not None:
        return n.name
    return str(line.get("what") or "")


def _unit(x: float) -> float:
    """A unit price to the cent, or to four places below a dollar (a screw at 0.0649)."""
    return round(x, 2) if x >= 1 else round(x, 4)


def _bought_line(design: Any, n: Any, qty: int, pool: dict | None = None) -> dict:
    """A bought line priced by the offer `_offers.choose` picks. When only a general supplier has it, an
    alternate the project declares (`settings.bom.alternates`) from a better one stands in; when none
    has it, any known alternate does. `pool`, when given, receives `id(line) -> (offers it may move
    between, the chosen one, qty)` for consolidation."""
    key = _offers.item_key(n)
    by, project = _needed_by(design), getattr(design, "project", None)
    srcs = _offers.sources(design, n)
    all_offers = [o for _, found in srcs for o in found]
    got, alt = _offers.choose(srcs, qty, by, project), ""
    if got is None or _suppliers.standing(got[0], project) == "general" and _suppliers.rank(got[0], project) >= 0:
        declared = _setting(design, "alternates")
        declared = declared.get(key) if isinstance(declared, dict) else None
        for a in _offers.alternates(design, key):
            if got is not None and a not in (declared or ()):
                continue
            found = [("alternate", _offers.book(project).get(a, []) if project is not None else []),
                     ("alternate", [o for o in _offers.lib_offers(a) if not o.get("params")])]
            other = _offers.choose(found, qty, by, project)
            if other and (got is None or _suppliers.standing(other[0], project) != "general"):
                got, alt, all_offers = other, a, [o for _, f in found for o in f]
                break
    line: dict = {"query": query_for(n), "offers": len(all_offers),
                  "suppliers": len({o.get("supplier", "").lower() for o in all_offers if o.get("supplier")})}
    if got is None:
        barred = f"every supplier ({', '.join(sorted({str(o.get('supplier')) for o in all_offers}))}) is excluded"
        line.update(unit_usd=None, ext_usd=None, price_kind=None, source="",
                    basis=(barred if all_offers else "no offer") + ": run `anyshape source find "
                          + shlex.quote(line["query"]) + "`")
        return line
    chosen, src, among = got
    _price(line, chosen, qty, project)
    line["source"] = src
    if alt:
        line["alternate"] = alt
    if pool is not None:
        pool[id(line)] = (among, chosen, qty)
    return line


def _on_time(o: dict, by: date) -> bool:
    days = _offers._days(o)
    return days is None or date.today() + timedelta(days=days) <= by


def _needed_by(design: Any) -> date | None:
    try:
        v = _setting(design, "needed_by")
        return date.fromisoformat(str(v)) if v else None
    except ValueError:  # checks.sourcing reports the malformed date
        return None


def _price(line: dict, chosen: dict, qty: int, project: Any = None) -> None:
    c = _offers.cost(chosen, qty)
    line.update(unit_usd=_unit(c["unit_usd"]), ext_usd=c["ext_usd"], pack=c["pack"], packs=c["packs"],
                price_kind=chosen.get("kind", "estimate"),
                supplier=chosen.get("supplier", ""), standing=_standing(chosen, project),
                pn=chosen.get("pn", ""), url=chosen.get("url", ""),
                date=chosen.get("date", ""), ships_days=chosen.get("ships_days"),
                basis=chosen.get("note", ""))


def _standing(o: dict, project: Any) -> str | None:
    """The standing a bill row names; None for what costs nothing, since no supplier is paid."""
    return _suppliers.standing(o, project) if float(o.get("price") or 0) else None


def shipping_fee(design: Any):
    """`fee(supplier, subtotal) -> usd` from `settings.bom.shipping_usd` given per supplier
    (`{"Adafruit": 7, "Pololu": {"usd": 9, "free_over": 100}, "*": 5}`); None when it is not."""
    ship = _setting(design, "shipping_usd")
    if not isinstance(ship, dict):
        return None
    lower = {str(k).lower(): v for k, v in ship.items()}

    def fee(supplier: str, subtotal: float) -> float:
        v = lower.get(str(supplier).lower(), lower.get("*", 0))
        try:
            if isinstance(v, dict):
                if v.get("free_over") is not None and subtotal >= float(v["free_over"]):
                    return 0.0
                v = v.get("usd", 0)
            return float(v)
        except (TypeError, ValueError):  # a malformed fee counts nothing; the setting is the person's
            return 0.0
    return fee


def _consolidate(lines: list[dict], pool: dict, fee, by: date | None = None, project: Any = None) -> None:
    """Fewer orders when shipping is charged per supplier: move a supplier's lines to suppliers
    already in the order when the shipping saved is more than the prices lost. A local search
    over the uncapacitated facility location problem (drop moves); it never makes the total worse."""
    idx = [l for l in lines if id(l) in pool and l.get("supplier")]
    if len({l["supplier"].lower() for l in idx}) < 2:
        return
    choice = {id(l): pool[id(l)][1] for l in idx}

    def total(ch: dict) -> float:
        per: dict = {}
        for l in idx:
            o = ch[id(l)]
            k = o.get("supplier", "")
            per[k] = per.get(k, 0.0) + _offers.cost(o, pool[id(l)][2])["ext_usd"]
        return sum(per.values()) + sum(fee(k, v) for k, v in per.items() if v > 0)

    best = total(choice)
    improved = True
    while improved:
        improved = False
        used = {o.get("supplier", "") for o in choice.values()}
        for s in sorted(used):
            trial = dict(choice)
            for l in idx:
                if choice[id(l)].get("supplier", "") != s:
                    continue
                among, _, qty = pool[id(l)]
                alts = [o for o in among if o.get("supplier", "") in used - {s} and o.get("price") is not None
                        and (by is None or _on_time(o, by))]
                if not alts:
                    break
                trial[id(l)] = min(alts, key=lambda o: _offers.cost(o, qty)["ext_usd"])
            else:
                t = total(trial)
                if t < best - 0.005:
                    choice, best, improved = trial, t, True
                    break
    for l in idx:
        o = choice[id(l)]
        if o is not pool[id(l)][1]:
            was = pool[id(l)][1].get("supplier", "")
            _price(l, o, pool[id(l)][2], project)
            l["basis"] = f"with the rest of the {o.get('supplier', '')} order, one shipping fewer than {was}" + (
                f"; {l['basis']}" if l.get("basis") else "")
            l["consolidated"] = True


FUSE_KEYS = {"blade": "blade_fuse", "ptc": "ptc_fuse"}


def _catalog_params(key: str) -> dict | None:
    """The parameters a catalog entry builds with by default, so a harness item and the same item
    bought in the tree (`buy("xt30")`) share one line. None when `key` is not a catalog entry."""
    try:
        from ..lib import catalog
        e = catalog.lookup(key)
    except Exception:
        return None
    return dict(e.get("params") or {}) if e.get("key") == key else None


def _connector_key(c: dict) -> str:
    """The catalog key of a harness connector: elec's `key`, with a JST housing keyed by its
    positions as the catalog files them (`jst_ph_3` is a 3 pin PH housing)."""
    key = c.get("key") or c.get("part") or ""
    pos = c.get("positions")
    stem = key.rsplit("_", 1)[0]
    if stem in ("jst_ph", "jst_xh") and pos:
        return f"{stem}_{int(pos)}"
    return key


def _wiring(design: Any) -> tuple[list[tuple[Any, int, dict]], list[dict]]:
    """The electrical harness as bill entries `(node, qty, extra)`, grouped with the tree's own items,
    or one unknown line saying why the harness could not be computed."""
    wired = next((n.path for n in design.root.walk() if n.kind == "assembly" and (n.meta or {}).get("wires")), None)
    if wired is None:
        return [], []
    try:
        from ..elec.wires import harness
        h = harness(design)
    except Exception as ex:  # the harness could not be computed: say so on one unknown line
        return [], [{"kind": "wire", "key": "harness", "name": "wiring", "qty": 0, "paths": [""], "wired": wired, "offers": 0,
                     "suppliers": 0, "unit_usd": None, "ext_usd": None, "price_kind": None, "source": "",
                     "status": "unknown", "basis": f"harness failed: {type(ex).__name__}: {ex}"}]
    items = []  # (kind, key, name, params, qty, unit, nets, query)
    gauges: dict = {}  # awg -> {colour: metres}, nets: wire of one gauge is one line, its colours listed
    for b in h.get("bill") or ():
        g = gauges.setdefault(int(b["awg"]), [{}, []])
        g[0][b["color"]] = g[0].get(b["color"], 0) + max(math.ceil(float(b["length_mm"]) / 1000.0), 1)
        g[1] += [x for x in b.get("nets", []) if x not in g[1]]
    for awg, (colours, nets) in sorted(gauges.items()):
        items.append(("wire", f"wire_{awg}awg", f"wire {awg} AWG " + ", ".join(colours),
                      {"colors": colours}, sum(colours.values()), "m", nets, f"{awg} AWG stranded wire"))
    fuses: dict = {}  # type -> {rating: [nets]}: one fuse per battery net, plus a branch fuse when present
    for f in h.get("fuses") or ():
        by = fuses.setdefault(f.get("type") or "blade", {})
        for r in (f.get("rating_a"), f.get("branch_fuse_a")):
            if r:
                by.setdefault(r, []).append(f.get("net", ""))
    for kind, ratings in sorted(fuses.items()):  # one line per type: an assorted kit, its ratings listed
        rs = sorted(ratings)
        items.append(("bought", FUSE_KEYS.get(kind, f"{kind}_fuse"), f"{kind} fuses " + ", ".join(f"{r:g} A" for r in rs),
                      {"rating_a": rs}, sum(len(v) for v in ratings.values()), None,
                      sorted({n for v in ratings.values() for n in v}),
                      "PTC resettable fuse" if kind == "ptc" else f"{kind} fuse assortment"))
    plugs: dict = {}  # key -> [count, leads]
    for c in h.get("connectors") or ():
        key = _connector_key(c)
        if not key or ("key" in c and c["key"] is None) or key.lower().startswith("ring"):  # bolted: no plug
            continue
        e = plugs.setdefault(key, [0, [], c])
        e[0] += int(c.get("count") or 1)
        e[1].append("-".join(c.get("between") or ()))
    for key, (count, leads, c) in sorted(plugs.items()):
        params, n = _catalog_params(key), c.get("positions")
        if params is None:  # not a catalog entry (mr30, header_254): its positions tell variants apart
            params = {"positions": n} if n else {}
        pos = f" {n} pin" if n and (n > 2 or str(c.get("part", "")).upper().startswith("JST")) else ""
        items.append(("bought", key, c.get("part") or key, params, count, None, leads,
                      f"{c.get('part') or key}{pos} connector"))
    out = []
    for kind, key, name, params, qty, unit, nets, query in items:
        node = SimpleNamespace(key=key, definition=None, name=name, params=params, meta={}, kind="bought",
                               path="", material=None, process=None, shape_key=None, doc="", query=query)
        out.append((node, qty, {"kind": kind, "unit": unit, "nets": nets, "wired": wired}))
    return out, []


CUT = "length"  # the parameter a bar is cut to


def pack(lengths: list[float], stock: float, kerf: float) -> tuple[list[list[float]], float] | None:
    """First-fit decreasing: the bars, each a list of its pieces, and the offcut left in total.
    None when a piece is longer than the bar. FFD uses at most 11/9 of the optimum plus one bar."""
    bars: list[list[float]] = []
    left: list[float] = []
    for piece in sorted(lengths, reverse=True):
        if piece > stock:
            return None
        i = next((i for i, r in enumerate(left) if r >= piece), None)
        if i is None:
            bars.append([])
            left.append(stock)
            i = len(bars) - 1
        bars[i].append(piece)
        left[i] = max(left[i] - piece - kerf, 0.0)
    return bars, round(sum(left), 1)


_STOCK = re.compile(r"\bfrom an? (\d+(?:\.\d+)?)\s*(mm|cm|m|in|inch|ft|foot)\b", re.I)
_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "inch": 25.4, "ft": 304.8, "foot": 304.8}


def stated_stock(n: Any) -> float | None:
    """The stock length the design gives its `length` parameter: P(..., "mm", "cut from a 36 in dowel")."""
    doc = next((str(p.get("doc") or "") for p in getattr(n, "param_spec", None) or () if p.get("name") == CUT), "")
    m = _STOCK.search(doc)
    return float(m[1]) * _MM[m[2].lower()] if m else None


def _stock_offers(design: Any, n: Any) -> list[dict]:
    """Offers that sell `n` as bars to cut (`stock_mm`, else the stock length the design states): those
    of the best standing, from the first source that has one."""
    if n.kind != "bought" or CUT not in (n.params or {}):
        return []
    stated = stated_stock(n)
    probe = SimpleNamespace(key=_offers.item_key(n), definition=None, name=n.name, meta={}, kind="bought",
                            params={k: v for k, v in n.params.items() if k != CUT})
    bars = [(name, [o if o.get("stock_mm") else {**o, "stock_mm": stated} for o in found
                    if o.get("stock_mm") or stated]) for name, found in _offers.sources(design, probe)]
    got = _offers.choose(bars, 1, _needed_by(design), getattr(design, "project", None))
    return got[2] if got else []


def _cut_line(design: Any, g: dict) -> dict:
    kerf = number(_setting(design, "kerf_mm"), 3.0)
    trim = number(_setting(design, "trim_mm"), 10.0)  # squaring a sawn or factory end, an estimate
    pieces = g["lengths"]
    best = None
    for o in g["stock"]:
        got = pack(pieces, float(o["stock_mm"]) - trim, kerf)
        if got is None:
            continue
        c = _offers.cost(o, len(got[0]))
        if best is None or c["ext_usd"] < best[1]["ext_usd"]:
            best = (o, c, got)
    cut = {f"{p:g}": pieces.count(p) for p in sorted(set(pieces), reverse=True)}
    line = {"unit": "bar", "pieces": len(pieces), "cut": cut, "kerf_mm": kerf, "trim_mm": trim,
            "offers": len(g["stock"]), "suppliers": len({o.get("supplier") for o in g["stock"]})}
    if best is None:
        line.update(qty=0, unit_usd=None, ext_usd=None, price_kind=None, source="",
                    basis="a piece is longer than every stock bar offered")
        return line
    o, c, (bars, offcut) = best
    by_length: dict = {}  # which part each piece is, for the person at the saw
    for length, label in zip(pieces, g.get("labels") or [""] * len(pieces)):
        by_length.setdefault(length, []).append(label)
    stock = float(o["stock_mm"]) - trim
    line["bars"] = [{"pieces": bar, "paths": [by_length[p].pop(0) for p in bar],
                     "left_mm": round(max(stock - sum(bar) - kerf * len(bar), 0.0), 1)} for bar in bars]
    line.update(qty=len(bars), unit_usd=_unit(c["unit_usd"]), ext_usd=c["ext_usd"], pack=c["pack"], packs=c["packs"],
                stock_mm=o["stock_mm"], offcut_mm=offcut, price_kind=o.get("kind", "estimate"), source="stock",
                supplier=o.get("supplier", ""), standing=_standing(o, getattr(design, "project", None)),
                pn=o.get("pn", ""), url=o.get("url", ""), date=o.get("date", ""),
                ships_days=o.get("ships_days"), basis=o.get("note", ""))
    return line


# Coarse pitch (ISO 261), plain washer thickness (ISO 7089) and hex nut height (ISO 4032), mm, for
# the through-bolt rule in docs/research/fasteners.md; values as tabulated in bd_warehouse 0.3.
PITCH = {"M2": 0.4, "M2.5": 0.45, "M3": 0.5, "M4": 0.7, "M5": 0.8, "M6": 1.0, "M8": 1.25, "M10": 1.5, "M12": 1.75}
WASHER = {"M2": 0.3, "M2.5": 0.5, "M3": 0.5, "M4": 0.8, "M5": 1.0, "M6": 1.6, "M8": 1.6, "M10": 2.0, "M12": 2.5}
NUT = {"M2": 1.6, "M2.5": 2.0, "M3": 2.4, "M4": 3.2, "M5": 4.7, "M6": 5.2, "M8": 6.8, "M10": 8.4, "M12": 10.8}
LENGTHS = (3, 4, 5, 6, 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100)  # ISO 4762 nominal


def bolt_length(size: str, stack: float) -> float | None:
    """Through bolt: stack + washer + nut + two pitches, up to the next nominal length (an estimate)."""
    if size not in PITCH:
        return None
    need = stack + WASHER[size] + NUT[size] + 2 * PITCH[size]
    return float(next((n for n in LENGTHS if n >= need), 0)) or None


def _implied_fasteners(design: Any, path: str = "") -> list[dict]:
    project = getattr(design, "project", None)
    if project is None or not project.setting("bom.implied_fasteners", True):
        return []
    shapes = project.data.get("shapes") or {}
    try:
        from ..direct.ops import fasteners, whole
    except ImportError:
        return []
    bought = {_offers.norm(_offers.canonical(k))
              for k in {n.key for n in design.root.walk() if n.kind == "bought" and n.key}}
    want: dict = {}  # (key, length) -> [qty, paths, size, why]
    for n, count in _items(design, path):
        if n.kind != "made" or not str(n.definition).startswith("shape:"):
            continue
        name = n.definition[len("shape:"):]
        try:
            rows = fasteners(whole(shapes, (shapes.get(name) or {}).get("ops") or [], (name,)))
        except Exception:  # a malformed op is direct's finding to raise, not a reason to fail the bill
            continue
        for r in rows:
            size = str(r["size"]).upper()
            stem = size.lower().replace(".", "_")
            depth = r.get("depth")
            if r["kind"] == "insert":
                parts = [(f"{stem}_insert", None)]
            elif r["kind"] == "countersink":
                parts = [(f"{stem}_fhcs", None)]
            elif r["kind"] == "clearance":
                length = bolt_length(size, float(depth)) if depth else None
                parts = [(f"{stem}_shcs", length), (f"{stem}_washer", None), (f"{stem}_nut", None)]
            else:  # counterbore and tap: the length depends on the part it screws into
                parts = [(f"{stem}_shcs", None)]
            for key, length in parts:
                if _offers.norm(key) in bought:
                    continue
                e = want.setdefault((key, length), [0, [], size, r["kind"]])
                e[0] += int(r["count"]) * count
                if n.path not in e[1]:
                    e[1].append(n.path)
    out = []
    for (key, length), (qty, paths, size, why) in sorted(want.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0)):
        params = {"length": length} if length else {}
        node = SimpleNamespace(key=key, definition=None, name=key, params=params, meta={}, kind="bought")
        line = {"kind": "bought", "key": key, "name": key, "qty": qty, "paths": paths, "params": params,
                "material": None, "process": None, "implied": True}
        line.update(_bought_line(design, node, qty))
        note = f"implied by {why} holes"
        note += ("; through-bolt length rule, an estimate" if length else
                 "; length depends on the mating part" if key.endswith("hcs") else "")
        if line.get("ext_usd") is None and not length:  # priced as the family's shortest offered length
            found = _offers.book(project).get(key, []) + _offers.lib_offers(key)
            sized = sorted({(o.get("params") or {}).get("length") for o in found if isinstance(o, dict)} - {None},
                           key=_num)
            if sized:
                node.params = line["params"] = {"length": sized[0]}
                line.update(_bought_line(design, node, qty))
                note += f", priced as {size} x {sized[0]} mm"
        line["basis"] = f"{note}; {line['basis']}" if line.get("basis") else note
        line["status"] = "unknown" if line.get("ext_usd") is None else "priced"
        line["name"] = line["query"]
        out.append(line)
    return out


def _finish_lines(design: Any, lines: list[dict]) -> list[dict]:
    """Finishing the made parts name (anodise, powder coat, bead blast; `anyshape.fab.finish`): one
    lot charge per finish (its `paths` is `[""]`, the whole order), then each part by its area."""
    try:
        from ..fab.finish import of
    except ImportError:
        return []
    out = []
    for r in of(design, [l for l in lines if l["kind"] == "made"]):
        lot = "area_dm2" not in r
        out.append({"kind": "made", "key": r["path"], "name": r["step"] if lot else f"{r['finish']}: {r['path']}",
                    "qty": r["qty"], "paths": [""] if lot else [r["path"]], "material": None, "process": r["finish"],
                    "unit_usd": r["unit_usd"], "ext_usd": r["usd"], "price_kind": r["kind"], "source": "fab",
                    "basis": r["source"] + (f"; {r['note']}" if r.get("note") else ""),
                    "status": "unknown" if r["usd"] is None else "priced", "what": r["step"]})
    return out


def _adhesive(design: Any, path: str = "") -> list[dict]:
    """Adhesive lines for parts added with `bond=` (`adhesive.py`), sized by their contact area."""
    root = getattr(design, "root", None)
    if root is None or not any((getattr(n, "meta", None) or {}).get("bond") for n in root.walk()):
        return []  # no bond: the kernel is not asked
    from . import adhesive
    try:
        return adhesive.lines(design, path)
    except Exception as e:  # a contact the kernel cannot compute: an unpriced line says so
        return [{"kind": "bought", "key": "adhesive", "name": "adhesive", "qty": 0, "unit": "g", "paths": [],
                 "params": {}, "material": None, "process": None, "query": "adhesive", "what": "adhesive",
                 "offers": 0, "suppliers": 0, "unit_usd": None, "ext_usd": None, "price_kind": None,
                 "source": "", "status": "unknown", "notes": [],
                 "basis": f"contact area not computed: {type(e).__name__}: {e}"}]


def _token(design: Any) -> str:
    p = getattr(design, "project", None)
    data = p.data if p is not None else {}
    # every setting: fab's rates price made parts and elec's choices change the harness
    return json.dumps([getattr(design, "rev", ""), data.get("offers"), data.get("budget_usd"),
                       data.get("settings"), date.today().isoformat()],
                      sort_keys=True, default=str)


def rollup(design: Any, path: str = "") -> dict:
    """The bill of materials of a design, or of the subassembly at `path`: `lines` (made first, then
    bought, by key) and `totals`. A subassembly's totals are not held against the budget."""
    token = _token(design)
    try:
        held = _CACHE.setdefault(design, {})
    except TypeError:  # a design that cannot be weakly referenced is simply not cached
        held = {}
    hit = held.get(path)
    if hit and hit[0] == token:
        return hit[1]
    groups: dict = {}
    memo: dict = {}

    def canon(key: str) -> str:
        if key not in memo:
            memo[key] = _offers.canonical(key)
        return memo[key]

    stocks: dict = {}  # (item, params but the length) -> stock offers: one lookup per distinct item

    def add(n: Any, count: int, extra: dict | None = None) -> None:
        stock = []
        if n.kind == "bought" and CUT in (n.params or {}):
            sk = (_offers.item_key(n), json.dumps({k: v for k, v in n.params.items() if k != CUT},
                                                  sort_keys=True, default=str))
            if sk not in stocks:
                stocks[sk] = _stock_offers(design, n)
            stock = stocks[sk]
        if stock:
            rest = {k: v for k, v in n.params.items() if k != CUT}
            g = groups.setdefault(("cut", _offers.item_key(n), json.dumps(rest, sort_keys=True, default=str)),
                                  {"node": n, "qty": 0, "paths": [], "lengths": [], "labels": [], "stock": stock})
            g["lengths"] += [float(n.params[CUT])] * count
            g["labels"] += [n.path] * count
        else:
            g = groups.setdefault(group_key(n, canon), {"node": n, "qty": 0, "paths": []})
        g["qty"] += count
        if n.path or not g["paths"]:
            g["paths"].append(n.path)
        if extra:
            g.setdefault("kind", extra.get("kind"))
            g.setdefault("wired", extra.get("wired"))
            if extra.get("unit"):
                g["unit"] = extra["unit"]
            g.setdefault("nets", []).extend(x for x in extra.get("nets") or () if x not in g["nets"])

    for n, count in _items(design, path):
        add(n, count)
    harness, failed = _wiring(design)
    if path:  # a subassembly carries the harness only when the wired assembly is inside it
        harness = [h for h in harness if inside(h[2].get("wired") or "", path)]
        failed = [f for f in failed if inside(f.get("wired") or "", path)]
    for n, count, extra in harness:
        add(n, count, extra)
    estimate = _estimator()
    needed_by = _needed_by(design)
    lines = []
    pool: dict = {}  # id(line) -> (offers, chosen, qty), for consolidating orders
    for (kind, *_), g in groups.items():
        n, qty = g["node"], g["qty"]
        line = {"kind": g.get("kind") or ("bought" if kind == "cut" else kind),
                "key": n.definition or n.name if kind == "made" else _offers.item_key(n),
                "name": n.name, "qty": qty, "paths": g["paths"], "material": n.material, "process": n.process}
        for k in ("unit", "nets", "wired"):
            if g.get(k) is not None:
                line[k] = g[k]
        if n.params:
            line["params"] = n.params if kind != "cut" else {k: v for k, v in n.params.items() if k != CUT}
        if kind == "made":
            line.update(_made_line(design, n, qty, estimate))
        elif kind == "cut":
            line.update(_cut_line(design, g), query=query_for(n))
        else:
            inner = _bought_line(design, n, qty, pool)
            line.update(inner)
            if id(inner) in pool:
                pool[id(line)] = pool.pop(id(inner))
        line["status"] = "unknown" if line.get("ext_usd") is None else "priced"
        line["what"] = line.get("query") or query_for(n)  # what it is, in words a person reads
        if line["kind"] in ("made", "bought"):
            line["name"] = _readable(n, line) or line["name"]
        if needed_by and line.get("ships_days") is not None:
            arrives = date.today() + timedelta(days=int(line["ships_days"]))
            line["arrives"] = arrives.isoformat()
            line["late"] = arrives > needed_by
        lines.append(line)
    fee = shipping_fee(design)
    if fee is not None:
        _consolidate(lines, pool, fee, needed_by, getattr(design, "project", None))
    lines += failed
    lines += _implied_fasteners(design, path)
    lines += _finish_lines(design, lines)
    lines += _adhesive(design, path)
    lines.sort(key=lambda l: (l["kind"] != "made", l["key"], l["name"]))
    result = {"lines": lines, "totals": _totals(design, lines, whole=not path)}
    held.pop(path, None)
    if len(held) >= 16:  # a bound: the last sixteen subassemblies asked for
        held.pop(next(iter(held)))
    held[path] = (token, result)
    return result


def _totals(design: Any, lines: list[dict], whole: bool = True) -> dict:
    made = round(sum(l["ext_usd"] for l in lines if l["kind"] == "made" and l["ext_usd"] is not None), 2)
    bought = round(sum(l["ext_usd"] for l in lines if l["kind"] != "made" and l["ext_usd"] is not None), 2)
    per: dict = {}  # supplier -> what is bought there; an owned or included item is no order
    for l in lines:
        if l["kind"] != "made" and l.get("supplier") and l.get("ext_usd"):
            per[l["supplier"]] = per.get(l["supplier"], 0.0) + l["ext_usd"]
    suppliers = sorted(per)
    ship, fee = _setting(design, "shipping_usd"), shipping_fee(design)
    if fee is not None:
        shipping = round(sum(fee(s, v) for s, v in per.items()), 2)
    elif isinstance(ship, (int, float)):
        shipping = round(float(ship), 2) if suppliers else 0.0
    else:
        shipping = None
    rate = _setting(design, "tax_rate")
    tax = round(bought * float(rate), 2) if isinstance(rate, (int, float)) else None
    total = round(made + bought + (shipping or 0) + (tax or 0), 2)
    project = getattr(design, "project", None)
    budget = number(project.budget_usd, None) if project is not None and whole else None
    unknown = sum(1 for l in lines if l["status"] == "unknown")
    t = {"made_usd": made, "bought_usd": bought, "shipping_usd": shipping, "tax_usd": tax,
         "total_usd": total, "budget_usd": budget,
         "left_usd": None if budget is None else round(float(budget) - total, 2),
         "lines": len(lines), "unknown": unknown, "complete": unknown == 0,
         "suppliers": len(suppliers),
         "estimate_usd": round(sum(l["ext_usd"] for l in lines
                                   if l["ext_usd"] is not None and l.get("price_kind") != "datasheet"), 2)}
    t["over"] = None if budget is None else total > float(budget)
    return t


# The columns of out/bom.csv: `bom --csv` and the order package write the same file.
COLUMNS = ("kind", "key", "name", "qty", "qty_unit", "supplier", "standing", "pn", "unit_usd", "ext_usd", "pack", "packs", "url",
           "date", "price_kind", "source", "material", "process", "paths", "status", "basis")


def write_csv(path: Any, r: dict) -> Any:
    """Write the rollup `r` as CSV at `path`: a row per line, a row per cut bar, the totals."""
    import csv
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        for l in r["lines"]:
            row = {**l, "qty_unit": l.get("unit", "")}
            w.writerow(["" if row.get(c) is None else (" ".join(row[c]) if c == "paths" else row[c]) for c in COLUMNS])
            for i, b in enumerate(l.get("bars") or (), 1):  # the cut list, one row per bar under its line
                row = dict.fromkeys(COLUMNS, "")
                row.update(kind="bar", key=l["key"], name=f"bar {i} of {len(l['bars'])}", qty=1,
                           qty_unit=f"{l.get('stock_mm', 0):g} mm", paths=" ".join(x for x in b["paths"] if x),
                           basis="cut " + ", ".join(f"{round(p, 1):g}" for p in b["pieces"])
                                 + f" mm; {b['left_mm']:g} mm left")
                w.writerow([row[c] for c in COLUMNS])
        t = r["totals"]
        for k in ("made_usd", "bought_usd", "shipping_usd", "tax_usd", "total_usd", "budget_usd", "left_usd"):
            row = dict.fromkeys(COLUMNS, "")
            row.update(kind="total", key=k[:-4], ext_usd="" if t[k] is None else t[k],
                       status="lower bound" if t["unknown"] and k == "total_usd" else "")
            w.writerow([row[c] for c in COLUMNS])
    return path
