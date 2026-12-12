"""A part sheet: front, top, right and isometric in third angle, dimensioned, with a hole table."""
from __future__ import annotations

import math
import re

from . import dims, views as _views
from .dl import Sheet, bounds, fmt, text_box, text_width
from .sheet import SCALES, TB_H, TB_W, TOLERANCE, fit_text, mass_text, new_sheet, scale_text, table, title_block
from .views import AXES, AXIAL, VIEWS, project

G = 24.0  # room for dimensions on the outer sides of the views, sheet mm
GAP = 18.0  # between two views
EDGE = 8.0  # margin on the open sides of the view grid
HOLE_COLS = [("TAG", 10), ("VIEW", 13), ("X", 15), ("Y", 15), ("SIZE", 20), ("DEPTH", 14), ("QTY", 10), ("NOTE", 42)]
ROW = 6.0
FIT = re.compile(r"^(?:[A-Z]{1,2}|[a-z]{1,2})\d{1,2}$")
VIEW_NAMES = {"front": "FRONT", "top": "TOP", "right": "RIGHT"}
# a thread named in a coded part's hole note: "M4 tap", "M4x0.7 tapped", "M5-6H"
TAPPED = re.compile(r"\bM(\d+(?:\.\d+)?)(?:\s*[x×]\s*(\d*\.?\d+))?(?=[^a-z]*(?:tap|thread|-?6h))", re.I)


class Placed:
    """A view on the sheet: X = ox + s * (u - u0), Y = oy + s * (v - v0)."""

    def __init__(self, ox, oy, s, u0, v0, w, h):
        self.ox, self.oy, self.s, self.u0, self.v0 = ox, oy, s, u0, v0
        self.box = (ox, oy, ox + s * w, oy + s * h)

    def p(self, u, v):
        return (self.ox + self.s * (u - self.u0), self.oy + self.s * (v - self.v0))

    def draw(self, sh: Sheet, ents, layer):
        for e in ents:
            if e[0] == "line":
                sh.line(*self.p(e[1], e[2]), *self.p(e[3], e[4]), layer)
            elif e[0] == "arc":
                sh.arc(*self.p(e[1], e[2]), self.s * e[3], e[4], e[5], layer)
            else:
                sh.poly([self.p(*q) for q in e[1]], layer)


def pick_scale(need_w, need_h, fixed_w, fixed_h, avail_w, avail_h) -> float:
    for s in SCALES:
        if s * need_w + fixed_w <= avail_w and s * need_h + fixed_h <= avail_h:
            return s
    return SCALES[-1]


def head_seats(holes: list) -> list:
    """Counterbores: a wider blind hole at the open end of a narrower coaxial one, at most 2.5 times
    as wide, is that hole's head seat (`cbore`: diameter, depth) and gets no row of its own."""
    seated = set()
    for s in sorted(holes, key=lambda g: g["r"]):
        for big in holes:
            if (big is s or id(big) in seated or big["axis"] != s["axis"] or big["at"] != s["at"]
                    or big["through"] or not s["r"] < big["r"] <= 2.5 * s["r"]):
                continue
            if (abs(big["t0"] - s["t1"]) < 1e-3 and big["open"][1]) or (abs(big["t1"] - s["t0"]) < 1e-3 and big["open"][0]):
                s["cbore"] = (2 * big["r"], big["t1"] - big["t0"])
                seated.add(id(big))
                break
    return [g for g in holes if id(g) not in seated]


def hole_ops(design, node) -> list:
    """The `hole` ops of a hand-built part and of the parts grouped in it: (op, axis, drill diameter) each."""
    from ..direct import ops as dops, standards
    shapes = (design.project.data.get("shapes") if design.project is not None else None) or {}
    out = []
    for o in dops.drilled(dops.whole(shapes, (node.meta or {}).get("ops") or [], (str(node.definition)[6:],))):
        try:
            size, kind = o["size"], o["kind"]
            d = (float(size) if not isinstance(size, str) else standards.tap_drill(size) if kind == "tap"
                 else standards.insert(size)[0] if kind == "insert" else standards.clearance(size, o["fit"]))
        except Exception:  # an op the shape command would refuse: the geometry speaks alone
            continue
        out.append((o, max(range(3), key=lambda k: abs(o["dir"][k])), d))
    return out


def op_for(g: dict, hops: list):
    """The op that cut hole `g`: same axis and drill, at its position; a pattern's copies match the
    one op of that drill."""
    near = [(o, i) for o, i, d in hops if i == g["axis"] and abs(d - 2 * g["r"]) < 0.01]
    for o, i in near:
        if all(abs(o["pos"][k] - g["at"][k]) < 0.01 for k in range(3) if k != i):
            return o
    return near[0][0] if len({(o["size"], o["kind"]) for o, _ in near}) == 1 else None


def tap_size(d: float) -> str | None:
    """The ISO coarse thread whose tap drill (direct.standards) is `d` mm, if one is."""
    from ..direct import standards
    return next((m for m in standards.PITCH if abs(standards.tap_drill(m) - d) < 0.01), None)


def axis_text(d) -> str:
    """An oblique hole's drilling direction: its unit vector and its angle to the nearest world axis."""
    i = max(range(3), key=lambda k: abs(d[k]))
    ang = math.degrees(math.acos(min(1.0, abs(d[i]))))
    return f"AXIS ({', '.join(fmt(c) for c in d)}) {fmt(ang)}° TO {'XYZ'[i]}"


