"""Three writers of one display list: SVG, PDF (reportlab) and DXF (ezdxf, a layer per line type)."""
from __future__ import annotations

import math
from pathlib import Path
from xml.sax.saxutils import escape

from .dl import FONT, FONT_K, LAYERS, Sheet


def _by_layer(sheet: Sheet):
    order = list(LAYERS)
    return sorted(sheet.items, key=lambda i: order.index(i[1]))


def svg(sheet: Sheet, path: Path) -> Path:
    H = sheet.h

    def p(x, y):
        return f"{x:.3f},{H - y:.3f}"

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{sheet.w}mm" height="{sheet.h}mm" '
           f'viewBox="0 0 {sheet.w} {sheet.h}">', '<rect width="100%" height="100%" fill="#fff"/>']
    layer = None
    for it in _by_layer(sheet):
        if it[1] != layer:
            if layer is not None:
                out.append("</g>")
            layer = it[1]
            w, dash = LAYERS[layer][:2]
            da = f' stroke-dasharray="{" ".join(f"{d:g}" for d in dash)}"' if dash else ""
            out.append(f'<g id="{layer}" fill="none" stroke="#000" stroke-width="{w}"{da} '
                       f'stroke-linecap="round" stroke-linejoin="round">')
        kind = it[0]
        if kind == "line":
            _, _, x1, y1, x2, y2 = it
            out.append(f'<line x1="{x1:.3f}" y1="{H - y1:.3f}" x2="{x2:.3f}" y2="{H - y2:.3f}"/>')
        elif kind == "arc":
            _, _, cx, cy, r, a0, a1 = it
            if a1 - a0 >= 359.999:
                out.append(f'<circle cx="{cx:.3f}" cy="{H - cy:.3f}" r="{r:.3f}"/>')
            else:
                s = (cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0)))
                e = (cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1)))
                large = 1 if a1 - a0 > 180 else 0
                out.append(f'<path d="M{p(*s)} A{r:.3f},{r:.3f} 0 {large} 0 {p(*e)}"/>')
        elif kind == "poly":
            _, _, pts, closed, fill = it
            tag = "polygon" if closed else "polyline"
            f = ' fill="#000"' if fill else ""
            out.append(f'<{tag} points="{" ".join(p(*q) for q in pts)}"{f}/>')
        elif kind == "text":
            _, _, x, y, s, h, anchor, angle = it
            rot = f' transform="rotate({-angle:g} {x:.3f} {H - y:.3f})"' if angle else ""
            out.append(f'<text x="{x:.3f}" y="{H - y:.3f}" font-size="{h * FONT_K:.3f}" text-anchor="{anchor}" '
                       f'font-family="Helvetica, Arial, sans-serif" fill="#000" stroke="none"{rot}>{escape(s)}</text>')
    if layer is not None:
        out.append("</g>")
    out.append("</svg>")
    Path(path).write_text("\n".join(out) + "\n")
    return Path(path)


def pdf(sheet: Sheet, path: Path) -> Path:
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=(sheet.w * mm, sheet.h * mm))
    c.setTitle(sheet.info.get("title", "drawing"))
    c.setLineCap(1)
    c.setLineJoin(1)
    layer = None
    for it in _by_layer(sheet):
        if it[1] != layer:
            layer = it[1]
            w, dash = LAYERS[layer][:2]
            c.setLineWidth(w * mm)
            c.setDash([d * mm for d in dash]) if dash else c.setDash()
        kind = it[0]
        if kind == "line":
            _, _, x1, y1, x2, y2 = it
            c.line(x1 * mm, y1 * mm, x2 * mm, y2 * mm)
        elif kind == "arc":
            _, _, cx, cy, r, a0, a1 = it
            if a1 - a0 >= 359.999:
                c.circle(cx * mm, cy * mm, r * mm, stroke=1, fill=0)
            else:
                pa = c.beginPath()
                pa.arc((cx - r) * mm, (cy - r) * mm, (cx + r) * mm, (cy + r) * mm, startAng=a0, extent=a1 - a0)
                c.drawPath(pa, stroke=1, fill=0)
        elif kind == "poly":
            _, _, pts, closed, fill = it
            pa = c.beginPath()
            pa.moveTo(pts[0][0] * mm, pts[0][1] * mm)
            for x, y in pts[1:]:
                pa.lineTo(x * mm, y * mm)
            if closed:
                pa.close()
            c.drawPath(pa, stroke=1, fill=1 if fill else 0)
        elif kind == "text":
            _, _, x, y, s, h, anchor, angle = it
            c.saveState()
            c.setFont(FONT, h * FONT_K * mm)
            c.translate(x * mm, y * mm)
            if angle:
                c.rotate(angle)
            {"start": c.drawString, "middle": c.drawCentredString, "end": c.drawRightString}[anchor](0, 0, s)
            c.restoreState()
    c.showPage()
    c.save()
    return Path(path)


def dxf(sheet: Sheet, path: Path) -> Path:
    import ezdxf
    from ezdxf.enums import TextEntityAlignment

    doc = ezdxf.new("R2010", setup=True, units=4)  # 4: millimetres
    doc.header["$MEASUREMENT"] = 1
    doc.header["$LTSCALE"] = 1.0
    for name, (w, dash, lt, color) in LAYERS.items():
        doc.layers.add(name, color=color, linetype=lt if lt in doc.linetypes else "CONTINUOUS",
                       lineweight=int(round(w * 100)))
    msp = doc.modelspace()
    align = {"start": TextEntityAlignment.LEFT, "middle": TextEntityAlignment.CENTER,
             "end": TextEntityAlignment.RIGHT}
    for it in sheet.items:
        a = {"layer": it[1]}
        kind = it[0]
        if kind == "line":
            msp.add_line(it[2:4], it[4:6], dxfattribs=a)
        elif kind == "arc":
            _, _, cx, cy, r, a0, a1 = it
            if a1 - a0 >= 359.999:
                msp.add_circle((cx, cy), r, dxfattribs=a)
            else:
                msp.add_arc((cx, cy), r, a0, a1 % 360 if a1 > 360 else a1, dxfattribs=a)
        elif kind == "poly":
            _, _, pts, closed, fill = it
            if fill and len(pts) in (3, 4):
                msp.add_solid(pts if len(pts) == 3 else [pts[0], pts[1], pts[3], pts[2]], dxfattribs=a)
            else:
                msp.add_lwpolyline(pts, close=closed, dxfattribs=a)
        elif kind == "text":
            _, _, x, y, s, h, anchor, angle = it
            t = msp.add_text(s, height=h, rotation=angle, dxfattribs=a)
            t.set_placement((x, y), align=align[anchor])
    doc.saveas(str(path))
    return Path(path)


WRITERS = {"svg": svg, "pdf": pdf, "dxf": dxf}
