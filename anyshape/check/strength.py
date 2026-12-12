"""`strength`: each made part that carries a stated load, analysed by `anyshape.sim.fea` at that load, its
peak von Mises stress judged against its material's yield. Safety factor below 2 warns, below 1 is an error.
It runs on request (`anyshape check --only strength`), since a solve costs seconds a part.

A part is loaded by its meta: `load_n` (N), `load_dir` (unit direction, default [0, 0, -1]), `load_on` (face
selector, default "top") and `fixed` (default "bottom"), selectors as `fea.solve` reads them.
A joint with `effort` also loads each made part it moves: a slider's effort as a force along the joint
axis (its frame's z), any other kind's as a couple about it, spread over the whole face of the part that
is nearest the joint origin (the face a hub, a horn or a flange bears on), the part held at its meta
`fixed`, or without one at the face on its far side from the joint (`_far_side`), where a link passes
its effort on. The finding states that face and the hold.
ponytail: the effort enters through one whole face, found from the joint origin and not from the part's
named ports, so a hub smaller than that face is flattered; the far-side hold gives a link the joint's
full couple along its whole length (the most its section sees) but knows nothing of a part pivoted at
its middle, which falls back to `bottom`; and only the moved parts are loaded, not the ones that carry
the reaction. Trigger: a driven part whose mating face is much larger than its hub, or a bellcrank.
A patch of 5 mm about the origin was tried first: on a 10 mm mesh it is one facet, and the peak it gives
(213 MPa in the laundry arm's upper link under 1.96 N*m) is the mesh's, not the part's.
"""
from __future__ import annotations

import math

from ..model import Finding

WARN_SF, ERROR_SF = 2.0, 1.0


