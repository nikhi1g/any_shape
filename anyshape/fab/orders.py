"""`anyshape make --package`: out/orders/, one folder per way of making, each ready to hand over.

print/ 3MF and STL per part, laser/ DXF, cnc/ STEP and the drawing PDF, pcb/ the Gerber zip and
drill files, buy/ the bill of materials and one cart list per supplier. Each folder carries a
parts.csv (quantity, material and what the shop needs to know); index.html and README.txt say for
each folder which services take its files, how many, and the estimated cost and lead time.
Nothing is ordered and no service is contacted: a person uploads the files.
"""
from __future__ import annotations

import csv
import dataclasses
import html
import math
import re
import shutil
from pathlib import Path
from urllib.parse import quote_plus, urlsplit

from . import common
from .plan import orders as minimums, services

WAY = {"fdm": "print", "sla": "print", "sls": "print", "laser": "laser", "sheet": "laser", "cnc": "cnc", "pcb": "pcb"}
FOLDERS = ("print", "laser", "cnc", "pcb", "buy")
MANIFEST = ".written"  # what the last package wrote, removed before the next

# Standard (not expedited) service lead time, order to shipped, in working days. kind: estimate.
# ponytail: one typed-in range per process, not read from the services; when a service quote or a
# dated page read is wired in, take the days from it per order.
LEAD_DAYS = {"fdm": (3, 7), "sla": (3, 7), "sls": (5, 10), "cnc": (5, 15), "laser": (3, 7), "sheet": (5, 10),
             "pcb": (4, 10)}
LEAD_SOURCE = "typical standard lead times of online services, not read from a service"
PCB_SPEC = {"layers": 2, "copper_oz": 1, "finish": "HASL lead free", "mask": "green", "silk": "white",
            "kind": "estimate", "source": "the board houses' default options (estimate), not read from a service"}


def _copy(src: Path, d: Path) -> str | None:
    if not src.exists():
        return None
    shutil.copy2(src, d / src.name)
    return src.name


def _files(design, p: dict, d: Path) -> list[str]:
    base = design.project.dir if design.project is not None else Path(".")
    got = [_copy(base / f["file"], d) for f in p.get("files") or ()]
    return [g for g in got if g]


def _missing(design, p: dict) -> str | None:
    """The files the process takes that could not be written (`anyshape export PATH` says why)."""
    base = design.project.dir if design.project is not None else Path(".")
    return " ".join(Path(f["file"]).name for f in p.get("files") or () if not (base / f["file"]).exists()) or None


def _print(design, parts: list[dict], d: Path) -> list[dict]:
    from .printing import prepare, printer
    cfg = printer(design)
    rows = []
    for p in parts:
        files = _files(design, p, d)
        if not files:  # the plan was made without files: write them now
            prepare(design, p["path"], slice=False)
            files = _files(design, p, d)
        rows.append({"part": p["path"], "qty": p["qty"], "material": p["material"], "process": p["process"],
                     "files": " ".join(files), "missing": _missing(design, p), "pieces": _pieces(design, p, d),
                     "layer_mm": cfg["layer"], "nozzle_mm": cfg["nozzle"],
                     "infill_pct": cfg["infill"], "perimeters": cfg["perimeters"], "solid_layers": cfg["solid_layers"]})
    return rows


def _pieces(design, p: dict, d: Path) -> str | None:
    """A part too big for the printer: the pieces `print` cut it into, for your own machine (a service's
    larger printer takes the whole part). Only pieces written with the whole part, none left from an older cut."""
    if "print.fit" not in (p.get("warns") or ()):
        return None
    base = design.project.dir if design.project is not None else Path(".")
    whole = next((base / f["file"] for f in p.get("files") or () if f["file"].endswith(".stl")), None)
    if whole is None or not whole.exists():
        return None
    t0 = whole.stat().st_mtime
    got = [_copy(f, d) for f in sorted(whole.parent.glob(f"{whole.stem}-piece*"))
           if f.suffix in (".stl", ".3mf") and f.stat().st_mtime >= t0 - 1e-3]
    return " ".join(g for g in got if g) or None


def _thickness(design, node) -> float | None:
    from .checks import plate
    try:
        t = plate(common.part_of(design, node))
    except Exception:
        return None
    return round(t["t"], 2) if t else None


def _laser(design, parts: list[dict], d: Path) -> list[dict]:
    return [{"part": p["path"], "qty": p["qty"], "material": p["material"], "process": p["process"],
             "files": " ".join(_files(design, p, d)), "missing": _missing(design, p),
             "thickness_mm": _thickness(design, design.node(p["path"]))}
            for p in parts]


