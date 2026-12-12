"""Power transmission: involute spur gears, GT2 timing pulleys, racks, and the mesh check.

A spur gear's teeth are what the ISO 53 basic rack (profile A) leaves when it generates the blank:
true involute flanks from the base circle, and the trochoid root fillet the rack's rounded tip cuts,
undercut included (17 teeth and fewer at 20 degrees: z < 2 / sin^2(20 deg) = 17.1). Nothing is drawn by eye.

    from anyshape.lib import gears
    gears.centre_distance(1, 20, 40)                                        -> 30.0
    gears.mesh({"module": 1, "teeth": 20}, {"module": 1, "teeth": 40}, 30.0)["ok"]  -> True
    gears.gt2_belt(20, 20, 100.0)["loop_teeth"]                             -> 120

    @part(material="POM", process="fdm")              # a gear the design makes
    def drive(teeth=P(20, 8, 200)):
        return gears.make_spur(1.0, teeth, 8.0, bore=5.0)

    buy("gear_m1_20t"), buy("gt2_20t_5mm"), buy("rack_m1_500")          # gears the design buys

Frames: a gear or pulley sits on Z=0, axis Z, a tooth centred on +X. A rack runs along X, centred,
pitch line on Y=0, teeth up +Y, face width from Z=0 up. Two gears mesh along X when the second is at
(centre_distance, 0) turned by `mate_turn(z2)`. Kernel imports stay inside the functions.
"""
from __future__ import annotations

import math

from ..api import P, part

SOURCES = {
    "iso53": "ISO 53:1998 basic rack, profile A: pressure angle 20 deg, addendum 1.0 m, dedendum 1.25 m, "
             "root radius 0.38 m (estimate: the standard's values as widely reproduced; its text not read this session)",
    "iso21771": "ISO 21771 gear geometry: d = m z, db = d cos(alpha), a = m (z1 + z2) / 2, involute function, "
                "transverse contact ratio and backlash on the working pitch circle (computed from these)",
    "gt2": "GT2 2 mm pitch belt: pitch line 0.254 mm outside the pulley's outside diameter, tooth height 0.75 mm, "
           "groove 1.49 mm wide with a 0.555 mm bottom radius (estimate: values widely published from the belt "
           "maker's drive manual, not read this session); hub and flange sizes typical of stock pulleys (estimate)",
    "rack": "Stock racks: module 1 is 15 x 15 mm with the pitch line 14 mm from the back (estimate, typical maker tables)",
}

RACK = {"ha": 1.0, "hf": 1.25, "rho": 0.38}  # ISO 53 profile A, in modules
GT2 = {"pitch": 2.0, "pld": 0.254, "depth": 0.75, "r": 0.555, "half": 0.747}  # mm, see SOURCES["gt2"]
MODULES = (0.5, 0.8, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0)  # ISO 54 first choice
N_SPLINE = 10  # points a flank spline passes through: involute within 1 micrometre at module 1


def inv(a: float) -> float:
    """The involute function tan(a) - a, a in radians."""
    return math.tan(a) - a


def centre_distance(m: float, z1: int, z2: int) -> float:
    """Centre distance of two standard external spur gears in mesh, mm: a = m (z1 + z2) / 2."""
    if not (m > 0 and z1 > 0 and z2 > 0):
        raise ValueError(f"module and teeth must be positive, got m={m!r}, z1={z1!r}, z2={z2!r}")
    return m * (z1 + z2) / 2.0


def mate_turn(z2: int) -> float:
    """Degrees to turn a gear of z2 teeth (a tooth on +X) so it meshes with a tooth of a gear on its -X side."""
    return 180.0 - 180.0 / z2


def pitch_diameter(m: float, z: int) -> float:
    return m * z


def gt2_pitch_diameter(z: int) -> float:
    """GT2 pulley pitch diameter, mm: z x 2 mm / pi (the belt's pitch line, outside the teeth)."""
    return z * GT2["pitch"] / math.pi


def _belt_length(d1: float, d2: float, c: float) -> float:
    """Pitch length of an open belt on two pitch circles c apart (exact: straight spans and arcs of wrap)."""
    b = math.asin((d1 - d2) / (2 * c))
    return 2 * c * math.cos(b) + math.pi * (d1 + d2) / 2 + b * (d1 - d2)


