"""Iterative solve of the FEA stiffness system: preconditioned conjugate gradients
(scipy.sparse.linalg.cg) above a size threshold, the direct sparse LU below it.

The stiffness matrix is symmetric positive definite once the fixed rows are removed, so CG applies
(Hestenes and Stiefel 1952). `factor(A)` returns an object with `.solve(b)`, the same shape as
`fea._lu(A)`, so the caller can swap one for the other.

Preconditioner: given the quadratic basis and the free unknowns, a two-level p-multigrid cycle
(damped Jacobi smoothing on the quadratic system, an exact LU solve of the linear one on the same
mesh's corners, Galerkin coarse matrix P^T A P); without them, Jacobi alone. On the parking_drone
frame Jacobi alone took 8,690 to 15,286 iterations and lost to LU at every size; the two-level cycle
took 181 down to 44 and wins above about 60,000 unknowns (docs/review/speed.md)."""
import numpy as np

THRESHOLD = 60_000  # unknowns, about 11,000 tetrahedra: where two-level CG overtakes LU in time on the
# parking_drone frame (measured 2026-12-12, docs/review/speed.md); it uses far less memory at every size
MAX_ITERS = 1000  # two-level cycles before falling back to LU: five times the most measured (181)


def p1_prolongation(basis, free):
    """Interpolation from the linear (corner) unknowns to the quadratic ones, rows restricted to `free`
    and columns to the free corner unknowns: a corner keeps its value, an edge's midpoint takes the
    mean of its two ends (Lagrange P2 on tetrahedra, scikit-fem `ElementVector(ElementTetP2())`)."""
    import scipy.sparse as sp
    nd, ed, edges = basis.nodal_dofs, basis.edge_dofs, basis.mesh.edges  # (3, nv), (3, ne), (2, ne)
    nv = nd.shape[1]
    col_v = 3 * np.arange(nv)[None, :] + np.arange(3)[:, None]  # coarse unknown of each corner component
    rows = [nd.ravel(), ed.ravel(), ed.ravel()]
    cols = [col_v.ravel(), (3 * edges[0][None, :] + np.arange(3)[:, None]).ravel(),
            (3 * edges[1][None, :] + np.arange(3)[:, None]).ravel()]
    vals = [np.ones(nd.size), np.full(ed.size, 0.5), np.full(ed.size, 0.5)]
    P = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(basis.N, 3 * nv))
    keep = np.zeros(basis.N, bool)
    keep[free] = True
    return P[free][:, np.flatnonzero(keep[nd.T.ravel()])].tocsc()


class _CG:
    def __init__(self, A, rtol, P=None, sweeps: int = 2):
        from scipy.sparse.linalg import LinearOperator
        self.A = A.tocsr()
        d = self.A.diagonal()
        inv = 1.0 / np.where(d != 0, d, 1.0)
        self.rtol = rtol
        self.iters = 0
        self.fell_back = False
        self.maxiter = 20 * self.A.shape[0]
        if P is not None and P.shape[1] == 0:  # every corner held: no coarse level, Jacobi alone
            P = None
        self.two_level = P is not None
        if P is None:
            self.M = LinearOperator(self.A.shape, matvec=lambda x: inv * x, dtype=float)
            return
        from anyshape.sim.fea import _lu
        A = self.A
        coarse = _lu((P.T @ A @ P).tocsc())
        # damping 1/lambda_max(D^-1 A), lambda_max from 12 power steps (an underestimate, so the
        # factor stays under the 2/lambda_max that keeps the smoother, and the cycle, positive)
        v = np.random.default_rng(0).standard_normal(A.shape[0])
        lam = 1.0
        for _ in range(12):
            w = inv * (A @ v)
            lam = float(np.linalg.norm(w) / np.linalg.norm(v))
            v = w / np.linalg.norm(w)
        om = inv * (1.0 / (1.1 * lam))

        def cycle(r):  # symmetric: the same Jacobi sweeps before and after the coarse correction
            x = om * r
            for _ in range(sweeps - 1):
                x += om * (r - A @ x)
            x += P @ coarse.solve(P.T @ (r - A @ x))
            for _ in range(sweeps):
                x += om * (r - A @ x)
            return x
        self.M = LinearOperator(A.shape, matvec=cycle, dtype=float)
        self.maxiter = MAX_ITERS

    def solve(self, b):
        from scipy.sparse.linalg import cg

        def count(_):
            self.iters += 1
        x, info = cg(self.A, b, rtol=self.rtol, atol=0.0, maxiter=self.maxiter, M=self.M, callback=count)
        if info == 0:
            return x
        if self.two_level:  # the two-level cycle stalled: the direct solve still answers, slower
            from anyshape.sim.fea import _lu
            self.fell_back = True
            return _lu(self.A).solve(b)
        raise RuntimeError(f"itersolve: conjugate gradient did not converge in {self.maxiter} iterations (info {info})")


def factor(A, threshold: int | None = None, rtol: float = 1e-8, *, basis=None, free=None):
    """Direct LU at or below `threshold` unknowns (default `THRESHOLD`), preconditioned CG above it:
    two-level with `basis` and `free` (the quadratic basis and the unknowns `A` keeps), Jacobi without."""
    if A.shape[0] <= (THRESHOLD if threshold is None else threshold):
        from anyshape.sim.fea import _lu
        return _lu(A)
    return _CG(A, rtol, None if basis is None else p1_prolongation(basis, free))


def solve(A, b, threshold: int | None = None, rtol: float = 1e-8):
    return factor(A, threshold, rtol).solve(b)
