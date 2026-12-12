"""`anyshape remove PATH`: take out a child that was added by hand, and a hand shape it was the last user of."""
from __future__ import annotations

from . import record

HELP = "remove a child added by hand: remove PATH"


def run(argv: list[str], ctx) -> int:
    from anyshape.direct import edit
    from anyshape.project import ProjectError
    if len(argv) != 1:
        return ctx.fail("usage", "remove PATH", status=2)
    try:
        p = ctx.project
        freed = edit.remove_child(p, argv[0])["freed"]
    except ProjectError as e:
        return ctx.fail(e.code, str(e), hint=e.hint)
    except edit.OpError as e:
        return ctx.fail("bad_value", str(e), hint=getattr(e, "hint", ""), status=2)
    p.save(**record(ctx))
    ctx.emit("scene", {})
    ctx.row("removed", path=argv[0].strip("/"), shapes=",".join(freed) or None,  # shapes it was the last user of
            hint="undo brings it back")
    return 0
