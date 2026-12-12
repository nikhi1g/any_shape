"""Default --step --stl. Identical parts are written once. One row per format, every file with
--files (always for a part and for DXF); out/manifest.json lists them all. Files the manifest says
are current are kept; --force rewrites them, and writes an STL or 3MF whose mesh would not print
(open, crossing itself, more bodies than shells=N), otherwise refused. --dxf cuts plates and flattens bent sheet; --face N
draws one planar face. --refs adds the real-world objects (a cart, a kerb) to show the fit; they
are never made. --config NAME (repeatable) or --configs writes saved configs instead of the
current design, each to out/configs/NAME/. --nest WxH packs every laser and sheet part, as many as
the design uses times settings.fab.units, on W x H mm sheets (--gap G mm between parts and from
the edge, default the laser rates' sheet_margin_mm), one stock (material and thickness) at a time:
one DXF per sheet in out/nest/ with true outlines and holes on CUT, bend lines on BEND_UP and
BEND_DOWN, each piece's name on LABEL; it prints the sheets used and the used fraction, and keeps
the sheet count for the laser cost in out/nest/nest.json. STEP is AP214; after
`project settings.export.step_schema=ap242` it is AP242 and carries each hole's diameter and
tolerance."""
from __future__ import annotations

HELP = "write STEP, IGES, BREP, STL, 3MF, GLB and DXF files of a node, with out/manifest.json"
USAGE = ("export [PATH ...] [--step --iges --brep --stl --3mf --gltf --dxf --all] [--face N] [--out DIR] [--force]"
         " [--refs] [--config NAME | --configs] [--files] [--nest WxH [--gap G]]")


