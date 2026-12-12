"""Nest flat part outlines onto stock sheets.

Bottom-left rectangle packing of bounding boxes, 90 degree rotation allowed,
a gap kept between parts and from the sheet edge. One DXF per sheet.

    design_nest(design, path, size, gap=None, out=None) -> list[dict]

collects every laser or sheet part of the design (the same flat outline `export --dxf` writes: a
plate, a flat face set, a plate with countersinks, or the developed blank of a bent sheet), packs
each part as many times as the design uses it, one stock (material and thickness) at a time, and
writes one DXF per sheet: the true outlines and holes on `CUT`, bend lines on `BEND_UP` and
`BEND_DOWN`, the sheet on `STOCK`.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _place(w: float, h: float, W: float, H: float, gap: float, placed: list) -> tuple | None:
    """The lowest, then leftmost, corner where a `w` x `h` box (or the box turned) clears every
    placed box by `gap`; each row of candidates is tested against every box at once."""
    import numpy as np
    box = np.array([(p["x"], p["y"], p["w"], p["h"]) for p in placed], float).reshape(-1, 4)
    x0, y0 = box[:, 0] - gap, box[:, 1] - gap  # a box with its gap around it
    x1, y1 = box[:, 0] + box[:, 2] + gap, box[:, 1] + box[:, 3] + gap
    xs, ys = np.unique(np.append(x1, gap)), np.unique(np.append(y1, gap))
    best = None
    for rw, rh, rot in ((w, h, False), (h, w, True)):
        cx = xs[xs + rw <= W - gap + 1e-9]
        for y in ys:
            if best is not None and y > best[0][0] or y + rh > H - gap + 1e-9:
                break  # the lowest row that takes the part wins; higher rows cannot beat it
            row = (y < y1) & (y0 < y + rh)
            hit = (cx[:, None] < x1[row]) & (x0[row] < cx[:, None] + rw)
            free = np.flatnonzero(~hit.any(axis=1))
            if free.size:
                x = float(cx[free[0]])
                if best is None or (float(y), x) < best[0]:
                    best = ((float(y), x), x, float(y), rw, rh, rot)
                break
    return None if best is None else best[1:]


def pack(parts: list, size: tuple, gap: float = 3.0) -> list[list[dict]]:
    """parts: (name, w, h). Returns sheets, each a list of placements."""
    W, H = size
    sheets: list[list[dict]] = []
    for name, w, h in sorted(parts, key=lambda p: -p[1] * p[2]):
        if not (w > 0 and h > 0):
            raise ValueError(f"{name}: {w} x {h} is not a part outline; both sides must be over zero")
        if min(w, h) > min(W, H) - 2 * gap or max(w, h) > max(W, H) - 2 * gap:
            raise ValueError(f"{name}: {w:.1f} x {h:.1f} mm does not fit a {W:g} x {H:g} mm sheet with gap {gap:g}")
        for placed in sheets:
            spot = _place(w, h, W, H, gap, placed)
            if spot:
                break
        else:
            placed = []
            sheets.append(placed)
            spot = _place(w, h, W, H, gap, placed)
        x, y, rw, rh, rot = spot
        placed.append({"name": name, "x": x, "y": y, "w": rw, "h": rh, "rotated": rot})
    return sheets


def used(sheet: list[dict], size: tuple) -> float:
    """The fraction of the sheet that is parts: their true areas when known, else their boxes."""
    return sum(p.get("area", p["w"] * p["h"]) for p in sheet) / (size[0] * size[1])


def write(sheets: list, size: tuple, out: Any, stem: str = "sheet") -> list[dict]:
    """One DXF per sheet: the stock outline and each part's box, named. Returns report rows.

    A box is where a part goes, not a path to cut, so its layer is PLACE: a shop that cuts the CUT
    layer must not cut rectangles round round parts."""
    import ezdxf

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    W, H = size
    rows = []
    for i, sheet in enumerate(sheets, 1):
        doc = ezdxf.new("R2010", units=4)  # 4: millimetres; written in full, so any CAD or CAM reads it
        doc.layers.add("STOCK", color=7)
        doc.layers.add("PLACE", color=3)
        msp = doc.modelspace()
        msp.add_lwpolyline([(0, 0), (W, 0), (W, H), (0, H)], close=True, dxfattribs={"layer": "STOCK"})
        for p in sheet:
            x, y, w, h = p["x"], p["y"], p["w"], p["h"]
            msp.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True,
                               dxfattribs={"layer": "PLACE"})
            msp.add_text(p["name"] + (" (turned 90 deg)" if p["rotated"] else ""),
                         height=min(5.0, h / 4), dxfattribs={"layer": "PLACE", "insert": (x + 1, y + 1)})
        path = out / f"{stem}_{i}.dxf"
        doc.saveas(path)
        rows.append({"path": str(path), "parts": [p["name"] for p in sheet], "used": used(sheet, size)})
    return rows


# -- a design's flat parts ------------------------------------------------------------------------
CUT = ("laser", "sheet")  # the processes whose parts are cut from sheet (fab.common.ALIASES)


def size_of(text: str) -> tuple[float, float]:
    """`1220x2440` (millimetres) as (1220.0, 2440.0). Raises ValueError."""
    try:
        w, h = (float(v) for v in text.lower().replace("*", "x").split("x"))
    except ValueError:
        raise ValueError(f"--nest needs a sheet size WxH in mm, as 1220x2440, not {text!r}") from None
    if w <= 0 or h <= 0:
        raise ValueError(f"--nest {text}: both sides must be more than 0 mm")
    return w, h


def _at_origin(faces: list, lines: list = ()) -> tuple[list, list]:
    """Faces and lines moved so the faces' lower left corner is on the origin."""
    from build123d import Compound, Pos
    lo = Compound(faces).bounding_box().min
    move = Pos(-lo.X, -lo.Y, -lo.Z)
    return [move * f for f in faces], [(move * e, up) for e, up in lines]


