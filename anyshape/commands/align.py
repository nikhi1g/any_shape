"""`anyshape align PATH PATH... [x=min|mid|max] [y=..] [z=..] [to=PATH]`: line parts up by their boxes.

Boxes are measured in the frame of the parent the parts share. Without `to`, the box around all of
them is the reference; `to` names one that stays, and the others come to it.
"""
from __future__ import annotations

from . import by_hand

HELP = "line parts up by their boxes: align PATH PATH... [x=min|mid|max] [y=..] [z=..] [to=PATH]"
USAGE = "align PATH PATH... [x=min|mid|max] [y=min|mid|max] [z=min|mid|max] [to=PATH]"


def run(argv: list[str], ctx) -> int:
    from anyshape.direct import arrange, edit
    paths = [a for a in argv if "=" not in a]
    if not paths or len(paths) == len(argv):
        return ctx.fail("usage", USAGE, hint="name the parts, then one axis or more: align lid base x=mid y=mid", status=2)

    def do(p, d):
        kv = dict(a.split("=", 1) for a in argv if "=" in a)
        to = kv.pop("to", None)
        bad = sorted(set(kv) - set("xyz"))
        if bad:
            raise edit.EditError(bad[0], "x, y, z (each min, mid or max) or to=PATH")
        if not kv:
            raise edit.EditError("x", "one axis or more, such as x=mid")
        return arrange.align(p, d, paths, kv, to)
    return by_hand(ctx, do)
