"""core: build(project) -> Design for code-defined parts and assemblies; verbs build and tree."""
from __future__ import annotations

import sys

import pytest

from anyshape.core import build
from anyshape.core import frames as F

TWO_PARTS = '''
from anyshape import Assembly, P, assembly, part


@part(material="PETG", process="fdm")
def base(diameter=P(160.0, 100, 300, "mm"), thickness=12.0):
    "Weighted disc with a socket."
    from build123d import Cylinder, Pos, Align
    disc = Cylinder(diameter / 2, thickness, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return disc, {"socket": Pos(0, 0, thickness)}


@part(material="PETG", process="fdm")
def post(height=P(300.0, 100, 600, "mm"), dia=20.0):
    from build123d import Cylinder, Pos, Align
    return Cylinder(dia / 2, height, align=(Align.CENTER, Align.CENTER, Align.MIN)), {"foot": Pos(0, 0, 0)}


@assembly
def holder(height=320.0):
    a = Assembly()
    b = a.add("base", base())
    a.add("post", post(height=height - 20), at=b["socket"], port="foot")
    return a
'''


@pytest.fixture
def holder(make_project):
    return make_project({"design.py": TWO_PARTS}, root="design:holder")


def test_two_part_assembly(holder):
    d = build(holder)
    assert [f for f in d.findings if f.severity == "error"] == []
    assert [n.path for n in d.walk()] == ["", "base", "post"]
    root, base, post = d.node(""), d.node("base"), d.node("post")
    assert root.kind == "assembly" and root.definition == "design:holder"
    assert base.kind == "made" and base.material == "PETG" and base.definition == "design:base"
    assert post.params == {"height": 300.0, "dia": 20.0}
    assert base.ports["socket"] == F.translate(0, 0, 12)
    # the post's foot sits on the base's socket
    assert F.close(post.world, F.translate(0, 0, 12))
    assert d.shape(post).volume == pytest.approx(3.14159265 * 10 ** 2 * 300, rel=1e-6)
    assert base.shape_key and post.shape_key and base.shape_key != post.shape_key
    assert d.rev


def test_nothing_left_in_sys_modules(holder):
    build(holder)
    assert "design" not in sys.modules


def test_build_and_tree_verbs(holder, run, parse):
    code, out, err = run(holder, "build")
    assert code == 0, err
    r = parse(out)
    assert [x["path"] for x in r if x["_"] == "built"] == ["base", "post"]
    assert r[-1]["_"] == "build" and r[-1]["parts"] == "2" and r[-1]["errors"] == "0"
    code, out, err = run(holder, "tree")
    assert code == 0, err
    r = parse(out)
    assert [(x["path"], x["kind"]) for x in r] == [("/", "assembly"), ("base", "made"), ("post", "made")]
    code, out, _ = run(holder, "tree", "--depth", "0")
    assert len(out) == 1
    code, out, err = run(holder, "tree", "nope")
    assert code == 2 and "no node" in err[0]
