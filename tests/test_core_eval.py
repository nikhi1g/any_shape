"""core: all of docs/design.md section 3: set, swap, pose, add, place, scene, shape:NAME, the
catalog, wires, errors in user code, and a clean sys.modules."""
from __future__ import annotations

import sys
import types

import pytest

from anyshape.core import build
from anyshape.core import frames as F

SRC = '''
from anyshape import Assembly, P, assembly, buy, part, ref, revolute, slider


@part(material="PETG", process="fdm")
def block(w=P(20.0, 5, 100, "mm"), h=10.0):
    from build123d import Box, Pos, Align
    return Box(w, w, h, align=(Align.CENTER, Align.CENTER, Align.MIN)), {"top": Pos(0, 0, h)}


@part
def rod(length=50.0, dia=8.0):
    from build123d import Cylinder, Align
    return Cylinder(dia / 2, length, align=(Align.CENTER, Align.CENTER, Align.MIN))


@part
def broken(n=0.0):
    return 1 / n


@assembly
def arm(reach=40.0):
    a = Assembly()
    b = a.add("base", block())
    a.add("link", rod(length=reach), at=b["top"], joint=revolute(-90, 90, value=10))
    a.add("slide", block(w=10), at=(100, 0, 0), joint=slider(0, 30))
    a.add("motor", buy("gizmo", size=(40, 20, 10), mass_g=30, price=5.0, supplier="Shop"))
    a.add("roll", ref("no_such_thing"))
    a.wire("motor.out", "base.in", signal="pwr")
    return a


@assembly
def main(height=10.0):
    a = Assembly()
    a.add("left", arm())
    a.add("right", arm(reach=60), at=(0, 200, 0))
    a.add("bad", broken())
    a.add("plate", block(h=height))
    return a
'''


@pytest.fixture
def proj(make_project):
    def make(**data):
        return make_project({"design.py": SRC}, root="design:main", **data)
    return make


def errors(d, code=None):
    return [f for f in d.findings if f.severity == "error" and (code is None or f.code == code)]


def real(d):
    """Findings other than info notes (which depend on what other modules have landed)."""
    return [f for f in d.findings if f.severity != "info"]


def codes(d):
    return sorted(f.code for f in real(d))


def test_tree_frames_joints_and_findings(proj):
    d = build(proj())
    left = d.node("left")
    assert [c.name for c in left.children] == ["base", "link", "slide", "motor", "roll"]
    # the link turns 10 degrees about Z on the base's top port
    link = d.node("left/link")
    assert link.joint["kind"] == "revolute" and link.joint["value"] == 10
    assert F.close(link.local, F.mul(F.translate(0, 0, 10), F.rot_z(10)))
    assert F.close(d.node("right").world, F.translate(0, 200, 0))
    assert F.close(d.node("right/link").world, F.mul(F.translate(0, 200, 10), F.rot_z(10)))
    assert link.meta["on"] == "left/base" and "on" not in d.node("left/slide").meta
    # identical parts share one shape
    assert d.node("left/base").shape_key == d.node("right/base").shape_key
    assert d.node("left/link").shape_key != d.node("right/link").shape_key
    # wires are copied as written
    assert d.node("left").meta["wires"] == [{"a": "motor.out", "b": "base.in", "signal": "pwr"}]
    # an exception in user code is a finding at its path, with file:line, and the rest builds
    (e,) = errors(d)
    assert e.code == "build.error" and e.path == "bad"
    line = SRC.splitlines().index("    return 1 / n") + 1
    assert e.msg.startswith(f"design.py:{line}: ZeroDivisionError")
    assert d.node("bad").shape_key is None and d.node("plate").shape_key
    # an unknown catalog key without an envelope is a warning, not a failure
    assert [f.path for f in d.findings if f.code == "build.unresolved"] == ["left/roll", "right/roll"]


