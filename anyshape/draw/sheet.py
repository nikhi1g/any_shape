"""The sheet: sizes, border, title block, projection symbol, tables, and the scale series."""
from __future__ import annotations

import datetime

from .dl import Sheet, text_width

# name: (width, height, (left, bottom, right, top) border margins). ISO 5457: a 20 mm filing
# margin on the left, 10 mm elsewhere. ASME Y14.1 B size: 17 x 11 in, 0.5 in all round.
SIZES = {
    "A4": (297.0, 210.0, (20.0, 10.0, 10.0, 10.0)),
    "A3": (420.0, 297.0, (20.0, 10.0, 10.0, 10.0)),
    "A2": (594.0, 420.0, (20.0, 10.0, 10.0, 10.0)),
    "ANSI-B": (431.8, 279.4, (12.7, 12.7, 12.7, 12.7)),
}
ALIASES = {"B": "ANSI-B", "ANSIB": "ANSI-B", "ANSI_B": "ANSI-B", "TABLOID": "ANSI-B"}
# ISO 5455 recommended scales, largest first: enlargement, full size, reduction.
SCALES = (50, 20, 10, 5, 2, 1, 1 / 2, 1 / 5, 1 / 10, 1 / 20, 1 / 50, 1 / 100, 1 / 200, 1 / 500, 1 / 1000)
TB_W, TB_H = 180.0, 36.0  # ISO 7200: the title block is at most 180 mm wide
# docs/design.md section 8: ISO 2768-1 m for sizes, ISO 22081 for geometry (ISO 2768-2 was withdrawn)
TOLERANCE = "ISO 2768-1 m, ISO 22081"


def sheet_size(name: str) -> tuple:
    key = name.upper().replace(" ", "")
    key = ALIASES.get(key, key)
    if key not in SIZES:
        raise ValueError(f"unknown sheet {name!r}; one of {', '.join(SIZES)}")
    return key, SIZES[key]


def scale_text(s: float) -> str:
    return f"{round(s):g}:1" if s >= 1 else f"1:{round(1 / s):g}"


def new_sheet(name: str) -> tuple[Sheet, tuple]:
    """A blank sheet with its border and centring marks; returns it and the frame (x0, y0, x1, y1)."""
    key, (w, h, (ml, mb, mr, mt)) = sheet_size(name)
    sh = Sheet(w, h, info={"sheet": key})
    fr = (ml, mb, w - mr, h - mt)
    sh.info["frame"] = fr
    sh.rect(*fr, layer="frame")
    for x, y0, y1 in (((fr[0] + fr[2]) / 2, 0.0 + 5, fr[1]), ((fr[0] + fr[2]) / 2, fr[3], h - 5)):
        sh.line(x, y0, x, y1, "frame")
    for y, x0, x1 in (((fr[1] + fr[3]) / 2, 5.0, fr[0]), ((fr[1] + fr[3]) / 2, fr[2], w - 5)):
        sh.line(x0, y, x1, y, "frame")
    return sh, fr


def fit_text(s: str, width: float, h: float, min_h: float = 1.8) -> tuple[str, float]:
    """Shrink, then shorten, `s` so it fits `width`: a cell never spills into its neighbour."""
    s = str(s)
    while h > min_h and text_width(s, h) > width:
        h = max(min_h, h - 0.25)
    while len(s) > 1 and text_width(s, h) > width:
        s = s[:-2] + "…" if not s.endswith("…") else s[:-3] + "…"
    return s, h


def wrap(s: str, width: float, h: float, lines: int = 2) -> list:
    """`s` on up to `lines` lines of one height, broken at spaces, each fitting `width`."""
    words = str(s).split()
    for hh in [h - 0.25 * k for k in range(int((h - 1.8) / 0.25) + 1)]:
        out, cur = [], ""
        for w in words:
            if cur and text_width(cur + " " + w, hh) > width:
                out.append(cur)
                cur = w
            else:
                cur = (cur + " " + w).strip()
        out.append(cur)
        if len(out) <= lines and all(text_width(x, hh) <= width for x in out):
            return [(x, hh) for x in out]
    return [fit_text(s, width, min(h, 1.8))]


def mass_text(g: float | None, kind: str | None = None) -> str:
    """Grams below a kilogram, kilograms above, three figures; an estimate says so."""
    if g is None:
        return "-"
    s = f"{g / 1000:.3g} kg" if g >= 1000 else f"{g:.3g} g"
    return s + (" (estimate)" if kind == "estimate" else "")


