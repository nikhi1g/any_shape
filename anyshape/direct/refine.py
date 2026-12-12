"""`shape refine NAME [--apply]`: a rough hand build turned into a clean part, as ops with reasons.

Deterministic: the same ops give the same proposals in the same order. Each proposal is one change
to the ops; `--apply` writes each as its own undo step. What the refiner reads but leaves alone is
reported with why. Every change is built before it is proposed: one that breaks the build is
reported instead, so the result always builds.

The rules, in order:
1. holes: a cylinder cut through the body, or a hole op of a bare diameter, near an ISO 273
   clearance (through) or an ISO 261 tap drill (blind) becomes a hole op of that metric size. A
   diameter equal to a screw's own (3 for M3) gets the normal clearance: the screw would not pass it.
2. sizes within 2 percent of a whole or half millimetre are rounded to it.
3. walls under the process minimum (box sides, cylinder, extrude height, rib, shell) are raised to
   the minimum rounded up to the next half millimetre.
4. a primitive that ends up a separate body, under FLOAT_MAX from the rest, moves along the
   shortest line into contact.
5. outside vertical edges (sharp, convex, between flat faces at least FLAT_MIN x r wide) get a 1 mm
   fillet.
6. a printed part gets a 0.5 mm chamfer on the edges on the bed (against the first layer's
   spread, the elephant foot).
The kernel is loaded only by `propose`; importing this module does not load it.
"""
from __future__ import annotations

import copy
import json
import math

from . import ops, standards

SNAP_MM = 0.3  # a hole this close to a standard size is that size (estimate: under one drill size step at M3 to M6)
SNAP_REL = 0.1  # and within 10 percent of it, so a small hole is not pulled to a far size (estimate)
NOMINAL_MM = 0.05  # a hole this close to a screw's own diameter was drawn as the screw (estimate)
NOMINAL_MAX = 4  # up to M4; a 5, 6, 8 or 10 mm hole is as often for a shaft, rod or pin: left alone (estimate)
ROUND_REL = 0.02  # from the request: within 2 percent of a whole or half millimetre
FILLET_R = 1  # mm, from the request
BED_CHAMFER = 0.5  # mm, from the request
GAP_NEAR = 0.2  # mm, from the request: a gap under this is a near touch
FLOAT_MAX = 5.0  # mm: a separate body farther than this may be meant apart; reported, not moved (estimate)
FLAT_MIN = 3  # a face beside a filleted edge runs on this many radii from it: a flat is left between two (estimate)
FIT_ORDER = ("normal", "close", "loose")  # on a tie, the fit a person most often means

# keys of each op that are sizes, rounded by rule 2
SIZES = {"box": ("size",), "wedge": ("size",), "cylinder": ("d", "h"), "sphere": ("d",), "cone": ("d1", "d2", "h"),
         "prism": ("d", "h"), "torus": ("d1", "d2"), "extrude": ("h",), "fillet": ("r",), "chamfer": ("d", "d2"),
         "shell": ("t",), "rib": ("t",), "sheet": ("t",)}
WALLS = {"box": ("size",), "cylinder": ("d", "h"), "extrude": ("h",), "rib": ("t",), "shell": ("t",)}
MOVABLE = ("box", "cylinder", "sphere", "cone", "wedge", "prism", "torus")
UNREAD = ("import", "shape", "text", "emboss", "sweep", "loft", "draft", "stretch")  # ops no rule reads


# -- pure rules: numbers in, the standard or rounded number out -----------------------------------
def half(v: float) -> float | None:
    """The whole or half millimetre within ROUND_REL of v, or None when v is one already or none is near."""
    m = round(v * 2) / 2
    if m <= 0 or abs(v - m) < 1e-9 or abs(v - m) > ROUND_REL * m + 1e-12:
        return None
    return int(m) if m == int(m) else m


def clearance_for(d: float) -> tuple[str, str, float, str] | None:
    """(size, fit, standard diameter, why) of a through hole of diameter d, or None."""
    for m in standards.CLEARANCE:
        if abs(d - standards.nominal(m)) <= NOMINAL_MM:
            if standards.nominal(m) > NOMINAL_MAX:
                return None
            return m, "normal", standards.clearance(m, "normal"), (
                f"{_n(d)} mm is the {m} screw's own diameter, which it does not pass; ISO 273 normal clearance")
    err, _k, m, fit, v = min((round(abs(d - v), 6), FIT_ORDER.index(fit), m, fit, v) for m, row in standards.CLEARANCE.items()
                             for fit, v in zip(standards.FITS, row))
    if err <= SNAP_MM and err <= SNAP_REL * v:
        return m, fit, v, f"{_n(d)} mm is {_n(round(err, 3))} mm from the ISO 273 {fit} clearance of {m}, {_n(v)} mm"
    return None


