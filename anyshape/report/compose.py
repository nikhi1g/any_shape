"""The materials sheet, authored as a short paper: a one-page summary, then the six sections of
docs/design.md section 12, written from the data `gather.collect` read."""
from __future__ import annotations

from pathlib import Path

from ..app import commit, release
from .doc import Link, mass, num, plain, point, sig, size3, usd
from .gather import pick

VERDICT = {"error": "fails", "warn": "warning"}


def verdict(f) -> str:
    if f.severity in VERDICT:
        return VERDICT[f.severity]
    c = f.code.lower()
    if "unavailable" in c or "skip" in c or "not_run" in c:
        return "not run"
    if f.value is not None or f.limit is not None or "pass" in c or c.endswith(".ok") \
            or c.startswith("requirement"):
        return "passes"
    return "note"


def results(data: dict) -> list[dict]:
    """One row per finding: requirement, value, limit, verdict, kind."""
    rows = []
    for f in data["findings"]:
        what = f.msg or f.code
        if f.path:
            what = f"{f.path}: {what}"
        rows.append({"what": what, "code": f.code, "value": num(f.value, f.unit),
                     "limit": num(f.limit, f.unit), "verdict": verdict(f), "kind": f.kind,
                     "hint": f.hint, "finding": f})
    order = {"fails": 0, "warning": 1, "not run": 2, "passes": 3, "note": 4}
    return sorted(rows, key=lambda r: order[r["verdict"]])


def _advice_start(msg: str) -> int:
    """Where a message's closing parenthesised advice starts (nested parentheses kept), else -1."""
    s = msg.rstrip()
    if not s.endswith(")"):
        return -1
    depth = 0
    for i in range(len(s) - 1, -1, -1):
        depth += {")": 1, "(": -1}.get(s[i], 0)
        if depth == 0:
            return i
    return -1


def phrase(msg: str) -> tuple[str, str]:
    """A finding's message as (subject, what it says), without the advice in parentheses at its end:
    `XT30: no offer (run ...)` -> (`XT30`, `no offer`)."""
    s = msg.strip()
    cut = _advice_start(s)
    if cut > 0:
        s = s[:cut].rstrip()
    subject, _, said = s.rpartition(": ")
    return subject, said


def grouped(rows: list[dict], least: int = 3, show: int = 12) -> list[dict]:
    """`results` rows that say the same thing about several items, with no number, as one row
    naming the items: "One supplier only: 29 items: battery, ...". Failures are never grouped."""
    by: dict = {}
    for r in rows:
        f = r["finding"]
        if r["verdict"] == "fails" or r["limit"]:
            continue
        subject, said = phrase(f.msg or "")
        if r["value"]:  # a measurement with no limit: grouped by its code, each item keeps its number
            if f.code.startswith("requirement"):
                continue
            by.setdefault((f.code, r["verdict"], r["kind"], f"`{f.code}`"), []).append(
                (r, f"{f.path or subject or '(design)'} {r['value']}"))
        elif said:
            by.setdefault((f.code, r["verdict"], r["kind"], said), []).append((r, f.path or subject))
    drop, first = set(), {}
    for key, members in by.items():
        if len(members) < least:
            continue
        names = list(dict.fromkeys(m for _, m in members if m))
        label = key[3] if key[3].startswith("`") else key[3][:1].upper() + key[3][1:]
        text = f"{label}: {len(members)} items: " + ", ".join(names[:show]) \
            + (f" and {len(names) - show} more" if len(names) > show else "")
        hints = {r["hint"] for r, _ in members}
        first[id(members[0][0])] = {**members[0][0], "what": text, "value": "",
                                    "hint": hints.pop() if len(hints) == 1 else ""}
        drop |= {id(r) for r, _ in members}
    return [first.get(id(r), r) for r in rows if id(r) not in drop or id(r) in first]


STRENGTH_WORDS = ("stiff", "strong", "strength", "stress", "bend", "deflect", "buckl", "fatigue", "beam",
                  "fea", "yield", "break", "safety", "static analysis", "mpa")


