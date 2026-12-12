"""Step the project file back one saved change: every command that saved is one step.

Each row says which step it reverted, the command that saved it and who ran it (`did`, `by`);
`--peek` says what the next step would revert without doing it; `--list [N]` lists the last N, newest first. Steps saved before records were
kept say neither.

A project file that no longer reads (half saved by an editor) is stepped back too: the damaged
text goes on the redo stack, so nothing is lost.
"""
from __future__ import annotations

HELP = "step back one saved change of the project"


def step(ctx, argv, name: str) -> int:
    from ..project import Project, ProjectError
    if argv[:1] == ["--list"]:
        if len(argv) > 2 or (argv[1:] and not argv[1].isdecimal()):
            return ctx.fail("usage", f"{name} --list takes one count, got {argv[1:]!r}", status=2)
        from ..cli import project_file
        try:
            where = ctx.project.dir
        except ProjectError:
            found = project_file(ctx)
            if found is None:
                raise
            where = found.parent
        for what in Project(where).history(name, int(argv[1]) if argv[1:] else None):
            ctx.row(name, **said(what))
        return 0
    peek = argv[:1] == ["--peek"]
    if argv[peek:]:
        return ctx.fail("usage", f"{name} takes only --peek or --list [N], got {argv[peek]!r}", status=2)
    try:
        project = ctx.project
        before = dict(project.data)
    except ProjectError:
        from ..cli import project_file
        found = project_file(ctx)
        if found is None:
            raise
        project, before = Project(found.parent), None  # its history is on disk; the file is not read
    if peek:
        what = project.peek(name)
        if what is None:
            return ctx.fail(f"{name}.empty", f"nothing to {name}")
        ctx.row(name, peek=True, **said(what))
        return 0
    try:
        moved = getattr(project, name)()
    except (ValueError, TypeError):  # the text put back does not read: the damaged one stepped over before
        moved = True
    if not moved:
        return ctx.fail(f"{name}.empty", f"nothing to {name}")
    what = said(getattr(project, "stepped", None) or {})
    try:
        after = ctx.reload().data
    except (ProjectError, ValueError, TypeError):
        after = None
    if before is None or after is None:
        ctx.row(name, **what, changed="file", was="damaged" if before is None else None,
                now="damaged" if after is None else None,
                hint=f"anyshape {'undo' if name == 'redo' else 'redo'} steps back over it" if after is None else None)
    else:
        changed = [k for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)]
        ctx.row(name, **what, changed=changed or None)
    ctx.emit("scene", {})
    return 0


def said(what: dict) -> dict:
    """The row fields for one history step: its number, the command that saved it, who ran it."""
    import shlex
    argv = what.get("argv")
    at = what.get("at")
    when = __import__("time").strftime("%Y-%m-%dT%H:%M:%S", __import__("time").localtime(at)) if at else None
    return {"step": what.get("step"), "did": shlex.join(argv) if argv else None, "by": what.get("by"), "at": when}


def run(argv, ctx) -> int:
    return step(ctx, argv, "undo")
