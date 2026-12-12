"""What printing, checks, cost and plan share: processes, materials, rates, a part's geometry."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

PROCESSES = ("fdm", "sla", "sls", "cnc", "laser", "sheet", "pcb")
PRINTED = ("fdm", "sla", "sls")
ALIASES = {
    "fdm": "fdm", "print": "fdm", "printed": "fdm", "3dp": "fdm", "fff": "fdm",
    "sla": "sla", "msla": "sla", "resin": "sla", "sls": "sls", "mjf": "sls",
    "cnc": "cnc", "mill": "cnc", "milled": "cnc", "cnc_mill": "cnc", "machined": "cnc", "machine": "cnc",
    "lathe": "cnc", "turned": "cnc",
    "laser": "laser", "laser_cut": "laser", "lasercut": "laser", "waterjet": "laser", "cut": "laser",
    "sheet": "sheet", "sheet_metal": "sheet", "sheetmetal": "sheet", "bent": "sheet",
    "pcb": "pcb", "board": "pcb", "pcba": "pcb",
}
CLASSES = {  # material name fragment -> class; first match wins
    "stainless": "stainless", "304": "stainless", "316": "stainless", "brass": "brass", "bronze": "brass",
    "copper": "copper", "titan": "titanium", "ti_": "titanium", "ti6al4v": "titanium",
    "fr4": "composite", "g10": "composite", "cf_": "composite", "carbon": "composite", "lumber": "wood",
    "alu": "aluminium", "6061": "aluminium", "5052": "aluminium", "7075": "aluminium",
    "steel": "steel", "1018": "steel", "a36": "steel", "iron": "steel",
    "ply": "wood", "wood": "wood", "mdf": "wood", "oak": "wood", "birch": "wood",
    "pla": "plastic", "petg": "plastic", "abs": "plastic", "asa": "plastic", "tpu": "plastic",
    "nylon": "plastic", "pa": "plastic", "pom": "plastic", "delrin": "plastic", "acrylic": "plastic",
    "pmma": "plastic", "resin": "plastic", "pc": "plastic", "hdpe": "plastic", "uhmw": "plastic",
}


@lru_cache(maxsize=1)
def _rates() -> dict:
    return json.loads((Path(__file__).with_name("rates.json")).read_text())


def rate(design, process: str, name: str, which: str | None = None) -> float:
    """A coefficient: the project's override (`settings.fab.rates.PROCESS[.SET].NAME`) or rates.json."""
    table = _rates()[process]
    entry = table[which][name] if which and which in table and name in table[which] else table[name]
    if isinstance(entry, dict) and "v" not in entry and which in entry:
        entry = entry[which]
    proj = getattr(design, "project", None)
    if proj is not None:
        dotted = f"fab.rates.{process}." + (f"{which}.{name}" if which and which in table else name)
        over = proj.setting(dotted)
        if over is not None:
            return float(over)
    return float(entry["v"])


def entry(process: str, name: str, which: str | None = None) -> dict:
    """The full record of a coefficient (value, unit, kind, source) for a breakdown."""
    table = _rates()[process]
    e = table[which][name] if which and which in table and name in table[which] else table[name]
    if isinstance(e, dict) and "v" not in e and which in e:
        e = e[which]
    return {"name": name, **e}


def setting(design, dotted: str, default):
    proj = getattr(design, "project", None)
    return proj.setting(dotted, default) if proj is not None else default


def process_of(node) -> str | None:
    p = (node.process or node.meta.get("process") or "").lower()
    return ALIASES.get(p, p or None)


def material_class(material: str | None) -> str:
    m = (material or "").lower()
    for frag, cls in CLASSES.items():
        if frag in m:
            return cls
    try:  # the library's family when the name says nothing
        from anyshape.lib import materials
        fam = (materials.get(material) or {}).get("family") if material else None
    except Exception:
        fam = None
    return {"metal": "steel", "wood": "wood", "composite": "composite"}.get(fam, "plastic")


def density(material: str | None) -> tuple[float, str, str]:
    """(g/cm3, kind, source). The library's value when it has one, else this module's table."""
    if material:
        try:
            from anyshape.lib import materials
            m = materials.get(material)
            for k in ("density_g_cm3", "density"):
                if m.get(k):
                    v = m[k]
                    v = v["v"] if isinstance(v, dict) else v
                    f = (m.get("facts") or {}).get(k) or {}
                    return float(v), f.get("kind", "datasheet"), f.get("source", "anyshape.lib.materials")
        except Exception:
            pass
    table = _rates()["density_g_cm3"]
    key = material or "PLA"
    for k, e in table.items():
        if k.lower() == key.lower():
            return e["v"], e["kind"], e["src"]
    cls = material_class(material)
    m = (material or "").lower()
    for k, e in table.items():
        if k.lower() in m:
            return e["v"], e["kind"], e["src"]
    e = table.get(cls) or table["PLA"]
    return e["v"], "estimate", f"class {cls}: {e['src']}"


def known_material(material: str | None) -> bool:
    """Does the library or this module's density table know the material by name?"""
    if not material:
        return False
    try:
        from anyshape.lib import materials
        if materials.get(material):
            return True
    except Exception:
        pass
    return density(material)[1] != "estimate" or not density(material)[2].startswith("class ")


