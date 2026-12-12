"""fab.mesh: is the STL and 3MF mesh of a part printable as written? Faults made on purpose."""
from __future__ import annotations

import numpy as np
import pytest

from anyshape.fab import mesh

# A 10 mm cube: 8 corners, 12 triangles wound counter-clockwise seen from outside.
CUBE_V = np.array([[x, y, z] for x in (0, 10) for y in (0, 10) for z in (0, 10)], float)
CUBE_F = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
                   [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])


def codes(r):
    return [c for c, _ in r["faults"]]


def sphere(n=3, r=10.0):
    """An icosphere: 20 x 4^n triangles."""
    t = (1 + 5 ** 0.5) / 2
    V = [(-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0), (0, -1, t), (0, 1, t), (0, -1, -t), (0, 1, -t),
         (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1)]
    F = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6),
         (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10),
         (8, 6, 7), (9, 8, 1)]
    V = [np.array(v, float) / np.linalg.norm(v) for v in V]
    for _ in range(n):
        mid, G = {}, []

        def m(a, b):
            k = (min(a, b), max(a, b))
            if k not in mid:
                p = V[a] + V[b]
                V.append(p / np.linalg.norm(p))
                mid[k] = len(V) - 1
            return mid[k]
        for a, b, c in F:
            ab, bc, ca = m(a, b), m(b, c), m(c, a)
            G += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        F = G
    return np.array(V) * r, np.array(F)


def open_box():
    """The cube with one triangle left out: a mesh open on purpose."""
    return CUBE_V, CUBE_F[1:]


def test_cube_is_sound_with_count_and_volume():
    r = mesh.soundness(CUBE_V, CUBE_F, exact=1000.0, tolerance=0.01)
    assert codes(r) == [] and r["triangles"] == 12 and r["bodies"] == 1 and r["voids"] == 0
    assert r["volume"] == pytest.approx(1000.0) and r["deviation"] == pytest.approx(0.0, abs=1e-12)
    assert r["bound"] == pytest.approx(2 * 600 * 0.01 / 1000)  # area x tolerance, twice
    assert r["manifold3d"] in (True, None)


def test_open_mesh_names_the_gap():
    r = mesh.soundness(*open_box())
    assert codes(r) == ["mesh.open"] and r["open"] == 3
    assert r["manifold3d"] in (False, None)
    text = mesh.describe(r)
    assert text.startswith("the mesh is open: 3 edges have one triangle, first at [") and "—" not in text


def test_flipped_triangle_and_inside_out():
    F = CUBE_F.copy()
    F[0] = F[0][::-1]
    assert codes(mesh.soundness(CUBE_V, F)) == ["mesh.winding"]
    r = mesh.soundness(CUBE_V, CUBE_F[:, ::-1])
    assert codes(r) == ["mesh.inside_out"] and r["volume"] == pytest.approx(-1000.0)


def test_one_body_unless_stated():
    V = np.vstack([CUBE_V, CUBE_V + 20])
    F = np.vstack([CUBE_F, CUBE_F + 8])
    assert codes(mesh.soundness(V, F)) == ["mesh.shells"]
    assert codes(mesh.soundness(V, F, shells=2)) == []
    assert codes(mesh.soundness(V, F, shells=None)) == []


def test_sealed_void_is_not_a_body():
    inner = (CUBE_V - 5) * 0.4 + 5  # a 4 mm cavity in the middle, wound inward
    r = mesh.soundness(np.vstack([CUBE_V, inner]), np.vstack([CUBE_F, CUBE_F[:, ::-1] + 8]), exact=1000 - 64)
    assert codes(r) == [] and (r["bodies"], r["voids"]) == (1, 1) and r["deviation"] == pytest.approx(0, abs=1e-12)


def test_overlapping_bodies_cross():
    V = np.vstack([CUBE_V, CUBE_V + 5])
    r = mesh.soundness(V, np.vstack([CUBE_F, CUBE_F + 8]), shells=2)
    assert codes(r) == ["mesh.crossing"] and r["crossing"] > 0


def test_poked_sphere_crosses_itself_in_one_body():
    V, F = sphere(3)
    assert codes(mesh.soundness(V, F)) == []
    V = V.copy()
    V[np.argmax(V[:, 2])] = [0, 0, -15]  # the north pole pushed out through the south
    r = mesh.soundness(V, F)
    assert codes(r) == ["mesh.crossing"] and r["bodies"] == 1


