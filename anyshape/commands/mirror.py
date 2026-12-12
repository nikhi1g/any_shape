"""`anyshape mirror PATH ... x|y|z`: turn parts into their mirror image, where they are."""
from __future__ import annotations

from . import by_hand

HELP = "turn parts into their mirror image across an axis, in place: mirror PATH ... x|y|z"


def run(argv: list[str], ctx) -> int:
    from anyshape.direct import flip
    if len(argv) < 2 or argv[-1] not in ("x", "y", "z"):
        return ctx.fail("usage", "mirror PATH ... x|y|z", hint="the axis of their parent, last: mirror bracket x", status=2)
    return by_hand(ctx, lambda p, d: flip.mirror(p, d, argv[:-1], argv[-1]))
