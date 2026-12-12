import time

import numpy as np
import pytest

from anyshape.core import frames as F
from anyshape.core.mesh import MAGIC, Mesh, edges, faces, merge, tessellate


@pytest.fixture(scope="module")
def plate():
    from build123d import Box, Cylinder, Pos
    return Box(20, 10, 5) - Pos(3, 0, 0) * Cylinder(2, 10)


def mesh_volume(m):
    p = m.positions.astype(np.float64)[m.triangles]
    return np.einsum("ij,ij->i", p[:, 0], np.cross(p[:, 1], p[:, 2])).sum() / 6


def test_tessellate_ids_and_volume(plate):
    m = tessellate(plate)
    assert (m.faces, m.edges) == (7, 15)
    assert m.bbox == pytest.approx([-10, -5, -2.5, 10, 5, 2.5], abs=1e-5)
    assert set(np.unique(m.tri_face)) == set(range(7))  # every face has triangles
    assert set(np.unique(m.seg_edge)) == set(range(15))  # every edge has a polyline
    assert all(a.wrapped.IsSame(b) for a, b in zip(plate.faces(), faces(plate)))
    assert all(a.wrapped.IsSame(b) for a, b in zip(plate.edges(), edges(plate)))
    # outward, closed: the divergence theorem gives the kernel's volume
    assert mesh_volume(m) == pytest.approx(plate.volume, rel=2e-3)
    assert np.allclose(np.linalg.norm(m.normals, axis=1), 1, atol=1e-5)
    assert m.triangles.max() < m.nv