def _cnc(design, parts: list[dict], d: Path) -> list[dict]:
    rows = []
    for p in parts:
        meta = design.node(p["path"]).meta or {}
        rows.append({"part": p["path"], "qty": p["qty"], "material": p["material"], "process": p["process"],
                     "files": " ".join(_files(design, p, d)), "missing": _missing(design, p),
                     "finish": meta.get("finish") or "as machined",
                     "tolerance": meta.get("tolerance") or "ISO 2768-1 m"})  # export's default, design.md 8
    return rows


def board_of(design, node) -> dict:
    """The board part as `elec.outputs.fab_files` reads it: its outline from the bounding box, seen
    along its thinnest axis, and a hole for each full circle through it, in mm from the outline's
    lower-left corner."""
    shape = design.shape(node)
    bb = shape.bounding_box()
    lo, hi = (bb.min.X, bb.min.Y, bb.min.Z), (bb.max.X, bb.max.Y, bb.max.Z)
    size = [h - l for l, h in zip(lo, hi)]
    k = size.index(min(size))  # the board's thickness axis; a board modeled standing up still reads flat
    u, v = [i for i in range(3) if i != k]
    holes = {}
    for e in shape.edges():
        g = e.geom_type() if callable(e.geom_type) else e.geom_type
        if not str(g).upper().endswith("CIRCLE"):
            continue
        r = float(e.radius)
        if abs(e.length - 2 * math.pi * r) > 1e-3:  # an arc of a rounded corner, not a hole
            continue
        c = e.arc_center
        c = (c.X, c.Y, c.Z)
        holes[(round(c[u] - lo[u], 3), round(c[v] - lo[v], 3), round(2 * r, 3))] = True
    ops = [{"hole": True, "d": dd, "pos": [x, y, 0]} for x, y, dd in sorted(holes)]
    return {"size": [round(size[u], 3), round(size[v], 3), round(size[k], 3)], "shape": {"ops": ops},
            "lo": [lo[u], lo[v], lo[k]], "axis": k}


STANDOFF = 15.0  # mm: the farthest a module on headers or standoffs sits from its board's face. Estimate.


def _seated(design, node, b: dict, a: dict) -> dict:
    """{module path: [x, y]} of its outline's lower-left corner on a flat designed board `b` (from
    `board_of`), for each module with pin positions that sits square on it (`elec.outputs.placed`
    reads pads from there). The module's world frame is taken into the board's own frame."""
    from ..elec.outputs import outline
    if b.get("axis", 2) != 2:
        return {}  # ponytail: a board modeled standing up gets no pads; upgrade: rotate the module frames too
    bw = node.world
    R = [[bw[0], bw[1], bw[2]], [bw[4], bw[5], bw[6]], [bw[8], bw[9], bw[10]]]
    t = (bw[3], bw[7], bw[11])
    W, H = b["size"][:2]
    place = {}
    for path in sorted({p["path"] for p in a["pins"].values() if p.get("pos")} - {node.path}):
        m = a["index"][path].world
        Rm = [[m[0], m[1], m[2]], [m[4], m[5], m[6]], [m[8], m[9], m[10]]]
        rel = [[sum(R[k][i] * Rm[k][j] for k in range(3)) for j in range(3)] for i in range(3)]  # R^T Rm
        if abs(rel[0][0] - 1) > 1e-6 or abs(rel[1][1] - 1) > 1e-6:
            continue  # ponytail: a module turned on the board is left off; upgrade: rotate its pads
        (w, h), _ = outline(a["index"][path])
        g = [m[3] - w / 2 * m[0] - h / 2 * m[1], m[7] - w / 2 * m[4] - h / 2 * m[5], m[11] - w / 2 * m[8] - h / 2 * m[9]]
        loc = [sum(R[k][i] * (g[k] - t[k]) for k in range(3)) for i in range(3)]  # R^T (g - t)
        x0, y0, z0 = loc[0] - b["lo"][0], loc[1] - b["lo"][1], loc[2] - b["lo"][2]
        # ponytail: within 15 mm of either face counts as mounted (a header or standoff); a module further
        # off is elsewhere in the assembly. Upgrade: mates that say which board a module is on.
        near = -STANDOFF <= z0 <= b["size"][2] + STANDOFF
        if near and -0.05 <= x0 and x0 + w <= W + 0.05 and -0.05 <= y0 and y0 + h <= H + 0.05:
            place[path] = [round(x0, 6), round(y0, 6)]
    return place


