"""What the person has selected in the window: paths, and the face, edge and point clicked; one
face or edge of one part is measured too."""
from __future__ import annotations

HELP = "what the person has selected in the window"


def run(argv, ctx) -> int:
    if argv:
        return ctx.fail("usage", f"selection takes no arguments, got {argv[0]!r}", status=2)
    from .view import windows
    if not windows(ctx):
        return ctx.fail("view.no_window", "no window is open", hint="anyshape open")
    r = ctx.ask_ui("selection", {}, timeout=5.0)
    if r is None:
        return ctx.fail("view.no_answer", "the window did not answer", hint="is it still loading?")
    point, paths = r.get("point"), r.get("paths") or []
    ctx.row("selection", paths=paths, face=r.get("face"), edge=r.get("edge"),
            point=[round(float(v), 3) for v in point] if point else None)
    pick = next((k for k in ("face", "edge") if isinstance(r.get(k), int)), None)
    if len(paths) == 1 and paths[0] and pick:  # one face or edge of one part: say what it is
        from . import measure
        return measure.run([paths[0], f"--{pick}", str(r[pick])], ctx)
    return 0
