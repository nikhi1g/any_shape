"""Exercise the local pipeline without running another suite or touching the real refs."""
import runpy
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def ci(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    return runpy.run_path(str(ROOT / "tools" / "ci"))


def test_history_newest_first(ci, tmp_path, capsys):
    for commit in ("a", "b"):
        ci["record"](tmp_path, dict(commit=commit, stage="rules", verdict="red", seconds=1, id="id"))
    ci["status"](tmp_path)
    assert capsys.readouterr().out.splitlines() == ["b rules red 1s id", "a rules red 1s id"]


def test_missing_runner_cannot_pass(ci, tmp_path):
    result = ci["run_stage"]("fast", tmp_path, tmp_path, "")
    assert result["status"] == "unavailable"
    assert "could not complete" in (tmp_path / "fast.log").read_text()


def test_a_suite_that_dies_says_so(ci, tmp_path, monkeypatch):
    monkeypatch.setitem(ci["run_stage"].__globals__, "command", lambda *a: ["/bin/sh", "-c", "kill -9 $$"])
    info = ci["run_stage"]("suite", tmp_path, tmp_path, "")
    assert info["status"] == "unavailable" and "exit -9" in info["failures"][0]


def test_smoke_requires_specific_errors_and_summary():
    smoke = runpy.run_path(str(ROOT / "tools" / "ci_smoke.py"))
    verdict = smoke["verdict"]
    rows = [{"_": "error", "code": "budget.over"}, {"_": "summary", "errors": 1, "checks": 1}]
    assert not verdict("check", rows, 1, ["budget.over"])
    assert verdict("check", rows, 1, ["check.crashed"])
    assert verdict("check", rows, 0, ["budget.over"])
    assert verdict("check", [], 0, [])
    assert verdict("check", [{"_": "summary", "errors": 0, "checks": 0}], 0, [])
    assert verdict("check", [{"_": "summary", "errors": 0, "checks": 1, "unavailable": 1}], 0, [])


def test_whole_modules_skipped_cannot_certify_the_suite(ci, tmp_path):
    report = tmp_path / "suite.xml"
    report.write_text('<testsuite><testcase classname="tests.test_other"/>'
                      '<testcase classname="tests.test_macos"><skipped/></testcase></testsuite>')
    with pytest.raises(ValueError, match="test_macos"):
        ci["test_counts"]("suite", report)
    assert ci["test_counts"]("fast", report) == {"tests": 2, "skipped": 1}
    # As a missing tool skips it: the whole module is one case, its name the module's.
    report.write_text('<testsuite><testcase classname="tests.test_other"/>'
                      '<testcase classname="" name="tests.test_render"><skipped/></testcase></testsuite>')
    with pytest.raises(ValueError, match="tests.test_render"):
        ci["test_counts"]("suite", report)


def test_watch_takes_the_newest_main_twice_an_hour_and_mails_failures(ci, monkeypatch, tmp_path):
    """Main moves every 10 minutes for two hours. The runs: half an hour apart, newest commit each."""
    import time
    from types import SimpleNamespace
    ns = ci["watch"].__globals__
    began = clock = 1_800_000_000
    seen, mail = [], []

    def sleep(_):
        nonlocal clock
        clock += 60
        if clock > began + 7200:
            raise StopIteration

    monkeypatch.setitem(ns, "time", SimpleNamespace(time=lambda: clock, sleep=sleep, mktime=time.mktime,
                                                    strptime=time.strptime))
    monkeypatch.setitem(ns, "git", lambda *a: f"main{(clock - began) // 600}")
    monkeypatch.setattr(ns["os"], "nice", lambda n: None)
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: mail.append(argv) or subprocess.CompletedProcess(argv, 1))
    ran = time.strftime("%Y%m%d-%H%M%S", time.localtime(began - 600))  # by an earlier watcher
    ci["record"](tmp_path, dict(commit="old", id=ran + "-x", stages={s: {} for s in ci["STAGES"]}))

    def run(ref, stages, directory):
        assert ref == "refs/heads/main"
        sha = ns["git"]()
        seen.append(((clock - began) // 60, sha))
        started = time.strftime("%Y%m%d-%H%M%S", time.localtime(clock))
        ci["record"](directory, dict(commit=sha, id=started + "-x", stages={s: {} for s in stages}))
        return dict(commit=sha, id="trial", stage="suite", verdict="red" if sha == "main2" else "green",
                    seconds=2, stages={"suite": {"status": "failed", "failures": ["FAILED test_x"]}})

    monkeypatch.setitem(ns, "pipeline", run)
    with pytest.raises(StopIteration):
        ci["watch"](tmp_path)
    assert seen == [(20, "main2"), (50, "main5"), (80, "main8"), (110, "main11")]
    assert len(mail) == 1 and mail[0][:4] == ["tools/mail", "ci", "send", "lead"]
    assert "test_x" in mail[0][-1]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    author = subprocess.check_output(["git", "-C", str(ROOT), "show", "-s", "--format=%an%n%ae", "HEAD"],
                                     text=True).splitlines()
    for role in ("AUTHOR", "COMMITTER"):
        for key, value in zip(("NAME", "EMAIL"), author):
            monkeypatch.setenv(f"GIT_{role}_{key}", value)
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q", "-b", "main"], check=True)
    subprocess.run(["git", "commit", "-qm", "first", "--allow-empty"], check=True)
    return tmp_path


def test_only_full_green_main_marks_once_and_never_goes_back(ci, repo):
    git = ci["git"]
    old = git("rev-parse", "HEAD")
    data = dict(commit=old, id="test", verdict="red", seconds=2, versions=["test versions"],
                stages={s: dict(status="passed", seconds=1, tests=5, skipped=0) for s in ci["STAGES"]})
    for verdict in ("red", "partial"):
        ci["mark"](dict(data, verdict=verdict), repo)
        assert not ci["checkpoints"]()
    data["verdict"] = "green"
    ci["mark"](data, repo)
    ci["mark"](data, repo)
    assert ci["latest"](old) == "checkpoint/1"
    assert git("cat-file", "-t", "checkpoint/1") == "tag"
    tag = git("cat-file", "-p", "checkpoint/1")
    assert "test versions" in tag and "5 tests" in tag and "2s" in tag
    git("switch", "-qc", "topic")
    git("commit", "-qm", "second", "--allow-empty")
    new = git("rev-parse", "HEAD")
    ci["mark"](dict(data, commit=new), repo)
    assert git("rev-parse", "stable") == old
    git("switch", "-q", "main")
    git("commit", "-qm", "later", "--allow-empty")
    ci["mark"](dict(data, commit=git("rev-parse", "HEAD")), repo)
    ci["mark"](data, repo)
    assert ci["checkpoints"]() == ["checkpoint/2", "checkpoint/1"]
    assert git("rev-parse", "stable") == git("rev-parse", "HEAD")
    assert ci["latest"](old) == "checkpoint/1"


def test_simultaneous_landings_keep_both_commits_and_local_edits(ci, repo):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    git = ci["git"]
    (repo / "trial").write_text("original")
    git("add", "--", "trial")
    git("commit", "-qm", "track user trial", "--", "trial")
    (repo / "trial").write_text("unsaved")
    writers = [repo / ".worktrees" / name for name in ("one", "two")]
    for tree in writers:
        git("worktree", "add", "-q", "-b", "wt/" + tree.name, str(tree), "main")
        (tree / tree.name).write_text(tree.name)
        git("-C", str(tree), "add", "--", tree.name)
        git("-C", str(tree), "commit", "-qm", tree.name, "--", tree.name)
    start = Barrier(2)

    def land(tree):
        start.wait(timeout=10)
        subprocess.run([str(ROOT / "tools" / "sync")], cwd=tree, check=True, timeout=90)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(land, writers))
    assert (repo / "trial").read_text() == "unsaved"
    assert git("diff", "--name-only") == "trial"
    assert not git("diff", "--cached", "--name-only")
    assert set(git("log", "-2", "--format=%s").splitlines()) == {"one", "two"}
    for tree in writers:
        assert (repo / tree.name).read_text() == tree.name


def hook(name, *args):
    return subprocess.run([str(ROOT / "tools" / "hooks" / name), *args], capture_output=True, text=True)


def test_pre_commit_uses_staged_bytes_and_actual_author(ci, repo, monkeypatch):
    git = ci["git"]
    path = repo / "large binary"
    path.write_bytes(b"x" * 5_000_001)
    git("add", "--", path.name)
    path.write_text("small")
    assert hook("pre-commit").returncode == 1
    git("add", "--", path.name)
    path.write_bytes(b"x" * 5_000_001)
    assert hook("pre-commit").returncode == 0
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "other@example.invalid")
    result = hook("pre-commit")
    if git("log", "--max-parents=0", "--format=%ae").endswith("@users.noreply.github.com"):
        assert result.returncode == 0  # the public repository takes anyone's commits
    else:
        assert result.returncode == 1 and "author" in result.stderr


