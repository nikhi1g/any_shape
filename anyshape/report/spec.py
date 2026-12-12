"""Spec sheets: one page per part, `out/spec/NAME.html` and `.pdf`, NAME the part's path with dashes.

A page holds an isometric picture and the front, top and right views, the overall size, the mass
with its kind and source, material and process, the key dimensions (the part's parameters), the
hole table of its drawing, the tolerances that apply, the finish, the price (and for a bought part
its supplier and datasheet facts), and what each check said about it. Written with the report's
writers, in its style; a module that is missing or fails is a stated gap on the page, never a crash.
"""
from __future__ import annotations

import json
from pathlib import Path

from .doc import mass, num, plain, sig, size3, usd
from .gather import Gaps, call, material_props, resolve

__all__ = ["targets", "sheets"]

VIEWS = ("iso", "front", "top", "right")
SKIP_FACTS = {"mass_g", "mass_kind", "mass_src", "name", "category", "model", "aliases", "params", "pins", "key",
              "size", "offer", "inline", "color", "tint", "hand", "loose", "place"}


def _group(n) -> tuple:
    """What makes two leaves the same part: a made part's geometry, a bought part's key and parameters."""
    if n.kind == "made":
        return ("made", n.shape_key or n.path, n.material, n.process)
    return ("bought", n.key or n.definition or n.name, json.dumps(n.params or {}, sort_keys=True, default=str))


def targets(design, path: str = "", every: bool = False) -> list[tuple]:
    """`(node, paths)` per distinct part under `path`: made parts, and bought ones too when `every`
    or when `path` names a bought part. `paths` are every instance of it in the design."""
    top = design.node(path) if path else design.root
    if top.is_leaf:
        if top.kind not in ("made", "bought"):
            raise ValueError(f"{path}: a {top.kind} is not a part; give a made or bought part")
        pick = [top]
    else:
        kinds = ("made", "bought") if every else ("made",)
        pick = [n for n in top.walk() if n.is_leaf and n.kind in kinds and not (n.meta or {}).get("loose")]
    everyone: dict = {}
    for n in design.walk():
        if n.is_leaf and n.kind in ("made", "bought"):
            everyone.setdefault(_group(n), []).append(n.path)
    out, seen = [], set()
    for n in pick:
        g = _group(n)
        if g not in seen:
            seen.add(g)
            out.append((n, everyone.get(g, [n.path])))
    return out


def stem(path: str) -> str:
    return path.strip("/").replace("/", "-") or "root"


def sheets(design, out=None, path: str = "", every: bool = False, *, pdf: bool = True, generate: bool = True,
           checks: bool = True) -> tuple[list[Path], dict]:
    """Write the spec sheets of the parts under `path` into `out/spec/` (default: the project's out/).

    `generate` makes the pictures now; `checks` runs the checks once for all pages. Returns the files
    (HTML then PDF per part) and `{"parts": [...], "gaps": Gaps}`."""
    from .write import append_pdfs, html
    from .write import pdf as write_pdf

    if out is None:
        if design.project is None:
            raise ValueError("spec.sheets: a design without a project needs `out`")
        out = design.project.out
    root = Path(out) / "spec"
    root.mkdir(parents=True, exist_ok=True)
    gaps = Gaps()
    parts = targets(design, path, every)
    common = _common(design, Gaps(), checks)
    written, done = [], []
    for n, paths in parts:
        page_gaps = Gaps()
        blocks, facts = page(design, n, paths, root, common, page_gaps, generate)
        title = f"{n.name}: spec sheet"
        h = root / f"{stem(n.path)}.html"
        _atomic(h, html(blocks, root, title))
        written.append(h)
        if pdf:
            p = h.with_suffix(".pdf")
            try:
                write_pdf(blocks, p, title)
                written.append(p)
            except Exception as e:  # noqa: BLE001: the HTML is the sheet; the PDF is a convenience
                page_gaps.add("PDF", f"{type(e).__name__}: {str(e)[:200]}")
            else:  # the dimensioned drawing after the sheet: one file for the shop
                try:
                    append_pdfs(p, facts["drawing"])
                except Exception as e:  # noqa: BLE001: without pypdf the drawing stays its own file
                    page_gaps.add("Drawing in the PDF", f"{type(e).__name__}: {str(e)[:200]}")
        facts["file"] = h
        done.append(facts)
        gaps += [{**g, "what": f"{n.path}: {g['what']}"} for g in page_gaps]
    gaps += common["gaps"]
    return written, {"parts": done, "gaps": gaps}


