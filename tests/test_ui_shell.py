"""The window's shell, run in headless Chrome on the fixture (`?mock`): it boots, every panel
renders, and the controls send the verbs an agent would type.

Run through the slot: `tools/slot tools/py -m pytest tests/test_ui_shell.py`.
`python tests/test_ui_shell.py OUT.png [WIDTHxHEIGHT] [JS]` saves a screenshot for a person to look at.
"""
from __future__ import annotations

import functools
import html
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "anyshape" / "app"
CHROME = next((p for p in (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    shutil.which("google-chrome") or "", shutil.which("chromium") or "") if p and Path(p).exists()), None)

pytestmark = pytest.mark.skipif(CHROME is None, reason="no Chrome on this machine")


def _png(w: int = 12, h: int = 9, rgb: tuple = (83, 155, 245)) -> bytes:
    """A plain picture, for the fixture's part pictures."""
    import struct
    import zlib

    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


PNG = _png()


class Quiet(SimpleHTTPRequestHandler):
    script = ""  # a module run after boot, injected into index.html by this test server only

    def log_message(self, *a):
        pass

    api = None  # a RealDesign answering /api/ requests, or None for the fixture

    def _send(self, code: int, body: bytes, ctype: str = "application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.api and self.path == "/api/cmd":
            import json
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            return self._send(200, json.dumps(self.api.cmd(req["argv"])).encode())
        self._send(404, b"{}")

    def do_GET(self):
        if not self.api and self.path.startswith("/api/thumb/"):  # the fixture's pictures: all but the wheel's
            return self._send(404, b"{}") if "wheel_160_pu" in self.path else self._send(200, PNG, "image/png")
        if self.api and self.path.startswith("/api/"):
            code, body = self.api.get(self.path)
            kind = "/api/mesh/" in self.path and "application/octet-stream" or "/api/thumb/" in self.path and code == 200 and "image/png"
            return self._send(code, body, kind or "application/json")
        if self.path.split("?")[0] != "/ui/index.html" or not self.script:
            return super().do_GET()
        body = (APP / "ui" / "index.html").read_text().replace("</body>", (
            "<script type=\"module\">await new Promise(r => { const t = setInterval(() => "
            "{ if (document.body.dataset.ready) { clearInterval(t); r(); } }, 20); });\n"
            f"{self.script}\ndocument.body.dataset.done = '1';</script></body>")).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def served(script: str = "", api=None):
    """The `app/` folder over HTTP on a free port, in this process; stopped on exit."""
    handler = type("Handler", (Quiet,), {"script": script, "api": api})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=str(APP)))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(5)


def chrome(url: str, *, shot: str | None = None, size: str = "1200,800", budget: int = 4000) -> str:
    """Load `url` headless; return the DOM after `budget` ms of virtual time, or save a PNG."""
    with tempfile.TemporaryDirectory() as prof:
        args = [CHROME, "--headless=new", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-first-run",
                "--no-default-browser-check",
                f"--user-data-dir={prof}", f"--window-size={size}", "--hide-scrollbars",
                f"--virtual-time-budget={budget}"]
        args += [f"--screenshot={shot}"] if shot else ["--dump-dom"]
        r = subprocess.run(args + [url], capture_output=True, text=True, timeout=60)
    return r.stdout


def page(js: str = "", api=None, **kw) -> str:
    """The window on the fixture (or on `api`); `js` (a module body) runs after boot, before the DOM is read."""
    with served(js, api) as base:
        return chrome(f"{base}/ui/index.html" + ("" if api else "?mock"), **kw)


@pytest.fixture(scope="module")
def dom() -> str:
    return page()


def test_boots_on_the_fixture(dom):
    assert 'data-ready="1"' in dom


def test_every_panel_renders(dom):
    for el in ("top", "tree", "palette", "inspector", "bottom"):
        m = re.search(rf'<(header|section|aside) id="{el}"[^>]*>(.*?)</\1>', dom, re.S)
        assert m and m.group(2).strip(), f"#{el} is empty"


def run_js(js: str, api=None, **kw) -> dict:
    """Run `js` in the window on the fixture; it sets `out` (any JSON) and every verb sent is kept."""
    import json
    dom = page(api=api, **kw, js="""
const sent = [];
const raw = anyshape.api.cmd;
anyshape.api.cmd = async (argv, o) => { sent.push(argv.map(String)); return raw(argv, o); };
const wait = (ms = 150) => new Promise(r => setTimeout(r, ms));
const $ = (s) => document.querySelector(s);
let out = null;
""" + js + """
document.body.setAttribute('data-out', JSON.stringify({sent, out}));
""")
    m = re.search(r'data-out="([^"]*)"', dom)
    assert m, "the script did not finish"
    return json.loads(html.unescape(m.group(1)))


def test_slider_commit_sends_set():
    r = run_js("""
anyshape.select(['hook']);
await wait();
const s = $('#inspector input[type=range]');
s.value = 150; s.dispatchEvent(new Event('change'));
await wait();
out = anyshape.store.get('scene').root.children.find(c => c.name === 'hook').params.reach;
""")
    assert ["set", "hook.reach=150"] in r["sent"]
    assert r["out"] == 150


def test_root_parameter_and_reset():
    r = run_js("""
anyshape.select([]);
await wait();
$('#inspector .reset[aria-label="Reset wheel_d"]').click();
await wait();
out = anyshape.store.get('scene').root.overridden;
""")
    assert ["unset", ".wheel_d"] in r["sent"]
    assert r["out"] == []


def test_joint_slider_sends_pose():
    r = run_js("""
anyshape.select(['hook']);
await wait();
const s = [...document.querySelectorAll('#inspector .insp-sec')].find(x => x.textContent.startsWith('Joint')).querySelector('input[type=range]');
s.value = 45; s.dispatchEvent(new Event('change'));
await wait();
""")
    assert ["pose", "hook=45"] in r["sent"]


def test_feature_list_edits():
    r = run_js("""
anyshape.select(['bracket']);
await wait(300);
const ops = document.querySelectorAll('#inspector .op');
ops[1].querySelector('button[title="Make it solid"]').click();
await wait(300);
document.querySelectorAll('#inspector .op')[3].querySelector('button[title="Move up"]').click();
await wait(300);
const add = $('#inspector select[aria-label="Add a modifier"]');
add.value = 'chamfer'; add.dispatchEvent(new Event('change'));
await wait(300);
document.querySelectorAll('#inspector .op')[0].querySelector('button[title="Delete"]').click();
await wait(300);
out = [...document.querySelectorAll('#inspector .op-name')].map(e => e.textContent);
""")
    assert ["shape", "edit", "bracket", "a2", "hole=false"] in r["sent"]
    assert ["shape", "mv", "bracket", "a4", "2"] in r["sent"]
    assert ["shape", "add", "bracket", "chamfer", "d=1", "edges=all"] in r["sent"]
    assert ["shape", "del", "bracket", "a1"] in r["sent"]
    assert r["out"][:3] == ["cylinder", "fillet", "extrude"]


def test_primitive_click_builds_a_shape():
    r = run_js("""
anyshape.select([]);
[...document.querySelectorAll('.tile')].find(b => b.textContent === 'cylinder').click();
await wait(500);
out = {sel: anyshape.store.get('selection').paths, rows: [...document.querySelectorAll('#tree .row')].map(r => r.dataset.path)};
""")
    edits = [a for a in r["sent"] if a[0] in ("shape", "add") and a[1] not in ("show", "list")]
    assert edits == [] and ["batch", "--one-step", "--", "shape new cylinder1", "shape add cylinder1 cylinder d=20 h=20",
                            "add / cylinder1 shape:cylinder1 pos=760,0,0"] in r["sent"], r["sent"]  # one undo step
    assert r["out"]["sel"] == ["cylinder1"] and "cylinder1" in r["out"]["rows"]


def test_tree_search_zoom_and_hide():
    r = run_js("""
const s = $('#tree input[type=search]');
s.value = 'motor'; s.dispatchEvent(new Event('input'));
await wait();
const found = [...document.querySelectorAll('#tree .row')].map(r => r.dataset.path);
s.value = ''; s.dispatchEvent(new Event('input'));
await wait();
$('#tree .row[data-path="drive"]').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}));
await wait();
const zoomed = [...document.querySelectorAll('#tree .row')].map(r => r.dataset.path);
$('#tree .row[data-path="drive/wheel_l"] .eye').click();
await wait();
out = {found, zoomed, hidden: [...anyshape.store.get('hidden')], crumbs: $('#tree .crumbs').textContent};
""")
    assert r["out"]["found"] == ["drive", "drive/motor_l", "drive/motor_r"]
    assert r["out"]["zoomed"] == ["drive/wheel_l", "drive/wheel_r", "drive/motor_l", "drive/motor_r"]
    assert r["out"]["hidden"] == ["drive/wheel_l"]
    assert r["out"]["crumbs"] == "cart_mover/drive"


def test_console_runs_any_verb_and_shows_every_command():
    r = run_js("""
anyshape.tab('console');
const i = $('.cmd-bar input');
i.value = 'set "hook.lip=20"'; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'}));
await wait(300);
i.value = 'frobnicate'; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'}));
await wait(300);
out = [...document.querySelectorAll('.console .entry')].map(e => [e.querySelector('.argv').textContent, e.classList.contains('failed'), e.querySelector('.entry-out').textContent]);
""")
    lines = {a: (failed, text) for a, failed, text in r["out"]}
    assert lines["set hook.lip=20"][0] is False and "set path=hook param=lip value=20" in lines["set hook.lip=20"][1]
    assert lines["frobnicate"][0] is True and "error code=usage" in lines["frobnicate"][1]
    assert "bom" in lines  # the window's own commands show too


def test_findings_click_focuses():
    r = run_js("""
anyshape.tab('findings');
await wait();
document.querySelector('table.findings tr').click();
await wait();
out = anyshape.store.get('selection').paths;
""")
    assert ["view", "focus", "bracket"] in r["sent"]
    assert r["out"] == ["bracket"]


def test_a_clicked_finding_is_the_store_finding_while_its_part_is_selected():
    """store.finding, for the view to light the faces in its data (print.overhang); gone when the
    selection moves off its part or its revision passes."""
    r = run_js("""
const m = await import('./core/mock.js');
m.fixture.findings.push({severity: 'warn', code: 'print.overhang', path: 'bracket', msg: '153 mm2 overhangs',
  data: {faces: [3, 7], up: [0, 0, 1]}});
m.fixture.rev++;
await anyshape.refresh();
anyshape.tab('findings');
await wait();
const row = () => [...document.querySelectorAll('table.findings tr')].find((t) => t.textContent.includes('print.overhang'));
row().click();
await wait();
const f = anyshape.store.get('finding');
const picked = {data: f && f.data, sel: anyshape.store.get('selection').paths, lit: row().classList.contains('sel')};
anyshape.select(['hook']);
await wait();
const moved = anyshape.store.get('finding');
row().click();
await wait();
m.fixture.findings.pop();
m.fixture.rev++;
await anyshape.refresh();
await wait();
out = {picked, moved, passed: anyshape.store.get('finding'), lit: document.querySelectorAll('table.findings tr.sel').length};
""")
    o = r["out"]
    assert o["picked"] == {"data": {"faces": [3, 7], "up": [0, 0, 1]}, "sel": ["bracket"], "lit": True}
    assert ["view", "focus", "bracket"] in r["sent"]
    assert o["moved"] is None and o["passed"] is None and o["lit"] == 0


def test_report_opens_the_sheet_and_files_list_outputs():
    r = run_js("""
[...document.querySelectorAll('#top button')].find(b => b.textContent === 'Report').click();
await wait(500);
const sheet = !!$('iframe.sheet') && !$('[data-tab=sheet]').parentNode.querySelector('.on[data-tab=sheet]') === false;
[...document.querySelectorAll('#top button')].find(b => b.textContent === 'Export').click();
await wait(300);
$('dialog.export [type=submit]').click(); await wait(500);
[...document.querySelectorAll('dialog.export button')].find(b => b.textContent === 'Show in Files').click();
await wait(300);
out = {sheet, files: [...document.querySelectorAll('.pane:not([hidden]) td.mono')].map(t => t.textContent)};
""")
    assert ["report"] in r["sent"] and ["export", "--step", "--stl", "--files"] in r["sent"]
    assert r["out"]["sheet"]
    assert "step/cart_mover.step" in r["out"]["files"]


def test_usable_at_1200_px():
    r = run_js("""
const top = $('#top');
out = {overflow: top.scrollWidth - top.clientWidth, view: $('#viewport').clientWidth, report: $('#top .primary').getBoundingClientRect().right};
""")
    assert r["out"]["overflow"] <= 0
    assert r["out"]["view"] >= 500
    assert r["out"]["report"] <= 1200


def test_command_palette_finds_actions_parts_and_runs_verbs():
    r = run_js("""
window.dispatchEvent(new KeyboardEvent('keydown', {key: 'k', metaKey: true}));
const i = $('.cp input');
const open = !$('.cp-veil').hidden;
i.value = 'motr'; i.dispatchEvent(new Event('input'));
const parts = [...document.querySelectorAll('.cp-item')].map(e => e.firstChild.textContent);
i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'}));
await wait();
const closed = $('.cp-veil').hidden;
anyshape.palette();
i.value = 'set hook.lip=22'; i.dispatchEvent(new Event('input'));
const last = [...document.querySelectorAll('.cp-item')].pop().textContent;
i.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowUp'}));
i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'}));
await wait(300);
out = {open, parts, closed, last};
""")
    assert r["out"]["open"] and r["out"]["closed"]
    assert r["out"]["parts"][:2] == ["drive/motor_l", "drive/motor_r"]
    assert ["view", "focus", "drive/motor_l"] in r["sent"]
    assert r["out"]["last"].startswith("anyshape set hook.lip=22")
    assert ["set", "hook.lip=22"] in r["sent"]


