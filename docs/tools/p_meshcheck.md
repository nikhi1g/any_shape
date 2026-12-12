# Tools used by the mesh check (`anyshape/fab/mesh.py`)

Nothing installed. Two packages already in the project's `.venv` are used when present; versions and
licences read from the installed package metadata on 2026-12-12 (`importlib.metadata`).

| Package | Version | Licence | Used by |
|---|---|---|---|
| manifold3d | 4.0.0 | Apache-2.0 | `fab.mesh.soundness`: a second verdict on whether a mesh is a manifold (`mesh.rejected` when it refuses what the edge counts passed). Without it the verdict is `None` and the numpy tests still run. |
| trimesh | 5.2.4 | MIT | `fab.mesh.read`: an STL file read back as written. Its 3MF reader needs networkx, which is not installed, so 3MF is read with the standard library. |

Edge counts, winding, bodies, the self-intersection test (a uniform grid, then Moller and Trumbore's
segment test, 1997) and the volume against the exact solid are numpy and scipy.