def strength_shown(data: dict) -> list[str]:
    """What the checks that ran show about strength: a structural finding, or a requirement about
    stiffness or strength that passes. Names, for the report to say exactly what is covered."""
    out = []
    for f in data["findings"]:
        if f.code.split(".")[0] in ("fea", "struct", "calc"):
            out.append(f"{f.path + ': ' if f.path else ''}{phrase(f.msg)[1] or f.code}")
    for r in data["requirements"]:
        ok = [f for f in data["findings"] if _about(f, r["name"]) and verdict(f) == "passes"]
        text = " ".join([r["name"], r["doc"]] + [f.msg for f in ok]).lower()  # its doc or what it found
        if ok and any(w in text for w in STRENGTH_WORDS):
            out.append(f"requirement `{r['name']}`")
    return out


def _label(path: str, data: dict) -> str:
    """A node's path for a person; the root (a one-part design) by the design's name."""
    return data["name"] if path in ("", "(root)") else path


def _row(t: dict, data: dict) -> str:
    """A tree row's path for a person; folded siblings as their run: `quad/pad1 to pad4`."""
    if len(t.get("paths") or ()) > 1:
        parent = t["path"].rpartition("/")[0]
        return (parent + "/" if parent else "") + t["label"]
    return _label(t["path"], data)


def _about(f, name: str) -> bool:
    """Whether a finding reports on the requirement `name`: `name: ...` in its message, or the
    name as the last part of its code."""
    return f.msg.startswith(name + ":") or f.msg == name or f.code.rsplit(".", 1)[-1] == name


def not_verified(data: dict) -> list[str]:
    """Every claim the report cannot back with a check that ran, stated plainly."""
    out = [f"{g['what']}: {g['why']}." for g in data["gaps"]]
    fs = data["findings"]
    for f in fs:
        if verdict(f) == "not run":
            out.append(f"{f.path + ': ' if f.path else ''}{f.msg or f.code}.")
    if not data["checks_ran"]:
        out.append("No check ran; the findings listed are only those raised while building.")
    for r in data["requirements"]:
        if not any(_about(f, r["name"]) for f in fs):
            out.append(f"Requirement `{r['name']}` has no result: it is not verified.")
    for m in data["methods"] if not data["checks_ran"] else ():
        if not m["available"]:
            out.append(f"Check `{m['check']}` did not run (`{m['module']}` is not available).")
    on_estimates = list(dict.fromkeys(
        f"`{f.msg.split(':')[0] if ':' in f.msg else (f.msg or f.code)}`" for f in fs
        if f.code.startswith("requirement") and verdict(f) == "passes" and f.kind == "estimate"))
    if len(on_estimates) == 1:
        out.append(f"Requirement {on_estimates[0]} passes on an estimate, not on a measurement or a computation.")
    elif on_estimates:
        out.append(f"{len(on_estimates)} requirements pass on estimates, not on a measurement or a computation: "
                   f"{', '.join(on_estimates)}.")
    view = data.get("tree_view") or data["tree"]
    unknown = [t for t in view if t["kind"] in ("made", "bought") and t["mass_g"] is None]
    if unknown:
        out.append(f"Mass unknown for {_some([_row(t, data) for t in unknown], 'part', _n(unknown))}.")
    est_rows = [t for t in view if t.get("mass_kind") == "estimate" and t["kind"] in ("made", "bought")]
    est = [_row(t, data) for t in est_rows]
    if est:
        sliced = [f"{_label(r.get('path') or '', data)} {mass(r['grams'])}" for r in data.get("printing") or []
                  if isinstance(r, dict) and r.get("kind") == "computed" and r.get("grams") is not None]
        out.append(f"Mass is an estimate, not weighed, for {_some(est, 'part', _n(est_rows))}."
                   + (f" The slicer computed the filament of {', '.join(sliced)}; the masses above are the "
                      f"estimates." if sliced else ""))
    lines = (data["bom"] or {}).get("lines", []) or []
    unpriced = [str(pick(ln, "name", "key", "path", default="an item")) for ln in lines
                if pick(ln, "ext_usd", "total_usd", "cost_usd", "unit_usd", "price") is None]
    if unpriced:
        out.append(f"No price for {_some(unpriced, 'item')}, so the total is a lower bound.")
    est = [ln for ln in lines if pick(ln, "price_kind", "cost_kind") == "estimate"]
    if est:
        part = sum(float(v) for v in (pick(ln, "ext_usd", "total_usd", "cost_usd") for ln in est)
                   if isinstance(v, (int, float)))
        total = ((data["bom"] or {}).get("totals") or {}).get("total_usd")
        share = f" ({usd(part)} of the {usd(total)} total)" if isinstance(total, (int, float)) and total else ""
        out.append(f"{len(est)} of {len(lines)} prices are estimates{share}, not quotes or listings: "
                   + ", ".join(str(pick(ln, "name", "key", default="")) for ln in est[:6])
                   + (" and more." if len(est) > 6 else "."))
    shown = strength_shown(data)
    if not shown:
        out.append("Strength: no structural calculation or simulation ran, so no part is shown strong enough.")
    else:
        out.append(f"Strength is shown only where a check says so ({', '.join(shown[:6])}"
                   f"{' and more' if len(shown) > 6 else ''}); no other part is shown strong enough.")
    return out


