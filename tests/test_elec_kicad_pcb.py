"""A KiCad board from the design's own board: outline, holes, modules, pads on their nets, parsed back."""
from __future__ import annotations

from anyshape.elec import kicad_pcb as kp
from anyshape.elec import outputs
from anyshape.elec.kicad_pcb import kicad_pcb, parse, write
from test_elec import FC
from test_elec_gerber import _design


def _walk(node, head):
    if isinstance(node, list):
        if node and node[0] == head:
            yield node
        for c in node:
            yield from _walk(c, head)


def _get(node, head):
    return next((c for c in node if isinstance(c, list) and c and c[0] == head), None)


def test_kicad_pcb_round_trip(tmp_path):
    outline = [(0, 0), (60, 0), (60, 40), (0, 40)]
    holes = [(3, 3, 3.2), (57, 37, 3.2)]
    modules = [{"name": "MCU", "ref": "U1", "x": 20, "y": 20, "size": (20, 10),
                "pads": [(1, "VCC", 1, 1, 1.7, 1.0), (2, "GND", 3.54, 1, 1.7, 1.0), (3, "SIG", 6.08, 1, 1.2, 0)]},
               {"name": "MOTOR", "x": 45, "y": 20, "pads": [(1, "SIG", 0, 0, 1.7, 1.0), (2, "GND", 2.54, 0, 1.7, 1.0)]}]
    nets = ["VCC", "GND", "SIG"]
    text = write(tmp_path / "pcb" / "b.kicad_pcb", outline, holes, modules, nets)
    assert text == (tmp_path / "pcb" / "b.kicad_pcb").read_text()
    tree = parse(text)
    assert len(tree) == 1 and tree[0][0] == "kicad_pcb"
    board = tree[0]
    top_nets = [n for n in board if isinstance(n, list) and n[0] == "net"]
    assert [n[2] for n in top_nets] == ["", *nets]
    edges = [g for g in _walk(board, "gr_line") if ["layer", "Edge.Cuts"] in g]
    assert len(edges) == 4
    pads = list(_walk(board, "pad"))
    assert [p[2] for p in pads].count("thru_hole") == 4 and [p[2] for p in pads].count("smd") == 1
    assert [p[2] for p in pads].count("np_thru_hole") == 2
    fps = list(_walk(board, "footprint"))
    assert ["at", "45", "20"] in fps[-1]
    assert ["at", "3.54", "1"] in [_get(p, "at") for p in _walk(fps[-2], "pad")] and fps[-2][2] == ["layer", "F.Cu"]
    used = {l for p in pads for l in (_get(p, "layers") or [])[1:]} | {"Edge.Cuts", "F.SilkS", "F.CrtYd", "F.Fab"}
    defined = {x[1] for x in _get(board, "layers")[1:]}
    assert {l for l in used if not l.startswith("*")} <= defined
    empty = kicad_pcb(outline, [], [], [])
    assert empty.count("(") == empty.count(")")


def test_from_board_puts_each_pad_where_the_gerber_does_on_its_net(tmp_path):
    d, n = _design()
    b = outputs.board(d)
    k = kp.from_board(d, b)
    W, H = b["size"][:2]
    assert k["outline"] == [(0, 0), (W, 0), (W, H), (0, H)]
    gerber = sorted((round(x, 3), round(y, 3), p, dr) for x, y, p, dr in outputs.pads(d, b))
    mine = sorted((round(m["x"] + dx, 3), round(H - (m["y"] + dy), 3), p, dr)  # KiCad Y down, back to board Y up
                  for m in k["modules"] for _, _, dx, dy, p, dr in m["pads"])
    assert mine == gerber and len(mine) == n - 1
    assert f"fc.{max(FC['pins'])}" in k["unplaced"]  # its pin outside the footprint, as the gerber leaves it
    holes = sorted((x, round(H - y, 2), dd) for x, y, dd in k["holes"])
    assert holes == sorted((o["pos"][0], o["pos"][1], o["d"]) for o in b["shape"]["ops"] if o.get("hole"))
    a = outputs.analyse(d)
    for m in k["modules"]:
        for num, net, *_ in m["pads"]:
            pin = next(p for p in a["by_path"][m["name"]] if a["pins"][p].get("num", a["pins"][p]["pin"]) == num)
            assert net == a["net_of"].get(pin)
    text = kp.kicad_pcb(k["outline"], k["holes"], k["modules"], k["nets"], k["thickness"])
    board = parse(text)[0]
    code = {x[2]: x[1] for x in board if isinstance(x, list) and x[0] == "net"}
    for p in _walk(board, "pad"):
        net = _get(p, "net")
        assert net is None or code[net[2]] == net[1]
    assert sum(1 for p in _walk(board, "pad") if _get(p, "net")) >= 1
    refs = outputs.refs(d)
    assert {fp[1].split(":", 1)[1] for fp in _walk(board, "footprint") if fp[1].startswith("any_shape:")} == set(b["place"])
    assert {_get(fp, "fp_text")[2] for fp in _walk(board, "footprint") if fp[1].startswith("any_shape:")} == \
        {refs[p] for p in b["place"]}


