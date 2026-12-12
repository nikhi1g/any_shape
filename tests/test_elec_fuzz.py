"""Electronics under random and malformed designs: every reader finishes, nothing raises. Pure data."""
from __future__ import annotations

import random
import time

from anyshape import elec
from anyshape.elec import outputs, wires
from anyshape.elec.checks import electrical
from anyshape.elec.svg import svg
from test_elec import make

TYPES = ("power_in", "power_out", "gnd", "signal", "bogus")
VALUES = (None, 0, 3.3, -5, 1e9, "12V", [0, 5], [5, 0], [1, 2, 3], True, {"x": 1})


def _pin(rng: random.Random) -> dict:
    p = {"type": rng.choice(TYPES)}
    for k in ("v", "i_typ", "i_max", "r_ohm", "v_nom", "drop_v", "conductors", "dir", "pos"):
        if rng.random() < 0.4:
            p[k] = rng.choice(VALUES + (("in", "out", "io", "passive") if k == "dir" else ()))
    return p


def _design(rng: random.Random, n: int = 12):
    nodes = {}
    for i in range(n):
        m = {"pins": {f"p{j}": _pin(rng) for j in range(rng.randint(0, 5))}}
        for k in ("regulator", "capacity_mah", "v_nom", "efficiency", "category", "lead", "role"):
            if rng.random() < 0.2:
                m[k] = rng.choice(("pass", "linear", "servo", "estop", 1000, 0, -1, "x", None))
        nodes[f"n{i}"] = m
    ends = [f"n{i}.p{j}" for i in range(n) for j in range(5)] + ["n0", "ghost.p0", ".", "n1..p0", ""]
    ws = []
    for _ in range(rng.randint(0, 30)):
        w = {"a": rng.choice(ends), "b": rng.choice(ends)}
        for k in ("awg", "v_max", "length", "signal", "join"):
            if rng.random() < 0.15:
                w[k] = rng.choice((12, 30, 0.5, "solder", "S", None, -3, 'a "quoted" (net)'))
        ws.append(w)
    return make(ws, nodes)


def _balanced(text: str) -> bool:
    """An S-expression whose parentheses close, counting none inside quoted strings."""
    depth, quoted, esc = 0, False, False
    for ch in text:
        if quoted:
            esc, quoted = (False, quoted) if esc else (ch == "\\", ch != '"')
        elif ch == '"':
            quoted = True
        elif ch in "()":
            depth += 1 if ch == "(" else -1
            if depth < 0:
                return False
    return depth == 0 and not quoted


def test_random_designs_never_raise():
    rng = random.Random(20261212)
    for _ in range(300):
        d = _design(rng)
        a = elec.analyse(d)
        electrical(d)
        wires.harness(d, a)
        svg(d, a)
        outputs.pins_map(d) if hasattr(outputs, "pins_map") else None
        assert _balanced(outputs.kicad(d))


def test_a_long_chain_of_switches_is_fast():
    """A pass part feeding the next, 300 deep: the range reaches the end without quadratic scans."""
    bat = {"capacity_mah": 1000, "v_nom": 12.0, "pins": {"out": {"type": "power_out", "v": [11, 13], "i_max": 50.0}}}
    sw = {"regulator": "pass", "pins": {"in": {"type": "power_in", "v": [0, 30]},
                                        "out": {"type": "power_out", "i_max": 20.0}}}
    load = {"pins": {"p": {"type": "power_in", "v": [10, 14], "i_typ": 1.0}}}
    k = 300
    nodes = {"bat": bat, **{f"s{i}": sw for i in range(k)}, "load": load}
    ws = [{"a": "bat.out", "b": "s0.in"}] + [{"a": f"s{i}.out", "b": f"s{i + 1}.in"} for i in range(k - 1)]
    ws.append({"a": f"s{k - 1}.out", "b": "load.p"})
    t = time.perf_counter()
    d = make(ws, nodes)
    ns = {n["name"]: n for n in elec.nets(d)}
    assert ns[f"s{k - 1}.out"]["v"] == [11.0, 13.0] and ns[f"s{k - 1}.out"]["v_nom"] == 12.0
    assert time.perf_counter() - t < 5.0


