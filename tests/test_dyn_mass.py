"""Link mass without a measured mass: the stated mass, else the material's library density."""
from test_dyn_designs import build


def test_a_steel_block_weighs_steel_and_a_stated_mass_wins():
    from build123d import Box
    from anyshape.sim import kinematics as k
    d = build({"b": {"shape": "s"}}, {"s": Box(100, 60, 200)})
    n = d.node("b")
    n.props, n.material = {}, "mild_steel"
    m, _, _, kind = k.leaf_mass(d, n)
    assert abs(m - 1.2e6 * 0.00785) < 1.0 and kind == "estimate"  # 9420 g, not 1200 g at 1 g/cm3
    n.meta["mass_g"] = 9000.0
    assert k.leaf_mass(d, n)[0] == 9000.0 and k.leaf_mass(d, n)[3] == "datasheet"
    n.props = {"mass_g": 9100.0}  # measured by the evaluator, without a kind: an estimate
    assert k.leaf_mass(d, n)[0] == 9100.0 and k.leaf_mass(d, n)[3] == "estimate"
