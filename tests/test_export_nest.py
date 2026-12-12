import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from anyshape.export import nest


def test_five_rectangles(tmp_path):
    parts = [("a", 400, 300), ("b", 400, 300), ("c", 300, 200), ("d", 600, 100), ("e", 250, 250)]
    size, gap = (1000, 500), 5
    sheets = nest.pack(parts, size, gap)
    flat = [p for s in sheets for p in s]
    assert sorted(p["name"] for p in flat) == list("abcde")
    for s in sheets:
        for p in s:
            assert p["x"] >= gap and p["y"] >= gap
            assert p["x"] + p["w"] <= size[0] - gap and p["y"] + p["h"] <= size[1] - gap
        for i, p in enumerate(s):
            for q in s[i + 1:]:
                assert (p["x"] + p["w"] + gap <= q["x"] or q["x"] + q["w"] + gap <= p["x"]
                        or p["y"] + p["h"] + gap <= q["y"] or q["y"] + q["h"] + gap <= p["y"])
    rows = nest.write(sheets, size, tmp_path)
    assert len(rows) == len(sheets) and all((tmp_path / f"sheet_{i}.dxf").exists() for i in range(1, len(rows) + 1))
    total = sum(w * h for _, w, h in parts) / (size[0] * size[1])
    assert abs(sum(r["used"] for r in rows) - total) < 1e-9


def _clear(sheets: list, size: tuple, gap: float) -> None:
    """Every box inside the sheet's margin and `gap` clear of every other on its sheet."""
    for s in sheets:
        for i, p in enumerate(s):
            assert p["x"] >= gap - 1e-9 and p["y"] >= gap - 1e-9
            assert p["x"] + p["w"] <= size[0] - gap + 1e-9 and p["y"] + p["h"] <= size[1] - gap + 1e-9
            for q in s[i + 1:]:
                assert (p["x"] + p["w"] + gap <= q["x"] + 1e-9 or q["x"] + q["w"] + gap <= p["x"] + 1e-9
                        or p["y"] + p["h"] + gap <= q["y"] + 1e-9 or q["y"] + q["h"] + gap <= p["y"] + 1e-9)


def test_three_hundred_random_parts_stay_clear_and_dense():
    import random
    rnd = random.Random(7)
    parts = [(f"p{i}", rnd.uniform(10, 200), rnd.uniform(10, 120)) for i in range(300)]
    size, gap = (1220, 610), 3
    sheets = nest.pack(parts, size, gap)
    assert sorted(p["name"] for s in sheets for p in s) == sorted(n for n, _, _ in parts)
    _clear(sheets, size, gap)
    area = sum(w * h for _, w, h in parts) / (size[0] * size[1])
    assert len(sheets) <= area / 0.8 + 1  # every sheet but the last at least 80% parts
    assert all(nest.used(s, size) > 0.8 for s in sheets[:-1])


def test_size_of():
    assert nest.size_of("1220x2440") == (1220.0, 2440.0) and nest.size_of("600X300.5") == (600.0, 300.5)
    for bad in ("", "12", "axb", "0x10", "10x-1"):
        with pytest.raises(ValueError):
            nest.size_of(bad)


# -- the glider: five foam patterns, the wing twice -------------------------------------------------
EX = Path(__file__).resolve().parents[1] / "examples"
RUDDER = 18 + 4 + 5 + 120 - 42  # tail_z + FOAM_T + FIN_H - RUDDER_Z0 in examples/glider/design.py
PATTERNS = {"wing_r": (150, 399, 2), "stab": (60, 300, 1), "fin": (60, 120, 1), "elevator": (30, 300, 1),
            "rudder": (30, RUDDER, 1)}  # chord, length, how many: the design's numbers
AREA = sum(a * b * q for a, b, q in PATTERNS.values())


def _rows(out: list) -> list[dict]:
    return [json.loads(ln) for ln in out if ln.startswith("{")]


def _cut(f: Path) -> tuple[list, list]:
    """The CUT layer's entity boxes and every vertex of the file, from the DXF itself."""
    import ezdxf
    from ezdxf import bbox
    doc = ezdxf.readfile(f)
    msp = doc.modelspace()
    cut = [e for e in msp if e.dxf.layer == "CUT"]
    stock = [e for e in msp if e.dxf.layer == "STOCK"]
    return [bbox.extents([e]) for e in cut], [bbox.extents(stock)]


def _labels(*files: Path) -> list:
    import ezdxf
    return sorted(e.dxf.text for f in files for e in ezdxf.readfile(f).modelspace() if e.dxf.layer == "LABEL")


