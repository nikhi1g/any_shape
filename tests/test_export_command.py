"""The `export` verb on a real project, built by the evaluator."""
from __future__ import annotations

import json

import pytest

ARM = '''
from anyshape import Assembly, assembly, part, revolute


@part(material="aluminium_6061", process="laser", color="#768390", pn="BR-2")
def bracket(w=60.0, t=4.0):
    from build123d import Box, Cylinder, Pos, Align
    plate = Box(w, 30, t, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return plate - Pos(w / 4, 0, 0) * Cylinder(3, 3 * t), {"top": Pos(0, 0, t)}


@part(material="PETG", process="fdm")
def link(length=50.0):
    from build123d import Box, Pos, Align
    return Box(12, 12, length, align=(Align.CENTER, Align.CENTER, Align.MIN)), {"tip": Pos(0, 0, length)}


@assembly
def arm(n=3):
    a = Assembly()
    at = a.add("base", bracket())["top"]
    for i in range(n):
        at = a.add(f"j{i}", link(), at=at, joint=revolute(-90, 90))["tip"]
    return a
'''


@pytest.fixture
def arm(make_project):
    return make_project({"design.py": ARM}, name="arm", root="design:arm")


def test_export_all_rows_and_files(arm, run):
    code, out, err = run(arm, "export", "--all", "--files")
    assert code == 0, err
    files = [ln for ln in out if ln.startswith("file ")]
    assert "file path=/ format=step file=out/step/arm.step" in " ".join(files)
    assert any("format=dxf file=out/dxf/arm-base.dxf" in ln and "t=4" in ln for ln in files)
    assert any(ln.startswith("file path=j0 format=stl") and "shared=3" in ln for ln in files)
    assert any(ln.startswith("skip path=j0 format=dxf") for ln in out) is False  # a square bar is a plate
    m = json.loads((arm.out / "manifest.json").read_text())
    assert len(m["files"]) == len(files) and m["project"] == "arm"
    assert out[-1].startswith(f"export files={len(files)} bytes=") and " ms=" in out[-1]
    for ln in files:
        rel = ln.split(" file=")[1].split()[0]
        assert (arm.dir / rel).stat().st_size == int(ln.split(" bytes=")[1].split()[0])


def test_export_one_part_json(arm, run):
    code, out, err = run(arm, "export", "base", "--stl", "--3mf", json_mode=True)
    assert code == 0, err
    rows = [json.loads(ln) for ln in out][:-1]
    assert [(r["_"], r["format"], r["file"]) for r in rows] == [
        ("file", "stl", "out/stl/arm-base.stl"), ("file", "3mf", "out/3mf/arm-base.3mf")]


def test_export_face(arm, run):
    from build123d import GeomType
    from anyshape.core import build
    faces = list(build(arm).shape("base").faces())
    top = faces.index(max(faces, key=lambda f: f.center().Z))
    curved = next(i for i, f in enumerate(faces) if f.geom_type != GeomType.PLANE)
    code, out, err = run(arm, "export", "base", "--face", str(top))
    assert code == 0, err
    assert out[0].startswith(f"file path=base format=dxf file=out/dxf/arm-base-face{top}.dxf")
    code, out, err = run(arm, "export", "base", "--face", str(curved))
    assert code == 2 and "not planar" in err[0]


def test_export_errors(arm, run):
    assert run(arm, "export", "--obj")[0] == 2
    code, _, err = run(arm, "export", "nope")
    assert code == 2 and "no node" in err[0] and "'nope'" in err[0]  # the closing quote is kept
    code, _, err = run(arm, "export", "--dxf", "--face", "1")
    assert code == 2 and "part path" in err[0]
    assert run(arm, "export", "--face")[0] == 2


def test_unchanged_files_are_kept_and_a_change_rewrites_only_its_part(arm, run):
    import os
    from anyshape.project import Project
    assert run(arm, "export", "--step", "--stl")[0] == 0
    stamp = {p: p.stat().st_mtime_ns for p in arm.out.rglob("*.st?")}
    code, out, _ = run(arm, "export", "--step", "--stl", "--files", json_mode=True)
    rows = [json.loads(ln) for ln in out]
    assert code == 0 and all(r.get("cached") for r in rows if r["_"] == "file")
    assert {p: p.stat().st_mtime_ns for p in arm.out.rglob("*.st?")} == stamp
    p = Project.load(arm.dir)
    p.data["set"]["j0.length"] = 60.0
    p.save()
    code, out, _ = run(arm, "export", "--step", "--stl", "--files", json_mode=True)
    fresh = sorted((r["format"], r["path"]) for r in map(json.loads, out) if r["_"] == "file" and not r.get("cached"))
    # j0 is now a part of its own; j1 and j2 still share one, now filed under j1; base is untouched
    assert fresh == [("step", "/"), ("step", "j0"), ("step", "j1"), ("stl", "j0"), ("stl", "j1")], fresh
    m = json.loads((arm.out / "manifest.json").read_text())
    assert all(os.path.isfile(arm.out / k) for k in m["files"])
    code, out, _ = run(arm, "export", "--step", "--force", "--files", json_mode=True)
    assert not any(json.loads(ln).get("cached") for ln in out)


