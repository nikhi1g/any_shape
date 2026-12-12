import pytest

from anyshape.model import Design

STEEL = {"key": "test_steel", "modulus_mpa": 200000, "poisson": 0.3, "yield_mpa": 250, "density_g_cm3": 7.85}
L, B, H, F = 200.0, 20.0, 20.0, 1000.0
I = B * H ** 3 / 12


@pytest.fixture(scope="module")
def beam():
    from build123d import Box, Pos
    return Design.of({"beam": Pos(L / 2, 0, 0) * Box(L, B, H)})


def test_cantilever_matches_closed_form_within_ten_percent(beam):
    from anyshape.sim import fea
    r = fea.solve(beam, "beam", fixed="xmin", loads=[{"force": [0, 0, -F], "on": "xmax"}], material=STEEL)
    delta = F * L ** 3 / (3 * 200000 * I)  # Roark Table 8.1 case 1a: 1.0 mm
    sigma = F * L * (H / 2) / I  # 150 MPa at the root
    assert r["disp_peak_mm"] == pytest.approx(delta, rel=0.10)
    assert r["stress_peak_mpa"] == pytest.approx(sigma, rel=0.10)
    assert r["safety_factor"] == pytest.approx(250 / r["stress_peak_mpa"], rel=1e-3)
    assert r["stress_at"][0] < L * 0.1 and r["disp_at"][0] == pytest.approx(L)


def test_near_point_and_plane_select_the_same_end_face(beam):
    from anyshape.sim import fea
    kw = dict(loads=[{"force": [0, 0, -F], "on": {"near": [L + 1, 3, 2]}}], material=STEEL)
    a = fea.solve(beam, "beam", fixed={"plane": "x=0"}, **kw)
    assert a["disp_peak_mm"] == pytest.approx(F * L ** 3 / (3 * 200000 * I), rel=0.10)


def test_self_weight_and_pressure(beam):
    from anyshape.sim import fea
    w = 7.85e-6 * 9.80665 * B * H  # N/mm
    g = fea.solve(beam, "beam", fixed="xmin", loads=[{"gravity": 1}], material=STEEL)
    assert g["disp_peak_mm"] == pytest.approx(w * L ** 4 / (8 * 200000 * I), rel=0.10)
    p = 0.5  # MPa on the top face: a uniform load of p*B per mm
    r = fea.solve(beam, "beam", fixed="xmin", loads=[{"pressure": p, "on": "top"}], material=STEEL)
    assert r["disp_peak_mm"] == pytest.approx(p * B * L ** 4 / (8 * 200000 * I), rel=0.10)


def test_bad_selectors_and_missing_material_explain_themselves(beam):
    from anyshape.sim import fea
    with pytest.raises(ValueError, match="names no face"):
        fea.solve(beam, "beam", fixed={"plane": "x=50"}, loads=[], material=STEEL)
    with pytest.raises(ValueError, match="no material"):
        fea.solve(beam, "beam", fixed="xmin", loads=[])


def test_a_copy_without_the_mesher_says_so(beam, monkeypatch):
    import sys
    from anyshape.sim import fea
    monkeypatch.setitem(sys.modules, "gmsh", None)  # as in the app, which ships without it
    with pytest.raises(ValueError, match="has no mesher"):
        fea.solve(beam, "beam", fixed="xmin", loads=[{"force": [0, 0, -1], "on": "xmax"}], mesh_size=9.5, material=STEEL)


def test_first_mode_matches_the_cantilever_formula(beam):
    from anyshape.sim import calc, fea
    r = fea.modes(beam, "beam", fixed="xmin", n=2, material=STEEL)
    f1 = calc.run("cantilever_frequency", L=L, E=200000, I=I, A=B * H, rho=7.85)["out"]["f1"]
    assert r["freqs_hz"][0] == pytest.approx(f1, rel=0.05)  # square section: the two bending modes coincide
    assert r["freqs_hz"][1] == pytest.approx(f1, rel=0.05)
    free = fea.modes(beam, "beam", n=1, material=STEEL)
    assert free["rigid_modes"] == 6 and free["freqs_hz"][0] > 1000  # rigid modes left out: the first free-free bend


