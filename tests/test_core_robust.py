"""core: a damaged project file or a runaway design is a finding, never a crash."""
from __future__ import annotations

from anyshape.core import build
from anyshape.core import frames as F

SRC = '''
from anyshape import Assembly, Joint, assembly, part, revolute


@part
def cube(s=10.0):
    from build123d import Box
    return Box(s, s, s)


@assembly
def loop(k=1.0):
    "Contains itself with the same values: endless."
    a = Assembly()
    a.add("a", loop(k=k))
    a.add("b", loop(k=k))
    return a


@assembly
def branch(depth=3):
    "Recursion that ends: legitimate."
    a = Assembly()
    a.add("leaf", cube(s=depth + 1))
    if depth > 0:
        a.add("l", branch(depth=depth - 1), at=(0, 0, 20))
        a.add("r", branch(depth=depth - 1), at=(20, 0, 0))
    return a


@assembly
def main():
    a = Assembly()
    a.add("c", cube(), joint=Joint("revolute", None, 30))
    a.add("tree", branch())
    a.add("bad", loop())
    return a
'''


def test_damaged_opinions_and_runaway_recursion(make_project):
    proj = make_project({"design.py": SRC}, root="design:main",
                        pose={"c": "fast"}, place={"tree": {"pos": [1, 2]}, "c": "up"},
                        add={"tree": [{"name": "x", "use": "design:cube", "rot": [1]}, "junk",
                                      {"name": "y", "use": "design:cube", "pos": [5, 0, 0]}]})
    d = build(proj)
    got = {(f.code, f.path) for f in d.findings}
    assert ("pose.invalid", "c") in got
    assert ("place.invalid", "tree") in got and ("place.invalid", "c") in got
    assert sum(1 for f in d.findings if f.code == "add.invalid") == 2
    assert F.close(d.node("tree/y").local, F.translate(5, 0, 0))
    assert ("build.cycle", "bad/a") in got and ("build.cycle", "bad/b") in got
    leaves = [n for n in d.walk("tree") if n.name == "leaf"]
    assert len(leaves) == 1 + 2 + 4 + 8  # depth 3 to 0
    assert len({n.shape_key for n in leaves}) == 4  # one shape per depth


def test_one_sided_limit_clamps(make_project):
    proj = make_project({"design.py": SRC}, root="design:main", pose={"c": 50})
    d = build(proj)
    (f,) = [f for f in d.findings if f.code == "joint.limit"]
    assert f.limit == 30 and "[, 30]" in f.msg


def test_place_rotation_matches_direct_modeling():
    """`place` and `add` rotate exactly as the direct-modeling interpreter does (R = Rx * Ry * Rz)."""
    from anyshape.core.evaluate import euler_xyz
    from anyshape.direct.ops import rotation_matrix
    for rot in ([30, 0, 0], [0, 45, 0], [0, 0, 60], [10, 20, 30], [-90, 15, 120]):
        m, r = euler_xyz(rot), rotation_matrix(rot)
        assert F.close([m[i * 4 + j] for i in range(3) for j in range(3)], [x for row in r for x in row], 1e-12)


def test_unreadable_source_is_a_finding(make_project):
    proj = make_project({"design.py": "from anyshape import part\n\n@part\ndef cube(k=2.0):\n"
                                      "    from build123d import Box\n    return Box(k, k, k)\n"}, root="design:cube")
    (proj.dir / "notes.py").write_bytes(b"x = '\xff\xfe'\n")
    d = build(proj)
    (f,) = [f for f in d.findings if f.severity == "error"]
    assert f.code == "build.error" and f.msg.startswith("notes.py: cannot read it") and d.node("").shape_key
