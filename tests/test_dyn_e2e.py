"""The sim verbs on a design built by the evaluator from code, ports and joints included."""
import json

DESIGN = '''
from anyshape import Assembly, assembly, part, revolute
from build123d import Box, Location, Pos, Rot


@part(material="PLA", process="fdm")
def post(h=100.0):
    return Pos(0, 0, h / 2) * Box(20, 20, h), {"top": Location((0, 0, h))}


@part(material="PLA", process="fdm")
def link(length=100.0):
    return Pos(length / 2 + 10, 0, 0) * Box(length, 10, 10), {"end": Location((length + 10, 0, 0))}


@assembly
def main():
    a = Assembly()
    p = a.add("post", post())
    a.add("arm", link(), at=p["top"] * Rot(-90, 0, 0), joint=revolute(-90, 90, 0, effort=1.0, velocity=90))
    return a
'''


def test_sim_verbs_on_a_built_design(tmp_path):
    from anyshape.commands import sim
    from anyshape.context import Ctx
    (tmp_path / "design.py").write_text(DESIGN)
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "e2e", "root": "design:main"}))
    ctx_rows = []
    ctx = Ctx(None, str(tmp_path), json_mode=True, out=ctx_rows.append, err=ctx_rows.append)

    def call(*argv):
        ctx_rows.clear()
        code = sim.run(list(argv), ctx)
        return code, [json.loads(x) if x.startswith("{") else x for x in ctx_rows]

    code, rows = call("joints")
    assert rows[0]["path"] == "arm" and rows[0]["axis"] == [0.0, 1.0, 0.0] and rows[0]["origin"] == [0.0, 0.0, 100.0]
    code, rows = call("sweep", "arm", "--steps", "12")
    assert code == 1 and rows[-1]["msg"].startswith("13 steps") and "clear -90 to 0" in rows[-1]["msg"]
    code, rows = call("ik", "arm:end", "0,0,210")  # straight up: 110 mm above the pivot
    assert code == 0 and abs(rows[1]["value"] + 90) < 0.5
    code, rows = call("motors")
    assert code == 0 and rows[1]["path"] == "arm" and rows[1]["peak"] > 0
    code, rows = call("urdf")
    assert code == 0 and (tmp_path / "out/sim/e2e.urdf").is_file()
    code, rows = call("settle", "--seconds", "0.5")
    assert code == 0 and rows[0]["settled"] and rows[1]["saturated"] is False


CART = '''
from anyshape import Assembly, assembly, continuous, part
from build123d import Box, Cylinder, Location, Pos, Rot


@part(material="PLA", process="fdm")
def chassis():
    return Box(300, 200, 40)


@part(material="TPU", process="fdm", friction=0.9)
def wheel(r=50.0):
    return Cylinder(r, 20)


@assembly
def axle(track=250.0):
    a = Assembly()
    for name, y, rx in (("left", track / 2, -90), ("right", -track / 2, 90)):
        a.add(name, wheel(), at=Location((0, y, 0), (rx, 0, 0)), joint=continuous(effort=2.0, velocity=180))
    return a


@assembly
def main():
    a = Assembly()
    a.add("chassis", chassis(), at=(0, 0, 80))
    a.add("front", axle(), at=(100, 0, 50))
    a.add("rear", axle(), at=(-100, 0, 50))
    return a
'''


def test_a_cart_from_code_drives(tmp_path):
    from anyshape.commands import sim
    from anyshape.context import Ctx
    (tmp_path / "design.py").write_text(CART)
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "cart", "root": "design:main"}))
    out = []
    ctx = Ctx(None, str(tmp_path), json_mode=True, out=out.append, err=out.append)
    assert sim.run(["joints"], ctx) == 0
    rows = [json.loads(x) for x in out]
    assert [r["path"] for r in rows[:-1]] == ["front/left", "front/right", "rear/left", "rear/right"]
    out.clear()
    assert sim.run(["drive", "--seconds", "1"], ctx) == 0, out
    r = json.loads(out[0])
    assert 120 < r["distance_mm"] < 160 and abs(r["slip"]) < 0.1 and abs(r["drift_mm"]) < 5, r
