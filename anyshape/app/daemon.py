"""The application process of one project: `python -m anyshape.app.daemon --project DIR`.

Standard library only. Listens on 127.0.0.1, on a free port, and writes `.anyshape/daemon.json`
(`pid`, `port`, `token`, `version`) once it answers. Runs the same verbs as the command line, one at
a time, with the design cached by `project.stamp()`, and serves the window: the page, the scene,
meshes, files under `out/` and server-sent events. Exits on SIGTERM, after
`settings.app.idle_minutes` (default 30) with no request and no window, or when the project
folder disappears. Every cache has a size bound, every event subscriber is removed with its
connection, and the process owns no children but the build time limit's (`core.limit`, with
`settings.build.limit_s` set), each reaped.
"""
from __future__ import annotations

import argparse
import hmac
import json
import math
import mimetypes
import os
import queue
import secrets
import signal
import socket
import sys
import threading
import time
from collections import OrderedDict
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from ..context import Host
from ..project import FILE, Project
from .thumbs import Thumbs

UI = Path(__file__).parent / "ui"
MAX_BODY = 48 << 20  # a screenshot reply is the largest body
KEEPALIVE_S = 15.0
QUEUE = 512  # events buffered per window before it counts as gone
PLACEHOLDER = (b"<!doctype html><meta charset=utf-8><title>Any Shape</title>"
               b"<body style='background:#22272e;color:#adbac7;font:14px system-ui;padding:2em'>"
               b"The window is not built yet. The application is running.</body>")


class Lru:
    """A dict bounded by the total size of its values, oldest out first. Thread safe."""

    def __init__(self, max_bytes: int):
        self.max = max_bytes
        self.size = 0
        self._d: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def get(self, k):
        with self._lock:
            v = self._d.get(k)
            if v is not None:
                self._d.move_to_end(k)
            return v

    def put(self, k, v: bytes) -> None:
        with self._lock:
            old = self._d.pop(k, None)
            if old is not None:
                self.size -= len(old)
            if len(v) > self.max:
                return
            self._d[k] = v
            self.size += len(v)
            while self.size > self.max:
                _, gone = self._d.popitem(last=False)
                self.size -= len(gone)

    def __len__(self) -> int:
        return len(self._d)


class DaemonHost(Host):
    """Commands inside the daemon: one design per project, kept while `project.stamp()` holds."""

    def __init__(self, daemon: "Daemon | None" = None, build=None):
        self.daemon = daemon
        self._build = build
        self._last: tuple | None = None  # (key, design): one entry, so bounded

    def design(self, project: Project):
        # The stamp covers the files the build reads itself; anyshape.json was read before it, so
        # the data as read is in the key too: another writer's save in between is a new key, never
        # the old data under the new stamp. Dumping it costs microseconds.
        key = (project.dir, project.stamp(),
               json.dumps(project.data, sort_keys=True, separators=(",", ":"), default=str))
        if self._last and self._last[0] == key:
            return self._last[1]
        build = self._build
        if build is None:
            from ..core import build
        design = build(project)
        self._last = (key, design)
        return design

    def cached(self):
        return self._last[1] if self._last else None

    def emit(self, event: str, data: dict) -> None:
        if self.daemon:
            self.daemon.broadcast(event, data)

    def ask_ui(self, what: str, data: dict | None = None, timeout: float = 5.0) -> dict | None:
        return self.daemon.ask(what, data or {}, timeout) if self.daemon else None

    # what `status`, `stop`, `open` and `view` use when they run inside the daemon
    def windows(self) -> int:
        return len(self.daemon.subscribers) if self.daemon else 0

    def stats(self) -> dict:
        return self.daemon.stats() if self.daemon else {}

    def shutdown(self, reason: str = "stop") -> None:
        if self.daemon:
            self.daemon.shutdown(reason)


class _Lines:
    """A text stream that hands complete lines to a callback: what a stray print() becomes."""

    def __init__(self, sink):
        self.sink, self.buf = sink, ""

    def write(self, s: str) -> int:
        self.buf += s
        while "\n" in self.buf:
            ln, self.buf = self.buf.split("\n", 1)
            self.sink(ln)
        return len(s)

    def flush(self) -> None:
        if self.buf:
            self.sink(self.buf)
            self.buf = ""


