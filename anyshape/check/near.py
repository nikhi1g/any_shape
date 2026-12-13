"""The distance between two tessellations: what the pinch sweep reads where the exact distance
would take seconds a pose.

`geo._dist` tries every face and edge of one shape against every one of the other whose boxes
overlap: a 223 face gear inside the box of a 57 face body took 23 s a call (measured,
docs/review/speed.md). Here the two meshes are compared instead. The triangles that can hold the
nearest pair come from a tree of the finer mesh's centroids, and the distance between two
triangles is exact, so the answer is the distance between the two tessellations: within their
chord tolerances (0.1 mm each, `core.mesh.tessellate`) of the true one. It is the surfaces'
distance: a part wholly inside another's solid reads the gap to its wall, where the exact
distance reads 0.
"""
from __future__ import annotations

from itertools import chain

import numpy as np

FINE = 8.0  # mm: longer triangles are halved, so a centroid stands for its triangle to within 5.4 mm
MOST = 1_000_000  # triangles of one part: halving stops here, and the search only slows
RUN = 64  # triangles that stand in for each other in the first, coarse search
BLOCK = 1024  # triangles of one part searched at once, nearest first
PAIRS = 4096  # pairs of triangles measured at once, nearest boxes first
SLACK = 0.01  # mm: a pair that could only better the answer by less is not measured


class Tris:
    """A leaf's triangles in its own frame, no longer than `FINE` or a hundredth of the part's
    diagonal, with what the search looks up: each one's box, centroid and reach about its centroid, a
    tree of the centroids, and runs of `RUN` neighbours with the ball that holds each run."""

    def __init__(self, positions, triangles):
        t = np.asarray(positions, float)[np.asarray(triangles, np.int64)]  # n x 3 x 3
        if len(t):
            from scipy.spatial import cKDTree
            self.lo, self.hi = t.min(axis=(0, 1)), t.max(axis=(0, 1))
            self.mid = (self.lo + self.hi) / 2
            self.rad = float(np.linalg.norm(t - self.mid, axis=2).max())
            t = _halved(t, max(FINE, float(np.linalg.norm(self.hi - self.lo)) / 100))
            self.tlo, self.thi = t.min(axis=1), t.max(axis=1)
            self.c = t.mean(axis=1)
            self.r = np.linalg.norm(t - self.c[:, None], axis=2).max(axis=1)
            self.rmax = float(self.r.max())
            self.tree = cKDTree(self.c)
            # the tree keeps neighbours together, so runs of its order are compact
            self.run = np.empty(len(t), np.int64)
            self.run[self.tree.indices] = np.arange(len(t)) // RUN
            self.gc = np.stack([np.bincount(self.run, self.c[:, i]) for i in range(3)], axis=1) / np.bincount(self.run)[:, None]
            self.gr = np.zeros(len(self.gc))
            np.maximum.at(self.gr, self.run, np.linalg.norm(self.c - self.gc[self.run], axis=1) + self.r)
        self.t = t


def _halved(t, longest: float):
    """The triangles, each cut at the middle of its longest edge until none is over `longest`."""
    done, n = [], 0
    while len(t):
        e = np.linalg.norm(np.roll(t, -1, axis=1) - t, axis=2)  # edge i runs from corner i to i + 1
        k = e.argmax(axis=1)
        big = e[np.arange(len(t)), k] > longest
        if n + len(t) + int(big.sum()) > MOST:
            big[:] = False
        done.append(t[~big])
        n += len(done[-1])
        t, k = t[big], k[big]
        i = np.arange(len(t))
        a, b, c = t[i, k], t[i, (k + 1) % 3], t[i, (k + 2) % 3]
        m = (a + b) / 2
        t = np.concatenate([np.stack([a, m, c], axis=1), np.stack([m, b, c], axis=1)])
    return np.concatenate(done)


