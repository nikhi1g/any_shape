"""The catalog: every bought part and real-world reference, by key.

`resolve` is what the evaluator calls for a `buy(KEY)` or `ref(KEY)` with no project definition:

    resolve("bought", "608ZZ", {}, {})       -> (parts.ball_bearing, {"code": "608"}, meta)
    resolve("bought", "screw", {"size": "M4"}, {})   -> a library model by its own name
    resolve("bought", "gizmo", {}, {"size": (40, 20, 10), "mass_g": 30})   -> (parts.box, ...)

`meta` carries name, category, mass_g with mass_kind and mass_src, pins, and the inline offer.
Keys ignore case and punctuation: "608zz", "608ZZ" and "608-zz" are one entry.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache
from typing import Any

from ._data import load, missing, norm

# Keys of buy(**params) that describe the item rather than its shape: they go to meta (elec reads them).
META_KEYS = ("pins", "capacity_mah", "v_nom", "r_ohm", "efficiency", "regulator", "board", "footprint", "ref", "role", "value")


@lru_cache(maxsize=1)
def _table() -> dict:
    return {k: v for k, v in load("catalog.json").items() if not k.startswith("_")}


@lru_cache(maxsize=1)
def _index() -> dict:
    idx = {}
    for k, e in _table().items():
        idx[norm(k)] = k
    for k, e in _table().items():
        for a in e.get("aliases", ()):
            idx.setdefault(norm(a), k)
    return idx


def keys() -> list[str]:
    return list(_table())


def lookup(key: str) -> dict:
    """One entry as a new dict with its `key`, and its drive as `facts` (what a spec sheet tabulates);
    KeyError with the nearest keys when unknown."""
    k = _index().get(norm(key))
    if k is None:
        raise missing("catalog entry", key, keys(), "QUERY")
    e = _table()[k]
    out = {"key": k, **{f: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v) for f, v in e.items()}}
    if isinstance(e.get("drive"), dict):
        out["facts"] = {**drive_facts(e["drive"]), **(out.get("facts") or {})}
    return out


# A drive field as a person reads it: its words and unit. at_v is the voltage every one is given at.
DRIVE = {"stall_nm": ("stall torque", "N.m"), "holding_nm": ("holding torque", "N.m"), "rated_nm": ("rated torque", "N.m"),
         "force_n": ("rated force", "N"), "no_load_rpm": ("no-load speed", "rpm"), "no_load_mm_s": ("no-load speed", "mm/s"),
         "stall_a": ("stall current", "A"), "free_a": ("no-load current", "A"), "kv": ("speed constant", "rpm/V"),
         "r_ohm": ("coil resistance", "ohm"), "thrust_g": ("static thrust", "g"), "thrust_a": ("current at that thrust", "A")}


def drive_facts(drive: dict) -> dict:
    """`{fact: {value, unit, kind, source}}` from a catalog `drive` block. A field's own `NAME_kind` and
    `NAME_src` (or its stem's: `thrust_kind` for thrust_g and thrust_a) win over the block's."""
    at, prop = drive.get("at_v"), drive.get("prop")
    out = {}
    for k, (words, unit) in DRIVE.items():
        v = drive.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        stem = k.rpartition("_")[0]
        if at:
            words += f" at {at:g} V"
        if k.startswith("thrust") and prop:
            words += f" on {prop}"
        out[words] = {"value": v, "unit": unit,
                      "kind": drive.get(f"{k}_kind") or drive.get(f"{stem}_kind") or drive.get("kind", ""),
                      "source": drive.get(f"{k}_src") or drive.get(f"{stem}_src") or drive.get("source", "")}
    return out


# Words people use for the same thing: a query word matches when it or one of these does.
SYNONYMS = {"bolt": ("screw",), "bolts": ("screw",), "screws": ("screw",), "nuts": ("nut",), "curb": ("kerb",),
            "cam": ("camera",), "bin": ("cart",), "batteries": ("battery",), "bearings": ("bearing",),
            "wheels": ("wheel",), "motors": ("motor",), "sensors": ("sensor",), "switches": ("switch",),
            "gears": ("gear",), "pulleys": ("pulley",), "racks": ("rack",), "sprocket": ("gear",)}


def search(query: str = "", category: str | None = None, limit: int = 50) -> list[dict]:
    """Entries matching every word of `query` (or a synonym) in key, name, category or aliases; best first."""
    words = [w for w in query.lower().split() if w]
    out = []
    for k, e in _table().items():
        if category and e["category"] != category:
            continue
        hay = " ".join([k, e["name"], e["category"], *e.get("aliases", ())]).lower()
        flat = norm(hay)
        if all(any(x in hay or norm(x) in flat for x in (w, *SYNONYMS.get(w, ()))) for w in words):
            score = (norm(query) == norm(k)) * 4 + any(norm(query) == norm(a) for a in e.get("aliases", ())) * 3 \
                + sum(w in k for w in words) + sum(w in e["name"].lower() for w in words) \
                + 2 * sum(re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", hay) is not None for w in words)  # whole words first
            out.append((-score, k))
    out.sort()
    return [summary(k) for _, k in out[:limit]]


def summary(key: str) -> dict:
    """The fields a list shows: key, name, category, model, mass."""
    e = lookup(key)
    m = mass(e["model"], e["params"]) if "mass_g" not in e else (e["mass_g"], e["mass_kind"], e["mass_src"])
    return {"key": e["key"], "name": e["name"], "category": e["category"], "model": e["model"],
            "mass_g": m[0] if m else None, "mass_kind": m[1] if m else None, "pins": sorted(e.get("pins", {})) or None}


def definition(model: str):
    """The Definition named `parts:NAME`, `refs:NAME` or `gears:NAME` (or a bare NAME in any)."""
    from . import gears, parts, refs
    from ..api import Definition
    mod, _, name = model.rpartition(":")
    for m in {"parts": [parts, gears], "refs": [refs], "gears": [gears]}.get(mod, [parts, refs, gears]):
        d = getattr(m, name, None)
        if isinstance(d, Definition):
            return d
    raise KeyError(f"no library model {model!r}")


# -- mass --------------------------------------------------------------------------------------
def mass(model: str, params: dict) -> tuple | None:
    """(grams, kind, basis) for models whose mass follows from their parameters, else None."""
    from . import materials, parts
    name = model.rpartition(":")[2]
    try:
        d = definition(model)
        p = d.resolve({k: v for k, v in params.items() if k in {q.name for q in d.params}})
    except (KeyError, ValueError):
        return None
    if d.module.endswith(".gears"):  # gears, pulleys and racks: their outline's volume x their material
        from . import gears
        try:
            return gears.mass(name, p)
        except (KeyError, ValueError):
            return None
    steel = materials.get("mild_steel")["density_g_cm3"] / 1000
    pi4 = math.pi / 4
    if name == "screw":
        t = parts.METRIC[p["size"]]
        dk, k = (t["dk"], t["k"]) if p["head"] == "socket" else (t["bdk"], t["bk"])
        v = pi4 * t["d"] ** 2 * p["length"] + (pi4 * dk ** 2 * k if p["head"] != "flat" else 0)
        return round(v * steel * 0.95, 2), "estimate", "nominal ISO envelope x steel 7.85 g/cm3 x 0.95 for thread and socket"
    if name == "nut":
        t = parts.METRIC[p["size"]]
        v = (math.sqrt(3) / 2 * t["s"] ** 2 - pi4 * t["d"] ** 2) * t["m"] * (1.3 if p["kind"] == "nyloc" else 1)
        return round(v * steel, 2), "estimate", "ISO 4032 envelope x steel 7.85 g/cm3"
    if name == "washer":
        t = parts.METRIC[p["size"]]
        return round(pi4 * (t["wd"] ** 2 - (t["clear"] - 0.1 * t["d"]) ** 2) * t["wh"] * steel, 3), "computed", "ISO 7089 size x steel 7.85 g/cm3"
    if name == "heat_set_insert":
        t = parts.METRIC[p["size"]]
        brass = materials.get("brass")["density_g_cm3"] / 1000
        return round(pi4 * (t["iod"] ** 2 - t["d"] ** 2) * t["il"] * brass * 0.8, 2), "estimate", "envelope x brass 8.5 g/cm3 x 0.8 for knurl and thread"
    if name == "ball_bearing":
        bd, D, B = parts.BEARINGS[p["code"]]
        return round(pi4 * (D ** 2 - bd ** 2) * B * steel * 0.67, 1), "estimate", "ring envelope x steel x 0.67 (608: 12 g in maker tables)"
    if name in ("rod", "tube", "lead_screw"):
        L = p["length"]
        if name == "tube":
            od, w = p["od"], p["wall"]
            area = (od ** 2 - (od - 2 * w) ** 2) if p.get("square") else pi4 * (od ** 2 - (od - 2 * w) ** 2)
        else:
            area = pi4 * p["d"] ** 2 * (0.85 if name == "lead_screw" else 1)
        mat = p.get("material", "304")
        rho = materials.get(mat)["density_g_cm3"] / 1000
        return round(area * L * rho, 1), "computed" if name != "lead_screw" else "estimate", f"section x length x {mat} density"
    if name == "extrusion":
        kg_m = {"2020": 0.5, "2040": 0.9, "3030": 0.9, "4040": 1.5, "1010": 0.76, "1020": 1.32}[p["profile"]]
        return round(kg_m * p["length"], 1), "estimate", f"{kg_m} kg/m, typical maker tables"
    if name == "linear_rail":
        kg_m = {"MGN9": 0.38, "MGN12": 0.65, "MGN15": 1.06}[p["size"]]
        return round(kg_m * p["length"], 1), "estimate", f"{kg_m} kg/m, HIWIN MG catalogue (not read)"
    if name == "lipo":
        wh = 3.7 * p["cells"] * p["capacity_mah"] / 1000
        return round(wh / 0.13, 0), "estimate", "pack energy / 130 Wh/kg"
    if name == "magnet":
        return round(pi4 * p["d"] ** 2 * p["h"] * 0.0075, 2), "computed", "volume x NdFeB 7.5 g/cm3"
    if name == "spring":
        coils = p["free_length"] / (2.5 * p["wire"])
        return round(pi4 * p["wire"] ** 2 * math.pi * (p["od"] - p["wire"]) * coils * steel, 2), "estimate", "wire length at pitch 2.5 x wire x steel"
    return None


def electrical(model: str, params: dict) -> dict:
    """Pins and battery facts that follow from the parameters (a LiPo of any size)."""
    if model.rpartition(":")[2] != "lipo":
        return {}
    d = definition(model)
    p = d.resolve({k: v for k, v in params.items() if k in {q.name for q in d.params}})
    n, ah = p["cells"], p["capacity_mah"] / 1000
    src = "LiPo cell 3.0 to 4.2 V; burst limit C x capacity; cell resistance 12 mOhm.Ah x sqrt(50/C)"
    r = round(n * 0.012 / ah * math.sqrt(50.0 / p["c_rating"]), 4)  # ponytail: rule of thumb; a measured r_ohm replaces it
    return {"capacity_mah": p["capacity_mah"], "v_nom": round(3.7 * n, 2), "r_ohm": r,
            "pins": {"out": {"type": "power_out", "v": [round(3.0 * n, 2), round(4.2 * n, 2)], "i_max": round(p["c_rating"] * ah, 1),
                             "r_ohm": r, "kind": "estimate", "source": src}, "gnd": {"type": "gnd"}}}


# -- resolve -----------------------------------------------------------------------------------
def _split(d, params: dict) -> tuple[dict, dict]:
    names = {q.name for q in d.params}
    return {k: v for k, v in params.items() if k in names}, {k: v for k, v in params.items() if k not in names}


def _claim(d, params: dict, inline: dict) -> None:
    """`buy("m3_shcs", length=12)` puts `length` in the envelope; a model with that parameter takes it."""
    for q in d.params:
        if q.name in inline and q.name not in params and not isinstance(inline[q.name], (tuple, list)):
            params[q.name] = inline.pop(q.name)


def _meta_from(extra: dict, meta: dict) -> None:
    for k in META_KEYS:
        if k in extra:
            meta[k] = extra.pop(k)
    if extra:
        meta["params"] = extra


def _envelope(inline: dict) -> tuple | None:
    """`(Definition, params, form)` of the envelope given in code (`size`, or `dia` and `length`), else None."""
    from . import parts

    def mm(v, what):
        try:
            f = float(v)
        except (TypeError, ValueError):
            f = float("nan")
        if not (f > 0 and math.isfinite(f)):
            raise ValueError(f"{what} takes positive millimetres, got {v!r}")
        return f
    if "size" in inline:
        s = inline["size"]
        if not isinstance(s, (list, tuple)) or len(s) != 3:
            raise ValueError(f"size takes three numbers (x, y, z) in mm, got {s!r}")
        x, y, z = (mm(v, "size") for v in s)
        return parts.box, {"x": x, "y": y, "z": z}, "box"
    if "dia" in inline and "length" in inline:
        return parts.cylinder, {"d": mm(inline["dia"], "dia"), "h": mm(inline["length"], "length")}, "cylinder"
    return None


def _given_mass(inline: dict) -> dict:
    """The mass the design states, with its kind and source when it gives them (estimate, else)."""
    if "mass_g" not in inline:
        return {}
    from ..model import FACT_KINDS
    kind = str(inline.get("mass_kind") or "estimate")
    if kind not in FACT_KINDS:
        raise ValueError(f"mass_kind takes one of {', '.join(FACT_KINDS)}, got {kind!r}")
    return {"mass_g": float(inline["mass_g"]), "mass_kind": kind, "mass_src": str(inline.get("mass_src") or "given in the design")}


def _unknown(kind: str, key: str) -> KeyError:
    e = missing("catalog entry", key, keys(), "QUERY")
    use = (f"ref({key!r}, size=(x, y, z)) or dia= and length= for an object of the world" if kind == "reference" else
           f"buy({key!r}, size=(x, y, z), mass_g=M) for an item to buy, ref({key!r}, size=(x, y, z)) for one the user has")
    return KeyError(f"{e.args[0]}; or a stand-in: {use}")


# Words in a stand-in's key that say what it is, so its box is drawn as one (buy(..., form=F) says it outright).
FORM_WORDS = (("camera", ("cam",)), ("gps", ("gps", "gnss")), ("battery", ("battery", "lipo", "liion")),
              ("radio", ("radio", "transmitter")), ("board", ("board", "receiver", "vtx", "esc", "controller")))


def _form(key: str, params: dict) -> str:
    form = params.pop("form", None)
    if form is not None:
        return str(form)
    k = norm(key)
    return next((f for f, words in FORM_WORDS if any(w in k for w in words)), "box")


def _standin(kind: str, key: str, params: dict, inline: dict) -> tuple:
    from . import parts
    env = _envelope(inline)
    if env is None:
        raise _unknown(kind, key)
    d, p, form = env
    shown = _form(key, params) if form == "box" and kind != "reference" else "box"
    if shown != "box":
        d, p, form = parts.envelope, {**p, "form": shown}, shown
    given, extra = _split(d, params)
    p.update(given)
    meta: dict[str, Any] = {"name": key, "category": "stand-in", "standin": form}
    meta.update(_given_mass(inline))
    offer = {k: inline[k] for k in ("price", "supplier", "pn", "url", "date") if k in inline}
    if offer:
        meta["offer"] = offer
    _meta_from(extra, meta)
    if kind == "reference":
        d = definition(f"refs:{form}")
    return d, p, meta


def resolve(kind: str, key: str, params: dict | None = None, inline: dict | None = None) -> tuple:
    """`(Definition, params, meta)` for a catalog key, a library model name, or a stand-in from `inline`.

    Catalog parameters are defaults: the design's own `params` win. Raises KeyError, with the
    nearest keys, when the key is unknown and no envelope is given.
    """
    params, inline = dict(params or {}), dict(inline or {})
    for q in ("mass_kind", "mass_src"):  # buy(..., mass_g=M, mass_kind=K, mass_src=S) files these under params
        if q in params:
            inline[q] = params.pop(q)
    if kind == "reference":  # ref(KEY, size=...) files the envelope under params; a model's own `length` is claimed back
        for q in ("size", "dia", "length"):
            if q in params and q not in inline:
                inline[q] = params.pop(q)
    k = _index().get(norm(key))
    env = None
    if k is not None:
        e = _table()[k]
        d = definition(e["model"])
        _claim(d, params, inline)
        given, extra = _split(d, params)
        p = {**e["params"], **given}
        meta = {f: v for f, v in e.items() if f not in ("model", "params", "aliases")}
        meta["catalog"] = k
        meta = {f: (dict(v) if isinstance(v, dict) else v) for f, v in meta.items()}
        env = _envelope(inline)  # the design's own envelope wins over the catalog's model
    elif _envelope(inline):
        return _standin(kind, key, params, inline)
    else:
        try:
            d = definition(key)
        except KeyError:
            return _standin(kind, key, params, inline)
        _claim(d, params, inline)
        p, extra = _split(d, params)
        meta = {"name": key, "category": "library"}
        e = {"model": key}
    m = mass(e["model"], p)
    if m and ("mass_g" not in meta or p != e.get("params")):  # a listed mass holds only at the listed size
        meta.update(mass_g=m[0], mass_kind=m[1], mass_src=m[2])
    elif "mass_g" in meta and p != e.get("params"):
        # ponytail: no rule scales this mass with its parameters (a longer stepper); it is kept and
        # marked. Upgrade: a per-model mass rule in mass(), or a catalog entry for that size.
        changed = {q: v for q, v in p.items() if e["params"].get(q) != v}
        meta.update(mass_kind="estimate", mass_src=f"listed for the catalog size, not for {changed}: {meta['mass_src']}")
    meta.update(electrical(e["model"], p))
    meta.update(_given_mass(inline))  # the design's own number wins
    offer = {q: inline[q] for q in ("price", "supplier", "pn", "url", "date") if q in inline}
    if offer:
        meta["offer"] = offer
    _meta_from(extra, meta)
    if env:
        d, p, meta["envelope"] = env
        if kind == "reference":
            d = definition(f"refs:{meta['envelope']}")
    return d, p, meta
