"""Direct modeling: the op interpreter (docs/design.md section 9)."""
import math

import pytest

from anyshape.direct import ops, standards

PI = math.pi


def vol(o, base_dir=".", **kw):
    f = []
    body = ops.build(o if isinstance(o, list) else [o], base_dir, f)
    assert not f, f
    return body.volume


def close(a, b, rel=1e-4):
    return a == pytest.approx(b, rel=rel)


# -- rotation: R = Rx * Ry * Rz, three.js Euler "XYZ" -----------------------------------------
def test_rotation_matrix_pinned():
    r = ops.rotation_matrix([30, 45, 60])
    v = [sum(r[i][j] * x for j, x in enumerate((10, 0, 0))) for i in range(3)]
    # Rz(60) (10,0,0) = (5, 8.660, 0); Ry(45) -> (3.536, 8.660, -3.536); Rx(30) -> below
    assert v == pytest.approx([3.535534, 9.267767, 1.268265], abs=1e-5)
    assert ops.rotation_matrix([0, 0, 90])[0] == pytest.approx([0, -1, 0], abs=1e-12)


def test_rotation_of_a_built_box_matches_the_matrix():
    rot, pos = [30, 45, 60], [1, 2, 3]
    body = ops.build([{"op": "box", "size": [10, 2, 1], "pos": pos, "rot": rot}])
    r = ops.rotation_matrix(rot)
    got = sorted(tuple(round(c, 4) for c in v.center()) for v in body.vertices())
    want = []
    for x in (-5, 5):
        for y in (-1, 1):
            for z in (0, 1):
                want.append(tuple(round(pos[i] + r[i][0] * x + r[i][1] * y + r[i][2] * z, 4) for i in range(3)))
    assert got == sorted(want)


# -- primitives -----------------------------------------------------------------------------
@pytest.mark.parametrize("op, expect", [
    ({"op": "box", "size": [40, 20, 5]}, 4000),
    ({"op": "cylinder", "d": 10, "h": 12}, PI * 25 * 12),
    ({"op": "sphere", "d": 10}, 4 / 3 * PI * 125),
    ({"op": "cone", "d1": 10, "d2": 4, "h": 9}, PI * 9 / 3 * (25 + 10 + 4)),
    ({"op": "wedge", "size": [10, 6, 4]}, 120),
    ({"op": "prism", "n": 6, "d": 20, "h": 5}, 3 * math.sqrt(3) / 2 * 100 * 5),
    ({"op": "torus", "d1": 40, "d2": 6}, 2 * PI ** 2 * 20 * 9),
])
def test_primitive_volumes(op, expect):
    assert close(vol(op), expect, 1e-3)


def test_text_builds():
    assert vol({"op": "text", "s": "AS", "size": 10, "h": 2}) > 10


def test_primitives_sit_on_pos_and_sphere_is_centred():
    bb = ops.build([{"op": "cylinder", "d": 10, "h": 4, "pos": [5, 6, 7]}]).bounding_box()
    assert (bb.min.X, bb.min.Y, bb.min.Z, bb.max.Z) == pytest.approx((0, 1, 7, 11))
    bb = ops.build([{"op": "sphere", "d": 10, "pos": [0, 0, 7]}]).bounding_box()
    assert (bb.min.Z, bb.max.Z) == pytest.approx((2, 12))


def test_hole_flag_cuts():
    v = vol([{"op": "box", "size": [40, 20, 5]}, {"op": "cylinder", "d": 5, "h": 12, "pos": [10, 0, 0], "hole": True}])
    assert close(v, 4000 - PI * 6.25 * 5)


# -- sketches ---------------------------------------------------------------------------------
def test_extrude_nested_profile_is_hole_then_island():
    prof = [{"shape": "rect", "w": 40, "h": 40}, {"shape": "circle", "d": 30}, {"shape": "circle", "d": 10}]
    v = vol({"op": "extrude", "h": 2, "profile": prof})
    assert close(v, 2 * (1600 - PI * 225 + PI * 25))


