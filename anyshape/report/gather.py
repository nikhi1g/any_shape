"""Live data for the report. Every call into another module is guarded: a module that is missing
or raises becomes a stated gap in the document, never a crash."""
from __future__ import annotations

import datetime as _dt
import importlib
import json
import re
from pathlib import Path
from typing import Any

# What `check.run` runs, as design.md section 4 names it; the check module's own REGISTRY wins.
CHECKS = {
    "params": "anyshape.check.params:params", "requirements": "anyshape.check.requirements:requirements",
    "joints": "anyshape.check.joints:joints", "clash": "anyshape.check.clash:clash",
    "clearance": "anyshape.check.clearance:clearance", "budget": "anyshape.bom.checks:budget",
    "sourcing": "anyshape.bom.checks:sourcing", "printability": "anyshape.fab.checks:printability",
    "dfm": "anyshape.fab.checks:dfm", "stability": "anyshape.sim.checks:stability",
    "electrical": "anyshape.elec.checks:electrical",
}
FASTENER_WORDS = ("screw", "bolt", "nut", "washer", "insert", "rivet", "pin", "standoff", "tie")
CONFIG_FIELDS = ("set", "swap", "pose", "place", "shapes", "add")  # what `config save` keeps
FILE_DIRS = ("drawings", "step", "stl", "3mf", "dxf", "gltf", "print", "renders", "sim")


class Gaps(list):
    """What the report could not include, and why: `[{"what", "why"}]`, with the `finding` of a
    failure that is an error rather than something missing."""

    def add(self, what: str, why: str, finding: Any = None) -> None:
        self.append({"what": what, "why": why, **({"finding": finding} if finding else {})})

    def errors(self) -> list:
        """Each failure once, however many pictures it cost."""
        return list({(g["finding"].code, g["finding"].msg): g["finding"] for g in self if g.get("finding")}.values())


def resolve(dotted: str) -> Any:
    """`"anyshape.bom:rollup"` -> the function. Raises ImportError or AttributeError."""
    mod, _, attr = dotted.partition(":")
    m = importlib.import_module(mod)
    return getattr(m, attr) if attr else m


def call(gaps: Gaps, what: str, dotted: str, *args: Any, **kw: Any) -> Any:
    """Run `dotted(*args, **kw)`; on any failure record a gap and return None."""
    try:
        fn = resolve(dotted)
    except Exception as e:  # noqa: BLE001: a missing module is a gap, whatever the reason
        gaps.add(what, f"`{dotted.split(':')[0]}` is not available yet ({type(e).__name__})")
        return None
    try:
        return fn(*args, **kw)
    except Exception as e:  # noqa: BLE001
        gaps.add(what, f"`{dotted}` failed: {type(e).__name__}: {str(e)[:200]}", getattr(e, "finding", None))
        return None


def pick(d: Any, *names: str, default: Any = None) -> Any:
    """The first of `names` present and not None in `d` (a dict or an object)."""
    for n in names:
        v = d.get(n) if isinstance(d, dict) else getattr(d, n, None)
        if v is not None:
            return v
    return default


def first_line(doc: str | None) -> str:
    """The first paragraph of a docstring on one line, its indentation collapsed."""
    return " ".join((doc or "").strip().split("\n\n")[0].split())


def method_of(fn) -> str:
    """How a check works, for the report's Method column: the function's docstring, else its
    module's, without the module's leading "`name`: " label. A first paragraph that only says what
    the check looks for (under 60 characters) is followed by the next, which says how."""
    doc = first_line(getattr(fn, "__doc__", None))
    if doc:
        return doc
    import sys
    mod = sys.modules.get(getattr(fn, "__module__", "") or "")
    paras = [" ".join(p.split()) for p in (getattr(mod, "__doc__", None) or "").strip().split("\n\n") if p.strip()]
    if not paras:
        return ""
    text = paras[0]
    if text.startswith("`") and "`: " in text[:40]:
        text = text.split("`: ", 1)[1]
    if len(text) < 60 and len(paras) > 1:
        text += " " + paras[1]
    return text[:1].upper() + text[1:]


