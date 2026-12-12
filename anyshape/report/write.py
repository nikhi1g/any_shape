"""Three writers of one display list: HTML (prints on paper, pictures inlined), Markdown, PDF."""
from __future__ import annotations

import base64
import html as _h
import os
import re
from pathlib import Path

from .doc import Link, safe_links, text_of

# A number and its unit stay on one line on paper: "67.6 kg" never ends a line at "67.6".
UNIT_GAP = re.compile(r"(?<=\d) (?=[A-Za-z%\u00b0][\w/%\u00b0]{0,5}(?:$|[\s,;.)]))")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
INLINE_MAX = 6_000_000  # bytes; a larger picture is linked, not embedded
MIME = {".png": "image/png", ".svg": "image/svg+xml", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}

CSS = """
@page { size: A4; margin: 15mm 14mm 16mm; }
* { box-sizing: border-box; }
body { font: 9.5pt/1.45 "Helvetica Neue", Helvetica, Arial, sans-serif; color: #1f2328;
  max-width: 182mm; margin: 0 auto; padding: 10mm 0; background: #fff; }
h1 { font-size: 20pt; margin: 0 0 1mm; letter-spacing: -0.01em; }
h2 { font-size: 12.5pt; margin: 7mm 0 2mm; padding-bottom: 1mm; border-bottom: 1.2pt solid #1f2328;
  break-after: avoid; }
h3 { font-size: 10.5pt; margin: 5mm 0 1.5mm; break-after: avoid; }
h4 { font-size: 9.5pt; margin: 4mm 0 1mm; color: #424a53; break-after: avoid; }
p { margin: 1mm 0 2mm; }
table { border-collapse: collapse; width: 100%; margin: 1mm 0 3mm; font-size: 8.4pt; }
thead { display: table-header-group; }
th { text-align: left; font-weight: 600; border-bottom: 0.9pt solid #1f2328; padding: 0.8mm 1.6mm; }
td { border-bottom: 0.4pt solid #d0d7de; padding: 0.8mm 1.6mm; vertical-align: top; }
tr { break-inside: avoid; }
.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.d { white-space: nowrap; }
td a { overflow-wrap: anywhere; word-break: break-all; display: inline-block; min-width: 22mm; }
table.kv { width: auto; min-width: 55%; font-size: 9.5pt; }
table.kv th { border: 0; border-bottom: 0.4pt solid #d0d7de; font-weight: 400; color: #57606a; padding-right: 6mm;
  white-space: nowrap; }
figure { margin: 2mm 0 4mm; break-inside: avoid; }
figure img { max-width: 100%; max-height: 150mm; border: 0.4pt solid #d0d7de; }
figcaption { font-size: 8pt; color: #57606a; margin-top: 1mm; }
.note { border-left: 2pt solid #bf8700; padding: 0.5mm 0 0.5mm 3mm; color: #424a53; }
.fails { color: #b42318; font-weight: 600; } .warning { color: #9a6700; font-weight: 600; }
.passes { color: #1a7f37; } .not-run { color: #57606a; font-style: italic; }
.break { break-after: page; height: 0; }
.gallery { display: grid; grid-template-columns: repeat(4, 1fr); gap: 3mm; margin: 2mm 0 4mm; }
.gallery figure { margin: 0; } .gallery img { width: 100%; max-height: none; }
.sub { color: #57606a; }
.fn { font-size: 8pt; color: #424a53; margin: 0 0 0.8mm; }
a { color: #0550ae; text-decoration: none; }
code { font: 8.5pt Menlo, Consolas, monospace; }
@media print { body { padding: 0; } a { color: inherit; } }
"""


def _inline(s: str) -> str:
    """Escape, then turn `code` spans into <code>."""
    parts = _h.escape(s).split("`")
    return "".join(f"<code>{p}</code>" if i % 2 else p for i, p in enumerate(parts))


def _cell(c, out_dir: Path) -> str:
    if isinstance(c, Link):
        href = c.href if "://" in c.href else c.href
        return f'<a href="{_h.escape(href, quote=True)}">{_inline(c.text)}</a>'
    s = text_of(c)
    if s in ("fails", "warning", "passes", "not run"):
        return f'<span class="{s.replace(" ", "-")}">{s}</span>'
    return _inline(s)