def outline(design: Any, node: Any) -> dict | None:
    """A cut part laid flat on XY with its lower left corner on the origin:
    `{"faces", "bends": [(Edge, up)], "t", "w", "h", "area"}`, or None when it is not flat or sheet.
    The same routes as `export --dxf`, in its order: plate, flat faces, bent sheet, featured plate."""
    from . import K_FACTOR, dxf, k_factor
    shape = design.shape(node)
    p = dxf.plate(shape) or dxf.flat(shape)
    lines: list = []
    if p is not None:
        plane = dxf._plane(p["faces"][0], p["normal"])
        faces, t = [plane.to_local_coords(f) for f in p["faces"]], p["t"]
    else:
        kf = k_factor(design, node)
        s = dxf.sheet(shape, float(kf if kf is not None else K_FACTOR))
        if s is not None:
            faces, t, lines = list(s["blank"].faces()), s["t"], [(e, up) for e, _a, up in s["bends"]]
        else:
            p = dxf.featured(shape)
            if p is None:
                return None
            faces, t = list(p["faces"]), p["t"]
    faces, lines = _at_origin(faces, lines)
    from build123d import Compound
    box = Compound(faces).bounding_box()
    return {"faces": faces, "bends": lines, "t": float(t), "w": float(box.size.X), "h": float(box.size.Y),
            "area": float(sum(f.area for f in faces))}


def parts(design: Any, path: str = "") -> tuple[list[dict], list[dict]]:
    """The laser and sheet parts under `path`, identical parts once with their quantity:
    `[{"path", "paths", "qty", "material", "t", ...outline}]`, and a `skipped` row for each that is
    neither flat nor a sheet."""
    from ..fab import common
    found, skipped = [], []
    for g in common.groups(design, common.made_nodes(design, path)):
        node = g["node"]
        if common.process_of(node) not in CUT:
            continue
        try:
            o = outline(design, node)
        except Exception as e:  # noqa: BLE001: one part the kernel cannot lay flat costs one row
            skipped.append({"path": node.path, "format": "nest", "error": f"{type(e).__name__}: {e}"})
            continue
        if o is None:
            skipped.append({"path": node.path, "format": "nest", "skipped": "not a plate or a bent sheet"})
            continue
        found.append({"path": node.path, "paths": list(g["paths"]), "qty": int(g["qty"]),
                      "material": node.material or "", **o})
    return found, skipped