def test_glider_nests_its_foam_patterns(run, tmp_path):
    d = tmp_path / "glider"
    shutil.copytree(EX / "glider", d, ignore=shutil.ignore_patterns("out", ".anyshape", "__pycache__"))
    W, H, gap = 762, 508, 5  # a 20 x 30 in foam board, as the design's FOAM_G_CM3 comment says
    code, out, err = run(d, "export", "--nest", f"{W}x{H}", "--gap", str(gap), json_mode=True)
    assert code == 0, err
    rows = _rows(out)
    [stock] = [r for r in rows if r["_"] == "nest"]
    sheets = [r for r in rows if r["_"] == "sheet"]
    assert stock["material"] == "foam_board" and stock["t"] == 5 and stock["pieces"] == 6
    assert stock["sheets"] == len(sheets) == 1  # 157050 mm2 of parts on a 387096 mm2 board
    assert stock["used"] == pytest.approx(AREA / (W * H), abs=1e-3)
    assert stock["sheet_usd"] > 0 and stock["sheet_usd_kind"] == "estimate"
    f = d / sheets[0]["file"]
    assert f.parent == d / "out" / "nest" and f.suffix == ".dxf"
    boxes, [sheet] = _cut(f)
    assert sheet.extmin.x == pytest.approx(0) and sheet.extmax.x == pytest.approx(W)
    assert len(boxes) == 6 * 4 or len(boxes) == 6  # four lines or one polyline a rectangle
    for b in boxes:
        assert b.extmin.x >= gap - 1e-3 and b.extmin.y >= gap - 1e-3
        assert b.extmax.x <= W - gap + 1e-3 and b.extmax.y <= H - gap + 1e-3
    assert _labels(f) == ["elevator", "fin", "rudder", "stab", "wing_l", "wing_r"]  # each piece by its node
    record = json.loads((d / "out" / "nest" / "nest.json").read_text())
    assert record["stocks"][0]["sheets"] == 1
    wing = nest.sheets_of(d / "out", "wing_l")
    assert wing is not None and wing["sheets"] == 1 and sum(wing["parts"].values()) == 6
    seen = SimpleNamespace(project=SimpleNamespace(out=d / "out"), rev=record["rev"])
    share = W * H / 1e6 * (150 * 399) / AREA  # one sheet, shared by true area
    assert nest.share_m2(seen, "wing_l") == pytest.approx(share, rel=1e-4)
    assert nest.share_m2(seen, "pod") is None  # printed, never nested
    assert nest.share_m2(SimpleNamespace(project=seen.project, rev="older"), "wing_l") is None  # stale

    # a board too small for two wings side by side: more sheets, every piece once
    code, out, err = run(d, "export", "--nest", "420x330", json_mode=True)
    assert code == 0, err
    rows = _rows(out)
    [stock] = [r for r in rows if r["_"] == "nest"]
    sheets = [r for r in rows if r["_"] == "sheet"]
    assert stock["sheets"] == len(sheets) >= 2 and sum(r["parts"] for r in sheets) == 6
    assert stock["gap_mm"] == 5  # the laser rates' sheet_margin_mm
    assert stock["used"] == pytest.approx(AREA / (len(sheets) * 420 * 330), abs=1e-3)
    small = len(sheets)

    # two gliders made (settings.fab.units, the laser cost's batch): every piece twice, numbered
    code, out, err = run(d, "project", "settings.fab.units=2")
    assert code == 0, err
    code, out, err = run(d, "export", "--nest", f"{W}x{H}", json_mode=True)
    assert code == 0, err
    rows = _rows(out)
    [stock] = [r for r in rows if r["_"] == "nest"]
    sheets = [d / r["file"] for r in rows if r["_"] == "sheet"]
    assert stock["units"] == 2 and stock["pieces"] == 12 and stock["sheets"] == len(sheets) == 1  # 81% of a board
    assert stock["used"] == pytest.approx(2 * AREA / (W * H), abs=1e-3)
    assert _labels(*sheets) == sorted(f"{n} {k}" for n in ("elevator", "fin", "rudder", "stab", "wing_l", "wing_r")
                                      for k in (1, 2))
    record = json.loads((d / "out" / "nest" / "nest.json").read_text())
    seen = SimpleNamespace(project=SimpleNamespace(out=d / "out"), rev=record["rev"])
    assert nest.share_m2(seen, "wing_l") == pytest.approx(share / 2, rel=1e-4)  # one board, two gliders
    # the small boards' extra sheets are no longer the design: moved aside, not left to be cut
    [moved] = [r for r in rows if r["_"] == "moved"]
    assert moved["files"] == small - 1 and len(list((d / moved["to"]).glob("*.dxf"))) == small - 1
    assert sorted((d / "out" / "nest").glob("*.dxf")) == sheets

    code, out, err = run(d, "export", "--nest", "300x300")
    assert code == 2 and "does not fit" in " ".join(err)
    assert sorted((d / "out" / "nest").glob("*.dxf")) == sheets  # a nest that fails writes nothing
    code, out, err = run(d, "export", "wing_r", "stab", "--nest", "762x508")
    assert code == 2 and "one PATH" in " ".join(err)
    code, out, err = run(d, "export", "stab", "--nest", "762x508", json_mode=True)  # one part by its path
    assert code == 0, err
    [stock] = [r for r in _rows(out) if r["_"] == "nest"]
    assert stock["pieces"] == 2 and stock["used"] == pytest.approx(2 * 60 * 300 / (W * H), abs=1e-3)  # fab.units 2
    code, out, err = run(d, "export", "pod", "--nest", "762x508")
    assert code == 2 and "no laser or sheet parts" in " ".join(err) and "process is laser or sheet_metal" in " ".join(err)
    code, out, err = run(d, "export", "--gap", "3")
    assert code == 2 and "--gap goes with --nest" in " ".join(err)