# -- the tree --------------------------------------------------------------------------------
def tree_rows(design) -> list[dict]:
    rows = []

    def visit(n, depth):
        p = n.props or {}
        rows.append({"path": n.path or "(root)", "name": n.name, "depth": depth, "kind": n.kind,
                     "definition": n.definition or n.key or "", "material": n.material,
                     "process": n.process, "qty": n.qty, "mass_g": p.get("mass_g"),
                     "mass_kind": p.get("mass_kind"), "size": p.get("size"), "bbox": p.get("bbox"),
                     "doc": first_line(n.doc)})
        for c in n.children:
            visit(c, depth + 1)
    visit(design.root, 0)
    return rows


def _stem(name: str) -> str:
    """`pad3` -> `pad`, `paver_12` -> `paver`: a name without its trailing number."""
    return re.sub(r"[_\- ]*\d+$", "", name)


def _signature(n) -> tuple:
    """What makes two siblings the same thing, names aside: kind, definition, material, process,
    geometry and mass, and the same of every child."""
    p = n.props or {}
    m = p.get("mass_g")
    return (n.kind, n.definition, n.key, n.material, n.process, n.shape_key, n.qty,
            None if m is None else round(m, 3), p.get("mass_kind"),
            tuple(_signature(c) for c in n.children))


def _span(names: list[str]) -> str:
    """`pad1 to pad4` for a numbered run of three or more, else the names listed."""
    nums = [re.search(r"(\d+)$", x) for x in names]
    if len(names) > 2 and all(nums):
        k = [int(x.group(1)) for x in nums]
        if k == list(range(k[0], k[0] + len(k))):
            return f"{names[0]} to {names[-1]}"
    return ", ".join(names)


def tree_folded(design) -> list[dict]:
    """`tree_rows` for a person: identical siblings (pad1 to pad4, the same definition, geometry and
    mass) are one row with their summed quantity, the subtree under them shown once. Each row's
    `label` names them all; its mass is one item's."""
    rows: list[dict] = []

    def visit(n, depth, label):
        p = n.props or {}
        rows.append({"path": n.path or "(root)", "label": label, "name": n.name, "depth": depth, "kind": n.kind,
                     "definition": n.definition or n.key or "", "material": n.material,
                     "process": n.process, "qty": n.qty, "mass_g": p.get("mass_g"),
                     "mass_kind": p.get("mass_kind"), "size": p.get("size")})
        groups: dict = {}
        for c in n.children:
            groups.setdefault((_stem(c.name), _signature(c)), []).append(c)
        for members in groups.values():
            head = members[0]
            names = [c.name for c in members]
            lab = _span(names) if len(members) > 1 else head.name
            start = len(rows)
            visit(head, depth + 1, lab)
            rows[start]["qty"] = sum(c.qty for c in members)
            rows[start]["paths"] = [c.path for c in members]
    visit(design.root, 0, design.root.name)
    return rows


def hero_path(design, setting=None) -> str:
    """The machine the cover shows large: the setting `report.hero` (a node path; "" for the whole
    design), else, when the root is a scene of sub-assemblies and reference objects (a drone and its
    ground station), the sub-assembly with the most made parts. "" when the root is the machine
    itself (it holds parts of its own) or no one sub-assembly leads: the cover shows the whole."""
    if setting is not None:
        p = str(setting).strip("/")
        try:
            return p if p and design.node(p) is not None else ""
        except Exception:  # noqa: BLE001: a stale setting is the whole design, not a failure
            return ""
    kids = [c for c in design.root.children if c.qty]
    if len(kids) < 2 or any(c.kind not in ("assembly", "reference", "hole") for c in kids):
        return ""

    def made(n) -> int:
        return sum(x.qty for x in n.walk() if x.kind == "made")
    ranked = sorted((c for c in kids if c.kind == "assembly"), key=made, reverse=True)
    if not ranked or made(ranked[0]) == 0 or (len(ranked) > 1 and made(ranked[1]) == made(ranked[0])):
        return ""
    return ranked[0].path


def beyond(design, tol: float = 0.5) -> list[tuple[str, str]]:
    """`(path, name)` of the reference objects that reach beyond the design's own box (a cart beside
    its tug): drawn, they would dwarf the machine on the cover."""
    rb = _bbox(design.root)
    if rb is None:
        return []
    out = []
    for n in design.walk():
        b = _bbox(n) if n.kind == "reference" else None
        if b is not None and any(b[i] < rb[i] - tol or b[i + 3] > rb[i + 3] + tol for i in range(3)):
            out.append((n.path, n.name))
    return out


