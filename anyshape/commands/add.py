"""`anyshape add PARENT NAME USE [pos=x,y,z rot=rx,ry,rz qty=N k=v ...]`: a child added by hand."""
from __future__ import annotations

from . import record

HELP = "add a child by hand: add PARENT NAME USE [pos= rot= qty= PARAM=V ...]"


def run(argv: list[str], ctx) -> int:
    from anyshape.direct import edit
    from anyshape.project import ProjectError
    if len(argv) < 3:
        return ctx.fail("usage", "add PARENT NAME USE [pos=x,y,z rot=rx,ry,rz qty=N PARAM=VALUE ...]",
                        hint='PARENT "" is the root; USE is shape:NAME, module:function or a catalog key', status=2)
    try:
        kv = edit.parse_kv(argv[3:])
        pos, rot, qty = kv.pop("pos", None), kv.pop("rot", None), kv.pop("qty", 1)
        p = ctx.project
        _parent_ok(ctx, argv[0])
        use, warn = _use_ok(ctx, argv[2], kv)
        c = edit.add_child(p, argv[0], argv[1], use, pos, rot, kv or None, qty)
    except ProjectError as e:
        return ctx.fail(e.code, str(e), hint=e.hint)
    except edit.OpError as e:
        return ctx.fail("bad_value", str(e), status=2)
    p.save(**record(ctx))
    ctx.emit("scene", {})
    parent = argv[0].strip("/")
    ctx.row("added", path=f"{parent}/{c['name']}" if parent else c["name"], use=c["use"])
    if warn:
        ctx.row("warn", code="add.unresolved", msg=warn,
                hint=f"anyshape source add {use} --supplier S --price X prices it; anyshape lib QUERY finds parts")
    return 0


def _parent_ok(ctx, parent: str) -> None:
    """The parent must be an assembly of the design as it is built now."""
    from anyshape.direct.edit import EditError
    try:
        node = ctx.design().node(parent)
    except KeyError as e:
        raise EditError("PARENT", f"a path of the design ({e.args[0]})", parent) from None
    if node.kind != "assembly":
        raise EditError("PARENT", f"an assembly; {parent or 'the root'} is a {node.kind} part", parent)


def _use_ok(ctx, use: str, params: dict) -> tuple[str, str]:
    """`use` as the tree names it, and a warning for a key nothing resolves. A project definition
    that does not exist, or a parameter the definition lacks or puts out of range, is an error."""
    import difflib

    from anyshape.api import ParamError
    from anyshape.direct.edit import EditError
    if use.startswith("catalog:"):  # the tree shows catalog keys this way; the key itself has no prefix
        use = use[len("catalog:"):]
    if use.startswith("shape:"):
        if params:
            raise EditError(sorted(params)[0], "no parameters: a hand-built shape has none; shape edit changes it")
        return use, ""
    lib = ctx.design().library
    d, warn = None, ""
    if ":" in use and use.split(":")[0] in {k.split(":")[0] for k in lib}:
        d = lib.get(use)
        if d is None:
            near = difflib.get_close_matches(use, list(lib), n=3, cutoff=0.5) or sorted(lib)[:5]
            raise EditError("USE", f"a definition of the project, such as {', '.join(near)}", use)
    else:
        from anyshape.lib import catalog
        try:
            d = catalog.resolve("bought", use, {}, {})[0]
        except KeyError as e:
            warn = f"{e.args[0]}; it is added as a loose bought item with no shape and no price"
    if d is not None and params:
        try:
            d.resolve(params)
        except ParamError as e:
            names = [q.name for q in d.params]
            if e.param not in names:
                raise EditError(e.param, f"a parameter of {d.ref}: {', '.join(names) or 'it has none'}") from None
            q = d.param(e.param)
            span = f" from {q.lo:g} to {q.hi:g}{' ' + q.unit if q.unit else ''}" if q.lo is not None and q.hi is not None else ""
            raise EditError(e.param, f"a {q.type}{span}", params.get(e.param)) from None
    return use, warn
