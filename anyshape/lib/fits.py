"""Engineering fits: ISO 286 limits of size for the common hole and shaft classes, the fit two of
them make, and allowances for printed (FDM) holes.

    from anyshape.lib import fits
    fits.limits(25, "H7")        # {"upper": 0.021, "lower": 0.0, "max": 25.021, "min": 25.0, ...}
    fits.fit(25, "H7/g6")        # {"min_clearance": 0.007, "max_clearance": 0.041, "type": "clearance", ...}
    fits.text(10, "H7")          # "+0.015/0": the limits a drawing prints after Ø10 H7
    fits.printed("slide")        # {"allowance": 0.4, "kind": "estimate", "source": ...}

Classes: holes E, F, G, H (grades 5 to 11), K, M, N (6 to 8) and P (6 to 11); shafts e, f, g, h,
k, m, n, p (5 to 11); nominal 1 to 120 mm. H7, H8, H11, g6, h6, k6, p6, f7 and e8 are among them,
and K7, M7, N7 for bearing housings. Values in mm; the arithmetic is in whole um.

How the limits are computed (ISO 286-1:1988, Annex A, the bases of the system):
- D is the geometric mean of the size step that holds the nominal size, sqrt(lo * hi), steps
  (0) 1-3, 3-6, 6-10, 10-18, 18-30, 30-50, 50-80, 80-120 mm, each over lo up to and including hi.
- Standard tolerance factor i = 0.45 * D^(1/3) + 0.001 * D (um).
- Tolerance IT5 to IT11 = 7, 10, 16, 25, 40, 64, 100 times i, rounded to 1 um under 100 um and to
  10 um above.
- Fundamental deviations (um): e es = -11 D^0.41, f es = -5.5 D^0.41, g es = -2.5 D^0.34,
  h es = 0, k ei = +0.6 D^(1/3) for grades 4 to 7 and 0 otherwise, m ei = IT7 - IT6,
  n ei = +5 D^0.34, p ei = +IT7 + 0 to 5 um (the increment by step is the standard's); rounded to
  1 um under 45 um and to 2 um above.
- Holes mirror their shafts (general rule): EI = -es for E to H, ES = -ei for K to P. Special rule,
  over 3 mm, for K, M, N to IT8 and P to IT7: ES = -ei + delta, delta = ITn - IT(n-1); K takes the
  k deviation of grades 4 to 7.
- The other limit is one tolerance away: ei = es - IT for e to h, es = ei + IT for k to p,
  ES = EI + IT for E to H, EI = ES - IT for K to P.

The published tables (ISO 286-1:2010 Table 1, ISO 286-2:2010) are the standard; in the cells listed
in `_IT_TABLE` and `_FD_TABLE` they depart from the rounded formula (mostly in the steps up to
18 mm) and the published value is used. tests/test_lib_fits.py holds IT5 to IT11 and fifteen
classes to the published values in every step.
"""
from __future__ import annotations

import math
import re

__all__ = ["CLASSES", "PRINTED", "fit", "hole_d", "it", "limits", "printed", "text"]

SOURCE = ("ISO 286-1:1988 Annex A formulae (tolerance factor, grades, fundamental deviations), "
          "held to ISO 286-1:2010 Table 1 and ISO 286-2:2010")
STEPS = (1, 3, 6, 10, 18, 30, 50, 80, 120)  # size steps, mm: over STEPS[k] up to and including STEPS[k + 1]
GRADES = {5: 7, 6: 10, 7: 16, 8: 25, 9: 40, 10: 64, 11: 100}  # IT grade: multiple of i
SHAFTS = "efghkmnp"
HOLES = "EFGHKMNP"
_HOLE_GRADES = {"K": (6, 8), "M": (6, 8), "N": (6, 8), "P": (6, 11)}  # the others take every grade in GRADES
CLASSES = ("H7", "H8", "H11", "g6", "h6", "k6", "p6", "f7", "e8")  # the common ones; any letter x grade above works
# ISO 286-1:2010 Table 1 where it departs from the rounded formula: (grade, step) -> um
_IT_TABLE = {(6, 0): 6, (6, 1): 8, (7, 0): 10, (7, 2): 15, (7, 3): 18, (9, 0): 25, (9, 1): 30,
             (10, 0): 40, (10, 1): 48, (10, 2): 58, (10, 3): 70, (11, 0): 60, (11, 1): 75}
