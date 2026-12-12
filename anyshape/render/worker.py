"""Draw every picture in a child process, one at a time on this computer.

A fault in the graphics library ends the process it runs in, so that process is never a command, a
test run or the daemon. The child gets the design's tree and meshes (no kernel, no project code) and
returns the paths. It is waited for, killed past the timeout, and replaced once if it dies; a second
death is a RenderCrash, which the commands report as the error finding `render.crashed`.
"""
from __future__ import annotations

import fcntl
import os
import pickle
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any

MARK = b"\x00anyshape-render\x00"
COMMAND = [sys.executable, "-m", "anyshape.render.worker"]
LOCK = Path(tempfile.gettempdir()) / f"anyshape-render-{os.getuid()}.lock"
drawing = False  # true in the child: it draws, rather than starting another


class _Meshes:
    """A provider of the meshes already made by the parent."""

    def __init__(self, meshes: dict):
        self.meshes = meshes

    def mesh(self, key: str) -> Any:
        return self.meshes[key]

    def shape(self, key: str) -> Any:
        raise KeyError(f"{key}: the render child has meshes, not shapes")


@contextmanager
def turn():
    """Hold the one drawing slot of this computer's user. The child inherits the descriptor, so the
    slot stays taken until the child is gone even when its parent is killed first."""
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)


def needed() -> bool:
    return not drawing


def call(fn: str, design: Any, path: str, kwargs: dict, timeout: float = 300.0) -> Any:
    from ..model import Design
    from .engine import RenderCrash, RenderError, _norm, _under
    hidden = _norm(kwargs.get("hide", ()))
    meshes: dict = {}
    for n in design.walk(path.strip("/")):
        if not n.is_leaf or not n.shape_key or n.shape_key in meshes or (hidden and _under(n.path, hidden)):
            continue
        try:
            meshes[n.shape_key] = design.mesh(n)
        except Exception:  # the child names it on the picture, as the parent would
            pass
    slim = Design(design.project, design.root, _Meshes(meshes), rev=design.rev)
    try:
        job = pickle.dumps((fn, slim, path, kwargs), protocol=pickle.HIGHEST_PROTOCOL)
    except Exception as e:
        raise RenderError(f"cannot hand the design to the render process: {e}") from None
    top = str(Path(__file__).resolve().parents[2])
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(x for x in (top, os.environ.get("PYTHONPATH")) if x)}
    for again in (True, False):
        try:
            with turn() as slot:
                p = subprocess.run(COMMAND, input=job, capture_output=True, timeout=timeout, env=env,
                                   pass_fds=(slot,))
        except subprocess.TimeoutExpired:
            raise RenderCrash(f"the render process took over {timeout:.0f} s and was stopped") from None
        i = p.stdout.rfind(MARK)
        if p.returncode == 0 and i >= 0:
            break
        tail = " | ".join(p.stderr.decode(errors="replace").strip().splitlines()[-3:])
        died = f"the render process died (exit {p.returncode})" + (f": {tail}" if tail else "")
        if not again:
            raise RenderCrash(f"{died}, twice")
        print(f"{died}; drawing again", file=sys.stderr)
    error, value = pickle.loads(p.stdout[i + len(MARK):])
    if error:
        raise {"RenderCrash": RenderCrash}.get(error, RenderError)(value)
    return value


def main() -> int:
    fn, design, path, kwargs = pickle.loads(sys.stdin.buffer.read())
    from .. import background
    from . import render, thumbnails, worker
    from .engine import close
    worker.drawing = True  # this file runs as __main__; `render` reads the imported module
    background.stay()
    try:
        res = ("", {"render": render, "thumbnails": thumbnails}[fn](design, path, **kwargs))
    except Exception as e:
        res = (type(e).__name__, str(e))
    finally:
        close()
    sys.stdout.buffer.write(MARK + pickle.dumps(res))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