def test_commit_message_hook_rejects_attribution(tmp_path):
    message = tmp_path / "message"
    message.write_text("Improve the shape tool\n\nHandle input errors.\n")
    assert hook("commit-msg", message).returncode == 0
    for trailer in ("Co-Authored-By: Person", "coauthored-by: A", "Generated-by: X", "AI-Assisted-By: X",
                    "Tool: X", "Generated with an assistant"):
        message.write_text(f"Fix a thing\n\n{trailer}\n")
        assert hook("commit-msg", message).returncode == 1, trailer


def test_push_requires_explicit_opt_in(monkeypatch):
    monkeypatch.delenv("ANYSHAPE_ALLOW_PUSH", raising=False)
    assert hook("pre-push").returncode == 1
    monkeypatch.setenv("ANYSHAPE_ALLOW_PUSH", "yes")
    assert hook("pre-push").returncode == 1
    monkeypatch.setenv("ANYSHAPE_ALLOW_PUSH", "1")
    assert hook("pre-push").returncode == 0


def test_snapshot_mutation_prevents_checkpoint_and_preserves_local_edits(ci, repo, monkeypatch):
    git = ci["git"]
    (repo / "source").write_text("committed")
    git("add", "--", "source")
    git("commit", "-qm", "source", "--", "source")
    (repo / "source").write_text("local")
    sha = git("rev-parse", "HEAD")

    def mutate(stage, tree, folder, base):
        if stage == "suite":
            assert (tree / "source").read_text() == "committed"
            (tree / "source").write_text("test output")
        return {"status": "passed", "seconds": 1}

    monkeypatch.setitem(ci["pipeline"].__globals__, "run_stage", mutate)
    run = ci["pipeline"](sha, ci["STAGES"], repo / ".ci")
    assert run["verdict"] == "red" and not ci["checkpoints"]()
    assert (repo / "source").read_text() == "local"


