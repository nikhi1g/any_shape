"""Shapes, meshes and shape properties by shape key: bounded in memory, kept on disk.

A shape key names geometry exactly (see `evaluate.Keys`), so an entry never goes stale: a changed
part gets a new key and the old entry ages out. One provider per project, shared by every build in
a process, so a rebuild runs only the parts whose key changed.

    .anyshape/cache/shapes/KEY.brep   the shape (OCCT BREP)
    .anyshape/cache/shapes/KEY.json   its ports and the findings of a partial build
    .anyshape/cache/props/KEY.vN.json `measure.shape_props` of the shape, N its PROPS_VERSION
    .anyshape/cache/meshes/KEY.asm1   its tessellation, the ASM1 bytes the window loads
    .anyshape/cache/print/KEY.json    the slicer's grams and hours (fab.printing), under the same bound

Everything here is derived data, rebuilt on demand: the disk bound evicts the oldest files.
"""
from __future__ import annotations

import json
import os
import tempfile
from collections import OrderedDict
from pathlib import Path
from typing import Any

MAX_ITEMS = 4096  # shapes held in memory
MAX_BYTES = 512 << 20  # their size, measured as BREP bytes
MESH_BYTES = 256 << 20  # meshes held in memory, exact array bytes
DISK_BYTES = 2 << 30  # the whole cache folder
PRUNE_EVERY = 256  # writes between checks of the disk bound


