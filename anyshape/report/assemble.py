"""Assembly instructions: `out/assembly.html` and `out/assembly.md`, numbered steps in an order that
can be built, then a check list from the design's requirements.

Order comes from the tree: under each assembly a child comes after the sibling it sits on
(`meta["on"]`, set by `at=other["port"]`), shallowest first, then in the order the design adds
them; a sub-assembly's steps come where it does. Identical siblings in a row (pad1 to pad4) are one
step. A fastener goes into the step of the part it joins: a fastener node with what it sits on, an
implied one (from a shape's holes, as the bill counts it) with the part whose holes imply it.
Wiring is the last step. A part cut from stock (`anyshape bom --cut`) has its cut before the first step
that uses it, every piece of one stock together, as a person cuts them. Every part and screw carries its bill item number: its line in
`anyshape bom`, counted from 1.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

FASTENER_WORDS = {"screw", "bolt", "nut", "washer", "insert", "rivet", "pin", "standoff", "shcs", "fhcs", "bhcs",
                  "tie"}
TORQUE_SOURCE = ("T = K Fi d (Shigley's Mechanical Engineering Design, 10th ed., Eq. 8-27), K = 0.2 (Table 8-15), "
                 "Fi = 0.75 At Sp (Eq. 8-31), At and Sp = 580 MPa of property class 8.8 (ISO 898-1:2013)")
# Tensile stress area of coarse metric threads, mm^2 (ISO 898-1:2013 Table 4; Shigley Table 8-1).
STRESS_AREA = {"M2": 2.07, "M2.5": 3.39, "M3": 5.03, "M4": 8.78, "M5": 14.2, "M6": 20.1, "M8": 36.6, "M10": 58.0,
               "M12": 84.3}
PROOF_MPA = 580.0  # class 8.8, d <= 16 mm (ISO 898-1:2013 Table 3)
# Hex key across flats: socket head ISO 4762, flat head ISO 10642, button head ISO 7380; nut ISO 4032 (mm).
KEY = {"shcs": {"M2": 1.5, "M2.5": 2, "M3": 2.5, "M4": 3, "M5": 4, "M6": 5, "M8": 6, "M10": 8, "M12": 10},
       "fhcs": {"M2": 1.3, "M2.5": 1.5, "M3": 2, "M4": 2.5, "M5": 3, "M6": 4, "M8": 5, "M10": 6, "M12": 8},
       "bhcs": {"M2": 1.3, "M2.5": 1.5, "M3": 2, "M4": 2.5, "M5": 3, "M6": 4, "M8": 5, "M10": 6, "M12": 8}}
NUT_AF = {"M2": 4, "M2.5": 5, "M3": 5.5, "M4": 7, "M5": 8, "M6": 10, "M8": 13, "M10": 16, "M12": 18}


def torque(size: str) -> dict | None:
    """Tightening torque of a class 8.8 steel metric screw, N m, computed; None for an unknown size."""
    at = STRESS_AREA.get(size)
    if at is None:
        return None
    d = float(size[1:])
    t = 0.2 * 0.75 * at * PROOF_MPA * d / 1000.0
    return {"nm": round(t, 2), "kind": "computed", "source": TORQUE_SOURCE}


def _tokens(*names: Any) -> set:
    return {t for n in names if n for t in re.split(r"[^a-z0-9.]+", str(n).lower()) if t}


def is_fastener(n: Any) -> bool:
    return n.kind == "bought" and bool(_tokens(n.key, n.name, n.definition) & FASTENER_WORDS)


BATTERY_WORDS = {"lipo", "battery", "liion", "li-ion", "lifepo4", "nimh", "18650", "21700"}


def is_loose(n: Any) -> bool:
    """A bought line with no place in the model (screws, wire, ties): had ready, never fitted as a step."""
    return bool((n.meta or {}).get("loose"))


def is_battery(n: Any) -> bool:
    """A stored-energy pack: it goes on after the wiring is checked, never while soldering."""
    return n.kind == "bought" and not is_loose(n) and (bool(_tokens(n.key, n.definition) & BATTERY_WORDS)
                                                       or (n.meta or {}).get("role") == "battery")


def is_rotor(n: Any) -> bool:
    """A propeller or rotor: it goes on last, after the motors have been run without it."""
    return n.kind in ("bought", "made") and bool(_tokens(n.key, n.definition) & {"propeller", "prop", "rotor"})


def is_connector(n: Any) -> bool:
    """A wire-to-wire or board plug (XT30, MR30, JST): it is fitted with the wiring."""
    return n.kind == "bought" and any(re.fullmatch(r"(xt|mr|ec)\d+|jst\w*|dupont|deans", t)
                                      for t in _tokens(n.key, n.definition))


def size_of(*names: Any) -> str | None:
    """`m3_shcs` -> "M3", `m2_5_insert` -> "M2.5"."""
    for n in names:
        m = re.search(r"(?<![a-z0-9])m(\d+)(?:[._](\d))?(?![0-9])", str(n or "").lower())
        if m:
            return "M" + m.group(1) + (f".{m.group(2)}" if m.group(2) else "")
    return None


def tool_for(key: str, size: str | None) -> str | None:
    t = _tokens(key)
    for head in ("shcs", "fhcs", "bhcs"):
        if head in t or (head == "shcs" and ("screw" in t or "bolt" in t)):
            k = KEY[head].get(size or "")
            return f"{k:g} mm hex key" if k else "hex key"
    if "nut" in t:
        af = NUT_AF.get(size or "")
        return f"{af:g} mm spanner" if af else "spanner"
    if "insert" in t:
        return "soldering iron with an insert tip"
    if "tie" in t:
        return "side cutters"
    return None


WOOD = {"wood", "wooden", "oak", "pine", "birch", "maple", "poplar", "dowel", "lumber", "plywood", "mdf", "timber", "softwood"}
METAL = {"steel", "stainless", "aluminium", "aluminum", "brass", "copper", "titanium", "iron", "metal", "extrusion",
         "threaded", "304", "316", "6061", "2020", "2040", "3030", "4040", "1010", "1020"}


def saw_for(*words: Any) -> str:
    """The saw a person cuts a bar with, from the words its part and material go by."""
    t = _tokens(*(str(w or "").replace("_", " ").replace("-", " ") for w in words))
    return "wood saw" if t & WOOD else "hacksaw and a file" if t & METAL else "fine-tooth saw"


def cut_step(line: dict, item: int, node: Any) -> dict:
    """The step that cuts one bill line's stock into its pieces: what, how long, from which length."""
    bars, stock = line["bars"], float(line["stock_mm"])
    count: dict = {}  # length -> the parts of that length
    for b in bars:
        for mm, p in zip(b["pieces"], b["paths"]):
            count.setdefault(round(mm, 1), []).append(p)
    n = sum(map(len, count.values()))
    what = re.split(r",? cut to\b", line.get("what") or line["name"])[0]  # the stock, not what becomes of it
    names = [p.rpartition("/")[2] for ps in count.values() for p in ps]
    title = (f"Cut {_span(names)} to {next(iter(count)):g} mm" if len(count) == 1 else
             f"Cut {n} pieces of {what}")
    each = [" + ".join(f"{round(mm, 1):g}" for mm in b["pieces"]) + f" mm, {b['left_mm']:g} mm left" for b in bars]
    note = (f"From {len(bars)} stock length{'s' if len(bars) > 1 else ''} of {stock:g} mm: "
            + "; ".join(f"{i}: {e}" if len(bars) > 1 else e for i, e in enumerate(each, 1)) + "."
            + (f" Square the end first: {line['trim_mm']:g} mm is allowed for it." if line.get("trim_mm") else "")
            + (f" Each cut takes {line['kerf_mm']:g} mm." if n > 1 and line.get("kerf_mm") else ""))
    return {"title": title, "paths": [], "on": None, "fasteners": [], "highlight": [], "note": note,
            "parts": [{"item": item, "what": f"{what}, {mm:g} mm", "qty": len(ps), "paths": list(dict.fromkeys(ps)),
                       "kind": "bought"} for mm, ps in sorted(count.items(), reverse=True)],
            "tools": ["tape measure", saw_for(what, line["key"], getattr(node, "material", None))]}


