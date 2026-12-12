"""Adhesive bill rows for parts joined by `add(..., bond='epoxy'|'ca'|'solvent')`.

`bond="epoxy"` glues a part to every made or bought solid it touches; `bond={"kind": "ca", "with":
"box"}` (or a list of names) to those partners only.
`joints(design)` finds each bonded pair and its contact area in mm^2, computed from the model: the
declaring part's faces that lie on its partner, inside it (a modeled interference) or across a glue
gap no wider than the adhesive fills (`GAP`: a pin in a loose socket), by exact booleans (`area`).
`rows(joints)` gives one bill row per bond kind (grams and price) and one cure note per joint for
the make plan (`attach`). Every amount, gap and price below is an estimate, not a measurement or a
read price; the area is computed.
"""
from __future__ import annotations

SRC = "estimate: typical retail tube price and datasheet-class film thickness, not read from a supplier"
CURE_SRC = "estimate: times typical of the class, not read from a product datasheet; follow the one bought"

# film thickness mm, density g/cm^3, price USD per gram, handling min, full cure h
BONDS = {
    "epoxy":   {"film_mm": 0.20, "density": 1.15, "usd_per_g": 0.25, "handle_min": 5, "cure_h": 24},
    "ca":      {"film_mm": 0.05, "density": 1.06, "usd_per_g": 0.25, "handle_min": 1, "cure_h": 24},
    "solvent": {"film_mm": 0.10, "density": 0.90, "usd_per_g": 0.05, "handle_min": 2, "cure_h": 24},
}
# The smallest pack a person buys, in grams: a 25 ml twin syringe of epoxy (25 x 1.15), a 20 g bottle of
# CA, a 4 fl oz (118 ml) can of solvent cement (118 x 0.9). Estimates: common retail sizes, not read.
PACK_G = {"epoxy": 28.75, "ca": 20.0, "solvent": 106.2}
QUERY = {"epoxy": "two part epoxy adhesive", "ca": "cyanoacrylate glue", "solvent": "plastic solvent cement"}
WASTE = 2.0  # squeeze-out and nozzle loss, estimate
# the widest gap each fills, mm (estimate: epoxy fills a loose socket, thin CA needs a close fit)
GAP = {"epoxy": 0.25, "ca": 0.1, "solvent": 0.15}
TOL = max(GAP.values())  # mm: boxes this close may be glued across a gap
# Plastics no common adhesive wets without a primer or flame treatment (low surface energy), and the
# plastics a solvent cement dissolves, so welds; matched as words in the part's material.
MAT_SRC = "estimate: the general adhesive selection rule, not a test of this pair"
SLICK = ("polyethylene", "hdpe", "ldpe", "uhmw", "pe", "polypropylene", "pp", "ptfe", "teflon", "silicone",
         "pom", "delrin", "acetal")
SOLVENT_WELDS = ("abs", "asa", "acrylic", "pmma", "pvc", "polystyrene", "hips", "ps", "polycarbonate", "pc")


def unsuited(bond: str, material: str | None) -> str | None:
    """Why `bond` will not hold on `material`, or None when nothing is known against it."""
    words = set(str(material or "").lower().replace("-", " ").replace("_", " ").split())
    if not words:
        return None
    if words & set(SLICK):
        return f"{material} is a low surface energy plastic: {bond} does not wet it without a primer"
    if bond == "solvent" and not words & set(SOLVENT_WELDS):
        return f"solvent cement welds only plastics it dissolves ({', '.join(SOLVENT_WELDS[:6])} ...), not {material}"
    return None


def grams(bond: str, area_mm2: float) -> float:
    b = BONDS[bond]
    return area_mm2 * b["film_mm"] * b["density"] / 1000.0 * WASTE


def note(j: dict) -> str:
    b = BONDS[j["bond"]]
    return (f"bond {j['a']} to {j['b']} with {j['bond']}: clamp {b['handle_min']} min, "
            f"no load for {b['cure_h']} h ({CURE_SRC})")


