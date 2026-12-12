"""The application process of a project: find it, start it, call it, stop it.

One daemon per project (`anyshape.app.daemon`); `.anyshape/daemon.json` says where it listens.
This is the thin client every command uses: standard library only, no kernel, one TCP round trip
per command.
"""
from __future__ import annotations

import json
import os
import signal
import socket
import sys
import time
import zlib
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent
START_S = 30.0  # how long a cold start may take on a busy machine
BUSY_S = 5.0  # how long to look for the process that already holds the project


class DaemonLost(Exception):
    """The request reached the daemon but no answer came back."""


class DaemonHeld(DaemonLost):
    """Not one byte came back within `first` seconds: something holds the process (a long kernel
    call), so no thread of it took the request."""


def version() -> str:
    """The package version plus a stamp of the code: a daemon running older code is replaced."""
    from .. import __version__
    newest = n = 0
    for dirpath, dirnames, filenames in os.walk(PKG):
        dirnames[:] = [d for d in dirnames if d not in ("__pycache__", "ui")]
        for f in filenames:
            if f.endswith(".py"):
                newest = max(newest, os.stat(os.path.join(dirpath, f)).st_mtime_ns)
                n += 1
    return f"{__version__}+{zlib.crc32(f'{PKG}:{newest}:{n}'.encode()):08x}"


def release(root: Path | None = None) -> str:
    """The version a person is told: X.Y.Z in an app built by `tools/bundle`, X.Y.Z-dev anywhere else."""
    from .. import __version__
    return __version__ if ((root or PKG.parent) / "COMMIT").is_file() else __version__ + "-dev"


def commit(root: Path | None = None) -> str | None:
    """The short git commit the code was loaded from, read from the checkout's own files (no process
    is started) or the COMMIT file an app built by `tools/bundle` carries; None when there is neither. `version()` stays the stamp that
    replaces a daemon running older code: this only names what that code is."""
    try:
        root = root or PKG.parent
        if (root / "COMMIT").is_file():
            return (root / "COMMIT").read_text().strip()[:7]
        git = root / ".git"
        if git.is_file():  # a worktree: .git is a pointer to its folder inside the main checkout
            git = (root / git.read_text().split("gitdir:", 1)[1].strip()).resolve()
        head = (git / "HEAD").read_text().strip()
        if not head.startswith("ref:"):
            return head[:7]
        ref = head[4:].strip()
        shared = (git / (git / "commondir").read_text().strip()).resolve() if (git / "commondir").is_file() else git
        for base in (git, shared):
            if (base / ref).is_file():
                return (base / ref).read_text().strip()[:7]
        for line in (shared / "packed-refs").read_text().splitlines():
            if line.endswith(" " + ref):
                return line.split()[0][:7]
    except (OSError, IndexError):
        pass
    return None


def resources(pid: int | None = None) -> dict:
    """Resident memory and thread count of a process, read from outside it by `ps`."""
    import subprocess
    pid = pid or os.getpid()
    out = {}
    try:
        rss = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout
        out["rss_mb"] = round(int(rss.strip()) / 1024, 1)
        th = subprocess.run(["ps", "-M", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout
        out["os_threads"] = max(0, len(th.strip().splitlines()) - 1)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return out


def http(port: int, method: str, path: str, token: str = "", body: dict | None = None,
         timeout: float | None = None, headers: dict | None = None, first: float | None = None) -> tuple[int, bytes]:
    """One HTTP/1.0 exchange on 127.0.0.1. Raises ConnectionError before the request is sent,
    DaemonLost after, DaemonHeld when nothing came back within `first` seconds. Interim 1xx
    answers are read past."""
    data = json.dumps(body, separators=(",", ":")).encode() if body is not None else b""
    extra = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())
    head = (f"{method} {path} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nX-Anyshape-Token: {token}\r\n{extra}"
            f"Content-Type: application/json\r\nContent-Length: {len(data)}\r\n\r\n").encode()
    try:
        s = socket.create_connection(("127.0.0.1", port), timeout=2.0)
    except OSError as e:
        raise ConnectionError(str(e)) from None
    chunks = []
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.settimeout(timeout if first is None else first)
        s.sendall(head + data)
        while True:
            c = s.recv(1 << 16)
            if not c:
                break
            if not chunks and first is not None:
                s.settimeout(timeout)
            chunks.append(c)
    except OSError as e:
        raise (DaemonHeld if first is not None and not chunks else DaemonLost)(str(e)) from None
    finally:
        s.close()
    raw = b"".join(chunks)
    while True:
        top, sep, payload = raw.partition(b"\r\n\r\n")
        try:
            status = int(top.split(None, 2)[1])
        except (IndexError, ValueError):
            raise DaemonLost("no HTTP answer") from None
        if not 100 <= status < 200:
            return status, payload
        raw = payload


def state_file(project_dir: Path) -> Path:
    return Path(project_dir) / ".anyshape" / "daemon.json"


def running(project_dir: Path, timeout: float = 5.0) -> dict | None:
    """daemon.json of the live daemon of this project, checked by a ping; None when there is none."""
    try:
        info = json.loads(state_file(project_dir).read_text())
        status, body = http(int(info["port"]), "GET", "/api/ping", info["token"], timeout=timeout)
        ping = json.loads(body)
    except (OSError, ValueError, KeyError, TypeError, ConnectionError, DaemonLost):
        return None
    if status != 200 or ping.get("project") != str(Path(project_dir).resolve()) or ping.get("pid") != info.get("pid"):
        return None
    info.update(version=ping.get("version", ""), windows=ping.get("windows", 0), busy=ping.get("busy", False))
    return info


def owner(project_dir: Path) -> dict | None:
    """daemon.json when it names a live daemon process of this project, answering or not: a build
    that holds the interpreter (a long kernel call) leaves no thread free to answer a ping."""
    import subprocess
    try:
        info = json.loads(state_file(project_dir).read_text())
        pid = int(info["pid"])
        cmd = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True,
                             timeout=5).stdout.rstrip()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        return None
    want = f"--project {Path(project_dir).resolve()}"
    if "anyshape.app.daemon" in cmd and (cmd.endswith(want) or f"{want} " in cmd):
        return info
    return None


