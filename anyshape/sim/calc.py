"""Engineering formulas, each with its units, its validity range and its source.

    from anyshape.sim import calc
    r = calc.run("beam_cantilever_point", F=100, L=200, E=200000, I=1e4, c=5)
    r["out"]["deflection"]  # mm

Units follow the project: mm, N, MPa, g, s. Torque is N*m, speed rpm, mass kg where a formula
says so in its inputs. Every result is `kind: computed`; its inputs keep whatever kind they had.
`run` raises ValueError on an unknown name, a missing input or an input outside its range, and
lists in `warn` every validity condition the inputs break.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable

G0 = 9.80665  # m/s^2, standard gravity (ISO 80000-3)
RHO_AIR = 1.225  # kg/m^3, ISA sea level (ISO 2533)

ROARK = "Roark's Formulas for Stress and Strain, 8th ed. (Young, Budynas, Sadegh)"
SHIGLEY = "Shigley's Mechanical Engineering Design, 10th ed. (Budynas, Nisbett)"


@dataclass(frozen=True)
class In:
    unit: str
    default: float | None = None
    lo: float | None = 0.0
    hi: float | None = None
    doc: str = ""
    parse: Callable | None = None  # reads a text input (a list of dimensions) instead of a number


@dataclass
class Formula:
    name: str
    doc: str
    inputs: dict
    outputs: dict  # name -> unit
    source: str
    valid: str  # the validity range, in words
    fn: Callable = field(repr=False)


FORMULAS: dict[str, Formula] = {}


def formula(doc: str, inputs: dict, outputs: dict, source: str, valid: str):
    def wrap(fn):
        FORMULAS[fn.__name__] = Formula(fn.__name__, doc, inputs, outputs, source, valid, fn)
        return fn
    return wrap


def run(name: str, **kv) -> dict:
    """Evaluate one formula: `{name, in, out, units, warn, source, valid, kind}`, and each output also
    under its own name. No output is named like those keys (a test pins it)."""
    f = FORMULAS.get(name)
    if f is None:
        import difflib
        near = difflib.get_close_matches(name, list(FORMULAS), n=3)
        raise ValueError(f"no formula {name!r}" + (f"; did you mean {', '.join(near)}?" if near else ""))
    unknown = set(kv) - set(f.inputs)
    if unknown:
        raise ValueError(f"{name}: unknown input {sorted(unknown)}; inputs are {list(f.inputs)}")
    args = {}
    for k, spec in f.inputs.items():
        v = kv.get(k, spec.default)
        if v is None:
            raise ValueError(f"{name}: input {k} ({spec.unit}) is required")
        if spec.parse is not None:
            try:
                args[k] = spec.parse(v)
            except (TypeError, ValueError) as e:
                raise ValueError(f"{name}: {k}: {e}") from None
            continue
        v = float(v)
        if not math.isfinite(v):
            raise ValueError(f"{name}: {k}={v} is not a finite number")
        if spec.lo is not None and v < spec.lo:
            raise ValueError(f"{name}: {k}={v:g} is below {spec.lo:g} {spec.unit}")
        if spec.hi is not None and v > spec.hi:
            raise ValueError(f"{name}: {k}={v:g} is above {spec.hi:g} {spec.unit}")
        args[k] = v
    warn: list[str] = []
    try:
        out = f.fn(warn=warn, **args)
    except ZeroDivisionError:
        zero = [k for k, v in args.items() if v == 0]
        raise ValueError(f"{name}: the formula divides by an input that is zero ({', '.join(zero) or 'a derived one'})") from None
    except OverflowError:
        raise ValueError(f"{name}: an input is too large for the formula") from None
    _finite(name, args, out, f.fn)
    # the outputs also sit at the top, as the command prints them: r["stress"] is r["out"]["stress"]
    return {**out, "name": name, "in": args, "out": out,
            "units": {k: f.outputs.get(k, "") for k in out}, "warn": warn, "source": f.source,
            "valid": f.valid, "kind": "computed"}


class OutOfRange(ValueError):
    """The inputs pass their checks but carry a result past float range (R30): the command exits 1."""


def _finite(name: str, args: dict, out: dict, fn=None) -> None:
    """Refuse a non-finite output unless a zero input explains it (no load: sf = inf; a strength not
    given: nan). An input beyond 1e100 or below 1e-100 explains nothing: the float overflowed. Nor does
    a zero input explain an output that is finite once every other input is brought within 1e-9 to
    1e9: there the sizes overflowed and the zero had no part in it."""
    bad = [k for k, v in out.items() if isinstance(v, float) and not math.isfinite(v)]
    if not bad:
        return
    mag = {k: abs(math.log10(abs(v))) for k, v in args.items() if isinstance(v, float) and v}
    k = max(mag, key=mag.get, default=None)
    if k is not None and (mag[k] > 100 or all(args.values()) or not _zero_explains(fn, args, bad)):
        raise OutOfRange(f"{name}: {k}={args[k]:g} is out of range ({', '.join(bad)} would not be finite)")


def _zero_explains(fn, args: dict, bad: list) -> bool:
    """Whether the outputs in `bad` stay non-finite with every input's size held within 1e-9 to 1e9.
    When the formula cannot be asked again, the answer stands."""
    if fn is None:
        return True
    tame = {k: math.copysign(min(max(abs(v), 1e-9), 1e9), v) if isinstance(v, float) and v else v
            for k, v in args.items()}
    if tame == args:
        return True
    try:
        again = fn(warn=[], **tame)
    except Exception:  # noqa: BLE001  a formula that refuses the tamed inputs tells nothing
        return True
    return all(not (isinstance(again.get(b), float) and math.isfinite(again[b])) for b in bad)


def _need(warn: list, ok: bool, msg: str) -> None:
    if not ok:
        warn.append(msg)


# -- sections ------------------------------------------------------------------------------
@formula("Rectangular section b x h: area, second moment about the axis parallel to b, fibre distance.",
         {"b": In("mm"), "h": In("mm")}, {"A": "mm2", "I": "mm4", "c": "mm", "Z": "mm3", "J": "mm4"},
         f"{ROARK}, Table A.1 case 2; J from Table 10.7 case 4", "solid rectangle")
def section_rect(b, h, warn):
    a, t = max(b, h) / 2, min(b, h) / 2
    J = a * t ** 3 * (16 / 3 - 3.36 * t / a * (1 - t ** 4 / (12 * a ** 4)))
    return {"A": b * h, "I": b * h ** 3 / 12, "c": h / 2, "Z": b * h ** 2 / 6, "J": J}


@formula("Round or tube section: area, second moment, polar moment, fibre distance.",
         {"d": In("mm", doc="outer diameter"), "di": In("mm", 0.0, doc="inner diameter, 0 for solid")},
         {"A": "mm2", "I": "mm4", "J": "mm4", "c": "mm", "Z": "mm3"},
         f"{ROARK}, Table A.1 cases 15 and 16", "di < d")
def section_round(d, di, warn):
    if di >= d:
        raise ValueError("section_round: di must be below d")
    I = math.pi * (d ** 4 - di ** 4) / 64
    return {"A": math.pi * (d ** 2 - di ** 2) / 4, "I": I, "J": 2 * I, "c": d / 2, "Z": I / (d / 2)}


# -- beams ---------------------------------------------------------------------------------
_BEAM_IN = {"L": In("mm"), "E": In("MPa", 200000.0), "I": In("mm4"), "c": In("mm", doc="fibre distance")}
_BEAM_OUT = {"deflection": "mm", "slope": "deg", "M": "N*mm", "stress": "MPa", "reaction": "N"}
_BEAM_VALID = "linear elastic, deflection under L/10, span over 10 times depth (Euler-Bernoulli)"


def _beam(warn, L, E, I, c, d, th, M, R):
    _need(warn, d < L / 10, "deflection over L/10: small-deflection theory no longer holds")
    _need(warn, L > 20 * c, "span under 10 times depth: shear deflection is not negligible")
    return {"deflection": d, "slope": math.degrees(th), "M": M, "stress": M * c / I, "reaction": R}


@formula("Cantilever, point load F at the free end.", {"F": In("N"), **_BEAM_IN}, _BEAM_OUT,
         f"{ROARK}, Table 8.1 case 1a", _BEAM_VALID)
def beam_cantilever_point(F, L, E, I, c, warn):
    return _beam(warn, L, E, I, c, F * L ** 3 / (3 * E * I), F * L ** 2 / (2 * E * I), F * L, F)


@formula("Cantilever, uniform load w along the length.", {"w": In("N/mm"), **_BEAM_IN}, _BEAM_OUT,
         f"{ROARK}, Table 8.1 case 2a", _BEAM_VALID)
def beam_cantilever_udl(w, L, E, I, c, warn):
    return _beam(warn, L, E, I, c, w * L ** 4 / (8 * E * I), w * L ** 3 / (6 * E * I), w * L ** 2 / 2, w * L)


@formula("Simply supported, point load F at mid-span.", {"F": In("N"), **_BEAM_IN}, _BEAM_OUT,
         f"{ROARK}, Table 8.1 case 1e", _BEAM_VALID)
def beam_simple_center(F, L, E, I, c, warn):
    return _beam(warn, L, E, I, c, F * L ** 3 / (48 * E * I), F * L ** 2 / (16 * E * I), F * L / 4, F / 2)


@formula("Simply supported, uniform load w.", {"w": In("N/mm"), **_BEAM_IN}, _BEAM_OUT,
         f"{ROARK}, Table 8.1 case 2e", _BEAM_VALID)
def beam_simple_udl(w, L, E, I, c, warn):
    return _beam(warn, L, E, I, c, 5 * w * L ** 4 / (384 * E * I), w * L ** 3 / (24 * E * I), w * L ** 2 / 8, w * L / 2)


@formula("Both ends fixed, point load F at mid-span.", {"F": In("N"), **_BEAM_IN}, _BEAM_OUT,
         f"{ROARK}, Table 8.1 case 1d", _BEAM_VALID)
def beam_fixed_center(F, L, E, I, c, warn):
    return _beam(warn, L, E, I, c, F * L ** 3 / (192 * E * I), 0.0, F * L / 8, F / 2)


@formula("Both ends fixed, uniform load w.", {"w": In("N/mm"), **_BEAM_IN}, _BEAM_OUT,
         f"{ROARK}, Table 8.1 case 2d", _BEAM_VALID)
def beam_fixed_udl(w, L, E, I, c, warn):
    return _beam(warn, L, E, I, c, w * L ** 4 / (384 * E * I), 0.0, w * L ** 2 / 12, w * L / 2)


# -- shafts and columns ----------------------------------------------------------------------
@formula("Torsion of a round shaft or tube.",
         {"T": In("N*m"), "d": In("mm"), "di": In("mm", 0.0), "L": In("mm", 100.0), "G": In("MPa", 79300.0)},
         {"shear": "MPa", "twist": "deg", "J": "mm4"}, f"{SHIGLEY}, Eqs. 3-35 and 4-5",
         "circular section, linear elastic, away from keyways and shoulders")
def torsion_shaft(T, d, di, L, G, warn):
    J = math.pi * (d ** 4 - di ** 4) / 32
    return {"shear": T * 1000 * (d / 2) / J, "twist": math.degrees(T * 1000 * L / (G * J)), "J": J}


@formula("Column buckling: Euler for slender columns, Johnson parabola below the transition.",
         {"E": In("MPa", 200000.0), "I": In("mm4"), "A": In("mm2"), "L": In("mm"),
          "K": In("", 1.0, 0.5, 2.1, "effective length factor: 2 free-fixed, 1 pinned, 0.7 fixed-pinned, 0.5 fixed"),
          "Sy": In("MPa", 250.0), "P": In("N", 0.0, doc="applied load, for the safety factor")},
         {"Pcr": "N", "slenderness": "", "transition": "", "regime": "", "sf": ""},
         f"{SHIGLEY}, Eqs. 4-43 (Euler) and 4-48 (Johnson)", "straight, centrally loaded, elastic up to Sy")
def euler_buckling(E, I, A, L, K, Sy, P, warn):
    r = math.sqrt(I / A)
    s = K * L / r
    tr = math.sqrt(2 * math.pi ** 2 * E / Sy)
    if s >= tr:
        Pcr, regime = math.pi ** 2 * E * I / (K * L) ** 2, "euler"
    else:
        Pcr, regime = A * (Sy - (Sy * s / (2 * math.pi)) ** 2 / E), "johnson"
    return {"Pcr": Pcr, "slenderness": s, "transition": tr, "regime": regime,
            "sf": Pcr / P if P > 0 else math.inf}


# -- fasteners -------------------------------------------------------------------------------
@formula("Bolt preload from tightening torque, T = K F d.",
         {"T": In("N*m"), "d": In("mm"), "K": In("", 0.2, 0.05, 0.4, "nut factor: 0.2 dry steel, 0.15 lubricated"),
          "At": In("mm2", 0.0, doc="tensile stress area, for the stress"), "Sp": In("MPa", 0.0, doc="proof strength")},
         {"preload": "N", "stress": "MPa", "proof_fraction": ""}, f"{SHIGLEY}, Eq. 8-27 and Table 8-15",
         "K scatters about +/-30 % in practice; use a torque wrench")
def bolt_preload(T, d, K, At, Sp, warn):
    F = T * 1000 / (K * d)
    s = F / At if At else math.nan
    pf = s / Sp if At and Sp else math.nan
    _need(warn, not (pf > 0.9), "preload above 90 % of proof strength")
    return {"preload": F, "stress": s, "proof_fraction": pf}


@formula("Bolts or pins in shear and the plate in bearing, load shared equally.",
         {"F": In("N"), "d": In("mm"), "n": In("", 1.0, 1.0), "planes": In("", 1.0, 1.0, 2.0),
          "t": In("mm", doc="thinnest plate"), "Ssy": In("MPa", 0.0, doc="shear yield, for sf"),
          "Sy_plate": In("MPa", 0.0, doc="plate yield, for sf")},
         {"shear": "MPa", "bearing": "MPa", "sf_shear": "", "sf_bearing": ""}, f"{SHIGLEY}, Sec. 8-12",
         "load through the group centroid; eccentric groups need the bolt group formula")
def bolt_shear(F, d, n, planes, t, Ssy, Sy_plate, warn):
    tau = F / (n * planes * math.pi * d ** 2 / 4)
    sb = F / (n * d * t)
    return {"shear": tau, "bearing": sb, "sf_shear": Ssy / tau if Ssy else math.nan,
            "sf_bearing": Sy_plate / sb if Sy_plate else math.nan}


@formula("Pin in single or double shear.",
         {"F": In("N"), "d": In("mm"), "planes": In("", 2.0, 1.0, 2.0), "Ssy": In("MPa", 0.0)},
         {"shear": "MPa", "sf": ""}, f"{SHIGLEY}, Sec. 3-3 (direct shear)", "close fit, no bending of the pin")
def pin_shear(F, d, planes, Ssy, warn):
    tau = F / (planes * math.pi * d ** 2 / 4)
    return {"shear": tau, "sf": Ssy / tau if Ssy else math.nan}


@formula("Thread stripping of the internal (nut) and external (bolt) threads over the engaged length.",
         {"F": In("N"), "d": In("mm", doc="major diameter"), "p": In("mm", doc="pitch"), "Le": In("mm"),
          "Ssy_nut": In("MPa", 0.0), "Ssy_bolt": In("MPa", 0.0)},
         {"area_nut": "mm2", "area_bolt": "mm2", "shear_nut": "MPa", "shear_bolt": "MPa", "sf_nut": "", "sf_bolt": ""},
         "FED-STD-H28/2B shear areas, simplified with basic ISO 68-1 diameters (Machinery's Handbook, 'Length of Engagement')",
         "ISO metric 60 degree threads, basic sizes; tolerances reduce the area by up to about 10 %")
def thread_stripping(F, d, p, Le, Ssy_nut, Ssy_bolt, warn):
    d1 = d - 1.082532 * p  # basic minor diameter of the nut, ISO 68-1
    d2 = d - 0.649519 * p  # basic pitch diameter
    tan30 = math.tan(math.radians(30))
    a_nut = math.pi * d * Le * (0.5 + tan30 * (d - d2) / p)
    a_bolt = math.pi * d1 * Le * (0.5 + tan30 * (d2 - d1) / p)
    _need(warn, Le >= 0.5 * d, "engagement under half the diameter: few threads carry the load")
    return {"area_nut": a_nut, "area_bolt": a_bolt, "shear_nut": F / a_nut, "shear_bolt": F / a_bolt,
            "sf_nut": Ssy_nut * a_nut / F if Ssy_nut else math.nan,
            "sf_bolt": Ssy_bolt * a_bolt / F if Ssy_bolt else math.nan}


@formula("Press fit of a shaft in a hub of the same material: pressure, hub stress, torque and force held.",
         {"d": In("mm", doc="nominal diameter"), "delta": In("mm", doc="diametral interference"),
          "do": In("mm", doc="hub outer diameter"), "di": In("mm", 0.0, doc="shaft bore, 0 solid"),
          "L": In("mm", doc="fit length"), "E": In("MPa", 200000.0), "mu": In("", 0.15, 0.0, 1.0)},
         {"pressure": "MPa", "hub_hoop": "MPa", "torque": "N*m", "axial_force": "N"},
         f"{SHIGLEY}, Eqs. 3-56 and 3-57", "same material, elastic, hub length about equal to the fit")
def press_fit(d, delta, do, di, L, E, mu, warn):
    if not di < d < do:
        raise ValueError("press_fit: needs di < d < do")
    R, ro, ri = d / 2, do / 2, di / 2
    p = E * (delta / 2) / (2 * R ** 3) * ((ro ** 2 - R ** 2) * (R ** 2 - ri ** 2) / (ro ** 2 - ri ** 2))
    F = mu * p * math.pi * d * L
    return {"pressure": p, "hub_hoop": p * (ro ** 2 + R ** 2) / (ro ** 2 - R ** 2), "torque": F * R / 1000,
            "axial_force": F}


# -- plates ----------------------------------------------------------------------------------
# Roark Table 11.4 case 1a, nu = 0.3: a/b -> (beta, alpha)
_PLATE = [(1.0, 0.2874, 0.0444), (1.2, 0.3762, 0.0616), (1.4, 0.4530, 0.0770), (1.6, 0.5172, 0.0906),
          (1.8, 0.5688, 0.1017), (2.0, 0.6102, 0.1110), (3.0, 0.7134, 0.1335), (4.0, 0.7410, 0.1400),
          (5.0, 0.7476, 0.1417), (1e9, 0.7500, 0.1421)]


@formula("Rectangular plate a x b (a the longer), edges simply supported, uniform pressure q.",
         {"a": In("mm"), "b": In("mm"), "t": In("mm"), "q": In("MPa"), "E": In("MPa", 200000.0)},
         {"stress": "MPa", "deflection": "mm"}, f"{ROARK}, Table 11.4 case 1a (nu = 0.3)",
         "deflection under half the thickness; thin plate, b over 10 t")
def plate_rect_simple(a, b, t, q, E, warn):
    a, b = max(a, b), min(a, b)
    r = a / b
    beta, alpha = _PLATE[-1][1], _PLATE[-1][2]  # a long strip: the table's limit
    for (r0, b0, a0), (r1, b1, a1) in zip(_PLATE, _PLATE[1:]):
        if r <= r1:
            k = (r - r0) / (r1 - r0)
            beta, alpha = b0 + k * (b1 - b0), a0 + k * (a1 - a0)
            break
    y = alpha * q * b ** 4 / (E * t ** 3)
    _need(warn, y < t / 2, "deflection over half the thickness: membrane action, use large-deflection plate theory")
    return {"stress": beta * q * b ** 2 / t ** 2, "deflection": y}


@formula("Circular plate radius a, uniform pressure q, edge clamped (fixed=1) or simply supported (fixed=0).",
         {"a": In("mm"), "t": In("mm"), "q": In("MPa"), "E": In("MPa", 200000.0), "nu": In("", 0.3, 0.0, 0.5),
          "fixed": In("", 1.0, 0.0, 1.0)},
         {"stress": "MPa", "deflection": "mm"}, f"{ROARK}, Table 11.2 cases 10a and 10b",
         "deflection under half the thickness; thin plate")
def plate_circular(a, t, q, E, nu, fixed, warn):
    D = E * t ** 3 / (12 * (1 - nu ** 2))
    if fixed >= 0.5:
        s, y = 3 * q * a ** 2 / (4 * t ** 2), q * a ** 4 / (64 * D)
    else:
        s, y = 3 * (3 + nu) * q * a ** 2 / (8 * t ** 2), (5 + nu) * q * a ** 4 / (64 * D * (1 + nu))
    _need(warn, y < t / 2, "deflection over half the thickness")
    return {"stress": s, "deflection": y}


@formula("Cantilever snap-fit of constant section: strain at the root and the force to deflect it.",
         {"y": In("mm", doc="deflection at the hook"), "h": In("mm", doc="thickness at the root"), "L": In("mm"),
          "b": In("mm", doc="width"), "E": In("MPa", 2000.0, doc="secant modulus"),
          "eps_allow": In("", 0.02, doc="allowable strain: PLA 0.02, PETG 0.04, ABS 0.025, nylon 0.04 (estimates)")},
         {"strain": "", "force": "N", "ok": ""},
         "Bayer MaterialScience, Snap-Fit Joints for Plastics, design guide, Table 1 case 1 (constant section)",
         "y under L/5; for repeated use halve the allowable strain")
def snap_fit_strain(y, h, L, b, E, eps_allow, warn):
    eps = 1.5 * y * h / L ** 2
    _need(warn, y < L / 5, "hook deflection over L/5")
    return {"strain": eps, "force": b * h ** 2 / 6 * E * eps / L, "ok": eps <= eps_allow}


# -- bearings and transmissions --------------------------------------------------------------
@formula("Rolling bearing basic rating life L10 at constant speed.",
         {"C": In("N", doc="basic dynamic load rating"), "P": In("N", doc="equivalent dynamic load"),
          "n": In("rpm"), "roller": In("", 0.0, 0.0, 1.0, "1 for roller bearings")},
         {"L10_mrev": "1e6 rev", "L10_h": "h"}, "ISO 281:2007, Eqs. 1 and 2",
         "90 % reliability, P under C/2 for the life equation to hold well")
def bearing_l10(C, P, n, roller, warn):
    L = (C / P) ** (10 / 3 if roller >= 0.5 else 3)
    _need(warn, P < C / 2, "P over C/2: outside the usual range of the life equation")
    return {"L10_mrev": L, "L10_h": L * 1e6 / (60 * n) if n else math.inf}


@formula("Gear pair or train: ratio, output speed and torque with mesh efficiency.",
         {"z1": In("", lo=1), "z2": In("", lo=1), "n_in": In("rpm", 0.0), "T_in": In("N*m", 0.0),
          "stages": In("", 1.0, 1.0), "eff": In("", 0.98, 0.0, 1.0, "per mesh: spur 0.98, worm 0.5 to 0.9")},
         {"ratio": "", "n_out": "rpm", "T_out": "N*m", "eff_total": ""}, f"{SHIGLEY}, Eq. 13-30",
         "every stage the same ratio; efficiency estimates, not measured")
def gear_train(z1, z2, n_in, T_in, stages, eff, warn):
    i = (z2 / z1) ** stages
    e = eff ** stages
    return {"ratio": i, "n_out": n_in / i, "T_out": T_in * i * e, "eff_total": e}


@formula("Belt or chain drive: ratio, length, wrap on the small pulley, and tensions for a torque.",
         {"d1": In("mm", doc="pitch diameter of the driver"), "d2": In("mm", doc="of the driven pulley"),
          "C": In("mm", doc="centre distance"),
          "T": In("N*m", 0.0, doc="torque on the small pulley"), "mu": In("", 0.3, doc="0.3 flat, 0.5 effective V")},
         {"ratio": "", "length": "mm", "wrap": "deg", "F_eff": "N", "T1": "N", "T2": "N"},
         f"{SHIGLEY}, Eqs. 17-1 and 17-7 (capstan)", "C over (d1 + d2); slack-side tension from the capstan limit")
def belt_drive(d1, d2, C, T, mu, warn):
    d, D = min(d1, d2), max(d1, d2)
    _need(warn, C > (d + D) / 2, "pulleys overlap at this centre distance")
    th = math.pi - 2 * math.asin(min(1.0, (D - d) / (2 * C)))
    Fe = 2 * T * 1000 / d  # T acts on the small pulley, whichever of d1 and d2 it is
    k = math.exp(mu * th)
    T1 = Fe * k / (k - 1)
    return {"ratio": d2 / d1, "length": 2 * C + math.pi * (D + d) / 2 + (D - d) ** 2 / (4 * C),
            "wrap": math.degrees(th), "F_eff": Fe, "T1": T1, "T2": T1 - Fe}


@formula("Lead screw torque to raise and lower a load, efficiency and self-locking.",
         {"F": In("N"), "dm": In("mm", doc="mean diameter"), "lead": In("mm"), "mu": In("", 0.15, 0.0, 1.0),
          "alpha": In("deg", 15.0, 0.0, 45.0, "thread half angle: 15 trapezoidal, 14.5 Acme, 0 square")},
         {"T_raise": "N*m", "T_lower": "N*m", "efficiency": "", "self_locking": ""},
         f"{SHIGLEY}, Eqs. 8-1, 8-2, 8-4 with the thread angle (Sec. 8-2)", "collar friction excluded")
def lead_screw(F, dm, lead, mu, alpha, warn):
    sec = 1 / math.cos(math.radians(alpha))
    up = F * dm / 2 * (lead + math.pi * mu * dm * sec) / (math.pi * dm - mu * lead * sec)
    down = F * dm / 2 * (math.pi * mu * dm * sec - lead) / (math.pi * dm + mu * lead * sec)
    return {"T_raise": up / 1000, "T_lower": down / 1000, "efficiency": F * lead / (2 * math.pi * up),
            "self_locking": math.pi * mu * dm * sec > lead}


@formula("Linear actuator sizing for a triangular velocity profile on an incline.",
         {"m": In("kg"), "stroke": In("mm"), "t": In("s", doc="move time"), "angle": In("deg", 0.0, -90.0, 90.0),
          "mu": In("", 0.1, 0.0, 1.5), "sf": In("", 1.5, 1.0)},
         {"v_peak": "mm/s", "accel": "m/s2", "F_peak": "N", "F_rated": "N", "power_peak": "W"},
         "Newton's second law with a triangular move: a = 4 s / t^2, v = 2 s / t", "rigid load, Coulomb friction")
def linear_actuator(m, stroke, t, angle, mu, sf, warn):
    s = stroke / 1000
    a = 4 * s / t ** 2
    th = math.radians(angle)
    F = m * (G0 * (math.sin(th) + mu * math.cos(th)) + a)
    return {"v_peak": 2 * stroke / t, "accel": a, "F_peak": F, "F_rated": F * sf, "power_peak": F * 2 * s / t}


@formula("Helical compression spring: rate and shear stress at a force.",
         {"d": In("mm", doc="wire"), "D": In("mm", doc="mean coil"), "Na": In("", lo=1, doc="active coils"),
          "G": In("MPa", 79300.0), "F": In("N", 0.0)},
         {"k": "N/mm", "C": "", "shear": "MPa", "deflection": "mm"}, f"{SHIGLEY}, Eqs. 10-2, 10-5, 10-9",
         "spring index C between 4 and 12")
def spring_rate(d, D, Na, G, F, warn):
    C = D / d
    _need(warn, 4 <= C <= 12, "spring index outside 4 to 12")
    k = G * d ** 4 / (8 * D ** 3 * Na)
    Kb = (4 * C + 2) / (4 * C - 3)
    return {"k": k, "C": C, "shear": Kb * 8 * F * D / (math.pi * d ** 3), "deflection": F / k}


# -- motors, wheels, power -------------------------------------------------------------------
@formula("Brushed DC motor at a load torque, from the linear torque-speed line.",
         {"T": In("N*m"), "T_stall": In("N*m"), "n0": In("rpm", doc="no-load speed"), "V": In("V", 12.0),
          "I_stall": In("A", 0.0), "I0": In("A", 0.0, doc="no-load current")},
         {"speed": "rpm", "current": "A", "power_out": "W", "efficiency": "", "load_fraction": ""},
         "Hughes and Drury, Electric Motors and Drives, 5th ed., ch. 3 (DC motor steady state)",
         "constant voltage, winding at datasheet temperature; continuous use only under the rated torque")
def motor_torque_speed(T, T_stall, n0, V, I_stall, I0, warn):
    f = T / T_stall
    _need(warn, f <= 0.5, "load over half the stall torque: check the continuous rating and the winding heat")
    n = n0 * (1 - f)
    I = I0 + (I_stall - I0) * f
    P = T * n * 2 * math.pi / 60
    return {"speed": n, "current": I, "power_out": P, "efficiency": P / (V * I) if I else math.nan, "load_fraction": f}


@formula("Wheeled vehicle on a slope: force, torque per driven wheel, traction limit, power.",
         {"m": In("kg"), "slope": In("deg", 0.0, 0.0, 60.0), "r": In("mm", doc="wheel radius"),
          "crr": In("", 0.02, 0.0, 0.5, "rolling resistance: 0.01 hard tyre on asphalt, 0.05 grass"),
          "a": In("m/s2", 0.0), "v": In("m/s", 0.5), "n_driven": In("", 2.0, 1.0),
          "driven_load": In("", 0.5, 0.0, 1.0, "share of weight on driven wheels"),
          "mu": In("", 0.6, 0.0, 2.0, "tyre-ground friction: 0.6 rubber on wet asphalt, 0.8 dry")},
         {"F_total": "N", "T_wheel": "N*m", "F_traction_max": "N", "slips": "", "power": "W", "max_slope": "deg"},
         "Gillespie, Fundamentals of Vehicle Dynamics (SAE, 1992), ch. 2 and 4 (grade and rolling resistance)",
         "steady contact, no aerodynamic drag (under 3 m/s)")
def wheel_drive(m, slope, r, crr, a, v, n_driven, driven_load, mu, warn):
    th = math.radians(slope)
    W = m * G0
    F = W * (math.sin(th) + crr * math.cos(th)) + m * a
    Fmax = mu * W * math.cos(th) * driven_load
    _need(warn, v < 3, "over 3 m/s: aerodynamic drag ignored")
    # steepest slope the traction allows: mu*k*cos = sin + crr*cos
    ms = math.degrees(math.atan(max(0.0, mu * driven_load - crr)))
    return {"F_total": F, "T_wheel": F * r / 1000 / n_driven, "F_traction_max": Fmax, "slips": F > Fmax,
            "power": F * v, "max_slope": ms}


@formula("Servo or joint torque to hold a mass on an arm.",
         {"m": In("kg", doc="payload at the tip"), "L": In("mm"), "m_arm": In("kg", 0.0, doc="arm, uniform"),
          "angle": In("deg", 0.0, -180.0, 180.0, "from horizontal"), "T_rated": In("N*m", 0.0),
          "sf": In("", 1.5, 1.0)},
         {"torque": "N*m", "torque_kgcm": "kg*cm", "sf_actual": "", "ok": ""},
         "statics: moment of weight about the joint, M = m g L cos(angle)", "quasi-static; add I*alpha for fast moves")
def servo_arm_torque(m, L, m_arm, angle, T_rated, sf, warn):
    T = G0 * (m + m_arm / 2) * L / 1000 * abs(math.cos(math.radians(angle)))
    s = T_rated / T if T else math.inf
    return {"torque": T, "torque_kgcm": T / G0 * 100, "sf_actual": s, "ok": s >= sf}


@formula("Battery endurance at an average power draw.",
         {"Ah": In("Ah"), "V": In("V"), "P": In("W", doc="average draw"),
          "usable": In("", 0.8, 0.0, 1.0, "usable depth of discharge: 0.8 Li-ion, 0.5 lead-acid"),
          "eff": In("", 0.9, 0.0, 1.0, "converter and wiring")},
         {"Wh": "Wh", "hours": "h", "minutes": "min", "C_rate": "1/h"},
         "energy balance: t = Ah V usable eff / P", "average power; Peukert loss not modeled (lead-acid at high C)")
def battery_endurance(Ah, V, P, usable, eff, warn):
    Wh = Ah * V
    h = Wh * usable * eff / P
    c = P / (V * Ah)
    _need(warn, c <= 2, "discharge over 2C: check the cell's rated current")
    return {"Wh": Wh, "hours": h, "minutes": h * 60, "C_rate": c}


@formula("Rotor hover power for a thrust, by momentum theory with a figure of merit.",
         {"T": In("N", doc="thrust per rotor"), "D": In("mm", doc="rotor diameter"),
          "FM": In("", 0.65, 0.1, 1.0, "figure of merit: 0.5 to 0.7 small propellers (estimate)"),
          "rho": In("kg/m3", RHO_AIR), "eff_drive": In("", 0.8, 0.1, 1.0, "motor and controller")},
         {"P_ideal": "W", "P_shaft": "W", "P_elec": "W", "v_induced": "m/s", "disk_loading": "N/m2"},
         "Leishman, Principles of Helicopter Aerodynamics, 2nd ed., Eqs. 2.14 and 2.42",
         "hover out of ground effect, axial flow")
def hover_power(T, D, FM, rho, eff_drive, warn):
    A = math.pi * (D / 2000) ** 2
    vi = math.sqrt(T / (2 * rho * A))
    Pi = T * vi
    return {"P_ideal": Pi, "P_shaft": Pi / FM, "P_elec": Pi / FM / eff_drive, "v_induced": vi, "disk_loading": T / A}


@formula("Static thrust of a rotor from shaft power, by momentum theory with a figure of merit.",
         {"P": In("W", doc="shaft power"), "D": In("mm"), "FM": In("", 0.65, 0.1, 1.0), "rho": In("kg/m3", RHO_AIR)},
         {"thrust": "N", "thrust_g": "g"}, "Leishman, Principles of Helicopter Aerodynamics, 2nd ed., Eq. 2.42 solved for T",
         "static, out of ground effect")
def static_thrust(P, D, FM, rho, warn):
    A = math.pi * (D / 2000) ** 2
    T = (P * FM * math.sqrt(2 * rho * A)) ** (2 / 3)
    return {"thrust": T, "thrust_g": T / G0 * 1000}


@formula("Thrust to weight ratio of a multirotor.",
         {"thrust": In("N", doc="max thrust per rotor"), "n": In("", 4.0, 1.0), "m": In("kg", doc="all-up mass")},
         {"ratio": "", "hover_thrust_fraction": "", "hover_throttle_est": "", "ok": ""},
         "practice for multirotors: 2 or more for control margin (estimate, e.g. PX4 user guide, frame sizing); "
         "static thrust T = C_T rho n^2 D^4 (McCormick, Aerodynamics, Aeronautics and Flight Mechanics, 2nd ed., ch. 6)",
         "thrust measured or from the motor maker's table at the battery voltage; hover_throttle_est is an "
         "estimate that takes rpm linear in throttle, so throttle = sqrt(thrust share)")
def thrust_to_weight(thrust, n, m, warn):
    r = thrust * n / (m * G0)
    return {"ratio": r, "hover_thrust_fraction": 1 / r, "hover_throttle_est": math.sqrt(1 / r), "ok": r >= 2}


@formula("Temperature rise of a part: adiabatic over a time, and steady state with convection.",
         {"P": In("W"), "m": In("g"), "cp": In("J/(g*K)", 0.9, doc="0.9 aluminium, 0.46 steel, 1.2 PLA"),
          "t": In("s", 60.0), "h": In("W/(m2*K)", 10.0, doc="5 to 25 still air, 25 to 250 forced"),
          "A": In("mm2", doc="cooled surface")},
         {"dT_adiabatic": "K", "dT_steady": "K", "tau": "s"},
         "Incropera, Fundamentals of Heat and Mass Transfer, 7th ed., Eqs. 1.11 and 5.6 (lumped capacitance)",
         "Biot number under 0.1 (a small or conductive part)")
def heat_rise(P, m, cp, t, h, A, warn):
    hA = h * A * 1e-6
    tau = m * cp / hA
    return {"dT_adiabatic": P * t / (m * cp), "dT_steady": P / hA, "tau": tau}


@formula("Bolt group under an eccentric shear load: the most loaded bolt.",
         {"F": In("N"), "e": In("mm", doc="eccentricity of the load from the group centroid"),
          "n": In("", 4.0, 2.0), "r": In("mm", doc="bolt radius from the centroid, bolts on a circle"),
          "d": In("mm"), "Ssy": In("MPa", 0.0)},
         {"F_direct": "N", "F_moment": "N", "F_max": "N", "shear": "MPa", "sf": ""},
         f"{SHIGLEY}, Sec. 8-12, Eq. 8-57 (primary and secondary shear)",
         "bolts of one size on a circle; worst case assumes the two shears add")
def bolt_group(F, e, n, r, d, Ssy, warn):
    Fd = F / n
    Fm = F * e * r / (n * r ** 2)
    Fmax = Fd + Fm
    tau = Fmax / (math.pi * d ** 2 / 4)
    return {"F_direct": Fd, "F_moment": Fm, "F_max": Fmax, "shear": tau, "sf": Ssy / tau if Ssy else math.nan}


@formula("First bending frequency of a uniform cantilever.",
         {"L": In("mm"), "E": In("MPa", 200000.0), "I": In("mm4"), "A": In("mm2"),
          "rho": In("g/cm3", 7.85), "m_tip": In("g", 0.0)},
         {"f1": "Hz"}, f"{ROARK}, Table 16.1 case 3a; tip mass by Rayleigh (0.24 of the beam mass)",
         "Euler-Bernoulli, slender")
def cantilever_frequency(L, E, I, A, rho, m_tip, warn):
    Ls, Es, Is, As = L / 1000, E * 1e6, I * 1e-12, A * 1e-6
    mb = rho * 1000 * As * Ls  # kg
    k = 3 * Es * Is / Ls ** 3
    if m_tip:
        return {"f1": math.sqrt(k / (m_tip / 1000 + 0.2357 * mb)) / (2 * math.pi)}
    return {"f1": 1.875104 ** 2 / (2 * math.pi) * math.sqrt(Es * Is / (rho * 1000 * As * Ls ** 4))}


# -- gears, keys, welds, fatigue -------------------------------------------------------------
# Lewis form factor Y, 20 degree full-depth teeth: Shigley Table 14-2
_LEWIS = [(12, 0.245), (13, 0.261), (14, 0.277), (15, 0.290), (16, 0.296), (17, 0.303), (18, 0.309), (19, 0.314),
          (20, 0.322), (21, 0.328), (22, 0.331), (24, 0.337), (26, 0.346), (28, 0.353), (30, 0.359), (34, 0.371),
          (38, 0.384), (43, 0.397), (50, 0.409), (60, 0.422), (75, 0.435), (100, 0.447), (150, 0.460),
          (300, 0.472), (400, 0.480), (1e9, 0.485)]


@formula("Spur gear tooth bending by the Lewis equation, with the velocity factor for cut teeth.",
         {"T": In("N*m", doc="torque on this gear"), "m": In("mm", doc="module"), "z": In("", 20.0, 12.0),
          "b": In("mm", doc="face width"), "n": In("rpm", 0.0), "Sy": In("MPa", 0.0, doc="for the safety factor")},
         {"Ft": "N", "Y": "", "Kv": "", "stress": "MPa", "sf": ""}, f"{SHIGLEY}, Eqs. 14-3, 14-4b and Table 14-2",
         "20 degree full-depth spur teeth, 12 or more teeth, face width 3 to 5 times the circular pitch; "
         "a first sizing, not AGMA 2001 rating")
def gear_lewis(T, m, z, b, n, Sy, warn):
    d = m * z
    Ft = 2 * T * 1000 / d
    Y = _LEWIS[-1][1]  # a rack: the table's limit
    for (z0, y0), (z1, y1) in zip(_LEWIS, _LEWIS[1:]):
        if z <= z1:
            Y = y0 + (y1 - y0) * (z - z0) / (z1 - z0)
            break
    V = math.pi * d / 1000 * n / 60
    Kv = (6.1 + V) / 6.1
    s = Kv * Ft / (b * m * Y)
    _need(warn, 3 * math.pi * m <= b <= 5 * math.pi * m, "face width outside 3 to 5 circular pitches")
    return {"Ft": Ft, "Y": Y, "Kv": Kv, "stress": s, "sf": Sy / s if Sy else math.nan}


@formula("Square or rectangular parallel key: shear and crushing for a shaft torque.",
         {"T": In("N*m"), "d": In("mm", doc="shaft"), "w": In("mm", doc="key width"), "h": In("mm", doc="key height"),
          "L": In("mm", doc="key length"), "Sy": In("MPa", 0.0, doc="key yield, for the safety factors")},
         {"F": "N", "shear": "MPa", "bearing": "MPa", "sf_shear": "", "sf_bearing": ""},
         f"{SHIGLEY}, Sec. 7-7 and Example 7-6 (shear on w L, crushing on L h/2; Ssy = 0.577 Sy)",
         "load uniform along the key")
def key_shear(T, d, w, h, L, Sy, warn):
    F = 2 * T * 1000 / d
    tau, sb = F / (w * L), F / (L * h / 2)
    return {"F": F, "shear": tau, "bearing": sb, "sf_shear": 0.577 * Sy / tau if Sy else math.nan,
            "sf_bearing": Sy / sb if Sy else math.nan}


@formula("Fillet weld in shear on its throat.",
         {"F": In("N"), "h": In("mm", doc="leg size"), "L": In("mm", doc="total weld length"),
          "Ssy": In("MPa", 0.0, doc="allowable shear, e.g. 0.3 of the electrode tensile strength (AWS D1.1)")},
         {"throat": "mm", "shear": "MPa", "sf": ""}, f"{SHIGLEY}, Eq. 9-3 and Table 9-4",
         "load through the weld group centroid")
def fillet_weld(F, h, L, Ssy, warn):
    t = 0.707 * h
    tau = F / (t * L)
    return {"throat": t, "shear": tau, "sf": Ssy / tau if Ssy else math.nan}


@formula("Fatigue safety factor by the modified Goodman line, endurance limit from Sut and Marin factors.",
         {"Sut": In("MPa"), "Sy": In("MPa", 0.0, doc="yield strength, for the first-cycle yield check"),
          "sa": In("MPa", doc="alternating stress"), "sm": In("MPa", 0.0, doc="mean stress"),
          "ka": In("", 1.0, 0.0, 1.0, "surface: 0.9 ground, 0.75 machined steel (Shigley Eq. 6-19)"),
          "kb": In("", 0.9, 0.0, 1.0, "size"), "kc": In("", 1.0, 0.0, 1.0, "load: 0.85 axial, 0.59 torsion"),
          "Se": In("MPa", 0.0, doc="give a measured endurance limit to skip the estimate")},
         {"Se": "MPa", "sf": "", "sf_yield": ""},
         f"{SHIGLEY}, Eqs. 6-8, 6-18 and 6-46; first-cycle yield by the Langer line, Eq. 6-49",
         "steels; polymers and aluminium have no endurance limit, so give Se at the design life")
def fatigue_goodman(Sut, Sy, sa, sm, ka, kb, kc, Se, warn):
    se = Se or ka * kb * kc * (0.5 * Sut if Sut <= 1400 else 700.0)
    if not Se:
        warn.append("Se estimated from Sut: valid for steels only")
    if not Sy:
        warn.append("give Sy to check first-cycle yield (Langer: sa + sm under Sy)")
    inv = sa / se + sm / Sut
    peak = sa + sm
    return {"Se": se, "sf": 1 / inv if inv > 0 else math.inf,
            "sf_yield": (Sy / peak if peak > 0 else math.inf) if Sy else math.nan}


# -- fixed wing ------------------------------------------------------------------------------
ANDERSON = "Anderson, Introduction to Flight, 8th ed."


@formula("Wing loading: weight over wing area.",
         {"m": In("kg", doc="all-up mass"), "S": In("m2", doc="wing area")},
         {"W_S": "N/m2", "W_S_kg": "kg/m2", "W_S_g_dm2": "g/dm2"}, f"{ANDERSON}, ch. 6 (wing loading W/S)",
         "level flight, wing carries all the weight")
def wing_loading(m, S, warn):
    return {"W_S": m * G0 / S, "W_S_kg": m / S, "W_S_g_dm2": m * 1000 / (S * 100)}


@formula("Stall speed in level flight, V = sqrt(2 W / (rho S CL_max)).",
         {"m": In("kg"), "S": In("m2"), "CL_max": In("", 1.2, 0.3, 3.0, "1.0 to 1.4 for small model wings (estimate)"),
          "rho": In("kg/m3", RHO_AIR)},
         {"V_stall": "m/s", "V_stall_kmh": "km/h"}, f"{ANDERSON}, ch. 6 (stalling speed)",
         "steady level flight; at low Reynolds numbers CL_max falls, so measure it or use the lower value")
def stall_speed(m, S, CL_max, rho, warn):
    v = math.sqrt(2 * m * G0 / (rho * S * CL_max))
    return {"V_stall": v, "V_stall_kmh": v * 3.6}


@formula("Power for steady level flight with a parabolic drag polar: D = q S (CD0 + CL^2 / (pi e AR)), P = D V.",
         {"m": In("kg"), "S": In("m2"), "V": In("m/s"), "AR": In("", 8.0, 1.0, 40.0, "aspect ratio b^2 / S"),
          "CD0": In("", 0.03, 0.0, 0.2, "zero-lift drag: 0.02 to 0.05 small aircraft (estimate)"),
          "e": In("", 0.8, 0.3, 1.0, "Oswald efficiency (estimate)"), "rho": In("kg/m3", RHO_AIR),
          "eff": In("", 0.5, 0.05, 1.0, "propeller, motor and controller (estimate)"),
          "CL_max": In("", 0.0, 0.0, 3.0, "the wing's; with it, the minimum-power speed stays 10 % above the stall")},
         {"CL": "", "drag": "N", "L_D": "", "P_air": "W", "P_elec": "W", "V_min_power": "m/s"},
         f"{ANDERSON}, ch. 6 (drag polar, power required)",
         "steady level flight above the stall; CL under the wing's CL_max")
def level_flight_power(m, S, V, AR, CD0, e, rho, eff, CL_max, warn):
    W = m * G0
    q = 0.5 * rho * V ** 2
    CL = W / (q * S)
    k = 1 / (math.pi * e * AR)
    D = q * S * (CD0 + k * CL ** 2)
    _need(warn, CL < (CL_max or 1.4), f"CL {CL:.2f} needed: near or past the stall" + ("" if CL_max else " of most small wings"))
    vmp = math.sqrt(2 * W / (rho * S)) * (k / (3 * CD0)) ** 0.25 if CD0 > 0 else math.nan
    if CL_max:  # the minimum-power speed needs CL = sqrt(3 CD0 / k), often past a small wing's stall (review N26)
        floor = 1.1 * math.sqrt(2 * W / (rho * S * CL_max))
        if vmp < floor:
            warn.append(f"minimum power would need CL {math.sqrt(3 * CD0 / k):.2f}, past CL_max {CL_max:g}: "
                        f"V_min_power is 1.1 times the stall speed")
            vmp = floor
    return {"CL": CL, "drag": D, "L_D": W / D, "P_air": D * V, "P_elec": D * V / eff, "V_min_power": vmp}


# -- tolerances ------------------------------------------------------------------------------
from ..check import stack as _tol  # noqa: E402 (pure Python; here so the formula sits with its kin)


@formula("Tolerance stack of a chain of dimensions: worst case and root sum square. "
         "dims=\"10+-0.1, 20+0.05-0, -29.8\": a minus sign subtracts a dimension; one without a "
         "tolerance takes ISO 2768-1 m.",
         {"dims": In("mm", lo=None, doc="20, 20+-0.1, 20+0.05-0 or -20, separated by commas", parse=_tol.parse)},
         {"nominal": "mm", "wc_min": "mm", "wc_max": "mm", "rss_min": "mm", "rss_max": "mm", "iso2768_m": ""},
         f"{_tol.SOURCE_METHOD}; {_tol.SOURCE_ISO} for a dimension given no tolerance",
         "a chain along one direction of independent dimensions; RSS assumes each varies normally about "
         "the middle of its tolerance at the same capability, and fits long chains better than short ones")
def stack(dims, warn):
    g = _tol.stack(dims)
    out = {"nominal": g["nominal"], "wc_min": g["worst_case"][0], "wc_max": g["worst_case"][1],
           "rss_min": g["rss"][0], "rss_max": g["rss"][1],
           "iso2768_m": ",".join(str(i + 1) for i in g["iso2768_m_defaults"]) or None}
    if not all(math.isfinite(v) for k, v in out.items() if k != "iso2768_m"):
        raise OutOfRange("stack: the dimensions sum past float range")
    return out
