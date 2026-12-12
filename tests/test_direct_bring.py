"""`anyshape import`: a STEP or STL file from outside becomes a part of the project."""
import json

import pytest

from anyshape.context import Ctx
from anyshape.project import Project
from tests.test_direct_hands import bbox, box, cmd, data, design, ok, proj  # noqa: F401


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    """A 30 x 20 x 10 block drawn 100 mm off the origin, as STEP and STL, and a file that is neither."""
    from build123d import Box, Pos, export_step, export_stl
    d = tmp_path_factory.mktemp("maker")
    part = Pos(100, 0, 50) * Box(30, 20, 10)
    export_step(part, str(d / "TT Motor (v2).step"))
    export_stl(part, str(d / "block.stl"))
    (d / "broken.step").write_text("not a model")
    return d


def test_a_file_becomes_a_part_with_a_size_a_mass_and_an_export(proj, files):  # noqa: F811
    out = ok(proj, "import", str(files / "TT Motor (v2).step"))
    assert "imported shape=TT_Motor_v2 file=imports/TT_Motor_v2.step size=30,20,10" in out and "material=M" in out
    assert (proj.dir / "imports" / "TT_Motor_v2.step").read_bytes() == (files / "TT Motor (v2).step").read_bytes()
    assert bbox(design(proj), "TT_Motor_v2") == [-15, -10, 0, 15, 10, 10]  # wherever its maker drew it
    ok(proj, "shape", "set", "TT_Motor_v2", "material=PETG")
    assert design(proj).node("TT_Motor_v2").props["mass_g"] == pytest.approx(6 * 1.27, rel=0.03)  # 6 cm3 of PETG
    ok(proj, "export", "TT_Motor_v2", "--step")
    assert list((proj.dir / "out" / "step").glob("*.step"))
    out = ok(proj, "import", str(files / "block.stl"), "material=PLA")  # the second stands beside the first
    assert "file=imports/block.stl" in out and bbox(design(proj), "block")[0] >= 15
    ok(proj, "undo")
    assert "block" not in data(proj)["shapes"]


def test_an_imported_shape_stands_in_for_another_part(proj, files):  # noqa: F811
    box(proj, "stand", pos="5,6,7")
    ok(proj, "import", str(files / "block.stl"), "name=maker", "to=none")
    assert [c["name"] for c in data(proj)["add"][""]] == ["stand"]
    ok(proj, "swap", "stand", "shape:maker")
    assert bbox(design(proj), "stand") == [-10, -4, 7, 20, 16, 17]


def test_a_file_that_does_not_open_leaves_nothing_behind(proj, files):  # noqa: F811
    before = json.dumps(data(proj))
    for argv in ([str(files / "broken.step")], [str(files / "none.step")], [str(files)], [str(files / "block.stl"), "to=nowhere"]):
        code, _, err = cmd(proj, "import", *argv)
        assert code == 2 and "error" in err, argv
    assert json.dumps(data(proj)) == before and not list((proj.dir / "imports").glob("*"))
