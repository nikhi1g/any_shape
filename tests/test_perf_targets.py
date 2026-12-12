"""Speed targets, measured headless and in-process on real examples. Each asserts within 3x of its
target so a busy machine does not fail it; the table printed with -s is what docs/review/speed.md
records. Targets: warm tree and show 50 ms (docs/design.md section 8); the rest are the bounds
named next to each row (none of them is in section 8)."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest

from anyshape.core import build
from anyshape.core.cache import Provider

EX = Path(__file__).resolve().parents[1] / "examples"
SLACK = 3.0
ROWS: list[tuple[str, float, float]] = []

MANY = '''
from anyshape import Assembly, part, assembly


@part(material="PLA", process="fdm")
def peg(d=6.0):
    from build123d import Cylinder
    return Cylinder(d / 2, 20)


@assembly
def main(n=200):
    from build123d import Pos
    a = Assembly()
    for i in range(n):
        a.add(f"p{i}", peg(), at=Pos(10 * i, 0, 0))
    return a
'''


def _copy(tmp_path, name, **set_):
    from anyshape.project import Project
    dst = tmp_path / name
    shutil.copytree(EX / name, dst, ignore=shutil.ignore_patterns("out", "__pycache__"))
    if set_:
        j = dst / "anyshape.json"
        data = json.loads(j.read_text())
        data["set"].update(set_)
        j.write_text(json.dumps(data, indent=2))
    return Project.load(dst)


def _best(fn, n=5):
    best = float("inf")
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best


def _record(what, seconds, target):
    ROWS.append((what, seconds, target))
    assert seconds < SLACK * target, f"{what}: {seconds * 1000:.0f} ms, target {target * 1000:.0f} ms"


@pytest.fixture(scope="module", autouse=True)
def table():
    yield
    print("\n| measure | ms | target ms |\n|---|---:|---:|")
    for what, s, t in ROWS:
        print(f"| {what} | {s * 1000:.1f} | {t * 1000:.0f} |")


def test_warm_tree_and_show_parking_drone(tmp_path, run):
    p = _copy(tmp_path, "parking_drone")
    code, out, err = run(p, "tree")
    assert code == 0, err
    d = build(p, Provider(None))
    path = d.leaves()[0].path

    def tree():
        assert run(p, "tree")[0] == 0

    def show():
        assert run(p, "show", path)[0] == 0
    _record("warm tree, parking_drone", _best(tree), 0.050)
    _record("warm show, parking_drone", _best(show), 0.050)


def test_cold_build_doorstop(tmp_path):
    p = _copy(tmp_path, "doorstop")
    t0 = time.perf_counter()
    build(p, Provider(None))
    _record("cold build, doorstop", time.perf_counter() - t0, 2.0)


def test_build_arm_chain_400_joints(tmp_path):
    p = _copy(tmp_path, "arm_chain", **{".dof": 400})
    t0 = time.perf_counter()
    d = build(p, Provider(None))
    s = time.perf_counter() - t0
    assert len([n for n in d.root.children if n.name.startswith("j")]) >= 400
    _record("cold build, arm_chain 400 joints", s, 5.0)


def test_200_instances_share_one_shape(make_project):
    p = make_project({"design.py": MANY}, root="design:main")
    t0 = time.perf_counter()
    d = build(p, Provider(None))
    s = time.perf_counter() - t0
    pegs = [n for n in d.leaves() if n.definition == "design:peg"]
    assert len(pegs) == 200 and len({n.shape_key for n in pegs}) == 1
    _record("cold build, 200 instances of one shape", s, 5.0)


def test_check_parking_drone(tmp_path, run):
    p = _copy(tmp_path, "parking_drone")
    assert run(p, "tree")[0] == 0
    t0 = time.perf_counter()
    code, out, err = run(p, "check")
    _record("check, parking_drone (warm design)", time.perf_counter() - t0, 30.0)


def test_redraw_of_a_part_skips_hidden_lines(tmp_path, monkeypatch):
    """A part drawn again in one process (report, the window, `draw --all`) reuses its hidden-line
    projection by shape key: the second draw makes no projection call and writes the same sheet."""
    from anyshape.draw import draw, views
    p = _copy(tmp_path, "parking_drone")
    d = build(p, Provider(None))
    views._MEMO.clear()
    t0 = time.perf_counter()
    a = draw(d, "quad/frame", out=tmp_path / "a", formats=("svg",))[0]
    first = time.perf_counter() - t0
    calls = []
    real = views.project
    monkeypatch.setattr(views, "project", lambda *x, **k: calls.append(x[1]) or real(*x, **k))
    t0 = time.perf_counter()
    b = draw(d, "quad/frame", out=tmp_path / "b", formats=("svg",))[0]
    second = time.perf_counter() - t0
    assert calls == [] and a.read_bytes() == b.read_bytes()
    assert second < first
    _record("draw quad/frame again, svg (first draw %.0f ms)" % (first * 1000), second, 0.2)


def test_cache_bound_covers_print_records(tmp_path):
    """Every folder under .anyshape/cache/ that grows by shape key is under the disk bound."""
    c = tmp_path / "cache"
    for kind in ("shapes", "print"):
        (c / kind).mkdir(parents=True)
        for i in range(40):
            (c / kind / f"k{i}.json").write_text("x" * 100)
    Provider(c, disk_bytes=2000)
    total = sum(f.stat().st_size for f in c.rglob("*") if f.is_file())
    assert total <= 2000


def test_pinch_sweep_of_arm_chain_400_scales(tmp_path, monkeypatch):
    """The pinch check sweeps each joint and compares every moving part's box with every other's at
    each pose. Per pair in Python that was N^3 calls (400 joints: minutes); as one array operation a
    pose it is seconds. Exact distances are stubbed here, so this times the sweep alone."""
    from anyshape.check import geo, safety
    p = _copy(tmp_path, "arm_chain", **{".dof": 400})
    d = build(p, Provider(None))
    monkeypatch.setattr(geo, "_dist", lambda a, b: 30.0)
    t0 = time.perf_counter()
    safety._pinch(d)
    _record("pinch sweep, arm_chain 400 joints (exact distances stubbed)", time.perf_counter() - t0, 2.0)
