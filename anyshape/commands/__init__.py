"""The verbs. Each is `anyshape/commands/<verb>.py` with `HELP` and `run(argv, ctx) -> int`.

Shared helpers for the core verbs live here; they import nothing heavy.
"""
from __future__ import annotations

from typing import Any

from ..project import ProjectError


def shown(path: str) -> str:
    """A node path as printed: the root is `/`."""
    return path or "/"


def design(ctx: Any) -> Any:
    """The evaluated design, or None after reporting why there is none."""
    try:
        return ctx.design()
    except ProjectError as e:
        ctx.fail(e.code, str(e), hint=e.hint, status=1)
        return None


def findings(ctx: Any, items: list, path: str = "") -> tuple[int, int]:
    """Print findings under `path` (all when ""), one per line; return (errors, warnings)."""
    errors = warns = 0
    for f in items:
        if path and not (f.path == path or f.path.startswith(path + "/")):
            continue
        d = f.to_dict()
        ctx.row(d.pop("severity"), **d)
        errors += f.severity == "error"
        warns += f.severity == "warn"
    return errors, warns


def get(d: Any, path: str) -> Any:
    """The node at `path`, or None."""
    try:
        return d.node(path)
    except KeyError:
        return None


def node_or_fail(ctx: Any, d: Any, path: str) -> Any:
    """The node at `path`, or None after reporting it. A path naming no node is a usage error:
    the caller returns 2, as every verb does for it."""
    try:
        return d.node(path)
    except KeyError as e:
        ctx.fail("no_node", e.args[0] if e.args else str(e), hint="anyshape tree", status=2)
        return None


def record(ctx: Any) -> dict:
    """What a save keeps beside its undo step: the command that saved and who ran it."""
    return {"argv": getattr(ctx, "argv", None), "by": getattr(ctx, "by", None) or "cli"}


def changed(ctx: Any) -> Any:
    """After a command edited `ctx.project.data`: save, rebuild, emit `scene`; the new design."""
    ctx.project.save(**record(ctx))
    ctx.reload()
    d = ctx.design()
    ctx.emit("scene", {"rev": d.rev})
    return d


def locked(ctx: Any, path: str, inside: bool = False) -> bool:
    """Whether `anyshape lock` holds PATH (with `inside`, or anything in it), after reporting it: the
    caller returns 2."""
    from ..direct import edit
    try:
        edit.unlocked(ctx.project, path, inside)
    except edit.EditError as e:
        ctx.fail("bad_value", str(e), hint=e.hint, status=2)
        return True
    return False


def by_hand(ctx: Any, do: Any) -> int:
    """Run `do(project, design) -> [(head, {key: value})]`, an edit of `direct.arrange`, as one undo
    step and print its rows."""
    from ..direct.edit import OpError
    try:
        rows = do(ctx.project, ctx.design())
    except ProjectError as e:
        return ctx.fail(e.code, str(e), hint=e.hint)
    except OpError as e:
        return ctx.fail("bad_value", str(e), hint=getattr(e, "hint", ""), status=2)
    ctx.project.save(**record(ctx))
    ctx.emit("scene", {})
    for head, kv in rows:
        ctx.row(head, **kv)
    return 0


def findings_at(ctx: Any, d: Any, paths: list) -> int:
    """Print the warnings and errors at `paths` and below, so an edit shows at once what it broke.
    Returns the number of errors."""
    errors = 0
    for f in d.findings:
        if f.severity != "info" and any(not p or f.path == p or f.path.startswith(p + "/") for p in paths):
            dd = f.to_dict()
            ctx.row(dd.pop("severity"), **dd)
            errors += f.severity == "error"
    return errors


def value(text: str) -> Any:
    """A value typed on the command line: JSON when it parses (numbers, true, false), else text."""
    import json
    try:
        return json.loads(text)
    except ValueError:
        return text


def target(path: str, param: str) -> str:
    """How a set entry is written in anyshape.json: `path.param`, `.param` at the root."""
    return f"{path}.{param}"


def limit(v: Any) -> Any:
    """A joint limit as printed: one per value of a multi-value joint, `none` where there is none."""
    if isinstance(v, (list, tuple)):
        return None if all(x is None for x in v) else ["none" if x is None else num(x) for x in v]
    return num(v)


def units(kind: Any) -> Any:
    """`deg,mm` for a joint with several values, else None."""
    from ..api import MULTI
    return ",".join(MULTI[kind]) if kind in MULTI else None


def num(v: Any) -> Any:
    """A number rounded to what matters in a listing."""
    if isinstance(v, float):
        return (round(v, 3) if abs(v) < 100 else round(v, 1)) + 0.0  # + 0.0: no -0
    if isinstance(v, (list, tuple)):
        return [num(x) for x in v]
    return v