def is_fastener(n) -> bool:
    s = f"{n.key or ''} {n.definition or ''} {n.name}".lower()
    return n.kind == "bought" and any(w in s for w in FASTENER_WORDS)


def _bbox(n):
    b = (n.props or {}).get("bbox")
    return b if b and len(b) == 6 and None not in b else None


def _touches(a, b, gap: float = 0.5) -> bool:
    return all(a[i] - gap <= b[i + 3] and b[i] - gap <= a[i + 3] for i in range(3))


def through(fastener, parts) -> list[str]:
    """The parts a fastener passes through or bears on: their boxes meet its box (within 0.5 mm).
    Assemblies count by every leaf under them. Empty when the boxes are not known yet."""
    fb = _bbox(fastener)
    if fb is None:
        return []
    out = []
    for p in parts:
        boxes = [_bbox(x) for x in p.walk() if x.is_leaf]
        if any(b is not None and _touches(fb, b) for b in boxes):
            out.append(p.name)
    return out


def _runs(nodes) -> list[tuple]:
    """`(name, qty, kind)` per part an assembly step joins; identical siblings (paver_1 to
    paver_3) once, named as their run."""
    groups: dict = {}
    for c in nodes:
        groups.setdefault((_stem(c.name), _signature(c)), []).append(c)
    return [(_span([c.name for c in g]) if len(g) > 1 else g[0].name, g[0].qty, g[0].kind)
            for g in groups.values()]


def assembly_order(design) -> list[dict]:
    """Deepest assemblies first; inside each, children in the order the design adds them, with
    the fasteners that assembly holds gathered into the step that joins its parts."""
    steps: list[dict] = []

    def visit(a):
        for c in a.children:
            if c.kind == "assembly":
                visit(c)
        parts = [c for c in a.children if not is_fastener(c) and c.kind not in ("reference", "hole")]
        fasteners = [c for c in a.children if is_fastener(c)]
        if not parts and not fasteners:
            return
        joints = [(c.name, c.joint.get("kind")) for c in parts
                  if c.joint and c.joint.get("kind") not in (None, "fixed")]
        steps.append({"assembly": a.path or "(root)", "name": a.name,
                      "parts": _runs(parts),
                      "fasteners": [(c.key or c.name, c.qty, through(c, parts)) for c in fasteners],
                      "joints": joints})
    visit(design.root)
    return steps


# -- materials -------------------------------------------------------------------------------
UNIT_SUFFIX = {"_mpa": "MPa", "_gpa": "GPa", "_g_cm3": "g/cm3", "_kg_m3": "kg/m3", "_usd_kg": "$/kg",
               "_usd_h": "$/h", "_usd": "$", "_c": "\u00b0C", "_pct": "%", "_mm": "mm", "_w_mk": "W/(m K)",
               "_h": "h", "_s": "s"}


def _unit_from(name: str) -> tuple[str, str]:
    """`yield_mpa` -> (`yield`, `MPa`): the unit a property name carries in its suffix."""
    for suf, unit in UNIT_SUFFIX.items():
        if name.endswith(suf):
            return name[: -len(suf)], unit
    return name, ""


def material_props(m: dict) -> list[dict]:
    """A library material as rows `{prop, value, unit, kind, source}`, whichever of the two usual
    layouts it uses: `{"density": {"value", "unit", "source", "kind"}}` or flat values with
    `<prop>_source` and `<prop>_kind` (or one `source` and `kind` for the whole entry)."""
    skip = {"name", "key", "source", "sources", "kind", "processes", "notes", "note", "doc", "category",
            "facts", "read"}
    rows = []
    sources = m.get("sources") if isinstance(m.get("sources"), dict) else {}
    facts = m.get("facts") if isinstance(m.get("facts"), dict) else {}
    for k, v in m.items():
        if k in skip or k.endswith(("_source", "_kind", "_unit", "_url")):
            continue
        if isinstance(v, dict) and "value" in v:
            rows.append({"prop": k, "value": v.get("value"), "unit": v.get("unit", ""),
                         "kind": v.get("kind", m.get("kind", "")),
                         "source": v.get("source") or v.get("url") or ""})
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            fact = facts.get(k) if isinstance(facts.get(k), dict) else {}
            src = fact.get("source") or m.get(f"{k}_source") or sources.get(k) or m.get("source") or ""
            if isinstance(src, dict):
                src = src.get("url") or src.get("name") or str(src)
            prop, unit = _unit_from(k)
            rows.append({"prop": prop if not m.get(f"{k}_unit") else k, "value": v,
                         "unit": m.get(f"{k}_unit") or unit,
                         "kind": fact.get("kind") or m.get(f"{k}_kind") or m.get("kind", ""), "source": src,
                         "url": fact.get("url") or m.get(f"{k}_url") or "", "read": fact.get("read", "")})
    return rows


