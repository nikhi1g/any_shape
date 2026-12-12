"""The app that carries everything it runs, as `tools/bundle` leaves it in dist/: a copy of it works
with an empty environment, from another folder, with this checkout unreadable and itself unwritable.
Built first when it is missing. No test opens a window or starts an application process."""
from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILT = Path(os.environ.get("ANYSHAPE_BUNDLE") or ROOT / "dist" / "AnyShape.app")  # tools/release leaves its own elsewhere


def plist(app: Path) -> dict:
    try:
        return plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    except (OSError, plistlib.InvalidFileException):
        return {}


pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the app is for macOS")


def forbidden() -> list[str]:
    """Where this computer keeps what the app must not need: the checkouts, the interpreter, Homebrew."""
    main = subprocess.run(["git", "-C", str(ROOT), "worktree", "list", "--porcelain"], capture_output=True, text=True)
    first = main.stdout.splitlines()[0].split(" ", 1)[1] if main.stdout else str(ROOT)
    return sorted({str(ROOT), first, str(Path(sys.prefix).resolve()), str(Path(sys.base_prefix).resolve()),
                   "/opt/homebrew", "/usr/local"})


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    """A copy elsewhere, as on another computer (the disk shares the blocks, so it takes no room)."""
    if "AnyShapeCommit" not in plist(BUILT):  # as in the pipeline's checkout: about half a minute
        made = subprocess.run([str(ROOT / "tools" / "bundle"), "HEAD", "--to", str(BUILT.parent)], capture_output=True,
                              text=True, timeout=600)
        assert made.returncode == 0, made.stdout + made.stderr
    there = tmp_path_factory.mktemp("elsewhere").resolve() / "Any Shape copy.app"
    subprocess.run(["cp", "-Rc", str(BUILT), str(there)], check=True, timeout=120)
    return there