def _n(rows: list[dict]) -> int:
    """How many nodes tree rows stand for: a folded row counts each sibling it holds."""
    return sum(len(t.get("paths") or ()) or 1 for t in rows)


def _some(names: list[str], noun: str, n: int | None = None, show: int = 8) -> str:
    """`3 items: a, b, c`, or the one name alone; the list cut at `show`. `n` counts the items
    when a name stands for several (`pad1 to pad4`)."""
    n = len(names) if n is None else n
    if n == 1:
        return names[0]
    return f"{n} {noun}s: {', '.join(names[:show])}" + (f" and {len(names) - show} more"
                                                                 if len(names) > show else "")


# -- sections --------------------------------------------------------------------------------
def summary(data: dict) -> list:
    r = results(data)
    counts = {k: sum(1 for x in r if x["verdict"] == k) for k in ("fails", "warning", "passes", "not run")}
    totals = (data["bom"] or {}).get("totals", {}) or {}
    total = pick(totals, "total_usd", "total", "grand_usd")
    budget = data["budget_usd"] if data["budget_usd"] is not None else pick(totals, "budget_usd")
    root = data["root"]
    unpriced = totals.get("unknown")
    kv = [("Overall size", overall(data)),
          ("Mass", mass(root.get("mass_g")) + _mass_split(data) + _loose(root)
           + (f", {root.get('unknown_mass')} parts unknown" if root.get("unknown_mass") else "")),
          ("Parts", f"{data['counts']['made']} made ({data['counts']['distinct_made']} distinct), "
                    f"{data['counts']['bought']} bought"),
          ("Cost", (f"{usd(total)} of a {usd(budget)} budget" if budget is not None else usd(total))
           + (f", {plain(unpriced)} item{'s' if unpriced != 1 else ''} without a price" if unpriced else "")),
          ("Checks", f"{counts['fails']} fail, {counts['warning']} warn, {counts['passes']} pass, "
                     f"{counts['not run']} not run"),
          ("Not verified", f"{len(not_verified(data))} items, listed in section 5")]
    blocks = [("h", 1, data["name"]),
              ("p", f"Report, {data['date']}" + (f", revision {data['rev'][:12]}" if data["rev"] else "")),
              ("p", data["gap"] or "The problem this design solves is not stated (`gap` in anyshape.json)."),
              ("kv", kv)]
    if data["renders"]:  # the picture's own title names it and gives its size: no caption
        blocks.append(("img", data["renders"][0], ""))
    fails = [x for x in r if x["verdict"] == "fails"]
    if fails:
        blocks.append(("h", 3, "What fails"))
        blocks.append(("list", [f"{x['what']}" + (f" ({x['value']} against {x['limit']})" if x["value"] else "")
                                for x in fails[:8]]
                       + ([f"and {len(fails) - 8} more in section 5"] if len(fails) > 8 else []), False))
    blocks.append(("break",))
    return blocks


def _mass_split(data: dict) -> str:
    """` (quad 175 g, ground 318 g)`: the top-level assemblies' share when there are two to six,
    so a machine and its ground station are not read as one weight."""
    top = [t for t in data["tree"] if t["depth"] == 1 and t["kind"] == "assembly"]
    if not 2 <= len(top) <= 6 or any(t["mass_g"] is None for t in top):
        return ""
    return " (" + ", ".join(f"{t['name']} {mass(t['mass_g'])}" for t in top) + ")"


