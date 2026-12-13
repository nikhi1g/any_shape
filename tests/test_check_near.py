"""near: the distance between two tessellations, held against the exact one."""
import numpy as np
import pytest

bd = pytest.importorskip("build123d")

from anyshape.check import geo, near  # noqa: E402
from anyshape.core.mesh import tessellate  # noqa: E402

BOX = bd.Box(10, 10, 10)
CASES = {  # name: (a, b, where b sits, degrees b is turned about z)
    "faces 3 mm apart": (BOX, BOX, (13, 0, 0), 0),
    "corner to corner": (BOX, BOX, (12, 12, 12), 0),
    "crossing": (BOX, BOX, (5, 3, 2), 0),
    "a rod through a plate": (bd.Box(80, 80, 2), bd.Cylinder(3, 60), (0, 0, 0), 0),
    "a ball over a face": (BOX, bd.Sphere(10), (0, 0, 20), 0),
    "a shaft in a bore": (bd.Cylinder(20, 24) - bd.Cylinder(8.7, 24), bd.Cylinder(8, 60), (0, 0, 0), 0),
}


def tris(shape):
    m = tessellate(shape)
    return near.Tris(m.positions, m.triangles)


def both(a, b, where, turn):
    """(the distance on the meshes, the exact one) of a and b, b placed at `where` and turned."""
    loc = bd.Location(where, (0, 0, turn))
    t = loc.wrapped.Transformation()
    w = np.array([[t.Value(i, j) for j in range(1, 5)] for i in range(1, 4)] + [[0, 0, 0, 1]])
    return near.gap(tris(a), np.eye(4), tris(b), w, 27.0), geo._dist(a.wrapped, b.moved(loc).wrapped)


@pytest.mark.parametrize("name", CASES)
def test_the_distance_on_two_meshes_is_the_exact_one_within_their_chord_tolerances(name):
    on_meshes, exact = both(*CASES[name])
    assert on_meshes == pytest.approx(exact, abs=0.2)


def test_spline_gears_read_alike_in_mesh_and_apart_and_only_to_the_reach_asked_for():
    from anyshape.lib.gears import make_spur
    a, b = make_spur(3, 24, 24, 16, backlash=0.2), make_spur(3, 36, 24, 17.2, backlash=0.2)
    for apart in (0, 5):  # centres 90 mm apart is in mesh: the backlash, then a gap between tooth tips
        on_meshes, exact = both(a, b, (90 + apart, 0, 0), 5)
        assert on_meshes == pytest.approx(exact, abs=0.2)
    assert both(BOX, BOX, (60, 0, 0), 0) == (27.0, 50.0)  # nothing within 27 mm reads 27