# -- order ------------------------------------------------------------------------------------
def order(design: Any, path: str = "") -> list[Any]:
    """The leaves to place under `path`, in a buildable order (fasteners left out; they join their parts)."""
    out: list = []

    def depth(n: Any, by: dict) -> int:
        k, seen = 0, set()
        while True:
            on = str((n.meta or {}).get("on") or "").strip("/")
            if not on or on not in by or on in seen:
                return k
            seen.add(on)
            n, k = by[on], k + 1

    def visit(a: Any) -> None:
        kids = [c for c in a.children if not is_fastener(c) and not is_loose(c) and c.kind != "hole"]
        by = {c.path: c for c in kids}
        for c in sorted(kids, key=lambda c: (depth(c, by), kids.index(c))):
            if c.kind == "assembly":
                visit(c)
            else:
                out.append(c)
    top = design.node(path) if path else design.root
    if top.kind != "assembly":
        return [top]
    visit(top)
    return out


def _same(a: Any, b: Any) -> bool:
    return (a.path.rpartition("/")[0] == b.path.rpartition("/")[0]
            and (a.kind, a.definition, a.key, a.shape_key, a.material) == (b.kind, b.definition, b.key, b.shape_key, b.material))


def _items(lines: list) -> dict:
    """path -> bill item number; implied fasteners by the parts that imply them."""
    by: dict = {}
    for i, ln in enumerate(lines, 1):
        if ln.get("implied") or ln.get("wired") is not None:
            continue
        for p in ln.get("paths") or ():
            if p:
                by.setdefault(p, i)
    return by