def test_help_finds_the_mac_apps_items_and_lists_no_raw_verb():
    r = run_js("""
const posted = [];
window.webkit = {messageHandlers: {anyshape: {postMessage: (m) => posted.push(m)}}};
anyshape.store.set('menus', [{title: 'Save a Copy...', key: 'Shift Cmd S'}, {title: 'Open Recent', key: ''}]);
const i = $('.cp input'), rows = (q) => { i.value = q; i.dispatchEvent(new Event('input')); return [...document.querySelectorAll('.cp-item')].map(e => e.firstChild.textContent); };
anyshape.palette(true);
const none = rows('qqzz'), save = rows('save')[0];
i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'}));
out = {none, save, posted};
""")
    assert r["out"] == {"none": [], "save": "Save a Copy", "posted": [{"op": "menu", "title": "Save a Copy..."}]}


def test_help_is_one_list_to_search():
    """Help and ? open the palette on every action, tool and key; a few letters find one, Enter runs it, and one
    that cannot run yet says what it waits for."""
    r = run_js("""
const i = $('.cp input'), rows = () => [...document.querySelectorAll('.cp-item')].map(e => [e.firstChild.textContent, e.querySelector('.kbd')?.textContent ?? null, e.classList.contains('off') ? e.querySelector('.muted').textContent : '']);
const ask = (q) => { i.value = q; i.dispatchEvent(new Event('input')); return rows()[0]; };
const enter = () => i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'}));
const {COMMANDS} = await import('./shell/commands.js');
anyshape.select([]);
const b = $('#top [aria-label=Help]');
b.click();
const all = rows(), open = !$('.cp-veil').hidden;
const none = ['hol', 'grp', 'align', 'orbit'].map(ask), words = ['ruler', 'union', 'transparent'].map(q => ask(q)[0]);
ask('align'); const bare = rows().some(([l]) => l.startsWith('anyshape '));
ask('grp'); enter();
const stays = !$('.cp-veil').hidden;
i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}));
anyshape.select(['bracket']); await wait();
document.body.dispatchEvent(new KeyboardEvent('keydown', {key: '?', shiftKey: true, bubbles: true, cancelable: true}));
const key = !$('.cp-veil').hidden, hol = ask('hol');
enter(); await wait(300);
out = {open, none, words, bare, stays, key, hol, closed: $('.cp-veil').hidden, lacks: COMMANDS.filter(c => c.id !== 'help' && !all.some(([l, k]) => l === c.label && k === (c.key ?? null))).map(c => c.id), n: all.length};
""")
    o = r["out"]
    assert o["open"] and o["key"] and o["closed"] and not o["lacks"] and o["n"] > 45, o
    assert o["none"] == [["Hole", "H", "Select a hand-built part"], ["Group", "Cmd G", "Select two or more hand-built parts"],
                         ["Align", "L", "Select two or more parts"], ["Orbit the view", "drag empty space", ""]], o
    assert o["words"] == ["Measure", "Group", "See-through"] and not o["bare"], o  # what else a person calls it
    assert o["stays"] and not any(a[0] == "group" for a in r["sent"])
    assert o["hol"] == ["Hole", "H", ""] and ["shape", "set", "bracket", "hole=true"] in r["sent"], (o, r["sent"])


def test_tree_of_a_single_part_and_of_an_empty_scene():
    r = run_js("""
const leaf = {path: '', name: 'doorstop', kind: 'made', definition: 'design:doorstop', children: [], params: {}, param_spec: [], props: {mass_g: 41}};
anyshape.store.set('scene', {rev: 'x1', project: {name: 'doorstop'}, root: leaf, findings: []});
await wait();
const one = [...document.querySelectorAll('#tree .row')].map(r => r.textContent);
anyshape.store.set('scene', {rev: 'x2', project: {name: 'blank'}, root: {path: '', name: 'scene', kind: 'assembly', children: [], props: {}}, findings: []});
await wait();
out = {one, empty: $('#tree .empty').textContent};
""")
    assert len(r["out"]["one"]) == 1 and r["out"]["one"][0].startswith("doorstop")
    assert r["out"]["empty"].startswith("Nothing here yet.")


def test_panel_sizes_are_remembered():
    r = run_js("""
const s = $('.split[data-split="left"]');
const x = s.getBoundingClientRect().left + 2;
s.dispatchEvent(new PointerEvent('pointerdown', {clientX: x, clientY: 300, pointerId: 1, bubbles: true}));
s.dispatchEvent(new PointerEvent('pointermove', {clientX: x + 40, clientY: 300, pointerId: 1, bubbles: true}));
s.dispatchEvent(new PointerEvent('pointerup', {clientX: x + 40, clientY: 300, pointerId: 1, bubbles: true}));
out = {saved: localStorage.getItem('anyshape.size.left'), width: $('#left').getBoundingClientRect().width};
""")
    assert r["out"]["saved"] == "320"
    assert abs(r["out"]["width"] - 320) < 1


class RealDesign:
    """The application's answers for a real project, computed in this process with the real verbs:
    the scene as the daemon writes it, `/api/cmd` through the command table, meshes from the
    provider. No daemon and no event stream: the window refreshes when the test tells it to."""

    def __init__(self, project_dir: Path):
        from anyshape.context import HeadlessHost
        self.dir = project_dir
        self.host = HeadlessHost()
        self.lock = threading.Lock()

    def design(self):
        from anyshape.project import Project
        return self.host.design(Project.load(self.dir))

    def cmd(self, argv: list) -> dict:
        from anyshape.cli import dispatch
        from anyshape.context import Ctx
        out, err = [], []
        with self.lock:
            code = dispatch(list(argv), Ctx(host=self.host, project_dir=str(self.dir), json_mode=True,
                                            out=out.append, err=err.append))
        return {"code": code, "out": "\n".join(out), "err": "\n".join(err)}

    def get(self, path: str) -> tuple[int, bytes]:
        import json
        from urllib.parse import unquote
        with self.lock:
            d = self.design()
            if path == "/api/scene":
                return 200, json.dumps({"rev": d.rev, "project": {"name": d.project.name, "dir": str(d.project.dir),
                                        "budget_usd": d.project.budget_usd}, "root": d.root.to_dict(),
                                        "findings": [f.to_dict() for f in d.findings]}, default=str).encode()
            if path.startswith("/api/mesh/"):
                key = unquote(path[len("/api/mesh/"):])
                direct = getattr(d.provider, "mesh_bytes", None)
                return 200, direct(key) if direct else d.provider.mesh(key).to_bytes()
            if path.startswith("/api/thumb/"):  # as the daemon draws them, here off the main thread
                from anyshape.app import thumbs
                key = unquote(path[len("/api/thumb/"):].split("?")[0])
                cache = thumbs.Thumbs(self.dir / ".anyshape" / "cache" / "thumbs")
                b = thumbs.library(key[4:], cache) if key.startswith("lib/") else thumbs.part(d, key, cache)
                return (200, b) if b else (404, b"{}")
        return 404, b"{}"


@pytest.fixture(scope="module")
def doorstop(tmp_path_factory):
    src = Path(__file__).resolve().parents[1] / "examples" / "doorstop"
    if not src.is_dir():
        pytest.skip("examples/doorstop has not landed")
    dst = tmp_path_factory.mktemp("doorstop") / "doorstop"
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".anyshape", "out"))
    return RealDesign(dst)


def test_real_design_through_the_window(doorstop):
    """The doorstop example, built by the real evaluator, driven through the window's controls."""
    r = run_js("""
const scene = anyshape.store.get('scene');
const rows = [...document.querySelectorAll('#tree .row')].map(r => r.dataset.path);
const withParams = [];
(function walk(n) { if (n.param_spec?.some(p => p.lo != null && p.hi != null && p.type !== 'bool')) withParams.push(n); n.children.forEach(walk); })(scene.root);
const n = withParams[0];
anyshape.select([n.path]);
await wait();
const spec = n.param_spec.find(p => p.lo != null && p.hi != null && p.type !== 'bool');
const s = [...document.querySelectorAll('#inspector .field')].find(f => f.querySelector('.pname')?.textContent === spec.name).querySelector('input[type=range]');
const v = spec.type === 'int' ? Math.round((spec.lo + spec.hi) / 2) : +((spec.lo + spec.hi) / 2).toFixed(2);
s.value = v; s.dispatchEvent(new Event('change'));
await wait(1500);
await anyshape.refresh();
await wait(1500);
const after = anyshape.store.get('scene');
let m = after.root;
for (const seg of n.path ? n.path.split('/') : []) m = m.children.find(c => c.name === seg);
out = {rows, path: n.path, name: spec.name, v, got: m.params[spec.name], over: m.overridden,
       meter: $('.meter-text').textContent, costs: anyshape.store.get('costs'), rev: [scene.rev, after.rev],
       bom: (anyshape.store.get('bom')?.rows || []).map(r => r._)};
""", api=doorstop)
    o = r["out"]
    assert o["rows"], "the tree shows the design"
    assert o["got"] == o["v"] and o["name"] in o["over"], o
    assert o["rev"][0] != o["rev"][1]
    assert "total" in o["bom"] and "$" in o["meter"]


KEY_JS = """
const key = (k, o = {}, at = window) => at.dispatchEvent(new KeyboardEvent('keydown', {key: k, bubbles: true, cancelable: true, ...o}));
const cmd = (k, o = {}) => key(k, {metaKey: true, ...o});
"""


def test_shortcuts():
    r = run_js(KEY_JS + """
key('i'); const tool = anyshape.store.get('tool'); key('Escape');
key('g'); key('r'); key('m'); const gone = anyshape.store.get('tool');  // Move and Rotate retired: no key
key('7');
anyshape.select(['chassis']); key('h', {ctrlKey: true}); await wait(100); const hidden = [...anyshape.store.get('hidden')];
key('H', {shiftKey: true, ctrlKey: true}); await wait(100); const shown = [...anyshape.store.get('hidden')];
cmd('z'); cmd('z', {shiftKey: true}); cmd('y');
await wait(200);
out = {tool, gone, hidden, shown};
""")
    assert r["out"] == {"tool": "measure", "gone": "select", "hidden": ["chassis"], "shown": []}
    for argv in (["view", "camera", "top"], ["undo"], ["redo"], ["view", "hide", "chassis"], ["view", "show"]):
        assert argv in r["sent"]
    assert r["sent"].count(["redo"]) == 2


def test_keys_copy_paste_duplicate_delete_and_select_all():
    """Decided 1: the copies land selected; Cmd D in place, and again repeats the move made since."""
    r = run_js(KEY_JS + """
const sel = () => [...anyshape.store.get('selection').paths];
key('d', {metaKey: true}); const none = sent.length;  // nothing selected: no verb
anyshape.select(['bracket']);
cmd('c'); cmd('v'); await wait(250); const pasted = sel();
anyshape.select(['bracket']); cmd('d'); await wait(250); const dup = sel();
const n = anyshape.store.get('scene').root.children.find(c => c.path === dup[0]);
n.local[3] += 12; n.local[11] += 5;  // moved since, by hand
cmd('d'); await wait(250); const again = sel();
anyshape.select(['hook', 'battery']); key('Delete'); await wait(250); const after = sel();
cmd('a'); const all = sel();
const field = $('#tree input[type=search]'); field.focus();
const typed = sent.length; key('d', {}, field); key('h', {}, field); cmd('a', {}, field); await wait(100);
out = {none, pasted, dup, again, after, all, quiet: typed === sent.length};
""")
    o, s = r["out"], [a for a in r["sent"] if a[0] not in ("tree", "bom", "config", "lib", "note", "shape")]
    assert o["none"] == 0 or ["duplicate"] not in [a[:1] for a in r["sent"][:o["none"]]]
    assert ["duplicate", "bracket"] in s and o["pasted"] == ["bracket2"]
    assert ["duplicate", "bracket", "pos=0,0,0"] in s and o["dup"] == ["bracket3"]
    assert ["duplicate", "bracket3", "pos=24,0,10"] in s and o["again"] == ["bracket4"], s
    assert ["batch", "--one-step", "--", "remove hook", "remove battery"] in s and o["after"] == []
    assert "chassis" in o["all"] and "hook" not in o["all"] and "drive/wheel_l" not in o["all"] and o["quiet"], o


def test_cut_takes_a_part_out_and_paste_puts_it_back_as_it_stood():
    r = run_js(KEY_JS + """
const part = () => anyshape.store.get('scene').root.children.find(c => c.path === 'bracket');
part().local = [0, -1, 0, 12.5, 1, 0, 0, -4, 0, 0, 1, 3, 0, 0, 0, 1];  // a quarter turn about z
anyshape.select(['bracket']); const use = part().definition;
cmd('x'); await wait(250); const gone = !part();
cmd('v'); await wait(250);
out = {gone, use};
""")
    o, s = r["out"], [a for a in r["sent"] if a[0] in ("remove", "add")]
    assert o["gone"] and s == [["remove", "bracket"], ["add", "/", "bracket", o["use"], "pos=12.5,-4,3", "rot=0,0,90"]]


