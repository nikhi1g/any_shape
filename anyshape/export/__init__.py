"""Files for making the design: STEP, IGES, BREP, STL, 3MF, GLB and DXF, with a manifest.

    export(design, path="", formats=("step", "stl"), out=None) -> list[dict]

Each written file is one dict: `path` (the node), `format`, `file` (relative to the project),
`bytes`, `sha256`, `units`, and `paths` when several nodes share the part. A part that a format
does not apply to (a DXF of a part that is not a plate) is a dict with `skipped`; a part that
failed is a dict with `error`. Identical parts (one `shape_key`) are written once. Of an
assembly, the files to print or cut (STL, 3MF, DXF) are written for made parts only; bought items
are in its STEP, IGES and GLB for the fit, and any part asked for by path gets every format.

Files go to `out/<format>/<project>-<path with slashes as dashes>.<ext>`, and every file written is
recorded in `out/manifest.json` with its size, hash, units and the design revision.

    export_configs(design, names, path="", formats=..., out=None) -> list[dict]

writes each saved config (`config save NAME`) the same way, under `out/configs/<NAME>/`.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

ALL = ("step", "iges", "brep", "stl", "3mf", "gltf", "dxf")
ALIASES = {"glb": "gltf", "igs": "iges", "stp": "step"}
EXT = {"step": "step", "iges": "igs", "brep": "brep", "stl": "stl", "3mf": "3mf", "gltf": "glb", "dxf": "dxf"}
UNITS = {"gltf": "m"}  # glTF is metres by its specification; every other file is millimetres
MAKE = ("stl", "3mf", "dxf")  # files to print or cut: of an assembly, written for its made parts only
MANIFEST = "manifest.json"
WRITER = 3  # part of every file's key: raise it when a writer's output changes, so old files are rewritten
# The flat length of a bent sheet depends on the brake's K-factor. 0.44 is the middle of one
# service's published table (0.32 to 0.48 over 5052, mild steel and 304; docs/research/sheet_metal.md),
# an estimate; a part's `k_factor` metadata replaces it.
K_FACTOR = 0.44


class Unsound(ValueError):
    """An STL or 3MF not written because its mesh would not print: the message names the fault."""


def formats_of(names: Any) -> list[str]:
    """Normalise a list of format names; `all` expands. Raises ValueError on an unknown name."""
    out: list[str] = []
    for n in names:
        n = ALIASES.get(n.lower().lstrip("-."), n.lower().lstrip("-."))
        for f in ALL if n == "all" else (n,):
            if f not in ALL:
                raise ValueError(f"unknown format {n!r}; formats are {', '.join(ALL)}, all")
            if f not in out:
                out.append(f)
    return out


def message(e: Exception) -> str:
    """The text of an error as written: `str(KeyError(m))` is `repr(m)`, quotes and all."""
    return str(e.args[0]) if isinstance(e, KeyError) and e.args else str(e)


def _safe(word: str) -> str:
    """A name any shop's computer and any shell takes: ASCII letters, digits, `.`, `_`, `-`; accents
    dropped (`é` is `e`), anything else (spaces, quotes, `<>:|?*`, which Windows refuses) is `_`."""
    import re
    import unicodedata
    plain = "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c))
    return re.sub(r"[^A-Za-z0-9._-]+", "_", plain).strip("._") or "_"


def file_name(design: Any, path: str) -> str:
    """`<project>-<path with slashes as dashes>`, or `<project>` for the root, each name made safe."""
    project = design.project.name if design.project is not None else (design.root.name or "design")
    return "-".join(_safe(w) for w in [project, *path.strip("/").split("/")] if w) or "_"


def k_factor(design: Any, node: Any) -> float | None:
    """The K-factor the design gives a sheet part: its `k_factor` metadata, or the `k` of the `sheet`
    op of a hand-built `shape:NAME` (design.md 9). None when the design gives none."""
    if node.meta.get("k_factor") is not None:
        return float(node.meta["k_factor"])
    name = node.definition[6:] if (node.definition or "").startswith("shape:") else None
    if name and design.project is not None:
        ops = design.project.data.get("shapes", {}).get(name, {}).get("ops", [])
        for op in ops:
            if isinstance(op, dict) and op.get("op") == "sheet" and op.get("k") is not None:
                return float(op["k"])
    return None


def _family(process: str | None) -> str | None:
    """The library's family of a process (additive, cutting, forming, ...), or None."""
    if not process:
        return None
    try:
        from ..lib import processes
        return processes.get(process).get("family")
    except (ImportError, KeyError, AttributeError):
        return None


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _setting(design: Any, key: str, default: Any) -> Any:
    return design.project.setting(f"export.{key}", default) if design.project is not None else default


