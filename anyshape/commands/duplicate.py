"""`anyshape duplicate PATH [pos=x,y,z]`: a second part like one added by hand, with its own shape.

The copy stands beside the original, one box width and a grid step along x, unless `pos` says where
in the parent. A hand shape is copied under a fresh name, so editing one leaves the other alone.
"""
from __future__ import annotations

from . import by_hand

HELP = "copy a part added by hand: duplicate PATH [pos=x,y,z]"


def run(argv: list[str], ctx) -> int:
    from anyshape.direct import arrange, edit

    def do(p, d):
        kv = edit.parse_kv(argv[1:])
        if set(kv) - {"pos"}:
            raise edit.EditError(sorted(set(kv) - {"pos"})[0], "pos=x,y,z")
        return arrange.duplicate(p, d, argv[0], kv.get("pos"))
    if not 1 <= len(argv) <= 2:
        return ctx.fail("usage", "duplicate PATH [pos=x,y,z]", hint="anyshape tree lists the paths", status=2)
    return by_hand(ctx, do)
