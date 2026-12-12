"""The report reads well on the real designs: each thing said once, repeated findings grouped, and
nothing claimed that no check showed."""
from __future__ import annotations

import sys
import types

from anyshape.api import Requirement
from anyshape.model import Finding
from anyshape.report import make
from anyshape.report.compose import grouped, not_verified, phrase, results
from anyshape.report.doc import Link, tidy
from anyshape.report.gather import first_line, method_of

from test_report import bare, sample, stub  # noqa: F401: the fixture is used by name


def test_method_is_the_function_doc_else_its_module_doc(monkeypatch):
    m = types.ModuleType("fake_clash")
    m.__doc__ = "`clash`: solids that occupy the same space.\n\nBoxes first (sweep and prune), then the\n" \
                "    exact common volume.\n\nNot clashes: ..."
    exec("def clash(design):\n    return []\n", m.__dict__)
    m.clash.__module__ = "fake_clash"
    monkeypatch.setitem(sys.modules, "fake_clash", m)
    assert method_of(m.clash) == ("Solids that occupy the same space. Boxes first (sweep and prune), "
                                  "then the exact common volume.")

    def documented(design):
        """Does the design   stand on level ground,
        and against a push?"""
    assert method_of(documented) == "Does the design stand on level ground, and against a push?"
    m.long = types.FunctionType(m.clash.__code__, m.__dict__)
    m.__doc__ = "`joints`: limits that make sense, the count of degrees of freedom, and an actuator.\n\nMore."
    assert method_of(m.long) == "Limits that make sense, the count of degrees of freedom, and an actuator."
    assert first_line(None) == "" and first_line("a\n   b\n\nc") == "a b"


def test_tidy_leaves_out_empty_columns_and_states_a_repeated_value_once():
    basis = "shell 0.90 mm, infill 20 %, support 25 %, density 1.27 g/cm3; slice for real numbers"
    blocks = [("table", ["Part", "Settings", "Cost", "Link", "Basis"],
               [["base", "", "$6.00", Link("x.com/a", "https://x.com/a"), basis],
                ["cap", None, "$0.52", "", basis]], {2}),
              ("table", ["A", "B"], [["1", ""]], {0})]
    out = tidy(blocks)
    assert out[0] == ("table", ["Part", "Cost", "Link"],
                      [["base", "$6.00", Link("x.com/a", "https://x.com/a")], ["cap", "$0.52", ""]], {1})
    assert out[1] == ("notes", [("Basis, every row:", basis)])
    assert out[2] == ("table", ["A"], [["1"]], {0})
    one = [("table", ["Part", "Basis"], [["base", basis]], set())]
    assert tidy(one) == one  # one row: nothing is repeated
    last = [("table", ["Part", "Qty", "Basis"], [["base", "1", basis], ["cap", "2", basis]], {1})]
    assert tidy(last) == [("table", ["Part", "Qty"], [["base", "1"], ["cap", "2"]], {1}),
                          ("notes", [("Basis, every row:", basis)])]  # the last column too


def test_phrase_strips_subject_and_nested_advice():
    assert phrase("XT30: no offer (`anyshape source find XT30`, then `source add XT30 ...`)") == ("XT30", "no offer")
    assert phrase("switches (ON)-OFF-(ON), 2 pack: one supplier only (`anyshape source find switches (ON)-OFF-(ON)`"
                  " for a second)") == ("switches (ON)-OFF-(ON), 2 pack", "one supplier only")
    assert phrase("tips on level ground") == ("", "tips on level ground")


def _data(findings, requirements=()):
    return {"findings": findings, "requirements": [{"name": r[0], "doc": r[1]} for r in requirements],
            "gaps": [], "checks_ran": True, "methods": [], "tree": [], "bom": None, "name": "d"}


