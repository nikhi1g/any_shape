"""Circular detail views (ISO 128-3 style): a thin circle lettered on the parent view, the
geometry inside it clipped and enlarged elsewhere on the sheet, labelled DETAIL A (5:1) with the
detail's own scale.

`detail` works on polylines and gives SVG; `add_details` works on a part sheet's display list, so
the SVG, PDF and DXF all carry the detail, and `small_features` finds what needs one: anything
drawn under LIMIT mm on the sheet.
"""
import math

SCALES = (2, 5)
STYLE = 'fill="none" stroke="black" stroke-width="0.35"'


def _fmt(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".")


def _clip_seg(a, b, c, r):
    """Part of segment a-b inside circle (c, r), or None."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    fx, fy = a[0] - c[0], a[1] - c[1]
    A = dx * dx + dy * dy
    if A == 0:
        return None
    B = 2 * (fx * dx + fy * dy)
    C = fx * fx + fy * fy - r * r
    disc = B * B - 4 * A * C
    if disc <= 0:
        return None
    s = math.sqrt(disc)
    t0, t1 = max(0.0, (-B - s) / (2 * A)), min(1.0, (-B + s) / (2 * A))
    if t0 >= t1:
        return None
    p = lambda t: (a[0] + t * dx, a[1] + t * dy)
    return p(t0), p(t1), (t0 > 0 or t1 < 1)


def clip(view, c, r):
    """Segments of view inside the circle, and how many were cut by its edge."""
    segs, cut = [], 0
    for line in view:
        for a, b in zip(line, line[1:]):
            got = _clip_seg(a, b, c, r)
            if got:
                segs.append(got[:2])
                cut += got[2]
    return segs, cut


def detail(view, c, r, scale=2, label="A", at=(0.0, 0.0)):
    """Return (detail_svg_group, parent_circle_svg_group, clipped_edge_count).

    The detail is centred at `at`, enlarged by `scale` (2 or 5).
    """
    if scale not in SCALES:
        raise ValueError(f"scale must be one of {SCALES}")
    segs, cut = clip(view, c, r)
    k = scale
    tx = lambda p: (at[0] + (p[0] - c[0]) * k, at[1] + (p[1] - c[1]) * k)
    lines = "".join(
        f'<line x1="{_fmt(tx(p)[0])}" y1="{_fmt(tx(p)[1])}" x2="{_fmt(tx(q)[0])}" y2="{_fmt(tx(q)[1])}"/>'
        for p, q in segs)
    R = r * k
    body = (f'<g class="detail" {STYLE}>{lines}'
            f'<circle cx="{_fmt(at[0])}" cy="{_fmt(at[1])}" r="{_fmt(R)}" stroke-dasharray="3 1.5"/>'
            f'<text x="{_fmt(at[0])}" y="{_fmt(at[1] + R + 6)}" font-size="3.5" text-anchor="middle" '
            f'stroke="none" fill="black">DETAIL {label} ({scale}:1)</text></g>')
    mark = (f'<g class="detail-mark" {STYLE}>'
            f'<circle cx="{_fmt(c[0])}" cy="{_fmt(c[1])}" r="{_fmt(r)}" stroke-dasharray="3 1.5"/>'
            f'<text x="{_fmt(c[0] + r * 0.8)}" y="{_fmt(c[1] - r * 0.8 - 1)}" font-size="3.5" '
            f'stroke="none" fill="black">{label}</text></g>')
    return body, mark, cut


# ---- detail views on a part sheet (display list `dl.Sheet`, +Y up, angles counter-clockwise) ----

LIMIT = 2.0  # sheet mm: a feature drawn smaller than this gets a detail of its own
COPIED = ("visible", "hidden", "center", "thin", "hatch")  # what a detail repeats; dimensions and text stay


def _clip_arc(cx, cy, R, a0, a1, c, r):
    """Angle ranges of an arc inside circle (c, r), and whether the circle cut it."""
    d = math.dist((cx, cy), c)
    cuts = []
    if d > 1e-12 and abs(R - r) < d < R + r:
        base = math.degrees(math.atan2(c[1] - cy, c[0] - cx))
        half = math.degrees(math.acos(max(-1.0, min(1.0, (R * R + d * d - r * r) / (2 * R * d)))))
        cuts = sorted(t for t in (a0 + (base + k * half - a0) % 360 for k in (-1, 1)) if a0 < t < a1)
    ends = [a0] + cuts + [a1]
    keep = [(u, w) for u, w in zip(ends, ends[1:])
            if math.dist((cx + R * math.cos(math.radians((u + w) / 2)), cy + R * math.sin(math.radians((u + w) / 2))), c) < r]
    if len(keep) > 1 and a1 - a0 >= 359.999 and keep[0][0] == a0 and keep[-1][1] == a1:  # one arc across 0 deg
        keep = [(keep[-1][0], keep[0][1] + 360.0)] + keep[1:-1]
    return keep, bool(cuts and keep)


def copy_into(sh, c, r, k, at, home) -> int:
    """Repeat the sheet's geometry inside circle (c, r) of the view box `home`, `k` times larger about
    `at`. Returns how many entities the circle cut."""
    T = lambda x, y: (at[0] + (x - c[0]) * k, at[1] + (y - c[1]) * k)  # noqa: E731
    near = (home[0] - 3, home[1] - 3, home[2] + 3, home[3] + 3)
    inside = lambda *ps: any(near[0] <= x <= near[2] and near[1] <= y <= near[3] for x, y in ps)  # noqa: E731
    cut = 0
    for it in list(sh.items):
        if it[1] not in COPIED:
            continue
        segs = []
        if it[0] == "line":
            segs = [(it[2:4], it[4:6])]
        elif it[0] == "poly":
            pts = it[2] + ([it[2][0]] if it[3] else [])
            segs = list(zip(pts, pts[1:]))
        elif it[0] == "arc" and inside((it[2], it[3])):
            pieces, was = _clip_arc(*it[2:7], c, r)
            for u, w in pieces:
                sh.arc(*T(it[2], it[3]), it[4] * k, u, w, it[1])
            cut += was
        for a, b in segs:
            got = inside(a, b) and _clip_seg(a, b, c, r)
            if got:
                sh.line(*T(*got[0]), *T(*got[1]), it[1])
                cut += got[2]
    return cut


def place(sh, R, label, h, near):
    """The free spot nearest `near` for a detail circle of radius R with its label under it."""
    from .dl import text_width
    fr = sh.info.get("frame", (0, 0, sh.w, sh.h))
    half = max(R, text_width(label, h) / 2) + 1.0
    box = lambda x, y: (x - half, y - R - 4.0 - 1.4 * h, x + half, y + R + 1.0)  # noqa: E731
    step = 4.0
    spots = [(fr[0] + i * step, fr[1] + j * step) for i in range(int((fr[2] - fr[0]) / step) + 1)
             for j in range(int((fr[3] - fr[1]) / step) + 1)]
    spots.sort(key=lambda q: math.dist(q, near))
    return next((q for q in spots if sh.fits(box(*q), pad=2.0)), None)


def small_features(drawn: dict, feats: list, mn: tuple, mx: tuple, s: float) -> list:
    """(size mm, view, (u, w) model point) of each feature drawn smaller than LIMIT on the sheet: a
    round one seen end-on, or a gap between two parallel visible edges (a groove, a step, a slot)
    that is not the part's own overall extent. Smallest first."""
    from .views import AXES, AXIAL
    out = []
    for g in feats:
        v = AXIAL[g["axis"]]
        if g["full"] and v in drawn and 2 * g["r"] * s < LIMIT:
            a, b = AXES[v]
            out.append((2 * g["r"], v, (g["at"][a], g["at"][b])))
    for v, ents in drawn.items():
        a, b = AXES[v]
        groups: dict = {}
        for e in ents:
            if e[0] != "line":
                continue
            dx, dy = e[3] - e[1], e[4] - e[2]
            L = math.hypot(dx, dy)
            if L < 1e-6:
                continue
            ang = math.atan2(dy, dx) % math.pi
            ang = 0.0 if ang > math.pi - 1e-6 else ang
            cs, sn = math.cos(ang), math.sin(ang)
            off = -sn * e[1] + cs * e[2]
            t0, t1 = sorted((cs * e[1] + sn * e[2], cs * e[3] + sn * e[4]))
            groups.setdefault(round(ang, 4), []).append((off, t0, t1))
        for ang, ls in groups.items():
            cs, sn = math.cos(ang), math.sin(ang)
            corners = [(x, y) for x in (mn[a], mx[a]) for y in (mn[b], mx[b])]
            lo, hi = min(-sn * x + cs * y for x, y in corners), max(-sn * x + cs * y for x, y in corners)
            ls.sort()
            for i, (o1, p0, p1) in enumerate(ls):
                for o2, q0, q1 in ls[i + 1:]:
                    gap = o2 - o1
                    if gap * s >= LIMIT:
                        break
                    if gap < 1e-3 or min(p1, q1) - max(p0, q0) < 1e-3 or (abs(o1 - lo) < 1e-3 and abs(o2 - hi) < 1e-3):
                        continue
                    t, o = (max(p0, q0) + min(p1, q1)) / 2, (o1 + o2) / 2
                    out.append((gap, v, (cs * t - sn * o, sn * t + cs * o)))
    return sorted(out, key=lambda f: (f[0], f[1]))


