import numpy as np
import pytest
import scipy.sparse as sp

from anyshape.model import Design

STEEL = {"key": "test_steel", "modulus_mpa": 200000, "poisson": 0.3, "yield_mpa": 250, "density_g_cm3": 7.85}
L, B, H, F = 200.0, 20.0, 20.0, 1000.0


def _laplace(n):
    """A 3D seven-point Laplacian on an n^3 grid: symmetric positive definite, like a held stiffness matrix."""
    t = sp.diags([-1.0, 2.0, -1.0], [-1, 0, 1], shape=(n, n))
    eye = sp.identity(n)
    return (sp.kron(sp.kron(t, eye), eye) + sp.kron(sp.kron(eye, t), eye) + sp.kron(sp.kron(eye, eye), t)).tocsr()


def test_factor_picks_by_size_and_threshold_follows_the_module(monkeypatch):
    from anyshape.sim import itersolve
    A = _laplace(6)  # 216 unknowns
    assert not isinstance(itersolve.factor(A), itersolve._CG)  # under the threshold: direct
    assert isinstance(itersolve.factor(A, threshold=100), itersolve._CG)
    monkeypatch.setattr(itersolve, "THRESHOLD", 100)  # the default reads the module value at call time
    assert isinstance(itersolve.factor(A), itersolve._CG)


def test_cg_solves_to_its_tolerance_and_counts_iterations():
    from anyshape.sim import itersolve
    A = _laplace(12)
    b = np.random.default_rng(0).standard_normal(A.shape[0])
    f = itersolve.factor(A, threshold=0)
    x = f.solve(b)
    assert np.linalg.norm(A @ x - b) <= 1e-8 * np.linalg.norm(b) * 1.01
    assert 0 < f.iters < A.shape[0]
    xd = itersolve.factor(A, threshold=10 ** 9).solve(b)
    assert np.linalg.norm(x - xd) <= 1e-6 * np.linalg.norm(xd)  # error <= condition number x residual


def _block(n=4):
    """A held quadratic-tetrahedron elastic block (scikit-fem only, no geometry kernel)."""
    from skfem import Basis, ElementTetP2, ElementVector, MeshTet, asm, condense
    from skfem.models.elasticity import lame_parameters, linear_elasticity
    mesh = MeshTet.init_tensor(*(np.linspace(0, 1, n + 1),) * 3)
    basis = Basis(mesh, ElementVector(ElementTetP2()))
    K = asm(linear_elasticity(*lame_parameters(1.0, 0.3)), basis)
    f = np.zeros(basis.N)
    f[basis.nodal_dofs[2]] = -1.0
    A, b, _, free = condense(K, f, D=basis.get_dofs(lambda x: x[0] == 0.0).all())
    return basis, A, b, free


def test_prolongation_reproduces_linear_fields_exactly():
    from anyshape.sim import itersolve
    basis, _, _, _ = _block(3)
    P = itersolve.p1_prolongation(basis, np.arange(basis.N))  # nothing held: every column kept
    p = basis.mesh.p
    lin = lambda x: np.stack([1 + 2 * x[0], x[1] - x[2], 3 * x[0] + x[1]])  # noqa: E731
    coarse = lin(p).T.ravel()  # corner unknowns as 3 v + c
    fine = np.zeros(basis.N)
    fine[basis.nodal_dofs] = lin(p)
    mid = 0.5 * (p[:, basis.mesh.edges[0]] + p[:, basis.mesh.edges[1]])
    fine[basis.edge_dofs] = lin(mid)
    assert np.allclose(P @ coarse, fine)


def test_two_level_cg_matches_lu_in_few_iterations():
    from anyshape.sim import itersolve
    basis, A, b, free = _block(5)
    two = itersolve.factor(A, threshold=0, basis=basis, free=free)
    jac = itersolve.factor(A, threshold=0)
    x, xj = two.solve(b), jac.solve(b)
    xd = itersolve.factor(A, threshold=10 ** 9).solve(b)
    assert np.linalg.norm(x - xd) <= 1e-6 * np.linalg.norm(xd)
    assert two.iters < jac.iters / 4, (two.iters, jac.iters)


def test_a_stalled_two_level_solve_falls_back_to_lu_and_jacobi_says_so():
    from anyshape.sim import itersolve
    basis, A, b, free = _block(3)
    xd = itersolve.factor(A, threshold=10 ** 9).solve(b)
    two = itersolve.factor(A, threshold=0, basis=basis, free=free)
    two.maxiter = 1
    assert np.allclose(two.solve(b), xd) and two.fell_back
    jac = itersolve.factor(A, threshold=0)
    jac.maxiter = 1
    with pytest.raises(RuntimeError, match="did not converge in 1 iterations"):
        jac.solve(b)


def test_no_free_corner_means_jacobi_alone():
    import scipy.sparse as sp
    from anyshape.sim import itersolve
    A = _laplace(4)
    f = itersolve._CG(A, 1e-8, sp.csc_matrix((A.shape[0], 0)))
    assert not f.two_level and np.allclose(A @ f.solve(np.ones(64)), 1.0, atol=1e-6)


def test_cantilever_cg_matches_direct_within_one_percent(monkeypatch):
    from build123d import Box, Pos
    from anyshape.sim import fea, itersolve
    beam = Design.of({"beam": Pos(L / 2, 0, 0) * Box(L, B, H)})
    kw = dict(fixed="xmin", loads=[{"force": [0, 0, -F], "on": "xmax"}], material=STEEL)
    used = []
    real = itersolve.factor
    monkeypatch.setattr(itersolve, "factor", lambda A, *a, **k: used.append(real(A, *a, **k)) or used[-1])
    direct = fea.solve(beam, "beam", **kw)
    assert used and not isinstance(used[-1], itersolve._CG)  # fea solves through itersolve.factor
    monkeypatch.setattr(itersolve, "THRESHOLD", 0)
    cg = fea.solve(beam, "beam", **kw)
    assert isinstance(used[-1], itersolve._CG)
    assert cg["disp_peak_mm"] == pytest.approx(direct["disp_peak_mm"], rel=0.01)
    assert cg["stress_peak_mpa"] == pytest.approx(direct["stress_peak_mpa"], rel=0.01)


def test_two_materials_bonded_solve_the_same_by_cg(monkeypatch):
    # PETG bonded to 6061-T6 (a modulus ratio near 30): the per-element stiffness the coarse level
    # inherits through P^T A P still gives the direct answer
    from build123d import Box, Pos
    from anyshape.sim import fea, itersolve
    mixed = Design.of({"a": (Pos(50, 0, 0) * Box(100, 20, 20), {"material": "PETG"}),
                       "b": (Pos(150, 0, 0) * Box(100, 20, 20), {"material": "6061-T6"})})
    kw = dict(fixed="xmin", loads=[{"force": [0, 0, -50], "on": "xmax"}])
    direct = fea.solve(mixed, "", **kw)
    monkeypatch.setattr(itersolve, "THRESHOLD", 0)
    used, real = [], itersolve.factor
    monkeypatch.setattr(itersolve, "factor", lambda A, *a, **k: used.append(real(A, *a, **k)) or used[-1])
    cg = fea.solve(mixed, "", **kw)
    assert len(cg["parts"]) == 2 and used[-1].two_level and not used[-1].fell_back
    assert cg["disp_peak_mm"] == pytest.approx(direct["disp_peak_mm"], rel=1e-4)
    assert cg["stress_peak_mpa"] == pytest.approx(direct["stress_peak_mpa"], rel=1e-4)
