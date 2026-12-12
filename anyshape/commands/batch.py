"""Run many commands in one call, in order: one per line on stdin (`anyshape batch < steps.txt`).

Lines are split like a shell; blank lines and `#` comments are skipped, and a leading `anyshape`
is optional. After each command comes `batch line=N code=C ms=T`. The first failure stops the
batch unless `--keep-going`; the exit status is the first failure's. Through the application
process the whole batch is one request, so no other command runs between its lines. With
`--one-step` consecutive saves share an undo step. A separate writer starts a new step.
"""
from __future__ import annotations

import shlex
import sys
import time

HELP = "run commands read from stdin, one per line, in one call"


def run(argv, ctx) -> int:
    from .. import cli
    keep = joined = False
    lines = None
    args = list(argv)
    while args and args[0] in ("--keep-going", "--one-step"):
        keep, joined, args = keep or args[0] == "--keep-going", joined or args[0] == "--one-step", args[1:]
    if args and args[0] == "--":
        lines = args[1:]
    elif args:
        return ctx.fail("usage", f"unknown argument {args[0]!r}", hint="batch [--keep-going] [--one-step] < steps.txt", status=2)
    if lines is None:
        if sys.stdin is None or sys.stdin.isatty():
            return ctx.fail("usage", "batch reads commands from stdin", hint="anyshape batch < steps.txt", status=2)
        lines = sys.stdin.read().splitlines()
    if joined:
        with ctx.project.one_step(["batch", "--one-step", "--", *lines], getattr(ctx, "by", None) or "cli"):
            return _run(lines, keep, ctx, cli)
    return _run(lines, keep, ctx, cli)


def _run(lines: list[str], keep: bool, ctx, cli) -> int:
    first_failure = 0
    json_mode = ctx.json
    for n, line in enumerate(lines, 1):
        try:
            words = shlex.split(line, comments=True)
        except ValueError as e:
            code = ctx.fail("usage", f"line {n}: {e}", status=2)
            words = None
        else:
            code = 0
        if words is not None:
            if not words:
                continue
            if words[0] == "anyshape":
                words = words[1:]
            if words[:1] == ["batch"]:
                code = ctx.fail("usage", f"line {n}: a batch cannot run a batch", status=2)
            else:
                t0 = time.perf_counter()
                code = cli.dispatch(words, ctx)
                ctx.json = json_mode
                ctx.row("batch", line=n, code=code, ms=round((time.perf_counter() - t0) * 1000, 1))
        if code and not first_failure:
            first_failure = code
            if not keep:
                skipped = sum(1 for ln in lines[n:] if _command(ln))
                if skipped:  # an agent reading only the rows would assume the rest ran
                    ctx.row("batch", stopped=n, skipped=skipped, hint="fix that line, or run with --keep-going")
                break
    return first_failure


def _command(line: str) -> bool:
    """Whether a line holds a command: not blank, not only a comment."""
    try:
        return bool(shlex.split(line, comments=True))
    except ValueError:
        return True  # unclosed quote: it would have run, and failed
