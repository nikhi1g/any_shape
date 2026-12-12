"""`anyshape wire list|check [--all]|diagram|pins|firmware|kicad|harness [--csv]|board`: the electronics of the design.

`board` draws a carrier board outline for the modules; `board --on PATH` checks them against the
design's own board part instead. `board --gerber` also writes the board for a board house to
`out/gerber/`: outline, mounting holes, copper pads and plated drill files; `board --kicad` writes the
same board for KiCad's board editor to `out/pcb/NAME.kicad_pcb`, each pad on its net. `firmware` writes
`out/firmware/main.py` for the design's controller: its pins, PWM held under each driver's cap, I2C.

`check` prints errors, warnings and the battery life; `--all` every info row too. `harness --csv` writes
`out/harness.csv`, the cutting list a person builds the harness from, and prints only its totals."""
from __future__ import annotations

from . import record

HELP = "electronics: nets, checks, wiring diagram, firmware pin map and main.py, KiCad net list and board, harness, carrier board"
USAGE = ("anyshape wire [list|check [--all]|diagram|pins|firmware|kicad|harness [--csv]|board [PATH ...] [--gerber] "
         "[--kicad] [--save NAME | --on BOARD]]")
SHOWN = ("elec.battery", "elec.unwired", "elec.capped")  # information a plain `wire check` prints: a cap is the firmware's duty


def _rel(ctx, p) -> str:
    try:
        return str(p.relative_to(ctx.project.dir))
    except ValueError:
        return str(p)