def test_mesh_convergence_of_displacement(beam):
    from anyshape.sim import fea
    r = fea.converge(beam, "beam", "xmin", [{"force": [0, 0, -F], "on": "xmax"}], sizes=[10, 6.7, 4.4], material=STEEL)
    assert r["converged"] and len(r["runs"]) == 3 and r["runs"][0]["tets"] < r["runs"][2]["tets"]


def test_clamped_circular_plate_matches_roark():
    from build123d import Cylinder, Pos
    from anyshape.sim import calc, fea
    d = Design.of({"disc": Pos(0, 0, 2.5) * Cylinder(100, 5)})
    r = fea.solve(d, "disc", fixed={"near": [100, 0, 2.5]}, loads=[{"pressure": 0.01, "on": "top"}],
                  material=STEEL, mesh_size=6)
    c = calc.run("plate_circular", a=100, t=5, q=0.01, E=200000, nu=0.3, fixed=1)["out"]
    assert r["disp_peak_mm"] == pytest.approx(c["deflection"], rel=0.05)
    assert r["stress_peak_mpa"] == pytest.approx(c["stress"], rel=0.20)  # at the clamped rim


def test_bracket_held_at_its_bolt_hole():
    from build123d import Box, Cylinder, Pos
    from anyshape.sim import fea
    plate = Pos(60, 0, 3) * Box(120, 30, 6) - Pos(10, 0, 3) * Cylinder(3.5, 6)
    d = Design.of({"bracket": plate})
    r = fea.solve(d, "bracket", fixed={"near": [13.5, 0, 3]}, loads=[{"force": [0, 0, -20], "on": "xmax"}],
                  material="PETG")
    assert r["material"] == "PETG" and r["safety_factor"] > 1
    assert r["disp_at"][0] == pytest.approx(120, abs=0.5)
    held = fea._nearest_face(fea.mesh_part(plate, 4.0), [13.5, 0, 3])
    assert len(held) > 10


def test_top_of_a_wedge_is_its_sloped_face():
    from build123d import Box, Pos, Rot, Plane, extrude, Polygon
    from anyshape.sim import fea
    wedge = extrude(Plane.XZ * Polygon((0, 0), (100, 0), (100, 20), align=None), amount=-30)
    d = Design.of({"wedge": wedge})
    r = fea.solve(d, "wedge", fixed="bottom", loads=[{"force": [-200, 0, -50], "on": "top"}], material="PETG")
    assert r["safety_factor"] > 1
    from skfem import MeshTet
    m = fea.mesh_part(wedge, 5.0)
    mesh = MeshTet(m["p"], m["t"])
    top = fea._facets(mesh, m, "top")
    z = mesh.p[2, mesh.facets[:, top]]
    assert z.min() < 1 and z.max() > 19  # the whole slope, from the toe to the ridge


def test_overload_is_flagged(beam):
    from anyshape.sim import fea
    r = fea.solve(beam, "beam", fixed="xmin", loads=[{"force": [0, 0, -50000], "on": "xmax"}], material=STEEL)
    assert r["safety_factor"] < 1 and any("yield" in w for w in r["warn"]) and any("10 %" in w for w in r["warn"])


def test_an_assembly_of_touching_parts_is_analysed_bonded():
    from build123d import Box, Pos
    from anyshape.sim import fea
    two = Design.of({"a": (Pos(50, 0, 0) * Box(100, 20, 20), {"material": "PETG"}),
                     "b": (Pos(150, 0, 0) * Box(100, 20, 20), {"material": "PETG"})})
    one = Design.of({"beam": (Pos(100, 0, 0) * Box(200, 20, 20), {"material": "PETG"})})
    kw = dict(fixed="xmin", loads=[{"force": [0, 0, -50], "on": "xmax"}], mesh_size=8)
    assert fea.solve(two, "", **kw)["disp_peak_mm"] == pytest.approx(fea.solve(one, "beam", **kw)["disp_peak_mm"], rel=0.03)
    apart = Design.of({"a": (Pos(50, 0, 0) * Box(100, 20, 20), {"material": "PETG"}),
                       "b": (Pos(160, 0, 0) * Box(100, 20, 20), {"material": "PETG"})})
    with pytest.raises(ValueError, match="separate bodies"):
        fea.solve(apart, "", **kw)


