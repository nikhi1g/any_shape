"""`sim tipping` and `sim fea`, dispatched here by the `sim` command.

    sim tipping [PATH[,PATH...]] [--slope DEG] [--dir DEG] [--force N|fx,fy,fz] [--at x,y,z] [--empty]
                [--support PATH[,PATH...]]
    sim fea PATH --fixed SEL [--fixed SEL] --load LOAD [--load LOAD] [--mesh MM] [--material KEY] [--png]

SEL: bottom top xmin xmax ymin ymax | near:x,y,z[,r] | port:NAME[,r] | plane:z=0 | box:x0,y0,z0,x1,y1,z1 | JSON.
LOAD: force:fx,fy,fz@SEL | torque:mx,my,mz@SEL | pressure:MPA@SEL | gravity[:K] | JSON.
"""
from __future__ import annotations

import json

USAGE_TIP = ("sim tipping [PATH[,PATH...]] [--slope DEG] [--dir DEG] [--force N|fx,fy,fz] [--at x,y,z] [--empty] "
             "[--support PATH[,PATH...]]")
USAGE_FEA = ("sim fea PATH --fixed SEL --load force:0,0,-100@top [--mesh MM] [--material KEY] [--png] "
             "[--converge] | sim fea PATH --modes N [--fixed SEL]")


def _msg(e: Exception) -> str:
    """The message of an error as written: str() of a KeyError quotes it, and stripping quotes eats the
    message's own closing quote."""
    return str(e.args[0]) if e.args else str(e)


def _nums(s: str, n: int | None = None) -> list[float]:
    v = [float(x) for x in s.split(",")]
    if n is not None and len(v) != n:
        raise ValueError(f"expected {n} numbers, got {s!r}")
    return v


def parse_sel(s: str):
    """A face selector from the command line."""
    s = s.strip()
    if s[:1] in "[{":
        return json.loads(s)
    kind, colon, rest = s.partition(":")
    if not colon:
        return s
    if kind == "near":
        v = _nums(rest)
        if len(v) not in (3, 4):
            raise ValueError(f"near needs x,y,z or x,y,z,r, got {rest!r}")
        return {"near": v[:3], **({"r": v[3]} if len(v) == 4 else {})}
    if kind == "port":
        name, _, r = rest.partition(",")
        return {"port": name, **({"r": float(r)} if r else {})}
    if kind == "plane":
        return {"plane": rest}
    if kind == "box":
        return {"box": _nums(rest, 6)}
    raise ValueError(f"unknown selector {s!r}")


def parse_load(s: str) -> dict:
    s = s.strip()
    if s[:1] == "{":
        return json.loads(s)
    kind, _, rest = s.partition(":")
    if kind == "gravity":
        return {"gravity": float(rest) if rest else 1.0}
    val, at, sel = rest.partition("@")
    if not at:
        raise ValueError(f"load {s!r} needs @SELECTOR")
    if kind == "force":
        v = _nums(val)
        if len(v) != 3:
            raise ValueError("force needs fx,fy,fz")
        return {"force": v, "on": parse_sel(sel)}
    if kind == "torque":
        v = _nums(val)
        if len(v) != 3:
            raise ValueError("torque needs mx,my,mz in N*mm")
        return {"torque": v, "on": parse_sel(sel)}
    if kind == "pressure":
        return {"pressure": float(val), "on": parse_sel(sel)}
    raise ValueError(f"unknown load {s!r}")


def _opts(argv: list[str], multi=("--fixed", "--load"), flags=("--png", "--converge", "--empty")) -> tuple[list, dict]:
    pos, kw = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in flags:
            kw[a] = True
        elif a.startswith("--"):
            k, eq, v = a.partition("=")
            if not eq:
                if i + 1 >= len(argv):
                    raise ValueError(f"{a} needs a value")
                i += 1
                v = argv[i]
            if k in multi:
                kw.setdefault(k, []).append(v)
            else:
                kw[k] = v
        else:
            pos.append(a)
        i += 1
    return pos, kw


def run_tipping(argv, ctx) -> int:
    from .statics import tipping
    if {"--help", "-h"} & set(argv):
        ctx.text(USAGE_TIP)
        return 0
    try:
        pos, kw = _opts(list(argv))
        force = kw.get("--force")
        if force is not None:
            force = float(force) if "," not in force else _nums(force, 3)
        at = _nums(kw["--at"], 3) if "--at" in kw else None
        slope = float(kw.get("--slope", 0.0))
        sdir = float(kw["--dir"]) if "--dir" in kw else None
    except ValueError as e:
        return ctx.fail("usage", str(e), USAGE_TIP, 2)
    design = ctx.design()
    try:
        if pos:  # one node, or several standing together
            groups = [pos[0] if "," not in pos[0] else pos[0].split(",")]
        else:  # separate machines (a drone and its ground station) each stand on their own, as in check
            from .statics import bodies
            groups = [g if len(g) > 1 else g[0] for g in bodies(design)]
        empty = bool(kw.get("--empty"))  # without the reference objects riding on it
        sup = kw.get("--support")
        sup = sup.split(",") if sup and "," in sup else sup
        rows = [(g, tipping(design, slope_deg=slope, force=force, at=at, path=g, slope_dir=sdir, payload=not empty,
                            support=sup)) for g in groups]
    except (ValueError, KeyError) as e:
        return ctx.fail("sim.tipping", _msg(e), "name an assembly or part with geometry")
    for g, r in rows:
        ctx.row("tipping", path=(g if isinstance(g, str) else ",".join(g)) if len(rows) > 1 else None,
                stable=r["stable"], margin_mm=r["margin_mm"], critical_slope_deg=r["critical_slope_deg"],
                axis=[c for p in r["axis"] for c in p], com=r["com"], mass_g=r["mass_g"], mass_kind=r["mass_kind"],
                payload=",".join(r["payload"]) if r.get("payload") else None,
                slope_deg=slope or None, force=force, msg=r.get("msg"))
    if rows:
        kinds = {r.get("kind") for _, r in rows}
        ctx.row("source", kind="estimate" if "estimate" in kinds else "computed", valid=rows[0][1].get("valid"))
    return 0


