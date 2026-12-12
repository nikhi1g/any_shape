"""anyshape tree: the design tree, one node per line."""
from __future__ import annotations

from . import design, node_or_fail, num, shown
from ..core.mates import says

HELP = "the design tree: path kind definition mass cost"
USAGE = "anyshape tree [PATH] [--depth N]"


def costs(d) -> dict:
    """path -> US dollars for every node the bill of materials prices; assemblies sum their parts.

    A line's extended cost is shared evenly among its paths. Empty when the BOM cannot run.
    """
    try:
        from ..bom import rollup
        lines = rollup(d)["lines"]
    except Exception:  # noqa: BLE001 -- a listing must not fail on a costing problem
        return {}
    own: dict = {}
    for ln in lines:
        ext, paths = ln.get("ext_usd"), ln.get("paths") or []
        if ext is not None and paths:
            for p in paths:
                own[p] = own.get(p, 0.0) + float(ext) / len(paths)
    out: dict = {}

    def total(n) -> float | None:
        vals = [v for v in (total(c) for c in n.children) if v is not None]
        mine = own.get(n.path)
        if mine is not None:
            vals.append(mine)
        if vals:
            out[n.path] = sum(vals)
            return out[n.path]
        return None

    total(d.root)
    return out


def run(argv: list, ctx) -> int:
    path, depth = "", None
    args = list(argv)
    while args:
        a = args.pop(0)
        if a in ("-h", "--help"):
            ctx.text(f"{USAGE}\n{HELP}")
            return 0
        if a == "--depth" or a.startswith("--depth="):
            v = a.partition("=")[2] or (args.pop(0) if args else "")
            if not v.isdigit():
                return ctx.fail("usage", f"--depth needs a whole number, got {v!r}", hint=USAGE, status=2)
            depth = int(v)
        elif a.startswith("-"):
            return ctx.fail("usage", f"unknown option {a}", hint=USAGE, status=2)
        else:
            path = a.strip("/")
    d = design(ctx)
    if d is None:
        return 1
    start = node_or_fail(ctx, d, path)
    if start is None:
        return 2
    base = start.path.count("/") + (1 if start.path else 0)
    broken = {f.path for f in d.findings if f.severity == "error"}
    cost = costs(d)
    for n in start.walk():
        level = n.path.count("/") + (1 if n.path else 0) - base
        if depth is not None and level > depth:
            continue
        p = n.props or {}
        ctx.row("node", path=shown(n.path), kind=n.kind, definition=n.definition or None,
                qty=n.qty if n.qty != 1 else None,
                parts=p.get("parts") if not n.is_leaf else None,
                mass_g=num(p.get("mass_g")) if p.get("mass_g") is not None else None,
                unknown_mass=p.get("unknown_mass") or None,  # a total that leaves parts out says so
                cost_usd=round(cost[n.path], 2) if n.path in cost else None,
                mate=says(n.meta["mate"]) if n.meta.get("mate") else None,  # a mate holds it: place PATH --clear
                error=True if n.path in broken else None)
    return 1 if broken else 0