# ISO 286-2:2010 where it departs from the rounded formula: (letter, step) -> fundamental deviation, um
_FD_TABLE = {("f", 0): -6, ("g", 0): -2, ("k", 0): 0, ("m", 0): 2, ("n", 0): 4, ("n", 7): 23, ("p", 0): 6}
_P_PLUS = (None, 0, 0, 0, 1, 1, 2, 2)  # p: ei = IT7 + this, um, by step (ISO 286-2:2010); step 0 is in _FD_TABLE
_CLASS = re.compile(r"^([A-Za-z])(\d{1,2})$")
EPS = 1e-6  # mm: a size the kernel measures as 10.0000000001 is still in the step up to 10

# Diameter added to a printed hole so a pin of the nominal size fits it, mm. Estimates: printed holes
# come out small and the sources differ by printer and material; print a test piece before trusting one.
READ = "2026-12-12"
SOVOL = "Sovol, FDM tolerances and clearances (https://www.sovol3d.com/blogs/news/fdm-3d-printing-tolerances-clearances-how-to-design-parts-that-fit)"
SNAPMAKER = "Snapmaker, 3D printing tolerances, basis not given (https://www.snapmaker.com/blog/3d-printing-tolerances)"
PRINTED = {
    "press": {"allowance": 0.1, "kind": "estimate", "fit": "pin pressed in by hand or with a vise",
              "source": f"{SOVOL}: press 0.05 to 0.15 mm a side; {SNAPMAKER}: 0 to -0.05 mm; 0.05 a side taken; read {READ}"},
    "slide": {"allowance": 0.4, "kind": "estimate", "fit": "turns or slides with no play you feel",
              "source": f"{SOVOL}: sliding 0.2 to 0.3 mm a side; {SNAPMAKER}: snug or sliding 0.1 to 0.2 mm; "
                        f"0.2 a side taken; read {READ}"},
    "loose": {"allowance": 0.8, "kind": "estimate", "fit": "moves freely, assembles without force",
              "source": f"{SNAPMAKER}: loose or moving 0.3 to 0.5 mm; {SOVOL}: looser than sliding; "
                        f"0.4 a side taken; read {READ}"},
}


def _step(nominal: float) -> int:
    n = float(nominal)
    if not (math.isfinite(n) and STEPS[0] - EPS <= n <= STEPS[-1] + EPS):
        raise ValueError(f"nominal size {nominal!r} mm must be {STEPS[0]} to {STEPS[-1]} mm for ISO 286 limits here")
    return next(k for k in range(len(STEPS) - 1) if n <= STEPS[k + 1] + EPS)


def _round(um: float, coarse: float, step: int) -> int:
    """`um` rounded half away from zero to 1 um, or to `step` um from `coarse` um up."""
    unit = step if abs(um) >= coarse else 1
    return int(math.copysign(math.floor(abs(um) / unit + 0.5) * unit, um))


def _mean(k: int) -> float:
    return math.sqrt(STEPS[k] * STEPS[k + 1])


def it(grade: int, nominal: float) -> int:
    """Standard tolerance ITgrade at `nominal` mm, in um."""
    if grade not in GRADES:
        raise ValueError(f"tolerance grade IT{grade} must be one of IT{min(GRADES)} to IT{max(GRADES)}")
    k = _step(nominal)
    if (grade, k) in _IT_TABLE:
        return _IT_TABLE[grade, k]
    d = _mean(k)
    return _round(GRADES[grade] * (0.45 * d ** (1 / 3) + 0.001 * d), 100, 10)


def _fd(letter: str, grade: int, nominal: float) -> int:
    """The shaft's fundamental deviation in um: es for e to h, ei for k to p."""
    k = _step(nominal)
    if (letter, k) in _FD_TABLE:
        return _FD_TABLE[letter, k]
    d = _mean(k)
    if letter == "p":
        return it(7, nominal) + _P_PLUS[k]
    if letter == "m":
        return it(7, nominal) - it(6, nominal)
    um = {"e": -11 * d ** 0.41, "f": -5.5 * d ** 0.41, "g": -2.5 * d ** 0.34, "h": 0.0,
          "k": 0.6 * d ** (1 / 3) if 4 <= grade <= 7 else 0.0, "n": 5 * d ** 0.34}[letter]
    return _round(um, 45, 2)


