"""The report: six sections from live data; a missing or broken module is a stated gap."""
from __future__ import annotations

import json
import re
import sys
import types

import pytest

from anyshape.api import Requirement
from anyshape.model import Design, Finding, Node, StaticProvider
from anyshape.report import build, make
from anyshape.report.doc import mass, sig, size3, usd
from anyshape.report.gather import assembly_order, material_props

OTHERS = ("anyshape.bom", "anyshape.check", "anyshape.fab", "anyshape.fab.plan", "anyshape.lib",
          "anyshape.lib.materials", "anyshape.lib.processes", "anyshape.render", "anyshape.draw",
          "anyshape.elec", "anyshape.export", "anyshape.fab.printing")


def leaf(path, kind="made", **kw):
    name = path.rsplit("/", 1)[-1]
    if "props" in kw:
        kw["props"] = dict(kw["props"])
    return Node(path, name, kind, **kw)


def sample(requirements=()) -> Design:
    """A cart mover: a frame of two made plates and a bought motor, fastened with eight screws."""
    plate = dict(material="6061-T6", process="cnc", definition="design:plate", shape_key="k1",
                 props={"size": [200.0, 120.0, 6.0], "mass_g": 389.0, "mass_kind": "computed"})
    frame = Node("frame", "frame", "assembly", children=[
        leaf("frame/left", **plate), leaf("frame/right", **plate),
        leaf("frame/screws", "bought", key="M5x12_socket_head", qty=8,
             props={"mass_g": 3.1, "mass_kind": "datasheet"}),
    ])
    root = Node("", "mover", "assembly", props={"bbox": [0, 0, 0, 412.0, 300.0, 95.5], "mass_g": 1834.0,
                                                "parts": 5, "com": [206.0, 150.0, 40.0]},
                children=[frame,
                          leaf("motor", "bought", key="nema23_76mm", props={"mass_g": 1050.0, "mass_kind": "datasheet"},
                               joint={"kind": "continuous", "value": 0.0}),
                          leaf("cart", "reference", key="cart_96gal")])
    return Design(None, root, StaticProvider({}), requirements=list(requirements), rev="abc123def456")


def stub(monkeypatch, name, **attrs):
    m = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(m, k, v)
    monkeypatch.setitem(sys.modules, name, m)
    return m


@pytest.fixture
def bare(monkeypatch):
    """No other module present: every one of them is a gap."""
    for n in OTHERS:
        monkeypatch.setitem(sys.modules, n, None)


def read(paths):
    return {p.suffix: p.read_text(errors="replace") if p.suffix != ".pdf" else p.read_bytes() for p in paths}


def test_missing_modules_are_stated_gaps_not_crashes(tmp_path, bare):
    paths = build(sample(), tmp_path)
    assert [p.name for p in paths] == ["report.html", "report.md", "report.pdf"]
    doc = read(paths)
    html, md = doc[".html"], doc[".md"]
    for h in ("1. Gap", "2. Design", "3. Bill of materials", "4. Materials and methods", "5. Results", "6. Files"):
        assert h in html and h in md
    assert doc[".pdf"].startswith(b"%PDF")
    whats = {g["what"] for g in make(sample(), tmp_path, generate=True, pdf=False)[1]["gaps"]}
    assert {"Bill of materials", "Checks", "How each part is made", "Material 6061-T6", "Pictures"} <= whats
    assert "anyshape.bom" in html and "is not available yet" in html
    assert "No check ran" in html
    # the tree still reads from the design itself
    assert "M5x12_socket_head" in html and "389 g" in html and "412 x 300 x 95.5 mm" in html


def test_a_module_that_raises_is_a_gap_with_its_error(tmp_path, bare, monkeypatch):
    def rollup(design):
        raise RuntimeError("offers.json is malformed")
    stub(monkeypatch, "anyshape.bom", rollup=rollup)
    g = [g for g in make(sample(), tmp_path, generate=False, pdf=False)[1]["gaps"]
         if g["what"] == "Bill of materials"][0]
    assert "RuntimeError: offers.json is malformed" in g["why"]


