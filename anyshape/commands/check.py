"""`anyshape check [--only NAME,...] [--all] [--list] [--explain CODE]`: every check, one finding per line, then a summary.

Agents run it after every change, so a full run prints errors, warnings and what a person must see
among the information (requirement verdicts, a check that did not run); `--all`, or naming checks
with `--only`, prints every row. `--list` names the checks, then every finding code with its
severity, the module that emits it and what it means; `--explain CODE` prints that row for one code.
"""
from __future__ import annotations

import time

HELP = ("run every check (build params mass requirements safety joints clash clearance budget sourcing printability "
        "dfm mesh stability electrical edge; rules on parts tagged aircraft; motion strength when named); --all "
        "shows every info row")

# Information rows a full run still prints: the design's own verdicts, a check that did not run,
# and an obligation a person must carry out (a duty cap the firmware must hold).
SHOWN = ("requirement.", "check.unavailable", "elec.capped")


def run(argv, ctx) -> int:
    from anyshape import check

    only, every = None, False
    args = list(argv)
    while args:
        a = args.pop(0)
        if a == "--list":
            for name, ref in check.REGISTRY.items():
                ctx.row("check", name=name, fn=ref, when="on request" if name in check.ON_REQUEST else None)
            for code, row in check.codes().items():  # every code a finding can carry, and where it comes from
                ctx.row("code", name=code, **row)
            return 0
        if a == "--explain":
            codes = check.codes()
            code = args.pop(0) if args else ""
            if code not in codes:
                import difflib
                near = difflib.get_close_matches(code, codes, n=3)
                return ctx.fail("usage", f"no finding code {code!r}" + (f"; did you mean {', '.join(near)}?" if near
                                else ""), hint="`anyshape check --list` names them", status=2)
            ctx.row("code", name=code, **codes[code])
            return 0
        if a == "--all":
            every = True
        elif a == "--only":
            if not args:
                return ctx.fail("usage", "--only needs the names of checks", hint="check --only clash,joints; "
                                "`anyshape check --list` names them", status=2)
            only = args.pop(0)
        elif a.startswith("--only="):
            only = a.split("=", 1)[1]
        else:
            return ctx.fail("usage", f"unknown argument {a!r}", hint="check [--only NAME,...] [--all] [--list] [--explain CODE]",
                            status=2)
    try:
        wanted = check.names(only)
    except ValueError as e:
        return ctx.fail("usage", str(e), hint="`anyshape check --list` names them", status=2)
    every = every or bool(only)

    t0 = time.perf_counter()
    design = ctx.design()
    timings: dict = {}
    findings = check.run(design, wanted, timings)
    hidden = 0
    for f in findings:
        if not every and f.severity == "info" and not f.code.startswith(SHOWN):
            hidden += 1
            continue
        d = f.to_dict()
        ctx.row(d.pop("severity"), **d)
    count = {s: sum(f.severity == s for f in findings) for s in ("error", "warn", "info")}
    slow = max(timings, key=timings.get) if timings else None
    # a check that did not run proves nothing: the count says how many claims are missing
    gone = sum(f.code == "check.unavailable" for f in findings)
    ctx.row("summary", errors=count["error"], warns=count["warn"], infos=count["info"],
            unavailable=gone or None,
            hidden=f"{hidden} (--all)" if hidden else None,
            checks=len(wanted), ms=round((time.perf_counter() - t0) * 1000),
            slowest=f"{slow}:{round(timings[slow] * 1000)}ms" if slow else None)
    if not only:  # every check ran: `status` may quote this for the revision it was run on
        try:
            ctx.host.checked = (design.rev, count["error"], count["warn"])
        except AttributeError:
            pass
    return 1 if count["error"] else 0