def plan(design: Any, path: str = "") -> dict:
    """The steps and the check list for the design, or the sub-assembly at `path`, no pictures:
    `{"steps": [...], "checks": [...], "gaps": [...]}`."""
    from .gather import Gaps
    gaps = Gaps()
    try:
        from ..bom import rollup
        lines = rollup(design, path)["lines"]
    except Exception as e:  # noqa: BLE001: no bill is a gap; the order still stands
        lines = []
        gaps.append({"what": "Bill item numbers", "why": f"the bill failed: {type(e).__name__}: {str(e)[:160]}"})
    item = _items(lines)
    leaves = order(design, path)
    nodes = {n.path: n for n in design.root.walk()}
    fasteners = [n for n in design.walk(path) if n.path and is_fastener(n)]
    ready = [{"name": n.name, "item": item.get(n.path)} for n in design.walk(path)
             if n.path and n.kind == "bought" and is_loose(n)]
    power = [n for n in leaves if is_battery(n)]
    plugs = [n for n in leaves if is_connector(n)]
    rotors = [n for n in leaves if is_rotor(n)]
    leaves = [n for n in leaves if n not in power and n not in plugs and n not in rotors]
    steps: list[dict] = []
    for n in leaves:
        if steps and _same(steps[-1]["nodes"][-1], n):
            steps[-1]["nodes"].append(n)
        else:
            steps.append({"nodes": [n]})
    placed: dict = {}  # leaf path -> step index
    for k, s in enumerate(steps):
        for n in s["nodes"]:
            placed[n.path] = k
    joins: dict = {k: [] for k in range(len(steps))}  # step -> fastener rows
    for f in fasteners:
        on = str((f.meta or {}).get("on") or "").strip("/")
        parent = f.path.rpartition("/")[0]
        host = on if on in placed else next((p for p in placed if p.rpartition("/")[0] == parent), None)
        k = placed.get(host, len(steps) - 1) if host else len(steps) - 1
        joins.setdefault(k, []).append(_fastener_row(f.key or f.name, f.qty, item.get(f.path), [f.path], host, nodes))
    for i, ln in enumerate(lines, 1):
        if not ln.get("implied"):
            continue
        hosts = [p for p in ln.get("paths") or () if p in placed]
        k = max((placed[p] for p in hosts), default=len(steps) - 1)
        joins.setdefault(k, []).append(_fastener_row(ln["key"], ln["qty"], i, [], hosts[0] if hosts else None, nodes,
                                                     ln.get("params", {}).get("length"), ln.get("basis")))
    out = []
    for k, s in enumerate(steps):
        ns = s["nodes"]
        n0 = ns[0]
        on = str((n0.meta or {}).get("on") or "").strip("/")
        name = n0.name if len(ns) == 1 else _span([n.name for n in ns])
        what = n0.key or (n0.definition or "").split(":")[-1] or n0.name
        if k == 0:
            title = f"Start with {name}"
        elif on and on in nodes:
            hosts = list(dict.fromkeys(nodes[o].name for n in ns
                                       if (o := str((n.meta or {}).get("on") or "").strip("/")) in nodes))
            title = f"Fit {name} on {_span(hosts) if len(hosts) > 1 else nodes[on].name}"
        else:
            title = f"Place {name}"
        parts = [{"item": item.get(n0.path), "what": what, "qty": sum(n.qty for n in ns), "paths": [n.path for n in ns],
                  "kind": n0.kind}]
        rows = joins.get(k, [])
        tools = list(dict.fromkeys(r["tool"] for r in rows if r.get("tool")))
        if n0.kind == "reference":
            title += " (not supplied: the object it is for)"
        out.append({"n": k + 1, "title": title, "paths": [n.path for n in ns], "on": on or None, "parts": parts,
                    "fasteners": rows, "tools": tools or (["by hand"] if n0.kind != "reference" else []),
                    "highlight": [n.path for n in ns] + [p for r in rows for p in r["paths"]]})
    for i, ln in enumerate(lines, 1):
        if not ln.get("bars"):
            continue
        cut = set(ln["paths"])
        at = next((k for k, s in enumerate(out) if cut & set(s["highlight"])), 0)
        out.insert(at, cut_step(ln, i, nodes.get(ln["paths"][0])))
    for k, s in enumerate(out, 1):
        s["n"] = k
    wiring = [(i, ln) for i, ln in enumerate(lines, 1) if ln.get("wired") is not None]
    if wiring or plugs:
        out.append({"n": len(out) + 1, "title": "Wire it", "paths": [n.path for n in plugs], "on": None,
                    "fasteners": [],
                    "parts": [{"item": item.get(n.path), "what": n.key or n.name, "qty": n.qty, "paths": [n.path],
                               "kind": n.kind} for n in plugs]
                    + [{"item": i, "what": ln.get("what") or ln.get("name") or ln["key"], "qty": ln.get("qty"),
                        "unit": ln.get("unit"), "nets": ln.get("nets") or [], "paths": [], "kind": ln["kind"]}
                       for i, ln in wiring],
                    "tools": ["soldering iron", "wire strippers", "heat shrink and a heat gun"],
                    "note": "Route and solder each net as `anyshape wire diagram` draws it, with no battery "
                            "connected; check every net with a meter for continuity and for no short to its "
                            "neighbours before power.",
                    "highlight": [n.path for n in plugs]})
    if power:
        out.append({"n": len(out) + 1, "title": f"Fit {_span([n.name for n in power])}",
                    "paths": [n.path for n in power], "on": None, "fasteners": [],
                    "parts": [{"item": item.get(n.path), "what": n.key or n.name, "qty": n.qty, "paths": [n.path],
                               "kind": n.kind} for n in power],
                    "tools": ["by hand"],
                    "note": "Strap it on after the wiring is checked; plug it in only to use the build, and "
                            "unplug it before any work on the wiring.",
                    "highlight": [n.path for n in power]})
    if rotors:
        by = {n.path: n for n in rotors}
        hosts = list(dict.fromkeys(nodes[o].name for n in rotors
                                   if (o := str((n.meta or {}).get("on") or "").strip("/")) in nodes))
        out.append({"n": len(out) + 1, "title": f"Fit {_span(list(by[p].name for p in by))} last"
                                                 + (f" on {_span(hosts)}" if hosts else ""),
                    "paths": list(by), "on": None, "fasteners": [],
                    "parts": [{"item": item.get(rotors[0].path), "what": rotors[0].key or rotors[0].name,
                               "qty": sum(n.qty for n in rotors), "paths": list(by), "kind": rotors[0].kind}],
                    "tools": ["by hand"],
                    "note": "Only once each motor has run the right way with no propeller on, and with the "
                            "battery unplugged while fitting them.",
                    "highlight": list(by)})
    checks = []
    for r in getattr(design, "requirements", None) or ():
        name = getattr(r, "name", None) or getattr(getattr(r, "fn", None), "__name__", "requirement")
        doc = " ".join(str(getattr(r, "doc", "") or "").split())
        checks.append({"name": name, "text": doc or name})
    return {"name": _title(design) + (f" {path}" if path else ""), "path": path, "steps": out, "checks": checks,
            "gaps": gaps, "ready": ready}


