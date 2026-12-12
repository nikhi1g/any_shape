"""`anyshape ungroup PATH`: the members of a group back as parts, each where it is now."""
from __future__ import annotations

from . import by_hand

HELP = "take a group apart into the parts it was made of: ungroup PATH"


def run(argv: list[str], ctx) -> int:
    from anyshape.direct import arrange
    if len(argv) != 1:
        return ctx.fail("usage", "ungroup PATH", hint="anyshape tree lists the paths", status=2)
    return by_hand(ctx, lambda p, d: arrange.ungroup(p, d, argv[0]))
