"""core: NaN and infinity never enter a design: they pass every range test, are not JSON, and can
hang the kernel (review R8)."""
from __future__ import annotations

import json

import pytest

from anyshape.core import build

SRC = '''
from anyshape import Assembly, P, assembly, ball, part, revolute


@part
def block(w=P(20.0, 5, 100, "mm"), h=10.0):
    from build123d import Box
    return Box(w, w, h)


@assembly
def main():
    a = Assembly()
    a.add("base", block())
    a.add("arm", block(w=8), at=(0, 0, 10), joint=revolute(-45, 45))
    a.add("wrist", block(w=6), at=(0, 0, 30), joint=ball(-30, 30))
    return a
'''


@pytest.fixture
def proj(make_project):
    return make_project({"design.py": SRC}, root="design:main")


@pytest.mark.parametrize("v", ["nan", "NaN", "inf", "-Infinity", "1e999"])
def test_set_and_pose_refuse_numbers_that_are_not_finite(proj, run, v):
    before = proj.file.read_text()
    assert run(proj, "set", f"base.w={v}")[0] == 2
    assert run(proj, "set", f"base.h={v}")[0] == 2  # unbounded too
    assert run(proj, "pose", f"arm={v}")[0] == 2
    assert run(proj, "pose", f"wrist=0,{v},0")[0] == 2
    assert proj.file.read_text() == before


def test_not_finite_values_already_on_disk_are_findings(make_project):
    p = make_project({"design.py": SRC}, root="design:main")
    p.file.write_text(json.dumps({"name": "demo", "root": "design:main", "set": {"base.h": float("nan")},
                                  "pose": {"arm": float("inf"), "wrist": [0, float("nan"), 0]},
                                  "place": {"base": {"pos": [float("nan"), 0, 0]}}}))
    from anyshape.project import Project
    d = build(Project.load(p.dir))
    codes = sorted(f.code for f in d.findings if f.severity != "info")
    assert codes == ["params.invalid", "place.invalid", "pose.invalid", "pose.invalid"]
    assert d.node("base").params["h"] == 10 and d.node("arm").joint["value"] == 0


def test_save_refuses_a_number_that_is_not_json(proj):
    before = proj.file.read_text()
    proj.data["set"] = {"base.w": float("nan")}
    with pytest.raises(ValueError, match="not finite"):
        proj.save()
    assert proj.file.read_text() == before
