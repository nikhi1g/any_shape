"""Stop the project's application process. Its windows lose their connection; nothing is lost."""
from __future__ import annotations

HELP = "stop the application process of the project"


def run(argv, ctx) -> int:
    if argv:
        return ctx.fail("usage", f"stop takes no arguments, got {argv[0]!r}", status=2)
    shutdown = getattr(ctx.host, "shutdown", None)
    if shutdown:  # asked from a window: this process is the daemon
        import os
        ctx.row("stop", pid=os.getpid())
        shutdown("stop")
        return 0
    from ..app import stop
    pid = stop(ctx.project.dir)
    ctx.row("stop", pid=pid, state="stopped" if pid else "off")
    return 0
