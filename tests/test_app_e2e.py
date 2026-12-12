"""End to end with the real kernel: the command starts the project's process, builds, answers
warm, serves the scene and real meshes, undoes, and stops. Run through tools/slot."""
import json
import os
import signal
import statistics
import subprocess
import sys
import time

import pytest

from anyshape import app, cli


def anyshape(*argv, cwd=None, env=None):
    t0 = time.perf_counter()
    r = subprocess.run([sys.executable, "-m", "anyshape", *argv], capture_output=True, text=True, timeout=300,
                       cwd=cwd, env=env)
    return r, (time.perf_counter() - t0) * 1000


@pytest.fixture
def live_env(monkeypatch):
    env = {k: v for k, v in os.environ.items() if k != "ANYSHAPE_NO_DAEMON"}
    env["PYTHONPATH"] = str(app.PKG.parent)
    monkeypatch.delenv("ANYSHAPE_NO_DAEMON", raising=False)
    return env


def test_drive_a_part_through_the_daemon(tmp_path, live_env):
    pytest.importorskip("anyshape.core")
    assert cli.main(["--no-daemon", "-C", str(tmp_path), "new", "demo", "--from", "assembly", "--budget", "50"]) == 0
    d = tmp_path / "demo"
    pid = None
    try:
        r, cold = anyshape("-C", str(d), "build", env=live_env)
        assert r.returncode == 0, r.stderr
        info = app.running(d)
        assert info, "the first command left no running process"
        pid = info["pid"]
        r, _ = anyshape("-C", str(d), "tree", env=live_env)
        assert r.returncode == 0 and "arm" in r.stdout and "base" in r.stdout, r.stdout + r.stderr
        walls = [anyshape("-C", str(d), "tree", env=live_env)[1] for _ in range(3)]
        rts = []
        for _ in range(10):
            t0 = time.perf_counter()
            rr = app.call(["tree"], str(d))
            rts.append((time.perf_counter() - t0) * 1000)
            assert rr["code"] == 0
        print(f"\ncold build {cold:.0f} ms; warm tree: command {min(walls):.0f} ms, round trip "
              f"median {statistics.median(rts):.1f} ms")
        assert statistics.median(rts) < 50
        assert app.running(d)["pid"] == pid  # every command went to the same process

        if cli.doc("set")[0]:
            r, _ = anyshape("-C", str(d), "set", "arm.length=200", env=live_env)
            assert r.returncode == 0, r.stderr
        else:  # until the set verb lands, the same opinion written as a hand edit would be
            from anyshape.project import Project
            p = Project.load(d)
            p.data["set"]["arm.length"] = 200
            p.save()
        scene = json.loads(app.http(info["port"], "GET", "/api/scene", info["token"])[1])
        arm = next(c for c in scene["root"]["children"] if c["name"] == "arm")
        assert arm["params"]["length"] == 200
        status, mesh = app.http(info["port"], "GET", f"/api/mesh/{arm['shape_key']}", info["token"])
        assert status == 200 and mesh[:4] == b"ASM1"
        r, _ = anyshape("-C", str(d), "undo", env=live_env)
        assert r.returncode == 0 and "changed=set" in r.stdout, r.stdout + r.stderr
        scene = json.loads(app.http(info["port"], "GET", "/api/scene", info["token"])[1])
        assert next(c for c in scene["root"]["children"] if c["name"] == "arm")["params"]["length"] == 150
        r, _ = anyshape("--no-daemon", "build", cwd=str(d), env=live_env)  # in the folder: design.py not shadowed
        assert r.returncode == 0, r.stdout + r.stderr
        r, _ = anyshape("-C", str(d), "stop", env=live_env)
        assert r.returncode == 0 and f"pid={pid}" in r.stdout
        assert app.running(d) is None
    finally:
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