def gap(a: Tris, wa, b: Tris, wb, reach: float) -> float:
    """Distance in mm between two placed meshes, to within `SLACK`: 0 where they cross, `reach`
    where it is more."""
    if not len(a.t) or not len(b.t):
        return reach
    if len(a.t) < len(b.t):  # the finer mesh's tree is searched
        a, wa, b, wb = b, wb, a, wa
    x = np.linalg.inv(np.asarray(wa, float)) @ np.asarray(wb, float)  # b in a's frame
    rot, off = x[:3, :3].T, x[:3, 3]
    # all of b first, as one ball: where no centroid of a is within `reach` of it, nothing is
    far = reach + b.rad + a.rmax
    if a.tree.query(b.mid @ rot + off, distance_upper_bound=far)[0] > far:
        return reach
    # then whole runs of b: one not within `reach` of a's box, nor of any centroid of a, is out
    g, far = b.gc @ rot + off, (reach + b.gr)[:, None]
    live = ((g >= a.lo - far) & (g <= a.hi + far)).all(axis=1)
    if live.any():
        dg = a.tree.query(g[live], distance_upper_bound=reach + float(b.gr.max()) + a.rmax)[0]
        live[live] = dg <= far[live, 0] + a.rmax
    on = np.nonzero(live[b.run])[0]
    if not len(on):
        return reach
    qc, qr = b.c[on] @ rot + off, b.r[on]
    # two centroids are no nearer than the distance: a few of them first, so the search for the
    # rest stops at what those found
    few = a.tree.query(qc[::max(1, len(on) // 2000)], distance_upper_bound=reach + a.rmax + b.rmax)[0]
    dn = a.tree.query(qc, distance_upper_bound=min(reach, float(few.min())) + a.rmax + b.rmax)[0]
    best = min(reach, float(dn.min()))
    order = np.argsort(dn)  # nearest first: `best` settles in the first block
    for s in range(0, len(order), BLOCK):
        # a pair within `best` has its centroids within it and both reaches of each other
        k = order[s:s + BLOCK]
        k = k[dn[k] <= best - SLACK + qr[k] + a.rmax]
        if not len(k):
            if dn[order[s]] > best + b.rmax + a.rmax:
                break
            continue
        hits = a.tree.query_ball_point(qc[k], best + qr[k] + a.rmax)
        n = np.fromiter(map(len, hits), np.int64, len(hits))
        ii = np.fromiter(chain.from_iterable(hits), np.int64, int(n.sum()))
        jj = np.repeat(np.arange(len(k)), n)
        qt = b.t[on[k]] @ rot + off
        # no pair is nearer than its two boxes are
        low = np.linalg.norm(np.maximum(0.0, np.maximum(a.tlo[ii] - qt.max(axis=1)[jj], qt.min(axis=1)[jj] - a.thi[ii])), axis=1)
        c = np.nonzero(low <= best - SLACK)[0]
        c = c[np.argsort(low[c])]
        for u in range(0, len(c), PAIRS):
            m = c[u:u + PAIRS]
            m = m[low[m] <= best - SLACK]
            if not len(m):
                break
            best = min(best, float(_tri_tri(a.t[ii[m]], qt[jj[m]]).min()))
    return best


def _dot(a, b):
    return np.einsum("ij,ij->i", a, b)


def _normal(t):
    """Unit normal of each triangle; zero for a sliver, which has none."""
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    return n / np.where(ln > 0, ln, np.inf)


def _inside(p, t):
    """Whether each point, dropped onto its triangle's plane, lands in the triangle."""
    e0, e1, w = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0], p - t[:, 0]
    d00, d01, d11, d20, d21 = _dot(e0, e0), _dot(e0, e1), _dot(e1, e1), _dot(w, e0), _dot(w, e1)
    den = d00 * d11 - d01 * d01
    ok = den > 1e-12 * d00 * d11  # a sliver has no inside
    den = np.where(ok, den, 1.0)
    u, v = (d11 * d20 - d01 * d21) / den, (d00 * d21 - d01 * d20) / den
    return ok & (u >= 0) & (v >= 0) & (u + v <= 1)


def _seg_seg(p1, q1, p2, q2):
    """Distance between segments p1 q1 [n] and p2 q2 [n] (Ericson, Real-Time Collision Detection,
    2005, section 5.1.9)."""
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a, e, b, c, f = _dot(d1, d1), _dot(d2, d2), _dot(d1, d2), _dot(d1, r), _dot(d2, r)
    den = a * e - b * b
    a1, e1 = np.where(a > 0, a, 1.0), np.where(e > 0, e, 1.0)
    s = np.where(den > 1e-12 * a * e, np.clip((b * f - c * e) / np.where(den > 0, den, 1.0), 0.0, 1.0), 0.0)
    t = (b * s + f) / e1
    s = np.where(t < 0, np.clip(-c / a1, 0.0, 1.0), np.where(t > 1, np.clip((b - c) / a1, 0.0, 1.0), s))
    t = np.clip(t, 0.0, 1.0)
    return np.linalg.norm(r + s[:, None] * d1 - t[:, None] * d2, axis=1)


def _tri_tri(a, b):
    """Distance between triangles a[n] and b[n], 0 where they cross: the least of edge against
    edge and a corner over the other's face, and 0 where an edge passes through it."""
    d = np.full(len(a), np.inf)
    for i in range(3):
        for j in range(3):
            d = np.minimum(d, _seg_seg(a[:, i], a[:, (i + 1) % 3], b[:, j], b[:, (j + 1) % 3]))
    for s, t in ((a, b), (b, a)):
        nrm = _normal(t)
        h = [_dot(s[:, i] - t[:, 0], nrm) for i in range(3)]  # each corner's height over t's plane
        for i in range(3):
            d = np.where(_inside(s[:, i], t), np.minimum(d, np.abs(h[i])), d)
            j = (i + 1) % 3
            through = h[i] * h[j] < 0
            w = h[i] / np.where(through, h[i] - h[j], 1.0)
            d = np.where(through & _inside(s[:, i] + w[:, None] * (s[:, j] - s[:, i]), t), 0.0, d)
    return d