def tap_for(d: float) -> tuple[str, float, str] | None:
    """(size, tap drill, why) of a blind hole of diameter d, or None."""
    err, m, v = min((round(abs(d - standards.tap_drill(m)), 6), m, standards.tap_drill(m)) for m in standards.PITCH)
    if err <= SNAP_MM and err <= SNAP_REL * v:
        return m, v, (f"{_n(d)} mm is {_n(round(err, 3))} mm from the {m} tap drill {_n(v)} mm (ISO 261 pitch, "
                      "diameter minus pitch); depth is now the thread, the drill runs on where there is material")
    return None


def _unsnapped(d: float) -> str:
    """Why a through hole of diameter d keeps its size."""
    m = next((m for m in standards.CLEARANCE if abs(d - standards.nominal(m)) <= NOMINAL_MM), None)
    if m:
        return (f"as likely for a shaft, rod or pin as for an {m} screw; kept as drawn (shape edit with size={m} "
                "for a screw's clearance)")
    return f"no metric clearance within {_n(SNAP_MM)} mm; kept as drawn"


def _n(x: float) -> str:
    return ops.n(x)


def words(ch: dict) -> str:
    """The change as the words `shape add` and `shape edit` take: `size=M3 fit=normal`."""
    d = ch.get("add") or ch.get("replace") or ch.get("edit") or {}
    out = []
    for k, v in d.items():
        if isinstance(v, list) and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
            out.append(f"{k}={','.join(_n(x) for x in v)}")
        elif isinstance(v, (list, dict)):
            out.append(f"{k}={json.dumps(v, separators=(',', ':'))}")
        else:
            out.append(f"{k}={'' if v is None else v}")
    return " ".join(out)


def _process(spec: dict) -> dict | None:
    from ..lib import processes
    try:
        return processes.get(spec.get("process")) if spec.get("process") else None
    except Exception:  # noqa: BLE001 - an unknown process: the rules that need one are reported, not run
        return None


# -- applying a change: to a list of ops (to try it), or to the project (to keep it) ----------------
def _index(work: list, op_id: str) -> int:
    for i, o in enumerate(work):
        if o.get("id") == op_id:
            return i
    raise KeyError(op_id)


def applied(work: list, ch: dict) -> list:
    """A copy of the ops with the change made."""
    out = copy.deepcopy(work)
    if "add" in ch:
        out.append(ops.check({"id": ch["id"], **ch["add"]}))
        return out
    i = _index(out, ch["id"])
    if "replace" in ch:
        out[i] = ops.check({"id": ch["id"], **ch["replace"]})
    else:
        merged = {**out[i], **ch["edit"]}
        out[i] = ops.check({k: v for k, v in merged.items() if v is not None})
    return out


def apply(project, name: str, ch: dict) -> str:
    """Make one change in the project data (the caller saves: one undo step); the op id it touched."""
    from . import edit
    spec = edit.get(project, name)
    if "add" in ch:
        kv = {k: v for k, v in ch["add"].items() if k != "op"}
        return edit.add_op(project, name, ch["add"]["op"], kv)
    if "replace" in ch:
        i = edit._index(spec, ch["id"])
        spec["ops"][i] = ops.check({"id": ch["id"], **ch["replace"]})
    else:
        edit.edit_op(project, name, ch["id"], ch["edit"])
    return ch["id"]


