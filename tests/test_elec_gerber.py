"""Gerber and Excellon files of a design's own board, parsed back."""
from __future__ import annotations

import re

from anyshape.elec import outputs
from test_elec import BATTERY, BEC, ESC, FC, GOOD, make


def _design():
    names = sorted(FC["pins"])
    pins = {k: {**v, "pos": [2.0 + 2.54 * i, 2.0, 0]} for i, (k, v) in enumerate(sorted(FC["pins"].items()))}
    pins[names[0]]["drill"] = 0  # one surface pad: copper, no hole
    pins[names[-1]]["pos"] = [-5.0, 2.0, 0]  # outside its footprint: left off
    fc = {**FC, "pins": pins, "board": {"size": [30.0, 20.0], "holes": [[3, 17, 2.2]]}}
    return make(GOOD, {"battery": BATTERY, "bec": BEC, "fc": fc, "esc": ESC}), len(names)


def _xy(lines):
    return [(int(m[1]), int(m[2])) for m in (re.match(r"X(-?\d+)Y(-?\d+)D0[123]\*", l) for l in lines) if m]


def test_copper_pads_and_drills_parse_back(tmp_path):
    d, n = _design()
    b = outputs.board(d)
    pads = outputs.pads(d, b)
    assert len(pads) == n - 1  # the pin outside its footprint is off
    files = outputs.fab_files(b, "t", tmp_path, pads=pads)
    assert [f.name for f in files] == ["t.zip", "t-NPTH.drl", "t-F_Cu.gtl", "t-PTH.drl", "t-F_Mask.gts",
                                       "t-B_Cu.gbl", "t-B_Mask.gbs"]
    W, H = (round(v * 1e6) for v in b["size"][:2])
    cu = (tmp_path / "t-F_Cu.gtl").read_text().splitlines()
    assert "%TF.FileFunction,Copper,L1,Top*%" in cu and "%FSLAX46Y46*%" in cu and "%MOMM*%" in cu
    assert cu[-1] == "M02*"
    defined = set()
    for line in cu:  # every aperture is defined before it is selected
        if m := re.match(r"%ADD(\d+)C,", line):
            defined.add(m[1])
        elif m := re.fullmatch(r"D(\d+)\*", line):
            assert m[1] in defined
    flashes = [l for l in cu if l.endswith("D03*")]
    assert len(flashes) == n - 1
    for x, y in _xy(cu):
        assert 0 < x < W and 0 < y < H
    edge = (tmp_path / "t-Edge_Cuts.gm1").read_text().splitlines()
    assert "%TF.FileFunction,Profile,NP*%" in edge
    assert max(x for x, _ in _xy(edge)) == W and max(y for _, y in _xy(edge)) == H
    hits = []
    for f in ("t-NPTH.drl", "t-PTH.drl"):
        drl = (tmp_path / f).read_text().splitlines()
        assert drl[0] == "M48" and "METRIC" in drl and drl[-1] == "M30"
        for line in drl:
            if m := re.fullmatch(r"X(-?[\d.]+)Y(-?[\d.]+)", line):
                hits.append((float(m[1]), float(m[2])))
    mounting = sum(1 for o in b["shape"]["ops"] if o.get("hole"))
    through = sum(1 for p in pads if p[3] > 0)
    assert through == n - 2 and len(hits) == mounting + through
    for x, y in hits:
        assert 0 < x < W / 1e6 and 0 < y < H / 1e6


def test_plated_holes_have_pads_and_mask_openings_on_both_sides(tmp_path):
    """A header pin goes in from the top and is soldered on the bottom: each plated hole needs a pad
    on L2 as well as L1, and mask openings on both sides. Before the fix only L1 copper was written,
    under a drill file that says it spans layers 1 to 2, and no mask layer at all."""
    d, _ = _design()
    b = outputs.board(d)
    pads = outputs.pads(d, b)
    outputs.fab_files(b, "t", tmp_path, pads=pads)
    read = lambda f: (tmp_path / f).read_text().splitlines()  # noqa: E731
    drl = read("t-PTH.drl")
    assert "; #@! TF.FileFunction,Plated,1,2,PTH" in drl
    assert "; #@! TF.FileFunction,NonPlated,1,2,NPTH" in read("t-NPTH.drl")
    holes = {(round(float(m[1]) * 1e6), round(float(m[2]) * 1e6))
             for m in (re.fullmatch(r"X(-?[\d.]+)Y(-?[\d.]+)", l) for l in drl) if m}
    surface = {(round(p[0] * 1e6), round(p[1] * 1e6)) for p in pads if p[3] == 0}
    assert holes and surface and not holes & surface
    for f, function, polarity, want in (("t-F_Cu.gtl", "Copper,L1,Top", "Positive", holes | surface),
                                        ("t-B_Cu.gbl", "Copper,L2,Bot", "Positive", holes),
                                        ("t-F_Mask.gts", "Soldermask,Top", "Negative", holes | surface),
                                        ("t-B_Mask.gbs", "Soldermask,Bot", "Negative", holes)):
        g = read(f)
        assert f"%TF.FileFunction,{function}*%" in g and f"%TF.FilePolarity,{polarity}*%" in g and g[-1] == "M02*"
        assert set(_xy(g)) == want, f
        assert len(_xy(g)) == len(want)


