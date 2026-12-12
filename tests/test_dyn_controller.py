import math

import pytest

mujoco = pytest.importorskip("mujoco")

from anyshape.sim.controller import controller, run

XML = """<mujoco><option timestep="0.002" gravity="0 0 0"/><worldbody>
<body><joint name="j" type="hinge" axis="0 0 1" damping="0.05"/>
<geom type="capsule" fromto="0 0 0 0.1 0 0" size="0.01" mass="0.1"/></body>
</worldbody><actuator><motor name="m" joint="j" ctrlrange="-0.05 0.05"/></actuator></mujoco>"""


class Asm:
    pass


def test_bang_bang_holds_revolute_near_target():
    asm = Asm()
    target = math.radians(30)

    @controller(asm)
    def step(t, sense):
        e = target - sense["j"]["q"]
        return {"m": 0.0 if abs(e) < 0.01 else math.copysign(0.05, e - 0.2 * sense["j"]["qd"])}

    model = mujoco.MjModel.from_xml_string(XML)
    data = mujoco.MjData(model)
    trace = run(model, data, asm.controller, seconds=3.0)
    late = [s["j"]["q"] for t, s in trace if t > 2.0]
    assert asm.controller is step
    assert max(abs(q - target) for q in late) < math.radians(3)


FREE = """<mujoco><option timestep="0.002" gravity="0 0 0"/><worldbody>
<body><freejoint name="base"/><geom type="sphere" size="0.02" mass="0.1"/>
<body pos="0.1 0 0"><joint type="hinge" axis="0 0 1"/><geom type="sphere" size="0.01" mass="0.01"/>
<body pos="0.1 0 0"><joint name="j" type="hinge" axis="0 0 1"/><geom type="capsule" fromto="0 0 0 0.1 0 0" size="0.01" mass="0.1"/>
</body></body></body></worldbody><actuator><motor name="m" joint="j"/></actuator></mujoco>"""


def test_trace_pairs_each_time_with_the_state_seen_then_and_reads_the_right_joint():
    model = mujoco.MjModel.from_xml_string(FREE)
    data = mujoco.MjData(model)
    data.qpos[8] = 0.25  # joint j: behind the free joint's 7 numbers and the unnamed hinge's 1
    data.qvel[7] = 1.5
    seen = []
    trace = run(model, data, lambda t, s: seen.append((t, s["j"]["q"])) or {"m": 0.0}, seconds=0.009)
    assert trace[0][0] == 0.0 and trace[0][1]["j"] == {"q": 0.25, "qd": 1.5}  # the start, not one step on
    assert [(t, s["j"]["q"]) for t, s in trace] == seen and len(trace) == 5
    assert set(trace[0][1]) == {"base", "j"}  # the hinge with no name is left out, not keyed None
    assert len(trace[0][1]["base"]["q"]) == 7 and len(trace[0][1]["base"]["qd"]) == 6


def test_a_control_for_no_actuator_or_not_a_number_is_refused():
    import pytest as pt
    model = mujoco.MjModel.from_xml_string(XML)
    with pt.raises(ValueError, match="no actuator named 'motor'; actuators: m"):
        run(model, mujoco.MjData(model), lambda t, s: {"motor": 0.01}, seconds=0.01)
    with pt.raises(ValueError, match="not a finite number"):
        run(model, mujoco.MjData(model), lambda t, s: {"m": float("nan")}, seconds=0.01)


# -- a design's controllers: found, run by rollout, shown by `sim run`, named in the firmware ------

import shutil
from pathlib import Path

from anyshape.sim import controller as ctl

EX = Path(__file__).resolve().parents[1] / "examples" / "butter_robot"
CRUISE = 250.0  # mm/s, the butter robot's cruise (its design.py)
RATED = CRUISE / 32.5 * 57.2958  # deg/s at its 65 mm wheels


@pytest.fixture(scope="module")
def butter(tmp_path_factory):
    """The butter robot, built once from a copy (nothing in `examples/` changes)."""
    from anyshape.context import HeadlessHost
    from anyshape.project import Project
    d = tmp_path_factory.mktemp("ctl") / "butter_robot"
    shutil.copytree(EX, d, ignore=shutil.ignore_patterns("out", ".anyshape", "__pycache__"))
    return HeadlessHost().design(Project.load(d))


def with_controller(design, fn, **kw):
    """A rollout of `design` under `fn` instead of its own controller."""
    from anyshape.sim import dynamics
    design.controller = fn
    try:
        return dynamics.rollout(design, **kw)
    finally:
        del design.controller


