"""Direct modeling, deeper ops: sweep, loft, draft, rib, text on a face."""
import math

import pytest
from build123d import Box, Pos

from anyshape.direct import ops
from anyshape.direct.code import code

PI = math.pi
BOX = {"op": "box", "size": [20, 20, 10]}
DOT = [{"shape": "circle", "d": 4}]


def built(o):
    f = []
    body = ops.build(o, ".", f)
    assert not f, f
    return body


def test_sweep_straight_bent_and_smooth():
    assert built([{"op": "sweep", "path": [[0, 0, 0], [0, 0, 50]], "profile": DOT}]).volume == pytest.approx(PI * 4 * 50)
    bent = built([{"op": "sweep", "path": [[0, 0, 0], [0, 0, 30], [20, 0, 30]], "profile": DOT}])
    assert bent.is_valid and bent.bounding_box().max.X == pytest.approx(20, abs=1e-3)
    smooth = built([{"op": "sweep", "path": [[0, 0, 0], [10, 0, 20], [0, 0, 40]], "smooth": True, "profile": DOT}])
    assert smooth.is_valid and smooth.volume > PI * 4 * 40


def test_sweep_cuts_a_channel():
    body = built([BOX, {"op": "sweep", "path": [[-15, 0, 10], [15, 0, 10]], "profile": DOT, "hole": True}])
    assert body.volume == pytest.approx(4000 - PI * 4 * 20 / 2)


def test_loft_square_frustum():
    o = {"op": "loft", "ruled": True, "sections": [
        {"offset": 0, "profile": [{"shape": "rect", "w": 20, "h": 20}]},
        {"offset": 30, "profile": [{"shape": "rect", "w": 10, "h": 10}]}]}
    assert built([o]).volume == pytest.approx(30 / 3 * (400 + 100 + 200))


def test_draft_tapers_the_sides():
    body = built([BOX, {"op": "draft", "angle": 5}])
    top = 20 - 2 * 10 * math.tan(math.radians(5))
    assert body.volume == pytest.approx(10 / 3 * (400 + top ** 2 + 20 * top), rel=1e-6)


def test_rib_gusset_in_a_corner():
    corner = [{"op": "box", "size": [40, 10, 4]}, {"op": "box", "size": [4, 10, 30], "pos": [-18, 0, 0]}]
    body = built(corner + [{"op": "rib", "points": [[-16, 4], [-16, 20], [0, 4]], "t": 3}])
    assert body.volume == pytest.approx(40 * 10 * 4 + 4 * 10 * 26 + 16 * 16 / 2 * 3)


def test_text_on_a_picked_face_raised_and_engraved():
    top = ops.plane_from_face(built([BOX]).faces().sort_by(lambda f: f.center().Z)[-1])
    raised = built([BOX, {"op": "emboss", "s": "AS", "size": 8, "h": 1, "plane": top}])
    cut = built([BOX, {"op": "emboss", "s": "AS", "size": 8, "h": 1, "plane": top, "hole": True}])
    assert raised.bounding_box().max.Z == pytest.approx(11)
    assert cut.bounding_box().max.Z == pytest.approx(10)
    assert raised.volume - 4000 == pytest.approx(4000 - cut.volume, rel=1e-3) and cut.volume < 4000


def test_deeper_ops_fail_as_findings_and_promote_to_code():
    f = []
    body = ops.build([BOX, {"id": "a2", "op": "draft", "angle": 89}, {"id": "a3", "op": "fillet", "r": 1, "edges": "top"}], ".", f)
    assert [x.msg.split(":")[0] for x in f] == ["a2 draft"] and body.volume < 4000
    with pytest.raises(ops.OpError) as e:
        ops.check({"op": "loft", "sections": [{"profile": DOT}]})
    assert e.value.key == "sections"
    spec = {"ops": [BOX, {"op": "draft", "angle": 3},
                    {"op": "sweep", "path": [[-15, 0, 10], [15, 0, 10]], "profile": DOT, "hole": True},
                    {"op": "rib", "points": [[0, 10], [0, 20], [8, 10]], "t": 2},
                    {"op": "loft", "plane": "XY", "sections": [
                        {"offset": 20, "profile": DOT}, {"offset": 30, "profile": [{"shape": "circle", "d": 1}]}]}]}
    ns = {}
    exec(compile(code("more", spec), "more.py", "exec"), ns)  # noqa: S102
    assert ns["more"].fn(**ns["more"].resolve({})).volume == pytest.approx(built(spec["ops"]).volume, rel=1e-9)


