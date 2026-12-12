"""pins.json, the KiCad net list, the carrier board, and the `wire` command."""
from __future__ import annotations

import json
import re

import pytest

from anyshape.context import Ctx, Host
from anyshape.elec import outputs
from anyshape.project import Project
from test_elec import BATTERY, BEC, ESC, FC, GOOD, make


def test_pins_map_for_firmware():
    m = outputs.pins_map(make(GOOD))
    fc = m["nodes"]["fc"]["pins"]
    assert fc["m1"] == {"type": "signal", "net": "MOTOR1", "to": ["esc.sig"], "v": [0, 3.3]}
    assert m["nets"]["GND"]["kind"] == "gnd"
    json.dumps(m)


def test_kicad_netlist_is_balanced_and_complete():
    t = outputs.kicad(make(GOOD), date="2026-12-12")
    assert t.count("(") == t.count(")")
    assert t.startswith('(export (version "E")')
    assert len(re.findall(r"\(comp ", t)) == 4 and len(re.findall(r"\(net \(code", t)) == 4
    assert '(ref "BT1")' in t  # the battery, by its capacity
    assert len(re.findall(r"\(node ", t)) == sum(len(n) for n in (["battery.gnd", "bec.gnd", "esc.gnd", "fc.gnd"],
                                                                   ["battery.out", "bec.vin", "esc.vbat"],
                                                                   ["bec.out", "fc.vin"], ["esc.sig", "fc.m1"]))


def test_kicad_uses_pin_numbers_and_quotes():
    fc = {"ref": "U7", "footprint": "Mod:FC", "pins": {**FC["pins"], "m1": {**FC["pins"]["m1"], "num": "12"}}}
    t = outputs.kicad(make(GOOD, {"battery": BATTERY, "bec": BEC, "fc": fc, "esc": ESC}), date="x")
    assert '(node (ref "U7") (pin "12") (pinfunction "m1")' in t and '(footprint "Mod:FC")' in t


def test_board_packs_modules_and_holes():
    fc = {**FC, "board": {"size": [36, 36], "holes": [[2.5, 2.5, 3.2], [33.5, 33.5, 3.2]]}}
    esc = {**ESC, "board": {"size": [30, 20]}}
    b = outputs.board(make(GOOD, {"battery": BATTERY, "bec": BEC, "fc": fc, "esc": esc}))
    W, H, T = b["size"]
    assert T == 1.6 and set(b["place"]) == {"fc", "esc"}
    holes = [o for o in b["shape"]["ops"] if o.get("hole")]
    assert len(holes) == 4 + 2
    for p, (x, y) in b["place"].items():  # every module inside the outline, clear of the corner holes
        w, h = (36, 36) if p == "fc" else (30, 20)
        assert x >= outputs.HOLE_INSET + 1.6 and y >= 0 and x + w <= W and y + h <= H
    (fx, fy), (ex, ey) = b["place"]["fc"], b["place"]["esc"]
    assert fx + 36 <= ex or ex + 30 <= fx or fy + 36 <= ey or ey + 20 <= fy  # no overlap
    box = b["shape"]["ops"][0]
    assert box["op"] == "box" and box["pos"][:2] == [W / 2, H / 2]


class _Host(Host):
    def __init__(self, d):
        self.d = d
        self.events = []

    def design(self, project):
        return self.d

    def emit(self, event, data):
        self.events.append(event)


@pytest.fixture
def wire(tmp_path):
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "drone"}))

    def go(*argv, wires=GOOD, nodes=None):
        out, err = [], []
        host = _Host(make(wires, nodes))
        host.d.project = Project.load(tmp_path)
        ctx = Ctx(host, str(tmp_path), out=out.append, err=err.append)
        code = __import__("anyshape.commands.wire", fromlist=["run"]).run(list(argv), ctx)
        return code, out, err, host
    go.dir = tmp_path
    return go


def test_wire_list_and_check(wire):
    code, out, _, _ = wire("list")
    assert code == 0 and len(out) == 4 and all(l.startswith("net ") for l in out)
    code, out, _, _ = wire("check", "--all")
    assert code == 0 and any(l.startswith("info code=elec.budget") for l in out)
    assert out[-1].startswith("summary errors=0 warns=1 infos=5 ")  # e-stop warn; level and branch fuse are infos
    code, out, _, _ = wire("check")
    assert [l.split()[1] for l in out[:-1]] == ["code=elec.estop", "code=elec.battery"] and 'hidden="4 (--all)"' in out[-1]
    code, out, _, _ = wire("check", wires=[], nodes={"block": {}})
    assert code == 0 and out == ["summary errors=0 warns=0 infos=0 nets=0"]
    assert wire("harness", wires=[], nodes={"block": {}})[1][0].startswith('none msg="no electronics in this design"')
    code, out, _, _ = wire("check", wires=GOOD + [{"a": "battery.out", "b": "fc.vin"}])
    assert code == 1 and any(l.startswith("error code=elec.voltage") for l in out)


