"""Pictures of a design, drawn off screen.

`render(design)` writes one contact sheet (iso, front, top, right) with the design's name, its
overall size and a scale bar in every view, so an agent reads one image. Other views are single
pictures; `turntable` is a strip of eight views around the design. `thumbnails` draws each distinct
part alone, for the report and the window. `diff` compares two pictures, for tests.
Numbers come from the checks; pictures are for seeing gross errors.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from .engine import SHEET, VIEWS, RenderCrash, RenderError, close, fmt_mm

__all__ = ["render", "thumbnails", "diff", "views", "close", "RenderCrash", "RenderError", "VIEWS", "SHEET"]

GRIDS = ("sheet", "turntable")
HIGHLIGHT_TEXT = (0xF4, 0x70, 0x67)


def views() -> list[str]:
    return [*GRIDS, *VIEWS]


def _out_dir(design: Any, out: Any, sub: str = "renders") -> Path:
    if out is not None:
        return Path(out)
    if design.project is not None:
        return Path(design.project.out) / sub
    return Path("out") / sub


def _name(design: Any) -> str:
    return (design.project.name if design.project is not None else design.root.name) or "design"


def _stem(design: Any, path: str) -> str:
    return "-".join(x for x in (_name(design), path.strip("/").replace("/", "-")) if x)


def _slug(view: str) -> str:
    """A view as a file name part: "30/20" -> "az30-el20"."""
    if "/" in view:
        az, _, el = view.partition("/")
        return f"az{az}-el{el}"
    return view


def _size(size) -> tuple[int, int]:
    w, h = int(size[0]), int(size[1])
    if not (16 <= w <= 8192 and 16 <= h <= 8192):
        raise RenderError(f"size {w}x{h}: each side must be 16 to 8192 pixels")
    return w, h


def _targets(items: list, path: str, labels: Any) -> list[tuple[str, np.ndarray]]:
    """What to name: each child of `path` (labels=True), or the given paths; at the material
    nearest each one's box centre."""
    from .engine import _norm, _under
    groups: dict[str, list] = {}
    if labels is True:
        for it in items:
            rel = it["node"].path[len(path) + 1:] if path else it["node"].path
            groups.setdefault(rel.split("/")[0] or it["node"].name, []).append(it)
    else:
        for p in _norm(labels):
            groups[p.rsplit("/", 1)[-1] or "(root)"] = [it for it in items if _under(it["node"].path, {p})]
    out = []
    for name, its in groups.items():
        if its:
            lo = np.min([i["lo"] for i in its], 0)
            hi = np.max([i["hi"] for i in its], 0)
            out.append((name, _anchor(its, (lo + hi) / 2)))
    return out[:40]


