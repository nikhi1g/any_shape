"""Engineering materials: density, stiffness, strength, price, and how each can be made.

    get("PETG")["density_g_cm3"]   -> 1.27
    get("6061")["facts"]["yield_mpa"] -> {"kind": "datasheet", "source": "...", "url": "..."}

Units: g/cm3, MPa, USD/kg. Every number carries its kind and source in `facts`.
"""
from __future__ import annotations

from functools import lru_cache

from ._data import load, missing, norm

NUMBERS = ("density_g_cm3", "modulus_mpa", "yield_mpa", "ultimate_mpa", "poisson", "price_usd_kg")

# Common names an agent or a person types for the same stock.
ALIASES = {
    "6061": "6061-T6", "al6061": "6061-T6", "aluminium": "6061-T6", "aluminum": "6061-T6", "al": "6061-T6",
    "7075": "7075-T6", "al7075": "7075-T6", "5052": "5052-H32", "al5052": "5052-H32",
    "steel": "mild_steel", "a36": "mild_steel", "1018": "mild_steel", "mildsteel": "mild_steel",
    "stainless": "304", "ss304": "304", "stainless304": "304", "ss316": "316", "stainless316": "316",
    "c36000": "brass", "c11000": "copper", "titanium": "ti_grade5", "ti64": "ti_grade5",
    "ti6al4v": "ti_grade5", "titaniumgrade5": "ti_grade5", "grade5": "ti_grade5",
    "pmma": "acrylic", "plexiglass": "acrylic", "polycarbonatesheet": "pc_sheet", "lexan": "pc_sheet",
    "polycarbonate": "PC", "delrin": "POM", "acetal": "POM", "nylon": "PA12", "nylon12": "PA12",
    "pa": "PA12", "tpu": "TPU95A", "carbonfibre": "cf_plate", "carbonfiber": "cf_plate",
    "carbonfibreplate": "cf_plate", "carbonfiberplate": "cf_plate", "cf": "cf_plate",
    "g10": "FR4", "fr4": "FR4", "birchplywood": "plywood", "ply": "plywood", "sla": "resin",
    "standardresin": "resin", "photopolymer": "resin", "spf": "lumber", "2x4": "lumber", "wood": "lumber",
    "pine": "lumber", "softwood": "lumber", "timber": "lumber",
    "foam": "foam_board", "foamboard": "foam_board", "depron": "foam_board", "xps": "foam_board",
}


@lru_cache(maxsize=1)
def _table() -> dict:
    raw = load("materials.json")
    sources = raw["_sources"]
    out = {}
    for key, rec in raw.items():
        if key.startswith("_"):
            continue
        d = {"key": key}
        facts = {}
        for k, v in rec.items():
            if k in NUMBERS:
                value, kind, src = v
                d[k] = value
                s = sources[src]
                facts[k] = {"kind": kind, "source": s["title"], "url": s["url"], "read": s["read"]}
            else:
                d[k] = v
        d["facts"] = facts
        out[key] = d
    return out


@lru_cache(maxsize=1)
def _index() -> dict:
    idx = {norm(k): k for k in _table()}
    for a, k in ALIASES.items():
        idx.setdefault(norm(a), k)
    for k, d in _table().items():
        idx.setdefault(norm(d["name"]), k)
    return idx


def key(name: str) -> str:
    """The canonical key for any spelling or alias; KeyError with suggestions when unknown."""
    k = _index().get(norm(name))
    if k is None:
        raise missing("material", name, list(_table()))
    return k


def get(name: str) -> dict:
    """One material as a new dict: numbers at the top, their kind and source under `facts`."""
    d = _table()[key(name)]
    return {**d, "facts": {k: dict(v) for k, v in d["facts"].items()}, "processes": list(d["processes"])}


def all() -> list[dict]:  # noqa: A001 (contract name)
    """Every material, in file order."""
    return [get(k) for k in _table()]


def density_g_mm3(name: str) -> float:
    """Density in g/mm3, the unit a volume in mm3 needs."""
    return _table()[key(name)]["density_g_cm3"] / 1000.0
