"""`anyshape shape ...`: shapes built by hand from ops (docs/design.md section 9)."""
from __future__ import annotations

from . import record

HELP = "hand-built shapes: new list show ops cp rm set port face | add edit del mv scale sketch | code refine"
USAGE = ("shape new NAME [--material M --process P --color C] | list | show NAME | ops | cp NAME NEW | rm NAME\n"
         "shape add NAME OP k=v ... [--at INDEX] | edit NAME ID k=v ... | del NAME ID | mv NAME ID INDEX\n"
         "shape scale NAME K  every length times K, about the shape's origin\n"
         "shape set NAME material=M process=P color=C hole=true|false | port NAME PORT pos=x,y,z [rot=..] | port NAME PORT --clear\n"
         "shape face NAME [N]  the flat faces, or the sketch plane on face N for plane= of extrude, revolve, emboss\n"
         "shape sketch NAME ID [add WORDS | set N VALUE | del N | infer]  an extrude's hand sketch, solved: its state\n"
         "                             (under-defined, fully defined, conflict), points and numbered constraints;\n"
         "                             add \"distance 0 40\", set 5 45 (a dimension's value), del 5, infer (what the\n"
         "                             drawing means: level, upright, square, joined). shape add ... --infer does it at once\n"
         "shape code NAME\n"
         "shape refine NAME [--apply]  snap holes to metric sizes, round sizes, thicken thin walls, join loose\n"
         "                             bodies, fillet outside edges, chamfer a print's bed edges; --apply writes them")


def _opts(args: list[str], names: tuple) -> tuple[list[str], dict]:
    rest, opts = [], {}
    it = iter(args)
    for a in it:
        if a.startswith("--") and a[2:] in names:
            opts[a[2:]] = next(it, None)
        else:
            rest.append(a)
    return rest, opts


def _op_line(o: dict) -> str:
    """`op a3 extrude plane=XY h=15 profile=[...]`: the same words `shape edit` takes back."""
    import json
    from anyshape.model import quote
    out = ["op", str(o.get("id", "?")), str(o.get("op", "?"))]
    for k, v in o.items():
        if k in ("id", "op"):
            continue
        flat = isinstance(v, list) and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)
        ids = k == "of" and isinstance(v, list) and v and all(isinstance(x, str) and x and "," not in x and
                                                              x[0] not in "[{\"" for x in v)
        if ids:
            out.append(f"of={','.join(v)}")
        else:
            out.append(f"{k}={quote(v) if flat or not isinstance(v, (list, dict)) else json.dumps(v, separators=(',', ':'))}")
    return " ".join(out)


def _index(s: str, key: str = "INDEX") -> int:
    from anyshape.direct.edit import EditError
    try:
        return int(s)
    except (TypeError, ValueError):
        raise EditError(key, "a whole number", s) from None


HINTS = {"NAME": "anyshape shape list", "ID": "anyshape shape show NAME lists the op ids",
         "N": "anyshape shape face NAME lists the flat faces", "PORT": "anyshape shape show NAME"}


def _faces(ctx, body) -> int:
    """One row per flat face of the body, largest first: the N that `shape face NAME N` takes."""
    from anyshape.core.mesh import faces
    from build123d import Face
    rows = []
    for i, w in enumerate(faces(body) if body is not None else []):
        f = Face(w)
        if f.geom_type.name != "PLANE":
            continue
        c, nrm = f.center(), f.normal_at()
        r = lambda v: [round(x, 2) + 0.0 for x in (v.X, v.Y, v.Z)]  # noqa: E731
        rows.append((f.area, i, r(c), r(nrm)))
    rows.sort(key=lambda x: -x[0])
    for area, i, c, nrm in rows[:FACES_MAX]:
        ctx.row("face", n=i, center=c, normal=nrm, area_mm2=round(area, 1))
    if len(rows) > FACES_MAX:
        ctx.row("more", faces=len(rows) - FACES_MAX, hint="the largest are listed; pick one in the window for the rest")
    return 0


FACES_MAX = 30


