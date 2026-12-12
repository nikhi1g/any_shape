"""A fault in the graphics library costs one helper process, never the command, and is never a pass."""
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

bd = pytest.importorskip("build123d")
pytest.importorskip("vtkmodules")

from anyshape import render as R  # noqa: E402
from anyshape.model import Design  # noqa: E402
from anyshape.render import worker  # noqa: E402

REPORTS = Path.home() / "Library/Logs/DiagnosticReports"
mac = pytest.mark.skipif(sys.platform != "darwin", reason="the desktop session and the Dock are macOS's")


@pytest.fixture(scope="module")
def block():
    return Design.of({"block": bd.Box(20, 20, 10)}, name="block")


@pytest.fixture
def dies(tmp_path, monkeypatch):
    """Make the first `n` helpers die by a signal that leaves no crash report; returns a run counter."""
    def arm(n):
        log = tmp_path / "runs"
        log.write_text("")
        code = (f"import os, runpy, sys\nopen({str(log)!r}, 'a').write('x')\n"
                f"if os.path.getsize({str(log)!r}) <= {n}: os.kill(os.getpid(), {int(signal.SIGKILL)})\n"
                "sys.argv = ['worker']\nrunpy.run_module('anyshape.render.worker', run_name='__main__')\n")
        monkeypatch.setattr(worker, "COMMAND", [sys.executable, "-c", code])
        return lambda: log.stat().st_size
    return arm


def test_a_dead_renderer_is_replaced_once(block, dies, tmp_path, capfd):
    runs = dies(1)
    files = R.render(block, views=("iso",), size=(200, 150), out=tmp_path)
    assert files[0].stat().st_size > 500 and runs() == 2
    assert "died (exit -9); drawing again" in capfd.readouterr().err


def test_a_renderer_that_dies_twice_is_an_error(block, dies, tmp_path):
    runs = dies(99)
    with pytest.raises(R.RenderCrash, match="exit -9.*twice") as e:
        R.render(block, views=("iso",), out=tmp_path)
    assert runs() == 2
    assert (e.value.finding.severity, e.value.finding.code) == ("error", "render.crashed")


@pytest.mark.parametrize("verb", [["render", "--view", "iso"], ["report", "--no-pdf"], ["assemble"],
                                  ["spec", "--no-pdf", "--no-checks"]])
def test_every_command_that_draws_fails_when_the_renderer_dies(verb, dies, tmp_path, monkeypatch, capsys):
    from anyshape.cli import main
    monkeypatch.chdir(tmp_path)
    assert main(["new", "p", "--from", "assembly"]) == 0
    monkeypatch.chdir(tmp_path / "p")
    dies(99)
    code = main(verb)
    out = capsys.readouterr()
    assert "code=render.crashed" in out.out + out.err, out
    assert code == 1


def test_one_picture_is_drawn_at_a_time_across_processes(tmp_path):
    """Three processes draw at once; each helper notes when it starts and ends."""
    log = tmp_path / "log"
    helper = (f"import sys, time, pickle\nsys.stdin.buffer.read()\nf = open({str(log)!r}, 'a', buffering=1)\n"
              "f.write('start\\n'); time.sleep(0.3); f.write('end\\n')\n"
              f"sys.stdout.buffer.write({worker.MARK!r} + pickle.dumps(('', [])))\n")
    caller = ("import sys\nfrom anyshape.model import Design, Node\nfrom anyshape.render import worker\n"
              f"worker.COMMAND = [sys.executable, '-c', {helper!r}]\n"
              "worker.call('render', Design(None, Node('', 'd', 'assembly'), None), '', {})\n")
    ps = [subprocess.Popen([sys.executable, "-c", caller]) for _ in range(3)]
    assert [p.wait(60) for p in ps] == [0, 0, 0]
    assert log.read_text().split() == ["start", "end"] * 3


def test_the_slot_outlives_a_killed_caller(tmp_path):
    """The helper, not its dead parent, decides when the next picture may start."""
    caller = ("import subprocess, sys\nfrom anyshape.render import worker\n"
              "with worker.turn() as slot:\n"
              "    subprocess.run([sys.executable, '-c', 'import time; print(1, flush=True); time.sleep(1.5)'], pass_fds=(slot,))\n")
    p = subprocess.Popen([sys.executable, "-c", caller], stdout=subprocess.PIPE)
    p.stdout.readline()
    p.kill()
    p.wait()
    t = time.monotonic()
    with worker.turn():
        assert time.monotonic() - t > 0.5


@mac
def test_no_desktop_session_is_an_error_not_a_crash(block, tmp_path, monkeypatch):
    """The fault of 2026-12-12: without the window server the first drawing call went to address 0."""
    rule = ('(version 1)(allow default)(deny mach-lookup (global-name "com.apple.windowserver.active") '
            '(global-name "com.apple.windowserver"))')
    sandbox = ["/usr/bin/sandbox-exec", "-p", rule]
    if subprocess.run([*sandbox, "/usr/bin/true"], capture_output=True).returncode:
        pytest.skip("this process is itself in a sandbox")
    monkeypatch.setattr(worker, "COMMAND", [*sandbox, *worker.COMMAND])
    with pytest.raises(R.RenderCrash, match="no graphics context"):
        R.render(block, views=("iso",), size=(200, 150), out=tmp_path)


def test_commands_never_open_a_render_window_themselves():
    """Only the helper may: a second caller of `window` would put the fault back into a command."""
    root = Path(worker.__file__).resolve().parents[1]
    callers = {f.relative_to(root).as_posix() for f in root.rglob("*.py")
               if re.search(r"vtkRenderWindow\(|\bE\.window\(|engine\.window\(", f.read_text())}
    assert callers == {"render/engine.py", "render/__init__.py"}
