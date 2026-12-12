"""core: tree shows cost from the bill of materials, and assemblies sum their parts."""
from __future__ import annotations

import pytest

SRC = '''
from anyshape import Assembly, assembly, buy, part


@part(material="PETG", process="fdm")
def plate(t=4.0):
    from build123d import Box
    return Box(60, 40, t)


@assembly
def main():
    a = Assembly()
    a.add("plate", plate())
    a.add("screw", buy("m3x10", size=(3, 3, 10), price=0.5, supplier="Shop", pn="X1",
                       url="https://example.com/x1", date="2026-12-12"), qty=4)
    return a
'''


def test_tree_costs_roll_up(make_project, run, parse):
    proj = make_project({"design.py": SRC}, root="design:main")
    code, out, err = run(proj, "tree")
    assert code == 0, err
    rows = {r["path"]: r for r in parse(out)}
    assert float(rows["screw"]["cost_usd"]) == pytest.approx(2.0) and rows["screw"]["qty"] == "4"
    parts = sum(float(r["cost_usd"]) for p, r in rows.items() if p != "/" and "cost_usd" in r)
    assert float(rows["/"]["cost_usd"]) == pytest.approx(parts, abs=0.02)