def test_repeated_findings_are_one_row_naming_the_items():
    fs = [Finding("info", "sourcing.single", f"part{i}", f"key{i}: one supplier only (`source find key{i}`)")
          for i in range(14)]
    fs += [Finding("warn", "sourcing.nolink", "", "XT30: the offer has no link (add one)"),
           Finding("warn", "sourcing.nolink", "", "wire: the offer has no link (add one)"),
           Finding("error", "clash.overlap", "a", "a and b overlap"), Finding("error", "clash.overlap", "c", "c and d overlap"),
           Finding("error", "clash.overlap", "e", "e and f overlap"),
           Finding("info", "print.volume", "p1", "p1: 2 cm3", 2.0, None, "cm3"),
           Finding("info", "print.volume", "p2", "p2: 2 cm3", 2.0, None, "cm3"),
           Finding("info", "print.volume", "p3", "p3: 2 cm3", 2.0, None, "cm3"),
           Finding("info", "requirement.ok", "", "a: 1 g", 1.0, None, "g"),
           Finding("info", "requirement.ok", "", "b: 1 g", 1.0, None, "g"),
           Finding("info", "requirement.ok", "", "c: 1 g", 1.0, None, "g")]
    rows = grouped(results(_data(fs)))
    whats = [r["what"] for r in rows]
    one = [w for w in whats if w.startswith("One supplier only")]
    assert one == ["One supplier only: 14 items: part0, part1, part2, part3, part4, part5, part6, part7, part8, "
                   "part9, part10, part11 and 2 more"]
    assert sum("overlap" in w for w in whats) == 3  # failures are never folded
    vol = [r for r in rows if "print.volume" in r["what"]]  # numbers without a limit: one row, each number kept
    assert [r["what"] for r in vol] == ["`print.volume`: 3 items: p1 2 cm3, p2 2 cm3, p3 2 cm3"] and vol[0]["value"] == ""
    assert sum("no link" in w for w in whats) == 2  # two is not yet a group
    assert sum(w.endswith(": 1 g") for w in whats) == 3  # each requirement keeps its own row
    assert len(rows) == 1 + 3 + 1 + 2 + 3


def test_strength_is_claimed_only_for_what_a_check_showed():
    req = [("arm_stiff_enough", "An arm bends at most 2 mm at full thrust (calc beam_cantilever_point)."),
           ("hover_endurance", "Hover for 10 minutes.")]
    ok = [Finding("info", "requirement.ok", "", "arm_stiff_enough: 1.59 mm", 1.59, 2.0, "mm"),
          Finding("info", "requirement.ok", "", "hover_endurance: 23 min", 23, 10, "min")]
    nv = " ".join(not_verified(_data(ok, req)))
    assert "requirement `arm_stiff_enough`" in nv and "no other part is shown strong enough" in nv
    assert "no structural calculation" not in nv
    failed = [Finding("error", "requirement.fail", "", "arm_stiff_enough: 3 mm", 3, 2, "mm"), ok[1]]
    assert "no structural calculation" in " ".join(not_verified(_data(failed, req)))


def test_packs_and_grouped_prices_on_the_drone_like_bill(tmp_path, bare, monkeypatch):  # noqa: F811
    lines = [{"name": "propeller", "kind": "bought", "qty": 4, "pack": 8, "packs": 1, "supplier": "GetFPV",
              "unit_usd": 0.69, "ext_usd": 5.49, "price_kind": "datasheet"}]
    lines += [{"name": f"wire {i}", "kind": "bought", "qty": 1} for i in range(9)]
    stub(monkeypatch, "anyshape.bom", rollup=lambda d: {"lines": lines, "totals": {"total_usd": 5.49}})
    stub(monkeypatch, "anyshape.check", run=lambda d: [], REGISTRY={})
    make(sample([Requirement(lambda d: True, "x", "")]), tmp_path, generate=False, pdf=False)
    md = (tmp_path / "report.md").read_text()
    assert "| propeller | 4 | 1 x 8 | GetFPV |" in md
    assert "No price for 9 items: wire 0, wire 1, wire 2, wire 3, wire 4, wire 5, wire 6, wire 7 and 1 more, " \
           "so the total is a lower bound." in md


def test_assembly_steps_get_pictures_and_references_are_not_drawn(tmp_path, bare, monkeypatch):  # noqa: F811
    png = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                        "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")
    calls = []

    def render(design, path="", out=None, views=("sheet",), **kw):
        calls.append({"path": path, "views": views, **kw})
        out.mkdir(parents=True, exist_ok=True)
        f = out / f"mover-{path.replace('/', '-') or 'all'}-{views[0]}.png"
        f.write_bytes(png)
        return [f]
    stub(monkeypatch, "anyshape.render", render=render, thumbnails=lambda *a, **k: [])
    make(sample(), tmp_path, pdf=False)
    exploded = [c for c in calls if c.get("explode")]
    assert len(exploded) == 1 and exploded[0]["hide"] == ("cart",)  # the cart is not assembled
    steps = [c for c in calls if c["path"]]
    assert [c["path"] for c in steps] == ["frame"] and steps[0]["size"] == (480, 360)
    md = (tmp_path / "report.md").read_text()
    sec = md[md.index("4.3 Assembly order"):md.index("4.4 Checks")]
    assert "![1. frame](renders/report/steps/mover-frame-iso.png)" in sec


