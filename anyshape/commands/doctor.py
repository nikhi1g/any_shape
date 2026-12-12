"""One row per outside tool the product uses: found or missing, its version, what stops working
without it and how to install it; in a project, one more for its AGENTS.md. Always exits 0: a
missing tool is a fact, not a failure."""
from __future__ import annotations

import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from importlib import metadata
from importlib.util import find_spec
from pathlib import Path

HELP = "the outside tools and the project's AGENTS.md: found or missing, version, what needs them, how to install"

APPS = [Path("/Applications"), Path.home() / "Applications"]  # macOS app bundles, searched after PATH

# name, commands on PATH, app bundle executables, version argv, what stops without it, install hint
PROGRAMS = [
    ("prusaslicer", ["prusa-slicer", "PrusaSlicer"], ["PrusaSlicer.app/Contents/MacOS/PrusaSlicer"], ["--help"],
     "print: slicing to G-code, print time and filament", "brew install --cask prusaslicer"),
    ("orcaslicer", ["orca-slicer", "OrcaSlicer"], ["OrcaSlicer.app/Contents/MacOS/OrcaSlicer"], ["--help"],
     "print: the second slicer", "brew install --cask orcaslicer"),
    ("gmsh", ["gmsh"], [], ["--version"], "sim fea: meshing", "brew install gmsh"),
    ("swiftc", ["swiftc"], [], ["--version"], "open: the native window", "xcode-select --install"),
    ("chrome", ["google-chrome", "chromium", "chrome", "microsoft-edge", "brave-browser"],
     ["Google Chrome.app/Contents/MacOS/Google Chrome", "Chromium.app/Contents/MacOS/Chromium",
      "Microsoft Edge.app/Contents/MacOS/Microsoft Edge", "Brave Browser.app/Contents/MacOS/Brave Browser"],
     ["--version"], "open: the fallback window; the window tests", "brew install --cask google-chrome"),
    ("kicad-cli", ["kicad-cli"], ["KiCad/KiCad.app/Contents/MacOS/kicad-cli"], ["version"],
     "wire kicad: the net list check", "brew install --cask kicad"),
    ("openscad", ["openscad"], ["OpenSCAD.app/Contents/MacOS/OpenSCAD"], ["--version"],
     "shape port: OpenSCAD sources", "brew install --cask openscad"),
    ("blender", ["blender"], ["Blender.app/Contents/MacOS/Blender"], ["--version"],
     "render: the photo-real view", "brew install --cask blender"),
]
# name, distribution names, what stops without it, install hint
PACKAGES = [
    ("kernel", ["cadquery-ocp", "cadquery-ocp-novtk", "build123d"], "everything: the geometry kernel",
     "tools/py -m pip install build123d"),
    ("mujoco", ["mujoco"], "sim: dynamics (drive, drop, settle)", "tools/py -m pip install mujoco"),
]


def find(commands, bundles) -> str | None:
    for c in commands:
        p = shutil.which(c)
        if p:
            return p
    for root in APPS:
        for b in bundles:
            if (root / b).is_file():
                return str(root / b)
    return None


def version_of(path: str, argv: list[str]) -> str | None:
    try:
        r = subprocess.run([path, *argv], capture_output=True, text=True, errors="replace", timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in (r.stdout + "\n" + r.stderr).splitlines():
        if line.strip():
            return line.strip()[:80]
    return None


def program(spec) -> dict:
    name, commands, bundles, argv, without, install = spec
    path = find(commands, bundles)
    if name == "gmsh" and find_spec("gmsh") is None:  # `sim fea` loads the package, not the program
        path, install = None, "a checkout with the gmsh package: the app ships without it"
    return dict(name=name, found=bool(path), version=version_of(path, argv) if path else None, path=path,
                without=without, install=None if path else install)


def package(spec) -> dict:
    name, dists, without, install = spec
    found = []
    for d in dists:
        try:
            found.append(f"{d} {metadata.version(d)}")
        except metadata.PackageNotFoundError:
            pass
    return dict(name=name, found=bool(found), version=", ".join(found) or None, path=None, without=without,
                install=None if found else install)


def agents(d: Path) -> dict:
    """The project's AGENTS.md as a tool row: missing, current, stale (an older text) or a person's."""
    from .new import AGENTS_FILES, agents_kind
    f, beside = d / AGENTS_FILES[0], d / AGENTS_FILES[1]
    state = agents_kind(f)
    fix = "anyshape project agents" if state in ("missing", "stale") else None
    if state == "person":
        try:
            told = "anyshape" in f.read_text(errors="replace")
        except OSError:
            told = False
        if not told:  # their file says nothing of the product, so an agent opened here learns nothing of it
            fix = ("add a line to AGENTS.md: Read AGENTS.anyshape.md" if agents_kind(beside) == "current"
                   else "anyshape project agents (writes AGENTS.anyshape.md), then add a line to AGENTS.md: "
                        "Read AGENTS.anyshape.md")
    return dict(name="AGENTS.md", found=state != "missing", version=None, path=str(f), state=state,
                without="an agent opened in the project does not know the commands", install=fix)


def run(argv, ctx) -> int:
    if argv:
        return ctx.fail("usage", f"doctor takes no arguments, got {argv[0][:80]!r}", status=2)
    rows = [dict(name="python", found=True, version=sys.version.split()[0], path=sys.executable,
                 without="everything", install=None)]
    rows += [package(s) for s in PACKAGES]
    with ThreadPoolExecutor(len(PROGRAMS)) as pool:
        rows += list(pool.map(program, PROGRAMS))
    from ..cli import project_file
    f = project_file(ctx)
    if f is not None:
        rows.append(agents(f.parent))
    for r in rows:
        ctx.row("tool", **r)
    return 0