def test_failure_messages_are_short():
    f = []
    ops.build([BOX, {"id": "a2", "op": "fillet", "r": 30}], ".", f)
    assert f[0].msg.startswith("a2 fillet: ") and len(f[0].msg) < 180 and "[0] at" not in f[0].msg


def test_fasteners_counted_through_patterns_and_mirror():
    o = [BOX, {"id": "a2", "op": "hole", "size": "M3", "kind": "counterbore", "pos": [5, 5, 10]},
         {"id": "a3", "op": "hole", "size": 2, "pos": [0, 0, 10]},
         {"id": "a4", "op": "hole", "size": "M4", "kind": "countersink", "pos": [-5, -5, 10]},
         {"id": "a5", "op": "pattern", "of": ["a2"], "count": 3, "step": [0, -2, 0]},
         {"id": "a6", "op": "mirror", "plane": "YZ"}]
    assert ops.fasteners(o) == [
        {"op": "a2", "size": "M3", "kind": "counterbore", "screw": "ISO 4762", "count": 6},
        {"op": "a4", "size": "M4", "kind": "countersink", "screw": "ISO 10642", "count": 2}]


def test_text_values_stay_text():
    nasty = "x'), __import__('os').system('false'), ('"
    body = built([BOX, {"op": "emboss", "s": nasty, "size": 2, "h": 0.5, "plane": "XY", "offset": 10}])
    assert body.volume > 4000
    assert repr(nasty) in code("t", {"ops": [BOX, {"op": "text", "s": nasty, "size": 2, "h": 1}]})


def test_fillet_one_clicked_edge():
    body = built([BOX, {"op": "fillet", "r": 2, "edges": {"near": [[10, 10, 5]]}}])
    assert body.volume == pytest.approx(4000 - (4 - PI) * 10)
    body = built([BOX, {"op": "shell", "t": 1, "open": {"near": [[0, 0, 10], [10, 0, 5]]}}])
    assert body.volume == pytest.approx(4000 - 18 * 19 * 9, rel=1e-6)


def test_an_edit_at_the_end_rebuilds_only_the_end(monkeypatch):
    o = [BOX] + [{"id": f"h{i}", "op": "hole", "size": "M3", "pos": [-7.2 + 3.6 * i, 0, 10]} for i in range(5)]
    o.append({"id": "f", "op": "fillet", "r": 1, "edges": "vertical"})
    ops.clear_cache()
    cold = ops.build(o, ".", [])
    ran = []
    real = ops.emit
    monkeypatch.setattr(ops, "emit", lambda op, st: ran.append(op.get("id")) or real(op, st))
    f = []
    warm = ops.build(o[:-1] + [{"id": "f", "op": "fillet", "r": 30, "edges": "vertical"}], ".", f)
    assert ran == ["f"]  # only the changed op ran
    assert [x.msg.split(":")[0] for x in f if x.severity == "error"] == ["f fillet"]
    assert {x.code for x in f if x.severity == "warn"} == {"direct.thin"}  # 3.4 holes at 3.6: 0.2 mm walls
    assert warm.volume == pytest.approx(4000 - 5 * PI * 1.7 ** 2 * 10) and cold.volume < warm.volume
    f = []
    ops.build(o[:-1] + [{"id": "f", "op": "fillet", "r": 30, "edges": "vertical"}], ".", f)
    assert ran == ["f"] and len([x for x in f if x.severity == "error"]) == 1  # all cached now; the failure replays
    assert len(ops._PREFIX) <= ops.PREFIX_MAX