def test_h_s_d_l_and_t_act_on_the_selection():
    r = run_js(KEY_JS + """
anyshape.select(['chassis']); key('h'); await wait(100); const code = sent.filter(a => a[1] === 'set').length;  // a code part is no hole
anyshape.select(['bracket']); key('h'); await wait(200);
const hole = anyshape.store.get('scene').root.children.find(c => c.path === 'bracket').hole;
key('s'); await wait(200); const tool = anyshape.store.get('tool');
key('d'); await wait(100);
key('t'); await wait(100); const glass = [...anyshape.store.get('glass')]; key('t'); await wait(100);
key('l'); const one = anyshape.store.get('tool');
anyshape.select(['bracket', 'hook']); key('l'); const two = anyshape.store.get('tool');
key('Escape'); anyshape.store.set('tool', 'sketch-rect'); key('c'); const circle = anyshape.store.get('tool');
out = {code, hole, tool, glass, one, two, circle, left: anyshape.store.get('glass').size};
""")
    o = r["out"]
    assert o == {"code": 0, "hole": True, "tool": "select", "glass": ["bracket"], "one": "select", "two": "align",
                 "circle": "sketch-circle", "left": 0}
    for argv in (["shape", "set", "bracket", "hole=true"], ["shape", "set", "bracket", "hole=false"], ["drop", "bracket"],
                 ["view", "glass", "bracket"], ["view", "glass"]):
        assert argv in r["sent"], r["sent"]


def test_undo_says_what_it_undid():
    r = run_js("""
const inner = anyshape.api.cmd;
anyshape.api.cmd = async (argv, o) => argv[0] === 'undo' || argv[0] === 'redo'
  ? (sent.push(argv.map(String)), {code: 0, rows: [{_: argv[0], did: 'set hook.reach=150', by: 'ann', ...(argv[1] === '--peek' && {peek: true})}]})
  : inner(argv, o);
const b = document.querySelector('button[aria-label^="Undo"]');
b.dispatchEvent(new Event('pointerenter')); await wait();
const title = b.title;
await anyshape.run(['undo']); await wait();
const undid = $('#toast').textContent;
await anyshape.run(['redo']); await wait();
out = {title, undid, redid: $('#toast').textContent};
""")
    o = r["out"]
    assert o["title"].startswith("Undo: set hook.reach to 150"), o
    assert o["undid"] == "Undid: set hook.reach to 150 (ann)", o
    assert o["redid"] == "Redid: set hook.reach to 150 (ann)", o
    assert ["undo", "--peek"] in r["sent"]


def test_large_tree_renders_fast():
    r = run_js("""
const kids = [];
for (let i = 0; i < 400; i++) {
  const seg = {path: `arm/j${i}`, name: `j${i}`, kind: 'assembly', definition: 'design:joint', children: [], props: {mass_g: 40}, param_spec: [], params: {}};
  for (const c of ['servo', 'horn', 'link', 'screw']) seg.children.push({path: `arm/j${i}/${c}`, name: c, kind: c === 'link' ? 'made' : 'bought', definition: 'design:' + c, children: [], props: {mass_g: 10}, param_spec: [], params: {}});
  kids.push(seg);
}
const root = {path: '', name: 'arm400', kind: 'assembly', definition: 'design:arm', children: [{path: 'arm', name: 'arm', kind: 'assembly', definition: 'design:chain', children: kids, props: {}, param_spec: [], params: {}}], props: {}, param_spec: [], params: {}};
const t0 = performance.now();
anyshape.store.set('scene', {rev: 'big', project: {name: 'arm400'}, root, findings: []});
await Promise.resolve(); await Promise.resolve();
const t1 = performance.now();
const rows = document.querySelectorAll('#tree .row').length;
const s = $('#tree input[type=search]');
s.value = 'servo'; s.dispatchEvent(new Event('input'));
await Promise.resolve(); await Promise.resolve();
const t2 = performance.now();
out = {first: t1 - t0, search: t2 - t1, rows, found: document.querySelectorAll('#tree .row').length};
""")
    o = r["out"]
    assert o["rows"] == 401 and o["found"] == 801  # the arm, 400 joints, 400 servos
    assert o["first"] < 250 and o["search"] < 250, o


def test_swap_and_place_from_the_inspector():
    r = run_js("""
anyshape.select(['drive/wheel_l']);
await wait();
$('#inspector button.def').click();
const i = $('#inspector .def-input');
i.value = 'wheel_200_pu'; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'}));
await wait();
const z = $('#inspector input[aria-label="position z"]');
z.value = 12; z.dispatchEvent(new Event('change'));
await wait();
out = anyshape.store.get('scene').root.children.find(c => c.name === 'drive').children[0].meta.place;
""")
    assert ["swap", "drive/wheel_l", "wheel_200_pu"] in r["sent"]
    assert ["place", "drive/wheel_l", "at=0,0,12", "rot=0,0,0"] in r["sent"]
    assert r["out"] == {"pos": [0, 0, 12]}


def test_variants_save_and_load():
    r = run_js("""
const v = $('#top select.variant');
v.dispatchEvent(new Event('focus'));
await wait();
const names = [...v.options].map(o => o.textContent);
v.value = 'light'; v.dispatchEvent(new Event('change'));
await wait();
v.value = '\\u0000save'; v.dispatchEvent(new Event('change'));
const i = $('#top input.variant');
i.value = 'wide base'; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'}));
await wait();
out = names;
""")
    assert r["out"] == ["Variants", "light", "Save this version as..."]
    assert ["config", "load", "light"] in r["sent"] and ["config", "save", "wide_base"] in r["sent"]


def test_section_spans_the_parts_and_shows_mm():
    """A root without its own box (a part, a fresh scene) still cuts through the middle of what is there."""
    r = run_js("""
const leaf = {path: '', name: 'doorstop', kind: 'made', definition: 'design:doorstop', children: [], params: {}, param_spec: [],
  props: {bbox: [-60, -20, 0, 60, 20, 25]}};
anyshape.store.set('scene', {rev: 'x1', project: {name: 'doorstop'}, root: {...leaf, props: {}, kind: 'assembly', children: [{...leaf, path: 'w', name: 'w'}]}, findings: []});
await wait();
$('#top [aria-label^="Section"]').click();
await wait();
const mm = $('#viewport input[aria-label="Section offset in mm"]');
const first = mm.value;
const axis = $('#viewport select[title="Section axis"]');
axis.value = 'x'; axis.dispatchEvent(new Event('change'));
await wait();
mm.value = '-12'; mm.dispatchEvent(new Event('change'));
await wait();
out = {first, range: [$('#viewport .pop-range').min, $('#viewport .pop-range').max]};
""")
    assert r["out"]["first"] == "12.5"
    assert ["view", "section", "z=12.5"] in r["sent"]
    assert ["view", "section", "x=0"] in r["sent"] and ["view", "section", "x=-12"] in r["sent"]
    assert r["out"]["range"] == ["-60", "60"]


def test_report_with_errors_still_shows_the_sheet():
    r = run_js("""
const m = await import('./core/mock.js');
m.fixture.findings.push({severity: 'error', code: 'build.error', path: 'hook', msg: 'heel too tall'});
[...document.querySelectorAll('#top button')].find(b => b.textContent === 'Report').click();
await wait(500);
out = {tab: $('.tab.on').dataset.tab, sheet: !!$('.pane:not([hidden]) iframe.sheet'), toast: $('#toast').textContent, cls: $('#toast').className};
""")
    assert ["report"] in r["sent"]
    assert r["out"]["tab"] == "sheet" and r["out"]["sheet"]
    assert r["out"]["toast"] == "Report written, but the design has 1 error. See Findings." and "warn" in r["out"]["cls"]


def test_a_failed_verb_says_its_message_and_hint():
    r = run_js("""
await anyshape.run(['set', 'hook.nope=1']);
const a = $('#toast').textContent;
await anyshape.run(['frobnicate']);
out = [a, $('#toast').textContent];
""")
    assert r["out"] == ["Hook has no parameter nope.", "The fixture has no verb frobnicate. Run the window on a project."]


def test_note_tool_pins_a_note_where_the_click_was():
    r = run_js("""
anyshape.tab('findings');
anyshape.store.set('tool', 'note');
anyshape.store.set('selection', {paths: ['hook'], face: 3, edge: null, point: [10, 0.5, 25]});
await wait();
const tab = $('.tab.on').dataset.tab, focused = document.activeElement.getAttribute('aria-label'), pin = $('.notes-wrap .cmd-bar .pin').textContent;
const i = $('input[aria-label="New note"]');
i.value = 'thicker here'; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'}));
await wait(300);
const rows = [...document.querySelectorAll('.note')];
anyshape.store.set('tool', 'select');
anyshape.select([]);
rows[rows.length - 1].click();
await wait();
out = {tab, focused, pin, where: rows.map(n => n.querySelector('.pin')?.textContent || ''), sel: anyshape.store.get('selection')};
""")
    o = r["out"]
    assert o["tab"] == "notes" and o["focused"] == "New note"
    assert o["pin"] == "on hook face 3 at 10, 0.5, 25"
    assert ["note", "add", "thicker here", "--path=hook", "--face=3", "--at=10,0.5,25", "--by=human"] in r["sent"]
    assert o["where"] == ["hook", "hook face 3 at 10, 0.5, 25"]
    assert o["sel"]["paths"] == ["hook"] and o["sel"]["face"] == 3


def test_normal_to_needs_a_face():
    r = run_js("""
anyshape.select(['hook']);
window.dispatchEvent(new KeyboardEvent('keydown', {key: 'N', shiftKey: true}));
await wait();
out = {tool: anyshape.store.get('tool'), toast: $('#toast').textContent};
""")
    assert r["out"]["tool"] == "select"  # Shift N is not the Note tool
    assert r["out"]["toast"].startswith("Click a face first")


def test_library_search_lists_parts_and_objects():
    r = run_js("""
const s = $('#palette input[type=search]');
s.value = 'cart'; s.dispatchEvent(new Event('input'));
await wait(400);
const rows = [...document.querySelectorAll('.lib-item')].map(e => [e.querySelector('.lib-name').textContent, e.querySelector('.badge').textContent]);
s.value = 'zzqx'; s.dispatchEvent(new Event('input'));
await wait(400);
const none = $('.lib-list .empty').textContent;
anyshape.select([]);
s.value = 'wheel'; s.dispatchEvent(new Event('input'));
await wait(400);
$('.lib-item').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}));
await wait(300);
out = {rows, none};
""")
    assert r["out"]["rows"] == [["96 gallon wheeled trash cart", "object"]]
    assert r["out"]["none"] == 'Nothing in the library matches "zzqx".'
    assert ["batch", "--one-step", "--", "add / wheel_160_pu1 wheel_160_pu pos=760,0,0", "drop wheel_160_pu1"] in r["sent"]


def test_library_tiles_and_tree_rows_show_part_pictures():
    r = run_js("""
const s = $('#palette input[type=search]');
s.value = 'wheel'; s.dispatchEvent(new Event('input'));
await wait(700);
const tiles = Object.fromEntries([...document.querySelectorAll('.lib-item')].map(e => {
  const i = e.firstElementChild;
  return [i.getAttribute('src'), [i.tagName, i.naturalWidth, i.classList.contains('none')]];
}));
const row = $('#tree .row[data-path="drive/wheel_l"]') || (anyshape.select(['drive/wheel_l']), await wait(), $('#tree .row[data-path="drive/wheel_l"]'));
row.dispatchEvent(new MouseEvent('mouseenter'));
await wait(700);
const pop = $('.thumb-pop');
const shown = [!pop.hidden, pop.querySelector('img').getAttribute('src'), pop.getBoundingClientRect().left >= row.getBoundingClientRect().right];
$('#tree .tree-list').dispatchEvent(new MouseEvent('mouseleave'));
out = {tiles, shown, after: pop.hidden};
""")
    o = r["out"]
    # a picture where the application has one; a blank of the same size, in line, where it has none
    assert o["tiles"] == {"/api/thumb/lib/trash_cart_96gal?token=": ["IMG", 12, False],
                          "/api/thumb/lib/wheel_160_pu?token=": ["IMG", 0, True]}, o
    assert o["shown"] == [True, "/api/thumb/k_drive%2Fwheel_l?token=", True] and o["after"] is True, o


def test_costs_follow_the_tree_verb():
    r = run_js("""
await wait(300);
out = {costs: anyshape.store.get('costs'), cells: Object.fromEntries([...document.querySelectorAll('#tree .row')].map(r => [r.dataset.path, r.querySelector('.cost').textContent]))};
""")
    c = r["out"]["costs"]
    assert c["drive"] == 168 and c["drive/wheel_l"] == 24 and c["cart"] is None
    assert r["out"]["cells"]["drive"] == "$168"


def test_section_and_explode_follow_the_agent():
    r = run_js("""
await anyshape.api.cmd(['view', 'section', 'x=1']);
await wait();
const a = {on: $('#top [aria-label^="Section"]').classList.contains('on'), axis: $('#viewport select[title="Section axis"]').value,
  mm: $('#viewport input[aria-label="Section offset in mm"]').value};
$('#top [aria-label^="Section"]').click();
await wait();
await anyshape.api.cmd(['view', 'explode', '2']);
await wait();
const b = {sectionOn: $('#top [aria-label^="Section"]').classList.contains('on'), explodeOn: $('#top [aria-label^="Explode"]').classList.contains('on'),
  k: $('#viewport input[title="Explode"]').value};
out = {a, b};
""")
    assert r["out"]["a"] == {"on": True, "axis": "x", "mm": "1"}
    assert ["view", "section", "off"] in r["sent"]  # the first press turns the agent's section off
    assert r["out"]["b"] == {"sectionOn": False, "explodeOn": True, "k": "2"}


