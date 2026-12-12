"""core: bugs mailed to core in wave two, each reproduced before it was fixed."""
from __future__ import annotations

import os
import stat

from anyshape.core import build

SRC = '''
from anyshape import Assembly, assembly, part, ref


@part
def plate(w=40.0):
    from build123d import Box
    return Box(w, w, 4)


@assembly
def main():
    a = Assembly()
    a.add("plate", plate(), meta={"fit": "press"}, contact=True)
    a.add("dish", ref("butter_dish", size=(184, 95, 70), mass_g=450), at=(0, 0, 10))
    a.add("can", ref("soda_can_xyz", dia=66, length=122))
    a.add("ghost", ref("no_such_object_anywhere"))
    a.add("typo", plate(w=10), drivn=True, vendor_note="kept")
    a.add("typo2", plate(w=12), drivn=True)
    return a
'''


def test_ref_takes_a_standin_envelope_and_is_never_costed(make_project):
    d = build(make_project({"design.py": SRC}, root="design:main"))
    dish, can = d.node("dish"), d.node("can")
    assert dish.kind == can.kind == "reference"
    assert dish.shape_key and can.shape_key
    assert [round(v) for v in dish.props["size"]] == [184, 95, 70]
    assert [round(v) for v in can.props["size"]] == [66, 66, 122]
    assert dish.props["mass_g"] == 450 and dish.props["mass_kind"] == "estimate"
    assert "offer" not in dish.meta and "loose" not in dish.meta
    assert d.root.props.get("mass_g") is None or d.root.props["mass_g"] < 450  # references carry no mass upward
    ghost = [f for f in d.findings if f.path == "ghost"]
    assert [f.code for f in ghost] == ["build.unresolved"] and "ref()" in ghost[0].hint


def test_add_meta_dict_merges_flat_and_a_typo_warns_once(make_project):
    d = build(make_project({"design.py": SRC}, root="design:main"))
    plate = d.node("plate")
    assert plate.meta["fit"] == "press" and plate.meta["contact"] is True and "meta" not in plate.meta
    meta = [f for f in d.findings if f.code == "build.meta"]
    assert len(meta) == 1 and "driven" in meta[0].msg and meta[0].severity == "warn"
    assert d.node("typo").meta["vendor_note"] == "kept"  # free-form metadata stays, quietly


def test_project_file_is_not_private(make_project, tmp_path):
    p = make_project({"design.py": SRC}, root="design:main")
    assert stat.S_IMODE(os.stat(p.file).st_mode) == 0o644
    os.chmod(p.file, 0o664)
    p.data["budget_usd"] = 10
    p.save()
    assert stat.S_IMODE(os.stat(p.file).st_mode) == 0o664  # a mode the user chose survives a save


SRC2 = '''
from anyshape import Assembly, assembly, buy, reference


@reference(mass_g=450)
def butter_dish(w=184.0):
    from build123d import Box
    return Box(w, 95, 70)


@assembly
def main():
    a = Assembly()
    a.add("dish", butter_dish())
    a.add("charger", buy("lipo_charger_nowhere", loose=True))
    a.add("plug", buy("xt30", loose=True, price=0.99, supplier="Shop"))
    a.add("nothing", buy("no_such_item_at_all"))
    return a
'''


def test_a_mass_typed_in_code_is_an_estimate_and_loose_items_have_no_shape(make_project):
    d = build(make_project({"design.py": SRC2}, root="design:main"))
    dish = d.node("dish")
    assert dish.props["mass_g"] == 450 and dish.props["mass_kind"] == "estimate"
    charger, plug = d.node("charger"), d.node("plug")
    assert charger.meta["loose"] and charger.shape_key is None
    assert plug.meta["loose"] and plug.shape_key is None and plug.meta.get("catalog") == "xt30"
    assert plug.props.get("mass_g")  # a loose item's known mass still counts
    assert [f.path for f in d.findings if f.severity != "info"] == ["nothing"]
    assert "loose=True" in [f for f in d.findings if f.path == "nothing"][0].hint


def test_a_missing_node_keeps_its_quotes(make_project, run):
    p = make_project({"design.py": SRC2}, root="design:main")
    code, _, err = run(p, "show", "nothing_here")
    assert code == 2 and "no node at 'nothing_here'" in err[0]


def test_the_package_loads_the_authoring_api_only_when_asked():
    import subprocess
    import sys
    probe = ("import sys, anyshape; a = 'anyshape.api' in sys.modules; from anyshape import *; "
             "print(a, 'anyshape.api' in sys.modules, Assembly.__name__)")
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True).stdout
    assert out.split() == ["False", "True", "Assembly"]


def test_a_project_file_that_is_not_an_object_or_does_not_parse(tmp_path, run):
    import pytest
    from anyshape.project import Project, ProjectError
    for text, says in (('"x"', "holds a str"), ("3", "holds a int"), ('{"name": ', "does not parse: Expecting value: line 1")):
        (tmp_path / "anyshape.json").write_text(text)
        with pytest.raises(ProjectError, match=says) as e:
            Project.load(tmp_path)
        assert e.value.code == "project.damaged" and "anyshape undo" in e.value.hint
    (tmp_path / "anyshape.json").write_text('﻿{"name": "bom"}', encoding="utf-8")
    assert Project.load(tmp_path).name == "bom"  # a byte order mark is harmless
    (tmp_path / "anyshape.json").write_text('{"name": 5, "root": 5}')
    d = build(Project.load(tmp_path))
    assert [f.code for f in d.findings if f.severity == "error"] == ["build.root"] and d.root.name == "5"
    other = tmp_path.parent / (tmp_path.name + "_none")
    other.mkdir()
    code, _, err = run(other, "tree")
    assert code == 1 and "anyshape new NAME" in err[0]  # no project at all: the hint is to make one


def test_a_definition_name_finds_its_paths_and_a_port_is_recorded(make_project):
    src = SRC2.replace('a.add("dish", butter_dish())',
                       'a.add("dish", butter_dish(), port="seat")\n    a.add("dish2", butter_dish(), at=(300, 0, 0))')
    src = src.replace("return Box(w, 95, 70)", "return Box(w, 95, 70), {'seat': (0, 0, -35)}")
    d = build(make_project({"design.py": src}, root="design:main"))
    import pytest
    with pytest.raises(KeyError, match="did you mean dish, dish2"):
        d.node("butter_dish")
    assert d.node("dish").meta["port"] == "seat" and "port" not in d.node("dish2").meta


def test_a_project_name_cannot_leave_the_project(tmp_path):
    from anyshape.project import Project
    for raw, safe in (("../../../escaped", "_.._.._escaped"), ("..", "design"), ("arm v2", "arm v2"), ("a\\b", "a_b")):
        n = Project(tmp_path, {"name": raw}).name
        assert n == safe and "/" not in n and "\\" not in n