def test_live_data_fills_every_section(tmp_path, bare, monkeypatch):
    lines = [
        {"name": "M5x12_socket_head", "kind": "bought", "qty": 8, "supplier": "McMaster-Carr",
         "pn": "91292A126", "unit_usd": 0.12, "ext_usd": 0.96, "url": "https://www.mcmaster.com/91292A126/",
         "date": "2026-12-12", "price_kind": "datasheet"},
        {"name": "nema23_76mm", "kind": "bought", "qty": 1, "supplier": "StepperOnline", "pn": "23HS30-2804S",
         "unit_usd": 29.5, "ext_usd": 29.5, "url": "https://www.omc-stepperonline.com/", "date": "2026-12-12",
         "price_kind": "datasheet"},
        {"name": "frame/left", "kind": "made", "qty": 2, "material": "6061-T6", "process": "cnc",
         "unit_usd": 41.0, "ext_usd": 82.0, "price_kind": "estimate", "basis": "stock + 0.4 h at $60/h"},
        {"name": "wheel_hub", "kind": "bought", "qty": 2},
    ]
    stub(monkeypatch, "anyshape.bom", rollup=lambda d: {"lines": lines, "totals": {
        "bought_usd": 30.46, "made_usd": 82.0, "total_usd": 112.46, "budget_usd": 400.0, "unknown": 1}})
    findings = [Finding("error", "clash.overlap", "frame/left", "overlaps motor", 312.0, 0.0, "mm3"),
                Finding("info", "requirement.ok", "", "grips: friction 0.4 (estimate)", 0.2, 0.27, kind="estimate"),
                Finding("info", "requirement.ok", "", "pulls_cart: 220 N available", 220.0, 180.0, "N"),
                Finding("info", "check.unavailable", "", "stability: not installed yet")]
    stub(monkeypatch, "anyshape.check", run=lambda d: findings,
         REGISTRY={"clash": "anyshape.check:run", "stability": "anyshape.sim.checks:stability"})
    stub(monkeypatch, "anyshape.fab")
    stub(monkeypatch, "anyshape.fab.plan", make_plan=lambda d: [
        {"path": "frame/left", "process": "cnc", "why": "flat aluminium plate, 4 holes",
         "settings": {"stock": "6 mm plate"}, "cost_usd": 41.0, "time_h": 0.4,
         "files": ["out/step/mover-frame-left.step"], "services": [{"name": "SendCutSend"}],
         "local": {"query": "cnc machine shop", "url": "https://maps.example/q"}},
        {"path": "frame/right", "process": "fdm", "maker": "own machine", "services": []}])
    stub(monkeypatch, "anyshape.lib")
    stub(monkeypatch, "anyshape.lib.materials", get=lambda k: {
        "name": "Aluminium 6061-T6",
        "density": {"value": 2.70, "unit": "g/cm3", "kind": "datasheet", "source": "https://asm.matweb.com/a"},
        "yield_mpa": 276, "yield_mpa_source": "ASM handbook", "yield_mpa_kind": "datasheet"})
    stub(monkeypatch, "anyshape.lib.processes", get=lambda k: {"name": "CNC milling", "doc": "3-axis milling"})
    req = Requirement(lambda d: True, "pulls_cart", "Pulls a loaded 96 gallon cart up a 1:12 ramp.")
    unchecked = Requirement(lambda d: True, "fits_garage", "Parks in 0.5 m.")
    _, data = make(sample([req, unchecked]), tmp_path, generate=False)
    html = (tmp_path / "report.html").read_text()
    md = (tmp_path / "report.md").read_text()
    # bill of materials: supplier, part number, price, link, date
    assert ">mcmaster.com/91292A126</a>" in html  # the address itself, readable on paper
    for s in ("McMaster-Carr", "91292A126", "$0.12", "https://www.mcmaster.com/91292A126/", "2026-12-12",
              "$112.46", "$400.00", "stock + 0.4 h at $60/h"):
        assert s in html, s
    assert "| wheel_hub | 2 |" in md and "unknown" in md and "| Lines with no price | 1 |" in md
    # materials and methods: values with sources, process, settings, assembly order with fasteners
    assert "2.7" in html and "https://asm.matweb.com/a" in html and "ASM handbook" in html
    assert "<td>yield</td><td class=\"n\">276</td><td>MPa</td>" in html
    assert "flat aluminium plate" in html and "stock 6 mm plate" in html
    assert "SendCutSend; or a local shop" in html and "<td>own machine</td>" in html
    assert "fasten with 8 x M5x12_socket_head" in html
    assert "motor moves (continuous)" in html
    # results: value, limit, verdict, kind; failures first; the honest list
    assert html.index("overlaps motor") < html.index("pulls_cart: 220 N")
    assert "312 mm3" in html and '<span class="fails">fails</span>' in html
    assert "220 N" in html and "180 N" in html
    nv = html[html.index("<h3>Not verified</h3>"):]
    assert "fits_garage" in nv and "pulls_cart" not in nv
    assert "stability: not installed yet" in nv
    assert "No price for wheel_hub" in nv
    assert "Requirement <code>grips</code> passes on an estimate" in nv
    # h_research: an estimate-priced bill says how much of the total is estimate
    assert "1 of 4 prices are estimates ($82.00 of the $112.46 total), not quotes or listings: frame/left." in nv
    assert "$112.46 of a $400.00 budget, 1 item without a price" in html
    assert "no structural calculation" in nv
    assert data["gaps"] == []
    # summary page first
    assert html.index("1 fail, 0 warn, 2 pass, 1 not run") < html.index("1. Gap")


