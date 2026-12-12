"""`anyshape unlock PATH...`: let locked parts be changed by hand again.

The lock is kept in the project file and holds for everything under PATH."""
from __future__ import annotations

from . import by_hand

HELP = "let locked parts be changed by hand again: unlock PATH..."


def run(argv: list[str], ctx) -> int:
    from anyshape.direct import arrange
    if not argv:
        return ctx.fail("usage", "unlock PATH...", hint="anyshape tree lists the paths", status=2)
    return by_hand(ctx, lambda p, d: arrange.lock(p, d, argv, False))