def _date(c) -> str:
    """A date cell keeps on one line: a browser would break 2026-12-12 at its hyphens."""
    return ' class="d"' if isinstance(c, str) and DATE.fullmatch(c) else ""


def _img_src(path: Path, out_dir: Path) -> str:
    path = Path(path)
    try:
        if path.is_file() and path.stat().st_size <= INLINE_MAX and path.suffix.lower() in MIME:
            return f"data:{MIME[path.suffix.lower()]};base64," + base64.b64encode(path.read_bytes()).decode()
    except OSError:
        pass
    return _h.escape(_rel(path, out_dir), quote=True)


def _rel(path: Path, out_dir: Path) -> str:
    try:
        return os.path.relpath(Path(path).resolve(), Path(out_dir).resolve())
    except ValueError:
        return str(path)


def html(blocks: list, out_dir: Path, title: str) -> str:
    blocks = safe_links(blocks)
    o = ['<!doctype html><html lang="en"><head><meta charset="utf-8">',
         f"<title>{_h.escape(title)}</title><style>{CSS}</style></head><body>"]
    for b in blocks:
        t = b[0]
        if t == "h":
            o.append(f"<h{b[1]}>{_inline(b[2])}</h{b[1]}>")
        elif t == "p":
            o.append(f"<p>{_inline(b[1])}</p>")
        elif t == "note":
            o.append(f'<p class="note">{_inline(b[1])}</p>')
        elif t == "list":
            tag = "ol" if b[2] else "ul"
            o.append(f"<{tag}>" + "".join(f"<li>{_inline(x)}</li>" for x in b[1]) + f"</{tag}>")
        elif t == "kv":
            o.append('<table class="kv">' + "".join(
                f"<tr><th>{_inline(k)}</th><td>{_inline(v)}</td></tr>" for k, v in b[1]) + "</table>")
        elif t == "table":
            head, rows, numeric = b[1], b[2], b[3]
            cls = lambda i: ' class="n"' if i in numeric else ""  # noqa: E731
            o.append("<table><thead><tr>" + "".join(f"<th{cls(i)}>{_inline(h)}</th>" for i, h in enumerate(head))
                     + "</tr></thead><tbody>")
            for r in rows:
                o.append("<tr>" + "".join(f"<td{cls(i) or _date(c)}>{_cell(c, out_dir)}</td>" for i, c in enumerate(r))
                         + "</tr>")
            o.append("</tbody></table>")
        elif t == "img":
            w = f' style="width: {b[3] * 100:.0f}%"' if len(b) > 3 and b[3] else ""
            o.append(f'<figure><img src="{_img_src(b[1], out_dir)}" alt="{_h.escape(b[2] or Path(b[1]).stem)}"{w}>'
                     + (f"<figcaption>{_inline(b[2])}</figcaption>" if b[2] else "") + "</figure>")
        elif t == "gallery":
            o.append('<div class="gallery">' + "".join(
                f'<figure><img src="{_img_src(p, out_dir)}" alt="{_h.escape(c)}"><figcaption>{_inline(c)}'
                f"</figcaption></figure>" for p, c in b[1]) + "</div>")
        elif t == "notes":
            o.append("".join(f'<p class="fn">{_inline(k)} {_cell(c, out_dir)}</p>' for k, c in b[1]))
        elif t == "break":
            o.append('<div class="break"></div>')
    o.append("</body></html>\n")
    return "\n".join(o)


_MD_TEXT = str.maketrans({c: "\\" + c for c in "\\|<>*#&"} | {"\r": " ", "\n": " "})
_MD_CODE = str.maketrans({"|": "\\|", "\r": " ", "\n": " "})  # in a table cell GFM reads `\|` in code as `|`
_MD_LINE = str.maketrans({"\r": " ", "\n": " "})  # outside a table a code span shows a backslash as typed
_MD_MARK = re.compile(r"(?<![0-9A-Za-z])_|_(?![0-9A-Za-z])|\]\(")  # emphasis `_`, a link's `](`; wheel_hub, [1] stay
_MD_LEAD = re.compile(r"^(?:[-+](?=\s|$)|-{3,}|~{3,}|\d{1,9}(?=[.)](?:\s|$)))")  # opens a list, a rule or a fence