def test_escape_returns_to_select_and_clears():
    r = run_js("""
anyshape.store.set('tool', 'note');
anyshape.store.set('selection', {paths: ['hook'], face: 1, point: [0, 0, 0]});
await wait();
const field = document.activeElement.getAttribute('aria-label');
document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
const left = {field, tool: anyshape.store.get('tool'), focus: document.activeElement === document.body};
anyshape.select(['hook']);
anyshape.store.set('tool', 'rotate');
$('#tree input[type=search]').blur();
window.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}));
out = {left, tool: anyshape.store.get('tool'), sel: anyshape.store.get('selection').paths};
""")
    assert r["out"] == {"left": {"field": "New note", "tool": "select", "focus": True}, "tool": "select", "sel": ["hook"]}


def test_inspector_reads_as_words():
    """Feature rows in words, an unset material says so, and a placed node says where it is."""
    r = run_js("""
const m = await import('./core/mock.js');
const root = m.fixture.root;
const bracket = root.children.find(c => c.name === 'bracket');
bracket.material = null; bracket.process = null;
bracket.local = [1, 0, 0, 1.0410000001, 0, 1, 0, -1.562, 0, 0, 1, 0, 0, 0, 0, 1];
await anyshape.api.cmd(['shape', 'add', 'bracket', 'extrude', 'h=6']);
const s = (await import('./shell/inspector.js'));
await anyshape.refresh();
anyshape.select(['bracket']);
await wait(400);
const sums = [...document.querySelectorAll('#inspector .op-sum')].map(e => e.textContent);
const selects = [...document.querySelectorAll('#inspector dl.kv select')].map(x => x.options[x.selectedIndex].textContent);
const origin = [...document.querySelectorAll('#inspector .axis input')].map(e => e.value);
out = {sums, selects, origin, face: s.opSummary({op: 'extrude', h: 6, plane: {origin: [0, 0, 5], x: [1, 0, 0], normal: [0, 0, 1]}, profile: [{shape: 'circle', d: 12, x: 0, y: 0}]}),
  pattern: s.opSummary({op: 'pattern', of: ['a2'], kind: 'polar', count: 6, angle: 360}),
  grid: s.opSummary({op: 'pattern', kind: 'linear', count: 3, count2: 2, step: [20, 0, 0], step2: [0, 15, 0]}),
  mirror: s.opSummary({op: 'mirror', plane: 'XZ', of: ['a1', 'a3']}), fillet: s.opSummary({op: 'fillet', r: 1, edges: {near: [[0, 0, 0]]}})};
""")
    o = r["out"]
    assert o["sums"][:4] == ["", "at 10, 0, 0", "on XY + 5", "vertical edges"], o["sums"]  # the sizes are fields
    assert o["face"] == "circle d 12, h 6, on a face"
    assert o["pattern"] == "6 polar, of a2, 360 deg" and o["fillet"] == "r 1, edges near 1 point"
    assert o["grid"] == "3 x 2 linear, step 20 x 0 x 0, step2 0 x 15 x 0" and o["mirror"] == "across XZ, of a1, a3"
    assert o["selects"] == ["not set: choose a material", "not set: choose a process"]
    assert o["origin"] == ["1.041", "-1.562", "0", "0", "0", "0"]


def test_notes_reach_the_store_and_library_takes_the_room():
    r = run_js("""
await wait(200);
const notes = anyshape.store.get('notes').map(n => n.id);
const s = $('#palette input[type=search]');
s.value = 'wheel'; s.dispatchEvent(new Event('input'));
await wait(400);
const tiles = getComputedStyle($('#palette .tiles')).display;
s.value = ''; s.dispatchEvent(new Event('input'));
await wait(400);
out = {notes, tiles, back: getComputedStyle($('#palette .tiles')).display};
""")
    assert r["out"] == {"notes": ["n1"], "tiles": "none", "back": "grid"}


def test_note_at_a_negative_point_on_the_real_verb(doorstop):
    """argparse reads `--at -0.5,...` as an option; the window sends `--at=-0.5,...`."""
    r = run_js("""
anyshape.store.set('selection', {paths: [''], face: 2, edge: null, point: [-0.5235, -12, 11.38]});
anyshape.tab('notes');
await wait();
const pin = $('.notes-wrap .cmd-bar .pin').textContent;
const i = $('input[aria-label="New note"]');
i.value = 'round this'; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'}));
await wait(800);
out = {pin, rows: [...document.querySelectorAll('.note .pin')].map(e => e.textContent), toast: $('#toast').textContent};
""", api=doorstop)
    assert r["out"]["pin"] == "on doorstop face 2 at -0.5, -12, 11.4"
    assert r["out"]["rows"][-1] == "doorstop face 2 at -0.5, -12, 11.4", r["out"]


def test_console_keeps_to_what_changed_and_shows_the_answer():
    r = run_js("""
await anyshape.api.cmd(['tree'], {read: true});
anyshape.tab('console');
await wait(200);
const i = $('.cmd-bar input');
for (let k = 0; k < 30; k++) { i.value = 'set hook.lip=' + (10 + k); i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'})); await wait(60); }
i.value = 'tree'; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'}));
await wait(300);
const log = $('.console');
const last = [...log.querySelectorAll('.entry.typed')].pop();
const box = last.getBoundingClientRect(), view = log.getBoundingClientRect();
const shown = [...log.querySelectorAll('.entry')].filter(e => getComputedStyle(e).display !== 'none').map(e => e.querySelector('.argv').textContent);
out = {inView: box.top >= view.top - 1 && box.top < view.bottom, box: [box.top, view.top, view.bottom, log.scrollTop, log.scrollHeight], reads: shown.filter(a => a === 'bom' || a === 'tree').length, typedTree: shown[shown.length - 1]};
""")
    o = r["out"]
    assert o["inView"], o
    assert o["typedTree"] == "tree" and o["reads"] == 1  # the window's own bom and tree reads are hidden


@pytest.mark.parametrize("size", ["1024,640", "1200,800"])
def test_usable_in_a_small_window(size):
    """Every top bar control and every tab can be reached, and the view keeps most of the width."""
    dom = page("""
$('#top [aria-label^="Section"]').click();
$('#top [aria-label^="Explode"]').click();
await new Promise(r => setTimeout(r, 200));
const mm = $('#viewport input[aria-label="Section offset in mm"]'), mmRect = mm.getBoundingClientRect();
mm.value = '-1504.4';
const top = $('#top'), strip = $('.tab-strip');
const right = Math.max(...[...top.querySelectorAll('button, select')].filter(b => b.offsetParent).map(b => b.getBoundingClientRect().right));
const files = $('.tab[data-tab=files]').getBoundingClientRect(), tools = $('.tab-tools').getBoundingClientRect();
document.body.setAttribute('data-out', JSON.stringify({overflow: top.scrollWidth - top.clientWidth, right, width: innerWidth,
  view: $('#viewport').clientWidth, mmFits: mm.scrollWidth <= mm.clientWidth + 1 && mmRect.right <= innerWidth, tabsClear: files.right <= tools.left + 1 || $('.tabs').scrollWidth > $('.tabs').clientWidth}));
""".replace("$(", "document.querySelector("), size=size)
    import json
    m = re.search(r'data-out="([^"]*)"', dom)
    o = json.loads(html.unescape(m.group(1)))
    assert o["overflow"] <= 0 and o["right"] <= o["width"], o
    assert o["view"] >= 500 and o["tabsClear"] and o["mmFits"], o


def example(name: str, tmp_path_factory) -> RealDesign:
    src = Path(__file__).resolve().parents[1] / "examples" / name
    if not src.is_dir():
        pytest.skip(f"examples/{name} has not landed")
    dst = tmp_path_factory.mktemp(name) / name
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".anyshape", "out"))
    real = RealDesign(dst)
    real.design()  # built before the window asks, so the browser's clock is spent on the window
    return real


@pytest.mark.parametrize("name", ["parking_drone", "paper_towel_holder", "cart_tug"])
def test_example_through_the_window(name, tmp_path_factory):
    """Each acceptance design in the window on the real verbs: every node inspects without an error,
    each row's cost is what `tree` says, the bill and the budget agree, a slider edit rebuilds."""
    real = example(name, tmp_path_factory)
    tree = {r["path"]: r.get("cost_usd") for r in map(__import__("json").loads, real.cmd(["tree"])["out"].splitlines())}
    r = run_js("""
const errors = [], toasts = [];
addEventListener('error', (e) => errors.push(String(e.message)));
addEventListener('unhandledrejection', (e) => errors.push(String(e.reason?.stack || e.reason)));
// this test server has no event stream, so the window says once that it is offline; any other toast is a failure
new MutationObserver(() => toasts.push($('#toast').textContent)).observe($('#toast'), {childList: true, characterData: true, subtree: true});
await wait(300);
const scene = anyshape.store.get('scene');
const all = [];
(function walk(n) { all.push(n); n.children.forEach(walk); })(scene.root);
// open every level, then read each row's cost
for (const n of all) if (n.children.length && n.path) localStorage.setItem('x', '1');
anyshape.store.set('zoom', '');
const sections = {};
for (const n of all) {
  anyshape.select([n.path]);
  await Promise.resolve(); await Promise.resolve();
  const titles = [...document.querySelectorAll('#inspector .insp-sec h3')].map(h => h.textContent);
  sections[n.path] = titles;
  if (!document.querySelector('#inspector .insp-head strong')?.textContent) errors.push('no inspector head at ' + n.path);
}
const costs = anyshape.store.get('costs');
const bom = anyshape.store.get('bom');
anyshape.tab('bom');
await wait(100);
const bomRows = document.querySelectorAll('.pane:not([hidden]) table.bom tbody tr').length;
// the first numeric parameter with a range, edited with its slider
const withParam = all.find(n => n.param_spec?.some(p => p.lo != null && p.hi != null && p.type !== 'bool' && !p.choices));
let edit = null;
if (withParam) {
  anyshape.select([withParam.path]);
  await wait();
  const spec = withParam.param_spec.find(p => p.lo != null && p.hi != null && p.type !== 'bool' && !p.choices);
  const field = [...document.querySelectorAll('#inspector .field')].find(f => f.querySelector('.pname')?.textContent === spec.name);
  const s = field.querySelector('input[type=range]');
  const v = spec.type === 'int' ? Math.round((spec.lo + spec.hi) / 2) : +((spec.lo + spec.hi) / 2).toFixed(2);
  s.value = v; s.dispatchEvent(new Event('change'));
  await wait(1500);
  await anyshape.refresh();
  await wait(1500);
  let m = anyshape.store.get('scene').root;
  for (const seg of withParam.path ? withParam.path.split('/') : []) m = m.children.find(c => c.name === seg);
  edit = {path: withParam.path, name: spec.name, v, got: m.params[spec.name], rev: anyshape.store.get('scene').rev !== scene.rev};
}
out = {errors, n: all.length, rows: document.querySelectorAll('#tree .row').length, costs, total: bom.rows.find(r => r._ === 'total'),
  budget: scene.project.budget_usd, meter: $('.meter-text').textContent, bomRows, edit, sections,
  toasts: toasts.filter(t => !t.startsWith('Any Shape has stopped'))};
""", api=real, budget=20000)
    o = r["out"]
    assert not o["errors"], o["errors"]
    assert o["rows"] > 0 and o["bomRows"] > 0
    for path, cost in tree.items():
        p = "" if path == "/" else path
        if p and cost is not None:
            assert o["costs"].get(p) == pytest.approx(cost, abs=0.01), (p, cost, o["costs"].get(p))
    assert o["costs"][""] == pytest.approx(o["total"]["total"], abs=0.01)
    assert o["meter"].endswith(f"of ${round(o['budget'])}") or o["meter"].endswith(f"of ${o['budget']:.2f}"), o["meter"]
    if o["edit"]:
        assert o["edit"]["got"] == o["edit"]["v"] and o["edit"]["rev"], o["edit"]
    assert not o["toasts"], o["toasts"]


if __name__ == "__main__":
    # python tests/test_ui_shell.py OUT.png [WIDTHxHEIGHT] [JS] [EXAMPLE]: a picture of the window on the
    # fixture, or on examples/EXAMPLE built by the real evaluator
    out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/anyshape-ui.png"
    size = (sys.argv[2] if len(sys.argv) > 2 else "1200x800").replace("x", ",")
    js = sys.argv[3] if len(sys.argv) > 3 else ""
    api = None
    if len(sys.argv) > 4:
        dst = Path(tempfile.mkdtemp(prefix="anyshape-shot-")) / sys.argv[4]
        shutil.copytree(Path(__file__).resolve().parents[1] / "examples" / sys.argv[4], dst,
                        ignore=shutil.ignore_patterns(".anyshape", "out"))
        api = RealDesign(dst)
        api.design()
    page(js, api=api, shot=out, size=size, budget=15000)
    print(out)


def test_findings_and_sheet_hold_for_their_revision():
    """A pass and a sheet are of the revision they ran on; infos do not make the badge loud."""
    r = run_js("""
const m = await import('./core/mock.js');
m.fixture.findings.splice(0, m.fixture.findings.length, {severity: 'info', code: 'bom.sourcing', path: 'battery', msg: 'no offer'});
m.fixture.rev++;
await anyshape.refresh();
await wait();
const badge = $('.tab[data-tab=findings] .count').textContent;
m.fixture.findings.splice(0, 1);
m.fixture.rev++;
await anyshape.refresh();
anyshape.tab('findings');
$('.tab-tools button').click();
await wait(200);
const passed = $('.pane:not([hidden]) .empty').textContent;
await anyshape.api.cmd(['set', 'hook.lip=21']);
await anyshape.refresh();
await wait();
const after = $('.pane:not([hidden]) .empty').textContent;
anyshape.tab('sheet', {reload: true});
await wait(200);
const fresh = $('.sheet-old').hidden;
await anyshape.api.cmd(['set', 'hook.lip=22']);
await anyshape.refresh();
await wait();
out = {badge, passed, after, fresh, stale: $('.sheet-old').hidden};
""")
    o = r["out"]
    assert o["badge"] == ""
    assert o["passed"] == "Every check passed." and o["after"].startswith("No findings from the build.")
    assert o["fresh"] is True and o["stale"] is False


