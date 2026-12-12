"""Print files for made parts: orientation, fit, STL and 3MF, slicing.

`prepare(design, path="", slice=True)` stands each printed part on the face that leaves the least
overhang (then the lowest height) of the six axis directions, turns it about Z if that is what
makes it fit the bed, writes `out/print/<name>.stl` and `.3mf` from the mesh it measured, and
slices with PrusaSlicer when it is installed. Without the slicer, time and filament are a stated
estimate from the volume.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import zipfile
from pathlib import Path

import numpy as np

from . import common
from .geo import UPS, fit_xy, rot_z

SLICER = "/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer"
PRINTER = {  # settings.printer defaults: a Prusa MK4 class printer
    "volume": [250, 210, 220],  # mm, Prusa MK4 build volume (datasheet, prusa3d.com product page)
    "nozzle": 0.4, "layer": 0.2, "infill": 20, "perimeters": 2,
    "solid_layers": 3,  # top and bottom skins: the slicer's default (PrusaSlicer --help-fff), not passed to it
    "overhang_deg": 45.0,  # from horizontal: steeper faces print without support
    "sla_overhang_deg": 30.0,  # resin holds shallower overhangs: Formlabs design guide, 19 to 30 deg (estimate)
    "max_overhang_mm2": 100.0,  # more than this unsupported is flagged, and sliced with support
    "slicer": SLICER,
}
WARNINGS = ("Floating object part", "Floating bridge anchors", "Long bridging extrusions",
            "Collapsing overhang", "Loose extrusions", "Low bed adhesion", "Thin fragile part")


def printer(design) -> dict:
    """`settings.printer` over the defaults, checked: a bad value raises ValueError naming it."""
    over = common.setting(design, "printer", {}) or {}
    if not isinstance(over, dict):
        raise ValueError(f"settings.printer must be a table of printer settings, got {over!r}")
    cfg = {**PRINTER, **over}
    vol = cfg["volume"]
    if not (isinstance(vol, (list, tuple)) and len(vol) == 3 and all(isinstance(v, (int, float)) and v > 0 for v in vol)):
        raise ValueError(f"settings.printer.volume must be three sizes in mm, x, y and z, got {vol!r}")
    for k in ("nozzle", "layer", "infill", "perimeters", "solid_layers", "overhang_deg", "sla_overhang_deg",
              "max_overhang_mm2"):
        if not isinstance(cfg[k], (int, float)) or isinstance(cfg[k], bool) or cfg[k] < 0:
            raise ValueError(f"settings.printer.{k} must be a number of at least 0, got {cfg[k]!r}")
    return cfg


def overhang_deg(cfg: dict, process: str) -> float:
    """The angle from horizontal below which a face needs support, by process."""
    return cfg["sla_overhang_deg"] if process == "sla" else cfg["overhang_deg"]


def orient(part, cfg: dict, process: str = "fdm") -> dict:
    """The best stand for `process` that fits the build volume; every stand when none fits."""
    vol = cfg["volume"]
    best = part.best(overhang_deg(cfg, process), process)
    for s in best:
        R = UPS[s["up"]]
        V = part.V @ R.T
        if s["height"] > vol[2] + 1e-6:
            continue
        turn = fit_xy(V, (vol[0], vol[1]))
        if turn is not None:
            return {**s, "R": rot_z(turn) @ R, "turn_deg": round(turn, 1), "fits": True}
    s = best[0]
    return {**s, "R": UPS[s["up"]], "turn_deg": 0.0, "fits": False}


def placed(part, R: np.ndarray, vol) -> np.ndarray:
    """Vertices turned by R, sitting on z = 0, centred on the bed."""
    V = part.V @ R.T
    lo, hi = V.min(axis=0), V.max(axis=0)
    return V - np.array([(lo[0] + hi[0]) / 2 - vol[0] / 2, (lo[1] + hi[1]) / 2 - vol[1] / 2, lo[2]])


def write_stl(path: Path, V: np.ndarray, T: np.ndarray) -> None:
    tri = V[T].astype(np.float32)
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    rec = np.zeros(len(T), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = n, tri
    with open(path, "wb") as f:
        f.write(b"anyshape binary STL, millimetres".ljust(80, b" "))
        f.write(np.uint32(len(T)).tobytes())
        f.write(rec.tobytes())


def write_3mf(path: Path, V: np.ndarray, T: np.ndarray, name: str) -> None:
    verts = "".join(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in V)
    tris = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in T)
    model = ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
             f'<metadata name="Title">{name}</metadata><resources><object id="1" type="model">'
             f"<mesh><vertices>{verts}</vertices><triangles>{tris}</triangles></mesh></object></resources>"
             '<build><item objectid="1"/></build></model>')
    types = ('<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", model)


def estimate(design, part, support_mm3: float, cfg: dict, material: str | None, up: str | None = None) -> dict:
    """Filament and time without a slicer: shells, infill and support from the volume. An estimate.

    Walls are `perimeters` lines thick; with the build direction `up` known, faces turn from
    walls into top and bottom skins of `solid_layers` layers as they lie flat."""
    rho, _, _ = common.density(material)
    shell_t = cfg["perimeters"] * cfg["nozzle"] * 1.125  # line width 1.125 x nozzle
    t = shell_t
    if up is not None:
        nz = np.abs(part.normal @ UPS[up][2])
        t = shell_t * (1 - nz) + cfg["solid_layers"] * cfg["layer"] * nz
    shell = min(part.volume, float((part.area * t).sum()))
    solid = shell + (part.volume - shell) * cfg["infill"] / 100 + support_mm3 * 0.25  # support at ~25 % density
    flow = common.rate(design, "fdm", "flow_mm3_per_s")
    surf = common.rate(design, "fdm", "surface_s_per_mm2")
    time_h = (solid / flow + part.area.sum() * surf) / 3600 + common.rate(design, "fdm", "overhead_h")
    return {"grams": round(solid / 1000 * rho, 1), "time_h": round(time_h, 2), "kind": "estimate",
            "basis": f"walls {shell_t:.2f} mm" + (f", skins {cfg['solid_layers']} layers" if up else "")
                     + f", infill {cfg['infill']} %, support 25 %, {flow:g} mm3/s plus "
                     f"{surf:g} s/mm2 of surface (fitted to the slicer), density {rho} g/cm3; slice for real numbers"}


def solid_estimate(design, node, part, proc: str) -> dict:
    """Resin and powder parts print solid: the part's mass (resin adds its supports) and the
    machine time of the cost model. An estimate."""
    from .cost import MODELS
    rho, _, _ = common.density(node.material)
    factor = common.rate(design, "sla", "support_factor") if proc == "sla" else 1.0
    m = MODELS[proc](design, node, part, "service")
    return {"grams": round(part.volume * factor / 1000 * rho, 1), "time_h": round(float(m["time_h"]), 2),
            "kind": "estimate", "basis": f"solid {proc.upper()} part at {rho} g/cm3"
            + (f", supports x{factor:g}" if factor != 1 else "") + f"; {m['basis']}"}


def slice_stl(stl: Path, cfg: dict, material: str | None, supports: bool, run: bool = True) -> dict:
    """Slice `stl`, or reuse `<name>.slice.json` when it was sliced from the same bytes with the
    same settings. With `run` False only a matching record answers; nothing is sliced."""
    x, y, z = cfg["volume"]
    mat = common.fdm_material(material)
    rho, _, _ = common.density(material)
    gcode = stl.with_suffix(".gcode")
    cmd = [cfg["slicer"], "--export-gcode", "--bed-shape", f"0x0,{x}x0,{x}x{y},0x{y}",
           "--max-print-height", str(z), "--nozzle-diameter", str(cfg["nozzle"]),
           "--layer-height", str(cfg["layer"]), "--first-layer-height", str(cfg["layer"]),
           "--filament-type", mat["name"], "--filament-density", str(rho),
           "--temperature", str(mat["nozzle_c"]), "--first-layer-temperature", str(mat["nozzle_c"]),
           "--bed-temperature", str(mat["bed_c"]), "--first-layer-bed-temperature", str(mat["bed_c"]),
           "--fill-density", f"{min(100, cfg['infill'])}%", "--perimeters", str(cfg["perimeters"]),
           "--binary-gcode=0", "-o", str(gcode), str(stl)] + (["--support-material"] if supports else [])
    pattern = cfg.get("fill_pattern") or ("rectilinear" if cfg["infill"] >= 100 else None)
    if pattern:  # the slicer's default pattern (stars) refuses 100 % density
        cmd[1:1] = ["--fill-pattern", str(pattern)]
    record = stl.with_suffix(".slice.json")
    h = hashlib.sha256(stl.read_bytes())
    h.update(json.dumps([c for c in cmd if c not in (str(gcode), str(stl))]).encode())
    key = h.hexdigest()
    try:
        old = json.loads(record.read_text())
    except (OSError, ValueError):
        old = None
    if old and old.get("key") == key and (not run or gcode.exists()):
        return {**old, "sliced": True, "gcode": gcode if gcode.exists() else None}
    if not run:
        return {"sliced": False}
    if not Path(cfg["slicer"]).exists():
        return {"sliced": False, "error": f"no slicer at {cfg['slicer']}"}
    gcode.unlink(missing_ok=True)  # never read what an earlier run left
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return {"sliced": False, "error": "slicer took over 600 s"}
    text = r.stdout + r.stderr
    res = {"sliced": False, "warnings": [w for w in WARNINGS if w in text]}
    if r.returncode or not gcode.exists():
        res["error"] = (re.findall(r".*(?:outside|Nothing to print|empty|error|Error).*", text)
                        or [text.strip()[-200:] or f"exit {r.returncode}"])[0].strip()
        return res
    g = gcode.read_text(errors="ignore")
    grams = re.search(r"; total filament used \[g\] = ([\d.]+)", g)
    t = re.search(r"; estimated printing time \(normal mode\) = (.+)", g)
    mins = 0.0
    for n, unit in re.findall(r"(\d+)([dhms])", t.group(1) if t else ""):
        mins += int(n) * {"d": 1440, "h": 60, "m": 1, "s": 1 / 60}[unit]
    res.update(sliced=True, grams=float(grams.group(1)) if grams else None, time_h=round(mins / 60, 2),
               layers=g.count(";LAYER_CHANGE"))
    record.write_text(json.dumps({"key": key, **{k: res[k] for k in ("grams", "time_h", "layers", "warnings")}}))
    return res | {"gcode": gcode}


def prepare(design, path: str = "", slice: bool = True, out: Path | None = None) -> list[dict]:
    """One record per distinct printed part under `path` (`qty` copies, at `paths`): orientation,
    fit, files, and time and filament for one copy."""
    cfg = printer(design)
    if out is None:
        out = (design.project.out if design.project is not None else Path("out")) / "print"
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    target = design.node(path)
    nodes = [n for n in common.made_nodes(design, path)
             if target.is_leaf or common.process_of(n) in common.PRINTED
             or common.process_of(n) is None and common.material_class(n.material) == "plastic"]
    rows = []
    for g in common.groups(design, nodes):  # identical parts: one set of files, `qty` copies
        node, more = g["node"], {"qty": g["qty"], "paths": g["paths"]}
        try:
            rows.append(_prepare_one(design, node, cfg, out, slice) | more)
        except Exception as e:  # one bad part leaves the others printed
            rows.append({"path": node.path, "error": f"{type(e).__name__}: {e}", "fits": False,
                         "grams": 0.0, "time_h": 0.0} | more)
    return rows


def _prepare_one(design, node, cfg: dict, out: Path, slice: bool) -> dict:
    part = common.part_of(design, node)
    proc = common.process_of(node) or "fdm"
    o = orient(part, cfg, proc)
    V = placed(part, o["R"], cfg["volume"])
    size = (V.max(axis=0) - V.min(axis=0)).round(2).tolist()
    support = part.support_mm3(o) if proc != "sls" else 0.0
    name = common.slug(design, node)
    stl, tmf = out / f"{name}.stl", out / f"{name}.3mf"
    write_stl(stl, V, part.T)
    write_3mf(tmf, V, part.T, name)
    rec = {"path": node.path, "process": proc, "material": node.material,
           "up": o["up"], "turn_deg": o["turn_deg"], "size": size, "fits": o["fits"],
           "volume_mm3": round(part.volume, 1), "overhang_mm2": round(o["overhang_mm2"], 1) if proc != "sls" else 0.0,
           "support_mm3": round(support, 1), "bed_mm2": round(o["bed_mm2"], 1),
           "stl": stl, "3mf": tmf}
    if not o["fits"]:
        lo, hi = part.lo, part.hi
        rec["split"] = split_plan((hi - lo).round(3).tolist(), cfg["volume"])
        rec["pieces"], rec["pins"] = prepare_pieces(design, node, design.shape(node), cfg, out, name)
    rec.update(estimate(design, part, support, cfg, node.material, o["up"]) if proc == "fdm"
               else solid_estimate(design, node, part, proc))
    if rec["process"] == "fdm" and o["fits"]:  # without `slice`, only an earlier slice of the same file answers
        s = slice_stl(stl, cfg, node.material, o["overhang_mm2"] > cfg["max_overhang_mm2"], run=slice)
        if s.get("sliced"):
            rec.update(grams=s["grams"], time_h=s["time_h"], layers=s["layers"], kind="computed",
                       basis="PrusaSlicer, " + f"{cfg['layer']} mm layers, {cfg['infill']} % infill")
            _remember(design, node, cfg, rec)
            if s.get("gcode"):
                rec["gcode"] = s["gcode"]
            if s["warnings"]:
                rec["warnings"] = s["warnings"]
        elif slice:
            rec["slicer"] = s.get("error", "failed")
    return rec


SLICE_KEYS = ("nozzle", "layer", "infill", "perimeters", "solid_layers", "fill_pattern", "overhang_deg",
              "max_overhang_mm2", "volume", "slicer")


def _signature(cfg: dict, material: str | None) -> str:
    return json.dumps([material, {k: cfg.get(k) for k in SLICE_KEYS}], sort_keys=True)


def _record_path(design, node) -> Path | None:
    if design.project is None or not node.shape_key:
        return None
    return design.project.dir / ".anyshape" / "cache" / "print" / f"{node.shape_key}.json"


def _remember(design, node, cfg: dict, rec: dict) -> None:
    """Keep the slicer's numbers by shape key, for `sliced` (and the mass of the part)."""
    path = _record_path(design, node)
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"sig": _signature(cfg, node.material), "grams": rec["grams"],
                                    "time_h": rec["time_h"], "basis": rec["basis"]}))
    except OSError:
        pass


