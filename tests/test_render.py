"""render: offscreen pictures. Pixels are read back, so these test what an agent would see."""
from __future__ import annotations

import time

import numpy as np
import pytest

build123d = pytest.importorskip("build123d")
pytest.importorskip("vtkmodules")

from anyshape.context import Ctx, Host  # noqa: E402
from anyshape.model import Design  # noqa: E402
from anyshape.project import Project  # noqa: E402
from anyshape import render as R  # noqa: E402
from anyshape.render import engine as E  # noqa: E402

BG = np.array(E.BG)


def T(x=0.0, y=0.0, z=0.0):
    return [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z, 0, 0, 0, 1]


def png(path):
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB")).astype(int)


def ink(img, box=None):
    """Fraction of pixels that are not the background."""
    if box is not None:
        img = img[box[1]:box[3], box[0]:box[2]]
    return float((np.abs(img - BG).sum(-1) > 30).mean())


def centre(img, r=3):
    h, w, _ = img.shape
    return img[h // 2 - r:h // 2 + r, w // 2 - r:w // 2 + r].reshape(-1, 3).mean(0)


@pytest.fixture
def holder():
    bd = build123d
    return Design.of({
        "base": (bd.Box(200, 120, 10), {"world": T(0, 0, 5)}),
        "post": (bd.Cylinder(15, 200), {"world": T(0, 0, 110), "meta": {"color": "#57ab5a"}}),
        "cart": (bd.Box(60, 60, 80), {"world": T(80, 0, 50), "kind": "reference"}),
        "bolt": (bd.Cylinder(4, 30), {"world": T(-80, 40, 25), "kind": "bought"}),
    }, name="holder")


@pytest.fixture
def in_process(monkeypatch):
    """Draw here as the helper does, for tests that look inside it: its slot, its window."""
    from anyshape import background
    from anyshape.render import worker
    background.stay()
    monkeypatch.setattr(worker, "drawing", True)
    with worker.turn():
        yield
        R.close()


def test_sheet_is_default_and_fills_four_views(holder, tmp_path):
    files = R.render(holder, out=tmp_path)
    assert [f.name for f in files] == ["holder-sheet.png"]
    img = png(files[0])
    assert img.shape == (1000, 1400, 3)
    for box in ((0, 60, 700, 470), (700, 60, 1400, 470), (0, 560, 700, 970), (700, 560, 1400, 970)):
        assert ink(img, box) > 0.03, box


def test_single_views_and_size(holder, tmp_path):
    files = R.render(holder, views=("front", "top"), size=(320, 240), out=tmp_path)
    assert [f.name for f in files] == ["holder-front.png", "holder-top.png"]
    for f in files:
        img = png(f)
        assert img.shape == (240, 320, 3)
        assert ink(img) > 0.1


def test_views_differ(holder, tmp_path):
    a, b = (png(f) for f in R.render(holder, views=("front", "right"), size=(200, 160), out=tmp_path))
    assert np.abs(a - b).mean() > 2


def test_colour_from_meta_then_kind(tmp_path):
    bd = build123d
    red = Design.of({"p": (bd.Box(50, 50, 10), {"meta": {"color": "#ff0000"}})}, name="red")
    c = centre(png(R.render(red, views=("top",), size=(200, 200), out=tmp_path)[0]))
    assert c[0] > 150 and c[1] < 60 and c[2] < 60
    plain = Design.of({"p": bd.Box(50, 50, 10)}, name="plain")
    c = centre(png(R.render(plain, views=("top",), size=(200, 200), out=tmp_path)[0]))
    assert c[2] > c[0] + 40  # made parts are blue


def test_color_of_forms():
    from anyshape.model import Node
    assert E.color_of(Node("a", "a", "made", meta={"color": "#f00"})) == (1.0, 0.0, 0.0)
    assert E.color_of(Node("a", "a", "made", meta={"color": (255, 0, 0)})) == (1.0, 0.0, 0.0)
    assert E.color_of(Node("a", "a", "made", meta={"color": [0, 1, 0]})) == (0.0, 1.0, 0.0)
    bought = E.color_of(Node("a", "a", "bought", meta={"color": "nonsense"}))
    assert bought == tuple(x / 255 for x in E.KIND_COLOR["bought"])


def test_reference_is_translucent(tmp_path):
    bd = build123d
    d = Design.of({"ref": (bd.Box(50, 50, 50), {"kind": "reference"}),
                   "made": (bd.Box(50, 50, 50), {"world": T(0, 200, 0)})}, name="t")
    actors = E._actors(E.scene(d))
    ops = sorted({round(a.GetProperty().GetOpacity(), 2) for a in actors if a.GetProperty().GetLighting()})
    assert ops == [0.3, 1.0]


def test_highlight_and_hide(holder, tmp_path):
    img = png(R.render(holder, views=("top",), size=(300, 200), highlight=("post",), hide=("cart", "bolt"),
                       out=tmp_path)[0])
    c = centre(img)
    hl = np.array(E.HIGHLIGHT)
    assert np.abs(c - hl).max() < 70, c  # the post, seen from above, in the highlight colour
    items = E.scene(holder, hide=("cart", "bolt"))
    assert [i["node"].path for i in items] == ["base", "post"]


def test_hide_everything_is_an_error(holder, tmp_path):
    with pytest.raises(R.RenderError):
        R.render(holder, hide=("",), out=tmp_path)


def test_bad_view_and_section(holder, tmp_path):
    with pytest.raises(R.RenderError):
        R.render(holder, views=("diagonal",), out=tmp_path)
    for bad in ("w=3", "x=abc", "=4"):  # "x" alone is the middle
        with pytest.raises(R.RenderError):
            R.render(holder, section=bad, out=tmp_path)


def test_parse_section():
    assert E.parse_section("x=10") == (0, 10.0, -1.0)
    assert E.parse_section("y=-5") == (1, -5.0, 1.0)
    assert E.parse_section("-z=2") == (2, 2.0, 1.0)
    assert E.parse_section({"axis": "z", "offset": 1}) == (2, 1.0, -1.0)
    assert E.parse_section(("x", "3")) == (0, 3.0, -1.0)
    assert E.parse_section(None) is None


def test_section_is_capped(tmp_path):
    """Cut a box in half at x=0, look from +X: the cut face is filled, not a hollow shell."""
    bd = build123d
    d = Design.of({"b": (bd.Box(40, 40, 40), {"meta": {"color": "#00ff00"}})}, name="cut")
    img = png(R.render(d, views=("right",), size=(200, 200), section="x=0", out=tmp_path)[0])
    block = img[80:120, 80:120].reshape(-1, 3)
    colours, counts = np.unique(block, axis=0, return_counts=True)
    c = colours[counts.argmax()]
    assert abs(c[1] - 0.75 * 255) < 20 and c[0] < 40, c  # the flat cap colour
    assert (np.abs(block - c).sum(1) > 60).mean() > 0.05  # crossed by section lining
    # A section through nothing keeps or drops whole parts.
    keep = E._section_mappers(E.scene(d)[0], E.parse_section("x=30"))
    gone = E._section_mappers(E.scene(d)[0], E.parse_section("-x=30"))
    assert keep is None and gone == []  # whole parts keep their shared mappers


def test_section_hides_the_far_half(tmp_path):
    bd = build123d
    d = Design.of({"a": (bd.Box(20, 20, 20), {"world": T(-50, 0, 0)}),
                   "b": (bd.Box(20, 20, 20), {"world": T(50, 0, 0)})}, name="two")
    img = png(R.render(d, views=("front",), size=(400, 200), section="x=0", out=tmp_path)[0])
    left, right = ink(img, (0, 30, 200, 180)), ink(img, (200, 30, 400, 180))
    assert left > 0.05 and right < 0.01


def test_explode_moves_parts_off_what_they_stand_on(holder):
    near = {i["node"].path: i for i in E.scene(holder)}
    far = {i["node"].path: i for i in E.scene(holder, explode=1.0)}
    assert np.allclose(far["base"]["lo"], near["base"]["lo"])  # the first child stays
    for p in ("post", "bolt"):  # each stood on the base: now up and clear of it, straight up
        moved = far[p]["lo"] - near[p]["lo"]
        assert moved[2] > 0 and abs(moved[0]) < 1e-6 and abs(moved[1]) < 1e-6
        assert far[p]["lo"][2] > far["base"]["hi"][2] + 5
    assert np.allclose(far["cart"]["lo"], near["cart"]["lo"])  # a reference placed on nothing stays


def _on(**kw):
    return (build123d.Align.CENTER, build123d.Align.CENTER, build123d.Align.MIN)


def test_explode_separates_a_stack_in_stacking_order():
    """The paper towel holder: a base, two plates in its seat, a post through their holes into the
    base's socket, a cap over the post's end, and the roll on the post. They come apart upward in
    that order, nothing moves sideways, and the roll rides with the post."""
    bd = build123d
    on = _on()
    base = (bd.Cylinder(95, 16, align=on) - bd.Pos(0, 0, 6) * bd.Cylinder(83.5, 11, align=on)
            - bd.Pos(0, 0, 1) * bd.Cylinder(12.9, 6, align=on))
    plate = bd.Cylinder(82.5, 20, align=on) - bd.Cylinder(13.1, 20, align=on)
    roll = bd.Cylinder(70, 280, align=on) - bd.Cylinder(21, 280, align=on)
    d = Design.of({
        "base": (base, {"world": T()}),
        "plate1": (plate, {"world": T(0, 0, 6), "shape_key": "plate", "kind": "bought"}),
        "plate2": (plate, {"world": T(0, 0, 26), "shape_key": "plate", "kind": "bought"}),
        "post": (bd.Cylinder(12.7, 335, align=on), {"world": T(0, 0, 1), "kind": "bought"}),
        "cap": (bd.Cylinder(18, 30, align=on) - bd.Cylinder(12.9, 10, align=on), {"world": T(0, 0, 326)}),
        "roll": (roll, {"world": T(0, 0, 46), "kind": "reference", "meta": {"on": "post"}}),
    }, name="towel")
    near = {i["node"].path: i for i in E.scene(d)}
    far = {i["node"].path: i for i in E.scene(d, explode=1.0)}
    order = ["base", "plate1", "plate2", "post", "cap"]
    for a, b in zip(order, order[1:]):
        assert far[b]["lo"][2] > far[a]["hi"][2] + 5, (a, b)
    for p in near:
        assert np.allclose((far[p]["lo"] - near[p]["lo"])[:2], 0), p
    assert np.allclose(far["roll"]["lo"] - near["roll"]["lo"], far["post"]["lo"] - near["post"]["lo"])
    hidden = {i["node"].path: i for i in E.scene(d, explode=1.0, hide=("roll",))}
    assert np.allclose(hidden["cap"]["lo"], far["cap"]["lo"])  # the roll never sized the explosion


def test_a_peg_slides_out_of_its_hole():
    """Rays from a post along its axis pass through a plate's hole: faces parallel to the motion do
    not block it. Sideways, the plate holds it."""
    from anyshape.render import explode as X
    bd = build123d
    on = _on()
    d = Design.of({"plate": (bd.Cylinder(80, 20, align=on) - bd.Cylinder(13.1, 20, align=on), {}),
                   "post": (bd.Cylinder(12.7, 200, align=on), {"world": T(0, 0, -50)})}, name="peg")
    plate, post = (X.Unit(i["node"].path, [i], {}) for i in E.scene(d))
    assert not X.hit(post.pts(), plate.tris(), 2, 1.0, 1e-3)
    assert not X.hit(plate.pts(), post.tris(), 2, -1.0, 1e-3)
    assert X.hit(post.pts(), plate.tris(), 0, 1.0, 1e-3) or X.hit(plate.pts(), post.tris(), 0, -1.0, 1e-3)


def test_explode_takes_a_part_off_the_face_it_is_on():
    """A wheel bolted to a frame's side comes off sideways, not up."""
    bd = build123d
    d = Design.of({"frame": (bd.Box(200, 100, 40), {}),
                   "wheel": (bd.Box(60, 20, 60), {"world": T(0, 60, 0)})}, name="side")
    near = {i["node"].path: i for i in E.scene(d)}
    far = {i["node"].path: i for i in E.scene(d, explode=1.0)}
    moved = far["wheel"]["lo"] - near["wheel"]["lo"]
    assert moved[1] > 5 and abs(moved[0]) < 1e-6 and abs(moved[2]) < 1e-6


def test_labels_keep_the_order_of_their_points():
    ys = E.spread([10.0, 12.0, 13.0, 300.0, 390.0], 18.0, 44.0, 352.0)
    assert ys == sorted(ys) and all(b - a >= 18 - 1e-9 for a, b in zip(ys, ys[1:]))
    assert 44 <= ys[0] and ys[-1] <= 352
    assert E.spread([1.0] * 40, 18.0, 44.0, 352.0)[-1] <= 352  # too many to fit: packed evenly
    from vtkmodules.vtkRenderingCore import vtkRenderer
    targets = [(f"p{k}", np.array([0.0, 0.0, 40.0 * k])) for k in range(8)]
    _, up, right = E._basis("iso")
    placed = E.leader_labels(vtkRenderer(), targets, np.array([0.0, 0.0, 140.0]), up, right, 200.0, 600, 400)
    for side in (True, False):
        group = sorted((q for q in placed if (q[3] < 300) == side), key=lambda q: q[2])
        assert [q[4] for q in group] == sorted(q[4] for q in group)  # leaders on a side never cross
    assert {q[3] < 300 for q in placed} == {True, False}  # points on one line still use both sides


def test_instances_share_one_mesh_and_mapper():
    bd = build123d
    bolt = bd.Cylinder(3, 20)
    parts = {f"b{i}": (bolt, {"shape_key": "bolt", "world": T(i * 10, 0, 0)}) for i in range(50)}
    d = Design.of(parts, name="bolts")
    items = E.scene(d)
    assert len({id(i["mesh"]) for i in items}) == 1
    surf = [a for a in E._actors(items) if a.GetProperty().GetLighting()]
    assert len(surf) == 50 and len({id(a.GetMapper()) for a in surf}) == 1


def test_mesh_cache_is_bounded(monkeypatch):
    bd = build123d
    monkeypatch.setattr(E, "MAX_MESHES", 3)
    d = Design.of({f"p{i}": bd.Box(1 + i, 1, 1) for i in range(6)}, name="many")
    E.scene(d)
    assert len(E._cache) <= 3
    monkeypatch.setattr(E, "MAX_BYTES", 1)  # a byte bound too; the newest entry always stays
    E.scene(d)
    assert len(E._cache) == 1 and E._cache_bytes[0] == next(iter(E._cache.values()))["bytes"]


def test_fifty_parts_under_two_seconds(tmp_path):
    bd = build123d
    shapes = [bd.Box(10 + i, 10, 10) for i in range(5)] + [bd.Cylinder(4, 20 + i) for i in range(5)]
    parts = {f"p{i}": (shapes[i % 10], {"shape_key": f"s{i % 10}", "world": T(i % 10 * 30, i // 10 * 30, 0)})
             for i in range(50)}
    d = Design.of(parts, name="fifty")
    R.render(d, views=("iso",), size=(64, 64), out=tmp_path)  # warm the kernel and the window
    d = Design.of(parts, name="fifty")
    for n in d.leaves():
        d.mesh(n)  # tessellation is geom's and cached by the provider; this times render's own work
    t = time.perf_counter()
    R.render(d, out=tmp_path)
    assert time.perf_counter() - t < 2.0


def test_subtree_and_file_names(tmp_path):
    from anyshape.model import Node
    bd = build123d
    root = Node("", "top", "assembly")
    arm = Node("arm", "arm", "assembly")
    arm.children.append(Node("arm/link", "link", "made", shape_key="k1"))
    root.children += [arm, Node("base", "base", "made", shape_key="k2", world=T(0, 0, -50))]
    from anyshape.model import StaticProvider
    d = Design(None, root, StaticProvider({"k1": bd.Box(10, 10, 100), "k2": bd.Box(80, 80, 5)}))
    f = R.render(d, "arm", views=("iso",), out=tmp_path)[0]
    assert f.name == "top-arm-iso.png"
    assert [i["node"].path for i in E.scene(d, "arm")] == ["arm/link"]


class _Host(Host):
    def __init__(self, design):
        self.d = design

    def design(self, project):
        return self.d


def _ctx(tmp_path, design):
    Project(tmp_path, {"name": "cmdtest"}).save()
    design.project = Project.load(tmp_path)
    out, err = [], []
    return Ctx(_Host(design), str(tmp_path), out=out.append, err=err.append), out, err


def test_command_rows(holder, tmp_path):
    from anyshape.commands import render as cmd
    ctx, out, err = _ctx(tmp_path, holder)
    assert cmd.run(["--view", "iso,front", "--size", "300x200", "--highlight", "post"], ctx) == 0, err
    assert out[0] == "render file=out/renders/cmdtest-iso.png px=300x200"
    assert out[1] == "render file=out/renders/cmdtest-front.png px=300x200"
    assert out[2].startswith("done files=2 ms=")
    assert png(tmp_path / "out/renders/cmdtest-iso.png").shape == (200, 300, 3)


def test_command_errors(holder, tmp_path):
    from anyshape.commands import render as cmd
    ctx, out, err = _ctx(tmp_path, holder)
    assert cmd.run(["--size", "big"], ctx) == 2 and "usage" in err[-1]
    assert cmd.run(["nowhere"], ctx) == 2 and "no_node" in err[-1]
    assert cmd.run(["--hide", "pots"], ctx) == 2 and "post" in err[-1]
    assert cmd.run(["--section", "q=1"], ctx) == 2 and "render" in err[-1]
    assert cmd.run(["--view", "sideways"], ctx) == 2
    assert out == []


def test_turntable_strip(holder, tmp_path):
    f = R.render(holder, views=("turntable",), size=(800, 400), out=tmp_path)[0]
    img = png(f)
    assert f.name == "holder-turntable.png" and img.shape == (400, 800, 3)
    cells = [img[y:y + 200, x:x + 200] for y in (0, 200) for x in (0, 200, 400, 600)]
    assert all(ink(c[30:190]) > 0.03 for c in cells)
    assert R.diff(cells[0], cells[2])["changed"] > 0.01  # the front and the right differ
    views = E.turntable(8)
    assert views[0][1][0][1] < -0.8 and views[2][1][0][0] > 0.8  # starts at the front, turns to the right


def test_labels_with_leader_lines(holder, tmp_path):
    plain, named = (png(R.render(holder, views=("iso",), size=(600, 400), out=tmp_path / k, labels=lab)[0])
                    for k, lab in (("a", False), ("b", True)))
    assert R.diff(plain, named)["changed"] > 0.005
    from vtkmodules.vtkRenderingCore import vtkRenderer
    items = E.scene(holder)
    lo, hi = E._bounds(items)
    from anyshape.render import _targets
    targets = _targets(items, "", True)
    assert [t[0] for t in targets] == ["base", "post", "cart", "bolt"]
    eye, up, right = E._basis("iso")
    placed = E.leader_labels(vtkRenderer(), targets, (lo + hi) / 2, up, right, 200.0, 600, 400)
    for side in (True, False):
        ys = sorted(q[4] for q in placed if (q[3] >= 300) == side)
        assert all(b - a >= 17.9 for a, b in zip(ys, ys[1:]))  # no two labels on a side overlap
    assert [t[0] for t in _targets(items, "", ("post",))] == ["post"]


def test_thumbnails_one_per_distinct_part(tmp_path):
    bd = build123d
    bolt = bd.Cylinder(3, 20)
    d = Design.of({"plate": bd.Box(80, 40, 4),
                   "b1": (bolt, {"shape_key": "bolt", "world": T(10, 0, 0)}),
                   "b2": (bolt, {"shape_key": "bolt", "world": T(-10, 0, 0)})}, name="kit")
    files = R.thumbnails(d, out=tmp_path)
    assert [f.name for f in files] == ["kit-plate.png", "kit-b1.png"]
    for f in files:
        img = png(f)
        assert img.shape == (120, 160, 3) and ink(img) > 0.1  # each part fills its own picture


def test_diff(tmp_path):
    a = np.zeros((20, 30, 3), np.uint8)
    b = a.copy()
    b[5:8, 10:12] = 200
    r = R.diff(a, b, out=tmp_path / "d.png")
    assert r["same_size"] and r["bbox"] == [10, 5, 12, 8] and r["max"] == 200
    assert abs(r["changed"] - 6 / 600) < 1e-9 and png(r["file"]).shape == (20, 30, 3)
    assert R.diff(a, a)["changed"] == 0.0 and R.diff(a, a)["bbox"] is None
    assert R.diff(a, np.zeros((10, 10, 3), np.uint8))["same_size"] is False


def test_render_is_repeatable_and_window_reused(holder, tmp_path, in_process):
    a = R.render(holder, views=("iso",), size=(200, 150), out=tmp_path / "a")[0]
    win = E._win
    b = R.render(holder, views=("iso",), size=(200, 150), out=tmp_path / "b")[0]
    assert E._win is win
    assert R.diff(a, b)["changed"] == 0.0
    R.close()
    assert E._win is None and not E._cache
    c = R.render(holder, views=("iso",), size=(200, 150), out=tmp_path / "c")[0]
    assert R.diff(a, c)["changed"] < 0.001


def test_command_thumbs_and_labels(holder, tmp_path):
    from anyshape.commands import render as cmd
    ctx, out, err = _ctx(tmp_path, holder)
    assert cmd.run(["--thumbs"], ctx) == 0, err
    assert out[0] == "render file=out/renders/thumbs/cmdtest-base.png px=160x120"
    assert len(out) == 5
    out.clear()
    assert cmd.run(["--view", "iso", "--label", "post", "--size", "200x150"], ctx) == 0, err
    assert out[0] == "render file=out/renders/cmdtest-iso.png px=200x150"
    assert cmd.run(["--label", "nope"], ctx) == 2 and "no_node" in err[-1]


def test_a_part_without_a_mesh_is_named_not_fatal(tmp_path):
    from anyshape.model import Node, StaticProvider
    bd = build123d
    root = Node("", "top", "assembly")
    root.children += [Node("good", "good", "made", shape_key="g"),
                      Node("bad", "bad", "made", shape_key="missing"),
                      Node("failed", "failed", "made", shape_key=None)]  # a build error leaves no key
    d = Design(None, root, StaticProvider({"g": bd.Box(30, 30, 30)}))
    skipped = []
    assert [i["node"].path for i in E.scene(d, skipped=skipped)] == ["good"]
    assert [p for p, _ in skipped] == ["bad"]
    plain = png(R.render(d, views=("iso",), size=(400, 300), out=tmp_path / "a")[0])
    ok = Design(None, Node("", "top", "assembly", children=[root.children[0]]), d.provider)
    clean = png(R.render(ok, views=("iso",), size=(400, 300), out=tmp_path / "b")[0])
    r = R.diff(plain, clean)
    assert r["bbox"] is not None and r["bbox"][1] > 250  # only the note at the bottom differs
    only_bad = Design(None, Node("", "top", "assembly", children=[root.children[1]]), d.provider)
    with pytest.raises(R.RenderError, match="bad"):
        R.render(only_bad, out=tmp_path)


def test_label_anchor_sits_on_material():
    bd = build123d
    ring = bd.Cylinder(50, 10) - bd.Cylinder(40, 10)
    d = Design.of({"ring": ring}, name="r")
    from anyshape.render import _targets
    (name, p), = _targets(E.scene(d), "", True)
    assert name == "ring" and 39.9 <= float(np.hypot(p[0], p[1])) <= 50.1  # on the ring, not in the hole


def test_render_off_the_main_thread(holder, tmp_path):
    """The daemon answers on request threads; on macOS a render window made there would abort."""
    import threading
    res = {}

    def go():
        try:
            res["files"] = R.render(holder, views=("iso",), size=(200, 150), out=tmp_path / "t")
            res["thumbs"] = R.thumbnails(holder, out=tmp_path / "th")
            R.render(holder, views=("nope",), out=tmp_path)
        except Exception as e:
            res["err"] = e

    t = threading.Thread(target=go)
    t.start()
    t.join(120)
    assert isinstance(res.get("err"), R.RenderError) and "nope" in str(res["err"])
    main = R.render(holder, views=("iso",), size=(200, 150), out=tmp_path / "m")[0]
    # The same drawing, not the same pixels: in a full suite other modules' windows share this
    # process's graphics state, which shifts antialiasing a little. A blank, moved or wrongly
    # framed picture from the child still fails.
    a, b = png(res["files"][0]), png(main)
    assert a.shape == b.shape and ink(a) > 0.05
    assert abs(ink(a) - ink(b)) < 0.2 * ink(b)
    assert R.diff(a, b, tol=48)["changed"] < 0.1
    assert [f.name for f in res["thumbs"]] == ["holder-base.png", "holder-post.png", "holder-cart.png", "holder-bolt.png"]


def test_light_background_for_paper(holder, tmp_path):
    f = R.render(holder, views=("iso",), size=(300, 200), out=tmp_path, background="light", labels=True)[0]
    img = png(f)
    assert img[100, 2].tolist() == [255, 255, 255]
    text = img[:30, :150]  # the title is dark on paper
    assert text.min() < 80
    t = R.thumbnails(holder, out=tmp_path / "t", background="light")[0]
    assert png(t)[0, 0].tolist() == [255, 255, 255]
    assert E.T == E.THEMES["dark"]  # the window's theme is back
    with pytest.raises(R.RenderError):
        R.render(holder, out=tmp_path, background="sepia")
    dark = png(R.render(holder, views=("iso",), size=(300, 200), out=tmp_path / "d")[0])
    assert dark[100, 2].tolist() == list(E.BG)


def test_labels_on_a_leaf_and_in_a_subtree(tmp_path):
    from anyshape.model import Node, StaticProvider
    from anyshape.render import _targets
    bd = build123d
    root = Node("", "top", "assembly")
    arm = Node("arm", "arm", "assembly")
    arm.children += [Node("arm/upper", "upper", "made", shape_key="u", world=T(0, 0, 50)),
                     Node("arm/lower", "lower", "made", shape_key="u")]
    root.children.append(arm)
    d = Design(None, root, StaticProvider({"u": bd.Box(10, 10, 40)}))
    assert [t[0] for t in _targets(E.scene(d), "", True)] == ["arm"]
    assert [t[0] for t in _targets(E.scene(d, "arm"), "arm", True)] == ["upper", "lower"]
    assert [t[0] for t in _targets(E.scene(d, "arm/upper"), "arm/upper", True)] == ["upper"]
    assert R.render(d, "arm/upper", views=("front",), size=(120, 160), labels=True, out=tmp_path)[0].name == "top-arm-upper-front.png"


def test_command_explode_section_hide(holder, tmp_path):
    from anyshape.commands import render as cmd
    ctx, out, err = _ctx(tmp_path, holder)
    assert cmd.run(["--view", "iso", "--explode", "0.5", "--section", "y=0", "--hide", "cart", "--light"], ctx) == 0, err
    assert out[0] == "render file=out/renders/cmdtest-iso.png px=1400x1000"
    assert cmd.run(["--explode", "much"], ctx) == 2 and "usage" in err[-1]


def test_silhouettes_outline_curved_sides(tmp_path, monkeypatch, in_process):
    bd = build123d
    d = Design.of({"post": bd.Cylinder(15, 200)}, name="s")
    assert len(E.silhouettes(E.scene(d), "front")) == 1
    # Instances with one rotation share one outline.
    parts = {f"p{i}": (bd.Cylinder(3, 20), {"shape_key": "c", "world": T(i * 10, 0, 0)}) for i in range(20)}
    sil = E.silhouettes(E.scene(Design.of(parts, name="m")), "front")
    assert len(sil) == 20 and len({id(a.GetMapper()) for a in sil}) == 1
    with_ = png(R.render(d, views=("front",), size=(200, 300), background="light", out=tmp_path / "a")[0])
    monkeypatch.setattr(E, "silhouettes", lambda *a, **k: [])
    without = png(R.render(d, views=("front",), size=(200, 300), background="light", out=tmp_path / "b")[0])
    r = R.diff(with_, without)
    assert r["changed"] > 0.002 and r["bbox"][3] - r["bbox"][1] > 150  # two lines the height of the post


def test_orbit_views(holder, tmp_path):
    eye, up = E.orbit(0, 0)
    assert np.allclose(eye, (0, -1, 0), atol=1e-9)  # azimuth 0 is the front
    assert np.allclose(E.orbit(90, 0)[0], E.VIEWS["right"][0], atol=1e-9)
    assert E.parse_orbit("iso") is None and E.parse_orbit("a/b") is None
    f, g = R.render(holder, views=("30/20", "front", "front"), size=(200, 150), out=tmp_path, explode=0.3)
    assert f.name == "holder-az30-el20.png" and g.name == "holder-front.png"  # repeats drawn once
    front = R.render(holder, views=("0/0",), size=(200, 150), out=tmp_path / "o")[0]
    assert R.diff(front, R.render(holder, views=("front",), size=(200, 150), out=tmp_path / "p")[0],
                  )["bbox"][3] <= 40  # same picture but for the view's name at the top


def test_dark_parts_stay_legible():
    bg = [x / 255 for x in E.BG]
    charcoal = (0x2D / 255, 0x33 / 255, 0x3B / 255)
    assert E._gap(E.legible(charcoal), bg) >= 0.3 - 1e-9
    for c in ((1.0, 0.0, 0.0), tuple(x / 255 for x in E.KIND_COLOR["made"])):
        assert E.legible(c) == c  # already clear of the background: unchanged
    with E.use_theme("light"):
        assert max(E.legible((0.97, 0.97, 0.97))) <= 1 - 0.3 + 1e-9


def test_labels_land_outside_the_drawing(holder):
    from vtkmodules.vtkRenderingCore import vtkRenderer
    from anyshape.render import _targets
    items = E.scene(holder)
    lo, hi = E._bounds(items)
    _, up, right = E._basis("front")
    scale = E.fit_scale(lo, hi, "front", 1.5, 1.4)
    placed = E.leader_labels(vtkRenderer(), _targets(items, "", True), (lo + hi) / 2, up, right, scale,
                             600, 400, box=(lo, hi))
    px = 400 / (2 * scale)
    half_w = (hi - lo)[0] / 2 * px
    for _, x, y, lx, ly in placed:
        assert abs(lx - 300) >= min(half_w, 292) - 1 or ly <= 8 or ly >= 400 - 44 - 1 or abs(ly - 200) > (hi - lo)[2] / 2 * px


def _rss_mb() -> float:
    import os
    import subprocess
    return int(subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True).stdout) / 1024


def test_repeated_renders_do_not_grow(holder, tmp_path, in_process):
    """A helper draws every part of a design: the window, mappers and caches must not pile up."""
    def burst(n):
        for k in range(n):
            R.render(holder, views=("sheet",), size=(400, 300), out=tmp_path, section=("x=10" if k % 2 else None),
                     labels=bool(k % 3), explode=0.2 * (k % 2))
            R.thumbnails(holder, out=tmp_path / "t")
    burst(6)
    before = _rss_mb()
    burst(30)
    assert _rss_mb() - before < 40


def test_assembly_colour_reaches_its_parts(tmp_path):
    from anyshape.model import Node, StaticProvider
    bd = build123d
    root = Node("", "top", "assembly")
    wheel = Node("wheel", "wheel", "assembly", meta={"color": "#ff0000"})
    wheel.children += [Node("wheel/rim", "rim", "made", shape_key="k"),
                       Node("wheel/hub", "hub", "made", shape_key="k", meta={"color": "#00ff00"})]
    root.children += [wheel, Node("frame", "frame", "made", shape_key="k")]
    d = Design(None, root, StaticProvider({"k": bd.Box(10, 10, 10)}))
    got = {i["node"].path: E.color_of(i["node"], 0, i["color"]) for i in E.scene(d)}
    assert got["wheel/rim"] == (1.0, 0.0, 0.0) and got["wheel/hub"] == (0.0, 1.0, 0.0)
    assert got["frame"] == tuple(x / 255 for x in E.KIND_COLOR["made"])
    assert E.scene(d, "wheel/rim")[0]["color"] == "#ff0000"  # inherited from above the subtree too


def test_explode_level_by_level():
    """A sub-assembly comes off as one, then its own parts come apart inside it."""
    from anyshape.model import Node, StaticProvider
    bd = build123d
    root = Node("", "car", "assembly")
    wheel = Node("wheel", "wheel", "assembly")
    wheel.children += [Node("wheel/hub", "hub", "made", shape_key="k", world=T(0, 0, 10)),
                       Node("wheel/cap", "cap", "made", shape_key="k", world=T(0, 0, 20))]
    root.children += [Node("body", "body", "made", shape_key="k", world=T(0, 0, 0)), wheel]
    d = Design(None, root, StaticProvider({"k": bd.Box(10, 10, 10)}))
    near = {i["node"].path: i for i in E.scene(d)}
    far = {i["node"].path: i for i in E.scene(d, explode=1.0)}
    assert np.allclose(far["body"]["lo"], near["body"]["lo"])
    assert far["wheel/hub"]["lo"][2] > far["body"]["hi"][2] + 0.5
    assert far["wheel/cap"]["lo"][2] > far["wheel/hub"]["hi"][2] + 0.5


def test_explode_frees_parts_hidden_at_the_centre():
    """Four screws at the origin of their bracket: each goes up, staggered, none stays inside."""
    from anyshape.model import Node, StaticProvider
    bd = build123d
    root = Node("", "stand", "assembly")
    root.children.append(Node("plate", "plate", "made", shape_key="plate"))
    br = Node("bracket", "bracket", "assembly", world=T(0, 0, 10))
    br.children.append(Node("bracket/body", "body", "made", shape_key="br", world=T(0, 0, 10)))
    br.children += [Node(f"bracket/s{j}", f"s{j}", "bought", shape_key="screw", world=T(0, 0, 10)) for j in range(4)]
    root.children.append(br)
    d = Design(None, root, StaticProvider({"plate": bd.Box(80, 80, 4), "br": bd.Box(30, 30, 20),
                                          "screw": bd.Cylinder(2, 10)}))
    far = {i["node"].path: i for i in E.scene(d, explode=1.0)}
    zs = sorted(far[f"bracket/s{j}"]["lo"][2] for j in range(4))
    assert zs[0] > far["bracket/body"]["hi"][2]  # every screw clear of the bracket
    assert all(b - a > 5 for a, b in zip(zs, zs[1:]))  # and of each other


def test_a_section_past_everything_says_so(holder, tmp_path):
    with pytest.raises(R.RenderError, match="removes every part"):
        R.render(holder, section="x=-500", out=tmp_path)  # keeps x <= -500: nothing there
    assert R.render(holder, section="-x=-500", views=("iso",), size=(100, 80), out=tmp_path)  # keeps all


def test_header_size_is_the_measured_size(holder):
    """The size on the picture is the one measure, tree and the report give: made and bought
    parts, without the reference objects drawn beside them."""
    from anyshape.render import _extent
    items = E.scene(holder)
    lo, hi = E._bounds([i for i in items if i["node"].kind != "reference"])
    assert np.allclose(_extent(holder, "", items, (), 0.0), hi - lo, atol=0.01)  # the cart left out
    holder.root.props.clear()
    lo, hi = E._bounds(items)
    assert np.allclose(_extent(holder, "", items, (), 0.0), hi - lo)  # unmeasured: the drawn box


def test_command_keeps_the_far_side_with_a_minus(holder, tmp_path):
    """`--section -y=0` is the other half, not an unknown option."""
    from anyshape.commands import render as cmd
    assert cmd._join(["--section", "-y=0", "--light"]) == ["--section=-y=0", "--light"]
    assert cmd._join(["--section", "x=5"]) == ["--section", "x=5"]


def test_sheet_orthographic_views_share_a_scale(tmp_path):
    """Front, top and right of a sheet are drawn at one scale, so a long part reads long in each."""
    bd = build123d
    d = Design.of({"bar": (bd.Box(300, 40, 40), {})}, name="bar")
    img = png(R.render(d, out=tmp_path, size=(800, 600))[0])
    def width(box):
        cols = np.nonzero((np.abs(img[box[1]:box[3], box[0]:box[2]] - BG).sum(-1) > 30).any(0))[0]
        return cols.max() - cols.min()
    front, top = width((400, 60, 800, 260)), width((0, 360, 400, 560))
    assert abs(front - top) <= 3  # the bar's 300 mm is the same length in both


def test_fit_frames_the_parts_not_their_shared_box():
    """Two bars at opposite corners: in iso, one box round both reaches far past them; the parts'
    own corners frame them tighter, and the camera centres on what is drawn."""
    from vtkmodules.vtkRenderingCore import vtkRenderer
    bd = build123d
    d = Design.of({"a": (bd.Box(400, 20, 20), {"world": T(0, 0, 0)}),
                   "b": (bd.Box(20, 20, 400), {"world": T(210, 300, 200)})}, name="two")
    items = E.scene(d)
    lo, hi = E._bounds(items)
    tight = E.fit_scale(lo, hi, "iso", 1.4, 1.0, E.corners(items))
    assert tight < 0.95 * E.fit_scale(lo, hi, "iso", 1.4, 1.0)
    scale, up, right, mid = E._camera(vtkRenderer(), lo, hi, "iso", 1.4, 1.0, None, E.corners(items))
    pr = E.corners(items) @ right - mid @ right
    assert abs(pr.min() + pr.max()) < 1e-6  # centred across the view


def test_section_without_an_offset_cuts_through_the_middle(tmp_path):
    bd = build123d
    d = Design.of({"a": (bd.Box(20, 20, 20), {"world": T(100, 0, 0)}),
                   "b": (bd.Box(20, 20, 20), {"world": T(200, 0, 0)})}, name="two")
    assert E.parse_section("x")[1] is None and E.parse_section("-y=mid")[1] is None
    mid = png(R.render(d, views=("front",), size=(400, 200), section="x", out=tmp_path / "m")[0])
    left, right = ink(mid, (0, 40, 200, 170)), ink(mid, (200, 40, 400, 170))
    assert left > 0.05 and right < 0.01  # x <= 150 kept: a, not b
    flip = png(R.render(d, views=("front",), size=(400, 200), section="-x", out=tmp_path / "f")[0])
    assert ink(flip, (0, 40, 200, 170)) < 0.01 < ink(flip, (200, 40, 400, 170))
    with pytest.raises(R.RenderError, match="not a number"):
        R.render(d, section="x=far", out=tmp_path)


@pytest.mark.parametrize("seed", range(12))
def test_explode_property_random_piles(seed):
    """Random piles of boxes, overlapping and touching: the first stays, k scales the moves
    linearly, and at k = 1 no two parts overlap."""
    bd = build123d
    rng = np.random.default_rng(seed)
    parts = {}
    for k in range(int(rng.integers(2, 12))):
        sx, sy, sz = rng.integers(5, 60, 3).astype(float)
        x, y, z = (rng.integers(-3, 4, 3) * 15).astype(float)
        parts[f"p{k}"] = (bd.Box(sx, sy, sz), {"world": T(x, y, z), "shape_key": f"s{k}"})
    d = Design.of(parts, name="pile")
    a, f, h = ({i["node"].path: i for i in E.scene(d, explode=k)} for k in (0.0, 1.0, 0.5))
    assert np.allclose(f["p0"]["lo"], a["p0"]["lo"])
    for p in a:
        assert np.allclose(h[p]["lo"] - a[p]["lo"], 0.5 * (f[p]["lo"] - a[p]["lo"]), atol=1e-6)
    ps = list(f)
    for i in range(len(ps)):
        for j in range(i + 1, len(ps)):
            o = np.minimum(f[ps[i]]["hi"], f[ps[j]]["hi"]) - np.maximum(f[ps[i]]["lo"], f[ps[j]]["lo"])
            assert not (o > 0.5).all(), (ps[i], ps[j])


def test_a_thousand_instances_keep_their_outlines():
    bd = build123d
    pin = bd.Cylinder(2, 10)
    parts = {f"p{i}": (pin, {"shape_key": "pin", "world": T(i % 40 * 6, i // 40 * 6, 0)}) for i in range(1000)}
    sil = E.silhouettes(E.scene(Design.of(parts, name="pins")), "front")
    assert len(sil) == 1000 and len({id(a.GetMapper()) for a in sil}) == 1  # one outline, shared


@pytest.mark.parametrize("k", [float("nan"), float("inf"), -1.0, 11.0, "far"])
def test_explode_out_of_range_says_so(holder, tmp_path, k):
    with pytest.raises(R.RenderError, match="explode"):
        R.render(holder, explode=k, out=tmp_path)


def test_non_finite_and_negative_values_are_named(holder, tmp_path):
    for kw in ({"views": ("nan/nan",)}, {"views": ("inf/10",)}, {"section": "x=nan"}, {"section": "z=inf"}):
        with pytest.raises(R.RenderError):
            R.render(holder, out=tmp_path, **kw)
    from anyshape.commands import render as cmd
    assert cmd._join(["--size", "-5x5"]) == ["--size=-5x5"]
    assert cmd._join(["--explode", "-1"]) == ["--explode=-1"]
    assert cmd._join(["--explode", "0.5", "--hide", "a"]) == ["--explode", "0.5", "--hide", "a"]


def test_explode_in_the_render_process(holder, tmp_path):
    """Off the main thread the picture is drawn by a child with meshes only: the explode's ray
    tests must work from those meshes too."""
    import threading
    res = {}

    def go():
        try:
            res["f"] = R.render(holder, views=("iso",), size=(300, 200), explode=1.0, labels=True,
                                out=tmp_path / "c")
        except Exception as e:  # noqa: BLE001
            res["err"] = e

    t = threading.Thread(target=go)
    t.start()
    t.join(120)
    assert "err" not in res, res.get("err")
    here = R.render(holder, views=("iso",), size=(300, 200), explode=1.0, labels=True, out=tmp_path / "m")[0]
    a, b = png(res["f"][0]), png(here)
    assert abs(ink(a) - ink(b)) < 0.2 * ink(b) and R.diff(a, b, tol=48)["changed"] < 0.1


def test_cold_sheet_of_fifty_distinct_parts(tmp_path):
    """Meshing included: 0.46 s measured at 05:00 under fleet load. The bound is loose for a busy
    machine; a mesher that wrote a file per part again (0.5 s each, 25 s) would fail it."""
    bd = build123d
    parts = {f"p{k}": (bd.Box(10 + k, 12, 8) - bd.Cylinder(3, 8) if k % 2 else bd.Cylinder(4 + k * 0.2, 20 + k),
                       {"world": T((k % 10) * 60, (k // 10) * 60, 0)}) for k in range(50)}
    d = Design.of(parts, name="fifty")
    t = time.perf_counter()
    R.render(d, out=tmp_path)
    assert time.perf_counter() - t < 8.0