def test_default_mesh_resolves_thin_members_of_an_assembly():
    from build123d import Box, Cylinder, Pos
    from anyshape.sim import fea
    E = 1500.0  # the library's PETG modulus
    stand = Design.of({"base": (Pos(0, 0, 4) * Box(160, 160, 8), {"material": "PETG"}),
                       "post": (Pos(0, 0, 133) * Cylinder(10, 250), {"material": "PETG"}),
                       "arm": (Pos(90, 0, 258) * Box(180, 20, 10), {"material": "PETG"})})
    r = fea.solve(stand, "", fixed="bottom", loads=[{"force": [0, 0, -5], "on": "xmax"}])
    post = 5 * 180 * 250 / (E * 3.14159 * 20 ** 4 / 64) * 180  # the post's rotation carried to the tip
    arm = 5 * 180 ** 3 / (3 * E * 20 * 10 ** 3 / 12)
    assert r["disp_peak_mm"] == pytest.approx(post + arm, rel=0.10)


def test_torque_on_a_shaft_end_matches_torsion_theory():
    from build123d import Cylinder, Pos, Rot
    from anyshape.sim import calc, fea
    shaft = Design.of({"shaft": Pos(50, 0, 0) * Rot(0, 90, 0) * Cylinder(10, 100)})
    T = 10.0  # N*m
    r = fea.solve(shaft, "shaft", fixed="xmin", loads=[{"torque": [T * 1000, 0, 0], "on": "xmax"}], material=STEEL)
    c = calc.run("torsion_shaft", T=T, d=20, L=100, G=200000 / 2.6)["out"]
    assert r["disp_peak_mm"] == pytest.approx(10 * __import__("math").radians(c["twist"]), rel=0.10)
    assert r["stress_peak_mpa"] == pytest.approx(3 ** 0.5 * c["shear"], rel=0.15)


def test_printed_part_reports_the_layer_safety_factor():
    from build123d import Box, Pos
    from anyshape.sim import fea
    d = Design.of({"beam": (Pos(L / 2, 0, 0) * Box(L, B, H), {"material": "PETG", "process": "fdm"})})
    r = fea.solve(d, "beam", fixed="xmin", loads=[{"force": [0, 0, -50], "on": "xmax"}], mesh_size=10)
    assert r["safety_factor_layers"] == pytest.approx(r["safety_factor"] * fea.FDM_LAYER_FACTOR, rel=1e-3)


def test_hole_in_a_strip_reaches_the_stress_concentration():
    # review N17: Heywood's Kt = 2 + (1 - d/W)^3 on the net section (Pilkey and Pilkey, Peterson's Stress
    # Concentration Factors, 3rd ed., chart 4.1): 2.512 x 50 MPa = 125.6 MPa at the hole's edge
    from build123d import Box, Cylinder, Pos
    from anyshape.sim import fea
    W_, L_, t, dh, F_ = 50.0, 200.0, 5.0, 10.0, 10000.0
    body = Pos(L_ / 2, 0, t / 2) * Box(L_, W_, t) - Pos(L_ / 2, 0, t / 2) * Cylinder(dh / 2, t)
    r = fea.solve(Design.of({"strip": body}), "strip", fixed="xmin", loads=[{"force": [F_, 0, 0], "on": "xmax"}],
                  material=STEEL)
    want = (2 + (1 - dh / W_) ** 3) * F_ / ((W_ - dh) * t)
    assert r["stress_peak_mpa"] == pytest.approx(want, rel=0.04)
    assert abs(r["stress_at"][0] - L_ / 2) < dh and abs(abs(r["stress_at"][1]) - dh / 2) < 1.0  # at the hole's edge


