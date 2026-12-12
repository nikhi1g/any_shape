"""The report's cover and tree on a scene: the machine large, the scene smaller, identical siblings
one row, loose items weighed apart, and what more copies cost."""
from __future__ import annotations

from anyshape.model import Design, Node, StaticProvider
from anyshape.report import make
from anyshape.report.compose import not_verified
from anyshape.report.gather import hero_path, tree_folded

from test_report import bare, leaf, sample, stub  # noqa: F401: the fixture is used by name

PNG = bytes.fromhex(  # 40 x 30 RGB: one the PDF writer can place
    "89504e470d0a1a0a0000000d49484452000000280000001e0802000000d1bfcb8a0000004649444154789cedd0411100"
    "2010c3c0a36a90884464f1a506d24f636067b2eed9934811750a8389c4fe0a6389a3bcc258e228af309638ca2b8c258e"
    "f20a6389a3bcc258b1d50fa74d01a474f855f80000000049454e44ae426082")


def drone(ground_made: int = 0) -> Design:
    """A quad with four pads, motors and props, beside a ground station and a phone."""
    pad = dict(material="TPU95A", process="fdm", definition="design:motor_pad", shape_key="pad",
               props={"mass_g": 0.63, "mass_kind": "estimate", "size": [22.0, 22.0, 1.5]})
    motor = dict(key="outrunner_1404", definition="catalog:outrunner_1404", shape_key="m",
                 props={"mass_g": 8.7, "mass_kind": "datasheet"})
    kids = [leaf("quad/frame", material="PETG", process="fdm", definition="design:frame", shape_key="f",
                 props={"mass_g": 38.5, "mass_kind": "estimate"})]
    for i in range(1, 5):
        kids += [leaf(f"quad/pad{i}", **pad), leaf(f"quad/motor{i}", "bought", **motor)]
    kids.append(leaf("quad/battery", "bought", key="lipo", shape_key="b", props={"mass_g": 73.0}))
    quad = Node("quad", "quad", "assembly", definition="design:quad", children=kids,
                props={"mass_g": 175.0, "mass_kind": "estimate"})
    ground = Node("ground", "ground", "assembly", definition="design:ground", props={"mass_g": 240.0},
                  children=[leaf("ground/radio", "bought", key="radio", shape_key="r", props={"mass_g": 210.0})]
                  + [leaf(f"ground/stand{i}", definition="design:stand", shape_key=f"s{i}") for i in range(ground_made)])
    root = Node("", "parking_drone", "assembly", children=[quad, ground, leaf("phone", "reference", key="phone")],
                props={"mass_g": 415.0, "loose_g": 110.0, "bbox": [0, 0, 0, 596.0, 179.0, 72.5]})
    return Design(None, root, StaticProvider({}), rev="r1")


def test_identical_siblings_are_one_row_with_their_quantity():
    rows = tree_folded(drone())
    labels = [(r["label"], r["qty"]) for r in rows]
    assert labels == [("parking_drone", 1), ("quad", 1), ("frame", 1), ("pad1 to pad4", 4),
                      ("motor1 to motor4", 4), ("battery", 1), ("ground", 1), ("radio", 1), ("phone", 1)]
    pads = rows[3]
    assert pads["paths"] == [f"quad/pad{i}" for i in range(1, 5)] and pads["mass_g"] == 0.63  # one item's
    d = drone()
    d.root.children[0].children[3].props = {"mass_g": 0.9, "mass_kind": "estimate"}  # pad2 differs: kept apart
    labels = [r["label"] for r in tree_folded(d)]
    assert "pad2" in labels and "pad1, pad3, pad4" in labels
    d.root.children[0].children[5].props = {"mass_g": 0.9, "mass_kind": "estimate"}  # pad3 joins pad2
    labels = [r["label"] for r in tree_folded(d)]
    assert "pad2, pad3" in labels and "pad1, pad4" in labels  # a pair is named, not spanned