def carrier(design, node, b: dict) -> tuple[list, dict | None]:
    """The pads and routed traces on board part `node` (`b` from `board_of`): the design's own carrier
    (`elec.outputs.board`, what `anyshape wire board` makes) when the outline is the same to 0.05 mm,
    else the modules seated square on it with pin positions. ([], None) when no pin lands on it."""
    from ..elec import analyse
    from ..elec.outputs import board, pads
    from ..elec.route import route_board
    a = analyse(design)
    if not any(p.get("pos") and p["type"] == "signal" for p in a["pins"].values()):
        return [], None
    c = board(design)
    if any(abs(float(x) - float(y)) > 0.05 for x, y in zip(c["size"][:2], b["size"][:2])):
        c = {**b, "place": _seated(design, node, b, a)}
    got = pads(design, c)
    return got, (route_board(design, c, a) if got else None)


def _pcb(design, parts: list[dict], d: Path) -> list[dict]:
    """Outline and holes from the board part's B-rep, and the copper pads, plated holes, mask and
    routed traces of the pins that land on it (`carrier`)."""
    from ..elec.outputs import fab_files
    rows = []
    for p in parts:
        node = design.node(p["path"])
        meta = node.meta or {}
        named = {k: meta[k] for k in PCB_SPEC if k in meta and k not in ("kind", "source")}
        spec = {**PCB_SPEC, **named}
        if named:
            spec["source"] = f"the design names {', '.join(sorted(named))}; " + PCB_SPEC["source"] + " for the rest"
        b = board_of(design, node)
        stem = common.slug(design, node)
        pads, traces = carrier(design, node, b)
        files = fab_files(b, stem, d, pads=pads, traces=traces)
        holes = [o["d"] for o in b["shape"]["ops"]]
        routed = sorted(n for n, s in ((traces or {}).get("segments") or {}).items() if s)
        rows.append({"part": p["path"], "qty": p["qty"], "material": p["material"] or "FR4", "process": "pcb",
                     "files": " ".join(f.name for f in files), "size_mm": f"{b['size'][0]:g} x {b['size'][1]:g}",
                     "thickness_mm": b["size"][2], "holes": len(holes), "min_hole_mm": min(holes) if holes else None,
                     "pads": len(pads), "routed": len(routed), "unrouted": " ".join((traces or {}).get("failed") or []),
                     **{k: v for k, v in spec.items() if k != "source"}, "source": spec["source"]})
    return rows


WRITERS = {"print": _print, "laser": _laser, "cnc": _cnc, "pcb": _pcb}


def _csv(path: Path, rows: list[dict]) -> None:
    cols = list(dict.fromkeys(k for r in rows for k in r))
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow(["" if r.get(c) is None else r[c] for c in cols])


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_") or "supplier"


def _buy(design, d: Path, path: str = "") -> dict | None:
    from ..bom import rollup, write_csv
    r = rollup(design, path)
    bought = [l for l in r["lines"] if l["kind"] != "made"]
    if not bought:
        return None
    d.mkdir(parents=True, exist_ok=True)
    write_csv(d / "bom.csv", r)
    carts: dict = {}
    for l in bought:  # an included or owned item (0 USD) is in bom.csv and in no cart
        if l.get("ext_usd") is None or l["ext_usd"] > 0:
            carts.setdefault((l.get("supplier") or "") if l.get("ext_usd") is not None else "", []).append(l)
    out, names = [], set()
    for sup, lines in sorted(carts.items(), key=lambda kv: (kv[0] == "", kv[0].lower())):
        name = f"cart_{_slug(sup)}" if sup else "no_offer"
        name = next(f"{name}{i or ''}.csv" for i in range(len(carts) + 1) if f"{name}{i or ''}.csv" not in names)
        names.add(name)  # "eBay, a" and "eBay a" are two carts
        _csv(d / name, [{"pn": l.get("pn"), "name": l.get("name"), "qty": l["qty"],
                         "packs": l.get("packs"), "unit_usd": l.get("unit_usd"), "ext_usd": l.get("ext_usd"),
                         "url": l.get("url"), "price_date": l.get("date"), "kind": l.get("price_kind")}
                        for l in lines])
        days = [int(l["ships_days"]) for l in lines if l.get("ships_days") is not None]
        u = urlsplit(next((l["url"] for l in lines if l.get("url")), ""))
        url = f"{u.scheme}://{u.netloc}/" if u.netloc else ""  # the shop; each line's own page is in the cart
        out.append({"supplier": sup or None, "file": name, "lines": len(lines), "qty": sum(l["qty"] for l in lines),
                    "usd": round(sum(l["ext_usd"] or 0 for l in lines), 2) if sup else None,
                    "ships_days": max(days) if days else None, "url": url})
    t = r["totals"]
    return {"folder": "buy", "carts": out, "usd": t["bought_usd"], "shipping_usd": t["shipping_usd"],
            "qty": sum(l["qty"] for l in bought), "parts": len(bought), "files": ["bom.csv"] + [c["file"] for c in out]}