def test_a_finer_mesh_asked_for_never_resolves_a_hole_worse():
    # review N17 follow-up: at the budget the size grows before the curvature steps down
    from build123d import Box, Cylinder, Pos
    from anyshape.sim import fea
    body = Pos(100, 0, 2.5) * Box(200, 50, 5) - Pos(100, 0, 2.5) * Cylinder(5, 5)
    d = Design.of({"strip": body})
    kw = dict(fixed="xmin", loads=[{"force": [10000, 0, 0], "on": "xmax"}], material=STEEL)
    coarse, fine = fea.solve(d, "strip", **kw), fea.solve(d, "strip", mesh_size=2.0, **kw)
    assert fine["curvature"] == coarse["curvature"] == 36 and fine["tets"] <= fea.MAX_TETS
    assert fine["stress_peak_mpa"] == pytest.approx(125.6, rel=0.04)


def test_a_load_at_a_named_port_on_a_patch_of_its_face():
    # a motor pad on a drone arm: the port names the place, r the pad's radius
    from build123d import Box, Pos
    from skfem import MeshTet
    from anyshape.sim import fea
    tip = [1, 0, 0, L - 10, 0, 1, 0, 0, 0, 0, 1, H / 2, 0, 0, 0, 1]  # on the top face, 10 mm from the end
    d = Design.of({"beam": (Pos(L / 2, 0, 0) * Box(L, B, H), {"ports": {"pad": tip}})})
    r = fea.solve(d, "beam", fixed="xmin", loads=[{"force": [0, 0, -F], "on": {"port": "pad", "r": 6}}], material=STEEL)
    want = F * (L - 10) ** 2 * (3 * L - (L - 10)) / (6 * 200000 * I)  # Roark Table 8.1 case 1a at a = L - 10
    assert r["disp_peak_mm"] == pytest.approx(want, rel=0.10)
    m = fea.mesh_part(d.world_shape("beam"), 5.0)
    mesh = MeshTet(m["p"], m["t"])
    sel = fea.at_ports(d, "beam", "port:pad")
    assert sel == {"near": [L - 10, 0.0, H / 2]}
    whole, patch = fea._facets(mesh, m, sel), fea._facets(mesh, m, {**sel, "r": 6})
    assert 0 < len(patch) < len(whole) / 10
    with pytest.raises(ValueError, match="no port"):
        fea.at_ports(d, "beam", {"port": "nope"})


def test_bought_lumber_carries_load_and_a_material_given_bonds_mixed_parts():
    from build123d import Box, Pos
    from anyshape.sim import fea
    frame = Design.of({"rail": (Pos(500, 0, 0) * Box(1000, 89, 38), {"kind": "bought", "material": "lumber"}),
                       "post": (Pos(980, 0, 219) * Box(38, 89, 400), {"kind": "bought", "material": "lumber"}),
                       "motor": (Pos(300, 0, 69) * Box(100, 80, 100), {"kind": "bought"})})
    r = fea.solve(frame, "", fixed="xmin", loads=[{"force": [0, 0, -100], "on": "top"}])
    assert r["material"] == "lumber" and r["safety_factor"] > 1
    mixed = Design.of({"a": (Pos(50, 0, 0) * Box(100, 20, 20), {"material": "PETG"}),
                       "b": (Pos(150, 0, 0) * Box(100, 20, 20), {"material": "6061-T6"})})
    assert fea.solve(mixed, "", fixed="xmin", loads=[{"force": [0, 0, -50], "on": "xmax"}], material="PETG")["tets"]


