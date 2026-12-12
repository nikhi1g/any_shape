"""The macOS shell, end to end: build the app, launch it on a project served by the stub daemon,
and read what it prints. Each test quits the app it launched and leaves no daemon behind."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("swiftc"), reason="macOS with swiftc")


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    dist = tmp_path_factory.mktemp("dist")
    subprocess.run([str(ROOT / "macos" / "build.sh"), str(dist)], check=True, capture_output=True, timeout=300)
    return dist / "AnyShape.app"


def project(tmp_path: Path, name: str = "probe") -> Path:
    d = tmp_path / name
    d.mkdir()
    (d / "anyshape.json").write_text(json.dumps({"name": name}))
    return d


class Run:
    """The app running on one project, its stdout collected in a file."""

    def __init__(self, app: Path, proj: Path, *more: Path, **env: str):
        self.out = proj.parent / f"{proj.name}.out"
        e = {**os.environ, "ANYSHAPE_DAEMON": "macos.stub_daemon", "ANYSHAPE_ROOT": str(ROOT),
             "ANYSHAPE_PYTHON": sys.executable, **env}
        self.p = subprocess.Popen([str(app / "Contents/MacOS/AnyShape"), str(proj), *map(str, more),
                                   "-AnyShapeNoRecent", "YES"],
                                  stdout=self.out.open("w"), stderr=subprocess.STDOUT, env=e)

    def lines(self) -> list[str]:
        return self.out.read_text().splitlines()

    def wait_for(self, head: str, timeout: float = 30) -> str:
        end = time.time() + timeout
        while time.time() < end:
            for ln in self.lines():
                if ln.startswith(head):
                    return ln
            assert self.p.poll() is None, self.out.read_text()
            time.sleep(0.1)
        raise AssertionError(f"no {head!r} in:\n{self.out.read_text()}")

    def quit(self) -> int:
        if self.p.poll() is None:
            self.p.send_signal(signal.SIGTERM)
        return self.p.wait(timeout=10)


def kv(line: str) -> dict:
    return dict(p.split("=", 1) for p in line.split()[1:] if "=" in p)


def gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def stub_log(proj: Path) -> list[dict]:
    f = proj / ".anyshape" / "stub.log"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def said(proj: Path, what: str) -> list[str]:
    """What the window told the page, or asked of it."""
    return [r["value"] for r in stub_log(proj) if r["m"] == "TOLD" and r["what"] == what]


def menu(app: Path, **env: str) -> list[dict]:
    out = subprocess.run([str(app / "Contents/MacOS/AnyShape"), "--menu"], capture_output=True, text=True,
                         timeout=10, env={**os.environ, **env}).stdout.splitlines()
    return [dict(f.split("=", 1) for f in shlex.split(x)[1:]) for x in out if x.startswith("menu ")]


def test_menu_has_the_standard_items_and_the_common_verbs(app):
    rows = {r["key"]: r for r in menu(app) if r["key"]}
    for key, item in {"cmd+n": "New Project...", "cmd+o": "Open...", "cmd+w": "Close", "cmd+s": "Save", "cmd+q": "Quit Any Shape",
                      "cmd+,": "Settings...", "cmd+p": "Print Report...", "cmd+e": "Export...", "cmd+f": "Find...",
                      "cmd+z": "Undo", "shift+cmd+z": "Redo", "cmd+x": "Cut", "cmd+c": "Copy", "cmd+v": "Paste",
                      "cmd+d": "Duplicate", "cmd+a": "Select All", "cmd+m": "Minimize", "ctrl+cmd+f": "Enter Full Screen",
                      "cmd+k": "Command Palette..."}.items():
        assert rows[key]["item"] == item
    assert rows["cmd+b"]["verb"] == "build" and rows["shift+cmd+c"]["verb"] == "check"
    assert (app / "Contents/Resources/AnyShape.icns").stat().st_size > 10_000


ACTIONS = [{"id": "fit", "label": "Fit", "key": "F"}, {"id": "lock", "label": "Lock", "key": "Cmd L"},
           {"id": "measure", "label": "Measure", "key": "I"},
           {"id": "new-one", "label": "Bend the sheet at a line", "key": "Cmd E"}]


def test_every_action_the_page_lists_has_a_menu_item_with_its_key(app, tmp_path):
    """The menus are made of the page's registry, kept for the next launch; an action nobody placed goes
    under Tools, and a key of the page's is taken from the app's own item."""
    suite = str(tmp_path / "defaults")
    run = Run(app, project(tmp_path), ANYSHAPE_DEFAULTS=suite,
              ANYSHAPE_STUB_POST=json.dumps([{"op": "actions", "list": ACTIONS}]))
    try:
        run.wait_for("page port")
        time.sleep(1)
    finally:
        run.quit()
    rows = {r["act"]: r for r in menu(app, ANYSHAPE_DEFAULTS=suite) if r["act"]}
    assert (rows["fit"]["menu"], rows["fit"]["key"]) == ("View", "f")
    assert (rows["lock"]["menu"], rows["lock"]["key"]) == ("Edit", "cmd+l")
    assert rows["measure"]["menu"] == "Tools"
    assert (rows["new-one"]["menu"], rows["new-one"]["item"]) == ("Tools", "Bend the Sheet at a Line")
    assert [r["item"] for r in menu(app, ANYSHAPE_DEFAULTS=suite) if r["key"] == "cmd+e"] == ["Bend the Sheet at a Line"]


def test_starts_the_daemon_loads_the_page_with_the_token_and_stops_it_on_quit(app, tmp_path):
    proj = project(tmp_path)
    shot = tmp_path / "shot.png"
    run = Run(app, proj, ANYSHAPE_MACOS_SHOT=str(shot))
    try:
        assert kv(run.wait_for("window"))["id"].isdigit()
        pid = int(kv(run.wait_for("daemon started"))["started"])
        port = int(kv(run.wait_for("page"))["port"])
        assert json.loads((proj / ".anyshape/daemon.json").read_text())["port"] == port
        run.wait_for("shot")
        log = stub_log(proj)
        assert {"m": "GET", "path": "/", "ok": True, "token": True, "sheet": False} in log
        assert sum(1 for r in log if r.get("path") == "/api/ping" and r["ok"]) >= 2  # the app's and the page's
        assert all(r["ok"] for r in log)
        assert shot.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    finally:
        assert run.quit() == 0
    assert "daemon stopped=%d killed=0" % pid in run.out.read_text()
    assert gone(pid)
    assert stub_log(proj)[-1] == {"m": "stop", "pid": pid}


def test_closing_the_last_window_stops_the_daemon_it_started(app, tmp_path):
    proj = project(tmp_path)
    run = Run(app, proj, ANYSHAPE_STUB_CLOSE="1")  # the page closes its window once it has pinged
    try:
        pid = int(kv(run.wait_for("daemon started"))["started"])
        run.wait_for("daemon stopped")
        assert gone(pid)
        time.sleep(1)
        assert run.p.poll() is None, run.out.read_text()  # the app stays, like any Mac app with no window
    finally:
        run.quit()


def test_attaches_to_a_running_daemon_and_leaves_it_running(app, tmp_path):
    proj = project(tmp_path)
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    stub = subprocess.Popen([sys.executable, "-m", "macos.stub_daemon", "--project", str(proj)], env=env)
    try:
        end = time.time() + 10
        while not (proj / ".anyshape/daemon.json").exists() and time.time() < end:
            time.sleep(0.05)
        run = Run(app, proj)
        try:
            port = int(kv(run.wait_for("page"))["port"])
            assert port == json.loads((proj / ".anyshape/daemon.json").read_text())["port"]
            assert "daemon started" not in run.out.read_text()
        finally:
            run.quit()
        assert stub.poll() is None
    finally:
        stub.terminate()
        stub.wait(timeout=5)


def test_a_stale_daemon_file_starts_a_fresh_daemon(app, tmp_path):
    proj = project(tmp_path)
    (proj / ".anyshape").mkdir()
    (proj / ".anyshape/daemon.json").write_text(json.dumps({"pid": 1, "port": 9, "token": "old"}))
    run = Run(app, proj)
    try:
        pid = int(kv(run.wait_for("daemon started"))["started"])
        run.wait_for("page")
        assert json.loads((proj / ".anyshape/daemon.json").read_text())["pid"] == pid
    finally:
        run.quit()
    assert gone(pid)


def test_a_daemon_that_fails_shows_its_log(app, tmp_path):
    proj = project(tmp_path)
    run = Run(app, proj, ANYSHAPE_DAEMON="macos.no_such_module")
    try:
        line = run.wait_for("page error")
        assert "exited with code 1" in line
        assert "No module named" in (proj / ".anyshape/daemon.log").read_text()
    finally:
        assert run.quit() == 0


def test_install_cli_writes_a_launcher_and_keeps_foreign_files(app, tmp_path):
    bin_ = app / "Contents/MacOS/AnyShape"
    r = subprocess.run([str(bin_), "--install-cli", str(tmp_path)], capture_output=True, text=True, timeout=10)
    assert r.returncode == 0, r.stderr
    script = tmp_path / "anyshape"
    assert os.access(script, os.X_OK)
    text = script.read_text()
    assert str(ROOT) in text and "anyshape.cli" in text
    assert subprocess.run([str(bin_), "--install-cli", str(tmp_path)], timeout=10).returncode == 0  # its own
    script.write_text("#!/bin/sh\necho mine\n")
    r = subprocess.run([str(bin_), "--install-cli", str(tmp_path)], capture_output=True, text=True, timeout=10)
    assert r.returncode == 1 and "not written by Any Shape" in r.stderr
    assert script.read_text() == "#!/bin/sh\necho mine\n"


def test_screencapture_of_the_window(app, tmp_path):
    """`screencapture -l` needs the screen recording permission, a system setting agents may not
    change; without it this test skips and the app's own snapshot above stands in."""
    proj = project(tmp_path)
    run = Run(app, proj)
    try:
        wid = kv(run.wait_for("window"))["id"]
        run.wait_for("page")
        png = tmp_path / "window.png"
        r = subprocess.run(["screencapture", "-x", "-o", "-l", wid, str(png)], capture_output=True, text=True,
                           timeout=20)
        if r.returncode != 0 or not png.exists():
            pytest.skip(f"screencapture: {(r.stderr or r.stdout).strip()}")
        assert png.stat().st_size > 1000
    finally:
        run.quit()