def gt2_belt(z1: int, z2: int, distance: float) -> dict:
    """The closed GT2 belt for pulleys of z1 and z2 teeth `distance` mm apart (computed).

    Gives the pitch length and its tooth count, the nearest whole loop (`loop_teeth`, 2 mm a tooth)
    and the centre distance that loop needs (`loop_distance`), the wrap on the smaller pulley and its
    teeth in mesh. Fewer than 6 in mesh is a problem: the belt may skip (estimate, the belt makers'
    usual minimum)."""
    d1, d2 = gt2_pitch_diameter(z1), gt2_pitch_diameter(z2)
    clear = (d1 + d2) / 2
    if not distance > clear:
        raise ValueError(f"distance {distance:g} mm must be over {clear:.3f} mm, where the pulleys' belts touch")
    L = _belt_length(d1, d2, distance)
    n = max(round(L / GT2["pitch"]), math.ceil(_belt_length(d1, d2, clear + 1e-6) / GT2["pitch"]))
    lo, hi = clear + 1e-9, max(distance, n * GT2["pitch"])
    for _ in range(100):  # the length grows with the distance: bisect for the loop's distance
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _belt_length(d1, d2, mid) < n * GT2["pitch"] else (lo, mid)
    wrap = 180.0 - 2 * math.degrees(math.asin(abs(d1 - d2) / (2 * distance)))
    in_mesh = min(z1, z2) * wrap / 360.0
    problems = [] if in_mesh >= 6 else [f"the smaller pulley holds {in_mesh:.1f} teeth of belt; under 6 it may skip"]
    return {"ok": not problems, "problems": problems, "length_mm": round(L, 3), "teeth": round(L / GT2["pitch"], 3),
            "loop_teeth": n, "loop_mm": n * GT2["pitch"], "loop_distance": round((lo + hi) / 2, 3),
            "wrap_deg": round(wrap, 2), "teeth_in_mesh": round(in_mesh, 2)}


# -- spur gear profile (pure math) --------------------------------------------------------------
def _flank(m: float, z: int, alpha_deg: float = 20.0, backlash: float = 0.0, n: int = N_SPLINE):
    """One flank of the tooth centred on +X as [(radius, half angle)] from the root to the tip, the
    index where the involute starts, and the root and tip half angles.

    Rack frame: u along the pitch line, v up from it (into the gear is negative). The gear turns phi
    while the rack moves r*phi; a rack point (u, v) is at R(-phi) (u - r phi, r + v) on the gear."""
    if not (m > 0 and z >= 3):
        raise ValueError(f"module must be positive and teeth at least 3, got {m!r}, {z!r}")
    a = math.radians(alpha_deg)
    r = m * z / 2
    rb, ra = r * math.cos(a), r + RACK["ha"] * m
    s = math.pi * m / 2 - backlash  # tooth thickness on the pitch circle
    if s < 0.25 * math.pi * m:
        raise ValueError(f"backlash {backlash:g} mm must be under {0.25 * math.pi * m:.3g} mm, a quarter of the pitch, at module {m:g}")
    hf = RACK["hf"] * m
    # the rack's tip-corner circle: ISO radius, or the largest that fits a steep pressure angle
    rho = min(RACK["rho"] * m, ((math.pi * m - s) / 2 - hf * math.tan(a)) / (1 / math.cos(a) - math.tan(a)))
    if rho <= 0:
        raise ValueError(f"pressure angle {alpha_deg:g} must be under about 32 degrees: the rack tooth comes to a point")
    vc = -(hf - rho)
    uc = max(0.0, (math.pi * m - s) / 2 + vc * math.tan(a) - rho / math.cos(a))
    phi0, phie = uc / r, (uc - abs(vc) / math.tan(a)) / r

    def fil(phi):
        cx = uc - r * phi
        L = math.hypot(cx, vc)
        qx, qy = cx + rho * cx / L, r + vc + rho * vc / L
        c, sn = math.cos(phi), math.sin(phi)
        gx, gy = qx * c + qy * sn, -qx * sn + qy * c
        return math.hypot(gx, gy), math.pi / z - (math.pi / 2 - math.atan2(gy, gx))

    psi_p = s / (2 * r) + inv(a)

    def invo(R):
        return psi_p - inv(math.acos(min(1.0, rb / R)))

    h = abs(vc) + rho * math.sin(a)  # depth where the rack's straight flank ends
    phij = phie
    if h / math.sin(a) > r * math.sin(a):  # undercut: the fillet cuts into the involute; find where
        def g(phi):
            R, ps = fil(phi)
            return ps - invo(R) if R > rb else -1.0
        steps = [phi0 + (phie - phi0) * i / 200 for i in range(201)]
        hit = next((i for i in range(200) if g(steps[i]) <= 0 < g(steps[i + 1])), None)
        if hit is None:
            raise ValueError(f"teeth must be more than {z} at pressure angle {alpha_deg:g}: the undercut leaves no flank")
        lo, hi = steps[hit], steps[hit + 1]
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if g(mid) <= 0 else (lo, mid)
        phij = lo
    fillet = [fil(phi0 + (phij - phi0) * (1 - math.cos(math.pi * i / n)) / 2) for i in range(n + 1)]
    Rj = fillet[-1][0]
    tj, ta = math.sqrt(max(0.0, (Rj / rb) ** 2 - 1)), math.sqrt((ra / rb) ** 2 - 1)
    tip = invo(ra)
    if tip * ra < 0.05 * m:
        raise ValueError(f"teeth must be more than {z} at pressure angle {alpha_deg:g}: the tooth comes to a point")
    invol = [(rb * math.sqrt(1 + t * t), 0.0) for t in (tj + (ta - tj) * i / n for i in range(1, n + 1))]
    invol = [(R, invo(R)) for R, _ in invol]
    fillet[-1] = (Rj, invo(Rj))  # the junction: both pieces share this exact point
    return fillet + invol, n, fillet[0][1], tip


