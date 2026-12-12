"""lib.gears: involute spur gears, GT2 pulleys and racks measured from their outlines and solids.

The volume check compares the gear with an independent simulation of how it is made: an ISO 53 rack
cutter rolled past the blank on a fine polar grid, sharing no code with the generator."""
import math

import numpy as np
import pytest

from anyshape.api import Definition, P, part
from anyshape.lib import catalog, gears

DEFS = [v for v in vars(gears).values() if isinstance(v, Definition)]


def _cut_area(m, z, alpha_deg=20.0, nr=200, nt=400, nphi=400):
    """Face area (mm2) a rack cutter leaves on a blank of the tip diameter: the cut simulated on a grid."""
    a = math.radians(alpha_deg)
    r, ra, rf = m * z / 2, m * (z / 2 + 1), m * (z / 2 - 1.25)
    rho, vc = 0.38 * m, -0.87 * m
    uc = math.pi * m / 4 + vc * math.tan(a) - rho / math.cos(a)
    vt = vc - rho * math.sin(a)
    r0 = rf - 0.02 * m
    R = r0 + (ra - r0) * (np.arange(nr) + 0.5) / nr
    T = math.pi / 2 + 2 * math.pi / z * ((np.arange(nt) + 0.5) / nt - 0.5)  # one pitch, centred on a space
    RR, TT = np.meshgrid(R, T, indexing="ij")
    X, Y = RR * np.cos(TT), RR * np.sin(TT)
    keep = np.ones_like(X, dtype=bool)
    reach = math.sqrt(ra ** 2 - (r * math.cos(a)) ** 2) + 3 * m
    for phi in np.linspace(-reach / r, reach / r, nphi):
        c, s = math.cos(phi), math.sin(phi)
        u = np.abs(X * c - Y * s + r * phi)
        v = X * s + Y * c - r
        inside = (v >= -1.25 * m) & (u <= math.pi * m / 4 + v * math.tan(a))
        corner = (v < vt) & (u > uc) & ((u - uc) ** 2 + (v - vc) ** 2 > rho ** 2)
        keep &= ~(inside & ~corner)
    cell = (ra - r0) / nr * (2 * math.pi / z) / nt
    return math.pi * r0 ** 2 + z * float((keep * RR).sum() * cell)


def _crossings(values, level):
    """Upward crossings of `level` round a closed sequence: one per tooth."""
    v = np.asarray(values) > level
    return int((v & ~np.roll(v, 1)).sum())


def _radii_by_angle(shape, z_at=0.0):
    """Radii of points sampled along the outer wire of the face at height z_at, in order of angle."""
    face = min((f for f in shape.faces() if abs(f.center().Z - z_at) < 1e-6 and f.normal_at().Z ** 2 > 0.99),
               key=lambda f: -f.area)
    pts = [e.position_at(t) for e in face.outer_wire().edges() for t in np.linspace(0, 1, 7)[:-1]]
    pts.sort(key=lambda p: math.atan2(p.Y, p.X))
    return [math.hypot(p.X, p.Y) for p in pts]


# -- pure geometry -----------------------------------------------------------------------------
def test_centre_distance_and_the_turn_that_meshes():
    assert gears.centre_distance(1, 20, 40) == 30.0
    assert gears.centre_distance(0.5, 17, 33) == 12.5
    assert gears.mate_turn(20) == 171.0
    with pytest.raises(ValueError, match="must be positive"):
        gears.centre_distance(0, 20, 40)


@pytest.mark.parametrize("z", [8, 13, 20, 57, 120])
def test_tooth_count_by_counting_profile_peaks(z):
    pts = gears.profile(1.0, z)
    radii = [math.hypot(x, y) for x, y in pts]
    assert _crossings(radii, z / 2) == z
    assert max(radii) == pytest.approx(z / 2 + 1, abs=1e-9) and min(radii) == pytest.approx(z / 2 - 1.25, abs=1e-9)


@pytest.mark.parametrize("m,z", [(1.0, 20), (0.5, 33), (2.0, 12), (3.0, 64)])
def test_tooth_and_space_are_equal_on_the_pitch_circle(m, z):
    # the pitch circle (d = m z) is where the tooth is half the pitch: pi m / 2 of arc
    fl, j, _, _ = gears._flank(m, z, 20.0, 0.0, 400)
    r = m * z / 2
    (R0, p0), (R1, p1) = next((a, b) for a, b in zip(fl, fl[1:]) if a[0] <= r <= b[0])
    psi = p0 + (p1 - p0) * (r - R0) / (R1 - R0)
    assert 2 * psi * r == pytest.approx(math.pi * m / 2, rel=1e-5)
    assert gears.pitch_diameter(m, z) == m * z