def _ready(fd: int, timeout: float) -> bytes:
    """What the starting daemon wrote on its ready pipe: b"ok", b"busy", or b"" when it died first."""
    import select
    end, data = time.monotonic() + timeout, b""
    while b"\n" not in data:
        left = end - time.monotonic()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            return b"late"
        chunk = os.read(fd, 64)
        if not chunk:
            break
        data += chunk
    return data.strip()


def start(project_dir: Path, extra: list[str] | None = None, timeout: float = START_S) -> dict | None:
    """Start the daemon detached, wait for its ping. None if it did not start or answer in time."""
    import subprocess
    project_dir = Path(project_dir).resolve()
    state = project_dir / ".anyshape"
    state.mkdir(exist_ok=True)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [str(PKG.parent), os.environ.get("PYTHONPATH")]))}
    env.pop("ANYSHAPE_NO_DAEMON", None)
    r, w = os.pipe()
    try:
        with open(state / "daemon.log", "ab") as log:
            p = subprocess.Popen([sys.executable, "-m", "anyshape.app.daemon", "--project", str(project_dir),
                                  "--detach", "--ready-fd", str(w), *(extra or [])], stdin=subprocess.DEVNULL,
                                 stdout=log, stderr=log, env=env, cwd=str(state), start_new_session=True,
                                 pass_fds=(w,))
        os.close(w)
        w = -1
        p.wait()  # the first process forks the daemon and exits at once; reaping it here leaves no zombie
        said = _ready(r, timeout)
    finally:
        os.close(r)
        if w >= 0:
            os.close(w)
    if said == b"":
        return None  # it died before serving: the log says why; the caller runs the verb itself
    if said == b"busy":  # another process holds the project; it rewrites daemon.json within a second
        timeout = min(timeout, BUSY_S)
    t0 = time.monotonic()
    delay = 0.01
    while time.monotonic() - t0 < timeout:
        info = running(project_dir)
        if info:
            return info
        time.sleep(delay)
        delay = min(delay * 1.5, 0.2)
    return None


def stop(project_dir: Path, info: dict | None = None, wait: float = 10.0) -> int | None:
    """Stop the project's daemon, answering or stuck; the pid stopped, or None when none was running."""
    info = info or running(project_dir) or owner(project_dir)
    if not info:
        return None
    pid = int(info["pid"])
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return pid
    t0 = time.monotonic()
    while time.monotonic() - t0 < wait:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return pid
        time.sleep(0.02)
    os.kill(pid, signal.SIGKILL)
    return pid


def ensure(project_dir: Path, extra: list[str] | None = None, info: dict | None = None) -> dict | None:
    """The running daemon of this project at the current code version, started if needed. One of
    other code is replaced only when nothing uses it: with a window open or a command running it is
    returned as it is, and the caller sees its version. `info`: its state as just answered, so it
    is not asked again."""
    info = info or running(project_dir)
    if info and info.get("version") != version():
        if info.get("windows") or info.get("busy"):
            return info
        stop(project_dir, info)
        info = None
    return info or start(project_dir, extra)


def _stale(info: dict, as_json: bool) -> str:
    """One warn row: the project's process runs other code and is in use, so it is left as is."""
    row = {"_": "warn", "code": "daemon.stale", "app": info.get("version", ""), "here": version(),
           "msg": "the project's process runs other code and is in use (a window, or a command)",
           "hint": "anyshape stop, then the verb again, moves it to this code"}
    if as_json:
        return json.dumps(row, separators=(",", ":")) + "\n"
    from ..model import line
    return line(row.pop("_"), **row) + "\n"