def _polar(R: float, ang: float) -> tuple[float, float]:
    return R * math.cos(ang), R * math.sin(ang)


def _spur_points(m, z, alpha_deg, backlash, n):
    """Per tooth: (lower flank root to tip, upper flank tip to root) as xy points."""
    fl, _, _, _ = _flank(m, z, alpha_deg, backlash, n)
    teeth = []
    for k in range(z):
        c = 2 * math.pi * k / z
        teeth.append(([_polar(R, c - ps) for R, ps in fl], [_polar(R, c + ps) for R, ps in reversed(fl)]))
    return teeth


def profile(m: float, z: int, pressure_angle: float = 20.0, backlash: float = 0.0, n: int = 40) -> list:
    """The gear's outline as a closed polygon of xy points (mm), counter-clockwise, tooth 0 on +X."""
    fl, _, root, tip = _flank(m, z, pressure_angle, backlash, n)
    r = m * z / 2
    ra, rf = r + RACK["ha"] * m, fl[0][0]
    out = []
    for k in range(z):
        c = 2 * math.pi * k / z
        out += [_polar(R, c - ps) for R, ps in fl]
        out += [_polar(ra, c - tip + 2 * tip * i / n) for i in range(1, n)]
        out += [_polar(R, c + ps) for R, ps in reversed(fl)]
        span = 2 * math.pi / z - 2 * root
        out += [_polar(rf, c + root + span * i / n) for i in range(1, n)] if span > 1e-12 else []
    return out


def _shoelace(pts) -> float:
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))


def area(m: float, z: int, pressure_angle: float = 20.0, backlash: float = 0.0, bore: float = 0.0) -> float:
    """Face area of a spur gear, mm2: its outline less the bore."""
    return _shoelace(profile(m, z, pressure_angle, backlash, 60)) - math.pi / 4 * bore ** 2


# -- tooth strength -----------------------------------------------------------------------------
def lewis_y(m: float, z: int, pressure_angle: float = 20.0) -> float:
    """Lewis form factor of the generated tooth (computed): the parabola of uniform strength with its
    apex where the load line from the tip crosses the tooth's centre line, inscribed in the real
    fillet; Y = 2 x / (3 m), x = t^2 / (4 l). Within 5% of Shigley's Table 14-2 for 12 to 300 teeth."""
    fl, _, _, tip = _flank(m, z, pressure_angle, 0.0, 400)
    a = math.radians(pressure_angle)
    rb, ra = m * z / 2 * math.cos(a), m * z / 2 + RACK["ha"] * m
    px, py = ra * math.cos(tip), ra * math.sin(tip)
    ang = tip - math.acos(rb / ra)  # the tip's normal touches the base circle here
    bx, by = rb * math.cos(ang), rb * math.sin(ang)
    xa = px + (bx - px) * py / (py - by)
    x = min((R * math.sin(ps)) ** 2 / (xa - R * math.cos(ps)) for R, ps in fl if R * math.cos(ps) < xa - 1e-9)
    return 2 * x / (3 * m)


