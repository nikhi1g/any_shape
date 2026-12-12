"""anyshape show PATH: one node, everything an editor needs, one record per line."""
from __future__ import annotations

from . import design, limit, node_or_fail, num, shown, units
from ..core import frames as F

HELP = "one node: doc, params with ranges, ports, joint, material, props"
USAGE = "anyshape show PATH"


def run(argv: list, ctx) -> int:
    if not argv or argv[0] in ("-h", "--help") or len(argv) > 1:
        if argv and argv[0] in ("-h", "--help"):
            ctx.text(f"{USAGE}\n{HELP}")
            return 0
        return ctx.fail("usage", "show takes one PATH (/ is the root)", hint=USAGE, status=2)
    d = design(ctx)
    if d is None:
        return 1
    n = node_or_fail(ctx, d, argv[0].strip("/") if argv[0] != "/" else "")
    if n is None:
        return 2
    ctx.row("node", path=shown(n.path), kind=n.kind, definition=n.definition or None, key=n.key,
            material=n.material, process=n.process, qty=n.qty if n.qty != 1 else None,
            children=len(n.children) or None, shape_key=n.shape_key)
    if n.doc:
        ctx.row("doc", text=n.doc.splitlines()[0])
    for p in n.param_spec:
        ctx.row("param", name=p["name"], value=num(n.params.get(p["name"])), type=p["type"],
                default=num(p["default"]) if n.params.get(p["name"]) != p["default"] else None,
                lo=p.get("lo"), hi=p.get("hi"), unit=p.get("unit") or None, choices=p.get("choices"),
                set=True if p["name"] in n.overridden else None, doc=p.get("doc") or None)
    for name, m in n.ports.items():
        ctx.row("port", name=name, at=num(list(F.origin(m))), z=num(list(F.apply_dir(m, (0, 0, 1)))))
    if n.joint:
        j = n.joint
        ctx.row("joint", kind=j.get("kind"), value=num(j.get("value")), lo=limit(j.get("lo")), hi=limit(j.get("hi")),
                units=units(j.get("kind")), effort=j.get("effort"), velocity=j.get("velocity"), leader=j.get("leader"),
                ratio=j.get("ratio") if j.get("leader") else None)
    if n.path:  # the root is the origin by definition
        ctx.row("at", pos=num(list(F.origin(n.world))), local=num(list(F.origin(n.local))))
    mt = n.meta.get("mate")
    if mt:  # a mate kept in anyshape.json holds the part: `place PATH --clear` frees it
        from .place import _shown
        ctx.row("mate", kind=mt.get("kind"), on=mt.get("on"), face=_shown(mt.get("b")), other_face=_shown(mt.get("a")),
                offset=mt.get("offset"), flip=mt.get("flip"), holds=not mt.get("broken"))
    if n.props:
        ctx.row("props", **{k: num(v) for k, v in n.props.items() if not isinstance(v, dict)})
    for c in n.children:
        ctx.row("child", name=c.name, kind=c.kind, definition=c.definition or None)
    errors = 0
    for f in d.findings:
        if f.path == n.path:
            dd = f.to_dict()
            ctx.row(dd.pop("severity"), **dd)
            errors += f.severity == "error"
    return 1 if errors else 0