class Provider:
    """`shape(key)`, `mesh(key)` and `props(key)` for readers; `get` and `put` for the evaluator."""

    def __init__(self, cache_dir: str | os.PathLike | None = None, max_items: int = MAX_ITEMS,
                 max_bytes: int = MAX_BYTES, mesh_bytes: int = MESH_BYTES, disk_bytes: int = DISK_BYTES):
        self.dir = Path(cache_dir) if cache_dir else None
        self.max_items, self.max_bytes = max_items, max_bytes
        self.mesh_max, self.disk_max = mesh_bytes, disk_bytes
        self._mem: OrderedDict = OrderedDict()  # key -> (shape, ports, notes, nbytes)
        self._bytes = 0
        self._meshes: OrderedDict = OrderedDict()  # key -> Mesh
        self._mesh_bytes = 0
        self._props: OrderedDict = OrderedDict()  # key -> dict
        self._writes = 0
        self.loads = 0  # shapes read back from disk
        if self.dir is not None:
            self.prune()

    # -- evaluator side ------------------------------------------------------------------
    def get(self, key: str) -> tuple | None:
        """(shape, ports, notes) from memory, else from disk, else None."""
        hit = self._mem.get(key)
        if hit is not None:
            self._mem.move_to_end(key)
            return hit[:3]
        got = self._read(key)
        if got is None:
            return None
        self.loads += 1
        self._hold(key, *got)
        return got[:3]

    def put(self, key: str, shape: Any, ports: dict, notes: list = ()) -> None:
        """Keep a freshly built shape. `notes`: findings (dicts) of a partial build, repeated on hits."""
        notes = list(notes)
        size = self._write(key, shape, ports, notes)
        self._hold(key, shape, ports, notes, size)

    def __contains__(self, key: str) -> bool:
        return key in self._mem or (self.dir is not None and self._path("shapes", key, ".brep").is_file())

    def _hold(self, key: str, shape: Any, ports: dict, notes: list, size: int) -> None:
        old = self._mem.pop(key, None)
        if old is not None:
            self._bytes -= old[3]
        self._mem[key] = (shape, ports, notes, size)
        self._bytes += size
        while len(self._mem) > 1 and (len(self._mem) > self.max_items or self._bytes > self.max_bytes):
            _, ev = self._mem.popitem(last=False)
            self._bytes -= ev[3]

    # -- reader side ---------------------------------------------------------------------
    def shape(self, key: str) -> Any:
        hit = self.get(key)
        if hit is None:
            raise KeyError(f"shape {key} is not cached; run anyshape build")
        return hit[0]

    def mesh(self, key: str) -> Any:
        m = self._meshes.get(key)
        if m is not None:
            self._meshes.move_to_end(key)
            return m
        from .mesh import Mesh, tessellate
        p = self._path("meshes", key, ".asm1") if self.dir is not None else None
        try:
            m = Mesh.from_bytes(p.read_bytes()) if p is not None else None
        except (OSError, ValueError):
            m = None
        if m is None:
            m = tessellate(self.shape(key))
            if p is not None:
                _atomic(p, m.to_bytes())
        self._meshes[key] = m
        self._mesh_bytes += m.nbytes
        while len(self._meshes) > 1 and self._mesh_bytes > self.mesh_max:
            _, ev = self._meshes.popitem(last=False)
            self._mesh_bytes -= ev.nbytes
        return m

    def mesh_bytes(self, key: str) -> bytes:
        """ASM1 bytes of a shape's mesh, as served at /api/mesh/KEY."""
        if self.dir is not None:
            try:
                return self._path("meshes", key, ".asm1").read_bytes()
            except OSError:
                pass
        return self.mesh(key).to_bytes()

    def props(self, key: str) -> dict:
        """`anyshape.core.measure.shape_props` of a shape, computed once per key."""
        got = self._props.get(key)
        if got is not None:
            self._props.move_to_end(key)
            return got
        try:  # the version of shape_props in the file name: a later geom fix reaches old projects
            from .measure import PROPS_VERSION as version
        except ImportError:
            version = 0
        p = self._path("props", key, f".v{version}.json") if self.dir is not None else None
        try:
            got = json.loads(p.read_text()) if p is not None else None
        except (OSError, ValueError):
            got = None
        if got is None:
            from .measure import shape_props
            got = shape_props(self.shape(key))
            if p is not None:
                _atomic(p, json.dumps(got, default=_plain).encode())
        self._props[key] = got
        while len(self._props) > self.max_items:
            self._props.popitem(last=False)
        return got

    # -- disk ----------------------------------------------------------------------------
    def _path(self, kind: str, key: str, ext: str) -> Path:
        return self.dir / kind / f"{key}{ext}"

    def _write(self, key: str, shape: Any, ports: dict, notes: list) -> int:
        """Write the shape and its sidecar; return the BREP size, the memory estimate."""
        from OCP.BRepTools import BRepTools
        if self.dir is None:
            return _estimate(shape)
        brep = self._path("shapes", key, ".brep")
        brep.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=brep.parent, suffix=".tmp")
        os.close(fd)
        try:
            if not BRepTools.Write_s(shape.wrapped, tmp):
                raise OSError(f"could not write {brep}")
            _atomic(self._path("shapes", key, ".json"), json.dumps({"ports": ports, "notes": notes}).encode())
            os.replace(tmp, brep)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        self._writes += 1
        if self._writes % PRUNE_EVERY == 0:
            self.prune()
        return brep.stat().st_size

    def _read(self, key: str) -> tuple | None:
        if self.dir is None:
            return None
        brep, side = self._path("shapes", key, ".brep"), self._path("shapes", key, ".json")
        try:
            meta = json.loads(side.read_text())
            size = brep.stat().st_size
        except (OSError, ValueError):
            return None
        from build123d import Shape
        from OCP.BRep import BRep_Builder
        from OCP.BRepTools import BRepTools
        from OCP.TopoDS import TopoDS_Shape
        raw = TopoDS_Shape()
        try:
            BRepTools.Read_s(raw, str(brep), BRep_Builder())
        except Exception:  # noqa: BLE001 -- a damaged file is a miss
            return None
        if raw.IsNull():
            return None
        try:
            os.utime(brep)  # recently used: the disk bound evicts the oldest first
        except OSError:
            pass
        return Shape.cast(raw), meta.get("ports") or {}, meta.get("notes") or [], size

    def prune(self) -> int:
        """Keep the cache folder under its bound, oldest files out first. Returns bytes freed."""
        if self.dir is None or not self.dir.is_dir():
            return 0
        files = []
        for kind in ("shapes", "props", "meshes", "print"):  # print: fab.printing's slicer records
            d = self.dir / kind
            if d.is_dir():
                for e in os.scandir(d):
                    try:
                        st = e.stat()
                        files.append((st.st_mtime, st.st_size, e.path))
                    except OSError:
                        pass
        total = sum(f[1] for f in files)
        if total <= self.disk_max:
            return 0
        freed, goal = 0, total - int(self.disk_max * 0.8)
        for _, size, path in sorted(files):
            if freed >= goal:
                break
            try:
                os.unlink(path)  # derived data: rebuilt on demand
                freed += size
            except OSError:
                pass
        return freed

    def clear_memory(self) -> None:
        self._mem.clear()
        self._meshes.clear()
        self._props.clear()
        self._bytes = self._mesh_bytes = 0


def _atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _estimate(shape: Any) -> int:
    """Memory of a shape not written to disk: about 2 KB per face, the BREP size of simple faces."""
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    n, ex = 0, TopExp_Explorer(shape.wrapped, TopAbs_FACE)
    while ex.More():
        n += 1
        ex.Next()
    return 2048 * max(1, n)


def _plain(v: Any) -> Any:
    try:
        return float(v)
    except (TypeError, ValueError):
        return str(v)


_PROVIDERS: OrderedDict = OrderedDict()  # project dir -> Provider; the last few projects only
MAX_PROJECTS = 4


def provider_for(project: Any) -> Provider:
    """The process-wide provider of `project`, so a rebuild reuses every unchanged shape."""
    d = Path(project.dir)
    p = _PROVIDERS.get(d)
    if p is None:
        p = _PROVIDERS[d] = Provider(d / ".anyshape" / "cache")
        while len(_PROVIDERS) > MAX_PROJECTS:
            _PROVIDERS.popitem(last=False)
    _PROVIDERS.move_to_end(d)
    return p