def strength(g: dict, torque_nm: float) -> dict:
    """Tooth bending stress of a spur gear (parameters as `spur_gear` takes them) carrying `torque_nm`,
    by Lewis: sigma = Wt / (F m Y), Wt = 2 T / d (computed), against its material's yield.

    Lewis has no dynamic, overload, size or fatigue factor: it bounds a static load, it does not rate a
    gear for life. Under 2 on yield is a problem (estimate: a common margin for that reason)."""
    from . import materials
    m, z, w = float(g["module"]), int(g["teeth"]), float(g["width"])
    y = lewis_y(m, z, float(g.get("pressure_angle", 20.0)))
    wt = 2000.0 * torque_nm / (m * z)
    sigma = wt / (w * m * y)
    mat = materials.get(g.get("material", "mild_steel"))
    sf = mat["yield_mpa"] / sigma if sigma > 0 else math.inf
    problems = [] if sf >= 2 else [f"tooth bending {sigma:.1f} MPa leaves {sf:.2f} times margin to the {mat['yield_mpa']:g} MPa yield of "
                                   f"{g.get('material', 'mild_steel')}; keep 2 or more: a wider face, a larger module or a stronger material"]
    return {"ok": not problems, "problems": problems, "stress_mpa": round(sigma, 2), "lewis_y": round(y, 4),
            "tangential_n": round(wt, 2), "yield_mpa": mat["yield_mpa"], "safety": round(sf, 2), "kind": "computed"}


# -- the mesh check -----------------------------------------------------------------------------
def mesh(g1: dict, g2: dict, distance: float | None = None) -> dict:
    """Whether two external spur gears mesh at `distance` (mm between axes; None: the standard one).

    g1, g2 are parameters as `spur_gear` and the catalog take them: module, teeth, and optionally
    pressure_angle (20) and backlash (0). Returns ok, problems, centre_distance, error_mm, the
    working pressure angle, the transverse contact ratio and the backlash on the working pitch
    circle (all computed, ISO 21771 geometry). Too close is a bind (backlash under zero); too far is
    a contact ratio under 1.2, the usual minimum for smooth running.

    A rack is parameters without teeth (as `rack` and the catalog's racks take them); `distance` is
    then from the gear's axis to the rack's pitch line."""
    m1, m2 = float(g1["module"]), float(g2["module"])
    if "teeth" not in g1 and "teeth" in g2:
        g1, g2, m1, m2 = g2, g1, m2, m1
    z1, z2 = int(g1["teeth"]), (int(g2["teeth"]) if "teeth" in g2 else None)
    a1, a2 = float(g1.get("pressure_angle", 20.0)), float(g2.get("pressure_angle", 20.0))
    problems = []
    if not math.isclose(m1, m2, rel_tol=1e-9):
        problems.append(f"modules differ: {m1:g} and {m2:g}; gears mesh only at one module")
    if not math.isclose(a1, a2, rel_tol=1e-9):
        problems.append(f"pressure angles differ: {a1:g} and {a2:g} degrees")
    if problems:
        return {"ok": False, "problems": problems}
    m, al = m1, math.radians(a1)
    a = centre_distance(m, z1, z2) if z2 else m * z1 / 2
    d = a if distance is None else float(distance)
    out = {"centre_distance": a, "distance": d, "error_mm": round(d - a, 6),
           "undercut": [z for z in (z1, z2) if z and z < 2 * RACK["ha"] / math.sin(al) ** 2]}
    if z2 is None:  # rack and pinion: the working pressure angle stays alpha; moving the rack out adds backlash
        r, ha = a, RACK["ha"] * m
        rb, ra = r * math.cos(al), r + ha
        eps = (math.sqrt(ra ** 2 - rb ** 2) - r * math.sin(al) + (ha - (d - a)) / math.sin(al)) / (math.pi * m * math.cos(al))
        j = 2 * (d - a) * math.tan(al) + float(g1.get("backlash", 0.0)) + float(g2.get("backlash", 0.0))
        out.update(working_angle_deg=round(math.degrees(al), 4), contact_ratio=round(eps, 3), backlash_mm=round(j, 4))
        if j < -1e-4:
            problems.append(f"{-out['error_mm']:.3f} mm too close: the teeth bind; set the rack's pitch line {a:g} mm from the axis")
        if eps < 1.2:
            problems.append(f"contact ratio {eps:.2f} is under 1.2: one pair of teeth does not hand over smoothly to the next")
        return {"ok": not problems, "problems": problems, **out}
    if d * 1.0 < a * math.cos(al) + 1e-9:
        problems.append(f"{d:g} mm is far too close: the base circles meet at {a * math.cos(al):.3f} mm")
        return {"ok": False, "problems": problems, **out}
    aw = math.acos(a * math.cos(al) / d)
    r1, r2 = m * z1 / 2, m * z2 / 2
    rb1, rb2, ra1, ra2 = r1 * math.cos(al), r2 * math.cos(al), r1 + RACK["ha"] * m, r2 + RACK["ha"] * m
    eps = (math.sqrt(ra1 ** 2 - rb1 ** 2) + math.sqrt(ra2 ** 2 - rb2 ** 2) - d * math.sin(aw)) / (math.pi * m * math.cos(al))
    dw1 = 2 * d * z1 / (z1 + z2)
    sw = [dw * ((math.pi * m / 2 - float(g.get("backlash", 0.0))) / (m * zz) + inv(al) - inv(aw))
          for g, zz, dw in ((g1, z1, dw1), (g2, z2, dw1 * z2 / z1))]
    j = math.pi * dw1 / z1 - sw[0] - sw[1]
    out.update(working_angle_deg=round(math.degrees(aw), 4), contact_ratio=round(eps, 3), backlash_mm=round(j, 4))
    if j < -1e-4:
        problems.append(f"{-out['error_mm']:.3f} mm too close: the teeth bind ({j:.3f} mm backlash); set the axes {a:g} mm apart")
    if eps < 1.2:
        problems.append(f"contact ratio {eps:.2f} is under 1.2: one pair of teeth does not hand over smoothly to the next"
                        + (f"; set the axes {a:g} mm apart" if d > a + 1e-6 else ""))
    return {"ok": not problems, "problems": problems, **out}