def _n(k: int, word: str) -> str:
    return f"{k} {word}" + ("" if k == 1 else "s")


def _days(parts: list[dict]) -> str:
    return (f"{max(LEAD_DAYS[p['process']][0] for p in parts)} to "
            f"{max(LEAD_DAYS[p['process']][1] for p in parts)} working days")


def _service_usd(design, parts: list[dict]) -> float | None:
    """What the folder costs from a service when the plan makes it on your own machine: each part at
    service rates, plus the service's order minimum."""
    from .cost import estimate
    try:
        sp = [{**p, "rates": "service", "cost_usd": estimate(
            design, dataclasses.replace(design.node(p["path"]), process=p["process"]), process=p["process"],
            rates="service", units=p.get("units"))["cost_usd"]} for p in parts]
    except Exception:
        return None
    return round(sum(p["cost_usd"] * p["qty"] for p in sp) + sum(o["add_usd"] for o in minimums(design, sp)), 2)


def _lead(design, parts: list[dict]) -> dict:
    if all(p.get("rates") == "hobby" and p["process"] != "pcb" for p in parts):  # a board is always a service's
        h = sum((p.get("time_h") or 0) * p["qty"] for p in parts)
        return {"lead": f"{h:.1f} h on your own machine", "lead_kind": "estimate",
                "service_usd": _service_usd(design, parts), "service_lead": _days(parts)}
    return {"lead": _days(parts), "lead_kind": "estimate", "lead_source": LEAD_SOURCE}


def _clear(root: Path) -> set:
    """Remove what the last package wrote (derived data, rebuilt next), so a part that left the design
    leaves no file to be uploaded by mistake; return the files left, the ones a person put here."""
    m = root / MANIFEST
    if m.exists():
        for rel in m.read_text().splitlines():
            f = root / rel
            if rel and f.resolve().is_relative_to(root.resolve()):
                f.unlink(missing_ok=True)
    return {f for f in root.rglob("*") if f.is_file()}


def package(design, plan: list[dict], path: str = "", out: Path | None = None) -> dict:
    """Write out/orders/ (or `out`) from a make plan of the design or of the subassembly at `path`;
    return what each folder holds and costs."""
    root = Path(out) if out is not None else design.project.out / "orders"
    root.mkdir(parents=True, exist_ok=True)
    kept = _clear(root)
    by_way: dict = {}
    for p in plan:
        if p.get("process") in WAY:
            by_way.setdefault(WAY[p["process"]], []).append(p)
    adds = {o["process"]: o["add_usd"] for o in minimums(design, plan)}
    folders = []
    for way in FOLDERS[:-1]:
        parts = by_way.get(way)
        if not parts:
            continue
        d = root / way
        d.mkdir(exist_ok=True)
        rows = WRITERS[way](design, parts, d)
        _csv(d / "parts.csv", rows)
        procs = list(dict.fromkeys(p["process"] for p in parts))
        takes = list({s["name"]: s for proc in procs for s in services()[proc]}.values())
        usd = sum(p["cost_usd"] * p["qty"] for p in parts) + sum(adds.get(proc, 0.0) for proc in procs)
        folders.append({"folder": way, "processes": procs, "parts": len(parts), "qty": sum(p["qty"] for p in parts),
                        "usd": round(usd, 2), "kind": "estimate", "services": takes,
                        "local": services()["local"]["url"].format(query=quote_plus(services()["local"][procs[0]])),
                        "files": ["parts.csv"] + [f for r in rows
                                                  for f in f"{r['files']} {r.get('pieces') or ''}".split()],
                        "missing": [f for r in rows for f in (r.get("missing") or "").split()],
                        "rows": rows, **_lead(design, parts)})
    buy = _buy(design, root / "buy", path)
    if buy:
        folders.append(buy)
    (root / "README.txt").write_text(readme(design, folders))
    (root / "index.html").write_text(index(design, folders))
    written = sorted(str(f.relative_to(root)) for f in root.rglob("*") if f.is_file() and f not in kept)
    (root / MANIFEST).write_text("\n".join(w for w in written if w != MANIFEST) + "\n")
    return {"dir": root, "folders": folders}


