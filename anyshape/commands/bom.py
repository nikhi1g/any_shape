"""`anyshape bom [PATH] [--csv] [--links] [--cut]`: one row per line of the bill of materials (of the
whole design, or of the subassembly at PATH), then a totals row. `--cut` adds the cut list: one row per stock bar with its pieces, the parts they are, and the
offcut."""
from __future__ import annotations

HELP = "bill of materials, cost against the budget; --csv writes out/bom.csv, --cut lists each bar's cuts"


def run(argv: list[str], ctx) -> int:
    if "--json" in argv:  # the global flag, typed after the verb
        ctx.json, argv = True, [a for a in argv if a != "--json"]
    usage = "anyshape bom [PATH] [--csv] [--links] [--cut]"
    bad = [a for a in argv if a.startswith("-") and a not in ("--csv", "--links", "--cut")]
    paths = [a.strip("/") for a in argv if not a.startswith("-")]
    if bad or len(paths) > 1:
        return ctx.fail("usage", f"unknown argument {(bad or paths)[-1]}", usage, status=2)
    from ..bom import rollup, write_csv
    d = ctx.design()
    path = paths[0] if paths else ""
    if path and not any(n.path == path for n in d.root.walk()):
        return ctx.fail("no_node", f"no node {path}", "`anyshape tree` lists the paths", status=2)
    r = rollup(d, path)
    seen: dict = {}
    for l in r["lines"]:
        seen[l["key"]] = seen.get(l["key"], 0) + 1
    from ..bom.offers import norm
    for l in r["lines"]:
        twin = seen[l["key"]] > 1
        what = l.get("what") or ""
        said = what if what and norm(what) != norm(l["key"]) and norm(what) not in norm(l["key"]) else None
        ctx.row(l["kind"], key=l["key"], at=l["paths"][0] if twin and l["paths"][0] else None,
                name=said or (l["name"] if twin and not l["paths"][0] else None),
                qty=l["qty"], per=l.get("unit"), unit=l["unit_usd"], ext=l["ext_usd"],
                pack=l["pack"] if (l.get("pack") or 1) > 1 else None,
                supplier=l.get("supplier") or None, standing=l.get("standing"), pn=l.get("pn") or None, date=l.get("date") or None,
                kind=l.get("price_kind") if l["status"] == "priced" else None, process=l.get("process") if l["kind"] == "made" else None,
                alt=l.get("alternate"), implied=l.get("implied"), late=l.get("late") or None,
                url=l.get("url") or None if "--links" in argv else None,
                status="unknown" if l["status"] == "unknown" else None,
                why=l.get("basis") or None if l["status"] == "unknown" else None)
        if "--cut" in argv:
            for i, b in enumerate(l.get("bars") or (), 1):
                ctx.row("bar", key=l["key"], n=i, stock=l.get("stock_mm"), cut=",".join(f"{round(p, 1):g}" for p in b["pieces"]),
                        parts=",".join(x for x in b["paths"] if x) or None, left=b["left_mm"])
    t = r["totals"]
    ctx.row("total", made=t["made_usd"], bought=t["bought_usd"], shipping=t["shipping_usd"], tax=t["tax_usd"],
            total=t["total_usd"], budget=t["budget_usd"], left=t["left_usd"],
            unknown=t["unknown"] or None, over=True if t["over"] else None)
    if "--csv" in argv:
        name = "bom.csv" if not path else f"bom-{path.replace('/', '-')}.csv"
        f = write_csv(ctx.project.out / name, r)
        ctx.row("file", path=str(f.relative_to(ctx.project.dir)), rows=len(r["lines"]))
    return 0