def _loose(props: dict) -> str:
    """`, of which 110 g loose`: items listed with the design but given no place in it (a charger, cable
    ties) weigh apart, so the mass agrees with the simulations."""
    g = props.get("loose_g")
    return f", of which {mass(g)} loose (listed, not placed)" if isinstance(g, (int, float)) and g > 0 else ""


def overall(data: dict) -> str:
    """The design's size, and its size with the real-world objects drawn beside it when they reach
    beyond it, named: one picture shows both, so the sheet says which is which."""
    rb, base = data["root"].get("bbox"), _extent(data["root"])
    refs = [t for t in data["tree"] if t["kind"] == "reference" and t.get("bbox") and len(t["bbox"]) == 6]
    if not refs or not rb or len(rb) != 6 or None in rb:
        return size3(base)
    out = [t for t in refs if any(t["bbox"][i] < rb[i] - 0.5 or t["bbox"][i + 3] > rb[i + 3] + 0.5 for i in range(3))]
    if not out:
        return size3(base)
    lo = [min([rb[i]] + [t["bbox"][i] for t in out]) for i in range(3)]
    hi = [max([rb[i + 3]] + [t["bbox"][i + 3] for t in out]) for i in range(3)]
    return f"{size3(base)}; {size3([h - l for l, h in zip(lo, hi)])} with the {', '.join(t['name'] for t in out)}"


def _extent(props: dict):
    b = props.get("bbox")
    if b and len(b) == 6:
        return [b[3] - b[0], b[4] - b[1], b[5] - b[2]]
    return props.get("size")


def gap(data: dict) -> list:
    b = [("h", 2, "1. Gap"),
         ("p", data["gap"] or "Not stated. Set `gap` in anyshape.json to the problem in the user's words.")]
    if data["requirements"]:
        b.append(("list", [f"{r['name']}: {r['doc']}" if r["doc"] else r["name"] for r in data["requirements"]], False))
    else:
        b.append(("note", "The design states no requirements, so no function is checked."))
    b.append(("p", f"Budget: {usd(data['budget_usd'])}." if data["budget_usd"] is not None
              else "Budget: not stated."))
    return b


def design(data: dict) -> list:
    b = [("h", 2, "2. Design")]
    hero = data.get("hero") or ""
    for p in data["renders"][1:]:  # the first is on the summary page
        if hero:  # the cover shows the machine; this is the scene it works in, smaller
            others = [t["name"] for t in data["tree"] if t["depth"] == 1 and t["path"] != hero]
            b.append(("img", p, f"{hero} in its scene, with {', '.join(others)}" if others else "", 0.6))
        elif data.get("beyond"):  # the cover leaves out what dwarfs the machine; here it is
            b.append(("img", p, f"With the {', '.join(n for _, n in data['beyond'])}", 0.6))
        else:
            b.append(("img", p, Path(p).stem))
    if not data["renders"]:
        b.append(("note", "No pictures: " + _why(data, "Pictures", "rendering did not run.")))
    root = data["root"]
    b.append(("kv", [("Overall size (x, y, z)", overall(data)),
                     ("Mass", mass(root.get("mass_g")) + _loose(root)),
                     ("Leaves", sig(root.get("parts"))),
                     ("Centre of mass (x, y, z)", point(root.get("com")))]))
    rows = []
    for t in data.get("tree_view") or data["tree"]:
        rows.append([" " * t["depth"] + ((t.get("label") or t["name"]) if t["path"] != "(root)" else data["name"]),
                     t["kind"], t["definition"], " / ".join(x for x in (t["material"], t["process"]) if x),
                     str(t["qty"]), mass(t["mass_g"]) if t["mass_g"] is not None else "",
                     t["mass_kind"] or "", size3(t["size"]) if t["size"] else ""])
    if data.get("thumbs"):
        prefix = data["name"] + "-"
        # A picture is named by its first instance's path; its caption is that path as the tree
        # reads it, identical siblings as their run (`quad/pad1 to pad4`).
        named = {t["path"].replace("/", "-"): _row(t, data) for t in data.get("tree_view") or data["tree"]}
        caps = [Path(p).stem[len(prefix):] if Path(p).stem.startswith(prefix) else Path(p).stem for p in data["thumbs"]]
        b += [("h", 3, "Parts"), ("gallery", [(p, named.get(c, c)) for p, c in zip(data["thumbs"], caps)])]
    b += configs(data)
    b.append(("h", 3, "Design tree"))
    b.append(("table", ["Node", "Kind", "Definition", "Material / process", "Qty", "Mass each", "Mass kind",
                        "Size"], rows, {4, 5}))
    return b