# -- files -----------------------------------------------------------------------------------
def files(out: Path, skip: tuple = (), cap: int = 400) -> list[dict]:
    """The files under `out`, at most `cap` rows; the last row counts the rest."""
    rows = []
    if not out.is_dir():
        return rows
    found = sorted(f for f in out.rglob("*") if f.is_file() and not f.name.startswith(".")
                   and not f.name.endswith(".tmp") and f not in skip)
    if len(found) > cap:
        rest = found[cap:]
        found = found[:cap]
    else:
        rest = []
    try:  # export's manifest: which part each file is, and its hash
        manifest = json.loads((out / "manifest.json").read_text()).get("files", {})
    except (OSError, ValueError, AttributeError):
        manifest = {}
    for f in found:
        rel = f.relative_to(out)
        m = manifest.get(str(rel)) if isinstance(manifest, dict) else None
        m = m if isinstance(m, dict) else {}
        rows.append({"path": str(rel), "bytes": f.stat().st_size,
                     "what": rel.parts[0] if len(rel.parts) > 1 else f.suffix.lstrip("."),
                     "part": m.get("path"), "sha256": (m.get("sha256") or "")[:12]})
    if rest:
        rows.append({"path": f"and {len(rest)} more files under out/", "bytes": sum(f.stat().st_size for f in rest),
                     "what": "", "more": True})
    return rows


def paths_of(result: Any) -> list[Path]:
    """Paths from a module's return value: a list of Path, of str, or of dicts with `path`."""
    if result is None:
        return []
    if isinstance(result, (str, Path)):
        result = [result]
    out = []
    for r in result:
        p = r.get("path") or r.get("file") if isinstance(r, dict) else r
        if p:
            out.append(Path(p))
    return out