def test_flanks_are_involutes_from_the_base_circle_and_meet_the_fillet():
    m, z, a = 1.0, 30, math.radians(20)
    fl, j, _, _ = gears._flank(m, z, 20.0, 0.0, 40)
    rb = m * z / 2 * math.cos(a)
    for R, psi in fl[j:]:  # polar form of the involute: psi = s/d + inv(alpha) - inv(alpha_R)
        assert psi == pytest.approx(math.pi / (2 * z) + gears.inv(a) - gears.inv(math.acos(rb / R)), abs=1e-12)
    # the fillet ends where the rack's straight flank ends (0.87 m + 0.38 m sin(alpha), about 1.0 m deep)
    h = (0.87 + 0.38 * math.sin(a)) * m
    assert fl[j][0] == pytest.approx(math.hypot(rb, m * z / 2 * math.sin(a) - h / math.sin(a)), rel=1e-9)
    radii = [R for R, _ in fl]
    assert radii == sorted(radii) and fl[0][0] == pytest.approx(m * z / 2 - 1.25 * m)


def test_small_gears_are_undercut_by_the_fillet_not_pointed():
    for z in (8, 10, 12, 16):
        fl, j, _, tip = gears._flank(1.0, z, 20.0, 0.0, 40)
        rb = z / 2 * math.cos(math.radians(20))
        assert fl[j][0] > rb and tip > 0  # the involute starts above the base circle, where the fillet cuts it
    assert gears.mesh({"module": 1, "teeth": 12}, {"module": 1, "teeth": 30})["undercut"] == [12]


@pytest.mark.parametrize("z", [10, 20, 50])
def test_outline_area_matches_a_simulated_rack_cut(z):
    sim = _cut_area(1.0, z)
    assert gears.area(1.0, z) == pytest.approx(sim, rel=0.005)


def test_mesh_check():
    ok = gears.mesh({"module": 1, "teeth": 20}, {"module": 1, "teeth": 40}, 30.0)
    assert ok["ok"] and ok["problems"] == [] and ok["backlash_mm"] == pytest.approx(0, abs=1e-9)
    assert 1.55 < ok["contact_ratio"] < 1.7  # 20 and 40 teeth at 20 degrees: about 1.64
    far = gears.mesh({"module": 1, "teeth": 20}, {"module": 1, "teeth": 40}, 30.05)
    assert far["ok"] and far["backlash_mm"] == pytest.approx(2 * 0.05 * math.tan(math.radians(20)), rel=0.05)
    close = gears.mesh({"module": 1, "teeth": 20}, {"module": 1, "teeth": 40}, 29.95)
    assert not close["ok"] and "bind" in close["problems"][0] and "30 mm apart" in close["problems"][0]
    slack = gears.mesh({"module": 1, "teeth": 20, "backlash": 0.1}, {"module": 1, "teeth": 40}, 29.95)
    assert slack["ok"]  # thinned teeth take up the closer axes
    apart = gears.mesh({"module": 1, "teeth": 20}, {"module": 1, "teeth": 40}, 31.0)
    assert not apart["ok"] and "contact ratio" in apart["problems"][0]
    wrong = gears.mesh({"module": 1, "teeth": 20}, {"module": 1.5, "teeth": 40}, 30.0)
    assert not wrong["ok"] and "modules differ" in wrong["problems"][0]
    assert gears.mesh({"module": 2, "teeth": 15}, {"module": 2, "teeth": 45})["centre_distance"] == 60.0


# Shigley's Mechanical Engineering Design, Table 14-2: Lewis form factor Y, 20 deg full depth teeth
SHIGLEY_Y = {12: .245, 14: .277, 16: .296, 18: .309, 20: .322, 24: .337, 30: .359, 38: .384, 50: .409, 75: .435,
             100: .447, 150: .460, 300: .472}


def test_lewis_form_factor_from_the_generated_tooth_matches_the_table():
    for z, y in SHIGLEY_Y.items():
        assert gears.lewis_y(1.0, z) == pytest.approx(y, rel=0.06), z
        assert gears.lewis_y(2.5, z) == pytest.approx(gears.lewis_y(1.0, z), rel=1e-6)  # Y does not depend on size


def test_tooth_strength_by_lewis():
    g = dict(catalog.lookup("gear_m1_20t_pom")["params"])
    s = gears.strength(g, 0.5)  # 0.5 N m on a 20 mm pitch circle: 50 N at the teeth
    assert s["tangential_n"] == pytest.approx(50.0) and s["stress_mpa"] == pytest.approx(50 / (10 * 1 * s["lewis_y"]), rel=1e-3)
    assert s["ok"] and s["kind"] == "computed"
    weak = gears.strength(g, 2.0)
    assert not weak["ok"] and "MPa" in weak["problems"][0]
    assert gears.strength({**g, "material": "mild_steel"}, 2.0)["ok"]  # steel carries what acetal cannot