def test_opening_anyshape_json_opens_its_project(app, tmp_path):
    proj = project(tmp_path)
    run = Run(app, proj / "anyshape.json")
    try:
        assert Path(kv(run.wait_for("window"))["project"]).resolve() == proj.resolve()
        run.wait_for("page")
    finally:
        run.quit()


def test_new_project_runs_the_new_verb(app, tmp_path):
    target = tmp_path / "fresh_design"
    r = subprocess.run([str(app / "Contents/MacOS/AnyShape"), "--new", str(target)], capture_output=True,
                       text=True, timeout=60, env={**os.environ, "ANYSHAPE_ROOT": str(ROOT),
                                                   "ANYSHAPE_PYTHON": sys.executable})
    assert r.returncode == 0, r.stderr
    assert json.loads((target / "anyshape.json").read_text())["root"] == "scene"
    r = subprocess.run([str(app / "Contents/MacOS/AnyShape"), "--new", str(target)], capture_output=True,
                       text=True, timeout=60, env={**os.environ, "ANYSHAPE_ROOT": str(ROOT),
                                                   "ANYSHAPE_PYTHON": sys.executable})
    assert r.returncode == 1 and r.stderr.strip()  # the verb's own refusal, passed through


def test_shortcuts_send_their_verbs_to_the_daemon_and_the_page_its_actions(app, tmp_path):
    proj = project(tmp_path)
    verbs = {"cmd+b": ["build"], "shift+cmd+c": ["check"], "shift+cmd+e": ["export", "--all"],
             "cmd+=": ["view", "zoom", "in"], "cmd+-": ["view", "zoom", "out"]}
    asked = {"cmd+z": ("act", "undo"), "shift+cmd+z": ("act", "redo"), "cmd+c": ("act", "copy"), "cmd+v": ("act", "paste"),
             "cmd+d": ("act", "duplicate"), "cmd+a": ("act", "selectAll"), "opt+cmd+2": ("tab", "bom"), "opt+cmd+r": ("report", "")}
    run = Run(app, proj, ANYSHAPE_MACOS_PRESS=" ".join([*verbs, *asked]),
              ANYSHAPE_STUB_POST=json.dumps([{"op": "actions", "list": [], "on": ["duplicate"], "marked": []}]))
    try:
        end = time.time() + 30
        while (sum(ln.startswith("cmd ") for ln in run.lines()) < len(verbs)
               or sum(r["m"] == "TOLD" for r in stub_log(proj)) <= len(asked)) and time.time() < end:
            time.sleep(0.1)
        assert all("handled=1" in ln for ln in run.lines() if ln.startswith("press "))
        log = stub_log(proj)
    finally:
        run.quit()
    assert sorted(r["body"]["argv"] for r in log if r["m"] == "POST") == sorted(verbs.values())
    assert sorted((r["what"], r["value"]) for r in log if r["m"] == "TOLD" and r["what"] != "shell") == sorted(asked.values())