def rows(joints: list[dict]) -> tuple[list[dict], list[str]]:
    """joints: [{'a', 'b', 'bond', 'area_mm2'}]. Returns (bill rows, cure notes)."""
    total: dict[str, float] = {}
    notes = []
    for j in joints:
        bond = j["bond"]
        if bond not in BONDS:
            raise ValueError(f"bond {bond!r} not one of {sorted(BONDS)}")
        if float(j.get("area_mm2") or 0) <= 0:
            raise ValueError(f"{j['a']}-{j['b']}: no contact area, cannot size {bond}")
        total[bond] = total.get(bond, 0.0) + grams(bond, float(j["area_mm2"]))
        notes.append(note(j))
    import math  # bought in whole packs, as every bought line is: a 0.5 g joint still buys a tube
    bill = [{"item": f"adhesive: {k}", "qty_g": round(g, 3), "pack_g": PACK_G[k],
             "packs": max(1, math.ceil(g / PACK_G[k] - 1e-9)),
             "price_usd": round(max(1, math.ceil(g / PACK_G[k] - 1e-9)) * PACK_G[k] * BONDS[k]["usd_per_g"], 2),
             "usd_per_g": BONDS[k]["usd_per_g"], "source": SRC, "kind": "estimate"}
            for k, g in sorted(total.items())]
    return bill, notes


def _names(other, names) -> bool:
    names = [names] if isinstance(names, str) else list(names) if isinstance(names, (list, tuple, set)) else []
    return any(other.path == n or other.name == n or other.path.endswith("/" + n) for n in names if isinstance(n, str))


def bond_of(node, other) -> str | None:
    """The bond kind `node` declares with `other`, or None. A kind outside `BONDS` is returned as
    given, so the caller can say it is unknown."""
    b = node.meta.get("bond")
    if not b:
        return None
    if isinstance(b, dict) and b.get("with") is not None and not _names(other, b["with"]):
        return None
    if isinstance(b, (list, tuple, set)) and not _names(other, b):
        return None
    return _kind(b)


def _kind(b) -> str:
    """The kind a `bond=` value names: the string itself, a dict's `kind`, else epoxy."""
    return b if isinstance(b, str) else str(b.get("kind") or "epoxy") if isinstance(b, dict) else "epoxy"


def named(node) -> bool:
    """Whether `node`'s bond names its partners (then one it does not touch is a fault)."""
    b = node.meta.get("bond")
    return isinstance(b, (list, tuple, set)) or (isinstance(b, dict) and b.get("with") is not None)


def _faces(shape):
    from OCP.BRep import BRep_Builder
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS_Compound
    c, b = TopoDS_Compound(), BRep_Builder()
    b.MakeCompound(c)
    e = TopExp_Explorer(shape, TopAbs_FACE)
    while e.More():
        b.Add(c, e.Current())
        e.Next()
    return c


def _shared(sa, sb) -> float:
    """Area in mm^2 of the faces two shapes share: the boolean common of their faces."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(BRepAlgoAPI_Common(_faces(sa), _faces(sb)).Shape(), g)
    return abs(g.Mass())


def _near(gap: float):
    """`f(sa, sb)`: area in mm^2 of sa's faces inside sb grown by `gap` mm (an OCC offset)."""
    def near(sa, sb) -> float:
        from build123d import Kind, Shape, offset
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        grown = offset(Shape.cast(sb), gap, kind=Kind.INTERSECTION)
        g = GProp_GProps()
        BRepGProp.SurfaceProperties_s(BRepAlgoAPI_Common(_faces(sa), grown.wrapped).Shape(), g)
        return abs(g.Mass())
    near.__name__ = f"_near_{gap:g}"  # the memo's key
    return near


def area(design, a, b, memo: dict, gap: float = GAP["epoxy"]) -> float:
    """Contact area of two placed leaves in mm^2, computed: `a`'s faces that lie on `b`, inside it
    (a modeled interference) or within `gap` of it (a glue line, a pin in a socket). The faces
    within g of `b` measure A(g) = A + L g, L the length of the edges where the faces part, so
    two offsets give A = 2 A(gap) - A(2 gap): exact for faces that touch, low by L times the gap
    for faces apart (16 mm2 of 400 for a 20 mm square 0.2 mm off). A partner the kernel cannot
    offset falls back to the faces the two share exactly."""
    from ..check import geo
    shared = geo._memo(design, a, b, memo, _shared)
    try:
        near = 2 * geo._memo(design, a, b, memo, _near(gap)) - geo._memo(design, a, b, memo, _near(2 * gap))
    except Exception:  # ponytail: an offset that fails (thin walls, fillets) loses the gap; a
        near = 0.0     # mesh distance query would keep it
    return max(shared, near)


