"""`anyshape make --package`: out/orders/ ready to hand over, on the sensor board and the parking drone."""
import contextlib
import csv
import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from anyshape.fab.orders import _slug

pytest.importorskip("build123d")

EX = Path(__file__).resolve().parent.parent / "examples"


def package(tmp_path, name, *argv):
    from anyshape.cli import main
    proj = tmp_path / name
    shutil.copytree(EX / name, proj, ignore=shutil.ignore_patterns("out", ".anyshape"))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(["-C", str(proj), "--no-daemon", "--json", "make", "--package", *argv])
    rows = [json.loads(l) for l in out.getvalue().splitlines() if l.startswith("{")]
    return code, rows, proj / "out" / "orders"


def table(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def test_sensor_board_package(tmp_path):
    code, rows, root = package(tmp_path, "sensor_board")
    folders = {r["folder"]: r for r in rows if r["_"] == "orders"}
    assert {"print/", "pcb/", "buy/"} <= set(folders), rows
    makes = {r["path"]: r for r in rows if r["_"] == "make"}
    # the board: outline 40 x 30 mm as a Gerber profile, its holes as an Excellon drill file, zipped
    pcb = table(root / "pcb" / "parts.csv")
    assert len(pcb) == 1 and pcb[0]["size_mm"] == "40 x 30" and int(pcb[0]["holes"]) >= 4
    assert float(pcb[0]["thickness_mm"]) == pytest.approx(1.6, abs=0.01)
    z = next((root / "pcb").glob("*.zip"))
    names = zipfile.ZipFile(z).namelist()
    assert any(n.endswith("-Edge_Cuts.gm1") for n in names) and any(n.endswith("-NPTH.drl") for n in names)
    gm1 = next((root / "pcb").glob("*-Edge_Cuts.gm1")).read_text()
    assert "X40000000Y30000000D01*" in gm1
    drl = next((root / "pcb").glob("*-NPTH.drl")).read_text()
    assert "C2.200" in drl and drl.rstrip().endswith("M30")
    # the case: a 3MF and an STL per printed part, the quantity the plan has, the printer's settings
    printed = table(root / "print" / "parts.csv")
    assert printed and {p["part"] for p in printed} == {p for p, m in makes.items() if m["process"] == "fdm"}
    for p in printed:
        files = p["files"].split()
        assert any(f.endswith(".3mf") for f in files) and any(f.endswith(".stl") for f in files)
        assert all((root / "print" / f).stat().st_size > 0 for f in files)
        assert int(p["qty"]) == makes[p["part"]].get("qty", 1) and p["layer_mm"] and p["infill_pct"]
    # what to buy: the whole list, and a cart per supplier with part number, link and price date
    assert (root / "buy" / "bom.csv").exists()
    seeed = table(root / "buy" / "cart_seeed_studio.csv")
    assert seeed[0]["pn"] == "102010428" and seeed[0]["url"].startswith("https://www.seeedstudio.com/")
    assert seeed[0]["price_date"] == "2026-12-12" and seeed[0]["kind"] == "estimate"
    assert "cart_seeed_studio.csv: Seeed Studio, 1 line, 5.40 USD https://www.seeedstudio.com/\n" in \
        (root / "README.txt").read_text()
    readme = (root / "README.txt").read_text()
    assert "JLCPCB https://jlcpcb.com/" in readme and "print/" in readme and "cart_seeed_studio.csv" in readme
    page = (root / "index.html").read_text()
    assert 'href="https://jlcpcb.com/"' in page and 'href="pcb/parts.csv"' in page
    assert page.count('href="buy/cart_seeed_studio.csv"') == 1 and 'href="https://www.seeedstudio.com/"' in page
    assert "—" not in readme + page  # no em dashes in what a person reads
    assert any(r["_"] == "file" and r["path"] == "out/orders/index.html" for r in rows)
    assert "days" in folders["pcb/"]["lead"]  # a board house makes the board even at hobby rates
    # printed at home at hobby rates; the same folder from a service costs more and takes days
    assert folders["print/"]["service_usd"] > folders["print/"]["usd"] and "days" in folders["print/"]["service_lead"]
    assert "from a service" in readme


def test_parking_drone_package_costs_and_services(tmp_path):
    code, rows, root = package(tmp_path, "parking_drone")
    makes = [r for r in rows if r["_"] == "make" and r.get("process")]
    folders = {r["folder"]: r for r in rows if r["_"] == "orders"}
    assert "print/" in folders and "buy/" in folders
    printed = [m for m in makes if m["process"] in ("fdm", "sla", "sls")]
    f = folders["print/"]
    assert f["qty"] == sum(m.get("qty", 1) for m in printed) and f["kind"] == "estimate"
    assert f["usd"] >= round(sum(m["usd"] * m.get("qty", 1) for m in printed), 2) - 0.01
    assert "Craftcloud" in f["takes"] and f["lead"]
    parts = table(root / "print" / "parts.csv")
    assert len(parts) == len(printed)
    for p in parts:
        assert all((root / "print" / x).exists() for x in p["files"].split())
    readme = (root / "README.txt").read_text()
    assert "takes it: " in readme and "Lead times are estimates: " in readme
    carts = sorted(x.name for x in (root / "buy").glob("cart_*.csv"))
    bom = table(root / "buy" / "bom.csv")
    bought = [l for l in bom if l["kind"] not in ("made", "total", "bar") and l["supplier"]]
    assert {_slug(l["supplier"]) for l in bought if float(l["ext_usd"] or 0) > 0} == \
        {c[5:-4] for c in carts}  # a cart per supplier something is bought from, none for an included item
    assert carts and len(carts) == len(folders["buy/"]["takes"])


def test_package_refuses_no_files(tmp_path):
    code, rows, root = package(tmp_path, "sensor_board", "--no-files")
    assert code == 2 and not root.exists()


DESIGN = '''
from anyshape import Assembly, assembly, part

@part(material="aluminium")
def plate():
    from build123d import Box, Cylinder, Pos
    return Box(80, 40, 3) - Pos(20, 0, 0) * Cylinder(4, 3)

@part(material="aluminium", process="cnc", finish="anodise")
def block():
    from build123d import Box
    return Box(30, 20, 15)

@assembly
def main():
    a = Assembly()
    a.add("plate", plate())
    a.add("b1", block(), at=(0, 60, 0))
    a.add("b2", block(), at=(0, 90, 0))
    return a
'''


def test_laser_and_cnc_folders(tmp_path):
    from anyshape.cli import main
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "demo", "root": "design:main", "budget_usd": 300}))
    (tmp_path / "design.py").write_text(DESIGN)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        main(["-C", str(tmp_path), "--no-daemon", "--json", "make", "--package", "--service"])
    rows = [json.loads(l) for l in out.getvalue().splitlines() if l.startswith("{")]
    folders = {r["folder"]: r for r in rows if r["_"] == "orders"}
    root = tmp_path / "out" / "orders"
    laser = table(root / "laser" / "parts.csv")
    assert [p["part"] for p in laser] == ["plate"] and float(laser[0]["thickness_mm"]) == 3.0
    assert any(f.endswith(".dxf") for f in laser[0]["files"].split()) and "SendCutSend" in folders["laser/"]["takes"]
    cnc = table(root / "cnc" / "parts.csv")
    assert len(cnc) == 1 and cnc[0]["qty"] == "2" and cnc[0]["finish"] == "anodise"
    assert cnc[0]["tolerance"] == "ISO 2768-1 m" and any(f.endswith(".step") for f in cnc[0]["files"].split())
    assert all((root / "cnc" / f).exists() for f in cnc[0]["files"].split())
    assert "working days" in folders["cnc/"]["lead"] and "buy/" not in folders


