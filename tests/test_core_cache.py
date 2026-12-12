"""core: shape keys, the bounded provider, the disk cache of BREP, props and ASM1 meshes, rev."""
from __future__ import annotations

import sys
import types

import pytest

from anyshape.core import build
from anyshape.core.cache import Provider

SRC = '''
from anyshape import Assembly, assembly, part

@part
def peg(d=6.0, h=20.0):
    from build123d import Cylinder, Pos
    return Cylinder(d / 2, h), {"tip": Pos(0, 0, h / 2)}

@part
def plate(t=4.0):
    from build123d import Box
    return Box(60, 40, t)

@assembly
def main(n=3):
    a = Assembly()
    a.add("plate", plate())
    for i in range(n):
        a.add(f"peg{i}", peg(), at=(i * 15, 0, 0))
    return a
'''


@pytest.fixture
def proj(make_project):
    return make_project({"design.py": SRC}, root="design:main")


def box(n):
    from build123d import Box
    return Box(n, n, n)


def test_disk_cache_serves_a_new_process(proj):
    d1 = build(proj, Provider(proj.dir / ".anyshape" / "cache"))
    assert [b["path"] for b in d1.stats["built"]] == ["plate", "peg0"]  # three pegs, one shape
    fresh = Provider(proj.dir / ".anyshape" / "cache")  # as a new process would
    d2 = build(proj, fresh)
    assert d2.stats["built"] == [] and fresh.loads == 2
    assert d2.node("peg2").ports["tip"] == d1.node("peg2").ports["tip"]
    assert d2.shape("peg1").volume == pytest.approx(d1.shape("peg1").volume)
    assert d2.rev == d1.rev


def test_memory_bounds_by_count_and_bytes():
    p = Provider(None, max_items=2)
    for k in "abc":
        p.put(k, box(1), {})
    assert list(p._mem) == ["b", "c"] and p.get("a") is None
    p = Provider(None, max_bytes=5000)  # a box is about 12 KB by the estimate: one fits
    p.put("a", box(1), {})
    p.put("b", box(2), {})
    assert list(p._mem) == ["b"]


def test_disk_bound_prunes_oldest(tmp_path):
    p = Provider(tmp_path / "c", disk_bytes=10_000)
    for i in range(6):
        p.put(f"k{i}", box(i + 1), {})
    assert p.prune() > 0
    left = sum(f.stat().st_size for f in (tmp_path / "c").rglob("*") if f.is_file())
    assert left <= 10_000 * 0.8


def test_mesh_and_props_are_computed_once_per_key(proj, monkeypatch):
    calls = []

    def shape_props(shape):
        calls.append(1)
        return {"volume_mm3": shape.volume, "faces": len(shape.faces())}

    monkeypatch.setitem(sys.modules, "anyshape.core.measure",
                        types.SimpleNamespace(shape_props=shape_props, fill=lambda d: None))
    p = Provider(proj.dir / ".anyshape" / "cache")
    d = build(proj, p)
    k = d.node("peg0").shape_key
    assert d.node("peg2").shape_key == k
    assert p.props(k) == p.props(k) and len(calls) == 1
    assert Provider(proj.dir / ".anyshape" / "cache").props(k)["faces"] == 3 and len(calls) == 1
    m = d.mesh("peg1")
    assert d.mesh("peg0") is m and m.nt > 0
    assert p.mesh_bytes(k)[:4] == b"ASM1"


def test_rev_follows_what_a_reader_sees(proj):
    p = Provider(None)
    r1 = build(proj, p).rev
    assert build(proj, p).rev == r1
    proj.data["set"] = {"peg1.h": 30}
    r2 = build(proj, p).rev
    assert r2 != r1


def test_parameter_change_rebuilds_only_that_part(proj):
    p = Provider(None)
    build(proj, p)
    proj.data["set"] = {"plate.t": 5}
    d = build(proj, p)
    assert [b["path"] for b in d.stats["built"]] == ["plate"]
    proj.data["set"] = {"peg1.h": 25}
    d = build(proj, p)
    assert [b["path"] for b in d.stats["built"]] == ["peg1"]


def test_keys_are_stable_for_closures_over_functions(make_project):
    src = ('from anyshape import part\n\ndef helper(x):\n    return x * 2\n\n'
           'def make(k):\n    g = helper\n    @part\n    def cube(s=5.0):\n        from build123d import Box\n'
           '        return Box(g(s) * k, s, s)\n    return cube\n\nmain = make(3)\n')
    proj = make_project({"design.py": src}, root="design:main")
    p = Provider(None)
    d1 = build(proj, p)
    k1 = d1.node("").shape_key
    cells = [c.cell_contents for c in d1.definitions[""].fn.__closure__]
    assert any(callable(c) for c in cells)  # the part closes over a function
    d2 = build(proj, p)
    assert d2.node("").shape_key == k1 and d2.stats["built"] == []
