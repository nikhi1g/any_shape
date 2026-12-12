"""`anyshape drop PATH...`: the lowest point of each part comes to rest on the ground of its parent (z = 0)."""
from __future__ import annotations

from . import by_hand

HELP = "rest parts on the ground plane of their parent: drop PATH..."


def run(argv: list[str], ctx) -> int:
    from anyshape.direct import arrange
    if not argv:
        return ctx.fail("usage", "drop PATH...", hint="anyshape tree lists the paths", status=2)
    return by_hand(ctx, lambda p, d: arrange.drop(p, d, argv))