def test_decorator_wants_an_assembly_and_reads_the_signature():
    with pytest.raises(TypeError, match="needs the assembly"):
        @ctl.controller
        def step(t, sense):
            return {}
    assert not ctl.takes_memory(lambda t, sense: {}) and ctl.takes_memory(lambda t, sense, memory: {})
    assert ctl.local("arm", {"arm/elbow": 1, "arm/wrist/grip": 2, "wheel": 3}) == {"elbow": 1, "wrist/grip": 2}
    assert ctl.local("", {"wheel": 3}) == {"wheel": 3}
    assert ctl.of(Asm()) == [] and ctl.note(Asm()) == []


def test_the_design_names_its_controller(butter):
    (row,) = ctl.describe(butter)
    assert row["path"] == "" and row["name"] == "drive_to_the_edge" and row["memory"] and row["doc"].startswith("Cruise")


def test_butter_robot_stops_at_the_table_edge(butter):
    """300 mm of table ahead: it cruises, the sensor reads the drop, it brakes and stands with table
    left under the caster. The sensor leads the caster by 50 mm, so less than that is left."""
    from anyshape.sim import dynamics
    r = dynamics.rollout(butter, seconds=3.0, edge_mm=300.0)
    assert r["controllers"] == [{"path": "", "name": "drive_to_the_edge", "calls": 300}] and r["control_s"] == 0.01
    assert not r["fell"] and not r["tipped"] and not r["unstable"] and r["settled"]
    assert 0.9 * CRUISE < r["top_speed_mm_s"] < 1.1 * CRUISE
    assert 5 < r["edge_left_mm"] < 50 and abs(r["travel_mm"] + r["edge_left_mm"] - 300) < 0.2
    assert r["stopped_s"] is not None and 1.0 < r["stopped_s"] < 2.0
    edge = r["sensors"]["edge"]
    assert edge["kind"] == "range" and 58 < edge["min"] < 64 and edge["last"] > 700  # the table, then the drop
    assert all(row["clamped"] == 0 for row in r["joints"].values())
    # the same run is the design's own requirement, and it passes
    req = [q for q in butter.requirements if q.name == "its_controller_stops_at_the_edge"][0]
    ok, said = req.fn(butter)
    assert ok and "of table ahead" in said


def test_the_edge_lies_ahead_whichever_way_the_slope_runs(butter):
    """Uphill, downhill and across a 5 degree slope the table still ends 300 mm ahead of the caster,
    and the robot still stops on it; it stops later going down than going up."""
    from anyshape.sim import dynamics
    left = {}
    for heading in (0.0, 90.0, 180.0):
        r = dynamics.rollout(butter, seconds=3.0, edge_mm=300.0, slope_deg=5.0, heading_deg=heading)
        assert not r["fell"] and r["stopped_s"] is not None and 0 < r["edge_left_mm"] < 50, (heading, r)
        left[heading] = r["edge_left_mm"]
    assert left[180.0] < left[0.0]


def test_a_blind_controller_drives_off_the_edge(butter):
    r = with_controller(butter, lambda t, sense: {"wheel_l": RATED, "wheel_r": -RATED}, seconds=2.5, edge_mm=150.0)
    assert r["fell"] and r["edge_left_mm"] < 0 and r["sank_mm"] > 100
    assert r["sensors"]["edge"]["max"] > 700  # it read the drop and drove on


def test_commands_are_held_to_the_joint(butter):
    # ten times the rated speed is cut to the rated speed
    r = with_controller(butter, lambda t, sense: {"wheel_l": 10 * RATED, "wheel_r": -10 * RATED}, seconds=1.5)
    assert r["top_speed_mm_s"] < 1.1 * CRUISE and all(row["clamped"] == 150 for row in r["joints"].values())
    # an effort far above the motor's is cut to the motor's; it still drives forward
    r = with_controller(butter, lambda t, sense: {"wheel_l": {"effort": 5.0}, "wheel_r": {"effort": -5.0}}, seconds=0.5)
    for row in r["joints"].values():
        assert row["clamped"] == 50 and row["peak"] <= row["effort"] * 1.001
    assert r["travel_mm"] > 20
    # what it senses: both wheels in degrees, the range in millimetres
    seen = {}
    with_controller(butter, lambda t, sense: seen.update(sense), seconds=0.05)
    assert set(seen) == {"wheel_l", "wheel_r", "edge"} and set(seen["wheel_l"]) == {"q", "qd"}
    assert 58 < seen["edge"]["range"] < 64