def _common(design, gaps: Gaps, checks: bool) -> dict:
    """What every page reads once: the bill, the checks by name."""
    from .gather import run_checks
    data: dict = {"gaps": gaps}
    bom = call(gaps, "Price", "anyshape.bom:rollup", design) or {}
    data["lines"] = {p: ln for ln in bom.get("lines", []) for p in ln.get("paths") or []}
    data["by_check"], data["checks_ran"] = {}, False
    if checks:
        if run_checks(design, gaps, data) is not None:
            data["checks_ran"] = True
    return data


def page(design, n, paths: list, root: Path, common: dict, gaps: Gaps, generate: bool) -> tuple[list, dict]:
    """The display list of one part's sheet, and the facts it states."""
    p = n.props or {}
    meta = n.meta or {}
    project = design.project
    facts: dict = {"path": n.path, "name": n.name, "kind": n.kind, "qty": len(paths)}
    where = paths[0] if len(paths) == 1 else f"{paths[0]} and {len(paths) - 1} more"
    blocks: list = [("h", 1, n.name.replace("_", " ")),
                    ("p", f"{'Made' if n.kind == 'made' else 'Bought'} part `{where}`, {len(paths)} in "
                          f"{getattr(project, 'name', '') or design.root.name}, revision {design.rev}"
                          + (f". {n.doc.strip().splitlines()[0]}" if n.doc and n.doc.strip() else ""))]

    # pictures: the isometric large, the three standard views beside each other
    pics = []
    if generate:
        got = call(gaps, "Pictures", "anyshape.render:render", design, path=n.path, views=VIEWS, size=(720, 540),
                   background="light", out=root / "img")
        pics = [Path(x) for x in got or []]
    else:
        pics = [x for x in (root / "img" / f"{_render_stem(design, n.path)}-{v}.png" for v in VIEWS) if x.is_file()]
    facts["pictures"] = pics
    by_view = {v: x for x in pics for v in VIEWS if x.stem.endswith(f"-{v}")}
    if by_view.get("iso"):
        blocks.append(("img", by_view["iso"], "Isometric", 0.48))
    three = [(by_view[v], v.capitalize()) for v in ("front", "top", "right") if by_view.get(v)]
    if three:
        blocks.append(("gallery", three))

    # key figures
    kv = [("Overall size", size3(p.get("size")) + (" (bounding box, computed)" if p.get("size") else ""))]
    m = p.get("mass_g")
    kind = p.get("mass_kind") or ("unknown" if m is None else "computed")
    src = meta.get("mass_src") or (f"volume x density of {n.material}" if n.kind == "made" and n.material else "")
    kv.append(("Mass", f"{mass(m)}, {kind}" + (f" ({src})" if src else "")))
    facts["mass"] = (m, kind)
    if n.kind == "made":
        kv.append(("Material", _material(n, gaps)))
        kv.append(("Process", _process(n, gaps)))
        kv.append(("Finish", _finish(n, meta)))
        kv.append(("Drawing", "pending"))  # filled once the drawing is made, below
    tol = meta.get("tolerance") or _general_tolerance()
    line = common["lines"].get(n.path) or next((common["lines"][q] for q in paths if q in common["lines"]), None)
    kv += _price(n, line)
    facts["price"] = None if not line else line.get("unit_usd")
    blocks += [("h", 2, "Key figures"), ("kv", kv)]

    # key dimensions: the part's parameters, with their ranges and units
    dims = _dimensions(n) if n.kind == "made" else []  # a bought part's are its datasheet facts
    if dims:
        blocks += [("h", 2, "Key dimensions"), ("table", ["Parameter", "Value", "Range", "What it is"], dims, {1, 2})]

    # the hole table of its drawing, measured from the drawing's own views
    info: dict = {}
    facts["drawing"] = []
    if n.kind == "made":
        drawings = root.parent / "drawings"  # beside the report's: `anyshape draw` writes the same file
        if generate:  # one call draws the sheet and fills the hole table
            got = call(gaps, "Drawing", "anyshape.draw:draw", design, n.path, out=drawings, formats=("pdf",), info=info)
            facts["drawing"] = [Path(x) for x in got or []]
        else:
            sh = call(gaps, "Hole table", "anyshape.draw:sheet_for", design, n.path)
            info = getattr(sh, "info", None) or {}
            facts["drawing"] = [x for x in [drawings / f"{_render_stem(design, n.path)}.pdf"] if x.is_file()]
        at = next((i for i, (k, _) in enumerate(kv) if k == "Drawing"), None)
        if at is not None:
            if facts["drawing"]:
                kv[at] = ("Drawing", f"`{_rel(facts['drawing'][0], root)}`, third angle, after this page in the PDF")
            else:
                del kv[at]
        holes = info.get("holes") or []
        facts["holes"] = len(holes)
        if holes:
            try:
                head = [c[0].capitalize() for c in resolve("anyshape.draw.part:HOLE_COLS")]
            except Exception:  # noqa: BLE001
                head = ["Tag", "View", "X", "Y", "Size", "Depth", "Qty", "Note"]
            blocks += [("h", 2, "Holes"), ("p", "X and Y in mm from the lower left corner of the view, as on the drawing."),
                       ("table", head, [list(r) for r in holes], {2, 3, 6})]
        else:
            blocks += [("h", 2, "Holes"), ("p", "No holes on this part's drawing.")]

    # tolerances: ours on a made part; a bought part keeps its maker's
    if n.kind == "made":
        rows = _tolerances(p.get("size"))
        blocks += [("h", 2, "Tolerances"), ("p", f"General tolerance {tol}, unless a dimension states its own.")]
        if rows:
            blocks.append(("table", ["Size", "Nominal", "Tolerance", "Source"], rows, {1, 2}))
        facts["tolerance"] = tol

    # datasheet facts of a bought part
    if n.kind == "bought":
        ds = _datasheet(n, gaps)
        facts["datasheet"] = ds
        if ds["facts"]:
            blocks += [("h", 2, "Datasheet"), ("table", ["Fact", "Value", "Kind", "Source"], ds["facts"], {1})]
        if ds["pins"]:
            blocks += [("h", 3, "Pins"), ("table", ["Pin", "Type", "Voltage", "Current max", "Kind", "Source"],
                                          ds["pins"], {2, 3})]

    # checks
    rows, passed = _checks(common, paths)
    facts["checks"] = rows
    facts["passed"] = passed
    blocks.append(("h", 2, "Checks"))
    if not common["checks_ran"]:
        blocks.append(("note", "The checks did not run for this sheet (`anyshape spec --no-checks`, or the check "
                               "module failed); `anyshape check` runs them."))
    elif rows:
        said = [r for r in rows if r[2]]
        quiet = [r[0] for r in rows if not r[2]]
        blocks.append(("p", f"{len(passed)} of {len(rows)} checks pass for this part."
                       + (f" No finding here from {', '.join(quiet)}." if quiet else "")))
        if said:
            blocks.append(("table", ["Check", "Result", "What it found here"], said, set()))
    missing = list(common["gaps"]) + list(gaps)  # the bill or a check that failed, then this page's own
    if missing:
        blocks += [("h", 2, "Not on this sheet"),
                   ("list", [f"{g['what']}: {g['why']}" for g in missing], False)]
    return blocks, facts