def configs(data: dict) -> list:
    """The design table: one row per saved configuration, a column per parameter any of them sets,
    its other changes counted; the one the report is of marked."""
    cs = {k: v for k, v in (data.get("configs") or {}).items() if isinstance(v, dict)}
    if not cs:
        return []
    params = list(dict.fromkeys(k for c in cs.values() for k in (c.get("set") or {})))
    now = data.get("now") or {}
    other = ("swap", "pose", "place", "shapes", "add")
    rows = []
    for name, c in cs.items():
        current = all((c.get(f) or {}) == (now.get(f) or {}) for f in ("set", *other) if f in c)
        changes = ", ".join(f"{len(c[f])} {f}" for f in other if c.get(f))
        rows.append([name + (" (this report)" if current else "")]
                    + [plain((c.get("set") or {}).get(k)) or "default" for k in params] + [changes])
    return [("h", 3, "Configurations"),
            ("table", ["Configuration"] + [k.lstrip(".") or k for k in params] + ["Other changes"], rows, set())]


def bom(data: dict) -> list:
    b = [("h", 2, "3. Bill of materials")]
    r = data["bom"]
    if r is None:
        b.append(("note", "No priced bill: " + _why(data, "Bill of materials", "")))
        rows = [[t["path"], t["kind"], t["definition"], str(t["qty"])]
                for t in data["tree"] if t["kind"] in ("made", "bought")]
        b.append(("table", ["Item", "Kind", "Definition", "Qty"], rows, {3}))
        return b + copies(data)
    lines = r.get("lines", []) or []
    bought = [ln for ln in lines if _cat(ln) == "bought"]
    made = [ln for ln in lines if _cat(ln) == "made"]
    other = [ln for ln in lines if _cat(ln) not in ("bought", "made")]
    if bought or other:
        rows = []
        for ln in bought + other:
            url = pick(ln, "url", "link")
            name, key = pick(ln, "name", "key", "path", default=""), ln.get("key")
            pack, packs = pick(ln, "pack", default=1) or 1, pick(ln, "packs")
            rows.append([f"{name} ({key})" if key and key != name else name, sig(pick(ln, "qty", "quantity")),
                         f"{sig(packs)} x {sig(pack)}" if isinstance(pack, (int, float)) and pack > 1 and packs
                         else "",
                         pick(ln, "supplier", default=""), pick(ln, "pn", "part_number", default=""),
                         usd(pick(ln, "unit_usd", "unit_price", "price")),
                         usd(pick(ln, "ext_usd", "extended_usd", "total_usd", "cost_usd")),
                         Link(short_url(url), url) if url else "", pick(ln, "date", default=""),
                         pick(ln, "price_kind", "cost_kind", "fact_kind", default=_fact(ln))])
        b += [("h", 3, "Bought"), ("table", ["Item", "Qty", "Packs", "Supplier", "Part number", "Unit", "Extended",
                                             "Link", "Price read", "Kind"], rows, {1, 2, 5, 6})]
    if made:
        rows = [[pick(ln, "name", "path", "key", default=""), sig(pick(ln, "qty", "quantity")),
                 pick(ln, "material", default=""), pick(ln, "process", default=""),
                 usd(pick(ln, "unit_usd", "unit_price", "cost_usd")),
                 usd(pick(ln, "ext_usd", "extended_usd", "total_usd", "cost_usd")),
                 pick(ln, "price_kind", "cost_kind", "fact_kind", default=_fact(ln)),
                 pick(ln, "basis", default="")] for ln in made]
        b += [("h", 3, "Made"), ("table", ["Part", "Qty", "Material", "Process", "Unit", "Extended",
                                           "Kind", "Basis"], rows, {1, 4, 5})]
    tot = r.get("totals", {}) or {}
    kv = [(TOTALS.get(k, k.replace("_usd", "").replace("_", " ").capitalize()), usd(v))
          for k, v in tot.items() if k.endswith("_usd")]
    if tot.get("unknown"):
        kv.append(("Lines with no price", plain(tot["unknown"])))
    if kv:
        b += [("h", 3, "Totals"), ("kv", kv)]
    return b + copies(data)