def _fastener_row(key: str, qty: Any, item: Any, paths: list, host: Any, nodes: dict, length: Any = None,
                  basis: str | None = None) -> dict:
    size = size_of(key)
    row = {"item": item, "what": key + (f" x {length:g} mm" if isinstance(length, (int, float)) else ""),
           "qty": qty, "size": size, "paths": paths, "joins": host, "tool": tool_for(key, size)}
    t = torque(size) if size and not ({"washer", "insert", "tie", "pin"} & _tokens(key)) else None
    if t:
        row["torque"] = t
        hn = nodes.get(host) if host else None
        if hn is not None and hn.kind == "made" and (hn.process or "") in ("fdm", "sla", "sls", "mjf", "print"):
            row["torque"] = {**t, "note": f"clamps printed {hn.material or 'plastic'}: tighten to snug, well under "
                                          f"this; the figure is the steel screw's limit"}
    if basis:
        row["basis"] = basis
    return row


def _span(names: list[str]) -> str:
    from .gather import _span as span
    return span(names)


def _title(design: Any) -> str:
    p = getattr(design, "project", None)
    return (getattr(p, "name", None) or design.root.name or "design") if p is not None else (design.root.name or "design")


# -- the document -----------------------------------------------------------------------------
def _torque_text(t: dict | None) -> str:
    if not t:
        return ""
    s = f"{t['nm']:g} N m ({t['kind']})"
    return s + (f"; {t['note']}" if t.get("note") else "")


