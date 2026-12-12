"""Dimensions and callouts on a sheet: linear dimensions, diameter and radius leaders, tags.

Text is placed only where `Sheet.fits` says it is clear, so no two texts overlap and no text
lands on a view. Sizes follow common practice for 3.5 mm text: 3 mm filled arrowheads, a 1 mm
gap between part and extension line, extension lines 2 mm past the dimension line.
"""
from __future__ import annotations

import math

from .dl import Sheet, text_box

ARROW, ARROW_W, GAP, OVER, H = 3.0, 1.0, 1.0, 2.0, 3.5


def arrow(sh: Sheet, x: float, y: float, ang: float) -> None:
    """A filled arrowhead with its tip at (x, y), pointing along `ang` (radians)."""
    bx, by = x - ARROW * math.cos(ang), y - ARROW * math.sin(ang)
    nx, ny = -math.sin(ang) * ARROW_W / 2, math.cos(ang) * ARROW_W / 2
    sh.poly([(x, y), (bx + nx, by + ny), (bx - nx, by - ny)], "dim", closed=True, fill=True)


def linear(sh: Sheet, a: tuple, b: tuple, at: float, horizontal: bool, value: str,
           step: float = 7.0, tries: int = 6) -> bool:
    """Dimension between sheet points `a` and `b`, its line at coordinate `at` (y when horizontal,
    x when vertical), moved outward by `step` until its text is clear. False if it never fits."""
    ref = a[1] if horizontal else a[0]
    sign = 1.0 if at > ref else -1.0
    for k in range(tries):
        pos = at + sign * k * step
        if horizontal:
            item = ("text", "text", (a[0] + b[0]) / 2, pos + 1.0 if sign > 0 else pos + 1.0, value, H, "middle", 0.0)
        else:
            item = ("text", "text", pos - 1.0, (a[1] + b[1]) / 2, value, H, "middle", 90.0)
        if sh.fits(text_box(item)):
            break
    else:
        return False
    for p in (a, b):
        if horizontal:
            s = 1.0 if pos > p[1] else -1.0
            sh.line(p[0], p[1] + s * GAP, p[0], pos + s * OVER, "dim")
        else:
            s = 1.0 if pos > p[0] else -1.0
            sh.line(p[0] + s * GAP, p[1], pos + s * OVER, p[1], "dim")
    p1 = (a[0], pos) if horizontal else (pos, a[1])
    p2 = (b[0], pos) if horizontal else (pos, b[1])
    span = math.dist(p1, p2)
    ang = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
    if span > 2 * ARROW + 1.0:
        sh.line(*p1, *p2, "dim")
        arrow(sh, *p1, ang + math.pi)
        arrow(sh, *p2, ang)
    else:  # too short for arrows inside: arrows outside pointing in
        ux, uy = math.cos(ang), math.sin(ang)
        sh.line(p1[0] - ux * (ARROW + 3), p1[1] - uy * (ARROW + 3), p2[0] + ux * (ARROW + 3), p2[1] + uy * (ARROW + 3), "dim")
        arrow(sh, *p1, ang)
        arrow(sh, *p2, ang + math.pi)
    sh.text(*item[2:4], value, H, "middle", item[7])
    lo = [min(p[k] for p in (a, b)) for k in (0, 1)]
    hi = [max(p[k] for p in (a, b)) for k in (0, 1)]
    if horizontal:
        sh.occupied.append((lo[0] - ARROW, min(lo[1], pos) - 0.5, hi[0] + ARROW, max(hi[1], pos) + 0.5))
    else:
        sh.occupied.append((min(lo[0], pos) - 0.5, lo[1] - ARROW, max(hi[0], pos) + 0.5, hi[1] + ARROW))
    return True


def leader(sh: Sheet, c: tuple, r: float, value: str, angles=(45, 135, 315, 225, 60, 120, 300, 240, 30, 150, 330, 210),
           reach=(6.0, 10.0, 15.0, 21.0, 28.0), tip: str = "arrow", h: float = H) -> bool:
    """A radial leader from a circle or arc (centre `c`, sheet radius `r`) to `value`.

    Tries angles and reaches until the text is clear; a feature deep inside its view then gets a
    leader that just leaves the view. `tip` is "arrow" (on the curve), "dot" (inside an outline)
    or "none" (a tag beside its feature)."""
    tries = [(d, a) for d in reach for a in angles]
    home = [b for b in sh.views if b[0] <= c[0] <= b[2] and b[1] <= c[1] <= b[3]]
    if home and tip != "none":  # deep in its view: out along the shortest way, 4 mm clear of it
        b = home[0]
        out = []
        for a in angles:
            ux, uy = math.cos(math.radians(a)), math.sin(math.radians(a))
            ts = [(b[2] - c[0]) / ux if ux > 1e-9 else (b[0] - c[0]) / ux if ux < -1e-9 else math.inf,
                  (b[3] - c[1]) / uy if uy > 1e-9 else (b[1] - c[1]) / uy if uy < -1e-9 else math.inf]
            d = min(ts) - r + 4.0
            if reach[-1] < d < math.inf:
                out.append((d, a))
        tries += sorted(out)
    for d, a in tries:
        t = math.radians(a)
        ux, uy = math.cos(t), math.sin(t)
        ex, ey = c[0] + (r + d) * ux, c[1] + (r + d) * uy
        right = ux >= 0
        shoulder = 3.0 if tip != "none" else 0.0
        tx = ex + (shoulder + 0.8 if right else -shoulder - 0.8)
        item = ("text", "text", tx, ey - h / 2, value, h, "start" if right else "end", 0.0)
        box = text_box(item)
        if not sh.fits(box, views=tip != "none"):
            continue
        if tip != "none":
            p = (c[0] + r * ux, c[1] + r * uy)
            sh.line(*p, ex, ey, "dim")
            sh.line(ex, ey, ex + (shoulder if right else -shoulder), ey, "dim")
            if tip == "arrow":
                arrow(sh, *p, t + math.pi)
            else:
                sh.arc(*p, 0.5, layer="dim")
                sh.poly([(p[0] + 0.5 * math.cos(k * math.pi / 4), p[1] + 0.5 * math.sin(k * math.pi / 4))
                         for k in range(8)], "dim", closed=True, fill=True)
        sh.text(tx, ey - h / 2, value, h, "start" if right else "end")
        return True
    return False
