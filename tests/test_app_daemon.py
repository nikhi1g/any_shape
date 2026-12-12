"""The daemon: token and Host checks, endpoints, events, asks, one command at a time, caches,
rebuild on change, idle exit, exit when the folder goes, safe files, and no leaks.

Designs come from `fake_build` (no kernel), so these tests are light. Every daemon a test starts is
stopped by its fixture, and the fixture checks that the process is gone.
"""
import json
import os
import signal
import socket
import statistics
import sys
import threading
import time
import types
from pathlib import Path

import pytest

from anyshape import app, cli
from anyshape.app.daemon import Daemon, DaemonHost, Lru, safe_join
from anyshape.model import Design, Finding, Node
from anyshape.project import Project

FAKE = "tests.test_app_daemon:fake_build"
_BUILDS = [0]


class FakeMesh:
    def __init__(self, key):
        self.key = key

    def to_bytes(self):
        return b"ASM1" + self.key.encode() * 1000


class FakeProvider:
    def shape(self, key):
        raise KeyError(key)

    def mesh(self, key):
        if key not in ("k1", "k2"):
            raise KeyError(key)
        return FakeMesh(key)


def fake_build(project):
    _BUILDS[0] += 1
    time.sleep(float(project.setting("test.build_s", 0)))  # a long build, for stopping one midway
    if project.setting("test.hold_s", 0):  # a build that holds the interpreter, as a kernel call does
        import ctypes
        ctypes.PyDLL(None).sleep(int(project.setting("test.hold_s", 0)))
    root = Node("", project.name, "assembly", children=[
        Node("a", "a", "made", shape_key="k1"), Node("b", "b", "made", shape_key="k2")])
    return Design(project, root, FakeProvider(), findings=[Finding("info", "fake.build", msg=str(_BUILDS[0]))],
                  rev=f"r{_BUILDS[0]}")


def make_project(tmp_path, **settings) -> Path:
    d = tmp_path / "proj"
    Project(d, {"name": "proj", "budget_usd": 100, "settings": {"app": settings} if settings else {}}).save()
    return d


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def get(d, path, token=None, host=None):
    return app.http(d.port, "GET", path, d.token if token is None else token) if host is None else raw(d.port, path, host, d.token)


def raw(port, path, host, token):
    s = socket.create_connection(("127.0.0.1", port))
    s.sendall(f"GET {path} HTTP/1.0\r\nHost: {host}\r\nX-Anyshape-Token: {token}\r\n\r\n".encode())
    data = b""
    while c := s.recv(65536):
        data += c
    s.close()
    return int(data.split()[1]), data.partition(b"\r\n\r\n")[2]


