"""Closed kinematic loops: an equality connect holds the coupler of a four-bar on its rocker as the crank turns.

The raw case is hand-written MJCF; the rest is `examples/four_bar`, whose coupler declares
`close=("rocker", "tip_under")`, through `mjcf.build`, the simulator and `check`.
"""
import importlib.util
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

mujoco = pytest.importorskip("mujoco")

EX = Path(__file__).resolve().parents[1] / "examples" / "four_bar"

FOURBAR = """<mujoco><option timestep="0.001" gravity="0 0 0"><flag contact="disable"/></option><worldbody>
<body name="crank"><joint name="j0" type="hinge" axis="0 1 0" damping="2"/>
 <geom type="capsule" fromto="0 0 0 0 0 1" size="0.05"/>
 <body name="coupler" pos="0 0 1"><joint type="hinge" axis="0 1 0" damping="1"/>
  <geom type="capsule" fromto="0 0 0 2 0 0" size="0.05"/><site name="cend" pos="2 0 0"/></body></body>
<body name="rocker" pos="2 0 0"><joint type="hinge" axis="0 1 0" damping="1"/>
 <geom type="capsule" fromto="0 0 0 0 0 1" size="0.05"/><site name="rtip" pos="0 0 1"/></body>
</worldbody><actuator><position joint="j0" kp="50"/></actuator></mujoco>"""


def gap(xml, turn=0.6):
    m = mujoco.MjModel.from_xml_string(xml)
    d = mujoco.MjData(m)
    d.ctrl[0] = turn
    mujoco.mj_step(m, d, nstep=1500)
    return d.qpos[0], np.linalg.norm(d.site("cend").xpos - d.site("rtip").xpos)


def test_fourbar_coupler_stays_attached():
    from anyshape.sim import loops
    crank, g = gap(loops.close(FOURBAR, [("coupler", "rocker", (2, 0, 0))]))
    assert crank > 0.3 and g < 1e-2  # the crank turned and the loop held
    _, open_gap = gap(FOURBAR)
    assert open_gap > 0.1  # without the closure the coupler swings free
    with pytest.raises(ValueError, match="nope"):
        loops.close(FOURBAR, [("coupler", "nope", (0, 0, 0))])


# -- examples/four_bar ---------------------------------------------------------------------------------------
def _module():
    spec = importlib.util.spec_from_file_location("four_bar_design", EX / "design.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def four_bar(tmp_path_factory):
    from anyshape.context import Ctx
    d = tmp_path_factory.mktemp("four_bar")
    for f in ("design.py", "anyshape.json"):
        shutil.copy(EX / f, d / f)
    return Ctx(None, str(d)).design()


def turn(design, seconds=1.5, deg_s=360.0):
    """Run the crank at `deg_s`; (crank turned deg, largest pin gap mm, rocker min and max deg, sim)."""
    from anyshape.sim import loops
    from anyshape.sim.dynamics import Sim
    sim = Sim(design)
    gaps, rocker = [0.0], []

    def watch(i):
        if i % 5 == 0:
            gaps.append(max(loops.gap_mm(sim.model, sim.data).values(), default=0.0))
            rocker.append(sim.q("rocker"))

    c0 = sim.q("crank")
    sim.run(seconds, {"crank": deg_s}, watch)
    return sim.q("crank") - c0, max(gaps), min(rocker), max(rocker), sim


def test_four_bar_closure_reaches_the_export(four_bar):
    from anyshape.sim import loops, mjcf
    (b1, b2, anchor), = loops.closures(four_bar)
    assert (b1, b2) == ("coupler", "rocker")  # the bodies mjcf.build names: the links the parts move with
    assert np.linalg.norm(anchor) * 1000 == pytest.approx(90.0, abs=1e-6)  # the coupler's pin to pin, in its frame
    xml, _, info = mjcf.build(four_bar)
    assert '<connect name="close:coupler" body1="coupler" body2="rocker"' in xml
    assert {"coupler", "rocker"} <= set(info["links"]) and not info["free"]  # sim.base fixed: bolted to the bench


def test_four_bar_loop_holds_while_the_crank_turns(four_bar):
    turned, worst, lo, hi, sim = turn(four_bar)
    assert turned > 360 and not sim.unstable  # more than one full turn of the crank
    assert worst < 0.5  # mm: the pin stays shut (measured 0.31 at 1 ms steps)
    m = _module()
    want = m.swing(m.GROUND, m.CRANK, m.COUPLER, m.ROCKER)
    assert hi - lo == pytest.approx(want, abs=1.0)  # the simulated rocker swings as the law of cosines says
    assert 85.0 < lo < hi < 150.0  # inside the rocker joint's stated range


def test_without_the_closure_the_rocker_stays_put(four_bar):
    n = four_bar.node("coupler")
    saved = n.meta.pop("close")
    try:
        turned, worst, lo, hi, _ = turn(four_bar, seconds=0.5)
    finally:
        n.meta["close"] = saved
    assert turned > 90 and worst == 0.0 and hi - lo < 1.0  # nothing drives the rocker: the loop did


def test_closure_errors_name_the_fix(four_bar):
    from anyshape.sim import loops
    n = four_bar.node("coupler")
    saved = n.meta["close"]
    try:
        n.meta["close"] = ("rocker", "nope")
        with pytest.raises(ValueError, match="no port 'nope'.*tip, tip_under"):
            loops.closures(four_bar)
        n.meta["close"] = ("coupler", (0, 0, 0))
        with pytest.raises(ValueError, match="already moves with it"):
            loops.closures(four_bar)
        n.meta["close"] = ("rockr", "tip_under")
        with pytest.raises(KeyError, match="rockr"):
            loops.closures(four_bar)
        n.meta["close"] = ("rocker", (90.0, 0.0, 0.0))  # a point in the coupler's own frame, mm
        (_, _, anchor), = loops.closures(four_bar)
        assert np.linalg.norm(anchor) * 1000 == pytest.approx(90.0, abs=1e-6)
    finally:
        n.meta["close"] = saved


def test_swing_is_the_law_of_cosines():
    m = _module()
    assert m.swing(100, 30, 90, 70) == pytest.approx(51.77, abs=0.01)
    assert m.swing(100, 40, 30, 70) is None  # the crank is not the shortest link: it cannot turn round
    assert m.swing(100, 30, 40, 50) is None  # not Grashof: no link turns fully


def test_four_bar_requirements_hold_and_fail_when_broken(run, tmp_path):
    d = tmp_path / "four_bar"
    shutil.copytree(EX, d, ignore=shutil.ignore_patterns("out", ".anyshape", "__pycache__"))

    def verdicts():
        code, out, _ = run(d, "check", "--only", "requirements", json_mode=True)
        rows = [json.loads(x) for x in out if x.startswith("{")]
        return code, {r["msg"].split(":", 1)[0]: r["code"] for r in rows if str(r.get("code", "")).startswith("requirement.")}

    code, v = verdicts()
    assert code == 0 and v == {"rocker_swings_50_deg": "requirement.ok", "loop_closes_as_built": "requirement.ok"}, v
    code, out, err = run(d, "set", "crank=20", json_mode=True)  # a shorter crank: the rocker swings 34 deg
    assert code == 0, (out, err)
    code, v = verdicts()
    assert code == 1 and v["rocker_swings_50_deg"] == "requirement.fail" and v["loop_closes_as_built"] == "requirement.ok"