# -- everything ------------------------------------------------------------------------------
def collect(design, out: Path, generate: bool = True) -> dict:
    """Every fact the report states, read live. `generate` makes pictures and drawings now."""
    gaps = Gaps()
    project = design.project
    pdata = getattr(project, "data", {}) or {}
    setting = (lambda k, d=None: project.setting(k, d)) if project is not None else (lambda k, d=None: d)
    data: dict = {
        "name": getattr(project, "name", None) or design.root.name or "design",
        "date": _dt.date.today().isoformat(),
        "rev": design.rev,
        "gap": pdata.get("gap", ""),
        "budget_usd": pdata.get("budget_usd"),
        "requirements": [{"name": r.name, "doc": first_line(r.doc)} for r in design.requirements],
        "root": design.root.props or {},
        "tree": tree_rows(design),
        "tree_view": tree_folded(design),
        "hero": hero_path(design, setting("report.hero")),
        "beyond": beyond(design),
        "order": assembly_order(design),
        "settings": pdata.get("settings", {}) or {},
        "configs": pdata.get("configs") if isinstance(pdata.get("configs"), dict) else {},
        "now": {f: pdata.get(f) or {} for f in CONFIG_FIELDS},
        "gaps": gaps,
    }
    made = design.leaves(("made",))
    bought = design.leaves(("bought",))
    data["counts"] = {"made": sum(n.qty for n in made), "bought": sum(n.qty for n in bought),
                      "reference": len(design.leaves(("reference",))),
                      "distinct_made": len({n.shape_key or n.path for n in made})}

    data["bom"] = call(gaps, "Bill of materials", "anyshape.bom:rollup", design)
    if data["budget_usd"] is None and isinstance(data["bom"], dict):
        data["budget_usd"] = (data["bom"].get("totals") or {}).get("budget_usd")
    checks = run_checks(design, gaps, data)
    if checks is None:
        checks = list(design.findings)
        data["checks_ran"] = False
    else:
        data["checks_ran"] = True
    data["findings"] = list(checks)
    data["plan"] = call(gaps, "How each part is made", "anyshape.fab.plan:make_plan", design)
    data["curve"], data["orders"] = [], []
    if data["plan"]:  # an addition to the bill: a fab without these says nothing, a failing one is a gap
        for key, what, fn in (("curve", "Cost per copy", "curve"), ("orders", "Service orders", "orders")):
            try:
                resolve(f"anyshape.fab.plan:{fn}")
            except Exception:  # noqa: BLE001
                continue
            data[key] = call(gaps, what, f"anyshape.fab.plan:{fn}", design, data["plan"]) or []

    mats = {}
    for key in sorted({n.material for n in made if n.material}):
        m = call(gaps, f"Material {key}", "anyshape.lib.materials:get", key)
        if m is not None:
            mats[key] = m if isinstance(m, dict) else getattr(m, "__dict__", {"value": str(m)})
    data["materials"] = mats
    procs = {}
    for key in sorted({n.process for n in made if n.process}):
        p = call(gaps, f"Process {key}", "anyshape.lib.processes:get", key)
        if p is not None:
            procs[key] = p
    data["processes"] = procs

    try:
        registry = dict(resolve("anyshape.check:REGISTRY"))
    except Exception:  # noqa: BLE001
        registry = CHECKS
    methods = []
    for name, dotted in registry.items():
        try:
            doc, ok = method_of(resolve(dotted)), True
        except Exception:  # noqa: BLE001
            doc, ok = "", False
        methods.append({"check": name, "module": dotted.split(":")[0], "method": doc, "available": ok})
    data["methods"] = methods

    wires = []
    for n in design.walk():
        for w in (n.meta or {}).get("wires", []) or []:
            wires.append({"assembly": n.path or "(root)", **w})
    data["wires"] = wires

    data["renders"], data["drawings"], data["thumbs"], data["printing"] = [], [], [], []
    data["exploded"] = []
    pics = out / "renders" / "report"  # the report's own pictures, on white: never over an agent's renders
    if generate:
        bg = setting("report.background", "light")  # paper: the window keeps its dark theme
        hero = data["hero"]
        refs = tuple(n.path for n in design.walk() if n.kind in ("reference", "hole"))  # not assembled: not drawn
        # The machine large on the cover: a scene's main sub-assembly, or the design without the
        # real-world objects that dwarf it (a trash cart beside its tug); the scene, smaller, opens
        # section 2.
        data["renders"] = paths_of(call(gaps, "Pictures", "anyshape.render:render", design, path=hero,
                                        background=bg, out=pics,
                                        **({"hide": tuple(p for p, _ in data["beyond"])} if not hero and data["beyond"] else {})))
        if hero or data["beyond"]:
            data["renders"] += paths_of(call(gaps, "Picture of the scene", "anyshape.render:render", design,
                                             views=("iso",), size=(900, 560), background=bg, out=pics))
        if len([n for n in design.leaves() if n.kind != "reference"]) >= 2:
            data["exploded"] = paths_of(call(gaps, "Exploded view", "anyshape.render:render", design,
                                             views=("iso",), explode=1.0, labels=True, background=bg, hide=refs,
                                             out=pics / "exploded"))
        # A picture of each sub-assembly as its step leaves it; the root is the exploded view above.
        cap = int(setting("report.max_step_pictures", 16))
        for s in [s for s in data["order"] if s["assembly"] != "(root)"][:cap]:
            got = paths_of(call(gaps, f"Step picture {s['assembly']}", "anyshape.render:render", design,
                                path=s["assembly"], views=("iso",), size=(480, 360), background=bg,
                                hide=tuple(r for r in refs if r.startswith(s["assembly"] + "/")),
                                out=pics / "steps"))
            s["picture"] = got[0] if got else None
        if made:
            data["thumbs"] = paths_of(call(gaps, "Part pictures", "anyshape.render:thumbnails", design,
                                           size=(320, 240), background=bg, out=pics / "thumbs"))
        if design.leaves():
            kw = {} if project is not None else {"out": out / "drawings"}
            cap = int(setting("report.max_drawings", 24))
            # the assembly sheets (exploded, ballooned, parts list): the whole, and the machine on the cover
            seen, targets = set(), [""] + ([hero] if hero else [])
            for n in made:
                k = n.shape_key
                if k and k not in seen and len(targets) <= cap:
                    seen.add(k)
                    targets.append(n.path)
            dr = []
            for t in targets:
                dr += paths_of(call(gaps, f"Drawing {t or '(assembly)'}", "anyshape.draw:draw",
                                    design, path=t, formats=("pdf", "svg"), **kw))
            data["drawings"] = dr
        if made or bought:
            kw = {} if project is not None else {"out": out}
            rows = call(gaps, "Model files", "anyshape.export:export", design, "", formats=("step", "stl"), **kw)
            bad = [r for r in rows or [] if isinstance(r, dict) and r.get("error")]
            if bad:
                gaps.add("Model files", f"{len(bad)} part(s) failed to export, first {bad[0].get('path')}: "
                                        f"{str(bad[0]['error'])[:160]}")
        if made and setting("report.print", True):
            # Print files without slicing: orientation and fit are fast, slicing is `anyshape print`.
            kw = {} if project is not None else {"out": out / "print"}
            data["printing"] = call(gaps, "Print files", "anyshape.fab.printing:prepare", design, "",
                                    slice=False, **kw) or []
        if wires:
            data["wiring"] = paths_of(call(gaps, "Wiring diagram", "anyshape.elec:diagram", design,
                                          out / "wiring.svg"))
    else:
        found = existing(pics, out, data["name"], data["order"], data["hero"], scene=bool(data["hero"] or data["beyond"]))
        data.update(found)
        if any(found.values()):
            gaps.add("Files from out/", "the pictures and drawings are those already there (report --no-make), "
                                        "so they may show an earlier revision")
    data["nets"] = call(gaps, "Net list", "anyshape.elec:nets", design) if wires else None
    data["findings"] += gaps.errors()
    return data