def callout(g: dict, notes: dict) -> tuple:
    """(size, depth, note) of one hole as a shop reads it (docs/research/drawings.md, ASME words)."""
    from ..direct import standards
    dia = fmt(2 * g["r"])
    size, depth, note = "Ø" + dia, "THRU" if g["through"] else fmt(g["t1"] - g["t0"]), str(notes.get(dia, ""))
    o = g.get("op")
    m = o["size"] if o is not None and isinstance(o["size"], str) else None
    coded = TAPPED.search(note) if o is None else None  # a coded part names its taps in meta["holes"]
    tm = tap_size(2 * g["r"]) if o is None and not coded else None
    if tm and not note and tm in notes:  # a note keyed by the thread: {"M4": "tap"}
        note = str(notes[tm])
    if tm and re.search(r"\btap|\bthread", note, re.I):  # "tap" on a drill at M4's tap drill: M4
        coded = re.match(r"M(\d+(?:\.\d+)?)()", tm)
    if coded:
        cm, cp = "M" + coded.group(1), coded.group(2)
        pitch = float(cp) if cp else standards.PITCH.get(cm)
        size = f"{cm}x{pitch:g}-6H" if pitch else f"{cm}-6H"
        if pitch:
            g["thread"] = (float(coded.group(1)), pitch, g["t1"] - g["t0"])
            g["r_out"] = max(g["r"], float(coded.group(1)) / 2)
        note = f"TAP DRILL Ø{dia} " + ("THRU" if g["through"] else f"DEEP {depth}")
    elif m and o["kind"] == "tap":  # the thread from the op, the drill as the model cuts it
        pitch = standards.PITCH.get(m)
        size = f"{m}x{pitch:g}-6H" if pitch else f"{m}-6H"
        if pitch:
            g["thread"] = (standards.nominal(m), pitch, o.get("depth") or (g["t1"] - g["t0"]))
            g["r_out"] = max(g["r"], standards.nominal(m) / 2)
        drill = depth
        if o.get("depth") and not g["through"] and \
                abs(g["t1"] - g["t0"] - standards.tap_drill_depth(m, o["depth"])) < 0.01:
            # the model's flat-bottomed hole ends where the drill's point does (standards.tap_drill_depth);
            # a depth on a drawing is that of the full diameter (ASME Y14.5-2009 1.8.10), so the point,
            # which a shop adds by itself, comes off: M4 x 10 is drilled 12.8 deep, not 13.79
            drill = fmt(g["t1"] - g["t0"] - standards.DRILL_POINT * 2 * g["r"])
        note = f"TAP DRILL Ø{dia} " + ("THRU" if g["through"] else f"DEEP {drill}")
        if o.get("depth"):  # a blind thread, even where its drill runs out through the part
            depth = fmt(o["depth"])
    elif m and o["kind"] == "insert":
        note = f"{m} HEAT-SET INSERT"
    elif m and o["kind"] == "countersink":
        note = f"CSK Ø{fmt(standards.countersink(m))} × 90°"
        g["r_out"] = standards.countersink(m) / 2
    elif m and o["kind"] == "clearance":
        note = f"{m} CLEARANCE"
    if FIT.match(note.strip()):  # an ISO 286 fit (H7, G6, JS9) belongs with the size it limits
        from ..lib.fits import text
        cls = note.strip()
        try:
            limits = text(2 * g["r"], cls)  # "+0.015/0"
        except ValueError:  # a class or size lib.fits does not hold (JS9, over 120 mm): the class alone
            limits = ""
        size, note = f"{size} {cls}", limits
    if g.get("cbore"):
        cd, ch = g["cbore"]
        note = f"CBORE Ø{fmt(cd)} DEEP {fmt(ch)}"
        g["r_out"] = cd / 2
    if o is None and g.get("csk") and not note:  # found on the faces (core.recognize.annotate)
        note = f"CSK Ø{fmt(g['csk'][0])} × {g['csk'][1]:g}°"
        g["r_out"] = g["csk"][0] / 2
    if o is None and g.get("into") and g["into"][g["axis"]] * VIEWS[AXIAL[g["axis"]]][0][g["axis"]] > 0:
        note = (note + " " if note else "") + "FAR SIDE"  # drilled from the side the view does not see
    if g.get("oblique"):
        note = (note + " " if note else "") + axis_text(g["oblique"])
    return size, depth, note.upper()


def oblique_rows(shape, found: list | None = None) -> list:
    """Hole rows (as `cylinders` gives them) for the holes core.recognize finds off the world axes:
    each listed in the view nearest its axis, at its entry point, its depth along its own axis."""
    from ..core.recognize import holes as found_holes
    out = []
    for h in found if found is not None else found_holes(shape):
        i = max(range(3), key=lambda k: abs(h["axis"][k]))
        if abs(abs(h["axis"][i]) - 1) < 1e-6:
            continue
        g = {"axis": i, "at": entry(shape, h), "r": h["diameter"] / 2, "hole": True, "full": True,
             "t0": 0.0, "t1": h["depth"], "through": h["kind"] == "through", "open": (True, h["kind"] == "through"),
             "oblique": tuple(h["axis"]), "into": tuple(h["axis"])}
        if h.get("cbore"):
            g["cbore"] = (h["cbore"]["diameter"], h["cbore"]["depth"])
        if h.get("csk"):
            g["csk"] = (h["csk"]["diameter"], h["csk"]["angle"])
        out.append(g)
    return out