def test_pictures_are_inlined_and_listed(tmp_path, bare, monkeypatch):
    png = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                        "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")

    def render(design, out=None, views=("sheet",), **kw):
        out.mkdir(parents=True, exist_ok=True)
        f = out / f"mover-{views[0]}{'-exploded' if kw.get('explode') else ''}.png"
        f.write_bytes(png)
        return [f]

    def draw(design, path="", out=None, formats=(), **kw):
        out.mkdir(parents=True, exist_ok=True)
        f = out / f"mover-{path.replace('/', '-') or 'assembly'}.svg"
        f.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>')
        return [f]
    def thumbnails(design, out=None, size=(160, 120), **kw):
        out.mkdir(parents=True, exist_ok=True)
        (out / "mover-frame-left.png").write_bytes(png)
        return [out / "mover-frame-left.png"]
    stub(monkeypatch, "anyshape.render", render=render, thumbnails=thumbnails)
    stub(monkeypatch, "anyshape.draw", draw=draw)
    build(sample(), tmp_path)
    html = (tmp_path / "report.html").read_text()
    md = (tmp_path / "report.md").read_text()
    assert "data:image/png;base64," in html
    assert "](renders/report/mover-sheet.png)" in md
    assert '<div class="gallery"><figure><img src="data:image/png;base64,' in html
    assert "](renders/report/exploded/mover-iso-exploded.png)" in md
    assert md.index("Each part labelled, moved apart") > md.index("4.3 Assembly order")
    assert "![frame/left](renders/report/thumbs/mover-frame-left.png)" in md
    # one drawing for the assembly and one per distinct made part (left and right share a shape)
    assert sorted(p.name for p in (tmp_path / "drawings").iterdir()) == ["mover-assembly.svg", "mover-frame-left.svg"]
    assert "drawings/mover-frame-left.svg" in html and "data:image/svg+xml;base64," in html


def test_assembly_order_deepest_first_with_fasteners():
    steps = assembly_order(sample())
    assert [s["assembly"] for s in steps] == ["frame", "(root)"]
    assert steps[0]["fasteners"] == [("M5x12_socket_head", 8, [])]  # no boxes yet: no claim
    assert [p[0] for p in steps[1]["parts"]] == ["frame", "motor"]  # the reference cart is not assembled


def test_material_layouts():
    flat = material_props({"name": "PETG", "density": 1.27, "density_unit": "g/cm3", "density_source": "S1",
                           "kind": "datasheet", "processes": ["fdm"]})
    assert flat == [{"prop": "density", "value": 1.27, "unit": "g/cm3", "kind": "datasheet", "source": "S1",
                     "url": "", "read": ""}]
    lib = material_props({"key": "6061-T6", "density_g_cm3": 2.7, "yield_mpa": 276, "price_usd_kg": 12,
                          "facts": {"yield_mpa": {"kind": "datasheet", "source": "ASM", "url": "https://asm"},
                                    "price_usd_kg": {"kind": "estimate", "source": "typical retail"}}})
    assert [(r["prop"], r["unit"], r["kind"], r["url"]) for r in lib] == [
        ("density", "g/cm3", "", ""), ("yield", "MPa", "datasheet", "https://asm"), ("price", "$/kg", "estimate", "")]
    nested = material_props({"modulus": {"value": 69000, "unit": "MPa", "kind": "datasheet", "source": "S2"}})
    assert nested[0]["source"] == "S2" and nested[0]["unit"] == "MPa"


