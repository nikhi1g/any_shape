"""`lib [QUERY] [--list] [--kind parts|refs|features|materials|processes]`: the library, searched.

A QUERY that is a key shows that entry; `--list` always gives the list rows (part, ref)."""
from __future__ import annotations

HELP = "bought parts, real-world references, materials, processes and feature helpers: lib [QUERY] [--kind K]"

KINDS = ("parts", "refs", "features", "materials", "processes")


def _num(v: float) -> str:
    return f"{round(v, 1) + 0.0:g}"


def _axis(loc) -> str:
    """The port's Z axis as +X..-Z when it is one of them, else x,y,z rounded."""
    from build123d import Plane
    z = Plane(loc).z_dir
    v = (z.X, z.Y, z.Z)
    for i, n in enumerate("XYZ"):
        if abs(abs(v[i]) - 1) < 1e-6:
            return ("+" if v[i] > 0 else "-") + n
    return ",".join(_num(c) for c in v)


def _geometry(ctx, d, p) -> None:
    """bbox and ports of the model at the entry's size: what an agent needs to place it without a build."""
    out = d.fn(**d.resolve(p))
    shape, ports = out if isinstance(out, tuple) else (out, {})
    bb = shape.bounding_box()
    r = lambda v: round(v, 1) + 0.0  # noqa: E731 -- a list prints as x,y,z and stays numbers under --json
    ctx.row("bbox", min=[r(c) for c in (bb.min.X, bb.min.Y, bb.min.Z)], max=[r(c) for c in (bb.max.X, bb.max.Y, bb.max.Z)])
    row = {}
    for name, loc in ports.items():
        pos = loc.position
        a = _axis(loc)
        row[name] = ",".join(_num(c) for c in (pos.X, pos.Y, pos.Z)) + ("" if a == "+Z" else ">" + a)
    if row:
        ctx.row("ports", **row)


def _price(ctx, key: str) -> None:
    try:  # ponytail: bom's offer library read directly; offers_for() needs a design. Upgrade: a bom key lookup.
        from ..bom import offers
        o = offers.best(offers.lib_offers(key), 1)
    except Exception:  # noqa: BLE001 -- bom missing or broken: the entry still shows
        return
    if not o:
        return ctx.row("price", usd="none")
    ctx.row("price", usd=o["price"], pack=o.get("pack") if (o.get("pack") or 1) > 1 else None,
            supplier=o.get("supplier"), date=o.get("date"))


def _param(ctx, q, value) -> None:
    ctx.row("param", name=q.name, value=value, unit=q.unit or None, lo=q.lo, hi=q.hi,
            choices=list(q.choices) if q.choices else None)


def _model(ctx, d) -> int:
    """A library model named directly, as `buy("propeller", dia_in=10)` does: its doc, size and knobs."""
    ctx.row("model", name=f"{'refs' if d.kind == 'reference' else 'parts'}:{d.name}",
            use="ref" if d.kind == "reference" else "buy", doc=d.doc.split("\n")[0])
    _geometry(ctx, d, {})
    for q in d.params:
        _param(ctx, q, q.default)
    return 0


def _entry(ctx, key: str) -> int:
    from ..lib import catalog
    e = catalog.lookup(key)
    ref = e["category"] == "reference"
    d, p, meta = catalog.resolve("reference" if ref else "bought", e["key"])
    ctx.row("entry", key=e["key"], name=e["name"], category=e["category"], model=e["model"], use="ref" if ref else "buy",
            mass_g=meta.get("mass_g"), mass_kind=meta.get("mass_kind"), mass_src=meta.get("mass_src"),
            role=meta.get("role"), i_max_a=meta.get("i_max_a"), note=meta.get("note"))
    if e.get("drive"):
        ctx.row("drive", **e["drive"])
    if not ref:
        _price(ctx, e["key"])
    _geometry(ctx, d, p)
    envelope = e["model"] in ("parts:box", "parts:cylinder", "parts:envelope")  # its size is the bbox above
    for q in d.params:  # a choice the entry fixes (a board's code) is not a knob: its list is noise
        if envelope or (q.choices and q.name in e["params"]):
            continue
        _param(ctx, q, e["params"].get(q.name, q.default))
    for name, pin in meta.get("pins", {}).items():
        ctx.row("pin", name=name, **{k: v for k, v in pin.items() if k != "source"})
    if e.get("cad"):
        ctx.row("cad", url=e["cad"]["url"])
    for c in e.get("checked", []):
        ctx.row("checked", **c)
    if e.get("aliases"):
        ctx.row("aliases", names=e["aliases"])
    return 0


