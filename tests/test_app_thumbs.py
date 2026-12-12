"""Part pictures for the window: GET /api/thumb/KEY and its disk cache, bounded by bytes.

The bound test is pure Python; the route test draws with the geometry kernel and the renderer:
`tools/slot tools/py -m pytest -q tests/test_app_thumbs.py`.
"""
from __future__ import annotations

import threading
import time

import numpy as np
import pytest

from anyshape import app
from anyshape.app.thumbs import Thumbs
from anyshape.project import Project


def test_the_cache_holds_its_bound_and_keeps_what_was_read(tmp_path):
    made = []

    def make(n):
        def f():
            made.append(n)
            return bytes([n % 256]) * 1000
        return f

    c = Thumbs(tmp_path / "thumbs", max_bytes=10_000)
    assert c.get("a", make(0)) == b"\x00" * 1000 and c.get("a", make(99)) == b"\x00" * 1000
    assert made == [0]  # the second read is the file on disk
    assert c.get("none", lambda: None) is None and not c.path("none").exists()
    for i in range(1, 40):
        c.get(f"k{i}", make(i))
        c.get("a", make(99))  # read again each time: the oldest by use, not by birth, go first
        assert c.bytes() <= 10_000
    assert 99 not in made and c.path("a").exists() and c.path("k39").exists()
    assert not c.path("k1").exists()
    assert not [p for p in c.dir.iterdir() if p.suffix != ".png"], "no temporary file is left"


@pytest.fixture
def served(tmp_path):
    """A daemon answering HTTP on a thread, its commands and drawings on the caller's thread."""
    from build123d import Box, Cylinder

    from anyshape.app.daemon import Daemon
    from anyshape.model import Design

    d = tmp_path / "proj"
    Project(d, {"name": "proj", "budget_usd": 10}).save()

    def build(project):
        return Design.of({"block": Box(30, 20, 10), "pin": (Cylinder(4, 30), {"meta": {"color": "#e5534b"}})},
                         name="proj", project=project)

    daemon = Daemon(d, build=build)
    t = threading.Thread(target=daemon.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    yield daemon
    daemon.server.shutdown()
    daemon.server.server_close()
    t.join(5)


def test_the_route_draws_a_part_and_a_library_entry_once(served):
    from PIL import Image
    import io

    d = served
    t0 = time.perf_counter()
    png = d.thumb_bytes("block")  # drawn here, on the main thread, as the daemon's own loop does
    first = time.perf_counter() - t0
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    with Image.open(io.BytesIO(png)) as im:
        assert im.size == d.thumbs.size
        px = np.asarray(im.convert("RGB")).reshape(-1, 3)
        assert len(np.unique(px, axis=0)) > 8, "the part is drawn, not an empty frame"
    t0 = time.perf_counter()
    code, body = app.http(d.port, "GET", "/api/thumb/block", d.token)
    assert code == 200 and body == png and time.perf_counter() - t0 < first  # from the disk, not drawn again
    assert d.thumb_bytes("pin") != png  # a part of its own colour, a picture of its own
    lib = d.thumb_bytes("lib/m3_shcs")
    assert lib[:4] == b"\x89PNG" and lib != png
    assert app.http(d.port, "GET", "/api/thumb/lib/m3_shcs", d.token) == (200, lib)
    code, body = app.http(d.port, "GET", "/api/thumb/nope", d.token)
    assert code == 404 and b"nope" in body
    assert app.http(d.port, "GET", "/api/thumb/lib/no_such_entry", d.token)[0] == 404
    assert app.http(d.port, "GET", "/api/thumb/block", "wrong")[0] == 401
    files = [f for f in d.thumbs.dir.iterdir()]
    assert sorted(f.suffix for f in files) == [".png"] * 3, files
    assert d.thumbs.dir == d.dir / ".anyshape" / "cache" / "thumbs" and d.thumbs.bytes() <= d.thumbs.max