def test_rack_and_pinion_mesh_check():
    gear, bar = catalog.lookup("gear_m1_20t")["params"], catalog.lookup("rack_m1_500")["params"]
    ok = gears.mesh(gear, bar)  # a rack has no teeth count: the distance is axis to pitch line
    assert ok["ok"] and ok["centre_distance"] == 10.0 and 1.7 < ok["contact_ratio"] < 1.8  # 20 teeth on a rack: about 1.77
    assert gears.mesh(bar, gear, 10.05)["backlash_mm"] == pytest.approx(2 * 0.05 * math.tan(math.radians(20)), abs=1e-4)
    assert not gears.mesh(gear, bar, 9.95)["ok"]
    assert not gears.mesh(gear, catalog.lookup("rack_m1_5_500")["params"])["ok"]


def test_gt2_pitch_and_outside_diameters():
    assert gears.gt2_pitch_diameter(20) == pytest.approx(12.732, abs=1e-3)
    R, groove = gears._gt2_groove(20)
    assert 2 * R == pytest.approx(12.224, abs=1e-3)  # pitch diameter less twice the 0.254 mm pitch line offset
    assert R - groove[2][0] == pytest.approx(0.75)  # groove depth: the belt's tooth height


def test_gt2_belt_length_and_the_loop_to_buy():
    same = gears.gt2_belt(20, 20, 100.0)  # two equal pulleys: two spans plus one pitch circumference (40 mm)
    assert same["length_mm"] == pytest.approx(240.0) and same["loop_teeth"] == 120 and same["loop_distance"] == pytest.approx(100.0)
    b = gears.gt2_belt(20, 60, 150.0)
    d1, d2 = 40 / math.pi, 120 / math.pi  # the classic approximation agrees to within 0.1%
    assert b["length_mm"] == pytest.approx(300 + math.pi * (d1 + d2) / 2 + (d2 - d1) ** 2 / 600, rel=1e-3)
    assert gears.gt2_belt(20, 60, b["loop_distance"])["length_mm"] == pytest.approx(b["loop_mm"], abs=1e-3)
    assert b["ok"] and 160 < b["wrap_deg"] < 180
    tight = gears.gt2_belt(10, 80, 60.0)  # a small pulley near a large one: too little wrap
    assert not tight["ok"] and "skip" in tight["problems"][0]
    with pytest.raises(ValueError, match="must be over"):
        gears.gt2_belt(20, 20, 10.0)


def test_rack_teeth_are_one_circular_pitch_apart():
    tips = [p[0][0] for k, p in gears._rack_top(1.5, -60, 60) if k == "line" and p[0][1] == p[1][1] == 1.5]
    gaps = np.diff(tips)
    assert np.allclose(gaps, math.pi * 1.5) and len(tips) >= 120 / (math.pi * 1.5)


def test_catalog_entries_resolve_with_a_computed_mass():
    keys = [k for k in catalog.keys() if catalog.lookup(k)["model"].startswith("gears:")]
    assert {"gear_m1_20t", "gt2_20t_5mm", "rack_m1_500"} <= set(keys)
    for k in keys:
        d, p, meta = catalog.resolve("bought", k, {}, {})
        assert d.module == "anyshape.lib.gears" and meta["mass_kind"] == "computed" and meta["mass_g"] > 0, k
    assert catalog.search("gt2 pulley")[0]["key"] == "gt2_20t_5mm"
    d, p, meta = catalog.resolve("bought", "spur_gear", {"module": 2, "teeth": 30}, {})  # a library model by name
    assert d is gears.spur_gear and meta["mass_g"] > catalog.resolve("bought", "spur_gear", {}, {})[2]["mass_g"]
    assert catalog.resolve("bought", "rack", {}, {"length": 300.0})[1]["length"] == 300.0  # buy(..., length=) reaches it
    assert catalog.definition("parts:spur_gear") is gears.spur_gear  # the name `lib` shows


def test_bad_sizes_say_what_they_must_be():
    with pytest.raises(ValueError, match="backlash .* must"):
        gears.profile(1.0, 20, backlash=1.0)
    with pytest.raises(ValueError, match="bore .* must"):
        gears.volume("gt2_pulley", {"teeth": 16, "width": 6, "bore": 8, "hub": 7, "flanges": True})
    with pytest.raises(ValueError, match="height .* must"):
        gears.volume("rack", {"module": 2, "length": 100, "width": 10, "height": 2})