def test_wire_files(wire):
    for verb, name in (("diagram", "wiring.svg"), ("pins", "pins.json"), ("kicad", "drone.net")):
        code, out, _, _ = wire(verb)
        assert code == 0 and out == [f"file path=out/{name} nets=4"]
        assert (wire.dir / "out" / name).stat().st_size > 100


def test_wire_harness_rows(wire):
    code, out, _, _ = wire("harness")
    heads = [l.split()[0] for l in out]
    assert code == 0 and heads.count("wire") == len(GOOD) and "fuse" in heads and "bill" in heads
    code, out, _, _ = wire("harness", "--csv")
    assert code == 0 and out[-1] == f"file path=out/harness.csv wires={len(GOOD)}"
    assert {l.split()[0] for l in out} == {"fuse", "bill", "file"}  # the file has the wires; the screen the totals
    import csv
    rows = list(csv.DictReader(open(wire.dir / "out" / "harness.csv")))
    assert len(rows) == len(GOOD) and rows[0].keys() >= {"from", "to", "awg", "length_mm", "connector"}
    assert {r["connector"] for r in rows if r["from"] == "battery.out" and r["to"] == "esc.vbat"} == {"XT60"}


def test_wire_board_save(wire):
    code, out, _, host = wire("board", "fc", "esc", "--save", "carrier")
    assert code == 0 and out[0].startswith("board w=") and "scene" in host.events
    data = json.loads((wire.dir / "anyshape.json").read_text())
    assert data["shapes"]["carrier"]["ops"][0]["op"] == "box"


def test_wire_usage_errors(wire):
    assert wire("bogus")[0] == 2
    assert wire("list", "x")[0] == 2
    assert wire("board", "--save")[0] == 2
    code, _, err, _ = wire("board", "ghost")
    assert code == 2 and "no_node" in err[0]


def _sexpr(text: str):
    toks = re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+', text)
    stack = [[]]
    for t in toks:
        if t == "(":
            stack.append([])
        elif t == ")":
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(t[1:-1] if t.startswith('"') else t)
    assert len(stack) == 1
    return stack[0][0]


def test_kicad_parses_back_and_every_node_names_a_component():
    t = outputs.kicad(make(GOOD), date="x")
    tree = _sexpr(t)
    assert tree[0] == "export"
    sec = {x[0]: x for x in tree[1:]}
    comps = {next(f[1] for f in c[1:] if f[0] == "ref"): c for c in sec["components"][1:]}
    uids = [next(f[1] for f in c[1:] if f[0] == "tstamps") for c in comps.values()]
    assert len(set(uids)) == len(comps) == 4
    assert uids == [next(f[1] for f in c[1:] if f[0] == "tstamps")
                    for c in {next(f[1] for f in c[1:] if f[0] == "ref"): c
                              for c in _sexpr(outputs.kicad(make(GOOD), date="y"))[3][1:]}.values()]  # stable
    seen = set()
    for net in sec["nets"][1:]:
        for node in (x for x in net[1:] if x[0] == "node"):
            f = {k[0]: k[1] for k in node[1:]}
            assert f["ref"] in comps and (f["ref"], f["pin"]) not in seen
            seen.add((f["ref"], f["pin"]))
    assert len(seen) == 11


def test_board_shape_builds_with_its_holes_and_ports(tmp_path):
    from anyshape.direct.ops import build
    fc = {**FC, "board": {"size": [36, 36], "holes": [[2.5, 2.5, 3.2]]}}
    b = outputs.board(make(GOOD, {"battery": BATTERY, "bec": BEC, "fc": fc, "esc": ESC}))
    W, H, T = b["size"]
    shape = build(b["shape"]["ops"], str(tmp_path))
    shape = shape[0] if isinstance(shape, tuple) else shape
    import math
    holes = sum(math.pi * (o["d"] / 2) ** 2 * T for o in b["shape"]["ops"] if o.get("hole"))
    assert shape.volume == pytest.approx(W * H * T - holes, rel=1e-3)
    port = b["shape"]["ports"]["fc"]["pos"]
    x, y = b["place"]["fc"]
    assert port == [x + 18, y + 18, T]


def test_wire_json_mode(tmp_path):
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "drone"}))
    out = []
    host = _Host(make(GOOD))
    host.d.project = Project.load(tmp_path)
    from anyshape.commands.wire import run as wire_run
    assert wire_run(["list"], Ctx(host, str(tmp_path), json_mode=True, out=out.append, err=out.append)) == 0
    rows = [json.loads(l) for l in out]
    assert rows[0]["_"] == "net" and isinstance(rows[0]["pins"], list)
    out.clear()
    assert wire_run(["harness"], Ctx(host, str(tmp_path), json_mode=True, out=out.append, err=out.append)) == 0
    assert {json.loads(l)["_"] for l in out} == {"wire", "fuse", "connector", "bill"}