def material_price(material: str | None) -> dict | None:
    """The library's price per kg of a material, with its kind and source, or None."""
    if not material:
        return None
    try:
        from anyshape.lib import materials
        m = materials.get(material)
    except Exception:
        return None
    if not m or not m.get("price_usd_kg"):
        return None
    f = (m.get("facts") or {}).get("price_usd_kg") or {}
    return {"name": f"lib {m.get('key', material)} price_usd_kg", "v": float(m["price_usd_kg"]), "unit": "USD/kg",
            "kind": f.get("kind", "estimate"), "src": f.get("source", "anyshape.lib.materials"),
            "read_on": f.get("read") or None}


def rate_set(design) -> str:
    """`settings.fab.rate_set`: hobby or service. A string at `fab.rates` is read too."""
    v = setting(design, "fab.rate_set", None)
    if v is None and isinstance(setting(design, "fab.rates", None), str):
        v = setting(design, "fab.rates", None)
    return v if v in ("hobby", "service") else "service"


def fdm_material(material: str | None) -> dict:
    t = _rates()["fdm_material"]
    m = (material or "PLA").upper()
    for k, e in t.items():
        if not k.startswith("_") and k.upper() in m:
            return {"name": k, **e}
    return {"name": "PLA", **t["PLA"]}


def made_nodes(design, path: str = "") -> list:
    return [n for n in design.leaves(("made",), start=path) if n.shape_key]


def frame(shape):
    """(centre of mass, principal axes as columns, principal moments) from the exact B-rep:
    the same for any copy of the shape moved or turned."""
    import numpy as np
    c = shape.center()
    vals, vecs = np.linalg.eigh(np.array(shape.matrix_of_inertia, float))
    return np.array([c.X, c.Y, c.Z]), vecs, vals


def congruent(shape_a, a, shape_b, b, tol: float = 0.01) -> bool:
    """Is `shape_b` `shape_a` moved and turned, never mirrored (`a`, `b` their Parts)? Invariants
    first; then, for each proper alignment of the principal axes, points of b's surface must
    land on a's exact surface (within `tol` mm)."""
    import itertools
    import numpy as np
    if not (np.isclose(a.volume, b.volume, rtol=1e-3) and np.isclose(a.area.sum(), b.area.sum(), rtol=1e-3)):
        return False
    ca, Ea, va = frame(shape_a)
    cb, Eb, vb = frame(shape_b)
    if not np.allclose(va, vb, rtol=1e-6, atol=1e-6 * float(np.abs(va).max())):
        return False
    # ponytail: equal principal moments (a cube, a round part) leave the axes free, so the eight
    # sign flips miss most turns and such copies stay apart unless they share a shape key. Trigger:
    # identical round parts modeled in place. Upgrade: align on a feature direction or third moments.
    from build123d import Compound, Vector
    skin = Compound(shape_a.faces())
    Y = b.V[np.linspace(0, len(b.V) - 1, min(len(b.V), 160)).astype(int)] - cb
    for signs in itertools.product((1.0, -1.0), repeat=3):
        R = Ea @ np.diag(signs) @ Eb.T
        if np.linalg.det(R) < 0:
            continue
        P = Y @ R.T + ca
        if (P.min(axis=0) < a.lo - 0.1).any() or (P.max(axis=0) > a.hi + 0.1).any():
            continue
        if all(skin.distance_to(Vector(*p)) < tol for p in P):
            return True
    return False


def groups(design, nodes: list) -> list[dict]:
    """Identical made parts as one entry: `{node, qty, paths}`. Same shape key, or the same
    geometry moved or turned (four corner clips modeled in place), with the same material and process."""
    by_key: dict = {}
    for n in nodes:
        g = by_key.setdefault((n.shape_key, n.material, process_of(n)), {"node": n, "qty": 0, "paths": []})
        g["qty"] += n.qty
        g["paths"].append(n.path)
    out: list[dict] = []
    for (key, mat, proc), g in by_key.items():
        try:
            shape = design.shape(g["node"])
            part = part_of(design, g["node"])
        except Exception:
            out.append(g)
            continue
        for h in out:
            if h.get("_mp") == (mat, proc) and congruent(h["_shape"], h["_part"], shape, part):
                h["qty"] += g["qty"]
                h["paths"] += g["paths"]
                break
        else:
            out.append({**g, "_shape": shape, "_part": part, "_mp": (mat, proc)})
    for g in out:
        for k in ("_shape", "_part", "_mp"):
            g.pop(k, None)
    return out


_GROUPS: dict = {}  # (id(design), rev) -> groups of the whole design; bounded, the daemon is long-lived


def group_of(design, node) -> dict:
    """The group of identical made parts that `node` belongs to (`{node, qty, paths}`)."""
    key = (id(design), getattr(design, "rev", None))
    if key not in _GROUPS:
        while len(_GROUPS) >= 4:
            _GROUPS.pop(next(iter(_GROUPS)))
        _GROUPS[key] = (design, groups(design, made_nodes(design)))  # the design is held so its id stays its own
    for g in _GROUPS[key][1]:
        if node.path in g["paths"]:
            return g
    return {"node": node, "qty": node.qty, "paths": [node.path]}


def part_of(design, node):
    from .geo import analyse
    return analyse(design.shape(node))


def slug(design, node) -> str:
    name = getattr(design.project, "name", None) if design.project is not None else None
    name = name or design.root.name or "design"
    return f"{name}-{node.path.replace('/', '-')}" if node.path else name