def joints(design, path: str = "") -> list[dict]:
    """Every bonded pair of made or bought solids under `path`: `{'a', 'b', 'bond', 'area_mm2'}`,
    the area computed from the model. A bond that names a partner it does not touch, and a bonded
    part that touches nothing, are listed with `area_mm2` 0 (`b` is None for the latter)."""
    from ..check import geo
    nodes, boxes = [], []
    for n in geo.solids(design, ("made", "bought")):
        if path and not (n.path == path or n.path.startswith(path.rstrip("/") + "/")):
            continue
        box = geo.world_box(design, n)
        if box is not None:
            nodes.append(n)
            boxes.append(box)
    bonded = {n.path for n in nodes if n.meta.get("bond")}
    if not bonded:
        return []
    memo: dict = {}
    out = []
    for i, j in geo.pairs(boxes, TOL):
        a, b = nodes[i], nodes[j]
        if not bond_of(a, b):  # `a` is the part that declares the bond
            a, b = b, a
        kind = bond_of(a, b)
        if not kind:
            continue
        s = area(design, a, b, memo, GAP.get(kind, GAP["ca"]))
        if s > 0 or named(a):
            out.append({"a": a.path, "b": b.path, "bond": kind, "area_mm2": round(s, 3)})
    for n in nodes:
        if n.path in bonded and not any(n.path in (j["a"], j["b"]) for j in out):
            b = n.meta["bond"]
            names = b.get("with") if isinstance(b, dict) else b if isinstance(b, (list, tuple, set)) else None
            out.append({"a": n.path, "b": None, "bond": _kind(b), "area_mm2": 0.0,
                        "names": [names] if isinstance(names, str) else sorted(map(str, names or ()))})
    return out


def lines(design, path: str = "") -> list[dict]:
    """Bill lines, one per bond kind, in the shape of `anyshape.bom.rollup`'s bought lines, with the
    cure notes under `notes`. A bond of an unknown kind is a line without a price."""
    good = [j for j in joints(design, path) if j["area_mm2"] > 0]
    out = []
    for kind in sorted({j["bond"] for j in good}):
        js = [j for j in good if j["bond"] == kind]
        paths = sorted({p for j in js for p in (j["a"], j["b"])})
        mm2 = sum(j["area_mm2"] for j in js)
        line = {"kind": "bought", "key": f"adhesive_{kind}", "name": f"adhesive: {kind}", "qty": 0,
                "unit": "g", "paths": paths, "params": {}, "material": None, "process": None,
                "query": QUERY.get(kind, f"{kind} adhesive"), "offers": 0, "suppliers": 0,
                "joints": [{**j, "note": note(j) if kind in BONDS else None} for j in js]}
        if kind not in BONDS:
            line.update(unit_usd=None, ext_usd=None, price_kind=None, source="", status="unknown",
                        basis=f"bond {kind!r} is not one of {', '.join(sorted(BONDS))}", notes=[])
        else:
            (row,), notes = rows(js)
            line.update(qty=row["qty_g"], unit_usd=row["usd_per_g"], ext_usd=row["price_usd"], pack=row["pack_g"],
                        packs=row["packs"],
                        price_kind="estimate", source="estimate", status="priced", notes=notes,
                        basis=f"{mm2:.0f} mm2 bonded (computed from the model) x {BONDS[kind]['film_mm']} mm film "
                              f"x {BONDS[kind]['density']} g/cm3 x {WASTE:g} for squeeze-out, bought as {row['packs']} "
                              f"pack of {PACK_G[kind]:g} g; {SRC}")
        line["what"] = line["query"]
        out.append(line)
    return out


def notes(design, path: str = "") -> list[dict]:
    """Cure notes for the make plan: `{'a', 'b', 'bond', 'note'}` per bonded joint with contact."""
    root = getattr(design, "root", None)
    if root is None or not any((getattr(n, "meta", None) or {}).get("bond") for n in root.walk()):
        return []
    return [{**{k: j[k] for k in ("a", "b", "bond")}, "note": note(j)}
            for j in joints(design, path) if j["area_mm2"] > 0 and j["bond"] in BONDS]


def attach(design, plan: list[dict], path: str = "") -> list[dict]:
    """Each cure note once, under `cure` on the make plan entry (`paths`) of the part that declares
    the bond, else of its partner. Returns the plan."""
    for n in notes(design, path):
        e = (next((e for e in plan if n["a"] in (e.get("paths") or [e.get("path")])), None)
             or next((e for e in plan if n["b"] in (e.get("paths") or [e.get("path")])), None))
        if e is not None:
            e.setdefault("cure", []).append(n["note"])
    return plan
