"""fab.cost: one model per process, every coefficient carried with its source."""
import pytest

from anyshape.model import Design

bd = pytest.importorskip("build123d")


def one(shape, **fields):
    return Design.of({"p": (shape, fields)})


@pytest.mark.parametrize("process", ["fdm", "sla", "sls", "cnc", "laser", "sheet"])
def test_every_process_prices_with_sources(process):
    from anyshape.fab.cost import estimate
    d = one(bd.Box(60, 40, 3) - bd.Cylinder(5, 3), material="aluminium" if process in ("cnc", "sheet") else "PETG")
    e = estimate(d, "p", process=process)
    assert e["process"] == process and e["kind"] == "estimate"
    assert e["cost_usd"] > 0 and e["time_h"] > 0 and e["basis"]
    assert abs(sum(b["usd"] for b in e["breakdown"]) - e["cost_usd"]) < 0.05
    for b in e["breakdown"]:
        for c in b.get("coef", []):
            assert c["kind"] in ("estimate", "datasheet") and c["src"], c
    assert set(e["alt"]) == {"hobby"}


def test_hobby_is_cheaper_and_bigger_costs_more():
    from anyshape.fab.cost import estimate
    small = one(bd.Box(20, 20, 20), material="PLA", process="fdm")
    big = one(bd.Box(40, 40, 40), material="PLA", process="fdm")
    s, b = estimate(small, "p"), estimate(big, "p")
    assert b["cost_usd"] > s["cost_usd"] and b["grams"] > 4 * s["grams"]
    assert s["alt"]["hobby"] < s["cost_usd"]
    assert estimate(small, "p", rates="hobby")["rates"] == "hobby"


def test_laser_counts_cut_length_and_pierces():
    from anyshape.fab.cost import profile
    d = one(bd.Box(100, 50, 3) - bd.Pos(20, 0, 0) * bd.Cylinder(5, 3) - bd.Pos(-20, 0, 0) * bd.Cylinder(5, 3),
            material="plywood", process="laser")
    p = profile(d, d.node("p"), __import__("anyshape.fab.common", fromlist=["x"]).part_of(d, d.node("p")))
    assert p["flat"] and p["t"] == pytest.approx(3)
    assert p["pierces"] == 3
    assert p["cut_mm"] == pytest.approx(300 + 2 * 3.14159 * 10, rel=0.01)


def test_cnc_counts_setups():
    from anyshape.fab.cost import estimate
    plain = one(bd.Box(40, 40, 20), material="aluminium", process="cnc")
    side = one(bd.Box(40, 40, 20) - bd.Pos(20, 0, 0) * bd.Box(10, 10, 10), material="aluminium", process="cnc")
    assert estimate(plain, "p")["setups"] == 2
    assert estimate(side, "p")["setups"] == 3


def test_no_declared_process_prices_the_recommendation():
    from anyshape.fab.cost import estimate
    from anyshape.fab.plan import make_plan
    d = one(bd.Box(80, 40, 3) - bd.Cylinder(4, 3), material="aluminium")
    e = estimate(d, "p")
    assert e["process"] == make_plan(d)[0]["process"] == "laser"


def test_identical_parts_share_setup():
    from anyshape.fab.cost import estimate
    shape = bd.Box(40, 40, 20) - bd.Pos(0, 0, 5) * bd.Box(20, 20, 10)
    one_part = Design.of({"a": (shape, {"material": "aluminium", "process": "cnc"})})
    ten = Design.of({"a": (shape, {"material": "aluminium", "process": "cnc", "qty": 10})})
    e1, e10 = estimate(one_part, "a"), estimate(ten, "a")
    assert e10["batch"] == 10 and e1["batch"] == 1
    setup1 = next(b["usd"] for b in e1["breakdown"] if b["item"].startswith("setups"))
    setup10 = next(b["usd"] for b in e10["breakdown"] if b["item"].startswith("setups"))
    assert setup10 == pytest.approx(setup1 / 10, abs=0.01)
    assert e10["cost_usd"] < e1["cost_usd"]


def test_laser_service_follows_the_published_quantity_curve():
    from anyshape.fab.cost import estimate
    IN = 25.4
    plate = bd.Box(4 * IN, 2 * IN, 0.25 * IN)
    one_ = estimate(Design.of({"p": (plate, {"material": "aluminium 5052"})}), "p", process="laser")
    hundred = estimate(Design.of({"p": (plate, {"material": "aluminium 5052", "qty": 100})}), "p", process="laser")
    assert one_["cost_usd"] == pytest.approx(7.23, rel=0.15)  # SendCutSend, q 1
    assert hundred["cost_usd"] == pytest.approx(5.16, rel=0.15)  # SendCutSend, q 100
    assert isinstance(one_["alt"]["hobby"], float)


def test_rate_set_selector_and_overrides_coexist(tmp_path):
    from anyshape.fab.cost import estimate
    from anyshape.project import Project
    proj = Project(tmp_path, {"settings": {"fab": {"rate_set": "hobby",
                                                   "rates": {"fdm": {"hobby": {"machine_usd_per_h": 10.0}}}}}})
    d = Design.of({"p": (bd.Box(20, 20, 20), {"material": "PLA", "process": "fdm"})}, project=proj)
    e = estimate(d, "p")
    mach = next(b for b in e["breakdown"] if b["item"] == "machine")["usd"]
    assert e["rates"] == "hobby" and mach == pytest.approx(10.0 * e["time_h"], abs=0.02)