def test_repackage_removes_what_left_the_design_and_keeps_a_persons_files(tmp_path):
    from anyshape.cli import main
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "demo", "root": "design:main", "budget_usd": 300}))
    (tmp_path / "design.py").write_text(DESIGN)
    run = lambda: main(["-C", str(tmp_path), "--no-daemon", "--json", "make", "--package", "--service"])  # noqa: E731
    with contextlib.redirect_stdout(io.StringIO()):
        run()
    root = tmp_path / "out" / "orders"
    assert (root / "laser" / "demo-plate.dxf").exists()
    (root / "laser" / "notes.txt").write_text("deburr")
    (tmp_path / "design.py").write_text(DESIGN.replace('    a.add("plate", plate())\n', ""))
    with contextlib.redirect_stdout(io.StringIO()):
        run()
    assert not (root / "laser" / "demo-plate.dxf").exists() and (root / "laser" / "notes.txt").read_text() == "deburr"
    assert (root / "cnc" / "parts.csv").exists() and "laser/" not in (root / "README.txt").read_text()


BOARD = '''
from anyshape import Assembly, assembly, part

@part(material="FR4", process="pcb", layers=4, finish="ENIG")
def board():
    from build123d import Box, Cylinder, Pos
    b = Pos(25, 20, 0.8) * Box(50, 40, 1.6)
    for x, y in ((4, 4), (46, 4), (25, 36)):
        b -= Pos(x, y, 0.8) * Cylinder(1.6, 3)
    return b

@assembly
def main():
    a = Assembly()
    a.add("pcb", board())
    return a
'''


