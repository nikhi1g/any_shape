"""`calc NAME k=v ... | calc --list [QUERY] | calc NAME --help`: engineering formulas with sources.
`calc stack dims="10+-0.1, 20+0.05-0, -29.8"` is the tolerance stack (worst case and RSS)."""
from __future__ import annotations

HELP = "engineering formulas with their units, validity and sources: calc NAME k=v | calc --list"


def run(argv, ctx) -> int:
    from ..sim import calc

    if not argv or argv[0] in ("--list", "-l", "list"):
        q = " ".join(argv[1:]).lower()
        for f in calc.FORMULAS.values():
            if q and q not in f.name and q not in f.doc.lower():
                continue
            ctx.row("formula", name=f.name, inputs=",".join(f.inputs), out=",".join(f.outputs), doc=f.doc)
        return 0
    name, rest = argv[0], argv[1:]
    f = calc.FORMULAS.get(name)
    if f is not None and any(a in ("--help", "-h") for a in rest):
        ctx.row("formula", name=f.name, doc=f.doc, source=f.source, valid=f.valid)
        for k, s in f.inputs.items():
            ctx.row("in", name=k, unit=s.unit or None, default=s.default, lo=s.lo, hi=s.hi, doc=s.doc or None)
        for k, u in f.outputs.items():
            ctx.row("out", name=k, unit=u or None)
        return 0
    kv = {}
    for a in rest:
        k, eq, v = a.partition("=")
        last = next(reversed(kv), None)
        if not eq and last and f and getattr(f.inputs.get(last), "parse", None):
            kv[last] += "," + a  # dims=10+-0.1, 20 -29.8 unquoted: the shell split one list
            continue
        if not eq:
            return ctx.fail("usage", f"expected k=v, got {a!r}", f"calc {name} --help lists the inputs", 2)
        kv[k] = v
    try:
        r = calc.run(name, **kv)
    except calc.OutOfRange as e:
        return ctx.fail("calc.range", str(e), f"calc {name} --help")
    except ValueError as e:
        return ctx.fail("calc", str(e), f"calc {name} --help" if f else "calc --list", 2)
    ctx.row("calc", name=name, **{k: _show(v) for k, v in r["out"].items() if k in f.outputs})
    units = {k: u for k, u in r["units"].items() if u}
    if units:
        ctx.row("units", **units)
    for w in r["warn"]:
        ctx.row("warn", code="calc.validity", msg=w)
    ctx.row("source", kind=r["kind"], ref=r["source"], valid=r["valid"])
    return 0


def _show(v):
    """Four significant figures; a value that needs an input not given (NaN) is left out; infinity is "inf"."""
    if isinstance(v, float) and not isinstance(v, bool):
        if v != v:
            return None
        if abs(v) == float("inf"):
            return "inf" if v > 0 else "-inf"
        return float(f"{v:.4g}")
    return v