def export(design: Any, path: str = "", formats: Any = ("step", "stl"), out: Any = None, *,
           face: int | None = None, kinds: tuple = ("made", "bought"), force: bool = False) -> list[dict]:
    """Write the files of the node at `path` (an assembly or a part). See the module docstring.

    `face`: with `dxf`, write that planar face of the part at `path` instead of plate outlines.
    `kinds`: which leaves to write; reference objects are left out unless named here.
    `force`: rewrite files the manifest says are current. A file is current when its recorded key
    (format, shape key or design revision, settings, the node's name, colour, material and part
    number) matches and its size is unchanged; it is then kept and its row says `cached`. Also
    write an STL or 3MF whose mesh a slicer would not take (open, wound both ways, inside out,
    crossing itself, more bodies than the part's `shells`, see `fab.mesh`): without it that file
    is not written and its row is an `error` naming the fault; with it the row lists the `faults`.
    """
    from ..fab import mesh as fab_mesh
    from . import dxf, writers, xde

    fmts = formats_of(formats)
    top = design.node(path)
    if out is None:
        out = design.project.out if design.project is not None else Path("out")
    out = Path(out)
    base = design.project.dir if design.project is not None else out.parent
    tol = float(_setting(design, "tolerance", 0.01))  # mm, chordal deviation of STL and 3MF
    ang = float(_setting(design, "angular", 0.1))  # rad
    view_tol = float(_setting(design, "view_tolerance", 0.1))  # mm, for GLB, which is for looking
    schema = str(_setting(design, "step_schema", "ap214"))

    if top.kind == "hole":
        raise ValueError(f"{path} is a hole: it makes no file until it is grouped with a solid")
    leaves = [n for n in top.walk() if n.is_leaf and n.shape_key and (n.kind in kinds or n is top)]
    if not leaves:
        why = ("did not build" if any(f.path == top.path and f.code == "build.error" for f in design.findings)
               else "has no geometry") if top.is_leaf else f"has no built parts of kinds {', '.join(kinds)}"
        errors = [f for f in design.findings if f.severity == "error"]
        if errors and not top.is_leaf:  # say why, so the next command is the fix and not a search
            why += f"; the design has {len(errors)} error(s), first {errors[0].code} at {errors[0].path or '(root)'}: "
            why += errors[0].msg.splitlines()[0][:160] if errors[0].msg else ""
        raise ValueError(f"{path or '(root)'} {why}")
    parts: dict[str, list] = {}  # shape_key -> nodes, in tree order
    for n in leaves:
        parts.setdefault(n.shape_key, []).append(n)

    # Shape keys of a built project hash the geometry's source; a test design's keys are only names,
    # so nothing is reused for one.
    old = {} if force or design.project is None else _read_manifest(out)
    # a leaf whose build failed keeps its node with no shape_key and a build.error (design.md 3): say
    # it, write the rest. A bought item with no geometry at all (wire, screws by count) is expected.
    failed = {f.path for f in design.findings if f.code == "build.error"}
    rows: list[dict] = [{"path": n.path, "format": ",".join(fmts), "skipped": "not built; see `anyshape build`"}
                        for n in top.walk() if n.is_leaf and n.shape_key is None and n.kind in kinds
                        and n.path in failed]
    written: list[tuple[Path, dict]] = []
    meshes: dict = {}
    names: dict[Path, str] = {}

    def target(fmt: str, node_path: str, suffix: str = "") -> Path:
        d = out / fmt
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{file_name(design, node_path)}{suffix}.{EXT[fmt]}"
        n = 1
        while names.setdefault(f, node_path) != node_path:  # "a/b" and "a-b" both flatten to a-b
            n += 1
            f = d / f"{file_name(design, node_path)}{suffix}~{n}.{EXT[fmt]}"
        return f

    def keyed(fmt: str, node: Any, nodes: list, *more: Any) -> str:
        what = [WRITER, fmt, node.path, [n.path for n in nodes], node.name, node.shape_key or design.rev,
                node.material, node.process, node.meta.get("color"), node.meta.get("pn"), k_factor(design, node),
                node.meta.get("tolerance"), node.qty, tol, ang, view_tol, schema, *more]
        return hashlib.sha256(json.dumps(what, default=str).encode()).hexdigest()[:16]

    def emit(fmt: str, node: Any, f: Path, key: str, write: Any, nodes: list | None = None, **extra: Any) -> None:
        rel = f.relative_to(out).as_posix()
        was = old.get(rel)
        if was and was.get("key") == key and f.is_file() and f.stat().st_size == was.get("bytes"):
            row = {k: v for k, v in was.items() if k not in ("rev", "written")}
            row.update(file=os.path.relpath(f, base), cached=True)
        else:
            extra.update(write() or {})
            row = {"path": node.path, "format": fmt, "file": os.path.relpath(f, base),
                   "bytes": f.stat().st_size, "sha256": _sha256(f), "units": UNITS.get(fmt, "mm"), "key": key}
            if nodes and len(nodes) > 1:
                row["paths"] = [n.path for n in nodes]
            row.update(extra)
        rows.append(row)
        written.append((f, row))

    def tri(key: str):
        if key not in meshes:
            meshes[key] = writers.triangles(design.shape(parts[key][0]), tol, ang)
        return meshes[key]

    def printable(key: str, node: Any, write: Any):
        """`write` a made part's mesh once it is sound, or with `force`; else an Unsound naming the
        fault. A bought item's mesh shows the fit and is never printed: written as it is."""
        def go() -> dict:
            r = {"faults": []} if node.kind != "made" else fab_mesh.of_shape(
                design.shape(node), tol, ang, fab_mesh.shells_of(node), mesh=tri(key))
            if r["faults"] and not force:
                raise Unsound(f"{fab_mesh.describe(r)}; not written, `export --force` writes it anyway")
            write()
            extra = {"triangles": len(tri(key)[1])}
            if r["faults"]:
                extra["faults"] = [c for c, _ in r["faults"]]
            return extra
        return go

    def header(node: Any) -> dict:
        words = [f"path {node.path or '(root)'}"]
        tolerance = node.meta.get("tolerance") or ("ISO 2768-1 m" if node.kind == "made" else None)  # design.md 8
        for k, v in (("material", node.material), ("process", node.process), ("pn", node.meta.get("pn")),
                     ("qty", node.qty if node.qty != 1 else None), ("tolerance", tolerance)):
            if v:
                words.append(f"{k} {v}")
        return {"name": str(node.meta.get("pn") or node.name or file_name(design, node.path)),
                "description": "; ".join(words)}

    def doc_writer(fmt: str, node: Any, f: Path, shapes: list):
        def write() -> dict:
            pmi = fmt == "step" and schema.lower() == "ap242"  # semantic sizes exist in AP242 only
            doc, _, failed, sizes = xde.build(design, node, kinds, name=file_name(design, node.path), pmi=pmi)
            for p, err in failed:
                rows.append({"path": p, "format": fmt, "error": f"left out of {f.name}: {err}"})
            if fmt == "step":
                writers.step(doc, f, schema=schema, **header(node))
            elif fmt == "iges":
                writers.iges(doc, f)
            else:
                writers.glb(doc, f, shapes(), view_tol, 0.3)
            extra = {"assembly": True, "parts": len(parts), "instances": len(leaves)} if not node.is_leaf else {}
            if pmi:
                extra["sizes"] = sizes
            return {**extra, "key": None} if failed else extra  # incomplete: never reused, rewritten next time
        return write

    for fmt in fmts:
        printed = 0
        if fmt == "dxf" and face is not None:
            if not top.is_leaf:
                raise ValueError("--face needs a part path, not an assembly")
            f = target("dxf", top.path, f"-face{face}")
            emit(fmt, top, f, keyed(fmt, top, [top], face),
                 lambda: dxf.write([dxf.face(design.shape(top), face)], f), face=face)
            continue
        if fmt in ("step", "iges", "gltf") and not top.is_leaf:
            f = target(fmt, top.path)
            try:
                emit(fmt, top, f, keyed(fmt, top, [top], design.rev, kinds),
                     doc_writer(fmt, top, f, lambda: [design.shape(ns[0]).wrapped for ns in parts.values()]))
            except Exception as e:  # noqa: BLE001: one failed file costs one row
                rows.append({"path": top.path, "format": fmt, "error": f"{type(e).__name__}: {e}"})
            if fmt == "gltf":
                continue
        for key, nodes in parts.items():
            node = nodes[0]
            if fmt in MAKE and node.kind != "made" and not top.is_leaf:
                continue  # a bought item or a reference is not printed or cut: no file and no row
            try:
                if fmt in ("step", "iges", "gltf"):
                    f = target(fmt, node.path)
                    emit(fmt, node, f, keyed(fmt, node, nodes),
                         doc_writer(fmt, node, f, lambda: [design.shape(node).wrapped]), nodes)
                elif fmt == "brep":
                    f = target(fmt, node.path)
                    emit(fmt, node, f, keyed(fmt, node, nodes), lambda: writers.brep(design.shape(node), f), nodes)
                elif fmt in ("stl", "3mf") and not design.shape(node).solids():
                    rows.append({"path": node.path, "format": fmt, "skipped": "not a solid: nothing to print"})
                elif fmt == "stl":
                    f = target(fmt, node.path)
                    emit(fmt, node, f, keyed(fmt, node, nodes),
                         printable(key, node, lambda: writers.stl(*tri(key), f, node.name)), nodes)
                elif fmt == "3mf":
                    f = target(fmt, node.path)
                    emit(fmt, node, f, keyed(fmt, node, nodes), printable(key, node, lambda: writers.threemf(
                        *tri(key), f, node.name, xde.color_of(node), str(node.meta.get("pn") or ""))), nodes)
                elif fmt == "dxf":
                    if node.kind != "made":
                        rows.append({"path": node.path, "format": fmt, "skipped": "bought"})
                        continue
                    if not top.is_leaf and _family(node.process) == "additive":
                        printed += 1
                        continue  # a printed part is never cut: no file and no row, unless asked by path
                    f = target(fmt, node.path)
                    k = keyed(fmt, node, nodes)
                    was = old.get(f.relative_to(out).as_posix())
                    current = (was and was.get("key") == k and f.is_file()
                               and f.stat().st_size == was.get("bytes"))
                    if current:
                        emit(fmt, node, f, k, lambda: None, nodes)
                        continue
                    shape = design.shape(node)
                    p = dxf.plate(shape) or dxf.flat(shape)
                    if p is not None:
                        emit(fmt, node, f, k, lambda: (dxf.write(p["faces"], f, p["normal"]),
                                                        {"thickness_mm": round(p["t"], 4) if p["t"] else None})[1], nodes)
                        continue
                    kf = k_factor(design, node)
                    s = dxf.sheet(shape, float(kf if kf is not None else K_FACTOR))
                    p = dxf.featured(shape) if s is None else None
                    if p is not None:
                        emit(fmt, node, f, k, lambda: (dxf.write(p["faces"], f, p["normal"], p["secondary"], p["back"]), {
                            "thickness_mm": round(p["t"], 4), "secondary": len(p["secondary"]) + len(p["back"])})[1], nodes)
                        continue
                    if s is None:
                        names.pop(f, None)
                        rows.append({"path": node.path, "format": fmt, "skipped": "not a plate or a bent sheet"})
                        continue
                    emit(fmt, node, f, k, lambda: (dxf.write_flat(s["blank"], s["bends"], f), {
                        "thickness_mm": round(s["t"], 4), "bends": len(s["bends"]),
                        "k_factor": float(kf if kf is not None else K_FACTOR),
                        "k_kind": "design" if kf is not None else "estimate"})[1], nodes)
            except Exception as e:  # noqa: BLE001: one failed part costs one row
                rows.append({"path": node.path, "format": fmt,
                             "error": str(e) if isinstance(e, Unsound) else f"{type(e).__name__}: {e}"})
        if fmt in MAKE and not top.is_leaf and not any(r.get("format") == fmt for r in rows):
            why = "every made part is printed" if printed else "no made parts"
            rows.append({"path": top.path, "format": fmt, "skipped": why})

    if written:
        _manifest(design, out, written)
    return rows


