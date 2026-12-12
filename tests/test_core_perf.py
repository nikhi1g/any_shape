"""core, measured: identical parts share one shape, a warm tree is fast, a change rebuilds only
what changed, and rebuilding does not grow the process."""
from __future__ import annotations

import gc
import os
import subprocess
import time

import pytest

from anyshape.core import build
from anyshape.core.cache import Provider

CHAIN = '''
from anyshape import Assembly, P, assembly, part, revolute


@part(material="PLA", process="fdm")
def link(length=P(30.0, 10, 100, "mm")):
    from build123d import Box, Pos, Align
    return Box(length, 8, 4, align=(Align.MIN, Align.CENTER, Align.MIN)), {"end": Pos(length, 0, 0)}


@part
def gripper(span=20.0):
    from build123d import Box
    return Box(span, 10, 10)


@assembly
def main(n=400):
    a = Assembly()
    prev = a.add("l0", link())
    for i in range(1, n):
        prev = a.add(f"l{i}", link(), at=prev["end"], joint=revolute(-30, 30, value=0.5))
    a.add("grip", gripper(), at=prev["end"])
    return a
'''


def rss_kb() -> int:
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True)
    return int(out.stdout.strip())


@pytest.fixture
def chain(make_project):
    return make_project({"design.py": CHAIN}, root="design:main")


def test_400_instances_build_one_shape(chain):
    t0 = time.perf_counter()
    d = build(chain, Provider(None))
    cold = time.perf_counter() - t0
    links = [n for n in d.leaves() if n.definition == "design:link"]
    assert len(links) == 400 and len({n.shape_key for n in links}) == 1
    assert [b["path"] for b in d.stats["built"]] == ["l0", "grip"]
    # the last link sits at the end of the whole chain: 399 joints of 0.5 degrees each
    assert d.node("l399").joint["value"] == 0.5
    assert cold < 5.0, f"cold build of 401 parts took {cold:.2f} s"


def test_warm_tree_under_50_ms(chain, run):
    code, out, err = run(chain, "tree")  # cold: builds
    assert code == 0 and len(out) == 402, err
    best = min(_timed(run, chain) for _ in range(5))
    assert best < 0.050, f"warm tree took {best * 1000:.1f} ms"


def _timed(run, proj) -> float:
    t0 = time.perf_counter()
    code, out, _ = run(proj, "tree")
    assert code == 0 and len(out) == 402
    return time.perf_counter() - t0


def test_parameter_change_rebuilds_only_its_part(chain):
    p = Provider(None)
    build(chain, p)
    chain.data["set"] = {"grip.span": 30}
    t0 = time.perf_counter()
    d = build(chain, p)
    warm = time.perf_counter() - t0
    assert [b["path"] for b in d.stats["built"]] == ["grip"]
    chain.data["set"] = {"l7.length": 40}
    d = build(chain, p)
    assert [b["path"] for b in d.stats["built"]] == ["l7"]
    assert len({n.shape_key for n in d.leaves()}) == 3
    assert warm < 2.0, f"a one-part change on 401 parts took {warm:.2f} s"


def test_200_rebuilds_keep_memory_flat(chain):
    p = Provider(chain.dir / ".anyshape" / "cache")
    spans = (20.0, 22.0, 24.0, 26.0)

    def rebuild(i):
        chain.data["set"] = {"grip.span": spans[i % len(spans)], ".n": 50}
        return build(chain, p)

    for i in range(20):  # warm up: every span built once, allocator pools settled
        rebuild(i)
    gc.collect()
    before = rss_kb()
    for i in range(200):
        d = rebuild(i)
    del d
    gc.collect()
    after = rss_kb()
    assert after <= before * 1.10, f"resident memory grew from {before} KB to {after} KB over 200 rebuilds"


def test_stamp_ignores_generated_folders(make_project):
    """`stamp` runs on every command: a big cache or out/ must not slow it or change it."""
    proj = make_project({"design.py": CHAIN, "helpers/util.py": "X = 1\n"}, root="design:main")
    before = proj.stamp()
    for d in (".anyshape/cache/shapes", "out/step", ".venv/lib", "__pycache__"):
        (proj.dir / d).mkdir(parents=True, exist_ok=True)
    for i in range(3000):
        (proj.dir / ".anyshape" / "cache" / "shapes" / f"k{i}.brep").write_text("x")
    (proj.dir / ".venv" / "lib" / "site.py").write_text("x = 1\n")
    (proj.dir / "out" / "step" / "gen.py").write_text("x = 1\n")
    assert [p.name for p in proj.sources()] == ["design.py", "util.py"]
    t0 = time.perf_counter()
    for _ in range(20):
        assert proj.stamp()[1:] == before[1:]
    assert (time.perf_counter() - t0) / 20 < 0.005


def test_stamp_follows_imported_files(make_project):
    proj = make_project({"design.py": "x = 1\n"}, root="scene",
                        shapes={"bracket": {"ops": [{"id": "a1", "op": "import", "file": "parts/bracket.stl"}]}})
    (proj.dir / "parts").mkdir()
    (proj.dir / "parts" / "bracket.stl").write_text("solid a\nendsolid a\n")
    before = proj.stamp()
    (proj.dir / "parts" / "bracket.stl").write_text("solid b\nfacet\nendsolid b\n")
    assert proj.stamp() != before