# -- the refiner ------------------------------------------------------------------------------------
class _Run:
    """The ops being refined, the changes taken and what was left alone."""

    def __init__(self, spec: dict, base_dir):
        self.base_dir = base_dir
        self.work = [copy.deepcopy(o) for o in spec.get("ops", []) if isinstance(o, dict)]
        self.seq = max([spec.get("seq", 0)] + [int(str(o.get("id", ""))[1:]) for o in self.work
                                                if str(o.get("id", ""))[1:].isdigit()])
        self.changes: list[dict] = []
        self.kept: list[dict] = []
        f: list = []
        ops.build(self.work, base_dir, f)
        self.errors = sum(1 for x in f if x.severity == "error")

    def build(self, work: list | None = None, findings: list | None = None):
        return ops.build(self.work if work is None else work, self.base_dir, [] if findings is None else findings)

    def take(self, ch: dict, quiet: bool = False) -> bool:
        """Keep the change when the ops still build with no new error; else report it (unless quiet)."""
        if "add" in ch:
            ch["id"] = f"a{self.seq + 1}"
        try:
            trial = applied(self.work, ch)
        except (ops.OpError, KeyError) as e:
            self.kept.append({"id": ch.get("id"), "reason": f"{ch['what']} {words(ch)}: not done, {e}"})
            return False
        f: list = []
        body = self.build(trial, f)
        errs = [x for x in f if x.severity == "error"]
        if body is None or len(errs) > self.errors:
            if quiet:
                return False
            why = errs[-1].msg if errs else "nothing is left to build"
            self.kept.append({"id": ch.get("id"), "reason": f"{ch['what']} {words(ch)}: not done, it breaks the build ({why})"})
            return False
        self.work = trial
        if "add" in ch:
            self.seq += 1
        self.changes.append(ch)
        return True


def propose(spec: dict, base_dir=".") -> tuple[list[dict], list[dict]]:
    """(changes, kept) for one shape. A change: {what, id, reason, and one of edit, replace, add}."""
    r = _Run(spec, base_dir)
    proc = _process(spec)
    _holes(r)
    _sizes(r)
    if proc is None:
        r.kept.append({"id": None, "reason": f"process {spec.get('process') or 'not set'}: walls and the bed chamfer "
                       "are not checked; shape set NAME process=fdm (or cnc_mill, sla, ...)"})
    else:
        _walls(r, proc)
    _contact(r)
    _fillets(r)
    if proc is not None and proc.get("family") == "additive":
        _bed(r)
    for o in r.work:
        if o.get("op") in UNREAD:
            r.kept.append({"id": o.get("id"), "reason": f"{o['op']}: the refiner does not read it; check it by eye"})
    f: list = []
    r.build(None, f)
    for x in f:
        if x.code == "direct.thin":
            r.kept.append({"id": x.msg.split(" ", 1)[0], "reason": f"{x.msg}; {x.hint}"})
    return r.changes, r.kept


def _full(o: dict) -> dict | None:
    try:
        return ops.full(o)
    except ops.OpError:
        return None


def _holes(r: _Run) -> None:
    for o in list(r.work):
        fo = _full(o)
        if fo is None:
            continue
        oid = o.get("id")
        if fo["op"] == "hole" and not isinstance(fo["size"], str):
            d, through = fo["size"], fo["depth"] is None
            if through:
                pick = clearance_for(d)
                if pick:
                    m, fit, _v, why = pick
                    r.take({"what": "hole", "id": oid, "edit": {"size": m, "fit": fit, "kind": None}, "reason": why})
                    continue
            else:
                pick = tap_for(d)
                if pick:
                    m, _v, why = pick
                    r.take({"what": "hole", "id": oid, "edit": {"size": m, "kind": "tap", "fit": None}, "reason": why})
                    continue
            r.kept.append({"id": oid, "reason": f"hole {_n(d)} mm: " + (_unsnapped(d) if through else
                           f"no metric tap drill within {_n(SNAP_MM)} mm; kept as drawn")})
        elif fo["op"] == "cylinder" and fo["hole"]:
            _cylinder_hole(r, o, fo)


def _cylinder_hole(r: _Run, o: dict, fo: dict) -> None:
    """A cylinder cut that goes through the body becomes a hole op on the same axis."""
    oid, d, h = o.get("id"), fo["d"], fo["h"]
    R = ops.rotation_matrix(fo["rot"])
    a = [R[0][2], R[1][2], R[2][2]]
    top = [round(p + c * h, 6) + 0.0 for p, c in zip(fo["pos"], a)]
    down = [round(-c, 9) + 0.0 for c in a]
    i = _index(r.work, oid)
    plain = {"op": "hole", "size": d, "pos": top, **({"dir": down} if down != [0, 0, -1] else {})}
    try:
        cut = r.build(r.work[:i + 1])
        drilled = r.build(r.work[:i] + [ops.check({"id": oid, **plain})])
        through = cut is not None and drilled is not None and abs(cut.volume - drilled.volume) <= 1e-6 * max(1.0, cut.volume)
    except Exception:  # noqa: BLE001 - the kernel cannot say: leave it
        through = False
    # ponytail: a blind cylinder cut is reported, not converted: its hole op needs a pos on the surface it
    # starts from, which the cylinder does not name. Upgrade: find that face with the kernel (the cylinder's
    # end that is outside the body) and write a hole op with depth= from it.
    if not through:
        r.kept.append({"id": oid, "reason": f"cylinder cut d={_n(d)}: blind or not straight through; make it a hole "
                       "op with depth= by hand"})
        return
    pick = clearance_for(d)
    if pick is None:
        r.kept.append({"id": oid, "reason": f"cylinder cut d={_n(d)}: {_unsnapped(d)}"})
        return
    m, fit, _v, why = pick
    r.take({"what": "hole", "id": oid, "replace": {**plain, "size": m, "fit": fit},
            "reason": f"a cylinder cut through the body is a drilled hole: {why}"})