def run(argv: list[str], ctx) -> int:
    verb = argv[0] if argv else "list"
    rest = argv[1:]
    if verb not in ("list", "check", "diagram", "pins", "firmware", "kicad", "harness", "board"):
        return ctx.fail("usage", f"unknown wire verb {verb!r}", USAGE, status=2)
    csv_out = verb == "harness" and rest == ["--csv"]
    every = verb == "check" and rest == ["--all"]
    if rest and verb != "board" and not csv_out and not every:
        return ctx.fail("usage", f"unexpected argument {rest[0]}", USAGE, status=2)
    from .. import elec
    design = ctx.design()
    a = elec.analyse(design)
    if not a["pins"] and verb in ("diagram", "pins", "firmware", "kicad", "harness", "board"):
        ctx.row("none", msg="no electronics in this design", hint='parts declare pins; wire them: a.wire("battery.out", "esc.vbat")')
        return 0
    if verb == "list":
        for n in a["nets"]:
            ctx.row("net", name=n["name"], kind=n["kind"], v=n["v"], pins=n["pins"])
        if not a["nets"]:
            ctx.row("none", msg="no wires in this design")
        return 0
    if verb == "check":
        from ..elec.checks import electrical
        from ..elec.route import findings as route_findings
        fs = electrical(design) + route_findings(design, a)  # elec.route: a net its pads cannot join on copper
        hidden = 0
        for f in fs:
            if not every and f.severity == "info" and f.code not in SHOWN:  # as `check` does: --all shows them
                hidden += 1
                continue
            d = f.to_dict()
            ctx.row(d.pop("severity"), **d)
        count = {k: sum(f.severity == k for f in fs) for k in ("error", "warn", "info")}
        ctx.row("summary", errors=count["error"], warns=count["warn"], infos=count["info"],
                hidden=f"{hidden} (--all)" if hidden else None, nets=len(a["nets"]))
        return 1 if count["error"] else 0
    if verb in ("diagram", "pins", "kicad"):
        if verb == "diagram":
            path = elec.diagram(design, ctx.project.out / "wiring.svg")
        else:
            from ..elec.outputs import write
            path = write(design, verb, ctx.project.out)
        ctx.row("file", path=_rel(ctx, path), nets=len(a["nets"]))
        return 0
    if verb == "firmware":
        from ..elec import firmware
        m = firmware.pins_map(design, a)
        ctrl = firmware.controller(m)
        if not ctrl:
            ctx.row("none", msg="no controller: no node has two wired signal pins or numbered pins",
                    hint='wire the controller\'s pins: a.wire("mcu.gpio12", "driver.in1")')
            return 0
        path = firmware.write(design, ctx.project.out)
        pw = firmware.pwm(design, a, ctrl)
        ctx.row("file", path=_rel(ctx, path), controller=ctrl, pins=len(m["firmware"][ctrl]), pwm=len(pw) or None,
                capped=sum(w["top"] < firmware.FULL for w in pw.values()) or None)
        return 0
    if verb == "harness":
        from ..elec.wires import harness
        h = harness(design, a)
        if h.get("traces"):
            ctx.row("traces", n=len(h["traces"]), msg="board copper, not cut or bought")
        if not h["wires"] and not h.get("traces"):
            ctx.row("none", msg="no wires in this design")
        for w in ([] if csv_out else h["wires"]):  # with --csv the file has them; the screen gets the totals
            ctx.row("wire", a=w["a"], b=w["b"], net=w["net"], awg=w["awg"], i=round(w["current_a"], 3),
                    mm=round(w["length_mm"]), len_kind=w["length_kind"],
                    drop_pct=None if w["drop_pct"] is None else round(w["drop_pct"], 2),
                    needs=w["awg_needed"] if w["too_thin"] else None, joints=w["joints"] or None,
                    cores=w["conductors"] if w["conductors"] > 1 else None,
                    over=True if w["over"] else None)
        for f in h["fuses"]:
            ctx.row("fuse", net=f["net"], rating=f["rating_a"], peak=round(f["peak_a"], 2),
                    ok=None if f["ok"] else False, branch=f.get("branch"), branch_fuse=f.get("branch_fuse_a"))
        for c in ([] if csv_out else h["connectors"]):
            ctx.row("connector", between=c["between"], part=c["part"], pins=c["positions"], count=c["count"],
                    i=round(c["current_a"], 2))
        for b in h["bill"]:
            ctx.row("bill", item=b["item"], m=round(b["length_mm"] / 1000, 2), wires=b["wires"])
        if csv_out:
            import csv
            path = ctx.project.out / "harness.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", newline="") as f:
                wr = csv.writer(f)
                plug = {x: c["part"] for c in h["connectors"] for x in c["wires"]}  # the lead each wire is crimped into
                wr.writerow(["from", "to", "net", "awg", "color", "length_mm", "length_kind", "current_a", "joints",
                             "conductors", "connector"])
                for w in h["wires"]:
                    wr.writerow([w["a"], w["b"], w["net"], w["awg"], w["color"], round(w["length_mm"]),
                                 w["length_kind"], round(w["current_a"], 3), " ".join(w["joints"]), w["conductors"],
                                 plug.get(f"{w['a']}-{w['b']}", "solder" if w.get("join") == "solder" else "")])
            ctx.row("file", path=_rel(ctx, path), wires=len(h["wires"]))
        return 0
    # board
    save = on = None
    gerber = kicad = False
    paths = []
    it = iter(rest)
    for x in it:
        if x == "--save":
            save = next(it, None)
            if not save:
                return ctx.fail("usage", "--save needs a shape name", USAGE, status=2)
        elif x == "--gerber":
            gerber = True
        elif x == "--kicad":
            kicad = True
        elif x == "--on":
            on = (next(it, None) or "").strip("/")
            if on not in a["index"] or not on:
                return ctx.fail("no_node", f"no board part at {on!r}", "anyshape tree lists the paths", 2)
        elif x.startswith("-"):
            return ctx.fail("usage", f"unknown option {x}", USAGE, status=2)
        else:
            if x.strip("/") not in a["index"]:
                return ctx.fail("no_node", f"no node at {x!r}", "anyshape tree lists the paths", 2)
            paths.append(x.strip("/"))
    if on:  # the design's own board: does each module sit within it?
        from ..elec.outputs import on_board
        rows = on_board(design, on, paths or None)
        for r in rows:
            ctx.row("module", path=r["path"], on={True: "yes", False: "no", None: "unknown"}[r["on"]],
                    off_mm=r["off"] if r["on"] is False else None)
        off = sum(r["on"] is False for r in rows)
        ctx.row("summary", board=on, modules=len(rows), off=off,
                unknown=sum(r["on"] is None for r in rows) or None)
        return 1 if off else 0
    from ..elec.outputs import board
    import json
    if not paths and not any(p["type"] == "signal" for p in a["pins"].values()):
        ctx.row("none", msg="no module with signal pins to carry", hint="name the modules: anyshape wire board PATH ...")
        return 0
    b = board(design, paths or None)
    out = ctx.project.out / "board.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(b, indent=1) + "\n")
    holes = sum(1 for o in b["shape"]["ops"] if o.get("hole"))
    ctx.row("board", w=b["size"][0], h=b["size"][1], t=b["size"][2], holes=holes, modules=len(b["place"]))
    for p, xy in b["place"].items():
        ctx.row("module", path=p, x=round(xy[0], 2), y=round(xy[1], 2))
    ctx.row("file", path=_rel(ctx, out))
    if gerber:  # a board a board house can make: outline, mounting holes, pin pads and plated holes
        from ..elec.outputs import fab_files, pads
        from ..elec.route import route_board
        r = route_board(design, b, a)
        for f in fab_files(b, f"{ctx.project.name}-carrier", ctx.project.out / "gerber", pads=pads(design, b),
                           traces=r):
            ctx.row("file", path=_rel(ctx, f))
        for n in r["failed"]:
            ctx.row("unrouted", net=n, width_mm=r["width"][n], amps=r["current"][n][0])
    if kicad:  # the same board for KiCad's board editor: outline, holes, modules, pads on their nets
        from ..elec import kicad_pcb
        k = kicad_pcb.from_board(design, b, a)
        path = ctx.project.out / "pcb" / f"{ctx.project.name}.kicad_pcb"
        kicad_pcb.write(path, k["outline"], k["holes"], k["modules"], k["nets"], k["thickness"])
        ctx.row("file", path=_rel(ctx, path), pads=sum(len(m["pads"]) for m in k["modules"]),
                nets=len(k["nets"]), unplaced=len(k["unplaced"]) or None,
                hint="give each pin pos=[x, y] from its module's lower-left corner" if k["unplaced"] else None)
    if save:
        ctx.project.data.setdefault("shapes", {})[save] = b["shape"]
        ctx.project.save(**record(ctx))
        ctx.row("shape", name=save, use=f"shape:{save}")
        ctx.emit("scene", {})
    return 0