def test_no_false_crossings_on_slivers_and_fine_mesh():
    """Long thin triangles (a tessellated cylinder) next to small ones, and 20k triangles."""
    n = 300
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    ring = np.stack([5 * np.cos(a), 5 * np.sin(a)], 1)
    V = np.vstack([np.c_[ring, np.zeros(n)], np.c_[ring, np.full(n, 100.0)], [[0, 0, 0], [0, 0, 100]]])
    i, j = np.arange(n), (np.arange(n) + 1) % n
    F = np.vstack([np.c_[i, j, j + n], np.c_[i, j + n, i + n], np.c_[np.full(n, 2 * n), j, i],
                   np.c_[np.full(n, 2 * n + 1), i + n, j + n]])
    r = mesh.soundness(V, F, exact=np.pi * 25 * 100, tolerance=0.01)
    assert codes(r) == [] and r["deviation"] < 0
    V2, F2 = sphere(5)
    assert codes(mesh.soundness(V2, F2)) == [] and len(F2) == 20480


@pytest.mark.parametrize("seed", range(6))
def test_crossings_match_every_pair_tested(seed):
    """Random triangles of mixed sizes, some long slivers, some sharing corners, some in one plane:
    the grid finds exactly the pairs that testing every pair finds."""
    rng = np.random.default_rng(seed)
    n = 400
    V = rng.uniform(0, 50, (3 * n, 3))
    V[: 3 * n // 2] = V[: 3 * n // 2: 3].repeat(3, 0) + rng.normal(0, 2, (3 * n // 2, 3))  # small ones
    V[-60:, 2] = 25.0  # twenty triangles in the plane z = 25
    F = np.arange(3 * n).reshape(-1, 3)
    F[1::7, 0] = F[0::7, 0][: len(F[1::7])]  # some share a corner with a neighbour
    got = {tuple(sorted(p)) for p in mesh.crossings(V, F).tolist()}
    a, b = np.triu_indices(len(F), 1)
    a, b = a[~(F[a][:, :, None] == F[b][:, None, :]).any((1, 2))], b[~(F[a][:, :, None] == F[b][:, None, :]).any((1, 2))]
    T = V[F]
    hit = np.zeros(len(a), bool)
    for x, y in ((a, b), (b, a)):
        for e in range(3):
            hit |= mesh._seg_tri(T[x][:, e], T[x][:, (e + 1) % 3], T[y][:, 0], T[y][:, 1], T[y][:, 2])
    want = {(int(i), int(j)) for i, j in zip(a[hit], b[hit])}
    assert got == want and len(want) > 10


def test_files_read_back_keep_the_fault(tmp_path):
    """The open fixture written as STL (corners repeated) and 3MF (indexed), checked from disk."""
    pytest.importorskip("trimesh")
    from anyshape.export import writers
    V, F = open_box()
    writers.stl(V.astype(np.float32), F, tmp_path / "open.stl", "open")
    writers.threemf(V.astype(np.float32), F, tmp_path / "open.3mf", "open")
    writers.stl(CUBE_V.astype(np.float32), CUBE_F, tmp_path / "cube.stl", "cube")
    for name in ("open.stl", "open.3mf"):
        assert codes(mesh.soundness(*mesh.read(tmp_path / name))) == ["mesh.open"], name
    r = mesh.soundness(*mesh.read(tmp_path / "cube.stl"))
    assert codes(r) == [] and r["triangles"] == 12


def test_unwelded_faces_are_open_until_welded():
    """Each side of the cube with its own corners, as the kernel meshes faces: open at every border."""
    V = CUBE_V[CUBE_F].reshape(-1, 3)
    F = np.arange(len(V)).reshape(-1, 3)
    F = np.vstack([F, [[0, 0, 1]]])  # and a triangle with two equal corners
    r = mesh.soundness(V, F[:-1])
    assert "mesh.open" in codes(r)
    V2, F2 = mesh.weld(V, F)
    assert len(V2) == 8 and len(F2) == 12 and codes(mesh.soundness(V2, F2)) == []


# -- through the kernel: the check and export --------------------------------------------
@pytest.fixture(scope="module")
def bd():
    return pytest.importorskip("build123d")


def test_check_names_part_and_fault(bd):
    from anyshape import check
    from anyshape.model import Design
    twins = bd.Compound([bd.Box(10, 10, 10), bd.Pos(5, 0, 0) * bd.Box(10, 10, 10)])  # not fused
    pair = bd.Compound([bd.Box(10, 10, 10), bd.Pos(30, 0, 0) * bd.Box(10, 10, 10)])
    d = Design.of({
        "ok": (bd.Box(20, 20, 10) - bd.Cylinder(4, 10), {"process": "fdm"}),
        "twins": (twins, {"process": "fdm"}),
        "pair": (pair, {"process": "fdm"}),
        "pair_meant": (pair, {"process": "fdm", "shape_key": "pair2", "meta": {"shells": 2}}),
    })
    assert check.REGISTRY["mesh"] == "anyshape.fab.mesh:mesh"
    f = check.run(d, "mesh")
    by = {(x.path, x.code): x for x in f}
    ok = by[("ok", "mesh.sound")]
    assert ok.severity == "info" and ok.unit == "triangles" and ok.value > 12
    assert "% from the exact solid" in ok.msg and "1 body" in ok.msg
    assert by[("twins", "mesh.crossing")].severity == "error" and "crosses itself" in by[("twins", "mesh.crossing")].msg
    assert "--force" in by[("twins", "mesh.crossing")].hint
    assert by[("pair", "mesh.shells")].severity == "error" and "2 bodies where 1 is meant" in by[("pair", "mesh.shells")].msg
    assert ("pair_meant", "mesh.sound") in by and not [x for x in f if x.path == "pair_meant" and x.severity == "error"]
    dev = float(ok.msg.split("volume ")[1].split(" %")[0])
    assert abs(dev) < 1.0  # percent: a 0.01 mm mesh of a 4 mm hole is close to the solid


def test_touching_bodies_and_a_short_volume(bd, monkeypatch):
    """Two cubes sharing a face, not fused: edges in four triangles. A mesh that holds less than
    area x tolerance allows of the solid: a warning with its numbers."""
    from anyshape.model import Design
    touching = bd.Compound([bd.Box(10, 10, 10), bd.Pos(10, 0, 0) * bd.Box(10, 10, 10)])
    d = Design.of({"touching": (touching, {"process": "fdm", "meta": {"shells": 2}}),
                   "short": (bd.Box(10, 10, 10), {"process": "fdm"})})
    real = mesh.soundness

    def short(V, F, exact=None, **kw):  # the solid said 5 % larger than the mesh holds
        return real(V, F, exact=exact * 1.05 if exact and len(F) == 12 else exact, **kw)
    monkeypatch.setattr(mesh, "soundness", short)
    mesh._MEMO.clear()
    f = {(x.path, x.code): x for x in mesh.mesh(d)}
    mesh._MEMO.clear()
    assert f[("touching", "mesh.nonmanifold")].severity == "error"
    w = f[("short", "mesh.volume")]
    assert w.severity == "warn" and w.unit == "%" and w.value == pytest.approx(-100 * 0.05 / 1.05, abs=1e-4)
    assert w.limit == pytest.approx(100 * 2 * 600 * 0.01 / 1050, abs=1e-4) and "area x tolerance" in w.msg


def test_export_refuses_a_broken_mesh_unless_forced(bd, tmp_path, monkeypatch):
    from anyshape.export import export, writers
    from anyshape.model import Design
    d = Design.of({"block": (bd.Box(20, 20, 10), {"process": "fdm"}),
                   "good": (bd.Box(5, 5, 5), {"process": "fdm"})})
    real = writers.triangles

    def leaky(shape, tol, ang):  # the deliberately open mesh: the block's first triangle dropped
        V, F = real(shape, tol, ang)
        return (V, F[1:]) if float(V[:, 0].max()) > 5 else (V, F)
    monkeypatch.setattr(writers, "triangles", leaky)
    mesh._MEMO.clear()
    out = tmp_path / "out"
    rows = export(d, "", ("stl", "3mf"), out)
    bad = [r for r in rows if "error" in r]
    assert {(r["path"], r["format"]) for r in bad} == {("block", "stl"), ("block", "3mf")}
    assert all(r["error"].startswith("the mesh is open: ") and "--force" in r["error"] for r in bad)
    assert not (out / "stl" / "design-block.stl").exists() and (out / "stl" / "design-good.stl").is_file()
    rows = export(d, "block", ("stl",), out, force=True)
    assert rows[0]["faults"] == ["mesh.open"] and (out / "stl" / "design-block.stl").is_file()
    assert mesh.soundness(*mesh.read(out / "stl" / "design-block.stl"))["faults"][0][0] == "mesh.open"
    mesh._MEMO.clear()


ASM = '''
from anyshape import Assembly, assembly, part


@part(material="PLA", process="fdm")
def twins():
    from build123d import Box, Compound, Pos
    return Compound([Box(10, 10, 10), Pos(5, 0, 0) * Box(10, 10, 10)])


@part(material="PLA", process="fdm")
def block():
    from build123d import Box
    return Box(10, 10, 10)


@assembly
def kit():
    a = Assembly()
    a.add("twins", twins())
    a.add("block", block())
    return a
'''


def test_export_verb_refuses_then_forces(make_project, run, bd):
    proj = make_project({"design.py": ASM}, name="kit", root="design:kit")
    code, out, err = run(proj, "export", "--stl")
    assert code == 1
    line = next(ln for ln in err if "twins" in ln)
    assert "twins stl: the mesh " in line and "crosses itself" in line and "--force" in line, err
    assert not (proj.out / "stl" / "kit-twins.stl").exists() and (proj.out / "stl" / "kit-block.stl").is_file()
    code, out, err = run(proj, "export", "--stl", "--force")
    assert code == 0, err
    assert (proj.out / "stl" / "kit-twins.stl").is_file()