def test_wire_board_kicad_on_butter_robot(tmp_path, run):
    """The example's carrier board as a KiCad file: the catalog gives its modules pin positions, so all 29
    pads are placed."""
    import shutil
    from pathlib import Path
    src = Path(__file__).resolve().parent.parent / "examples" / "butter_robot"
    proj = tmp_path / "butter_robot"
    shutil.copytree(src, proj, ignore=shutil.ignore_patterns("out", ".anyshape"))
    code, out, err = run(proj, "wire", "board", "--kicad")
    assert code == 0, err
    row = [l for l in out if "kicad_pcb" in l][0]
    assert "path=out/pcb/butter_robot.kicad_pcb" in row and "pads=29" in row and "unplaced=" not in row
    board = parse((proj / "out" / "pcb" / "butter_robot.kicad_pcb").read_text())[0]
    assert len([g for g in _walk(board, "gr_line") if ["layer", "Edge.Cuts"] in g]) == 4
    assert sum(1 for fp in _walk(board, "footprint") if fp[1].startswith("MountingHole")) == 4
    assert {fp[1] for fp in _walk(board, "footprint") if fp[1].startswith("any_shape:")} == \
        {"any_shape:cam", "any_shape:driver", "any_shape:edge"}


def test_numbers_are_plain_decimals():
    """Before the fix ':g' kept 6 significant digits: 1234.5678 mm became 1234.57 and 2e6 became 2e+06,
    which KiCad's reader does not take."""
    assert [kp._f(v) for v in (1234.5678, 2e6, -0.00001, 100.1234, 1.6, 0, -3.25)] == \
        ["1234.5678", "2000000", "0", "100.1234", "1.6", "0", "-3.25"]


def test_catalog_pin_sits_where_its_pad_is_in_gerber_and_kicad(tmp_path):
    """One convention: a catalog pin's pos is from its module outline's lower-left corner. A module
    seated on its carrier board port, its pin_world equals its pad in the Gerber and in the KiCad file."""
    import re

    from anyshape import elec
    from anyshape.lib import catalog
    from anyshape.model import Design, Node
    from test_elec import T
    keys = {"cam": "esp32_cam", "driver": "motor_driver_l298n", "tof": "vl53l0x"}
    kids = []
    for name, key in keys.items():
        e = catalog.lookup(key)
        kids.append(Node(name, name, "bought", key=key, params=dict(e["params"]), meta={"pins": e["pins"]}))
    d = Design(None, Node("", "d", "assembly", meta={"wires": []}, children=kids))
    b = outputs.board(d)
    for k in kids:  # seated as an assembly seats it: at the board's port for the module
        k.world = T(*b["shape"]["ports"][k.path]["pos"])
    placed = outputs.placed(d, b)
    assert len(placed) == sum(len(catalog.lookup(k)["pins"]) for k in keys.values()) == 29
    outputs.fab_files(b, "t", tmp_path, pads=outputs.pads(d, b))
    flashes = {(int(m[1]), int(m[2])) for m in (re.match(r"X(-?\d+)Y(-?\d+)D03\*", l)
               for l in (tmp_path / "t-F_Cu.gtl").read_text().splitlines()) if m}
    k = kp.from_board(d, b)
    H = b["size"][1]
    pcb = parse(kp.kicad_pcb(k["outline"], k["holes"], k["modules"], k["nets"], k["thickness"]))[0]
    at = {}
    for fp in _walk(pcb, "footprint"):
        if fp[1].startswith("any_shape:"):
            fx, fy = (float(v) for v in _get(fp, "at")[1:3])
            for p in _walk(fp, "pad"):
                dx, dy = (float(v) for v in _get(p, "at")[1:3])
                at[(fp[1].split(":", 1)[1], p[1])] = (fx + dx, H - (fy + dy))  # KiCad Y down, back to board Y up
    for pid, x, y, *_ in placed:
        (wx, wy, _), kind = elec.pin_world(d, pid)
        assert kind == "computed"
        assert abs(wx - x) < 1e-6 and abs(wy - y) < 1e-6, (pid, (wx, wy), (x, y))
        assert (round(wx * 1e6), round(wy * 1e6)) in flashes, pid
        path, pin = pid.rsplit(".", 1)
        kx, ky = at[(path, pin)]
        assert abs(wx - kx) < 1e-6 and abs(wy - ky) < 1e-6, (pid, (wx, wy), (kx, ky))