def copies(data: dict) -> list:
    """What the made parts cost each when several copies are made at once, and what a service's
    order minimum adds to one copy: the setup and the minimum shared over the run."""
    curve = [c for c in data.get("curve") or [] if isinstance(c, dict) and c.get("usd_each") is not None]
    if len({round(c["usd_each"], 2) for c in curve}) < 2:  # no setup to share: one copy says it all
        curve = []
    orders = [o for o in data.get("orders") or [] if isinstance(o, dict)]
    if len(curve) < 2 and not any(o.get("add_usd") for o in orders):
        return []
    b = [("h", 3, "Making more than one")]
    if len(curve) >= 2:
        b.append(("table", ["Copies made at once", "Made parts, each copy"],
                  [[plain(c.get("units")), usd(c["usd_each"])] for c in curve], {0, 1}))
    if orders:
        b.append(("table", ["Service", "Parts of one copy", "Order minimum", "The minimum adds"],
                  [[str(o.get("process", "")), usd(o.get("usd")), usd(o.get("min_usd")), usd(o.get("add_usd"))]
                   for o in orders], {1, 2, 3}))
    return b


TOTALS = {"made_usd": "Made", "bought_usd": "Bought", "shipping_usd": "Shipping", "tax_usd": "Tax",
          "total_usd": "Total", "budget_usd": "Budget", "left_usd": "Left in the budget",
          "estimate_usd": "Of the total, estimated"}


def short_url(url: str, n: int = 44) -> str:
    """The address as a person reads it on paper: no scheme, no `www.`, no trailing slash, cut at `n`."""
    s = str(url).split("://", 1)[-1].removeprefix("www.").rstrip("/")
    return s if len(s) <= n else s[: n - 3] + "..."


def _cat(ln: dict) -> str:
    for k in ("category", "node_kind", "type", "kind"):
        if ln.get(k) in ("made", "bought"):
            return ln[k]
    return "made" if ln.get("process") else "bought"


def _fact(ln: dict) -> str:
    k = ln.get("kind")
    return k if k in ("computed", "measured", "datasheet", "estimate") else ""


