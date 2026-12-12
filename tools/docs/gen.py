"""Write a doc from SOURCE: its prose, with every `$ anyshape ...` line run for real and output pasted.

Usage: tools/py tools/docs/gen.py [guide_src.md|tour_src.md] [OUT]   (from the repository root)
OUT defaults to docs/guide.md for guide_src.md and docs/tour.md for tour_src.md.
Sources live beside this file; the work folders are in .scratch/ (ignored by git).

In SOURCE, a fenced block whose first line is `run DIR [head=N] [tail=N] [grep=RE]` holds commands,
one per line. Each runs with `anyshape` on PATH, headless, in .scratch/g/DIR, and its output
replaces the block. `head`/`tail` keep that many lines of each command's output, with `...` between.
"""
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
WS = ROOT / ".scratch" / "g"
SRC = ROOT / "tools" / "docs" / (sys.argv[1] if len(sys.argv) > 1 else "guide_src.md")
OUT = ROOT / (sys.argv[2] if len(sys.argv) > 2 else {"tour_src.md": "docs/tour.md"}.get(SRC.name, "docs/guide.md"))
SLOT = ROOT / "tools" / "slot"
BIN = ROOT / ".scratch" / "bin"


def fresh():
    if WS.exists():
        trash = ROOT / ".scratch" / f"old_g_{int(time.time())}"
        WS.rename(trash)
    WS.mkdir(parents=True)
    # `anyshape` on PATH runs this checkout's code, not whatever the venv's script points at.
    BIN.mkdir(parents=True, exist_ok=True)
    shim = BIN / "anyshape"
    shim.write_text(f'#!/bin/sh\nexec "{ROOT / "tools" / "py"}" -m anyshape "$@"\n')
    shim.chmod(0o755)
    for name in ("paper_towel_holder", "parking_drone", "pan_tilt_camera", "doorstop"):
        shutil.copytree(ROOT / "examples" / name, WS / name, ignore=shutil.ignore_patterns("out", ".anyshape"))


def run(cwd: Path, cmd: str) -> tuple[str, int]:
    env = {**os.environ, "PATH": f"{BIN}:{os.environ['PATH']}", "ANYSHAPE_NO_DAEMON": "1", "COLUMNS": "200"}
    cwd.mkdir(parents=True, exist_ok=True)
    p = subprocess.run([str(SLOT), "sh", "-c", cmd], cwd=cwd, env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, timeout=600)
    return p.stdout.rstrip("\n"), p.returncode


def trim(text: str, head: int | None, tail: int | None, grep: str | None) -> str:
    lines = text.splitlines()
    if grep:
        rx = re.compile(grep)
        kept, gap = [], False
        for ln in lines:
            if rx.search(ln):
                kept.append(ln)
                gap = False
            elif not gap:
                kept.append("...")
                gap = True
        lines = kept
    if head is not None or tail is not None:
        h, t = head or 0, tail or 0
        if len(lines) > h + t + 1:
            lines = lines[:h] + ["..."] + (lines[-t:] if t else [])
    return "\n".join(lines)


def main():
    fresh()
    src = SRC.read_text()
    out, failures = [], []
    parts = re.split(r"(```(?:run|file)[^\n]*\n.*?```)", src, flags=re.S)
    for part in parts:
        f = re.match(r"```file (\S+)\n(.*?)```", part, flags=re.S)
        if f:
            target = WS / f.group(1)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f.group(2))
            out.append("```python\n" + f.group(2) + "```")
            continue
        m = re.match(r"```run (\S+)([^\n]*)\n(.*?)```", part, flags=re.S)
        if not m:
            out.append(part)
            continue
        cwd = WS / m.group(1)
        opts = dict(kv.split("=", 1) for kv in m.group(2).split())
        head = int(opts["head"]) if "head" in opts else None
        tail = int(opts["tail"]) if "tail" in opts else None
        grep = opts.get("grep")
        block = []
        for cmd in m.group(3).strip("\n").split("\n"):
            if cmd.startswith("cd "):
                cwd = WS / cmd[3:].strip()
                block.append(f"$ {cmd}")
                continue
            text, code = run(cwd, cmd)
            print(f"[{code}] {cmd}", file=sys.stderr)
            block.append(f"$ {cmd}")
            if text:
                block.append(trim(text, head, tail, grep))
            if code not in (0, 1, 2):
                failures.append((cmd, code, text[-300:]))
        out.append("```\n" + "\n".join(block) + "\n```")
    OUT.write_text("".join(out))
    for f in failures:
        print("FAILED", f, file=sys.stderr)


if __name__ == "__main__":
    main()
