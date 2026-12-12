"""`anyshape report [--open] [--no-pdf] [--no-make] [--out DIR]`."""
from __future__ import annotations

HELP = "the report, what to buy, make and put together: out/report.html, .md and .pdf; --open shows it"
USAGE = "report [--open] [--no-pdf] [--no-make] [--out DIR]"


def run(argv, ctx) -> int:
    opts = {"open": False, "pdf": True, "generate": True, "out": None}
    args = list(argv)
    while args:
        a = args.pop(0)
        if a == "--open":
            opts["open"] = True
        elif a == "--no-pdf":
            opts["pdf"] = False
        elif a == "--no-make":
            opts["generate"] = False
        elif a == "--out" and args:
            opts["out"] = args.pop(0)
        elif a in ("-h", "--help"):
            ctx.text(f"{USAGE}\n  --no-make  use the pictures and drawings already in out/; make none")
            return 0
        else:
            return ctx.fail("usage", f"unknown argument {a!r}", hint=USAGE, status=2)

    from anyshape import report
    project = ctx.project
    design = ctx.design()
    out = project.dir / opts["out"] if opts["out"] else project.out
    try:
        paths, data = report.make(design, out, generate=opts["generate"], pdf=opts["pdf"])
    except OSError as e:
        return ctx.fail("write", f"could not write the report: {e}", hint="check that out/ is writable")
    for p in paths:
        ctx.row("file", path=_rel(p, project.dir), bytes=p.stat().st_size)
    for g in data["gaps"]:
        ctx.row("gap", what=g["what"], why=g["why"])
    for f in data["gaps"].errors():
        ctx.fail(f.code, f.msg, f.hint)
    errors = sum(1 for f in data["findings"] if f.severity == "error")
    ctx.row("report", path=_rel(paths[0], project.dir), gaps=len(data["gaps"]), errors=errors)
    if opts["open"]:
        _open(paths[0])
    return 1 if errors else 0


def _rel(p, base) -> str:
    try:
        return str(p.resolve().relative_to(base))
    except ValueError:
        return str(p)


def _open(path) -> None:
    """Hand the file to the system viewer; the viewer process is not ours to keep."""
    import subprocess
    import sys
    if sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False, timeout=10)
    else:
        import webbrowser
        webbrowser.open(path.resolve().as_uri())