def test_a_wrong_controller_is_told_what_exists(butter):
    with pytest.raises(ValueError, match="'nose'.*driven: wheel_l, wheel_r"):
        with_controller(butter, lambda t, sense: {"nose": 1.0}, seconds=0.05)
    with pytest.raises(ValueError, match="KeyError.*it senses edge, wheel_l, wheel_r"):
        with_controller(butter, lambda t, sense: {"wheel_l": sense["lidar"]["range"]}, seconds=0.05)
    with pytest.raises(ValueError, match="returns a dict"):
        with_controller(butter, lambda t, sense: 3.0, seconds=0.05)
    with pytest.raises(ValueError, match="not a number"):
        with_controller(butter, lambda t, sense: {"wheel_l": float("nan")}, seconds=0.05)


def test_settle_holds_still_whatever_the_controller(butter):
    from anyshape.sim import dynamics
    r = dynamics.rollout(butter, seconds=1.0, controllers=False)
    assert r["moved_mm"] < 5 and "controllers" not in r and "edge_mm" not in r


def test_sim_run_reports_and_fails_on_a_fall(butter, run):
    import json
    d = butter.project.dir
    code, out, err = run(d, "sim", "run", "--edge", "300", json_mode=True)
    rows = [json.loads(x) for x in out if x.startswith("{")]
    assert code == 0, (err, out)
    top = [r for r in rows if r["_"] == "run"][0]
    assert top["edge_left_mm"] > 0 and top["fell"] is False and top["kind"] == "computed"
    assert [r["name"] for r in rows if r["_"] == "controller"] == ["drive_to_the_edge"]
    assert [r["path"] for r in rows if r["_"] == "sensor"] == ["edge"]
    assert {r["path"] for r in rows if r["_"] == "joint"} == {"wheel_l", "wheel_r"}
    # an edge under its sensor at the start: it never moves
    code, out, err = run(d, "sim", "run", "--edge", "10", "--seconds", "1", json_mode=True)
    top = [json.loads(x) for x in out if x.startswith("{") and '"run"' in x][0]
    assert code == 0 and abs(top["travel_mm"]) < 2 and top["edge_left_mm"] > 8, top
    # a 20 mm step down reads under its 30 mm threshold: it does not see it, drives off, and the verb says so
    code, out, err = run(d, "sim", "run", "--edge", "300", "--drop", "20", json_mode=True)
    top = [json.loads(x) for x in out if x.startswith("{") and '"run"' in x][0]
    assert code == 1 and top["fell"] and top["edge_left_mm"] < 0, top
    code, out, err = run(d, "sim", "run", "--seconds", "0")
    assert code == 2


def test_sim_run_without_a_controller_says_how(tmp_path):
    from test_dyn_cli import call
    code, text = call(tmp_path, "run")
    assert code == 1 and "no controller" in text and "@controller(my_assembly)" in text
    code, text = call(tmp_path, "run", "--help")
    assert code == 0 and "step(t, sense" in text and "--edge" in text


def test_firmware_names_the_controller_its_loop_stands_for(butter):
    from anyshape.elec import firmware
    t = firmware.main_py(butter)
    compile(t, "main.py", "exec")
    assert "# loop() stands for drive_to_the_edge(t, sense, memory), the design's @controller in design.py" in t
    assert t.index("# loop() stands for") < t.index("def loop():")


# -- hand-built machines: an arm's joint targets, a cart that senses a wall, a controller on a part of the machine

def wall_cart(span=None, nested=False):
    """The four-wheeled cart of test_dyn_sim (rated 157 mm/s) with an eye that looks forward (a `beam`
    port), a bumper (a `bump` port) 10 mm ahead of it, and a wall 240 mm ahead of the eye."""
    from build123d import Box, Cylinder
    from test_dyn_designs import build, pos, rot
    shapes = {"chassis": Box(300, 200, 40), "wheel": Cylinder(50, 20), "eye": Box(10, 10, 10),
              "bumper": Box(10, 180, 20), "wall": Box(20, 400, 200)}
    cart = {"chassis": {"shape": "chassis", "frame": pos(0, 0, 80)},
            "eye": {"shape": "eye", "frame": pos(145, 0, 105), "ports": {"beam": pos(5, 0, 0) @ rot("y", 90)},
                    "meta": {"range_mm": span} if span else {}},
            "bumper": {"shape": "bumper", "frame": pos(155, 0, 80), "ports": {"bump": pos(5, 0, 0)}}}
    for name, x, y, side in (("fl", 100, 125, -90), ("fr", 100, -125, 90), ("rl", -100, 125, -90), ("rr", -100, -125, 90)):
        cart[name] = {"shape": "wheel", "frame": pos(x, y, 50) @ rot("x", side), "meta": {"friction": 0.9},
                      "joint": {"kind": "continuous", "value": 0.0, "effort": 2.0, "velocity": 180.0}}
    tree = {"cart": {"children": cart}} if nested else dict(cart)
    tree["wall"] = {"shape": "wall", "kind": "reference", "frame": pos(400, 0, 100)}
    return build(tree, shapes, "wall_cart")


