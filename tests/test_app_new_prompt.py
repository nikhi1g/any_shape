"""`new NAME --prompt TEXT`: the template, gap, budget and failing requirement stubs read from the
request by rules, then the next five commands. Only the last test loads the kernel (tools/slot)."""
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from anyshape import app, cli, prompting
from anyshape.check.requirements import requirements

PARKING = ("a drone which weighs 250 grams and has a camera on it because the purpose of it is to look "
           "at parking lots to see which are available.")


def new(capsys, tmp_path, *argv):
    code = cli.main(["--no-daemon", "-C", str(tmp_path), "new", *argv])
    out, err = capsys.readouterr()
    return code, out.splitlines(), err


def load(d):
    """design.py's requirements, run as `anyshape check` runs them, on no design at all."""
    ns = {"__name__": "design"}
    exec(compile((d / "design.py").read_text(), str(d / "design.py"), "exec"), ns)
    reqs = [v for v in ns.values() if type(v).__name__ == "Requirement"]
    return ns, reqs


def test_the_parking_drone_prompt_is_the_drone_with_a_failing_250_g_stub(capsys, tmp_path):
    code, out, err = new(capsys, tmp_path, "pd", "--prompt", PARKING)
    assert code == 0, err
    d = tmp_path / "pd"
    j = json.loads((d / "anyshape.json").read_text())
    assert (j["root"], j["gap"], j["budget_usd"]) == ("design:pd", PARKING, None)  # no budget stated
    assert out[0].startswith("new ") and "template=drone" in out[0] and "because=drone" in out[0]
    assert "budget_from" not in out[0]
    src = (d / "design.py").read_text()
    assert "def mass_250_g(design):" in src and "LIMIT = 250.0  # g" in src and "TODO" in src
    assert "def mass_with_battery(design):" in src  # the example's own requirements stay
    ns, _ = load(d)
    ok, msg = ns["mass_250_g"].fn(None)
    assert ok is False and msg.startswith("TODO") and "250 g" in msg
    assert [ln for ln in out if ln.startswith("stub ")] == ['stub name=mass_250_g value=250 unit=g text="250 grams"']
    nxt = [ln for ln in out if ln.startswith("next ")]
    assert len(nxt) == 5 and nxt[0].startswith('next step=1 cmd="anyshape -C /') and '/pd check"' in nxt[0]
    assert "1 stub in" in nxt[0]
    stub = src[src.index("def mass_250_g(design):"):]
    assert "MASS_LIMIT_G = 250 above already holds this limit" in stub  # the template's own check, not the root mass
    assert 'design.node("")' not in stub


def test_h_usability_a_mass_hint_names_the_path_not_only_the_whole_design():
    qs = prompting.quantities("a cart of 3 kg")
    src, _ = prompting.stubs(qs, set())
    assert "design.node(PATH)" in src and "anyshape tree" in src
    src, _ = prompting.stubs(qs, set(), src="MASS_LIMIT_G = 3000.0\nLENGTH_MM = 3000\n")
    assert "MASS_LIMIT_G = 3000 above already holds" in src


def test_a_stated_budget_is_the_budget_and_the_flag_wins(capsys, tmp_path):
    code, out, _ = new(capsys, tmp_path, "a", "--prompt", PARKING + " Budget: 350 dollars.")
    assert code == 0 and json.loads((tmp_path / "a" / "anyshape.json").read_text())["budget_usd"] == 350.0
    assert "budget_usd=350" in out[0] and "budget_from=prompt" in out[0]
    assert "This is budget_usd" in (tmp_path / "a" / "design.py").read_text()
    code, out, _ = new(capsys, tmp_path, "b", "--prompt", PARKING + " Budget: $350.", "--budget", "400")
    assert code == 0 and json.loads((tmp_path / "b" / "anyshape.json").read_text())["budget_usd"] == 400.0
    assert "budget_from" not in out[0]
    code, out, _ = new(capsys, tmp_path, "c", "--prompt", "a robot arm, motors $8 each", "--from", "part")
    j = json.loads((tmp_path / "c" / "anyshape.json").read_text())
    assert code == 0 and j["budget_usd"] is None and j["root"] == "design:c"  # a price each is no budget; --from wins
    assert "def cost_8_usd(design):" in (tmp_path / "c" / "design.py").read_text()