def _render_stem(design, path: str) -> str:
    name = (design.project.name if design.project is not None else "") or design.root.name or "design"
    return "-".join(x for x in (name, path.replace("/", "-")) if x)


def _general_tolerance() -> str:
    try:
        return resolve("anyshape.draw.sheet:TOLERANCE")
    except Exception:  # noqa: BLE001
        return "ISO 2768-1 m"


def _material(n, gaps: Gaps) -> str:
    m = call(gaps, f"Material {n.material}", "anyshape.lib.materials:get", n.material) if n.material else None
    if not isinstance(m, dict):
        return n.material or "not stated"
    name = m.get("name") or n.material
    dens = next((r for r in material_props(m) if r["prop"] in ("density", "rho")), None)
    if dens:
        name += f", density {sig(dens['value'])} {dens['unit']}".rstrip()
        name += f" ({dens['kind'] or 'datasheet'}{', ' + str(dens['source']) if dens['source'] else ''})"
    return name


def _process(n, gaps: Gaps) -> str:
    if not n.process:
        return "not stated"
    pr = call(gaps, f"Process {n.process}", "anyshape.lib.processes:get", n.process)
    name = pr.get("name") if isinstance(pr, dict) else None
    return f"{n.process} ({name})" if name and name.lower() != n.process.lower() else n.process