def sliced(design, node) -> dict | None:
    """The slicer's grams and hours for a part, when it was sliced as the project's printer and
    material now say: `{grams, time_h, kind: computed, basis}`, else None. Reads one small file."""
    node = design.node(node) if isinstance(node, str) else node
    path = _record_path(design, node)
    if path is None or not path.exists():
        return None
    try:
        r = json.loads(path.read_text())
        if r.get("sig") != _signature(printer(design), node.material):
            return None
        return {"grams": float(r["grams"]), "time_h": float(r["time_h"]), "kind": "computed", "basis": r["basis"]}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def split_plan(size: list, vol: list) -> dict:
    """Fewest pieces cut on axis planes so each fits the build volume, over the six ways the
    part's axes can map onto the printer's. `per_axis` is in the part's own X, Y, Z."""
    import itertools
    import math
    best = None
    for perm in itertools.permutations(range(3)):
        per = [max(1, math.ceil(size[i] / vol[perm[i]] - 1e-9)) for i in range(3)]
        n = int(np.prod(per))
        if best is None or n < best[0]:
            best = (n, per)
    n, per = best
    return {"pieces": n, "per_axis": per, "piece_mm": [round(a / k, 1) for a, k in zip(size, per)]}


PIN = {"d": 3.0, "length": 10.0, "clearance": 0.2, "wall": 2.0}  # settings.printer.pin: ISO 2338 3 x 10 dowel (estimate)