def test_parts_of_two_materials_are_bonded_and_each_judged_by_its_own_yield():
    # a steel half and an aluminium half of one cantilever: the tip deflection follows the two
    # moduli (Roark Table 8.1 case 1a, integrated over the two halves), the stress follows the moment
    from build123d import Box, Pos
    from anyshape.sim import fea
    Es, Ea, Sy_s, Sy_a = 200000.0, 69000.0, 250.0, 276.0
    steel = {"key": "s", "modulus_mpa": Es, "poisson": 0.3, "yield_mpa": Sy_s, "density_g_cm3": 7.85}
    alu = {"key": "a", "modulus_mpa": Ea, "poisson": 0.33, "yield_mpa": Sy_a, "density_g_cm3": 2.7}
    import anyshape.lib.materials as lm
    orig = lm.get
    lm.get = lambda k: {"S": steel, "A": alu}.get(k) or orig(k)
    try:
        d = Design.of({"root": (Pos(L / 4, 0, 0) * Box(L / 2, B, H), {"material": "S"}),
                       "tip": (Pos(3 * L / 4, 0, 0) * Box(L / 2, B, H), {"material": "A"})})
        r = fea.solve(d, "", fixed="xmin", loads=[{"force": [0, 0, -F], "on": "xmax"}])
    finally:
        lm.get = orig
    a = L / 2  # virtual work: delta = F/I * (int_0^a x^2 / Ea + int_a^L x^2 / Es), x from the tip
    want = F / I * (a ** 3 / 3 / Ea + (L ** 3 - a ** 3) / 3 / Es)
    assert r["disp_peak_mm"] == pytest.approx(want, rel=0.10)
    got = {p["path"]: p for p in r["parts"]}
    assert set(got) == {"root", "tip"} and got["root"]["material"] == "s"
    assert got["root"]["stress_peak_mpa"] == pytest.approx(F * L * (H / 2) / I, rel=0.15)
    assert r["critical"] == "root" and r["safety_factor"] == got["root"]["safety_factor"]
    apart = Design.of({"a": (Pos(50, 0, 0) * Box(100, 20, 20), {"material": "PETG"}),
                       "b": (Pos(160, 0, 0) * Box(100, 20, 20), {"material": "6061-T6"})})
    with pytest.raises(ValueError, match="separate bodies"):
        fea.solve(apart, "", fixed="xmin", loads=[{"force": [0, 0, -50], "on": "xmax"}])
    with pytest.raises(ValueError, match="several materials"):
        fea.modes(apart, "", fixed="xmin")


def test_a_point_far_from_the_part_or_a_load_on_the_hold_is_an_error(beam):
    # scout: part-frame coordinates on a part placed elsewhere picked one face for both, and said stress 0
    from anyshape.sim import fea
    with pytest.raises(ValueError, match="mm from the part, which spans x 0.0..200.0"):
        fea.solve(beam, "beam", fixed="xmin", loads=[{"force": [0, 0, -F], "on": {"near": [500, 0, 0]}}], material=STEEL)
    with pytest.raises(ValueError, match="falls on the held faces"):
        fea.solve(beam, "beam", fixed="xmin", loads=[{"force": [0, 0, -F], "on": {"near": [-1, 0, 0]}}], material=STEEL)


def test_a_box_smaller_than_a_facet_still_holds_a_patch():
    # review_agent: a deck resting on posts is held on small patches of its underside
    from build123d import Box, Pos
    from skfem import MeshTet
    from anyshape.sim import fea
    m = fea.mesh_part(Pos(L / 2, 0, 0) * Box(L, B, H), 25.0)
    mesh = MeshTet(m["p"], m["t"])
    got = fea._facets(mesh, m, {"box": [50, -2, -10.5, 54, 2, -9.5]})
    z = mesh.p[2, mesh.facets[:, got]]
    assert 0 < len(got) < 20 and abs(z + 10).max() < 1e-6


def test_one_element_through_a_thin_plate_is_said():
    # review N23: a clamped disc 5 mm thick meshed one element through reads its rim stress 8 % low
    from build123d import Cylinder, Pos
    from anyshape.sim import fea
    d = Design.of({"disc": Pos(0, 0, 2.5) * Cylinder(50, 5)})
    kw = dict(fixed={"near": [50, 0, 2.5]}, loads=[{"pressure": 0.1, "on": "top"}], material=STEEL)
    one = fea.solve(d, "disc", mesh_size=5.0, **kw)
    assert any("one element through walls about 5 mm" in w for w in one["warn"])
    two = fea.solve(d, "disc", **kw)  # the default puts two layers through it when they fit the budget
    assert two["mesh_size"] <= 2.5 and not any("one element through" in w for w in two["warn"])
    assert two["stress_peak_mpa"] == pytest.approx(6.67, rel=0.08)  # Roark Table 11.2 case 10b at the rim



