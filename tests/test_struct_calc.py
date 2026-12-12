import math

import pytest

from anyshape.sim import calc


def test_every_formula_runs_on_plain_inputs_and_cites_a_source():
    for name, f in calc.FORMULAS.items():
        kv = {k: (s.default if s.default is not None else 10.0) for k, s in f.inputs.items()}
        kv.update({"section_round": {"di": 0.0}, "press_fit": {"do": 30.0, "delta": 0.01}}.get(name, {}))
        r = calc.run(name, **kv)
        assert f.source and f.valid, name
        assert set(r["out"]) <= set(f.outputs), name
        assert r["kind"] == "computed"


def test_cantilever_matches_hand_numbers():
    s = calc.run("section_rect", b=20, h=10)["out"]
    assert s["I"] == pytest.approx(20 * 1000 / 12)
    r = calc.run("beam_cantilever_point", F=100, L=200, E=200000, I=s["I"], c=s["c"])
    assert r["out"]["deflection"] == pytest.approx(100 * 200 ** 3 / (3 * 200000 * s["I"]), rel=1e-4)
    assert r["out"]["stress"] == pytest.approx(6 * 100 * 200 / (20 * 10 ** 2), rel=1e-4)


def test_euler_and_johnson_regimes():
    slender = calc.run("euler_buckling", I=491, A=78.5, L=1000, Sy=250)["out"]
    assert slender["regime"] == "euler"
    assert slender["Pcr"] == pytest.approx(math.pi ** 2 * 200000 * 491 / 1000 ** 2, rel=1e-4)
    stubby = calc.run("euler_buckling", I=491, A=78.5, L=50, Sy=250)["out"]
    assert stubby["regime"] == "johnson" and stubby["Pcr"] < 78.5 * 250


def test_hover_power_and_static_thrust_are_inverse():
    p = calc.run("hover_power", T=10, D=254, FM=0.6)["out"]["P_shaft"]
    t = calc.run("static_thrust", P=p, D=254, FM=0.6)["out"]["thrust"]
    assert t == pytest.approx(10, rel=1e-3)


def test_lead_screw_self_locking_and_validity_warnings():
    r = calc.run("lead_screw", F=1000, dm=10, lead=2, mu=0.15)
    assert r["out"]["self_locking"] is True and r["out"]["T_raise"] > r["out"]["T_lower"] > 0
    w = calc.run("beam_cantilever_point", F=1e6, L=100, I=100, c=40)["warn"]
    assert any("L/10" in x for x in w) and any("depth" in x for x in w)


def test_wheel_on_slope_and_bearing_life():
    r = calc.run("wheel_drive", m=60, slope=10, r=100, crr=0.02, mu=0.6, driven_load=0.5)["out"]
    assert r["F_total"] == pytest.approx(60 * 9.80665 * (math.sin(math.radians(10)) + 0.02 * math.cos(math.radians(10))), rel=1e-4)
    assert r["slips"] is False and r["max_slope"] > 10
    assert calc.run("bearing_l10", C=5000, P=500, n=1000)["out"]["L10_mrev"] == pytest.approx(1000)


def test_bad_inputs_are_explained():
    with pytest.raises(ValueError, match="did you mean"):
        calc.run("beam_cantilever")
    with pytest.raises(ValueError, match="required"):
        calc.run("beam_cantilever_point", F=1)
    with pytest.raises(ValueError, match="below"):
        calc.run("section_rect", b=-1, h=2)


def test_calc_command_lists_and_runs():
    from anyshape.commands import calc as cmd
    from anyshape.context import Ctx
    out, err = [], []
    ctx = Ctx(out=out.append, err=err.append)
    assert cmd.run(["--list"], ctx) == 0 and len(out) == len(calc.FORMULAS)
    out.clear()
    assert cmd.run(["pin_shear", "F=1000", "d=5", "planes=2"], ctx) == 0
    assert out[0].startswith("calc name=pin_shear shear=25.46")
    assert cmd.run(["pin_shear", "F"], ctx) == 2 and err


def test_lewis_key_weld_goodman():
    r = calc.run("gear_lewis", T=10, m=2, z=20, b=20, n=0)["out"]
    assert r["Y"] == pytest.approx(0.322) and r["stress"] == pytest.approx(500 / (20 * 2 * 0.322), rel=1e-6)
    assert calc.run("gear_lewis", T=10, m=2, z=23, b=20)["out"]["Y"] == pytest.approx((0.331 + 0.337) / 2)
    k = calc.run("key_shear", T=50, d=20, w=6, h=6, L=25)["out"]
    assert k["F"] == pytest.approx(5000) and k["shear"] == pytest.approx(5000 / 150)
    assert calc.run("fillet_weld", F=10000, h=5, L=100)["out"]["shear"] == pytest.approx(10000 / (0.707 * 500), rel=1e-6)
    g = calc.run("fatigue_goodman", Sut=600, sa=100, sm=100, kb=1.0)
    assert g["out"]["Se"] == 300 and g["out"]["sf"] == pytest.approx(1 / (100 / 300 + 100 / 600)) and g["warn"]


def test_goodman_first_cycle_yield_is_judged_against_sy_not_sut():
    # review N2: 1018 hot rolled, Sut 400, Sy 220 (Shigley Table A-20); sa + sm = 300 yields at once
    g = calc.run("fatigue_goodman", Sut=400, Sy=220, sa=150, sm=150, Se=200)["out"]
    assert g["sf_yield"] == pytest.approx(220 / 300) and g["sf_yield"] < 1  # Langer, Shigley Eq. 6-49
    no_sy = calc.run("fatigue_goodman", Sut=400, sa=150, sm=150, Se=200)
    assert math.isnan(no_sy["out"]["sf_yield"]) and any("Sy" in w for w in no_sy["warn"])


