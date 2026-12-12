"""Drive the installed Chrome headless over the DevTools protocol: load a page, wait, read it, shoot it.

    tools/slot tools/py anyshape/app/ui/view/dev/chrome.py URL [--png out.png] [--wait EXPR]

Run it through `tools/slot`: a browser is heavy. Profiles come from a pool of eight folders, each held
by a lock while a browser uses it: runs side by side never share one, and nothing piles up.
"""
from __future__ import annotations

import argparse
import base64
import fcntl
import json
import subprocess
import time
import urllib.request
from pathlib import Path

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PROFILE = Path("/tmp/anyshape-view-chrome")  # the pool is PROFILE-0 .. PROFILE-7


def _profile():
    """A free profile folder of the pool and the open lock file that holds it."""
    for i in range(8):
        d = Path(f"{PROFILE}-{i}")
        d.mkdir(exist_ok=True)
        f = open(d / ".anyshape-lock", "a")  # noqa: SIM115 - held until the browser is gone
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return d, f
        except OSError:
            f.close()
    raise RuntimeError("all eight browser profiles are in use")


class Page:
    def __init__(self, ws):
        self.ws = ws
        self.n = 0

    def call(self, method: str, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv(timeout=60))
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def eval(self, expr: str):
        r = self.call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("text", "exception"))
        return r.get("result", {}).get("value")


def run(url: str, png: str | Path | None = None, wait: str = "document.title === 'done'",
        read: str = "document.getElementById('result') && document.getElementById('result').textContent",
        size: tuple = (1280, 800), timeout: float = 90.0, gpu: bool = False, drive=None) -> dict:
    """Load `url`, wait until `wait` is true, return {"value": read}; shoot to `png`.

    `drive(page)`, when given, then sends it real input (Input.dispatch...Event) and is returned as "value".
    `gpu=False` renders in software (SwiftShader), the same on every machine; `gpu=True` uses Metal.
    """
    from websockets.sync.client import connect

    profile, held = _profile()
    port_file = profile / "DevToolsActivePort"
    stale = port_file.read_text() if port_file.exists() else None  # the last run's port, until Chrome rewrites it
    t_start = time.time()
    proc = subprocess.Popen(
        [CHROME, "--headless=new", f"--user-data-dir={profile}", "--remote-debugging-port=0", "--no-first-run",
         "--no-default-browser-check", "--disable-extensions",
         *(["--use-angle=metal", "--ignore-gpu-blocklist"] if gpu else ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]),
         "--hide-scrollbars", f"--window-size={size[0]},{size[1]}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        targets = None
        while targets is None:
            if proc.poll() is not None or time.time() - t_start > 30:
                raise RuntimeError("chrome did not start")
            text = port_file.read_text() if port_file.exists() else None
            if text and (text != stale or port_file.stat().st_mtime > t_start):
                try:
                    targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{int(text.split()[0])}/json", timeout=5))
                except (OSError, ValueError):
                    targets = None
            time.sleep(0.1)
        page_ws = next(t["webSocketDebuggerUrl"] for t in targets if t.get("type") == "page")
        with connect(page_ws, max_size=None, open_timeout=10) as ws:
            page = Page(ws)
            page.call("Runtime.enable")
            page.call("Emulation.setDeviceMetricsOverride", width=size[0], height=size[1], deviceScaleFactor=1, mobile=False)
            page.call("Page.navigate", url=url)
            deadline = time.time() + timeout
            while time.time() < deadline:
                try:
                    if page.eval(f"!!({wait})"):
                        break
                except RuntimeError:
                    pass
                time.sleep(0.2)
            else:
                raise TimeoutError(f"page did not reach `{wait}` in {timeout:.0f} s")
            value = drive(page) if drive else page.eval(read) if read else None
            if png:
                shot = page.call("Page.captureScreenshot", format="png")
                Path(png).write_bytes(base64.b64decode(shot["data"]))
            return {"value": value}
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(5)
        held.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("url")
    ap.add_argument("--png")
    ap.add_argument("--wait", default="document.title === 'done'")
    ap.add_argument("--size", default="1280x800")
    ap.add_argument("--gpu", action="store_true", help="render with Metal instead of software")
    a = ap.parse_args()
    w, h = (int(x) for x in a.size.split("x"))
    print(json.dumps(run(a.url, a.png, a.wait, size=(w, h), gpu=a.gpu)))


if __name__ == "__main__":
    main()