def _parse(cls: str) -> tuple[str, int]:
    m = _CLASS.match(str(cls).strip())
    letter, grade = (m.group(1), int(m.group(2))) if m else ("", 0)
    lo, hi = _HOLE_GRADES.get(letter, (min(GRADES), max(GRADES)))
    if letter not in HOLES + SHAFTS or not lo <= grade <= hi:
        raise ValueError(f"class {cls!r} must be a hole {', '.join(HOLES)} or a shaft {', '.join(SHAFTS)} "
                         f"with a grade {min(GRADES)} to {max(GRADES)} (K, M, N 6 to 8; P 6 to 11), as H7 or g6")
    return letter, grade


def _devs(nominal: float, cls: str) -> tuple[int, int]:
    """(upper, lower) deviation in um."""
    letter, grade = _parse(cls)
    tol = it(grade, nominal)
    if letter in "EFGH":  # general rule: EI = -es of the shaft of the same letter
        lo = -_fd(letter.lower(), grade, nominal)
        return lo + tol, lo
    if letter in HOLES:  # ES = -ei, plus delta under the special rule
        up = -_fd(letter.lower(), 7, nominal)
        if _step(nominal) > 0 and grade <= (7 if letter == "P" else 8):
            up += tol - it(grade - 1, nominal)
        return up, up - tol
    fd = _fd(letter, grade, nominal)
    return (fd + tol, fd) if letter in "kmnp" else (fd, fd - tol)


def limits(nominal: float, cls: str) -> dict:
    """The limits of size of class `cls` ("H7", "g6") at `nominal` mm: deviations and sizes in mm."""
    up, lo = _devs(nominal, cls)
    n = float(nominal)
    return {"class": str(cls).strip(), "nominal": n, "upper": up / 1000, "lower": lo / 1000,
            "max": round(n + up / 1000, 4), "min": round(n + lo / 1000, 4), "tolerance": (up - lo) / 1000,
            "hole": _parse(cls)[0] in HOLES, "kind": "computed", "source": SOURCE}


def _dev(um: int) -> str:
    return "0" if um == 0 else f"{um / 1000:+.3f}"


def text(nominal: float, cls: str) -> str:
    """The deviations as a drawing writes them after the class, upper first: "+0.015/0"."""
    up, lo = _devs(nominal, cls)
    return f"{_dev(up)}/{_dev(lo)}"


def fit(nominal: float, spec: str) -> dict:
    """The fit of hole and shaft classes "H7/g6" at `nominal` mm: clearance from its least to its most
    in mm (negative is interference) and the type: clearance, transition or interference."""
    parts = [s.strip() for s in str(spec).split("/")]
    if len(parts) != 2 or not parts[0][:1].isupper() or not parts[1][:1].islower():
        raise ValueError(f"fit {spec!r} must be a hole class over a shaft class, as H7/g6")
    hole, shaft = limits(nominal, parts[0]), limits(nominal, parts[1])
    hu, hl = _devs(nominal, parts[0])
    su, sl = _devs(nominal, parts[1])
    least, most = hl - su, hu - sl  # um
    kind = "clearance" if least >= 0 else "interference" if most <= 0 else "transition"
    return {"fit": f"{parts[0]}/{parts[1]}", "nominal": float(nominal), "hole": hole, "shaft": shaft,
            "min_clearance": least / 1000, "max_clearance": most / 1000, "type": kind,
            "kind": "computed", "source": SOURCE}


def printed(name: str) -> dict:
    """The allowance on diameter for a printed hole: press, slide or loose."""
    if name not in PRINTED:
        raise ValueError(f"printed fit {name!r} must be one of {', '.join(PRINTED)}")
    return {"name": name, **PRINTED[name]}


def hole_d(d: float, fit: str | float | None = None) -> float:
    """The diameter to model a hole of nominal `d` with: d itself for an ISO 286 hole class (the
    drawing carries its limits) or none, d plus the allowance for a printed fit, or d plus a number
    of mm (negative presses)."""
    if fit is None:
        return float(d)
    if isinstance(fit, (int, float)) and not isinstance(fit, bool):
        return round(float(d) + fit, 4)
    if fit in PRINTED:
        return round(float(d) + PRINTED[fit]["allowance"], 4)
    if _parse(fit)[0] not in HOLES:
        raise ValueError(f"fit {fit!r} is a shaft class; a hole takes {', '.join(HOLES)} (as H7) or {', '.join(PRINTED)}")
    _step(d)
    return float(d)