def blocks(p: dict, pictures: dict) -> list:
    torqued = any(f.get("torque") for s in p["steps"] for f in s["fasteners"])
    b: list = [("h", 1, f"{p['name']}: assembly"),
               ("p", f"{len(p['steps'])} steps. Item numbers are the lines of the bill (`anyshape bom`)."
                     + (f" Torques: {TORQUE_SOURCE}." if torqued else ""))]
    if p.get("ready"):  # loose bought lines: screws, wire, ties. Used as you go, so no step of their own
        b.append(("p", "Have ready, used as you go: " + ", ".join(
            f"{r['name']} (item {r['item']})" if r.get("item") else r["name"] for r in p["ready"]) + "."))
    for s in p["steps"]:
        b.append(("h", 2, f"{s['n']}. {s['title']}"))
        if pictures.get(s["n"]):
            b.append(("img", pictures[s["n"]], f"Step {s['n']}: new parts highlighted", 0.6))
        rows = [[str(x["item"] or "-"), x["what"], f"{x['qty']:g}" if isinstance(x["qty"], (int, float)) else str(x["qty"] or ""),
                 ", ".join(x.get("paths") or x.get("nets") or ()), ""] for x in s["parts"]]
        rows += [[str(f["item"] or "-"), f["what"], f"{f['qty']:g}" if isinstance(f["qty"], (int, float)) else str(f["qty"]),
                  f"joins {f['joins']}" if f.get("joins") else "", _torque_text(f.get("torque"))] for f in s["fasteners"]]
        b.append(("table", ["Item", "Part", "Qty", "Where", "Torque"], rows, {0, 2}))
        b.append(("kv", [("Tool", ", ".join(s["tools"]) or "none")]))
        if s.get("note"):
            b.append(("p", s["note"]))
    b.append(("h", 2, "Check list"))
    if p["checks"]:
        b.append(("list", [f"[ ] {c['name']}: {c['text']}" for c in p["checks"]], False))
        b.append(("p", "`anyshape check --only requirements` computes each; the list is for the built thing."))
    else:
        b.append(("p", "The design states no requirements."))
    if p["gaps"]:
        b.append(("h", 2, "Not included"))
        b.append(("list", [f"{g['what']}: {g['why']}" for g in p["gaps"]], False))
    return b