def test_board_outline_holes_and_named_options(tmp_path):
    from anyshape.cli import main
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "demo", "root": "design:main", "budget_usd": 100}))
    (tmp_path / "design.py").write_text(BOARD)
    with contextlib.redirect_stdout(io.StringIO()):
        main(["-C", str(tmp_path), "--no-daemon", "--json", "make", "--package"])
    root = tmp_path / "out" / "orders" / "pcb"
    row = table(root / "parts.csv")[0]
    assert (row["size_mm"], row["holes"], row["min_hole_mm"]) == ("50 x 40", "3", "3.2")
    assert (row["layers"], row["finish"], row["mask"]) == ("4", "ENIG", "green")
    assert row["source"].startswith("the design names finish, layers;")
    assert "X50000000Y40000000D01*" in next(root.glob("*-Edge_Cuts.gm1")).read_text()
    drl = next(root.glob("*-NPTH.drl")).read_text()
    assert "T1C3.200" in drl and all(f"X{x:.3f}Y{y:.3f}" in drl for x, y in ((4, 4), (46, 4), (25, 36)))


def test_a_file_that_could_not_be_written_is_named(tmp_path):
    from anyshape.context import HeadlessHost
    from anyshape.fab.orders import package
    from anyshape.fab.plan import make_plan
    from anyshape.project import Project
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "demo", "root": "design:main", "budget_usd": 300}))
    (tmp_path / "design.py").write_text(DESIGN)
    d = HeadlessHost().design(Project.load(tmp_path))
    plan = make_plan(d, write=True, rates="service")
    cnc = next(p for p in plan if p["process"] == "cnc")
    cnc["files"].append({"format": "step", "file": "out/step/lost.step", "exists": False})
    pkg = package(d, plan)
    assert next(f for f in pkg["folders"] if f["folder"] == "cnc")["missing"] == ["lost.step"]
    assert table(pkg["dir"] / "cnc" / "parts.csv")[0]["missing"] == "lost.step"
    assert "NOT WRITTEN: lost.step" in (pkg["dir"] / "README.txt").read_text()
    assert table(pkg["dir"] / "laser" / "parts.csv")[0]["missing"] == ""  # the plate's DXF was written


def test_a_board_standing_up_reads_flat():
    import build123d as bd
    from anyshape.fab.orders import board_of
    from anyshape.model import Design
    b = bd.Box(1.6, 50, 40) - bd.Pos(0, -21, -16) * bd.Rot(0, 90, 0) * bd.Cylinder(1.6, 3)
    d = Design.of({"pcb": (b, {"material": "FR4", "process": "pcb"})})
    got = board_of(d, d.node("pcb"))
    assert got["size"] == [50.0, 40.0, 1.6]
    assert got["shape"]["ops"] == [{"hole": True, "d": 3.2, "pos": [4.0, 4.0, 0]}]


def test_a_part_too_big_for_the_printer_ships_its_pieces(tmp_path):
    from anyshape.cli import main
    design = '''
from anyshape import Assembly, assembly, part

@part(material="PETG", process="fdm")
def rail():
    from build123d import Box
    return Box(300, 30, 10)

@assembly
def main():
    a = Assembly()
    a.add("rail", rail())
    return a
'''
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "demo", "root": "design:main", "budget_usd": 100}))
    (tmp_path / "design.py").write_text(design)
    (tmp_path / "out" / "print").mkdir(parents=True)
    (tmp_path / "out" / "print" / "demo-rail-piece9.stl").write_text("solid old\n")  # from an older cut
    with contextlib.redirect_stdout(io.StringIO()):
        main(["-C", str(tmp_path), "--no-daemon", "--json", "make", "--package", "--hobby"])
    row = table(tmp_path / "out" / "orders" / "print" / "parts.csv")[0]
    pieces = row["pieces"].split()
    assert {"demo-rail-piece1.stl", "demo-rail-piece1.3mf", "demo-rail-piece2.stl"} <= set(pieces)
    assert "demo-rail-piece9.stl" not in pieces and "demo-rail.stl" in row["files"].split()
    assert all((tmp_path / "out" / "orders" / "print" / f).exists() for f in pieces)