FLANGED = '''
from anyshape import Assembly, assembly, part


@part(material="5052-H32", process="sheet_metal")
def flange_plate():
    "40 x 30, T = R = 2, a 25 flange and one hole (tests/test_export.py's bent sheet)."
    from build123d import (Axis, BuildPart, BuildSheet, BuildSketch, Circle, Locations, Mode, Rectangle,
                           flange, thicken)
    with BuildPart() as p:
        with BuildSheet(thickness=2.0, bend_radius=2.0, k_factor=0.5) as s:
            with BuildSketch():
                Rectangle(40, 30)
            flange(s.edges().sort_by(Axis.Y)[-1], length=25)
            with Locations((0, -5)):
                Circle(1.6, mode=Mode.SUBTRACT)
        thicken()
    return p.part


@part(material="5052-H32", process="laser")
def washer():
    "A 2 mm plate, 50 x 20, with two holes."
    from build123d import Box, Cylinder, Pos
    return Box(50, 20, 2) - Pos(-15, 0, 0) * Cylinder(3, 4) - Pos(15, 0, 0) * Cylinder(3, 4)


@part(material="PLA", process="fdm")
def knob():
    from build123d import Box
    return Box(10, 10, 10)


@assembly
def kit():
    a = Assembly()
    for i in range(3):
        a.add(f"flange{i}", flange_plate(), at=(100 * i, 0, 0))
    a.add("washer", washer(), at=(0, 100, 0))
    a.add("knob", knob(), at=(0, -100, 0))
    return a
'''


def test_bent_sheets_and_holes_on_their_layers(make_project, run):
    import ezdxf
    from ezdxf import bbox
    proj = make_project({"design.py": FLANGED}, name="kit", root="design:kit")
    code, out, err = run(proj, "export", "--dxf", "--nest", "100x80", "--gap", "2", json_mode=True)  # both
    assert code == 0, err
    rows = _rows(out)
    stocks = {r["t"]: r for r in rows if r["_"] == "nest"}
    assert set(stocks) == {2} and stocks[2]["pieces"] == 4  # three flanges and the washer: one stock; no knob
    files = [proj.dir / r["file"] for r in rows if r["_"] == "sheet"]
    layers: dict = {}
    for f in files:
        for e in ezdxf.readfile(f).modelspace():
            layers.setdefault(e.dxf.layer, []).append(e)
            if e.dxf.layer not in ("STOCK", "LABEL"):  # what is cut or bent
                b = bbox.extents([e])
                assert b.extmin.x >= 2 - 1e-3 and b.extmin.y >= 2 - 1e-3
                assert b.extmax.x <= 98 + 1e-3 and b.extmax.y <= 78 + 1e-3
    assert [r["file"] for r in rows if r["_"] == "file"] == ["out/dxf/kit-flange0.dxf", "out/dxf/kit-washer.dxf"]
    bends = layers.get("BEND_UP", []) + layers.get("BEND_DOWN", [])
    assert len(bends) == 3  # one bend line on each flange, none on the washer
    circles = [e for e in layers["CUT"] if e.dxftype() == "CIRCLE"]
    assert sorted(round(c.dxf.radius, 3) for c in circles) == [1.6] * 3 + [3.0] * 2  # every hole cut
    blank = 40 * (55 + 3.1416 / 2 * (2 + 0.44 * 2)) - 3.1416 * 1.6 ** 2  # K 0.44, the estimate
    washer = 50 * 20 - 2 * 3.1416 * 9
    assert stocks[2]["used"] == pytest.approx((3 * blank + washer) / (len(files) * 100 * 80), abs=2e-3)