def test_offline_says_so_in_words():
    r = run_js("""
const api = await import('./core/api.js');
window.fetch = () => Promise.reject(new TypeError('Failed to fetch'));  // the application has stopped
const res = await api.cmd(['tree']);
out = api.failure(res, ['tree']);
""")
    assert r["out"] == "Any Shape has stopped. Close this window and open the project again."


def test_palette_clicks_make_new_parts_and_shift_adds_into_one():
    r = run_js("""
anyshape.select([]);
const tile = (op) => [...document.querySelectorAll('.tile')].find(b => b.textContent === op);
tile('cone').click();
await wait(500);
tile('wedge').click();
await wait(500);
const sel = anyshape.store.get('selection').paths;
tile('torus').dispatchEvent(new MouseEvent('click', {shiftKey: true, bubbles: true}));
await wait(500);
out = sel;
""")
    assert [a[3] for a in r["sent"] if a[0] == "batch"] == ["shape new cone1", "shape new wedge1"]
    assert r["out"] == ["wedge1"]
    assert ["shape", "add", "wedge1", "torus", "d1=30", "d2=8"] in r["sent"]


def test_joints_with_several_values_and_followers():
    r = run_js("""
const base = {kind: 'made', definition: 'design:x', children: [], params: {}, param_spec: [], props: {}, meta: {}};
const root = {...base, path: '', name: 'rig', kind: 'assembly', children: [
  {...base, path: 'head', name: 'head', joint: {kind: 'ball', value: [10, 0, -5], lo: [-30, null, -90], hi: [30, null, 90]}},
  {...base, path: 'gear', name: 'gear', joint: {kind: 'revolute', value: 40, lo: -180, hi: 180, leader: 'head', ratio: 2}}]};
anyshape.store.set('scene', {rev: 'j1', project: {name: 'rig'}, root, findings: []});
anyshape.select(['head']);
await wait();
const fields = [...document.querySelectorAll('#inspector .insp-sec')].find(x => x.textContent.startsWith('Joint')).querySelectorAll('.field');
const names = [...fields].map(f => f.querySelector('.pname').textContent);
const s = fields[2].querySelector('input[type=range]');
s.value = 45; s.dispatchEvent(new Event('change'));
await wait();
anyshape.select(['gear']);
await wait();
const sec = [...document.querySelectorAll('#inspector .insp-sec')].find(x => x.textContent.startsWith('Joint'));
out = {names, ranges: [fields[0].querySelector('input[type=range]').min, fields[1].querySelector('input[type=range]').min],
  disabled: [...sec.querySelectorAll('input')].every(i => i.disabled), follows: sec.querySelector('.sub').textContent};
""")
    o = r["out"]
    assert o["names"] == ["rx", "ry", "rz"] and o["ranges"] == ["-30", "-180"]
    assert ["pose", "head=10,0,45"] in r["sent"]
    assert o["disabled"] and o["follows"] == "follows head x 2"


def test_refused_value_goes_back_and_unpriced_parts_show():
    r = run_js("""
anyshape.select(['hook']);
await wait();
const field = [...document.querySelectorAll('#inspector .field')].find(f => f.querySelector('.pname')?.textContent === 'reach');
const num = field.querySelector('input.num-field');
const range = [num.min, num.max];
num.value = 500; num.dispatchEvent(new Event('change'));
await wait(300);
const now = [...document.querySelectorAll('#inspector .field')].find(f => f.querySelector('.pname')?.textContent === 'reach').querySelector('input.num-field').value;
out = {range, now, toast: $('#toast').textContent, battery: $('#tree .row[data-path="battery"] .cost').textContent,
  meter: $('.meter').textContent};
""")
    o = r["out"]
    assert o["range"] == ["60", "200"] and o["now"] == "120"
    assert o["toast"] == "Hook.reach: 500 is outside 60 to 200. Reach runs 60 to 200 mm."
    assert o["battery"] == "?" and o["meter"].endswith("+1 unpriced")


def test_a_real_part_shows_its_picture_on_hover(doorstop):
    r = run_js("""
const leaf = [...document.querySelectorAll('#tree .row')].map(r => r.dataset.path).find(p => {
  let n = anyshape.store.get('scene').root;
  for (const seg of p ? p.split('/') : []) n = n?.children.find(c => c.name === seg);
  return n?.shape_key;
});
$(`#tree .row[data-path="${leaf}"]`).dispatchEvent(new MouseEvent('mouseenter'));
const pop = $('.thumb-pop');
for (let i = 0; i < 100 && pop.hidden; i++) await wait(100);
const img = pop.querySelector('img');
out = {leaf, shown: !pop.hidden, size: [img.naturalWidth, img.naturalHeight]};
""", api=doorstop, budget=20000)
    o = r["out"]
    assert o["leaf"] is not None and o["shown"] and o["size"] == [192, 144], o
    assert len(list((doorstop.dir / ".anyshape" / "cache" / "thumbs").glob("*.png"))) == 1


def test_a_part_selected_elsewhere_opens_its_levels():
    r = run_js("""
const rows = () => [...document.querySelectorAll('#tree .row')].map(r => r.dataset.path);
$('#tree .row[data-path="drive"] .caret').click();
await wait();
const closed = rows().includes('drive/motor_l');
anyshape.store.set('zoom', 'drive');
await wait();
anyshape.select(['hook']);
await wait();
const zoom = anyshape.store.get('zoom');
anyshape.select(['drive/motor_l']);
await wait();
out = {closed, zoom, open: rows().includes('drive/motor_l'), sel: $('#tree .row.sel')?.dataset.path};
""")
    assert r["out"] == {"closed": False, "zoom": "", "open": True, "sel": "drive/motor_l"}


def test_library_finds_an_exact_key_on_the_real_verb(doorstop):
    r = run_js("""
const s = $('#palette input[type=search]');
s.value = '608'; s.dispatchEvent(new Event('input'));
await wait(1500);
out = {items: [...document.querySelectorAll('.lib-item')].map(e => e.title.split(':')[0]), text: $('.lib-list').textContent};
""", api=doorstop)
    assert r["out"]["items"] and not r["out"]["text"].endswith("null"), r["out"]


def test_an_edit_that_breaks_the_design_says_where():
    r = run_js("""
const api = await import('./core/api.js');
out = api.failure({code: 1, err: '', rows: [{_: 'set', target: '.deck_z', value: 120},
  {_: 'error', code: 'params.invalid', path: 'deck', msg: 'z 120 above 100'}, {_: 'error', code: 'params.invalid', path: 'arm', msg: 'reach'}]}, ['set', '.deck_z=120']);
""")
    assert r["out"] == "Saved, but deck, arm cannot be built that way: Z 120 above 100. Undo (Cmd Z) takes it back."


def test_the_bill_by_name():
    r = run_js("""
await wait(600);  // the window's own bill is in
anyshape.store.set('bom', {rev: 'b', code: 0, err: '', rows: [{_: 'bought', key: 'sla_12v_18ah', name: 'Battery 12 V 18 Ah', qty: 1, unit: 39, ext: 39}, {_: 'total', total: 39, budget: 400}]});
anyshape.tab('bom');
await wait();
const head = [...document.querySelectorAll('.pane:not([hidden]) table.bom th')].map(t => t.textContent);
out = {head, cell: $('.pane:not([hidden]) table.bom tbody td').textContent, title: $('.pane:not([hidden]) table.bom tbody tr').title};
""")
    o = r["out"]
    assert o["head"][:4] == ["Buy", "qty", "each", "total"] and "key" not in o["head"]
    assert o["cell"] == "Battery 12 V 18 Ah" and o["title"] == "sla_12v_18ah"


def test_a_joint_follows_the_slider_while_held():
    r = run_js("""
anyshape.select(['hook']);
await wait();
const sec = () => [...document.querySelectorAll('#inspector .insp-sec')].find(x => x.textContent.startsWith('Joint'));
const s = sec().querySelector('input[type=range]');
s.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
for (const v of [40, 50, 60]) { s.value = v; s.dispatchEvent(new Event('input')); await wait(100); }
const same = sec()?.querySelector('input[type=range]') === s;
s.dispatchEvent(new Event('change'));
dispatchEvent(new PointerEvent('pointerup'));
await wait(300);
out = {same, value: sec().querySelector('input.num-field').value};
""")
    poses = [a for a in r["sent"] if a[0] == "pose"]
    assert poses[0] == ["pose", "hook=40", "--preview"] and len(poses) >= 3  # shown while held, nothing saved
    assert [a for a in poses if "--preview" not in a] == [["pose", "hook=60"]]  # the release saves one step
    assert r["out"] == {"same": True, "value": "60"}


def test_a_short_window_keeps_the_tree_taller_than_the_palette():
    r = run_js("""
out = {tree: $('#tree').clientHeight, pal: $('#palette').clientHeight, left: $('#left').clientHeight};
""", size="1024,640")
    o = r["out"]
    assert o["tree"] >= 0.6 * o["left"] and o["pal"] < o["tree"]


def test_a_long_tree_name_gives_way_and_reads_in_full_on_hover():
    long = "front_post_left_with_caster_rise_bracket_and_kerb_guard"
    r = run_js("""
const kid = {path: 'p', name: '%s', kind: 'made', definition: 'design:post', children: [], params: {}, param_spec: [], props: {mass_g: 123456}};
const root = {path: '', name: 'cart', kind: 'assembly', children: [kid], props: {}, param_spec: [], params: {}};
anyshape.store.set('scene', {rev: 'long', project: {name: 'cart'}, root, findings: []});
await wait();
const row = $('#tree .row[data-path="p"]');
const fits = (e) => e.scrollWidth <= e.clientWidth;
const name = row.querySelector('.name');
out = {title: name.title, cut: !fits(name), mass: fits(row.querySelector('.mass'))};
""" % long, size="1024,640")
    assert r["out"] == {"title": long, "cut": True, "mass": True}


def test_the_bill_names_every_line_first():
    r = run_js("""
anyshape.tab('bom');
await wait();
anyshape.store.set('bom', {rev: 'b', code: 0, err: '', rows: [{_: 'made', key: 'design:gear_motor', qty: 2}, {_: 'bought', key: 'blade_fuse', qty: 1, unit: 1, ext: 1}, {_: 'total', total: 1, budget: 400}]});
await wait();
const tables = [...document.querySelectorAll('.pane:not([hidden]) table.bom')];
out = tables.map(t => ({head: [...t.querySelectorAll('th')].slice(0, 2).map(x => x.textContent),
  cell: t.querySelector('tbody td').textContent, title: t.querySelector('tbody tr').title}));
""")
    assert r["out"] == [{"head": ["Make", "qty"], "cell": "gear motor", "title": "design:gear_motor"},
                        {"head": ["Buy", "qty"], "cell": "blade fuse", "title": "blade_fuse"}]


# -- the constrained sketch: drawn rough, dimensioned, solved by the application ----------------
SKETCH_JS = """
const vp = anyshape.viewport, cv = vp.three.renderer.domElement, S = () => anyshape.store.get('sketch');
const fire = (type, x, y, buttons) => cv.dispatchEvent(new PointerEvent(type,
  {clientX: x, clientY: y, button: 0, buttons, bubbles: true, pointerId: 1, isPrimary: true}));
const until = async (fn, ms = 15000) => {  // true once fn holds, and a frame later: the sketch is drawn on the next one
  const t0 = performance.now();
  while (performance.now() - t0 < ms) { if (fn()) { await wait(80); return true; } await wait(30); }
  return false;
};
const at = (x, y) => vp.project([x, y, 0]);
const click = (x, y) => { const p = at(x, y); fire('pointermove', p.x, p.y, 0); fire('pointerdown', p.x, p.y, 1); fire('pointerup', p.x, p.y, 0); };
const type = async (v, n) => {  // a value typed into the sketch bar, Enter, and the application's answer
  const f = $('.sk-bar input');
  f.value = String(v);
  f.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
  return until(() => (S()?.constraints || []).length === n && !anyshape.store.get('busy'));
};
const pickLine = (i) => $(`.sk-hit[data-line="${i}"]`).dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
const look = () => ({state: S()?.state, dof: S()?.dof, points: S()?.points, chip: $('.sk-state')?.textContent,
  cons: (S()?.constraints || []).map(c => c.words), lines: [...document.querySelectorAll('.sk-line')].map(l => l.dataset.state),
  glyphs: [...document.querySelectorAll('.sk-glyph')].map(g => g.dataset.type), dims: [...document.querySelectorAll('.sk-dim text')].map(t => t.textContent)});
anyshape.store.set('tool', 'sketch-poly');
await wait(50);
for (const [x, y] of ROUGH) click(x, y);
const first = at(...ROUGH[0]);
fire('pointermove', first.x, first.y, 0);
const drawing = [...document.querySelectorAll('[data-glyph]')].map(d => d.dataset.glyph);
fire('pointerdown', first.x, first.y, 1); fire('pointerup', first.x, first.y, 0);  // closes the loop
fire('pointermove', first.x, first.y - 40, 0); fire('pointerdown', first.x, first.y - 40, 1); fire('pointerup', first.x, first.y - 40, 0);
await until(() => S()?.state);
await anyshape.refresh();
await until(() => document.querySelectorAll('.sk-line').length === ROUGH.length);
const drawn = look(), S0 = S();
"""