def test_the_hero_is_the_scene_s_main_machine():
    assert hero_path(drone()) == "quad"
    assert hero_path(drone(ground_made=6)) == "ground"  # the most made parts leads
    assert hero_path(drone(ground_made=6), "quad") == "quad"  # the setting wins
    assert hero_path(drone(), "") == "" and hero_path(drone(), "nowhere") == ""
    assert hero_path(sample()) == ""  # the root holds a motor of its own: it is the machine
    tie = drone(ground_made=6)
    assert hero_path(Design(None, Node("", "x", "assembly", children=tie.root.children[:2] + [
        Node("spare", "spare", "assembly", children=tie.root.children[1].children)]), StaticProvider({}))) == ""


def test_cover_shows_the_machine_and_section_2_the_scene(tmp_path, bare, monkeypatch):
    calls = []

    def render(design, path="", out=None, views=("sheet",), size=None, **kw):
        calls.append((path, views, size))
        out.mkdir(parents=True, exist_ok=True)
        f = out / f"{'-'.join(x for x in ('parking_drone', path) if x)}-{views[0]}.png"
        f.write_bytes(PNG)
        return [f]
    def thumbnails(design, out=None, **kw):
        out.mkdir(parents=True, exist_ok=True)
        (out / "parking_drone-quad-pad1.png").write_bytes(PNG)
        return [out / "parking_drone-quad-pad1.png"]
    stub(monkeypatch, "anyshape.render", render=render, thumbnails=thumbnails)
    paths, data = make(drone(), tmp_path, pdf=True)
    assert calls[0][:2] == ("quad", ("sheet",)) and calls[1][:2] == ("", ("iso",))
    md = paths[1].read_text()
    cover, rest = md.split("## 1. Gap")
    assert "![](renders/report/parking_drone-quad-sheet.png)" in cover and "![The design]" not in md
    assert "![quad in its scene, with ground, phone](renders/report/parking_drone-iso.png)" in rest
    html = paths[0].read_text()
    assert 'style="width: 60%"' in html and "<figcaption></figcaption>" not in html
    assert "415 g (quad 175 g, ground 240 g), of which 110 g loose (listed, not placed)" in md
    assert "![quad/pad1 to pad4](renders/report/thumbs/parking_drone-quad-pad1.png)" in md
    assert "| pad1 to pad4 | made |" in md.replace(" ", "") and "Mass each" in md
    # the list of estimated masses names the run once and counts each pad
    est = next(x for x in not_verified(data) if x.startswith("Mass is an estimate"))
    assert "5 parts: quad/frame, quad/pad1 to pad4." in est
    assert paths[2].read_bytes().startswith(b"%PDF")
    assert not [g for g in data["gaps"] if g["what"] == "PDF"]
    # --no-make finds the hero's picture and the scene by the names render gives them
    paths, data = make(drone(), tmp_path, generate=False, pdf=False)
    assert [p.name for p in data["renders"]] == ["parking_drone-quad-sheet.png", "parking_drone-iso.png"]


def test_what_more_copies_cost(tmp_path, bare, monkeypatch):
    stub(monkeypatch, "anyshape.fab")
    stub(monkeypatch, "anyshape.fab.plan",
         make_plan=lambda d: [{"path": "frame/left", "qty": 2, "process": "cnc", "cost_usd": 40.0}],
         curve=lambda d, plan: [{"units": 1, "usd_each": 180.0}, {"units": 10, "usd_each": 62.5},
                                {"units": 100, "usd_each": 41.25}],
         orders=lambda d, plan: [{"process": "cnc", "usd": 80.0, "min_usd": 100.0, "add_usd": 20.0}])
    md = make(sample(), tmp_path, generate=False, pdf=False)[0][1].read_text()
    sec = md.split("### Making more than one")[1].split("## 4.")[0]
    assert "| 10 | $62.50 |" in sec and "| 100 | $41.25 |" in sec
    assert "| cnc | $80.00 | $100.00 | $20.00 |" in sec
    flat = [{"units": n, "usd_each": 6.58} for n in (1, 10, 100)]  # own machine, no setup: nothing to say
    stub(monkeypatch, "anyshape.fab.plan", make_plan=lambda d: [{"path": "frame/left", "qty": 2, "process": "fdm"}],
         curve=lambda d, p: flat, orders=lambda d, p: [])
    assert "Making more than one" not in make(sample(), tmp_path, generate=False, pdf=False)[0][1].read_text()


