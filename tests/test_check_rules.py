"""rules: flying rules to confirm, only for parts tagged aircraft. No geometry kernel needed."""
import importlib.util
import re
from pathlib import Path

import pytest

from anyshape import check
from anyshape.check import rules as R
from anyshape.model import Design, Node

EX = Path(__file__).resolve().parents[1] / "examples"
TOPICS = ["rules.mass", "rules.over_people", "rules.registration", "rules.remote_id"]


def leaf(name, g=None, kind="datasheet", qty=1, **meta):
    m = {**meta, **({"mass_g": g, "mass_kind": kind} if g is not None else {})}
    return Node(name, name, "bought", key=name, qty=qty, meta=m)


def asm(path, children, **meta):
    for c in children:
        c.path = f"{path}/{c.name}".strip("/")
    return Node(path, path.rsplit("/", 1)[-1] or "d", "assembly", children=children, meta=meta)


def design(*children, **root_meta):
    return Design(None, asm("", list(children), **root_meta))


def run(d):
    return check.run(d, only="rules")


def one(fs, code):
    got = [f for f in fs if f.code == code]
    assert len(got) == 1, [f.code for f in fs]
    return got[0]


def test_untagged_design_gets_nothing_and_rules_runs_by_default():
    assert "rules" in check.names() and "rules" not in check.ON_REQUEST
    assert run(design(leaf("battery", 300.0))) == []
    assert run(design(leaf("battery", 300.0), tags=("ground",))) == []


def test_light_aircraft_four_notes_each_sourced_dated_and_never_a_claim_of_legality():
    fs = run(design(leaf("frame", 60.0), leaf("motor", 8.0, qty=4), leaf("battery", 70.0), tags=("aircraft",)))
    assert sorted(f.code for f in fs) == TOPICS and all(f.severity == "warn" for f in fs)
    m = one(fs, "rules.mass")
    assert m.value == pytest.approx(162.0) and m.limit == 250.0 and m.unit == "g" and m.kind == "datasheet"
    assert "250 g or under" in m.msg and "weigh" in m.hint
    for f in fs:
        assert f.msg.startswith("US (FAA): to confirm: "), f.msg
        assert re.search(r"(FAA|IEEE)[^()]*read 2026-12-12\)$", f.msg), f.msg  # source and date
        assert "legal" not in f.msg.lower() and "you may" not in f.msg.lower()
        assert "https://" in f.hint or f.code == "rules.mass"
    assert "no registration at 250 g or under" in one(fs, "rules.registration").msg
    assert "Remote ID module" not in one(fs, "rules.remote_id").msg  # no module asked for when light


def test_heavy_aircraft_must_register_and_is_told_it_has_no_remote_id_module():
    fs = run(design(leaf("frame", 200.0), leaf("battery", 150.0), tags="aircraft"))
    assert "over 250 g" in one(fs, "rules.mass").msg
    assert "is registered, recreational or not" in one(fs, "rules.registration").msg
    rid = one(fs, "rules.remote_id")
    assert "broadcasts Remote ID" in rid.msg and "no part here is a Remote ID module" in rid.msg
    fs = run(design(leaf("frame", 200.0), leaf("battery", 150.0), leaf("remote_id", 10.0), tags="aircraft"))
    assert "remote_id looks like a Remote ID module: confirm it has its own serial number" in one(fs, "rules.remote_id").msg


def test_only_the_tagged_part_counts_so_the_ground_station_does_not_weigh():
    quad = asm("quad", [leaf("frame", 120.0), leaf("battery", 73.0)], tags=["aircraft"])
    ground = asm("ground", [leaf("radio", 210.0)])
    fs = run(design(quad, ground))
    assert {f.path for f in fs} == {"quad"} and one(fs, "rules.mass").value == pytest.approx(193.0)


def test_a_tagged_part_inside_a_tagged_assembly_is_one_aircraft():
    inner = asm("fuselage", [leaf("pod", 50.0)], tags="aircraft")
    fs = run(design(inner, leaf("wing", 40.0), tags="Aircraft, glider"))
    assert sorted(f.code for f in fs) == TOPICS and one(fs, "rules.mass").value == pytest.approx(90.0)


