"""A fixture server for developing the viewport without the daemon. Standard library only.

    tools/py anyshape/app/ui/view/dev/serve.py [--port 8765]

It serves the window's static files under /ui/, the dev page at /, and the daemon's endpoints
(docs/design.md section 6) over a fixture scene with procedural meshes: /api/scene?n=N,
/api/mesh/KEY, /api/events. /api/cmd and /api/ui/reply are recorded in `posts`; POST /dev/emit
{event, data} sends an event to every open page.

ponytail: no token, no Host check and no project: it is a fixture for the view owner, never the
application. When the app daemon is running, point the dev page at it instead.
"""
from __future__ import annotations

import argparse
import functools
import json
import math
import queue
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

UI = Path(__file__).resolve().parents[2]  # anyshape/app/ui
TYPES = {".js": "text/javascript", ".html": "text/html", ".css": "text/css", ".json": "application/json",
         ".svg": "image/svg+xml", ".png": "image/png", ".md": "text/plain"}


# -- ASM1 meshes, built by hand: a box and a cylinder with their B-rep faces and edges ---------
def asm1(pos, nrm, tris, tri_face, segs, seg_edge, faces, edges) -> bytes:
    xs, ys, zs = pos[0::3], pos[1::3], pos[2::3]
    head = json.dumps({"v": len(pos) // 3, "t": len(tris) // 3, "s": len(segs) // 6, "faces": faces,
                       "edges": edges, "bbox": [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)]}).encode()
    head += b" " * (-len(head) % 4)
    return b"".join([b"ASM1", struct.pack("<I", len(head)), head, struct.pack(f"<{len(pos)}f", *pos),
                     struct.pack(f"<{len(nrm)}f", *nrm), struct.pack(f"<{len(tris)}I", *tris),
                     struct.pack(f"<{len(tri_face)}I", *tri_face), struct.pack(f"<{len(segs)}f", *segs),
                     struct.pack(f"<{len(seg_edge)}I", *seg_edge)])


def box(sx: float, sy: float, sz: float) -> bytes:
    """Centred in X and Y, sitting on Z = 0: faces +X -X +Y -Y +Z -Z are 0..5, edges 0..11."""
    hx, hy = sx / 2, sy / 2
    c = (0.0, 0.0, sz / 2)
    half = {0: hx, 1: hy, 2: sz / 2}
    # (normal, u, v) with u x v = normal, so each quad winds counter-clockwise seen from outside
    frames = [((1, 0, 0), 1, 2), ((-1, 0, 0), 2, 1), ((0, 1, 0), 2, 0), ((0, -1, 0), 0, 2),
              ((0, 0, 1), 0, 1), ((0, 0, -1), 1, 0)]
    pos, nrm, tris, tf = [], [], [], []
    for f, (n, u, v) in enumerate(frames):
        a = n.index(1) if 1 in n else n.index(-1)
        base = len(pos) // 3
        for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            p = list(c)
            p[a] += n[a] * half[a]
            p[u] += su * half[u]
            p[v] += sv * half[v]
            pos += p
            nrm += list(map(float, n))
        tris += [base, base + 1, base + 2, base, base + 2, base + 3]
        tf += [f, f]
    segs, se = [], []
    lo, hi = (-hx, -hy, 0.0), (hx, hy, sz)
    for axis in range(3):
        o1, o2 = [i for i in range(3) if i != axis]
        for s1 in (lo[o1], hi[o1]):
            for s2 in (lo[o2], hi[o2]):
                p, q = [0.0] * 3, [0.0] * 3
                p[o1] = q[o1] = s1
                p[o2] = q[o2] = s2
                p[axis], q[axis] = lo[axis], hi[axis]
                se.append(len(se))
                segs += p + q
    return asm1(pos, nrm, tris, tf, segs, se, 6, 12)