def methods(data: dict) -> list:
    b = [("h", 2, "4. Materials and methods"), ("h", 3, "4.1 Materials")]
    if not data["materials"]:
        b.append(("note", "No material data: " + _why(data, "Material", "no made part names a material.")))
    for key, m in data["materials"].items():
        b += [("h", 4, m.get("name", key) if isinstance(m, dict) else key), _props_table(m)]

    b.append(("h", 3, "4.2 How each part is made"))
    plan = data["plan"]
    if plan is None:
        b.append(("note", "No process plan: " + _why(data, "How each part is made", "")))
        rows = [[_label(t["path"], data), t["material"] or "", t["process"] or ""]
                for t in data["tree"] if t["kind"] == "made"]
        if rows:
            b.append(("table", ["Part", "Material", "Process (declared)"], rows, set()))
    else:
        rows = []
        for e in plan:
            files = pick(e, "files", default=[]) or []
            where = pick(e, "services", "where", default=[]) or []
            rows.append([pick(e, "path", "part", "name", default="") or data["name"], sig(pick(e, "qty", default=1)),
                         pick(e, "process", default=""),
                         pick(e, "why", "reason", default=""), _settings(pick(e, "settings", default={})),
                         usd(pick(e, "cost_usd")), sig(pick(e, "time_h")),
                         _formats(files),
                         _where(e, where)])
        b.append(("table", ["Part", "Qty", "Process", "Why", "Settings", "Estimate each", "Hours each", "Files",
                            "Where"], rows, {1, 5, 6}))
    prints = [r for r in data.get("printing") or [] if isinstance(r, dict)]
    if prints:
        b += [("h", 4, "Printing"),
              ("table", ["Part", "Qty", "Up", "Turn", "Fits", "Support", "Time each", "Filament each", "Kind",
                         "Basis"],
               [[r.get("path") or data["name"], sig(r.get("qty", 1)), str(r.get("up", "")),
                 num(r.get("turn_deg"), "deg"),
                 plain(r.get("fits")) + (f", {r['split']['pieces']} pieces" if r.get("split") else ""),
                 num(r.get("support_mm3"), "mm3"), num(r.get("time_h"), "h"), num(r.get("grams"), "g"),
                 r.get("kind", ""), r.get("basis", "")] for r in prints], {1, 3, 5, 6, 7})]
    for key, p in data["processes"].items():
        if isinstance(p, dict):
            b.append(("h", 4, p.get("name", key)))
            if first(p):
                b.append(("p", first(p)))
            b.append(_props_table(p))
    proc_settings = {k: v for k, v in data["settings"].items() if k in ("print", "printer", "cnc", "laser", "sheet")}
    if proc_settings:
        b.append(("table", ["Setting", "Value"],
                  [[f"{s}.{k}", str(v)] for s, d in proc_settings.items() if isinstance(d, dict)
                   for k, v in d.items()], set()))

    b.append(("h", 3, "4.3 Assembly order"))
    steps = []
    for s in data["order"]:
        parts = ", ".join(f"{q} x {n}" if q > 1 else n for n, q, _ in s["parts"])
        t = f"{s['name']}: join {parts}" if parts else f"{s['name']}"
        if s["fasteners"]:
            t += "; fasten with " + ", ".join(f"{q} x {k}" + (f" through {' and '.join(th)}" if th else "")
                                              for k, q, th in s["fasteners"])
        if s["joints"]:
            t += "; check that " + ", ".join(f"{n} moves ({k})" for n, k in s["joints"]) + " freely"
        steps.append(t + ".")
    for p in data.get("exploded") or []:
        b.append(("img", p, "Each part labelled, moved apart"))
    b.append(("list", steps, True) if steps else ("note", "Nothing to assemble."))
    pics = [(s["picture"], f"{i}. {s['name']}") for i, s in enumerate(data["order"], 1) if s.get("picture")]
    if pics:
        b.append(("gallery", pics))

    b.append(("h", 3, "4.4 Checks and simulations"))
    secs = data.get("seconds") or {}
    rows = [[m["check"], m["module"], m["method"] or ("not available" if not m["available"] else "undocumented"),
             _count(data, m["check"]), _secs(secs.get(m["check"]))]
            for m in data["methods"]]
    b.append(("table", ["Check", "Module", "Method", "Findings", "Seconds"], rows, {3, 4}))
    if secs:
        b.append(("p", f"The checks ran one after another in {_secs(sum(secs.values()))} s, on revision "
                       f"{(data['rev'] or 'unknown')[:12]}."))
    return b


def _props_table(m: dict):
    from .gather import material_props
    rows = []
    for r in material_props(m):
        src = str(r["source"])
        href = r.get("url") or (src if src.startswith("http") else "")
        rows.append([r["prop"].replace("_", " "), sig(r["value"]), r["unit"], r["kind"],
                     Link(src or href, href) if href else src])
    return ("table", ["Property", "Value", "Unit", "Kind", "Source"], rows, {1})


def first(p: dict) -> str:
    return str(pick(p, "doc", "description", "notes", "note", default="")).split("\n")[0]


def _where(e: dict, services: list) -> str:
    """Who makes it: the user's own machine under hobby rates, else the services, then local shops."""
    names = [pick(w, "name", "supplier", default=str(w)) if isinstance(w, dict) else str(w) for w in services]
    text = e.get("maker") or ", ".join(names)
    if e.get("local") and not e.get("maker"):
        text += ("; " if text else "") + "or a local shop"
    return text


def _formats(files: list) -> str:
    """The kinds of file a part has (`3mf, stl`): the row names the part, section 6 lists the files."""
    paths = [str(pick(f, "path", "file", default="")) if isinstance(f, dict) else str(f) for f in files]
    return ", ".join(dict.fromkeys(Path(p).suffix.lstrip(".").lower() or Path(p).name for p in paths if p))


