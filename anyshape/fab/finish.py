"""Finishing cost: anodising, powder coating, bead blasting.

Each finish is a lot charge plus a rate per surface area. All figures are
estimates (kind "estimate") from typical job-shop quotes; replace with a
read price before ordering. The area is the part's own: `area_mm2` of its
props, measured on the exact shape.

A part names its finish in its meta: `@part(finish="anodise")`, or where it is
added, `a.add("lid", lid(), finish="powder coat")` (the place wins).
"""

FINISHES = {
    "anodise": {"lot": 100.0, "per_dm2": 0.40, "kind": "estimate", "takes": ("aluminium", "titanium"),
                "source": "lot: the low end of 100 to 500+ USD per batch for anodise, plate or powder coat "
                          "(RapidDirect CNC milling cost guide, a third party's figure, read 2026-12-12, "
                          "docs/research/prices.md); area rate: typical type II job shop, not a read quote"},
    "powder_coat": {"lot": 100.0, "per_dm2": 0.30, "kind": "estimate",
                    "takes": ("aluminium", "steel", "stainless", "brass", "copper", "titanium"),
                    "source": "lot: the low end of 100 to 500+ USD per batch for anodise, plate or powder coat "
                              "(RapidDirect CNC milling cost guide, a third party's figure, read 2026-12-12, "
                              "docs/research/prices.md); area rate: typical powder coat shop, not a read quote"},
    "bead_blast": {"lot": 30.0, "per_dm2": 0.15, "kind": "estimate",
                   "takes": ("aluminium", "steel", "stainless", "brass", "copper", "titanium"),
                   "source": "typical bead blast shop lot minimum and area rate, not a read quote"},
}
# "takes": material classes (`fab.common.material_class`) the finish is done on. Anodising grows an
# oxide on aluminium or titanium only; powder coat is cured near 200 C on a conductive part; a printed
# or wooden part takes none of the three as a shop sells them.
ALIASES = {"anodize": "anodise", "anodized": "anodise", "anodised": "anodise",
           "powder": "powder_coat", "powdercoat": "powder_coat", "powder coat": "powder_coat",
           "bead": "bead_blast", "beadblast": "bead_blast", "bead blast": "bead_blast"}


BARE = {"", "none", "no", "raw", "bare", "as machined", "as_machined", "as printed", "as_printed", "as cut", "as_cut"}


def kind_of(meta):
    """The finish named by a part's meta finish=..., or None."""
    f = str((meta or {}).get("finish") or "").strip().lower().replace("-", "_")
    f = ALIASES.get(f, ALIASES.get(f.replace("_", " "), f))
    return f if f in FINISHES else None


def asked(meta):
    """The finish a part's meta names that no rate here prices ('anodized black', 'paint'), or None:
    its row says so and is unpriced, never left off the bill as if it cost nothing."""
    f = str((meta or {}).get("finish") or "").strip()
    return f if f.lower() not in BARE and not kind_of(meta) else None


def area_mm2(design, node):
    """The part's surface area: its props (the exact shape, measured once per shape), else measured now.
    None when it cannot be measured."""
    a = (getattr(node, "props", None) or {}).get("area_mm2")
    if a is not None:
        return float(a)
    try:
        props = getattr(design.provider, "props", None)
        if props is not None and node.shape_key:
            return float(props(node.shape_key)["area_mm2"])
        from anyshape.core.measure import shape_props
        return float(shape_props(design.shape(node))["area_mm2"])
    except Exception:  # noqa: BLE001 -- the row says the area is unknown
        return None


def rows(parts):
    """parts: iterable of (path, meta, area_mm2, qty); meta may carry `material`. One lot charge per
    finish, then the area rate per part and copy. Rows: path, finish, step, qty, unit_usd, usd, kind,
    source; a part row adds area_dm2, and `note` when its material does not take the finish. An area
    of None prices the part's row as None (unknown), never as zero."""
    out, lots = [], set()
    for path, meta, area, qty in parts:
        f = kind_of(meta)
        if not f:
            if asked(meta):
                out.append({"path": path, "finish": asked(meta), "step": asked(meta), "qty": int(qty or 1),
                            "area_dm2": None if area is None else round(float(area) / 1e4, 3), "unit_usd": None,
                            "usd": None, "kind": None, "source": "no rate for this finish here",
                            "note": f"{asked(meta)!r} is not priced: get a shop's quote (priced here: "
                                    f"{', '.join(k.replace('_', ' ') for k in FINISHES)})"})
            continue
        s, qty = FINISHES[f], int(qty or 1)
        if f not in lots:
            lots.add(f)
            out.append({"path": f"finish:{f}", "finish": f, "step": f"{f} lot charge", "qty": 1,
                        "unit_usd": s["lot"], "usd": s["lot"], "kind": s["kind"], "source": s["source"]})
        dm2 = None if area is None else float(area) / 1e4
        unit = None if dm2 is None else s["per_dm2"] * dm2
        row = {"path": path, "finish": f, "step": f, "area_dm2": None if dm2 is None else round(dm2, 3),
               "qty": qty, "unit_usd": None if unit is None else round(unit, 2),
               "usd": None if unit is None else round(unit * qty, 2), "kind": s["kind"], "source": s["source"]}
        notes, mat = [], (meta or {}).get("material")
        if mat:
            from .common import material_class
            cls = material_class(mat)
            if cls not in s["takes"]:
                notes.append(f"{f} is done on {', '.join(s['takes'])}; {mat} is {cls}")
        if dm2 is None:
            notes.append("surface area unknown: the part could not be measured")
        if notes:
            row["note"] = "; ".join(notes)
        out.append(row)
    return out


def of(design, groups):
    """The finish rows of groups of identical made parts: make plan entries or bill lines, each a dict
    with `paths` (and `path`, the name it is listed under; `units`, copies of the design made). Each
    path's own meta names its finish, so copies of one part finished differently are priced apart."""
    items = []
    for g in groups:
        paths = g.get("paths") or [g.get("path", "")]
        units = max(1, int(g.get("units") or 1))
        per = {}  # finish -> [qty, a node to measure]
        for p in paths:
            try:
                n = design.node(p)
            except (KeyError, TypeError):  # a line that is no node (a harness, a lot): nothing to finish
                continue
            f = kind_of(n.meta) or asked(n.meta)
            if f:
                per.setdefault(f, [0, n])[0] += int(n.qty or 1) * units
        for f, (q, n) in per.items():
            items.append((g.get("path", paths[0]), {"finish": f, "material": n.material},
                          area_mm2(design, n) if kind_of({"finish": f}) else None, q))
    return rows(items)