def test_the_real_daemon_starts_builds_and_stops(app, tmp_path):
    pytest.importorskip("anyshape.app.daemon")
    env = {"ANYSHAPE_ROOT": str(ROOT), "ANYSHAPE_PYTHON": sys.executable}
    proj = tmp_path / "real"
    subprocess.run([str(app / "Contents/MacOS/AnyShape"), "--new", str(proj)], check=True, timeout=60,
                   capture_output=True, env={**os.environ, **env})
    run = Run(app, proj, ANYSHAPE_DAEMON="anyshape.app.daemon", ANYSHAPE_MACOS_PRESS="cmd+b")
    try:
        pid = int(kv(run.wait_for("daemon started", 60))["started"])
        run.wait_for("page", 60)
        assert kv(run.wait_for("cmd ", 60)) == {"argv": "build", "code": "0"}
    finally:
        assert run.quit() == 0
    assert gone(pid)
    if "killed=0" in run.out.read_text():  # SIGTERM was enough: the daemon cleaned up after itself
        assert "exit reason=sigterm" in (proj / ".anyshape/daemon.log").read_text()


def test_a_daemon_that_dies_is_reported_in_its_window(app, tmp_path):
    proj = project(tmp_path)
    run = Run(app, proj)
    try:
        pid = int(kv(run.wait_for("daemon started"))["started"])
        run.wait_for("page port")
        os.kill(pid, signal.SIGKILL)
        assert "killed by signal 9" in run.wait_for("page error")
    finally:
        assert run.quit() == 0
    assert "daemon stopped=%d" % pid in run.out.read_text()


def test_two_projects_two_windows_two_daemons_both_stopped(app, tmp_path):
    a, b = project(tmp_path, "one"), project(tmp_path, "two")
    run = Run(app, a, b, a)  # the second `a` focuses its window
    try:
        end = time.time() + 30
        while sum(ln.startswith("page port") for ln in run.lines()) < 2 and time.time() < end:
            time.sleep(0.1)
        windows = [kv(ln)["project"] for ln in run.lines() if ln.startswith("window ")]
        assert sorted(Path(w).name for w in windows) == ["one", "two"]
        pids = [int(kv(ln)["started"]) for ln in run.lines() if ln.startswith("daemon started")]
        assert len(pids) == 2
    finally:
        assert run.quit() == 0
    assert all(gone(p) for p in pids)


def test_the_page_opens_files_under_out_and_nothing_else(app, tmp_path):
    proj = project(tmp_path)
    (proj / "out/drawings").mkdir(parents=True)
    (proj / "out/drawings/probe.pdf").write_bytes(b"%PDF-1.4\n")
    posts = [{"op": "open", "path": "drawings/probe.pdf"}, {"op": "reveal", "path": "drawings/probe.pdf"},
             {"op": "open", "path": "../anyshape.json"}, {"op": "open", "path": "missing.stl"},
             {"op": "delete", "path": "drawings/probe.pdf"}]
    run = Run(app, proj, ANYSHAPE_STUB_POST=json.dumps(posts), ANYSHAPE_MACOS_DRY="1")
    try:
        end = time.time() + 30
        while sum(ln.startswith("file ") for ln in run.lines()) < len(posts) and time.time() < end:
            time.sleep(0.1)
        got = [kv(ln) for ln in run.lines() if ln.startswith("file ")]
        assert [g.get("refused") for g in got] == [None, None, "1", "1", "1"]
        assert (proj / "out/drawings/probe.pdf").exists()
    finally:
        run.quit()


def test_sheet_flag_asks_the_page_for_the_sheet(app, tmp_path):
    proj = project(tmp_path)
    run = Run(app, proj, "--sheet")
    try:
        run.wait_for("page port")
        assert {"m": "GET", "path": "/", "ok": True, "token": True, "sheet": True} in stub_log(proj)
    finally:
        run.quit()


def test_a_daemon_that_loses_the_lock_race_hands_over_to_the_winner(app, tmp_path):
    """The real daemon exits 0 at once when another holds the project's lock; the app then attaches
    to the other one and does not stop it."""
    proj = project(tmp_path)
    loser = tmp_path / "loser.py"
    loser.write_text("import sys, time, subprocess, os\n"
                     "subprocess.Popen([sys.executable, '-m', 'macos.stub_daemon', *sys.argv[1:]],"
                     " start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n")
    run = Run(app, proj, ANYSHAPE_DAEMON="loser", PYTHONPATH=f"{tmp_path}:{ROOT}")
    try:
        run.wait_for("page port")
        winner = json.loads((proj / ".anyshape/daemon.json").read_text())["pid"]
    finally:
        assert run.quit() == 0
    try:
        assert "daemon stopped" not in run.out.read_text()
        assert not gone(winner)
    finally:
        os.kill(winner, signal.SIGTERM)


def test_a_folder_name_with_spaces_and_accents(app, tmp_path):
    proj = project(tmp_path, "my trash cart é")
    run = Run(app, proj)
    try:
        run.wait_for("page port")
        assert any(r["path"] == "/" and r["token"] for r in stub_log(proj))
    finally:
        assert run.quit() == 0


def test_undo_in_a_text_field_stays_in_the_text(app, tmp_path):
    proj = project(tmp_path)
    run = Run(app, proj, ANYSHAPE_STUB_FOCUS="1", ANYSHAPE_MACOS_PRESS="cmd+z shift+cmd+z cmd+b",
              ANYSHAPE_MACOS_PRESS_DELAY="1")  # a person types once the field has the focus
    try:
        run.wait_for("cmd argv=build")
        time.sleep(1)
        assert [r["body"]["argv"] for r in stub_log(proj) if r["m"] == "POST"] == [["build"]] and not said(proj, "act")
    finally:
        run.quit()