class Events:
    """A window's event stream, read on a socket."""

    def __init__(self, port, token):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.s.sendall(f"GET /api/events?token={token} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
        self.buf = b""
        while b": open\n\n" not in self.buf:  # written once this window is subscribed
            c = self.s.recv(65536)
            assert c, "the event stream closed"
            self.buf += c
        self.buf = self.buf.split(b": open\n\n", 1)[1]

    def next(self, name, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            while b"\n\n" in self.buf:
                block, self.buf = self.buf.split(b"\n\n", 1)
                lines = dict(ln.split(": ", 1) for ln in block.decode().splitlines() if ln.startswith(("event", "data")))
                if lines.get("event") == name:
                    return json.loads(lines["data"])
            self.s.settimeout(max(0.01, end - time.monotonic()))
            try:
                c = self.s.recv(65536)
            except socket.timeout:
                break
            if not c:
                return None
            self.buf += c
        raise TimeoutError(name)

    def close(self):
        self.s.close()


@pytest.fixture
def live(tmp_path):
    """A daemon serving on a thread of this process."""
    d = Daemon(make_project(tmp_path), build=fake_build)
    t = threading.Thread(target=d.serve, daemon=True)
    t.start()
    yield d
    d.shutdown("test")
    t.join(10)
    assert not t.is_alive()


@pytest.fixture
def spawn(tmp_path, monkeypatch):
    """Start real daemon processes; every one is stopped and checked gone at the end."""
    monkeypatch.delenv("ANYSHAPE_NO_DAEMON", raising=False)
    pids = []

    def go(project_dir, extra=("--build", FAKE)):
        info = app.start(project_dir, extra=list(extra))
        assert info, (Path(project_dir) / ".anyshape" / "daemon.log").read_text()
        pids.append(int(info["pid"]))
        return info

    yield go
    for pid in pids:
        if alive(pid):
            os.kill(pid, signal.SIGTERM)
        end = time.monotonic() + 10
        while alive(pid) and time.monotonic() < end:
            time.sleep(0.02)
        assert not alive(pid), f"daemon {pid} still running"


@pytest.mark.skipif(sys.platform != "darwin", reason="the Dock is macOS's")
def test_the_daemon_never_shows_in_the_dock(tmp_path, spawn):
    """Design code here opens an off-screen window, which made the daemon a blank icon named python."""
    pytest.importorskip("vtkmodules")
    import subprocess
    d = make_project(tmp_path)
    (d / "design.py").write_text("from vtkmodules import vtkRenderingOpenGL2\n"
                                 "from vtkmodules.vtkRenderingCore import vtkRenderWindow\n"
                                 "w = vtkRenderWindow()\nw.SetOffScreenRendering(1)\nw.Initialize()\n"
                                 f"open({str(tmp_path / 'opened')!r}, 'w').write(str(w.IsCurrent()))\n"
                                 "from anyshape import part\n\n\n@part()\ndef proj():\n"
                                 "    from build123d import Box\n    return Box(1, 1, 1)\n")
    data = json.loads((d / "anyshape.json").read_text())
    (d / "anyshape.json").write_text(json.dumps({**data, "root": "design:proj"}))
    pid = spawn(d, extra=())["pid"]
    assert cli.main(["-C", str(d), "build"]) == 0
    assert (tmp_path / "opened").read_text() == "True"  # else this proves nothing
    shown = subprocess.run(["lsappinfo", "list"], capture_output=True, text=True).stdout
    mine = [ln for ln in shown.splitlines() if f"pid = {pid} " in ln]
    assert not [ln for ln in mine if 'type="Foreground"' in ln or 'type="UIElement"' in ln], mine


# -- in-process daemon: the HTTP surface -----------------------------------------------------
def test_token_host_and_origin_checks(live):
    assert get(live, "/api/ping", token="")[0] == 401
    assert get(live, "/api/ping", token="nope")[0] == 401
    status, body = get(live, "/api/ping")
    ping = json.loads(body)
    assert status == 200 and ping["ok"] and ping["pid"] == os.getpid() and ping["project"] == str(live.dir)
    assert raw(live.port, "/api/ping", "evil.example:80", live.token)[0] == 403  # DNS rebinding
    assert raw(live.port, "/", f"attacker.test:{live.port}", live.token)[0] == 403
    assert raw(live.port, "/api/ping", f"localhost:{live.port}", live.token)[0] == 200
    s = socket.create_connection(("127.0.0.1", live.port))
    body = b'{"argv":["--version"]}'
    s.sendall(f"POST /api/cmd HTTP/1.0\r\nHost: 127.0.0.1:{live.port}\r\nX-Anyshape-Token: {live.token}\r\n"
              f"Origin: http://evil.example\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
    assert b" 403 " in s.recv(4096)
    s.close()
    # the token in the query is for GET only
    s = socket.create_connection(("127.0.0.1", live.port))
    s.sendall(f"POST /api/cmd?token={live.token} HTTP/1.0\r\nHost: 127.0.0.1:{live.port}\r\n"
              f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
    assert b" 401 " in s.recv(4096)
    s.close()


def test_page_carries_the_token_and_needs_it(live, monkeypatch, tmp_path):
    assert get(live, "/", token="")[0] == 401  # another account on this machine shares loopback
    assert get(live, f"/?token={live.token}", token="")[0] == 200
    status, body = get(live, "/")
    assert status == 200 and f'<meta name="anyshape-token" content="{live.token}">'.encode() in body
    assert body.count(b"anyshape-token") == 1
    from anyshape.app import daemon
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text('<!doctype html><head><meta name="anyshape-token" content=""></head>')
    (ui / "main.js").write_text("export {}")
    monkeypatch.setattr(daemon, "UI", ui)
    body = get(live, "/")[1]
    assert body.count(b"anyshape-token") == 1 and live.token.encode() in body
    status, js = raw(live.port, "/ui/main.js", f"127.0.0.1:{live.port}", "")
    assert status == 200 and js == b"export {}"
    s = socket.create_connection(("127.0.0.1", live.port))
    s.sendall(f"GET /?token={live.token} HTTP/1.0\r\nHost: 127.0.0.1:{live.port}\r\n\r\n".encode())
    head = s.recv(65536).split(b"\r\n\r\n")[0]
    s.close()
    assert b"X-Frame-Options: DENY" in head and b"frame-ancestors 'self'" in head  # no other site frames it
    assert raw(live.port, "/favicon.ico", f"127.0.0.1:{live.port}", "")[0] in (200, 204)  # no token, no 401
    assert raw(live.port, "/favicon.ico", "evil.example", "")[0] == 403
    assert get(live, "/ui/../daemon.py", token="")[0] == 404
    assert get(live, "/ui/%2e%2e/daemon.py", token="")[0] == 404


def test_cmd_runs_a_verb(live):
    status, body = app.http(live.port, "POST", "/api/cmd", live.token, {"argv": ["--version"]})
    r = json.loads(body)
    assert status == 200 and r["code"] == 0 and r["out"].startswith("anyshape version=")
    r = json.loads(app.http(live.port, "POST", "/api/cmd", live.token, {"argv": ["--json", "status"]})[1])
    rows = [json.loads(ln) for ln in r["out"].splitlines()]
    assert r["code"] == 0 and rows[0]["_"] == "project" and rows[1]["state"] == "on" and rows[1]["pid"] == os.getpid()
    assert len(rows) == 2  # nothing built yet, and status builds nothing
    assert rows[1]["commit"] == app.commit() and (app.commit() is None or len(app.commit()) == 7)
    get(live, "/api/scene")
    r = json.loads(app.http(live.port, "POST", "/api/cmd", live.token, {"argv": ["status"]})[1])
    assert "design rev=r" in r["out"] and "nodes=3 build_errors=0 build_warns=0" in r["out"]
    assert 'checks="not run on this revision"' in r["out"] and "check_warns" not in r["out"]
    c = json.loads(app.http(live.port, "POST", "/api/cmd", live.token, {"argv": ["--json", "check"]})[1])
    told = [json.loads(ln) for ln in c["out"].splitlines() if '"summary"' in ln][0]
    r = json.loads(app.http(live.port, "POST", "/api/cmd", live.token, {"argv": ["status"]})[1])
    assert f"check_errors={told['errors']} check_warns={told['warns']}" in r["out"] and "not run" not in r["out"]
    r = json.loads(app.http(live.port, "POST", "/api/cmd", live.token, {"argv": ["biuld"]})[1])
    assert r["code"] == 2 and "did you mean build" in r["err"]
    assert app.http(live.port, "POST", "/api/cmd", live.token, {"argv": []})[0] == 400
    assert app.http(live.port, "POST", "/api/cmd", live.token, None)[0] == 400


def test_stray_prints_and_crashes_are_captured(live, monkeypatch):
    mod = types.ModuleType("anyshape.commands.noisy")

    def _run(argv, ctx):
        print("stray out")
        print("stray err", file=sys.stderr)
        if argv:
            raise SystemExit(3)
        return 0
    mod.run = _run
    monkeypatch.setitem(sys.modules, "anyshape.commands.noisy", mod)
    monkeypatch.setitem(cli.VERBS, "noisy", "")
    r = live.command(["noisy"])
    assert r == {"code": 0, "out": "", "err": "stray out\nstray err\n"}  # stdout is for the command's rows
    assert live.command(["noisy", "x"])["code"] == 3
    assert get(live, "/api/ping")[0] == 200


def test_one_command_at_a_time(live, monkeypatch):
    spans = []
    mod = types.ModuleType("anyshape.commands.slow")

    def _run(argv, ctx):
        t0 = time.monotonic()
        time.sleep(0.15)
        spans.append((t0, time.monotonic()))
        return 0
    mod.run = _run
    monkeypatch.setitem(sys.modules, "anyshape.commands.slow", mod)
    monkeypatch.setitem(cli.VERBS, "slow", "")
    ts = [threading.Thread(target=app.http, args=(live.port, "POST", "/api/cmd", live.token, {"argv": ["slow"]}))
          for _ in range(4)]
    assert json.loads(get(live, "/api/ping")[1])["busy"] is False
    for t in ts:
        t.start()
    while not spans and not live.busy:
        time.sleep(0.005)
    status, body = get(live, "/api/ping")
    assert status == 200 and json.loads(body)["busy"] is True  # answers while commands queue, and says so
    for t in ts:
        t.join(10)
    spans.sort()
    assert len(spans) == 4 and all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))


def test_commands_run_on_the_serving_thread(live, monkeypatch):
    """In the daemon process that is the main thread, where VTK and AppKit must run."""
    seen = []
    mod = types.ModuleType("anyshape.commands.where")
    mod.run = lambda argv, ctx: seen.append(threading.current_thread()) or 0
    monkeypatch.setitem(sys.modules, "anyshape.commands.where", mod)
    monkeypatch.setitem(cli.VERBS, "where", "")
    app.http(live.port, "POST", "/api/cmd", live.token, {"argv": ["where"]})
    live.command(["where"])
    assert seen == [live._executor, live._executor]


def test_scene_is_cached_by_the_project_stamp(live):
    s1 = json.loads(get(live, "/api/scene")[1])
    assert s1["project"] == {"name": "proj", "dir": str(live.dir), "budget_usd": 100}
    assert [c["path"] for c in s1["root"]["children"]] == ["a", "b"] and s1["findings"][0]["code"] == "fake.build"
    assert json.loads(get(live, "/api/scene")[1])["rev"] == s1["rev"]
    p = Project.load(live.dir)
    p.data["budget_usd"] = 250
    p.save()
    s2 = json.loads(get(live, "/api/scene")[1])
    assert s2["rev"] != s1["rev"] and s2["project"]["budget_usd"] == 250


def test_an_infinite_number_never_blanks_the_window(live, monkeypatch):
    """R26: the scene is JSON a browser parses; an inf or nan is null and a finding says so."""
    design = live.host.design(Project.load(live.dir))
    design.root.children[0].props = {"com": [float("inf"), 0.5, float("nan")]}
    monkeypatch.setattr(live.host, "design", lambda p: design)
    raw = get(live, "/api/scene")[1].decode()
    assert "Infinity" not in raw and "NaN" not in raw
    s = json.loads(raw)
    assert s["root"]["children"][0]["props"]["com"] == [None, 0.5, None]
    assert s["findings"][-1]["code"] == "scene.nonfinite"


def test_meshes_come_from_the_provider_and_are_cached(live):
    status, body = app.http(live.port, "GET", "/api/mesh/k1", live.token)
    assert status == 200 and body.startswith(b"ASM1k1")
    assert app.http(live.port, "GET", "/api/mesh/nope", live.token)[0] == 404
    assert len(live.meshes) == 1
    s = socket.create_connection(("127.0.0.1", live.port))
    s.sendall(f"GET /api/mesh/k2?token={live.token} HTTP/1.0\r\nHost: 127.0.0.1:{live.port}\r\n\r\n".encode())
    head = s.recv(4096)
    s.close()
    assert b"immutable" in head and b"application/octet-stream" in head


def test_lru_is_bounded_by_bytes():
    c = Lru(10)
    for i in range(5):
        c.put(i, b"xxxx")
    assert c.size <= 10 and len(c) == 2 and c.get(4) and c.get(0) is None
    c.put("big", b"x" * 11)
    assert c.get("big") is None and c.size <= 10


def test_files_under_out_only(live, tmp_path):
    out = live.dir / "out"
    (out / "step").mkdir(parents=True)
    (out / "step" / "a.step").write_text("ISO-10303-21;")
    (out / "r.png").write_bytes(b"\x89PNG")
    secret = tmp_path / "secret.txt"
    secret.write_text("no")
    (out / "link.txt").symlink_to(secret)
    status, body = app.http(live.port, "GET", "/api/file/step/a.step", live.token)
    assert status == 200 and body == b"ISO-10303-21;"
    for bad in ("../anyshape.json", "%2e%2e/anyshape.json", "step/../../anyshape.json", "/etc/passwd",
                "link.txt", "", "step", "nope.txt", "a%00b"):
        assert app.http(live.port, "GET", f"/api/file/{bad}", live.token)[0] == 404, bad
    assert safe_join(out, "/etc/passwd") is None or safe_join(out, "/etc/passwd").is_relative_to(out.resolve())
    listing = json.loads(app.http(live.port, "GET", "/api/files", live.token)[1])
    assert {f["path"] for f in listing["files"]} == {"step/a.step", "r.png"} and listing["more"] == 0


def test_events_log_scene_and_keepalive_teardown(live):
    ev = Events(live.port, live.token)
    live.command(["--version"])
    log = ev.next("log")
    assert log["argv"] == ["--version"] and log["code"] == 0 and "ms" in log
    assert len(live.subscribers) == 1
    ev.close()
    live.broadcast("notes", {})  # the write to a closed socket ends the stream thread
    end = time.monotonic() + 5
    while live.subscribers and time.monotonic() < end:
        live.broadcast("notes", {})
        time.sleep(0.05)
    assert not live.subscribers


def test_rebuild_on_change_while_a_window_is_open(live):
    ev = Events(live.port, live.token)
    get(live, "/api/scene")
    time.sleep(1.2)  # let the watcher record the stamp
    p = Project.load(live.dir)
    p.data["budget_usd"] = 999
    p.save()
    scene = ev.next("scene", timeout=5)
    assert scene["rev"] == live.host.cached().rev
    ev.close()


def test_ask_and_reply(live):
    assert live.ask("selection", {}, 0.1) is None  # no window
    ev = Events(live.port, live.token)
    end = time.monotonic() + 5
    while not live.subscribers and time.monotonic() < end:
        time.sleep(0.01)
    got = {}
    t = threading.Thread(target=lambda: got.update(r=live.ask("selection", {}, 5.0)))
    t.start()
    ask = ev.next("ask")
    assert ask["what"] == "selection"
    assert app.http(live.port, "POST", "/api/ui/reply", live.token, {"id": "zzz", "data": {}})[0] == 404
    reply = {"paths": ["a"], "face": 3, "edge": None, "point": [1, 2, 3]}
    assert app.http(live.port, "POST", "/api/ui/reply", live.token, {"id": ask["id"], "data": reply})[0] == 200
    t.join(5)
    assert got["r"] == reply and not live.pending
    t0 = time.monotonic()
    assert live.ask("selection", {}, 0.2) is None and time.monotonic() - t0 < 1  # nobody answers
    ev.close()


def test_daemon_host_caches_by_stamp(tmp_path):
    p = Project.load(make_project(tmp_path))
    h = DaemonHost(build=fake_build)
    d1 = h.design(p)
    assert h.design(p) is d1
    time.sleep(0.01)
    (p.dir / "design.py").write_text("x = 1\n")
    assert h.design(p) is not d1


def test_a_save_by_another_writer_after_the_load_is_never_cached_as_current(tmp_path):
    """A person's editor or a --no-daemon agent saves after this command read the file: the design
    built from what it read must not stand for the file as it now is."""
    p = Project.load(make_project(tmp_path))
    other = Project.load(p.dir)
    other.data["budget_usd"] = 7
    time.sleep(0.01)
    other.save()
    h = DaemonHost(build=fake_build)
    assert h.design(p).project.budget_usd == 100  # what this command read
    assert h.design(Project.load(p.dir)).project.budget_usd == 7  # the next reader sees the save
    fresh = Project.load(p.dir)
    assert h.design(fresh) is h.design(Project.load(p.dir))  # nothing changed: one build


def _verb(monkeypatch, name, fn):
    mod = types.ModuleType(f"anyshape.commands.{name}")
    mod.run = fn
    monkeypatch.setitem(sys.modules, f"anyshape.commands.{name}", mod)
    monkeypatch.setitem(cli.VERBS, name, "")


def test_a_part_raising_keyboardinterrupt_or_exit_is_that_commands_error(live, monkeypatch):
    """R10: only a signal ends the process; what a verb or a part raises ends only its command."""
    def interrupt(argv, ctx):
        raise KeyboardInterrupt
    _verb(monkeypatch, "interrupt", interrupt)
    _verb(monkeypatch, "leave", lambda argv, ctx: (_ for _ in ()).throw(GeneratorExit()))
    for verb in ("interrupt", "leave"):
        r = live.command([verb])
        assert r["code"] == 1 and "code=crash" in r["err"], r
    assert get(live, "/api/ping")[0] == 200 and live.command(["status"])["code"] == 0
    assert not live.stopping.is_set()


def test_stray_prints_go_to_stderr_so_json_lines_stay_json(live, monkeypatch):
    """R11: print() in design code must not break `--json` output."""
    def chatty(argv, ctx):
        print("hello from a part")
        ctx.row("chatty", ok=True)
        return 0
    _verb(monkeypatch, "chatty", chatty)
    r = live.command(["--json", "chatty"])
    assert r["code"] == 0 and [json.loads(ln) for ln in r["out"].splitlines()] == [{"_": "chatty", "ok": True}]
    assert "hello from a part" in r["err"]


def test_sigterm_during_a_command_ends_the_process_cleanly(tmp_path, spawn):
    """A signal in the middle of a build still stops the process: nothing may swallow it."""
    proj = make_project(tmp_path)
    p = Project.load(proj)
    p.data["settings"] = {"test": {"build_s": 30}}
    p.save()
    info = spawn(proj)
    t = threading.Thread(target=app.http, args=(info["port"], "POST", "/api/cmd", info["token"], {"argv": ["tree"]}),
                         kwargs={"timeout": 60}, daemon=True)
    t.start()
    time.sleep(0.5)  # the build is sleeping inside the command now
    assert app.running(proj)["busy"] is True
    code, out, _ = _local(proj, "status")  # busy: answered here at once, not behind the build
    assert code == 0 and f"state=busy pid={info['pid']}" in out
    os.kill(info["pid"], signal.SIGTERM)
    assert _until(lambda: not alive(info["pid"]), timeout=5)
    assert not (proj / ".anyshape" / "daemon.json").exists()
    assert "exit reason=sigterm" in (proj / ".anyshape" / "daemon.log").read_text()


def test_a_process_stuck_in_a_build_is_said_hung_and_stop_ends_it(tmp_path, spawn, monkeypatch):
    """R9: no ping answers while a call holds the interpreter; status says hung, stop still stops it."""
    proj = make_project(tmp_path)
    p = Project.load(proj)
    p.data["settings"] = {"test": {"hold_s": 60}}
    p.save()
    info = spawn(proj)
    threading.Thread(target=app.http, args=(info["port"], "POST", "/api/cmd", info["token"], {"argv": ["tree"]}),
                     kwargs={"timeout": 90}, daemon=True).start()
    time.sleep(0.5)
    assert app.running(proj) is None and app.owner(proj)["pid"] == info["pid"]
    code, out, _ = _local(proj, "status")
    assert code == 0 and f"state=hung pid={info['pid']}" in out
    monkeypatch.chdir(proj)
    t0 = time.monotonic()
    assert app.call(["status"], str(proj), start=False) is None and time.monotonic() - t0 < 4  # answered here
    code, out, _ = _local(proj, "stop")
    assert code == 0 and f"stop pid={info['pid']} state=stopped" in out
    assert _until(lambda: not alive(info["pid"]), timeout=15)
    assert app.owner(proj) is None


def _local(proj, *argv):
    """A verb run here, as the command line runs status and stop when no process answers."""
    import contextlib
    import io
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(["-C", str(proj), "--no-daemon", *argv])
    return code, out.getvalue(), err.getvalue()


def test_connections_are_bounded_and_a_silent_one_ends(live, monkeypatch):
    """R14: sockets that never finish their headers hold no thread for long, and never more than the cap."""
    from anyshape.app import daemon as dm
    monkeypatch.setattr(dm.Handler, "timeout", 0.5)
    monkeypatch.setattr(dm.Server, "LIVE_MAX", 8)
    socks = []
    try:
        for _ in range(20):
            s = socket.create_connection(("127.0.0.1", live.port), timeout=5)
            s.sendall(b"GET /api/ping HTTP/1.0\r\n")  # the headers never end
            socks.append(s)
        time.sleep(0.2)
        assert live.server.live <= 8
        assert _until(lambda: live.server.live == 0, timeout=5)  # each silent one ended by the header timeout
        def closed(s):
            try:
                return s.recv(64) == b""
            except ConnectionResetError:  # refused at the cap with the request unread
                return True
        assert all(closed(s) for s in socks)  # refused or timed out; none answered
        assert get(live, "/api/ping")[0] == 200
    finally:
        for s in socks:
            s.close()


def test_body_limits(live):
    s = socket.create_connection(("127.0.0.1", live.port))
    s.sendall(f"POST /api/cmd HTTP/1.0\r\nHost: 127.0.0.1:{live.port}\r\nX-Anyshape-Token: {live.token}\r\n"
              f"Content-Length: {1 << 30}\r\n\r\n".encode())
    assert b" 413 " in s.recv(4096)
    s.close()
    assert app.http(live.port, "GET", "/api/nothing", live.token)[0] == 404


# -- real processes --------------------------------------------------------------------------
def test_start_ping_stop(tmp_path, spawn):
    proj = make_project(tmp_path)
    info = spawn(proj)
    state = json.loads((proj / ".anyshape" / "daemon.json").read_text())
    assert {"pid", "port", "token", "version"} <= set(state) and state["version"] == app.version()
    assert oct((proj / ".anyshape" / "daemon.json").stat().st_mode & 0o777) == "0o600"
    assert app.running(proj)["pid"] == info["pid"]
    assert app.stop(proj) == info["pid"]
    assert not alive(info["pid"]) and not (proj / ".anyshape" / "daemon.json").exists()
    assert app.running(proj) is None and app.stop(proj) is None


def test_a_second_daemon_for_the_same_project_steps_aside(tmp_path, spawn):
    proj = make_project(tmp_path)
    info = spawn(proj)
    import subprocess
    r = subprocess.run([sys.executable, "-m", "anyshape.app.daemon", "--project", str(proj), "--build", FAKE],
                       capture_output=True, text=True, timeout=30,
                       env={**os.environ, "PYTHONPATH": str(app.PKG.parent)})
    assert r.returncode == 0 and "another daemon" in r.stderr
    assert app.running(proj)["pid"] == info["pid"]


def test_idle_exit(tmp_path, spawn):
    proj = make_project(tmp_path, idle_minutes=0.02)
    info = spawn(proj)
    end = time.monotonic() + 15
    while alive(info["pid"]) and time.monotonic() < end:
        time.sleep(0.1)
    assert not alive(info["pid"])
    assert "reason=idle" in (proj / ".anyshape" / "daemon.log").read_text()


def test_exit_when_the_project_folder_goes(tmp_path, spawn):
    proj = make_project(tmp_path)
    info = spawn(proj)
    moved = tmp_path / "moved_away"
    proj.rename(moved)  # as when the folder goes to the trash
    end = time.monotonic() + 15
    while alive(info["pid"]) and time.monotonic() < end:
        time.sleep(0.1)
    assert not alive(info["pid"])


def test_stop_from_a_window(tmp_path, spawn):
    proj = make_project(tmp_path)
    info = spawn(proj)
    r = json.loads(app.http(info["port"], "POST", "/api/cmd", info["token"], {"argv": ["stop"]})[1])
    assert r["code"] == 0 and f"pid={info['pid']}" in r["out"]
    end = time.monotonic() + 10
    while alive(info["pid"]) and time.monotonic() < end:
        time.sleep(0.05)
    assert not alive(info["pid"])


def test_old_code_is_replaced(tmp_path, spawn, monkeypatch):
    proj = make_project(tmp_path)
    old = spawn(proj)
    monkeypatch.setattr(app, "version", lambda: "0.0.0+changed")
    monkeypatch.setattr(app, "start", lambda d, extra=None: None)  # observe the stop, start nothing
    assert app.ensure(proj) is None
    assert not alive(old["pid"])


def test_a_process_of_other_code_with_a_window_keeps_it_and_says_so(tmp_path, spawn, monkeypatch, capsys):
    """Lead 04:46, R25: after an update the window stays; status and view still reach its process,
    other verbs run here, and one warn row names both versions."""
    proj = make_project(tmp_path)
    info = spawn(proj)
    window = Events(info["port"], info["token"])
    try:
        monkeypatch.setattr(app, "version", lambda: "0.0.0+changed")
        monkeypatch.chdir(proj)
        r = app.call(["status"], str(proj), start=False)
        assert r["code"] == 0 and "windows=1" in r["out"] and f"pid={info['pid']}" in r["out"]
        assert "warn code=daemon.stale" in r["err"] and "here=0.0.0+changed" in r["err"]
        assert app.call(["tree"], str(proj)) is None  # run here, the window's process left alone
        assert "code=daemon.stale" in capsys.readouterr().err and alive(info["pid"])
    finally:
        window.close()


def test_200_requests_leave_threads_and_memory_flat(tmp_path, spawn):
    proj = make_project(tmp_path)
    info = spawn(proj)
    port, token = info["port"], info["token"]

    def burst(n):
        for i in range(n):
            if i % 4 == 0:
                app.http(port, "POST", "/api/cmd", token, {"argv": ["--json", "status"]})
            elif i % 4 == 1:
                app.http(port, "GET", "/api/scene", token)
            elif i % 4 == 2:
                app.http(port, "GET", "/api/mesh/k1", token)
            else:
                app.http(port, "GET", "/api/ping", token)
        ev = Events(port, token)  # a window that comes and goes
        ev.next("log", timeout=0.01) if False else None
        ev.close()

    burst(60)
    time.sleep(0.3)
    before = app.resources(info["pid"])
    burst(200)
    time.sleep(0.5)
    after = app.resources(info["pid"])
    assert after["os_threads"] <= before["os_threads"], (before, after)
    assert after["rss_mb"] - before["rss_mb"] < 3.0, (before, after)


def test_warm_round_trip_under_50_ms(tmp_path, spawn, monkeypatch):
    proj = make_project(tmp_path)
    spawn(proj)
    monkeypatch.chdir(proj)
    for _ in range(3):
        assert app.call(["status"], str(proj))["code"] == 0
    times = []
    for _ in range(20):
        t0 = time.perf_counter()
        r = app.call(["status"], str(proj))
        times.append((time.perf_counter() - t0) * 1000)
        assert r["code"] == 0 and "state=on" in r["out"]
    print(f"warm round trip ms: median={statistics.median(times):.1f} max={max(times):.1f}")
    assert statistics.median(times) < 50


def test_a_warm_command_is_one_round_trip(tmp_path, spawn, monkeypatch):
    proj = make_project(tmp_path)
    info = spawn(proj)
    monkeypatch.chdir(proj)
    sent = []
    real = app.http
    monkeypatch.setattr(app, "http", lambda port, method, path, *a, **k: sent.append(path) or real(port, method, path, *a, **k))
    r = app.call(["status"], str(proj))
    assert r["code"] == 0 and "state=on" in r["out"] and sent == ["/api/run"]
    body = {"argv": ["status"], "version": app.version()}
    assert app._post(info, "/api/nothing", body) is None  # an older process without /api/run: nothing ran
    assert app._post({**info, "token": "not-it"}, "/api/run", body) is None  # another process on that port
    assert app._post({"port": 9, "token": "x"}, "/api/run", body) is None  # nobody listens


def _trips(monkeypatch):
    sent = []
    real = app.http
    monkeypatch.setattr(app, "http", lambda port, method, path, *a, **k: sent.append(path) or real(port, method, path, *a, **k))
    return sent


def test_status_view_and_a_stale_process_are_one_round_trip_too(tmp_path, spawn, monkeypatch, capsys):
    """p_roundtrip: attach verbs post at once, and a refusal carries the ping, so nothing asks twice."""
    proj = make_project(tmp_path)
    info = spawn(proj)
    monkeypatch.chdir(proj)
    sent = _trips(monkeypatch)
    r = app.call(["status"], str(proj), start=False)
    assert r["code"] == 0 and "state=on" in r["out"] and sent == ["/api/run"]
    window = Events(info["port"], info["token"])
    try:
        monkeypatch.setattr(app, "version", lambda: "0.0.0+changed")
        sent.clear()
        r = app.call(["--json", "status"], str(proj), start=False)  # its process answers by its code, says so
        assert r["code"] == 0 and sent == ["/api/run"] and json.loads(r["err"].splitlines()[0])["code"] == "daemon.stale"
        assert "version" not in r and any(json.loads(ln).get("windows") == 1 for ln in r["out"].splitlines())
        sent.clear()
        assert app.call(["tree"], str(proj)) is None and sent == ["/api/run"]  # refused; the window's process stays
        assert "code=daemon.stale" in capsys.readouterr().err and alive(info["pid"])
    finally:
        window.close()


def test_the_version_rides_in_a_header_and_a_refusal_is_the_ping(tmp_path, spawn):
    proj = make_project(tmp_path)
    info = spawn(proj)
    body = {"argv": ["note", "add", "x"], "project": str(proj.resolve()), "version": app.version()}
    status, payload = app.http(info["port"], "POST", "/api/run", info["token"], body,
                               headers={"X-Anyshape-Version": "0.0.0+other"})
    state = json.loads(payload)
    assert status == 409 and not (proj / "notes.jsonl").exists()  # the header outranks the body
    assert state["pid"] == info["pid"] and state["version"] == app.version() and state["windows"] == 0
    assert state["busy"] is False and state["project"] == str(proj.resolve())
    status, payload = app.http(info["port"], "POST", "/api/run", info["token"], {**body, "argv": ["--version"]},
                               headers={"X-Anyshape-Version": app.version(), "X-Anyshape-Attach": "1"})
    assert status == 200 and json.loads(payload)["code"] == 0  # the interim 102 is read past


def test_status_behind_a_running_command_is_refused_at_once(tmp_path, spawn, monkeypatch):
    proj = make_project(tmp_path)
    p = Project.load(proj)
    p.data["settings"] = {"test": {"build_s": 30}}
    p.save()
    info = spawn(proj)
    threading.Thread(target=app.http, args=(info["port"], "POST", "/api/cmd", info["token"], {"argv": ["tree"]}),
                     kwargs={"timeout": 60}, daemon=True).start()
    assert _until(lambda: (app.running(proj) or {}).get("busy"), timeout=5)
    monkeypatch.chdir(proj)
    sent = _trips(monkeypatch)
    t0 = time.monotonic()
    assert app.call(["status"], str(proj), start=False) is None and sent == ["/api/run"]  # answered here
    assert time.monotonic() - t0 < 1.0


def test_open_sees_a_window_register_through_the_ping(tmp_path, spawn):
    """How `open` knows the native app showed its window: an event stream opens on the process."""
    from anyshape.commands import open as open_cmd
    from anyshape.context import Ctx
    proj = make_project(tmp_path)
    info = spawn(proj)
    ctx = Ctx(project_dir=str(proj))  # the command line's host: it counts windows through the ping
    assert open_cmd.windows(ctx, info) == 0
    t0 = time.monotonic()
    assert open_cmd.wait_window(ctx, info, 0, timeout=0.5) is False and time.monotonic() - t0 < 3
    late = threading.Timer(0.3, lambda: got.append(Events(info["port"], info["token"])))
    got: list = []
    late.start()
    assert open_cmd.wait_window(ctx, info, 0, timeout=10) is True
    late.join()
    assert open_cmd.windows(ctx, info) == 1
    got[0].close()
    assert open_cmd.windows(ctx, {"port": 9, "token": "x"}) == 0  # nobody there


def _until(fn, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    return fn()


def test_daemon_json_edited_to_name_another_process_is_set_right(tmp_path, spawn, monkeypatch):
    """R6: the owner rewrites its daemon.json, and the client never waits 30 s on a busy start."""
    a = make_project(tmp_path)
    other = tmp_path / "other"
    Project(other, {"name": "other"}).save()
    info, elsewhere = spawn(a), spawn(other)
    f = a / ".anyshape" / "daemon.json"
    f.write_text(json.dumps({**json.loads(f.read_text()), "port": elsewhere["port"]}))
    monkeypatch.chdir(a)
    t0 = time.monotonic()
    r = app.call(["status"], str(a))
    assert r["code"] == 0 and f"pid={info['pid']}" in r["out"] and time.monotonic() - t0 < 8
    assert _until(lambda: json.loads(f.read_text())["port"] == info["port"])


def test_a_cleared_state_folder_never_leaves_two_processes(tmp_path, spawn, monkeypatch):
    """R7: .anyshape moved away (a cache cleared) while the process runs: it takes the project's lock
    and daemon.json back, or steps aside for a process that took them first. One serves, never two."""
    proj = make_project(tmp_path)
    first = spawn(proj)
    (proj / ".anyshape").rename(tmp_path / "state_gone")
    assert _until(lambda: (proj / ".anyshape" / "daemon.json").is_file())  # it said where it is again
    assert app.running(proj)["pid"] == first["pid"]
    (proj / ".anyshape").rename(tmp_path / "state_gone_again")
    second = spawn(proj)  # a command arrives first this time: whoever takes the lock serves
    alive_now = _until(lambda: [p for p in {first["pid"], second["pid"]} if alive(p)] if
                       sum(alive(p) for p in {first["pid"], second["pid"]}) == 1 else None)
    assert alive_now and len(alive_now) == 1
    assert app.running(proj)["pid"] == alive_now[0]


def test_a_copied_project_never_drives_the_original(tmp_path, spawn, monkeypatch):
    """cp -R of a project while its process runs copies daemon.json too; the copy must get its own."""
    import shutil
    proj = make_project(tmp_path)
    info = spawn(proj)
    copy = tmp_path / "proj copy"
    shutil.copytree(proj, copy)
    monkeypatch.chdir(copy)
    assert (copy / ".anyshape" / "daemon.json").is_file()
    assert app.call(["project", "budget=77"], str(copy), start=False) is None  # refused there; runs here
    assert Project.load(proj).budget_usd == 100  # the original is untouched
    body = {"argv": ["status"], "version": app.version(), "project": str(copy.resolve())}
    status, _ = app.http(info["port"], "POST", "/api/run", info["token"], body)
    assert status == 409
    assert app.call(["status"], str(proj), start=False)["code"] == 0  # the original still answers its own


def test_a_process_running_other_code_refuses_the_command_and_is_replaced(tmp_path, spawn, monkeypatch):
    proj = make_project(tmp_path)
    info = spawn(proj)
    monkeypatch.chdir(proj)
    status, payload = app.http(info["port"], "POST", "/api/run", info["token"], {"argv": ["note", "add", "x"],
                                                                                 "version": "0.0.0+other"})
    assert status == 409 and not (proj / "notes.jsonl").exists()  # refused before running
    assert app.call(["status"], str(proj), start=False)["code"] == 0
    monkeypatch.setattr(app, "version", lambda: "0.0.0+other")
    r = app.call(["status"], str(proj), start=False)  # attach-only: its process answers, and says it is stale
    assert r["code"] == 0 and "code=daemon.stale" in r["err"] and alive(info["pid"])
    started = []
    monkeypatch.setattr(app, "start", lambda d, extra=None: started.append(d))
    sent = _trips(monkeypatch)
    assert app.call(["status"], str(proj)) is None and started  # replaced: stopped, then a start was asked
    assert sent == ["/api/run"]  # the refusal said who it is: no ping before the stop
    assert not alive(info["pid"])


def test_client_falls_back_to_this_process(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ANYSHAPE_NO_DAEMON", raising=False)
    proj = make_project(tmp_path)
    assert app.call(["status"], str(proj), start=False) is None  # nothing running, not allowed to start
    assert app.call(["status"], str(tmp_path / "nowhere")) is None  # no project
    monkeypatch.setattr(app, "start", lambda d, extra=None: None)  # the daemon cannot start
    capsys.readouterr()
    assert app.call(["undo"], str(proj)) is None
    assert "code=app.start" in capsys.readouterr().err
    assert cli.main(["-C", str(proj), "status"]) == 0
    assert "state=off" in capsys.readouterr().out


def test_a_batch_is_one_request_in_the_daemon(live):
    ev = Events(live.port, live.token)
    r = json.loads(app.http(live.port, "POST", "/api/cmd", live.token,
                            {"argv": ["batch", "--", "status", "project budget=9"]})[1])
    assert r["code"] == 0 and r["out"].count("batch line=") == 2 and "state=on" in r["out"]
    assert ev.next("log")["argv"][0] == "batch"
    assert Project.load(live.dir).budget_usd == 9
    ev.close()


def test_a_daemon_that_cannot_start_is_known_at_once(tmp_path, monkeypatch):
    monkeypatch.delenv("ANYSHAPE_NO_DAEMON", raising=False)
    proj = make_project(tmp_path)
    t0 = time.monotonic()
    assert app.start(proj, extra=["--build", "no_such_module:build"]) is None
    assert time.monotonic() - t0 < 10  # not the 30 s a silent wait would take
    assert "no_such_module" in (proj / ".anyshape" / "daemon.log").read_text()


def test_two_clients_starting_at_once_share_one_daemon(tmp_path, monkeypatch):
    monkeypatch.delenv("ANYSHAPE_NO_DAEMON", raising=False)
    proj = make_project(tmp_path)
    got = []
    ts = [threading.Thread(target=lambda: got.append(app.start(proj, extra=["--build", FAKE]))) for _ in range(3)]
    try:
        for t in ts:
            t.start()
        for t in ts:
            t.join(60)
        pids = {g["pid"] for g in got if g}
        assert len(got) == 3 and len(pids) == 1
    finally:
        stopped = app.stop(proj)
    assert stopped in pids and not alive(stopped)


def test_a_window_answers_selection_and_shot_through_the_real_process(tmp_path, spawn, monkeypatch):
    """The command line asks, the daemon's main thread waits, a window replies on another thread."""
    import base64
    proj = make_project(tmp_path)
    info = spawn(proj)
    port, token = info["port"], info["token"]
    ev = Events(port, token)
    png = b"\x89PNG\r\n\x1a\n" + b"1" * 64
    answers = {"selection": {"paths": ["a", "b"], "face": 2, "edge": None, "point": [0, 1, 2]},  # two: no measure
               "shot": {"png": base64.b64encode(png).decode()}}
    seen = []

    def window():
        for _ in range(2):
            ask = ev.next("ask", timeout=20)
            seen.append(ask["what"])
            app.http(port, "POST", "/api/ui/reply", token, {"id": ask["id"], "data": answers[ask["what"]]})

    t = threading.Thread(target=window, daemon=True)
    t.start()
    monkeypatch.delenv("ANYSHAPE_NO_DAEMON", raising=False)
    r = app.call(["selection"], str(proj), start=False)
    assert r["code"] == 0 and r["out"] == "selection paths=a,b face=2 point=0,1,2\n", r
    r = app.call(["view", "shot"], str(proj), start=False)
    assert r["code"] == 0 and "file=out/renders/proj-window.png" in r["out"], r
    t.join(10)
    assert seen == ["selection", "shot"] and (proj / "out" / "renders" / "proj-window.png").read_bytes() == png
    r = app.call(["view", "camera", "top"], str(proj), start=False)
    assert r["code"] == 0 and ev.next("view") == {"op": "camera", "view": "top"}
    ev.close()


def test_scene_cache_follows_the_design_object_and_project_fields(tmp_path):
    d = Daemon(make_project(tmp_path), build=fake_build)
    try:
        same = fake_build(Project.load(d.dir))
        d.host.design = lambda project: same  # a build that returns one object whatever changes
        a = json.loads(d.scene_bytes())
        p = Project.load(d.dir)
        p.data["budget_usd"] = 321
        p.save()
        b = json.loads(d.scene_bytes())
        assert (a["project"]["budget_usd"], b["project"]["budget_usd"]) == (100, 321)
        other = fake_build(Project.load(d.dir))
        d.host.design = lambda project: other
        assert json.loads(d.scene_bytes())["rev"] == other.rev
    finally:
        d.server.server_close()


def test_a_save_between_load_and_build_never_pins_a_stale_design(live, monkeypatch):
    """The window asks for the scene while a command saves: the next scene must show the save."""
    import types as _t
    mod = _t.ModuleType("anyshape.commands.bump")

    def _run(argv, ctx):
        p = ctx.project
        p.data["budget_usd"] = float(argv[0])
        p.save()
        ctx.emit("scene", {})
        return 0
    mod.run = _run
    monkeypatch.setitem(sys.modules, "anyshape.commands.bump", mod)
    monkeypatch.setitem(cli.VERBS, "bump", "")
    for i in range(20):
        t = threading.Thread(target=live.command, args=(["bump", str(200 + i)],))
        t.start()
        get(live, "/api/scene")
        t.join(10)
        scene = json.loads(get(live, "/api/scene")[1])
        assert scene["project"]["budget_usd"] == 200 + i
        built = live.host.cached()
        assert built.project.budget_usd == 200 + i  # the cached design was built from the saved data


def test_commit_is_read_from_the_checkout_without_git(tmp_path):
    assert app.commit(tmp_path) is None  # not a checkout
    git = tmp_path / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "refs" / "heads" / "main").write_text("0123456789abcdef0123456789abcdef01234567\n")
    assert app.commit(tmp_path) == "0123456"
    (git / "refs" / "heads" / "main").unlink()  # the branch only in packed-refs
    (git / "packed-refs").write_text("# pack-refs\nfedcba9876543210fedcba9876543210fedcba98 refs/heads/main\n")
    assert app.commit(tmp_path) == "fedcba9"
    (git / "HEAD").write_text("89abcdef0123456789abcdef0123456789abcdef\n")  # detached
    assert app.commit(tmp_path) == "89abcde"
    tree = tmp_path / "wt"  # a worktree: .git is a file, its HEAD is its own, its branch is shared
    (git / "worktrees" / "wt").mkdir(parents=True)
    tree.mkdir()
    (tree / ".git").write_text(f"gitdir: {git / 'worktrees' / 'wt'}\n")
    (git / "worktrees" / "wt" / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "worktrees" / "wt" / "commondir").write_text("../..\n")
    assert app.commit(tree) == "fedcba9"


def test_a_model_file_given_to_the_window_waits_for_the_import_verb(live):
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", live.port, timeout=5)
    for name, code in (("..%2F..%2FMy%20part.STEP", 200), ("run.sh", 400)):
        c.request("POST", f"/api/import/{name}", b"ISO-10303-21;", {"X-Anyshape-Token": live.token})
        r = c.getresponse()
        got = json.loads(r.read())
        assert r.status == code, got
        if code == 200:
            assert Path(got["path"]) == live.dir / ".anyshape/incoming/My_part.step" and Path(got["path"]).read_bytes() == b"ISO-10303-21;"