@pytest.fixture()
def blank(tmp_path):
    """A new, empty project answered by the real application, its kernel already loaded."""
    from anyshape.cli import dispatch
    from anyshape.context import Ctx, HeadlessHost
    import build123d  # noqa: F401 - loaded here, so the browser's first edit does not wait for it
    quiet = lambda s: None  # noqa: E731
    assert dispatch(["new", "sk"], Ctx(host=HeadlessHost(), project_dir=str(tmp_path), json_mode=True, out=quiet, err=quiet)) == 0
    return RealDesign(tmp_path / "sk")


def test_p_sketchui_rough_quadrilateral_two_dimensions_exact_rectangle(blank):
    """Four rough clicks, two typed lengths: the application solves an exact 400 by 300 rectangle and
    the window says fully defined; a third length conflicts by name; undo is one edit; double-click reopens."""
    import json
    r = run_js("const ROUGH = [[0, 0], [400, 20], [410, 300], [10, 310]];" + SKETCH_JS + """
pickLine(0); await type(400, 6);
const one = look();
pickLine(1); await type(300, 7);
const two = look();
pickLine(0); pickLine(2); await wait(30);
const pair = [...document.querySelectorAll('.sk-bar button')].map(b => b.textContent);
[...document.querySelectorAll('.sk-bar button')].find(b => b.textContent === 'Equal').click();
await until(() => (S()?.constraints || []).length === 8);
const equal = look();
$('.sk-glyph[data-type="equal"]').dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Delete', bubbles: true, cancelable: true}));
await until(() => (S()?.constraints || []).length === 7);
const deleted = look();
pickLine(0); pickLine(1); await wait(30);
const between = [$('.sk-bar input').getAttribute('aria-label'), $('.sk-bar input').value];
await type(90, 8);
const angle = look();
$('.sk-dim[data-type="angle"]').dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Backspace', bubbles: true, cancelable: true}));
await until(() => (S()?.constraints || []).length === 7);
$('.sk-dim[data-n="5"]').dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
await type(500, 7); await until(() => S()?.points?.[1]?.[0] === 500);
const wider = look();
pickLine(2); await type(600, 8);
const conflict = look();
await anyshape.run(['undo']); await anyshape.refresh();
await until(() => S()?.state === 'fully defined');
const undone = look();
anyshape.sketch.close(); await wait(50);
const closed = {bar: $('.sk-bar').hidden, sketch: S()};
const c = at(250, 150);
cv.dispatchEvent(new MouseEvent('dblclick', {clientX: c.x, clientY: c.y, bubbles: true}));
await until(() => S()?.state);
const again = look();
anyshape.sketch.close(); anyshape.select([S0.path]); await until(() => $('#inspector .op-line'));
$('#inspector .op-line').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}));
await until(() => S()?.state);
const feature = look();
document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Delete', bubbles: true, cancelable: true}));  // a key press as the browser sends it, to the page: nothing selected in the sketch, nothing goes
await wait(300);
out = {drawing, drawn, one, two, pair, equal, deleted, between, angle, wider, conflict, undone, closed, again, feature};
""", api=blank, budget=60000)
    o, sent = r["out"], r["sent"]
    add = next(a for a in sent if a[:2] == ["shape", "add"])
    assert "--infer" in add and any(a.startswith("points=") for a in add), add  # stored as a sketch, not a profile
    pts = json.loads(next(a for a in add if a.startswith("points="))[7:])
    assert len(pts) == 4 and any(abs(a[1] - b[1]) > 1e-3 and abs(a[0] - b[0]) > 1e-3 for a, b in zip(pts, pts[1:])), f"not rough: {pts}"
    assert [g.split()[0] for g in o["drawing"]] == ["H", "V", "H", "V"] and "\u25e6" in o["drawing"][-1], o["drawing"]
    d = o["drawn"]
    assert d["state"] == "under-defined" and d["chip"].startswith("Under-defined") and "under-defined" in d["lines"], d
    assert d["glyphs"] == ["fixed", "horizontal", "vertical", "horizontal", "vertical"], d
    assert o["one"]["state"] == "under-defined" and o["one"]["dims"] == ["400"], o["one"]
    two = o["two"]
    x0, y0 = pts[0]
    assert two["state"] == "fully defined" and two["chip"] == "Fully defined" and set(two["lines"]) == {"fully defined"}, two
    assert two["points"] == [[x0, y0], [x0 + 400, y0], [x0 + 400, y0 + 300], [x0, y0 + 300]], two  # an exact rectangle
    assert two["dims"] == ["400", "300"]
    assert o["pair"][:2] == ["Equal", "Parallel"] and o["equal"]["cons"][-1] == "equal 0 2" and o["equal"]["state"] == "fully defined"
    assert o["deleted"]["cons"] == two["cons"]
    assert o["between"] == ["Angle, degrees", "90"]  # the field offers the angle as it is now
    assert o["angle"]["cons"][-1] == "angle 0 1 90" and o["angle"]["dims"] == ["400", "300", "90\u00b0"] and o["angle"]["state"] == "fully defined"
    assert o["wider"]["points"][2] == [x0 + 500, y0 + 300] and o["wider"]["dims"] == ["500", "300"], o["wider"]
    c = o["conflict"]
    assert c["state"] == "conflict" and c["chip"].startswith("Conflict: ") and "distance 2 600" in c["chip"] and "distance 0 500" in c["chip"], c
    assert "conflict" in c["lines"]
    assert o["undone"]["cons"] == o["wider"]["cons"] and o["undone"]["state"] == "fully defined"  # one undo, one edit
    assert o["closed"] == {"bar": True, "sketch": None}
    assert o["again"]["state"] == "fully defined" and o["again"]["dims"] == ["500", "300"], o["again"]
    assert o["feature"]["state"] == "fully defined" and o["feature"]["cons"] == o["again"]["cons"]  # the Features row opens it too
    assert not any(a[0] == "remove" for a in sent), sent  # Delete in an open sketch never removes the part under it
    shape = next(x for x in blank.cmd(["shape", "show", add[2]])["out"].splitlines() if '"_":"shape"' in x)
    h = float(next(a for a in add if a.startswith("h="))[2:])
    assert json.loads(shape)["volume_mm3"] == pytest.approx(500 * 300 * abs(h), rel=1e-6)  # the body follows the dimension


MATE_JS = """
const vp = anyshape.viewport, toast = () => $('#toast').textContent;
anyshape.store.set('tool', 'mate');
await vp.mate({path: 'hook', face: 0, point: [1, 2, 3]}, 'flat');
const none = toast();
anyshape.select(['hook']);
await wait();
await vp.mate({path: 'bracket', face: 0, point: [0, 0, 4]}, 'flat');
const other = toast();
await vp.mate({path: 'hook', face: 2, point: [10, 0.5, 25]}, 'flat');
const next = toast();
await vp.mate({path: 'bracket', face: 1, point: [0, 0, 17.0004]}, 'round');
const mixed = toast();
await vp.mate({path: 'bracket', face: 1, point: [0, 0, 17.0004]}, 'flat');
await wait(300);
"""


def test_mate_tool_holds_a_part_by_two_faces():
    r = run_js(MATE_JS + """
const tool = anyshape.store.get('tool');
const mark = $('.tree-list .row[data-path="hook"] .mated')?.title, marks = document.querySelectorAll('.tree-list .mated').length;
const off = $('#inspector input[aria-label="mate offset"]');
const words = off.closest('.field').previousElementSibling.textContent, moves = !!$('#inspector input[aria-label="position z"]');
off.value = 2; off.dispatchEvent(new Event('change'));
await wait();
$('#inspector input[aria-label="mate flip"]').click();
await wait();
const kept = {...anyshape.store.get('scene').root.children.find(c => c.name === 'hook').meta.mate};
await vp.moveBy(5, 0, 3);        // up and sideways: only the part along the mate counts
await wait(600);
const before = sent.length;
await vp.moveBy(4, 0, 0);        // all sideways: nothing to send, and the reason
const held = toast(), quiet = sent.length === before;
[...document.querySelectorAll('#inspector button')].find(b => b.textContent === 'Free it').click();
await wait();
out = {none, other, next, mixed, tool, mark, marks, words, moves, kept, held, quiet, button: !!$('[data-tool=mate]'),
       freed: !document.querySelector('.tree-list .mated') && !!$('#inspector input[aria-label="position z"]')};
""")
    o = r["out"]
    assert o["button"] and o["none"].startswith("Select a part first")
    assert o["other"].startswith("Click a face of hook first") and o["next"].startswith("Now the flat face")
    assert o["mixed"].startswith("A flat face mates with a flat face")
    assert ["place", "hook", "flush=10,0.5,25,bracket:0,0,17"] in r["sent"]  # each point in its own part's frame
    assert o["tool"] == "select" and o["marks"] == 1 and o["mark"] == "Held by a mate: flush on bracket"
    assert o["words"] == "flush on bracket" and not o["moves"]  # the mate replaces the move and turn fields
    assert ["place", "hook", "offset=2"] in r["sent"] and ["place", "hook", "flip=true"] in r["sent"]
    assert o["kept"]["offset"] == 2 and o["kept"]["flip"] is True
    assert ["place", "hook", "offset=5"] in r["sent"]  # 2 before, 3 more along the mate; the 5 sideways are dropped
    assert o["quiet"] and o["held"].startswith("hook is held by a mate (flush on bracket): it moves only out of the face")
    assert ["place", "hook", "--clear"] in r["sent"] and o["freed"]


MATED_SRC = '''
from anyshape import Assembly, assembly, part


@part
def base():
    from build123d import Box, Cylinder, Pos
    return Box(60, 40, 10) - Pos(20, 10, 0) * Cylinder(6, 10)


@part
def lid():
    from build123d import Box
    return Box(20, 16, 4)


@part
def pin():
    from build123d import Cylinder
    return Cylinder(5, 20)


@assembly
def main():
    a = Assembly()
    a.add("base", base())
    a.add("lid", lid(), at=(-10, -5, 40))
    a.add("pin", pin(), at=(-20, 30, 20))
    return a
'''


def test_mate_tool_on_a_real_design_from_two_clicks(tmp_path):
    """Real faces under real clicks: a round face of the pin and the wall of the hole are concentric, the
    lid's top and the base's top are flush, and the real verb moves the parts."""
    from anyshape.project import Project
    d = tmp_path / "mated"
    d.mkdir()
    (d / "design.py").write_text(MATED_SRC)
    Project(d, {"name": "mated", "root": "design:main"}).save()
    r = run_js("""
const vp = anyshape.viewport, canvas = $('#viewport canvas'), box = canvas.getBoundingClientRect();
const find = (ok) => {  // the first pixel whose face passes `ok`
  for (let y = box.top + 4; y < box.bottom; y += 4) for (let x = box.left + 4; x < box.right; x += 4) {
    const h = vp.pick(x, y, {edges: false});
    if (h && h.face != null && h.normal && ok(h)) return {x, y};
  }
  return null;
};
const click = (p) => { for (const t of ['pointerdown', 'pointerup']) canvas.dispatchEvent(new PointerEvent(t, {clientX: p.x, clientY: p.y, button: 0, bubbles: true})); };
const node = (name) => anyshape.store.get('scene').root.children.find(c => c.name === name);
const at = (name) => { const w = node(name).world; return [w[3], w[7], w[11]].map(v => Math.round(v * 1000) / 1000 + 0); };
for (let i = 0; i < 40 && !find((h) => h.path === 'pin'); i++) await wait(250);
const mate = async (path, own, other) => {
  anyshape.select([path]);
  anyshape.store.set('tool', 'mate');
  await wait();
  const a = find(own), b = find(other);
  if (!a || !b) return [!!a, !!b];
  click(a);
  await wait();
  click(b);
  for (let i = 0; i < 60 && !node(path).meta.mate; i++) { await wait(250); await anyshape.refresh(); }  // the real verb builds
  await wait(300);
  return [true, true];
};
const up = (h) => h.normal[2] > 0.99, side = (h) => Math.abs(h.normal[2]) < 0.05;
const found1 = await mate('pin', (h) => h.path === 'pin' && side(h),
  (h) => h.path === 'base' && side(h) && Math.abs(Math.hypot(h.point[0] - 20, h.point[1] - 10) - 6) < 0.2);
const pin = at('pin'), pinMate = node('pin').meta.mate;
const found2 = await mate('lid', (h) => h.path === 'lid' && up(h), (h) => h.path === 'base' && up(h));
const lid = at('lid'), lidMate = node('lid').meta.mate, tool = anyshape.store.get('tool');
await wait();
await vp.moveBy(7, 0, 2.5);  // dragged up and across: the mate lets it go up only, as its offset
for (let i = 0; i < 60 && node('lid').meta.mate.offset !== 2.5; i++) { await wait(250); await anyshape.refresh(); }
const lifted = at('lid');
await vp.moveBy(3, 0, 0);
out = {found1, found2, pin, lid, lifted, pinMate, lidMate, tool, held: $('#toast').textContent, face: anyshape.store.get('selection').face,
       marks: [...document.querySelectorAll('.tree-list .mated')].map(m => m.closest('.row').dataset.path)};
""", api=RealDesign(d), budget=30000)
    o = r["out"]
    assert o["found1"] == [True, True] and o["found2"] == [True, True], o
    placed = [a for a in r["sent"] if a[0] == "place"]
    assert [a[1:2] + [a[2].split("=")[0]] for a in placed[:2]] == [["pin", "concentric"], ["lid", "flush"]], r["sent"]
    assert placed[2:] == [["place", "lid", "offset=2.5"]] and o["lifted"] == [0, 0, 9.5]  # the drag, along the mate only
    assert o["pinMate"]["kind"] == "concentric" and o["pinMate"]["on"] == "base"
    assert o["pin"][:2] == [20, 10] and o["pin"][2] == 0  # in the hole, middle on middle
    assert o["lidMate"]["kind"] == "flush" and o["lid"] == [0, 0, 7]  # top on top: turned over, centre on centre
    assert o["tool"] == "select" and sorted(o["marks"]) == ["lid", "pin"]
    assert o["face"] is None  # the picked face moved with the part: no size label is left where it was
    assert o["held"].startswith("lid is held by a mate (flush on base): it moves only out of the face")


