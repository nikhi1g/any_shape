"""anyshape diff A [B]: what differs between two variants of the design.

A and B are config names or `@N`, the project as it was N saves ago; B is the design now when left
out. One row per difference, in tree order: `node` (a part added, removed or swapped), `param`,
`pose`, `moved` (a node whose frame changed while what it hangs from did not; `turned` when its
rotation changed), then the root's `mass_g` and `cost_usd` when they differ, and `diff` with the
count.
"""
from __future__ import annotations

import json

from . import design, num, shown
from .config import FIELDS

HELP = "what differs between two configs or saved revisions: parts, parameters, poses, moves, mass, cost"
USAGE = "anyshape diff A [B]   (A, B: a config name, or @N for N saves ago; B is now when left out)"


def variant(ctx, spec: str):
    """The design of a config name or `@N`; raises LookupError naming what there is."""
    from ..core import build
    from ..project import Project
    p = ctx.project
    if spec.startswith("@"):
        n = spec[1:]
        data = p.saved(int(n)) if n.isdigit() else None
        if data is None:
            kept = len(list((p.state / "history" / "undo").glob("*.json")))
            raise LookupError(f"{spec}: no such save; {kept} saves back are kept")
    else:
        configs = p.data.get("configs") or {}
        if not isinstance(configs, dict) or spec not in configs:
            have = ", ".join(configs) if isinstance(configs, dict) else ""
            raise LookupError(f"no config {spec!r}; configs: {have or 'none'}")
        data = json.loads(json.dumps(p.data))
        for f in FIELDS:  # as `config load` would make it
            if f in configs[spec]:
                data[f] = json.loads(json.dumps(configs[spec][f] or {}))
    return build(Project(p.dir, data))


def moved(x, y) -> bool:
    return any(abs(p - q) > 1e-6 for p, q in zip(x.world, y.world))


def turned(x, y) -> bool:
    return any(abs(x.world[i] - y.world[i]) > 1e-9 for i in (0, 1, 2, 4, 5, 6, 8, 9, 10))


def carried(path: str, y, na: dict, nb: dict) -> bool:
    """Moved only because what it hangs from moved: its parent, or the sibling it sits on."""
    for up in (path.rpartition("/")[0] if path else None, y.meta.get("on")):
        if up is not None and up in na and up in nb and moved(na[up], nb[up]):
            return True
    return False


def run(argv: list, ctx) -> int:
    if not argv or argv[0] in ("-h", "--help") or len(argv) > 2:
        if argv and argv[0] in ("-h", "--help"):
            ctx.text(f"{USAGE}\n{HELP}")
            return 0
        return ctx.fail("usage", "diff takes one or two variants", hint=USAGE, status=2)
    now = design(ctx)
    if now is None:
        return 1
    try:
        a = variant(ctx, argv[0]) if argv[0] not in ("@0", "now") else now
        b = variant(ctx, argv[1]) if len(argv) > 1 and argv[1] not in ("@0", "now") else now
    except LookupError as e:
        return ctx.fail("no_variant", e.args[0], hint="anyshape config list", status=1)
    na = {n.path: n for n in a.root.walk()}
    nb = {n.path: n for n in b.root.walk()}
    order = list(nb) + [p for p in na if p not in nb]
    count = 0
    for path in order:
        x, y = na.get(path), nb.get(path)
        parent = path.rpartition("/")[0] if path else None
        if x is None or y is None or x.definition != y.definition:
            if parent is None or (parent in na and parent in nb and na[parent].definition == nb[parent].definition):
                ctx.row("node", path=shown(path), a=x.definition if x else "-", b=y.definition if y else "-")
                count += 1
            continue
        for k in [k for k in y.params if x.params.get(k) != y.params[k]]:
            ctx.row("param", path=shown(path), name=k, a=num(x.params.get(k)), b=num(y.params[k]))
            count += 1
        jx, jy = (x.joint or {}).get("value"), (y.joint or {}).get("value")
        if jx != jy:
            ctx.row("pose", path=shown(path), a=num(jx), b=num(jy))
            count += 1
        elif moved(x, y) and not carried(path, y, na, nb):
            from ..core.frames import origin
            ctx.row("moved", path=shown(path), a=num(list(origin(x.world))), b=num(list(origin(y.world))),
                    turned=True if turned(x, y) else None)
            count += 1
    ma, mb = a.root.props.get("mass_g"), b.root.props.get("mass_g")
    if ma != mb:
        ctx.row("mass_g", a=num(ma), b=num(mb))
    from .tree import costs
    ca, cb = costs(a).get(""), costs(b).get("")
    if ca is not None and cb is not None and round(ca, 2) != round(cb, 2):
        ctx.row("cost_usd", a=round(ca, 2), b=round(cb, 2))
    ctx.row("diff", a=argv[0], b=argv[1] if len(argv) > 1 else "now", changes=count)
    return 0
