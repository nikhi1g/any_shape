import json

import pytest

from anyshape.context import Ctx
from anyshape.model import Design


class _Ctx(Ctx):
    def __init__(self, design):
        self.out, self.err = [], []
        super().__init__(out=self.out.append, err=self.err.append)
        self._d = design

    def design(self):
        return self._d


@pytest.fixture(scope="module")
def tower():
    from build123d import Box, Pos
    return Design.of({"tower": (Pos(0, 0, 150) * Box(100, 60, 300), {"material": "PETG"})})


def test_parsers():
    from anyshape.sim.struct_cli import parse_load, parse_sel
    assert parse_sel("near:1,2,3") == {"near": [1.0, 2.0, 3.0]}
    assert parse_sel("plane:z=0") == {"plane": "z=0"}
    assert parse_sel('{"box": [0,0,0,1,1,1]}') == {"box": [0, 0, 0, 1, 1, 1]}
    assert parse_load("force:0,0,-10@top") == {"force": [0.0, 0.0, -10.0], "on": "top"}
    assert parse_load("pressure:0.2@near:0,0,5") == {"pressure": 0.2, "on": {"near": [0.0, 0.0, 5.0]}}
    assert parse_load("gravity") == {"gravity": 1.0}


def test_sim_tipping_rows(tower):
    from anyshape.sim.struct_cli import run_tipping
    c = _Ctx(tower)
    assert run_tipping([], c) == 0
    assert c.out[0].startswith("tipping stable=true margin_mm=30")
    c = _Ctx(tower)
    assert run_tipping(["--slope", "20"], c) == 0 and "stable=false" in c.out[0]
    assert any(x.startswith("source kind=") and "valid=" in x for x in c.out)  # h_research
    c = _Ctx(tower)
    assert run_tipping(["--force"], c) == 2 and c.err


def test_sim_fea_rows_and_picture(tower, tmp_path):
    from anyshape.sim import fea
    from anyshape.sim.struct_cli import run_fea
    c = _Ctx(tower)
    assert run_fea(["tower", "--fixed", "bottom", "--load", "force:100,0,0@top", "--mesh", "15"], c) == 0, c.err
    row = c.out[0]
    assert row.startswith("fea path=tower stress_peak_mpa=") and "material=PETG" in row
    assert any(x.startswith("source kind=computed") for x in c.out)
    r = fea.solve(tower, "tower", "bottom", [{"force": [100, 0, 0], "on": "top"}], 15, fields=True)
    png = fea.stress_png(r, tmp_path / "s.png")
    assert png.stat().st_size > 10000
    c = _Ctx(tower)
    assert run_fea(["tower", "--fixed", "plane:z=77", "--load", "gravity"], c) == 1
    assert "names no face" in c.err[0]


def test_sim_fea_modes_and_converge_rows(tower):
    from anyshape.sim.struct_cli import run_fea
    c = _Ctx(tower)
    assert run_fea(["tower", "--modes", "2", "--fixed", "bottom", "--mesh", "20"], c) == 0, c.err
    assert c.out[0].startswith("modes path=tower freqs_hz=")
    c = _Ctx(tower)
    assert run_fea(["tower", "--fixed", "bottom", "--load", "force:100,0,0@top", "--converge"], c) == 0, c.err
    assert [x.split()[0] for x in c.out[:5]] == ["mesh", "mesh", "mesh", "converge", "fea"]


def test_malformed_vectors_are_usage_errors(tower):
    from anyshape.sim.struct_cli import parse_sel, run_tipping
    with pytest.raises(ValueError):
        parse_sel("near:1,2")
    c = _Ctx(tower)
    assert run_tipping(["--force", "1,2"], c) == 2 and run_tipping(["--at", "1"], c) == 2


def test_calc_json_has_no_nan_or_infinity():
    from anyshape.commands import calc as cmd
    out = []
    ctx = Ctx(json_mode=True, out=out.append)
    assert cmd.run(["pin_shear", "F=0.0001", "d=5"], ctx) == 0
    row = json.loads(out[0])
    assert "sf" not in row and row["shear"] > 0
    assert cmd.run(["euler_buckling", "I=491", "A=78.5", "L=1000"], ctx) == 0
    rows = [json.loads(x) for x in out]
    assert [r for r in rows if r["_"] == "calc"][-1]["sf"] == "inf"


def test_an_unknown_path_keeps_its_closing_quote(tower):
    from anyshape.sim.struct_cli import run_fea, run_tipping
    c = _Ctx(tower)
    assert run_tipping(["towr"], c) == 1 and "no node at 'towr'" in c.err[0]
    c = _Ctx(tower)
    assert run_fea(["towr", "--fixed", "bottom", "--load", "gravity"], c) == 1 and "no node at 'towr'" in c.err[0]


def test_sim_tipping_without_a_path_gives_one_row_per_machine():
    # scout: a drone hovering over its ground station is two machines, not one rigid body
    from build123d import Box, Pos
    from anyshape.sim.struct_cli import run_tipping
    d = Design.of({"station": Pos(0, 0, 50) * Box(200, 200, 100), "quad": Pos(400, 0, 1050) * Box(80, 80, 30)})
    c = _Ctx(d)
    assert run_tipping([], c) == 0
    assert sorted(x.split()[1] for x in c.out if x.startswith("tipping ")) == ["path=quad", "path=station"]


def test_sim_tipping_names_the_payload_and_can_leave_it_off():
    from build123d import Box, Pos
    from anyshape.sim.struct_cli import run_tipping
    d = Design.of({"deck": (Pos(0, 0, 50) * Box(200, 120, 100), {"meta": {"mass_g": 300}}),
                   "dish": (Pos(0, 0, 110) * Box(100, 100, 20), {"kind": "reference", "meta": {"mass_g": 450}})})
    c = _Ctx(d)
    assert run_tipping([], c) == 0 and "payload=dish" in c.out[0] and "mass_g=750" in c.out[0]
    c = _Ctx(d)
    assert run_tipping(["--empty"], c) == 0 and "payload" not in c.out[0] and "mass_g=300" in c.out[0]


def test_sim_tipping_takes_a_list_of_paths_and_a_support():
    from build123d import Box, Pos
    from anyshape.sim.struct_cli import run_tipping
    d = Design.of({"plate": (Pos(0, 0, 50) * Box(200, 200, 10), {"meta": {"mass_g": 2000}}),
                   "arm": (Pos(150, 0, 25) * Box(100, 20, 50), {"meta": {"mass_g": 300}}),
                   "far": Pos(900, 0, 50) * Box(50, 50, 100)})
    c = _Ctx(d)
    assert run_tipping(["plate,arm", "--support", "plate"], c) == 0 and "mass_g=2300" in c.out[0]


@pytest.mark.parametrize("argv", [["tower", "--fixed", "bottom", "--load", "force:1,2@top"],
                                  ["tower", "--fixed", "near:1,2", "--load", "gravity"],
                                  ["tower", "--fixed", "bottom", "--load", "force:0,0,-1"],
                                  ["tower", "--fixed", "bottom", "--load", "spin:3@top"],
                                  ["tower", "--load", "gravity"]])
def test_malformed_fea_arguments_are_usage_errors(tower, argv):
    from anyshape.sim.struct_cli import run_fea
    c = _Ctx(tower)
    assert run_fea(argv, c) == 2 and c.err