def _settings(s) -> str:
    if isinstance(s, dict):
        return ", ".join(f"{k} {v}" for k, v in s.items())
    return str(s or "")


def _secs(t) -> str:
    """A check's run time to two figures; under a hundredth of a second, said so."""
    if not isinstance(t, (int, float)):
        return ""
    return "< 0.01" if t < 0.01 else sig(t, 2)


def _count(data, check: str) -> str:
    """How many findings a check raised: exactly, when the report ran it alone; "on request" for a
    check too slow for every run; else by its findings' code."""
    by = data.get("by_check") or {}
    if check in by:
        if any(f.code == "check.unavailable" for f in by[check]):
            return "did not run"
        return str(len(by[check]))
    if check in (data.get("on_request") or ()):
        return "on request"
    prefix = {"requirements": "requirement", "printability": "print", "electrical": "elec",
              "build": "build", "params": "params"}.get(check, check)
    n = sum(1 for f in data["findings"] if f.code.startswith(prefix + ".") or f.code == prefix)
    if any(f.code == "check.unavailable" and f.msg.startswith(check + ":") for f in data["findings"]):
        return "did not run"
    return str(n)


def result_section(data: dict) -> list:
    b = [("h", 2, "5. Results")]
    r = grouped(results(data))
    if r:
        b.append(("table", ["Requirement or check", "Value", "Limit", "Verdict", "Kind"],
                  [[x["what"] + (f" ({x['hint']})" if x["hint"] and x["verdict"] != "passes" else ""),
                    x["value"], x["limit"], x["verdict"], x["kind"] if x["verdict"] != "not run" else ""]
                   for x in r], {1, 2}))
    else:
        b.append(("note", "No results: no check reported anything."))
    b += [("h", 3, "Not verified"), ("list", not_verified(data), False)]
    return b


def files_section(data: dict, file_rows: list[dict]) -> list:
    b = [("h", 2, "6. Files")]
    svgs = [p for p in data["drawings"] if Path(p).suffix.lower() == ".svg"]
    if svgs:
        b.append(("h", 3, "Drawings"))
        b += [("img", p, Path(p).stem) for p in svgs]
    if data["wires"]:
        b += [("h", 3, "Wiring"),
              ("table", ["Assembly", "From", "To", "Signal", "Gauge"],
               [[w["assembly"], w.get("a", ""), w.get("b", ""), w.get("signal", ""),
                 f"{w['awg']} AWG" if w.get("awg") else ""] for w in data["wires"]], set())]
        nets = [n for n in data.get("nets") or [] if isinstance(n, dict)]
        if nets:
            b.append(("table", ["Net", "Kind", "Voltage", "Pins"],
                      [[str(n.get("name", "")), str(n.get("kind", "")), num(pick(n, "v_nom", "v"), "V"),
                        ", ".join(map(str, n.get("pins") or []))] for n in nets], {2}))
        for p in data.get("wiring") or []:
            if Path(p).suffix.lower() in (".svg", ".png"):
                b.append(("img", p, "Wiring diagram"))
    if file_rows:
        hashed = any(f.get("sha256") for f in file_rows)
        b.append(("table", ["File", "Kind", "Part", "Size"] + (["SHA-256"] if hashed else []),
                  [[f["path"] if f.get("more") else Link(f["path"], f["path"]), f["what"],
                    _label(f["part"], data) if f.get("part") is not None else "", _bytes(f["bytes"])]
                   + ([f.get("sha256", "")] if hashed else []) for f in file_rows], {3}))
    else:
        b.append(("note", "No files under out/ yet: run `anyshape export`, `draw --all` and `print`."))
    return b


def _bytes(n: int) -> str:
    for unit in ("B", "kB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{sig(n)} {unit}" if unit != "B" else f"{n} B"
        n /= 1000
    return str(n)


def _why(data: dict, what: str, default: str) -> str:
    for g in data["gaps"]:
        if g["what"].startswith(what):
            return g["why"] + "."
    return default


def compose(data: dict, file_rows: list[dict]) -> list:
    return (summary(data) + gap(data) + design(data) + bom(data) + methods(data)
            + result_section(data) + files_section(data, file_rows)
            + [("note", f"Made with Any Shape {release()}" + (f", commit {c}." if (c := commit()) else "."))])
