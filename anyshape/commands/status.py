"""The project and its application process: name, root, budget; pid, port, windows, memory."""
from __future__ import annotations

HELP = "the project and its application process"


def run(argv, ctx) -> int:
    if argv:
        return ctx.fail("usage", f"status takes no arguments, got {argv[0]!r}", status=2)
    p = ctx.project
    ctx.row("project", name=p.name, dir=str(p.dir), root=p.root_ref, budget_usd=p.budget_usd)
    stats = getattr(ctx.host, "stats", None)
    if stats:
        ctx.row("app", state="on", **stats())
        design = ctx.host.cached() if hasattr(ctx.host, "cached") else None
        if design is not None:  # the last build, without building now
            # the build's findings are not the checks': `check` counts its own, and they are quoted
            # here only for the revision they ran on, so a 0 never reads as "checked and clean"
            sev = [f.severity for f in design.findings]
            rev, errors, warns = getattr(ctx.host, "checked", None) or (None, None, None)
            ran = rev == design.rev
            ctx.row("design", rev=design.rev, nodes=len(design._index), build_errors=sev.count("error"),
                    build_warns=sev.count("warn"), check_errors=errors if ran else None,
                    check_warns=warns if ran else None, checks=None if ran else "not run on this revision")
    else:
        from ..app import commit, owner, release, running
        info = running(p.dir)
        stuck = None if info else owner(p.dir)
        if stuck:
            ctx.row("app", state="hung", pid=stuck["pid"], port=stuck.get("port"), version=release(), commit=commit(),
                    hint="it answers nothing while a build holds it; anyshape stop ends it")
        else:
            ctx.row("app", state=("busy" if info.get("busy") else "on") if info else "off", pid=info and info["pid"],
                    port=info and info["port"], windows=info and info.get("windows"), version=release(), commit=commit(),
                    hint="a command is running; others wait for it" if info and info.get("busy") else None)
    return 0
