# Tools and their licences

Everything Any Shape runs on, in one place. Versions and licences of the Python packages were read
from the installed package metadata in the project's `.venv` on 2026-12-12
(`importlib.metadata`); the dependency list itself is `pyproject.toml`.

## Python packages (`pyproject.toml`)

| Package | Version | Licence | Used for |
|---|---|---|---|
| build123d | 0.14.0 | Apache-2.0 | the geometry kernel's Python API: every part |
| cadquery-ocp-novtk (via build123d) | 8.0.1.1.0 | Apache-2.0; wraps Open CASCADE Technology, LGPL-2.1 with an exception (https://dev.opencascade.org/resources/licensing) | the B-rep kernel |
| vtk | 9.3.1 | BSD | offscreen pictures (`render`) |
| numpy | 2.5.5 | BSD-3-Clause and others (package metadata) | arrays |
| scipy | 1.18.1 | BSD | rotations, optimisation: kinematics, dynamics, finite elements, fab geometry |
| pillow | 13.0.0 | MIT-CMU | images |
| reportlab | 5.1.3 | BSD | PDF drawings and the report |
| pypdf | 7.3.1 | BSD-3-Clause | one PDF from the report and its drawings |
| ezdxf | 1.4.5 | MIT | DXF drawings and flat patterns |
| mujoco | 4.1.0 | Apache-2.0 | rigid-body dynamics (`sim drive`, `drop`, `settle`, `motors`) |
| gmsh | 4.15.2 | GPL-2.0-or-later | tetrahedral meshes for finite elements (`sim fea`) |
| scikit-fem | 12.0.2 | BSD | finite element solver |
| pytest (`dev`) | 9.2.0 | MIT | tests |
| trimesh (`dev`) | 5.2.4 | MIT | tests read exported STL with it |

gmsh is GPL. It runs as a library inside the process; anyone who redistributes Any Shape with gmsh
bundled must meet the GPL. This was not reviewed by a lawyer.

## Per owner

Each owner records what it installed, vendored or calls on this machine:

| File | What |
|---|---|
| [bundle.md](bundle.md) | the interpreter copied into the app, and what builds it |
| [draw.md](draw.md) | DXF and PDF writers, the hidden-line projection |
| [fab.md](fab.md) | the slicer called by `anyshape print` when it is installed |
| [macos.md](macos.md) | the compiler and system frameworks of the native window |
| [report.md](report.md) | the PDF of the materials sheet |
| [view.md](view.md) | the WebGL library vendored for the window |

Not in a package and not installed by the project: the slicer (optional; `print` estimates without
it) and the command line developer tools that `macos/build.sh` needs.