def test_no_pads_no_copper(tmp_path):
    b = outputs.board(make(GOOD))
    assert "pads" not in b
    assert [f.name for f in outputs.fab_files(b, "t", tmp_path)] == ["t.zip", "t-NPTH.drl"]


def _placed_design():
    """Battery, BEC, flight controller and ESC with every pin placed on its module, the
    flight controller 30 x 20 mm, the others 20 x 15 mm (from test_elec)."""
    def at(m, size):
        pins = {k: {**v, "pos": [2.0 + 2.54 * i, 3.0, 0]} for i, (k, v) in enumerate(sorted(m["pins"].items()))}
        return {**m, "pins": pins, "board": {"size": size}}
    return make(GOOD, {"battery": BATTERY, "bec": at(BEC, [20.0, 15.0]), "fc": at(FC, [30.0, 20.0]),
                       "esc": at(ESC, [20.0, 15.0])})


def test_routed_traces_drawn_in_top_copper(tmp_path):
    from anyshape.elec import route
    from test_elec_route import copper_ok
    d = _placed_design()
    b = outputs.board(d, ["bec", "esc", "fc"])
    r = route.route_board(d, b)
    # the ESC's 25 A feed and its return need about 26 mm of 1 oz copper (IPC-2221): they do not fit
    assert r["width"]["battery.out"] == route.trace_width(r["current"]["battery.out"][0]) > 20
    assert r["current"]["battery.out"][1] == "computed" and r["current"]["GND"][1] == "estimate"
    assert sorted(r["failed"]) == ["GND", "battery.out"]
    assert sorted(r["segments"]) == ["MOTOR1", "bec.out"]  # the signal and the BEC's 5 V to the controller
    nets, keepout = route.board_nets(d, b)
    routed = {n: nets[n] for n in r["segments"]}
    copper_ok(routed, r, b["size"][:2], r["width"], route.CLEARANCE, keepout + [p for n in r["failed"] for p in nets[n]],
              route.EDGE)
    plain = outputs.fab_files(b, "p", tmp_path / "p", pads=outputs.pads(d, b))
    files = outputs.fab_files(b, "t", tmp_path, pads=outputs.pads(d, b), traces=r)
    assert [f.name[1:] for f in files] == [f.name[1:] for f in plain]  # the same files: traces add no layer
    for f in ("F_Mask.gts", "B_Cu.gbl"):  # the mask covers traces; the bottom has pads only
        assert (tmp_path / f"t-{f}").read_text() == (tmp_path / "p" / f"p-{f}").read_text()
    cu = (tmp_path / "t-F_Cu.gtl").read_text().splitlines()
    ap = {m[1]: float(m[2]) for m in (re.match(r"%ADD(\d+)C,([\d.]+)\*%", l) for l in cu) if m}
    i = cu.index("%TA.AperFunction,Conductor*%")
    assert cu[i + 1].startswith("%ADD") and "G01*" in cu
    draws: dict = {}
    net = tool = None
    for line in cu:
        if m := re.fullmatch(r"%TO\.N,(.+)\*%", line):
            net = m[1]
        elif m := re.fullmatch(r"D(\d+)\*", line):
            tool = m[1]
        elif line.endswith("D01*"):
            draws.setdefault(net, set()).add(ap[tool])
    assert draws == {n: {r["width"][n]} for n in ("MOTOR1", "bec.out")}
    W, H = (round(v * 1e6) for v in b["size"][:2])
    for x, y in _xy(cu):
        assert 0 < x < W and 0 < y < H
    assert len([l for l in cu if l.endswith("D01*")]) == sum(len(s) for s in r["segments"].values())


def test_unrouted_nets_are_findings():
    from anyshape.elec import route
    d = _placed_design()
    fs = route.findings(d, b=outputs.board(d, ["bec", "esc", "fc"]))
    assert sorted((f.severity, f.code, f.path, f.msg.split()[1]) for f in fs) == [
        ("warn", "elec.route", "bec", "battery.out:"), ("warn", "elec.route", "fc", "GND:")]
    assert all("has no room for its" in f.msg and "by wire" in f.hint for f in fs)  # a pad: carry it by wire
    assert all(f.unit == "mm" and f.value > 20 for f in fs)
    assert route.findings(d) == []  # the default board carries the controller and the ESC: their nets route
    assert route.findings(make(GOOD)) == []  # no pin placed: nothing to route


def test_a_pad_too_small_for_its_hole_is_a_finding():
    """A 1.0 mm pad on a 1.0 mm hole keeps no ring: the Gerber draws it as given, so wire check says so."""
    from anyshape.elec.checks import RING, electrical
    fc = {**FC, "pins": {**FC["pins"], "m1": {**FC["pins"]["m1"], "pos": [2, 2, 0], "pad": 1.0, "drill": 1.0}}}
    fs = [f for f in electrical(make(GOOD, {"battery": BATTERY, "bec": BEC, "fc": fc, "esc": ESC})) if f.code == "elec.pad"]
    assert [(f.severity, f.path, f.value, f.limit) for f in fs] == [("warn", "fc", 0.0, RING)] and "1.3 mm" in fs[0].hint
    fc["pins"]["m1"]["pad"] = 1.0 + 2 * RING
    assert not [f for f in electrical(make(GOOD, {"battery": BATTERY, "bec": BEC, "fc": fc, "esc": ESC}))
                if f.code == "elec.pad"]