def test_bought_from_the_catalog_with_inline_offer(proj):
    d = build(proj())
    m = d.node("left/motor")
    assert m.kind == "bought" and m.definition == "catalog:gizmo" and m.key == "gizmo"
    assert m.meta["inline"] == {"size": (40, 20, 10), "mass_g": 30, "price": 5.0, "supplier": "Shop"}
    assert m.meta["mass_g"] == 30
    assert d.shape(m).volume == pytest.approx(40 * 20 * 10)


def test_set_unknown_and_invalid(proj):
    d = build(proj(set={"plate.h": 25, "left/base.w": 30, ".height": 12, "nope.w": 1,
                        "plate.zzz": 1, "right/base.w": 1000}))
    assert d.node("plate").params["h"] == 25.0 and d.node("plate").overridden == ["h"]
    assert d.node("left/base").params["w"] == 30.0
    assert d.node("right/base").params["w"] == 20.0  # out of range: kept the code's value
    stale = sorted(f.msg for f in d.findings if f.code == "params.stale")
    assert stale == ["set nope.w: no node at 'nope'", "set plate.zzz: the node has no parameter 'zzz'"]
    (inv,) = [f for f in d.findings if f.code == "params.invalid"]
    assert inv.path == "right/base" and "maximum" in inv.msg
    assert d.node("").params["height"] == 12.0


def test_swap_pose_place(proj):
    d = build(proj(swap={"plate": "design:rod", "left/motor": "design:block", "ghost": "design:rod"},
                   set={"plate.length": 5},
                   pose={"left/link": 120, "right/slide": 15, "left/base": 3},
                   place={"plate": {"pos": [0, 0, 50], "rot": [0, 0, 90]}}))
    plate = d.node("plate")
    assert plate.definition == "design:rod" and plate.params == {"length": 5.0, "dia": 8.0}
    assert d.node("left/motor").definition == "design:block"
    lim = [f for f in d.findings if f.code == "joint.limit"]
    assert [(f.path, f.value, f.limit) for f in lim] == [("left/link", 120.0, 90.0)]
    assert d.node("left/link").joint["value"] == 90
    assert F.close(d.node("right/slide").local, F.translate(100, 0, 15))
    assert F.close(plate.local, F.mul(F.translate(0, 0, 50), F.rot_z(90)))
    assert {(f.code, f.path) for f in d.findings} >= {("swap.stale", "ghost"), ("pose.stale", "left/base")}


def test_scene_root_add_and_shapes(make_project, monkeypatch):
    calls = []

    def fake_build(ops, base_dir, findings=None):
        from build123d import Box
        calls.append(len(ops))
        if any(op.get("op") == "bad" for op in ops):
            findings.append(__import__("anyshape.model").model.Finding("error", "direct.op", "", "op b2: bad"))
        return Box(*ops[0]["size"])

    from anyshape.direct import ops as real
    pkg = types.ModuleType("anyshape.direct")
    pkg.ops = types.SimpleNamespace(build=fake_build, whole=real.whole, imported=real.imported)
    monkeypatch.setitem(sys.modules, "anyshape.direct", pkg)
    proj = make_project(
        {"design.py": SRC}, root="scene",
        shapes={"brick": {"material": "PLA", "process": "fdm", "ports": {"top": {"pos": [0, 0, 5]}},
                          "ops": [{"id": "a1", "op": "box", "size": [10, 10, 10]}]},
                "half": {"ops": [{"id": "b1", "op": "box", "size": [5, 5, 5]}, {"id": "b2", "op": "bad"}]}},
        add={"": [{"name": "b1", "use": "shape:brick", "pos": [10, 0, 0], "rot": [0, 0, 90]},
                  {"name": "b2", "use": "shape:brick", "qty": 3},
                  {"name": "r", "use": "design:rod", "params": {"length": 7, "nope": 1}},
                  {"name": "h", "use": "shape:half"},
                  {"name": "m", "use": "shape:missing"}],
             "r": [{"name": "x", "use": "shape:brick"}]},
        place={"b2": {"pos": [0, 0, 1]}})
    d = build(proj)
    assert d.root.definition == "scene"
    assert [c.name for c in d.root.children] == ["b1", "b2", "r", "h", "m"]
    b1, b2 = d.node("b1"), d.node("b2")
    assert b1.definition == "shape:brick" and b1.material == "PLA" and b2.qty == 3
    assert b1.shape_key == b2.shape_key and calls == [1, 2]
    assert F.close(b1.world, F.mul(F.translate(10, 0, 0), F.rot_z(90)))
    assert F.close(b2.world, F.translate(0, 0, 1))
    assert b2.meta["place"] == {"pos": [0, 0, 1]} and b1.meta["ops"][0]["id"] == "a1"
    assert b1.ports["top"] == F.translate(0, 0, 5)
    assert d.node("r").params["length"] == 7.0
    assert {(f.code, f.path) for f in d.findings} >= {
        ("direct.op", "h"), ("build.shape", "m"), ("add.stale", "r")}
    assert d.node("h").shape_key  # the body so far is shown
    d2 = build(proj)  # a second build hits the cache and repeats the partial build's finding
    assert calls == [1, 2] and ("direct.op", "h") in {(f.code, f.path) for f in d2.findings}