def test_a_part_that_did_not_build_is_reported(make_project, run):
    src = ARM.replace("    return plate - Pos", "    raise ValueError('bad bracket')\n    return plate - Pos")
    proj = make_project({"design.py": src}, name="arm2", root="design:arm")
    code, out, err = run(proj, "export", "--step", "--files")
    assert code == 0, err
    assert any(ln.startswith("skip path=base format=step") for ln in out)
    assert any(ln.startswith("file path=/ format=step") for ln in out)
    code, _, err = run(proj, "export", "base", "--stl")
    assert code == 2 and "did not build" in err[0]


def test_step_schema_setting(arm, run):
    from anyshape.project import Project
    p = Project.load(arm.dir)
    p.data["settings"]["export"] = {"step_schema": "ap242"}
    p.save()
    code, out, _ = run(arm, "export", "base", "--step")
    assert code == 0 and " sizes=1" in out[0]  # the bracket's one hole, with its tolerance
    assert "AP242" in (arm.out / "step/arm-base.step").read_text()[:2000]
    p.data["settings"]["export"] = {"step_schema": "ap999"}
    p.save()
    code, _, err = run(arm, "export", "base", "--step")
    assert code == 1 and "ap214" in err[0]
    p.data["settings"]["export"] = {}  # back to the default, in the same process: the schema is global
    p.save()
    assert run(arm, "export", "base", "--step")[0] == 0
    head = (arm.out / "step/arm-base.step").read_text()[:2000]
    assert "AUTOMOTIVE_DESIGN" in head and "AP242" not in head


def test_a_long_chain_writes_two_bodies_and_reads_back_whole(make_project, run):
    """400 joints ran in 0.29 s to a 270 kB STEP on 2026-12-12; 120 keep the suite light."""
    from anyshape.export import read
    proj = make_project({"design.py": ARM}, name="chain", root="design:arm", set={"n": 120})
    code, out, err = run(proj, "export", "--step", "--gltf", "--files", json_mode=True)
    assert code == 0, err
    top = next(json.loads(ln) for ln in out if '"path":"/"' in ln and '"step"' in ln)
    assert top["parts"] == 2 and top["instances"] == 121
    leaves = read.step(proj.out / "step/chain.step")
    assert len(leaves) == 121 and len({lf.part for lf in leaves}) == 2
    assert leaves[-1].path == "chain/j119"
    assert top["bytes"] < 40_000 + 121 * 700  # a placement costs bytes, a body is written once


def test_a_hand_built_sheet_exports_flat(make_project, run):
    """A `sheet` op (design.md 9) built by hand: the DXF blank is 40 x (30 + 25 + pi/2 (R + K T))."""
    import math
    import ezdxf
    from ezdxf import bbox
    op = {"id": "a1", "op": "sheet", "t": 2, "r": 2, "k": 0.5, "flanges": [{"side": "+y", "length": 25}],
          "profile": [{"shape": "rect", "w": 40, "h": 30}, {"shape": "circle", "d": 3.2, "y": -5}]}
    proj = make_project(name="lid", root="scene", shapes={"lid": {"material": "5052-H32", "ops": [op]}},
                        add={"": [{"name": "lid", "use": "shape:lid"}]})
    code, out, err = run(proj, "export", "--dxf", json_mode=True)
    assert code == 0, err
    r = json.loads(out[0])
    assert (r["path"], r["bends"], r["k"], r["t"]) == ("lid", 1, 0.5, 2.0), r
    msp = ezdxf.readfile(proj.dir / r["file"]).modelspace()
    ext = bbox.extents(e for e in msp if e.dxf.layer == "OUTLINE")
    assert sorted([ext.size.x, ext.size.y]) == pytest.approx([40, 55 + math.pi / 2 * 3], abs=1e-3)
    assert len([e for e in msp if e.dxf.layer == "HOLES"]) >= 1


@pytest.mark.parametrize("name", sorted(p.name for p in (__import__("pathlib").Path(__file__).parent.parent
                                                         / "examples").glob("*") if (p / "anyshape.json").is_file()))
def test_examples_export_and_read_back(name, tmp_path, run):
    """Every example, copied: all formats write, the STEP reads back with each part's volume."""
    import shutil
    from pathlib import Path
    from anyshape.core import build
    from anyshape.export import read
    from anyshape.project import Project
    src = Path(__file__).parent.parent / "examples" / name
    dst = tmp_path / name
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("out", ".anyshape"))
    code, out, err = run(dst, "export", "--all")
    assert code == 0, err
    d = build(Project.load(dst))
    top = read.step(dst / "out" / "step" / f"{d.project.name}.step")
    made = [n for n in d.leaves(("made", "bought")) if n.shape_key]
    assert len(top) == len(made)
    assert sum(lf.shape.volume for lf in top) == pytest.approx(sum(d.shape(n).volume for n in made), rel=1e-6)