def test_an_assembly_step_names_identical_parts_once():
    from anyshape.report.gather import assembly_order
    quad = next(s for s in assembly_order(drone()) if s["assembly"] == "quad")
    assert quad["parts"] == [("frame", 1, "made"), ("pad1 to pad4", 1, "made"), ("motor1 to motor4", 1, "bought"),
                             ("battery", 1, "bought")]


def test_the_design_table_lists_each_configuration(tmp_path, bare):
    from anyshape.report.compose import configs
    data = {"configs": {"joints_400": {"set": {".dof": 400}, "swap": {}, "pose": {}},
                        "joints_6": {"set": {".dof": 6, "arm.reach": 300.0}, "swap": {"arm/motor": "nema17"}},
                        "broken": "not a config"},
            "now": {"set": {".dof": 6, "arm.reach": 300.0}, "swap": {"arm/motor": "nema17"}}}
    head, table = configs(data)
    assert head == ("h", 3, "Configurations")
    assert table[1] == ["Configuration", "dof", "arm.reach", "Other changes"]
    assert table[2] == [["joints_400", "400", "default", ""], ["joints_6 (this report)", "6", "300", "1 swap"]]
    assert configs({"configs": {}}) == []


def test_numbers_round_before_they_choose_a_unit():
    import random

    from anyshape.report.doc import mass, sig, usd
    assert mass(999.9) == "1 kg" and mass(-999.5) == "-1 kg" and mass(999.4) == "999 g" and mass(1234.5) == "1.23 kg"
    assert sig(1086.5) == "1,087" and sig(-1086.5) == "-1,087" and sig(2.5e6) == "2,500,000"
    assert usd(-0.000123) == "$0.00" and usd(float("nan")) == "unknown" and usd(-2.5) == "-$2.50"
    rng = random.Random(7)
    for _ in range(3000):  # never scientific notation, never "-0", never more than three figures
        v = rng.choice((-1, 1)) * 10 ** rng.uniform(-6, 2.999)
        s = sig(v)
        assert "e" not in s and s not in ("-0", "0") and len(s.replace("-", "").replace(".", "").lstrip("0")) <= 3, (v, s)
        m = mass(v * 1000)
        assert m.endswith((" g", " kg")) and not m.startswith(("1,000 g", "-1,000 g")), (v, m)


def test_each_check_runs_alone_so_its_findings_and_seconds_are_its_own(tmp_path, bare, monkeypatch):
    from anyshape.model import Finding
    from anyshape.report.compose import strength_shown
    by = {"requirements": [Finding("info", "requirement.ok", "hook", "hook_holds: safety 2.06 at 1500 N, linear "
                                                                     "static analysis", kind="computed")],
          "edge": [Finding("warn", "sim.edge", "", "stops 3 mm short")], "clash": []}

    def run(design, only=None, timings=None):
        (name,) = only
        if name == "broken":
            return [Finding("info", "check.unavailable", "", "broken: raised ValueError")]
        timings[name] = 0.25 if name != "clash" else 0.000025
        return by[name]
    stub(monkeypatch, "anyshape.check", run=run, names=lambda: ["requirements", "edge", "clash", "broken"],
         sort=lambda fs: sorted(fs, key=lambda f: f.severity), ON_REQUEST=frozenset({"motion"}),
         REGISTRY={"requirements": "x:requirements", "edge": "x:edge", "clash": "x:clash", "broken": "x:broken",
                   "motion": "x:motion"})
    d = sample()
    d.requirements = [type("R", (), {"name": "hook_holds", "doc": "The hook holds the stalled actuator."})()]
    paths, data = make(d, tmp_path, generate=False, pdf=False)
    md = paths[1].read_text()
    table = md.split("### 4.4")[1].split("## 5.")[0]
    assert "| Check | Module | Method | Findings | Seconds |" in table
    assert "The checks ran one after another in 0.5 s, on revision abc123def456." in table
    assert "| edge | x |" in table and "| 1 | 0.25 |" in table
    assert "| clash | x |" in table and "| 0 | \\< 0.01 |" in table
    assert "| motion | x | not available | on request |" in table and "did not run" in table
    assert strength_shown(data) == ["requirement `hook_holds`"]  # found in what it reported
    assert "no structural calculation" not in md


