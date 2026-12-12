"""Frames: 4x4 affine matrices as 16 floats, row-major, mapping child to parent coordinates.

Pure Python so commands that only move frames never load the kernel; `to_matrix` and
`to_location` import it inside the function.
"""
from __future__ import annotations

import math
from typing import Any, Iterable, Sequence

IDENTITY = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)


def identity() -> list:
    return list(IDENTITY)


def to_matrix(loc: Any) -> list:
    """A build123d Location (or a 16-list, passed through as a copy) as 16 row-major floats."""
    if isinstance(loc, (list, tuple)):
        return _check(loc)
    t = loc.wrapped.Transformation()
    v = t.Value
    return [v(1, 1), v(1, 2), v(1, 3), v(1, 4),
            v(2, 1), v(2, 2), v(2, 3), v(2, 4),
            v(3, 1), v(3, 2), v(3, 3), v(3, 4),
            0.0, 0.0, 0.0, 1.0]


def to_location(m: Any) -> Any:
    """16 row-major floats as a build123d Location. A Location is returned as is; None is identity."""
    from build123d import Location
    if m is None:
        return Location()
    if isinstance(m, Location):
        return m
    if len(m) == 3:  # an (x, y, z) offset
        return Location(tuple(float(x) for x in m))
    from OCP.gp import gp_Trsf
    m = _check(m)
    t = gp_Trsf()
    t.SetValues(m[0], m[1], m[2], m[3], m[4], m[5], m[6], m[7], m[8], m[9], m[10], m[11])
    return Location(t)


def _check(m: Sequence) -> list:
    if len(m) != 16:
        raise ValueError(f"a frame is 16 numbers, row-major; got {len(m)}")
    return [float(x) for x in m]


def mul(a: Sequence, b: Sequence, *more: Sequence) -> list:
    """a * b (* more): apply the rightmost first. Child-to-parent frames compose left to right
    from the root: world = mul(parent.world, child.local)."""
    r = [a[i4 + 0] * b[j] + a[i4 + 1] * b[4 + j] + a[i4 + 2] * b[8 + j] + a[i4 + 3] * b[12 + j]
         for i4 in (0, 4, 8, 12) for j in range(4)]
    for c in more:
        r = mul(r, c)
    return r


def inverse(m: Sequence) -> list:
    """Inverse of an affine frame (any invertible 3x3 part; the bottom row is taken as 0 0 0 1)."""
    a, b, c, tx, d, e, f, ty, g, h, i, tz = m[:12]
    A, B, C = e * i - f * h, f * g - d * i, d * h - e * g
    det = a * A + b * B + c * C
    if abs(det) < 1e-15:
        raise ValueError("frame is singular and has no inverse")
    s = 1.0 / det
    r = [A * s, (c * h - b * i) * s, (b * f - c * e) * s,
         B * s, (a * i - c * g) * s, (c * d - a * f) * s,
         C * s, (b * g - a * h) * s, (a * e - b * d) * s]
    return [r[0], r[1], r[2], -(r[0] * tx + r[1] * ty + r[2] * tz),
            r[3], r[4], r[5], -(r[3] * tx + r[4] * ty + r[5] * tz),
            r[6], r[7], r[8], -(r[6] * tx + r[7] * ty + r[8] * tz),
            0.0, 0.0, 0.0, 1.0]


def apply(m: Sequence, xyz: Iterable) -> tuple:
    """The point `xyz` mapped through `m`."""
    x, y, z = xyz
    return (m[0] * x + m[1] * y + m[2] * z + m[3],
            m[4] * x + m[5] * y + m[6] * z + m[7],
            m[8] * x + m[9] * y + m[10] * z + m[11])


def apply_dir(m: Sequence, v: Iterable) -> tuple:
    """The direction `v` mapped through `m` (rotation only, no translation)."""
    x, y, z = v
    return (m[0] * x + m[1] * y + m[2] * z,
            m[4] * x + m[5] * y + m[6] * z,
            m[8] * x + m[9] * y + m[10] * z)


def translate(x: float = 0.0, y: float = 0.0, z: float = 0.0) -> list:
    return [1.0, 0.0, 0.0, float(x), 0.0, 1.0, 0.0, float(y), 0.0, 0.0, 1.0, float(z), 0.0, 0.0, 0.0, 1.0]


def _cs(deg: float) -> tuple:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    q = deg % 90.0  # exact at quarter turns, from either side, so 90 degree frames compare equal
    return (float(round(c)) + 0.0, float(round(s)) + 0.0) if min(q, 90.0 - q) < 1e-9 else (c, s)


def rot_x(deg: float) -> list:
    c, s = _cs(deg)
    return [1.0, 0.0, 0.0, 0.0, 0.0, c, -s, 0.0, 0.0, s, c, 0.0, 0.0, 0.0, 0.0, 1.0]


def rot_y(deg: float) -> list:
    c, s = _cs(deg)
    return [c, 0.0, s, 0.0, 0.0, 1.0, 0.0, 0.0, -s, 0.0, c, 0.0, 0.0, 0.0, 0.0, 1.0]


def rot_z(deg: float) -> list:
    c, s = _cs(deg)
    return [c, -s, 0.0, 0.0, s, c, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


def origin(m: Sequence) -> tuple:
    return (m[3], m[7], m[11])


def to_euler(m: Sequence) -> list:
    """[rx, ry, rz] degrees of the rotation in a frame, R = Rx * Ry * Rz (the inverse of `from_place`'s
    turn). At gimbal lock (ry = +-90) all of the turn about X and Z is given to X."""
    r = lambda i, j: m[4 * i + j]  # noqa: E731
    ry = math.asin(max(-1.0, min(1.0, r(0, 2))))
    if abs(r(0, 2)) < 1 - 1e-9:
        rx, rz = math.atan2(-r(1, 2), r(2, 2)), math.atan2(-r(0, 1), r(0, 0))
    else:
        rx, rz = math.atan2(r(2, 1), r(1, 1)), 0.0
    return [round(math.degrees(a), 4) + 0.0 for a in (rx, ry, rz)]


def from_place(pl: dict | None) -> list:
    """T(pos) * Rx * Ry * Rz of a place entry `{"pos": [x, y, z], "rot": [rx, ry, rz]}` (mm, degrees)."""
    pl = pl or {}
    rx, ry, rz = pl.get("rot") or (0, 0, 0)
    return mul(translate(*(pl.get("pos") or (0, 0, 0))), rot_x(rx), rot_y(ry), rot_z(rz))


def close(a: Sequence, b: Sequence, tol: float = 1e-9) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b))