def test_modules_import_each_other_and_leave_nothing(make_project):
    sentinel = types.ModuleType("helpers")
    sys.modules["helpers"] = sentinel
    try:
        proj = make_project({
            "helpers.py": "SIDE = 12.0\ndef side():\n    return SIDE\n",
            "design.py": "from anyshape import part\nimport helpers\n\n@part\ndef cube(k=1.0):\n"
                         "    from build123d import Box\n    s = helpers.side() * k\n    return Box(s, s, s)\n",
        }, root="design:cube")
        d = build(proj)
        assert not real(d) and d.shape("").volume == pytest.approx(12.0 ** 3)
        assert sys.modules["helpers"] is sentinel and "design" not in sys.modules
    finally:
        sys.modules.pop("helpers", None)


def test_module_errors_and_shadowing(make_project):
    proj = make_project({
        "design.py": "from anyshape import part\n\n@part\ndef cube(k=1.0):\n"
                     "    from build123d import Box\n    return Box(k, k, k)\n",
        "oops.py": "x = 1\nraise RuntimeError('half written')\n",
        "json.py": "x = 1\n",
    }, root="design:cube")
    d = build(proj)
    got = {(f.code, f.msg) for f in d.findings}
    assert ("build.error", "oops.py:2: RuntimeError: half written") in got
    assert any(c == "build.shadow" and "json" in m for c, m in got)
    assert d.node("").shape_key  # the rest still builds
    assert "oops" not in sys.modules and sys.modules["json"].__name__ == "json"


def test_root_errors(make_project):
    d = build(make_project({"design.py": "x = 1\n"}, root="design:main"))
    assert [f.code for f in real(d)] == ["build.root"] and d.root.kind == "assembly"
    d = build(make_project({"design.py": "def main(:\n"}, root="design:main", name="syn"))
    assert codes(d) == ["build.error", "build.root"] and "design.py:1" in real(d)[0].msg


def test_definition_edit_changes_only_its_key(make_project):
    proj = make_project({"design.py": SRC}, root="design:main")
    d1 = build(proj)
    src2 = SRC.replace("return Cylinder(dia / 2, length,", "return Cylinder(dia / 2 + 1, length,")
    (proj.dir / "design.py").write_text(src2 + "\n# a comment changes nothing\n")
    d2 = build(proj)
    assert d1.node("plate").shape_key == d2.node("plate").shape_key
    assert d1.node("left/link").shape_key != d2.node("left/link").shape_key
    assert [b["path"] for b in d2.stats["built"]] == ["left/link", "right/link"]


