"""`shape refine`: a rough hand build made a clean part (anyshape/direct/refine.py)."""
import copy

import pytest

from anyshape.context import Ctx
from anyshape.direct import edit, ops, refine
from anyshape.project import Project

# A bracket built by eye: sizes a hair off, a 3.3 mm cylinder cut and a bare 4.4 mm hole for screws,
# an upright 0.17 mm above the plate (0.1 once the plate is 5 mm), a gusset 0.5 mm thick.
ROUGH = [
    {"id": "a1", "op": "box", "size": [60.2, 30.1, 4.93]},
    {"id": "a2", "op": "box", "size": [5.05, 30.1, 35], "pos": [-27.5, 0, 5.1]},
    {"id": "a3", "op": "cylinder", "d": 3.3, "h": 10, "pos": [10, 8, -2], "hole": True},
    {"id": "a4", "op": "hole", "size": 4.4, "pos": [15, -8, 4.93]},
    {"id": "a5", "op": "rib", "points": [[-25, 4.9], [-10, 4.9], [-25, 20]], "t": 0.5},
]


def spec(ops_=None):
    return {"material": "PETG", "process": "fdm", "ops": copy.deepcopy(ops_ or ROUGH), "seq": 5}


def refined(s):
    changes, kept = refine.propose(s)
    work = s["ops"]
    for ch in changes:
        work = refine.applied(work, ch)
    return {**s, "ops": work, "seq": s["seq"] + sum(1 for c in changes if "add" in c)}, changes, kept


# -- the pure rules ---------------------------------------------------------------------------
def test_rules_pick_the_standard_a_person_means():
    assert refine.clearance_for(3)[:2] == ("M3", "normal")  # drawn at the screw's own diameter
    assert refine.clearance_for(3.3)[:2] == ("M3", "normal")  # 0.1 from close and normal: normal
    assert refine.clearance_for(6.4)[:2] == ("M6", "close")
    assert refine.clearance_for(7.7) is None
    assert refine.clearance_for(5) is None and refine.clearance_for(10) is None  # a shaft as likely as a screw
    assert refine.tap_for(2.5)[0] == "M3" and refine.tap_for(3.35)[0] == "M4" and refine.tap_for(12.6) is None
    assert (refine.half(4.93), refine.half(60.2), refine.half(1.2), refine.half(5), refine.half(0.49)) == (5, 60, None, None, 0.5)


# -- the rough bracket --------------------------------------------------------------------------
def test_rough_bracket_refined():
    s = spec()
    before = ops.build(s["ops"], ".", [])
    out, changes, kept = refined(s)
    f: list = []
    after = ops.build(out["ops"], ".", f)
    assert not [x for x in f if x.severity == "error"], f
    assert [c["what"] for c in changes] == ["hole", "hole", "round", "round", "wall", "contact", "fillet", "chamfer"]
    assert all(c["reason"] for c in changes)
    # volume change bounded: a few percent, from sizes rounded and walls thickened
    assert abs(after.volume - before.volume) / before.volume < 0.05
    assert len(after.solids()) == 1  # the upright is joined
    # holes standard: no cylinder cuts left, every hole a metric size
    by = {o["id"]: o for o in out["ops"]}
    assert by["a3"]["op"] == "hole" and (by["a3"]["size"], by["a3"]["fit"]) == ("M3", "normal")
    assert (by["a4"]["size"], by["a4"]["fit"]) == ("M4", "normal")
    assert all(isinstance(o["size"], str) for o in out["ops"] if o["op"] == "hole")
    assert not any(o.get("hole") for o in out["ops"])
    # no thin walls: every wall at least the fdm minimum, and the build warns of none
    assert by["a5"]["t"] >= 0.8 and min(by["a1"]["size"]) >= 0.8 and by["a1"]["size"] == [60, 30, 5]
    assert not [x for x in f if x.code == "direct.thin"]
    assert by["a2"]["pos"] == [-27.5, 0, 5] and by["a2"]["size"] == [5, 30, 35]
    # the fillet names its edges by place, and the chamfer is on the bed
    assert by["a6"]["op"] == "fillet" and by["a6"]["r"] == 1  # the outside corners only, never where the gusset meets
    assert by["a6"]["edges"]["near"] == [[-30, -15, 20], [-30, 15, 20], [-25, -15, 22.5], [-25, 15, 22.5],
                                         [30, -15, 2.5], [30, 15, 2.5]]
    assert by["a7"] == {"id": "a7", "op": "chamfer", "d": 0.5, "edges": "bottom"}