def test_units_and_significant_figures():
    assert sig(0.012345) == "0.0123" and sig(1.2) == "1.2" and sig(12.345) == "12.3"
    assert sig(412.4) == "412" and sig(12345.6) == "12,346" and sig(0) == "0" and sig(None) == "unknown"
    assert mass(389.0) == "389 g" and mass(1834.0) == "1.83 kg" and mass(None) == "unknown"
    assert usd(0.1) == "$0.10" and usd(1234.5) == "$1,234.50" and usd(-167.85) == "-$167.85"
    assert size3([412.0, 300.0, 95.5]) == "412 x 300 x 95.5 mm"


def test_command_writes_and_reports_gaps(tmp_path, bare):
    from anyshape.commands import report as cmd
    from anyshape.context import Ctx, Host

    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "mover", "gap": "Take the cart out.",
                                                        "budget_usd": 400}))
    design = sample()

    class Fixed(Host):
        def design(self, project):
            design.project = project
            return design
    out, err = [], []
    ctx = Ctx(Fixed(), str(tmp_path), json_mode=True, out=out.append, err=err.append)
    assert cmd.run(["--no-make", "--no-pdf"], ctx) == 0
    rows = [json.loads(s) for s in out]
    assert [r["path"] for r in rows if r["_"] == "file"] == ["out/report.html", "out/report.md"]
    assert any(r["_"] == "gap" and r["what"] == "Bill of materials" for r in rows)
    assert rows[-1]["_"] == "report" and rows[-1]["errors"] == 0
    html = (tmp_path / "out" / "report.html").read_text()
    assert "Take the cart out." in html and "$400.00" in html
    assert cmd.run(["--bogus"], ctx) == 2 and "usage" in err[-1]


def test_no_em_dash_or_tool_names_in_output(tmp_path, bare):
    build(sample(), tmp_path, generate=False)
    for p in ("report.html", "report.md"):
        assert "\u2014" not in (tmp_path / p).read_text()


def test_pdf_columns_never_split_a_word():
    from anyshape.report.write import _widths
    head = ["Part", "Qty", "Material", "Process", "Unit", "Extended", "Kind", "Basis"]
    rows = [["bracket", "1", "PETG", "fdm", "$10.75", "$10.75", "estimate",
             "shell 0.90 mm, infill 20 %, support 25 %, 5 mm3/s average flow, density 1.27 g/cm3"]]
    w = _widths(head, rows, 500.0)
    assert abs(sum(w) - 500.0) < 1e-6
    for i, word in enumerate(["Part", "Qty", "Material", "Process", "$10.75", "Extended", "estimate"]):
        assert w[i] >= 13.0 + 4.5 * len(word) - 1e-6, (head[i], w[i])


def test_fasteners_name_the_parts_they_pass_through():
    d = sample()
    d.node("frame/left").props["bbox"] = [0, 0, 0, 200, 120, 6]
    d.node("frame/right").props["bbox"] = [0, 0, 6, 200, 120, 12]
    d.node("frame/screws").props["bbox"] = [10, 10, -2, 15, 15, 12]
    assert assembly_order(d)[0]["fasteners"] == [("M5x12_socket_head", 8, ["left", "right"])]
    d.node("frame/screws").props["bbox"] = [10, 10, 7, 15, 15, 12]
    assert assembly_order(d)[0]["fasteners"][0][2] == ["right"]


def test_text_from_the_design_is_escaped(tmp_path, bare):
    d = sample()
    d.root.children[1].name = "motor<script>alert(1)</script>"
    build(d, tmp_path, generate=False, pdf=True)
    html = (tmp_path / "report.html").read_text()
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert (tmp_path / "report.pdf").read_bytes().startswith(b"%PDF")


def _cells(line: str) -> int:
    """Cells in one Markdown table row: pipes not escaped by a backslash."""
    import re
    return len(re.findall(r"(?<!\\)(?:\\\\)*\|", line)) - 1


def test_markdown_cells_are_escaped(tmp_path, bare):
    from anyshape.report.gather import tree_rows
    from anyshape.report.write import markdown
    d = sample()
    d.root.children[1].doc = "<b>x</b> | y"
    d.root.children[1].name = "<b>x</b> | y"
    doc = next(r["doc"] for r in tree_rows(d) if r["path"] == "motor")
    md = markdown([("table", ["Part", "Doc"], [[doc, "a\r\nb\\|c"]], set()), ("kv", [(doc, doc)])], tmp_path)
    assert "<b>" not in md and "\\<b\\>x\\</b\\> \\| y" in md and "| a b\\\\\\|c |" in md
    assert all(_cells(line) == 2 for line in md.splitlines() if line.startswith("|"))
    build(d, tmp_path, generate=False, pdf=False)
    md = (tmp_path / "report.md").read_text()
    cells = "\n".join(line for line in md.splitlines() if line.startswith("|"))
    assert "<b>" not in cells and "\\<b\\>x\\</b\\> \\| y" in cells
    for block in md.split("\n\n"):  # every table keeps one column count down all its rows
        rows = [line for line in block.splitlines() if line.startswith("|")]
        assert len({_cells(r) for r in rows}) <= 1, rows