CONFIG_FIELDS = ("set", "swap", "pose", "place")  # what `config save` stores (design.md 9)


def config_names(design: Any) -> list[str]:
    """The saved configs of the design's project, in the order they were saved."""
    saved = design.project.data.get("configs") if design.project is not None else None
    return [k for k, v in saved.items() if isinstance(v, dict)] if isinstance(saved, dict) else []


def build_config(design: Any, name: str) -> Any:
    """The design as saved config `name` makes it, built in memory with the design's own shape cache,
    so parts the config does not change are not built again. The project file is not touched."""
    from ..core import build
    from ..project import Project
    if name not in config_names(design):
        raise ValueError(f"no config {name!r}; configs: {', '.join(config_names(design)) or 'none'}")
    data = json.loads(json.dumps(design.project.data))
    for f in CONFIG_FIELDS:
        data[f] = data["configs"][name].get(f) or {}
    return build(Project(design.project.dir, data), design.provider)


def config_dir(name: str) -> str:
    """A config's folder under `out/configs/`: its name with anything a path could misread replaced."""
    import re
    return re.sub(r"[^\w.-]+", "_", name).lstrip(".") or "_"


def export_configs(design: Any, names: Any, path: str = "", formats: Any = ("step", "stl"), out: Any = None,
                   **kw: Any) -> list[dict]:
    """`export` of each saved config in `names` to `out/configs/<NAME>/`, with its own manifest and
    revision. Each row also has `config`. A config without the node at `path`, or that fails to build,
    is one `error` row; the others are still written."""
    fmts = formats_of(formats)
    out = Path(out) if out is not None else design.project.out
    rows: list[dict] = []
    used: set = set()
    for name in names:
        folder, n = config_dir(name), 1
        while folder in used:  # "a b" and "a_b" both make a_b
            n += 1
            folder = f"{config_dir(name)}~{n}"
        used.add(folder)
        try:
            d = build_config(design, name)
            d.node(path)
            got = export(d, path, fmts, out / "configs" / folder, **kw)
        except (KeyError, ValueError) as e:
            rows.append({"path": path, "format": ",".join(fmts), "config": name, "error": message(e)})
            continue
        rows.extend({**r, "config": name} for r in got)
    return rows


def _read_manifest(out: Path) -> dict:
    try:
        data = json.loads((out / MANIFEST).read_text())
        files = data.get("files", {}) if isinstance(data, dict) else {}
        # a damaged entry is forgotten: its file is written again and the entry replaced
        return {k: v for k, v in files.items() if isinstance(v, dict)} if isinstance(files, dict) else {}
    except (OSError, ValueError):
        return {}


def _manifest(design: Any, out: Path, written: list) -> Path:
    """Merge this export into `out/manifest.json`; entries whose file is gone are dropped."""
    m = out / MANIFEST
    files = {k: v for k, v in _read_manifest(out).items() if (out / k).is_file()}
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    for f, row in written:
        rel = f.relative_to(out).as_posix()
        entry = {k: v for k, v in row.items() if k not in ("file", "cached")}
        entry.update(rev=design.rev, written=files.get(rel, {}).get("written", now) if row.get("cached") else now)
        files[rel] = entry
    project = design.project.name if design.project is not None else design.root.name
    text = json.dumps({"project": project, "rev": design.rev, "units": "mm", "files": dict(sorted(files.items()))},
                      indent=1) + "\n"
    out.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=out, prefix=".manifest.", suffix=".tmp")
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    os.replace(tmp, m)
    return m
