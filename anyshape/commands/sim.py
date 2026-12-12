"""`anyshape sim VERB ...`: kinematics, robot models and dynamics; `tipping` and `fea` are structure."""
from __future__ import annotations

HELP = "simulate: list joints sweep reach ik settle drive run drop edge motors urdf mjcf tipping fea"

USAGE = """sim list                               links: mass, centre of mass, parent joint
sim joints                             movable joints and the degrees of freedom
sim sweep [JOINT ...] [--steps N]      move each joint (all by default) through its range; clashes
sim reach TIP[:PORT] [--samples N]    workspace of a point: farthest and nearest, box
sim ik TIP[:PORT] X,Y,Z                joint values that put the point there (mm, design frame)
sim motors [--factor F] [--slope DEG]  torque each joint needs over its range, each wheel uphill
sim settle [--seconds S] [--slope DEG] [--heading DEG]   stand under gravity, joints holding
sim drive [--seconds S] [--slope DEG] [--heading DEG] [--decel MM_S2]   rated speed, then stop: distance, slip, stop_mm
                                       (heading 0 drives straight uphill, 90 across the slope)
sim run [--seconds S] [--edge MM] [--drop MM] [--slope DEG] [--heading DEG]   the design's controllers drive it
                                       (--edge: the floor is a table that ends MM ahead of the front support)
sim drop [--height MM] [--tilt DEG --axis X,Y,Z]   drop on the floor, flat or on an edge or corner
sim edge                               a downward range sensor sees an edge before the wheels need to stop
sim urdf [--out DIR] | sim mjcf [--out DIR]   robot models with STL meshes, under out/sim/
sim tipping ... | sim fea ...          statics and stress (sim tipping --help)"""

VERB_HELP = {
    "drive": "A driven wheel is a joint=continuous(effort=N*m, velocity=deg/s) whose axis is not vertical.\n"
             "--decel MM_S2: firmware ramps the stop (or setting sim.decel); without it the wheels brake at once.",
    "motors": "Joints with limits run their whole range at their velocity (deg/s or mm/s); wheels climb --slope.",
    "settle": "Joints with an effort hold their built pose; references resting on the machine ride as payload.",
    "run": "A controller is @controller(assembly) above step(t, sense) or step(t, sense, memory) in the design\n"
           "(from anyshape.sim.controller import controller). sense: joints by path {q, qd}; a part with a beam\n"
           "port {range} in mm; a part with a bump port {contact, force}. It returns {joint path: command}: a\n"
           "number is a target (deg/s for a wheel, deg or mm for a joint with limits), {'effort': x} a torque.\n"
           "Rows: run (travel_mm, stopped_s, edge_left_mm, fell, tipped), controller, sensor, joint.\n"
           "It is called every sim.control_s (0.01 s); a range reading is as old as the sensor takes (the\n"
           "part's latency_s, 0.033 s) and a part's range_mm=(lo, hi) is the span it reads. --drop MM (or setting\n"
           "sim.drop_mm) is the fall past the edge, 750 (a table's height, estimate). Exit 1 when it tips or falls.",
    "drop": "--height is the lowest point above the floor; --tilt turns it about --axis through its centre of mass.",
}


def _msg(e: Exception) -> str:
    return str(e.args[0]) if e.args else str(e)


def _role(j: dict, wheels: dict) -> str:
    if j["leader"]:
        return "coupled"
    if j["path"] in wheels:
        return "wheel"
    return "motor" if j["effort"] else "passive"


def _opts(argv: list, spec: dict) -> tuple[list, dict]:
    pos, kw = [], {}
    it = iter(argv)
    for a in it:
        if a.startswith("--"):
            k, eq, v = a[2:].partition("=")
            if k not in spec:
                raise ValueError(f"unknown option --{k}")
            raw = v if eq else next(it)
            try:
                kw[k] = spec[k](raw)
            except ValueError:
                raise ValueError(f"--{k} needs {'a whole number' if spec[k] is int else 'a number'}, not {raw!r}") from None
        else:
            pos.append(a)
    return pos, kw


def _rel(ctx, p) -> str:
    try:
        return str(p.resolve().relative_to(ctx.project.dir))
    except ValueError:
        return str(p)