def test_entry_with_typical_above_max_warns():
    from anyshape.elec.checks import electrical
    odd = {"pins": {**ESC["pins"], "vbat": {**ESC["pins"]["vbat"], "i_typ": 30.0}}}
    fs = electrical(make(GOOD, {"battery": BATTERY, "bec": BEC, "fc": FC, "esc": odd}))
    assert any(f.code == "elec.pins" and "above its maximum" in f.msg for f in fs)


def test_board_without_signal_modules_says_so(wire):
    from test_elec import DRONE
    nodes = {k: v for k, v in DRONE.items() if k in ("battery", "plug")}
    code, out, _, _ = wire("board", wires=[{"a": "battery.out", "b": "plug.in"}], nodes=nodes)
    assert code == 0 and out[0].startswith("none ") and not (wire.dir / "out" / "board.json").exists()


def test_no_electronics_writes_no_files(wire):
    for verb in ("diagram", "pins", "kicad", "harness", "board"):
        code, out, _, _ = wire(verb, wires=[], nodes={"block": {}})
        assert code == 0 and len(out) == 1 and out[0].startswith('none msg="no electronics in this design"'), out
    assert not (wire.dir / "out").exists()


def test_modules_checked_against_the_designs_own_board(wire):
    """examples_c: the design has its own 40 x 30 board; say whether the modules sit on it."""
    nodes = {"pcb": {}, "fc": FC, "esc": ESC}
    assert wire("board", "--on", "nowhere")[0] != 0
    code, out, _, _ = wire("board", "--on", "pcb", wires=[{"a": "fc.m1", "b": "esc.sig"}], nodes=nodes)
    assert code == 0 and out[0] == "module path=esc on=unknown" and out[-1].startswith("summary board=pcb modules=2 off=0")

    def go(boxes):
        d = make([{"a": "fc.m1", "b": "esc.sig"}], nodes)
        for n in d.root.walk():
            if n.path in boxes:
                n.props = {"bbox": boxes[n.path]}
        from anyshape.elec.outputs import on_board
        return {r["path"]: (r["on"], r["off"]) for r in on_board(d, "pcb")}
    assert go({"pcb": [0, 0, 0, 40, 30, 1.6], "fc": [2, 2, 1.6, 22, 22, 5], "esc": [20, 5, 1.6, 45, 20, 6]}) == {
        "fc": (True, 0.0), "esc": (False, 5.0)}
    assert go({"pcb": [0, 0, 0, 40, 30, 1.6]})["fc"] == (None, None)


def test_carrier_board_gerber_outline_and_drill(wire):
    import zipfile
    code, out, _, _ = wire("board", "--gerber")
    files = [l.split("path=")[1].split()[0] for l in out if l.startswith("file ")]
    assert code == 0 and files[1:] == ["out/gerber/drone-carrier.zip", "out/gerber/drone-carrier-NPTH.drl",
                                 "out/gerber/drone-carrier-F_Cu.gtl", "out/gerber/drone-carrier-PTH.drl",
                                 "out/gerber/drone-carrier-F_Mask.gts", "out/gerber/drone-carrier-B_Cu.gbl",
                                 "out/gerber/drone-carrier-B_Mask.gbs"]
    b = json.loads((wire.dir / "out" / "board.json").read_text())
    W, H = b["size"][:2]
    with zipfile.ZipFile(wire.dir / files[1]) as z:
        names = sorted(z.namelist())
        edge = z.read("drone-carrier-Edge_Cuts.gm1").decode().splitlines()
        drl = z.read("drone-carrier-NPTH.drl").decode().splitlines()
    assert names == ["drone-carrier-B_Cu.gbl", "drone-carrier-B_Mask.gbs", "drone-carrier-Edge_Cuts.gm1",
                     "drone-carrier-F_Cu.gtl", "drone-carrier-F_Mask.gts", "drone-carrier-NPTH.drl",
                     "drone-carrier-PTH.drl"]
    assert edge[0].startswith("%TF.") and edge[-1] == "M02*" and f"X{round(W * 1e6)}Y{round(H * 1e6)}D01*" in edge
    holes = [l for l in drl if l.startswith("X")]
    assert len(holes) == sum(1 for o in b["shape"]["ops"] if o.get("hole")) and drl[0] == "M48" and drl[-1] == "M30"


def test_harness_of_board_traces_says_so(wire):
    code, out, _, _ = wire("harness", wires=[dict(w, join="trace") for w in GOOD])
    assert code == 0 and out[0] == f'traces n={len(GOOD)} msg="board copper, not cut or bought"'
    assert not any(l.startswith(("none", "wire ", "bill ")) for l in out)