def test_out_is_relative_to_the_project(arm, run, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    code, out, err = run(arm, "export", "base", "--brep", "--out", "shop")
    assert code == 0, err
    assert out[0].startswith("file path=base format=brep file=shop/brep/arm-base.brep")
    assert (arm.dir / "shop/manifest.json").is_file() and not (tmp_path / "shop").exists()


def test_saved_configs_export_to_their_own_folders(make_project, run):
    """`config save` variants, written without loading them: each its own folder, manifest and revision."""
    from anyshape.export import read
    from anyshape.project import Project
    configs = {"long": {"set": {"j0.length": 80.0}}, "one link": {"set": {"n": 1}}, "one_link": {"set": {"n": 2}}}
    proj = make_project({"design.py": ARM}, name="arm", root="design:arm", configs=configs)
    before = (proj.dir / "anyshape.json").read_text()
    code, out, err = run(proj, "export", "--configs", "--step", json_mode=True)
    assert code == 0, err
    rows = [json.loads(ln) for ln in out][:-1]
    assert {r["config"] for r in rows} == {"long", "one link", "one_link"}
    assert len(read.step(proj.out / "configs/one_link~2/step/arm.step")) == 3  # its own folder, not one link's
    assert (proj.dir / "anyshape.json").read_text() == before  # the current design is not changed
    long = read.step(proj.out / "configs/long/step/arm.step")
    one = read.step(proj.out / "configs/one_link/step/arm.step")
    assert len(long) == 4 and len(one) == 2
    j0 = next(lf for lf in long if lf.path.endswith("/j0"))
    assert j0.shape.volume == pytest.approx(12 * 12 * 80, rel=1e-6)
    ml = json.loads((proj.out / "configs/long/manifest.json").read_text())
    mo = json.loads((proj.out / "configs/one_link/manifest.json").read_text())
    assert ml["rev"] != mo["rev"] and not (proj.out / "manifest.json").exists()
    code, _, err = run(proj, "export", "--config", "wide")
    assert code == 2 and "long, one link, one_link" in err[0]
    code, out, err = run(proj, "export", "j2", "--config", "one link", "--config", "long", "--stl")
    assert code == 1 and "one link" in err[0] and "j2" in err[0]  # the one-link arm has no j2
    assert any("config=long path=j2 format=stl" in ln for ln in out)
    assert Project.load(proj.dir).data["set"] == {}


def test_a_damaged_manifest_is_rewritten_not_fatal(arm, run):
    arm.out.mkdir(parents=True, exist_ok=True)
    for text in ('{"files": {"step/arm-base.step": "junk", "stl/arm-j0.stl": 7}}', '{"files": []}', "[1, 2", ""):
        (arm.out / "manifest.json").write_text(text)
        code, out, err = run(arm, "export", "--step", "--stl")
        assert code == 0 and not err, (text, err)
        m = json.loads((arm.out / "manifest.json").read_text())
        assert all(isinstance(v, dict) and v["bytes"] > 0 for v in m["files"].values())


def test_one_row_per_format_unless_files_are_asked_for(arm, run):
    """An assembly's export is one row per format (the manifest lists every file); DXF rows stay,
    they carry the thickness a shop needs; a part's export lists its few files."""
    code, out, err = run(arm, "export", "--step", "--stl", "--dxf")
    assert code == 0, err
    heads = [ln.split()[0] for ln in out]
    assert heads == ["file", "files", "files", "export"], out
    step = next(ln for ln in out if ln.startswith("files format=step"))
    assert " dir=out/step n=3 " in step and "assembly=out/step/arm.step" in step  # the arm, base, one link
    assert any(ln.startswith("file path=base format=dxf") for ln in out)
    _, again, _ = run(arm, "export", "--step")
    assert again[0].startswith("files format=step") and " cached=3" in again[0]
    _, part, _ = run(arm, "export", "base", "--step", "--stl")
    assert [ln.split()[0] for ln in part] == ["file", "file", "export"]


def test_several_paths_in_one_export(arm, run):
    code, out, err = run(arm, "export", "base", "j1", "--dxf", "--stl")
    assert code == 0, err
    got = {tuple(w.split("=")[1] for w in ln.split()[1:3]) for ln in out if ln.startswith("file ")}
    assert got == {("base", "dxf"), ("base", "stl"), ("j1", "dxf"), ("j1", "stl")}, out
    code, _, err = run(arm, "export", "base", "nope")
    assert code == 2 and "'nope'" in err[0]
    assert run(arm, "export", "base", "j1", "--face", "1")[0] == 2


def test_a_design_that_did_not_build_says_why(make_project, run):
    proj = make_project({"design.py": ARM.replace("    a = Assembly()", "    raise ValueError('no arm today')")},
                        name="arm3", root="design:arm")
    code, _, err = run(proj, "export")
    assert code == 2 and "build.error" in err[0] and "no arm today" in err[0], err