def test_a_reference_aircraft_is_not_flown_by_the_design():
    drone = Node("drone", "drone", "reference", meta={"mass_g": 900.0, "tags": ["aircraft"]})
    assert run(design(leaf("dock", 400.0), drone)) == []


def test_a_bought_aircraft_is_weighed_by_its_stated_mass():
    fs = run(design(leaf("base", 400.0), leaf("mini_drone", 249.0, kind="measured", tags=("aircraft",))))
    m = one(fs, "rules.mass")
    assert m.path == "mini_drone" and m.value == 249.0 and "250 g or under" in m.msg


def test_two_aircraft_get_their_own_notes():
    a = asm("a", [leaf("x", 100.0)], tags="aircraft")
    b = asm("b", [leaf("y", 400.0)], tags="aircraft")
    fs = run(design(a, b))
    assert len(fs) == 8 and {f.path for f in fs} == {"a", "b"}


def test_near_the_line_or_missing_masses_leave_the_class_open():
    near = run(design(leaf("frame", 240.0, kind="estimate"), tags="aircraft"))
    assert "too close to call" in one(near, "rules.mass").msg
    assert "under Part 107 every drone is" in one(near, "rules.registration").msg
    weighed = run(design(leaf("frame", 240.0, kind="measured"), tags="aircraft"))
    assert "is 250 g or under" in one(weighed, "rules.mass").msg  # a scale is believed
    missing = run(design(leaf("frame", 100.0), leaf("camera"), tags="aircraft"))
    assert "1 item(s) have none" in one(missing, "rules.mass").msg
    over = run(design(leaf("frame", 300.0), leaf("camera"), tags="aircraft"))
    assert "over 250 g" in one(over, "rules.mass").msg  # what is missing only adds


def test_rolled_up_props_win_and_references_weigh_nothing():
    root = asm("", [leaf("frame", 10.0), Node("hand", "hand", "reference", meta={"mass_g": 500.0})], tags="aircraft")
    root.props = {"mass_g": 260.0, "mass_kind": "computed", "unknown_mass": 0}  # as core.measure writes it
    m = one(run(Design(None, root)), "rules.mass")
    assert m.value == 260.0 and m.kind == "computed"
    root.props = {}
    assert one(run(Design(None, root)), "rules.mass").value == pytest.approx(10.0)


def test_mass_class_bounds():
    assert R.mass_class(250.0, "measured", 0, 250.0)[0] == "light"
    assert R.mass_class(250.1, "measured", 0, 250.0)[0] == "heavy"
    assert R.mass_class(224.9, "estimate", 0, 250.0)[0] == "light"
    assert R.mass_class(275.1, "estimate", 0, 250.0)[0] == "heavy"
    assert R.mass_class(260.0, "estimate", 3, 250.0)[0] == "open"
    assert R.mass_class(300.0, "estimate", 3, 250.0)[0] == "heavy"


def test_every_rule_names_a_known_source_for_every_class():
    for place, r in R.RULES.items():
        assert r["line"][0] in R.SOURCES
        for rule in ("registration", "remote_id", "over_people"):
            src, text = r[rule]
            assert src in R.SOURCES and ("any" in text or {"light", "heavy", "open"} <= set(text)), (place, rule)
    for label, url, read in R.SOURCES.values():
        assert url.startswith("https://") and re.search(r"read \d{4}-\d{2}-\d{2}", read)


@pytest.mark.parametrize("name,root,tagged", [("parking_drone", "parking_drone", "quad"), ("glider", "glider", "glider")])
def test_the_flying_examples_are_tagged(name, root, tagged):
    spec = importlib.util.spec_from_file_location(f"_rules_example_{name}", EX / name / "design.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert "aircraft" in R._tags(Node("", "x", "assembly", meta=getattr(mod, tagged).meta))
    if root != tagged:  # the drone's root holds the ground station too: it must not be weighed as flying
        assert "aircraft" not in R._tags(Node("", "x", "assembly", meta=getattr(mod, root).meta))