def run(argv: list, ctx) -> int:
    from ..export import ALL, ALIASES, config_names, export, export_configs, formats_of, message

    paths, fmts, face, out, force, kinds, every = [], [], None, None, False, ("made", "bought"), False
    configs: list | None = None
    nest, gap = None, None
    it = iter(argv)
    for a in it:
        if a in ("-h", "--help"):
            ctx.text(USAGE + "\n" + __doc__.strip())
            return 0
        if a == "--force":
            force = True
        elif a == "--files":
            every = True
        elif a == "--refs":
            kinds = ("made", "bought", "reference")
        elif a == "--face":
            try:
                face = int(next(it))
            except (StopIteration, ValueError):
                return ctx.fail("usage", "--face needs a face number", hint="export PATH --dxf --face 3", status=2)
        elif a == "--out":
            out = next(it, None)
            if out is None:
                return ctx.fail("usage", "--out needs a folder", status=2)
        elif a == "--config":
            name = next(it, None)
            if name is None:
                return ctx.fail("usage", "--config needs a name", hint="anyshape config list", status=2)
            configs = [*(configs or []), name]
        elif a in ("--nest", "--gap"):
            v = next(it, None)
            try:
                if a == "--nest":
                    from ..export.nest import size_of
                    nest = size_of(v or "")
                else:
                    gap = float(v)
                    if gap < 0:
                        raise ValueError
            except (TypeError, ValueError) as e:
                msg = str(e) if a == "--nest" else f"--gap needs a distance in mm, 0 or more, not {v!r}"
                return ctx.fail("usage", msg, hint="export --nest 1220x2440 --gap 5", status=2)
        elif a == "--configs":
            configs = [*(configs or []), "*"]
        elif a.startswith("--") and (a[2:] in ALL or a[2:] in ALIASES or a[2:] == "all"):
            fmts.append(a[2:])
        elif a.startswith("-"):
            return ctx.fail("usage", f"unknown option {a}", hint=f"formats: --{' --'.join(ALL)} --all", status=2)
        else:
            paths.append(a.strip("/"))
    paths = list(dict.fromkeys(paths)) or [""]
    if gap is not None and nest is None:
        return ctx.fail("usage", "--gap goes with --nest", hint="export --nest 1220x2440 --gap 5", status=2)
    if nest is not None:
        if configs is not None:
            return ctx.fail("usage", "--nest nests the current design, not saved configs", status=2)
        if len(paths) > 1:
            return ctx.fail("usage", "--nest takes one PATH, or none for the whole design",
                            hint="export --nest 1220x2440", status=2)
        status = _nest(ctx, paths, nest, gap)
        if status or not fmts:
            return status
    if face is not None and "dxf" not in fmts:
        fmts.append("dxf")
    if face is not None and len(paths) > 1:
        return ctx.fail("usage", "--face draws a face of one part", hint="export PATH --face N", status=2)
    try:
        fmts = formats_of(fmts or ("step", "stl"))
        design = ctx.design()
        for path in paths if configs is None else ():
            design.node(path)
    except (KeyError, ValueError) as e:
        return ctx.fail("export", message(e), status=2)
    if configs is not None:
        saved = config_names(design)
        configs = list(dict.fromkeys(saved if "*" in configs else configs))
        unknown = [c for c in configs if c not in saved]
        if unknown or not configs:
            return ctx.fail("export", f"no config {unknown[0]!r}" if unknown else "no saved configs",
                            hint=f"configs: {', '.join(saved)}" if saved else "anyshape config save NAME", status=2)
    if out is not None:  # relative to the project, wherever the command runs (the daemon's cwd is not yours)
        from pathlib import Path
        out = Path(out) if Path(out).is_absolute() else ctx.project.dir / out
    import time
    t0 = time.perf_counter()
    rows: list = []
    for path in paths:
        try:
            if configs is None:
                rows += export(design, path, fmts, out, face=face, force=force, kinds=kinds)
            else:
                rows += export_configs(design, configs, path, fmts, out, face=face, force=force, kinds=kinds)
        except ValueError as e:
            if len(paths) == 1:
                return ctx.fail("export", str(e), status=2)
            rows.append({"path": path, "format": ",".join(fmts), "error": str(e)})
    import os

    part: dict = {}

    def leaf(config: str | None) -> bool:
        """The export was of parts named (every file it wrote is one of theirs): a few files, list them."""
        if config not in part:
            part[config] = all(x["path"] in paths for x in rows if x.get("config") == config and "file" in x)
        return part[config]

    groups: dict = {}
    failed = 0
    for r in rows:
        if "error" in r:
            failed += 1
            where = f"{r['config']}: " if r.get("config") else ""
            ctx.fail("export", f"{where}{r['path'] or '(root)'} {r['format']}: {r['error']}")
        elif "skipped" in r:
            ctx.row("skip", config=r.get("config"), path=r["path"] or "/", format=r["format"], why=r["skipped"])
        elif every or r["format"] == "dxf" or leaf(r.get("config")):
            ctx.row("file", config=r.get("config"), path=r["path"] or "/", format=r["format"], file=r["file"],
                    bytes=r["bytes"], shared=len(r["paths"]) if "paths" in r else None, t=r.get("thickness_mm"),
                    bends=r.get("bends"), k=r.get("k_factor"), secondary=r.get("secondary"), parts=r.get("parts"),
                    instances=r.get("instances"), sizes=r.get("sizes") or None, cached=True if r.get("cached") else None)
        else:
            groups.setdefault((r.get("config"), r["format"]), []).append(r)
    for (config, fmt), rs in groups.items():
        top = next((r for r in rs if r.get("assembly")), None)
        ctx.row("files", config=config, format=fmt, dir=os.path.dirname(rs[0]["file"]), n=len(rs),
                bytes=sum(r["bytes"] for r in rs), cached=sum(1 for r in rs if r.get("cached")) or None,
                assembly=top["file"] if top else None,
                sizes=(top.get("sizes") if top else sum(r.get("sizes") or 0 for r in rs)) or None)
    files = [r for r in rows if "file" in r]
    ctx.row("export", files=len(files), cached=sum(1 for r in files if r.get("cached")) or None,
            bytes=sum(r["bytes"] for r in files), errors=failed or None, ms=round((time.perf_counter() - t0) * 1000))
    return 1 if failed else 0


def _nest(ctx, paths: list, size: tuple, gap) -> int:
    """`export --nest`: the sheets of the path's laser and sheet parts, one row per sheet and per stock."""
    import os

    from ..export import message
    from ..export.nest import design_nest
    try:
        design = ctx.design()
        rows = design_nest(design, paths[0], size, gap)
    except (KeyError, ValueError) as e:
        return ctx.fail("export", message(e), status=2)
    failed = 0
    for r in rows:
        r = dict(r)
        head = r.pop("_", None)
        if head is None:
            failed += "error" in r
            if "error" in r:
                ctx.fail("export", f"{r['path']} nest: {r['error']}")
            else:
                ctx.row("skip", path=r["path"], format="nest", why=r["skipped"])
            continue
        for k in ("file", "to"):
            if k in r:
                r[k] = os.path.relpath(r[k], ctx.project.dir)
        ctx.row(head, **r)
    return 1 if failed else 0