def test_idempotent_on_a_second_run():
    out, changes, _kept = refined(spec())
    again, kept = refine.propose(out)
    assert changes and again == [], again
    assert refine.propose(copy.deepcopy(spec()))[0] == changes  # deterministic


def test_what_it_would_not_touch_is_reported():
    s = spec(ROUGH + [{"id": "a6", "op": "cylinder", "d": 7.7, "h": 20, "pos": [-5, 0, -5], "hole": True},
                      {"id": "a7", "op": "sphere", "d": 4, "pos": [0, 0, 40]}])
    s["seq"] = 7
    changes, kept = refine.propose(s)
    said = " | ".join(f"{k['id']}: {k['reason']}" for k in kept)
    assert "a6: cylinder cut d=7.7: no metric clearance" in said
    assert "a7: sphere: a separate body" in said and "meant apart" in said
    assert not any(c["id"] in ("a6", "a7") for c in changes)
    s2 = spec()
    s2.pop("process")
    changes2, kept2 = refine.propose(s2)
    assert "process not set" in kept2[0]["reason"] and not any(c["what"] in ("wall", "chamfer") for c in changes2)


def test_a_blind_hole_is_tapped_and_a_machined_part_gets_no_bed_chamfer():
    s = {"process": "cnc_mill", "ops": [{"id": "a1", "op": "box", "size": [40, 20, 10]},
                                        {"id": "a2", "op": "hole", "size": 2.5, "depth": 6, "pos": [0, 0, 10]}], "seq": 2}
    out, changes, kept = refined(s)
    assert [c["what"] for c in changes] == ["hole", "fillet"], (changes, kept)
    assert {k: out["ops"][1][k] for k in ("size", "kind", "depth")} == {"size": "M3", "kind": "tap", "depth": 6}
    assert len(out["ops"][2]["edges"]["near"]) == 4 and refine.propose(out)[0] == []


def test_a_thin_wall_keeps_its_corners_sharp():
    s = {"process": "fdm", "ops": [{"id": "a1", "op": "box", "size": [40, 20, 5]},
                                   {"id": "a2", "op": "box", "size": [2, 20, 20], "pos": [0, 0, 5]}], "seq": 2}
    out, changes, kept = refined(s)
    fil = [o for o in out["ops"] if o["op"] == "fillet"]
    assert len(fil) == 1 and sorted(p[:2] for p in fil[0]["edges"]["near"]) == [[-20, -10], [-20, 10], [20, -10], [20, 10]]
    assert any("4 outside vertical edges" in k["reason"] and "too narrow" in k["reason"] for k in kept), kept


def test_an_empty_or_damaged_shape_proposes_nothing():
    assert refine.propose({"process": "fdm", "ops": []}) == ([], [])
    assert refine.propose({"process": "fdm", "ops": ["junk", {"op": "nope"}]})[0] == []


# -- the command: proposes, and with --apply writes one undo step per change ------------------
@pytest.fixture
def proj(tmp_path):
    p = Project(tmp_path, {"name": "t"})
    p.save()
    return p


def cmd(proj, *argv):
    out, err = [], []
    ctx = Ctx(project_dir=str(proj.dir), out=out.append, err=err.append)
    mod = __import__("anyshape.commands.shape", fromlist=["run"])
    return mod.run(list(argv), ctx), "\n".join(out), "\n".join(err)


def test_command_proposes_then_applies_each_change_as_one_undo_step(proj):
    edit.new(proj, "br", material="PETG", process="fdm")
    proj.data["shapes"]["br"].update(ops=copy.deepcopy(ROUGH), seq=5)
    proj.save()
    code, out, err = cmd(proj, "refine", "br")
    assert code == 0 and "change what=hole id=a3" in out and "refine name=br changes=8" in out and "--apply" in out
    assert Project.load(proj.dir).data["shapes"]["br"]["ops"] == ROUGH  # a proposal writes nothing
    steps = len(Project.load(proj.dir).history("undo"))
    code, out, err = cmd(proj, "refine", "br", "--apply")
    assert code == 0, err
    p = Project.load(proj.dir)
    hist = p.history("undo")
    assert len(hist) == steps + 8 and hist[0]["argv"] == ["shape", "refine", "br", "--apply", "chamfer", "a7"]
    assert p.undo() and [o["id"] for o in Project.load(proj.dir).data["shapes"]["br"]["ops"]][-1] == "a6"
    code, out, _ = cmd(proj, "refine", "br", "--nope")
    assert code == 2 and "usage" in _
