"""anyshape swap PATH DEFINITION|--clear: replace what a node is."""
from __future__ import annotations

import difflib

from . import changed, get, design, findings_at, locked, node_or_fail, shown

HELP = "replace what a node is: a module:function, shape:NAME or catalog key; --clear undoes it"
USAGE = "anyshape swap PATH DEFINITION | anyshape swap PATH --clear"


def known(ctx, d, what: str) -> str | None:
    """None when `what` names something a node can be, else why not."""
    if what.startswith("shape:"):
        shapes = ctx.project.data.get("shapes") or {}
        name = what[len("shape:"):]
        return None if name in shapes else f"no shape {name!r}; shapes: {', '.join(sorted(shapes)) or 'none'}"
    if ":" in what and what.split(":")[0] in {r.split(":")[0] for r in d.library}:
        if what in d.library:
            return None
        near = difflib.get_close_matches(what, list(d.library), n=3)
        return f"no definition {what}" + (f"; did you mean {', '.join(near)}?" if near else "")
    try:  # a catalog key: let the library say whether it knows it
        from ..lib import catalog
        if hasattr(catalog, "lookup"):
            catalog.lookup(what)
    except KeyError as e:
        return e.args[0] if e.args else str(e)
    except ImportError:
        pass
    return None


def run(argv: list, ctx) -> int:
    if len(argv) != 2 or argv[0] in ("-h", "--help"):
        if argv and argv[0] in ("-h", "--help"):
            ctx.text(f"{USAGE}\n{HELP}")
            return 0
        return ctx.fail("usage", "swap takes PATH and a DEFINITION or --clear", hint=USAGE, status=2)
    d = design(ctx)
    if d is None:
        return 1
    raw, what = argv[0], argv[1]
    swaps = ctx.project.data.setdefault("swap", {})
    path = "" if raw == "/" else raw.strip("/")
    if locked(ctx, path, inside=True):
        return 2
    if what == "--clear":
        if path not in swaps:
            return ctx.fail("not_swapped", f"{shown(path)} is not swapped",
                            hint=f"swapped now: {', '.join(sorted(swaps)) or 'none'}")
        was = swaps.pop(path)
    else:
        n = node_or_fail(ctx, d, path)
        if n is None:
            return 2
        why = known(ctx, d, what)
        if why:
            return ctx.fail("no_definition", why, hint="anyshape lib QUERY lists catalog keys", status=2)
        was = swaps.get(path)
        swaps[path] = what
    d = changed(ctx)
    n = get(d, path)
    ctx.row("swap", path=shown(path), definition=n.definition if n is not None else None, was=was)
    return 1 if findings_at(ctx, d, [path]) else 0