def test_a_bare_launch_reopens_the_projects_open_at_the_last_quit(app, tmp_path):
    a, b = project(tmp_path, "one"), project(tmp_path, "two")
    saved = f'("{a}", "{tmp_path / "gone"}", "{b}")'  # what the last quit wrote; a vanished folder is skipped
    out = tmp_path / "bare.out"
    p = subprocess.Popen([str(app / "Contents/MacOS/AnyShape"), "-AnyShapeOpen", saved, "-AnyShapeNoRecent", "YES"],
                         stdout=out.open("w"), stderr=subprocess.STDOUT,
                         env={**os.environ, "ANYSHAPE_DAEMON": "macos.stub_daemon", "ANYSHAPE_ROOT": str(ROOT),
                              "ANYSHAPE_PYTHON": sys.executable})
    try:
        end = time.time() + 30
        while out.read_text().count("page port") < 2 and time.time() < end:
            time.sleep(0.1)
        names = sorted(Path(kv(ln)["project"]).name for ln in out.read_text().splitlines() if ln.startswith("window "))
        assert names == ["one", "two"]
    finally:
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=15) == 0


def test_the_page_sees_a_shortcut_first_and_keeps_command_k(app, tmp_path):
    """Keys go to the page before the menu, as in AppKit: a key the page keeps (Command K, its palette)
    never reaches the menu; one it leaves (Shift Command C) runs the menu's verb. Chosen from the menu,
    Command Palette opens the page's."""
    proj = project(tmp_path)
    run = Run(app, proj, ANYSHAPE_STUB_KEEP="k", ANYSHAPE_MACOS_PRESS="cmd+k menu:cmd+k shift+cmd+c")
    try:
        run.wait_for("cmd argv=check")
        time.sleep(1)
        log = stub_log(proj)
        keys = [(r["k"], r["kept"]) for r in log if r["m"] == "KEY"]
        assert keys.count(("k", "1")) == 1 and ("C", "0") in keys
        assert len(said(proj, "palette")) == 1
        assert [r["body"]["argv"] for r in log if r["m"] == "POST"] == [["check"]]
    finally:
        run.quit()


