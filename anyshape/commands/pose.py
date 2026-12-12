"""anyshape pose JOINT_PATH=VALUE ... | --reset [PATH ...]: move joints, within their limits."""
from __future__ import annotations

import math

from ..api import MULTI
from . import changed, get, design, findings_at, limit, node_or_fail, num, shown, units

HELP = ("move joints: JOINT_PATH=VALUE ... (degrees or mm, clamped to the limits; a,b,c for several); --reset;"
        " --preview shows the pose (or the reset) in the window and saves nothing")
USAGE = ("anyshape pose JOINT_PATH=VALUE ... [--preview] (a,b,c for a joint with several)"
         " | anyshape pose --reset [JOINT_PATH ...] [--preview]")


def run(argv: list, ctx) -> int:
    preview = "--preview" in argv  # a slider being dragged: evaluate and show, write no file and no undo step
    argv = [a for a in argv if a != "--preview"]
    if not argv or argv[0] in ("-h", "--help"):
        if argv:
            ctx.text(f"{USAGE}\n{HELP}")
            return 0
        d = design(ctx)
        if d is None:
            return 1
        joints = [n for n in d.walk() if n.joint]  # no arguments: list the joints and where they are
        for n in joints:
            j = n.joint
            ctx.row("joint", path=shown(n.path), kind=j.get("kind"), value=num(j.get("value")),
                    lo=limit(j.get("lo")), hi=limit(j.get("hi")), units=units(j.get("kind")), leader=j.get("leader"))
        if not joints:
            ctx.row("none", msg="no joints in this design")
        return 0
    poses = ctx.project.data.setdefault("pose", {})
    if argv[0] == "--reset":
        targets = [a.strip("/") for a in argv[1:]] or list(poses)
        missing = [t for t in targets if t not in poses]
        if missing:
            return ctx.fail("not_posed", f"not posed: {', '.join(missing)}",
                            hint=f"posed now: {', '.join(sorted(poses)) or 'none'}")
        for t in targets:
            poses.pop(t)
        d = shown_only(ctx) if preview else changed(ctx)
        for t in targets:
            n = get(d, t)
            ctx.row("pose", path=t, value=num(n.joint["value"]) if n is not None and n.joint else None, reset=True)
        return 1 if findings_at(ctx, d, targets) else 0
    d = design(ctx)
    if d is None:
        return 1
    edits = []
    for a in argv:
        p, eq, text = a.partition("=")
        if not eq:
            return ctx.fail("usage", f"expected JOINT_PATH=VALUE, got {a!r}", hint=USAGE, status=2)
        n = node_or_fail(ctx, d, p.strip("/"))
        if n is None:
            return 2
        if not n.joint:
            joints = [x.path for x in d.walk() if x.joint]
            return ctx.fail("not_a_joint", f"{shown(n.path)} is fixed to its parent",
                            hint=f"joints: {', '.join(joints[:12]) or 'none'}", status=2)
        if n.joint.get("leader"):
            return ctx.fail("coupled", f"{shown(n.path)} follows {n.joint['leader']} (ratio {n.joint['ratio']:g})",
                            hint=f"anyshape pose {n.joint['leader']}=VALUE", status=2)
        kind, lo, hi = n.joint.get("kind"), n.joint.get("lo"), n.joint.get("hi")
        if kind in MULTI:
            k = len(MULTI[kind])
            try:
                v = [float(x) for x in text.split(",")]
                if len(v) != k or not all(math.isfinite(x) for x in v):
                    raise ValueError(text)
            except ValueError:
                return ctx.fail("bad_value", f"{a}: a {kind} joint takes {k} numbers ({units(kind)})",
                                hint=f"anyshape pose {n.path}={','.join(['0'] * k)}", status=2)
            c = [min(max(x, p if p is not None else x), q if q is not None else x)
                 for x, p, q in zip(v, lo or [None] * k, hi or [None] * k)]
        else:
            try:
                v = float(text)
                if not math.isfinite(v):
                    raise ValueError(text)
            except ValueError:
                return ctx.fail("bad_value", f"{a}: {text!r} is not a finite number", hint=USAGE, status=2)
            c = min(max(v, lo if lo is not None else v), hi if hi is not None else v)
        edits.append((n.path, c, v))
    for path, c, _ in edits:
        poses[path] = c
    d = shown_only(ctx) if preview else changed(ctx)
    for path, c, v in edits:
        ctx.row("pose", path=path, value=num(c), asked=num(v) if c != v else None,
                clamped=True if c != v else None)
    return 1 if findings_at(ctx, d, [p for p, *_ in edits]) else 0


def shown_only(ctx):
    """--preview: build from the data in memory and show it; the project file is not touched."""
    from ..core import build
    d = build(ctx.project)
    ctx.emit("scene", {"rev": d.rev, "preview": True})
    return d
