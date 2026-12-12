"""Engineering drawings a machine shop accepts: `draw(design, path)` writes PDF, SVG and DXF.

A leaf gets a part sheet (front, top, right and isometric in third angle, overall dimensions,
diameters and radii, a hole table, title block). An assembly gets an assembly sheet (isometric,
balloons, parts list). All three formats are written from one display list (`dl.Sheet`).
The geometry kernel is imported inside functions only.
"""
from __future__ import annotations

from pathlib import Path

FORMATS = ("pdf", "svg", "dxf")


def sheet_for(design, path: str = "", sheet: str = "A3", section: bool | None = None, details: list | None = None):
    """The display list of the drawing of the node at `path`, before it is written.

    `section` replaces a part's front view with full section A-A; None reads `meta["section"]`.
    `details`: enlarged circular views of a part, (view, u, w, r, scale or None) each (detail.py)."""
    node = design.node(path)
    name = _project_name(design)
    if node.kind == "hole":
        raise ValueError(f"{path} is a hole: it has no drawing until it is grouped with a solid")
    if node.is_leaf:
        from .part import part_sheet
        return part_sheet(design, node, sheet, name, section, details)
    if details:
        raise ValueError("detail views are for part drawings; name a part")
    from .assembly import assembly_sheet
    return assembly_sheet(design, node, sheet, name)


def draw(design, path: str = "", out=None, formats=FORMATS, sheet: str = "A3", info: dict | None = None,
         section: bool | None = None, details: list | None = None) -> list[Path]:
    """Write the drawing of the node at `path` in each of `formats`; return the files.

    `info`, when given, is filled with what was drawn: scale, views, hole rows, parts list items."""
    from .writers import WRITERS

    bad = [f for f in formats if f not in WRITERS]
    if bad:
        raise ValueError(f"unknown drawing format {bad[0]!r}; one of {', '.join(WRITERS)}")
    sh = sheet_for(design, path, sheet, section, details)
    if info is not None:
        info.update(sh.info)
    if out is None:
        out = (design.project.out if design.project is not None else Path("out")) / "drawings"
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    stem = file_stem(design, path)
    return [WRITERS[f](sh, out / f"{stem}.{f}") for f in formats]


def file_stem(design, path: str) -> str:
    """`<project>-<path with slashes as dashes>` (docs/design.md section 8)."""
    path = path.strip("/")
    name = _project_name(design)
    return f"{name}-{path.replace('/', '-')}" if path else name


def _project_name(design) -> str:
    return (design.project.name if design.project is not None else "") or design.root.name or "design"
