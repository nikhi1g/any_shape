"""core: commands that edit the project side by side lose nothing (review R13)."""
from __future__ import annotations

import json
import os
import subprocess
import sys

from anyshape.project import Project, merge

SRC = '''
from anyshape import Assembly, assembly


@assembly
def main(width=1.0, depth=2.0, height=3.0, hole=4.0):
    return Assembly()
'''


def test_saves_from_stale_copies_merge(make_project):
    p = make_project({"design.py": SRC}, root="design:main", set={".hole": 4.0}, pose={"a": 1})
    copies = [Project.load(p.dir) for _ in range(3)]
    copies[0].data["set"][".width"] = 51
    copies[1].data["set"].pop(".hole")
    copies[2].data["set"][".height"] = 77
    copies[2].data["budget_usd"] = 9
    for c in copies:
        c.save()
    data = json.loads(p.file.read_text())
    assert data["set"] == {".width": 51, ".height": 77} and data["budget_usd"] == 9 and data["pose"] == {"a": 1}


def test_merge_by_field_and_key():
    base = {"set": {"a": 1, "b": 2}, "name": "x", "gap": ""}
    mine = {"set": {"a": 1, "c": 3}, "name": "x", "gap": "mine"}
    theirs = {"set": {"a": 9, "b": 2}, "name": "y", "gap": ""}
    assert merge(base, mine, theirs) == {"set": {"a": 9, "c": 3}, "name": "y", "gap": "mine"}


def test_four_commands_at_once_all_land(make_project):
    p = make_project({"design.py": SRC}, root="design:main")
    env = {**os.environ, "ANYSHAPE_NO_DAEMON": "1"}
    procs = [subprocess.Popen([sys.executable, "-m", "anyshape", "-C", str(p.dir), "set", kv], env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
             for kv in ("width=51", "depth=52", "height=53", "hole=5")]
    assert all(pr.wait(60) == 0 for pr in procs)
    assert json.loads(p.file.read_text())["set"] == {".width": 51.0, ".depth": 52.0, ".height": 53.0, ".hole": 5.0}


def test_the_first_save_makes_the_folder(tmp_path):
    Project(tmp_path / "new" / "deeper", {"name": "n"}).save()
    assert json.loads((tmp_path / "new" / "deeper" / "anyshape.json").read_text())["name"] == "n"


def test_a_dragged_joint_is_one_undo_step(make_project):
    p = make_project({"design.py": SRC}, root="design:main", pose={"a": 0})
    q = Project.load(p.dir)
    for v in range(1, 6):  # the window sends pose a=1 .. a=5 while the joint is dragged
        q.data["pose"] = {"a": v}
        q.save()
    q.data["pose"] = {"a": 5, "b": 1}  # another joint: a step of its own
    q.save()
    assert q.undo() and Project.load(p.dir).data["pose"] == {"a": 5}
    assert q.undo() and Project.load(p.dir).data["pose"] == {"a": 0}  # the whole drag at once