def _dxf(sheet: list, of: dict, size: tuple, f: Path) -> None:
    """The sheet's DXF: `of` maps each placement's name (the piece's node path) to its outline."""
    import ezdxf
    from build123d import ExportDXF, Pos, Rot, Unit, Wire
    W, H = size
    doc = ExportDXF(unit=Unit.MM)
    for layer in ("STOCK", "CUT", "BEND_UP", "BEND_DOWN"):
        doc.add_layer(layer)
    doc.add_shape(Wire.make_polygon([(0, 0, 0), (W, 0, 0), (W, H, 0), (0, H, 0)], close=True), layer="STOCK")
    for p in sheet:
        o = of[p["name"]]
        # turned a quarter about Z, the box [0, w] x [0, h] lands on [-h, 0] x [0, w]: shift by h
        at = Pos(p["x"] + p["w"], p["y"], 0) * Rot(0, 0, 90) if p["rotated"] else Pos(p["x"], p["y"], 0)
        for face in o["faces"]:
            face = at * face
            doc.add_shape(face.outer_wire(), layer="CUT")
            if face.inner_wires():
                doc.add_shape(face.inner_wires(), layer="CUT")
        for line, up in o["bends"]:
            doc.add_shape(at * line, layer="BEND_UP" if up else "BEND_DOWN")
    doc.write(str(f))
    # each piece named at its box's corner, on a layer that is read and never cut
    named = ezdxf.readfile(f)
    named.layers.add("LABEL", color=3)
    for p in sheet:
        height = max(1.0, min(5.0, p["h"] / 4, 1.5 * p["w"] / max(len(p["name"]), 1)))  # inside its box
        named.modelspace().add_text(p["name"], height=height,
                                    dxfattribs={"layer": "LABEL", "insert": (p["x"] + 1, p["y"] + 1)})
    named.saveas(f)


def sheet_usd(design: Any, material: str, t: float, size: tuple, sheets: int, which: str | None = None) -> dict:
    """What the stock of `sheets` whole sheets costs, by the laser model's sheet price per m2 and mm
    and its markup (fab/rates.json; estimates)."""
    from ..fab import common
    which = which or common.rate_set(design)
    cls = common.material_class(material)
    table = common._rates()["laser"]["sheet_usd_per_m2_per_mm"]
    e = table.get(cls) or table["plastic"]
    usd = sheets * size[0] * size[1] / 1e6 * t * e["v"] * common.rate(design, "laser", "material_markup", which)
    return {"usd": round(usd, 2), "kind": "estimate", "rate": f"sheet_usd_per_m2_per_mm.{cls}", "rates": which}