def test_a_snapshot_shows_what_the_page_drew_even_behind_other_windows(app, tmp_path):
    """A hidden window stops the page's animation frames; with the snapshot hook on, it keeps drawing,
    so SIGUSR1 snapshots show the 3D view as it is now."""
    from PIL import Image
    proj = project(tmp_path)
    shot = tmp_path / "now.png"
    run = Run(app, proj, ANYSHAPE_STUB_FRAME="1", ANYSHAPE_MACOS_SHOT=str(shot), ANYSHAPE_MACOS_SHOT_DELAY="1000")
    try:
        run.wait_for("page port")
        time.sleep(1)
        run.p.send_signal(signal.SIGUSR1)
        line = run.wait_for("shot ")
        img = Image.open(shot).convert("RGB")
        column = [img.getpixel((img.width // 2, y)) for y in range(img.height // 4)]
        # The band the page turned blue (#539bf5) in a frame; the PNG is in the display's colour space.
        assert any(b > 200 and b - r > 100 for r, g, b in column), line
    finally:
        assert run.quit() == 0


def test_opening_the_report_shows_the_sheet_in_the_running_app(app, tmp_path):
    """`open -a` hands a running app files but not arguments, so `--sheet` cannot reach it; opening
    the project's out/report.html can, and reloads the page with the sheet open."""
    proj = project(tmp_path)
    (proj / "out").mkdir()
    (proj / "out/report.html").write_text("<p>sheet</p>")
    run = Run(app, proj)
    before = set(subprocess.run(["pgrep", "-f", str(app)], capture_output=True, text=True).stdout.split())
    try:
        run.wait_for("page port")
        assert not any(r.get("sheet") for r in stub_log(proj))
        subprocess.run(["open", "-g", "-a", str(app), str(proj / "out/report.html")], check=True, timeout=30)
        end = time.time() + 20
        while not any(r.get("path") == "/" and r.get("sheet") for r in stub_log(proj)) and time.time() < end:
            time.sleep(0.1)
        assert any(r.get("path") == "/" and r.get("sheet") and r["token"] for r in stub_log(proj))
        assert sum(ln.startswith("window ") for ln in run.lines()) == 1  # the same window, reloaded
    finally:
        assert run.quit() == 0
        for pid in set(subprocess.run(["pgrep", "-f", str(app)], capture_output=True, text=True).stdout.split()) - before:
            os.kill(int(pid), signal.SIGTERM)  # a second copy, had the system started one


def test_a_folder_it_cannot_read_says_so(app, tmp_path):
    proj = project(tmp_path)
    proj.chmod(0)
    try:
        run = Run(app, proj)
        try:
            assert "cannot read" in run.wait_for("alert")
        finally:
            assert run.quit() == 0
    finally:
        proj.chmod(0o755)


def test_recent_projects_and_the_open_ones_are_kept_across_a_quit(app, tmp_path):
    a, b = project(tmp_path, "one"), project(tmp_path, "two")
    prefs = tmp_path / "prefs"
    env = {**os.environ, "ANYSHAPE_DAEMON": "macos.stub_daemon", "ANYSHAPE_ROOT": str(ROOT),
           "ANYSHAPE_PYTHON": sys.executable, "ANYSHAPE_DEFAULTS": str(prefs)}
    out = tmp_path / "recent.out"
    p = subprocess.Popen([str(app / "Contents/MacOS/AnyShape"), str(a), str(b)], stdout=out.open("w"),
                         stderr=subprocess.STDOUT, env={**env, "ANYSHAPE_MACOS_PRESS": "cmd+q",
                                                        "ANYSHAPE_MACOS_PRESS_DELAY": "1"})
    try:
        assert p.wait(timeout=30) == 0, out.read_text()  # Command Q: a quit, not a signal
    finally:
        if p.poll() is None:
            p.send_signal(signal.SIGTERM)
    text = out.read_text()
    assert text.count("daemon stopped") == 2, text
    saved = json.loads(subprocess.run(["plutil", "-convert", "json", "-o", "-", f"{prefs}.plist"],
                                      capture_output=True, text=True, check=True).stdout)
    real = [d.resolve() for d in (a, b)]
    assert [Path(x).resolve() for x in saved["AnyShapeRecent"]] == real[::-1]  # the latest first
    assert sorted(Path(x).resolve() for x in saved["AnyShapeOpen"]) == real
    run = subprocess.Popen([str(app / "Contents/MacOS/AnyShape")], stdout=out.open("w"), stderr=subprocess.STDOUT,
                           env=env)
    try:
        end = time.time() + 30
        while out.read_text().count("page port") < 2 and time.time() < end:
            time.sleep(0.1)
        names = sorted(Path(kv(ln)["project"]).name for ln in out.read_text().splitlines() if ln.startswith("window "))
        assert names == ["one", "two"]
    finally:
        run.send_signal(signal.SIGTERM)
        assert run.wait(timeout=15) == 0


def test_a_slow_start_says_so_then_shows_the_page(app, tmp_path):
    proj = project(tmp_path)
    run = Run(app, proj, ANYSHAPE_STUB_DELAY="4.5")
    try:
        run.wait_for("page waiting")
        run.wait_for("page port", 30)
        assert not any(ln.startswith("page error") for ln in run.lines())
    finally:
        assert run.quit() == 0


def test_closing_the_window_leaves_a_daemon_that_is_running_a_command(app, tmp_path):
    """An agent may be driving the daemon the window started: a command in flight is not cut off.
    The daemon finishes it and exits on its own once idle."""
    proj = project(tmp_path)
    run = Run(app, proj, ANYSHAPE_STUB_CLOSE="1", ANYSHAPE_STUB_BUSY="1")
    pid = 0
    try:
        pid = int(kv(run.wait_for("daemon started"))["started"])
        assert kv(run.wait_for("daemon left")) == {"left": str(pid), "why": "busy"}
        assert not gone(pid)
    finally:
        run.quit()
        if pid and not gone(pid):
            os.kill(pid, signal.SIGTERM)
    assert "daemon stopped" not in run.out.read_text()


@pytest.mark.parametrize("name, says", [("missing", "does not exist"), ("plain", "No anyshape.json")])
def test_a_path_that_is_not_a_project_says_why(app, tmp_path, name, says):
    target = tmp_path / name
    if name == "plain":
        target.mkdir()
    run = Run(app, target)
    try:
        assert says in run.wait_for("alert")
        assert "daemon started" not in run.out.read_text()
    finally:
        assert run.quit() == 0


def test_the_real_window_shows_the_materials_sheet(app, tmp_path):
    """WebKit frames the sheet (a blob: document) only if the daemon's frame-ancestors allows the
    window itself; with 'none' the Sheet tab is blank in the app and in Safari, never in Chrome."""
    pytest.importorskip("anyshape.app.daemon")
    from PIL import Image
    env = {"ANYSHAPE_ROOT": str(ROOT), "ANYSHAPE_PYTHON": sys.executable}
    proj = tmp_path / "sheet"
    subprocess.run([str(app / "Contents/MacOS/AnyShape"), "--new", str(proj)], check=True, timeout=60,
                   capture_output=True, env={**os.environ, **env})
    (proj / "out").mkdir(exist_ok=True)
    (proj / "out/report.html").write_text('<!doctype html><body><div style="height:800px;background:#539bf5">sheet</div></body>')
    shot = tmp_path / "sheet.png"
    run = Run(app, proj, "--sheet", ANYSHAPE_DAEMON="anyshape.app.daemon", ANYSHAPE_MACOS_SHOT=str(shot),
              ANYSHAPE_MACOS_SHOT_DELAY="4")
    try:
        run.wait_for("shot ", 90)
        img = Image.open(shot).convert("RGB").resize((280, 186))
        blue = sum(1 for r, g, b in img.get_flattened_data() if b > 200 and b - r > 100)
        assert blue > 280 * 186 * 0.05, f"{blue} sheet pixels"
    finally:
        assert run.quit() == 0


def start_stub(proj: Path, **env: str) -> tuple[subprocess.Popen, dict]:
    p = subprocess.Popen([sys.executable, "-m", "macos.stub_daemon", "--project", str(proj)],
                         env={**os.environ, "PYTHONPATH": str(ROOT), **env})
    end = time.time() + 10
    while not (proj / ".anyshape/daemon.json").exists() and time.time() < end:
        time.sleep(0.05)
    return p, json.loads((proj / ".anyshape/daemon.json").read_text())


def test_url_attaches_without_reading_the_folder_and_never_stops_that_daemon(app, tmp_path):
    """`anyshape open` starts the daemon and hands the app its address: launched by the system, the app
    must not touch a folder it may need permission for. Here the folder cannot be read at all."""
    proj = project(tmp_path)
    stub, info = start_stub(proj)
    prefs = tmp_path / "prefs"
    subprocess.run(["defaults", "write", str(prefs), "AnyShapeOpen", "-array", str(proj)], check=True)
    url = f"http://127.0.0.1:{info['port']}/?token={info['token']}&sheet=1"
    proj.chmod(0)
    try:
        def launch(keys: str) -> tuple[subprocess.Popen, Path]:
            out = tmp_path / f"url-{len(keys)}.out"
            return subprocess.Popen([str(app / "Contents/MacOS/AnyShape"), "--url", url], stdout=out.open("w"),
                                    stderr=subprocess.STDOUT, env={**os.environ, "ANYSHAPE_DEFAULTS": str(prefs),
                                                                   "ANYSHAPE_MACOS_PRESS": keys,
                                                                   "ANYSHAPE_MACOS_PRESS_DELAY": "1"}), out
        p, out = launch("cmd+b")  # a menu verb goes to the daemon it was given
        try:
            end = time.time() + 30
            while "cmd argv=build" not in out.read_text() and time.time() < end:
                time.sleep(0.1)
            text = out.read_text()
            assert "cmd argv=build code=0" in text, text
            assert kv(next(ln for ln in text.splitlines() if ln.startswith("window ")))["attached"] == "1"
            assert text.count("window ") == 1 and "page port=%d" % info["port"] in text  # nothing reopened
        finally:
            p.send_signal(signal.SIGTERM)
            assert p.wait(timeout=10) == 0
        p, out = launch("cmd+q")  # a real quit
        assert p.wait(timeout=30) == 0, out.read_text()
        text = out.read_text()
        assert "daemon st" not in text and "alert" not in text, text
    finally:
        proj.chmod(0o755)
    try:
        assert stub.poll() is None  # not the app's to stop
        log = stub_log(proj)
        assert {"m": "GET", "path": "/", "ok": True, "token": True, "sheet": True} in log
        saved = subprocess.run(["defaults", "read", str(prefs), "AnyShapeOpen"], capture_output=True, text=True).stdout
        assert proj.name in saved  # the last real quit's list is kept
        recent = subprocess.run(["defaults", "read", str(prefs), "AnyShapeRecent"], capture_output=True, text=True).stdout
        assert proj.name in recent  # File > Open Recent lists it
    finally:
        stub.terminate()
        stub.wait(timeout=5)


def test_url_that_is_not_local_is_refused(app, tmp_path):
    out = tmp_path / "bad.out"
    p = subprocess.Popen([str(app / "Contents/MacOS/AnyShape"), "--url", "http://example.com:80/?token=x",
                          "-AnyShapeNoRecent", "YES"], stdout=out.open("w"), stderr=subprocess.STDOUT)
    try:
        end = time.time() + 15
        while "alert" not in out.read_text() and time.time() < end:
            time.sleep(0.1)
        assert "Not the address" in out.read_text()
        assert "window " not in out.read_text()
    finally:
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=10) == 0


@pytest.mark.parametrize("attached,press", [(False, "button"), (True, "button"), (True, "cmd+r")])
def test_a_project_told_to_stop_says_so_and_starts_again(app, tmp_path, attached, press):
    """`anyshape stop` ends the process: the window keeps its place, says the project stopped, and its
    button or Reload starts the project again, whoever started it the first time."""
    proj = project(tmp_path)
    stub, info = start_stub(proj) if attached else (None, None)
    out = tmp_path / "stopped.out"
    what = ["--url", f"http://127.0.0.1:{info['port']}/?token={info['token']}"] if attached else [str(proj)]
    p = subprocess.Popen([str(app / "Contents/MacOS/AnyShape"), *what, "-AnyShapeNoRecent", "YES"],
                         stdout=out.open("w"), stderr=subprocess.STDOUT,
                         env={**os.environ, "ANYSHAPE_DAEMON": "macos.stub_daemon", "ANYSHAPE_ROOT": str(ROOT),
                              "ANYSHAPE_PYTHON": sys.executable, "ANYSHAPE_MACOS_PRESS": press,
                              "ANYSHAPE_MACOS_PRESS_DELAY": "3"})

    def wait(head: str, count: int = 1) -> str:
        end = time.time() + 30
        while time.time() < end:
            found = [ln for ln in out.read_text().splitlines() if ln.startswith(head)]
            if len(found) >= count:
                return found[-1]
            time.sleep(0.05)
        raise AssertionError(f"no {head!r} x{count} in:\n{out.read_text()}")

    try:
        wait("page port")
        pid = info["pid"] if attached else int(kv(wait("daemon started"))["started"])
        os.kill(pid, signal.SIGTERM)
        if stub:
            stub.wait(timeout=5)
        t = time.time()
        wait("page stopped=1")
        assert time.time() - t < 2  # told by the system, before anyone touches the window
        wait("page port", 2)
        again = int(kv(wait("daemon started", 1 if attached else 2))["started"])
        assert again != pid and not gone(again)
        text = out.read_text()
        assert text.count("window ") == 1 and "page error" not in text, text
    finally:
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=10) == 0
        if stub and stub.poll() is None:
            stub.terminate()
    assert gone(again)  # this one the window started, so it is the window's to stop


def test_a_build_never_replaces_the_files_of_a_running_app(app, tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    own = dist / "AnyShape.app"
    shutil.copytree(app, own)
    binary = own / "Contents/MacOS/AnyShape"
    build = [str(ROOT / "macos" / "build.sh"), str(dist)]
    run = Run(own, project(tmp_path))
    try:
        run.wait_for("page port")
        was = binary.stat()
        r = subprocess.run(build, capture_output=True, text=True, timeout=300)
        assert r.returncode == 3 and "is running: quit it" in r.stderr
        assert (binary.stat().st_ino, binary.stat().st_mtime_ns) == (was.st_ino, was.st_mtime_ns)
    finally:
        assert run.quit() == 0
    subprocess.run(build, check=True, capture_output=True, timeout=300)
    assert binary.stat().st_ino != was.st_ino
    kept = list((dist / ".build").glob("*/previous/Contents/MacOS/AnyShape"))
    assert [k.stat().st_ino for k in kept] == [was.st_ino]  # the app replaced is still there


def test_a_running_app_takes_a_daemon_address_and_reuses_its_window(app, tmp_path):
    """`open -a APP URL` hands the address to the running app (no second copy, no --args): it attaches
    a window to that daemon, and a second hand-off of the same project only brings the window forward."""
    a, b = project(tmp_path, "one"), project(tmp_path, "two")
    stub, info = start_stub(b)
    url = f"http://127.0.0.1:{info['port']}/?token={info['token']}"
    run = Run(app, a)
    before = set(subprocess.run(["pgrep", "-f", str(app)], capture_output=True, text=True).stdout.split())
    try:
        run.wait_for("page port")
        for _ in range(2):
            subprocess.run(["open", "-g", "-a", str(app), url], check=True, timeout=30)
            end = time.time() + 20
            while "port=%d" % info["port"] not in run.out.read_text() and time.time() < end:
                time.sleep(0.1)
        time.sleep(1)
        windows = [kv(ln) for ln in run.lines() if ln.startswith("window ")]
        assert [(Path(w["project"]).name, w["attached"]) for w in windows] == [("one", "0"), ("two", "1")]
    finally:
        assert run.quit() == 0
        for pid in set(subprocess.run(["pgrep", "-f", str(app)], capture_output=True, text=True).stdout.split()) - before:
            os.kill(int(pid), signal.SIGTERM)  # a second copy, had the system started one
    try:
        assert stub.poll() is None  # attached: never the app's to stop
    finally:
        stub.terminate()
        stub.wait(timeout=5)


def test_five_projects_at_once_each_get_a_window_and_a_daemon_and_all_stop(app, tmp_path):
    projs = [project(tmp_path, f"p{i}") for i in range(5)]
    run = Run(app, *projs)
    try:
        end = time.time() + 60
        while sum(ln.startswith("page port") for ln in run.lines()) < 5 and time.time() < end:
            time.sleep(0.1)
        ports = {kv(ln)["port"] for ln in run.lines() if ln.startswith("page port")}
        assert len(ports) == 5, run.out.read_text()
        pids = [int(kv(ln)["started"]) for ln in run.lines() if ln.startswith("daemon started")]
    finally:
        assert run.quit() == 0
    assert len(pids) == 5 and all(gone(p) for p in pids)
    assert run.out.read_text().count("daemon stopped") == 5


def test_the_address_of_a_project_already_open_brings_its_window_forward(app, tmp_path):
    """The daemon names the folder /private/var/...; the window was opened as /var/...: one project."""
    proj = project(tmp_path)
    run = Run(app, proj)
    try:
        run.wait_for("page port")
        info = json.loads((proj / ".anyshape/daemon.json").read_text())
        subprocess.run(["open", "-g", "-a", str(app), f"http://127.0.0.1:{info['port']}/?token={info['token']}"],
                       check=True, timeout=30)
        time.sleep(2)
        assert sum(ln.startswith("window ") for ln in run.lines()) == 1, run.out.read_text()
        assert "alert" not in run.out.read_text()
        pings = [r for r in stub_log(proj) if r.get("path") == "/api/ping"]
        assert len(pings) >= 3  # the app's, the page's, and the hand-off's
    finally:
        assert run.quit() == 0


def test_a_new_address_for_an_open_project_moves_its_window_to_it(app, tmp_path):
    """The daemon idled out and `anyshape open` started another: the window follows the new address."""
    proj = project(tmp_path)
    first, a = start_stub(proj)
    out = tmp_path / "move.out"
    p = subprocess.Popen([str(app / "Contents/MacOS/AnyShape"), "--url",
                          f"http://127.0.0.1:{a['port']}/?token={a['token']}", "-AnyShapeNoRecent", "YES"],
                         stdout=out.open("w"), stderr=subprocess.STDOUT)
    second = None
    try:
        end = time.time() + 20
        while "page port=%d" % a["port"] not in out.read_text() and time.time() < end:
            time.sleep(0.1)
        first.terminate()
        first.wait(timeout=5)
        (proj / ".anyshape/daemon.json").unlink(missing_ok=True)
        second, b = start_stub(proj)
        subprocess.run(["open", "-g", "-a", str(app), f"http://127.0.0.1:{b['port']}/?token={b['token']}"],
                       check=True, timeout=30)
        while "page port=%d" % b["port"] not in out.read_text() and time.time() < end + 20:
            time.sleep(0.1)
        text = out.read_text()
        assert "page port=%d" % b["port"] in text and text.count("window ") == 1, text
    finally:
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=10) == 0
        for s in (first, second):
            if s and s.poll() is None:
                s.terminate()


def test_url_launch_quits_when_its_window_closes_and_leaves_the_daemon(app, tmp_path):
    """Launched with `--url` the app has one window; closing it quits the app (exit 0) and the daemon it
    was handed keeps running."""
    proj = project(tmp_path)
    stub, info = start_stub(proj, ANYSHAPE_STUB_CLOSE="1")  # the page closes its window once it has pinged
    prefs = tmp_path / "prefs"
    out = tmp_path / "url.out"
    p = subprocess.Popen([str(app / "Contents/MacOS/AnyShape"), "--url",
                          f"http://127.0.0.1:{info['port']}/?token={info['token']}"],
                         stdout=out.open("w"), stderr=subprocess.STDOUT,
                         env={**os.environ, "ANYSHAPE_DEFAULTS": str(prefs)})
    try:
        assert p.wait(timeout=30) == 0, out.read_text()
        text = out.read_text()
        assert "page port=%d" % info["port"] in text and "daemon st" not in text, text
        assert stub.poll() is None  # not the app's to stop
    finally:
        if p.poll() is None:
            p.send_signal(signal.SIGTERM)
            p.wait(timeout=10)
        stub.terminate()
        stub.wait(timeout=5)


def test_recent_list_moves_a_reopened_project_first_keeps_twelve_and_skips_a_no_recent_run(app, tmp_path):
    a, b = project(tmp_path, "one"), project(tmp_path, "two")
    prefs = tmp_path / "prefs"
    others = [f"/nowhere/old{i}" for i in range(12)]
    subprocess.run(["defaults", "write", str(prefs), "AnyShapeRecent", "-array", *others], check=True)
    env = {**os.environ, "ANYSHAPE_DAEMON": "macos.stub_daemon", "ANYSHAPE_ROOT": str(ROOT),
           "ANYSHAPE_PYTHON": sys.executable, "ANYSHAPE_DEFAULTS": str(prefs),
           "ANYSHAPE_MACOS_PRESS": "cmd+q", "ANYSHAPE_MACOS_PRESS_DELAY": "1"}

    def launch(*args: str) -> list[str]:
        out = tmp_path / "recent.out"
        p = subprocess.Popen([str(app / "Contents/MacOS/AnyShape"), *args], stdout=out.open("w"),
                             stderr=subprocess.STDOUT, env=env)
        try:
            assert p.wait(timeout=30) == 0, out.read_text()
        finally:
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
                p.wait(timeout=10)
        saved = json.loads(subprocess.run(["plutil", "-convert", "json", "-o", "-", f"{prefs}.plist"],
                                          capture_output=True, text=True, check=True).stdout)
        return saved["AnyShapeRecent"]

    def named(xs: list[str]) -> list[str]:
        return [Path(x).resolve().name if not x.startswith("/nowhere/") else x for x in xs]

    first = launch(str(a), str(b))
    assert named(first) == ["two", "one", *others[:10]]  # the latest first, twelve at most
    again = launch(str(a))
    assert named(again) == ["one", "two", *others[:10]]  # reopened: moved first, listed once
    assert launch(str(b), "-AnyShapeNoRecent", "YES") == again  # a no-recent run writes nothing


def test_the_page_is_told_which_pointing_devices_are_attached(app, tmp_path):
    """The real list on this computer has something in it, and the page has it before its first script."""
    proj = project(tmp_path)
    run = Run(app, proj)
    try:
        kinds = kv(run.wait_for("pointers"))["attached"].split(",")
        run.wait_for("page port")
        time.sleep(0.5)
    finally:
        run.quit()
    assert set(kinds) <= {"mouse", "trackpad"} and kinds
    told = [json.loads(v) for v in said(proj, "shell")]
    assert told and told[0]["pointers"] == kinds


def bare(app: Path, tmp_path: Path, **env: str) -> Run:
    """The app launched with no project, its own defaults kept in `tmp_path`."""
    r = Run.__new__(Run)
    r.out = tmp_path / "bare.out"
    r.p = subprocess.Popen([str(app / "Contents/MacOS/AnyShape")], stdout=r.out.open("w"), stderr=subprocess.STDOUT,
                           env={**os.environ, "ANYSHAPE_DAEMON": "macos.stub_daemon", "ANYSHAPE_ROOT": str(ROOT),
                                "ANYSHAPE_PYTHON": sys.executable, "ANYSHAPE_DEFAULTS": str(tmp_path / "defaults"), **env})
    return r


def test_with_no_project_open_the_start_window_shows_the_recent_ones_and_the_examples(app, tmp_path):
    proj = project(tmp_path)
    subprocess.run(["defaults", "write", str(tmp_path / "defaults"), "AnyShapeRecent", f'("{proj}", "{tmp_path / "gone"}")'], check=True)
    run = bare(app, tmp_path, ANYSHAPE_MACOS_SHOT=str(tmp_path / "start.png"))
    try:
        assert kv(run.wait_for("start"))["recent"] == "1"
        end = time.time() + 20
        while not any("examples=6" in x for x in run.lines()) and time.time() < end:
            time.sleep(0.1)
        assert any("examples=6" in x for x in run.lines()), run.lines()  # each with its picture
        time.sleep(1)
        run.p.send_signal(signal.SIGUSR1)
        run.wait_for("shot")
    finally:
        run.quit()


def test_closing_the_last_project_brings_the_start_window(app, tmp_path):
    run = Run(app, project(tmp_path), ANYSHAPE_STUB_CLOSE="1")
    try:
        run.wait_for("start")
    finally:
        run.quit()


def test_a_project_is_copied_and_renamed_as_the_folder_it_is(app, tmp_path):
    """Save a Copy leaves the project's process and history behind; Rename moves the folder, gives the
    project its new name and opens it again."""
    proj = project(tmp_path)
    (proj / "design.py").write_text("x = 1\n")
    run = Run(app, proj, ANYSHAPE_MACOS_PRESS=f"copy:{tmp_path / 'twin'}", ANYSHAPE_MACOS_PRESS_DELAY="1")
    try:
        run.wait_for("copied")
    finally:
        run.quit()
    twin = tmp_path / "twin"
    assert json.loads((twin / "anyshape.json").read_text())["name"] == "twin"
    assert (twin / "design.py").read_text() == "x = 1\n" and not (twin / ".anyshape/daemon.json").exists()
    run = Run(app, twin, ANYSHAPE_MACOS_PRESS="rename:other", ANYSHAPE_MACOS_PRESS_DELAY="1")
    try:
        run.wait_for("renamed")
        other = tmp_path / "other"
        end = time.time() + 20
        while len([x for x in run.lines() if x.startswith("page port")]) < 2 and time.time() < end:
            time.sleep(0.1)
        assert json.loads((other / "anyshape.json").read_text())["name"] == "other" and not twin.exists()
        assert [kv(x)["project"] for x in run.lines() if x.startswith("window")][-1].endswith("/other")
        assert not any(x.startswith("start ") for x in run.lines())
    finally:
        run.quit()


def test_a_project_opened_from_the_tab_bars_plus_is_a_tab_of_that_window(app, tmp_path):
    a, b = project(tmp_path, "one"), project(tmp_path, "two")
    run = Run(app, a, ANYSHAPE_MACOS_PRESS=f"tab:{b}", ANYSHAPE_MACOS_PRESS_DELAY="1", ANYSHAPE_DEFAULTS=str(tmp_path / "defaults"))
    try:
        assert kv(run.wait_for("tab "))["of"] == "2"
    finally:
        run.quit()


def test_settings_reach_the_page_before_it_loads(app, tmp_path):
    proj, suite = project(tmp_path), str(tmp_path / "defaults")
    subprocess.run(["defaults", "write", suite, "AnyShapeSettings", "-dict", "units", "inch", "snap", "-float", "0.5"], check=True)
    run = Run(app, proj, ANYSHAPE_DEFAULTS=suite)
    try:
        run.wait_for("page port")
        time.sleep(0.5)
    finally:
        run.quit()
    assert json.loads(said(proj, "shell")[0])["settings"] == {"units": "inch", "snap": 0.5, "input": "automatic", "appearance": "dark"}


def test_the_3d_view_follows_the_appearance_picked_while_it_is_open(app, tmp_path):
    from PIL import Image
    proj, shot = tmp_path / "stop", tmp_path / "now.png"
    shutil.copytree(ROOT / "examples/doorstop", proj, ignore=shutil.ignore_patterns(".anyshape", "out"))
    run = Run(app, proj, ANYSHAPE_DAEMON="anyshape.app.daemon", ANYSHAPE_NO_DAEMON="", ANYSHAPE_DEFAULTS=str(tmp_path / "defaults"),
              ANYSHAPE_MACOS_SHOT=str(shot), ANYSHAPE_MACOS_SHOT_DELAY="1e6", ANYSHAPE_MACOS_PRESS="set:appearance=light",
              ANYSHAPE_MACOS_PRESS_DELAY="5")
    try:
        run.wait_for("setting", timeout=90)
        time.sleep(6)
        run.p.send_signal(signal.SIGUSR1)
        run.wait_for("shot")
    finally:
        run.quit()
    img = Image.open(shot).convert("RGB")
    corner = img.getpixel((int(img.width * 0.75), int(img.height * 0.12)))  # the view's empty corner
    assert min(corner) > 240, corner


def test_the_real_page_fills_the_menus(app, tmp_path):
    """Every action of the registry has a menu item, and the page says which apply: with nothing selected,
    Lock does not and Fit does. The settings change how the page looks."""
    ids = set(re.findall(r"(?:id: '|(?:tool|input)\(')([\w-]+)'", (ROOT / "anyshape/app/ui/shell/commands.js").read_text()))
    proj, suite = tmp_path / "stop", str(tmp_path / "defaults")
    shutil.copytree(ROOT / "examples/doorstop", proj, ignore=shutil.ignore_patterns(".anyshape", "out"))
    subprocess.run(["defaults", "write", suite, "AnyShapeSettings", "-dict", "appearance", "light", "units", "inch"], check=True)
    shot = tmp_path / "light.png"
    env = {"ANYSHAPE_DAEMON": "anyshape.app.daemon", "ANYSHAPE_DEFAULTS": suite, "ANYSHAPE_NO_DAEMON": ""}
    run = Run(app, proj, ANYSHAPE_MACOS_SHOT=str(shot), ANYSHAPE_MACOS_SHOT_DELAY="5", ANYSHAPE_MACOS_PRESS="opt+cmd+2 cmd+a item:inputMouse item:lock",
              ANYSHAPE_MACOS_PRESS_DELAY="3", **env)
    try:
        run.wait_for("shot", timeout=90)
        items = {i["act"]: i for i in map(kv, run.lines()) if "checked" in i}
        assert items["inputMouse"]["checked"] == "1"  # the device in use is checked
    finally:
        run.quit()
    listed = {r["act"] for r in menu(app, ANYSHAPE_DEFAULTS=suite) if r["act"]}
    assert ids - listed == {"import", "help"}  # File > Import... and Help > Actions and Keys do these