def test_a_400_joint_arm_wires_and_draws_in_seconds():
    """Every joint's servo on one supply and its own controller pin, each nested one link deeper."""
    from anyshape.model import Design, Node
    from test_elec import T
    k = 400
    servo = {"category": "servo", "pins": {"vplus": {"type": "power_in", "v": [4.8, 6.0], "i_typ": 0.15, "i_max": 2.5},
                                           "gnd": {"type": "gnd"}, "sig": {"type": "signal", "v": [3.3, 5.0], "dir": "in"}}}
    psu = {"pins": {"out": {"type": "power_out", "v": [5.0, 6.0], "i_max": 1200.0}, "gnd": {"type": "gnd"}}}
    mcu = {"pins": {**{f"d{i}": {"type": "signal", "v": [0, 3.3], "dir": "io"} for i in range(k)},
                    "gnd": {"type": "gnd"}}}
    link = None
    for i in reversed(range(k)):  # arm/l0/l1/.../l399, each link holding its servo and the next link
        path = "/".join(["arm"] + [f"l{j}" for j in range(i + 1)])
        kids = [Node(f"{path}/servo", "servo", "bought", meta=dict(servo), world=T(0, 0, 50.0 * i))]
        if link is not None:
            kids.append(link)
        link = Node(path, f"l{i}", "assembly", children=kids, joint={"kind": "revolute"}, world=T(0, 0, 50.0 * i))
    arm = Node("arm", "arm", "assembly", children=[link])
    ws = []
    for i in range(k):
        rel = "/".join(["arm"] + [f"l{j}" for j in range(i + 1)]) + "/servo"
        ws += [{"a": "psu.out", "b": f"{rel}.vplus"}, {"a": "psu.gnd", "b": f"{rel}.gnd"},
               {"a": f"mcu.d{i}", "b": f"{rel}.sig"}]
    root = Node("", "d", "assembly", meta={"wires": ws}, children=[
        Node("psu", "psu", "bought", meta=psu, world=T(-100, 0, 0)), Node("mcu", "mcu", "bought", meta=mcu, world=T(-200, 0, 0)), arm])
    d = Design(None, root)
    t = time.perf_counter()
    a = elec.analyse(d)
    fs = electrical(d)
    h = wires.harness(d, a)
    text = svg(d, a, h)
    dt = time.perf_counter() - t
    assert not [f for f in fs if f.severity == "error"], [f.msg for f in fs if f.severity == "error"][:3]
    far = [f for f in fs if f.code == "elec.gauge"]  # the far servos' supply runs pass 100 joint loops: a drop, not heat
    assert far and all(f.severity == "warn" and f.unit == "%" and "drops" in f.msg for f in far)
    assert len(h["wires"]) == 3 * k and max(len(r["joints"]) for r in h["wires"]) == k
    assert "(x400)" in text  # 400 identical servos on one supply draw as one block
    assert dt < 20.0, dt


def test_gauge_pick_carries_its_current_and_is_monotone():
    rng = random.Random(7)
    for _ in range(2000):
        i, L, v = rng.uniform(0.001, 150), rng.uniform(10, 5000), rng.choice((None, 3.3, 5, 12, 24, 48))
        g = wires.gauge(i, L, v)
        if g["over"]:
            continue
        assert wires.AMPACITY[g["awg"]] >= i
        assert v is None or g["drop_v"] <= wires.DROP * v + 1e-12
        less = wires.gauge(i * rng.uniform(0.1, 1.0), L * rng.uniform(0.1, 1.0), v)
        assert less["awg"] >= g["awg"]  # less current over a shorter run never needs a thicker wire


def test_harness_lengths_follow_pin_positions_slack_and_joints():
    """Each length is the axis-aligned run between the pins, a slack at each end, and a loop per moving
    joint crossed; a given length wins over all of them."""
    from anyshape.model import Design, Node
    from test_elec import T
    rng = random.Random(3)
    for _ in range(50):
        pa, pb = [rng.uniform(-200, 200) for _ in range(3)], [rng.uniform(-200, 200) for _ in range(3)]
        src = {"pins": {"o": {"type": "power_out", "v": [5, 5], "i_max": 2.0, "pos": [5, 5, 0]}}, "board": {"size": [10, 10]}}
        dst = {"pins": {"i": {"type": "power_in", "v": [4, 6], "i_typ": 0.1, "pos": [5, 5, 0]}}, "board": {"size": [10, 10]}}
        joint = rng.random() < 0.5
        b = Node("arm/b", "b", "bought", meta=dst, world=T(*pb))
        arm = Node("arm", "arm", "assembly", children=[b], joint={"kind": "revolute"} if joint else None)
        given = rng.choice((None, 123.0))
        w = {"a": "a.o", "b": "arm/b.i", **({"length": given} if given else {})}
        root = Node("", "d", "assembly", meta={"wires": [w]}, children=[Node("a", "a", "bought", meta=src, world=T(*pa)), arm])
        r = wires.harness(Design(None, root))["wires"][0]
        want = sum(abs(x - y) for x, y in zip(pa, pb)) + 2 * wires.SLACK_MM + (wires.JOINT_LOOP_MM if joint else 0)
        assert r["length_mm"] == (given if given else __import__("pytest").approx(want))
        assert r["length_kind"] == ("given" if given else "computed") and r["joints"] == (["arm"] if joint else [])