def test_thrust_to_weight_names_the_thrust_share_and_estimates_the_throttle():
    # review N3: thrust goes as rpm squared, so the throttle at hover is about sqrt(thrust share)
    r = calc.run("thrust_to_weight", thrust=2.519, n=4, m=0.1865)["out"]
    assert r["ratio"] == pytest.approx(5.509, rel=1e-3)
    assert r["hover_thrust_fraction"] == pytest.approx(1 / r["ratio"])
    assert r["hover_throttle_est"] == pytest.approx(0.426, abs=0.001)


def test_belt_effective_pull_is_taken_on_the_small_pulley_whichever_is_d1():
    # review N4: T is the torque on the small pulley, so the pull is 2 T / d_small
    a = calc.run("belt_drive", d1=200, d2=50, C=300, T=10)["out"]
    b = calc.run("belt_drive", d1=50, d2=200, C=300, T=10)["out"]
    assert a["F_eff"] == pytest.approx(400) and b["F_eff"] == pytest.approx(400)
    assert a["T1"] == pytest.approx(b["T1"]) and a["wrap"] == pytest.approx(b["wrap"])


def test_outputs_also_sit_at_the_top_and_no_output_shadows_a_key():
    r = calc.run("pin_shear", F=1000, d=5, planes=2)
    assert r["shear"] == r["out"]["shear"]
    keys = {"name", "in", "out", "units", "warn", "source", "valid", "kind"}
    assert not any(set(f.outputs) & keys for f in calc.FORMULAS.values())


def test_fixed_wing_against_hand_numbers():
    # a 1 kg glider with 0.25 m2 of wing: W/S = 39.2 N/m2; stall at CL 1.0 = sqrt(2 x 39.2 / 1.225) = 8.0 m/s
    w = calc.run("wing_loading", m=1.0, S=0.25)
    assert w["W_S"] == pytest.approx(39.23, rel=1e-3) and w["W_S_g_dm2"] == pytest.approx(40.0)
    v = calc.run("stall_speed", m=1.0, S=0.25, CL_max=1.0)
    assert v["V_stall"] == pytest.approx(math.sqrt(2 * 9.80665 / (1.225 * 0.25)), rel=1e-6)
    p = calc.run("level_flight_power", m=1.0, S=0.25, V=12.0, AR=8, CD0=0.03, e=0.8)
    q = 0.5 * 1.225 * 144
    CL = 9.80665 / (q * 0.25)
    D = q * 0.25 * (0.03 + CL ** 2 / (math.pi * 0.8 * 8))
    assert p["drag"] == pytest.approx(D, rel=1e-6) and p["P_air"] == pytest.approx(D * 12, rel=1e-6)


def test_minimum_power_speed_stays_above_the_stall():
    # review N26: V_mp needs CL = sqrt(3 CD0 pi e AR) = 1.345 here, past a CL_max of 0.8
    kw = dict(m=0.5, S=0.3029, V=8.0, AR=8, CD0=0.03, e=0.8)
    free = calc.run("level_flight_power", **kw)
    held = calc.run("level_flight_power", CL_max=0.8, **kw)
    stall = calc.run("stall_speed", m=0.5, S=0.3029, CL_max=0.8)["V_stall"]
    assert free["V_min_power"] < stall < held["V_min_power"] == pytest.approx(1.1 * stall)
    assert any("past CL_max" in w for w in held["warn"])


@pytest.mark.parametrize("kv,match", [({"b": 0, "h": 0}, "divides by an input that is zero"),
                                      ({"b": float("nan"), "h": 1}, "not a finite number"),
                                      ({"b": 1e308, "h": 1e308}, "too large")])
def test_degenerate_inputs_are_refused_by_name(kv, match):
    # review_robust R30: zero, NaN and overflow were a crash or a silent half answer
    with pytest.raises(ValueError, match=match):
        calc.run("section_rect", **kv)


def test_every_formula_answers_or_refuses_degenerate_inputs():
    # review_robust R30 widened: every input 0, tiny or huge gives an answer or a ValueError, never a crash
    for v in (0.0, 1e-300, 1e308):
        for n, f in calc.FORMULAS.items():
            try:
                calc.run(n, **{k: v for k in f.inputs})
            except ValueError:
                pass


def test_calc_stack_command_reads_a_quoted_or_shell_split_chain():
    # hand numbers in tests/test_check_stack.py: 0.2 nominal, worst case -0.1 to 0.55, RSS 0 to 0.45
    from anyshape.commands import calc as cmd
    from anyshape.context import Ctx
    want = "calc name=stack nominal=0.2 wc_min=-0.1 wc_max=0.55 rss_min=0 rss_max=0.45 iso2768_m=3"
    for argv in (["stack", "dims=10+-0.1, 20+0.05-0, -29.8"], ["stack", "dims=10+-0.1,", "20+0.05-0,", "-29.8"]):
        out, err = [], []
        assert cmd.run(argv, Ctx(out=out.append, err=err.append)) == 0, err
        assert out[0] == want and out[-1].startswith("source kind=computed") and "ISO 2768-1" in out[-1]
    assert cmd.run(["stack", "dims=20+0.05"], Ctx(out=out.append, err=err.append)) == 2
    assert "both deviations" in err[-1]
