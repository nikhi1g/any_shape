"""How to get each made part made: `make_plan(design) -> list[dict]`.

For each distinct made part: the recommended process and why, the alternatives with their
estimates and check results, the files to send, the online services that take them (order pages),
and a map search for local shops. Nothing is ordered, no account is made, no quote is requested.
"""
from __future__ import annotations

import dataclasses
import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from . import common

SHEETABLE = ("aluminium", "steel", "stainless", "brass", "copper")
LASERABLE_PLASTIC = ("acrylic", "pmma", "pom", "delrin", "hdpe", "uhmw", "abs")
FLEXIBLE = ("tpu", "tpe", "flex", "rubber", "silicone")  # printed by FDM or sintered (TPU powder), not cut or cast in resin


@lru_cache(maxsize=1)
def services() -> dict:
    return json.loads(Path(__file__).with_name("services.json").read_text())


def candidates(node, part) -> list[str]:
    """Processes worth comparing for this material and shape."""
    from .checks import plate
    cls = common.material_class(node.material)
    m = (node.material or "").lower()
    flat = plate(part) is not None
    if cls == "plastic" and any(k in m for k in FLEXIBLE):  # rubbery: no resin or cutter holds it
        out = ["fdm", "sls"]
    elif cls == "plastic":
        out = ["fdm", "sla", "sls", "cnc"] + (["laser"] if flat and any(k in m for k in LASERABLE_PLASTIC) else [])
    elif cls == "wood":
        out = (["laser"] if flat else []) + ["cnc"]
    elif cls == "composite":  # carbon fibre and FR4 are routed, not burned; FR4 is also a board
        out = ["cnc"]
    else:
        out = ["cnc"] + (["laser"] if flat else []) + (["sheet"] if cls in SHEETABLE else [])
    declared = common.process_of(node)
    if declared and declared not in out:
        out.insert(0, declared)
    return out


def file_name(design, path: str) -> str:
    try:
        from anyshape.export import file_name as fn
        return fn(design, path)
    except Exception:
        return common.slug(design, design.node(path))


def files_for(design, node, process: str) -> list[dict]:
    out = design.project.out if design.project is not None else Path("out")
    base = design.project.dir if design.project is not None else out.parent
    name = file_name(design, node.path)
    where = {"3mf": ("print", "3mf"), "stl": ("print", "stl"), "step": ("step", "step"),
             "pdf": ("drawings", "pdf"), "dxf": ("dxf", "dxf"), "gerber": ("pcb", "zip"), "drl": ("pcb", "drl")}
    if process in common.PRINTED:
        name = common.slug(design, node)
    rows = []
    for fmt in services()["files"][process]:
        folder, ext = where[fmt]
        f = out / folder / f"{name}.{ext}"
        rel = f.relative_to(base) if f.is_relative_to(base) else f
        rows.append({"format": fmt, "file": str(rel), "exists": f.exists()})
    return rows


def write_files(design, node, process: str) -> list[dict]:
    """Write what the process needs: print files here, STEP and DXF through `anyshape.export`."""
    if process in common.PRINTED:
        from .printing import prepare
        prepare(design, node.path, slice=False)
        return files_for(design, node, process)
    fmts = [f for f in services()["files"][process] if f in ("step", "dxf")]
    try:
        from anyshape.export import export
        export(design, node.path, formats=tuple(fmts))
    except Exception:
        pass  # the row says the file does not exist; `anyshape export` gives the reason
    if "pdf" in services()["files"][process]:
        try:
            from anyshape.draw import draw
            draw(design, node.path, formats=("pdf",))
        except Exception:
            pass
    return files_for(design, node, process)


def where(process: str) -> dict:
    s = services()
    q = s["local"][process]
    return {"services": s[process], "local": {"query": q, "url": s["local"]["url"].format(query=quote_plus(q))}}


def compare(design, node, rates: str | None = None, units: int | None = None) -> list[dict]:
    """Every candidate process for the part: estimate and check results, unranked."""
    from .checks import for_process
    from .cost import estimate
    part = common.part_of(design, node)
    alts = []
    for proc in candidates(node, part):
        probe = dataclasses.replace(node, process=proc)
        try:
            e = estimate(design, probe, process=proc, rates=rates, units=units)
        except Exception as ex:
            alts.append({"process": proc, "error": f"{type(ex).__name__}: {ex}"})
            continue
        f = for_process(design, probe, proc)
        errs = [x.code for x in f if x.severity == "error"]
        warns = [x.code for x in f if x.severity == "warn"]
        alts.append({"process": proc, "cost_usd": e["cost_usd"], "time_h": e["time_h"], "rates": e["rates"],
                     "alt": e["alt"], "basis": e["basis"], "errors": errs, "warns": warns})
    return alts


def rank(alts: list[dict]) -> list[dict]:
    """Passing checks first, then cheapest; warnings break ties and are shown, not ranked."""
    ok = [a for a in alts if "cost_usd" in a]
    return sorted(ok, key=lambda a: (bool(a["errors"]), a["cost_usd"], len(a["warns"])))


def recommend(design, node) -> str | None:
    """The process `make` would pick for a part whose design names none."""
    r = rank(compare(design, node))
    return r[0]["process"] if r else None


