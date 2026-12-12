"""Checks the `check` owner runs by name: `anyshape.sim.checks:stability`."""
from __future__ import annotations

import math

from ..model import Finding


def stability(design) -> list[Finding]:
    """Does the design stand on level ground, on the slope `settings.struct.slope_deg`, and against a
    sideways push of `settings.struct.push_n` newtons at `settings.struct.push_at` [x, y, z]
    (default: the top of the design above its centre of mass)?

    A design that tips on level ground is an error; one that tips on the stated slope or under the
    stated push is a warning. The critical slope is always reported.
    """
    from .statics import bodies
    proj = design.project
    setting = proj.setting if proj is not None else (lambda k, d=None: d)
    chosen = setting("struct.path", None)
    try:
        groups = [[chosen] if isinstance(chosen, str) else list(chosen)] if chosen else bodies(design)
        if not chosen and len(groups) == 1:
            groups = [[design.root.path]]  # one machine: name it by the root, not by its parts
    except Exception as e:
        return [_skipped("", e)]
    out = []
    for g in groups:
        out += _stability(design, g if len(g) > 1 else g[0], setting)
    return out


def _skipped(where: str, e: Exception) -> Finding:
    return Finding("error", "stability.skipped", where, f"stability could not run: {type(e).__name__}: {e}",
                   hint="reproduce with `anyshape check --only stability`")


def _worst(design, path, stand, flat: bool, **kw) -> dict:
    """The tipping result with the payload riding on it or without, whichever is closer to tipping: a
    load may be on board or not (a full or an empty dish)."""
    from .statics import tipping
    full = tipping(design, path=path, stand=stand, **kw)
    if not full.get("payload"):
        return full
    empty = {**tipping(design, path=path, stand=stand, payload=False, **kw), "without": full["payload"]}

    def key(r):
        m = r["critical_slope_deg"] if flat else r["margin_mm"]
        return (r["stable"], -math.inf if m is None else m)
    return min(full, empty, key=key)


def _load(r) -> str:
    if r.get("without"):
        return f" without {', '.join(r['without'])}"
    if r.get("payload"):
        return f" carrying {', '.join(r['payload'])}"
    return ""


def _stability(design, path, setting) -> list[Finding]:
    from .statics import NothingStands, stance
    where = path if isinstance(path, str) else ",".join(path)
    slope = float(setting("struct.slope_deg", 0.0) or 0.0)
    push = float(setting("struct.push_n", 0.0) or 0.0)
    try:
        stand = stance(design, path)
        flat = _worst(design, path, stand, True)
    except NothingStands as e:
        return [Finding("info", "stability.skipped", where, f"stability could not run: {e}")]
    except Exception as e:
        return [_skipped(where, e)]
    kind = flat["mass_kind"]
    if not flat["stable"]:
        return [Finding("error", "stability.tips", where, f"tips on level ground{_load(flat)} over the edge {flat['axis']}",
                        value=flat["margin_mm"], limit=0.0, unit="mm", kind=kind,
                        hint="widen the base or lower the centre of mass")]
    out = [Finding("info", "stability.margin", where, f"stands{_load(flat)}; tips on a slope of "
                   f"{flat['critical_slope_deg']} deg in the worst direction", value=flat["margin_mm"], limit=0.0,
                   unit="mm", kind=kind)]
    if slope > 0:
        s = _worst(design, path, stand, False, slope_deg=slope)
        if not s["stable"]:
            out.append(Finding("warn", "stability.slope", where, f"tips on a {slope} deg slope{_load(s)} over {s['axis']}",
                               value=flat["critical_slope_deg"], limit=slope, unit="deg", kind=kind,
                               hint="widen the base or lower the centre of mass"))
    if push > 0:
        at = setting("struct.push_at", None)
        if at is None:
            top = max(i["shape"].bounding_box().max.Z for i in stand["items"] if not i.get("payload"))
            at = [flat["com"][0], flat["com"][1], top]
        p = _worst(design, path, stand, False, force=push, at=at)
        if not p["stable"]:
            out.append(Finding("warn", "stability.push", where, f"a push of {push} N at {at}{_load(p)} tips it",
                               value=p["margin_mm"], limit=0.0, unit="mm", kind=kind,
                               hint="widen the base, lower the centre of mass, or add weight low down"))
    return out
