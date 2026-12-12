"""`anyshape print [PATH] [--no-slice]`: print files, orientation, time and filament."""
from __future__ import annotations

import os

HELP = "print files for printed parts: orientation, fit, STL and 3MF, time and filament"


def run(argv: list[str], ctx) -> int:
    flags = {a for a in argv if a.startswith("--")}
    args = [a for a in argv if not a.startswith("--")]
    if flags - {"--no-slice"} or len(args) > 1:
        return ctx.fail("usage", f"unknown argument {(sorted(flags - {'--no-slice'}) or args[1:])[0]}",
                        "anyshape print [PATH] [--no-slice]", status=2)
    from . import design as get_design
    d = get_design(ctx)
    if d is None:
        return 1
    path = args[0].strip("/") if args else ""
    try:
        d.node(path)
    except KeyError as e:
        return ctx.fail("no_node", e.args[0] if e.args else str(e), hint="anyshape tree", status=2)
    from ..fab.printing import prepare
    try:
        rows = prepare(d, path, slice="--no-slice" not in flags)
    except ValueError as e:  # a bad printer setting: said once, not per part
        return ctx.fail("settings", str(e), hint="anyshape project settings.printer.KEY=VALUE", status=2)
    if not rows:
        ctx.row("print", parts=0, msg="no printed parts here; name one by path to print it anyway")
        return 0
    if any(r.get("gcode") for r in rows):  # a fresh slice knows the printed mass: refill and tell the window
        try:
            from ..core.measure import fill
            fill(d)
            ctx.emit("scene", {"rev": d.rev})
        except Exception:
            pass  # the mass updates at the next build
    base = ctx.project.dir
    rel = lambda p: os.path.relpath(p, base) if p else None  # noqa: E731
    failed = 0
    for r in rows:
        failed += not r["fits"] and not (r.get("pieces") and all(pc["fits"] for pc in r["pieces"]))
        if r.get("error"):
            ctx.row("print", path=r["path"] or "/", error=r["error"])
            continue
        ctx.row("print", path=r["path"] or "/", qty=r["qty"] if r.get("qty", 1) > 1 else None,
                also=r.get("paths", [])[1:] or None,
                up=r["up"], turn=r["turn_deg"] or None, size=r["size"],
                fits=r["fits"], g=r["grams"], h=r["time_h"], kind=r["kind"],
                overhang_mm2=r["overhang_mm2"] or None, support_cm3=round(r["support_mm3"] / 1000, 1) or None,
                split=r.get("split", {}).get("pieces"), dowels=len(r["pins"]) if r.get("pins") else None,
                slicer=r.get("slicer"),
                warn=",".join(r["warnings"]) if r.get("warnings") else None)
        for k in ("3mf", "stl", "gcode"):
            if r.get(k):
                ctx.row("file", path=r["path"] or "/", file=rel(r[k]))
        for pc in r.get("pieces", []):
            ctx.row("piece", path=r["path"] or "/", n=pc["piece"], up=pc["up"], size=pc["size"], fits=pc["fits"],
                    file=rel(pc["3mf"]))
    g = sum(r["grams"] * r.get("qty", 1) for r in rows)
    h = sum(r["time_h"] * r.get("qty", 1) for r in rows)
    kinds = {r.get("kind") for r in rows if not r.get("error")}
    ctx.row("total", parts=sum(r.get("qty", 1) for r in rows), g=round(g, 1), h=round(h, 2),
            kind="computed" if kinds == {"computed"} else "estimate", failing=failed or None)
    return 1 if failed else 0