def test_the_same_question_is_answered_from_the_memo_until_the_part_changes(beam):
    import time
    from anyshape.sim import fea
    beam.rev = "built"  # as a real build: its shape keys hash the geometry
    try:
        kw = dict(fixed="xmin", loads=[{"force": [0, 0, -F], "on": "xmax"}], material=STEEL, mesh_size=10)
        a = fea.solve(beam, "beam", **kw)
        t0 = time.perf_counter()
        b = fea.solve(beam, "beam", **kw)
        assert time.perf_counter() - t0 < 0.05 and b == a
        b["warn"].append("mutated")  # a caller's change does not leak into the memo
        assert "mutated" not in fea.solve(beam, "beam", **kw)["warn"]
        assert fea.solve(beam, "beam", **{**kw, "loads": [{"force": [0, 0, -2 * F], "on": "xmax"}]})["disp_peak_mm"] \
            == pytest.approx(2 * a["disp_peak_mm"], rel=1e-4)
        assert len(fea._MEMO) <= fea.MEMO_SIZE
    finally:
        beam.rev = "static"


def test_a_peak_at_a_bond_edge_is_said_with_the_value_off_it():
    # review_numbers: steel and 6061 bars in series, 10 kN: the bond's corner reads 36 MPa against 25 nominal
    from build123d import Box, Pos
    from anyshape.sim import fea
    d = Design.of({"s": (Pos(50, 0, 0) * Box(100, 20, 20), {"material": "mild_steel"}),
                   "a": (Pos(150, 0, 0) * Box(100, 20, 20), {"material": "6061-T6"})})
    r = fea.solve(d, "", fixed="xmin", loads=[{"force": [10000, 0, 0], "on": "xmax"}])
    assert r["disp_peak_mm"] == pytest.approx(10000 * 100 / 400 * (1 / 200000 + 1 / 68900), rel=0.03)
    assert r["stress_off_bond_mpa"] < r["stress_peak_mpa"] and any("two materials meet" in w for w in r["warn"])


def test_a_mesh_on_a_thread_that_ended_does_not_kill_the_next_mesh():
    """A requirement runs on its own short thread. gmsh's OpenMP runtime shut down with the thread that
    first used it, and the next mesh ended the interpreter; so this runs in a child process."""
    import subprocess
    import sys
    src = ("import threading\nfrom build123d import Box\nfrom anyshape.sim import fea\n"
           "t = threading.Thread(target=fea.mesh_part, args=(Box(10, 10, 10), 5.0)); t.start(); t.join()\n"
           "print(len(fea.mesh_part(Box(10, 10, 10), 5.0)['t'][0]) > 0)\n")
    r = subprocess.run([sys.executable, "-c", src], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and r.stdout.strip() == "True", (r.returncode, r.stderr[-400:])


def test_the_mesher_leaves_a_broken_pipe_harmless():
    """It restores the system's action for a broken pipe, which is to end the process without a word: after
    one analysis the daemon died when a helper it was writing to died first."""
    import subprocess
    import sys
    code = """
import subprocess, sys
from build123d import Box
from anyshape.model import Design
from anyshape.sim import fea
fea.solve(Design.of({"b": (Box(10, 10, 10), {"material": "PETG"})}), "b", fixed="bottom", loads=[{"force": [0, 0, -1], "on": "top"}])
subprocess.run([sys.executable, "-c", "pass"], input=b"x" * 10_000_000)
print("alive")
"""
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert (p.returncode, p.stdout.strip()) == (0, "alive"), p.stderr[-500:]
