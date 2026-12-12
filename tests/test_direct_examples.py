"""Direct modeling driven through the commands on the examples: a hand build matches the code."""
import shutil
from pathlib import Path

import pytest

from anyshape.context import Ctx
from anyshape.project import Project

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def run(d, verb, *argv):
    out, err = [], []
    mod = __import__(f"anyshape.commands.{verb}", fromlist=["run"])
    code = mod.run(list(argv), Ctx(project_dir=str(d), out=out.append, err=err.append))
    return code, "\n".join(out), "\n".join(err)


@pytest.mark.skipif(not (EXAMPLES / "doorstop").is_dir(), reason="examples/doorstop has not landed")
def test_doorstop_by_hand_equals_the_code(tmp_path):
    d = tmp_path / "doorstop"
    shutil.copytree(EXAMPLES / "doorstop", d, ignore=shutil.ignore_patterns("out", ".anyshape"))
    steps = [
        ("new", "stop", "--material", "TPU95A", "--process", "fdm"),
        ("add", "stop", "extrude", "plane=XZ", "h=20", "both=true",
         'profile=[{"shape": "polygon", "points": [[-60, 0], [60, 0], [60, 25], [-60, 2]]}]'),
        ("add", "stop", "fillet", "r=3", "edges=vertical"),
        ("add", "stop", "cylinder", "d=10", "h=75", "pos=49,0,-37.5", "hole=true"),
        ("port", "stop", "tip", "pos=-60,0,2"),
    ]
    for s in steps:
        c, out, err = run(d, "shape", *s)
        assert c == 0, (s, out, err)
    from anyshape.core import build
    p = Project.load(d)
    design = build(p)
    code_body = design.shape(design.root)
    from anyshape.direct import ops
    hand = ops.build(p.data["shapes"]["stop"]["ops"], d, [])
    assert hand.volume == pytest.approx(code_body.volume, rel=1e-6)
    bb_h, bb_c = hand.bounding_box(), code_body.bounding_box()
    assert (bb_h.min.X, bb_h.max.Z, bb_h.min.Y) == pytest.approx((bb_c.min.X, bb_c.max.Z, bb_c.min.Y))
    c, src, _ = run(d, "shape", "code", "stop")
    assert c == 0 and "def stop(diameter=P(10, " in src and "'tip': Pos(-60, 0, 2)" in src
