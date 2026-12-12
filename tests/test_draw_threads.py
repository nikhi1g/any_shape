import pytest

from anyshape.draw.threads import end_view, minor_diameter, section_view

def test_m4_radii():
    # ISO 724: M4 x 0.7, D1 = 3.242 mm
    assert abs(minor_diameter(4.0, 0.7) - 3.242) < 1e-3
    thick, thin = end_view(0, 0, 4.0, 0.7)
    assert "A1.6211,1.6211" in thick and thick.endswith("Z")
    assert thin.startswith("M2.0000,0.0000 A2.0000,2.0000 0 1,1 0.0000,-2.0000")
    s_thick, s_thin = section_view(0, 10, 0, 4.0, 0.7)
    assert "-1.6211" in s_thick and "-2.0000" in s_thin


def test_on_a_sheet():
    from anyshape.draw.dl import Sheet
    from anyshape.draw.threads import end_on, side
    sh = Sheet(100, 100)
    end_on(sh, (50, 50), 4.0, 0.7, 2.0)
    (minor, major) = sh.items  # at 2:1, D1 = 3.2423 is a 3.2423 radius, the open quarter upper right
    assert minor[:4] == ("arc", "visible", 50, 50) and abs(minor[4] - 3.2422276) < 1e-6 and minor[5:] == (0.0, 360.0)
    assert major == ("arc", "thin", 50, 50, 4.0, 90.0, 360.0)
    sh = Sheet(100, 100)
    side(sh, (10, 50), (10, 40), 4.0, 0.7, 1.0, minor=False)  # down from the face, 10 deep, blind
    thin = [i for i in sh.items if i[1] == "thin"]
    assert sorted(i[2] for i in thin) == [8.0, 12.0] and all(i[3:6:2] == (50, 40) for i in thin)
    assert [i for i in sh.items if i[1] == "visible"] == [("line", "visible", 8.0, 40.0, 12.0, 40.0)]  # the limit
    sh = Sheet(100, 100)
    side(sh, (0, 0), (10, 0), 4.0, 0.7, 1.0, end=False, hidden=True)
    assert {i[1] for i in sh.items} == {"hidden"} and len(sh.items) == 4


def test_threads_from_below_and_from_the_side():
    """An M4 tapped from the bottom face is hidden from the top; an M5 tapped into the right face is
    seen end-on from the right; section A-A cuts both and draws their major lines thin."""
    pytest.importorskip("build123d")
    from anyshape.direct import ops
    from anyshape.draw import sheet_for
    from anyshape.draw.dl import text_collisions
    from anyshape.model import Design
    o = [{"id": "a1", "op": "box", "size": [40, 30, 16], "pos": [0, 0, 0]},
         {"id": "a2", "op": "hole", "size": "M4", "kind": "tap", "pos": [-10, 0, 0], "dir": [0, 0, 1], "depth": 6},
         {"id": "a3", "op": "hole", "size": "M5", "kind": "tap", "pos": [20, 0, 8], "dir": [-1, 0, 0], "depth": 8}]
    sh = sheet_for(Design.of({"b": (ops.build(o), {"meta": {"ops": o}})}, name="t"), "b", section=True)
    s = sh.info["scale"]
    assert "right" in sh.info["views"]
    arcs = lambda layer, r: [i[5:7] for i in sh.items if i[0] == "arc" and i[1] == layer and abs(i[4] - r * s) < 1e-6]  # noqa: E731
    assert arcs("hidden", 2.0) == [(90.0, 360.0)] and arcs("hidden", minor_diameter(4, 0.7) / 2) == [(0.0, 360.0)]
    assert arcs("thin", 2.5) == [(90.0, 360.0)] and arcs("visible", minor_diameter(5, 0.8) / 2) == [(0.0, 360.0)]
    thin = [i for i in sh.items if i[0] == "line" and i[1] == "thin"]
    up = [i for i in thin if abs(i[2] - i[4]) < 1e-9 and abs(abs(i[3] - i[5]) - 6 * s) < 1e-6]
    across = [i for i in thin if abs(i[3] - i[5]) < 1e-9 and abs(abs(i[2] - i[4]) - 8 * s) < 1e-6]
    assert len(up) == 2 and abs(abs(up[0][2] - up[1][2]) - 4 * s) < 1e-6  # M4 major, up from the bottom
    assert len(across) == 2 and abs(abs(across[0][3] - across[1][3]) - 5 * s) < 1e-6  # M5 major, in from the right
    assert text_collisions(sh) == []