@pytest.fixture(scope="module")
def lamp(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("work").resolve() / "desk_lamp"
    shutil.copytree(ROOT / "examples" / "desk_lamp", d, ignore=shutil.ignore_patterns(".anyshape", "out"))
    return d


def fenced(app: Path, *cmd, env: dict | None = None, **kw) -> subprocess.CompletedProcess:
    """Run with `env` alone, unable to read what is forbidden or to write into the app."""
    deny = " ".join(f'(subpath "{p}")' for p in forbidden())
    rules = f'(version 1)(allow default)(deny file-read* {deny})(deny file-write* (subpath "{app}"))'
    return subprocess.run(["/usr/bin/sandbox-exec", "-p", rules, *map(str, cmd)], env=env or {}, capture_output=True,
                          text=True, timeout=300, **kw)


def command(app: Path) -> Path:
    return app / "Contents" / "MacOS" / "anyshape"


def test_the_fence_holds(app, lamp):
    assert fenced(app, "/bin/ls", ROOT, cwd=lamp).returncode != 0
    assert fenced(app, "/usr/bin/touch", app / "x", cwd=lamp).returncode != 0


def test_build_check_and_export_with_nothing_but_the_app(app, lamp):
    def run(*argv) -> list[dict]:
        r = fenced(app, command(app), "--no-daemon", "--json", *argv, cwd=lamp)
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
        return [json.loads(ln) for ln in r.stdout.splitlines()]

    built = run("build")[-1]
    assert built["_"] == "build" and built["errors"] == 0 and built["parts"] == 8
    assert run("check")[-1]["errors"] == 0
    run("export", "--step", "--stl", "--3mf")
    assert (lamp / "out" / "step" / "desk_lamp.step").read_bytes().startswith(b"ISO-10303-21")
    run("render", "--view", "iso")  # the renderer's libraries too
    assert (lamp / "out" / "renders" / "desk_lamp-iso.png").stat().st_size > 10_000
    run("sim", "settle", "--seconds", "0.1")  # and the simulator's
    run("draw", "base", "--pdf")


def test_the_mesher_is_not_inside_and_the_stress_command_says_so(app, lamp):
    assert not [p for p in app.rglob("*") if "gmsh" in p.name.lower()]
    r = fenced(app, command(app), "--no-daemon", "sim", "fea", "base", "--fixed", "bottom", "--load", "gravity", cwd=lamp)
    assert r.returncode == 1 and "has no mesher" in r.stderr and "GPL" in r.stderr and "Traceback" not in r.stderr


def test_only_code_in_the_app_is_on_the_path(app, tmp_path):
    (tmp_path / "anyshape").mkdir()  # a checkout as the current folder, and as the caller's PYTHONPATH
    (tmp_path / "anyshape" / "__init__.py").write_text("raise SystemExit('the wrong code')")
    env = {"PYTHONPATH": f"{tmp_path}:{ROOT}", "PYTHONHOME": sys.prefix, "PYTHONSTARTUP": "/x", "HOME": str(tmp_path)}
    r = fenced(app, command(app), "-m", "site", env=env, cwd=tmp_path)
    paths = re.findall(r"^    '(.*)',$", r.stdout, re.M)
    assert len(paths) >= 4 and all(p.startswith(f"{app}/") for p in paths), r.stdout + r.stderr
    r = fenced(app, command(app), "--version", env=env, cwd=tmp_path)
    assert r.returncode == 0 and f"commit={plist(app)['AnyShapeCommit'][:7]}" in r.stdout, r.stdout + r.stderr
    link = tmp_path / "bin"
    link.symlink_to(command(app))
    assert fenced(app, link, "--version", cwd=tmp_path).stdout == r.stdout


def test_a_running_command_has_no_file_of_this_checkout_open(app, lamp):
    p = subprocess.Popen([str(command(app)), "--no-daemon", "--watch", "build"], env={}, cwd=lamp, text=True,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        seen = ""
        while "build rev=" not in seen:
            line = p.stdout.readline()
            assert line, seen
            seen += line
        told = subprocess.run(["ps", "-o", "command=", "-p", str(p.pid)], capture_output=True, text=True).stdout
        files = subprocess.run(["lsof", "-p", str(p.pid), "-Fn"], capture_output=True, text=True).stdout
    finally:
        p.send_signal(signal.SIGINT)
        p.wait(20)
    assert told.startswith(f"{app}/Contents/Resources/python/bin/python3.12 ")
    files = [ln[1:] for ln in files.splitlines() if ln.startswith("n/")]
    assert any("libTKernel" in f for f in files)  # the kernel is loaded, from the copy
    assert not [f for f in files if f.startswith(tuple(forbidden()))]


def test_nothing_links_outside_the_app_and_macos(app):
    libs = [str(p) for p in app.rglob("*") if p.is_file() and (p.suffix in (".so", ".dylib") or os.access(p, os.X_OK))]
    assert len(libs) > 300
    out = "".join(subprocess.run(["otool", "-L", *libs[i:i + 50]], capture_output=True, text=True).stdout
                  for i in range(0, len(libs), 50))
    linked = {ln.split(" (compat")[0].strip() for ln in out.splitlines() if ln.startswith("\t")}
    assert "/usr/lib/libSystem.B.dylib" in linked
    strange = {d for d in linked if not d.startswith(("/usr/lib/", "/System/Library/", "@"))}
    # A library's first line is its own name, which nothing loads: a path no file in the app depends on.
    assert not {d for d in strange if d.startswith(tuple(forbidden())) or Path(d).exists()}, strange


def test_the_window_runs_the_command_line_beside_it(app, tmp_path):
    info = plist(app)
    window = app / "Contents" / "MacOS" / info["CFBundleExecutable"]
    assert "AnyShapeRoot" not in info and "AnyShapePython" not in info
    made = tmp_path / "made"
    env = {"ANYSHAPE_PYTHON": "/usr/bin/false", "ANYSHAPE_ROOT": str(ROOT)}  # a checkout's settings do not reach in
    r = fenced(app, window, "--new", made, env=env, cwd=tmp_path)  # makes a project and exits: no window
    assert r.returncode == 0 and (made / "anyshape.json").is_file(), r.stdout + r.stderr
    r = fenced(app, window, "--install-cli", tmp_path / "bin", env=env, cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    said = fenced(app, tmp_path / "bin" / "anyshape", "--version", cwd=tmp_path)
    assert info["AnyShapeCommit"][:7] in said.stdout, said.stderr
    # the process it starts for a project is this module; --help loads it and serves nothing
    said = fenced(app, command(app), "-m", "anyshape.app.daemon", "--help", cwd=tmp_path)
    assert said.returncode == 0 and "--project" in said.stdout, said.stderr


def test_open_finds_the_app_it_is_in(app, tmp_path):
    python = app / "Contents" / "Resources" / "python" / "bin" / "python3.12"
    r = fenced(app, python, "-I", "-c", "from anyshape.commands import open as o; print(o.native(None))", cwd=tmp_path)
    assert r.stdout.strip() == str(app), r.stderr


def test_it_asks_for_a_system_its_libraries_accept(app):
    libs = [str(p) for p in app.rglob("*") if p.suffix in (".so", ".dylib")]
    out = "".join(subprocess.run(["otool", "-l", *libs[i:i + 50]], capture_output=True, text=True).stdout
                  for i in range(0, len(libs), 50))

    def number(v: str) -> list[int]:
        return [int(x) for x in v.split(".")]

    assert number(plist(app)["LSMinimumSystemVersion"]) >= max(map(number, re.findall(r"^\s*minos ([\d.]+)$", out, re.M)))