def pin_points(shape, axis: int, at: float, lo: list, hi: list, hole_d: float, wall: float, grid: int = 13) -> list:
    """Up to two points on the cut plane `axis = at`, inside the box lo..hi of the other axes,
    with solid material all around a hole of `hole_d`; the two farthest apart."""
    from build123d import Vector
    others = [i for i in range(3) if i != axis]
    reach = hole_d / 2 + wall
    cands = []
    for u in np.linspace(lo[0] + reach, hi[0] - reach, grid):
        for v in np.linspace(lo[1] + reach, hi[1] - reach, grid):
            ok = True
            for du, dv in ((0, 0), (reach, 0), (-reach, 0), (0, reach), (0, -reach)):
                q = [0.0, 0.0, 0.0]
                q[axis], q[others[0]], q[others[1]] = at, u + du, v + dv
                if not shape.is_inside(Vector(*q)):
                    ok = False
                    break
            if ok:
                q = [0.0, 0.0, 0.0]
                q[axis], q[others[0]], q[others[1]] = at, u, v
                cands.append(q)
    if len(cands) < 2:
        return cands
    P = np.array(cands)
    D = np.linalg.norm(P[:, None] - P[None], axis=2)
    i, j = np.unravel_index(np.argmax(D), D.shape)
    return [cands[i], cands[j]]