def test_new_diagnostic_after_suite_blocks_checkpoint(ci, tmp_path, monkeypatch):
    ns = ci["pipeline"].__globals__
    reports = tmp_path / "reports"
    monkeypatch.setitem(ns, "REPORTS", reports)
    monkeypatch.setitem(ns, "git", lambda *a: "commit" if a[-1] in ("HEAD", "commit") and "rev-parse" in a else "")
    monkeypatch.setitem(ns, "latest", lambda *_: "")
    monkeypatch.setitem(ns, "versions", lambda *_: [])
    monkeypatch.setitem(ns, "mark", lambda *_: pytest.fail("must not mark a crash"))
    monkeypatch.setattr(subprocess, "call", lambda *_: 0)

    def stage(name, tree, folder, base):
        if name == "suite":
            reports.mkdir()
            (reports / "AnyShape-new.ips").touch()
            (reports / "Reel-other.ips").touch()  # another program's crash is not this run's
        return {"status": "passed", "seconds": 0, "failures": []}

    monkeypatch.setitem(ns, "run_stage", stage)
    run = ci["pipeline"]("commit", ci["STAGES"], tmp_path)
    assert run["verdict"] == "red" and run["stages"]["rules"]["status"] == "failed"
    log = (tmp_path / run["id"] / "rules.log").read_text()
    assert "1 new diagnostic reports" in log and "AnyShape-new.ips" in log
    assert "not counted, another program's: Reel-other.ips" in log
    before = ci["diagnostics"]()
    (reports / "Retired").mkdir()
    (reports / "AnyShape-new.ips").rename(reports / "Retired" / "AnyShape-new.ips")
    assert ci["diagnostics"]() == before == {"AnyShape-new.ips", "Reel-other.ips"}