# -- solids (kernel) ---------------------------------------------------------------------------
@pytest.mark.parametrize("z", [9, 20, 41])
def test_solid_tooth_count_and_diameters(z):
    shape = gears.make_spur(1.0, z, 6.0, bore=3.0)
    assert shape.is_valid
    radii = _radii_by_angle(shape)
    assert _crossings(radii, z / 2) == z
    assert max(radii) == pytest.approx(z / 2 + 1, abs=1e-4)
    if z % 2 == 0:
        bb = shape.bounding_box()
        assert bb.max.X - bb.min.X == pytest.approx(z + 2, abs=1e-4)


def test_pulley_lands_and_outside_diameter():
    shape = gears.make_gt2_pulley(20, 6.0, 5.0, hub=0.0, flanges=False)
    assert shape.is_valid
    radii = _radii_by_angle(shape)
    assert _crossings(radii, 6.112 - 0.4) == 20
    assert max(radii) == pytest.approx(12.224 / 2, abs=1e-3)


@pytest.mark.parametrize("m,z,bore", [(1.0, 20, 8.0), (1.0, 12, 0.0), (2.0, 45, 10.0)])
def test_volume_within_2_percent_of_a_simulated_cut(m, z, bore):
    width = 10.0
    shape = gears.make_spur(m, z, width, bore)
    estimate = (_cut_area(m, z) - math.pi / 4 * bore ** 2) * width
    assert shape.volume == pytest.approx(estimate, rel=0.02)
    assert shape.volume == pytest.approx(gears.volume("spur_gear", {"module": m, "teeth": z, "width": width, "bore": bore,
                                                                    "pressure_angle": 20.0, "backlash": 0.0}), rel=1e-4)


def test_meshed_gears_do_not_overlap_at_the_centre_distance():
    from build123d import Pos, Rot
    z1, z2 = 20, 31
    a = gears.centre_distance(1.0, z1, z2)
    g1, g2 = gears.make_spur(1.0, z1, 4.0), gears.make_spur(1.0, z2, 4.0)

    def overlap(d, turn):
        x = (Rot(0, 0, turn) * g1) & (Pos(d, 0, 0) * Rot(0, 0, gears.mate_turn(z2) - turn * z1 / z2) * g2)
        return x.volume if x is not None else 0.0
    for turn in (0.0, 4.0, 9.0):  # through a whole tooth pitch (18 degrees) of rolling
        assert overlap(a, turn) < 1e-4, turn
        assert overlap(a - 0.1, turn) > 0.05, turn  # 0.1 mm closer and the teeth cut into each other


def test_gear_on_its_rack_does_not_overlap():
    from build123d import Pos, Rot
    z = 20
    bar = gears.make_rack(1.0, 40.0, 4.0, 5.0)
    g = gears.make_spur(1.0, z, 4.0)
    for shift in (0.0, 0.7):  # rolling: the gear turns as far as the rack's pitch line moves
        turn = -90.0 - 180.0 / z - math.degrees(shift / (z / 2))
        x = (Pos(shift, z / 2, 0) * Rot(0, 0, turn) * g) & bar
        assert (x.volume if x is not None else 0.0) < 1e-4
        y = (Pos(shift, z / 2 - 0.1, 0) * Rot(0, 0, turn) * g) & bar
        assert y.volume > 0.05


def test_a_made_part_uses_the_generator():
    @part(material="POM", process="fdm")
    def drive(teeth=P(24, 8, 200)):
        return gears.make_spur(1.0, teeth, 8.0, bore=5.0)
    shape = drive.fn(**drive.resolve({}))
    assert drive.kind == "made" and shape.is_valid and shape.volume > 0


def _limits():
    for d in DEFS:
        for q in d.params:
            if q.lo is not None and q.hi is not None and not q.choices:
                for v in (q.lo, q.hi):
                    if not (d.name == "spur_gear" and q.name == "teeth" and v == q.hi):  # 300 teeth: 1 s, same code
                        yield d, {q.name: v}


@pytest.mark.parametrize("d,given", list(_limits()), ids=lambda v: v.name if isinstance(v, Definition) else str(v))
def test_every_model_at_each_limit_builds_or_says_why(d, given):
    try:
        shape, ports = d.fn(**d.resolve(given))
    except ValueError as e:
        assert "must" in str(e), (d.name, given, e)
        return
    assert shape.is_valid and shape.volume > 0 and ports, (d.name, given)
    bb = shape.bounding_box()
    for name, loc in ports.items():
        p = loc.position
        assert bb.min.X - 1e-6 <= p.X <= bb.max.X + 1e-6 and bb.min.Z - 1e-6 <= p.Z <= bb.max.Z + 1e-6, (d.name, name)