def split(shape, per_axis: list, pin: dict | None = None):
    """The shape cut into a grid of `per_axis` pieces on axis planes, empty cells dropped, with
    two dowel holes across each cut face so the pieces register. Returns (pieces, pins)."""
    from build123d import Axis, Box, Cylinder, Pos, Rot
    pin = {**PIN, **(pin or {})}
    bb = shape.bounding_box()
    lo = np.array([bb.min.X, bb.min.Y, bb.min.Z])
    size = np.array([bb.max.X, bb.max.Y, bb.max.Z]) - lo
    cell = size / np.array(per_axis)
    hole_d = pin["d"] + pin["clearance"]
    depth = pin["length"] / 2 + 0.5
    pins = []
    for a in range(3):
        others = [i for i in range(3) if i != a]
        for cut in range(1, per_axis[a]):
            at = lo[a] + cut * cell[a]
            for m in range(per_axis[others[0]]):
                for n in range(per_axis[others[1]]):
                    l0 = [lo[others[0]] + m * cell[others[0]], lo[others[1]] + n * cell[others[1]]]
                    h0 = [l0[0] + cell[others[0]], l0[1] + cell[others[1]]]
                    pins += [(a, pt) for pt in pin_points(shape, a, at, l0, h0, hole_d, pin["wall"])]
    drilled = shape
    for a, pt in pins:
        turn = {0: Rot(0, 90, 0), 1: Rot(90, 0, 0), 2: Rot(0, 0, 0)}[a]
        drilled = drilled - Pos(*pt) * turn * Cylinder(hole_d / 2, 2 * depth)
    pieces = []
    for i in range(per_axis[0]):
        for j in range(per_axis[1]):
            for k in range(per_axis[2]):
                c = lo + cell * (np.array([i, j, k]) + 0.5)
                grow = np.where(np.array(per_axis) > 1, 0, 1.0)  # whole axes keep a margin
                piece = drilled & (Pos(*c) * Box(*(cell + 2 * grow)))
                if piece is not None and getattr(piece, "volume", 0) > 1e-6:
                    pieces.append(((i, j, k), piece))
    return pieces, [{"axis": "XYZ"[a], "at": [round(x, 2) for x in pt], "hole_d": hole_d, "depth": depth}
                    for a, pt in pins]


def prepare_pieces(design, node, part_shape, cfg: dict, out: Path, name: str) -> tuple[list[dict], list[dict]]:
    """Cut a part that does not fit, then orient and write each piece. Returns (pieces, dowel holes)."""
    from .geo import analyse
    sz = part_shape.bounding_box().size
    plan = split_plan([sz.X, sz.Y, sz.Z], cfg["volume"])
    rows = []
    pieces, pins = split(part_shape, plan["per_axis"], common.setting(design, "printer.pin", None))
    for n, (ijk, piece) in enumerate(pieces, 1):
        pp = analyse(piece)
        o = orient(pp, cfg, common.process_of(node) or "fdm")
        V = placed(pp, o["R"], cfg["volume"])
        stl, tmf = out / f"{name}-piece{n}.stl", out / f"{name}-piece{n}.3mf"
        write_stl(stl, V, pp.T)
        write_3mf(tmf, V, pp.T, f"{name}-piece{n}")
        rows.append({"piece": n, "cell": list(ijk), "up": o["up"], "fits": o["fits"],
                     "size": (V.max(axis=0) - V.min(axis=0)).round(2).tolist(), "stl": stl, "3mf": tmf,
                     "volume_mm3": round(pp.volume, 1)})
    return rows, pins
