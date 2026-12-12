"""render through the real evaluator: a project on disk, built by core, drawn by the command."""
from __future__ import annotations

import time

import numpy as np
import pytest

pytest.importorskip("build123d")
pytest.importorskip("vtkmodules")
core = pytest.importorskip("anyshape.core")
if not hasattr(core, "build"):
    pytest.skip("anyshape.core.build has not landed", allow_module_level=True)

from anyshape import render as R  # noqa: E402
from anyshape.context import Ctx  # noqa: E402
from anyshape.project import Project  # noqa: E402
from anyshape.render import engine as E  # noqa: E402

DESIGN = '''
from anyshape import Assembly, P, assembly, part, revolute


@part(material="PETG", process="fdm")
def base(diameter=P(160.0, 100, 300, "mm"), thickness=12.0):
    from build123d import Cylinder, Pos
    return Cylinder(diameter / 2, thickness), {"socket": Pos(0, 0, thickness / 2)}


@part(material="PETG", process="fdm", color="#57ab5a")
def post(height=320.0):
    from build123d import Cylinder, Pos
    return Cylinder(12, height), {"foot": Pos(0, 0, -height / 2), "top": Pos(0, 0, height / 2)}


@part(material="PETG", process="fdm")
def arm(length=120.0):
    from build123d import Box, Pos
    return Box(length, 16, 10), {"pivot": Pos(-length / 2 + 8, 0, 0)}


@assembly
def main(height=320.0, n_arms=4):
    a = Assembly()
    b = a.add("base", base())
    p = a.add("post", post(height=height), at=b["socket"], port="foot")
    for i in range(n_arms):
        a.add(f"arm{i}", arm(), at=p["top"], port="pivot", joint=revolute(value=360.0 / n_arms * i - 135))
    return a
'''


@pytest.fixture
def project(tmp_path):
    (tmp_path / "design.py").write_text(DESIGN)
    pr = Project(tmp_path, {"name": "holder", "root": "design:main"})
    pr.save()
    return tmp_path


def _run(project, *argv):
    from anyshape.commands import render as cmd
    out, err = [], []
    ctx = Ctx(None, str(project), out=out.append, err=err.append)
    return cmd.run(list(argv), ctx), out, err


def test_command_on_a_built_design(project):
    code, out, err = _run(project, "--view", "sheet,top", "--labels")
    assert code == 0, err
    assert out[:2] == ["render file=out/renders/holder-sheet.png px=1400x1000",
                       "render file=out/renders/holder-top.png px=1400x1000"]
    top = (project / "out/renders/holder-top.png")
    from PIL import Image
    img = np.asarray(Image.open(top).convert("RGB")).astype(int)
    assert (np.abs(img - np.array(E.BG)).sum(-1) > 30).mean() > 0.1


def test_subtree_render_names_the_file_by_path(project):
    code, out, err = _run(project, "post", "--view", "front", "--size", "300x400")
    assert code == 0, err
    assert out[0] == "render file=out/renders/holder-post-front.png px=300x400"


def test_instances_of_one_part_share_a_mesh(project):
    d = core.build(Project.load(project))
    items = E.scene(d)
    arms = [i for i in items if i["node"].path.startswith("arm")]
    assert len(arms) == 4 and len({id(i["mesh"]) for i in arms}) == 1
    # Each arm sits where its world frame puts it: the four do not all coincide.
    centres = {tuple(np.round((i["lo"] + i["hi"]) / 2, 1)) for i in arms}
    assert len(centres) == 4


def test_fifty_part_design_under_two_seconds(project, tmp_path):
    pr = Project.load(project)
    pr.data["set"] = {".n_arms": 48}
    d = core.build(pr)
    assert len(d.leaves()) == 50
    for n in d.leaves():
        d.mesh(n)  # as the daemon holds them; tessellation is geom's to time
    t = time.perf_counter()
    R.render(d, out=tmp_path)  # window, four views, outlines and the file
    assert time.perf_counter() - t < 2.0


def test_thumbnails_of_children(project, tmp_path):
    d = core.build(Project.load(project))
    files = R.thumbnails(d, children=True, out=tmp_path)
    assert [f.name for f in files] == ["holder-base.png", "holder-post.png"] + [f"holder-arm{i}.png" for i in range(4)]
    a, b = files[2], files[3]
    assert R.diff(a, b)["changed"] > 0.001  # each arm drawn where it sits, so two arms differ


def test_command_child_thumbnails(project):
    code, out, err = _run(project, "--thumbs", "--children")
    assert code == 0, err
    assert out[0] == "render file=out/renders/thumbs/holder-base.png px=160x120" and len(out) == 7