def test_a_designed_carrier_board_ships_copper_pads_drills_and_traces(tmp_path):
    """The pcb folder of a design whose board part is its own carrier (`wire board --save`): beside the
    outline and holes, a pad per placed pin, plated holes, mask and the routed traces. Before, outline
    and holes only."""
    import build123d as bd
    from anyshape.elec.outputs import board
    from anyshape.fab.orders import _pcb
    from anyshape.lib import catalog
    from anyshape.model import Design
    mods = {"cam": "esp32_cam", "tof": "vl53l0x"}
    wires = [{"a": "tof.sda", "b": "cam.gpio14", "signal": "SDA"}, {"a": "tof.scl", "b": "cam.gpio15", "signal": "SCL"},
             {"a": "tof.gnd", "b": "cam.gnd"}]

    def design(extra=None):
        parts = {k: (bd.Box(10, 10, 2), {"kind": "bought", "params": dict(catalog.lookup(v)["params"]),
                                          "meta": {"pins": catalog.lookup(v)["pins"]}}) for k, v in mods.items()}
        d = Design.of({**parts, **(extra or {})})
        d.root.meta["wires"] = wires
        return d
    c = board(design())
    W, H, T = c["size"]
    pcb = bd.Pos(W / 2, H / 2, T / 2) * bd.Box(W, H, T)
    for o in c["shape"]["ops"]:
        if o.get("hole"):
            pcb -= bd.Pos(o["pos"][0], o["pos"][1], T / 2) * bd.Cylinder(o["d"] / 2, 3 * T)
    d = design({"pcb": (pcb, {"material": "FR4", "process": "pcb"})})
    row = _pcb(d, [{"path": "pcb", "qty": 1, "material": "FR4"}], tmp_path)[0]
    n = len(catalog.lookup("esp32_cam")["pins"]) + len(catalog.lookup("vl53l0x")["pins"])
    assert row["pads"] == n and row["routed"] >= 2 and row["unrouted"] == "", row
    for suffix in ("-F_Cu.gtl", "-B_Cu.gbl", "-PTH.drl", "-F_Mask.gts", "-NPTH.drl"):
        assert suffix in row["files"], (suffix, row["files"])
    assert any(n.endswith("-Edge_Cuts.gm1") for n in zipfile.ZipFile(next(tmp_path.glob("*.zip"))).namelist())
    cu = next(tmp_path.glob("*-F_Cu.gtl")).read_text()
    assert cu.count("D03*") == n and "%TA.AperFunction,Conductor*%" in cu and "%TO.N,SDA*%" in cu
    assert next(tmp_path.glob("*-PTH.drl")).read_text().count("\nX") == n
    bare = Design.of({"pcb": (pcb, {"material": "FR4", "process": "pcb"})})  # no modules: outline and holes only
    row = _pcb(bare, [{"path": "pcb", "qty": 1, "material": "FR4"}], tmp_path / "bare")[0]
    assert row["pads"] == 0 and "F_Cu" not in row["files"]


def test_modules_seated_on_a_designed_board_put_their_pads_on_it(tmp_path):
    """A board drawn by hand, moved in the assembly, with two catalog modules seated on it: each pin's
    pad is where pin_world puts it, in the board's own frame; a module elsewhere puts none there."""
    import build123d as bd
    from anyshape import elec
    from anyshape.fab.orders import _pcb
    from anyshape.lib import catalog
    from anyshape.model import Design
    from test_elec import T
    at = (100.0, 50.0, 10.0)
    seat = {"tof": ("vl53l0x", (5 + 10.5, 5 + 9.0)), "cam": ("esp32_cam", (30 + 13.5, 5 + 20.25)),
            "far": ("vl53l0x", (5 + 10.5, 5 + 9.0))}
    parts = {"pcb": (bd.Pos(30, 25, 0.8) * bd.Box(60, 50, 1.6), {"material": "FR4", "process": "pcb", "world": T(*at)})}
    for k, (key, (x, y)) in seat.items():
        z = 1.6 if k != "far" else 80.0
        parts[k] = (bd.Box(10, 10, 2), {"kind": "bought", "params": dict(catalog.lookup(key)["params"]),
                                        "meta": {"pins": catalog.lookup(key)["pins"]}, "world": T(at[0] + x, at[1] + y, at[2] + z)})
    d = Design.of(parts)
    d.root.meta["wires"] = [{"a": "tof.sda", "b": "cam.gpio14", "signal": "SDA"},
                            {"a": "tof.scl", "b": "cam.gpio15", "signal": "SCL"}, {"a": "tof.gnd", "b": "cam.gnd"}]
    row = _pcb(d, [{"path": "pcb", "qty": 1, "material": "FR4"}], tmp_path)[0]
    n = len(catalog.lookup("esp32_cam")["pins"]) + len(catalog.lookup("vl53l0x")["pins"])
    assert row["pads"] == n and row["routed"] >= 2, row  # "far" sits 80 mm above: not on this board
    cu = next(tmp_path.glob("*-F_Cu.gtl")).read_text()
    for path in ("tof", "cam"):
        for pin in catalog.lookup(seat[path][0])["pins"]:
            (x, y, _), kind = elec.pin_world(d, f"{path}.{pin}")
            assert kind == "computed" and f"X{round((x - at[0]) * 1e6)}Y{round((y - at[1]) * 1e6)}D03*" in cu, (path, pin)
