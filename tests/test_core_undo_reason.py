"""Undo and redo say what they reverted: each saved step keeps {argv, by, at} beside it."""
from __future__ import annotations

from anyshape.project import Project


def saves(make_project):
    p = make_project()
    p.data["set"] = {"quad.reach": 90}
    p.save(argv=["set", "quad.reach=90"], by="cli")
    p.data["set"] = {"quad.reach": 95}
    p.save(argv=["set", "quad.reach=95"], by="window")
    return p


def test_peek_names_the_last_save_without_stepping(make_project):
    p = saves(make_project)
    what = p.peek("undo")
    assert what["argv"] == ["set", "quad.reach=95"] and what["by"] == "window" and what["at"] > 0
    assert Project.load(p.dir).data["set"] == {"quad.reach": 95}
    assert p.peek("redo") is None


def test_undo_then_redo_carry_the_record(make_project):
    p = saves(make_project)
    assert p.undo() and p.stepped["argv"] == ["set", "quad.reach=95"]
    assert p.peek("undo")["argv"] == ["set", "quad.reach=90"]
    assert p.peek("redo")["argv"] == ["set", "quad.reach=95"]
    assert p.redo() and p.stepped["by"] == "window"
    assert Project.load(p.dir).data["set"] == {"quad.reach": 95}


def test_a_new_save_clears_redo_records(make_project):
    p = saves(make_project)
    p.undo()
    p.data["set"] = {"quad.reach": 1}
    p.save(argv=["set", "quad.reach=1"])
    assert p.peek("redo") is None and not list((p.state / "history" / "redo").glob("*.why"))


def test_old_history_without_records_still_steps(make_project):
    p = saves(make_project)
    for f in (p.state / "history" / "undo").glob("*.why"):
        f.unlink()
    assert p.peek("undo") == {"step": 2, "argv": None, "by": None, "at": None}
    assert p.undo() and p.stepped["argv"] is None
    assert Project.load(p.dir).data["set"] == {"quad.reach": 90}


def test_a_damaged_record_reads_as_none(make_project):
    p = saves(make_project)
    sorted((p.state / "history" / "undo").glob("*.why"))[-1].write_text("{not json")
    assert p.peek("undo")["argv"] is None and p.undo()


def test_undo_row_says_what_it_did(make_project, run, parse):
    p = saves(make_project)
    code, out, _ = run(p, "undo", "--peek")
    row = parse(out)[0]
    assert code == 0 and row["peek"] and row["did"] == "set quad.reach=95" and row["by"] == "window"
    assert Project.load(p.dir).data["set"] == {"quad.reach": 95}
    code, out, _ = run(p, "undo")
    row = parse(out)[0]
    assert code == 0 and row["_"] == "undo" and row["step"] == "2" and row["did"] == "set quad.reach=95"
    code, out, _ = run(p, "redo")
    row = parse(out)[0]
    assert code == 0 and row["_"] == "redo" and row["did"] == "set quad.reach=95" and row["by"] == "window"


def test_peek_on_empty_history_fails_and_bad_arg_is_usage(make_project, run):
    p = make_project()
    code, _, _ = run(p, "undo", "--peek")
    assert code != 0
    code, _, _ = run(p, "redo", "--bogus")
    assert code == 2


def test_the_command_layer_records_argv(make_project):
    from anyshape.cli import run_verb
    from anyshape.context import Ctx
    p = make_project()
    ctx = Ctx(None, str(p.dir), False, [].append, [].append)
    run_verb("undo", ["--peek"], ctx)
    assert ctx.argv == ["undo", "--peek"]


def test_list_names_steps_newest_first_and_changes_nothing(make_project, run, parse):
    p = saves(make_project)
    assert [w["argv"] for w in p.history("undo")] == [["set", "quad.reach=95"], ["set", "quad.reach=90"]]
    code, out, _ = run(p, "undo", "--list", "1")
    rows = parse(out)
    assert code == 0 and len(rows) == 1 and rows[0]["did"] == "set quad.reach=95" and rows[0]["by"] == "window"
    assert rows[0]["at"]
    code, out, _ = run(p, "undo", "--list")
    assert code == 0 and [r["did"] for r in parse(out)] == ["set quad.reach=95", "set quad.reach=90"]
    assert Project.load(p.dir).data["set"] == {"quad.reach": 95} and p.peek("redo") is None
    code, _, _ = run(p, "undo", "--list", "x")
    assert code == 2


def test_a_command_line_set_records_what_it_did(tmp_path):
    import shutil
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    copy = tmp_path / "doorstop"
    shutil.copytree(root / "examples" / "doorstop", copy, ignore=shutil.ignore_patterns(".anyshape"))
    cli = [sys.executable, "-m", "anyshape", "-C", str(copy), "--no-daemon"]
    assert subprocess.run([*cli, "set", ".heel=30"], cwd=root, capture_output=True).returncode == 0
    peek = subprocess.run([*cli, "undo", "--peek"], cwd=root, capture_output=True, text=True)
    assert peek.returncode == 0 and 'did="set .heel=30" by=cli' in peek.stdout


def test_p_rev3_a_record_with_wrong_types_reads_as_none(make_project):
    import json

    from anyshape.commands.undo import said
    p = saves(make_project)
    why = sorted((p.state / "history" / "undo").glob("*.why"))[-1]
    for bad in ({"argv": "set", "by": 3, "at": "noon"}, {"argv": [1, 2], "at": 1e300}, {"at": True}):
        why.write_text(json.dumps(bad))
        row = said(p.peek("undo"))  # was TypeError or OverflowError: a traceback on undo --peek and --list
        assert row["did"] is None and row["by"] is None and row["at"] is None


def test_p_rev3_every_saving_verb_records_its_command(make_project):
    # project, add, place, remove, shape and wire saved with no record: undo named nothing for them
    from anyshape.cli import run_verb
    from anyshape.context import Ctx
    p, err = make_project(), []
    code = run_verb("project", ["budget=5"], Ctx(None, str(p.dir), False, [].append, err.append))
    assert code == 0, err
    assert Project.load(p.dir).peek("undo")["argv"] == ["project", "budget=5"]
    assert Project.load(p.dir).peek("undo")["by"] == "cli"


def test_p_rev3_list_count_that_int_cannot_read_is_usage(make_project, run):
    p = saves(make_project)
    code, _, _ = run(p, "undo", "--list", "²")  # a superscript two passed isdigit, then int() raised
    assert code == 2