def plan_part(design, node, qty: int, paths: list[str], write: bool = False, rates: str | None = None,
              units: int | None = None) -> dict:
    declared = common.process_of(node)
    alts = compare(design, node, rates, units)
    ok = [a for a in alts if "cost_usd" in a]
    ranked = rank(alts)
    if declared and any(a["process"] == declared for a in ok):
        best = next(a for a in ok if a["process"] == declared)
        why = f"the design names {declared}"
        cheaper = [a for a in ranked if a["cost_usd"] < best["cost_usd"] and not a["errors"]]
        if best["errors"]:
            why += f"; its checks fail ({', '.join(sorted(set(best['errors'])))})"
        if cheaper:
            why += f"; {cheaper[0]['process']} would cost {cheaper[0]['cost_usd']:.2f} USD"
    elif ranked:
        best = ranked[0]
        why = (f"cheapest of {len(ranked)} that pass their checks" if not best["errors"] else
               f"every process fails a check; cheapest of {len(ranked)}")
        if len(ranked) > 1:
            why += f": next is {ranked[1]['process']} at {ranked[1]['cost_usd']:.2f} USD"
    else:
        return {"path": node.path, "paths": paths, "qty": qty, "material": node.material, "process": None,
                "why": "no process could be estimated", "alternatives": alts}
    if declared and not any(a["process"] == declared for a in ok):
        why = f"no cost model for {declared}; " + why
    if node.material and not common.known_material(node.material):
        why += f"; material {node.material} is unknown, priced as {common.material_class(node.material)}"
    proc = best["process"]
    files = write_files(design, node, proc) if write else files_for(design, node, proc)
    return {"path": node.path, "paths": paths, "qty": qty, "material": node.material, "process": proc, "why": why,
            "cost_usd": best["cost_usd"], "time_h": best["time_h"], "rates": best["rates"], "kind": "estimate",
            "basis": best["basis"], "errors": best["errors"], "warns": best["warns"],
            "alternatives": [a for a in alts if a is not best], "files": files,
            **(where(proc) if best["rates"] != "hobby" else  # hobby: made on your own machine
               {"maker": "own machine", "services": [], "local": None, "outsource": where(proc)})}


def make_plan(design, path: str = "", write: bool = False, rates: str | None = None,
              units: int | None = None) -> list[dict]:
    """One entry per distinct made part under `path` (identical parts share one, with qty: the
    copies in the design times `units`, how many of the design are made)."""
    from .cost import units_made
    n = units_made(design, units)
    out = []
    for g in common.groups(design, common.made_nodes(design, path)):
        try:
            out.append(plan_part(design, g["node"], g["qty"] * n, g["paths"], write, rates, n) | {"units": n})
        except Exception as e:  # one bad part leaves the rest of the plan standing
            out.append({"path": g["node"].path, "paths": g["paths"], "qty": g["qty"], "material": g["node"].material,
                        "process": None, "why": f"could not plan: {type(e).__name__}: {e}", "alternatives": []})
    from ..bom.adhesive import attach
    return attach(design, out, path)  # a bonded part's entry gains `cure`: its clamp and cure notes


def orders(design, plan: list[dict]) -> list[dict]:
    """Per process bought from a service: the parts' total, the service's order minimum
    (`settings.fab.order_min_usd.PROCESS` overrides), and what the minimum adds."""
    mins = common._rates()["order_min_usd"]
    total: dict = {}
    for p in plan:
        if p.get("process") and p.get("rates") == "service":
            total[p["process"]] = total.get(p["process"], 0.0) + p["cost_usd"] * p["qty"]
    out = []
    for proc, usd in total.items():
        m = mins.get(proc)
        if not isinstance(m, dict):
            continue
        v = float(common.setting(design, f"fab.order_min_usd.{proc}", m["v"]))
        out.append({"process": proc, "usd": round(usd, 2), "min_usd": v, "add_usd": round(max(0.0, v - usd), 2),
                    "coef": {"name": f"order_min_usd.{proc}", **m, "v": v}})
    return out


def finishes(design, plan: list[dict]) -> list[dict]:
    """The finishing the plan's parts name (`finish=` on the part or where it is added): one lot
    charge per finish, then each part's surface area (its props) at the finish's rate, for every copy
    made. Rows of `fab.finish.rows`, each with `usd`, `kind` and `source`."""
    from .finish import of
    return of(design, plan)


def curve(design, plan: list[dict], units=(1, 10, 100)) -> list[dict]:
    """What one copy of the design costs to make when `units` copies are made at once, each part
    by its planned process and rates, order minimums and finishing lot charges spread over the run."""
    from .cost import estimate
    mins = common._rates()["order_min_usd"]
    fin = finishes(design, plan)
    made = max([int(p.get("units") or 1) for p in plan] or [1])  # copies the plan's quantities hold
    fin_each = sum(r["usd"] or 0.0 for r in fin if "area_dm2" in r) / made
    fin_lots = sum(r["usd"] for r in fin if "area_dm2" not in r)
    out = []
    for n in units:
        each, by_proc = 0.0, {}
        for p in plan:
            if not p.get("process"):
                continue
            copies = max(1, p["qty"] // max(1, p.get("units", 1)))
            e = estimate(design, design.node(p["path"]), process=p["process"], rates=p["rates"], units=n)
            each += e["cost_usd"] * copies
            if p["rates"] == "service":
                by_proc[p["process"]] = by_proc.get(p["process"], 0.0) + e["cost_usd"] * copies * n
        for proc, run in by_proc.items():
            m = mins.get(proc)
            if isinstance(m, dict):
                each += max(0.0, float(common.setting(design, f"fab.order_min_usd.{proc}", m["v"])) - run) / n
        each += fin_each + fin_lots / n
        out.append({"units": n, "usd_each": round(each, 2)})
    return out
