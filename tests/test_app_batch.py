"""batch (many commands in one call), --watch (run again on change), --completion."""
import io
import shutil
import subprocess
import sys
import threading
import time

import pytest

from anyshape import cli
from anyshape.context import Ctx
from anyshape.project import Project


@pytest.fixture
def proj(tmp_path):
    d = tmp_path / "p"
    Project(d, {"name": "p", "budget_usd": 50}).save()
    return d


def run(proj, *argv):
    out, err = [], []
    code = cli.dispatch(list(argv), Ctx(project_dir=str(proj), out=out.append, err=err.append))
    return code, out, err


def test_batch_runs_lines_in_order_and_stops_at_the_first_failure(proj):
    code, out, err = run(proj, "batch", "--", "project budget=7", "# a comment", "", "anyshape project gap='a b'",
                         "biuld", "project budget=99")
    assert code == 2 and "did you mean build" in err[0]
    batch_rows = [r for r in out if r.startswith("batch ")]
    assert [r.split()[1] for r in batch_rows] == ["line=1", "line=4", "line=5", "stopped=5"]
    assert batch_rows[-1].startswith("batch stopped=5 skipped=1 ")  # what did not run is said, not assumed
    p = Project.load(proj)
    assert p.budget_usd == 7 and p.data["gap"] == "a b"  # quoted words stay one argument
    code, out, _ = run(proj, "batch", "--", "biuld", "# only a comment", "", "status", "tree x 'open")
    assert code == 2 and out[-1].startswith("batch stopped=1 skipped=2 ")
    code, out, _ = run(proj, "batch", "--", "project budget=7", "biuld")
    assert code == 2 and not any("skipped" in r for r in out)  # the last line failed: nothing was skipped


def test_batch_one_step_is_one_undo_step(proj):
    code, _, err = run(proj, "batch", "--one-step", "--", "project budget=7", "project budget=8", "project gap=x")
    assert code == 0, err
    steps = Project.load(proj).history()
    assert len(steps) == 1 and steps[0]["argv"][:2] == ["batch", "--one-step"]
    assert run(proj, "undo")[0] == 0
    p = Project.load(proj)
    assert p.budget_usd == 50 and not p.data.get("gap")
    assert run(proj, "redo")[0] == 0 and Project.load(proj).budget_usd == 8
    run(proj, "batch", "--", "project budget=9", "project budget=10")
    assert len(Project.load(proj).history()) == 3  # without it, a step each


def test_batch_keep_going_and_refusals(proj):
    code, out, _ = run(proj, "batch", "--keep-going", "--", "biuld", "project budget=8")
    assert code == 2 and Project.load(proj).budget_usd == 8
    code, _, err = run(proj, "batch", "--", "batch -- status")
    assert code == 2 and "cannot run a batch" in err[0]
    code, _, err = run(proj, "batch", "--", "project gap='unclosed")
    assert code == 2 and "line 1" in err[0]


def test_batch_reads_stdin(proj, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO("project budget=12\nstatus\n"))
    assert cli.main(["--no-daemon", "-C", str(proj), "batch"]) == 0
    out = capsys.readouterr().out
    assert "batch line=1 code=0" in out and "batch line=2 code=0" in out and "app state=off" in out
    assert Project.load(proj).budget_usd == 12


def test_batch_json_rows(proj):
    code, out, _ = run(proj, "--json", "batch", "--", "status")
    import json
    rows = [json.loads(r) for r in out]
    assert code == 0 and rows[-1]["_"] == "batch" and rows[0]["_"] == "project"


def test_completion_scripts(capsys):
    for shell in ("zsh", "bash"):
        assert cli.main(["--completion", shell]) == 0
        script = capsys.readouterr().out
        assert all(v in script for v in cli.VERBS)
        exe = shutil.which(shell)
        if exe:
            r = subprocess.run([exe, "-n"], input=script, capture_output=True, text=True, timeout=30)
            assert r.returncode == 0, r.stderr
    exe = shutil.which("bash")
    if exe:  # the verb is completed after global flags too
        cli.main(["--completion", "bash"])
        script = capsys.readouterr().out
        probe = script + ('COMP_WORDS=(anyshape -C /tmp --json bu); COMP_CWORD=4; _anyshape; echo "${COMPREPLY[@]}"')
        r = subprocess.run([exe, "-c", probe], capture_output=True, text=True, timeout=30)
        assert r.stdout.split() == ["build"], r.stdout + r.stderr
    assert cli.main(["--completion", "fish"]) == 2
    assert cli.main(["--completion"]) == 2


def test_watch_runs_again_when_the_project_changes(proj, capsys, monkeypatch):
    monkeypatch.setenv("ANYSHAPE_NO_DAEMON", "1")
    o, _, _ = cli.parse(["-C", str(proj), "--watch", "project"])

    def edit():
        time.sleep(0.4)
        p = Project.load(proj)
        p.data["budget_usd"] = 61
        p.save()

    t = threading.Thread(target=edit)
    t.start()
    code = cli.watch(["-C", str(proj), "--watch", "project"], o, runs=2, interval=0.05)
    t.join()
    out = capsys.readouterr().out
    assert code == 0 and "watch run=1" in out and "watch run=2" in out
    assert "budget_usd=50" in out and "budget_usd=61" in out


def test_watch_settles_after_its_own_save(proj, capsys, monkeypatch):
    monkeypatch.setenv("ANYSHAPE_NO_DAEMON", "1")
    o, _, _ = cli.parse(["-C", str(proj), "--watch", "project", "budget=70"])
    done = []
    t = threading.Thread(target=lambda: done.append(
        cli.watch(["-C", str(proj), "--watch", "project", "budget=70"], o, runs=3, interval=0.05)), daemon=True)
    t.start()
    time.sleep(1.0)
    first = capsys.readouterr().out.count("watch run=")
    time.sleep(0.5)
    assert first == 2 and capsys.readouterr().out.count("watch run=") == 0 and not done
    assert Project.load(proj).budget_usd == 70
