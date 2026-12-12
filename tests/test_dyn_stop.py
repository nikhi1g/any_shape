"""Stopping distance: once told to stop, a wheel held at a speed brakes with its effort."""
from test_dyn_sim import cart


def test_a_weak_cart_stops_in_the_distance_its_effort_allows():
    import math
    from anyshape.sim.dynamics import drive
    r = drive(cart(effort=0.05), seconds=1.0)
    v = math.radians(180) * 0.050  # m/s at the rated 180 deg/s on a 50 mm wheel
    mass = (300 * 200 * 40 + 4 * math.pi * 50 ** 2 * 20) * 1e-6  # kg at 1 g/cm^3
    a = 4 * 0.05 / 0.050 / mass  # m/s^2: four wheels at full effort, below the grip (0.9 g)
    ideal = v * v / (2 * a) * 1000
    # the speed loop gives full effort down to a tenth of the rated speed, then less: a little longer
    assert ideal < r["stop_mm"] < 1.3 * ideal and r["stop_s"] < 1.0, (r["stop_mm"], ideal)


def test_an_edge_sensor_too_close_to_the_wheels_is_flagged():
    import numpy as np
    from build123d import Box
    from anyshape.model import Design, Node
    from anyshape.sim.dynamics import edge
    from test_dyn_designs import flat, pos, rot

    def with_sensor(x):
        d = cart()
        at = pos(x, 0, 60)
        d.root.children.append(Node("eye", "eye", "bought", shape_key="eye", world=flat(at), local=flat(at),
                                    ports={"beam": flat(rot("x", 180))}))  # looks straight down
        d.provider.shapes["eye"] = Box(10, 10, 4)
        return Design(None, d.root, d.provider, rev=str(x))
    # the support's front is where the front wheels touch the floor: under the axle (x = 100), give
    # or take the 2 mm band read as touching (about 14 mm on a 50 mm wheel)
    near = edge(with_sensor(116.0))
    far = edge(with_sensor(260.0))
    assert near[0].severity == "warn" and near[0].code == "sim.edge" and near[0].value < near[0].limit, near
    assert far[0].severity == "info" and 140.0 < far[0].value < 162.0, far
    assert np.isfinite(far[0].limit)


def test_a_ramped_stop_takes_v2_over_2a():
    import math
    from anyshape.sim.dynamics import drive
    r = drive(cart(), seconds=1.0, decel=500.0)
    v = math.radians(180) * 50  # mm/s
    assert abs(r["stop_mm"] - v * v / 1000) / (v * v / 1000) < 0.15, r["stop_mm"]  # v^2 / (2 * 500)