def test_the_tool_says_what_it_wants_next_and_the_top_bar_fits():
    """h_ux: a status line names the next click of the current tool, Escape clears it; at 1200 px
    the last button is inside the window."""
    r = run_js("""
const key = (k, o = {}) => window.dispatchEvent(new KeyboardEvent('keydown', {key: k, ...o}));
const p = () => $('#prompt').hidden ? '' : $('#prompt').textContent;
const idle = p();
anyshape.store.set('tool', 'sketch-rect'); const sketch = p();
key('Escape'); key('i'); const measure = p();
key('Escape'); const esc = p();
const last = [...document.querySelectorAll('#top button')].pop().getBoundingClientRect();
key('x'); await wait(300);
const pop = document.querySelector('#viewport > .pop:not([hidden])')?.getBoundingClientRect();
const vp = $('#viewport').getBoundingClientRect();
out = {idle, sketch, measure, esc, fits: last.right <= innerWidth,
       popInView: !!pop && pop.right <= vp.right && pop.left >= vp.left};
""")
    o = r["out"]
    assert o["idle"] == "" and o["esc"] == "", o
    assert o["sketch"].startswith("Sketch rectangle: drag a rectangle") and o["sketch"].endswith("Esc ends."), o
    assert o["measure"].startswith("Measure: click a face"), o
    assert o["fits"] and o["popInView"], o  # the section control never covers the inspector


def test_the_report_wears_the_windows_look_and_files_say_where_they_are():
    """The report was a raw white block; the files named no folder and nothing told an old one from a new one."""
    r = run_js("""
[...document.querySelectorAll('#top button')].find(b => b.textContent === 'Report').click();
await wait(600);
const src = $('iframe.sheet')?.src, text = src ? await (await fetch(src)).text() : '', tab = $('.tab.on').textContent;
anyshape.tab('files'); await wait(200);
const rows = [...document.querySelectorAll('table.files tr')].map((r) => [r.cells[0].textContent, r.cells[1].textContent]);
out = {dark: /@media screen[^]*background: #22272e/.test(text), tab, where: $('.files-at .where').textContent, rows};
""")
    o = r["out"]
    assert o["dark"] and o["tab"] == "Report" and o["where"] == "~/designs/cart_mover/out", o
    assert o["rows"] == [["report.html", "older than the design"], ["report.md", ""]], o


def test_right_drag_orbits_even_while_sketching():
    """Left is a part's, a handle's or the sketch's, else the camera's; right, middle and Ctrl + left always are."""
    r = run_js("""
const vp = anyshape.viewport;
if (!vp?.three) { out = 'no viewport'; } else {
  const cv = vp.three.renderer.domElement, MOUSE = vp.three.THREE.MOUSE, b = () => ({...vp.three.controls.mouseButtons});
  const press = (o) => { for (const t of ['pointerdown', 'pointerup']) cv.dispatchEvent(new PointerEvent(t, {clientX: 300, clientY: 560, pointerId: 1, bubbles: true, ...o})); return b().LEFT; };
  const idle = [press({}), press({ctrlKey: true})];
  anyshape.store.set('tool', 'sketch-rect');
  out = {idle, sketch: [press({}), press({ctrlKey: true})], right: b().RIGHT === MOUSE.ROTATE, middle: b().MIDDLE === MOUSE.PAN, pan: MOUSE.PAN, orbit: MOUSE.ROTATE};
}
""")
    o = r["out"]
    if o == "no viewport":
        pytest.skip("no WebGL in this browser")
    # the controls turn their pan into an orbit while Ctrl is down
    assert o["idle"] == [o["orbit"], o["pan"]] and o["sketch"] == [-1, o["pan"]] and o["right"] and o["middle"], o


def test_parts_by_hand_on_a_real_project(blank):
    """Corner, drag, hole, group and undo through the real application: the scene takes each, one undo step each."""
    r = run_js(KEY_JS + """
const run = (...a) => anyshape.run(a), vp = anyshape.viewport, root = () => anyshape.store.get('scene').root;
const part = (p) => root().children.find(c => c.path === p), count = async () => (await anyshape.api.cmd(['undo', '--list'])).rows.length;
const until = async (f, ms = 12000) => { for (let i = 0; i < ms / 50; i++) { if (f()) return true; await wait(50); if (i % 8 === 7) await anyshape.refresh(); } return false; };  // no event stream here
for (const [n, x] of [['slab', 0], ['peg', 60]]) {
  await run('shape', 'new', n); await run('shape', 'add', n, 'box', 'size=20,20,20'); await run('add', '/', n, `shape:${n}`, `pos=${x},0,0`);
}
await anyshape.refresh();
if (!vp?.three) { out = 'no viewport'; } else {
const ready = () => until(() => vp.stats().loading === 0 && vp.stats().items === root().children.length);
await ready(); vp.fit(null, 0);
const cv = vp.three.renderer.domElement;
const ev = (t, x, y, o = {}) => cv.dispatchEvent(new PointerEvent(t, {clientX: x, clientY: y, buttons: t === 'pointerup' ? 0 : 1, bubbles: true, cancelable: true, pointerId: 1, ...o}));
const drag = (a, b, o) => { ev('pointerdown', a.x, a.y, o); ev('pointermove', (a.x + b.x) / 2, (a.y + b.y) / 2, o); ev('pointermove', b.x, b.y, o); ev('pointerup', b.x, b.y, o); };
const P = (x, y, z) => vp.project([x, y, z]), H = (id) => vp.handles().find(h => h.id === id);
const size = (p) => { const b = vp.three.items.get(p).mesh.geometry.boundingBox; return [b.max.x - b.min.x, b.max.y - b.min.y, b.max.z - b.min.z].map(v => +v.toFixed(3)); };
anyshape.select(['slab']);
const n0 = await count();
drag(H('c11'), P(20, 15, 0));
const stretched = vp.three.items.get('slab').group.matrix.elements[0];  // the old mesh, stretched until the new one is in
await until(() => size('slab')[0] === 30); await ready();
const sized = {op: part('slab').meta.ops[0].size, mesh: size('slab'), steps: await count() - n0, rest: vp.three.items.get('slab').group.matrix.elements[0]};
anyshape.select(['slab', 'peg']);
const n1 = await count(), g = P(55, -5, 20);
drag(g, P(55, 5, 20));
await until(() => part('peg').local[7] === 10 && part('slab').local[7] === 10);
const both = [part('slab').local[7], part('peg').local[7], await count() - n1];
anyshape.select(['peg']); key('h'); await until(() => part('peg').hole);
const hole = part('peg').hole;
drag(P(55, 5, 20), P(23, 5, 20), {shiftKey: true}); await until(() => part('peg').local[3] < 40);
const at = part('peg').local[3];
anyshape.select(['slab', 'peg']); key('g', {metaKey: true}); await until(() => root().children.length === 1);
const grouped = root().children.map(c => [c.path, !!c.meta.group]), one = [...anyshape.store.get('selection').paths];
await ready(); key('g', {metaKey: true, shiftKey: true}); await until(() => root().children.length === 2);
out = {stretched, sized, both, hole, at, grouped, one, back: root().children.map(c => c.path).sort(), toast: $('#toast').className + ': ' + $('#toast').textContent};
}
""", api=blank, budget=60000)
    o = r["out"]
    if o == "no viewport":
        pytest.skip("no WebGL in this browser")
    assert o["stretched"] == 1.5 and o["sized"] == {"op": [30, 25, 20], "mesh": [30, 25, 20], "steps": 1, "rest": 1}, o
    assert o["both"] == [10, 10, 1] and o["hole"] is True and o["at"] == 28, o
    assert len(o["grouped"]) == 1 and o["grouped"][0][1] and o["one"] == [o["grouped"][0][0]], o
    assert o["back"] == ["peg", "slab"] and o["toast"].endswith(("open the project again.", ": ")), o  # no event stream here


def test_a_new_part_rests_on_the_plane(blank):
    """A ball, a ring and a bought part are centred on their own origin; clicked in, each still stands on the ground."""
    r = run_js("""
const root = () => anyshape.store.get('scene').root, names = [];
const until = async (f) => { for (let i = 0; i < 200; i++) { if (f()) return; await wait(50); if (i % 8 === 7) await anyshape.refresh(); } };
for (const op of ['sphere', 'torus', 'box']) {
  [...document.querySelectorAll('.tile')].find(b => b.textContent === op).click();
  await until(() => root().children.some(c => c.name === op + '1' && c.props?.bbox));
}
const {place} = await import('./shell/palette.js');
await place({type: 'lib', key: 'nema17'}, anyshape);
await until(() => root().children.length === 4);
out = Object.fromEntries(root().children.map(c => [c.name, [c.props.bbox[2], c.local[11]].map(v => +v.toFixed(4))]));
""", api=blank, budget=60000)
    assert r["out"] == {"sphere1": [0, 0], "torus1": [0, 0], "box1": [0, 0], "nema171": [0, 40]}, r["out"]


def test_adding_parts_keeps_the_ground_in_view(blank):
    """An empty project opens on its ground plane; parts added to it never move the camera: one that lands out
    of view is named, and F shows it."""
    r = run_js("""
const vp = anyshape.viewport, root = () => anyshape.store.get('scene').root;
if (!vp?.three) { out = 'no viewport'; } else {
const until = async (f) => { for (let i = 0; i < 200; i++) { if (f()) return; await wait(50); if (i % 8 === 7) await anyshape.refresh(); } };
const cv = vp.three.renderer.domElement, r = cv.getBoundingClientRect(), T = vp.three.THREE;
const inside = (p) => { const s = vp.project(p); return s.x >= r.left && s.x <= r.right && s.y >= r.top && s.y <= r.bottom; };
const px = () => { const a = vp.project([0, 0, 0]), b = vp.project([20, 0, 0]); return Math.hypot(a.x - b.x, a.y - b.y); };
const ground = () => { const g = vp.three.scene.getObjectByProperty('type', 'LineSegments'); let half = 0;
  vp.three.scene.traverse((o) => { if (o.userData.step) half = o.geometry.attributes.position.getX(2) * -1; });
  return [half, [[-1, -1], [1, -1], [1, 1], [-1, 1]].every(([x, y]) => inside([x * half * 0.99, y * half * 0.99, 0]))]; };
window.matchMedia = () => ({matches: true});  // reduced motion: the camera moves at once, with or without frames
const first = {px: px(), ground: ground()}, steps = [];
for (let i = 1; i <= 7; i++) {
  [...document.querySelectorAll('.tile')].find(b => b.textContent === 'box').click();
  await until(() => vp.three.items.get('box' + i)?.mesh && vp.stats().loading === 0);
  await wait(300); vp.render();
  const b = new T.Box3().setFromObject(vp.three.items.get('box' + i).mesh);
  steps.push({px: px(), seen: [b.min, b.max].every((p) => inside(p.toArray())), said: anyshape.store.get('say')?.text || ''});
}
window.dispatchEvent(new KeyboardEvent('keydown', {key: 'f'})); await wait(100);
const b7 = new T.Box3().setFromObject(vp.three.items.get('box7').mesh), fits = [b7.min, b7.max].every((p) => inside(p.toArray()));
out = {first, steps, fits, width: r.width};
}
""", api=blank, budget=60000)
    o = r["out"]
    if o == "no viewport":
        pytest.skip("no WebGL in this browser")
    assert o["first"]["ground"] == [80, True] and o["first"]["px"] < o["width"] / 5, o
    assert [round(s["px"], 2) for s in o["steps"]] == [round(o["first"]["px"], 2)] * 7, o  # the camera stayed
    assert o["steps"][0]["seen"] and not o["steps"][0]["said"] and not o["steps"][-1]["seen"], o
    assert o["steps"][-1]["said"] == "box7 is outside the view. F shows it." and o["fits"], o


def test_a_new_part_takes_a_name_nothing_has(blank):
    """prism1 is a shape no part uses and prism2 a part of another shape: the tile's is prism3, then prism4 at
    once after it, beside it; one undo takes one part away, its shape too."""
    r = run_js("""
const root = () => anyshape.store.get('scene').root, names = () => root().children.map(c => c.name).sort();
const until = async (f) => { for (let i = 0; i < 200; i++) { if (f()) return; await wait(50); if (i % 8 === 7) await anyshape.refresh(); } };
for (const a of [['shape', 'new', 'prism1'], ['shape', 'new', 'other'], ['shape', 'add', 'other', 'box', 'size=9,9,9'], ['add', '/', 'prism2', 'shape:other']]) await anyshape.run(a);
await anyshape.refresh();
const tile = [...document.querySelectorAll('.tile')].find(b => b.textContent === 'prism');
tile.click(); tile.click();
await until(() => root().children.length === 3);
const made = names(), toast = $('#toast').textContent;
await anyshape.run(['undo']); await anyshape.refresh();
const shapes = (await anyshape.api.cmd(['shape', 'list'])).rows.filter(r => r._ === 'shape').map(r => r.name);
out = {made, toast, back: names(), shapes};
""", api=blank, budget=60000)
    o = r["out"]
    assert o["made"] == ["prism2", "prism3", "prism4"], (o, r["sent"])
    assert "not used yet" not in o["toast"] and o["back"] == ["prism2", "prism3"] and "prism4" not in o["shapes"], o