def test_extrude_slot_polygon_and_planes():
    assert close(vol({"op": "extrude", "h": 1, "profile": [{"shape": "slot", "w": 20, "h": 6}]}), 14 * 6 + PI * 9)
    tri = {"shape": "polygon", "points": [[0, 0], [10, 0], [0, 10]], "x": 5}
    body = ops.build([{"op": "extrude", "plane": "XZ", "offset": 3, "h": 2, "profile": [tri]}])
    bb = body.bounding_box()
    assert close(body.volume, 100) and (bb.min.X, bb.max.Z) == pytest.approx((5, 10))
    assert (bb.min.Y, bb.max.Y) == pytest.approx((-5, -3))  # XZ normal is -Y


def test_extrude_on_a_picked_face():
    box = ops.build([{"op": "box", "size": [20, 20, 10]}])
    top = box.faces().sort_by(lambda f: f.center().Z)[-1]
    plane = ops.plane_from_face(top)
    assert plane["normal"] == pytest.approx([0, 0, 1]) and plane["origin"][2] == pytest.approx(10)
    body = ops.build([{"op": "box", "size": [20, 20, 10]},
                      {"op": "extrude", "plane": plane, "h": 5, "profile": [{"shape": "circle", "d": 6}]}])
    assert body.bounding_box().max.Z == pytest.approx(15)
    assert close(body.volume, 4000 + PI * 9 * 5)


def test_revolve_obeys_pappus():
    prof = [{"shape": "rect", "w": 4, "h": 10, "x": 20, "y": 5}]  # on XZ: x is radius, y is height
    assert close(vol({"op": "revolve", "plane": "XZ", "profile": prof}), 2 * PI * 20 * 40, 1e-3)
    assert close(vol({"op": "revolve", "plane": "XZ", "profile": prof, "angle": 90}), 2 * PI * 20 * 40 / 4, 1e-3)


# -- modifiers and selectors ------------------------------------------------------------------
BOX = {"op": "box", "size": [20, 20, 10]}


def test_fillet_vertical_and_chamfer_top():
    v = vol([BOX, {"op": "fillet", "r": 2, "edges": "vertical"}])
    assert close(v, 4000 - 4 * (4 - PI) * 10)
    v = vol([BOX, {"op": "chamfer", "d": 1, "edges": "top"}])
    assert close(v, 400 * 9 + (400 + 324 + 360) / 3)  # a square frustum 20 to 18 over the top 1 mm


def test_selectors_by_meaning():
    cases = {"all": 12, "vertical": 4, "horizontal": 8, "top": 4, "bottom": 4,
             '{"near": [[10, 0, 10]]}': 1, '{"z": [9, 11]}': 4}
    import json
    ns = dict(ops.namespace(), body=ops.build([BOX]))
    for sel, count in cases.items():
        s = ops._selector(json.loads(sel) if sel.startswith("{") else sel, "edges", "edges")
        assert len(eval(ops.select_expr(s, "edges"), ns)) == count, sel


def test_shell_mirror_and_patterns():
    assert close(vol([BOX, {"op": "shell", "t": 1, "open": "top"}]), 4000 - 18 * 18 * 9)
    assert close(vol([{"op": "box", "size": [4, 4, 4], "pos": [10, 0, 0]}, {"op": "mirror", "plane": "YZ"}]), 128)
    lin = [{"id": "a1", "op": "box", "size": [4, 4, 4]}, {"op": "pattern", "of": ["a1"], "count": 3, "step": [10, 0, 0]}]
    assert close(vol(lin), 192)
    polar = [{"id": "a1", "op": "box", "size": [4, 4, 4], "pos": [20, 0, 0]},
             {"op": "pattern", "kind": "polar", "count": 6}]
    body = ops.build(polar)
    assert close(body.volume, 6 * 64) and body.bounding_box().min.X == pytest.approx(-22, abs=1e-3)


# -- holes: ISO 273 and friends ---------------------------------------------------------------
PLATE = {"op": "box", "size": [30, 30, 6]}


def test_standard_tables():
    assert standards.clearance("M3") == 3.4 and standards.clearance("M3", "close") == 3.2
    assert standards.clearance("M8", "loose") == 10.0
    assert standards.tap_drill("M6") == 5.0 and standards.tap_drill("M3") == 2.5
    assert standards.counterbore("M5") == (10.0, 5.4)


