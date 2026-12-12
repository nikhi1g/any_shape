# Licences

This is a factual inventory, not legal advice.

What Any Shape runs on, the licence of each piece as read on this machine, whether it runs inside
the Any Shape process or as a separate program, and what that means for selling Any Shape as a paid,
closed application. The findings are written by hand from what was read on 2026-12-12. The tables
after them are written by `tools/licences` from the installed packages; run it after any change to
`pyproject.toml` (`tools/licences --check` fails when they are out of date).

In process means a Python package and the native libraries in its wheel are loaded into the same
program as Any Shape's own code, which is linking for the licences below. A separate program runs
as its own process and exchanges only files and a command line with Any Shape.

## Findings

### 1. gmsh: GPL, in process. It blocks a closed release of `sim fea` as the code is today.

- Licence: GPL-2.0-or-later, with an exception that only covers combining gmsh with Netgen, METIS,
  Open CASCADE and ParaView (read: `.venv/share/doc/gmsh/LICENSE.txt`). Its authors: "you cannot
  integrate this version of Gmsh (in full or in parts) in any closed-source software you plan to
  distribute (commercially or not)"; for that "you will need to obtain a commercial license"
  (https://gmsh.info, Licensing, read 2026-12-12).
- Today: `anyshape/sim/fea.py` runs `import gmsh`, which loads `libgmsh` into the Any Shape process,
  writes the part to a BREP file and meshes it there. `gmsh` is a runtime dependency in
  `pyproject.toml`, so every install pulls it in.
- Options:
  - Replace: Netgen meshes Open CASCADE shapes into tetrahedra and is LGPL-2.1
    (https://github.com/NGSolve/netgen/blob/master/LICENSE, read 2026-12-12), which a closed program
    may link dynamically under the conditions in finding 3.
  - Isolate: run the `gmsh` program on the BREP file `fea.py` already writes, and read the mesh file
    back, so the two share only files and a command line (Homebrew's gmsh 4.15.2 is on this Mac).
    Take `gmsh` out of the runtime dependencies; bundle the program only with its source and licence,
    or let the user install it, as `print` does with the slicer.
  - Buy: a commercial licence from the gmsh authors.
  - Comply: release Any Shape under the GPL, with its source.

### 2. Slicers: AGPL, separate programs. Fine as they are used.

- PrusaSlicer 2.9.8 is AGPL-3.0 (read: the About text in its `PrusaSlicer.pot`).
  `anyshape/fab/printing.py` runs it as its own process on an STL file and reads the G-code file
  back. The user installs it (setting `printer.slicer`); without it `print` reports an estimate.
  OrcaSlicer (AGPL-3.0, upstream) is only reported by `doctor`.
- Keep it so: never import slicer code into the process, and bundle a slicer only with its source
  and licence.

### 3. Open CASCADE in the kernel wheel: LGPL, in process, and its licence texts are missing.

- `cadquery-ocp-novtk` 8.0.1.1.0 declares Apache-2.0, which covers its Python wrapper. It ships 77
  native libraries: 51 of Open CASCADE Technology (LGPL-2.1 with the OCCT exception, upstream
  https://dev.opencascade.org/resources/licensing), FreeImage (GPL-2.0, GPL-3.0 or the FreeImage
  Public License, at the user's choice), LibRaw (LGPL-2.1 or CDDL-1.0), FreeType, OpenEXR, libtiff,
  libpng and others. The wheel carries no licence file for any of them.
- Today: every geometry verb loads them into the process, linked dynamically.
- Meaning: the LGPL lets a closed program link the library dynamically when the release carries the
  LGPL text and the library's source (or a written offer of it), lets the user replace the library
  with a modified one, and allows the reverse engineering needed to debug that. A signed app bundle
  must still let a user swap those libraries. For the dual licences, take the option without
  copyleft: the FreeImage Public License (still a file-level copyleft), CDDL-1.0 for LibRaw, the
  FreeType License.
- Options: comply as above, collecting the licence texts from the upstream projects by hand, since
  the wheel has none; or replace the kernel, which every geometry verb is built on.

### 4. Other copyleft inside wheels: notices to carry, nothing to change.

- scipy: `libgfortran` and `libgcc_s` are GPL-3.0-or-later with the GCC Runtime Library Exception,
  which lets programs under any licence use them; `libquadmath` is LGPL-2.1-or-later (read:
  `scipy-1.18.1.dist-info/LICENSE.txt`). Linked dynamically.
- MPL-2.0, which applies file by file: certifi (the certificate list requests uses, unchanged) and
  Eigen inside MuJoCo (read: `mujoco_core-4.1.0.dist-info/licenses/LICENSES_THIRD_PARTY.md`).
  Unmodified, they need their notice and a pointer to their source.
- The same MuJoCo file holds a GPL-3.0 text in its Glslang section. It covers glslang's old
  Bison-generated parser and carries the Bison exception; the section says Bison was removed and
  glslang's core is BSD-3-Clause.
- GL2PS in VTK (LGPL or the GL2PS licence) and FreeType in VTK and Pillow (FreeType License or
  GPL-2.0): take the option without copyleft and carry its notice.
- PyOpenGL ships Windows DLLs (freeglut, GLE) that a Mac never loads; a macOS release can leave out
  `OpenGL/DLLS/`.

### 5. Fonts

- Any Shape ships no font file. The window, the SVG drawings and the HTML report name system fonts,
  which the OS or the browser supplies.
- The PDF drawings and the report name Helvetica and Courier, standard PDF fonts that reportlab does
  not embed and writes without reading any font file (measured by `tools/licences`: its test PDF
  names them, holds no font program, and no font file was opened to write it).
- `render` draws labels with VTK's built-in "Arial" face. VTK's FreeType library holds four URW
  Gothic L programs (URW++ 1999, with an exception for embedding in documents) and eight Bitstream
  Charter and Courier 10 Pitch programs (a Bitstream 1990 notice, no licence text). URW Gothic L is
  the only sans-serif among them, so it is most likely the "Arial" face (estimate: VTK's call does
  not name the file). The glyphs become PNG pixels, so the pictures carry no font; shipping VTK
  ships the font programs. The 1999 URW fonts were released under the GPL with this exception
  (upstream, Ghostscript fonts, not read here). To be free of them, `render` can give VTK a
  permissive font file (`vtkTextProperty.SetFontFile`), such as DejaVu Sans from matplotlib.
- The stress picture (`sim fea`) draws with matplotlib's DejaVu Sans: the Bitstream Vera licence,
  with the DejaVu changes in the public domain (read: `matplotlib/mpl-data/fonts/ttf/LICENSE_DEJAVU`).
- Shipped inside packages and never used by Any Shape: reportlab's DarkGardenMK (GPL-2.0-or-later
  with a document exception, read: `reportlab/fonts/DarkGarden-copying.txt`), reportlab's Type 1
  programs with Adobe copyright notices and no licence text beside them, and MuJoCo studio's Font
  Awesome and Atkinson Hyperlegible. Writing the PDFs reads none of reportlab's font files
  (measured, above), so a release can likely leave out `reportlab/fonts/` (estimate: the drawing and
  report writers themselves were not run without it); otherwise it carries their notices.

### 6. Outside programs that no code runs

- `doctor` reports OrcaSlicer, `kicad-cli`, OpenSCAD and Blender, all GPL or AGPL; nothing else runs
  them. A verb that ever does should keep each one a separate program exchanging files, as with the
  slicer.
- Google Chrome (proprietary) runs only in the development script `anyshape/app/ui/view/dev/chrome.py`,
  for screenshots and window tests. `open` falls back to the user's default browser through the
  macOS `open` command.
- `open` compiles the native window on the user's Mac with `swiftc` from the Xcode command line
  tools; the app links AppKit and WebKit, which are part of macOS, and nothing of Apple's is bundled.
  `ps` and `open` are macOS programs.

### 7. Dependencies the code uses without declaring them

- `sim/fea.py` imports matplotlib, which `pyproject.toml` does not list; it is installed only
  because vtk requires it.
- `sim/mjcf.py` imports trimesh, a test dependency, inside a `try`: without it the collision shape
  falls back to the part's own hull.
- ipython and its 15 dependencies arrive only as build123d's requirements; Any Shape imports none
  of them.

### What every release carries

Every licence here, permissive ones included, requires its text and copyright notice to travel with
the copies: the licence files each wheel ships (listed below), upstream texts for the libraries in
wheels that ship none (`cadquery-ocp-novtk`), and three.js's `LICENSE` beside the vendored files.

## Tables

<!-- tools/licences: begin -->

Read 2026-12-12 from the project's `.venv` (Python 3.12.13).

### Python packages: `pyproject.toml` and what they pull in

Every one runs inside the Any Shape process when it is loaded. Bold: listed in `pyproject.toml`.

| Package | Version | Licence | Read from | Required by | Imported by Any Shape (`anyshape/`) | Kind |
|---|---|---|---|---|---|---|
| **build123d** | 0.14.0 | Apache-2.0 | License | pyproject | `app/daemon.py`, `bom/adhesive.py` and 24 more | permissive |
| **ezdxf** | 1.4.5 | MIT License | classifier | build123d, pyproject | `draw/writers.py`, `export/nest.py` | permissive |
| **gmsh** | 4.15.2 | GPLv2+ | License | pyproject | `sim/fea.py` | **strong copyleft** |
| **mujoco** | 4.1.0 | Apache-2.0 | License-Expression | pyproject | `sim/controller.py`, `sim/dynamics.py` and 1 more | permissive |
| **numpy** | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | License-Expression | build123d, contourpy, ezdxf, matplotlib, mujoco, mujoco-core, mujoco-studio, ocp-gordon, pyproject, scikit-fem, scipy, svgpathtools, threejs-materials | `check/safety.py`, `core/measure.py` and 22 more | permissive |
| **pillow** | 13.0.0 | MIT-CMU | License-Expression | matplotlib, pyproject, reportlab, threejs-materials | `render/__init__.py`, `render/engine.py` | permissive |
| **pypdf** | 7.3.1 | BSD-3-Clause | License-Expression | pyproject | `report/write.py` | permissive |
| **reportlab** | 5.1.3 | BSD License | classifier | pyproject | `draw/dl.py`, `draw/writers.py` and 1 more | permissive |
| **scikit-fem** | 12.0.2 | BSD License | classifier | pyproject | `sim/fea.py` | permissive |
| **scipy** | 1.18.1 | BSD License | classifier | build123d, ocp-gordon, pyproject, scikit-fem, svgpathtools | `direct/sketch_solve.py`, `fab/geo.py` and 5 more | permissive |
| **vtk** | 9.3.1 | BSD | License | pyproject | `render/__init__.py`, `render/engine.py` | permissive |
| anytree | 2.13.0 | Apache-2.0 | License-Expression | build123d | not directly | permissive |
| asttokens | 3.0.2 | Apache 2.0 | License | stack-data | not directly | permissive |
| bd_materials | 0.2.6 | Apache-2.0 | License-Expression | build123d | not directly | permissive |
| cadquery-ocp-novtk | 8.0.1.1.0 | Apache-2.0 | License | build123d | `bom/adhesive.py`, `check/clash.py` and 15 more | permissive |
| cadquery-ocp-proxy | 8.0.1.1.0 | Apache-2.0 | License | cadquery-ocp-novtk, ocp-gordon, ocpsvg | not directly | permissive |
| certifi | 2026.11.20 | MPL-2.0 | License | requests | not directly | **weak copyleft** |
| charset-normalizer | 3.5.3 | MIT | License | reportlab, requests | not directly | permissive |
| contourpy | 1.4.0 | BSD-3-Clause | License-Expression | matplotlib | not directly | permissive |
| cycler | 0.12.1 | BSD License | classifier | matplotlib | not directly | permissive |
| dataclasses-json | 0.6.7 | MIT | License | pygltflib | not directly | permissive |
| Deprecated | 3.0.1 | MIT | License-Expression | pygltflib | not directly | permissive |
| executing | 2.3.0 | MIT | License | stack-data | not directly | permissive |
| fonttools | 4.69.1 | MIT | License | build123d, ezdxf, matplotlib | not directly | permissive |
| glfw | 2.11.1 | MIT | License | mujoco | not directly | permissive |
| idna | 3.22 | BSD-3-Clause | License-Expression | requests | not directly | permissive |
| ipython | 9.19.1 | BSD-3-Clause | License-Expression | build123d | not directly | permissive |
| ipython_pygments_lexers | 1.2.0 | BSD-3-Clause | License-Expression | ipython | not directly | permissive |
| jedi | 0.20.2 | MIT | License | ipython | not directly | permissive |
| kiwisolver | 1.5.1 | BSD License | classifier | matplotlib | not directly | permissive |
| lib3mf | 2.5.0 | BSD License | classifier | build123d | not directly | permissive |
| marshmallow | 3.26.2 | MIT License | classifier | dataclasses-json | not directly | permissive |
| matplotlib | 3.11.2 | Python Software Foundation License | classifier | vtk | `sim/fea.py` | permissive |
| matplotlib-inline | 0.2.2 | BSD-3-Clause | License-Expression | ipython | not directly | permissive |
| mujoco-core | 4.1.0 | Apache-2.0 | License-Expression | mujoco, mujoco-studio | `sim/controller.py`, `sim/dynamics.py` and 1 more | permissive |
| mujoco-studio | 4.1.0 | Apache-2.0 | License-Expression | mujoco | `sim/controller.py`, `sim/dynamics.py` and 1 more | permissive |
| mujoco-studio-wasm | 4.1.0 | Apache-2.0 | License-Expression | mujoco-studio | not directly | permissive |
| mypy_extensions | 1.2.0 | MIT | License-Expression | typing-inspect | not directly | permissive |
| ocp_gordon | 0.3.1 | Apache-2.0 | License-Expression | build123d | not directly | permissive |
| ocpsvg | 0.7.0 | Apache-2.0 | text of LICENSE | build123d | not directly | permissive |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | License-Expression | marshmallow, matplotlib | not directly | permissive |
| parso | 0.8.8 | MIT | License | jedi | not directly | permissive |
| pexpect | 4.9.0 | ISC license | License | ipython | not directly | permissive |
| platformdirs | 4.14.10 | MIT | License-Expression | threejs-materials | not directly | permissive |
| prompt_toolkit | 3.0.53 | BSD License | classifier | ipython | not directly | permissive |
| psutil | 7.2.2 | BSD-3-Clause | License | ipython | not directly | permissive |
| ptyprocess | 0.7.0 | ISC License (ISCL) | classifier | pexpect | not directly | permissive |
| pure_eval | 0.2.4 | MIT | License | stack-data | not directly | permissive |
| pygltflib | 1.16.5 | MIT License | classifier | threejs-materials | not directly | permissive |
| Pygments | 2.21.0 | BSD-2-Clause | License-Expression | ipython, ipython-pygments-lexers | not directly | permissive |
| PyOpenGL | 3.1.10 | BSD License | classifier | mujoco | not directly | permissive |
| pyparsing | 3.3.3 | MIT | License-Expression | ezdxf, matplotlib | not directly | permissive |
| python-dateutil | 4.0.0 | BSD-3-Clause | License-Expression | matplotlib | not directly | permissive |
| requests | 2.34.2 | Apache-2.0 | License | build123d, threejs-materials | not directly | permissive |
| stack-data | 0.6.3 | MIT | License | ipython | not directly | permissive |
| svgelements | 1.9.6 | MIT | License | ocpsvg | not directly | permissive |
| svgpathtools | 1.8.0 | MIT | License | build123d | not directly | permissive |
| svgwrite | 1.4.3 | MIT License | License | svgpathtools | not directly | permissive |
| threejs-materials | 1.2.5 | Apache-2.0 | License-Expression | bd-materials, build123d | not directly | permissive |
| traitlets | 5.16.1 | BSD License | classifier | ipython, matplotlib-inline | not directly | permissive |
| trianglesolver | 1.2 | MIT | License | build123d | not directly | permissive |
| typing_extensions | 4.16.0 | PSF-2.0 | License-Expression | build123d, ezdxf, typing-inspect | not directly | permissive |
| typing-inspect | 0.9.0 | MIT | License | dataclasses-json | not directly | permissive |
| tzdata | 2026.6 | Apache-2.0 | License | python-dateutil | not directly | permissive |
| urllib3 | 2.8.0 | MIT | License-Expression | requests | not directly | permissive |
| wcwidth | 0.9.6 | MIT License | classifier | prompt-toolkit | not directly | permissive |
| webcolors | 24.8.0 | BSD-3-Clause | License | bd-materials, build123d | not directly | permissive |
| websockets | 17.4 | BSD-3-Clause | License-Expression | mujoco-studio | `app/ui/view/dev/chrome.py` | permissive |
| wrapt | 2.5.2 | BSD-2-Clause | License-Expression | deprecated | not directly | permissive |

### Python packages: tests only (`dev`), not part of a release

| Package | Version | Licence | Read from | Required by | Imported by Any Shape (`anyshape/`) | Kind |
|---|---|---|---|---|---|---|
| iniconfig | 2.3.1 | MIT | License-Expression | pytest | not directly | permissive |
| pluggy | 1.7.0 | MIT | License | pytest | not directly | permissive |
| pytest | 9.2.0 | MIT | License-Expression | pyproject | not directly | permissive |
| trimesh | 5.2.4 | MIT License | classifier | pyproject | `sim/mjcf.py` | permissive |

### Native libraries inside those wheels

Loaded into the Any Shape process with their package. A row per wheel that ships native libraries; copyleft libraries are named with their licence.

| Wheel | Native libraries | Licence files it ships | Copyleft texts in them |
|---|---|---|---|
| cadquery-ocp-novtk | 77 | **none** | none |
| glfw | 1 | LICENSE.txt | none |
| gmsh | 1 | LICENSE.txt | GPL in LICENSE.txt |
| lib3mf | 1 | LICENSE | none |
| mujoco-core | 4 | LICENSE, LICENSES_THIRD_PARTY.md | GPL in LICENSES_THIRD_PARTY.md (Glslang); MPL-2.0 in LICENSES_THIRD_PARTY.md (Eigen) |
| pillow | 18 | LICENSE | none |
| psutil | 1 | LICENSE | none |
| PyOpenGL | 12 (Windows DLLs, not loaded on a Mac) | freeglut_COPYING.txt, gle_COPYING, gle_COPYING.src | GPL in gle_COPYING |
| scipy | 3 | LICENSE.txt, LICENSE, LICENSE.md, LICENSE_DOP, COPYING_QHULL.txt | GPL in LICENSE.txt (GCC runtime library) |
| vtk | 208 | LICENSE | none |
| wcwidth | 1 | LICENSE | none |

| Wheel | Library | Licence | Read from | Kind |
|---|---|---|---|---|
| cadquery-ocp-novtk | Open CASCADE Technology (51 libraries, `libTKBO.8.0.1.dylib`) | LGPL-2.1 with the OCCT exception | upstream, not read here: https://dev.opencascade.org/resources/licensing | **weak copyleft** |
| cadquery-ocp-novtk | FreeImage (1 library, `libfreeimage.3.18.0.dylib`) | GPL-2.0, GPL-3.0 or FreeImage Public License 1.0, at the user's choice | upstream, not read here: https://freeimage.sourceforge.io/license.html | choice incl. copyleft |
| cadquery-ocp-novtk | FreeType (1 library, `libfreetype.6.dylib`) | FreeType License or GPL-2.0, at the user's choice | upstream, not read here: https://freetype.org/license.html | choice incl. copyleft |
| cadquery-ocp-novtk | LibRaw (1 library, `libraw.25.dylib`) | LGPL-2.1 or CDDL-1.0, at the user's choice | upstream, not read here: https://www.libraw.org/about | choice incl. copyleft |
| gmsh | Gmsh (1 library, `libgmsh.4.15.dylib`) | GPL-2.0-or-later with an exception for Netgen, METIS, OCCT, ParaView | read: `.venv/share/doc/gmsh/LICENSE.txt` | **strong copyleft** |
| pillow | FreeType (1 library, `libfreetype.6.dylib`) | FreeType License or GPL-2.0, at the user's choice | upstream, not read here: https://freetype.org/license.html | choice incl. copyleft |
| scipy | GCC runtime (2 libraries, `libgcc_s.1.1.dylib`) | GPL-3.0-or-later WITH GCC-exception-3.1 | read: `scipy-1.18.1.dist-info/LICENSE.txt` | copyleft, runtime exception |
| scipy | GCC libquadmath (1 library, `libquadmath.0.dylib`) | LGPL-2.1-or-later | read: `scipy-1.18.1.dist-info/LICENSE.txt` | **weak copyleft** |
| vtk | FreeType (1 library, `libvtkfreetype-9.3.dylib`) | FreeType License or GPL-2.0, at the user's choice | upstream, not read here: https://freetype.org/license.html | choice incl. copyleft |
| vtk | GL2PS (1 library, `libvtkgl2ps-9.3.dylib`) | LGPL-2.0-or-later or the GL2PS licence, at the user's choice | upstream, not read here: https://geuz.org/gl2ps/ | choice incl. copyleft |

### Outside programs

Separate programs, run as their own process; none is shipped with Any Shape.

| Program | Licence | Read from | On this Mac | What Any Shape does with it | Kind |
|---|---|---|---|---|---|
| `prusaslicer` | AGPL-3.0 | read: `/Applications/PrusaSlicer.app/Contents/Resources/localization/PrusaSlicer.pot` | yes | separate program: `fab/printing.py` runs it on an STL file and reads the G-code back (`print`) | **strong copyleft** |
| `orcaslicer` | AGPL-3.0 | upstream, not read here: https://github.com/SoftFever/OrcaSlicer/blob/main/LICENSE.txt | yes | none: `doctor` reports it, nothing runs it | **strong copyleft** |
| `gmsh` | GPL-2.0-or-later with an exception | read: `/opt/homebrew/Cellar/gmsh/4.15.2/share/doc/gmsh/LICENSE.txt` | yes | none as a program: `doctor` reports it; meshing runs in process (package `gmsh`) | **strong copyleft** |
| `swiftc` | Apache-2.0 (Swift); the command line tools under Apple's licence | upstream, not read here: https://www.swift.org/legal/license.html | yes | separate program: `commands/open.py` runs `macos/build.sh` on the user's Mac; the app links AppKit and WebKit from macOS | permissive |
| `chrome` | proprietary (Google Chrome Terms of Service) | upstream, not read here: https://www.google.com/chrome/terms/ | yes | separate program: `app/ui/view/dev/chrome.py`, screenshots and window tests in development | proprietary |
| `kicad-cli` | GPL-3.0-or-later | upstream, not read here: https://www.kicad.org/about/licenses/ | no | none: `doctor` reports it, nothing runs it | **strong copyleft** |
| `openscad` | GPL-2.0-or-later | upstream, not read here: https://github.com/openscad/openscad/blob/master/COPYING | yes | none: `doctor` reports it, nothing runs it | **strong copyleft** |
| `blender` | GPL-3.0-or-later | read: `/Applications/Blender.app/Contents/Resources/text/license/license.md` | yes | none: `doctor` reports it, nothing runs it | **strong copyleft** |

### Vendored files

Sent by the daemon to the window and run in its web page (WebKit, or the browser).

| File | Licence | Read from | Kind |
|---|---|---|---|
| `anyshape/app/ui/vendor/three/controls/OrbitControls.js` | MIT | no header; `anyshape/app/ui/vendor/three/LICENSE` | permissive |
| `anyshape/app/ui/vendor/three/controls/TransformControls.js` | MIT | no header; `anyshape/app/ui/vendor/three/LICENSE` | permissive |
| `anyshape/app/ui/vendor/three/three.core.js` | MIT | SPDX header of the file | permissive |
| `anyshape/app/ui/vendor/three/three.module.js` | MIT | SPDX header of the file | permissive |

### Fonts

Font files in Any Shape's own tree: none.

| Where | Fonts named | How they reach a person |
|---|---|---|
| window (`app/ui/core/theme.css`) | system stacks: -apple-system, Helvetica, Arial, ui-monospace, Menlo | named only; the OS or browser supplies them; nothing shipped |
| drawing SVG (`draw/writers.py`), wiring SVG (`elec/svg.py`) | Helvetica, Arial, sans-serif | named only; the viewer supplies them |
| drawing and report PDF (`draw/dl.py`, `report/write.py`) | Helvetica, Helvetica-Bold, Courier | standard PDF fonts named by reportlab; not embedded (measured: a test PDF names them and holds no /FontFile); font files read to write it: none |
| report HTML (`report/write.py`) | Helvetica Neue, Helvetica, Arial, Menlo | named only; the browser supplies them |
| pictures (`render/engine.py`) | VTK's built-in 'Arial' face | drawn into PNG pixels; the font program is inside VTK's library (below) |
| stress picture (`sim/fea.py`) | matplotlib's default, DejaVu Sans | drawn into PNG pixels; the font file ships with matplotlib |

Font programs that ship inside the Python packages, grouped by the notice the font itself carries:

| Package | Fonts | Where | Notice in the font | Licence files beside them |
|---|---|---|---|---|
| build123d | ReliefSingleLineClean-Regular.otf | `build123d/data/fonts/reliefsinglelineclean/` | This Font Software is licensed under the SIL Open Font License, Version 1.1. This license is available with a FAQ at: https://scripts.sil.org/OFL | none |
| matplotlib | STIXGeneral.ttf, STIXGeneralBol.ttf, STIXGeneralBolIta.ttf, STIXGeneralItalic.ttf and 13 more | `matplotlib/mpl-data/fonts/ttf/` | As a condition for receiving these fonts at no charge, each person downloading the fonts must agree to some simple license terms. The license is ... | LICENSE_DEJAVU, LICENSE_STIX |
| matplotlib | cmb10.ttf, cmex10.ttf, cmmi10.ttf, cmr10.ttf and 4 more | `matplotlib/mpl-data/fonts/ttf/` | Copyright (C) 1994, Basil K. Malyshev. All Rights Reserved.012BaKoMa Fonts Collection, Level-B. | LICENSE_DEJAVU, LICENSE_STIX |
| matplotlib | DejaVuSansMono-Bold.ttf, DejaVuSansMono-BoldOblique.ttf, DejaVuSansMono-Oblique.ttf, DejaVuSansMono.ttf and 5 more | `matplotlib/mpl-data/fonts/ttf/` | Fonts are (c) Bitstream (see below). DejaVu changes are in public domain. Bitstream Vera Fonts Copyright ------------------------------ Copyright (c) ... | LICENSE_DEJAVU, LICENSE_STIX |
| matplotlib | DejaVuSans-Bold.ttf, DejaVuSans-BoldOblique.ttf, DejaVuSans-Oblique.ttf, DejaVuSans.ttf and 1 more | `matplotlib/mpl-data/fonts/ttf/` | Fonts are (c) Bitstream (see below). DejaVu changes are in public domain. Glyphs imported from Arev fonts are (c) Tavmjung Bah (see below) Bitstream ... | LICENSE_DEJAVU, LICENSE_STIX |
| matplotlib | LastResortHE-Regular.ttf | `matplotlib/mpl-data/fonts/ttf/` | This Font Software is licensed under the SIL Open Font License, Version 1.1. This Font Software is distributed on an "AS IS" BASIS, WITHOUT ... | LICENSE_DEJAVU, LICENSE_STIX |
| mujoco-studio | fontawesome-webfont.ttf | `mujoco/studio/assets/` | Copyright Dave Gandy 2016. All rights reserved. | none |
| mujoco-studio | AtkinsonHyperlegibleMono-Regular.ttf, AtkinsonHyperlegibleNext[wght].ttf | `mujoco/studio/assets/` | This Font Software is licensed under the SIL Open Font License, Version 1.1. This license is available with a FAQ at: https://openfontlicense.org | none |
| reportlab | zd______.pfb | `reportlab/fonts/` | Copyright (c) 1985, 1987, 1988, 1989, 1997 Adobe Systems Incorporated. All Rights Reserved.ITC Zapf Dingbats is a registered trademark of ... | DarkGarden-copying-gpl.txt, DarkGarden-copying.txt, bitstream-vera-license.txt |
| reportlab | sy______.pfb | `reportlab/fonts/` | Copyright (c) 1985, 1987, 1989, 1990, 1997 Adobe Systems Incorporated. All rights reserved. | DarkGarden-copying-gpl.txt, DarkGarden-copying.txt, bitstream-vera-license.txt |
| reportlab | _eb_____.pfb, _ebi____.pfb, _ei_____.pfb, _er_____.pfb | `reportlab/fonts/` | Copyright (c) 1988, 1990, 1993, 1996, 1997, 1998, 1999 Adobe Systems Incorporated. All Rights Reserved.Times New Roman is a trademark of the Monotype ... | DarkGarden-copying-gpl.txt, DarkGarden-copying.txt, bitstream-vera-license.txt |
| reportlab | com_____.pfb, coo_____.pfb | `reportlab/fonts/` | Copyright (c) 1989, 1990, 1991, 1992, 1993, 1996, 1997, 1998 Adobe Systems Incorporated. All Rights Reserved. | DarkGarden-copying-gpl.txt, DarkGarden-copying.txt, bitstream-vera-license.txt |
| reportlab | cob_____.pfb, cobo____.pfb | `reportlab/fonts/` | Copyright (c) 1989, 1990, 1991, 1993, 1996, 1997, 1998 Adobe Systems Incorporated. All Rights Reserved. | DarkGarden-copying-gpl.txt, DarkGarden-copying.txt, bitstream-vera-license.txt |
| reportlab | _a______.pfb, _abi____.pfb, _ai_____.pfb | `reportlab/fonts/` | Copyright (c) 1991, 1993, 1996, 1997, 1998, 1999 Adobe Systems Incorporated. All Rights Reserved.Arial is a trademark of The Monotype Corporation, ... | DarkGarden-copying-gpl.txt, DarkGarden-copying.txt, bitstream-vera-license.txt |
| reportlab | _ab_____.pfb | `reportlab/fonts/` | Copyright (c) 1991, 1993, 1996, 1997, 1998, 1999 Adobe Systems Incorporated. All Rights Reserved.Arial is a trademark of The Monotype Corporation. ... | DarkGarden-copying-gpl.txt, DarkGarden-copying.txt, bitstream-vera-license.txt |
| reportlab | zy______.pfb | `reportlab/fonts/` | Copyright (c) 1992, 1993, 1994, 1999 Adobe Systems Incorporated. All Rights Reserved. | DarkGarden-copying-gpl.txt, DarkGarden-copying.txt, bitstream-vera-license.txt |
| reportlab | zx______.pfb | `reportlab/fonts/` | Copyright (c) 1993, 1994, 1999 Adobe Systems Incorporated. All Rights Reserved. | DarkGarden-copying-gpl.txt, DarkGarden-copying.txt, bitstream-vera-license.txt |
| reportlab | Vera.ttf, VeraBI.ttf, VeraBd.ttf, VeraIt.ttf | `reportlab/fonts/` | Copyright (c) 2003 by Bitstream, Inc. All Rights Reserved. Bitstream Vera is a trademark of Bitstream, Inc. Permission is hereby granted, free of ... | DarkGarden-copying-gpl.txt, DarkGarden-copying.txt, bitstream-vera-license.txt |
| reportlab | callig15.pfb | `reportlab/fonts/` | Copyright 1992 Peter Vanroose, 1999 S. Dachian You may freely use, modify and/or distribute this file, as long as this copyright notice is retained | DarkGarden-copying-gpl.txt, DarkGarden-copying.txt, bitstream-vera-license.txt |
| reportlab | hb-test.ttf | `reportlab/fonts/` | Copyright 2022 The Noto Project Authors (https://github.com/notofonts/khmer) | DarkGarden-copying-gpl.txt, DarkGarden-copying.txt, bitstream-vera-license.txt |
| reportlab | DarkGardenMK.pfb | `reportlab/fonts/` | its head names the GNU GPL; its head grants an exception for embedding in documents; Copyright (C) 1999, 2000, 2004 Michal Kosmulski ... | DarkGarden-copying-gpl.txt, DarkGarden-copying.txt, bitstream-vera-license.txt |
| vtk | Bitstream Charter, Bitstream Charter Bold, Bitstream Charter Bold Italic, Bitstream Charter Italic and 4 more | compiled into `libvtkRenderingFreeType-9.3.dylib` | Copyright 1990 as an unpublished work by Bitstream Inc. All rights reserved. Confidential. | none |
| vtk | URWGothicL-Book, URWGothicL-BookObli, URWGothicL-Demi, URWGothicL-DemiObli | compiled into `libvtkRenderingFreeType-9.3.dylib` | its head grants an exception for embedding in documents; (URW)++,Copyright 1999 by (URW)++ Design & Development. | none |

<!-- tools/licences: end -->