PING_S = 2.0  # status, view, selection: how long a held process may stay silent before they answer here
HELD = {"held": True}  # what _post returns when the process took nothing within `first` seconds


def _post(info: dict, path: str, body: dict, headers: dict | None = None, first: float | None = None) -> dict | None:
    """POST a command; its `{code, out, err}`, or None when nothing ran (nobody listens, another
    process on that port, older code that has no such path, or code of another version). A refusal
    that carries the process's state (its ping) comes back as `{"refused": state}`; silence for
    `first` seconds as HELD."""
    try:
        status, payload = http(int(info["port"]), "POST", path, str(info["token"]), body, headers=headers, first=first)
    except (ConnectionError, KeyError, TypeError, ValueError):
        return None
    except DaemonHeld:
        return HELD
    except DaemonLost as e:
        return {"code": 1, "out": "", "err": f"error code=daemon.lost msg={json.dumps(str(e))} "
                                             f"hint=\"the command may have run; see .anyshape/daemon.log\"\n"}
    if status in (401, 404, 409):
        try:
            state = json.loads(payload) if status == 409 else {}
        except ValueError:
            state = {}
        return {"refused": state} if isinstance(state, dict) and "pid" in state else None
    try:
        r = json.loads(payload)
    except ValueError:
        r = {}
    if status != 200 or "code" not in r:
        return {"code": 1, "out": "", "err": f"error code=daemon msg={json.dumps(r.get('msg') or str(status))}\n"}
    return r


def call(argv: list[str], project_dir: str | None = None, start: bool = True) -> dict | None:
    """Run `argv` (a verb and its arguments) in the project's process: `{code, out, err}`.

    One round trip when the process is there: the post carries this code's version in a header and
    the reply is the answer, either the command's result or a refusal carrying the process's state
    (its version, pid, windows, busy), from which the rest is decided without asking again: a
    process of other code is replaced, or left as is while in use. Status, view and selection
    (`start` False) attach: a process of other code answers them by its code and the reply says so;
    status behind a running command, or silence for PING_S (a build holds the process), is answered
    here. Only a post nobody takes (no daemon.json, nobody listening, another process on that port,
    older code) pings first, the two-step path. None means run it in this process instead: there
    is no project, no daemon and `start` is False, or the daemon could not be started.
    """
    from ..project import Project, ProjectError
    try:
        project = Project.find(project_dir)
    except ProjectError:
        return None
    body = {"argv": argv, "json": "--json" in argv[:1], "cwd": os.getcwd()}
    try:
        known = json.loads(state_file(project.dir).read_text())
    except (OSError, ValueError):
        known = None
    said = None  # the process's state, from its refusal
    if isinstance(known, dict):
        head = {"X-Anyshape-Version": version(), **({} if start else {"X-Anyshape-Attach": "1"})}
        # ponytail: a held process may still run an attach verb's post once it is free, after this
        # process answered it; status and selection only read, view sets a camera. Upgrade: a
        # cancel the daemon checks before running, if that ever matters.
        r = _post(known, "/api/run", {**body, "project": str(project.dir)}, head, None if start else PING_S)
        if r is HELD:
            return None  # answered here: held
        if r is not None and "refused" not in r:
            if "version" in r:  # attached to a process of other code: it answered, by its code
                r["err"] = _stale({"version": r.pop("version")}, body["json"]) + (r.get("err") or "")
            return r
        state = r and r["refused"]
        if state and state.get("project") == str(project.dir) and state.get("pid") == known.get("pid"):
            if not start:
                return None  # answered here: status behind a running command
            said = {**known, **state}
    # The two-step path: status, view, selection ping first, briefly: a process that a build holds
    # answers nothing, and status must say so rather than wait behind the build.
    info = ensure(project.dir, info=said) if start else running(project.dir, timeout=PING_S)
    if not start and (info is None or (info.get("busy") and [a for a in argv if a != "--json"][:1] == ["status"])):
        return None  # answered here: hung, busy or off
    if info is None:
        if start:  # say why this command is slow; the verb still runs, here
            sys.stderr.write('warn code=app.start msg="the application process did not start; running here" '
                             'hint="see .anyshape/daemon.log"\n')
        return None
    if info.get("version") != version():
        warn = _stale(info, body["json"])
        if not start:  # status, view, selection: the process with the window answers them, by its code
            r = _post(info, "/api/cmd", body)
            if r is not None:
                r["err"] = warn + (r.get("err") or "")
            return r
        sys.stderr.write(warn)  # the rest runs here; the window and its process are left alone
        return None
    return _post(info, "/api/cmd", body)  # None: it went away before taking the command; run it here