def test_a_real_world_object_that_dwarfs_the_machine_leaves_the_cover(tmp_path, bare, monkeypatch):
    calls = []

    def render(design, path="", out=None, views=("sheet",), size=None, hide=(), **kw):
        calls.append((path, views, tuple(hide)))
        out.mkdir(parents=True, exist_ok=True)
        f = out / f"mover-{views[0]}.png"
        f.write_bytes(PNG)
        return [f]
    stub(monkeypatch, "anyshape.render", render=render, thumbnails=lambda *a, **k: [])
    d = sample()
    d.node("cart").props = {"bbox": [300.0, 0, 0, 1200.0, 730.0, 1044.0]}  # beyond the mover's 412 x 300 x 95.5
    paths, data = make(d, tmp_path, pdf=False)
    assert data["hero"] == "" and data["beyond"] == [("cart", "cart")]
    assert calls[0] == ("", ("sheet",), ("cart",)) and calls[1][:2] == ("", ("iso",))
    md = paths[1].read_text()
    assert "![](renders/report/mover-sheet.png)" in md.split("## 1. Gap")[0]
    assert "![With the cart](renders/report/mover-iso.png)" in md
    _, data = make(d, tmp_path, generate=False, pdf=False)
    assert [p.name for p in data["renders"]] == ["mover-sheet.png", "mover-iso.png"]


def test_a_chain_of_four_hundred_nested_links_reports(tmp_path, bare):
    node = leaf("x", definition="design:tip", shape_key="t", props={"mass_g": 1.0})
    for i in range(400):  # each link holds the next: a 400-joint arm
        node = Node(f"l{i}", f"link{i}", "assembly", definition="design:link",
                    children=[leaf(f"l{i}/plate", definition="design:plate", shape_key="p"), node])
    d = Design(None, Node("", "arm", "assembly", children=[node]), StaticProvider({}))
    paths, data = make(d, tmp_path, generate=False, pdf=False)
    assert len(data["tree_view"]) == 802 and paths[1].read_text().count("design:plate") >= 400


def test_an_offer_address_that_is_not_the_web_is_never_a_live_link(tmp_path, bare, monkeypatch):
    lines = [{"name": "motor", "category": "bought", "qty": 1, "unit_usd": 5.0, "ext_usd": 5.0, "supplier": "x",
              "url": url, "date": "2026-12-12"} for url in
             ("javascript:alert(1)", " JaVa\tScRipt:alert(2)", "data:text/html,<b>x</b>", "https://shop.example/m")]
    stub(monkeypatch, "anyshape.bom", rollup=lambda d: {"lines": lines, "totals": {"total_usd": 20.0}})
    paths, _ = make(sample(), tmp_path, generate=False, pdf=True)
    html, md = paths[0].read_text().lower(), paths[1].read_text().lower()
    for doc in (html, md):
        assert "(javascript" not in doc and 'href="javascript' not in doc and 'href=" java' not in doc
        assert 'href="data:' not in doc and "](data:" not in doc
    assert 'href="https://shop.example/m"' in html and "javascript:alert(1)" in html  # shown, not linked
    assert b"javascript" not in paths[2].read_bytes().lower()  # the PDF has no such link action