def add_details(sh, pv: dict, s: float, asked: list, auto: list, first: str = "A") -> list:
    """Draw the details `asked` ((view, u, w, r, scale or None) each, model mm) and one for the
    smallest of the `auto` features; return what was drawn. An asked detail without room is an
    error; an automatic one is left out."""
    from .sheet import SCALES, scale_text
    up = sorted(x for x in SCALES if x > s * 1.0001)
    out, letter = [], ord(first)
    jobs = [(v, u, w, r, S, True) for v, u, w, r, S in asked]
    if auto:
        size, v, (u, w) = auto[0]  # ponytail: one automatic detail a sheet; more crowd small sheets
        S = next((x for x in up if x >= 2 * s and size * x >= 2 * LIMIT), up[-1] if up else None)
        if S:
            r = min(max(4 * size * s, 5.0), 12.0, 35.0 * s / S) / s
            jobs.append((v, u, w, r, S, False))
    for v, u, w, r, S, must in jobs:
        if v not in pv:
            raise ValueError(f"detail: no {v} view on this sheet; one of {', '.join(x for x in pv if x != 'iso')}")
        S = S or next((x for x in up if x >= 2 * s), None)
        if not S or S <= s * 1.0001:
            raise ValueError(f"detail: its scale must enlarge the sheet's {scale_text(s)}")
        pl = pv[v]
        c, rp, k = pl.p(u, w), r * s, S / s
        box = pl.box
        if not (box[0] - rp < c[0] < box[2] + rp and box[1] - rp < c[1] < box[3] + rp):
            if must:
                raise ValueError(f"detail: {u:g},{w:g} is off the {v} view")
            continue
        label = chr(letter)
        text = f"DETAIL {label} ({scale_text(S)})"
        R = rp * k
        at = place(sh, R, text, 3.5, c)
        if at is None:
            if must:
                raise ValueError(f"detail {label}: no room for a {2 * R:.0f} mm circle on this sheet; "
                                 "a larger --sheet or a smaller radius")
            continue
        cut = copy_into(sh, c, rp, k, at, box)
        sh.arc(*c, rp, layer="thin")
        sh.arc(*at, R, layer="thin")
        sh.views.append((at[0] - R, at[1] - R, at[0] + R, at[1] + R))
        sh.text(at[0], at[1] - R - 3.0 - 3.5, text, 3.5, "middle")
        from .dims import leader
        leader(sh, c, rp, label, tip="none", h=3.5, reach=(0.8, 1.6, 2.6, 4.0, 6.0))
        out.append({"label": label, "view": v, "at": (round(u, 3), round(w, 3)), "r": round(r, 3), "scale": S,
                    "scale_text": scale_text(S),
                    "auto": not must, "cut": cut, "sheet_at": at})
        letter += 1
    return out