def _finish(n, meta: dict) -> str:
    """As the drawing states it: the design's `finish`, and Ra 3.2 on a machined part unless stated."""
    try:
        machined = any(k in (n.process or "").lower() for k in resolve("anyshape.draw.part:MACHINED"))
    except Exception:  # noqa: BLE001
        machined = False
    parts = []
    if meta.get("finish"):
        parts.append(str(meta["finish"]))
    if machined or meta.get("roughness"):
        parts.append(f"{meta.get('roughness', 'Ra 3.2')} unless stated (ISO 21920-1), deburr and break edges 0.2 to 0.5 mm")
    if not parts:
        return "none stated" + (f": as it leaves {n.process}" if n.process else "")
    return "; ".join(parts)


def _price(n, line: dict | None) -> list[tuple]:
    if not line:
        return [("Price", "unknown: not in the bill of materials")]
    unit = line.get("unit_usd")
    kind = line.get("price_kind") or ("estimate" if unit is not None else "")
    rows = [("Price", f"{usd(unit)} each" + (f", {kind}" if kind and unit is not None else ""))]
    if n.kind == "made":
        if line.get("basis"):
            rows.append(("Price basis", str(line["basis"])))
        return rows
    sup = line.get("supplier")
    rows.append(("Supplier", f"{sup}" + (f", part number {line['pn']}" if line.get("pn") else "") if sup
                 else "none recorded: `anyshape source find` then `source add`"))
    if line.get("pack") and line["pack"] != 1:
        rows.append(("Pack", f"{line['pack']} a pack, {usd(line.get('pack_usd') or line.get('price'))} a pack"
                     if line.get("pack_usd") or line.get("price") else f"{line['pack']} a pack"))
    if line.get("url"):
        rows.append(("Listing", str(line["url"])))
    if line.get("date"):
        rows.append(("Price read", str(line["date"])))
    return rows


def _dimensions(n) -> list[list]:
    rows = []
    spec = {s.get("name"): s for s in (n.param_spec or []) if isinstance(s, dict)}
    for k, v in (n.params or {}).items():
        if isinstance(v, (dict, list)) or k in ("mass_g", "pins", "size"):
            continue
        s = spec.get(k, {})
        unit = s.get("unit") or ""
        lo, hi = s.get("lo"), s.get("hi")
        rng = f"{sig(lo)} to {sig(hi)}" + (f" {unit}" if unit else "") if lo is not None and hi is not None else ""
        if not rng and s.get("choices"):
            rng = ", ".join(map(plain, s["choices"]))
        rows.append([k, num(v, unit) if isinstance(v, (int, float)) and not isinstance(v, bool) else plain(v),
                     rng, s.get("doc") or ""])
    return rows


def _tolerances(size) -> list[list]:
    """Each overall size with its ISO 2768-1 class m limit (the check module's table)."""
    if not size or len(size) < 3:
        return []
    try:
        iso, source = resolve("anyshape.check.stack:iso2768_m"), resolve("anyshape.check.stack:SOURCE_ISO")
    except Exception:  # noqa: BLE001
        return []
    rows = []
    for axis, v in zip("XYZ", size[:3]):
        try:
            t = iso(v)
        except (TypeError, ValueError):
            continue
        rows.append([f"overall {axis}", f"{sig(v)} mm", f"+/- {t:g} mm", source])
    return rows


