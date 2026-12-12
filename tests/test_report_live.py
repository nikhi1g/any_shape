"""The report through the real modules: a small project built by the kernel, then `report`."""
from __future__ import annotations

import json
import textwrap

DESIGN = textwrap.dedent('''
    from anyshape import Assembly, P, assembly, buy, part, requirement


    @part(material="PETG", process="fdm")
    def bracket(width=P(60.0, 30, 120, "mm"), thickness=6.0):
        "An L bracket with two holes."
        from build123d import Box, Cylinder, Pos
        b = Box(width, 30, thickness) + Pos(0, 12, 15) * Box(width, thickness, 30)
        for x in (-width / 4, width / 4):
            b -= Pos(x, -5, 0) * Cylinder(2.75, thickness * 2)
        return b


    @part(material="6061-T6", process="cnc_mill")
    def plate(length=120.0):
        "Base plate."
        from build123d import Box
        return Box(length, 80, 5)


    @assembly
    def stand(width=60.0):
        a = Assembly()
        a.add("plate", plate())
        a.add("bracket", bracket(width=width), at=(0, 0, 10))
        a.add("screws", buy("M5x12", size=(5, 5, 12), mass_g=3.0, price=0.15, supplier="demo", pn="X1",
                            url="https://example.com/x1", date="2026-12-12"), qty=4)
        return a


    @requirement
    def narrow(design):
        "Fits a 200 mm shelf."
        return True
''')


def test_report_on_a_built_project(tmp_path):
    from anyshape.commands import report as cmd
    from anyshape.context import Ctx

    (tmp_path / "design.py").write_text(DESIGN)
    (tmp_path / "anyshape.json").write_text(json.dumps({"name": "stand", "root": "design:stand",
                                                        "gap": "Hold a phone on a desk.", "budget_usd": 40}))
    out = []
    code = cmd.run(["--no-pdf"], Ctx(project_dir=str(tmp_path), json_mode=True, out=out.append,
                                       err=out.append))
    rows = [json.loads(s) for s in out if s.startswith("{")]
    assert code in (0, 1), out
    assert rows[-1]["_"] == "report"
    html = (tmp_path / "out" / "report.html").read_text()
    md = (tmp_path / "out" / "report.md").read_text()
    for h in ("1. Gap", "2. Design", "3. Bill of materials", "4. Materials and methods", "5. Results", "6. Files"):
        assert h in html and h in md
    assert "Hold a phone on a desk." in html and "narrow" in html
    gaps = {r["what"]: r["why"] for r in rows if r["_"] == "gap"}
    # whatever has landed is used; whatever has not is named, never a crash
    if "Pictures" not in gaps:
        assert "data:image/png;base64," in html
    if "Bill of materials" not in gaps:
        assert "X1" in html and "$0.15" in html
    if "Material PETG" not in gaps:
        assert "g/cm3" in html