HANDS_JS = """
const vp = anyshape.viewport, root = () => anyshape.store.get('scene').root, part = (p) => root().children.find(c => c.path === p);
const until = async (f) => { for (let i = 0; i < 240; i++) { if (f()) return true; await wait(50); if (i % 8 === 7) await anyshape.refresh(); } return false; };
const cv = vp?.three?.renderer.domElement;
const ev = (t, x, y, o = {}) => cv.dispatchEvent(new PointerEvent(t, {clientX: x, clientY: y, buttons: t === 'pointerup' ? 0 : 1, bubbles: true, cancelable: true, pointerId: 1, ...o}));
const drag = (a, b, o) => { ev('pointerdown', a.x, a.y, o); ev('pointermove', (a.x + b.x) / 2, (a.y + b.y) / 2, o); ev('pointermove', b.x, b.y, o); ev('pointerup', b.x, b.y, o); };
const P = (x, y, z) => vp.project([x, y, z]), H = (id) => vp.handles().find(h => h.id === id);
const ready = () => until(() => vp.stats().loading === 0 && vp.stats().items === root().children.length);
const tile = async (op) => { const n = root().children.length; [...document.querySelectorAll('.tile')].find(b => b.textContent === op).click(); await until(() => root().children.length === n + 1); await ready(); };
const meshVolume = (p) => { const g = vp.three.items.get(p).mesh.geometry, a = g.attributes.position.array, I = g.index.array; let v = 0;
  for (let i = 0; i < I.length; i += 3) { const [p, q, r] = [I[i] * 3, I[i + 1] * 3, I[i + 2] * 3];
    v += a[p] * (a[q + 1] * a[r + 2] - a[q + 2] * a[r + 1]) - a[p + 1] * (a[q] * a[r + 2] - a[q + 2] * a[r]) + a[p + 2] * (a[q] * a[r + 1] - a[q + 1] * a[r]); }
  return v / 6; };
"""


def test_a_group_cuts_its_hole_at_once(blank):
    """A box and a cylinder from the palette, the cylinder dragged onto a corner of the box and made a hole with
    H, both taken with Shift and a drag on empty space, then the Group button: one part, the quarter round gone
    from what is drawn and from what is measured; one undo brings both back."""
    import math
    r = run_js(KEY_JS + HANDS_JS + """
if (!cv) { out = 'no viewport'; } else {
await tile('box'); await tile('cylinder');
vp.fit(null, 0);
const x = part('cylinder1').local[3];
drag(P(x - 6, -4, 20), P(10 - 6, 10 - 4, 20)); await until(() => part('cylinder1').local[3] === 10 && part('cylinder1').local[7] === 10);
const at = [part('cylinder1').local[3], part('cylinder1').local[7]];
key('h'); await until(() => part('cylinder1').hole); await ready();
anyshape.select([]); vp.fit(null, 0);
const c = []; for (const X of [-10, 20]) for (const Y of [-10, 20]) for (const Z of [0, 20]) c.push(P(X, Y, Z));
const xs = c.map(q => q.x), ys = c.map(q => q.y);
drag({x: Math.min(...xs) - 5, y: Math.min(...ys) - 5}, {x: Math.max(...xs) + 5, y: Math.max(...ys) + 5}, {shiftKey: true});
await wait(100);
const sel = [...anyshape.store.get('selection').paths].sort(), top = $('#top [data-act=group]').disabled;
const b = [...document.querySelectorAll('#inspector button')].find(b => b.textContent === 'Group');
b.click(); await until(() => root().children.length === 1); await ready();
const g = root().children[0];
out = {at, sel, top, path: g.path, chosen: anyshape.store.get('selection').paths, volume: g.props.volume_mm3, drawn: meshVolume(g.path), size: g.props.size,
  corner: vp.pick(P(8, 8, 20).x, P(8, 8, 20).y, {edges: false})?.point ?? null};
await anyshape.run(['undo']); await until(() => root().children.length === 2);
out.back = [...root().children.map(c => c.path)].sort();
}
""", api=blank, budget=90000)
    o = r["out"]
    if o == "no viewport":
        pytest.skip("no WebGL in this browser")
    want = 8000 - math.pi * 100 / 4 * 20
    assert o["at"] == [10, 10] and o["sel"] == ["box1", "cylinder1"] and o["top"] is False, o
    assert o["chosen"] == [o["path"]] and o["volume"] == pytest.approx(want, rel=1e-6), o
    assert o["drawn"] == pytest.approx(want, rel=0.01) and o["size"] == pytest.approx([20, 20, 20], abs=1e-3), o
    assert o["corner"] is None or o["corner"][2] < 19, o  # the pointer falls through where the corner was
    assert o["back"] == ["box1", "cylinder1"], o


def test_keys_act_on_what_the_command_before_them_left(blank):
    """D then an arrow at once: the nudge starts from the dropped height. Arrows move a part picked in the parts
    list once the pointer is over the view, and a burst of them is one undo step."""
    r = run_js(KEY_JS + HANDS_JS + """
if (!cv) { out = 'no viewport'; } else {
await tile('box');
await anyshape.run(['place', 'box1', 'pos=0,0,12']); await until(() => part('box1').local[11] === 12);
const here = () => [3, 7, 11].map(i => part('box1').local[i]), press = (k) => document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: k, bubbles: true, cancelable: true}));
const row = [...document.querySelectorAll('#tree .row')].find(r => r.textContent.includes('box1'));
row.click(); document.querySelector('#tree [tabindex]')?.focus(); await wait(100);
const inTree = !!document.activeElement.closest('#tree');
cv.dispatchEvent(new PointerEvent('pointerenter', {clientX: 600, clientY: 300}));
press('d'); press('ArrowRight');
await until(() => here()[11 - 9] === 0 && (here()[0] || here()[1])); await wait(700);
const dropped = here();
for (let i = 0; i < 3; i++) { press('ArrowRight'); await wait(120); }
await until(() => Math.abs(here()[0]) + Math.abs(here()[1]) === 4);
const three = here();
await anyshape.run(['undo']); await until(() => Math.abs(here()[0]) + Math.abs(here()[1]) === 1);
const undone = here(), n = sent.length; // nudges, then a lock at once: all of them land, and the lock after them
press('ArrowRight'); press('ArrowRight'); document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'l', metaKey: true, bubbles: true, cancelable: true}));
await until(() => part('box1').locked || part('box1').meta?.locked);
out = {inTree, dropped, three, undone, locked: here(), verbs: sent.slice(n).map(a => a[0]).filter(v => ['place', 'lock'].includes(v))};
}
""", api=blank, budget=90000)
    o = r["out"]
    if o == "no viewport":
        pytest.skip("no WebGL in this browser")
    assert o["inTree"] and o["dropped"][2] == 0 and abs(o["dropped"][0]) + abs(o["dropped"][1]) == 1, o
    assert abs(o["three"][0]) + abs(o["three"][1]) == 4 and o["three"][2] == 0 and o["undone"] == o["dropped"], o
    assert o["verbs"] == ["place", "lock"] and abs(o["locked"][0]) + abs(o["locked"][1]) == 3, o


def test_a_ball_is_stretched_by_hand(blank):
    """A corner of a ball pulled out: a stretch on the shape, the kernel's size and volume those asked for, the
    inspector saying so; Shift sizes the stretched ball evenly and its numbers grow."""
    import math
    r = run_js(KEY_JS + HANDS_JS + """
if (!cv) { out = 'no viewport'; } else {
await tile('sphere'); vp.fit(null, 0);
anyshape.select(['sphere1']); await wait(200);
drag(H('c11'), P(20, 14, 0));
await until(() => part('sphere1').meta.ops.length === 2); await ready(); await wait(400);
const n = part('sphere1'), row = [...document.querySelectorAll('#inspector .op')].at(-1);
const one = {ops: n.meta.ops, size: n.props.size, volume: n.props.volume_mm3, box: n.props.bbox, row: row.textContent, by: [...row.querySelectorAll('.op-sizes input')].map(i => +i.value)};
const field = row.querySelector('.op-sizes input');
field.value = '36'; field.dispatchEvent(new Event('change', {bubbles: true}));
await until(() => part('sphere1').meta.ops[1].by[0] !== 1.5); await ready(); await wait(300);
const typed = {by: part('sphere1').meta.ops[1].by, size: part('sphere1').props.size};
await anyshape.run(['undo']); await until(() => part('sphere1').meta.ops[1].by[0] === 1.5); await ready(); await wait(300);
drag(H('x1'), P(35, 2, 0), {shiftKey: true});
await until(() => part('sphere1').meta.ops[0].d !== 20); await ready();
const m = part('sphere1');
out = {one, typed, even: {d: m.meta.ops[0].d, by: m.meta.ops[1].by, box: m.props.bbox}, toast: $('#toast').className};
}
""", api=blank, budget=90000)
    o = r["out"]
    if o == "no viewport":
        pytest.skip("no WebGL in this browser")
    one = o["one"]
    assert [x["op"] for x in one["ops"]] == ["sphere", "stretch"] and one["ops"][1]["by"] == [1.5, 1.2, 1], o
    assert one["size"] == pytest.approx([30, 24, 20], abs=1e-3) and one["box"] == pytest.approx([-10, -10, 0, 20, 14, 20], abs=1e-3), o
    assert one["volume"] == pytest.approx(4 / 3 * math.pi * 1000 * 1.8, rel=2e-5), o
    assert "stretch" in one["row"] and "1.5 x 1.2 x 1 times its size" in one["row"] and one["by"] == [30, 24, 20], o
    assert o["typed"]["by"] == [1.8, 1.2, 1] and o["typed"]["size"] == pytest.approx([36, 24, 20], abs=1e-3), o  # 36 mm typed
    assert o["even"]["d"] == 30 and o["even"]["by"] == [1.5, 1.2, 1], o
    assert o["even"]["box"] == pytest.approx([-10, -16, 0, 35, 20, 30], abs=2e-3), o


def test_a_length_takes_a_typed_unit():
    """h_ux: a size field took only bare numbers; '1 in' or '2.5 cm' vanished. Now they become mm."""
    r = run_js("""
const m = await import('./shell/inspector.js');
const parsed = ['25.4', '1 in', '1"', '2.5cm', '-3 mm', '0.1 m', 'abc', '1 kg'].map(m.typed);
anyshape.select(['chassis']); await wait();
const f = [...document.querySelectorAll('#inspector .field')].find(f => f.querySelector('.pname')?.textContent === 'length').querySelector('input.num-field');
f.value = '2 ft'; f.dispatchEvent(new Event('change')); await wait();
out = {parsed: parsed.map(x => Number.isNaN(x) ? null : +x.toFixed(3)), shown: f.value};
""")
    assert r["out"]["parsed"] == [25.4, 25.4, 25.4, 25, -3, 100, None, None], r
    assert r["out"]["shown"] == "609.6" and ["set", "chassis.length=609.6"] in r["sent"], r


@pytest.mark.parametrize("size", ["1200,800", "1000,700"])
def test_standard_views_are_one_click_in_the_view_corner(size):
    """h_ux2: the named views were top bar text that a window under 1150 px hid; now the view cube and its
    buttons sit in the viewport's top-left corner at every size, each one click, and are not stated twice.
    On a real project the buttons did nothing when the verb's round trip did not come back; the camera now
    turns at once."""
    r = run_js("""
const ctl = $('#viewport > .viewctl'), vp = $('#viewport').getBoundingClientRect(), b = ctl.getBoundingClientRect();
anyshape.api.cmd = async () => ({code: 1, err: 'offline'});  // no round trip: the camera must still turn
const turned = [], cam = anyshape.viewport.camera;  // the tween needs frames headless Chrome does not draw, so the call is seen
anyshape.viewport.camera = (v) => (turned.push(v), cam(v));
ctl.querySelector('[data-view=front]').click();
const cuts = [], sec = anyshape.viewport.section;
anyshape.viewport.section = (...a) => (cuts.push(a), sec(...a));
window.dispatchEvent(new KeyboardEvent('keydown', {key: 'x'})); await wait(300);
window.dispatchEvent(new KeyboardEvent('keydown', {key: 'x'})); await wait(300);
const parts = [], ex = anyshape.viewport.explode;
anyshape.viewport.explode = (k) => (parts.push(k), ex(k));
$('#top [aria-label^="Explode"]').click(); await wait(300);
anyshape.api.cmd = async (argv) => { sent.push(argv.map(String)); return {code: 0}; };
for (const v of ['front', 'top', 'right']) ctl.querySelector(`[data-view=${v}]`).click();
ctl.querySelector('[data-act=home]').click();
await wait(200);
out = {turned, cuts: cuts.map(a => a.length), parts, labels: [...ctl.querySelectorAll('.mid')].map(s => s.textContent), fit: !!ctl.querySelector('[aria-label^="Fit"]'),
       inView: b.left >= vp.left && b.top >= vp.top && b.right <= vp.right && b.bottom <= vp.bottom && ctl.offsetParent !== null,
       inTop: document.querySelectorAll('#top [data-view], #top [aria-label^="Fit"]').length};
""", size=size)
    o = r["out"]
    assert o["labels"] == ["Front", "Back", "Right", "Left", "Top", "Bottom"] and o["fit"], o
    assert o["inView"] and o["inTop"] == 0 and o["turned"] == ["front", "front", "top", "right", "iso"], o
    assert o["cuts"] == [2, 0] and o["parts"] == [0.5], o  # section and explode act at once too
    for v in ("iso", "front", "top", "right"):
        assert ["view", "camera", v] in r["sent"], r["sent"]
