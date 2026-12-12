"""Concurrent commands edit the same revision, then save in a known order."""
import os
import select
import subprocess
import sys

import pytest

from anyshape.project import Project, ProjectError, merge


# Pause one real command after it has computed its edit, before it takes the file lock.
PAUSED = """
import sys
from anyshape.cli import main
from anyshape.project import Project

save = Project.save
def paused(self, **kw):
    print("ready", flush=True)
    if sys.stdin.readline().strip() != "save":
        raise SystemExit(2)
    save(self, **kw)

Project.save = paused
sys.exit(main())
"""


def write_pair(project, first, second):
    env = dict(os.environ, ANYSHAPE_NO_DAEMON="1")
    where = ["-C", str(project.dir)]
    with subprocess.Popen([sys.executable, "-c", PAUSED, *where, *second], env=env, text=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as stale:
        try:
            assert select.select([stale.stdout], [], [], 60)[0]
            assert stale.stdout.readline().strip() == "ready"
            subprocess.run([sys.executable, "-m", "anyshape", *where, *first], env=env, check=True, timeout=60)
            out, err = stale.communicate("save\n", timeout=60)
            return stale.returncode, out, err
        finally:
            if stale.poll() is None:
                stale.kill()


def test_two_commands_add_siblings_and_undo_separately(make_project):
    p = make_project(shapes={"bolt": {"ops": []}})
    left = ["add", "", "left", "shape:bolt"]
    right = ["add", "", "right", "shape:bolt"]
    status, _, err = write_pair(p, left, right)
    assert status == 0, err
    assert [c["name"] for c in Project.load(p.dir).data["add"][""]] == ["left", "right"]
    assert [step["argv"] for step in p.history()] == [right, left]
    assert p.undo() and p.data["add"] == {"": [{"name": "left", "use": "shape:bolt"}]}
    assert p.undo() and not p.data["add"] and not p.undo()


@pytest.mark.parametrize("second_qty", [1, 2])
def test_same_child_rejects_second_command_even_for_identical_add(make_project, second_qty):
    p = make_project(shapes={"bolt": {"ops": []}})
    first = ["add", "", "left", "shape:bolt"]
    status, out, err = write_pair(p, first, [*first, f"qty={second_qty}"])
    assert status == 1 and not out
    assert "project.conflict" in err and "left" in err and "again" in err
    assert Project.load(p.dir).data["add"] == {"": [{"name": "left", "use": "shape:bolt"}]}
    assert p.undo() and not p.data["add"] and not p.undo()


def test_conflicting_parameter_writes_are_atomic(make_project):
    p = make_project({"design.py": """
        from anyshape import Assembly, assembly

        @assembly
        def main(width=10, depth=20):
            return Assembly()
    """}, root="design:main")
    status, out, err = write_pair(p, ["set", "width=11"], ["set", "depth=22", "width=13"])
    assert status == 1 and not out
    assert "project.conflict" in err and "width" in err and "again" in err
    assert Project.load(p.dir).data["set"] == {".width": 11}
    assert len(p.history()) == 1


def test_remove_last_child_and_add_sibling_in_either_order():
    base = {"add": {"arm": [{"name": "a"}]}}
    removed = {"add": {}}
    added = {"add": {"arm": [{"name": "a"}, {"name": "b"}]}}
    for mine, theirs in [(removed, added), (added, removed)]:
        assert merge(base, mine, theirs) == {"add": {"arm": [{"name": "b"}]}}


def test_append_order_is_stable_and_ambiguous_lists_are_rejected():
    def kids(*names):
        return {"add": {"arm": [{"name": name} for name in names]}}

    assert merge({}, kids("c", "b"), kids("a")) == kids("a", "c", "b")
    assert merge(kids("a", "b"), kids("b"), kids("a")) == {"add": {}}
    for mine in (kids("b", "a"), kids("a", "a"), {"add": {"arm": [{}]}}):
        with pytest.raises(ProjectError):
            merge(kids("a", "b"), mine, kids("a", "b", "c"))


@pytest.mark.parametrize("text", ['{"name":', '[]'])
def test_stale_save_cannot_overwrite_an_unreadable_revision(make_project, text):
    p = make_project()
    p.file.write_text(text)
    p.data["gap"] = "new"
    with pytest.raises(ProjectError) as exc:
        p.save()
    assert exc.value.code == "project.conflict"
    assert p.file.read_text() == text and not p.history()


@pytest.mark.parametrize("base,mine,theirs", [
    ({"gap": "a"}, {"gap": "b"}, {"gap": "c"}),
    ({"pose": {"arm": 1}}, {"pose": {}}, {"pose": {"arm": 2}}),
    ({"add": {"": [{"name": "leg"}]}}, {"add": {}}, {"add": {"": [{"name": "leg", "qty": 3}]}}),
])
def test_overlapping_changes_conflict_in_either_order(base, mine, theirs):
    for a, b in [(mine, theirs), (theirs, mine)]:
        with pytest.raises(ProjectError) as exc:
            merge(base, a, b)
        assert exc.value.code == "project.conflict"


def test_two_note_writers_cannot_allocate_the_same_id(make_project, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, BrokenBarrierError
    from anyshape.app import notes

    p = make_project()
    read = notes.all_notes
    both = Barrier(2)

    def simultaneous_read(project):
        seen = read(project)
        if not seen:
            try:
                both.wait(timeout=0.5)  # with locking, the second reader waits for the first append
            except BrokenBarrierError:
                pass
        return seen

    monkeypatch.setattr(notes, "all_notes", simultaneous_read)
    with ThreadPoolExecutor(2) as pool:
        added = list(pool.map(lambda text: notes.add(Project.load(p.dir), text), ["red", "blue"]))
    assert {n["id"] for n in added} == {"n1", "n2"}
    assert {n["text"] for n in read(p)} == {"red", "blue"}


def test_batch_never_undoes_an_interleaved_writer(make_project, monkeypatch):
    from anyshape import cli
    from anyshape.context import Ctx

    p = make_project()
    dispatch = cli.dispatch

    def interleave(words, ctx):
        rc = dispatch(words, ctx)
        if words == ["project", "gap=first"]:
            subprocess.run([sys.executable, "-m", "anyshape", "--no-daemon", "-C", str(p.dir),
                            "project", "name=neighbor"], check=True, timeout=20)
        return rc

    monkeypatch.setattr(cli, "dispatch", interleave)
    commands = ["project gap=first", "project budget=4", "project budget=5"]
    assert dispatch(["batch", "--one-step", "--", *commands], Ctx(project_dir=str(p.dir))) == 0
    assert p.undo() and p.data["budget_usd"] is None
    assert p.data["name"] == "neighbor" and p.data["gap"] == "first"
    assert p.undo() and p.data["name"] == "demo" and p.data["gap"] == "first"
    assert p.undo() and p.data["gap"] == "" and not p.undo()


@pytest.mark.parametrize("template", ["part", "drone"])
def test_simultaneous_project_creation_has_one_winner(tmp_path, monkeypatch, template):
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    from threading import Barrier, BrokenBarrierError
    from anyshape.commands import new
    from anyshape.context import Ctx

    target = tmp_path / "shared"
    exists = Path.exists
    ready = Barrier(2)

    def check_before_create(path):
        result = exists(path)
        if path == target / "design.py" and not result:
            try:
                ready.wait(timeout=0.5)
            except BrokenBarrierError:
                pass
        return result

    def create(gap):
        ctx = Ctx(project_dir=str(tmp_path))
        return new.run(["shared", "--from", template, "--gap", gap], ctx), gap

    monkeypatch.setattr(Path, "exists", check_before_create)
    with ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(create, ("one", "two")))
    assert [r[0] for r in results] == [0, 1]
    p = Project.load(target)
    assert p.data["gap"] == results[0][1] and not p.history()


def test_writers_after_a_torn_note_still_get_distinct_ids(make_project):
    from anyshape.app import notes

    p = make_project()
    (p.dir / notes.FILE).write_text('{"id":"n1","text":"interrupted')
    first = notes.add(p, "first")
    second = notes.add(Project.load(p.dir), "second")
    assert first["id"] != second["id"]
    bad = []
    assert [n["text"] for n in notes.all_notes(p, bad)] == ["first", "second"]
    assert bad == [1]


@pytest.mark.parametrize("remove_first", [True, False])
def test_concurrent_use_and_last_removal_of_a_shape_conflict(make_project, remove_first):
    from anyshape.direct import edit
    p = make_project(shapes={"bolt": {"ops": []}},
                     add={"": [{"name": "old", "use": "shape:bolt"}]})
    q = Project.load(p.dir)
    edit.remove_child(p, "old")
    edit.add_child(q, "", "new", "shape:bolt")
    first, second = (p, q) if remove_first else (q, p)
    first.save()
    with pytest.raises(ProjectError, match="bolt") as exc:
        second.save()
    assert exc.value.code == "project.conflict"
    saved = Project.load(p.dir)
    assert bool(saved.data["shapes"]) == bool(saved.data["add"]) == (not remove_first)
    assert len(saved.history()) == 1


@pytest.mark.parametrize("actors", [("cli", "window"), ("window", "cli"), ("cli", "cli")])
def test_distinct_pose_commands_do_not_share_a_drag(make_project, actors):
    p = make_project(pose={"hinge": 0})
    for angle, actor in enumerate(actors, 1):
        q = Project.load(p.dir)
        q.data["pose"]["hinge"] = angle
        q.save(argv=["pose", f"hinge={angle}"], by=actor)
    assert p.undo() and p.data["pose"] == {"hinge": 1}
    assert p.undo() and p.data["pose"] == {"hinge": 0}
