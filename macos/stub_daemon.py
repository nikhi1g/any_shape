"""A stand-in for the project daemon, for testing the macOS shell without the geometry kernel.

`python -m macos.stub_daemon --project DIR` speaks the part of docs/design.md section 6 the shell
uses: it writes `.anyshape/daemon.json`, checks the token and the Host header, serves a page in the
window's colours, answers `/api/ping` and `/api/cmd`, and appends every request to
`.anyshape/stub.log`. SIGTERM stops it. With ANYSHAPE_STUB_CLOSE=1 the page closes its own window
once it has pinged, as a person closing the window would; ANYSHAPE_STUB_POST (a JSON list) is
posted to the app's `anyshape` message handler; ANYSHAPE_STUB_FOCUS=1 puts the focus in a text field;
every key the page sees is logged as `GET /api/key`, and the page keeps (prevents the default of) the
Command keys listed in ANYSHAPE_STUB_KEEP, as the real page keeps Command K for its palette.
What the window tells the page or asks of `window.anyshape` is logged as `GET /api/told`.
With ANYSHAPE_STUB_FRAME=1 the top band turns blue in an animation frame, as a 3D view draws.
ANYSHAPE_STUB_DELAY=S waits S seconds before serving, as a slow first start does; ANYSHAPE_STUB_BUSY=1
answers the ping as a daemon running a command.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import signal
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

PAGE = """<!doctype html><meta charset="utf-8"><meta name="anyshape-token" content="{token}">
<meta name="theme-color" content="#2d333b"><title>stub</title>
<body style="margin:0;background:#22272e;color:#adbac7;font:13px -apple-system,sans-serif">
<div id="band" style="height:40px;background:#2d333b;border-bottom:1px solid #444c56"></div>
<p style="padding:24px" id="s">stub daemon</p>{field}
<script>
const token = document.querySelector('meta[name=anyshape-token]').content;
fetch('/api/ping', {{headers: {{'X-Anyshape-Token': token}}}}).then(r => r.json()).then(j => {{
  document.getElementById('s').textContent = 'pinged ' + j.pid;
  log('shell', JSON.stringify(window.anyshapeShell ?? null));
  for (const m of {posts}) window.webkit?.messageHandlers?.anyshape?.postMessage(m);
  if ({close}) setTimeout(() => window.close(), 300);
  if ({frame}) requestAnimationFrame(() => {{ document.getElementById('band').style.background = '#539bf5'; }});
}});
const log = (what, value) => fetch('/api/told?what=' + what + '&value=' + encodeURIComponent(value), {{headers: {{'X-Anyshape-Token': token}}}});
window.addEventListener('anyshape-shell', () => log('shell', JSON.stringify(window.anyshapeShell)));
window.anyshape = {{act: (id) => log('act', id), tab: (id) => log('tab', id), palette: () => log('palette', ''),
  writeReport: () => log('report', ''), toast: (text) => log('toast', text)}};
window.addEventListener('keydown', (e) => {{
  const kept = e.metaKey && {keep}.includes(e.key.toLowerCase());
  if (kept) e.preventDefault();
  fetch('/api/key?k=' + encodeURIComponent(e.key) + '&meta=' + (+e.metaKey) + '&kept=' + (+kept),
        {{headers: {{'X-Anyshape-Token': token}}}});
}});
</script>"""


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser()
    a.add_argument("--project", required=True)
    args = a.parse_args(argv)
    root = Path(args.project).resolve()
    state = root / ".anyshape"
    state.mkdir(exist_ok=True)
    log = (state / "stub.log").open("a", buffering=1)
    token = secrets.token_urlsafe(24)
    close = "true" if os.environ.get("ANYSHAPE_STUB_CLOSE") == "1" else "false"
    field = '<input id="f" value="abc" autofocus>' if os.environ.get("ANYSHAPE_STUB_FOCUS") == "1" else ""
    posts = json.dumps(json.loads(os.environ.get("ANYSHAPE_STUB_POST") or "[]"))
    frame = "true" if os.environ.get("ANYSHAPE_STUB_FRAME") == "1" else "false"
    keep = json.dumps(list(os.environ.get("ANYSHAPE_STUB_KEEP", "")))

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _ok(self) -> bool:
            host = self.headers.get("Host", "")
            port = self.server.server_address[1]
            if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                return self._send(403, {"error": "host"}) and False
            path, _, query = self.path.partition("?")
            if path == "/":
                return True
            given = self.headers.get("X-Anyshape-Token") or query.partition("token=")[2]
            if given != token:
                return self._send(401, {"error": "token"}) and False
            return True

        def _send(self, code: int, body, kind: str = "application/json") -> bool:
            data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return True

        def do_GET(self):
            ok = self._ok()
            path, _, query = self.path.partition("?")
            rec = {"m": "GET", "path": path, "ok": ok, "token": f"token={token}" in query, "sheet": "sheet=1" in query}
            if path == "/api/key":
                rec = {"m": "KEY", "ok": ok, **{k: v[0] for k, v in parse_qs(query).items()}}
            elif path == "/api/told":
                rec = {"m": "TOLD", "ok": ok, **{k: v[0] for k, v in parse_qs(query, keep_blank_values=True).items()}}
            log.write(json.dumps(rec) + "\n")
            if not ok:
                return
            if path == "/":
                self._send(200, PAGE.format(token=token, close=close, posts=posts, field=field, keep=keep, frame=frame), "text/html; charset=utf-8")
            elif path in ("/api/key", "/api/told"):
                self._send(200, {})
            elif path == "/api/ping":
                self._send(200, {"ok": True, "version": "stub", "project": str(root), "pid": os.getpid(),
                                 "busy": os.environ.get("ANYSHAPE_STUB_BUSY") == "1"})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            ok = self._ok()
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            log.write(json.dumps({"m": "POST", "path": self.path, "ok": ok, "body": body}) + "\n")
            if ok:
                self._send(200, {"code": 0, "out": "", "err": ""})

    time.sleep(float(os.environ.get("ANYSHAPE_STUB_DELAY") or 0))
    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    server.daemon_threads = True
    info = {"pid": os.getpid(), "port": server.server_address[1], "token": token, "version": "stub"}
    tmp = state / "daemon.json.tmp"
    tmp.write_text(json.dumps(info))
    os.replace(tmp, state / "daemon.json")

    def stop(*_):
        log.write(json.dumps({"m": "stop", "pid": os.getpid()}) + "\n")
        try:
            if json.loads((state / "daemon.json").read_text()).get("pid") == os.getpid():
                (state / "daemon.json").unlink()
        except (OSError, ValueError):
            pass
        os._exit(0)

    signal.signal(signal.SIGTERM, stop)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