@pytest.mark.parametrize("kind, removed", [
    ("clearance", PI * 1.7 ** 2 * 6),
    ("tap", PI * 1.25 ** 2 * 6),
    ("counterbore", PI * 1.7 ** 2 * (6 - 3.4) + PI * 3.25 ** 2 * 3.4),
])
def test_hole_kinds_remove_the_right_volume(kind, removed):
    v = vol([PLATE, {"op": "hole", "size": "M3", "kind": kind, "pos": [0, 0, 6]}])
    assert close(v, 5400 - removed, 1e-4)


def test_countersink_and_sideways_and_blind_holes():
    dk, d = 6.72, 3.4
    h = (dk - d) / 2
    cone = PI * h / 3 * ((d / 2) ** 2 + d / 2 * dk / 2 + (dk / 2) ** 2)
    v = vol([PLATE, {"op": "hole", "size": "M3", "kind": "countersink", "pos": [0, 0, 6]}])
    assert close(v, 5400 - cone - PI * (d / 2) ** 2 * (6 - h))
    v = vol([PLATE, {"op": "hole", "size": 4, "depth": 5, "pos": [15, 0, 3], "dir": [-1, 0, 0]}])
    assert close(v, 5400 - PI * 4 * 5)


# -- import -----------------------------------------------------------------------------------
def test_import_step_and_stl(tmp_path):
    from build123d import Box, export_step, export_stl
    export_step(Box(10, 10, 10), str(tmp_path / "b.step"))
    export_stl(Box(10, 10, 10), str(tmp_path / "b.stl"))
    assert close(vol({"op": "import", "file": "b.step", "pos": [0, 0, 5]}, tmp_path), 1000)
    assert close(vol({"op": "import", "file": "b.stl"}, tmp_path), 1000)
    v = vol([{"op": "box", "size": [20, 20, 10]}, {"op": "import", "file": "b.step", "hole": True, "pos": [0, 0, 5]}], tmp_path)
    assert close(v, 3000)


# -- failures ---------------------------------------------------------------------------------
def test_a_failing_op_is_a_finding_and_the_body_so_far_stays():
    f = []
    body = ops.build([BOX, {"id": "a2", "op": "fillet", "r": 50}, {"id": "a3", "op": "cylinder", "d": 2, "h": 30}], ".", f)
    assert [x.code for x in f] == ["direct.op"] and "a2 fillet" in f[0].msg
    assert close(body.volume, 4000 + PI * 30 - PI * 10)
    with pytest.raises(ops.OpError):
        ops.build([BOX, {"id": "a2", "op": "fillet", "r": 50}])
    f = []
    assert ops.build([{"id": "a1", "op": "fillet", "r": 1}], ".", f) is None and "a1" in f[0].msg


def test_check_names_the_key_and_what_it_takes():
    with pytest.raises(ops.OpError) as e:
        ops.check({"id": "a1", "op": "box", "size": [1, 2]})
    assert e.value.key == "size" and "3 numbers" in str(e.value) and "a1" in str(e.value)
    for bad, key in [({"op": "boxx"}, "op"), ({"op": "cylinder", "d": 2}, "h"), ({"op": "box", "size": [1, 1, 1], "colour": 1}, "colour"),
                     ({"op": "hole", "size": "M7"}, "size"), ({"op": "fillet", "r": 1, "edges": "diagonal"}, "edges"),
                     ({"op": "extrude", "h": 1, "profile": [{"shape": "star"}]}, "profile[0].shape")]:
        with pytest.raises(ops.OpError) as e:
            ops.check(bad)
        assert e.value.key == key, bad


def test_vocabulary_help_is_short():
    lines = ops.help_lines()
    assert len(lines) < 40 and all(len(x) < 110 for x in lines)
    assert set(ops.VOCABULARY) >= {"box", "cylinder", "sphere", "cone", "wedge", "prism", "torus", "text", "extrude",
                                   "revolve", "fillet", "chamfer", "shell", "mirror", "pattern", "hole", "import"}