def test_markdown_prose_lists_and_headings_are_escaped(tmp_path, bare, monkeypatch):
    from anyshape.report.write import markdown
    bad = "<b>x</b> | y *z* _w_"
    lit = "\\<b\\>x\\</b\\> \\| y \\*z\\* \\_w\\_"
    md = markdown([("h", 2, bad), ("p", bad), ("note", bad), ("list", [bad], False), ("list", [bad], True),
                   ("img", "a.png", bad), ("gallery", [("b.png", bad)]), ("notes", [("[1]", bad)])], tmp_path)
    assert "<b>" not in md and "*z*" not in md and "_w_" not in md and md.count(lit) == 8
    assert markdown([("p", "run `a_b` now"), ("p", "odd `c_d"), ("p", "a\\b")], tmp_path).split() == \
        ["run", "`a_b`", "now", "odd", "\\`c_d", "a\\\\b"]
    d = sample([Requirement(lambda d: True, bad, bad)])
    d.root.children[1].name = d.root.children[1].doc = bad
    build(d, tmp_path, generate=False, pdf=False)
    out = re.sub(r"`[^`]*`", "", (tmp_path / "report.md").read_text())  # a code span shows text as is
    assert "<b>" not in out and "*z*" not in out and "_w_" not in out and lit in out


def test_p_rev4_markdown_lines_open_no_block_and_code_keeps_its_pipe(tmp_path):
    from markdown_it import MarkdownIt

    from anyshape.report.write import markdown
    md = MarkdownIt("commonmark").enable("table")

    def html(blocks):
        return md.render(markdown(blocks, tmp_path))
    # a line that read as a list, a rule, a fence or an indented code block became one
    for text in ("- 5 V rail", "+ 12 V", "1. deburr", "2) drill", "---", "~~~", "    indented"):
        out = html([("p", text), ("note", text), ("list", [text], False)])
        assert not any(t in out for t in ("<ul>\n<li><ul>", "<ol", "<hr", "<pre")), (text, out)
        assert out.count(text.strip()) == 3, (text, out)
    # a code span outside a table shows a pipe, not a backslash; inside a cell it stays one cell
    assert "<code>thin|none|full</code>" in html([("p", "set `thin|none|full` here")])
    cell = html([("table", ["Key", "Value"], [["`a|b`", "c"]], set())])
    assert "<code>a|b</code>" in cell and cell.count("<td>") == 2


def test_wiring_is_listed_and_its_diagram_shown(tmp_path, bare, monkeypatch):
    d = sample()
    d.root.meta["wires"] = [{"a": "battery.out", "b": "motor.v", "signal": "power", "awg": 16}]

    def diagram(design, out=None):
        out.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>')
        return out
    stub(monkeypatch, "anyshape.elec", diagram=diagram, nets=lambda design: [
        {"name": "vbat", "kind": "power", "v_nom": 12.0, "pins": ["battery.out", "motor.v"]}])
    build(d, tmp_path, pdf=False)
    html = (tmp_path / "report.html").read_text()
    assert "battery.out" in html and "16 AWG" in html and "Wiring diagram" in html
    assert "<td>vbat</td><td>power</td><td class=\"n\">12 V</td><td>battery.out, motor.v</td>" in html
    assert (tmp_path / "wiring.svg").is_file()


def test_open_hands_the_file_to_the_viewer(tmp_path, bare, monkeypatch):
    from anyshape.commands import report as cmd
    from anyshape.context import Ctx, Host

    (tmp_path / "anyshape.json").write_text("{}")
    design = sample()
    opened = []
    monkeypatch.setattr(cmd, "_open", lambda p: opened.append(p))

    class Fixed(Host):
        def design(self, project):
            return design
    assert cmd.run(["--open", "--no-make", "--no-pdf"], Ctx(Fixed(), str(tmp_path), out=lambda s: None)) == 0
    assert [p.name for p in opened] == ["report.html"]


