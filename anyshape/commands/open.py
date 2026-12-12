"""Open the window: the native app in `dist/`, else the browser.

    open [--sheet] [--url]

Starts the project's application process if it is not running. `--sheet` shows the model with
its materials sheet beside it. `--url` prints the address and opens nothing. On a Mac with the
Swift compiler, the native app is built from `macos/` the first time (into `dist/`, which git
ignores); a command line inside the app opens the app it is in. The app is given the address and reads nothing from the project folder; when its window
does not appear within a few seconds, or it cannot be built, the browser opens instead.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

HELP = "open the window on the project, starting its application process"

ROOT = Path(__file__).resolve().parents[2]
CARRIED = next((p for p in ROOT.parents if p.suffix == ".app"), None)  # the app this code runs inside
NATIVE = CARRIED or ROOT / "dist" / "AnyShape.app"
BUILD = ROOT / "macos" / "build.sh"
SOURCE = ROOT / "macos" / "AnyShape.swift"


def launch(cmd: list[str]) -> None:
    subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=30, check=False)


def built(app: Path) -> bool:
    """A whole app, built from the source as it is now: a build that failed halfway leaves the folder
    without these, and an app older than its source may not take the arguments open gives it."""
    binary = app / "Contents" / "MacOS" / "AnyShape"
    if not ((app / "Contents" / "Info.plist").is_file() and binary.is_file()):
        return False
    try:
        return binary.stat().st_mtime >= SOURCE.stat().st_mtime
    except OSError:
        return True  # no source here to compare with: the app is what there is


def in_use(app: Path) -> bool:
    """Whether a process runs from this app. Its files are then left alone, whatever their age."""
    programs = [*(app / "Contents" / "MacOS").glob("*"), *(app / "Contents/Resources/python/bin").glob("*")]
    if not programs:
        return False
    try:
        return bool(subprocess.run(["/usr/sbin/lsof", "-t", "--", *map(str, programs)], stdin=subprocess.DEVNULL,
                                   capture_output=True, timeout=10).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return True  # not known to be free


def native(ctx) -> Path | None:
    """The native app, built once when it is missing and this Mac can compile it; None for the browser."""
    if sys.platform != "darwin":
        return None
    if NATIVE == CARRIED or built(NATIVE):
        return NATIVE
    if in_use(NATIVE):
        ctx.row("warn", code="open.older", msg="the window that is open runs an older build of the app",
                hint="quit Any Shape, then anyshape open builds and opens the new one")
        return NATIVE
    if not (BUILD.is_file() and shutil.which("swiftc")):
        return None
    try:
        subprocess.run([str(BUILD)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=300, check=True)
    except (OSError, subprocess.SubprocessError):
        ctx.row("warn", code="open.build", msg="the native app did not build; the browser opens instead",
                hint="run macos/build.sh to see why")
        return None
    return NATIVE if built(NATIVE) else None


def run(argv, ctx) -> int:
    from ..cli import parser
    p = parser("open")
    p.add_argument("--sheet", action="store_true")
    p.add_argument("--url", action="store_true")
    try:
        a = p.parse_args(argv)
    except ValueError as e:
        return ctx.fail("usage", str(e), hint="open [--sheet] [--url]", status=2)
    project = ctx.project
    stats = getattr(ctx.host, "stats", None)
    if stats:  # asked from inside the application: it is running already
        info = {"port": stats()["port"], "token": getattr(getattr(ctx.host, "daemon", None), "token", "")}
    else:
        if os.environ.get("ANYSHAPE_NO_DAEMON"):
            return ctx.fail("app.off", "the window needs the application process, and ANYSHAPE_NO_DAEMON is set",
                            hint="unset ANYSHAPE_NO_DAEMON")
        from ..app import ensure
        info = ensure(project.dir)
        if not info:
            return ctx.fail("app.start", "the application process did not start", hint="see .anyshape/daemon.log")
    url = f"http://127.0.0.1:{info['port']}/" + ("?sheet=1" if a.sheet else "")
    # the page needs the token (docs/security.md); the address shown keeps it out of logs
    full = f"http://127.0.0.1:{info['port']}/?token={info['token']}" + ("&sheet=1" if a.sheet else "")
    if a.url:
        ctx.row("open", url=full, app="none")
        return 0
    app = native(ctx)
    if app:
        # The app is handed the address as its document and reads nothing from the project folder (a
        # folder on the Desktop would wait on an access prompt). A running app takes it too and reuses
        # the project's window, so opening again brings that one forward rather than a second.
        before = windows(ctx, info)
        launch(["open", "-a", str(app), full])
        if before or wait_window(ctx, info, before):
            ctx.row("open", url=url, app="native")
            return 0
        ctx.row("warn", code="open.native", msg=f"no native window within {WAIT_S:g} s; the browser opens instead")
    launch(["open", full] if sys.platform == "darwin" else ["xdg-open", full])
    ctx.row("open", url=url, app="browser")
    return 0


WAIT_S = 5.0  # how long a launched native app has to show its window


def windows(ctx, info: dict) -> int:
    """Windows the application process serves now: event streams open on it."""
    count = getattr(ctx.host, "windows", None)
    if count:
        return count()
    import json
    from ..app import DaemonLost, http
    try:
        return int(json.loads(http(int(info["port"]), "GET", "/api/ping", info["token"], timeout=2.0)[1])["windows"])
    except (OSError, ValueError, KeyError, TypeError, DaemonLost):
        return 0


def wait_window(ctx, info: dict, before: int, timeout: float | None = None) -> bool:
    """Whether a new window registered within `timeout` seconds."""
    import time
    end = time.monotonic() + (WAIT_S if timeout is None else timeout)
    while time.monotonic() < end:
        if windows(ctx, info) > before:
            return True
        time.sleep(0.1)
    return False