def _number(v):
    """`v` as a finite float, or None."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _judge(n, r: dict, said: str, out: list) -> None:
    """The finding for one solved part: its safety factor against yield, or why it is not judged."""
    peak = _number(r.get("stress_peak_mpa"))
    sf = r.get("safety_factor_layers") or r.get("safety_factor")
    if peak is None or sf is None or not math.isfinite(sf):
        why = ("the solve gave no finite stress" if peak is None else
               "material has no yield strength" if not r.get("yield_mpa") else "the load raises no stress in the part")
        out.append(Finding("info", "strength.skipped", n.path, f"{why}: not judged"))
        return
    # the stress is computed; the factor is only as good as the yield it is judged against: a material
    # whose strength is an estimate, or a printed part's half strength across layers (an estimate), makes
    # the safety factor an estimate too
    mat = r.get("material_kind", "datasheet")
    layers = " across printed layers (half the yield, an estimate)" if r.get("safety_factor_layers") else ""
    kind = "estimate" if layers or mat == "estimate" else "computed"
    msg = (f"{peak:.3g} MPa peak against yield {r['yield_mpa']:.3g} MPa {said}: safety factor {sf:.3g}{layers}; "
           f"simulated by linear static FEA (linear isotropic, small strain, no contact), mesh {r['mesh_size']:.3g} mm, "
           f"material {mat}")
    notes = [str(w) for w in r.get("warn") or []]  # the solver's own doubts (a peak on a held face, one
    if notes:  # element through a wall) belong beside the number they qualify
        msg += "; note: " + "; ".join(notes)
    sev, code, lim = (("error", "strength.yield", ERROR_SF) if sf < ERROR_SF else
                      ("warn", "strength.low", WARN_SF) if sf < WARN_SF else ("info", "strength.ok", WARN_SF))
    out.append(Finding(sev, code, n.path, msg, round(float(sf), 3), lim, "", kind,
                       hint="" if sev == "info" else "thicken the part where the peak is, or a stronger material"))


def strength(design) -> list[Finding]:
    """One finding per made part with `meta.load_n`: its safety factor against yield, with the mesh size
    and the assumptions stated. A load that cannot be read (not a finite number, a direction with no
    length) is an error for that part: a part said to carry a load is never passed over in silence."""
    loaded = [n for n in design.leaves(("made",)) if (n.meta or {}).get("load_n")]
    driven = _driven(design)
    if not loaded and not driven:
        return [Finding("info", "strength.none", "", "no made part carries a load (meta load_n): nothing analysed",
                        hint="set meta load_n, load_on and fixed on a part that carries a load")]
    from ..sim import fea

    out: list[Finding] = []
    for n in loaded:
        m = n.meta
        f = _number(m["load_n"])
        if not f:
            out.append(Finding("error", "strength.input", n.path,
                               f"meta load_n is {m['load_n']!r}, not a finite number of newtons: not analysed",
                               hint="set load_n to the load in N"))
            continue
        raw = m.get("load_dir", (0, 0, -1))
        try:
            d = [_number(c) for c in raw]
        except TypeError:
            d = []
        norm = sum(c * c for c in d) ** 0.5 if len(d) == 3 and None not in d else 0.0
        if not norm > 0:
            out.append(Finding("error", "strength.input", n.path,
                               f"meta load_dir is {raw!r}, not a direction [x, y, z] with a length: not analysed",
                               hint="set load_dir to the way the load pushes, such as [0, 0, -1]"))
            continue
        on, fixed = m.get("load_on", "top"), m.get("fixed", "bottom")
        try:
            r = fea.solve(design, n.path, fixed=fixed, loads=[{"force": [f * c / norm for c in d], "on": on}])
        except (Exception, SystemExit) as e:  # keep judging the other parts
            out.append(Finding("error", "strength.skipped", n.path, f"not analysed: {type(e).__name__}: {e}",
                               hint=f"`anyshape sim fea {n.path}` reproduces it"))
            continue
        _judge(n, r, f"at {f:.4g} N on {on}, {fixed} held", out)
    for n, load, label in driven:
        if load is None:
            out.append(Finding("error", "strength.input", n.path, f"{label}: not analysed"))
            continue
        fixed = (n.meta or {}).get("fixed")
        far = _far_side(design, n, load) if fixed is None else None
        r = err = None
        for hold, held in ([(far, "the face on the far side of the part held")] if far else []) + \
                [(fixed or "bottom", f"{fixed or 'bottom'} held")]:
            try:
                r = fea.solve(design, n.path, fixed=hold, loads=[load])
                break
            except Exception as e:  # no face there, or the same face as the joint's: the next hold
                err = e
        if r is None:
            out.append(Finding("error", "strength.skipped", n.path,
                               f"{label} not analysed: {type(err).__name__}: {err}"))
            continue
        at = "on the face nearest the joint origin" if isinstance(load["on"], dict) else "on top"
        _judge(n, r, f"under {label} {at}, {held}", out)
    return out


def _far_side(design, n, load: dict):
    """A hold for a driven part that states none: the face where the line from the joint origin through
    the part's middle leaves its box, which is where a link passes its effort on (its next joint, its
    load). None when the joint sits at the part's middle (a wheel on its hub): no side is the far one."""
    from . import geo
    on = load.get("on")
    box = geo.world_box(design, n)
    if not isinstance(on, dict) or box is None:
        return None
    o = [float(v) for v in on["near"]]
    c = [(box[i] + box[i + 3]) / 2 for i in range(3)]
    d = [c[i] - o[i] for i in range(3)]
    diag = sum((box[i + 3] - box[i]) ** 2 for i in range(3)) ** 0.5
    if sum(x * x for x in d) ** 0.5 < 0.1 * diag:
        return None
    t = min(((box[i + 3] if d[i] > 0 else box[i]) - c[i]) / d[i] for i in range(3) if abs(d[i]) > 1e-9)
    return {"near": [c[i] + t * d[i] for i in range(3)]}


def _driven(design):
    """(made part, fea load, label) for each made part under a joint with `effort`: a slider's effort as a
    force along the joint axis (frame z), a revolute's as a couple about it, at the joint's origin."""
    out = []
    for n in design.leaves(("made",)):
        parts = n.path.split("/")
        for i in range(len(parts), 0, -1):
            a = design.node("/".join(parts[:i]))
            j = getattr(a, "joint", None) or {}
            if j.get("effort") is None:
                continue
            try:  # the attachment frame is in the parent's coordinates; fea works in the design frame
                from ..sim import kinematics as kin
                up = design.node("/".join(parts[:i - 1])) if i > 1 else design.root
                hw = kin.mat(up.world) @ kin.mat(j["frame"])
                org, ax = [float(v) for v in hw[:3, 3]], [float(v) for v in hw[:3, 2]]
            except Exception:
                org, ax = None, [0.0, 0.0, 1.0]
            on = {"near": org} if org else "top"
            e = _number(j["effort"])
            if e is None:
                out.append((n, None, f"joint {a.path} effort is {j['effort']!r}, not a finite number"))
                break
            if not e:
                break  # no effort, no load
            if j.get("kind") == "slider":
                load, unit = {"force": [e * c for c in ax], "on": on}, "N"
            else:
                load, unit = {"torque": [e * 1000 * c for c in ax], "on": on}, "N*m"
            out.append((n, load, f"joint {a.path} effort {e:g} {unit}"))
            break
    return out
