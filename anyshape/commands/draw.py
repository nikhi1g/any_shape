"""`anyshape draw [PATH|--all] [--sheet A3] [--detail [VIEW:]X,Y,R[,SCALE]] [--pdf --svg --dxf]`: engineering drawings.

`--detail` enlarges the circle of radius R (mm) about X,Y, in the part's own coordinates as the
view shows them (top: x,y; front: x,z; right: y,z; top when unnamed), at SCALE (5 or 5:1).
A feature drawn smaller than 2 mm gets a detail by itself."""
from __future__ import annotations

HELP = "engineering drawings: third-angle views, dimensions, hole table, title block (pdf svg dxf)"
USAGE = "draw [PATH|--all] [--sheet A4|A3|A2|ANSI-B] [--section] [--detail [VIEW:]X,Y,R[,SCALE]]... [--pdf --svg --dxf]"


def parse_detail(text: str) -> tuple:
    """`[front:|top:|right:]x,y,r[,scale]` -> (view, x, y, r, scale or None); ValueError when malformed."""
    view, rest = "top", text.strip()
    head = rest.split(":", 1)[0].lower()
    if head in ("front", "top", "right"):
        view, rest = head, rest.split(":", 1)[1]
    parts = rest.split(",")
    if len(parts) not in (3, 4):
        raise ValueError(f"--detail {text}: want [VIEW:]X,Y,R[,SCALE]")
    try:
        x, y, r = (float(v) for v in parts[:3])
        scale = None
        if len(parts) == 4:
            a, _, b = parts[3].partition(":")
            scale = float(a) / float(b or 1)
    except (ValueError, ZeroDivisionError):
        raise ValueError(f"--detail {text}: X, Y, R and SCALE are numbers (SCALE 5 or 5:1)") from None
    if r <= 0 or (scale is not None and scale <= 0):
        raise ValueError(f"--detail {text}: R and SCALE are above zero")
    return view, x, y, r, scale


def run(argv, ctx) -> int:
    paths, formats, sheet, every, section, details = [], [], "A3", False, None, []
    args = list(argv)
    while args:
        a = args.pop(0)
        if a == "--all":
            every = True
        elif a == "--sheet":
            if not args:
                return ctx.fail("usage", "--sheet needs a size", USAGE, 2)
            sheet = args.pop(0)
        elif a.startswith("--sheet="):
            sheet = a.split("=", 1)[1]
        elif a == "--section":
            section = True
        elif a == "--detail" or a.startswith("--detail="):
            if a == "--detail" and not args:
                return ctx.fail("usage", "--detail needs [VIEW:]X,Y,R[,SCALE]", USAGE, 2)
            try:
                details.append(parse_detail(args.pop(0) if a == "--detail" else a.split("=", 1)[1]))
            except ValueError as e:
                return ctx.fail("usage", str(e), USAGE, 2)
        elif a in ("--pdf", "--svg", "--dxf"):
            formats.append(a[2:])
        elif a.startswith("-"):
            return ctx.fail("usage", f"unknown option {a}", USAGE, 2)
        else:
            paths.append(a.strip("/"))
    if details and (every or len(paths) > 1):
        return ctx.fail("usage", "--detail is a place on one part's sheet: name one part", USAGE, 2)
    from ..draw import FORMATS, draw
    from ..draw.sheet import sheet_size
    try:
        sheet_size(sheet)
    except ValueError as e:
        return ctx.fail("usage", str(e), USAGE, 2)
    design = ctx.design()
    if every:
        paths, seen = [""], set()
        for n in design.leaves(("made",)):
            if n.path and n.shape_key is not None and n.shape_key not in seen:  # a leaf root is ""
                seen.add(n.shape_key)
                paths.append(n.path)
    elif not paths:
        paths = [""]
    code = 0
    out = ctx.project.out / "drawings"
    for p in paths:
        info: dict = {}
        try:
            files = draw(design, p, out=out, formats=tuple(formats) or FORMATS, sheet=sheet, info=info,
                         section=section, details=details or None)
        except KeyError as e:
            code = ctx.fail("no_node", str(e.args[0]) if e.args else str(e), "anyshape tree lists the paths", 2)
            continue
        except ValueError as e:
            code = ctx.fail("draw", str(e))
            continue
        except Exception as e:  # one bad drawing must not stop the rest
            code = ctx.fail("draw", f"{p or '(root)'}: {type(e).__name__}: {e}")
            continue
        ctx.row("drawing", path=p or "/", sheet=info.get("sheet"), scale=info.get("scale_text"),
                holes=len(info["holes"]) if "holes" in info else None,
                items=len(info["items"]) if "items" in info else None,
                details=",".join(f"{d['label']}({d['scale_text']})" for d in info.get("details") or []) or None,
                files=[str(f.relative_to(ctx.project.dir)) for f in files])
    return code