def cylinder(d: float, h: float, n: int = 48) -> bytes:
    """Axis Z, base on Z = 0. Faces: side 0, top 1, bottom 2. Edges: top 0, bottom 1, seam 2."""
    r = d / 2
    pos, nrm, tris, tf, segs, se = [], [], [], [], [], []
    ring = [(math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i in range(n + 1)]
    for cx, cy in ring:  # side: bottom then top vertex per angle
        pos += [r * cx, r * cy, 0.0, r * cx, r * cy, h]
        nrm += [cx, cy, 0.0, cx, cy, 0.0]
    for i in range(n):
        b0, t0, b1, t1 = 2 * i, 2 * i + 1, 2 * i + 2, 2 * i + 3
        tris += [b0, b1, t1, b0, t1, t0]
        tf += [0, 0]
    for face, z, nz in ((1, h, 1.0), (2, 0.0, -1.0)):
        centre = len(pos) // 3
        pos += [0.0, 0.0, z]
        nrm += [0.0, 0.0, nz]
        for cx, cy in ring[:n]:
            pos += [r * cx, r * cy, z]
            nrm += [0.0, 0.0, nz]
        for i in range(n):
            a, b = centre + 1 + i, centre + 1 + (i + 1) % n
            tris += [centre, a, b] if nz > 0 else [centre, b, a]
            tf.append(face)
    for edge, z in ((0, h), (1, 0.0)):
        for i in range(n):
            (ax, ay), (bx, by) = ring[i], ring[i + 1]
            segs += [r * ax, r * ay, z, r * bx, r * by, z]
            se.append(edge)
    segs += [r, 0.0, 0.0, r, 0.0, h]
    se.append(2)
    return asm1(pos, nrm, tris, tf, segs, se, 3, 3)


@functools.lru_cache(maxsize=64)
def mesh(key: str) -> bytes:
    kind, _, dims = key.partition("-")
    nums = [float(x) for x in dims.split("x")]
    if kind == "box" and len(nums) == 3:
        return box(*nums)
    if kind == "cyl" and len(nums) == 2:
        return cylinder(*nums)
    raise KeyError(key)


# -- the fixture scene ------------------------------------------------------------------------
def translate(x, y, z):
    return [1.0, 0, 0, x, 0, 1.0, 0, y, 0, 0, 1.0, z, 0, 0, 0, 1.0]


def node(path, kind, key=None, world=None, children=(), **extra):
    w = world or translate(0, 0, 0)
    return {"path": path, "name": path.rsplit("/", 1)[-1] or "fixture", "kind": kind, "definition": extra.pop("definition", ""),
            "doc": "", "params": {}, "param_spec": [], "overridden": [], "local": w, "world": w, "ports": {},
            "joint": None, "material": None, "process": None, "key": None, "shape_key": key, "qty": 1,
            "meta": extra.pop("meta", {}), "props": {}, "children": list(children), "n_children": len(children)}


def scene(n: int = 0, rev: str = "r1") -> dict:
    """A small machine by default: a base, four posts, a top, a bracket assembly. `n`: a grid of n parts."""
    if n:
        side = math.ceil(math.sqrt(n))
        kids = [node(f"p{i}", "made", "box-16x16x10" if i % 2 else "cyl-14x18",
                     translate((i % side) * 24.0, (i // side) * 24.0, 0)) for i in range(n)]
        root = node("", "assembly", children=kids)
    else:
        posts = [node(f"frame/post_{i}", "made", "cyl-16x120", translate(x, y, 10))
                 for i, (x, y) in enumerate([(-80, -45), (80, -45), (80, 45), (-80, 45)])]
        frame = node("frame", "assembly", children=[node("frame/base", "made", "box-200x120x10"), *posts,
                                                    node("frame/top", "made", "box-200x120x8", translate(0, 0, 130))])
        bracket = node("bracket", "assembly", world=translate(0, 0, 138), children=[
            node("bracket/plate", "made", "box-60x40x6", translate(0, 0, 138), definition="shape:plate",
                 meta={"color": "#6cb6ff", "ops": [
                {"id": "a1", "op": "box", "size": [60, 40, 6], "pos": [0, 0, 0]},
                {"id": "a2", "op": "cylinder", "d": 8, "h": 6, "pos": [20, 0, 0], "hole": True}]}),
            node("bracket/motor", "bought", "cyl-36x50", translate(0, 0, 144))])
        cart = node("cart", "reference", "box-60x60x60", translate(170, 0, 0))
        root = node("", "assembly", children=[frame, bracket, cart])
    return {"rev": rev, "project": {"name": "fixture", "dir": "", "budget_usd": 400}, "root": root, "findings": []}


# -- HTTP ---------------------------------------------------------------------------------------
class Fixture(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int = 0, project: str | Path | None = None):
        super().__init__(("127.0.0.1", port), Handler)
        self.project = Path(project).resolve() if project else None  # a real design, built headless
        self.host = None
        self.build_lock = threading.Lock()  # the geometry kernel builds one thing at a time
        self.posts: list = []  # (path, json body) of every POST
        self.subscribers: set = set()  # one queue per open event stream
        self.lock = threading.Lock()
        self.n = 0
        self.rev = 1

    def emit(self, event: str, data: dict) -> None:
        with self.lock:
            subs = list(self.subscribers)
        for q in subs:
            q.put((event, data))

    def design(self):
        """The real design of `project`, rebuilt when its files change."""
        from anyshape.context import HeadlessHost
        from anyshape.project import Project
        with self.build_lock:
            self.host = self.host or HeadlessHost()
            return self.host.design(Project.load(self.project))

    def real_scene(self) -> dict:
        d = self.design()
        return {"rev": d.rev, "project": {"name": d.project.name, "dir": str(d.project.dir), "budget_usd": d.project.budget_usd},
                "root": d.root.to_dict(), "findings": [f.to_dict() for f in d.findings]}

    def real_mesh(self, key: str) -> bytes:
        d = self.design()
        node = next((n for n in d.root.walk() if n.shape_key == key), None)
        if node is None:
            raise KeyError(key)
        with self.build_lock:
            return d.mesh(node).to_bytes()

    def close(self) -> None:
        self.emit("_close", {})
        self.shutdown()
        self.server_close()


class Handler(BaseHTTPRequestHandler):
    server: Fixture

    def log_message(self, *a):  # quiet
        pass

    def send(self, code: int, body: bytes, ctype: str, cache: str = "no-store") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def json(self, obj, code: int = 200) -> None:
        self.send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/":
            return self.file(UI / "view/dev/index.html")
        if u.path.startswith("/ui/"):
            return self.file(UI / u.path[4:])
        if u.path == "/api/scene" and self.server.project:
            return self.json(self.server.real_scene())
        if u.path.startswith("/api/mesh/") and self.server.project:
            try:
                return self.send(200, self.server.real_mesh(u.path[10:]), "application/octet-stream")
            except KeyError:
                return self.json({"error": "no such mesh"}, 404)
        if u.path == "/api/scene":
            n = int(q.get("n", [self.server.n])[0])
            return self.json(scene(n, f"r{self.server.rev}"))
        if u.path.startswith("/api/mesh/"):
            try:
                return self.send(200, mesh(u.path[10:]), "application/octet-stream", "public, max-age=31536000, immutable")
            except (KeyError, ValueError):
                return self.json({"error": "no such mesh"}, 404)
        if u.path == "/api/events":
            return self.events()
        if u.path == "/api/ping":
            return self.json({"ok": True, "version": "fixture", "project": "fixture", "pid": 0})
        self.json({"error": "not found"}, 404)

    def do_POST(self):  # noqa: N802
        u = urlparse(self.path)
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        self.server.posts.append((u.path, body))
        if u.path == "/dev/emit":
            self.server.emit(body["event"], body.get("data", {}))
            return self.json({"ok": True})
        if u.path == "/dev/n":
            self.server.n = int(body.get("n", 0))
            self.server.rev += 1
            self.server.emit("scene", {"rev": f"r{self.server.rev}"})
            return self.json({"ok": True})
        if u.path == "/api/cmd":
            return self.json({"code": 0, "out": "", "err": ""})
        if u.path == "/api/ui/reply":
            return self.json({"ok": True})
        self.json({"error": "not found"}, 404)

    def file(self, path: Path) -> None:
        path = path.resolve()
        if UI not in path.parents or not path.is_file():
            return self.json({"error": "not found"}, 404)
        self.send(200, path.read_bytes(), TYPES.get(path.suffix, "application/octet-stream"))

    def events(self) -> None:
        q: queue.Queue = queue.Queue(maxsize=256)
        with self.server.lock:
            self.server.subscribers.add(q)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b": open\n\n")
            self.wfile.flush()
            while True:
                try:
                    event, data = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
                    continue
                if event == "_close":
                    return
                self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            with self.server.lock:
                self.server.subscribers.discard(q)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--n", type=int, default=0, help="a grid of N parts instead of the small machine")
    ap.add_argument("--project", help="serve a real design folder, built headless, instead of the fixture")
    a = ap.parse_args()
    srv = Fixture(a.port, a.project)
    srv.n = a.n
    print(f"http://127.0.0.1:{srv.server_address[1]}/")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