def run(argv, ctx) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        ctx.text(USAGE)
        return 0 if argv else 2
    verb, rest = argv[0], list(argv[1:])
    if verb not in ("tipping", "fea") and ("--help" in rest or "-h" in rest):
        lines = USAGE.splitlines()
        own = [i for i, x in enumerate(lines) if x.startswith(f"sim {verb} ") or x == f"sim {verb}"
               or f"| sim {verb} " in x]
        if not own:
            return ctx.fail("usage", f"unknown sim verb {verb!r}", "sim --help", 2)
        i = own[0]
        block = [lines[i]] + [x for x in lines[i + 1:i + 3] if x.startswith(" ")][:1]
        ctx.text("\n".join(block + [VERB_HELP[verb]] if verb in VERB_HELP else block))
        return 0
    if verb in ("tipping", "fea"):
        from ..sim import struct_cli
        return (struct_cli.run_tipping if verb == "tipping" else struct_cli.run_fea)(rest, ctx)
    if verb not in ("list", "joints", "sweep", "reach", "ik", "motors", "settle", "drive", "run", "drop", "edge", "urdf", "mjcf"):
        return ctx.fail("usage", f"unknown sim verb {verb!r}", "sim --help", 2)
    spec = {"steps": int, "seconds": float, "slope": float, "height": float, "out": str, "samples": int,
            "factor": float, "heading": float, "tilt": float, "axis": str, "decel": float, "edge": float, "drop": float}
    try:
        pos, kw = _opts(rest, spec)
    except (ValueError, StopIteration) as e:
        return ctx.fail("usage", str(e) or "an option needs a value", "sim --help", 2)
    design = ctx.design()
    from ..sim import kinematics as kin

    if verb == "list":
        frames = kin.link_frames(design)
        for name, link in kin.structure(design).links.items():
            m = kin.link_mass(design, link, frames[name])
            com = frames[name][:3, :3] @ m["com"] + frames[name][:3, 3]
            parts = sum(1 for p in link.leaves if design.node(p).shape_key is not None)
            ctx.row("link", name=name, parent=link.parent, joint=link.joint, parts=parts,
                    refs=len(link.refs) or None, mass_g=round(m["mass_g"], 1), mass_kind=m["kind"],
                    unknown=m["unknown"] or None,
                    com=[round(float(c), 1) for c in com])
        ctx.row("dof", n=kin.dof(design))
        return 0
    if verb == "joints":
        from ..sim.dynamics import drive_plan
        wheels = drive_plan(design)[1]
        for j in kin.joints(design):
            u = j["unit"]
            row = {k: v for k, v in j.items() if k not in ("link", "effort", "velocity", "unit")}
            row["unit"] = u
            row["effort_n" if u == "mm" else "effort_nm"] = j["effort"]
            row[f"velocity_{u}_s"] = j["velocity"]
            ctx.row("joint", **row, drive=_role(j, wheels))
        ctx.row("dof", n=kin.dof(design))
        return 0
    if verb == "sweep":
        found = []
        if not pos and not kin.structure(design).joints:
            ctx.row("info", code="sim.sweep", msg="no movable joint to sweep")
            return 0
        try:
            k = kin.structure(design)
            for jp in [e for p in pos for e in k.elements.get(p.strip("/"), [p])] or list(k.joints):
                found += kin.sweep(design, jp, steps=kw.get("steps", 24))
        except KeyError as e:
            return ctx.fail("sim.no_joint", _msg(e), "sim joints lists them")
        for f in found:
            ctx.row(f.severity, **{k: v for k, v in f.to_dict().items() if k != "severity"})
        return 1 if any(f.severity == "error" for f in found) else 0
    if verb in ("reach", "ik"):
        need = 1 if verb == "reach" else 2
        if len(pos) < need:
            return ctx.fail("usage", f"{verb} needs " + ("a tip" if need == 1 else "a tip and X,Y,Z"), "sim --help", 2)
        try:
            if verb == "reach":
                ctx.row("reach", tip=pos[0], **kin.reach(design, pos[0], samples=max(1, kw.get("samples", 2000))))
                return 0
            target = [float(x) for x in pos[1].split(",")]
            if len(target) != 3:
                raise ValueError("the target is X,Y,Z in mm")
            r = kin.ik(design, pos[0], target)
        except (KeyError, ValueError) as e:
            return ctx.fail(f"sim.{verb}", _msg(e), "a tip is a node path, or PATH:PORT")
        values = r.pop("values")
        ctx.row("ik", tip=pos[0], target=target, **r)
        k = kin.structure(design)
        poses = []
        for node, els in k.elements.items():  # one pose per node: a ball joint's three values together
            if any(e in values for e in els):
                vs = [values.get(e, k.joints[e].value) for e in els]
                ctx.row("pose", path=node, value=vs[0] if len(vs) == 1 else ",".join(f"{v:g}" for v in vs))
                poses.append(f"{node}={','.join(f'{v:g}' for v in vs)}")
        if poses and r["reached"]:  # ik only answers; the pose is the project's, set by `pose`
            ctx.row("next", cmd="anyshape pose " + " ".join(poses))
        return 0 if r["reached"] else 1
    if verb in ("urdf", "mjcf"):
        from ..sim import mjcf, urdf
        mod = urdf if verb == "urdf" else mjcf
        out = kw.get("out") or (ctx.project.out / "sim")
        try:
            path = mod.export(design, out)
        except ValueError as e:
            return ctx.fail(f"sim.{verb}", _msg(e), "sim list shows the links; a towed reference's hitch names its ports")
        ctx.row(verb, file=_rel(ctx, path), links=len(kin.structure(design).links), dof=kin.dof(design))
        return 0
    from ..sim import dynamics
    try:
        if verb == "settle":
            r = dynamics.rollout(design, seconds=kw.get("seconds", 2.0), slope_deg=kw.get("slope", 0.0),
                                 heading_deg=kw.get("heading", 0.0), controllers=False)
            joints = r.pop("joints")
            ctx.row("settle", **r)
            for p, row in joints.items():
                ctx.row("joint", path=p, **row)
        elif verb == "run":
            from ..sim import controller
            found = controller.describe(design)
            if not found:
                return ctx.fail("sim.run", "the design has no controller",
                                "in the design: from anyshape.sim.controller import controller, then "
                                "@controller(my_assembly) above def step(t, sense): return {joint_path: command}")
            if kw.get("seconds", 3.0) <= 0 or kw.get("edge", 1.0) < 0 or kw.get("drop", 1.0) <= 0:
                return ctx.fail("usage", "--seconds and --drop are above 0, --edge is 0 or more", "sim run --seconds 3 --edge 300", 2)
            r = dynamics.rollout(design, seconds=kw.get("seconds", 3.0), slope_deg=kw.get("slope", 0.0),
                                 heading_deg=kw.get("heading", 0.0), edge_mm=kw.get("edge"), drop_mm=kw.get("drop"))
            joints, sensors, ran = r.pop("joints"), r.pop("sensors"), r.pop("controllers")
            ctx.row("run", **r)
            for c, d in zip(ran, found):
                ctx.row("controller", path=c["path"] or "/", name=c["name"], calls=c["calls"], doc=d["doc"] or None)
            for p, row in sensors.items():
                ctx.row("sensor", path=p, **row, unit="mm" if row["kind"] == "range" else "N")
            for p, row in joints.items():
                ctx.row("joint", path=p, **row)
            return 1 if r.get("tipped") or r.get("fell") or r.get("unstable") else 0
        elif verb == "drive":
            for p, s in dynamics.drive_plan(design)[1].items():  # a speed given in rad/s by habit reads as deg/s
                j = kin.structure(design).joints[p]
                v = abs(float(j.velocity or 0)) * 3.14159265 / 180 * kin.radius(design, p)
                if j.velocity and v < 50.0:
                    ctx.row("warn", code="sim.slow", path=p, msg=f"rolls at {v:.0f} mm/s at its rated {j.velocity:g} deg/s",
                            hint="velocity is in deg/s: 1 rad/s is 57.3 deg/s, 60 rpm is 360 deg/s")
            r = dynamics.drive(design, seconds=kw.get("seconds", 3.0), slope_deg=kw.get("slope", 0.0),
                               heading_deg=kw.get("heading", 0.0), decel=kw.get("decel"))
            wheels = r.pop("wheels")
            ctx.row("drive", **r)
            for p, row in wheels.items():
                ctx.row("wheel", path=p, **row)
        elif verb == "edge":
            found = dynamics.edge(design)
            if not found:
                ctx.row("info", code="sim.edge", msg="no driven wheel with a range sensor looking down (a beam port)")
            for f in found:
                ctx.row(f.severity, **{k: v for k, v in f.to_dict().items() if k != "severity"})
            return 0
        elif verb == "motors":
            r = dynamics.size_motors(design, factor=kw.get("factor", 1.5), slope_deg=kw.get("slope"))
            rows = r.pop("joints")
            ctx.row("motors", **r)
            for p, row in rows.items():
                ctx.row("joint", path=p, **row)
            return 0 if all(x["ok"] for x in rows.values()) else 1
        else:
            axis = [float(x) for x in kw.get("axis", "1,0,0").split(",")]
            if len(axis) != 3 or not any(axis):
                return ctx.fail("usage", f"--axis {kw.get('axis')} is not a direction", "--axis X,Y,Z, e.g. 1,0,0", 2)
            if kw.get("height", 500.0) < 0:
                return ctx.fail("usage", "--height is above the floor: 0 or more", "--height 500", 2)
            r = dynamics.drop(design, height_mm=kw.get("height", 500.0), tilt_deg=kw.get("tilt", 0.0), axis=axis)
            ctx.row("drop", **r)
    except ValueError as e:
        return ctx.fail(f"sim.{verb}", str(e), "sim joints shows what moves and what is driven")
    return 1 if r.get("tipped") else 0