def test_an_unknown_prompt_is_a_scene_whose_stubs_all_fail(capsys, tmp_path):
    text = "something to keep my cat off the counter: under 30 cm tall, runs 10 minutes on 5 V, about $35"
    code, out, err = new(capsys, tmp_path, "cat", "--prompt", text)
    assert code == 0, err
    d = tmp_path / "cat"
    j = json.loads((d / "anyshape.json").read_text())
    assert (j["root"], j["budget_usd"], j["gap"]) == ("scene", 35.0, text)
    ns, reqs = load(d)
    assert sorted(r.name for r in reqs) == ["cost_35_usd", "length_30_cm", "time_10_min", "voltage_5_v"]
    found = requirements(SimpleNamespace(requirements=reqs, project=None))
    assert len(found) == 4 and {f.code for f in found} == {"requirement.fail"}  # nothing passes silently
    assert "Length at most 300 mm" in ns["length_30_cm"].doc
    nxt = [ln for ln in out if ln.startswith("next ")]
    assert len(nxt) == 5 and "shape new body" in nxt[1]


def test_a_folder_name_with_quotes_still_makes_valid_python(capsys, tmp_path):
    code, _, err = new(capsys, tmp_path, 'it\'s """odd\\', "--prompt", "under 2 kg")
    assert code == 0, err
    _, reqs = load(tmp_path / 'it\'s """odd\\')
    assert [r.name for r in reqs] == ["mass_2_kg"]


def test_no_quantity_writes_no_design_and_a_scene_stays_codeless(capsys, tmp_path):
    code, out, _ = new(capsys, tmp_path, "s", "--prompt", "something nice for the garden")
    assert code == 0 and not (tmp_path / "s" / "design.py").exists()
    assert "template=scene" in out[0] and "because" not in out[0]
    assert len([ln for ln in out if ln.startswith("next ")]) == 5


def test_a_number_said_twice_is_one_stub_and_the_template_is_kept(capsys, tmp_path):
    code, out, _ = new(capsys, tmp_path, "x", "--prompt", "a 250 g drone, 250 grams at most", "--from", "assembly")
    src = (tmp_path / "x" / "design.py").read_text()
    assert code == 0 and "def mass_250_g(design):" in src and "Mass at most 250 g" in src and "_2(" not in src
    assert "def x(height=" in src  # the assembly template, named after the folder
    _, reqs = load(tmp_path / "x")
    assert [r.name for r in reqs] == ["mass_250_g"]


def test_a_stub_never_shadows_a_name_and_no_number_is_infinite():
    qs = prompting.quantities("250 g and 250 g, " + "9" * 400 + " g")
    src, names = prompting.stubs(qs, {"mass_250_g"})
    assert names == ["mass_250_g_2", "mass_250_g_3"] and "inf" not in src


@pytest.mark.parametrize("text, template, word", [
    (PARKING, "drone", "drone"),
    ("a robot arm that picks up a cup", "arm", "robot arm"),
    ("a robot that drives on the table and carries a dish", "robot", "robot"),
    ("an rc car that climbs a kerb", "car", "rc car"),
    ("an 800 mm glider with one motor", "plane", "glider"),
    ("a sensor board in a printed case for a drone", "board", "sensor board"),
    ("a quadcopter that films cars in a car park", "drone", "quadcopter"),
    ("a stand for my phone, cardboard look, with an alarm", "scene", ""),
    ("a hexapod that walks on six legs", "robot", "hexapod"),
    ("a flying camera over the parking lot", "drone", "flying camera"),
])
def test_the_first_word_that_names_a_template_picks_it(text, template, word):
    assert prompting.template(text) == (template, word)


