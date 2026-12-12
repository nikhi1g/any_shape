"""Small pictures of parts for the window: one PNG per shape key, or per library key, kept on disk.

    .anyshape/cache/thumbs/HASH.png

`GET /api/thumb/SHAPE_KEY` draws the first part of the open design with that key, alone, in the
colour the design gives it; `GET /api/thumb/lib/KEY` draws a library entry at its catalog size.
Everything here is derived data, rebuilt on demand: the folder is held under its byte bound,
the least recently read files out first (a read touches the file).
"""
from __future__ import annotations

import hashlib
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

SIZE = (192, 144)  # twice the size the tree shows it, for sharp screens
DISK_BYTES = 16 << 20  # about 5000 pictures: 2.4 to 4 kB each, measured on three library parts
VERSION = "1"  # bump when the picture changes for the same key


class Thumbs:
    """The disk cache of pictures, bounded by the bytes in its folder. Thread safe."""

    def __init__(self, cache_dir: str | os.PathLike, max_bytes: int = DISK_BYTES, size: tuple = SIZE):
        self.dir = Path(cache_dir)
        self.max = int(max_bytes)
        self.size = (int(size[0]), int(size[1]))
        self._lock = threading.Lock()

    def path(self, tag: str) -> Path:
        h = hashlib.sha256(f"{VERSION}\0{self.size[0]}x{self.size[1]}\0{tag}".encode()).hexdigest()[:32]
        return self.dir / f"{h}.png"

    def get(self, tag: str, make: Callable[[], bytes | None]) -> bytes | None:
        """The picture filed under `tag`, else `make()`'s, kept; None when `make` has none."""
        f = self.path(tag)
        try:
            b = f.read_bytes()
            os.utime(f)  # recently read: the bound evicts the oldest first
            return b
        except OSError:
            pass
        b = make()
        if not b:
            return None
        self.dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, suffix=".tmp")
        with os.fdopen(fd, "wb") as fh:
            fh.write(b)
        os.replace(tmp, f)
        self.prune()
        return b

    def bytes(self) -> int:
        return sum(s for _, s, _ in self._files())

    def _files(self) -> list[tuple[float, int, str]]:
        out = []
        try:
            for e in os.scandir(self.dir):
                if e.name.endswith(".png"):
                    try:
                        st = e.stat()
                        out.append((st.st_mtime, st.st_size, e.path))
                    except OSError:
                        pass
        except OSError:
            pass
        return out

    def prune(self) -> int:
        """Hold the folder under its bound: past it, the oldest files go until 80% is left. Bytes freed."""
        with self._lock:
            files = self._files()
            total = sum(f[1] for f in files)
            if total <= self.max:
                return 0
            freed, goal = 0, total - int(self.max * 0.8)
            for _, size, path in sorted(files):
                if freed >= goal:
                    break
                try:
                    os.unlink(path)  # derived data, drawn again on demand (as anyshape.core.cache does)
                    freed += size
                except OSError:
                    pass
            return freed


def _draw(design: Any, path: str, size: tuple, scratch: Path) -> bytes | None:
    from ..render import RenderCrash, RenderError, thumbnails
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch, prefix=".draw") as d:
        try:
            files = thumbnails(design, path, size=size, out=d)
        except RenderCrash:  # an error of the machine, not a part with nothing to draw
            raise
        except RenderError:
            return None
        return Path(files[0]).read_bytes() if files else None


def _colour(design: Any, node: Any) -> str:
    """What the picture's colour comes from: the node's kind and its own or nearest assembly's colour."""
    c, parts = None, node.path.split("/")
    for k in range(len(parts), -1, -1):
        try:
            c = (design.node("/".join(parts[:k])).meta or {}).get("color")
        except KeyError:
            c = None
        if c:
            break
    return f"{node.kind}|{c}"


# ponytail: a picture not yet on disk holds the daemon's one work thread, between commands, while its
# mesh is made and the render process draws it, so the first search of 40 library rows queues up to 40
# drawings (one doorstop part: 0.29 s, measured once). Trigger: commands waiting behind pictures.
# Upgrade: make the mesh on the work thread and wait for the drawing on the request's own.
def part(design: Any, key: str, cache: Thumbs, on_main: Callable = lambda fn: fn()) -> bytes | None:
    """The picture of the first part of `design` with shape key `key`; None when no part has it."""
    node = next((n for n in design.walk() if n.is_leaf and n.shape_key == key), None)
    if node is None:
        return None
    return cache.get(f"shape\0{key}\0{_colour(design, node)}",
                     lambda: on_main(lambda: _draw(design, node.path, cache.size, cache.dir)))


def library(key: str, cache: Thumbs, on_main: Callable = lambda fn: fn()) -> bytes | None:
    """The picture of a library entry (`lib KEY`) at its catalog size; None for an unknown key."""
    from ..lib import catalog
    try:
        e = catalog.lookup(key)
    except KeyError:
        return None

    def make() -> bytes | None:
        from ..model import Design
        ref = e["category"] == "reference"
        d, p, _ = catalog.resolve("reference" if ref else "bought", e["key"])
        out = d.fn(**d.resolve(p))
        shape = out[0] if isinstance(out, tuple) else out
        design = Design.of({"part": (shape, {"kind": "reference" if ref else "bought", "key": e["key"]})},
                           name=e["key"])
        return _draw(design, "part", cache.size, cache.dir)

    return cache.get(f"lib\0{e['key']}", lambda: on_main(make))