def test_summary_splits_mass_by_machine_and_states_estimates_once():
    from anyshape.report.compose import summary
    from anyshape.report.doc import point
    tree = [{"path": "(root)", "name": "drone", "depth": 0, "kind": "assembly", "mass_g": 493.0},
            {"path": "quad", "name": "quad", "depth": 1, "kind": "assembly", "mass_g": 175.0},
            {"path": "ground", "name": "ground", "depth": 1, "kind": "assembly", "mass_g": 318.0}]
    data = {**_data([Finding("info", "requirement.ok", "", f"r{i}: ok", 1, 2, kind="estimate") for i in range(3)]),
            "tree": tree, "root": {"mass_g": 493.0}, "budget_usd": None, "gap": "", "date": "2026-12-12",
            "rev": "", "renders": [], "counts": {"made": 0, "distinct_made": 0, "bought": 0}}
    kv = dict(next(b for b in summary(data) if b[0] == "kv")[1])
    assert kv["Mass"] == "493 g (quad 175 g, ground 318 g)"
    nv = not_verified(data)
    assert "3 requirements pass on estimates, not on a measurement or a computation: `r0`, `r1`, `r2`." in nv
    assert point([258.04, 5.47, -24.81]) == "258.0, 5.5, -24.8 mm" and point(None) == "unknown"
    assert point([-0.04, 0, 1234.56]) == "0.0, 0.0, 1,234.6 mm"


def test_a_long_address_does_not_crowd_the_short_columns_of_the_bill():
    from anyshape.report.write import _widths
    head = ["Item", "Qty", "Packs", "Supplier", "Part number", "Unit", "Extended", "Link", "Price read", "Kind"]
    url = "racedayquads.com/products/caddx-ant-1200t..."
    rows = [["camera (caddx_ant)", "1", "", "RaceDayQuads", "Caddx Ant 1200TVL nano 1.8 mm", "$17.89", "$17.89",
             Link(url, "https://" + url), "2026-12-12", "datasheet"]]
    w = _widths(head, rows, 515.0)
    for i, word in [(5, "$17.89"), (8, "2026-12-12"), (9, "datasheet"), (1, "Qty"), (2, "Packs")]:
        assert w[i] >= 13.0 + 4.5 * len(word) - 1e-6, (head[i], w[i])


def test_the_plan_names_file_kinds_not_paths(tmp_path, bare, monkeypatch):  # noqa: F811
    stub(monkeypatch, "anyshape.fab")
    stub(monkeypatch, "anyshape.fab.plan", make_plan=lambda d: [
        {"path": "frame/left", "qty": 2, "process": "fdm", "cost_usd": 1.0, "time_h": 0.5,
         "files": [{"path": "out/print/mover-frame-left.3mf"}, "out/print/mover-frame-left.stl",
                   "out/print/mover-frame-left.stl"]}])
    make(sample(), tmp_path, generate=False, pdf=False)
    md = (tmp_path / "report.md").read_text()
    assert "| frame/left | 2 | fdm | $1.00 | 0.5 | 3mf, stl |" in md