def test_every_quantity_with_a_unit_is_read():
    qs = prompting.quantities("a 250 grams frame, 300 mm wide, flies 10 minutes on a 2S pack at 5 V for 35 dollars; "
                              "a 40 x 30 mm board, 5-12 V in, 2 kg max, at least 1.5 hours, 3 in the box, $1,200 budget")
    got = [(q.quantity, q.value, q.unit, q.sense) for q in qs]
    assert got == [("mass", 250.0, "g", ""), ("length", 300.0, "mm", ""), ("time", 10.0, "min", ""),
                   ("cells", 2.0, "S", ""), ("voltage", 5.0, "V", ""), ("cost", 35.0, "USD", ""),
                   ("length", 40.0, "mm", ""), ("length", 30.0, "mm", ""), ("voltage", 5.0, "V", ">="),
                   ("voltage", 12.0, "V", "<="), ("mass", 2000.0, "g", "<="), ("time", 90.0, "min", ">="),
                   ("cost", 1200.0, "USD", "")]
    assert prompting.budget(qs).value == 1200.0  # next to the word budget, not the largest by chance
    assert prompting.quantities("nothing measured here, 3 of them") == []
    q = prompting.quantities("runs between 5 and 12 V, costs between $20 and $40")
    assert [(x.name, x.sense) for x in q] == [("voltage_5_v", ">="), ("voltage_12_v", "<="), ("cost_20_usd", ">="),
                                               ("cost_40_usd", "<=")]
    q = prompting.quantities("works from -20 °C to 40 °C, from −10 to 50 °C")
    assert [(x.name, x.value) for x in q] == [("temperature_minus20_c", -20.0), ("temperature_40_c", 40.0),
                                              ("temperature_minus10_c", -10.0), ("temperature_50_c", 50.0)]
    q = prompting.quantities("400 degrees of freedom, a 96 gallon cart loaded to 100 lb")
    assert [(x.name, x.value, x.unit) for x in q] == [("volume_96_gal", 363.399531, "L"), ("mass_100_lb", 45359.237, "g")]


def test_a_long_request_reads_fast():
    import time
    t = time.perf_counter()
    b = prompting.read("a drone of 250 grams, 10 minutes on 2S at 5 V, $35. " * 2000)  # 104 KB
    assert time.perf_counter() - t < 2 and len(b.quantities) == 5 and b.budget_usd == 35.0


def test_stubs_compile_and_fail():
    qs = prompting.quantities('a 4s quad with 5 in props, 2300kv motors, 5.8 GHz video, a "quoted" 12" wheel')
    src, names = prompting.stubs(qs, set())
    ns = {}
    exec(compile("from anyshape import requirement\n" + src, "stubs", "exec"), ns)
    assert names == ["cells_4_s", "length_5_in", "motor_kv_2300_kv", "frequency_5p8_ghz", "length_12_in"]
    assert "LIMIT = 127.0  # mm, from '5 in'" in src and "LIMIT = 5800000000.0  # Hz" in src
    for n in names:
        ok, msg = ns[n].fn(None)
        assert ok is False and msg.startswith("TODO")


def test_the_five_commands_of_a_new_scene_run_and_check_fails_on_its_stubs(tmp_path):
    """The kernel's own run of what `new` prints: check exits 1 with one requirement.fail per number,
    and the hand-built first part, its placing and the picture all work."""
    import shlex
    out = subprocess.run([sys.executable, "-m", "anyshape", "--no-daemon", "new", "cat", "--prompt",
                          "under 30 cm tall, $35"], cwd=tmp_path, capture_output=True, text=True, timeout=60,
                         env={**os.environ, "PYTHONPATH": str(app.PKG.parent)})
    cmds = [ln.split('cmd="', 1)[1].split('" why=', 1)[0] for ln in out.stdout.splitlines() if ln.startswith("next ")]
    assert len(cmds) == 5 and all(c.startswith("anyshape -C cat ") for c in cmds), out.stdout
    env = {**os.environ, "PYTHONPATH": str(app.PKG.parent), "ANYSHAPE_NO_DAEMON": "1"}
    codes = []
    for c in cmds:
        argv = shlex.split(c)[1:]
        if argv[2] == "check":
            argv[2:] = ["--json", "check", "--only", "requirements"]
        r = subprocess.run([sys.executable, "-m", "anyshape", *argv], cwd=tmp_path, capture_output=True,
                           text=True, timeout=300, env=env)
        codes.append(r.returncode)
        if argv[-1] == "requirements":
            rows = [json.loads(ln) for ln in r.stdout.splitlines() if ln.startswith("{")]
            fails = sorted(x["msg"].split(":")[0] for x in rows if x.get("code") == "requirement.fail")
            assert fails == ["cost_35_usd", "length_30_cm"], r.stdout[-2000:] + r.stderr[-2000:]
        else:
            assert r.returncode == 0, c + "\n" + r.stdout[-2000:] + r.stderr[-2000:]
    assert codes == [1, 0, 0, 0, 0]
    assert (tmp_path / "cat" / "out" / "renders" / "cat-iso.png").exists()