def _anchor(items: list, c: np.ndarray) -> np.ndarray:
    """The point of the geometry nearest `c`: a leader ends on material, not in a hole."""
    best, dist = c, np.inf
    for it in items[:64]:
        pts = it["mesh"]["pos"]
        pts = pts[:: len(pts) // 2000 + 1]
        w = pts @ it["m"][:3, :3].T + it["m"][:3, 3]
        d2 = ((w - c) ** 2).sum(1)
        k = int(np.argmin(d2))
        if d2[k] < dist:
            best, dist = w[k], d2[k]
    return best


def _extent(design: Any, path: str, items: list, hide, explode) -> np.ndarray:
    """The size in the header: the node's measured size (made and bought parts, as `measure`,
    `tree` and the report give it), else the drawn parts' box, assembled."""
    from . import engine as E
    props = design.node(path).props or {}
    size, box = props.get("size"), props.get("bbox")
    if size and len(size) == 3:
        return np.asarray(size, float)
    if box and len(box) == 6:
        return np.asarray(box[3:], float) - np.asarray(box[:3], float)
    lo, hi = E._bounds(E.scene(design, path, hide=hide) if explode else items)
    return hi - lo


def render(design: Any, path: str = "", views: tuple = ("sheet",), size: tuple = (1400, 1000),
           out: Any = None, section: Any = None, explode: float = 0.0, highlight: tuple = (),
           hide: tuple = (), labels: Any = False, background: str = "dark") -> list[Path]:
    """Write one PNG per view of the subtree at `path`; return their paths.

    `views`: sheet, turntable, iso, front, back, top, bottom, right, left, or "AZ/EL" in degrees
    (azimuth from the front toward the right, elevation up). `section`: "x=10"
    cuts at x = 10 mm and fills the cut face. `explode`: 0 is assembled; 1 takes each part off
    what it stands on along the axis the geometry leaves free, clear of it, the first child of
    each assembly staying (see `explode.py`); 0.5 is halfway. `highlight` and `hide`: node paths,
    each with its subtree. `labels`: True names each child of `path` in two columns beside the
    drawing, in the order of their heights; or give the paths to name.
    `background`: "dark", the window's theme, or "light" for paper.
    """
    try:
        explode = float(explode or 0.0)
    except (TypeError, ValueError):
        raise RenderError(f"explode {explode!r}: give a number from 0 (assembled) to 10") from None
    if not 0.0 <= explode <= 10.0:  # also refuses nan and inf
        raise RenderError(f"explode {explode:g}: give a number from 0 (assembled) to 10; 1 sets each part clear")
    from . import worker
    if worker.needed():
        return worker.call("render", design, path, dict(
            views=views, size=size, out=out, section=section, explode=explode, highlight=highlight,
            hide=hide, labels=labels, background=background))
    from . import engine as E
    with E.use_theme(background):
        return _render(design, path, views, size, out, section, explode, highlight, hide, labels)


def _render(design, path, views, size, out, section, explode, highlight, hide, labels) -> list[Path]:
    from vtkmodules.vtkRenderingCore import vtkRenderer

    from . import engine as E
    if isinstance(views, str):
        views = tuple(v for v in views.split(",") if v)
    views = tuple(dict.fromkeys(str(v).strip() for v in views))
    for v in views:
        if v not in GRIDS and v not in E.VIEWS and E.parse_orbit(v) is None:
            raise RenderError(f"no view {v!r}; views are {', '.join([*GRIDS, *E.VIEWS])} or AZIMUTH/ELEVATION")
    w, h = _size(size)
    path = path.strip("/")
    cut = E.parse_section(section)  # fail before any work
    skipped: list = []
    items = E.scene(design, path, hide=hide, explode=explode, skipped=skipped)
    if not items:
        why = "; ".join(f"{p}: {r}" for p, r in skipped[:3])
        raise RenderError(f"nothing to draw at {path or '(root)'}: no visible part with geometry"
                          + (f" ({why})" if why else ""))
    lo, hi = E._bounds(items)
    if cut is not None and cut[1] is None:  # through the middle of what is drawn
        cut = (cut[0], round(float(lo[cut[0]] + hi[cut[0]]) / 2, 3), cut[2])
        flip = cut[2] != (-1.0, 1.0, -1.0)[cut[0]]  # parse_section's sides, read back
        section = f"{'-' if flip else ''}{'xyz'[cut[0]]}={cut[1]}"
    if cut is not None:
        axis, off, side = cut
        if (side < 0 and lo[axis] >= off) or (side > 0 and hi[axis] <= off):
            a = "xyz"[axis]
            raise RenderError(f"section {a}={fmt_mm(off)} removes every part: they span {a} from "
                              f"{fmt_mm(lo[axis])} to {fmt_mm(hi[axis])} mm")
    actors = E._actors(items, highlight=highlight, section=section)
    pts = E.corners(items)
    title = design.node(path).name if path else _name(design)
    dims = " x ".join(fmt_mm(x) for x in _extent(design, path, items, hide, explode)) + " mm"
    targets = _targets(items, path, labels) if labels else []
    out_dir = _out_dir(design, out)
    stem = _stem(design, path)
    files = []
    for v in views:
        cams = ([(n, n) for n in SHEET] if v == "sheet" else E.turntable() if v == "turntable"
                else [(v, v)] if v in E.VIEWS else [(f"az {v.replace('/', ' el ')}", E.parse_orbit(v))])
        cols = 1 if len(cams) == 1 else 2 if len(cams) <= 4 else 4
        rows = (len(cams) + cols - 1) // cols
        pw, ph = w / cols, h / rows
        margin = (1.4 if targets else 1.12) * ph / (ph - min(84, 0.25 * ph))  # clear of the title and the scale bar
        # The views of a turntable, and the orthographic views of a sheet, share one scale as a
        # drawing's do, so they compare by eye; a sheet's iso has its own, as on a drawing.
        shared = [c for n, c in cams if v == "turntable" or n != "iso"]
        common = max(E.fit_scale(lo, hi, c, pw / ph, margin, pts) for c in shared) if len(cams) > 1 else None
        first = next((k for k, (n, _) in enumerate(cams) if v == "turntable" or n != "iso"), 0)
        win = E.window((w, h))
        for k, (name, cam) in enumerate(cams):
            r = vtkRenderer()
            r.SetBackground(*(c / 255 for c in E.T["bg"]))
            r.SetUseDepthPeeling(1)
            r.SetMaximumNumberOfPeels(8)
            cx, cy = k % cols, k // cols
            r.SetViewport(cx / cols, 1 - (cy + 1) / rows, (cx + 1) / cols, 1 - cy / rows)
            for a in actors:
                r.AddActor(a)
            if cut is None:
                for a in E.silhouettes(items, cam, highlight):
                    r.AddActor(a)
            own = v != "turntable" and name == "iso"
            scale, up, right, mid = E._camera(r, lo, hi, cam, pw / ph, margin, None if own else common, pts)
            if own or k == first:  # one bar per scale
                E._scale_bar(r, pw, ph, scale)
            if k == 0:
                E._text(r, f"{title}  {dims}", 14, ph - 32, 20 if ph > 200 else 13)
                if skipped:
                    names = ", ".join(p for p, _ in skipped[:4]) + (f" and {len(skipped) - 4} more" if len(skipped) > 4 else "")
                    E._text(r, f"not drawn: {names}", pw - 14, 14, 13, HIGHLIGHT_TEXT, right=True)
                if targets and v != "turntable":
                    E.leader_labels(r, targets, mid, up, right, scale, pw, ph, box=pts)
            tag = (name + (f"  section {'xyz'[cut[0]]}={fmt_mm(cut[1])}" if cut else "")
                   + (f"  exploded {explode:g}" if explode else ""))
            E._text(r, tag, pw - 14, ph - 30, 15 if ph > 200 else 12, E.T["muted"], right=True)
            win.AddRenderer(r)
        files.append(E.write_png(E.snapshot(win), out_dir / f"{stem}-{_slug(v)}.png"))
    return files


def thumbnails(design: Any, path: str = "", size: tuple = (160, 120), out: Any = None,
               view: str = "iso", background: str = "dark", children: bool = False) -> list[Path]:
    """One small picture per distinct part under `path`, alone and in its own frame.

    Instances share their part's picture; it is named after the first instance's path.
    `children=True` draws each child of `path` instead, a sub-assembly whole: for the tree and
    the assembly order.
    """
    from . import worker
    if worker.needed():
        return worker.call("thumbnails", design, path, dict(size=size, out=out, view=view, background=background,
                                                            children=children))
    from . import engine as E
    with E.use_theme(background):
        return _thumbnails(design, path, size, out, view, children)


def _thumbnails(design, path, size, out, view, children=False) -> list[Path]:
    from vtkmodules.vtkRenderingCore import vtkRenderer

    from . import engine as E
    w, h = _size(size)
    if view not in E.VIEWS:
        raise RenderError(f"no view {view!r}; views are {', '.join(E.VIEWS)}")
    path = path.strip("/")
    groups: list[tuple[str, list]] = []
    if children:
        for c in design.node(path).children:
            if c.kind == "hole":  # no part of the design until it is grouped
                continue
            its = E.scene(design, c.path, skipped=[])
            if its:
                groups.append((c.path, its))
    else:
        first: dict = {}
        for it in E.scene(design, path, skipped=[]):
            if it["node"].kind != "hole" or it["node"].path == path:
                first.setdefault(it["node"].shape_key, it)
        for it in first.values():  # alone, in the part's own frame
            pos = it["mesh"]["pos"]
            groups.append((it["node"].path, [{**it, "m": np.eye(4), "lo": pos.min(0), "hi": pos.max(0)}]))
    out_dir = _out_dir(design, out, "renders/thumbs")
    files = []
    win = E.window((w, h))
    r = vtkRenderer()
    r.SetBackground(*(c / 255 for c in E.T["bg"]))
    win.AddRenderer(r)
    for name, its in groups:
        r.RemoveAllViewProps()
        for a in E._actors(its):
            a.GetProperty().SetOpacity(1.0)
            r.AddActor(a)
        lo, hi = E._bounds(its)
        E._camera(r, lo, hi, view, w / h, 1.08, pts=E.corners(its))
        files.append(E.write_png(E.snapshot(win), out_dir / f"{_stem(design, name)}.png"))
    r.RemoveAllViewProps()
    return files


def _pixels(x: Any) -> np.ndarray:
    if isinstance(x, np.ndarray):
        return x[..., :3].astype(np.int16)
    from PIL import Image
    with Image.open(x) as im:
        return np.asarray(im.convert("RGB")).astype(np.int16)


def diff(a: Any, b: Any, tol: int = 24, out: Any = None) -> dict:
    """Compare two pictures (paths or arrays): the share of pixels that changed by more than `tol`
    in any channel, the largest change, and the box [x0, y0, x1, y1] around the changes.
    `out` writes `b` dimmed with the changed pixels in the highlight colour."""
    from .engine import HIGHLIGHT, write_png
    A, B = _pixels(a), _pixels(b)
    if A.shape != B.shape:
        return {"same_size": False, "changed": 1.0, "max": 255, "bbox": None,
                "sizes": [list(A.shape[1::-1]), list(B.shape[1::-1])]}
    d = np.abs(A - B).max(-1)
    mask = d > tol
    ys, xs = np.nonzero(mask)
    res = {"same_size": True, "changed": float(mask.mean()), "max": int(d.max()) if d.size else 0,
           "bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1] if len(xs) else None}
    if out is not None:
        img = (B * 0.35).astype(np.uint8)
        img[mask] = HIGHLIGHT
        res["file"] = write_png(img, Path(out))
    return res
