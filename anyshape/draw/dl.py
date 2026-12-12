"""The display list: one drawing sheet as lines, arcs, polylines and text, in sheet millimetres.

Every writer (SVG, PDF, DXF) renders this one list, so the three files always agree. Origin is
the sheet's lower-left corner, +Y up, angles in degrees counter-clockwise.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

# layer: (line width mm, dash pattern mm or None, DXF linetype, DXF colour). ISO 128-24 line
# group 0.5: wide 0.5 for visible outlines, narrow 0.25 (2:1) for hidden (02.1), centre (04.1),
# dimensions and hatching; the frame and the ends of a cutting plane are 0.7. Dash elements are
# ISO 128-20 table 3 for the line's own width d = 0.25: dash 12d, gap 3d, long dash 24d, dot 0.5d.
LAYERS = {
    "visible": (0.5, None, "CONTINUOUS", 7),
    "hidden": (0.25, (3.0, 0.75), "DASHED", 8),
    "center": (0.25, (6.0, 0.75, 0.125, 0.75), "CENTER", 1),
    "dim": (0.25, None, "CONTINUOUS", 3),
    "hatch": (0.25, None, "CONTINUOUS", 4),
    "text": (0.25, None, "CONTINUOUS", 7),
    "thin": (0.25, None, "CONTINUOUS", 7),
    "frame": (0.7, None, "CONTINUOUS", 7),
}
FONT = "Helvetica"
FONT_K = 1.4  # font size per cap height: text height h is the capital height (ISO 3098)


def text_width(s: str, h: float) -> float:
    from reportlab.pdfbase.pdfmetrics import stringWidth
    return stringWidth(s, FONT, h * FONT_K)


def fmt(v: float) -> str:
    """A dimension value: no trailing zeros (ASME Y14.5 metric), at most two decimals."""
    s = f"{round(v, 2):.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


@dataclass
class Sheet:
    w: float
    h: float
    items: list = field(default_factory=list)
    occupied: list = field(default_factory=list)  # boxes no text may enter: text, tables, dimensions
    views: list = field(default_factory=list)  # view outlines: only tags of their own features enter
    info: dict = field(default_factory=dict)  # what was drawn: scale, views, holes, items

    def line(self, x1, y1, x2, y2, layer="visible"):
        self.items.append(("line", layer, x1, y1, x2, y2))

    def arc(self, cx, cy, r, a0=0.0, a1=360.0, layer="visible"):
        self.items.append(("arc", layer, cx, cy, r, a0, a1))

    def poly(self, pts, layer="visible", closed=False, fill=False):
        self.items.append(("poly", layer, [tuple(p) for p in pts], closed, fill))

    def rect(self, x0, y0, x1, y1, layer="thin"):
        self.poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], layer, closed=True)

    def text(self, x, y, s, h=3.5, anchor="start", angle=0.0, layer="text", reserve=True):
        item = ("text", layer, x, y, str(s), h, anchor, angle)
        self.items.append(item)
        if reserve:
            self.occupied.append(text_box(item))
        return item

    def fits(self, box, pad=0.8, views=True) -> bool:
        """True when `box` is inside the frame and clear of everything reserved."""
        fr = self.info.get("frame", (0, 0, self.w, self.h))
        if box[0] < fr[0] + 1 or box[1] < fr[1] + 1 or box[2] > fr[2] - 1 or box[3] > fr[3] - 1:
            return False
        return not any(overlaps(box, b, pad) for b in self.occupied + (self.views if views else []))

    def texts(self) -> list:
        return [i for i in self.items if i[0] == "text"]


def text_box(item) -> tuple:
    """Axis-aligned box (x0, y0, x1, y1) around a text item, descenders included."""
    _, _, x, y, s, h, anchor, angle = item
    w = text_width(s, h)
    dx = {"start": 0.0, "middle": -w / 2, "end": -w}[anchor]
    c, sn = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    pts = [(x + px * c - py * sn, y + px * sn + py * c)
           for px, py in ((dx, -0.25 * h), (dx + w, -0.25 * h), (dx + w, 1.1 * h), (dx, 1.1 * h))]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def overlaps(a, b, pad=0.0) -> bool:
    return a[0] < b[2] + pad and b[0] < a[2] + pad and a[1] < b[3] + pad and b[1] < a[3] + pad


def text_collisions(sheet: Sheet) -> list:
    """Pairs of text items whose boxes overlap: a drawing with any is rejected."""
    boxes = [(t, text_box(t)) for t in sheet.texts()]
    return [(a[0][4], b[0][4]) for i, a in enumerate(boxes) for b in boxes[i + 1:] if overlaps(a[1], b[1])]


def bounds(entities) -> tuple | None:
    """Box of view entities (`line`, `arc`, `poly` tuples without layer), or None when empty."""
    xs, ys = [], []
    for e in entities:
        if e[0] == "line":
            xs += [e[1], e[3]]
            ys += [e[2], e[4]]
        elif e[0] == "arc":
            _, cx, cy, r, a0, a1 = e
            angs = [a0, a1] + [a for a in (0, 90, 180, 270, 360, 450, 540, 630) if a0 <= a <= a1]
            xs += [cx + r * math.cos(math.radians(a)) for a in angs]
            ys += [cy + r * math.sin(math.radians(a)) for a in angs]
        elif e[0] == "poly":
            xs += [p[0] for p in e[1]]
            ys += [p[1] for p in e[1]]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None