def test_promises_in_words_are_requirements_named_with_what_to_fill_in(capsys, tmp_path):
    text = ("a paper towel holder that does not tip or slide when a sheet is torn off, holds a full roll, "
            "fits the counter, reaches the shelf")
    code, out, _ = new(capsys, tmp_path, "h", "--prompt", text, "--budget", "30")
    rows = [ln.split(" text=")[0] for ln in out if ln.startswith("stub ")]
    assert code == 0 and rows == [
        "stub name=does_not_tip about=stability fill=PUSH_N,HEIGHT_MM",
        "stub name=does_not_slide about=friction fill=PUSH_N,FRICTION",
        "stub name=holds_the_load about=load fill=PATH,LOAD_N",
        "stub name=fits about=clearance fill=PART,OTHER,GAP_MM",
        "stub name=reaches about=reach fill=PATH,REACH_MM"]
    _, reqs = load(tmp_path / "h")
    found = requirements(SimpleNamespace(requirements=reqs, project=None))
    assert len(found) == 5 and all("TODO" in f.msg and f.code == "requirement.fail" for f in found)


@pytest.mark.parametrize("text", ["a drawer that slides open", "a pen with a fine tip", "a wall hook with a hold",
                                  "a holder for spoons", "a bracket that holds 5 kg", "keep it out of reach"])
def test_words_that_promise_nothing_or_carry_their_number_are_no_need(text):
    assert prompting.needs(text) == []


def test_a_filled_in_need_judges_the_design(tmp_path):
    """Needs the kernel. A 100 mm steel cube: each need passes when the design meets it and fails when not."""
    from anyshape.core.evaluate import build
    from anyshape.project import Project
    (tmp_path / "design.py").write_text(
        "from anyshape import Assembly, assembly, part\n\n"
        "@part(material='mild_steel', process='cnc')\ndef cube():\n"
        "    from build123d import Align, Box\n"
        "    return Box(100, 100, 100, align=(Align.CENTER, Align.CENTER, Align.MIN))\n\n"
        "@assembly\ndef main():\n    a = Assembly()\n    a.add('a', cube())\n    a.add('b', cube(), at=(103, 0, 0))\n    return a\n")
    Project(tmp_path, {"name": "t", "root": "design:main"}).save()
    design = build(Project.load(tmp_path))
    src, _ = prompting.need_stubs(prompting.needs("does not tip or slide, holds a pot, fits a shelf, reaches the wall"), set())

    def says(**fill):
        s = src.replace("PART, OTHER = None, None", "PART, OTHER = 'a', 'b'").replace("PATH = None", "PATH = 'a'")
        for k, v in fill.items():
            s = s.replace(f"{k} = None", f"{k} = {v}")
        ns = {"requirement": lambda f: f}
        exec(s, ns)
        return {n: bool(ns[n](design)[0]) for n in ("does_not_tip", "does_not_slide", "holds_the_load", "fits", "reaches")}
    assert set(says(PUSH_N=10, HEIGHT_MM=100, FRICTION=0.5, LOAD_N=100, GAP_MM=3, REACH_MM=100).values()) == {True}
    assert set(says(PUSH_N=1e4, HEIGHT_MM=100, FRICTION=0.5, LOAD_N=1e7, GAP_MM=4, REACH_MM=200).values()) == {False}