def pictures_for(design: Any, p: dict, out: Path, size: tuple = (800, 600)) -> dict:
    """One isometric per step: what is built so far, the step's new parts highlighted, the rest
    hidden. Returns step number -> PNG; a picture that fails is a gap, not a crash."""
    from ..render import render
    leaves = [n.path for n in design.walk(p["path"]) if n.path and n.is_leaf]
    shown: set = set()
    pics: dict = {}
    d = out / ("assembly" + ("-" + p["path"].replace("/", "-") if p["path"] else ""))
    d.mkdir(parents=True, exist_ok=True)
    for s in p["steps"]:
        if not s["highlight"]:
            continue
        shown |= set(s["highlight"])
        hide = tuple(x for x in leaves if x not in shown)
        try:
            files = render(design, p["path"], views=("iso",), size=size, out=d / "tmp", highlight=tuple(s["highlight"]),
                           hide=hide, background="light")
        except Exception as e:  # noqa: BLE001
            p["gaps"].add(f"Picture of step {s['n']}", f"{type(e).__name__}: {str(e)[:160]}", getattr(e, "finding", None))
            continue
        dst = d / f"step-{s['n']:02d}.png"
        Path(files[0]).replace(dst)
        pics[s["n"]] = dst
    try:
        (d / "tmp").rmdir()  # empty: each picture moved out
    except OSError:
        pass
    return pics


def write(design: Any, out: Any = None, path: str = "", *, pictures: bool = True) -> tuple[list[Path], dict]:
    """Write `assembly.html` and `assembly.md` into `out` (default the project's `out/`); for the
    sub-assembly at `path`, `assembly-PATH.html` and `.md`."""
    from .write import html, markdown
    if out is None:
        if design.project is None:
            raise ValueError("assemble.write: a design without a project needs `out`")
        out = design.project.out
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    p = plan(design, path)
    pics = pictures_for(design, p, out) if pictures else {}
    from .doc import tidy
    bl = tidy(blocks(p, pics))  # a column empty in every row (no torque) is left out
    stem = "assembly" + ("-" + path.replace("/", "-") if path else "")
    paths = [out / f"{stem}.html", out / f"{stem}.md"]
    for path, text in ((paths[0], html(bl, out, f"{p['name']}: assembly")), (paths[1], markdown(bl, out))):
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text)
        tmp.replace(path)
    return paths, p
