"""anyshape build: evaluate the design and build every part that changed."""
from __future__ import annotations

from . import design, findings, shown

HELP = "evaluate and build; one line per part built, findings, timing"


def run(argv: list, ctx) -> int:
    if argv and argv[0] in ("-h", "--help"):
        ctx.text("anyshape build\n" + HELP)
        return 0
    if argv:
        return ctx.fail("usage", f"build takes no arguments, got {' '.join(argv)}", hint="anyshape build", status=2)
    d = design(ctx)
    if d is None:
        return 1
    stats = getattr(d, "stats", {}) or {}
    for b in stats.get("built", []):
        ctx.row("built", path=shown(b["path"]), definition=b["definition"], ms=b["ms"])
    errors, warns = findings(ctx, d.findings)
    leaves = d.leaves()
    ctx.row("build", rev=d.rev, nodes=stats.get("nodes"), parts=len(leaves),
            shapes=len({n.shape_key for n in leaves if n.shape_key}), built=len(stats.get("built", [])),
            errors=errors, warns=warns, ms=stats.get("ms"))
    return 1 if errors else 0
