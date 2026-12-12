"""A number typed with a unit, in a parameter's own unit: 1in on a mm parameter is 25.4."""
from __future__ import annotations

import math
import re

UNITS = {  # name: (dimension, size in SI)
    "mm": ("length", 1e-3), "millimeter": ("length", 1e-3), "cm": ("length", 1e-2),
    "m": ("length", 1.0), "in": ("length", 0.0254),
    "deg": ("angle", math.pi / 180), "rad": ("angle", 1.0),
    "g": ("mass", 1e-3), "kg": ("mass", 1.0), "lb": ("mass", 0.45359237),
    "N": ("force", 1.0), "Nm": ("torque", 1.0),
}
_QTY = re.compile(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([A-Za-z]+)\s*$")


class UnitError(ValueError):
    pass


def quantity(text: str, unit: str | None):
    """`text` in `unit` when it is a number with a known unit, else None; UnitError on the wrong dimension."""
    m = _QTY.match(text)
    if not m or m.group(2) not in UNITS:
        return None
    dim, size = UNITS[m.group(2)]
    if unit not in UNITS:
        raise UnitError(f"{text.strip()} is a {dim}; this parameter takes {unit or 'a bare number'}")
    want, own = UNITS[unit]
    if dim != want:
        raise UnitError(f"{text.strip()} is a {dim}; this parameter is a {want} in {unit}")
    v = float(f"{float(m.group(1)) * size / own:.12g}")
    if not math.isfinite(v):  # 1e400mm: past float range, and int() of it raises
        raise UnitError(f"{text.strip()} is past the largest number a parameter holds")
    return v


def dollars(text) -> float:
    """A dollar amount as typed: 1200, $1,200 or 1,200.50; ValueError when it is not one."""
    t = str(text).strip()
    t = t[1:].lstrip() if t.startswith("$") else t
    if not re.fullmatch(r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d*)(?:\.\d*)?(?:[eE][-+]?\d+)?", t):
        raise ValueError(f"not a dollar amount: {text!r}")
    v = float(t.replace(",", ""))
    if not math.isfinite(v):  # 1e400 reads as inf, which no project file can hold as JSON
        raise ValueError(f"not a dollar amount: {text!r}")
    return v
