"""`anyshape assemble [PATH] [--no-pictures]`: assembly instructions in `out/assembly.html` and
`.md`, of the whole design or of the sub-assembly at PATH (`out/assembly-PATH.html`). One row per
step (its parts and screws with their bill item numbers, the tool, the torque), then one per
requirement on the check list."""
from __future__ import annotations

HELP = "assembly instructions: out/assembly.html and .md, steps in build order with pictures, then a check list"
USAGE = "assemble [PATH] [--no-pictures]"


def run(argv, ctx) -> int:
    pictures, path = True, None
    for a in argv:
        if a == "--no-pictures":
            pictures = False
        elif a in ("-h", "--help"):
            ctx.text(f"usage: anyshape {USAGE}")
            return 0
        elif a.startswith("-") or path is not None:
            return ctx.fail("usage", f"unknown argument {a[:80]!r}", hint=USAGE, status=2)
        else:
            path = a.strip("/")
    from anyshape.report.assemble import write
    project = ctx.project
    design = ctx.design()
    if path and not any(n.path == path for n in design.root.walk()):
        return ctx.fail("no_node", f"no node {path[:80]}", "`anyshape tree` lists the paths", status=2)
    try:
        paths, p = write(design, project.out, path or "", pictures=pictures)
    except OSError as e:
        return ctx.fail("write", f"could not write the instructions: {e}", hint="check that out/ is writable")
    for s in p["steps"]:
        ctx.row("step", n=s["n"], title=s["title"],
                items=",".join(str(x["item"]) for x in s["parts"] + s["fasteners"] if x.get("item")) or None,
                tool=", ".join(s["tools"]) or None,
                torque=", ".join(f"{f['size']} {f['torque']['nm']:g} N m" for f in s["fasteners"] if f.get("torque")) or None)
    for c in p["checks"]:
        ctx.row("check", name=c["name"])
    for g in p["gaps"]:
        ctx.row("gap", what=g["what"], why=g["why"])
    for f in paths:
        ctx.row("file", path=_rel(f, project.dir), bytes=f.stat().st_size)
    for f in p["gaps"].errors():
        ctx.fail(f.code, f.msg, f.hint)
    return 1 if p["gaps"].errors() else 0


def _rel(p, base) -> str:
    try:
        return str(p.resolve().relative_to(base))
    except ValueError:
        return str(p)
