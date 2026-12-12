"""Print overhangs: downward faces of a part flatter than a limit from horizontal, the convention of
`fab.printing` overhang_deg (45 for FDM, 30 for resin) and of `fab.geo` stands, so a finding's faces
and its area agree.

Face ids are the ASM1 mesh ids (`anyshape.core.mesh`), so the window can light the faces a
finding names. Faces lying on the bed (lowest height along `up`) are support-free and skipped."""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from anyshape.core.mesh import Mesh, tessellate


def overhangs(part: Any, up=(0.0, 0.0, 1.0), limit_deg: float = 45.0, tol: float = 1e-6) -> dict:
    """{"faces": [face ids], "area": {id: mm2}, "total": mm2, "limit_deg": limit}."""
    m = part if isinstance(part, Mesh) else tessellate(part)
    u = np.asarray(up, float)
    u = u / np.linalg.norm(u)
    p = np.asarray(m.positions, float).reshape(-1, 3)
    t = np.asarray(m.triangles, int).reshape(-1, 3)
    f = np.asarray(m.tri_face, int)
    a, b, c = p[t[:, 0]], p[t[:, 1]], p[t[:, 2]]
    cr = np.cross(b - a, c - a)
    area = 0.5 * np.linalg.norm(cr, axis=1)
    n = cr / np.maximum(2 * area, 1e-300)[:, None]
    # Orient by the stored vertex normals in case winding is not outward.
    vn = np.asarray(m.normals, float).reshape(-1, 3)[t].sum(axis=1)
    flip = np.einsum("ij,ij->i", n, vn) < 0
    n[flip] *= -1
    h = p @ u
    bed = (np.abs(h[t] - h.min()) < max(tol, 1e-6 * (np.ptp(h) or 1))).all(axis=1)
    hit = (n @ u < -math.cos(math.radians(limit_deg)) - 1e-6) & ~bed & (area > 0)  # flatter than limit_deg
    out: dict = {}
    for fid, ar in zip(f[hit], area[hit]):
        out[int(fid)] = out.get(int(fid), 0.0) + float(ar)
    ids = sorted(out)
    return {"faces": ids, "area": {i: round(out[i], 3) for i in ids},
            "total": round(sum(out.values()), 3), "limit_deg": limit_deg}
