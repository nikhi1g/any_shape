"""`stretch`: an uneven size on a shape whose own numbers cannot hold one, and what is measured of it."""
from math import pi

import pytest

from anyshape.core.measure import shape_props
from anyshape.direct import ops as O

from tests.test_direct_scale import run  # noqa: F401 - the CLI on a scratch project


BODIES = [
    ([{"op": "sphere", "d": 20, "pos": [0, 0, 10]}], 4 / 3 * pi * 1000, [-10, -10, 0, 10, 10, 20]),
    ([{"op": "cylinder", "d": 20, "h": 20}], pi * 2000, [-10, -10, 0, 10, 10, 20]),
    ([{"op": "cone", "d1": 20, "d2": 8, "h": 20}], pi * 20 / 3 * 156, [-10, -10, 0, 10, 10, 20]),
    ([{"op": "torus", "d1": 30, "d2": 8}], 2 * pi * pi * 15 * 16, [-19, -19, -4, 19, 19, 4]),
    ([{"op": "box", "size": [20, 20, 20]}, {"op": "cylinder", "d": 10, "h": 20, "hole": True}], 8000 - pi * 500,
     [-10, -10, 0, 10, 10, 20]),
    ([{"op": "cylinder", "d": 20, "h": 20, "rot": [0, 90, 0]}], pi * 2000, [0, -10, -10, 20, 10, 10]),
]


@pytest.mark.parametrize("body,volume,box", BODIES, ids=["sphere", "cylinder", "cone", "torus", "two", "turned"])
def test_a_stretch_is_exact_in_volume_and_size(body, volume, box):
    by, pos = [1.5, 1, 0.8], [3, 0, -2]
    p = shape_props(O.build([*body, {"op": "stretch", "by": by, "pos": pos}]))
    assert p["volume_mm3"] == pytest.approx(volume * 1.2, rel=2e-5)
    assert p["bbox"] == pytest.approx([box[i] * by[i % 3] + pos[i % 3] for i in range(6)], abs=1e-3)


def test_what_comes_after_a_stretch_is_not_stretched():
    ops = [{"op": "cylinder", "d": 20, "h": 10}, {"op": "stretch", "by": [2, 1, 1]},
           {"op": "hole", "size": "M5", "pos": [12, 0, 10]}]
    p = shape_props(O.build(ops))
    assert p["volume_mm3"] == pytest.approx(pi * 2000 - pi * 5.5**2 / 4 * 10, rel=1e-4)
    assert [h["size"] for h in O.drilled(ops)] == ["M5"] and O.drilled([ops[2], ops[1]]) == []


def test_the_verb_adds_edits_and_scales_a_stretch(run):  # noqa: F811
    for argv in ("shape new s", "shape add s sphere d=20 pos=0,0,10", "add / s shape:s"):
        assert run(*argv.split())[0] == 0
    code, rows, err = run("shape", "add", "s", "stretch", "by=1.5,1,1")
    assert code == 0, err
    i = next(k for k, o in run.ops("s").items() if o["op"] == "stretch")
    assert run("shape", "edit", "s", i, "by=1.5,2,1", "pos=1,0,0")[0] == 0
    assert run("shape", "scale", "s", "2")[0] == 0
    ops = run.ops("s")
    assert ops[i] == {"id": i, "op": "stretch", "by": [1.5, 2, 1], "pos": [2, 0, 0]}
    code, rows, err = run("shape", "show", "s")
    assert next(r for r in rows if r["_"] == "shape")["size"] == [60, 80, 40], rows
    code, _, err = run("shape", "edit", "s", i, "by=0,1,1")
    assert code == 2 and "3 numbers > 0" in err[0]
    code, _, err = run("shape", "code", "s")
    assert code == 0
