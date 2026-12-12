"""`anyshape make [PATH] [--no-files] [--links] [--hobby|--service] [--units N] [--package]`: how to get each
made part made; `--package` writes out/orders/, a folder per way of making, ready to hand over."""
from __future__ import annotations

HELP = "how to get each made part made: process and why, estimate, alternatives, files, services"


def run(argv: list[str], ctx) -> int:
    usage = "anyshape make [PATH] [--no-files] [--links] [--hobby|--service] [--units N] [--package]"
    argv = list(argv)
    units = None
    if "--units" in argv:
        i = argv.index("--units")
        try:
            units = int(argv[i + 1])
        except (IndexError, ValueError):
            units = 0
        if units < 1:
            return ctx.fail("usage", "--units takes a whole number of at least 1", usage, status=2)
        del argv[i:i + 2]
    flags = {a for a in argv if a.startswith("--")}
    bad = flags - {"--no-files", "--links", "--hobby", "--service", "--package"}
    args = [a for a in argv if not a.startswith("--")]
    if bad or len(args) > 1:
        return ctx.fail("usage", f"unknown argument {(sorted(bad) or args[1:])[0]}", usage, status=2)
    if {"--package", "--no-files"} <= flags:
        return ctx.fail("usage", "--package writes the files; it does not go with --no-files", usage, status=2)
    from . import design as get_design
    d = get_design(ctx)
    if d is None:
        return 1
    path = args[0].strip("/") if args else ""
    try:
        d.node(path)
    except KeyError as e:
        return ctx.fail("no_node", e.args[0] if e.args else str(e), hint="anyshape tree", status=2)
    from ..fab.plan import curve, finishes, make_plan, orders
    rates = "hobby" if "--hobby" in flags else "service" if "--service" in flags else None
    chosen = ctx.project.setting("fab.rate_set", None)
    if rates is None and chosen not in (None, "hobby", "service"):
        return ctx.fail("settings", f"settings.fab.rate_set is {chosen!r}; it is hobby or service",
                        hint="anyshape project settings.fab.rate_set=hobby", status=2)
    plan = make_plan(d, path, write="--no-files" not in flags, rates=rates, units=units)
    if not plan:
        ctx.row("make", parts=0, msg="no made parts here")
        return 0
    links = "--links" in flags or ctx.json
    total = 0.0
    bad_parts = 0
    seen = set()
    for p in plan:
        if p["process"] is None:
            ctx.row("make", path=p["path"] or "/", process=None, why=p["why"])
            bad_parts += 1
            continue
        total += p["cost_usd"] * p["qty"]
        bad_parts += bool(p["errors"])
        alts = [a for a in p["alternatives"] if "cost_usd" in a]
        # One part: each alternative on its own row. Many: one field, process and unit price,
        # `!` marking an alternative whose checks fail.
        short = None if len(plan) == 1 else (
            {a["process"]: a["cost_usd"] for a in alts} if ctx.json else
            [f"{a['process']}:{a['cost_usd']:g}{'!' if a['errors'] else ''}" for a in alts]) or None
        ctx.row("make", path=p["path"] or "/", qty=p["qty"] if p["qty"] > 1 else None,
                also=p.get("paths", [])[1:] or None, material=p["material"],
                process=p["process"], usd=p["cost_usd"], h=p["time_h"], why=p["why"],
                errors=p["errors"] or None, warns=p["warns"] or None, alt=short)
        for a in alts if len(plan) == 1 else ():
            ctx.row("alt", path=p["path"] or "/", process=a["process"], usd=a["cost_usd"], h=a["time_h"],
                    errors=a["errors"] or None, warns=a["warns"] or None)
        for f in p["files"] if "--no-files" not in flags else ():
            ctx.row("file", path=p["path"] or "/", file=f["file"], missing=None if f["exists"] else True)
        for c in p.get("cure") or ():
            ctx.row("cure", path=p["path"] or "/", note=c)
        w = p.get("outsource") if "--links" in flags and p.get("maker") else p
        if w and w.get("local") and (links or p["process"] not in seen):
            for s in w["services"]:
                ctx.row("service", process=p["process"], name=s["name"], url=s["url"])
            ctx.row("local", process=p["process"], url=w["local"]["url"])
        seen.add(p["process"])
    for o in orders(d, plan):
        if o["add_usd"] > 0:  # below the service's minimum order: billed at the minimum
            total += o["add_usd"]
            ctx.row("order", process=o["process"], usd=o["usd"], min_usd=o["min_usd"], add_usd=o["add_usd"])
    for f in finishes(d, plan):  # finishing the parts name: a lot charge per finish, then each part's area
        total += f["usd"] or 0.0
        ctx.row("finish", path=f["path"], finish=f["finish"], qty=f["qty"] if f["qty"] > 1 else None,
                dm2=f.get("area_dm2"), usd=f["usd"], kind=f["kind"], source=f["source"], note=f.get("note"))
    priced = [p for p in plan if p["process"]]  # one rate set per plan: said once, here
    ctx.row("total", parts=sum(p["qty"] for p in plan), distinct=len(plan), usd=round(total, 2), kind="estimate",
            rates=priced[0]["rates"] if priced else None, by=priced[0].get("maker") if priced else None,
            failing=bad_parts or None)
    try:  # one copy of the design when 1, 10 or 100 are made: setups and minimums shared
        c = curve(d, plan)
        if len({r["usd_each"] for r in c}) > 1:  # flat (own machines) says nothing new
            ctx.row("per_unit", units=[r["units"] for r in c], usd=[r["usd_each"] for r in c], kind="estimate")
    except Exception as e:
        ctx.row("per_unit", error=f"{type(e).__name__}: {e}")
    if "--package" in flags:
        from ..fab.orders import package
        pkg = package(d, plan, path)
        for f in pkg["folders"]:
            takes = ([s["name"] for s in f["services"]] if "services" in f else
                     [c["supplier"] for c in f["carts"] if c["supplier"]])
            ctx.row("orders", folder=f["folder"] + "/", parts=f["parts"], qty=f["qty"], usd=f["usd"],
                    lead=f.get("lead"), service_usd=f.get("service_usd"), service_lead=f.get("service_lead"),
                    takes=takes, missing=f.get("missing") or None, kind="estimate")
        ctx.row("file", path=str((pkg["dir"] / "index.html").relative_to(ctx.project.dir)))
    return 1 if bad_parts else 0
