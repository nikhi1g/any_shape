"""core: diff between configs and saved revisions."""
from __future__ import annotations

import pytest

SRC = '''
from anyshape import Assembly, P, assembly, part, revolute


@part(material="PETG", process="fdm")
def block(w=P(20.0, 5, 100, "mm")):
    from build123d import Box, Pos, Align
    return Box(w, w, 10, align=(Align.CENTER, Align.CENTER, Align.MIN)), {"top": Pos(0, 0, 10)}


@part(material="PETG")
def knob(d=12.0):
    from build123d import Cylinder
    return Cylinder(d / 2, 8)


@assembly
def main():
    a = Assembly()
    b = a.add("base", block())
    a.add("arm", block(w=8), at=b["top"], joint=revolute(-45, 45))
    a.add("lid", block(w=6), at=(50, 0, 0))
    return a
'''


@pytest.fixture
def proj(make_project):
    return make_project({"design.py": SRC}, root="design:main")


def test_diff_a_config_and_a_saved_revision(proj, run, parse):
    run(proj, "set", "base.w=30")
    run(proj, "config", "save", "wide")
    run(proj, "unset", "base.w")
    run(proj, "pose", "arm=10")
    code, out, err = run(proj, "diff", "wide")
    assert code == 0, err
    rows = parse(out)
    assert [(r["_"], r.get("path"), r.get("a"), r.get("b")) for r in rows[:2]] == [
        ("param", "base", "30", "20"), ("pose", "arm", "0", "10")]
    assert rows[2]["_"] == "mass_g" and float(rows[2]["a"]) > float(rows[2]["b"])
    assert rows[-1] == {"_": "diff", "a": "wide", "b": "now", "changes": "2"}
    code, out, _ = run(proj, "diff", "@1")  # before the pose
    assert [r["_"] for r in parse(out)] == ["pose", "diff"]


def test_diff_names_a_swap_and_a_move_once(proj, run, parse):
    from anyshape.project import Project
    run(proj, "swap", "arm", "design:knob")
    now = Project.load(proj.dir)
    now.data["place"] = {"lid": {"pos": [0, 30, 0]}}
    now.save()
    code, out, _ = run(proj, "diff", "@2")  # before the swap and the move
    rows = parse(out)
    assert ("node", "arm", "design:block", "design:knob") in [(r["_"], r.get("path"), r.get("a"), r.get("b")) for r in rows]
    assert [r["path"] for r in rows if r["_"] == "moved"] == ["lid"]


def test_diff_says_what_variants_there_are(proj, run):
    code, _, err = run(proj, "diff", "nope")
    assert code == 1 and "no config 'nope'" in err[0]
    code, _, err = run(proj, "diff", "@99")
    assert code == 1 and "saves back are kept" in err[0]
