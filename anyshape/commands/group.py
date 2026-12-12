"""`anyshape group PATH PATH... [name=NAME]`: hand shapes in one assembly become one hand shape.

Each member is built whole, the solids are joined, and each hole (`shape set NAME hole=true`) is cut
out of them. The members stay in the project as shapes, so `ungroup` gives them back.
"""
from __future__ import annotations

from . import by_hand

HELP = "join hand shapes into one and cut the holes out: group PATH PATH... [name=NAME]"


def run(argv: list[str], ctx) -> int:
    from anyshape.direct import arrange, edit
    paths = [a for a in argv if "=" not in a]
    if len(paths) < 2:
        return ctx.fail("usage", "group PATH PATH... [name=NAME]", hint="anyshape tree lists the paths", status=2)
    made: list = []

    def do(p, d):
        kv = dict(a.split("=", 1) for a in argv if "=" in a)
        if set(kv) - {"name"}:
            raise edit.EditError(sorted(set(kv) - {"name"})[0], "name=NAME")
        made.extend(arrange.group(p, d, paths, kv.get("name")))
        return made
    code = by_hand(ctx, do)
    if code:
        return code
    from .shape import _report
    return _report(ctx, ctx.project, made[0][1]["shape"])
