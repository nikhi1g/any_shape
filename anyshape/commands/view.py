"""Drive the open window: what it shows and from where. Needs a window (`anyshape open`).

    view focus PATH            view select [PATH ...]     view hide|show|isolate PATH ...
    view section x=10|x 10|off view explode K             view camera iso|front|top|right|...
    view camera top-front-right   an edge or a corner: the faces it joins
    view camera persp|ortho    view zoom in|out|K         K over 1 is nearer
    view fit [PATH ...]        view glass [PATH ...]      draw these parts see-through, and no others
    view shot [FILE]           the 3D view as PNG, without the panels; FILE from where you run it
"""
from __future__ import annotations

HELP = "drive the window: focus, select, hide, section, explode, camera, zoom, fit, glass, shot"

CAMERAS = ("iso", "front", "back", "top", "bottom", "right", "left")
LENSES = ("persp", "ortho")
AXIS = {"front": "y", "back": "y", "top": "z", "bottom": "z", "right": "x", "left": "x"}
OPS = ("focus", "select", "hide", "show", "isolate", "section", "explode", "camera", "zoom", "fit", "glass", "shot")


def windows(ctx) -> int:
    w = getattr(ctx.host, "windows", None)
    return w() if w else 0


def run(argv, ctx) -> int:
    if not argv or argv[0] not in OPS:
        import difflib
        near = difflib.get_close_matches(argv[0], OPS, n=1) if argv else []
        return ctx.fail("usage", f"view {'|'.join(OPS)} ...",
                        hint=f"did you mean view {near[0]}?" if near else "", status=2)
    op, args = argv[0], argv[1:]
    if not windows(ctx):
        return ctx.fail("view.no_window", "no window is open", hint="anyshape open")
    try:
        data = parse(op, args)
    except ValueError as e:
        return ctx.fail("usage", str(e), hint=f"view {op} ...", status=2)
    paths = data.get("paths") or ([data["path"]] if data.get("path") is not None else [])
    if paths:
        design = ctx.design()
        for p in paths:
            design.node(p)  # KeyError names the nearest paths
    if op == "shot":
        return shot(ctx, data)
    ctx.emit("view", {"op": op, **data})
    shown = {k: v for k, v in data.items() if v is not None and v != []}
    if op == "section" and data.get("axis") is None:
        shown = {"axis": "off"}
    elif op in ("select", "show", "glass") and not data.get("paths"):
        shown = {"paths": "all" if op == "show" else "none"}  # no paths: clear the selection, show everything
    ctx.row("view", op=op, **shown)
    return 0


def parse(op: str, args: list[str]) -> dict:
    if op == "focus":
        if len(args) != 1:
            raise ValueError("view focus PATH")
        return {"path": args[0].strip("/")}
    if op in ("select", "hide", "show", "isolate", "glass", "fit"):
        if op in ("hide", "isolate") and not args:
            raise ValueError(f"view {op} PATH ...")
        return {"paths": [a.strip("/") for a in args]}
    if op == "section":
        if args in (["off"], ["clear"], ["--clear"]):
            return {"axis": None, "offset": None}
        if len(args) == 1 and "=" in args[0]:
            axis, _, off = args[0].partition("=")
        elif len(args) == 2:
            axis, off = args
        else:
            raise ValueError("view section x=10 | x 10 | off")
        axis = axis.lower()
        if axis not in ("x", "y", "z"):
            raise ValueError(f"the section axis is x, y or z, not {axis!r}")
        return {"axis": axis, "offset": float(off)}
    if op == "explode":
        if len(args) != 1:
            raise ValueError("view explode K (0 is assembled)")
        k = float(args[0])
        if not 0 <= k <= 10:
            raise ValueError("explode K runs from 0 to 10")
        return {"k": k}
    if op == "camera":
        faces = args[0].split("-") if len(args) == 1 else []
        axes = [AXIS.get(f) for f in faces]
        corner = len(faces) > 1 and None not in axes and len(set(axes)) == len(axes)
        if not corner and (len(args) != 1 or args[0] not in CAMERAS + LENSES):
            raise ValueError(f"view camera {'|'.join(CAMERAS + LENSES)}, or the faces at an edge or corner: top-front-right")
        return {"view": args[0]}
    if op == "zoom":
        k = {"in": 1.25, "out": 0.8}.get(args[0]) if len(args) == 1 else None
        k = k or (float(args[0]) if len(args) == 1 else 0.0)
        if not 0.01 <= k <= 100:
            raise ValueError("view zoom in|out|K, K from 0.01 to 100")
        return {"k": k}
    if op == "shot":
        if len(args) > 1:
            raise ValueError("view shot [FILE]")
        return {"file": args[0] if args else None}
    raise ValueError(op)


def screen_locked() -> bool:
    """macOS: the console session says so in the IO registry. Elsewhere, or when it cannot tell: False."""
    import plistlib
    import subprocess
    import sys
    if sys.platform != "darwin":
        return False
    try:
        out = subprocess.run(["ioreg", "-n", "Root", "-d1", "-a"], capture_output=True, timeout=3).stdout
        root = plistlib.loads(out)
    except Exception:  # no ioreg, a timeout or a plist it cannot read: unknown is not locked
        return False
    root = root[0] if isinstance(root, list) and root else root
    users = root.get("IOConsoleUsers", []) if isinstance(root, dict) else []
    return any(isinstance(u, dict) and u.get("CGSSessionScreenIsLocked") for u in users)


def why_no_picture(reply) -> tuple[str, str]:
    """The window sent no picture or a blank one: name the cause and what to do."""
    if screen_locked():
        return ("no picture: the screen is locked, so the window cannot draw",
                "unlock the Mac and run it again; for pictures while locked: anyshape render")
    if reply is None:
        return "no picture: the window did not answer", "anyshape open, then wait for it to load"
    if reply.get("hidden"):
        return ("no picture: the window is hidden or minimised, so it cannot draw",
                "bring the window to the front and run it again; or anyshape render")
    return "the window sent no picture", "anyshape open, then wait for it to load"


def shot(ctx, data: dict) -> int:
    import base64
    from pathlib import Path
    reply = ctx.ask_ui("shot", {}, timeout=10.0)
    png = (reply or {}).get("png") or ""
    if png.startswith("data:"):
        png = png.split(",", 1)[1]
    try:
        raw = base64.b64decode(png, validate=True)
    except ValueError:
        raw = b""
    if not raw.startswith(b"\x89PNG") or (reply or {}).get("hidden"):
        return ctx.fail("view.shot", *why_no_picture(reply))
    project = ctx.project
    f = Path(data["file"]) if data.get("file") else project.out / "renders" / f"{project.name}-window.png"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(raw)
    try:
        shown = f.resolve().relative_to(project.dir).as_posix()
    except ValueError:
        shown = str(f.resolve())  # outside the project: the whole path, never one that reads as the project's
    ctx.row("shot", file=shown, bytes=len(raw))
    return 0
