"""The examples through the application process: the same answers as in process, and the app's
own verbs on real designs. Heavy (the kernel): run through tools/slot. Every process a test starts
is stopped, and checked gone."""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from anyshape import app, cli
from anyshape.context import Ctx

pytest.importorskip("anyshape.core")

ROOT = Path(__file__).resolve().parents[1]
TIMING = re.compile(r" (ms|slowest)=\S+")  # how long a check took differs run to run; nothing else may


def headless(d: Path, *argv) -> tuple[int, str]:
    out: list = []
    code = cli.dispatch(list(argv), Ctx(project_dir=str(d), out=out.append, err=out.append))
    return code, TIMING.sub("", "\n".join(out))


def through_app(d: Path, *argv) -> tuple[int, str]:
    r = app.call(list(argv), str(d))
    assert r is not None, "the application process did not start"
    return r["code"], TIMING.sub("", (r["out"] + r["err"]).rstrip("\n"))


@pytest.fixture
def example(tmp_path, monkeypatch):
    """A copy of an example (the commands write notes, history and out/ into it)."""
    monkeypatch.delenv("ANYSHAPE_NO_DAEMON", raising=False)
    made = []

    def copy(name: str) -> Path:
        d = tmp_path / name
        shutil.copytree(ROOT / "examples" / name, d, ignore=shutil.ignore_patterns("out", ".anyshape", "__pycache__"))
        made.append(d)
        monkeypatch.chdir(d)
        return d

    yield copy
    for d in made:
        pid = app.stop(d)
        if pid:
            end = time.monotonic() + 10
            while time.monotonic() < end:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.05)
            else:
                pytest.fail(f"the application process {pid} of {d.name} is still running")


@pytest.mark.parametrize("name", ["paper_towel_holder", "parking_drone", "cart_tug"])
def test_the_application_answers_as_the_command_line_does(example, name):
    """One application, two drivers: what an agent reads must not depend on where the verb ran."""
    d = example(name)
    for argv in (["tree"], ["check"], ["bom"], ["sim", "list"], ["pose"], ["project"]):
        assert through_app(d, *argv) == headless(d, *argv), argv
    info = app.running(d)
    assert info and app.call(["status"], str(d))["out"].count(f"pid={info['pid']}") == 1


def test_a_morph_and_its_undo_reach_the_window(example):
    """config load swaps the post for a tapered assembly: the window is told, the scene shows it,
    undo takes it back, and every answer came from the one warm process."""
    d = example("paper_towel_holder")
    assert through_app(d, "build")[0] == 0
    info = app.running(d)
    from test_app_daemon import Events
    ev = Events(info["port"], info["token"])
    try:
        def post_kind() -> str:
            scene = json.loads(app.http(info["port"], "GET", "/api/scene", info["token"])[1])
            return next(c for c in scene["root"]["children"] if c["name"] == "post")["kind"]

        assert post_kind() == "bought"
        code, out = through_app(d, "config", "load", "tapered")
        assert code == 0, out
        assert ev.next("scene") is not None and post_kind() == "assembly"
        code, out = through_app(d, "undo")
        assert code == 0 and re.fullmatch(r'undo step=1 did="config load tapered" by=cli at=\S+ changed=swap', out), out
        assert ev.next("scene") is not None and post_kind() == "bought"
        assert app.running(d)["pid"] == info["pid"]
    finally:
        ev.close()


def test_the_window_verbs_on_a_real_design(example):
    """A window on the drone: view checks paths against the real tree; selection and shot are
    answered by the window through the process; a note pinned left of the origin."""
    d = example("parking_drone")
    assert through_app(d, "build")[0] == 0
    info = app.running(d)
    from test_app_daemon import Events
    ev = Events(info["port"], info["token"])  # a window that watches
    asked = Events(info["port"], info["token"])  # a window that answers; the first answer wins
    png = b"\x89PNG\r\n\x1a\n" + b"3" * 64
    answers = {"selection": {"paths": ["quad/frame"], "face": 7, "edge": None, "point": [-1.25, 3, 40]},
               "shot": {"png": base64.b64encode(png).decode()}}

    def window():
        for _ in range(2):
            ask = asked.next("ask", timeout=60)
            app.http(info["port"], "POST", "/api/ui/reply", info["token"], {"id": ask["id"], "data": answers[ask["what"]]})

    t = threading.Thread(target=window, daemon=True)
    t.start()
    try:
        assert through_app(d, "view", "focus", "quad/frame") == (0, "view op=focus path=quad/frame")
        assert ev.next("view") == {"op": "focus", "path": "quad/frame"}
        code, out = through_app(d, "view", "hide", "quad/frme")
        assert code == 1 and "did you mean quad/frame" in out
        code, out = through_app(d, "selection")  # one face of one part: measured as well
        assert code == 0 and out.startswith("selection paths=quad/frame face=7 point=-1.25,3,40\nface path=quad/frame n=7")
        code, out = through_app(d, "view", "shot")
        assert code == 0 and "file=out/renders/parking_drone-window.png" in out
        t.join(30)
        assert (d / "out" / "renders" / "parking_drone-window.png").read_bytes() == png
        code, out = through_app(d, "note", "add", "the arm is close to the prop", "--path", "quad/frame",
                                "--at", "-40.5,12,3")
        assert code == 0 and "at=-40.5,12,3" in out
        assert ev.next("notes") == {"id": "n1"}
    finally:
        ev.close()
        asked.close()


def test_render_and_report_run_inside_the_application(example):
    """VTK must draw on the process's main thread on macOS; a render there that kills the process
    would end every window. The report renders, draws and writes the sheet."""
    d = example("paper_towel_holder")
    code, out = through_app(d, "render", "--view", "iso", "--size", "400x300")
    assert code == 0 and "out/renders/paper_towel_holder-iso.png" in out, out
    pid = app.running(d)["pid"]
    code, out = through_app(d, "report", "--no-pdf")
    assert code == 0 and "out/report.html" in out, out
    assert (d / "out" / "report.html").stat().st_size > 10_000
    assert app.running(d)["pid"] == pid  # the same process lived through both
