"""`anyshape spec [PATH] [--all] [--no-pdf] [--no-make] [--no-checks]`."""
from __future__ import annotations

HELP = "spec sheets, one page per part: out/spec/NAME.html and .pdf; --all adds the bought parts"
USAGE = "spec [PATH] [--all] [--no-pdf] [--no-make] [--no-checks]"


def run(argv, ctx) -> int:
    opts = {"path": "", "every": False, "pdf": True, "generate": True, "checks": True}
    for a in argv:
        if a == "--all":
            opts["every"] = True
        elif a == "--no-pdf":
            opts["pdf"] = False
        elif a == "--no-make":
            opts["generate"] = False
        elif a == "--no-checks":
            opts["checks"] = False
        elif a in ("-h", "--help"):
            ctx.text(f"{USAGE}\n  PATH         one part, or the parts under an assembly (default: the whole design)\n"
                     "  --all        bought parts too, with price, supplier and datasheet facts\n"
                     "  --no-make    use the pictures already in out/spec/img; make none\n"
                     "  --no-checks  leave the checks out (faster)")
            return 0
        elif not a.startswith("-") and not opts["path"]:
            opts["path"] = a.strip("/")
        else:
            return ctx.fail("usage", f"unknown argument {a[:80]!r}", hint=USAGE, status=2)

    from anyshape.report import spec
    project = ctx.project
    design = ctx.design()
    try:
        design.node(opts["path"])
    except Exception:  # noqa: BLE001: the design's own error names the nearest paths
        return ctx.fail("path", f"no node {opts['path'][:80]!r}", hint="anyshape tree lists the paths")
    try:
        paths, data = spec.sheets(design, project.out, opts["path"], opts["every"], pdf=opts["pdf"],
                                  generate=opts["generate"], checks=opts["checks"])
    except ValueError as e:
        return ctx.fail("spec", str(e), hint="give a made or bought part, or an assembly")
    except OSError as e:
        return ctx.fail("write", f"could not write the spec sheets: {e}", hint="check that out/ is writable")
    for f in data["parts"]:
        ctx.row("spec", path=f["path"], file=_rel(f["file"], project.dir), kind=f["kind"], qty=f["qty"],
                checks_passed=len(f.get("passed") or []), checks=len(f.get("checks") or []))
    for p in paths:
        if p.suffix == ".pdf":
            ctx.row("file", path=_rel(p, project.dir), bytes=p.stat().st_size)
    for g in data["gaps"]:
        ctx.row("gap", what=g["what"], why=g["why"])
    if not data["parts"]:
        ctx.row("spec", parts=0, hint="no made part here; --all adds the bought ones")
    for f in data["gaps"].errors():
        ctx.fail(f.code, f.msg, f.hint)
    return 1 if data["gaps"].errors() else 0


def _rel(p, base) -> str:
    try:
        return str(p.resolve().relative_to(base))
    except ValueError:
        return str(p)
