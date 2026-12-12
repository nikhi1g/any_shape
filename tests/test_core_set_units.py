import pytest

from anyshape.units import UnitError, quantity


@pytest.mark.parametrize("text,unit,want", [
    ("25.4mm", "mm", 25.4), ("1in", "mm", 25.4), ("2.5cm", "mm", 25.0), ("0.3m", "mm", 300.0),
    ("90deg", "deg", 90.0), ("1.57rad", "deg", 89.954), ("2kg", "g", 2000.0), ("500g", "g", 500.0),
    ("3lb", "g", 1360.77711), ("5N", "N", 5.0), ("1.2Nm", "Nm", 1.2), ("1in", "millimeter", 25.4),
])
def test_converts_to_the_parameters_unit(text, unit, want):
    assert quantity(text, unit) == pytest.approx(want, rel=1e-5)


@pytest.mark.parametrize("text", ["320", "red", "true", "3x", ""])
def test_bare_numbers_and_text_pass_through(text):
    assert quantity(text, "mm") is None


def test_wrong_dimension_is_refused_by_name():
    with pytest.raises(UnitError, match="3kg is a mass; this parameter is a length in mm"):
        quantity("3kg", "mm")


def test_unit_on_a_unitless_parameter_is_refused():
    with pytest.raises(UnitError, match="takes a bare number"):
        quantity("3mm", None)


def test_set_converts_units_end_to_end_and_refuses_the_wrong_dimension(tmp_path):
    import json
    import shutil
    from pathlib import Path

    from anyshape import cli
    from anyshape.context import Ctx

    proj = tmp_path / "doorstop"
    shutil.copytree(Path(__file__).parent.parent / "examples" / "doorstop", proj)

    def run(*argv):
        out, err = [], []
        return cli.dispatch(list(argv), Ctx(project_dir=str(proj), out=out.append, err=err.append)), out, err

    def saved():
        return json.loads((proj / "anyshape.json").read_text())["set"]

    for text, want in (("1in", 25.4), ("2.5cm", 25.0)):
        code, out, err = run("set", f".heel={text}")
        assert code in (0, 1), (out, err)
        assert saved()[".heel"] == pytest.approx(want)
    before = saved()
    code, out, err = run("set", ".heel=3kg")
    assert code in (1, 2)
    assert "3kg is a mass" in "".join(map(str, out + err))
    assert saved() == before


@pytest.mark.parametrize("text,want", [("$1,200", 1200.0), ("1,200.50", 1200.5), ("$ 20", 20.0), ("7", 7.0)])
def test_dollars_accepts_a_sign_and_thousands_separators(text, want):
    from anyshape.units import dollars
    assert dollars(text) == want


@pytest.mark.parametrize("text", ["12,00", "$", "ten", "1,2345"])
def test_dollars_refuses_what_is_not_an_amount(text):
    from anyshape.units import dollars
    with pytest.raises(ValueError):
        dollars(text)


def test_project_budget_and_new_budget_take_dollar_signs_and_commas(tmp_path):
    import json

    from anyshape import cli
    from anyshape.context import Ctx

    def run(where, *argv):
        out, err = [], []
        return cli.dispatch(list(argv), Ctx(project_dir=str(where), out=out.append, err=err.append)), out, err

    code, out, err = run(tmp_path, "new", str(tmp_path / "p"), "--budget", "$1,200")
    assert code == 0, (out, err)
    assert json.loads((tmp_path / "p" / "anyshape.json").read_text())["budget_usd"] == 1200.0
    code, out, err = run(tmp_path / "p", "project", "budget=$2,500.50")
    assert code == 0, (out, err)
    assert json.loads((tmp_path / "p" / "anyshape.json").read_text())["budget_usd"] == 2500.5
    assert run(tmp_path / "p", "project", "budget=$12,00")[0] == 2


def test_p_rev3_past_float_range_is_refused_not_inf():
    from anyshape.units import dollars
    with pytest.raises(UnitError, match="largest number"):
        quantity("1e400mm", "mm")  # int(inf) on an int parameter raised OverflowError in set
    with pytest.raises(ValueError):
        dollars("1e400")  # was inf: a budget no project file holds as JSON
    assert dollars("$1,200") == 1200.0