def run_fea(argv, ctx) -> int:
    from . import fea
    if {"--help", "-h"} & set(argv):
        ctx.text(USAGE_FEA + "\nSEL: bottom top xmin xmax ymin ymax | near:x,y,z[,r] | port:NAME[,r] | plane:z=0 | "
                 "box:x0,y0,z0,x1,y1,z1 | JSON; points and boxes are in the design frame, as placed"
                 "\nLOAD: force:fx,fy,fz@SEL (N) | torque:mx,my,mz@SEL (N*mm) | pressure:MPA@SEL | gravity[:K] | JSON")
        return 0
    try:
        pos, kw = _opts(list(argv))
        n_modes = int(kw["--modes"]) if "--modes" in kw else 0
        if not pos or (not n_modes and ("--fixed" not in kw or "--load" not in kw)):
            raise ValueError("needs PATH, --fixed and --load (or --modes N)")
        fixed = [parse_sel(s) for s in kw.get("--fixed", [])]
        fixed = (fixed[0] if len(fixed) == 1 else fixed) or None
        loads = [parse_load(s) for s in kw.get("--load", [])]
        mesh = float(kw["--mesh"]) if "--mesh" in kw else None
    except (ValueError, json.JSONDecodeError) as e:
        return ctx.fail("usage", str(e), USAGE_FEA, 2)
    design = ctx.design()
    want_png = bool(kw.get("--png"))
    hint = "faces: bottom top xmin xmax ymin ymax near:x,y,z[,r] port:NAME[,r] plane:z=0 box:x0,y0,z0,x1,y1,z1"
    try:
        if n_modes:
            r = fea.modes(design, pos[0], fixed, n_modes, mesh, material=kw.get("--material"))
            ctx.row("modes", path=r["path"], freqs_hz=r["freqs_hz"], material=r["material"] or None,
                    rigid_left_out=r["rigid_modes"] or None, tets=r["tets"], mesh_size=r["mesh_size"])
            ctx.row("source", kind=r["kind"], material_kind=r["material_kind"], method=r["method"])
            return 0
        if kw.get("--converge"):
            c = fea.converge(design, pos[0], fixed, loads, material=kw.get("--material"))
            for run in c["runs"]:
                ctx.row("mesh", **run)
            ctx.row("converge", disp_change=c["disp_change"], stress_change=c["stress_change"],
                    converged=c["converged"], stress_converged=c["stress_converged"])
            r = c["best"]
            if want_png:
                r = fea.solve(design, pos[0], fixed, loads, r["mesh_size"], material=kw.get("--material"), fields=True)
        else:
            r = fea.solve(design, pos[0], fixed, loads, mesh, material=kw.get("--material"), fields=want_png)
    except (ValueError, KeyError) as e:
        msg = _msg(e)
        if "material" in msg:
            hint = "pass --material KEY; anyshape lib --kind materials lists them"
        elif "has no mesher" in msg:
            hint = "anyshape calc --list has hand formulas; a checkout with the gmsh package meshes"
        elif "separate bodies" in msg:
            hint = "name one part, or an assembly whose parts touch"
        elif "mm from the part" in msg or "names no face" in msg:
            hint = "points are in the design frame, inside that box; port:NAME[,r] picks a named place"
        return ctx.fail("sim.fea", msg, hint)
    files = []
    proj = design.project
    if proj is not None:
        stem = f"{proj.name}-{pos[0].strip('/').replace('/', '-') or 'root'}-fea"
        d = proj.out / "sim"
        d.mkdir(parents=True, exist_ok=True)
        keep = {k: v for k, v in r.items() if k not in ("mesh", "u", "vm", "vm_nodes", "basis", "u_full")}
        (d / f"{stem}.json").write_text(json.dumps({**keep, "fixed": fixed, "loads": loads}, indent=1))
        files.append(f"out/sim/{stem}.json")
        if want_png:
            from .fea import stress_png
            files.append(str(stress_png(r, d / f"{stem}.png").relative_to(proj.dir)))
    ctx.row("fea", path=r["path"], stress_peak_mpa=r["stress_peak_mpa"], disp_peak_mm=r["disp_peak_mm"],
            safety_factor=r["safety_factor"], sf_across_layers=r.get("safety_factor_layers"), yield_mpa=r["yield_mpa"],
            material=r["material"] or None,
            stress_at=r["stress_at"], tets=r["tets"], mesh_size=r["mesh_size"], per_turn=r["curvature"],
            critical=r.get("critical"))
    for p in r.get("parts", []):  # bonded parts of several materials: each against its own yield
        ctx.row("part", **p)
    for w in r.get("warn", []):
        ctx.row("warn", code="sim.fea", msg=w)
    ctx.row("source", kind=r["kind"], material_kind=r["material_kind"], method=r["method"])
    for f in files:
        ctx.row("file", path=f)
    return 0