def test_insert_hole_is_blind_and_sized_for_the_insert():
    o = [{"op": "box", "size": [20, 20, 12]}, {"id": "a2", "op": "hole", "size": "M3", "kind": "insert", "pos": [0, 0, 12]}]
    assert built(o).volume == pytest.approx(4800 - PI * 4 * 6.7)
    assert ops.fasteners(o)[0]["screw"] == "heat-set insert"
    f = []
    ops.build([BOX, {"id": "a2", "op": "hole", "size": "M1.6", "kind": "countersink"}], ".", f)
    assert "a2 hole: size: expected one of M2" in f[0].msg


def test_sheet_with_flanges():
    plate = [{"shape": "rect", "w": 40, "h": 30}]
    flat = built([{"op": "sheet", "profile": plate, "t": 2}])
    assert flat.volume == pytest.approx(40 * 30 * 2)
    o = {"id": "a1", "op": "sheet", "profile": plate + [{"shape": "circle", "d": 3.2, "y": -5}], "t": 2, "r": 2, "k": 0.5,
         "flanges": [{"side": "+y", "length": 25}, {"side": "-x", "length": 10}]}
    body = built([o])
    bb = body.bounding_box()
    assert (bb.size.X, bb.size.Y, bb.size.Z) == pytest.approx((44, 34, 29))  # 30 + R + T; 25 + R + T
    one = built([{**o, "flanges": [{"side": "+y", "length": 25}]}])
    # blank 40 x (30 + 25 + BA), BA = pi/2 (R + K T) = 4.712 (docs/research/sheet_metal.md), less the hole
    assert one.volume == pytest.approx((40 * (55 + PI / 2 * 3) - PI * 1.6 ** 2) * 2, rel=1e-3)
    ns = {}
    exec(compile(code("s", {"ops": [o]}), "s.py", "exec"), ns)  # noqa: S102
    assert ns["s"].fn(**ns["s"].resolve({})).volume == pytest.approx(body.volume, rel=1e-9)
    with pytest.raises(ops.OpError) as e:
        ops.check({**o, "flanges": [{"side": "+y", "length": 5}, {"side": "+y", "length": 6}]})
    assert e.value.key == "flanges"


def test_side_selectors_and_hand_edited_garbage():
    assert built([BOX, {"op": "shell", "t": 1, "open": "+x"}]).volume == pytest.approx(4000 - 19 * 18 * 8)
    assert len(built([BOX, {"op": "fillet", "r": 1, "edges": "-y"}]).faces()) == 6 + 4
    f = []
    body = ops.build([5, {"op": "box"}, {"id": "z", "op": "pattern", "of": ["q"], "count": 2}, BOX], ".", f)
    assert body.volume == pytest.approx(4000)
    assert [x.msg.split(":")[0] for x in f] == ["#0 ?", "#1 box", "z pattern"]


