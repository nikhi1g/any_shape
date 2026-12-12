"""`anyshape assemble`: steps in an order that can be built, bill item numbers, fasteners with the
parts they join, wiring last, a picture per step, a check list from the requirements.

Run through tools/slot: the examples load the geometry kernel and the pictures the renderer.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from anyshape.report import assemble as A

EX = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def example(tmp_path):
    def copy(name: str) -> Path:
        dst = tmp_path / name
        shutil.copytree(EX / name, dst, ignore=shutil.ignore_patterns("out", ".anyshape", "__pycache__"))
        return dst
    return copy


def rows(out: list[str]) -> list[dict]:
    return [json.loads(x) for x in out if x.startswith("{")]


def bill(run, d) -> list[dict]:
    return [r for r in rows(run(d, "bom", json_mode=True)[1]) if r["_"] != "total"]


def test_torque_is_computed_with_its_source():
    t = A.torque("M3")
    # 0.2 x 0.75 x 5.03 mm^2 x 580 MPa x 3 mm = 1.31 N m, as the usual class 8.8 tables give
    assert t["nm"] == pytest.approx(1.31, abs=0.01) and t["kind"] == "computed"
    assert "Shigley" in t["source"] and "ISO 898-1" in t["source"]
    assert A.torque("M6")["nm"] == pytest.approx(10.5, abs=0.1)
    assert A.torque("M7") is None
    assert A.size_of("m2_5_insert") == "M2.5" and A.size_of("m3_shcs") == "M3" and A.size_of("frame") is None
    assert A.tool_for("m3_shcs", "M3") == "2.5 mm hex key" and A.tool_for("m4_nut", "M4") == "7 mm spanner"
    assert A.tool_for("m3_insert", "M3").startswith("soldering iron")


def test_paper_towel_holder(run, example):
    d = example("paper_towel_holder")
    code, out, err = run(d, "assemble", json_mode=True)
    assert code == 0, err
    r = rows(out)
    steps = [x for x in r if x["_"] == "step"]
    titles = [s["title"] for s in steps]
    # the base first; the post after the base it stands in; the cap after the post; plates as one step
    assert titles[0] == "Start with base"
    assert titles.index("Place plate1, plate2") < titles.index("Fit post on base") < titles.index("Fit cap on post")
    assert titles[-1].startswith("Fit roll on post (not supplied")
    # item numbers are the bill's lines, counted from 1
    lines = bill(run, d)
    plate = next(i for i, ln in enumerate(lines, 1) if "plate" in ln["key"])
    assert steps[titles.index("Place plate1, plate2")]["items"] == str(plate)
    assert [x["name"] for x in r if x["_"] == "check"] == [
        "does_not_tip_when_torn", "roll_fits_post", "does_not_slide_when_torn", "post_holds_the_pull"]
    md = (d / "out" / "assembly.md").read_text()
    html = (d / "out" / "assembly.html").read_text()
    for s in steps:  # each step but a cut has its picture, the new part highlighted
        if s["title"].startswith("Cut "):
            continue
        assert (d / "out" / "assembly" / f"step-{s['n']:02d}.png").stat().st_size > 2000
        assert f"assembly/step-{s['n']:02d}.png" in md
    assert not (d / "out" / "assembly" / "tmp").exists()
    assert "- [ ] does_not_tip_when_torn: Does not tip" in md
    assert "<h2>4. Fit post on base</h2>" in html and "Check list" in html
    assert "—" not in md + html  # no em dash for a person


def test_parking_drone(run, example):
    d = example("parking_drone")
    code, out, err = run(d, "assemble", "--no-pictures", json_mode=True)
    assert code == 0, err
    r = rows(out)
    titles = [s["title"] for s in r if s["_"] == "step"]
    at = {t.split(" on ")[0].split(" ", 1)[1]: i for i, t in enumerate(titles)}
    assert titles[0] == "Start with frame"
    # a child after what it sits on: pads, then motors on them, then props on the motors
    assert at["pad1 to pad4"] < at["motor1 to motor4"]
    assert "Fit motor1 to motor4 on pad1 to pad4" in titles
    assert at["cam_cradle"] < at["camera"]
    # wiring last, with the harness's lines from the bill
    wire, battery, props = [x for x in r if x["_"] == "step"][-3:]
    lines = bill(run, d)
    wires = [str(i) for i, ln in enumerate(lines, 1) if ln["_"] == "wire"]
    assert wire["title"] == "Wire it" and wires and set(wires) <= set(wire["items"].split(","))
    assert "soldering iron" in wire["tool"]
    xt30 = next(i for i, ln in enumerate(lines, 1) if ln["key"] == "xt30")
    assert str(xt30) in wire["items"].split(",")  # the plug goes on with the wiring
    # the pack goes on after the wiring is checked, never while soldering
    lipo = next(i for i, ln in enumerate(lines, 1) if ln["key"] == "lipo")
    assert battery["title"] == "Fit battery" and battery["items"] == str(lipo)
    # a loose bought line (screws, strap, ties) is had ready, never a step, even when its text says battery
    assert not any("hardware" in t for t in titles)
    assert "Have ready, used as you go: hardware (item " in (d / "out" / "assembly.md").read_text()
    assert not any(t.startswith(("Place battery", "Place plug")) for t in titles)
    # the props after it all, once the motors have run without them
    assert props["title"] == "Fit prop1 to prop4 last on motor1 to motor4"
    checks = [x["name"] for x in r if x["_"] == "check"]
    assert "thrust_to_weight" in checks and "flying_rules" in checks
    assert not (d / "out" / "assembly").exists()  # --no-pictures draws none


def test_a_subassembly_alone(run, example):
    d = example("parking_drone")
    code, out, err = run(d, "assemble", "quad", "--no-pictures", json_mode=True)
    assert code == 0, err
    titles = [x["title"] for x in rows(out) if x["_"] == "step"]
    assert titles[0] == "Start with frame" and not any("radio" in t for t in titles)
    assert (d / "out" / "assembly-quad.md").exists()
    code, _, err = run(d, "assemble", "nowhere", json_mode=True)
    assert code == 2 and "no node nowhere" in "".join(err) and "code=no_node" in "".join(err)


def test_fasteners_join_their_parts(tmp_path):
    """A fastener node goes with what it sits on; holes imply screws, washers and nuts in the step of
    the part that has them; the torque of a screw in printed plastic says snug."""
    from anyshape.model import Design, Node
    from anyshape.project import Project
    ops = [{"id": "a1", "op": "box", "size": [40, 20, 5]},
           {"id": "h1", "op": "hole", "size": "M3", "kind": "clearance", "depth": 5, "pos": [10, 0, 5]}]
    root = Node("", "root", "assembly", children=[
        Node("frame", "frame", "made", definition="design:frame", shape_key="f", material="PETG", process="fdm"),
        Node("bracket", "bracket", "made", definition="shape:bracket", shape_key="b", meta={"on": "frame"}),
        Node("screws", "screws", "bought", key="m4_shcs", qty=2, meta={"on": "frame"})])
    p = Project(tmp_path, {"name": "t", "shapes": {"bracket": {"ops": ops}}})
    plan = A.plan(Design(p, root, rev="h"))
    s1, s2 = plan["steps"]
    assert s1["title"] == "Start with frame" and s2["title"] == "Fit bracket on frame"
    m4 = s1["fasteners"][0]
    assert (m4["what"], m4["qty"], m4["joins"], m4["tool"]) == ("m4_shcs", 2, "frame", "3 mm hex key")
    assert m4["torque"]["nm"] == pytest.approx(3.06, abs=0.01) and "snug" in m4["torque"]["note"]
    got = {f["what"]: f for f in s2["fasteners"]}
    assert set(got) == {"m3_shcs x 10 mm", "m3_washer", "m3_nut"}
    assert got["m3_shcs x 10 mm"]["torque"]["nm"] == pytest.approx(1.31, abs=0.01)
    assert "torque" not in got["m3_washer"] and got["m3_nut"]["tool"] == "5.5 mm spanner"
    assert all(f["item"] for f in s2["fasteners"])


def test_a_part_cut_from_stock_is_cut_before_it_is_placed(tmp_path):
    from anyshape.model import Design, Node
    from anyshape.project import Project
    spec = [{"name": "length", "doc": "cut from a 36 in dowel"}]
    root = Node("", "root", "assembly")
    root.children = [Node("base", "base", "made", definition="design:base", shape_key="b"),
                     Node("post", "post", "bought", definition="design:dowel", doc="3/4 in oak dowel.", shape_key="p",
                          params={"length": 373.4}, param_spec=spec)]
    project = Project(tmp_path, {"name": "t", "offers": {"design:dowel": [{"supplier": "S", "price": 7.0}]}})
    steps = A.plan(Design(project, root, rev="r"))["steps"]
    assert [(s["n"], s["title"]) for s in steps] == [(1, "Start with base"), (2, "Cut post to 373.4 mm"), (3, "Place post")]
    assert steps[1]["tools"] == ["tape measure", "wood saw"] and "914.4 mm" in steps[1]["note"]
    assert steps[1]["parts"][0]["paths"] == ["post"]