def _datasheet(n, gaps: Gaps) -> dict:
    """The catalog's facts for a bought part (numbers, and its pins), each with its kind and source;
    the values given in the design (`buy(..., mass_g=...)`) win over the catalog's."""
    entry = {}
    if n.key:
        try:
            entry = resolve("anyshape.lib.catalog:lookup")(n.key)
        except Exception:  # noqa: BLE001: a key the catalog lacks is a loose or listed item
            entry = {}
    meta = n.meta or {}
    fixed = entry.get("params") if isinstance(entry.get("params"), dict) else {}
    src_all = entry.get("source") or ""
    facts = []
    if entry.get("name"):
        facts.append(["Catalog entry", f"{entry['name']} (`{entry.get('key', n.key)}`)", "", "anyshape catalog"])
    seen = set()
    extra = entry.get("facts") if isinstance(entry.get("facts"), dict) else {}
    for where, given in (((n.params or {}), True), (entry, False), (extra, False)):
        for k, v in where.items():
            if k in SKIP_FACTS or k in seen or k.endswith(("_src", "_kind", "_source", "_url")):
                continue
            if isinstance(v, dict) and "value" in v:
                seen.add(k)
                facts.append([k, plain(v["value"]) + (f" {v.get('unit')}" if v.get("unit") else ""),
                              v.get("kind", ""), v.get("source", "")])
            elif (isinstance(v, (int, float)) and not isinstance(v, bool)) or (given and isinstance(v, str)):
                seen.add(k)
                if given and str(fixed.get(k, "\0")) == str(v):  # the entry's own (a 1404 motor's stator)
                    kind, src = "catalog", f"anyshape catalog `{entry.get('key', n.key)}`"
                elif given:
                    kind, src = "given in the design", "the design's buy()"
                else:
                    kind = entry.get(f"{k}_kind") or entry.get("kind", "")
                    src = entry.get(f"{k}_src") or entry.get(f"{k}_source") or src_all
                facts.append([k, plain(v), kind, src])
    pins = []
    given = meta.get("pins") or (n.params or {}).get("pins")
    own = (f"anyshape catalog `{entry.get('key', n.key)}`" if not given or given == entry.get("pins")
           else "the design's buy()")
    for name, pin in (given or entry.get("pins") or {}).items():
        if not isinstance(pin, dict):
            continue
        v = pin.get("v")
        volt = (f"{sig(v[0])} to {sig(v[1])} V" if isinstance(v, (list, tuple)) and len(v) == 2
                else f"{sig(v)} V" if isinstance(v, (int, float)) else "")
        i = pin.get("i_max", pin.get("i_max_a"))
        pins.append([name, pin.get("type", ""), volt, f"{sig(i)} A" if isinstance(i, (int, float)) else "",
                     pin.get("kind", ""), pin.get("source") or pin.get("i_max_src") or (own if pin.get("v") is not None else "")])
    return {"facts": facts, "pins": pins}


def _checks(common: dict, paths: list) -> tuple[list, list]:
    """`[check, result, what it found]` per check that ran: fails on an error at this part, warning
    on a warning, else passes. A finding on any instance of the part counts, said once with how many
    instances it was raised on."""
    mine = set(paths)
    rows, passed = [], []
    for name, found in sorted(common.get("by_check", {}).items()):
        # A check that crashed before identifying a part cannot certify any part.
        here = [f for f in found if getattr(f, "path", "") in mine
                or (f.code == "check.crashed" and not f.path)]
        if any(getattr(f, "code", "") == "check.unavailable" for f in found) and not here:
            continue
        sev = {getattr(f, "severity", "") for f in here}
        result = "fails" if "error" in sev else "warning" if "warn" in sev else "passes"
        said: dict = {}
        for f in here:
            said[(f.code, f.msg)] = said.get((f.code, f.msg), 0) + 1
        text = "; ".join(f"{c}: {m}" + (f" ({k} of {len(paths)})" if len(paths) > 1 else "")
                         for (c, m), k in list(said.items())[:3])
        rows.append([name, result, text])
        if result == "passes":
            passed.append(name)
    return rows, passed


def _rel(path: Path, base: Path) -> str:
    import os
    try:
        return os.path.relpath(Path(path).resolve(), Path(base).resolve())
    except ValueError:
        return str(path)


def _atomic(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)