def _sizes(r: _Run) -> None:
    # ponytail: positions are not moved with the sizes they sit on, so rounding a plate under a blind hole
    # whose pos was on the old top fails its build and is reported, not made. Upgrade: move each pos that lay
    # on a face the rounding moved by the same amount, in the same change.
    for o in list(r.work):
        fo = _full(o)
        if fo is None:
            continue
        edit: dict = {}
        for k in SIZES.get(fo["op"], ()):
            v = o.get(k)
            if isinstance(v, list):
                new = [half(x) if half(x) is not None else x for x in v]
                if new != v:
                    edit[k] = new
            elif isinstance(v, (int, float)) and not isinstance(v, bool) and half(v) is not None:
                edit[k] = half(v)
        if isinstance(o.get("profile"), list):
            prof = copy.deepcopy(o["profile"])
            for s in prof:
                for k in ("w", "h", "d"):
                    if isinstance(s.get(k), (int, float)) and half(s[k]) is not None:
                        s[k] = half(s[k])
            if prof != o["profile"]:
                edit["profile"] = prof
        if edit:
            was = ", ".join(f"{k} {words({'edit': {k: o[k]}}).split('=', 1)[1]}" for k in edit)
            r.take({"what": "round", "id": o.get("id"), "edit": edit,
                    "reason": f"{was}: within {_n(ROUND_REL * 100)} percent of a whole or half millimetre"})


def _walls(r: _Run, proc: dict) -> None:
    mw = float(proc["min_wall_mm"])
    fact = proc.get("facts", {}).get("min_wall_mm", {})
    target = math.ceil(mw * 2 - 1e-9) / 2
    target = int(target) if target == int(target) else target
    src = f"{proc['key']} minimum wall {_n(mw)} mm ({fact.get('kind', 'estimate')}, {fact.get('source', 'processes.json')})"
    for o in list(r.work):
        fo = _full(o)
        if fo is None or fo.get("hole") or fo["op"] not in WALLS:
            continue
        edit: dict = {}
        for k in WALLS[fo["op"]]:
            v = fo[k]
            if isinstance(v, list):
                if min(v) < mw - 1e-9:
                    edit[k] = [target if x < mw - 1e-9 else x for x in v]
            elif v < mw - 1e-9:
                edit[k] = target
        if edit:
            r.take({"what": "wall", "id": o.get("id"), "edit": edit,
                    "reason": f"under the {src}; raised to {_n(target)} mm, the next half millimetre"})


def _contact(r: _Run) -> None:
    for o in list(r.work):
        fo = _full(o)
        if fo is None or fo["op"] not in MOVABLE or fo.get("hole"):
            continue
        i = _index(r.work, o.get("id"))
        try:
            before, after = r.build(r.work[:i]), r.build(r.work[:i + 1])
            if before is None or after is None or len(after.solids()) <= len(before.solids()):
                continue
            tool = r.build([{k: v for k, v in o.items() if k != "id"}])
            gap, pa, pb = tool.distance_to_with_closest_points(before)
        except Exception:  # noqa: BLE001 - the kernel cannot say: leave it
            continue
        if gap <= 1e-9:
            continue
        if gap > FLOAT_MAX:
            r.kept.append({"id": o.get("id"), "reason": f"{fo['op']}: a separate body {_n(round(gap, 3))} mm from the rest, "
                           f"over {_n(FLOAT_MAX)} mm; it may be meant apart: move it, or join it with a rib"})
            continue
        move = [b - a for a, b in zip(pa, pb)]
        pos = [round(p + m, 4) + 0.0 for p, m in zip(fo["pos"], move)]
        kind = "nearly touches" if gap < GAP_NEAR else "floats over"
        if r.take({"what": "contact", "id": o.get("id"), "edit": {"pos": pos},
                   "reason": f"{kind} the body before it, {_n(round(gap, 3))} mm away (a separate solid); moved along "
                             "the shortest line into contact"}):
            joined = r.build(r.work[:i + 1])
            if joined is None or len(joined.solids()) > len(before.solids()):  # it touches nothing after all: undo it
                ch = r.changes.pop()
                r.work = applied(r.work, {"id": ch["id"], "edit": {"pos": fo["pos"]}})
                r.kept.append({"id": o.get("id"), "reason": f"{kind} the body before it; moving it did not join it, kept"})


