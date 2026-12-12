"""Speed: a 400 link arm, every link jointed, 0.2 mm apart, through clash, clearance and joints."""
import time

import pytest

bd = pytest.importorskip("build123d")

from anyshape import check  # noqa: E402
from anyshape.api import revolute  # noqa: E402
from anyshape.core.frames import mul, rot_z, translate  # noqa: E402
from anyshape.model import Design, Node, StaticProvider  # noqa: E402

N = 400


def arm(n=N, gap=0.2, overlap_at=None, twist=False):
    """Links nested j0/j1/..., each a 20 x 20 x 50 box, one servo per link except the last."""
    link = bd.Box(20, 20, 50)
    servo = bd.Box(10, 6, 8)
    root = Node("", "arm", "assembly")
    parent, path = root, ""
    pitch = 50 + gap
    for i in range(n):
        path = f"{path}/j{i}" if path else f"j{i}"
        z = i * pitch + (-gap - 1 if overlap_at == i else 0)
        w = mul(translate(0, 0, z), rot_z((i * i) % 89 if twist else 0))  # twist: no two pairs alike
        j = Node(path, f"j{i}", "assembly", joint=revolute(-90, 90, effort=1.0).to_dict(), world=w)
        j.children.append(Node(f"{path}/link", "link", "made", shape_key="link", world=w))
        if i < n - 1:
            j.children.append(Node(f"{path}/servo", "servo", "bought", shape_key="servo",
                                   world=mul(w, translate(30, 0, 0))))
        parent.children.append(j)
        parent = j
    return Design(None, root, StaticProvider({"link": link, "servo": servo}))


def test_400_links_under_budget():
    d = arm()
    timings = {}
    t0 = time.perf_counter()
    fs = check.run(d, only="clash,clearance,joints", timings=timings)
    total = time.perf_counter() - t0
    codes = [f.code for f in fs]
    assert codes.count("clearance.tight") == N - 1  # every link pair moves, 0.2 mm apart
    assert "clash.ok" in codes
    assert codes.count("joints.no_actuator") == 1  # the last link has no servo
    dof = [f for f in fs if f.code == "joints.dof"][0]
    assert dof.value == N
    assert total < 10, timings  # measured 0.13 s here; the bound allows a busy machine


def test_one_overlap_in_400_is_found():
    fs = check.run(arm(overlap_at=200), only="clash")
    hits = [f for f in fs if f.code == "clash.overlap"]
    assert len(hits) == 1 and "j199" in hits[0].msg.split(" and ")[1] + hits[0].path


def test_400_distinct_pairs_under_budget():
    """No two link pairs share a relative placement, so nothing is memoised: the honest cost."""
    timings = {}
    t0 = time.perf_counter()
    fs = check.run(arm(twist=True), only="clash,clearance", timings=timings)
    total = time.perf_counter() - t0
    tight = [f for f in fs if f.code == "clearance.tight"]
    assert len(tight) == N - 1 and all(f.value == pytest.approx(0.2, abs=1e-6) for f in tight)
    assert total < 10, timings  # measured 0.18 s here
    print(f"400 distinct: {total:.2f} s {timings}")
