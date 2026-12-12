"""Bringing a file in: a STEP or STL someone else drew, as a hand shape of this project."""
from __future__ import annotations

import filecmp
import os
import re
import shutil
from pathlib import Path
from typing import Any

from . import arrange, edit, ops
from .edit import EditError

FOLDER = "imports"
INCOMING = ".anyshape/incoming"  # where the window leaves a file it was given; `bring` takes it from there
TYPES = (".step", ".stp", ".stl")
KEYS = ("name", "to", "pos", "rot", "material", "frame")


def options(kv: dict) -> dict:
    for k in kv:
        if k not in KEYS:
            raise EditError(k, f"one of {', '.join(KEYS)}")
    if kv.get("frame") not in (None, "file"):
        raise EditError("frame", "file: the axes the file was drawn in", kv["frame"])
    if kv.get("to") == "none" and ("pos" in kv or "rot" in kv):
        raise EditError("to", "a parent to place it in, when pos or rot is given", "none")
    return kv


def plain(text: str) -> str:
    """A file's name as a part name: `TT Motor (v2)` -> `TT_Motor_v2`."""
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", text).strip("_-") or "part"


def keep(project: Any, src: Path) -> tuple[str, Path | None]:
    """SRC as a path inside the project, and the copy made for it (None when it is there already)."""
    base = Path(project.dir).resolve()
    if src.suffix.lower() not in TYPES:
        raise EditError("FILE", "a .step, .stp or .stl file", src.name, hint="export the model as STEP from where it was drawn")
    if not src.is_file():
        raise EditError("FILE", "a file that exists", str(src))
    if src.stat().st_size > ops.IMPORT_MAX_BYTES:
        raise EditError("FILE", f"a file under {ops.IMPORT_MAX_BYTES >> 20} MB", f"{src.stat().st_size >> 20} MB")
    src = src.resolve()
    given = src.is_relative_to(base / INCOMING)
    if src.is_relative_to(base) and not given:
        return str(src.relative_to(base)), None
    stem, ext, i = plain(src.stem), src.suffix.lower(), 1
    to = base / FOLDER / f"{stem}{ext}"
    while to.exists():
        if filecmp.cmp(src, to, shallow=False):  # the same file again
            return str(to.relative_to(base)), None
        i += 1
        to = base / FOLDER / f"{stem}-{i}{ext}"
    to.parent.mkdir(exist_ok=True)
    os.replace(src, to) if given else shutil.copyfile(src, to)
    return str(to.relative_to(base)), to


def bring(project: Any, design: Any, src: Path, name: Any = None, to: Any = None, pos: Any = None, rot: Any = None,
          material: Any = None, frame: Any = None) -> list:
    """The file as shape NAME, and a part of it in `to` (the root, when that is an assembly)."""
    parent = None if to == "none" else str(to or "").strip("/")
    node = None
    if parent is not None:
        node = design.node(parent) if not parent else arrange.node(design, parent)
        if node.kind != "assembly":
            if to is not None:
                raise EditError("to", "an assembly to put it in, or none", parent or "/")
            parent = None  # the design is one part: the shape is there for `swap`
    taken = set(edit.shapes(project)) | ({c.name for c in node.children} if parent is not None else set())
    if name is None:
        name = plain(src.stem)
        name = edit.fresh(name, taken) if name in taken else name
    elif name in taken:
        raise EditError("name", "a name not used yet", name)
    spec = edit.new(project, str(name), material)
    file, copy = keep(project, src)
    try:
        op = edit.add_op(project, name, "import", {"file": file})
        body = _solid(spec, project.dir)
        b = body.bounding_box()
        if frame is None:
            mid = [-(b.min.X + b.max.X) / 2, -(b.min.Y + b.max.Y) / 2, -b.min.Z]
            edit.edit_op(project, name, op, {"pos": [arrange._r(x) for x in mid]})
        size = [round(x, 3) for x in (b.size.X, b.size.Y, b.size.Z)]
        rows = [("imported", {"shape": name, "file": file, "size": size, "volume_mm3": round(body.volume, 1),
                              "solids": len(body.solids())})]
        if parent is not None:
            if pos is None:  # beside what is there, on the ground, where it hides nothing
                boxes = [arrange.box(design, c) for c in node.children]
                x = max((q[3] for q in boxes if q), default=None)
                pos = [0, 0, 0] if x is None else [arrange._r(round(x + size[0] / 2 + 10)), 0, 0]
            c = edit.add_child(project, parent, name, f"shape:{name}", pos=pos, rot=rot)
            rows.append(("added", {"path": f"{parent}/{name}" if parent else name, "use": c["use"], "pos": c["pos"]}))
    except Exception:
        if copy is not None:  # ours, made a moment ago: a file that does not open leaves nothing behind
            copy.unlink(missing_ok=True)
        raise
    if not material:
        rows.append(("next", {"do": f"anyshape shape set {name} material=M", "why": "it has no mass until it has a material"}))
    return rows


def _solid(spec: dict, base: Any) -> Any:
    found: list = []
    body = ops.build(spec["ops"], base, found)
    if body is None:
        why = next((f.msg for f in found if f.severity == "error"), "nothing in it")
        raise EditError("FILE", f"a model that opens ({why.splitlines()[0][:200]})", spec["ops"][0]["file"])
    if body.volume <= 1e-9:
        raise EditError("FILE", "a closed solid; this one is only surfaces, with no inside to weigh or make",
                        spec["ops"][0]["file"], hint="export it again as a solid")
    return body