def _md(s, cell: bool = False, lead: bool = True) -> str:
    """Design text as literal Markdown on one line: no tag is HTML, no pipe ends a cell, no `*_#` or
    link is markup. `code` spans stay code, as `_inline` keeps them in the HTML; an unpaired backtick
    is text. Text that starts a block (`lead`, not a `cell`) cannot open a list, a rule, a fence or an
    indented code block."""
    def text(t: str) -> str:
        return _MD_MARK.sub(lambda m: "\\" + m.group(), t.translate(_MD_TEXT))
    s = str(s).replace("\r\n", "\n")
    lead = lead and not cell
    if lead:
        s = s.lstrip()
    parts = s.split("`")
    if len(parts) % 2 == 0:
        out = text(s).replace("`", "\\`")
    else:
        code = _MD_CODE if cell else _MD_LINE
        out = "`".join(p.translate(code) if i % 2 else text(p) for i, p in enumerate(parts))
    m = lead and _MD_LEAD.match(out)
    if not m:
        return out
    return "\\" + out if not m.group()[0].isdigit() else m.group() + "\\" + out[m.end():]


def markdown(blocks: list, out_dir: Path) -> str:
    blocks = safe_links(blocks)
    o = []
    for b in blocks:
        t = b[0]
        if t == "h":
            o.append("#" * b[1] + " " + _md(b[2], lead=False))
        elif t == "p":
            o.append(_md(b[1]))
        elif t == "note":
            o.append("> " + _md(b[1]))
        elif t == "list":
            o.append("\n".join(f"{i + 1}. {_md(x)}" if b[2] else f"- {_md(x)}" for i, x in enumerate(b[1])))
        elif t == "kv":
            o.append("| | |\n|---|---|\n" + "\n".join(f"| {_md(k, True)} | {_md(v, True)} |" for k, v in b[1]))
        elif t == "table":
            head, rows, numeric = b[1], b[2], b[3]
            o.append("| " + " | ".join(_md(h, True) for h in head) + " |\n|"
                     + "|".join("---:" if i in numeric else "---" for i in range(len(head))) + "|\n"
                     + "\n".join("| " + " | ".join(
                         f"[{_md(c.text, True)}]({c.href})" if isinstance(c, Link) else _md(text_of(c), True) for c in r)
                         + " |" for r in rows))
        elif t == "img":
            o.append(f"![{_md(b[2], lead=False)}]({_rel(b[1], out_dir)})")
        elif t == "gallery":
            o.append(" ".join(f"![{_md(c, lead=False)}]({_rel(p, out_dir)})" for p, c in b[1]))
        elif t == "notes":
            o.append("\n\n".join(f"{k} " + (f"[{_md(c.text)}]({c.href})" if isinstance(c, Link) else _md(text_of(c)))
                                  for k, c in b[1]))
        elif t == "break":
            o.append("---")
        o.append("")
    return "\n".join(o)