def test_a_second_watcher_is_refused(ci, tmp_path, capsys):
    with ci["held"](tmp_path / "watch.lock") as alone:
        assert alone
        assert ci["watch"](tmp_path) == 1
    assert "Another watcher" in capsys.readouterr().err


def _gone(pid, seconds=15):
    import os
    import time
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


SLEEPER = ["/bin/sh", "-c", "/bin/sleep 300 & echo $!; wait"]


def test_a_hung_stage_fails_and_leaves_no_process(ci, tmp_path, monkeypatch, capsys):
    ns = ci["run_stage"].__globals__
    monkeypatch.setitem(ns, "command", lambda *a: SLEEPER)
    monkeypatch.setitem(ns["LIMITS"], "rules", 1)
    info = ci["run_stage"]("rules", tmp_path, tmp_path, "")
    assert info["status"] != "passed" and "stopped after 1s" in info["failures"][0]
    assert _gone(int((tmp_path / "rules.log").read_text().split()[0]))


@pytest.mark.parametrize("sig", ["SIGTERM", "SIGHUP", "SIGKILL"])
def test_a_stopped_run_is_put_away(ci, repo, sig):
    """Stopped, it ends its stage and removes its checkout itself; killed, the next run removes it."""
    import signal
    import sys
    driver = repo / "driver.py"
    driver.write_text(f"""
import runpy, signal, sys
sys.path.insert(0, {str(ROOT / "tools")!r})
ci = runpy.run_path({str(ROOT / "tools" / "ci")!r})
ns = ci["pipeline"].__globals__
ns["command"] = lambda *a: {SLEEPER!r}
for s in (signal.SIGTERM, signal.SIGHUP):
    signal.signal(s, ci["terminate"])
from pathlib import Path
ci["pipeline"](ci["git"]("rev-parse", "HEAD"), ("static",), Path({str(repo / ".ci")!r}))
""")
    child = subprocess.Popen([sys.executable, str(driver)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        sleeper = next(int(line) for line in child.stdout if line.strip().isdigit())
        child.send_signal(getattr(signal, sig))
        child.wait(30)
        left = list((repo / ".ci").glob("*/checkout"))
        if sig == "SIGKILL":
            assert len(left) == 1
            ci["sweep"](repo / ".ci")
        else:
            assert _gone(sleeper)
            assert "static" in (repo / ".ci" / "history.jsonl").read_text()
        assert not list((repo / ".ci").glob("*/checkout"))
        assert ".ci" not in ci["git"]("worktree", "list")
    finally:
        child.kill()
        child.stdout.close()
        subprocess.run(["/bin/kill", str(sleeper)], stderr=subprocess.DEVNULL)


def test_a_run_that_waited_takes_the_newest_commit(ci, repo, monkeypatch):
    """A run queued behind another was of the commit at the time it was asked for, not when it began."""
    import threading
    git, ns, ran = ci["git"], ci["pipeline"].__globals__, []
    monkeypatch.setitem(ns, "run_stage", lambda *a: dict(status="failed", seconds=0, failures=[]))
    (repo / ".ci").mkdir()
    with ci["held"](repo / ".ci" / "full.lock"):
        t = threading.Thread(target=lambda: ran.append(ci["pipeline"]("HEAD", ci["STAGES"], repo / ".ci")))
        t.start()
        t.join(0.5)
        assert t.is_alive()
        git("commit", "-qm", "landed meanwhile", "--allow-empty")
    t.join(30)
    assert ran[0]["commit"] == git("rev-parse", "HEAD")
    assert not list((repo / ".ci").glob("*/running"))


def test_the_checkout_of_a_live_run_stays(ci, repo):
    tree = repo / ".ci" / "run" / "checkout"
    tree.parent.mkdir(parents=True)
    ci["git"]("worktree", "add", "--quiet", "--detach", str(tree), "HEAD")
    ci["sweep"](repo / ".ci")
    assert tree.is_dir()  # no lock file: not this version's to judge
    with ci["held"](tree.parent / "running"):
        ci["sweep"](repo / ".ci")
        assert tree.is_dir()
    ci["sweep"](repo / ".ci")
    assert not tree.exists()