def forward(speed=180.0):
    return {"fl": speed, "rl": speed, "fr": -speed, "rr": -speed}


def test_a_range_sensor_stops_the_cart_short_of_a_wall():
    def step(t, sense):
        r = sense["eye"]["range"]
        return forward(0.0 if r is not None and r < 80 else 180.0)

    r = with_controller(wall_cart(), step, seconds=3.0)
    eye, bump = r["sensors"]["eye"], r["sensors"]["bumper"]
    assert eye["kind"] == "range" and 235 < eye["max"] < 245 and eye["none"] == 0  # the wall, 240 mm ahead at the start
    assert 20 < eye["last"] < 80 and abs(r["travel_mm"] - (240 - eye["last"])) < 3  # what it reads is how far it came
    assert bump["kind"] == "contact" and bump["max"] == 0 and r["stopped_s"] is not None  # it never touched
    # a sensor that reads 30 to 200 mm sees nothing at 240 mm, and still stops in time
    r = with_controller(wall_cart(span=[30.0, 200.0]), step, seconds=3.0)
    assert r["sensors"]["eye"]["none"] > 10 and r["sensors"]["eye"]["max"] <= 200 and r["sensors"]["bumper"]["max"] == 0


def test_a_bumper_feels_the_wall():
    def step(t, sense, memory):
        memory["hit"] = memory.get("hit") or sense["bumper"]["contact"]
        return forward(0.0 if memory["hit"] else 180.0)

    r = with_controller(wall_cart(), step, seconds=3.0)
    assert r["sensors"]["bumper"]["max"] > 1.0  # N: it pressed on the wall
    assert 225 < r["travel_mm"] < 240 and r["stopped_s"] is not None  # the bumper stood 230 mm from it


def test_a_controller_on_an_assembly_names_its_own_joints():
    from types import SimpleNamespace
    from anyshape.sim import dynamics
    seen = {}

    def step(t, sense):
        seen.update(sense)
        return forward()

    d = wall_cart(nested=True)
    d.definitions = {"cart": SimpleNamespace(controller=step)}
    assert [(p, f.__name__) for p, f in ctl.of(d)] == [("cart", "step")]
    r = dynamics.rollout(d, seconds=1.0)
    assert set(seen) == {"fl", "fr", "rl", "rr", "eye", "bumper"}  # paths below the cart, not cart/fl
    assert r["controllers"] == [{"path": "cart", "name": "step", "calls": 100}] and 120 < r["travel_mm"] < 160
    assert set(r["joints"]) == {"cart/fl", "cart/fr", "cart/rl", "cart/rr"}
    assert "loop() stands for step(t, sense)" in ctl.note(d)[0] and "assembly cart" in ctl.note(d)[0]


def test_an_arm_joint_takes_targets_within_its_limits_and_goes_limp_on_zero_effort():
    from test_dyn_reach import two_link
    r = with_controller(two_link(), lambda t, sense: {"a1/a2": 60.0}, seconds=1.5)
    assert abs(r["joints"]["a1/a2"]["end"] - 60) < 3 and r["joints"]["a1/a2"]["clamped"] == 0
    assert abs(r["joints"]["a1"]["end"]) < 3  # not named: it holds its pose
    r = with_controller(two_link(), lambda t, sense: {"a1/a2": 400.0}, seconds=1.5)
    assert abs(r["joints"]["a1/a2"]["end"] - 180) < 3 and r["joints"]["a1/a2"]["clamped"] == 150  # held to its limit
    held = with_controller(two_link(), lambda t, sense: {}, seconds=1.0)
    limp = with_controller(two_link(), lambda t, sense: {"a1/a2": {"effort": 0.0}}, seconds=1.0)
    assert abs(held["joints"]["a1/a2"]["end"]) < 3 < abs(limp["joints"]["a1/a2"]["end"])  # its own weight swings it
