"""pose --preview: evaluates the pose and emits the scene, writes neither anyshape.json nor an undo step."""
from __future__ import annotations

import json

import pytest

from anyshape.context import Ctx, HeadlessHost
from test_core_commands import SRC

pytest.importorskip("anyshape.core")


class Seen(HeadlessHost):
    def __init__(self):
        super().__init__()
        self.events = []

    def emit(self, event, data):
        self.events.append((event, data))


def pose(host, p, *argv):
    from anyshape.commands import pose as verb
    out, err = [], []
    code = verb.run(list(argv), Ctx(host, str(p.dir), False, out.append, err.append))
    return code, out, err


def steps(p):
    d = p.state / "history" / "undo"
    return len(list(d.glob("*.json"))) if d.exists() else 0


def test_preview_saves_nothing_and_emits_the_scene(make_project):
    p = make_project({"design.py": SRC}, root="design:main")
    before, n = p.file.read_bytes(), steps(p)
    host = Seen()
    code, out, err = pose(host, p, "arm=30", "--preview")
    assert code == 0, err
    assert out[0].startswith("pose path=arm value=30")
    assert p.file.read_bytes() == before and steps(p) == n
    assert host.events and host.events[-1][0] == "scene" and host.events[-1][1]["preview"] is True


def test_a_pose_after_previews_saves_one_step(make_project):
    p = make_project({"design.py": SRC}, root="design:main")
    n = steps(p)
    host = Seen()
    for v in (10, 20, 60):
        assert pose(host, p, f"arm={v}", "--preview")[0] == 0
    code, out, _ = pose(host, p, "arm=40")
    assert code == 0 and json.loads(p.file.read_text())["pose"] == {"arm": 40.0}
    assert steps(p) == n + 1
    assert host.events[-1] == ("scene", {"rev": host.events[-1][1]["rev"]})


def test_preview_clamps_like_a_pose(make_project):
    p = make_project({"design.py": SRC}, root="design:main")
    code, out, _ = pose(Seen(), p, "arm=60", "--preview")
    assert code == 0 and "value=45" in out[0] and "clamped=true" in out[0]
    assert "pose" not in json.loads(p.file.read_text()) or json.loads(p.file.read_text())["pose"] == {}


def test_p_rev3_reset_with_preview_saves_nothing(make_project):
    p = make_project({"design.py": SRC}, root="design:main")
    assert pose(Seen(), p, "arm=30")[0] == 0
    before, n = p.file.read_bytes(), steps(p)
    host = Seen()
    code, out, err = pose(host, p, "--reset", "--preview")  # saved the reset and an undo step before
    assert code == 0, err
    assert "reset=true" in out[0]
    assert p.file.read_bytes() == before and steps(p) == n
    assert host.events[-1][1]["preview"] is True
