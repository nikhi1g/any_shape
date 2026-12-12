import pytest

from anyshape.commands import calc as cmd
from anyshape.context import Ctx
from anyshape.sim import calc


def _call(argv):
    out, err = [], []
    status = cmd.run(argv, Ctx(out=out.append, err=err.append))
    return status, out, err


def test_list_names_every_formula():
    status, out, _ = _call(["--list"])
    assert status == 0 and len(out) == len(calc.FORMULAS)


@pytest.mark.parametrize("v", ["1e308", "0", "-1"])
@pytest.mark.parametrize("name", sorted(calc.FORMULAS))
def test_every_formula_answers_finite_or_refuses_cleanly(name, v):
    # review_robust R30: huge, zero and negative inputs answer or refuse in one line, never a traceback
    status, out, err = _call([name] + [f"{k}={v}" for k in calc.FORMULAS[name].inputs])
    if status == 0:
        row = out[0]
        assert row.startswith(f"calc name={name}")
        if v != "0":  # at zero a deliberate inf stays: no load gives sf=inf
            assert "inf" not in row and "nan" not in row, row
    else:
        assert status in (1, 2) and len(err) == 1 and "code=crash" not in err[0], err


@pytest.mark.parametrize("name", ["thread_stripping", "belt_drive", "gear_lewis", "key_shear", "wing_loading"])
def test_the_five_that_answered_inf_now_exit_1_naming_the_input(name):
    status, _, err = _call([name] + [f"{k}=1e308" for k in calc.FORMULAS[name].inputs])
    assert status == 1 and "code=calc.range" in err[0] and "=1e+308 is out of range" in err[0], err
    with pytest.raises(calc.OutOfRange):
        calc.run(name, **{k: 1e308 for k in calc.FORMULAS[name].inputs})


def test_a_deliberate_inf_at_zero_load_still_answers():
    assert calc.run("bearing_l10", C=5000, P=500, n=0)["out"]["L10_h"] == float("inf")


def test_a_zero_input_does_not_excuse_an_overflow_it_has_no_part_in():
    # every required input at 1e80, the optional CL_max left at 0: the power overflowed, it was not "no load"
    f = calc.FORMULAS["level_flight_power"]
    kv = {k: 1e80 for k, spec in f.inputs.items() if spec.default is None}
    assert any(spec.default == 0 for spec in f.inputs.values())
    with pytest.raises(calc.OutOfRange, match="is out of range"):
        calc.run("level_flight_power", **kv)
    # where the zero is the reason, the answer stands at any size of the other inputs
    f = calc.FORMULAS["euler_buckling"]
    kv = {k: 1e60 for k, spec in f.inputs.items() if spec.default is None and k != "P"}
    assert calc.run("euler_buckling", P=0, **kv)["out"]["sf"] == float("inf")