def _report(ctx, project, name: str) -> int:
    """Build the shape and say what it is now: one row, then a finding per failed op."""
    from anyshape.direct import edit, ops
    findings: list = []
    body = ops.build(edit.whole(project, name)["ops"], project.dir, findings)
    kv = {"name": name, "ops": len(project.data["shapes"][name]["ops"])}
    if body is not None:
        from anyshape.core.measure import shape_props
        m = shape_props(body)
        kv.update(volume_mm3=round(m["volume_mm3"], 1), size=[round(x, 2) for x in m["size"] or (0, 0, 0)])
    ctx.row("shape", **kv)
    for f in findings:
        ctx.row(f.severity, code=f.code, path=f"shape:{name}", msg=f.msg.splitlines()[0][:200], hint=f.hint)
    return 1 if any(f.severity == "error" for f in findings) else 0


def _sketch(ctx, p, name: str, op_id: str, args: list[str]) -> int:
    """The hand sketch of one extrude, solved by this process: read it, or change its constraints
    (one undo step each) and build. The window draws from these rows, so both stay one model."""
    from anyshape.direct import edit, ops, sketch_solve as ss
    spec = edit.get(p, name)
    o = next((x for x in spec["ops"] if x.get("id") == op_id), None)
    if o is None:
        raise edit.EditError("ID", f"an op of {name}", op_id)
    if "points" not in o:
        raise edit.EditError("ID", f"an extrude drawn as points; {op_id} is a {o.get('op')}"
                             + (" with a profile" if "profile" in o else ""), op_id)
    try:
        pts, lns, cons = ss.clean(o["points"], o.get("lines"), o.get("constraints"))
        was = len(cons)
        if args[:1] == ["add"] and len(args) > 1:
            have = [ss.words(c) for c in cons]
            cons = ss.clean(pts, lns, have + [w for w in " ".join(args[1:]).split(",") if w.strip()])[2]
            dup = next((w for w in map(ss.words, cons[was:]) if w in have), None)
            if dup is not None:
                raise edit.EditError("WORDS", f"a constraint the sketch lacks; {dup!r} is its constraint {have.index(dup)}", dup)
        elif args[:1] == ["infer"] and len(args) == 1:
            cons = cons + ss.infer(pts, lns, cons)
        elif args[:1] == ["del"] and len(args) == 2:
            drop = {_index(v, "N") for v in args[1].split(",")}
            bad = next((i for i in drop if not 0 <= i < was), None)
            if bad is not None:
                raise edit.EditError("N", f"a constraint 0 to {was - 1}" if was else "a constraint; the sketch has none", bad)
            cons = [c for i, c in enumerate(cons) if i not in drop]
        elif args[:1] == ["set"] and len(args) == 3:
            i = _index(args[1], "N")
            if not 0 <= i < was or cons[i]["type"] not in ss.VALUED:
                raise edit.EditError("N", "a distance or angle constraint of the sketch", i)
            cons = ss.clean(pts, lns, [{**c, "value": edit.parse_value(args[2])} if j == i else c for j, c in enumerate(cons)])[2]
        elif args:
            raise ValueError(f"shape sketch {name} {op_id} {' '.join(args)}: expected add WORDS, set N VALUE, del N or infer")
        s = ss.solve(pts, lns, cons)
    except ss.SketchError as e:
        raise ops.OpError(e.key, e.expected, e.got) from None
    if args:
        # a solved sketch is stored where it solved, so the next edit starts from what is on the screen
        kv: dict = {"constraints": [ss.words(c) for c in cons] or None}
        if s.ok:
            kv["points"] = [[round(v, 9) + 0.0 for v in q] for q in s.points]
        edit.edit_op(p, name, op_id, kv)
        p.save(**record(ctx))
        ctx.emit("scene", {})
    names = [ss.words(c) for c in cons]
    ctx.row("sketch", name=name, id=op_id, state=ss.state(s), dof=s.dof, plane=o.get("plane"), offset=o.get("offset"),
            points=[[round(v, 6) + 0.0 for v in q] for q in s.points], lines=lns, free=s.free,
            conflict=", ".join(names[i] for i in s.conflicts) or None,
            hint=(f"anyshape shape sketch {name} {op_id} del N removes one of them" if s.conflicts else
                  f"anyshape shape sketch {name} {op_id} add \"distance 0 40\" (or infer)" if s.dof else None))
    for i, w in enumerate(names):
        ctx.row("constraint", n=i, words=w, conflict=True if i in s.conflicts else None, **cons[i])
    if args:
        return _report(ctx, p, name)
    return 1 if s.conflicts else 0