def design_nest(design: Any, path: str, size: tuple, gap: float | None = None, out: Any = None) -> list[dict]:
    """Nest the laser and sheet parts under `path` on `size` (W, H mm) sheets, `gap` mm apart and
    from the edge (default the laser model's `sheet_margin_mm`). One DXF per sheet under
    `out/nest/`, and `out/nest/nest.json` with each stock's sheet count for the laser cost.
    Returns rows: one `sheet` per sheet, one `nest` per stock (material and thickness), and
    `skipped` or `error` rows for parts that cannot be laid flat. Raises ValueError when there is
    nothing to nest or a part is larger than the sheet."""
    from ..fab import common
    from ..fab.cost import units_made
    from . import _safe, file_name
    units = units_made(design)  # settings.fab.units copies of the design, as the laser cost batches them
    if gap is None:
        gap = common.rate(design, "laser", "sheet_margin_mm")
    found, rows = parts(design, path)
    if not found:
        why = "; ".join(f"{r['path']}: {r.get('skipped') or r.get('error')}" for r in rows)
        raise ValueError(f"{path or '(root)'} has no laser or sheet parts to nest" + (f" ({why})" if why else
                         "; a part is nested when its process is laser or sheet_metal"))
    out = Path(out) if out is not None else (design.project.out if design.project is not None else Path("out"))
    d = out / "nest"
    d.mkdir(parents=True, exist_ok=True)
    stocks: dict = {}
    for p in found:
        stocks.setdefault((p["material"], round(p["t"], 2)), []).append(p)
    packed = []  # every stock packed before a file is written: a part too big leaves the last nest whole
    for (material, t), group in stocks.items():
        of: dict = {}
        for p in group:  # one name per piece: its node path, numbered when the paths run out
            n, ps = p["qty"] * units, p["paths"]
            for k in range(n):
                of[ps[k % len(ps)] + (f" {k // len(ps) + 1}" if n > len(ps) else "")] = p
        boxes = [(name, p["w"], p["h"]) for name, p in of.items()]
        packed.append((material, t, group, of, boxes, pack(boxes, size, gap)))
    record, written = [], set()
    for material, t, group, of, boxes, sheets in packed:
        stem = "-".join(w for w in (file_name(design, path), _safe(material), f"{t:g}mm") if w)
        for i, sheet in enumerate(sheets, 1):
            for p in sheet:
                p["area"] = of[p["name"]]["area"]
            f = d / f"{stem}-sheet{i}.dxf"
            _dxf(sheet, of, size, f)
            written.add(f)
            rows.append({"_": "sheet", "file": str(f), "material": material, "t": t, "n": i,
                         "parts": len(sheet), "used": round(used(sheet, size), 3)})
        area = sum(p["area"] for p in of.values())
        cost = sheet_usd(design, material, t, size, len(sheets))
        stock = {"material": material, "t": t, "size_mm": list(size), "gap_mm": gap, "units": units,
                 "sheets": len(sheets),
                 "used": round(area / (len(sheets) * size[0] * size[1]), 3),
                 "parts": {p["path"]: p["qty"] for p in group}, "paths": {p["path"]: p["paths"] for p in group},
                 "area_mm2": {p["path"]: round(p["area"], 2) for p in group},
                 "sheet_usd": cost["usd"], "sheet_usd_kind": cost["kind"], "sheet_usd_rate": cost["rate"]}
        record.append(stock)
        said = {k: v for k, v in stock.items() if k not in ("parts", "paths", "area_mm2", "size_mm")}
        if units == 1:
            said.pop("units")
        rows.append({"_": "nest", **said, "pieces": len(boxes)})
    (d / "nest.json").write_text(json.dumps({"path": path, "size_mm": list(size), "gap_mm": gap,
                                             "rev": getattr(design, "rev", None), "stocks": record}, indent=1) + "\n")
    moved = _set_aside(d, written)
    if moved:
        rows.append({"_": "moved", "files": len(moved), "to": str(moved[0].parent)})
    return rows


def _set_aside(d: Path, keep: set) -> list[Path]:
    """Sheets of an earlier nest moved to `old/<time>/`, so `out/nest/` holds only the sheets of
    `nest.json` and nobody cuts a sheet that is no longer the design. Moved, never deleted."""
    import time
    old = sorted(f for f in d.glob("*.dxf") if f not in keep)
    if not old:
        return []
    stamp, n = time.strftime("%Y%m%d-%H%M%S"), 1
    dest = d / "old" / stamp
    while dest.exists():
        n += 1
        dest = d / "old" / f"{stamp}~{n}"
    dest.mkdir(parents=True)
    return [f.replace(dest / f.name) for f in old]


def sheets_of(out: Any, node_path: str) -> dict | None:
    """The stock record of `out/nest/nest.json` that holds the part at `node_path` (for the laser
    cost: its sheet count, size and used fraction), or None when it was not nested."""
    try:
        data = json.loads((Path(out) / "nest" / "nest.json").read_text())
    except (OSError, ValueError):
        return None
    for s in data.get("stocks", []):
        if any(node_path in ps for ps in s.get("paths", {}).values()):
            return s
    return None


def share_m2(design: Any, node_path: str) -> float | None:
    """The stock one piece of the part at `node_path` uses when nested: its true area's share of the
    whole sheets its stock needs (`sheets * W * H * area / (units * sum(qty * area))`), in m2. The
    laser cost takes it in place of the part's box plus margin. None when the design has not been nested at
    its current revision (`export --nest`), so a stale nest is never priced."""
    if design.project is None:
        return None
    try:
        data = json.loads((design.project.out / "nest" / "nest.json").read_text())
    except (OSError, ValueError):
        return None
    if data.get("rev") != getattr(design, "rev", None):
        return None
    for s in data.get("stocks", []):
        hit = next((k for k, ps in s.get("paths", {}).items() if node_path in ps), None)
        if hit is None:
            continue
        areas, qty = s.get("area_mm2", {}), s.get("parts", {})
        total = sum(areas.get(k, 0) * q for k, q in qty.items()) * s.get("units", 1)
        if total <= 0 or hit not in areas:
            return None
        w, h = s["size_mm"]
        return s["sheets"] * w * h / 1e6 * areas[hit] / total
    return None
