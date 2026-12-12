"""A time limit on the build (opt-in: the setting build.limit_s, seconds above 0).

Without the setting the design is evaluated in this process, as always. With it, `build` first
evaluates it in a child process (see `_context`), then:

- within the limit: evaluates it again here. The child's shapes are in the disk cache by then, so
  this pass is mostly cache hits; nothing crosses the process boundary but "done", since shapes and
  design functions (requirements, definitions) may not pickle.
- past the limit: the child dumps where it is, stops itself and is killed if it has not; the design
  is one finding, build.timeout, naming the line it was stopped at.
- the child dies (native code crashed, os._exit in a design): one finding, build.crashed.

Either way this process stays alive: a design that never returns cannot hang the application.
A script that builds with the limit needs `if __name__ == "__main__":`, as with any multiprocessing:
a forkserver child imports the script's main module (`python -m anyshape` and the daemon are fine).
"""
from __future__ import annotations

import faulthandler
import multiprocessing as mp
import os
import re
import sys
import threading
import time
from typing import Any, Callable

from anyshape.model import Finding

DEFAULT_S = 120.0
GRACE_S = 0.5  # the child dumps its stack and exits this long after the limit
START_S = 60.0  # a fresh child loading the kernel on a busy machine; not part of the limit
_FRAME = re.compile(r'File "(.+)", line (\d+) in (\S+)')


def limit_s(settings: dict | None) -> float:
    v = ((settings or {}).get("build") or {}).get("limit_s", DEFAULT_S)
    try:
        return float(v)
    except (TypeError, ValueError):
        return DEFAULT_S


def configured(project: Any) -> float | None:
    """build.limit_s of `project` when it is set and above 0, else None: no limit."""
    v = project.setting("build.limit_s") if hasattr(project, "setting") else None
    if v is None:
        return None
    s = limit_s({"build": {"limit_s": v}})
    return s if s > 0 else None


def _child(conn: Any, dump: Any, limit: float, fn: Callable, args: tuple, kw: dict) -> None:
    # Past the limit the child writes its Python stack and leaves by itself, even if the parent is gone
    # or the loop is in native code.
    faulthandler.dump_traceback_later(limit + GRACE_S, exit=True, file=dump.fileno())
    conn.send(("start", None))  # the clock starts here, not while a fresh process loads
    try:
        conn.send(("ok", fn(*args, **kw)))
    except BaseException as e:  # report, the parent re-raises
        conn.send(("err", e))
    finally:
        conn.close()


def _context() -> Any:
    """fork while this process is one thread without the kernel: quick, nothing pickled. Otherwise a
    forkserver (a clean process that loads the kernel once and forks each child): the kernel's thread
    pool does not survive a fork, so a boolean in a child forked from a warm process waits forever."""
    if threading.active_count() == 1 and not any(m in sys.modules for m in ("OCP", "vtkmodules")):
        try:  # loaded once, before the fork, for both sides; importing starts no thread pool
            import build123d  # noqa: F401
        except ImportError:
            pass
        return mp.get_context("fork")
    ctx = mp.get_context("forkserver")
    ctx.set_forkserver_preload(["anyshape.core.evaluate", "build123d"])
    return ctx


def _drain(fd: int) -> str:
    os.set_blocking(fd, False)
    out = b""
    while len(out) < 1 << 16:
        try:
            chunk = os.read(fd, 1 << 14)
        except (BlockingIOError, OSError):
            break
        if not chunk:
            break
        out += chunk
    return out.decode(errors="replace")


def where(dump: str, inside: str = "") -> str:
    """The most recent frame of a faulthandler dump, preferring one under `inside`: `design.py:3 in main`."""
    frames = _FRAME.findall(dump)
    if not frames:
        return ""
    root = os.path.realpath(inside) + os.sep if inside else ""
    mine = [f for f in frames if root and os.path.realpath(f[0]).startswith(root)]
    file, line, fn = (mine or frames)[0]
    name = os.path.relpath(os.path.realpath(file), root) if mine else os.path.basename(file)
    return f"{name}:{line} in {fn}"


