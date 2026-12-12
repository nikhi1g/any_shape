"""Notes pinned to geometry, between the person at the window and the agent.

    note add TEXT [--path P] [--face N] [--at x,y,z] [--by human|agent]
    note list [--all]          open notes; --all adds the resolved ones
    note resolve ID
"""
from __future__ import annotations

HELP = "notes pinned to geometry, human to agent and back"


def _row(ctx, n: dict) -> None:
    ctx.row("note", id=n["id"], by=n.get("by"), path=n.get("path") or None, face=n.get("face"),
            at=n.get("at"), resolved=n.get("resolved"), text=n["text"])


def run(argv, ctx) -> int:
    from ..app import notes
    from ..cli import parser
    if not argv:
        return ctx.fail("usage", "note add TEXT | list | resolve ID", status=2)
    sub, rest = argv[0], argv[1:]
    p = parser(f"note {sub}")
    try:
        if sub == "add":
            p.add_argument("text", nargs="+")
            p.add_argument("--path", default="")
            p.add_argument("--face", type=int)
            p.add_argument("--at")
            p.add_argument("--by", choices=("human", "agent"), default="agent")
            a = p.parse_args(rest)
            at = [round(float(v), 3) for v in a.at.split(",")] if a.at else None
            if at is not None and len(at) != 3:
                raise ValueError("--at takes x,y,z")
        elif sub == "list":
            p.add_argument("--all", action="store_true")
            a = p.parse_args(rest)
        elif sub == "resolve":
            p.add_argument("id")
            p.add_argument("--by", choices=("human", "agent"), default="agent")
            a = p.parse_args(rest)
        else:
            return ctx.fail("usage", f"no note verb {sub!r}", hint="note add TEXT | list | resolve ID", status=2)
    except ValueError as e:
        return ctx.fail("usage", str(e), hint="note add TEXT [--path P --face N --at x,y,z] | list | resolve ID",
                        status=2)
    project = ctx.project
    if sub == "list":
        bad: list = []
        shown = [n for n in notes.all_notes(project, bad) if a.all or not n.get("resolved")]
        for n in shown:
            _row(ctx, n)
        if not shown:
            ctx.row("notes", open=0)
        if bad:
            ctx.row("warn", code="note.damaged", lines=bad[:20], msg=f"{notes.FILE} lines that are not notes; left out")
        return 0
    if sub == "add":
        if a.path:
            ctx.design().node(a.path)  # a note on a path that does not exist is a typo
        n = notes.add(project, " ".join(a.text), a.path, a.face, at, a.by)
    else:
        n = notes.resolve(project, a.id, a.by)
        if n is None:
            ids = [str(x["id"]) for x in notes.all_notes(project)]
            return ctx.fail("not_found", f"no note {a.id!r}", hint=f"notes are {', '.join(ids[-5:])}" if ids else "")
    _row(ctx, n)
    ctx.emit("notes", {"id": n["id"]})
    return 0