def test_set_on_a_catalog_item_reaches_the_catalog(proj):
    d = build(proj(set={"left/motor.x": 50}))
    m = d.node("left/motor")
    assert m.params["x"] == 50.0 and m.overridden == ["x"]
    assert d.shape(m).volume == pytest.approx(50 * 20 * 10)
    assert not [f for f in d.findings if f.code == "params.stale"]


def test_subpackages_requirements_and_cleanup(make_project):
    proj = make_project({
        "parts/__init__.py": "",
        "parts/gears.py": "from anyshape import part\n\n@part\ndef gear(t=12):\n"
                          "    from build123d import Cylinder\n    return Cylinder(t / 2, 4)\n",
        "design.py": "from anyshape import Assembly, assembly, requirement\nfrom parts.gears import gear\n\n"
                     "@assembly\ndef main():\n    a = Assembly()\n    a.add('g', gear())\n    return a\n\n"
                     "@requirement\ndef small(design):\n    'Fits a shelf.'\n    return True\n",
    }, root="design:main")
    d = build(proj)
    assert not real(d) and d.node("g").definition == "parts.gears:gear"
    assert [r.name for r in d.requirements] == ["small"]
    assert "parts.gears:gear" in d.library and "design:main" in d.library
    assert not [m for m in sys.modules if m == "parts" or m.startswith("parts.") or m == "design"]


def _two_designs(make_project):
    """Two projects that name their modules alike (design, helpers) and differ in code and settings.
    Each module waits at import, so two builds on threads are inside each other's imports."""
    def files(side, extra):
        return {"helpers.py": f"import time\ntime.sleep(0.05)\nSIDE = {side}\n",
                "design.py": "import time\nfrom anyshape import Assembly, assembly, part\nimport helpers\n"
                             "time.sleep(0.05)\n\n@part\ndef cube(k=1.0):\n    from build123d import Box\n"
                             "    s = helpers.SIDE * k\n    return Box(s, s, s)\n\n"
                             f"@assembly\ndef main():\n    a = Assembly()\n    a.add('{extra}', cube())\n    return a\n"}
    a = make_project(files(10.0, "alpha"), name="a", root="design:main", set={"alpha.k": 2})
    b = make_project(files(3.0, "beta"), name="b", root="design:main")
    return {a: ("alpha", 20.0 ** 3, 2.0), b: ("beta", 3.0 ** 3, 1.0)}


def _sees_only_itself(proj, d, want):
    name, volume, k = want[proj]
    assert not real(d) and [c.name for c in d.root.children] == [name]
    assert d.node(name).params["k"] == k and d.shape(name).volume == pytest.approx(volume)


def test_designs_in_one_process_see_only_their_own_code_and_settings(make_project):
    """The application evaluates many designs in one life: in either order, and on two threads at
    once, each sees only its own modules, parts and settings, and leaves none behind."""
    from concurrent.futures import ThreadPoolExecutor
    want = _two_designs(make_project)
    a, b = list(want)
    for proj in (a, b, a, b, a):
        _sees_only_itself(proj, build(proj), want)
    for order in ((a, b), (b, a)):
        with ThreadPoolExecutor(2) as pool:
            for proj, d in zip(order, pool.map(build, order)):
                _sees_only_itself(proj, d, want)
    assert not [m for m in sys.modules if m in ("design", "helpers")]


def test_a_priced_item_without_a_shape_is_quiet(make_project):
    proj = make_project({"design.py": "from anyshape import Assembly, assembly, buy\n\n@assembly\ndef main():\n"
                                      "    a = Assembly()\n    a.add('charger', buy('usb_charger', price=12.0, supplier='Shop'))\n"
                                      "    a.add('typo', buy('m3_bolt_tpyo'))\n    return a\n"}, root="design:main")
    d = build(proj)
    c = d.node("charger")
    assert c.meta["loose"] is True and c.shape_key is None
    assert [(f.code, f.path) for f in real(d)] == [("build.unresolved", "typo")]