def run(fn: Callable, *args: Any, limit: float | None = None, inside: str = "", **kw: Any) -> tuple[Any, list]:
    """Return (result, findings). limit None or <= 0: in process, no limit. `inside`: the folder whose
    frame a timeout names first (the project). In a forkserver child `fn` and its arguments pickle."""
    if not limit or limit <= 0:
        return fn(*args, **kw), []
    ctx = _context()
    recv, send = ctx.Pipe(duplex=False)
    dump_r, dump_w = ctx.Pipe(duplex=False)
    p = ctx.Process(target=_child, args=(send, dump_w, limit, fn, args, kw), daemon=True)

    def crashed() -> tuple[Any, list]:
        p.join(1)
        return None, [Finding("error", "build.crashed", "", f"the build stopped without a result (exit {p.exitcode})",
                              hint="run it again in process (build.limit_s 0) to see the error")]
    try:
        p.start()
        send.close()
        dump_w.close()
        try:
            if not recv.poll(START_S) or recv.recv()[0] != "start":
                return crashed()
        except EOFError:
            return crashed()
        t0 = time.monotonic()
        if recv.poll(limit):
            try:
                kind, v = recv.recv()
            except EOFError:  # the child died without a word: a crash in native code, or killed from outside
                p.join(1)
                dump = _drain(dump_r.fileno())
                if not dump:  # with its stack dump it ran out of time instead (this side was slow to wait)
                    return crashed()
            else:
                if kind == "err":
                    raise v
                return v, []
        else:
            p.join(GRACE_S + 0.5)  # the child dumps where it is and leaves by itself
            dump = _drain(dump_r.fileno())
        at = where(dump, inside)
        return None, [Finding("error", "build.timeout", "",
                              f"the build ran past {limit:g} s and was stopped" + (f" at {at}" if at else ""),
                              value=round(time.monotonic() - t0, 1), limit=limit, unit="s", kind="measured",
                              hint="simplify the design, or raise build.limit_s in anyshape.json")]
    finally:
        if p.is_alive():
            p.kill()
        if p.pid is not None:
            p.join(1)
        for c in (send, recv, dump_r, dump_w):
            c.close()


def _probe(evaluate: Callable, project: Any) -> None:
    """In the child: evaluate for the clock and the shape cache. Its prints go nowhere, since the
    evaluation in the parent prints them again; its errors too, since that evaluation raises them again."""
    sys.stdout = sys.stderr = open(os.devnull, "w")
    try:
        evaluate(project)
    except Exception:  # noqa: BLE001
        pass


def build(evaluate: Callable, project: Any, provider: Any = None) -> Any:
    """`evaluate(project, provider)`, the design; under build.limit_s when the project sets it."""
    s = configured(project)
    if s is None:
        return evaluate(project, provider)
    t0 = time.perf_counter()
    _, findings = run(_probe, evaluate, project, limit=s, inside=str(project.dir))
    if not findings:
        # ponytail: the design's Python runs twice, its shapes once (in the child; read back from the disk
        # cache here): +0.1 s on an unchanged 73-node design, +0.4 s in a fresh process (measured).
        # Trigger: a design whose assembly code, not its parts, is slow. Upgrade: send the node tree and
        # findings back and rebind only the functions here (requirements, definitions).
        return evaluate(project, provider)
    from anyshape.model import Design, Node
    from .evaluate import revision
    root = Node("", project.name, "assembly", definition=str(project.root_ref or "scene"))
    design = Design(project, root, provider, findings)
    design.rev = revision(root, findings)
    design.stats = {"nodes": 1, "built": [], "hits": 0, "ms": round((time.perf_counter() - t0) * 1000, 1)}
    return design