def run_checks(design, gaps: Gaps, data: dict):
    """Every check `check.run` runs by default, one at a time, so each finding is known by the check
    that raised it and each check's seconds are kept (`by_check`, `seconds`, `on_request`). A check
    module without `names` is run whole, as before. None when no check could run."""
    data["by_check"], data["seconds"], data["on_request"] = {}, {}, frozenset()
    try:
        names, sort = resolve("anyshape.check:names"), resolve("anyshape.check:sort")
        data["on_request"] = frozenset(resolve("anyshape.check:ON_REQUEST"))
        todo = list(names())
    except Exception:  # noqa: BLE001
        return call(gaps, "Checks", "anyshape.check:run", design)
    found, ran = [], False
    for name in todo:
        got = call(gaps, f"Check {name}", "anyshape.check:run", design, only=[name], timings=data["seconds"])
        if got is not None:
            ran = True
            data["by_check"][name] = list(got)
            found += got
    return sort(found) if ran else None


def existing(r: Path, out: Path, name: str, order: list[dict], hero: str = "", scene: bool = False) -> dict:
    """The report's pictures already in `r` and the drawings under `out`, by the names their modules
    give them, for a report made without making anything new. Each assembly step gets its picture
    when there is one."""
    stem = "-".join(x for x in (name, hero.replace("/", "-")) if x)
    top = [p for p in [r / f"{stem}-sheet.png"] + ([r / f"{name}-iso.png"] if scene else []) if p.is_file()]
    for s in order:
        p = r / "steps" / f"{name}-{s['assembly'].replace('/', '-')}-iso.png"
        if s["assembly"] != "(root)" and p.is_file():
            s["picture"] = p
    d = out / "drawings"
    return {"renders": top,
            "exploded": sorted((r / "exploded").glob("*.png")) if (r / "exploded").is_dir() else [],
            "thumbs": sorted((r / "thumbs").glob(f"{name}-*.png")) if (r / "thumbs").is_dir() else [],
            "drawings": sorted(p for p in d.glob(f"{name}*") if p.suffix in (".svg", ".pdf")) if d.is_dir() else [],
            "wiring": [out / "wiring.svg"] if (out / "wiring.svg").is_file() else []}