def test_ids_name_the_right_faces(plate):
    m = tessellate(plate)
    for i, f in enumerate(plate.faces()):
        tris = m.positions[m.triangles[m.tri_face == i]].reshape(-1, 3)
        # every triangle corner lies on the face it is attributed to
        d = max(f.distance_to(tuple(map(float, p))) for p in tris[:: max(1, len(tris) // 20)])
        assert d < 1e-3, (i, d)
    for i, e in enumerate(plate.edges()):
        pts = m.segments[m.seg_edge == i].reshape(-1, 3)
        assert max(e.distance_to(tuple(map(float, p))) for p in pts) < 1e-3


def test_normals_point_out_on_a_flat_top():
    from build123d import Box
    m = tessellate(Box(10, 10, 10))
    top = m.positions[:, 2] > 4.99
    up = m.normals[top]
    # a corner belongs to three faces, each keeps its own normal: some are exactly +Z
    assert (up[:, 2] > 0.999).sum() >= 4
    assert m.nv == 24 and m.nt == 12  # four corners per face, shared inside the face only


def test_asm1_round_trip(plate):
    m = tessellate(plate)
    b = m.to_bytes()
    assert b[:4] == MAGIC
    h = int.from_bytes(b[4:8], "little")
    assert h % 4 == 0 and (8 + h) % 4 == 0
    head = __import__("json").loads(b[8:8 + h])
    assert (head["v"], head["t"], head["s"], head["faces"], head["edges"]) == (m.nv, m.nt, m.ns, 7, 15)
    assert len(b) == 8 + h + 4 * (6 * m.nv + 4 * m.nt + 7 * m.ns)
    m2 = Mesh.from_bytes(b)
    for k in ("positions", "normals", "triangles", "tri_face", "segments", "seg_edge"):
        assert np.array_equal(getattr(m, k), getattr(m2, k)), k
    with pytest.raises(ValueError):
        Mesh.from_bytes(b[:-4])
    with pytest.raises(ValueError):
        Mesh.from_bytes(b"NOPE" + b[4:])


def test_empty():
    m = Mesh()
    assert Mesh.from_bytes(m.to_bytes()).nt == 0
    assert m.bbox == [0.0] * 6
    assert merge([]).nv == 0


def test_transformed_and_merge(plate):
    m = tessellate(plate)
    f = F.mul(F.translate(100, 0, 0), F.rot_z(90))
    t = m.transformed(f)
    assert t.bbox == pytest.approx([95, -10, -2.5, 105, 10, 2.5], abs=1e-4)
    assert np.allclose(t.normals, m.normals @ np.array(F.rot_z(90)).reshape(4, 4)[:3, :3].T, atol=1e-6)
    assert mesh_volume(t) == pytest.approx(mesh_volume(m), rel=1e-6)
    both = merge([m, t])
    assert (both.nv, both.nt, both.faces, both.edges) == (2 * m.nv, 2 * m.nt, 14, 30)
    assert both.triangles[m.nt:].min() == m.nv
    assert both.tri_face[m.nt:].min() == 7 and both.seg_edge.max() == 29
    assert mesh_volume(both) == pytest.approx(2 * mesh_volume(m), rel=1e-6)


def test_located_shape_and_compound():
    from build123d import Box, Compound, Pos, Rot
    a = Pos(50, 0, 0) * Rot(0, 0, 45) * Box(10, 10, 10)
    b = Box(4, 4, 4)
    m = tessellate(Compound([a, b]))
    assert m.faces == 12
    assert mesh_volume(m) == pytest.approx(1000 + 64, rel=1e-6)
    assert m.bbox[3] == pytest.approx(50 + 5 * 2 ** 0.5, abs=1e-4)


def test_speed():
    """Kernel meshing dominates; the Python side stays a small share of it."""
    from build123d import Box, Cylinder, Pos, Sphere
    s = Box(60, 60, 20)
    for x in range(-2, 3):
        for y in range(-2, 3):
            s = s - Pos(x * 10, y * 10, 0) * Cylinder(3, 30)
    s = s + Pos(0, 0, 30) * Sphere(20)
    t0 = time.perf_counter()
    m = tessellate(s, 0.01)
    dt = time.perf_counter() - t0
    t0 = time.perf_counter()
    m2 = tessellate(s, 0.01)  # already meshed: only the extraction runs
    dt2 = time.perf_counter() - t0
    print(f"\nmesh {m.nt} triangles: first {dt * 1000:.0f} ms, again {dt2 * 1000:.0f} ms")
    assert m2.nt == m.nt > 20000
    assert dt2 < 0.5


def test_many_small_parts_are_cheap():
    """No file per part: 50 distinct parts mesh well inside render's 2 s, whatever the disk is doing."""
    from build123d import Box, Cylinder, Pos
    parts = [Box(10 + i, 8, 4) - Pos(2, 0, 0) * Cylinder(1 + i / 50, 10) for i in range(50)]
    t0 = time.perf_counter()
    ms = [tessellate(p) for p in parts]
    dt = time.perf_counter() - t0
    print(f"\n50 parts meshed in {dt * 1000:.0f} ms")
    assert all(m.faces == 7 and m.nt > 0 for m in ms)
    assert dt < 1.0


def test_tolerance_is_what_was_asked_whatever_came_before():
    from build123d import Sphere
    s = Sphere(20)
    coarse = tessellate(s, 0.1).nt
    fine = tessellate(s, 0.01).nt
    assert fine > 2 * coarse
    assert tessellate(s, 0.1).nt == coarse  # not the finer mesh an earlier caller left on the shape


def test_damaged_asm1_is_a_value_error(plate):
    b = tessellate(plate).to_bytes()
    for bad in (b[:-4], b[:6], b[:8] + b"{not json" + b[17:], b"ASM1" + b"\xff" * 4 + b[8:], b + b"\0\0\0\0"):
        with pytest.raises(ValueError):
            Mesh.from_bytes(bad)
    m = Mesh.from_bytes(b)
    t = m.triangles.copy()
    t[0, 0] = m.nv
    with pytest.raises(ValueError, match="past the end"):
        Mesh.from_bytes(Mesh(m.positions, m.normals, t, m.tri_face, m.segments, m.seg_edge, m.faces, m.edges).to_bytes())


def test_edges_and_wires_mesh_as_lines_only():
    from build123d import Box, Compound, Edge, Wire
    m = tessellate(Wire.make_circle(5))
    assert (m.nt, m.faces, m.edges) == (0, 0, 1) and m.ns > 8
    assert Mesh.from_bytes(m.to_bytes()).ns == m.ns
    m = tessellate(Compound([Box(1, 1, 1), Edge.make_line((0, 0, 0), (10, 0, 0))]))
    assert (m.faces, m.edges) == (6, 13) and m.bbox[3] == pytest.approx(10)
    assert tessellate(Compound([])).nt == 0


def test_random_solids_mesh_closed_and_outward_property():
    """Random blocks, bores and balls: the mesh's divergence volume matches the kernel's, every face
    has triangles, and moving the mesh equals meshing the moved shape."""
    from build123d import Box, Cylinder, Pos, Rot, Sphere
    rng = np.random.default_rng(11)
    for _ in range(8):
        a, b, c = rng.uniform(5, 30, 3)
        s = Box(a, b, c) - Pos(*rng.uniform(-a / 4, a / 4, 2), 0) * Cylinder(min(a, b) / 6, 2 * c)
        s = s + Pos(0, 0, c / 2) * Sphere(min(a, b, c) / 3)
        m = tessellate(s, 0.05)
        assert mesh_volume(m) == pytest.approx(s.volume, rel=5e-3)
        assert set(np.unique(m.tri_face)) == set(range(m.faces))
        f = F.mul(F.translate(*rng.uniform(-50, 50, 3)), F.rot_z(rng.uniform(0, 360)), F.rot_x(rng.uniform(0, 360)))
        moved = tessellate(s.moved(F.to_location(f)), 0.05)
        assert m.transformed(f).bbox == pytest.approx(moved.bbox, abs=0.06)
        assert mesh_volume(m.transformed(f)) == pytest.approx(mesh_volume(m), rel=1e-5)


def test_asm1_round_trip_property():
    """Random meshes of every size, empty ones too, come back from ASM1 bit for bit."""
    rng = np.random.default_rng(5)
    for nv, nt, ns in [(0, 0, 0), (3, 1, 0), (0, 0, 4), (50, 80, 7), (1000, 1990, 300)]:
        m = Mesh(rng.normal(size=(nv, 3)), rng.normal(size=(nv, 3)), rng.integers(0, max(nv, 1), (nt, 3)) if nv else None,
                 rng.integers(0, 9, nt), rng.normal(size=(ns, 6)), rng.integers(0, 5, ns), faces=9, edges=5)
        b = m.to_bytes()
        assert len(b) % 4 == 0
        r = Mesh.from_bytes(b)
        for k in ("positions", "normals", "triangles", "tri_face", "segments", "seg_edge"):
            assert np.array_equal(getattr(r, k), getattr(m, k)), k
        assert (r.faces, r.edges) == (9, 5)
