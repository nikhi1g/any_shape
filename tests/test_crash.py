"""Kill only disposable writers and foreground daemons on temporary projects."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from contextlib import contextmanager

import pytest

from anyshape import app
from anyshape.project import Project


def test_failed_flush_preserves_file_and_history(make_project, monkeypatch):
    p = make_project()
    before = p.file.read_bytes()
    p.data["gap"] = "not on disk"

    def fail(fd):
        raise OSError("flush failed")

    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(OSError, match="flush failed"):
        p.save()
    assert p.file.read_bytes() == before and not p.history()
    assert not list(p.dir.glob(".anyshape.*.tmp"))


# Kill the process immediately before or after the single atomic publication point.
KILL = """
import os, signal, sys
from pathlib import Path
when = sys.argv.pop(1)
replace = os.replace

def publish(src, dst):
    if Path(dst).name == "anyshape.json":
        assert Path(src).parent == Path(dst).parent
        if when == "before":
            os.kill(os.getpid(), signal.SIGKILL)
        replace(src, dst)
        if when == "after":
            os.kill(os.getpid(), signal.SIGKILL)
    else:
        replace(src, dst)

os.replace = publish
"""


@pytest.mark.parametrize("when", ["before", "after"])
def test_killed_writer_leaves_one_complete_revision(make_project, when):
    p = make_project(gap="old")
    command = KILL + """
from anyshape.project import Project
p = Project.load(sys.argv[1])
p.data.update(gap="new", name="changed", payload="x" * 1000000)
p.save()
"""
    result = subprocess.run([sys.executable, "-c", command, when, str(p.dir)], timeout=15)
    assert result.returncode == -signal.SIGKILL
    expected = dict(p.data)
    if when == "after":
        expected.update(gap="new", name="changed", payload="x" * 1000000)
    assert json.loads(p.file.read_bytes()) == expected


@contextmanager
def daemon(project, when="never"):
    read, write = os.pipe()
    source = KILL + "\nfrom anyshape.app.daemon import main\nsys.exit(main())"
    cmd = [sys.executable, "-c", source, when, "--no-warm", "--project", str(project.dir), "--ready-fd", str(write)]
    with subprocess.Popen(cmd, pass_fds=(write,), cwd=project.dir) as proc:
        os.close(write)
        try:
            with os.fdopen(read, "rb") as ready:
                state = app._ready(ready.fileno(), 15)
            assert state in (b"ok", b"busy")
            yield proc, state
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()


def post(project, argv):
    info = app.running(project.dir)
    status, data = app.http(info["port"], "POST", "/api/cmd", info["token"], {"argv": argv}, timeout=15)
    assert status == 200
    return json.loads(data)


@pytest.mark.parametrize("when", ["before", "after"])
def test_command_after_daemon_kill_preserves_earlier_saves(make_project, when):
    p = make_project()
    p.data["budget_usd"] = 120
    p.save()
    with daemon(p, when) as (proc, state):
        assert state == b"ok"
        with pytest.raises(app.DaemonLost):
            post(p, ["project", "gap=interrupted"])
        assert proc.wait(timeout=10) == -signal.SIGKILL
    with daemon(p) as (_, state):
        assert state == b"ok"
        assert post(p, ["project", "name=reopened"])["code"] == 0
    saved = Project.load(p.dir)
    assert saved.data["gap"] == ("interrupted" if when == "after" else "")
    assert saved.data["name"] == "reopened" and saved.budget_usd == 120


@pytest.mark.parametrize("limited", [False, True])
def test_killed_part_preserves_project(make_project, limited):
    p = make_project({"design.py": """
        import os
        import signal
        from anyshape import part

        @part
        def main():
            os.kill(os.getpid(), signal.SIGKILL)
    """}, root="design:main", settings={"build": {"limit_s": 20}} if limited else {})
    before = p.file.read_bytes()
    child = subprocess.run([sys.executable, "-m", "anyshape", "--no-daemon", "-C", str(p.dir), "build"],
                           text=True, capture_output=True, timeout=90)
    if limited:
        assert child.returncode == 1 and "build.crashed" in child.stdout + child.stderr
    else:
        assert child.returncode == -signal.SIGKILL
    assert p.file.read_bytes() == before
    reopened = Project.load(p.dir)
    reopened.data["gap"] = "recovered"
    reopened.save()
    assert Project.load(p.dir).data["gap"] == "recovered"


def test_second_daemon_refuses_the_same_project(make_project):
    p = make_project()
    with daemon(p) as (first, state):
        assert state == b"ok"
        with daemon(p) as (other, reply):
            assert reply == b"busy" and other.wait(timeout=5) == 0
        assert app.running(p.dir)["pid"] == first.pid
        assert post(p, ["project", "gap=still-owned"])["code"] == 0
    assert Project.load(p.dir).data["gap"] == "still-owned"


def test_failed_undo_write_keeps_the_restore_point(make_project, monkeypatch):
    p = make_project(gap="before")
    p.data["gap"] = "after"
    p.save()

    def fail(text):
        raise OSError("interrupted replacement")

    with monkeypatch.context() as patch:
        patch.setattr(p, "_write", fail)
        with pytest.raises(OSError, match="interrupted replacement"):
            p.undo()
    assert Project.load(p.dir).data["gap"] == "after"
    assert p.undo() and p.data["gap"] == "before"
    assert p.redo() and p.data["gap"] == "after" and not p.redo()
