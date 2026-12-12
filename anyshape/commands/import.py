"""`anyshape import FILE [to=PARENT] [pos=x,y,z] ...`: a STEP or STL file becomes a hand shape, and a part.

The file is kept in the project (`imports/`), so the project folder stays whole. The shape is one
`import` op, centred on its origin and sitting on it like a box, so it goes wherever `add` and `swap`
put a shape; `frame=file` keeps the axes the file was drawn in.
"""
from __future__ import annotations

from . import by_hand

HELP = "bring a STEP or STL file in as a part: import FILE [name=NAME] [to=PARENT|none] [pos=x,y,z]"
USAGE = "import FILE [name=NAME] [to=PARENT|none] [pos=x,y,z] [rot=rx,ry,rz] [material=M] [frame=file]"


def run(argv: list[str], ctx) -> int:
    from pathlib import Path

    from anyshape.direct import bring, edit
    files = [a for a in argv if "=" not in a or Path(a).is_file()]
    if len(files) != 1:
        return ctx.fail("usage", USAGE, hint="one .step, .stp or .stl file; to=none keeps it as a shape only", status=2)

    def do(p, d):
        kv = edit.parse_kv([a for a in argv if a not in files])
        return bring.bring(p, d, Path(files[0]).expanduser(), **bring.options(kv))
    return by_hand(ctx, do)