def test_per_op_cost_is_small():
    import time
    o = [BOX] + [{"op": "hole", "size": 1, "depth": 2, "pos": [-8 + 4 * (i % 5), -8 + 4 * (i // 5), 10]} for i in range(25)]
    ops.clear_cache()
    t = time.perf_counter()
    built(o)
    assert (time.perf_counter() - t) / len(o) < 0.25  # seconds per op on a busy shared machine


def test_polar_pattern_on_an_arc_about_another_axis_and_mirror_on_a_picked_plane():
    peg = {"id": "a1", "op": "cylinder", "d": 2, "h": 2, "pos": [10, 0, 0]}
    body = built([peg, {"op": "pattern", "of": ["a1"], "kind": "polar", "count": 3, "angle": 90}])
    centres = sorted((round(s.center().X, 3), round(s.center().Y, 3)) for s in body.solids())
    assert centres == [(0, 10), (7.071, 7.071), (10, 0)]  # 0, 45, 90: an arc includes both ends
    body = built([{**peg, "pos": [0, 0, 10]}, {"op": "pattern", "kind": "polar", "count": 4, "axis": [1, 0, 0],
                                              "origin": [0, 0, 0]}])
    assert body.volume == pytest.approx(4 * PI * 2) and body.bounding_box().min.Z == pytest.approx(-12)
    picked = {"origin": [5, 0, 0], "normal": [1, 0, 0]}
    body = built([{"op": "box", "size": [2, 2, 2]}, {"op": "mirror", "plane": picked}])
    assert body.bounding_box().max.X == pytest.approx(11) and body.volume == pytest.approx(16)


def test_revolve_about_the_plane_x_axis_and_ids_of_any_type():
    prof = [{"shape": "rect", "w": 10, "h": 4, "y": 12}]  # on XY, 12 off the X axis
    assert built([{"op": "revolve", "plane": "XY", "axis": "x", "profile": prof}]).volume == pytest.approx(2 * PI * 12 * 40, rel=1e-3)
    sheet = {"id": 7, "op": "sheet", "profile": [{"shape": "rect", "w": 10, "h": 10}], "t": 1}
    assert built([sheet]).volume == pytest.approx(100)


def test_a_huge_stl_is_refused_with_a_finding(tmp_path):
    import struct
    big = tmp_path / "big.stl"
    n = ops.STL_MAX + 1
    big.write_bytes(b"\0" * 80 + struct.pack("<I", n) + b"\0" * (50 * n))
    f = []
    assert ops.build([BOX, {"id": "a2", "op": "import", "file": "big.stl"}], tmp_path, f).volume == pytest.approx(4000)
    assert "a2 import: file: expected an STL under 20000 triangles; this one has about 20001" in f[0].msg


def test_a_through_hole_cuts_both_ways_and_a_seat_must_face_into_the_body():
    plate = {"op": "box", "size": [80, 40, 3]}
    for pos in ([-30, 0, 0], [30, 0, 3], [0, 0, 1.5]):  # bottom face, top face, mid-plane
        assert built([plate, {"op": "hole", "size": "M4", "pos": pos}]).volume == pytest.approx(9600 - PI * 2.25 ** 2 * 3)
    f = []
    ops.build([plate, {"id": "a2", "op": "hole", "size": "M4", "kind": "counterbore", "pos": [0, 0, 0]}], ".", f)
    assert "a2 hole: dir: expected a direction into the body at pos; this one points out, try dir=0,0,1" in f[0].msg
    v = built([plate, {"op": "hole", "size": "M3", "kind": "counterbore", "pos": [0, 0, 0], "dir": [0, 0, 1]}]).volume
    assert v == pytest.approx(9600 - PI * 3.25 ** 2 * 3)  # the 3.4 deep seat takes the whole 3 mm plate
    f = []
    ops.build([plate, {"id": "a2", "op": "hole", "size": 3, "depth": 2, "pos": [0, 0, 9]}], ".", f)
    assert "a2 hole: pos: expected a point on the body's surface" in f[0].msg


def test_a_cut_that_misses_is_a_finding():
    f = []
    body = ops.build([BOX, {"id": "a2", "op": "cylinder", "d": 2, "h": 5, "pos": [50, 0, 0], "hole": True}], ".", f)
    assert body.volume == pytest.approx(4000) and "a2 cylinder: the cut misses the body" in f[0].msg


def test_the_body_cache_is_bounded_by_faces_too(monkeypatch):
    ops.clear_cache()
    monkeypatch.setattr(ops, "PREFIX_FACES", 40)
    built([BOX] + [{"op": "hole", "size": 1, "depth": 1, "pos": [-8 + 2 * i, 0, 10]} for i in range(8)])
    assert ops._held[0] <= 40 + 50 and len(ops._PREFIX) < 9
    assert ops._held[0] == sum(e[4] for e in ops._PREFIX.values())


def test_a_cutter_dropped_on_a_face_goes_into_it():
    """The window drops a cylinder on a box's top face, then marks it a hole: it cuts into the face."""
    box = {"id": "a1", "op": "box", "size": [20, 20, 20]}
    hole = math.pi * 2.5 ** 2 * 10
    for cutter in [
        {"id": "a2", "op": "cylinder", "d": 5, "h": 10, "pos": [0, 0, 20], "hole": True},  # on the top face
        {"id": "a2", "op": "cylinder", "d": 5, "h": 10, "pos": [10, 0, 10], "rot": [0, 90, 0], "hole": True},  # +X
        {"id": "a2", "op": "extrude", "plane": {"origin": [0, 0, 20], "normal": [0, 0, 1]}, "h": 10, "hole": True,
         "profile": [{"shape": "circle", "d": 5}]},  # a sketch on the top face, cut
    ]:
        f = []
        body = ops.build([box, cutter], ".", f)
        assert not f and body.volume == pytest.approx(8000 - hole, rel=1e-6), cutter
        bb = body.bounding_box()
        assert (bb.size.X, bb.size.Y, bb.size.Z) == pytest.approx((20, 20, 20))  # nothing added outside
        src = code("c", {"ops": [box, cutter]})
        assert "mirror(" in src
        ns = {}
        exec(compile(src, "c.py", "exec"), ns)  # noqa: S102
        assert ns["c"].fn(**ns["c"].resolve({})).volume == pytest.approx(body.volume, rel=1e-9)
    f = []  # floating above the face: still a miss, said so
    ops.build([box, {"id": "a2", "op": "cylinder", "d": 5, "h": 10, "pos": [0, 0, 25], "hole": True}], ".", f)
    assert len(f) == 1 and "misses" in f[0].msg
    f = []  # a cutter that already cuts is left as written
    body = ops.build([box, {"id": "a2", "op": "cylinder", "d": 5, "h": 10, "pos": [0, 0, 15], "hole": True}], ".", f)
    assert not f and body.volume == pytest.approx(8000 - hole / 2, rel=1e-6)


def _same_as_code(op_list, body):
    ns = {}
    exec(compile(code("g", {"ops": op_list}), "g.py", "exec"), ns)  # noqa: S102
    assert ns["g"].fn(**ns["g"].resolve({})).volume == pytest.approx(body.volume, rel=1e-9)


def test_grid_pattern_of_pattern_and_mirror_of_ops():
    plate = {"id": "a1", "op": "box", "size": [100, 60, 4]}
    h0 = {"id": "h0", "op": "hole", "size": "M3", "pos": [-40, -20, 4]}  # 3.4 normal clearance
    one = math.pi * 1.7 ** 2 * 4
    grid = [plate, h0, {"id": "p1", "op": "pattern", "of": ["h0"], "count": 5, "step": [20, 0, 0],
                        "count2": 3, "step2": [0, 20, 0]}]
    f = []
    body = ops.build(grid, ".", f)
    assert not f and body.volume == pytest.approx(24000 - 15 * one, rel=1e-6)
    assert ops.fasteners(grid)[0]["count"] == 15
    _same_as_code(grid, body)
    nested = [plate, h0, {"id": "p1", "op": "pattern", "of": ["h0"], "count": 5, "step": [20, 0, 0]},
              {"id": "p2", "op": "pattern", "of": ["p1"], "count": 3, "step": [0, 20, 0]},
              {"id": "m1", "op": "mirror", "of": ["p2"], "plane": "XZ"}]  # rows at y -20, 0, 20; mirrored onto 20, 0, -20
    f = []
    body = ops.build(nested[:4], ".", f)
    assert not f and body.volume == pytest.approx(24000 - 15 * one, rel=1e-6)
    _same_as_code(nested[:4], body)
    assert ops.fasteners(nested)[0]["count"] == 30  # counted through both patterns and the mirror
    f = []
    body = ops.build(nested, ".", f)  # the mirror lands every hole on another: nothing new is removed
    assert len(f) == 1 and "m1" in f[0].msg
    mir = [plate, {"id": "h1", "op": "hole", "size": "M3", "pos": [30, 10, 4]}, {"id": "m1", "op": "mirror", "of": ["h1"]}]
    f = []
    body = ops.build(mir, ".", f)
    assert not f and body.volume == pytest.approx(24000 - 2 * one, rel=1e-6)  # holes stay holes
    _same_as_code(mir, body)
    body = ops.build(mir[:2] + [{"id": "m1", "op": "mirror"}], ".", [])
    assert body.volume == pytest.approx(24000, rel=1e-9)  # the body's mirror image fills the hole: as documented
    f = []
    ops.build([plate, h0, {"id": "p1", "op": "pattern", "kind": "polar", "of": ["h0"], "count": 4, "count2": 2}], ".", f)
    assert len(f) == 1 and "count2: expected 1 for a polar pattern" in f[0].msg


def test_a_failed_cut_leaves_the_body_before_it_whole():
    """A countersink that tears a torus made the kernel turn the torus inside out in place; the body
    kept from before the failed op must still be the one that was built."""
    seq = [{"id": "a1", "op": "torus", "d1": 24.3, "d2": 3.4, "pos": [-2.9, -18.8, 10.2]},
           {"id": "a2", "op": "rib", "points": [[0, 0], [10, 0], [0, 10]], "t": 2.6},
           {"id": "a3", "op": "sphere", "d": 1.9, "pos": [9.3, -2.0, 10.1]},
           {"id": "a4", "op": "hole", "size": "M4", "kind": "countersink", "pos": [-8.7, -9.8, 9.8]}]
    before = ops.build(seq[:3], ".", [])
    f = []
    body = ops.build(seq, ".", f)
    assert body.volume == pytest.approx(before.volume, rel=1e-9) and body.volume > 800
    assert all(s.volume > 0 for s in before.solids())  # the cached body was not changed either


def test_a_cut_beside_a_wall_warns_of_a_thin_wall():
    box = {"id": "a1", "op": "box", "size": [30, 30, 10]}
    for x, warn in [(12.06, True), (11.8, True), (10, False), (0, False)]:  # d 6: wall 15 - x - 3
        for cutter in [{"id": "a2", "op": "cylinder", "d": 6, "h": 20, "pos": [x, 0, -5], "hole": True},
                       {"id": "a2", "op": "hole", "size": 6, "pos": [x, 0, 10]}]:
            f = []
            ops.build([box, cutter], ".", f)
            assert [g.code for g in f] == (["direct.thin"] if warn else []), (x, cutter["op"], [g.msg for g in f])
            assert all(g.severity == "warn" for g in f)
    f = []  # a blind insert hole near the edge, and one dropped on the top face and mirrored in
    ops.build([box, {"id": "a2", "op": "hole", "size": "M3", "kind": "insert", "pos": [12.9, 0, 10]}], ".", f)
    assert [g.code for g in f] == ["direct.thin"]
    f = []
    ops.build([box, {"id": "a2", "op": "cylinder", "d": 4, "h": 5, "pos": [0, 0, 10], "hole": True}], ".", f)
    assert f == []


def test_sheet_hems_fold_a_free_edge_back():
    o = {"id": "a1", "op": "sheet", "profile": [{"shape": "rect", "w": 40, "h": 30}], "t": 1,
         "flanges": [{"side": "+y", "length": 10}], "hems": [{"side": "-x", "width": 6}]}
    body = built([o])  # the sheet lies under XY, z -1 to 0; the hem folds over its top
    over = body & Pos(-25, 0, 0.55) * Box(30, 28, 1)  # clear of the +y flange
    obb = over.bounding_box()
    assert (obb.min.X, obb.max.X, obb.max.Z) == pytest.approx((-21, -15, 1), abs=0.01)  # 6 wide from the fold
    no_hem = built([{**o, "hems": []}])
    assert body.volume > no_hem.volume
    gap = built([{**o, "hems": [{"side": "-x", "width": 6, "opening": 2}]}])
    assert (gap & Pos(-25, 0, 5) * Box(30, 28, 9.9)).bounding_box().max.Z == pytest.approx(3, abs=0.01)  # gap 2, then t
    ns = {}
    exec(compile(code("h", {"ops": [o]}), "h.py", "exec"), ns)  # noqa: S102
    assert ns["h"].fn(**ns["h"].resolve({})).volume == pytest.approx(body.volume, rel=1e-9)
    f = []
    ops.build([{**o, "hems": [{"side": "+y", "width": 6}]}], ".", f)
    assert len(f) == 1 and "hems: expected sides without a flange" in f[0].msg


def test_promoted_code_says_warnings_as_warnings():
    seq = [{"id": "a1", "op": "box", "size": [30, 30, 10]}, {"id": "a2", "op": "hole", "size": 6, "pos": [12, 0, 10]}]
    src = code("w", {"ops": seq})
    assert "# warn: a2 hole: leaves a wall" in src and "left out" not in src and "body = body - " in src
    assert "# a2 hole 6 clearance, through" in src  # the long cutter is explained


def test_a_blind_tap_hole_is_drilled_past_its_thread():
    box = {"id": "a1", "op": "box", "size": [20, 20, 20]}
    body = built([box, {"id": "a2", "op": "hole", "size": "M4", "kind": "tap", "depth": 10, "pos": [0, 0, 20]}])
    # thread 10 deep; drill 3.3 to 10 + 0.7 x 4 (nominal) + 3.3 / 2 / tan 59 deg (drill point) = 13.791 deep
    assert 8000 - body.volume == pytest.approx(PI * 1.65 ** 2 * 13.791, rel=1e-6)


def test_tap_drill_depth_is_thread_plus_lead_plus_point():
    from anyshape.direct import standards
    assert standards.tap_drill_depth("M4", 10) == 13.791
    assert standards.tap_drill_depth("M6", 12) == pytest.approx(12 + 4.2 + 5.0 * 0.3004, abs=1e-3)
    assert standards.DRILL_POINT == pytest.approx(0.3004, abs=1e-4)  # 118 degree point


def test_a_profile_with_many_holes_is_quick_and_bounded():
    import time
    holes = [{"shape": "circle", "d": 2, "x": -45 + (i % 10) * 10, "y": -45 + (i // 10) * 10} for i in range(100)]
    o = {"id": "a1", "op": "extrude", "h": 3, "profile": [{"shape": "rect", "w": 100, "h": 100}] + holes}
    t = time.time()
    body = built([o])
    assert body.volume == pytest.approx(30000 - 100 * PI * 3, rel=1e-6) and time.time() - t < 5
    with pytest.raises(ops.OpError) as e:
        ops.check({**o, "profile": holes * 3})
    assert e.value.key == "profile" and "1 to 200" in str(e.value)


def test_a_fillet_too_big_says_what_fits_and_a_tap_runs_out_only_into_material():
    f = []
    ops.build([{"id": "a1", "op": "box", "size": [40, 30, 20]}, {"id": "a2", "op": "cylinder", "d": 10, "h": 2.4, "pos": [0, 0, 20]},
               {"id": "a3", "op": "fillet", "r": 2, "edges": "all"}], ".", f)
    assert len(f) == 1 and "under 1.1 mm fits" in f[0].msg and "max_fillet" not in f[0].msg
    f = []
    body = ops.build([{"id": "a1", "op": "box", "size": [20, 20, 12]},
                      {"id": "a2", "op": "hole", "size": "M4", "kind": "tap", "depth": 10, "pos": [0, 0, 12]}], ".", f)
    assert [g.code for g in f] == ["direct.tap"]
    assert 4800 - body.volume == pytest.approx(PI * 1.65 ** 2 * 10, rel=1e-6)  # 13.791 would break through


def test_p_rev4_a_tap_with_no_room_past_its_thread_warns():
    # the deeper run-out (13.8 for an M4 x 10) is clamped in a 12 mm part: the thread is then deeper than
    # a tap cuts, which was said nowhere
    tap = {"id": "a2", "op": "hole", "size": "M4", "kind": "tap", "depth": 10, "pos": [0, 0, 12]}
    f = []
    ops.build([{"id": "a1", "op": "box", "size": [20, 20, 12]}, tap], ".", f)
    assert [g.code for g in f] == ["direct.tap"] and "a2 hole" in f[0].msg and "1.05 to 2.1 mm" in f[0].msg
    f = []
    ops.build([{"id": "a1", "op": "box", "size": [20, 20, 20]}, {**tap, "pos": [0, 0, 20]}], ".", f)
    assert f == []


def test_a_pattern_of_holes_too_close_warns():
    plate = {"id": "a1", "op": "box", "size": [100, 100, 4]}
    h = {"id": "a2", "op": "hole", "size": "M3", "pos": [-40, 0, 4]}  # 3.4 drill
    for step, warn in [(3.6, True), (3.9, False), (10, False)]:
        f = []
        ops.build([plate, h, {"id": "a3", "op": "pattern", "of": ["a2"], "count": 3, "step": [step, 0, 0]}], ".", f)
        assert [g.code for g in f if g.msg.startswith("a3")] == (["direct.thin"] if warn else []), step
    f = []  # 12 holes on a 10 mm circle: chord 2.59, closer than a 3.4 drill
    ops.build([plate, {"id": "a2", "op": "hole", "size": "M3", "pos": [5, 0, 4]},
               {"id": "a3", "op": "pattern", "kind": "polar", "of": ["a2"], "count": 12}], ".", f)
    assert any(g.code == "direct.thin" and "a3 pattern" in g.msg for g in f)


def test_promoted_sizes_are_parameters_that_morph():
    spec = {"ops": [{"id": "a1", "op": "box", "size": [20, 10, 4]},
                    {"id": "a2", "op": "cylinder", "d": 6, "h": 8, "pos": [0, 0, 4]}]}
    src = code("pm", spec)
    assert "a1_width=P(20, 5, 80, 'mm')" in src and "Pos(0, 0, a1_height)" in src
    ns = {}
    exec(compile(src, "pm.py", "exec"), ns)  # noqa: S102
    p = ns["pm"]
    assert p.fn(**p.resolve({})).volume == pytest.approx(built(spec["ops"]).volume, rel=1e-9)
    assert p.fn(**p.resolve({"a1_width": 40})).volume > p.fn(**p.resolve({})).volume


def test_p_rev4_promoted_names_from_any_id_compile():
    # an id is free text: a hyphen, a space or a repeat once made `def x(base-plate_width=...)`
    spec = {"ops": [{"id": "base-plate", "op": "box", "size": [40, 30, 5]},
                    {"id": "boss 1", "op": "cylinder", "d": 10, "h": 8, "pos": [0, 0, 5]},
                    {"id": "boss 1", "op": "box", "size": [6, 6, 3], "pos": [12, 0, 5]}]}
    src = code("ids", spec)
    assert "base_plate_width=P(40" in src and "Pos(0, 0, base_plate_height)" in src
    ns = {}
    exec(compile(src, "ids.py", "exec"), ns)  # noqa: S102
    p = ns["ids"]
    assert p.fn(**p.resolve({})).volume == pytest.approx(built(spec["ops"]).volume, rel=1e-9)


def test_mirror_without_of_doubles_fasteners():
    o = [{"id": "a1", "op": "box", "size": [40, 20, 5]},
         {"id": "a2", "op": "hole", "size": "M3", "pos": [10, 0, 5]}, {"id": "a3", "op": "mirror"}]
    assert ops.fasteners(o)[0]["count"] == 2


def test_what_sits_on_a_promoted_box_follows_its_height():
    spec = {"ops": [{"id": "a1", "op": "box", "size": [120, 40, 2]},
                    {"id": "a2", "op": "wedge", "size": [120, 40, 23], "pos": [0, 0, 2]},
                    {"id": "a3", "op": "cylinder", "d": 10, "h": 60, "pos": [-49, 0, -5], "hole": True}]}
    src = code("w", spec)
    assert "Pos(0, 0, a1_height) * extrude(" in src
    assert max(len(ln) for ln in src.splitlines() if "=P(" in ln) <= 100  # the signature wraps
    ns = {}
    exec(compile(src, "w.py", "exec"), ns)  # noqa: S102
    p = ns["w"]
    assert p.fn(**p.resolve({})).volume == pytest.approx(built(spec["ops"]).volume, rel=1e-9)
    assert p.fn(**p.resolve({"a1_height": 4})).bounding_box().max.Z == pytest.approx(27)