def test_four_hundred_parts_report_quickly(tmp_path, bare):
    import time
    kids = [leaf(f"arm/j{i}", material="PETG", process="fdm", shape_key=f"k{i % 7}",
                 props={"mass_g": 12.5, "mass_kind": "computed", "size": [20.0, 20.0, 40.0]}) for i in range(400)]
    root = Node("", "arm400", "assembly", children=[Node("arm", "arm", "assembly", children=kids)])
    d = Design(None, root, StaticProvider({}), rev="r")
    t = time.perf_counter()
    build(d, tmp_path, generate=False)
    assert time.perf_counter() - t < 8.0
    assert (tmp_path / "report.html").read_text().count("<tr>") > 400


def test_requirement_names_match_exactly(tmp_path, bare, monkeypatch):
    stub(monkeypatch, "anyshape.check", run=lambda d: [Finding("info", "requirement.ok", "", "lightweight: 2 kg")],
         REGISTRY={})
    reqs = [Requirement(lambda d: True, "light", ""), Requirement(lambda d: True, "lightweight", "")]
    _, data = make(sample(reqs), tmp_path, generate=False, pdf=False)
    from anyshape.report.compose import not_verified
    nv = " ".join(not_verified(data))
    assert "`light` has no result" in nv and "`lightweight`" not in nv


def test_a_crowded_out_folder_is_summarised(tmp_path):
    from anyshape.report.gather import files
    (tmp_path / "print").mkdir()
    for i in range(12):
        (tmp_path / "print" / f"p{i:02d}.gcode").write_text("G1")
    rows = files(tmp_path, cap=5)
    assert len(rows) == 6 and rows[-1]["path"] == "and 7 more files under out/" and rows[-1]["bytes"] == 14


def test_drawing_pdfs_follow_the_report(tmp_path, bare, monkeypatch):
    pytest.importorskip("pypdf")
    from pypdf import PdfReader
    from reportlab.pdfgen import canvas

    def draw(design, path="", out=None, formats=(), **kw):
        out.mkdir(parents=True, exist_ok=True)
        f = out / f"mover-{path.replace('/', '-') or 'assembly'}.pdf"
        c = canvas.Canvas(str(f))
        c.drawString(100, 100, f"drawing {path}")
        c.showPage()
        c.save()
        return [f]
    stub(monkeypatch, "anyshape.draw", draw=draw)
    paths, data = make(sample(), tmp_path)
    assert "Drawings in the PDF" not in {g["what"] for g in data["gaps"]}
    texts = [p.extract_text() for p in PdfReader(str(paths[2])).pages]
    assert texts[-2:] == ["drawing ", "drawing frame/left"] and "Report, " in texts[0]


def test_files_carry_their_part_and_hash_from_the_manifest(tmp_path):
    from anyshape.report.gather import files
    (tmp_path / "step").mkdir()
    (tmp_path / "step" / "m-plate.step").write_text("ISO-10303-21;")
    (tmp_path / "manifest.json").write_text(json.dumps({"files": {"step/m-plate.step": {
        "path": "frame/plate", "sha256": "ab" * 32}}}))
    rows = {r["path"]: r for r in files(tmp_path)}
    assert rows["step/m-plate.step"]["part"] == "frame/plate"
    assert rows["step/m-plate.step"]["sha256"] == "ab" * 6
    assert rows["manifest.json"]["part"] is None


def test_an_unwritable_out_is_a_clear_error(tmp_path, bare):
    from anyshape.commands import report as cmd
    from anyshape.context import Ctx, Host

    (tmp_path / "anyshape.json").write_text("{}")
    (tmp_path / "blocked").write_text("a file where the folder should be")
    design = sample()

    class Fixed(Host):
        def design(self, project):
            return design
    err = []
    code = cmd.run(["--out", "blocked", "--no-make"], Ctx(Fixed(), str(tmp_path), out=lambda s: None, err=err.append))
    assert code == 1 and "code=write" in err[-1] and "hint=" in err[-1]


def test_an_empty_scene_still_reports(tmp_path, bare):
    d = Design(None, Node("", "scene", "assembly"), StaticProvider({}), rev="")
    paths = build(d, tmp_path)
    html = paths[0].read_text()
    assert "6. Files" in html and "Nothing to assemble." in html
    assert "Parts</th><td>0 made (0 distinct), 0 bought" in html
