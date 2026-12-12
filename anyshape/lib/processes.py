"""Ways to make a part: limits (wall, tolerance, size), files a maker needs, rough rates.

    get("fdm")["max_size_mm"]  -> [250, 210, 220]
    get("fdm")["materials"]    -> ["PLA", "PETG", ...]   (from the materials table)
"""
from __future__ import annotations

from functools import lru_cache

from ._data import load, missing, norm

NUMBERS = ("min_wall_mm", "tolerance_mm", "max_size_mm", "rate_usd_h", "setup_usd")
ALIASES = {"3dprint": "fdm", "print": "fdm", "fff": "fdm", "resin": "sla", "msla": "sla",
           "mill": "cnc_mill", "cnc": "cnc_mill", "milling": "cnc_mill", "lathe": "cnc_lathe",
           "turning": "cnc_lathe", "router": "cnc_router", "laser": "laser_cut", "lasercutting": "laser_cut",
           "sheetmetal": "sheet_metal", "bend": "sheet_metal", "welding": "weld", "manual": "hand"}


@lru_cache(maxsize=1)
def _table() -> dict:
    from . import materials
    raw = load("processes.json")
    sources = raw["_sources"]
    mats = materials.all()
    out = {}
    for key, rec in raw.items():
        if key.startswith("_"):
            continue
        d, facts = {"key": key}, {}
        for k, v in rec.items():
            if k in NUMBERS:
                value, kind, src = v
                d[k] = value
                s = sources[src]
                facts[k] = {"kind": kind, "source": s["title"], "url": s["url"], "read": s["read"]}
            else:
                d[k] = v
        d["materials"] = [m["key"] for m in mats if key in m["processes"]]
        d["facts"] = facts
        out[key] = d
    return out


def key(name: str) -> str:
    t = _table()
    n = norm(name)
    for k in t:
        if norm(k) == n:
            return k
    k = ALIASES.get(n)
    if k is None:
        raise missing("process", name, list(t))
    return k


def get(name: str) -> dict:
    """One process as a new dict: numbers at the top, their kind and source under `facts`."""
    d = _table()[key(name)]
    return {**d, "facts": {k: dict(v) for k, v in d["facts"].items()},
            "materials": list(d["materials"]), "files": list(d["files"])}


def all() -> list[dict]:  # noqa: A001 (contract name)
    return [get(k) for k in _table()]