def _name(design) -> str:
    return getattr(design.project, "name", None) or design.root.name or "design"


def readme(design, folders: list[dict]) -> str:
    out = [f"{_name(design)}: orders", "",
           "Each folder is ready to hand over. Nothing has been ordered: upload the files to one of the",
           "services named, or take them to a local shop. Costs and lead times are estimates.", ""]
    for f in folders:
        if f["folder"] == "buy":
            ship = f" plus {f['shipping_usd']:.2f} USD shipping" if f.get("shipping_usd") else ""
            out += [f"buy/  {_n(f['parts'], 'line')}, {_n(f['qty'], 'item')}, {f['usd']:.2f} USD{ship}",
                    "  bom.csv: every line"]
            for c in f["carts"]:
                who = c["supplier"] or "no offer yet (anyshape source find)"
                usd = f", {c['usd']:.2f} USD" if c["usd"] is not None else ""
                days = f", ships in {c['ships_days']} days" if c["ships_days"] is not None else ""
                out.append(f"  {c['file']}: {who}, {_n(c['lines'], 'line')}{usd}{days} {c['url']}".rstrip())
        else:
            alt = (f"; from a service {f['service_usd']:.2f} USD, {f['service_lead']}"
                   if f.get("service_usd") is not None else "")
            out += [f"{f['folder']}/  {_n(f['parts'], 'part')}, {_n(f['qty'], 'piece')}, {f['usd']:.2f} USD, "
                    f"{f['lead']}{alt}",
                    "  " + ", ".join(f["files"]),
                    *(["  NOT WRITTEN: " + ", ".join(f["missing"]) + " (anyshape export PATH says why)"]
                      if f.get("missing") else []),
                    "  takes it: " + ", ".join(f"{s['name']} {s['url']}" for s in f["services"]),
                    f"  local shops: {f['local']}"]
        out.append("")
    out.append(f"Lead times are estimates: {LEAD_SOURCE}.")
    return "\n".join(out) + "\n"


CSS = ("body{background:#22272e;color:#adbac7;font:14px -apple-system,Segoe UI,sans-serif;margin:24px}"
       "table{border-collapse:collapse}td,th{border:1px solid #444c56;padding:6px 10px;text-align:left;"
       "vertical-align:top}th{color:#768390;font-weight:600}a{color:#539bf5}")


def index(design, folders: list[dict]) -> str:
    e = html.escape
    link = lambda name, url: f'<a href="{e(url)}">{e(name)}</a>'  # noqa: E731
    rows = []
    for f in folders:
        files = " ".join(link(x, f"{f['folder']}/{x}") for x in f["files"])
        if f["folder"] == "buy":
            takes = ", ".join(link(c["supplier"], c["url"]) if c["supplier"] and c["url"] else
                              e(c["supplier"] or "no offer yet") for c in f["carts"])  # the carts are in Files
            lead = ", ".join(f"{e(c['supplier'])} {c['ships_days']} days" for c in f["carts"]
                             if c["supplier"] and c["ships_days"] is not None)
        else:
            takes = ", ".join(link(s["name"], s["url"]) for s in f["services"]) + f", {link('local shops', f['local'])}"
            lead = e(f["lead"])
        usd = f"{f['usd']:.2f}"
        if f.get("service_usd") is not None:
            usd += f"<br>service {f['service_usd']:.2f}"
            lead += f"<br>service {e(f['service_lead'])}"
        rows.append(f"<tr><td>{e(f['folder'])}/</td><td>{files}</td><td>{takes}</td><td>{f['qty']}</td>"
                    f"<td>{usd}</td><td>{lead}</td></tr>")
    return ("<!doctype html><meta charset=utf-8>"
            f"<title>{e(_name(design))}: orders</title><style>{CSS}</style>"
            f"<h1>{e(_name(design))}: orders</h1>"
            "<p>Nothing has been ordered. Costs and lead times are estimates.</p>"
            "<table><tr><th>Folder</th><th>Files</th><th>Takes it</th><th>Qty</th><th>USD</th><th>Lead time</th></tr>"
            + "".join(rows) + f"</table><p>Lead times are estimates: {e(LEAD_SOURCE)}.</p>\n")
