"""The report as one display list of blocks, and the number formats every writer shares.

Blocks are plain tuples so the three writers (HTML, Markdown, PDF) stay small:

    ("h", level, text)                     heading; level 1 is the title
    ("p", text)                            paragraph
    ("note", text)                         a stated gap or caveat, set apart
    ("list", [text, ...], ordered)         bullet or numbered list
    ("table", head, rows, numeric_cols)    cells are str or Link
    ("img", path, caption[, scale])        a picture file (PNG or SVG); no caption when empty,
                                           `scale` its share of the line (default all)
    ("gallery", [(path, caption), ...])    small pictures in a grid
    ("kv", [(label, value), ...])          a two-column key figure table
    ("break",)                             page break when printed
    ("notes", [(label, cell), ...])        lines under a table: `[1]` and its text, a cell or Link
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Link:
    text: str
    href: str


def sig(v: Any, n: int = 3) -> str:
    """`v` to `n` significant figures, never in scientific notation; integers above 10^n kept whole."""
    if v is None:
        return "unknown"
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return str(v)
    if not math.isfinite(v):
        return str(v)
    if v == 0:
        return "0"
    a = abs(v)
    if a >= 10 ** (n - 1):  # half away from zero: 1086.5 is 1,087, as a message's %.0f of 1086.53 says
        return f"{int(math.copysign(math.floor(a + 0.5), v)):,}"
    d = n - 1 - math.floor(math.log10(a))
    s = f"{v:,.{d}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def mm(v: Any) -> str:
    return "unknown" if v is None else f"{sig(v)} mm"


def mass(g: Any) -> str:
    """Grams below a kilogram, kilograms above, three significant figures."""
    if g is None:
        return "unknown"
    if isinstance(g, (int, float)) and math.isfinite(g) and g:  # 999.9 g rounds to 1 kg, not 1,000 g
        g = round(g, 2 - math.floor(math.log10(abs(g))))
    return f"{sig(g / 1000)} kg" if abs(g) >= 1000 else f"{sig(g)} g"


def usd(v: Any) -> str:
    if v is None:
        return "unknown"
    try:
        v = round(float(v), 2) + 0.0  # + 0.0: a cent's dust below zero is $0.00, not -$0.00
    except (TypeError, ValueError):
        return str(v)
    if not math.isfinite(v):
        return "unknown"
    return f"-${-v:,.2f}" if v < 0 else f"${v:,.2f}"


def size3(s: Any) -> str:
    """`[dx, dy, dz]` as `412 x 300 x 95 mm`."""
    if not s or len(s) < 3 or any(x is None for x in s[:3]):
        return "unknown"
    return " x ".join(sig(x) for x in s[:3]) + " mm"


def point(p: Any) -> str:
    """A position `[x, y, z]` to a tenth of a millimetre: a coordinate's precision is absolute, so
    significant figures would print 258 next to 5.47."""
    if not p or len(p) < 3 or any(not isinstance(x, (int, float)) for x in p[:3]):
        return "unknown"
    return ", ".join(f"{round(x, 1) + 0.0:,.1f}" for x in p[:3]) + " mm"  # + 0.0: no "-0.0"


def num(v: Any, unit: str = "") -> str:
    """A value with its unit, choosing the format the unit calls for."""
    if v is None:
        return ""
    if unit in ("usd", "USD", "$"):
        return usd(v)
    if unit == "g":
        return mass(v)
    if isinstance(v, (list, tuple)):
        return ", ".join(sig(x) for x in v) + (f" {unit}" if unit else "")
    return f"{sig(v)} {unit}".strip()


def plain(v: Any) -> str:
    """Any other value for a person: yes and no for booleans, figures for numbers."""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        return sig(v)
    return "" if v is None else str(v)


def href_ok(href: str) -> bool:
    """Whether an address may be a live link: http, https or mailto, or a path relative to the
    report (a drawing beside it). Never `javascript:` or `data:`: the report opens in the window's
    origin, where one click would run what an offer's address says. Browsers drop spaces and
    control characters inside a scheme, so the test does too."""
    h = "".join(ch for ch in str(href) if ord(ch) > 0x20 and ch != "\x7f").lower()
    scheme, colon, _ = h.partition(":")
    if not colon or "/" in scheme or "?" in scheme or "#" in scheme:
        return True  # no scheme: a path relative to the report, or `//host/...` on its own http(s)
    return scheme in ("http", "https", "mailto")


def safe_links(blocks: list) -> list:
    """`blocks` with every Link whose address is not `href_ok` turned into its plain text."""
    def fix(c):
        return c if not isinstance(c, Link) or href_ok(c.href) else c.text
    out = []
    for b in blocks:
        if b[0] == "table":
            b = (b[0], b[1], [[fix(c) for c in r] for r in b[2]], *b[3:])
        elif b[0] == "notes":
            b = (b[0], [(k, fix(c)) for k, c in b[1]])
        out.append(b)
    return out


def text_of(cell: Any) -> str:
    if isinstance(cell, Link):
        return cell.text
    return "" if cell is None else str(cell)


def tidy(blocks: list, long: int = 30) -> list:
    """Tables say each thing once. A column empty in every row is left out. A long value (over
    `long` characters) that is the same in every row leaves its column for one line under the
    table; one repeated in only some rows becomes a numbered note, `[1]` in its cells and its text,
    a link kept, once under the table. Notes are numbered through the whole document, and a value
    noted once keeps its number wherever it comes back."""
    out, noted = [], {}
    for b in blocks:
        if b[0] != "table" or not b[2]:
            out.append(b)
            continue
        head, rows, numeric = b[1], [list(r) for r in b[2]], b[3]
        keep, notes, marked = [], [], False
        for i, h in enumerate(head):
            cells = [r[i] if i < len(r) else "" for r in rows]
            texts = [text_of(c).strip() for c in cells]
            if all(not t for t in texts):
                continue
            if len(rows) >= 2 and len(set(texts)) == 1 and len(texts[0]) > long and len(head) > 1:
                notes.append((f"{h}, every row:", cells[0]))
                continue
            keep.append(i)
            if i in numeric:
                continue
            for t, c in zip(texts, cells):
                if len(t) > long and texts.count(t) >= 2 and t not in noted:
                    noted[t] = f"[{len(noted) + 1}]"
                    notes.append((noted[t], c))
            for r, t in zip(rows, texts):
                if t in noted and len(t) > long:
                    r[i], marked = noted[t], True
        if len(keep) < len(head) or notes or marked:
            out.append(("table", [head[i] for i in keep], [[r[i] if i < len(r) else "" for i in keep] for r in rows],
                        {j for j, i in enumerate(keep) if i in numeric}))
        else:
            out.append(b)
        if notes:
            out.append(("notes", notes))
    return out