def _finite(o):
    """`o` with every infinite or NaN float as None: JSON has no such numbers."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite(v) for v in o]
    return o


class _Stop(BaseException):
    """SIGTERM or SIGINT. Its own class: the command line catches SystemExit (argparse), and a part
    may raise KeyboardInterrupt or SystemExit itself; neither of those may end the process."""


class _Job:
    """A call handed to the main thread, with its result or exception."""

    __slots__ = ("fn", "done", "result", "exc")

    def __init__(self, fn):
        self.fn, self.done, self.result, self.exc = fn, threading.Event(), None, None

    def run(self) -> None:
        try:
            self.result = self.fn()
        except _Stop:
            self.exc = RuntimeError("the application stopped during this call")
            raise
        except BaseException as e:  # a part's KeyboardInterrupt or SystemExit ends this call, not the process
            self.exc = e if isinstance(e, Exception) else RuntimeError(f"{type(e).__name__} in this call")
        finally:
            self.done.set()


class Daemon:
    def __init__(self, project_dir: str | os.PathLike, build=None, port: int = 0, log=None):
        self.dir = Path(project_dir).resolve()
        self.token = secrets.token_urlsafe(24)
        from . import commit, version
        self.version, self.commit = version(), commit()  # the stamp that replaces stale code; what the code is
        self.host = DaemonHost(self, build)
        # Commands, builds and kernel calls run one at a time on the thread that called serve(): the
        # main thread of the daemon process, where window toolkits (VTK on macOS) insist on running.
        self.jobs: queue.Queue = queue.Queue(256)
        self._executor: threading.Thread | None = None
        self._closed = False
        self.busy = False
        self.inflight = 0  # requests being answered; the exit waits for them briefly
        self._lock = threading.Lock()  # subscribers and asks
        self.subscribers: set = set()
        self.pending: OrderedDict = OrderedDict()  # ask id -> (Event, slot)
        self.stopping = threading.Event()
        self.reason = ""
        self.last_request = time.monotonic()
        self.started = time.time()
        self.commands = 0
        self.meshes = Lru(256 << 20)
        self.thumbs = Thumbs(self.dir / ".anyshape" / "cache" / "thumbs")  # on disk, bounded by bytes
        self._scene: tuple | None = None  # (key, bytes); the key holds the design itself, so no id is reused
        self._seen: tuple | None = None  # the stamp the windows were last told about
        self.log = log or sys.stderr
        self.lock = None  # the open .anyshape/daemon.lock this process holds flock on (main sets it)
        self.server = Server(("127.0.0.1", port), Handler)
        self.server.app = self
        self.port = self.server.server_address[1]
        self.hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        self.origins = {f"http://{h}" for h in self.hosts}

    # -- life ----------------------------------------------------------------------------
    def project(self) -> Project:
        return Project.load(self.dir)

    def write_state(self) -> None:
        state = self.dir / ".anyshape"
        state.mkdir(exist_ok=True)
        tmp = state / f".daemon.{os.getpid()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"pid": os.getpid(), "port": self.port, "token": self.token, "version": self.version}, f)
        os.replace(tmp, state / "daemon.json")

    def clear_state(self) -> None:
        f = self.dir / ".anyshape" / "daemon.json"
        try:
            if json.loads(f.read_text()).get("pid") == os.getpid():
                f.unlink()
        except (OSError, ValueError):
            pass

    def serve(self, ready=None) -> None:
        """Answer until stopped: HTTP on a thread, the work on this one. daemon.json is written
        first and removed last; `ready()` is called once requests are answered."""
        self.write_state()
        self._executor = threading.current_thread()
        threading.Thread(target=self._watch, name="watch", daemon=True).start()
        http = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.25}, name="http",
                                daemon=True)
        http.start()
        self.say(f"start pid={os.getpid()} port={self.port} version={self.version}")
        if ready:
            ready()
        try:
            while not self.stopping.is_set():
                try:
                    job = self.jobs.get(timeout=0.25)
                except queue.Empty:
                    continue
                self.busy = True
                try:
                    job.run()
                finally:
                    self.busy = False
        finally:
            self.stopping.set()
            self.server.shutdown()
            self.clear_state()
            self._wake_all()
            self._closed = True
            while True:
                try:
                    job = self.jobs.get_nowait()
                except queue.Empty:
                    break
                job.exc = RuntimeError("the application stopped")
                job.done.set()
            end = time.monotonic() + 2.0
            while self.inflight and time.monotonic() < end:  # let the last answers (a `stop`) go out
                time.sleep(0.01)
            self.server.server_close()
            self.say(f"exit reason={self.reason or 'signal'}")

    def on_main(self, fn):
        """`fn()` on the serving thread, after whatever is queued before it; its result or exception."""
        if self._executor is None or threading.current_thread() is self._executor:
            return fn()
        if self.stopping.is_set():
            raise RuntimeError("the application is stopping")
        job = _Job(fn)
        self.jobs.put(job)
        while not job.done.wait(0.25):
            if self._closed:
                raise RuntimeError("the application stopped")
        if job.exc is not None:
            raise job.exc
        return job.result

    def shutdown(self, reason: str) -> None:
        """Stop soon, from any thread; the current response still goes out."""
        if self.stopping.is_set():
            return
        self.reason = reason
        self.stopping.set()
        self._wake_all()

    def say(self, msg: str) -> None:
        try:
            print(time.strftime("%H:%M:%S"), msg, file=self.log, flush=True)
        except (OSError, ValueError):
            pass

    def touch(self) -> None:
        self.last_request = time.monotonic()

    def _watch(self) -> None:
        """Idle exit, exit when the folder goes, and rebuild for open windows when files change."""
        while not self.stopping.wait(1.0):
            if not (self.dir / FILE).is_file():
                self.say("project folder gone")
                return self.shutdown("project gone")
            if not self._own():
                self.say("another process serves this project now")
                return self.shutdown("replaced")
            try:
                project = self.project()
            except Exception:
                continue  # half-edited by hand: wait for the next save
            idle = float(project.setting("app.idle_minutes", 30)) * 60
            if not self.subscribers and time.monotonic() - self.last_request > idle:
                return self.shutdown("idle")
            if self.subscribers:
                self._rebuild_if_changed(project)

    def _own(self) -> bool:
        """Stay the project's one process. The owner is whoever holds the lock file at its path, and
        daemon.json names the owner. A state folder moved or cleared under this process is taken back,
        unless another process took it first (False: step aside). A daemon.json that is missing or
        names another is written again."""
        if self.lock is None:  # not started by main(): nothing to defend
            return True
        state = self.dir / ".anyshape"
        path = state / "daemon.lock"
        try:
            held = os.stat(path).st_ino == os.fstat(self.lock.fileno()).st_ino
        except OSError:
            held = False
        if not held:
            import fcntl
            try:
                state.mkdir(exist_ok=True)
                f = open(path, "a+")
            except OSError:
                return True  # it cannot be made now; the next tick tries again
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                f.close()
                return False
            self.lock.close()  # the lock on the moved file goes with it
            self.lock = f
            try:  # the log followed the old folder; write where people look
                fd = os.open(state / "daemon.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
                if not os.isatty(2):
                    os.dup2(fd, 1)
                    os.dup2(fd, 2)
                os.close(fd)
            except OSError:
                pass
            self.say("state folder taken back")
        try:
            info = json.loads((state / "daemon.json").read_text())
            if (info.get("pid"), info.get("port"), info.get("token")) == (os.getpid(), self.port, self.token):
                return True
        except (OSError, ValueError, AttributeError):
            pass
        self.write_state()
        self.say("daemon.json written again")
        return True

    def _rebuild_if_changed(self, project: Project) -> None:
        stamp = project.stamp()
        if stamp == self._seen or self.busy or not self.jobs.empty():
            return  # a command is running; it tells the windows itself, and the next tick looks again
        self._seen = stamp
        try:
            design = self.on_main(lambda: self.host.design(self.project()))
        except Exception as e:
            self.say(f"rebuild failed: {type(e).__name__}: {e}")
            return
        self.broadcast("scene", {"rev": getattr(design, "rev", "")})

    # -- commands ------------------------------------------------------------------------
    def command(self, argv: list, json_mode: bool = False, cwd: str | None = None, by: str = "cli") -> dict:
        from .. import cli
        from ..context import Ctx
        out: list[str] = []
        err: list[str] = []
        t0 = time.perf_counter()

        def job() -> int:
            ctx = Ctx(host=self.host, project_dir=str(self.dir), json_mode=bool(json_mode),
                      out=out.append, err=err.append)
            ctx.by = by  # who ran it, kept beside its undo step: 'cli' or 'window'
            here = os.getcwd()
            try:
                if cwd and os.path.isdir(cwd):
                    os.chdir(cwd)  # relative paths in argv mean what the caller meant; one command at a time
                # A stray print() (design code, a library) goes to stderr: stdout is the command's rows,
                # and --json lines must stay JSON.
                with redirect_stdout(_Lines(err.append)), redirect_stderr(_Lines(err.append)):
                    code = cli.dispatch([str(a) for a in argv], ctx)
            except _Stop:
                raise
            except BaseException as e:  # a verb or a part that raises past run_verb must not end the process
                code = 1
                err.append(f"error code=crash msg={json.dumps(f'{type(e).__name__}: {e}'.rstrip(': '))} "
                           "hint=\"a bug, or a part that raised it; the application keeps running\"")
            finally:
                try:
                    os.chdir(here)
                except OSError:
                    pass
            self.commands += 1
            if self.subscribers:  # the command told the windows itself; the watcher need not
                try:
                    self._seen = self.project().stamp()
                except Exception:
                    pass
            return code

        try:
            code = self.on_main(job)
        except RuntimeError as e:
            code = 1
            err.append(f"error code=app.stopped msg={json.dumps(str(e))} hint=\"run the command again\"")
        ms = round((time.perf_counter() - t0) * 1000, 1)
        self.say(f"cmd {' '.join(map(str, argv))[:200]} code={code} ms={ms}")
        self.broadcast("log", {"argv": argv, "code": code, "ms": ms})
        return {"code": code, "out": "".join(s + "\n" for s in out), "err": "".join(s + "\n" for s in err)}

    def stats(self) -> dict:
        import resource

        from . import release
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (2**20 if sys.platform == "darwin" else 2**10)
        return {"pid": os.getpid(), "port": self.port, "uptime_s": round(time.time() - self.started),
                "windows": len(self.subscribers), "commands": self.commands, "threads": threading.active_count(),
                "peak_rss_mb": round(peak, 1), "meshes": len(self.meshes),
                "mesh_mb": round(self.meshes.size / 2**20, 1), "version": release(), "commit": self.commit}

    # -- scene and meshes ----------------------------------------------------------------
    def changed(self) -> int:
        """When the design was last edited (epoch seconds): an older file in `out/` is of an earlier one."""
        return round(max((s[1] for s in self.project().stamp()), default=0) / 1e9)

    def design(self):
        return self.on_main(lambda: self.host.design(self.project()))

    def scene_bytes(self) -> bytes:
        # Loaded inside the job: a command that saves between a load here and the build there would
        # otherwise cache the new stamp with the old data.
        project, design = self.on_main(lambda: (lambda p: (p, self.host.design(p)))(self.project()))
        key = (design, project.name, project.budget_usd)
        hit = self._scene
        if hit and hit[0][0] is design and hit[0][1:] == key[1:]:
            return hit[1]
        scene = {
            "rev": design.rev,
            "project": {"name": project.name, "dir": str(project.dir), "budget_usd": project.budget_usd},
            "root": design.root.to_dict(),
            "findings": [f.to_dict() for f in design.findings],
        }
        try:
            body = json.dumps(scene, separators=(",", ":"), default=str, allow_nan=False).encode()
        except ValueError:  # Infinity or NaN: the browser's JSON.parse refuses the whole scene
            scene = _finite(scene)
            scene["findings"].append({"severity": "warn", "code": "scene.nonfinite", "path": "",
                                      "msg": "a number in the design is infinite or not a number; shown empty",
                                      "hint": "anyshape check finds it; anyshape undo takes it back"})
            body = json.dumps(scene, separators=(",", ":"), default=str).encode()
        self._scene = (key, body)
        return body

    def mesh_bytes(self, key: str) -> bytes | None:
        b = self.meshes.get(key)
        if b is not None:
            return b

        def job():
            design = self.host.cached() or self.host.design(self.project())
            try:
                direct = getattr(design.provider, "mesh_bytes", None)  # the evaluator's disk cache
                return direct(key) if direct else design.provider.mesh(key).to_bytes()
            except KeyError:
                return None

        b = self.on_main(job)
        if b is None:
            return None
        self.meshes.put(key, b)
        return b

    def thumb_bytes(self, key: str) -> bytes | None:
        """A PNG of the part with shape key `key`, or of library entry `lib/KEY`; None when there is none."""
        from . import thumbs
        if key.startswith("lib/"):
            return thumbs.library(key[4:], self.thumbs, self.on_main)
        return thumbs.part(self.host.cached() or self.design(), key, self.thumbs, self.on_main)

    # -- events and asks -----------------------------------------------------------------
    def broadcast(self, event: str, data: dict) -> None:
        msg = (f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'), default=str)}\n\n").encode()
        with self._lock:
            subs = list(self.subscribers)
        for q in subs:
            try:
                q.put_nowait(msg)
            except queue.Full:  # a window that stopped reading: drop it, its thread ends
                self.unsubscribe(q)
                _put_end(q)

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(QUEUE)
        with self._lock:
            self.subscribers.add(q)
        self._seen = None  # a new window: look at the files at the next tick
        return q

    def unsubscribe(self, q) -> None:
        with self._lock:
            self.subscribers.discard(q)
        self.touch()  # the idle clock starts when the last window goes

    def _wake_all(self) -> None:
        with self._lock:
            subs, self.subscribers = list(self.subscribers), set()
            asks = list(self.pending.values())
        for q in subs:
            _put_end(q)
        for ev, _ in asks:
            ev.set()

    def ask(self, what: str, data: dict, timeout: float) -> dict | None:
        """Ask the windows; the first reply wins. None without a window or after `timeout`."""
        if not self.subscribers:
            return None
        ask_id = secrets.token_hex(6)
        ev, slot = threading.Event(), {}
        with self._lock:
            self.pending[ask_id] = (ev, slot)
            while len(self.pending) > 64:
                self.pending.popitem(last=False)[1][0].set()
        self.broadcast("ask", {"id": ask_id, "what": what, **data})
        ev.wait(timeout)
        with self._lock:
            self.pending.pop(ask_id, None)
        return slot.get("data")

    def reply(self, ask_id: str, data) -> bool:
        with self._lock:
            hit = self.pending.get(ask_id)
        if not hit:
            return False
        hit[1]["data"] = data
        hit[0].set()
        return True


def _put_end(q) -> None:
    try:
        q.put_nowait(None)
    except queue.Full:
        try:
            q.get_nowait()
            q.put_nowait(None)
        except (queue.Empty, queue.Full):
            pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False  # an open event stream must not hold up the exit
    allow_reuse_address = False
    app: Daemon
    LIVE_MAX = 64  # connections at once, event streams included; past it a new one is closed at once
    live = 0
    _count = threading.Lock()

    def process_request(self, request, client_address):
        with self._count:
            full = self.live >= self.LIVE_MAX
            if not full:
                self.live += 1
        if full:  # any local program could otherwise grow the threads and open files without limit
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            with self._count:
                self.live -= 1
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self._count:
                self.live -= 1


class Handler(BaseHTTPRequestHandler):
    server_version = "anyshape"
    sys_version = ""
    timeout = 5.0  # until the request line and headers are in: a connection that sends nothing ends soon
    BODY_S = 120.0  # then: a large body (a window's picture) on a busy machine, an event stream's writes
    server: Server

    def parse_request(self) -> bool:
        ok = super().parse_request()
        if ok:
            self.connection.settimeout(self.BODY_S)
        return ok

    def handle(self) -> None:
        app = self.server.app
        with app._lock:
            app.inflight += 1
        try:
            super().handle()
        finally:
            with app._lock:
                app.inflight -= 1

    def setup(self) -> None:
        super().setup()
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

    def log_message(self, fmt, *args) -> None:  # requests are not logged; commands are
        pass

    # -- replies -------------------------------------------------------------------------
    def _send(self, status: int, body: bytes, ctype: str = "application/json", cache: str = "no-store",
              extra: dict | None = None) -> None:
        head = [f"HTTP/1.0 {status} {self.responses.get(status, ('',))[0]}", f"Content-Type: {ctype}",
                f"Content-Length: {len(body)}", f"Cache-Control: {cache}", "X-Content-Type-Options: nosniff",
                # No other site may frame the window. 'self', not 'none': WebKit hands this policy to the
                # sheet's blob: frame, and 'none' leaves it blank.
                "Referrer-Policy: no-referrer", "X-Frame-Options: DENY",
                "Content-Security-Policy: frame-ancestors 'self'", "Connection: close"]
        head += [f"{k}: {v}" for k, v in (extra or {}).items()]
        try:
            self.wfile.write(("\r\n".join(head) + "\r\n\r\n").encode() + body)  # one write: no delayed ACK
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True

    def _json(self, status: int, obj) -> None:
        self._send(status, json.dumps(obj, separators=(",", ":"), default=str).encode())

    def _error(self, status: int, code: str, msg: str) -> None:
        self._json(status, {"error": code, "msg": msg})

    def _ping(self) -> dict:
        app = self.server.app
        return {"ok": True, "version": app.version, "project": str(app.dir), "pid": os.getpid(),
                "busy": app.busy, "windows": len(app.subscribers)}  # busy: a command runs

    def _interim(self) -> None:
        """An interim 102 before the command runs. Only a client that asked (X-Anyshape-Attach) gets
        one, and reads past it."""
        try:
            self.wfile.write(b"HTTP/1.1 102 Processing\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    # -- routing -------------------------------------------------------------------------
    def do_GET(self) -> None:
        self._route("GET")

    def do_POST(self) -> None:
        self._route("POST")

    def _route(self, method: str) -> None:
        app = self.server.app
        app.touch()
        url = urlsplit(self.path)
        path = url.path
        if self.headers.get("Host", "") not in app.hosts:
            return self._error(403, "host", "Host must be 127.0.0.1:PORT or localhost:PORT")
        given = self.headers.get("X-Anyshape-Token", "")
        if not given and method == "GET":
            given = parse_qs(url.query).get("token", [""])[0]
        known = hmac.compare_digest(given.encode(), app.token.encode())
        # the page carries the token, so it needs the token too: another account on this machine
        # shares loopback and would otherwise read it there. Its scripts and icon hold no secret.
        if method == "GET" and path.startswith("/ui/"):
            return self._static(path)
        if method == "GET" and path in ("/", "/index.html"):
            return self._static(path) if known else self._error(401, "token", "open the address with its ?token=")
        if method == "GET" and path == "/favicon.ico":  # static, asked by every browser without the token
            f = UI / "favicon.ico"
            if f.is_file():
                return self._send(200, f.read_bytes(), "image/x-icon", cache="max-age=86400")
            return self._send(204, b"", "image/x-icon", cache="max-age=86400")
        if not known:
            return self._error(401, "token", "a valid X-Anyshape-Token is required")
        origin = self.headers.get("Origin")
        if origin and origin not in app.origins:
            return self._error(403, "origin", "cross-origin requests are refused")
        try:
            if method == "GET":
                if path == "/api/ping":
                    return self._json(200, self._ping())
                if path == "/api/scene":
                    return self._send(200, app.scene_bytes())
                if path.startswith("/api/mesh/"):
                    return self._mesh(unquote(path[len("/api/mesh/"):]))
                if path.startswith("/api/thumb/"):
                    return self._thumb(unquote(path[len("/api/thumb/"):]))
                if path == "/api/events":
                    return self._events()
                if path.startswith("/api/file/"):
                    return self._file(unquote(path[len("/api/file/"):]))
                if path == "/api/files":
                    return self._json(200, {**list_files(app.dir / "out"), "changed": app.changed()})
            elif method == "POST":
                if path.startswith("/api/import/"):
                    return self._incoming(unquote(path[len("/api/import/"):]))
                body = self._body()
                if body is None:
                    return
                if path in ("/api/cmd", "/api/run"):
                    argv = body.get("argv")
                    if not isinstance(argv, list) or not argv:
                        return self._error(400, "argv", "argv must be a non-empty list")
                    stale = False
                    if path == "/api/run":
                        # the command line client's one round trip: its code's version in a header (the
                        # body for older clients); with Attach (status, view, selection) a process of
                        # other code still answers, by its code, and says so
                        stale = (self.headers.get("X-Anyshape-Version") or body.get("version")) != app.version
                        attach = self.headers.get("X-Anyshape-Attach") == "1"
                        if (body.get("project") != str(app.dir) or (stale and not attach)
                                or (attach and app.busy and [a for a in argv if a != "--json"][:1] == ["status"])):
                            # other code, a copy of this project carrying its daemon.json, or status
                            # behind a running command: refused before running, and the reply is the ping,
                            # so the client decides without asking again
                            return self._json(409, {**self._ping(), "ok": False, "error": "version", "msg": app.version})
                        if attach:  # taken: a client that hears nothing soon knows the process is held
                            self._interim()
                    # the command line client always sends its working directory; the window has none
                    by = "cli" if path == "/api/run" or "cwd" in body else "window"
                    r = app.command(argv, body.get("json", False), body.get("cwd"), by)
                    return self._json(200, {**r, "version": app.version} if stale else r)
                if path == "/api/ui/reply":
                    ok = app.reply(str(body.get("id", "")), body.get("data"))
                    return self._json(200 if ok else 404, {"ok": ok})
            self._error(404, "not_found", f"{method} {path}")
        except Exception as e:  # one bad request never ends the process
            app.say(f"error {method} {path}: {type(e).__name__}: {e}")
            self._error(500, "server", f"{type(e).__name__}: {e}")

    def _incoming(self, name: str) -> None:
        """A model file the window was given: its path, for the `import` verb to take it from."""
        from ..direct import bring, ops
        stem, ext = os.path.splitext(os.path.basename(name))
        n = int(self.headers.get("Content-Length") or 0)
        if ext.lower() not in bring.TYPES:
            return self._error(400, "type", "a .step, .stp or .stl file")
        if not 0 < n <= ops.IMPORT_MAX_BYTES:
            return self._error(413, "body", f"a file of 1 byte to {ops.IMPORT_MAX_BYTES >> 20} MB")
        to = self.server.app.dir / bring.INCOMING / f"{bring.plain(stem)}{ext.lower()}"
        to.parent.mkdir(parents=True, exist_ok=True)
        with to.open("wb") as f:
            while n > 0 and (chunk := self.rfile.read(min(n, 1 << 20))):
                f.write(chunk)
                n -= len(chunk)
        if n:
            return self._error(400, "body", "the file did not arrive whole")
        self._json(200, {"path": str(to)})

    def _body(self) -> dict | None:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_BODY:
            self._error(413, "body", f"body must be 0 to {MAX_BODY} bytes")
            return None
        try:
            obj = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            self._error(400, "json", "the body is not JSON")
            return None
        if not isinstance(obj, dict):
            self._error(400, "json", "the body must be an object")
            return None
        return obj

    # -- content -------------------------------------------------------------------------
    def _static(self, path: str) -> None:
        rel = "index.html" if path in ("/", "/index.html") else path[len("/ui/"):]
        f = safe_join(UI, unquote(rel))
        if f is None or not f.is_file():
            if rel == "index.html":
                return self._send(200, self._inject(PLACEHOLDER), "text/html; charset=utf-8")
            return self._error(404, "not_found", path)
        body = f.read_bytes()
        ctype = content_type(f)
        if f.name == "index.html" and f.parent == UI:
            body = self._inject(body)
        self._send(200, body, ctype, cache="no-cache")

    def _inject(self, html: bytes) -> bytes:
        token = self.server.app.token.encode()
        empty = b'<meta name="anyshape-token" content="">'
        if empty in html:
            return html.replace(empty, b'<meta name="anyshape-token" content="' + token + b'">', 1)
        meta = b'<meta name="anyshape-token" content="' + token + b'">'
        low = html.lower()
        i = low.find(b"<head>")
        if i >= 0:
            return html[: i + 6] + meta + html[i + 6:]
        return meta + html

    def _mesh(self, key: str) -> None:
        b = self.server.app.mesh_bytes(key)
        if b is None:
            return self._error(404, "mesh", f"no mesh {key!r}")
        self._send(200, b, "application/octet-stream", cache="public, max-age=31536000, immutable")

    def _thumb(self, key: str) -> None:
        b = self.server.app.thumb_bytes(key)
        if b is None:
            return self._error(404, "thumb", f"no part or library entry {key!r} to draw")
        self._send(200, b, "image/png", cache="no-cache")

    def _file(self, rel: str) -> None:
        f = safe_join(self.server.app.dir / "out", rel)
        if f is None or not f.is_file():
            return self._error(404, "file", f"no file out/{rel}")
        size = f.stat().st_size
        head = (f"HTTP/1.0 200 OK\r\nContent-Type: {content_type(f)}\r\nContent-Length: {size}\r\n"
                f"Cache-Control: no-cache\r\nX-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n")
        try:
            self.wfile.write(head.encode())
            with open(f, "rb") as fh:
                while chunk := fh.read(1 << 20):
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True

    def _events(self) -> None:
        app = self.server.app
        q = app.subscribe()
        try:
            self.wfile.write(b"HTTP/1.0 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-store\r\n"
                             b"X-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n: open\n\n")
            while not app.stopping.is_set():
                try:
                    msg = q.get(timeout=KEEPALIVE_S)
                except queue.Empty:
                    msg = b": ka\n\n"
                if msg is None:
                    break
                self.wfile.write(msg)
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            pass
        finally:
            app.unsubscribe(q)
            self.close_connection = True


def list_files(out: Path, limit: int = 2000) -> dict:
    """What `out/` holds, newest first: `{files: [{path, bytes, mtime}], more}`."""
    files = []
    if out.is_dir():
        for dirpath, dirnames, names in os.walk(out):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for n in names:
                f = Path(dirpath) / n
                if n.startswith(".") or f.is_symlink():  # a link may point outside; /api/file refuses it
                    continue
                try:
                    st = f.stat()
                except OSError:
                    continue
                files.append({"path": f.relative_to(out).as_posix(), "bytes": st.st_size, "mtime": round(st.st_mtime)})
    files.sort(key=lambda r: (-r["mtime"], r["path"]))
    return {"files": files[:limit], "more": max(0, len(files) - limit)}


def safe_join(base: Path, rel: str) -> Path | None:
    """`base/rel` when it stays inside `base` after resolving `..` and links; else None."""
    if "\x00" in rel:
        return None
    try:
        root = base.resolve()
        target = (root / rel.lstrip("/")).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    return target if target == root or target.is_relative_to(root) else None


def content_type(f: Path) -> str:
    ext = f.suffix.lower()
    if ext in (".js", ".mjs"):
        return "text/javascript; charset=utf-8"
    if ext in (".html", ".css", ".svg", ".txt", ".md", ".csv", ".json"):
        base = {"html": "text/html", "css": "text/css", "svg": "image/svg+xml", "txt": "text/plain",
                "md": "text/markdown", "csv": "text/csv", "json": "application/json"}[ext[1:]]
        return f"{base}; charset=utf-8"
    return mimetypes.guess_type(f.name)[0] or "application/octet-stream"


def _load(ref: str):
    import importlib
    mod, _, fn = ref.partition(":")
    return getattr(importlib.import_module(mod), fn)


def _trim_log(f: Path, keep: int = 1 << 20, over: int = 8 << 20) -> None:
    # ponytail: the log is trimmed to its last 1 MB at start once it passes 8 MB; a rotating
    # handler is the upgrade if anyone needs older lines.
    try:
        if f.stat().st_size > over:
            with open(f, "rb") as fh:
                fh.seek(-keep, os.SEEK_END)
                tail = fh.read()
            f.write_bytes(tail)
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m anyshape.app.daemon")
    p.add_argument("--project", required=True)
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--detach", action="store_true", help="fork into the background, for the client")
    p.add_argument("--build", default="", help="module:function instead of anyshape.core.build (tests)")
    p.add_argument("--no-warm", action="store_true", help="do not import the kernel at start")
    p.add_argument("--ready-fd", type=int, default=-1, help="write ok (serving) or busy (another serves) here")
    a = p.parse_args(argv)

    def ready(msg: bytes) -> None:
        if a.ready_fd >= 0:
            try:
                os.write(a.ready_fd, msg + b"\n")
                os.close(a.ready_fd)
            except OSError:
                pass
            a.ready_fd = -1

    d = Path(a.project).resolve()
    # `python -m` put the starting folder on sys.path; the project's own files must not be importable
    # as modules (design.py would shadow the evaluator's `design`), and commands chdir per call.
    sys.path[:] = [x for x in sys.path if x not in ("", ".", os.getcwd(), str(d))]
    if not (d / FILE).is_file():
        print(f"no {FILE} in {d}", file=sys.stderr)
        return 2
    if a.detach:
        if os.fork() > 0:
            os._exit(0)  # the client reaps this parent at once; the daemon is nobody's child
        os.setsid()
    from .. import background
    background.stay()  # after the fork, which the system's frameworks do not survive
    state = d / ".anyshape"
    state.mkdir(exist_ok=True)
    import fcntl
    lock = open(state / "daemon.lock", "a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another daemon serves this project", file=sys.stderr)
        ready(b"busy")
        return 0
    _trim_log(state / "daemon.log")
    os.environ["ANYSHAPE_NO_DAEMON"] = "1"  # a verb that runs the CLI again stays in this process
    daemon = Daemon(d, build=_load(a.build) if a.build else None, port=a.port)
    daemon.lock = lock

    def _stop(signum, frame):
        if daemon.stopping.is_set():
            return  # a second signal must not cut the cleanup short
        daemon.shutdown(signal.Signals(signum).name.lower())  # ends the loop even if a part swallows _Stop
        raise _Stop

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    if not (a.build or a.no_warm):
        def warm():
            try:
                import anyshape.core  # noqa: F401
                import build123d  # noqa: F401
            except Exception as e:
                daemon.say(f"warm: {type(e).__name__}: {e}")
        threading.Thread(target=warm, name="warm", daemon=True).start()
    try:
        daemon.serve(ready=lambda: ready(b"ok"))
    except (SystemExit, _Stop):
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