def test_without_making_the_pictures_already_in_out_are_used(tmp_path, bare):  # noqa: F811
    png = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                        "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")
    name = "mover"
    for rel in (f"renders/report/{name}-iso.png", f"renders/report/{name}-sheet.png",
                f"renders/report/steps/{name}-frame-iso.png", f"renders/report/thumbs/{name}-frame-left.png",
                f"renders/report/exploded/{name}-iso.png", f"renders/{name}-sheet.png"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(png)
    (tmp_path / "drawings").mkdir()
    (tmp_path / "drawings" / f"{name}.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    _, data = make(sample(), tmp_path, generate=False, pdf=False)
    assert [p.name for p in data["renders"]] == [f"{name}-sheet.png"]  # a stray iso is not the report's
    md = (tmp_path / "report.md").read_text()
    assert f"![](renders/report/{name}-sheet.png)" in md
    assert f"![1. frame](renders/report/steps/{name}-frame-iso.png)" in md
    assert f"![frame/left](renders/report/thumbs/{name}-frame-left.png)" in md
    assert f"![{name}](drawings/{name}.svg)" in md
    assert any(g["what"] == "Files from out/" and "earlier revision" in g["why"] for g in data["gaps"])
    empty = tmp_path / "empty"
    _, data = make(sample(), empty, generate=False, pdf=False)
    assert not any(g["what"] == "Files from out/" for g in data["gaps"])


def test_estimated_masses_are_named_and_sliced_filament_stated():
    tree = [{"path": "base", "name": "base", "depth": 1, "kind": "made", "mass_g": 147.0, "mass_kind": "estimate"},
            {"path": "post", "name": "post", "depth": 1, "kind": "bought", "mass_g": 127.0, "mass_kind": "estimate"},
            {"path": "plate", "name": "plate", "depth": 1, "kind": "bought", "mass_g": 1130.0, "mass_kind": "datasheet"}]
    data = {**_data([]), "tree": tree,
            "printing": [{"path": "base", "kind": "computed", "grams": 110.3}, {"path": "cap", "kind": "estimate",
                                                                               "grams": 12.0}]}
    line = [x for x in not_verified(data) if x.startswith("Mass is")]
    assert line == ["Mass is an estimate, not weighed, for 2 parts: base, post. The slicer computed the filament "
                    "of base 110 g; the masses above are the estimates."]


def test_html_keeps_dates_whole_and_lets_addresses_wrap(tmp_path):
    from anyshape.report.write import html
    out = html([("table", ["Link", "Price read"], [[Link("x.com/" + "a" * 60, "https://x.com/a"), "2026-12-12"]],
                 set()), ("kv", [("Overall size", "1 mm")])], tmp_path, "t")
    assert '<td class="d">2026-12-12</td>' in out
    assert "td a { overflow-wrap: anywhere; word-break: break-all; display: inline-block; min-width: 22mm; }" in out
    kv_rule = out.split("table.kv th {")[1].split("}")[0]
    assert "white-space: nowrap" in kv_rule  # "Overall size" stays on one line


def test_a_long_value_repeated_in_some_rows_is_a_numbered_note(tmp_path):
    from anyshape.report.write import html, markdown
    src = Link("Prusament PETG technical data sheet, ISO 527-1 printed bars", "https://prusa.example/petg.pdf")
    other = "Typical Poisson ratio of polymers, Engineering ToolBox"
    t1 = ("table", ["Property", "Value", "Source"],
          [["density", "1.27", src], ["modulus", "1,500", src], ["poisson", "0.38", other]], {1})
    t2 = ("table", ["Property", "Source"], [["yield", other], ["price", other], ["x", "short"]], set())
    out = tidy([t1, t2])
    assert out[0] == ("table", ["Property", "Value", "Source"],
                      [["density", "1.27", "[1]"], ["modulus", "1,500", "[1]"], ["poisson", "0.38", other]], {1})
    assert out[1] == ("notes", [("[1]", src)])
    assert out[2][2] == [["yield", "[2]"], ["price", "[2]"], ["x", "short"]]  # numbered through the document
    assert out[3] == ("notes", [("[2]", other)])
    assert t1[2][0][2] is src  # the caller's rows are not changed
    h = html(out, tmp_path, "t")
    assert '<p class="fn">[1] <a href="https://prusa.example/petg.pdf">Prusament PETG' in h
    assert "[1] [Prusament PETG technical data sheet, ISO 527-1 printed bars](https://prusa.example/petg.pdf)" in \
        markdown(out, tmp_path)


def test_a_noted_value_keeps_its_number_in_later_tables():
    basis = "walls 0.90 mm, skins 3 layers, infill 100 %, density 1.22 g/cm3"
    made = ("table", ["Part", "Basis"], [["pad", basis], ["cradle", basis], ["frame", basis + " PETG"]], set())
    printing = ("table", ["Part", "Basis"], [["pad", basis], ["frame", basis + " PETG"]], set())
    out = tidy([made, printing])
    assert out[1] == ("notes", [("[1]", basis)])
    assert out[2] == ("table", ["Part", "Basis"], [["pad", "[1]"], ["frame", basis + " PETG"]], set())
    assert len(out) == 3  # nothing noted twice


def test_overall_size_names_the_objects_that_reach_beyond_the_design():
    from anyshape.report.compose import overall
    tree = [{"kind": "assembly", "name": "robot", "bbox": None},
            {"kind": "reference", "name": "dish", "bbox": [10, 10, 100, 60, 60, 146]},
            {"kind": "reference", "name": "table", "bbox": [0, 0, 0, 20, 20, 10]}]  # inside: not named
    data = {"root": {"bbox": [0, 0, 0, 228, 135, 119]}, "tree": tree}
    assert overall(data) == "228 x 135 x 119 mm; 228 x 135 x 146 mm with the dish"
    assert overall({"root": {"bbox": [0, 0, 0, 228, 135, 119]}, "tree": tree[2:]}) == "228 x 135 x 119 mm"
    assert overall({"root": {}, "tree": tree}) == "unknown"
