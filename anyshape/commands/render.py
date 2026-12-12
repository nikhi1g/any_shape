"""`anyshape render [PATH] [--view V] [--size WxH] [--section x=10] [--explode K] [--highlight P] [--hide P]`"""
from __future__ import annotations

import argparse
import os
import time

HELP = "pictures as PNG: a sheet of iso, front, top and right, or single views"


USAGE = ("anyshape render [PATH] [--view sheet|turntable|iso|front|back|top|bottom|right|left|AZ/EL] [--size 1400x1000] "
         "[--section x=10|x|-x] [--explode 0.5] [--highlight P] [--hide P] [--labels | --label P] [--thumbs [--children]] [--light] [--out DIR]")


class _Usage(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse would print and exit; the daemon needs the message
        raise _Usage(message)


def _parser() -> _Parser:
    p = _Parser(prog="anyshape render", add_help=False)
    p.add_argument("path", nargs="?", default="")
    p.add_argument("--view", action="append", default=[])  # repeat or comma-separate
    p.add_argument("--size", default=None)
    p.add_argument("--section", default=None)
    p.add_argument("--explode", type=float, default=0.0)
    p.add_argument("--highlight", action="append", default=[])
    p.add_argument("--hide", action="append", default=[])
    p.add_argument("--labels", action="store_true")
    p.add_argument("--label", action="append", default=[])
    p.add_argument("--thumbs", action="store_true")
    p.add_argument("--children", action="store_true")
    p.add_argument("--light", action="store_true")
    p.add_argument("--out", default=None)
    return p


def _split(values: list[str]) -> list[str]:
    return [x for v in values for x in v.split(",") if x]


def _join(argv: list[str]) -> list[str]:
    """`--section -y=0` keeps the other side, and `--size -5x5` is a bad size: argparse would read
    either value as an option and say it is missing."""
    out = list(argv)
    for i in range(len(out) - 1):
        nxt = out[i + 1]
        if (out[i] == "--section" and nxt[:2].lower() in ("-x", "-y", "-z")) or \
                (out[i] in ("--size", "--explode") and nxt[:1] == "-" and nxt[1:2].isdigit()):
            out[i:i + 2] = [f"{out[i]}={nxt}", ""]  # a value, so that it is judged as one
    return [x for x in out if x != ""]


def run(argv: list[str], ctx) -> int:
    try:
        a = _parser().parse_args(_join(argv))
        a.size = a.size or ("160x120" if a.thumbs else "1400x1000")
        w, _, h = a.size.lower().partition("x")
        try:
            size = (int(w), int(h))
        except ValueError:
            raise _Usage(f"--size {a.size!r}: write WIDTHxHEIGHT in pixels") from None
    except _Usage as e:
        return ctx.fail("usage", str(e), USAGE, 2)
    from ..render import RenderCrash, RenderError, render, thumbnails
    design = ctx.design()
    path = a.path.strip("/")
    labels = _split(a.label)
    try:
        design.node(path)
        for p in _split(a.highlight) + _split(a.hide) + labels:
            design.node(p)
    except KeyError as e:
        return ctx.fail("no_node", str(e.args[0]) if e.args else str(e), "anyshape tree lists the paths", 2)
    t = time.perf_counter()
    out = ctx.project.dir / a.out if a.out else ctx.project.out / "renders"
    bg = "light" if a.light else "dark"
    try:
        if a.thumbs:
            files = thumbnails(design, path, size=size, out=out / "thumbs", background=bg, children=a.children)
        else:
            files = render(design, path, views=tuple(_split(a.view)) or ("sheet",), size=size, out=out,
                           section=a.section, explode=a.explode, highlight=tuple(_split(a.highlight)),
                           hide=tuple(_split(a.hide)), labels=tuple(labels) or a.labels, background=bg)
    except RenderCrash as e:
        return ctx.fail(e.finding.code, e.finding.msg, e.finding.hint)
    except RenderError as e:
        return ctx.fail("render", str(e), USAGE, 2)
    ms = round((time.perf_counter() - t) * 1000)
    base = ctx.project.dir
    for f in files:
        try:
            rel = os.path.relpath(f, base)
        except ValueError:
            rel = str(f)
        ctx.row("render", file=rel if not rel.startswith("..") else str(f), px=f"{size[0]}x{size[1]}")
    ctx.row("done", files=len(files), ms=ms)
    return 0