def _listing(kind: str, words: list[str]) -> list[tuple[str, dict]]:
    """Rows of materials, processes or feature helpers matching every word (all of them with none)."""
    from ..lib import features, materials, processes
    hit = lambda text: all(w.lower() in text.lower() for w in words)  # noqa: E731
    if kind == "materials":
        return [("material", dict(key=m["key"], name=m["name"], density=m["density_g_cm3"], E_mpa=m["modulus_mpa"],
                                  yield_mpa=m["yield_mpa"], usd_kg=m["price_usd_kg"], processes=m["processes"]))
                for m in materials.all() if hit(m["key"] + " " + m["name"])]
    if kind == "processes":
        return [("process", dict(key=p["key"], name=p["name"], tol_mm=p["tolerance_mm"], wall_mm=p["min_wall_mm"],
                                 max_mm=p["max_size_mm"], files=p["files"], materials=p["materials"] or None))
                for p in processes.all() if hit(p["key"] + " " + p["name"])]
    import inspect
    rows = []
    for name in features.__all__:
        fn = getattr(features, name)
        doc = (inspect.getdoc(fn) or "").split("\n")[0]
        if hit(name + " " + doc):
            rows.append(("feature", dict(name=name, args=str(inspect.signature(fn)), doc=doc)))
    return rows


def run(argv, ctx) -> int:
    from ..lib import catalog, features, materials, processes
    kind, words, listing = None, [], False
    it = iter(argv)
    for a in it:
        if a == "--list":  # always the list rows, even for an exact key (the window's search reads these)
            listing = True
        elif a == "--kind":
            kind = next(it, None)
            if kind not in KINDS:
                return ctx.fail("usage", f"--kind takes one of {', '.join(KINDS)}", "lib --kind parts QUERY", 2)
        elif a.startswith("--kind="):
            kind = a.split("=", 1)[1]
            if kind not in KINDS:
                return ctx.fail("usage", f"--kind takes one of {', '.join(KINDS)}", "lib --kind parts QUERY", 2)
        elif a.startswith("-"):
            return ctx.fail("usage", f"unknown option {a}", "lib [QUERY] [--list] [--kind parts|refs|features|materials|processes]", 2)
        else:
            words.append(a)
    q = " ".join(words)

    if kind in ("materials", "processes", "features"):
        if kind == "features":
            ctx.row("module", name="anyshape.lib.features", use="from anyshape.lib.features import NAME")
        for head, kv in _listing(kind, words):
            ctx.row(head, **kv)
        return 0

    if q and kind is None and not listing:
        try:
            catalog.lookup(q)
            return _entry(ctx, q)
        except KeyError:
            pass
        try:
            d = catalog.definition(q)
        except KeyError:
            d = None
        if d is not None:
            _model(ctx, d)
            rows = catalog.search(q, limit=40)
            for r in rows:
                ctx.row("part" if r["category"] != "reference" else "ref", key=r["key"], name=r["name"],
                        category=r["category"], mass_g=r["mass_g"], pins=len(r["pins"]) if r["pins"] else None)  # names: lib KEY
            return 0
    if q.lower() in ("list", "all", "categories") and kind is None:  # what people type for the bare listing
        q, words = "", []
    if not q and kind is None:
        counts: dict = {}
        for k in catalog.keys():
            c = catalog.lookup(k)["category"]
            counts[c] = counts.get(c, 0) + 1
        for c, n in sorted(counts.items()):
            ctx.row("category", name=c, entries=n)
        ctx.row("also", materials=len(materials.all()), processes=len(processes.all()), features=len(features.__all__))
        return 0
    rows = catalog.search(q, limit=500)
    if kind == "refs":
        rows = [r for r in rows if r["category"] == "reference"]
    elif kind == "parts":
        rows = [r for r in rows if r["category"] != "reference"]
    if not rows and kind is None:  # a query the catalog does not know may name a material, a process or a feature
        hits = [r for k in ("materials", "processes", "features") for r in _listing(k, words)]
        for head, kv in hits:
            ctx.row(head, **kv)
        if hits:
            return 0
    if not rows:
        return ctx.fail("lib.none", f"nothing matches {q!r}", "fewer words (`anyshape lib` alone lists the categories); "
                        "or a stand-in: buy(KEY, size=(x, y, z), mass_g=M) for an item to buy, ref(KEY, size=(x, y, z)) "
                        "for one the user has")
    for r in rows[:40]:
        ctx.row("part" if r["category"] != "reference" else "ref", key=r["key"], name=r["name"], category=r["category"],
                mass_g=r["mass_g"], pins=len(r["pins"]) if r["pins"] else None)  # names: lib KEY
    if len(rows) > 40:
        ctx.row("more", shown=40, total=len(rows), hint="add words to narrow")
    return 0
