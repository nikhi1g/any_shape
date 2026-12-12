"""Properties: clash and clearance depend only on the parts and their relative placement, so moving
and turning the whole design changes nothing; and a pair's overlap is the same whichever comes first."""
import random
import re

import pytest

bd = pytest.importorskip("build123d")

from anyshape import check  # noqa: E402
from anyshape.api import revolute  # noqa: E402
from anyshape.core.frames import mul, rot_x, rot_y, rot_z, translate  # noqa: E402
from anyshape.model import Design  # noqa: E402

PAIR = re.compile(r"^(\S+) and (\S+) overlap: ([\d.]+) mm3, ([\d.]+) mm thick")


def scene(seed: int, n: int = 9):
    """Random boxes and cylinders packed in a 35 mm cube, a third of them on their own hinge."""
    rng = random.Random(seed)
    parts = []
    for i in range(n):
        if rng.random() < 0.5:
            s = bd.Box(rng.uniform(5, 20), rng.uniform(5, 20), rng.uniform(5, 20))
        else:
            s = bd.Cylinder(rng.uniform(3, 10), rng.uniform(5, 25))
        at = (rng.uniform(0, 35), rng.uniform(0, 35), rng.uniform(0, 35))
        parts.append((f"p{i}", s.moved(bd.Location(at)), i % 3 == 0))
    return parts


def design(parts, world):
    d = {}
    for name, shape, hinged in parts:
        extra = {"world": world}
        if hinged:
            extra["joint"] = revolute(-90, 90).to_dict()
        d[name] = (shape, extra)
    return Design.of(d)


def summary(fs):
    clashes = sorted((tuple(sorted(m.group(1, 2))), round(float(m.group(3)), 1), round(float(m.group(4)), 2))
                     for f in fs if f.code == "clash.overlap" and (m := PAIR.match(f.msg)))
    tight = sorted((f.path, round(f.value, 4)) for f in fs if f.code == "clearance.tight")
    least = [round(f.value, 4) for f in fs if f.code == "clearance.min" and f.value is not None]
    return clashes, tight, least


@pytest.mark.parametrize("seed", range(4))
def test_moving_the_whole_design_changes_nothing(seed):
    parts = scene(seed)
    here = summary(check.run(design(parts, translate()), only="clash,clearance"))
    rng = random.Random(100 + seed)
    t = mul(translate(*(rng.uniform(-500, 500) for _ in range(3))), rot_z(rng.uniform(0, 360)),
            rot_y(rng.uniform(0, 360)), rot_x(rng.uniform(0, 360)))
    there = summary(check.run(design(parts, t), only="clash,clearance"))
    assert here[0], "the scene should hold at least one overlap"
    assert here == there


def test_overlap_is_symmetric():
    from anyshape.check import geo
    parts = scene(7, 6)
    d = design(parts, translate())
    nodes = geo.solids(d)
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            ab = geo.overlap(d, nodes[i], nodes[j], {})
            ba = geo.overlap(d, nodes[j], nodes[i], {})
            assert ab == pytest.approx(ba, rel=1e-6, abs=1e-6)
            dab, dba = geo.distance(d, nodes[i], nodes[j], {}), geo.distance(d, nodes[j], nodes[i], {})
            assert dab == pytest.approx(dba, abs=1e-6)