def entry(shape, h: dict) -> tuple:
    """Where a recognized hole's axis meets the plane it is drilled into: the point a shop locates.
    core.recognize's `at` is the axis point level with the rim's far reach, r tan(angle) past it on
    a hole entering a face at an angle. The plane is the nearest one the axis crosses within that."""
    at, d = h["at"], h["axis"]
    best = (math.inf, tuple(at))
    for f in shape.faces():
        if f.geom_type.name != "PLANE":
            continue
        c, n = f.center(), f.normal_at()
        nd = n.X * d[0] + n.Y * d[1] + n.Z * d[2]
        if abs(nd) < 1e-6:
            continue
        t = (n.X * (c.X - at[0]) + n.Y * (c.Y - at[1]) + n.Z * (c.Z - at[2])) / nd
        if abs(t) <= h["diameter"] / 2 / abs(nd) + 1e-6 and abs(t) < best[0]:
            best = (abs(t), tuple(round(at[k] + t * d[k], 6) + 0.0 for k in range(3)))
    return best[1]


def has_oblique(shape) -> bool:
    """A cylindrical face whose axis lies along no world axis (`cylinders` passes over those)."""
    from build123d import GeomType
    for f in shape.faces():
        if f.geom_type == GeomType.CYLINDER:
            d = f.axis_of_rotation.direction
            if max(abs(d.X), abs(d.Y), abs(d.Z)) < 0.9999:
                return True
    return False


