"""See a design in the native window, verb by verb: the check a person would make by eye.

    tools/slot tools/py macos/drive.py EXAMPLE ["build;check;view camera top;report"]

Copies `examples/EXAMPLE` to `out/macos/<time>/`, opens it in `dist/AnyShape.app` (build it first with
`macos/build.sh`) on the real daemon, runs each verb through the command line against that daemon,
and writes a snapshot of the whole window after each one: `out/macos/<time>/NN-verb.png`. Then it
quits the app, which stops the daemon it started. Prints one line per verb and per snapshot.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    name = argv[0]
    verbs = [v.split() for v in (argv[1] if len(argv) > 1 else "build;check;view camera iso;report").split(";")]
    app = ROOT / "dist/AnyShape.app/Contents/MacOS/AnyShape"
    if not app.exists():
        print("no dist/AnyShape.app: run macos/build.sh", file=sys.stderr)
        return 1
    here = ROOT / "out/macos" / time.strftime("%H%M%S")
    proj = here / name
    shutil.copytree(ROOT / "examples" / name, proj, ignore=shutil.ignore_patterns(".anyshape", "out", "__pycache__"))
    shot, log = here / "now.png", here / "app.out"
    env = {**os.environ, "ANYSHAPE_DAEMON": "anyshape.app.daemon", "ANYSHAPE_ROOT": str(ROOT),
           "ANYSHAPE_PYTHON": sys.executable, "ANYSHAPE_MACOS_SHOT": str(shot), "ANYSHAPE_MACOS_SHOT_DELAY": "1e6"}
    env.pop("ANYSHAPE_NO_DAEMON", None)
    p = subprocess.Popen([str(app), str(proj), "-AnyShapeNoRecent", "YES"], stdout=log.open("w"),
                         stderr=subprocess.STDOUT, env=env)
    lines = lambda: log.read_text().splitlines()  # noqa: E731

    def wait(head: str, n: int = 1, timeout: float = 120) -> bool:
        end = time.time() + timeout
        while sum(ln.startswith(head) for ln in lines()) < n and time.time() < end and p.poll() is None:
            time.sleep(0.1)
        return sum(ln.startswith(head) for ln in lines()) >= n

    def snap(label: str) -> None:
        n = sum(ln.startswith("shot ") for ln in lines())
        p.send_signal(signal.SIGUSR1)
        if wait("shot ", n + 1, 20):
            shutil.copy(shot, here / f"{label}.png")
            print(f"shot {here / label}.png")

    try:
        if not wait("page port"):
            print(log.read_text(), file=sys.stderr)
            return 1
        time.sleep(4)  # the first scene and its meshes
        snap("00-open")
        for i, v in enumerate(verbs, 1):
            t = time.time()
            r = subprocess.run([sys.executable, "-m", "anyshape", "-C", str(proj), *v], capture_output=True,
                               text=True, env=env, timeout=900)
            print(f"verb {' '.join(v)} code={r.returncode} s={time.time() - t:.1f}")
            time.sleep(2)
            snap(f"{i:02d}-{v[0]}")
    finally:
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=30)
        print("\n".join(ln for ln in lines() if ln.startswith(("daemon", "page error", "alert"))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