def title_block(sh: Sheet, frame: tuple, f: dict) -> tuple:
    """ISO 7200-style title block in the frame's lower-right corner. Returns its box."""
    x0, y0 = frame[2] - TB_W, frame[1]
    cells = [
        (0, 27, 60, 9, "MATERIAL", f.get("material", "-"), 2.5),
        (60, 27, 60, 9, "FINISH", f.get("finish", "-"), 2.5),
        (120, 27, 60, 9, "MASS", f.get("mass", "-"), 2.5),
        (0, 18, 60, 9, "GENERAL TOLERANCES", f.get("tolerance", TOLERANCE), 2.5),
        (60, 18, 15, 9, "UNITS", f.get("units", "mm"), 2.5),
        (75, 18, 15, 9, "QTY", f.get("qty", "1"), 2.5),
        (90, 18, 30, 9, "SCALE", f.get("scale", "1:1"), 2.5),
        (120, 18, 45, 9, "PROJECTION", "", 2.5),
        (165, 18, 15, 9, "SIZE", f.get("size", sh.info.get("sheet", "-")), 2.5),  # ISO 7200: the sheet size
        (0, 0, 90, 18, "TITLE", f.get("title", ""), 5.0),
        (90, 0, 30, 18, "OWNER", f.get("owner", "-"), 2.5),
        (120, 9, 60, 9, "NUMBER", f.get("number", ""), 2.5),
        (120, 0, 25, 9, "DATE", f.get("date", datetime.date.today().isoformat()), 2.5),
        (145, 0, 15, 9, "SHEET", f.get("sheet", "1/1"), 2.5),
        (160, 0, 20, 9, "REV", f.get("rev", "A"), 2.5),
    ]
    sh.rect(x0, y0, x0 + TB_W, y0 + TB_H, "frame")
    for cx, cy, cw, ch, label, value, vh in cells:
        x, y = x0 + cx, y0 + cy
        sh.rect(x, y, x + cw, y + ch, "thin")
        sh.text(x + 1.0, y + ch - 2.6, label, 1.8)
        if value == "":
            continue
        lines = wrap(value, cw - 3.0, vh) if label == "OWNER" else [fit_text(value, cw - 3.0, vh)]
        for k, (s, hh) in enumerate(lines):
            base = y + (ch - 2.8 - hh) / 2 + 0.4 if ch > 9 else y + 1.6
            if len(lines) > 1:
                base = y + ch - 8.0 - 5.0 * k
            sh.text(x + 1.5, base, s, hh)
    projection_symbol(sh, x0 + 120 + 3, y0 + 18 + 1.2)
    box = (x0, y0, x0 + TB_W, y0 + TB_H)
    sh.occupied.append(box)
    return box


def projection_symbol(sh: Sheet, x: float, y: float, d: float = 4.0) -> None:
    """Third-angle symbol (ISO 128 / ASME Y14.3): the end view on the left, then the frustum,
    its small end toward the circles. `x, y` is the lower-left corner; `d` the large diameter."""
    R, r = d / 2, d / 4
    cx, cy = x + R, y + R
    sh.arc(cx, cy, R, layer="visible")
    sh.arc(cx, cy, r, layer="visible")
    fx = cx + R + 2.5
    L = 1.6 * d
    sh.poly([(fx, cy - r), (fx + L, cy - R), (fx + L, cy + R), (fx, cy + r)], "visible", closed=True)
    sh.line(cx - R - 1.0, cy, fx + L + 1.0, cy, "center")
    sh.line(cx, cy - R - 0.5, cx, cy + R + 0.5, "center")
    sh.text(fx + L + 3.0, cy - 0.9, "THIRD ANGLE", 1.8)


def table(sh: Sheet, x1: float, y0: float, cols: list, rows: list, header_top: bool = True,
          row_h: float = 6.0, h: float = 2.5) -> tuple:
    """A ruled table whose lower-right corner is (x1, y0). `cols` = [(title, width)]. Returns its box."""
    W = sum(w for _, w in cols)
    n = len(rows) + 1
    x0 = x1 - W
    lines = [[c for c, _ in cols]] + [list(r) for r in rows]
    if not header_top:
        lines = [lines[0]] + lines[1:]  # header at the bottom, items read upward (ASME Y14.34)
    for i, cells in enumerate(lines):
        ry = (y0 + (n - 1 - i) * row_h) if header_top else (y0 + i * row_h)
        sh.rect(x0, ry, x1, ry + row_h, "frame" if i == 0 else "thin")
        cx = x0
        for (title, w), v in zip(cols, cells):
            if v not in (None, ""):
                s, hh = fit_text(v, w - 2.0, h if i else 2.2)
                sh.text(cx + w / 2, ry + (row_h - hh) / 2, s, hh, anchor="middle")
            cx += w
            if cx < x1:
                sh.line(cx, ry, cx, ry + row_h, "thin")
    box = (x0, y0, x1, y0 + n * row_h)
    sh.occupied.append(box)
    return box