def pdf(blocks: list, path: Path, title: str) -> Path:
    """The same document through reportlab, A4, for a shop that wants one file to print."""
    blocks = safe_links(blocks)
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm as MM
    from reportlab.platypus import (CondPageBreak, Image, KeepTogether, ListFlowable, ListItem, PageBreak,
                                    Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

    ss = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=ss["BodyText"], fontName="Helvetica", fontSize=8.8, leading=11.5)
    small = ParagraphStyle("s", parent=body, fontSize=7.4, leading=9)
    smallb = ParagraphStyle("sb", parent=small, fontName="Helvetica-Bold")
    note = ParagraphStyle("n", parent=body, textColor=colors.HexColor("#424a53"), leftIndent=8,
                          borderPadding=(0, 0, 0, 4))
    # Headings do not use keepWithNext: it moves a heading and a whole gallery or table to the next
    # page when they do not fit, leaving half a page blank. A heading instead asks for room for
    # what follows it to start (`room`), and breaks the page only when that much is not left.
    hs = {1: ParagraphStyle("h1", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=18, alignment=0,
                            spaceAfter=4),
          2: ParagraphStyle("h2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=12, spaceBefore=10),
          3: ParagraphStyle("h3", parent=ss["Heading3"], fontName="Helvetica-Bold", fontSize=10, spaceBefore=6),
          4: ParagraphStyle("h4", parent=ss["Heading4"], fontName="Helvetica-Bold", fontSize=9, spaceBefore=4)}
    width = A4[0] - 28 * MM

    def picture(p: Path, scale: float = 1.0):
        """(width, height) of a picture at its place in the report, `scale` of the line at most, or
        None when it will not load."""
        try:
            from reportlab.lib.utils import ImageReader
            iw, ih = ImageReader(str(p)).getSize()
        except Exception:  # noqa: BLE001
            return None
        w = min(width * scale, iw)
        h = w * ih / iw
        return (w * 150 * MM / h, 150 * MM) if h > 150 * MM else (w, h)

    def room(i: int, depth: int = 0) -> float:
        """Height that block `i` needs to start on this page: a picture whole, a gallery's first
        row, a table's head and first rows, a heading and what starts after it."""
        if i >= len(blocks):
            return 0.0
        b = blocks[i]
        if b[0] == "img":
            s = picture(Path(b[1]), _scale(b)) if Path(b[1]).suffix.lower() in (".png", ".jpg", ".jpeg") else None
            return (s[1] + (12 if b[2] else 2)) if s else 14.0
        if b[0] == "gallery":
            return width / 4 * 0.8 + 12
        if b[0] == "h" and depth < 2:
            return 24.0 + room(i + 1, depth + 1)
        return 26 * MM if b[0] in ("table", "kv", "list") else 14 * MM

    def esc(s: str) -> str:
        parts = UNIT_GAP.sub("&nbsp;", _h.escape(s)).split("`")
        return "".join(f'<font face="Courier">{p}</font>' if i % 2 else p for i, p in enumerate(parts))

    def cell(c, st):
        if isinstance(c, Link):
            return Paragraph(f'<link href="{_h.escape(c.href, quote=True)}" color="#0550ae">{esc(c.text)}</link>', st)
        return Paragraph(esc(text_of(c)), st)

    rule = colors.HexColor("#d0d7de")
    path = Path(path)
    story = []
    for i, b in enumerate(blocks):
        t = b[0]
        if t == "h":
            if b[1] > 1:
                story.append(CondPageBreak(min(24.0 + room(i + 1), 170 * MM)))
            story.append(Paragraph(esc(b[2]), hs[min(b[1], 4)]))
        elif t == "p":
            story.append(Paragraph(esc(b[1]), body))
        elif t == "note":
            story.append(Paragraph(esc(b[1]), note))
        elif t == "list":
            story.append(ListFlowable([ListItem(Paragraph(esc(x), body)) for x in b[1]],
                                      bulletType="1" if b[2] else "bullet", leftIndent=12, bulletFontSize=7))
        elif t in ("kv", "table"):
            if t == "kv":
                data = [[Paragraph(esc(k), small), Paragraph(esc(v), body)] for k, v in b[1]]
                story.append(Spacer(1, 3))
                tbl = Table(data, colWidths=[45 * MM, width - 45 * MM], hAlign="LEFT")
            else:
                head, rows, numeric = b[1], b[2], b[3]
                data = [[Paragraph(esc(h), smallb) for h in head]] + [[cell(c, small) for c in r] for r in rows]
                tbl = Table(data, repeatRows=1, hAlign="LEFT", colWidths=_widths(head, rows, width))
                for i in numeric:
                    tbl.setStyle(TableStyle([("ALIGN", (i, 0), (i, -1), "RIGHT")]))
            tbl.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.3, rule),
                                     ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                     ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]
                                    + ([("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.black)] if t == "table" else [])))
            story += [tbl, Spacer(1, 4)]
        elif t == "img":
            p = Path(b[1])
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg"):
                s = picture(p, _scale(b))
                if s:
                    story.append(KeepTogether([Image(str(p), *s, hAlign="LEFT" if _scale(b) < 1 else "CENTER")]
                                              + ([Paragraph(esc(b[2]), small)] if b[2] else [])))
                else:  # a picture that will not load is named, not fatal
                    story.append(Paragraph(esc(f"{b[2] or 'Picture'}: {p.name}"), small))
            else:
                story.append(Paragraph(f'{esc(b[2] or "Picture")}: <link href="{_h.escape(_rel(p, path.parent), quote=True)}" '
                                       f'color="#0550ae">{esc(_rel(p, path.parent))}</link>', small))
        elif t == "gallery":
            cells = []
            for p, c in b[1]:
                p = Path(p)
                try:
                    from reportlab.lib.utils import ImageReader
                    iw, ih = ImageReader(str(p)).getSize()
                    w = width / 4 - 6
                    cells.append([Image(str(p), w, w * ih / iw), Paragraph(esc(c), small)])
                except Exception:  # noqa: BLE001
                    cells.append([Paragraph(esc(c), small)])
            grid = [cells[i:i + 4] + [""] * (4 - len(cells[i:i + 4])) for i in range(0, len(cells), 4)]
            if grid:
                story += [Table(grid, colWidths=[width / 4] * 4, hAlign="LEFT",
                                style=TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")])), Spacer(1, 4)]
        elif t == "notes":
            for k, c in b[1]:
                story.append(Paragraph(f"{esc(k)} " + (f'<link href="{_h.escape(c.href, quote=True)}" color="#0550ae">'
                                                       f"{esc(c.text)}</link>" if isinstance(c, Link)
                                                       else esc(text_of(c))), small))
            story.append(Spacer(1, 4))
        elif t == "break":
            story.append(PageBreak())

    def foot(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#57606a"))
        canvas.drawString(14 * MM, 8 * MM, title)
        canvas.drawRightString(A4[0] - 14 * MM, 8 * MM, f"page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=14 * MM, rightMargin=14 * MM,
                            topMargin=14 * MM, bottomMargin=16 * MM, title=title)
    doc.build(story, onFirstPage=foot, onLaterPages=foot)
    return path


def _scale(b: tuple) -> float:
    """An `img` block's share of the line: its fourth element, else all of it."""
    return float(b[3]) if len(b) > 3 and b[3] else 1.0


def _widths(head: list, rows: list, width: float, char: float = 4.5, pad: float = 13.0,
            word: int = 22) -> list[float]:
    """Column widths: each at least its longest unbreakable word (so no word is split), the rest of
    the line shared in proportion to how much more each column's text wants. A "word" longer than
    `word` characters is an address or a file path: it may break, or it would crowd every other
    column into splitting its words."""
    n = len(head)
    cols = [[UNIT_GAP.sub("\0", text_of(head[i]))] + [UNIT_GAP.sub("\0", text_of(r[i])) for r in rows if i < len(r)]
            for i in range(n)]
    raw = [max((len(w) for t in c for w in t.split()), default=1) for c in cols]
    least = [pad + char * min(r, word) for r in raw]
    over = sum(least) - width
    for i in (i for i in range(n) if raw[i] > word):  # still too wide: addresses give way first
        if over <= 0:
            break
        give = min(over, least[i] - (pad + char * 8))
        least[i] -= give
        over -= give
    want = [pad + char * min(max((len(t) for t in c), default=1), 70) for c in cols]
    want = [max(a, b) for a, b in zip(least, want)]
    if sum(least) >= width:
        return [width * x / sum(least) for x in least]
    extra = sum(want) - sum(least)
    if extra <= 0 or sum(want) <= width:
        return [w * width / sum(want) for w in want] if sum(want) > width else \
            [w + (width - sum(want)) * w / sum(want) for w in want]
    share = (width - sum(least)) / extra
    return [a + (b - a) * share for a, b in zip(least, want)]


def append_pdfs(path: Path, extra: list) -> int:
    """Add the pages of `extra` PDFs (the drawings) after the report, so a shop prints one file.
    Returns the pages added. Needs pypdf; without it the drawings stay separate files."""
    extra = [Path(p) for p in extra if Path(p).suffix.lower() == ".pdf" and Path(p).is_file()]
    if not extra:
        return 0
    from pypdf import PdfWriter

    w = PdfWriter(clone_from=str(path))
    n = 0
    for p in extra:
        before = len(w.pages)
        w.append(str(p), outline_item=p.stem)
        n += len(w.pages) - before
    tmp = Path(path).with_suffix(".pdf.tmp")
    with open(tmp, "wb") as f:
        w.write(f)
    tmp.replace(path)
    return n