def _refine(ctx, p, name: str, write: bool) -> int:
    """Propose the refiner's changes, each with its reason; with --apply save each as one undo step."""
    from anyshape.direct import edit, refine
    changes, kept = refine.propose(edit.whole(p, name), p.dir)
    for ch in changes:
        if write:
            ch["id"] = refine.apply(p, name, ch)
            p.save(argv=["shape", "refine", name, "--apply", ch["what"], ch["id"]], by=record(ctx)["by"])
        ctx.row("change", what=ch["what"], id=ch["id"], do=refine.words(ch), reason=ch["reason"])
    for k in kept:
        ctx.row("kept", id=k["id"], reason=k["reason"])
    ctx.row("refine", name=name, changes=len(changes), kept=len(kept), applied=write,
            hint=(f"anyshape shape refine {name} --apply writes them, one undo step each" if changes and not write else
                  "anyshape undo steps back one change" if changes else None))
    if write and changes:
        ctx.emit("scene", {})
        return _report(ctx, p, name)
    return 0


def run(argv: list[str], ctx) -> int:
    from anyshape.direct import edit, ops
    from anyshape.project import ProjectError
    if not argv or argv[0] in ("-h", "--help"):
        ctx.text(USAGE)
        return 0 if argv else 2
    verb, args = argv[0], argv[1:]
    if verb == "ops":
        ctx.text("\n".join(ops.help_lines()))
        return 0
    try:
        p = ctx.project
        if args and (verb in ("add", "edit", "del", "mv", "set", "port", "scale") or (verb, args[1:]) == ("refine", ["--apply"])
                     or (verb == "sketch" and len(args) > 2)):
            edit.editable(p, args[0])
        if verb == "list":
            for k, s in edit.shapes(p).items():
                if not isinstance(s, dict) or not isinstance(s.get("ops", []), list):
                    ctx.row("shape", name=k, damaged=True)
                    continue
                ctx.row("shape", name=k, ops=len(s.get("ops", [])), material=s.get("material"),
                        process=s.get("process"), hole=s.get("hole"))
            return 0
        if verb == "show" and len(args) == 1:
            s = edit.get(p, args[0])
            ctx.row("info", name=args[0], material=s.get("material"), process=s.get("process"),
                    color=s.get("color"), hole=s.get("hole"), ports=",".join(s.get("ports", {})) or None)
            for o in s["ops"]:
                if ctx.json:
                    ctx.row("op", **o)
                else:
                    ctx.text(_op_line(o))
            return _report(ctx, p, args[0])
        if verb == "refine" and args and not args[0].startswith("-") and args[1:] in ([], ["--apply"]):
            return _refine(ctx, p, args[0], args[1:] == ["--apply"])
        if verb == "code" and len(args) == 1:
            from anyshape.direct.code import code
            ctx.text(code(args[0], edit.whole(p, args[0]), p.dir))
            return 0
        if verb == "sketch" and len(args) >= 2:
            return _sketch(ctx, p, args[0], args[1], args[2:])
        if verb == "face" and len(args) == 1:
            body = ops.build(edit.whole(p, args[0])["ops"], p.dir, [])
            if body is None:
                return ctx.fail("bad_value", f"{args[0]} has no body yet", hint=f"anyshape shape add {args[0]} box size=40,20,5")
            return _faces(ctx, body)
        if verb == "face" and len(args) == 2:
            from anyshape.core.mesh import faces
            from build123d import Face
            body = ops.build(edit.whole(p, args[0])["ops"], p.dir, [])
            fs = faces(body) if body is not None else []
            i = _index(args[1], "N")
            if not 0 <= i < len(fs):
                raise edit.EditError("N", f"a face index 0 to {len(fs) - 1}", i)
            try:
                plane = ops.plane_from_face(Face(fs[i]))
            except Exception:  # noqa: BLE001 - the kernel says only that it is not planar
                raise edit.EditError("N", "a flat face; this one is curved", i) from None
            ctx.row("plane", face=i, **plane)
            return 0
        if verb == "new" and args:
            rest, o = _opts(args, ("material", "process", "color"))
            if len(rest) != 1:
                return ctx.fail("usage", "shape new NAME [--material M --process P --color C]", status=2)
            if not o.get("material") and not o.get("color"):
                o["color"] = edit.next_color(p)
            edit.new(p, rest[0], **o)
            name, said = rest[0], {"name": rest[0]}
        elif verb == "rm" and len(args) == 1:
            edit.rm(p, args[0])
            p.save(**record(ctx))
            ctx.emit("scene", {})
            ctx.row("removed", name=args[0], hint="undo brings it back")
            return 0
        elif verb == "add" and len(args) >= 2:
            rest, o = _opts([a for a in args[2:] if a != "--infer"], ("at",))
            at = None if o.get("at") is None else _index(o["at"])
            name = args[0]
            kv = edit.parse_kv(rest)
            if "--infer" in args[2:]:  # a hand sketch takes the constraints its drawing means
                from anyshape.direct import sketch_solve as ss
                try:
                    pts, lns, cons = ss.clean(kv.get("points"), kv.get("lines"), kv.get("constraints"))
                except ss.SketchError as e:
                    raise ops.OpError(e.key, e.expected, e.got) from None
                kv["constraints"] = [ss.words(c) for c in cons + ss.infer(pts, lns, cons)]
            said = {"id": edit.add_op(p, name, args[1], kv, at)}
        elif verb == "edit" and len(args) >= 3:
            name = args[0]
            edit.edit_op(p, name, args[1], edit.parse_kv(args[2:]))
            said = {"id": args[1]}
        elif verb == "cp" and len(args) == 2:
            edit.copy(p, args[0], args[1])
            name, said = args[1], {"name": args[1], "from": args[0]}
        elif verb == "scale" and len(args) == 2:
            from anyshape.direct.scale import scale
            name, said = args[0], {"name": args[0], "scale": scale(p, args[0], args[1])}
        elif verb == "set" and len(args) >= 2:
            name = args[0]
            edit.set_meta(p, name, edit.parse_kv(args[1:]))
            said = {"name": name, "hole": True if edit.get(p, name).get("hole") else None}
        elif verb == "port" and len(args) >= 3:
            name = args[0]
            if args[2:] == ["--clear"]:
                edit.set_port(p, name, args[1])
            else:
                kv = edit.parse_kv(args[2:])
                if set(kv) - {"pos", "rot"} or not kv:
                    raise edit.EditError(sorted(set(kv) - {"pos", "rot"} or {"pos"})[0], "pos=x,y,z and/or rot=rx,ry,rz")
                edit.set_port(p, name, args[1], kv.get("pos"), kv.get("rot"))
            said = {"name": name, "port": args[1]}
        elif verb == "del" and len(args) == 2:
            name = args[0]
            edit.del_op(p, name, args[1])
            said = {"deleted": args[1]}
            left = edit.repeaters(p, name, args[1])
            if left:  # they now repeat nothing that exists: say so before the build shows it
                said["hint"] = f"{', '.join(left)} repeated it; edit their of= or delete them too"
        elif verb == "mv" and len(args) == 3:
            name = args[0]
            edit.move_op(p, name, args[1], _index(args[2]))
            said = {"id": args[1], "index": int(args[2])}
            late = edit.out_of_order(p, name)
            if late:
                said["hint"] = f"{'; '.join(late)} placed after it; move it back, or move them"
        else:
            return ctx.fail("usage", f"shape {verb} {' '.join(args)}".strip(), hint=USAGE.replace("\n", " | "), status=2)
    except ProjectError as e:
        return ctx.fail(e.code, str(e), hint=e.hint)
    except ops.OpError as e:
        hint = getattr(e, "hint", "") or HINTS.get(e.key, "anyshape shape ops lists every op and its keys")
        if e.key in ("INDEX", "NEW", "USE") or "first run" in e.expected:
            hint = None
        return ctx.fail("bad_value", str(e), hint=hint, status=2)
    except ValueError as e:
        return ctx.fail("usage", str(e), status=2)
    p.save(**record(ctx))
    ctx.emit("scene", {})
    ctx.row("ok", **said)
    return _report(ctx, p, name) if verb not in ("new", "set", "port", "cp") else 0
