"""Assembly inertia about its centre of mass, against hand numbers for two boxes."""
from __future__ import annotations

import numpy as np
import pytest

from anyshape.core import frames as F
from anyshape.core.measure import fill
from anyshape.model import Design, Node, StaticProvider


def node(path, kind="made", **kw):
    return Node(path, path.rsplit("/", 1)[-1], kind, **kw)


def test_two_boxes_compose_by_parallel_axis():
    from build123d import Box
    root = node("", "assembly", children=[
        node("a", material="6061", process="cnc", shape_key="k"),
        node("b", material="6061", process="cnc", shape_key="k", world=F.translate(100, 0, 0)),
        node("ties", "bought", qty=4, meta={"mass_g": 0.5, "loose": True})])
    d = Design(None, root, StaticProvider({"k": Box(10, 10, 10)}))
    fill(d)
    m = 1000 * 2.70e-3  # 10 mm cube of 6061 at 2.70 g/cm3
    own = m * (100 + 100) / 12  # a cube about its centre: m (b^2 + c^2) / 12
    assert np.allclose(d.node("a").props["inertia_g_mm2"], np.diag([own, own, own]), atol=1e-9)
    r = d.root.props
    assert r["com"] == pytest.approx([50, 0, 0], abs=1e-9)
    far = own + m * 50 ** 2  # each box 50 mm off the centre along x
    I = r["inertia_g_mm2"]
    assert np.allclose(I, np.diag([2 * own, 2 * far, 2 * far]), atol=1e-6)
    assert r["inertia_kind"] == "computed"
    assert r["loose_g"] == pytest.approx(2.0)  # loose items carry no place and no inertia


def test_turned_leaf_and_point_mass():
    from build123d import Box
    root = node("", "assembly", children=[
        node("a", material="6061", process="cnc", shape_key="k", world=F.rot_z(90)),
        node("m", "bought", shape_key="s", world=F.translate(0, 0, 20), meta={"mass_g": 10.0, "mass_kind": "datasheet"})])
    from build123d import Rectangle
    d = Design(None, root, StaticProvider({"k": Box(20, 10, 2), "s": Rectangle(1, 1)}))
    fill(d)
    a = d.node("a").props
    m = 400 * 2.70e-3
    # turned 90 degrees about z: the long side lies along y, so Ixx takes the 20 mm side
    assert a["inertia_g_mm2"][0][0] == pytest.approx(m * (400 + 4) / 12)
    assert a["inertia_g_mm2"][1][1] == pytest.approx(m * (100 + 4) / 12)
    r = d.root.props
    c = 10.0 * 20 / (10.0 + m)
    assert r["com"][2] == pytest.approx(c)
    assert r["inertia_g_mm2"][2][2] == pytest.approx(m * (400 + 100) / 12)
    assert r["inertia_g_mm2"][0][0] == pytest.approx(m * (400 + 4) / 12 + m * c ** 2 + 10.0 * (20 - c) ** 2)
    assert r["inertia_kind"] == "estimate"  # the sheet has no tensor: a point mass


def test_p_rev3_kinds_carry_up_a_level_and_loose_weighs_in_mass_kind():
    """No kernel: props set by hand. A sub-assembly whose inertia is an estimate keeps its parent's an
    estimate; a loose datasheet item in mass_g makes mass_kind datasheet, not the placed parts' computed."""
    from anyshape.core.measure import _rollup
    eye = np.eye(3).tolist()
    sub = node("sub", "assembly", props={"mass_g": 10.0, "mass_kind": "computed", "com": [0, 0, 0],
                                        "inertia_g_mm2": eye, "inertia_kind": "estimate"})
    leaf = node("a", shape_key="k", props={"mass_g": 10.0, "mass_kind": "computed", "com": [10, 0, 0],
                                         "inertia_g_mm2": eye})
    ties = node("ties", "bought", props={"mass_g": 2.0, "mass_kind": "datasheet"})
    r = _rollup(node("", "assembly", children=[sub, leaf]))
    assert r["inertia_kind"] == "estimate"  # was computed: the sub-assembly's estimate was dropped
    r = _rollup(node("", "assembly", children=[leaf, ties]))
    assert r["mass_g"] == 12.0 and r["mass_kind"] == "datasheet"  # was computed for a mass with a datasheet share
    assert r["inertia_kind"] == "computed"  # the ties have no place: not in the inertia
