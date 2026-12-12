"""anyshape unset PATH.PARAM ...: remove set opinions, back to the code's values."""
from __future__ import annotations

from . import changed, get, findings_at, locked, target
from ..project import ProjectError, split_target

HELP = "remove set values: PATH.PARAM ..., or PATH.* for every one at a path"
USAGE = "anyshape unset PATH.PARAM ...   (PATH.* removes all at PATH)"


def run(argv: list, ctx) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        if argv:
            ctx.text(f"{USAGE}\n{HELP}")
            return 0
        return ctx.fail("usage", "nothing to unset", hint=USAGE, status=2)
    try:
        sets = ctx.project.data.setdefault("set", {})
    except ProjectError as e:
        return ctx.fail(e.code, str(e), hint=e.hint)
    gone = []
    for a in argv:
        path, param = split_target(a)
        hit = [k for k in sets if split_target(k)[0] == path and param in ("*", split_target(k)[1])]
        if not hit:
            have = ", ".join(sorted(sets)) or "none"
            return ctx.fail("not_set", f"{a} is not set", hint=f"set now: {have}", status=1)
        if locked(ctx, path):
            return 2
        for k in hit:
            gone.append((k, sets.pop(k)))
    d = changed(ctx)
    for k, v in gone:
        p, q = split_target(k)
        n = get(d, p)
        ctx.row("unset", target=target(p, q), was=v, value=n.params.get(q) if n is not None else None)
    return 1 if findings_at(ctx, d, sorted({split_target(k)[0] for k, _ in gone})) else 0