def hole_rows(holes: list, mn: tuple, meta: dict) -> tuple[list, list]:
    """Table rows and tags: holes of one callout share a letter (A1, A2, B1...), largest first. Every
    row is complete (one hole: its size, depth and note, QTY 1), so a row read alone at the machine
    still says what to drill; the letter groups them."""
    notes = {str(k).lstrip("Ø⌀"): v for k, v in (meta.get("holes") or {}).items()}
    groups: dict = {}
    for g in sorted(holes, key=lambda g: (-g["r"], g["axis"])):
        groups.setdefault(callout(g, notes) + (g["axis"],), []).append(g)
    rows, tags = [], []
    for li, ((size, depth, note, axis), gs) in enumerate(groups.items()):
        view = AXIAL[axis]
        a, b = AXES[view]
        gs.sort(key=lambda g: (g["at"][a], g["at"][b]))
        letter = chr(ord("A") + li % 26) * (1 + li // 26)
        for k, g in enumerate(gs, 1):
            tag = f"{letter}{k}"
            rows.append([tag, VIEW_NAMES[view], fmt(g["at"][a] - mn[a]), fmt(g["at"][b] - mn[b]),
                         size, depth, "1", note])
            tags.append((tag, view, (g["at"][a], g["at"][b]), g["r"], g.get("r_out", g["r"])))
    return rows, tags


def _lines(proj, u0, u1, flip) -> set:
    """A view's entities as a set rounded to 0.01 mm, measured from its left edge or mirrored."""
    out = set()
    for kind, ents in zip("vh", proj):
        for e in ents:
            if e[0] == "line":
                a, b = sorted(((round(u1 - x if flip else x - u0, 2), round(y, 2)) for x, y in ((e[1], e[2]), (e[3], e[4]))))
                out.add((kind, a, b))
            elif e[0] == "arc":
                out.add((kind, round(u1 - e[1] if flip else e[1] - u0, 2), round(e[2], 2), round(e[3], 2)))
            else:
                out.add((kind, "poly", len(e[1])))
    return out


def boss_rows(feats: list, holes: list, mn: tuple, mx: tuple, letters: int) -> tuple[list, list]:
    """Rows for round bosses that stand off the part's centre and around no hole (a pin, a post):
    their position and height, tabulated like the holes (ASME Y14.5 tabular dimensioning)."""
    axes = {(g["axis"], g["at"]) for g in holes}
    groups: dict = {}
    for g in sorted(feats, key=lambda g: (-g["r"], g["axis"])):
        if g["hole"] or not g["full"] or (g["axis"], g["at"]) in axes:
            continue
        a, b = AXES[AXIAL[g["axis"]]]
        if all(abs(g["at"][k] - (mn[k] + mx[k]) / 2) < 1e-3 for k in (a, b)):
            continue  # centred: the part's own round outline, sized by its diameter callout
        groups.setdefault((fmt(2 * g["r"]), fmt(g["t1"] - g["t0"]), g["axis"]), []).append(g)
    rows, tags = [], []
    for li, ((dia, high, axis), gs) in enumerate(groups.items(), letters):
        view = AXIAL[axis]
        a, b = AXES[view]
        gs.sort(key=lambda g: (g["at"][a], g["at"][b]))
        letter = chr(ord("A") + li % 26) * (1 + li // 26)
        for k, g in enumerate(gs, 1):
            rows.append([f"{letter}{k}", VIEW_NAMES[view], fmt(g["at"][a] - mn[a]), fmt(g["at"][b] - mn[b]),
                         "Ø" + dia, "", "1", f"BOSS {high} HIGH"])
            tags.append((f"{letter}{k}", view, (g["at"][a], g["at"][b]), g["r"], g["r"]))
    return rows, tags


def true_circles(proj: dict, feats: list) -> None:
    """A round feature seen end-on is drawn as one circle: the kernel hands back the rim of a hole
    entering a slope as short straight pieces, which read as a polygon."""
    for g in feats:
        if not g["full"]:
            continue
        v = AXIAL[g["axis"]]
        a, b = AXES[v]
        c, r = (g["at"][a], g["at"][b]), g["r"]
        vis, hid = proj[v]
        on = lambda q: 0.9 * r - 1e-3 < math.dist(q, c) < 1.02 * r + 1e-3  # noqa: E731  (a chord sags inward)
        pts = lambda e: [e[1:3], e[3:5]] if e[0] == "line" else e[1] if e[0] == "poly" else []  # noqa: E731
        pieces = [e for e in vis if len(pts(e)) >= 2 and all(on(q) for q in pts(e))
                  and all(math.dist(q0, q1) < r for q0, q1 in zip(pts(e), pts(e)[1:]))]
        turn = 0.0  # angle the pieces sweep together: a full turn is the whole rim
        for e in pieces:
            for q0, q1 in zip(pts(e), pts(e)[1:]):
                d = math.atan2(q1[1] - c[1], q1[0] - c[0]) - math.atan2(q0[1] - c[1], q0[0] - c[0])
                turn += abs((d + math.pi) % (2 * math.pi) - math.pi)
        if turn > 2 * math.pi * 0.98 and not any(e[0] == "arc" and abs(e[3] - r) < 1e-3 and math.dist(e[1:3], c) < 1e-3 for e in vis):
            proj[v] = ([e for e in vis if not any(e is q for q in pieces)] + [("arc", c[0], c[1], r, 0.0, 360.0)], hid)


def fillet_at(vis: list, p: tuple, feats: list):
    """The curve of a view's outline that starts at `p`, where an upright side ends: None when there
    is none, True for an arc (it has its own R callout), and for a spline a quarter arc standing in
    for it (where fillets meet at a corner the kernel draws the outline as one) of the radius of the
    model's fillet face that matches its ends, or True when none does."""
    for e in vis:
        if e[0] == "arc":
            ends = [(e[1] + e[3] * math.cos(math.radians(a)), e[2] + e[3] * math.sin(math.radians(a))) for a in e[4:6]]
        elif e[0] == "poly":
            ends = [tuple(e[1][0]), tuple(e[1][-1])]
        else:
            continue
        if not any(math.dist(q, p) < 1e-3 for q in ends):
            continue
        if e[0] == "arc":
            return True
        far = max(ends, key=lambda q: math.dist(q, p))
        dx, dz = far[0] - p[0], far[1] - p[1]
        r = next((g["r"] for g in feats if not g["full"] and abs(g["r"] - abs(dx)) < 1e-2 and abs(g["r"] - dz) < 1e-2), None)
        if r is None:
            return True
        return ("arc", p[0] + math.copysign(r, dx), p[1], r, *((90.0, 180.0) if dx > 0 else (0.0, 90.0)))
    return None


def section_y(feats: list, mn: tuple, mx: tuple) -> float:
    """The cutting plane of section A-A: the Y that passes through the most round features seen
    from the front (holes and bosses along X or Z), the nearest the middle on a tie."""
    mid = (mn[1] + mx[1]) / 2
    count: dict = {}
    for g in feats:
        if g["full"] and g["axis"] != 1 and mn[1] < g["at"][1] < mx[1]:
            y = round(g["at"][1], 3)
            count[y] = count.get(y, 0) + 1
    return max(count, key=lambda y: (count[y], -abs(y - mid))) if count else mid


def needs_right(proj: dict, mn: tuple, mx: tuple, feats: list) -> bool:
    """False when the right view would repeat the front: a plate (thickness at most a tenth of its
    width), a part whose right view draws no line its front lacks (a disc, a cap), or one showing
    nothing but horizontal lines and full-height uprights; never when a round feature is seen
    end-on only from the right."""
    if any(g["full"] and g["axis"] == 0 for g in feats):
        return True
    if mx[2] - mn[2] <= 0.1 * min(mx[0] - mn[0], mx[1] - mn[1]):  # a plate: its edge once is enough
        return False
    front, right = _lines(proj["front"], mn[0], mx[0], False), _lines(proj["right"], mn[1], mx[1], False)
    if right <= front or _lines(proj["right"], mn[1], mx[1], True) <= front:  # nothing the front lacks
        return False
    vis = proj["right"][0]
    for e in vis:
        if e[0] != "line":
            return True
        if abs(e[2] - e[4]) < 1e-6:
            continue
        lo, hi = sorted((e[2], e[4]))
        if abs(e[1] - e[3]) < 1e-6 and abs(lo - mn[2]) < 1e-3 and abs(hi - mx[2]) < 1e-3:
            continue
        return True
    return False


MACHINED = ("cnc", "mill", "lathe", "turn", "machin", "laser", "waterjet", "plasma", "sheet")
# the FINISH cell when the part names none: the bare surface its process leaves, stated, not "-"
# (the bare words of fab.finish.BARE), so a shop does not have to ask
BARE_FINISH = (("fdm", "AS PRINTED"), ("sla", "AS PRINTED"), ("sls", "AS PRINTED"), ("mjf", "AS PRINTED"),
               ("print", "AS PRINTED"), ("laser", "AS CUT"), ("waterjet", "AS CUT"), ("plasma", "AS CUT"),
               ("cnc", "AS MACHINED"), ("mill", "AS MACHINED"), ("lathe", "AS MACHINED"), ("turn", "AS MACHINED"))


def finish_text(meta: dict, process: str | None) -> str:
    if meta.get("finish"):
        return str(meta["finish"]).upper()
    proc = (process or "").lower()
    return next((t for k, t in BARE_FINISH if k in proc), "-")


def notes_block(sh: Sheet, x: float, top: float, width: float, height: float, notes: list) -> None:
    """A heading and numbered notes, wrapped with a hanging indent into `width` x `height` below
    `top`; the text steps down from 2.5 to 1.8 mm until the block fits."""
    from .sheet import wrap
    for h in (2.5, 2.2, 2.0, 1.8):
        lines = [(0.0, notes[0])]
        for k, note in enumerate(notes[1:], 1):
            lead = f"{k}. "
            ind = text_width(lead, h)
            for j, (txt, _) in enumerate(wrap(note, width - ind, h, lines=6)):
                lines.append((0.0 if j == 0 else ind, (lead if j == 0 else "") + txt))
        if len(lines) * 1.7 * h <= height or h == 1.8:
            break
    for k, (dx, txt) in enumerate(lines):
        s_, hh = fit_text(txt, width - dx, h)
        sh.text(x + dx, top - (k + 1) * 1.7 * h, s_, hh)


def part_sheet(design, node, sheet: str = "A3", project_name: str = "", section: bool | None = None,
               details: list | None = None) -> Sheet:
    """`details`: (view, u, w, r, scale or None) each, in model mm on that view (detail.add_details).
    A feature drawn smaller than detail.LIMIT gets a detail of its own."""
    if node.shape_key is None:
        raise ValueError(f"{node.path or '/'} has no shape to draw: its build failed or it is bought loose "
                         "(anyshape build lists why)")
    shape = design.shape(node)
    sh, fr = new_sheet(sheet)
    bb = shape.bounding_box()
    mn, mx = (bb.min.X, bb.min.Y, bb.min.Z), (bb.max.X, bb.max.Y, bb.max.Z)
    size = [mx[k] - mn[k] for k in range(3)]
    proj = {v: _views.project_key(node.shape_key, shape, v, hidden=v != "iso") for v in VIEWS}
    meta = node.meta or {}
    if section is None:
        section = bool(meta.get("section"))
    feats = _views.cylinders_key(node.shape_key, shape)
    right = needs_right(proj, mn, mx, feats)
    yc = section_y(feats, mn, mx)
    cut_faces = []
    if section:  # full section A-A on the XZ mid-plane replaces the front view; no hidden lines
        from .section import cut
        half, cut_faces = cut(shape, yc)
        proj["front"] = (project(half, "front", hidden=False)[0], [])
    iso_b = bounds(proj["iso"][0]) or (0, 0, 1, 1)
    iso_w, iso_h = iso_b[2] - iso_b[0], iso_b[3] - iso_b[1]

    true_circles(proj, feats)
    hops = hole_ops(design, node)
    holes = head_seats([g for g in feats if g["hole"] and g["full"]])
    for g in holes:
        g["op"] = op_for(g, hops)
    # holes no op cut (an import, a coded part): countersinks and the drilled side from the faces;
    # a mesh, which has no round faces, gets its rows from them; a hole off the world axes its own row
    from ..core.recognize import annotate, table_rows
    if not holes:
        # ponytail: table_rows and oblique_rows each run core.recognize.holes, twice the work on a
        # mesh (1.4 s for 11,000 facets); pass the found holes into table_rows once it takes them
        holes = table_rows(shape) + oblique_rows(shape)
    else:
        bare = [g for g in holes if g["op"] is None]
        if bare:
            annotate(shape, bare)
        if has_oblique(shape):
            holes += oblique_rows(shape)
    for g in holes:
        g.setdefault("op", None)
    rows, tags = hole_rows(holes, mn, meta)
    hole_n = len(rows)
    extra, extra_tags = boss_rows(feats, holes, mn, mx, len({r[0].rstrip("0123456789") for r in rows}))
    rows, tags = rows + extra, tags + extra_tags
    for g in holes:  # a tapped hole seen end-on: the thread's minor circle stands in for the drill rim
        if g.get("thread") and not g.get("oblique"):
            v = AXIAL[g["axis"]]
            c = tuple(g["at"][k] for k in AXES[v])
            proj[v] = tuple([e for e in ents if not (e[0] == "arc" and e[5] - e[4] >= 359.999 and abs(e[3] - g["r"]) < 1e-3
                                                     and math.dist(e[1:3], c) < 1e-3)] for ents in proj[v])

    # where the hole table goes: beside the title block, in a column over it, or across the sheet
    # over it; the place that leaves the views the largest scale wins
    fw = fr[2] - fr[0]
    # a column every row leaves empty, or that says one view for all, is left out of the table
    keep = [i for i in range(len(HOLE_COLS)) if not (i == 1 and len({r[1] for r in rows}) == 1)
            and not (i == 7 and not any(r[7] for r in rows))]
    cols = [HOLE_COLS[i] for i in keep]
    trows = [[r[i] for i in keep] for r in rows]
    tw1 = sum(w for _, w in cols)
    tb_top = fr[1] + TB_H
    need_w = size[0] + (size[1] if right else 0.0)
    best = None
    # a long table may run in two columns and on rows down to 4.5 mm (a 24-hole frame on A4)
    for ncol, row_h in ((1, ROW), (1, 5.0), (2, ROW), (2, 5.0), (1, 4.5), (2, 4.5)) if rows else ((1, ROW),):
        per = -(-len(rows) // ncol)
        tw = ncol * tw1 + (ncol - 1) * 2.0
        th = (per + 1) * row_h + 9.0 if rows else 0.0  # 9: two lines of title over it
        spots = [((fr[0], tb_top + 2, fr[2], fr[3]), None)] if not rows else []
        if rows and fw - TB_W - 4 >= tw:
            spots.append(((fr[0], fr[1] + max(TB_H, th) + 2, fr[2], fr[3]), (fr[2] - TB_W - 4, fr[1])))
        if rows and tb_top + 4 + th <= fr[3] - 2 and tw <= fw:
            spots.append(((fr[0], tb_top + 2, fr[2] - tw - 4, fr[3]), (fr[2], tb_top + 4)))
        if rows and tw <= fw:
            spots.append(((fr[0], tb_top + 4 + th + 2, fr[2], fr[3]), (fr[2], tb_top + 4)))
        for ar, at in spots:
            aw, ah = ar[2] - ar[0], ar[3] - ar[1]
            sc = pick_scale(need_w, size[2] + size[1], G + GAP + EDGE, G + GAP + EDGE, aw, ah) if aw > 0 and ah > 0 else 0.0
            if best is None or (sc, row_h, -ncol, aw * ah) > best[0]:
                best = ((sc, row_h, -ncol, aw * ah), ar, at, ncol, row_h, tw, th, per)
    (s, *_), area, table_at, ncol, row_h, tw, th, per = best
    s = s or SCALES[-1]

    # the principal views set the scale; the isometric takes the larger free region, at the same
    # scale when it fits and at a smaller standard one, labelled, when it does not
    x1, y1 = area[0] + G, area[1] + G
    x2, y2 = x1 + s * size[0] + GAP, y1 + s * size[2] + GAP
    regions = [(x2, y2, area[2] - EDGE, area[3] - EDGE),
               (x2 + s * size[1] + GAP / 2, area[1] + EDGE, area[2] - EDGE, area[3] - EDGE)] if right else [
        (x2, area[1] + EDGE, area[2] - EDGE, area[3] - EDGE)]
    aside = None  # the free space over a hole table standing in a column at the right
    if table_at is not None and table_at[1] != fr[1] and area[2] < fr[2] - tw:
        aside = (fr[2] - tw, table_at[1] + th + 2.0, fr[2] - 2.0, fr[3] - 2.0)
        regions.append(aside)
    pick = (0.0, regions[0], 0.0)
    for reg in regions:
        rw, rh = reg[2] - reg[0], reg[3] - reg[1] - 6.0  # 6: room for a scale label
        if rw <= 0 or rh <= 0:
            continue
        si = next((k for k in SCALES if k <= s and k * iso_w <= rw and k * iso_h <= rh), 0.0)
        if (si, rw * rh) > (pick[0], pick[2]):
            pick = (si, reg, rw * rh)
    si, reg = pick[0] or SCALES[-1], pick[1]
    ix = reg[0] + (reg[2] - reg[0] - si * iso_w) / 2
    iy = reg[1] + 6.0 + (reg[3] - reg[1] - 6.0 - si * iso_h) / 2
    pv = {
        "front": Placed(x1, y1, s, mn[0], mn[2], size[0], size[2]),
        "top": Placed(x1, y2, s, mn[0], mn[1], size[0], size[1]),
        **({"right": Placed(x2, y1, s, mn[1], mn[2], size[1], size[2])} if right else {}),
    }
    if si * max(iso_w, iso_h) >= 25.0:  # a pictorial smaller than 25 mm helps no one: left out
        pv["iso"] = Placed(ix, iy, si, iso_b[0], iso_b[1], iso_w, iso_h)
    # centre the composition in the area; an isometric over the table stays there
    moving = [p for v, p in pv.items() if not (v == "iso" and reg is aside)]
    boxes = [p.box for p in moving]
    u = (min(b[0] for b in boxes) - G, min(b[1] for b in boxes) - G,
         max(b[2] for b in boxes) + EDGE, max(b[3] for b in boxes) + EDGE)
    dx = max(0.0, ((area[0] + area[2]) - (u[0] + u[2])) / 2)
    dy = max(0.0, ((area[1] + area[3]) - (u[1] + u[3])) / 2)
    for p in moving:
        p.ox, p.oy = p.ox + dx, p.oy + dy
        p.box = (p.box[0] + dx, p.box[1] + dy, p.box[2] + dx, p.box[3] + dy)
    smooth: set = set()
    drawn = {}  # the hard visible edges of each view, tangent edges apart: where small features are sought
    mode = design.project.setting("draw.tangent", _views.TANGENT) if design.project is not None else _views.TANGENT
    if mode not in ("thin", "none", "full"):
        raise ValueError(f"settings draw.tangent is {mode!r}: one of thin, none or full")
    for v, pl in pv.items():
        vis, hid = proj[v]
        vis, tan = _views.tangent_split(shape, v, vis)
        smooth.update(id(x) for x in tan)  # a fillet's rim is no feature: it gets no Ø or R callout
        drawn[v] = vis
        if mode == "full":
            vis, tan = vis + tan, []
        pl.draw(sh, vis, "visible")
        if mode == "thin":
            pl.draw(sh, tan, "thin")
        pl.draw(sh, hid, "hidden")
        b = pl.box
        sh.views.append((b[0] - 0.5, b[1] - 0.5, b[2] + 0.5, b[3] + 0.5))
    principal = [v for v in ("front", "top", "right") if v in pv]

    # centre lines: a cross on each round feature seen end-on, its axis where seen from the side
    seen = set()
    for g in feats:
        if not g["full"]:
            continue
        i = g["axis"]
        for v in principal:
            a, b = AXES[v]
            pl = pv[v]
            R = s * g["r"]
            if v == AXIAL[i]:
                cx, cy = pl.p(g["at"][a], g["at"][b])
                key = (v, "x", round(cx, 2), round(cy, 2))
                if key in seen:
                    continue
                seen.add(key)
                e = R + 2.5
                sh.line(cx - e, cy, cx + e, cy, "center")
                sh.line(cx, cy - e, cx, cy + e, "center")
            else:
                along, other = (0, b) if a == i else (1, a)
                lo, hi = g["t0"], g["t1"]
                if along == 0:
                    p0, p1 = pl.p(lo, g["at"][other]), pl.p(hi, g["at"][other])
                    p0, p1 = (p0[0] - 2.5, p0[1]), (p1[0] + 2.5, p1[1])
                else:
                    p0, p1 = pl.p(g["at"][other], lo), pl.p(g["at"][other], hi)
                    p0, p1 = (p0[0], p0[1] - 2.5), (p1[0], p1[1] + 2.5)
                key = (v, "a", round(p0[0], 2), round(p0[1], 2), round(p1[0], 2), round(p1[1], 2))
                if key not in seen:
                    seen.add(key)
                    sh.line(*p0, *p1, "center")

    if cut_faces:
        from .section import hatch
        pl = pv["front"]
        for segs in cut_faces:
            for a, b in hatch([(pl.p(*p), pl.p(*q)) for p, q in segs], 3.0):
                sh.line(*a, *b, "hatch")
        t = pv["top"]
        y = t.p(0.0, yc)[1]
        xa, xb = t.box[0] - 4.0, t.box[2] + 4.0
        sh.line(xa, y, xb, y, "center")
        for xe, d in ((xa, 1.0), (xb, -1.0)):
            sh.line(xe, y, xe + 6.0 * d, y, "frame")  # ISO 128 04.2: wide at the ends
            sh.line(xe, y, xe, y + 7.0, "dim")
            dims.arrow(sh, xe, y + 7.0, math.pi / 2)  # the direction of sight, +Y
            sh.text(xe, y + 8.5, "A", 3.5, "middle")

    if si != s and "iso" in pv:
        ib = pv["iso"].box
        sh.text((ib[0] + ib[2]) / 2, ib[1] - 5.0, f"ISOMETRIC  SCALE {scale_text(si)}", 2.5, "middle")

    # overall extents, each stated once: width and height on the front, depth on the top. An
    # extent that is the diameter of a boss centred on it is left to that boss's diameter callout.
    bosses = [g for g in feats if not g["hole"] and g["full"]]

    def stated(k):
        c = (mn[k] + mx[k]) / 2
        return any(g["axis"] != k and abs(2 * g["r"] - size[k]) < 1e-3 and abs(g["at"][k] - c) < 1e-3 for g in bosses)

    f, t = pv["front"].box, pv["top"].box
    fp = pv["front"]
    # heights of the front outline from the base (a step, a plate under a boss, a wedge's thin end),
    # inside the overall height, on the side where each one stands; the overall height goes on the
    # side of its full-height edge
    ups = [(e[1], *sorted((e[2], e[4]))) for e in proj["front"][0] if e[0] == "line" and abs(e[1] - e[3]) < 1e-6]
    mid = (mn[0] + mx[0]) / 2
    tall = [x for x, z0, z1 in ups if abs(z0 - mn[2]) < 1e-3 and abs(z1 - mx[2]) < 1e-3]
    left = not tall or any(x <= mid for x in tall)
    steps: dict = {}
    corners: list = []  # fillets the outline turns into, as arcs for the R callouts below
    for x, z0, z1 in sorted(ups, key=lambda q: q[0] > mid):  # the outline's two ends only: inside
        if min(abs(x - mn[0]), abs(x - mx[0])) < 1e-3 and abs(z0 - mn[2]) < 1e-3 and z1 < mx[2] - 1e-3:
            bend = fillet_at(proj["front"][0], (x, z1), feats)
            if bend is None:
                steps.setdefault(fmt(z1 - z0), (x, z1))  # them stand tangent edges of fillets
            elif bend is not True:  # a side running into a fillet is sized by its radius, not its height
                corners.append(bend)
    for txt, (x, z1) in sorted(steps.items(), key=lambda q: q[1][1])[:3]:
        on_left = x <= mid
        a, b = fp.p(x, mn[2]), fp.p(x, z1)
        dims.linear(sh, a, b, (f[0] - 10) if on_left else (f[2] + 10), False, txt)
    if not stated(0):
        dims.linear(sh, (f[0], f[1]), (f[2], f[1]), f[1] - 10, True, fmt(size[0]))
    if not stated(2):
        xe = f[0] if left else f[2]
        dims.linear(sh, (xe, f[1]), (xe, f[3]), (xe - 10) if left else (xe + 10), False, fmt(size[2]))
    if not stated(1):
        dims.linear(sh, (t[0], t[1]), (t[0], t[3]), t[0] - 10, False, fmt(size[1]))

    if cut_faces:
        f = pv["front"].box
        for yy in (f[1] - 8.0, f[1] - 22.0, f[1] - 28.0, f[3] + 4.0):
            item = ("text", "text", (f[0] + f[2]) / 2, yy, "SECTION A-A", 3.5, "middle", 0.0)
            if sh.fits(text_box(item)):
                sh.text(*item[2:4], "SECTION A-A", 3.5, "middle")
                break

    # tapped holes as ISO 6410-1 draws them (threads.py): end-on, a thick minor circle and a thin
    # three-quarter major arc; from the side, thin major lines to the thread's end and a thick limit
    # line across it, in section A-A where the plane cuts the hole and dashed where the hole is hidden.
    # The drill's own walls are the thick minor lines from the side.
    from . import threads
    for g in holes:
        # ponytail: an oblique tap is tabled, not drawn; an auxiliary view on its axis would show it
        if not g.get("thread") or g.get("oblique"):
            continue
        d, pitch, deep = g["thread"]
        i = g["axis"]
        hi = g["open"][1] if not (g["open"][0] and g["open"][1] and g.get("op")) else (
            abs(g["op"]["pos"][i] - g["t1"]) <= abs(g["op"]["pos"][i] - g["t0"]))
        deep = min(deep, g["t1"] - g["t0"])
        t0, t1 = (g["t1"], g["t1"] - deep) if hi else (g["t0"], g["t0"] + deep)
        end = not (g["through"] and deep >= g["t1"] - g["t0"] - 1e-3)
        for v in principal:
            a, b = AXES[v]
            pl = pv[v]
            if v == AXIAL[i]:  # the eye is on +Z, -Y or +X: it sees the thread's open face or not
                threads.end_on(sh, pl.p(g["at"][a], g["at"][b]), d, pitch, s, hidden=hi != (i != 1))
                continue
            cut = v == "front" and cut_faces
            if cut and abs(g["at"][1] - yc) > 1e-3:
                continue  # behind the cutting plane: a section shows nothing hidden
            on = (lambda t: pl.p(t, g["at"][b])) if i == a else (lambda t: pl.p(g["at"][a], t))  # noqa: E731
            threads.side(sh, on(t0), on(t1), d, pitch, s, end=end, hidden=not cut, minor=False)

    # hole tags in the view that shows each hole as a circle, outside its widest ring
    for tag, v, (u_, w), r, r_out in tags:
        dims.leader(sh, pv[v].p(u_, w), s * r_out, tag, reach=(0.8, 1.6, 2.6, 4.0, 6.0), tip="none", h=2.5)

    # diameters of round bosses and radii of arcs, largest first, one callout per size per view
    hole_keys = {(v, round(u_, 2), round(w, 2), round(rr, 2)) for _, v, (u_, w), r, r_out in tags for rr in (r, r_out)}
    callouts = 0
    for v in principal:
        pl = pv[v]
        circles: dict = {}
        arcs: dict = {}
        for e in proj[v][0] + (corners if v == "front" else []):
            if e[0] != "arc" or id(e) in smooth:
                continue
            if e[5] - e[4] >= 359.999:
                if (v, round(e[1], 2), round(e[2], 2), round(e[3], 2)) not in hole_keys:
                    circles.setdefault(round(e[3], 2), []).append(e)
            else:
                arcs.setdefault(round(e[3], 2), []).append(e)
        for r, es in sorted(circles.items(), reverse=True)[:4]:
            n = len(es)
            text = (f"{n}X " if n > 1 else "") + "Ø" + fmt(2 * r)
            callouts += dims.leader(sh, pl.p(es[0][1], es[0][2]), s * r, text)
        for r, es in sorted(arcs.items(), reverse=True)[:3]:
            e = es[0]
            mid_a = (e[4] + e[5]) / 2
            span = e[5] - e[4]
            angs = [mid_a] + [mid_a + k * d for d in (span / 4, span / 3) for k in (-1, 1)]
            n = len(es)
            text = (f"{n}X " if n > 1 else "") + "R" + fmt(r)
            callouts += dims.leader(sh, pl.p(e[1], e[2]), s * r, text, angles=angs)

    if rows:
        boxes = []
        for k in range(ncol):  # columns side by side, headers level, the first on the left
            chunk = trows[k * per:(k + 1) * per]
            x1 = table_at[0] - (ncol - 1 - k) * (tw1 + 2.0)
            boxes.append(table(sh, x1, table_at[1] + (per - len(chunk)) * row_h, cols, chunk, row_h=row_h))
        box = boxes[0]
        title = "HOLE TABLE" if len(rows) == hole_n else "HOLE AND BOSS TABLE" if hole_n else "BOSS TABLE"
        view = "" if 1 in keep else rows[0][1] + " "
        from .sheet import wrap
        lines = wrap(f"{title}   X, Y FROM THE LOWER LEFT CORNER OF THE {view}VIEW", ncol * tw1 + (ncol - 1) * 2.0, 2.5)
        for k, (txt, hh) in enumerate(lines):
            sh.text(box[0], box[3] + 1.5 + 4.0 * (len(lines) - 1 - k), txt, hh)

    # general notes: machining ones for parts a shop machines or cuts (docs/research/drawings.md),
    # and for every part, that the 3D model defines what the sheet does not dimension (ASME Y14.41)
    from . import file_stem
    proc = (node.process or "").lower()
    notes = ["NOTES"]
    if any(k in proc for k in MACHINED) or meta.get("roughness"):
        ra = str(meta.get("roughness", "Ra 3.2"))
        notes += ["DEBURR, BREAK EDGES 0.2-0.5.", f"{ra} UNLESS STATED, ISO 21920-1."]
    notes.append(f"UNDIMENSIONED GEOMETRY PER 3D MODEL {file_stem(design, node.path)}.step (ASME Y14.41).")
    beside = table_at is not None and table_at[1] == fr[1]
    right_x = fr[2] - TB_W - 4 - (tw + 4 if beside else 0)
    top = fr[1] + (max(TB_H, th) if beside else TB_H)
    notes_block(sh, fr[0] + 3.0, top - 1.0, right_x - fr[0] - 6.0, top - fr[1] - 2.0, notes)

    p = node.props or {}
    qty = sum(n.qty for n in design.leaves() if n.shape_key == node.shape_key) or 1
    title_block(sh, fr, {
        "owner": (project_name or "-").replace("_", " ").upper(),
        "qty": str(qty),
        "title": node.name.replace("_", " ").upper() or "PART",
        "number": str(meta.get("number") or meta.get("pn") or "-".join(x for x in (project_name, node.path.replace("/", "-")) if x)).upper(),
        "material": node.material or "-",
        "finish": finish_text(meta, node.process),
        "mass": mass_text(p.get("mass_g"), p.get("mass_kind")),
        "tolerance": meta.get("tolerance", TOLERANCE),
        "scale": scale_text(s),
        "rev": meta.get("rev", "A"),
        **({"date": meta["date"]} if meta.get("date") else {}),
    })
    from .detail import add_details, small_features
    dets = add_details(sh, pv, s, details or [], small_features({v: drawn[v] for v in principal}, feats, mn, mx, s),
                       "B" if cut_faces else "A")
    sh.info.update(details=dets, title=node.name, scale=s, scale_text=scale_text(s), iso_scale=si, views=list(pv), holes=rows[:hole_n], bosses=rows[hole_n:],
                   section=bool(cut_faces), qty=qty, callouts=callouts, size=size, heights=sorted(steps))
    return sh
