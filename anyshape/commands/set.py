"""anyshape set PATH.PARAM=VALUE ...: an opinion at any level of the tree."""
from __future__ import annotations

import difflib

from . import changed, design, findings_at, locked, node_or_fail, shown, target, value
from ..api import ParamError
from ..project import split_target
from ..units import UnitError, quantity

HELP = "set parameters at any level: PATH.PARAM=VALUE ...; .PARAM is the root"
USAGE = "anyshape set PATH.PARAM=VALUE ...   (.height=320 sets the root's height)"


def allowed(definition, name: str) -> str:
    """The allowed values of one parameter, for a hint: `height: float 100..600 mm`."""
    try:
        p = definition.param(name)
    except ParamError:
        return f"parameters: {', '.join(q.name for q in definition.params)}"
    if p.choices:
        return f"one of {', '.join(map(str, p.choices))}"
    if p.lo is not None and p.hi is not None:
        rng = f" from {p.lo:g} to {p.hi:g}"
    elif p.lo is not None:
        rng = f" of at least {p.lo:g}"
    elif p.hi is not None:
        rng = f" of at most {p.hi:g}"
    else:
        rng = ""
    kind = {"int": "a whole number", "float": "a number", "bool": "true or false"}.get(p.type, "text")
    return f"{kind}{rng}{' ' + p.unit if p.unit else ''}"


def up(d, path: str, param: str) -> str:
    """Where to set instead: the nearest ancestor with a parameter of that name, else with any."""
    any_ = None
    while path:
        path = path.rpartition("/")[0]
        definition = d.definitions.get(path)
        if definition is not None and definition.params:
            names = [q.name for q in definition.params]
            if param in names:
                return f"anyshape set {target(path, param)}=VALUE"
            any_ = any_ or f"{shown(path)} takes {', '.join(names)}"
    return any_ or "anyshape show " + shown(path)


def run(argv: list, ctx) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        if argv:
            ctx.text(f"{USAGE}\n{HELP}")
            return 0
        return ctx.fail("usage", "nothing to set", hint=USAGE, status=2)
    d = design(ctx)
    if d is None:
        return 1
    edits = []
    for a in argv:
        t, eq, text = a.partition("=")
        if not eq or not t.strip():
            return ctx.fail("usage", f"expected PATH.PARAM=VALUE, got {a!r}", hint=USAGE, status=2)
        path, param = split_target(t)
        n = node_or_fail(ctx, d, path)
        if n is None or locked(ctx, n.path):
            return 2
        definition = d.definitions.get(n.path)
        if definition is None or not definition.params:
            return ctx.fail("no_params", f"{shown(n.path)} ({n.definition}) takes no parameters",
                            hint=up(d, n.path, param), status=2)
        names = [q.name for q in definition.params]
        if param not in names:
            near = difflib.get_close_matches(param, names, n=1)
            return ctx.fail("bad_value", f"{shown(n.path)} ({n.definition}) has no parameter {param}"
                            + (f"; did you mean {near[0]}?" if near else ""),
                            hint=f"parameters: {', '.join(names)}", status=2)
        p = definition.param(param)
        try:
            q = quantity(text, p.unit)
        except UnitError as e:
            return ctx.fail("bad_value", f"{n.path + '.' if n.path else ''}{param}: {e}",
                            hint=allowed(definition, param), status=2)
        if q is not None and p.type == "int" and q == int(q):
            q = int(q)
        try:
            v = definition.resolve({param: value(text) if q is None else q})[param]
        except ParamError as e:
            return ctx.fail("bad_value", f"{n.path + '.' if n.path else ''}{e}", hint=allowed(definition, e.param), status=2)
        edits.append((n.path, param, v, n.params.get(param)))
    sets = ctx.project.data.setdefault("set", {})
    for path, param, v, _ in edits:
        for k in [k for k in sets if split_target(k) == (path, param)]:
            del sets[k]
        sets[target(path, param)] = v
    d = changed(ctx)
    for path, param, v, was in edits:
        ctx.row("set", target=target(path, param), value=v, was=was if was != v else None)
    return 1 if findings_at(ctx, d, [p for p, *_ in edits]) else 0
