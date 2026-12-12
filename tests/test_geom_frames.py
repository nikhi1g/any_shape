import math
import random

import pytest

from anyshape.core import frames as F


def rand_frame(rng):
    m = F.mul(F.translate(rng.uniform(-50, 50), rng.uniform(-50, 50), rng.uniform(-50, 50)),
              F.rot_z(rng.uniform(-180, 180)), F.rot_y(rng.uniform(-180, 180)), F.rot_x(rng.uniform(-180, 180)))
    return m


def test_location_round_trip():
    from build123d import Location
    loc = Location((1, 2, 3), (10, 20, 30))
    m = F.to_matrix(loc)
    assert len(m) == 16 and m[12:] == [0.0, 0.0, 0.0, 1.0]
    assert F.origin(m) == pytest.approx((1, 2, 3))
    back = F.to_matrix(F.to_location(m))
    assert F.close(m, back, 1e-12)
    rng = random.Random(1)
    for _ in range(20):
        r = rand_frame(rng)
        assert F.close(F.to_matrix(F.to_location(r)), r, 1e-9)


def test_matches_kernel_composition():
    from build123d import Location, Vector
    a = Location((5, 0, 2), (0, 0, 37))
    b = Location((1, 4, -3), (12, -40, 5))
    assert F.close(F.mul(F.to_matrix(a), F.to_matrix(b)), F.to_matrix(a * b), 1e-9)
    p = (3.0, -2.0, 7.0)
    q = (a * b) * Location(p)
    assert F.apply(F.to_matrix(a * b), p) == pytest.approx(tuple(q.position), abs=1e-9)
    assert F.close(F.inverse(F.to_matrix(a)), F.to_matrix(a.inverse()), 1e-9)
    assert isinstance(Vector(0, 0, 0), Vector)


def test_inverse_mul_apply():
    rng = random.Random(7)
    for _ in range(50):
        m = rand_frame(rng)
        assert F.close(F.mul(m, F.inverse(m)), F.IDENTITY, 1e-9)
        p = (rng.uniform(-9, 9), rng.uniform(-9, 9), rng.uniform(-9, 9))
        assert F.apply(F.inverse(m), F.apply(m, p)) == pytest.approx(p, abs=1e-9)
    with pytest.raises(ValueError):
        F.inverse([0.0] * 16)


def test_rotations_and_translate():
    assert F.rot_z(90) == [0.0, -1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    assert F.apply(F.rot_z(90), (1, 0, 0)) == (0.0, 1.0, 0.0)
    assert F.apply(F.rot_x(90), (0, 1, 0)) == (0.0, 0.0, 1.0)
    assert F.apply(F.rot_y(90), (0, 0, 1)) == (1.0, 0.0, 0.0)
    assert F.apply(F.rot_z(30), (1, 0, 0)) == pytest.approx((math.cos(math.radians(30)), 0.5, 0))
    assert F.apply(F.mul(F.translate(1, 2, 3), F.rot_z(180)), (1, 0, 0)) == pytest.approx((0, 2, 3))
    assert F.apply_dir(F.translate(5, 5, 5), (0, 0, 1)) == (0, 0, 1)
    assert F.to_matrix(F.IDENTITY) == list(F.IDENTITY)
    with pytest.raises(ValueError):
        F.to_matrix([1, 2, 3, 4])


def test_kernel_rotation_convention():
    """rot_z here is the same turn the kernel makes about +Z."""
    from build123d import Location
    assert F.close(F.to_matrix(Location((0, 0, 0), (0, 0, 33))), F.rot_z(33), 1e-12)
    assert F.close(F.to_matrix(F.to_location((4, 5, 6))), F.translate(4, 5, 6))


def test_quarter_turns_are_exact_from_either_side():
    from anyshape.core import frames as F
    for deg in (90.0, 89.99999999999999, 180.00000000000003, -90.0, 270.0, 0.1 * 900):
        m = F.rot_z(deg)
        assert all(x in (0.0, 1.0, -1.0) for x in m[:3] + m[4:7]), (deg, m)
    assert F.rot_z(45)[0] == F.rot_z(45)[5] != 0


def test_to_euler_inverts_from_place_and_holds_at_gimbal_lock():
    rng = random.Random(7)
    for _ in range(200):
        rot = [rng.uniform(-179, 179), rng.uniform(-89, 89), rng.uniform(-179, 179)]
        m = F.from_place({"pos": [1, 2, 3], "rot": rot})
        assert F.origin(m) == (1, 2, 3)
        assert F.close(F.from_place({"rot": F.to_euler(m)}), F.from_place({"rot": rot}), 1e-5)  # degrees kept to 4 places
    m = F.from_place({"rot": [30, 90, 20]})  # gimbal lock: one turn about X stands for X and Z
    rx, ry, rz = F.to_euler(m)
    assert (ry, rz) == (90, 0) and F.close(F.from_place({"rot": [rx, ry, rz]}), m, 1e-5)