def _sharp_vertical_edges(body) -> tuple[list, int]:
    """Midpoints of the outside vertical edges a fillet of FILLET_R fits, and how many others were
    too narrow for one. Outside: sharp, convex, between two flat faces."""
    owners: dict = {}  # each edge, by the kernel's identity (hash and IsSame), and the faces it bounds
    for f in body.faces():
        for e in f.edges():
            owners.setdefault(e, []).append(f)
    pts, narrow = [], 0
    for e, fs in owners.items():
        if e.geom_type.name != "LINE" or e.length < 1e-6 or abs((e.end_point() - e.start_point()).normalized().Z) < 0.999:
            continue
        faces: list = []
        for f in fs:  # a seam edge bounds the same face twice
            if not any(f.wrapped.IsSame(g.wrapped) for g in faces):
                faces.append(f)
        if len(faces) != 2 or any(f.geom_type.name != "PLANE" for f in faces):
            continue
        mid = e.center()
        n1, n2 = (f.normal_at(mid) for f in faces)
        if abs(n1.dot(n2)) > 0.99:  # flat across, or a knife edge
            continue
        eps = 0.05
        convex = not body.is_inside(mid + (n1 - n2) * eps) and not body.is_inside(mid + (n2 - n1) * eps)
        if not convex:
            continue
        # where the wall allows: each face runs on FLAT_MIN radii from the edge, measured in the face
        # (square to the edge, just under its surface), so a thin wall's two corners are not both rounded
        reach = FLAT_MIN * FILLET_R
        wide = all(body.is_inside(mid + (-nb + na * na.dot(nb)).normalized() * reach - na * eps)
                   for na, nb in ((n1, n2), (n2, n1)))
        if not wide:
            narrow += 1
            continue
        pts.append([int(v) if v == int(v) else v for v in (round(c, 3) + 0.0 for c in (mid.X, mid.Y, mid.Z))])
    return sorted(pts), narrow


def _fillets(r: _Run) -> None:
    body = r.build()
    if body is None:
        return
    try:
        pts, narrow = _sharp_vertical_edges(body)
    except Exception as e:  # noqa: BLE001 - the kernel cannot say: no fillet
        r.kept.append({"id": None, "reason": f"outside vertical edges: not read ({type(e).__name__}); no fillet added"})
        return
    if narrow:
        r.kept.append({"id": None, "reason": f"{narrow} outside vertical edge{'s' if narrow > 1 else ''}: a face beside "
                       f"it under {_n(FLAT_MIN * FILLET_R)} mm wide, too narrow for a {_n(FILLET_R)} mm fillet; kept sharp"})
    def change(group: list) -> dict:
        return {"what": "fillet", "id": None, "add": {"op": "fillet", "r": FILLET_R, "edges": {"near": group}},
                "reason": f"{len(group)} sharp outside vertical edge{'s' if len(group) > 1 else ''}: a {_n(FILLET_R)} mm "
                          "fillet takes the sharp corner off and the stress out of it"}
    if pts and not r.take(change(pts), quiet=len(pts) > 1):
        for p in pts:  # all at once failed: each edge on its own, so the ones that can take it do
            r.take(change([p]))


def _bed(r: _Run) -> None:
    if r.build() is None or any(o.get("op") == "chamfer" and o.get("edges") == "bottom" for o in r.work):
        return
    r.take({"what": "chamfer", "id": None, "add": {"op": "chamfer", "d": BED_CHAMFER, "edges": "bottom"},
            "reason": f"a printed part: a {_n(BED_CHAMFER)} mm chamfer on the edges on the bed keeps the first "
                      "layer's spread (elephant foot) inside the outline"})