# -- kernel builders ----------------------------------------------------------------------------
def _face(edges):
    from build123d import Face, Wire
    return Face(Wire(edges))


def _extrude(face, h: float):
    from build123d import extrude
    return extrude(face, amount=h, dir=(0, 0, 1))


def make_spur(m: float, z: int, width: float, bore: float = 0.0, pressure_angle: float = 20.0, backlash: float = 0.0):
    """A spur gear solid: on Z=0, axis Z, `width` high, a tooth centred on +X, a round bore."""
    from build123d import Edge, Vector
    r = m * z / 2
    rf = r - RACK["hf"] * m
    if not 0 <= bore < 2 * rf - 2 * m:
        raise ValueError(f"bore {bore:g} mm must be under {2 * rf - 2 * m:.3g} mm, the root diameter less a module of rim each side")
    fl, j, root, tip = _flank(m, z, pressure_angle, backlash)
    ra = r + RACK["ha"] * m
    teeth = [([Vector(*p) for p in lo], [Vector(*p) for p in up]) for lo, up in _spur_points(m, z, pressure_angle, backlash, N_SPLINE)]
    n = len(fl)
    edges = []
    for k, (lo, up) in enumerate(teeth):
        c = 2 * math.pi * k / z
        edges += [Edge.make_spline(lo[:j + 1]), Edge.make_spline(lo[j:])]
        edges.append(Edge.make_three_point_arc(lo[-1], Vector(*_polar(ra, c)), up[0]))
        edges += [Edge.make_spline(up[:n - j]), Edge.make_spline(up[n - j - 1:])]
        nxt = teeth[(k + 1) % z][0][0]
        if math.pi / z - root > 1e-9:
            edges.append(Edge.make_three_point_arc(up[-1], Vector(*_polar(rf, c + math.pi / z)), nxt))
    body = _extrude(_face(edges), width)
    if bore > 0:
        from build123d import Align, Cylinder
        body = body - Cylinder(bore / 2, width, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return body


def _gt2_groove(z: int):
    """(outside radius, [(x, y)] of one groove centred on +X: A, T, bottom, T', A')."""
    g = GT2
    R = z * g["pitch"] / math.pi / 2 - g["pld"]
    yc = R - (g["depth"] - g["r"])
    beta = math.asin(g["half"] / R)
    if 2 * beta > 0.9 * 2 * math.pi / z:
        raise ValueError(f"teeth must be at least 10 for GT2, got {z}: the grooves leave no land")
    ax, ay = R * math.cos(beta), R * math.sin(beta)
    dx, dy = yc - ax, -ay
    d = math.hypot(dx, dy)
    t = math.sqrt(d * d - g["r"] ** 2)
    ang, gam = math.atan2(dy, dx), math.asin(g["r"] / d)
    cand = [(ax + t * math.cos(ang + s * gam), ay + t * math.sin(ang + s * gam)) for s in (-1, 1)]
    tx, ty = min(cand, key=lambda p: p[0])  # the tangent on the groove side, not past the outside circle
    return R, [(ax, -ay), (tx, -ty), (yc - g["r"], 0.0), (tx, ty), (ax, ay)]


def _rot(p, ang):
    c, s = math.cos(ang), math.sin(ang)
    return p[0] * c - p[1] * s, p[0] * s + p[1] * c


def _gt2_outline(z: int, n_arc: int = 0):
    """Edges as ("line"|"arc", points) for the toothed section, counter-clockwise, a land on +X."""
    R, gr = _gt2_groove(z)
    out = []
    for k in range(z):
        c = 2 * math.pi * (k + 0.5) / z
        A, T, B, T2, A2 = (_rot(p, c) for p in gr)
        out += [("line", (A, T)), ("arc", (T, B, T2)), ("line", (T2, A2))]
        nxt = _rot(gr[0], c + 2 * math.pi / z)
        out.append(("arc", (A2, _polar(R, c + math.pi / z), nxt)))
    return R, out


def _pulley_dims(z: int, width: float, bore: float, hub: float, flanges: bool) -> dict:
    R, _ = _gt2_groove(z)
    root = R - GT2["depth"]
    if not 0 <= bore < 2 * root - 2.0:
        raise ValueError(f"bore {bore:g} mm must be under {2 * root - 2.0:.3g} mm for a {z} tooth GT2 pulley")
    tw, ft = width + 1.0, (1.0 if flanges else 0.0)
    fd = 2 * R + 3.5
    hd = min(max(16.0, bore + 8.0), max(fd, 2 * R))
    return {"R": R, "tw": tw, "ft": ft, "fd": fd, "hd": hd, "hub": hub, "z0": hub + ft, "H": hub + 2 * ft + tw}


def _edge(kind, pts):
    from build123d import Edge, Vector
    v = [Vector(*p) for p in pts]
    return Edge.make_line(*v) if kind == "line" else Edge.make_three_point_arc(*v)


def make_gt2_pulley(z: int, width: float = 6.0, bore: float = 5.0, hub: float = 7.0, flanges: bool = True):
    """A GT2 (2 mm pitch) pulley: hub from Z=0 (when hub > 0), flange, toothed section, flange; axis Z."""
    from build123d import Align, Cylinder, Pos
    d = _pulley_dims(z, width, bore, hub, flanges)
    _, outline = _gt2_outline(z)
    body = Pos(0, 0, d["z0"]) * _extrude(_face([_edge(k, p) for k, p in outline]), d["tw"])
    al = (Align.CENTER, Align.CENTER, Align.MIN)
    if flanges:
        for z0 in (hub, d["z0"] + d["tw"]):
            body = body + Pos(0, 0, z0) * Cylinder(d["fd"] / 2, d["ft"], align=al)
    if hub > 0:
        body = body + Cylinder(d["hd"] / 2, hub, align=al)
    if bore > 0:
        body = body - Cylinder(bore / 2, d["H"], align=al)
    return body


def _rack_top(m: float, x0: float, x1: float, alpha_deg: float = 20.0):
    """Edges ("line"|"arc", points) of the rack's toothed edge from x0 to past x1, a tooth centred on X=0."""
    a = math.radians(alpha_deg)
    p, hf, ha = math.pi * m, RACK["hf"] * m, RACK["ha"] * m
    rho = min(RACK["rho"] * m, (p / 4 - hf * math.tan(a)) / (1 / math.cos(a) - math.tan(a)))
    vc = -(hf - rho)
    uc = max(0.0, p / 4 + vc * math.tan(a) - rho / math.cos(a))
    vt, xt = vc - rho * math.sin(a), p / 4 + ha * math.tan(a)
    mid = math.radians(-90.0 + (90.0 - alpha_deg) / 2)
    out = []
    k = math.floor(x0 / p - 0.5)
    while (k + 0.5) * p < x1 + p:
        s0 = (k + 0.5) * p  # centre of a space
        f1 = (s0 + uc + rho * math.cos(a), vt)
        f2 = (s0 + p - uc - rho * math.cos(a), vt)
        if uc > 0:
            out.append(("line", ((s0, -hf), (s0 + uc, -hf))))
        out.append(("arc", ((s0 + uc, -hf), (s0 + uc + rho * math.cos(mid), vc + rho * math.sin(mid)), f1)))
        out.append(("line", (f1, (s0 + xt, ha))))
        out.append(("line", ((s0 + xt, ha), (s0 + p - xt, ha))))
        out.append(("line", ((s0 + p - xt, ha), f2)))
        out.append(("arc", (f2, (s0 + p - uc - rho * math.cos(mid), vc + rho * math.sin(mid)), (s0 + p - uc, -hf))))
        if uc > 0:
            out.append(("line", ((s0 + p - uc, -hf), (s0 + p, -hf))))
        k += 1
    return out


def _rack_check(m: float, length: float, height: float) -> None:
    if height <= RACK["hf"] * m + 0.5:
        raise ValueError(f"height {height:g} mm must be over {RACK['hf'] * m + 0.5:g} mm: the dedendum plus 0.5 mm of back")
    if length / (math.pi * m) > 600:
        raise ValueError(f"length must be at most 600 teeth ({600 * math.pi * m:.0f} mm at module {m:g}); join racks end to end")


def make_rack(m: float, length: float, width: float, height: float):
    """A rack along X, centred, pitch line on Y=0, teeth up +Y, back at Y=-height, from Z=0 up `width`."""
    from build123d import Align, Box, Pos
    _rack_check(m, length, height)
    top = _rack_top(m, -length / 2 - math.pi * m, length / 2)
    start, end = top[0][1][0], top[-1][1][-1]
    back = [("line", (end, (end[0], -height))), ("line", ((end[0], -height), (start[0], -height))),
            ("line", ((start[0], -height), start))]
    bar = _extrude(_face([_edge(k, p) for k, p in top + back]), width)
    y0 = -height
    cut = Pos(0, (y0 + RACK["ha"] * m) / 2, 0) * Box(length, RACK["ha"] * m - y0 + 1.0, width, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return bar & cut


def _rack_area(m: float, length: float, height: float, n: int = 16) -> float:
    """Face area of the rack, mm2, from its toothed edge sampled and clipped to the length."""
    pts = []
    for kind, p in _rack_top(m, -length / 2 - math.pi * m, length / 2):
        if kind == "line":
            pts += [p[0]]
        else:  # sample the arc through its three points
            (x1, y1), (x2, y2), (x3, y3) = p
            dd = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
            ux = ((x1 * x1 + y1 * y1) * (y2 - y3) + (x2 * x2 + y2 * y2) * (y3 - y1) + (x3 * x3 + y3 * y3) * (y1 - y2)) / dd
            uy = ((x1 * x1 + y1 * y1) * (x3 - x2) + (x2 * x2 + y2 * y2) * (x1 - x3) + (x3 * x3 + y3 * y3) * (x2 - x1)) / dd
            r0 = math.hypot(x1 - ux, y1 - uy)
            t1, t3 = math.atan2(y1 - uy, x1 - ux), math.atan2(y3 - uy, x3 - ux)
            dt = (t3 - t1 + math.pi) % (2 * math.pi) - math.pi
            pts += [(ux + r0 * math.cos(t1 + dt * i / n), uy + r0 * math.sin(t1 + dt * i / n)) for i in range(n)]
    lo, hi = -length / 2, length / 2
    total = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):  # the toothed edge is a function of x: integrate it
        a, b = max(x0, lo), min(x1, hi)
        if b <= a or x1 == x0:
            continue
        ya = y0 + (y1 - y0) * (a - x0) / (x1 - x0)
        yb = y0 + (y1 - y0) * (b - x0) / (x1 - x0)
        total += (b - a) * ((ya + yb) / 2 + height)
    return total


def _gt2_area(z: int) -> float:
    R, gr = _gt2_groove(z)
    _, _, _, (tx, ty), (ax, ay) = gr
    yc = R - (GT2["depth"] - GT2["r"])
    rg = GT2["r"]
    # one groove's area below the outside circle: the sector to A, less the region inside the groove outline
    tri = abs(_shoelace([(0.0, 0.0), (ax, -ay), (tx, -ty), (tx, ty), (ax, ay)]))
    th = math.atan2(ty, tx - yc)  # arc from T' round the bottom to T: the segment beyond the chord TT'
    seg = rg * rg * ((2 * math.pi - 2 * th) - math.sin(2 * math.pi - 2 * th)) / 2
    groove_outline = tri - seg  # polygon O-A'-T'-T-A minus the circular segment the bottom arc cuts out
    sector = R * R * math.asin(ay / R)  # sector of the outside circle between A' and A
    return math.pi * R * R - z * (sector - groove_outline)


# -- catalog definitions ------------------------------------------------------------------------
@part(bought=True)
def spur_gear(module=P(1.0, 0.2, 20, "mm"), teeth=P(20, 8, 300), width=P(10.0, 0.5, 300, "mm"),
              bore=P(8.0, 0, 500, "mm", "0 for none"), pressure_angle=P(20.0, 14.5, 30, "deg"),
              backlash=P(0.0, 0, 2, "mm", "tooth thinning on the pitch circle"), material=P("mild_steel")):
    "Involute spur gear (ISO 53 rack generated: true involute flanks, trochoid root fillet), on Z=0, axis Z, a tooth on +X. Port `pitch` is on the pitch circle at +X."
    shape = make_spur(module, teeth, width, bore, pressure_angle, backlash)
    r = module * teeth / 2
    from build123d import Pos, Rot
    return shape, {"bottom": Pos(0, 0, 0), "top": Pos(0, 0, width), "center": Pos(0, 0, width / 2),
                   "pitch": Pos(r, 0, width / 2) * Rot(0, 90, 0)}


@part(bought=True)
def gt2_pulley(teeth=P(20, 10, 200), width=P(6.0, 2, 50, "mm", "belt width"), bore=P(5.0, 0, 100, "mm", "0 for none"),
               hub=P(7.0, 0, 50, "mm", "hub length; 0 for none"), flanges=True, material=P("6061-T6")):
    "GT2 timing pulley, 2 mm pitch: hub on Z=0, then flange, teeth for the belt, flange; axis Z. Port `belt` is mid belt on the axis."
    from build123d import Pos
    d = _pulley_dims(teeth, width, bore, hub, flanges)
    shape = make_gt2_pulley(teeth, width, bore, hub, flanges)
    return shape, {"bottom": Pos(0, 0, 0), "top": Pos(0, 0, d["H"]), "belt": Pos(0, 0, d["z0"] + d["tw"] / 2)}


@part(bought=True)
def rack(module=P(1.0, 0.2, 20, "mm"), length=P(500.0, 10, 2000, "mm"), width=P(15.0, 1, 300, "mm"),
         height=P(14.0, 1, 500, "mm", "back face to the pitch line"), material=P("mild_steel")):
    "Gear rack (ISO 53 profile) along X, centred: pitch line on Y=0, teeth up +Y, back at -height, face from Z=0 up."
    from build123d import Pos
    shape = make_rack(module, length, width, height)
    return shape, {"pitch": Pos(0, 0, width / 2), "back": Pos(0, -height, width / 2),
                   "start": Pos(-length / 2, 0, width / 2), "end": Pos(length / 2, 0, width / 2)}


MODELS = ("spur_gear", "gt2_pulley", "rack")


def volume(name: str, p: dict) -> float:
    """Solid volume, mm3, from the outlines (no kernel)."""
    if name == "spur_gear":
        return area(p["module"], p["teeth"], p["pressure_angle"], p["backlash"], p["bore"]) * p["width"]
    if name == "gt2_pulley":
        d = _pulley_dims(p["teeth"], p["width"], p["bore"], p["hub"], p["flanges"])
        v = _gt2_area(p["teeth"]) * d["tw"] + 2 * d["ft"] * math.pi / 4 * d["fd"] ** 2 + d["hub"] * math.pi / 4 * d["hd"] ** 2
        return v - math.pi / 4 * p["bore"] ** 2 * d["H"]
    if name == "rack":
        _rack_check(p["module"], p["length"], p["height"])
        return _rack_area(p["module"], p["length"], p["height"]) * p["width"]
    raise KeyError(name)


def mass(name: str, p: dict) -> tuple:
    """(grams, kind, basis) from the outline's volume and the material's density."""
    from . import materials
    mat = materials.get(p["material"])
    return (round(volume(name, p) * mat["density_g_cm3"] / 1000, 2), "computed",
            f"tooth outline volume x {p['material']} {mat['density_g_cm3']:g} g/cm3")