def test_p_rev4_sheet_dxf_reads_back_strictly(tmp_path):
    import ezdxf
    sheets = nest.pack([("bracket", 100, 50), ("rib", 30, 290)], (300, 300), 3)
    rows = nest.write(sheets, (300, 300), tmp_path)
    doc = ezdxf.readfile(rows[0]["path"])  # the hand-written file had no AcDbPolyline: a strict reader refused it
    msp = doc.modelspace()
    boxes = msp.query('LWPOLYLINE[layer=="PLACE"]')
    assert len(msp.query('LWPOLYLINE[layer=="STOCK"]')) == 1 and len(boxes) == 2 and all(b.closed for b in boxes)
    assert not msp.query('*[layer=="CUT"]')  # a box is a place, not a cut path
    assert sorted(t.dxf.text for t in msp.query("TEXT")) == ["bracket", "rib"]
    with pytest.raises(ValueError, match="over zero"):
        nest.pack([("flat", 0, 10)], (100, 100))


def test_a_turned_piece_lands_in_its_box_with_its_hole(tmp_path):
    """An 80 x 30 plate with a 4 mm hole 10 mm from its left end, placed turned at (10, 20): the box
    is 30 wide and 80 tall, and the hole, at (10, 15) on the plate, is at (10 + 30 - 15, 20 + 10)."""
    import ezdxf
    from ezdxf import bbox
    from build123d import Box, Cylinder, Pos
    plate = Pos(40, 15, 1) * Box(80, 30, 2) - Pos(10, 15, 0) * Cylinder(2, 10)
    o = nest.outline(SimpleNamespace(shape=lambda node: plate), None)
    assert (o["w"], o["h"], o["t"]) == pytest.approx((80, 30, 2))
    spot = {"name": "plate", "x": 10.0, "y": 20.0, "w": 30.0, "h": 80.0, "rotated": True}
    f = tmp_path / "turned.dxf"
    nest._dxf([spot], {"plate": o}, (200, 120), f)
    msp = ezdxf.readfile(f).modelspace()
    cut = bbox.extents(e for e in msp if e.dxf.layer == "CUT")
    assert (cut.extmin.x, cut.extmin.y, cut.extmax.x, cut.extmax.y) == pytest.approx((10, 20, 40, 100), abs=1e-6)
    [hole] = [e for e in msp if e.dxftype() == "CIRCLE"]
    assert (hole.dxf.center.x, hole.dxf.center.y, hole.dxf.radius) == pytest.approx((25, 30, 2), abs=1e-6)


def test_the_laser_cost_prices_its_share_of_the_nested_sheets(make_project, run):
    """Before a nest the washer pays for its box plus the margin; after `export --nest` it pays for its
    true area's share of the whole sheets the stock needs, which counts the offcut."""
    from anyshape.context import HeadlessHost
    from anyshape.fab.cost import estimate
    from anyshape.project import Project
    proj = make_project({"design.py": FLANGED}, name="kit", root="design:kit")
    d = HeadlessHost().design(Project.load(proj.dir))
    sheet = lambda e: next(b["usd"] for b in e["breakdown"] if b["item"] == "sheet")  # noqa: E731
    before = estimate(d, "washer", process="laser")
    assert "nested" not in before["basis"]
    code, out, err = run(proj, "export", "--nest", "100x80", "--gap", "2")
    assert code == 0, err
    after = estimate(d, "washer", process="laser")
    share = nest.share_m2(d, "washer")
    assert after["basis"].endswith("its share of the nested sheets") and share is not None
    from anyshape.fab import common
    usd_m2_mm = common._rates()["laser"]["sheet_usd_per_m2_per_mm"][common.material_class("5052-H32")]["v"]
    markup = common.rate(d, "laser", "material_markup", common.rate_set(d))
    box = (50 + 5) * (20 + 5) / 1e6  # the part's box and the margin, what it paid before
    assert sheet(before) == pytest.approx(box * 2 * usd_m2_mm * markup, abs=0.006)
    assert sheet(after) == pytest.approx(share * 2 * usd_m2_mm * markup, abs=0.006) and share > box  # offcut counted
