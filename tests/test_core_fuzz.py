"""core: a damaged project file is findings, never an exception (docs/design.md section 3).

Random opinions of every type at real and made-up paths, seeded so a failure repeats.
"""
from __future__ import annotations

import random

from anyshape.core import build
from anyshape.core.cache import Provider
from anyshape.project import Project

SRC = '''
from anyshape import Assembly, P, assembly, ball, buy, part, revolute, slider


@part(material="PETG", process="fdm")
def block(w=P(20.0, 5, 100, "mm"), n=P(2, 1, 6), tag=P("a", choices=("a", "b"))):
    from build123d import Box
    return Box(w, w, 5 * n), {"top": __import__("build123d").Pos(0, 0, 5 * n)}


@assembly
def arm(reach=40.0, on=True):
    a = Assembly()
    b = a.add("base", block())
    a.add("link", block(w=10), at=b["top"], joint=revolute(-90, 90))
    a.add("slide", block(w=8), at=(50, 0, 0), joint=slider(0, 30))
    a.add("wrist", block(w=6), at=(0, 50, 0), joint=ball(-45, 45))
    if on:
        a.add("bolt", buy("m3_shcs", length=12))
    return a


@assembly
def main(height=10.0):
    a = Assembly()
    a.add("left", arm())
    a.add("right", arm(reach=60), at=(0, 200, 0))
    return a
'''

PATHS = ["", "left", "left/base", "left/link", "left/slide", "left/wrist", "left/bolt", "right/link",
         "nowhere", "left/nowhere/deeper", "/", "//", "left/", " left"]
PARAMS = ["w", "n", "tag", "reach", "on", "height", "nope", "", "."]


def junk(rng: random.Random, depth: int = 0):
    kinds = [None, True, 0, -1, 1e308, float("nan"), "", "x", "12", "1,2,3", [], [1, 2], [1, 2, 3],
             ["a", None, 3], {}, {"pos": [1, 2, 3]}, {"pos": "x", "rot": [1]}]
    v = rng.choice(kinds)
    if depth < 2 and rng.random() < 0.2:
        v = {rng.choice(["pos", "rot", "name", "use", "params", "qty", "ops"]): junk(rng, depth + 1) for _ in range(3)}
    return v


def opinions(rng: random.Random) -> dict:
    data: dict = {}
    for _ in range(rng.randint(0, 3)):
        data.setdefault("set", {})[f"{rng.choice(PATHS)}.{rng.choice(PARAMS)}"] = junk(rng)
    for field in ("swap", "pose", "place"):
        for _ in range(rng.randint(0, 2)):
            data.setdefault(field, {})[rng.choice(PATHS)] = junk(rng) if rng.random() < 0.7 else rng.choice(
                ["design:block", "design:arm", "design:main", "design:nope", "shape:none", "608ZZ", "m3_shcs"])
    if rng.random() < 0.3:
        data["add"] = {rng.choice(PATHS): [junk(rng), {"name": "x", "use": rng.choice(["design:block", "shape:s", "zzz"])}]}
    if rng.random() < 0.3:
        data["shapes"] = {"s": rng.choice([junk(rng), {"ops": [junk(rng)]}, {"ops": junk(rng)}])}
    if rng.random() < 0.1:
        data[rng.choice(["set", "swap", "pose", "place", "add", "shapes"])] = junk(rng)  # a field of the wrong type
    return data


def test_random_damaged_opinions_never_raise(make_project):
    base = make_project({"design.py": SRC}, root="design:main")
    provider = Provider(base.state / "cache")
    rng = random.Random(20261212)
    seen = set()
    for i in range(150):
        data = opinions(rng)
        p = Project(base.dir, {**base.data, **data})
        try:
            d = build(p, provider)
        except Exception as e:  # noqa: BLE001
            raise AssertionError(f"case {i}: {data!r} raised {type(e).__name__}: {e}") from e
        assert d.root is not None and d.rev
        seen.update(f.code for f in d.findings)
    assert {"params.stale", "pose.stale", "swap.stale"} <= seen  # the fuzz reached the opinion checks


def test_a_field_of_the_wrong_type_is_a_finding(make_project):
    p = make_project({"design.py": SRC}, root="design:main", add="12", set=[1, 2])
    d = build(p)
    bad = sorted(f.msg.split()[0] for f in d.findings if f.code == "project.invalid")
    assert bad == ["add", "set"] and d.node("left/link").joint is not None
