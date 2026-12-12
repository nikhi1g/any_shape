"""The viewport (anyshape/app/ui/view/): the ASM1 reader, and the real thing in headless Chrome.

Run alone through the slot: tools/slot tools/py -m pytest tests/test_view.py
"""
from __future__ import annotations

import base64
import importlib.util
import json
import shutil
import struct
import subprocess
import threading
from pathlib import Path

import pytest

UI = Path(__file__).resolve().parents[1] / "anyshape" / "app" / "ui"
DEV = UI / "view" / "dev"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"anyshape_view_dev_{name}", DEV / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


serve = _load("serve")
chrome = _load("chrome")


def _header(b: bytes) -> dict:
    assert b[:4] == b"ASM1"
    (h,) = struct.unpack_from("<I", b, 4)
    assert h % 4 == 0
    return json.loads(b[8:8 + h])


def test_fixture_meshes_follow_asm1():
    b = serve.box(10, 20, 30)
    hd = _header(b)
    assert (hd["v"], hd["t"], hd["s"], hd["faces"], hd["edges"]) == (24, 12, 12, 6, 12)
    assert hd["bbox"] == [-5, -10, 0, 5, 10, 30]
    h = struct.unpack_from("<I", b, 4)[0]
    assert len(b) == 8 + h + 4 * (24 * 6 + 12 * 4 + 12 * 7)
    c = _header(serve.cylinder(10, 5, n=12))
    assert (c["faces"], c["edges"], c["t"]) == (3, 3, 12 * 4)


def test_vendored_three_is_pinned_with_its_licence():
    v = UI / "vendor" / "three"
    assert "MIT License" in (v / "LICENSE").read_text()
    assert "0.187.0" in (v / "README.md").read_text()
    assert "REVISION = '187'" in (v / "three.core.js").read_text()
    for f in ("OrbitControls.js", "TransformControls.js"):
        src = (v / "controls" / f).read_text()
        assert "from '../three.module.js'" in src and "from 'three'" not in src.split("@three_import")[0]


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_viewport_modules_load():
    """A parse or import error found in a second, before a browser waits on it."""
    js = "".join(f"await import({json.dumps((UI / 'view' / f).as_uri())});" for f in ("viewport.js", "asm1.js", "dev/selftest.js"))
    out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr[-2000:]


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_asm1_reader_matches_the_writer(tmp_path):
    f = tmp_path / "box.asm1"
    f.write_bytes(serve.box(10, 20, 30))
    js = (
        f"import {{ parseASM1, groupBy }} from {json.dumps((UI / 'view' / 'asm1.js').as_uri())};"
        f"import {{ readFileSync }} from 'node:fs';"
        f"const b = readFileSync({json.dumps(str(f))});"
        "const m = parseASM1(new Uint8Array(b.buffer, b.byteOffset, b.byteLength));"
        "const g = groupBy(m.triFace, m.header.faces);"
        "console.log(JSON.stringify({v: m.positions.length / 3, t: m.index.length / 3, s: m.segEdge.length,"
        " face4: Array.from(g.order.subarray(g.start[4], g.start[5])), z: Math.max(...m.positions.filter((_, i) => i % 3 == 2))}));"
    )
    out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    r = json.loads(out.stdout)
    assert r == {"v": 24, "t": 12, "s": 12, "face4": [8, 9], "z": 30}


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_asm1_reader_refuses_damaged_meshes(tmp_path):
    good = serve.box(10, 20, 30)
    h = struct.unpack_from("<I", good, 4)[0]
    bad_index = bytearray(good)
    struct.pack_into("<I", bad_index, 8 + h + 4 * 24 * 6, 99)  # the first triangle's first vertex: 99 of 24
    cases = {"truncated": good[:-8], "magic": b"ASM2" + good[4:], "index": bytes(bad_index)}
    for name, b in cases.items():
        (tmp_path / name).write_bytes(b)
    js = (
        f"import {{ parseASM1 }} from {json.dumps((UI / 'view' / 'asm1.js').as_uri())};"
        "import { readFileSync } from 'node:fs';"
        f"const out = {{}};"
        f"for (const n of {json.dumps(list(cases))}) {{ const b = readFileSync({json.dumps(str(tmp_path))} + '/' + n);"
        " try { parseASM1(new Uint8Array(b.buffer, b.byteOffset, b.byteLength)); out[n] = 'parsed'; } catch (e) { out[n] = e.message; } }"
        "console.log(JSON.stringify(out));"
    )
    r = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert "the header needs" in out["truncated"] and "not an ASM1" in out["magic"] and "names vertex 99 of 24" in out["index"], out


def _selftest(query: str, project=None, **kw):
    srv = serve.Fixture(0, project)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        res = chrome.run(f"http://127.0.0.1:{srv.server_address[1]}/?{query}", **kw)
    finally:
        srv.close()
        t.join(5)
    return json.loads(res["value"]), srv


needs_chrome = pytest.mark.skipif(not Path(chrome.CHROME).exists(), reason="Google Chrome is not installed")


@needs_chrome
def test_500_instances_at_60_fps_on_the_gpu():
    out, _ = _selftest("selftest=perf", gpu=True)
    assert not out["errors"] and out["checks"]["500 loaded"]["ok"], out
    if "SwiftShader" in out["perf"].get("gpu", "SwiftShader"):
        pytest.skip("no GPU in this browser")
    assert out["perf"]["msPerFrame"] < 1000 / 60, out["perf"]


@needs_chrome
def test_viewport_in_headless_chrome(tmp_path):
    out, srv = _selftest("selftest=1", png=tmp_path / "view.png")
    failed = {k: v for k, v in out["checks"].items() if not v["ok"]}
    assert not out["errors"] and not failed, json.dumps({"errors": out["errors"], "failed": failed}, indent=1)
    # two parts cut, two cap colours: a section through an assembly reads part by part
    assert len(out["checks"]["section caps take their parts' colours"]["info"]["drawn"]) >= 2, out["checks"]
    replies = {b["id"]: b["data"] for p, b in srv.posts if p == "/api/ui/reply"}
    assert base64.b64decode(replies["shot-1"]["png"])[:8] == b"\x89PNG\r\n\x1a\n"
    assert replies["sel-1"]["paths"] == ["cart"] and replies["sel-1"]["face"] == 4
    png = (tmp_path / "view.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", png[16:24]) == (1280, 800)
    print("perf", out.get("perf"))


@needs_chrome
def test_parts_are_handled_by_hand(tmp_path):
    """view/hands.js: real pointer and key events on the canvas, and the one command each gesture sends."""
    out, _ = _selftest("selftest=hands", png=tmp_path / "hands.png")
    failed = {k: v for k, v in out["checks"].items() if not v["ok"]}
    assert not out["errors"] and not failed, json.dumps({"errors": out["errors"], "failed": failed}, indent=1)
    assert len(out["checks"]) > 50


@needs_chrome
def test_a_selected_finding_tints_its_faces():
    """store.finding with data.faces (print.overhang): those faces of its part in the warning colour."""
    out, _ = _selftest("selftest=finding")
    failed = {k: v for k, v in out["checks"].items() if not v["ok"]}
    assert not out["errors"] and not failed and len(out["checks"]) == 4, json.dumps(out, indent=1)


@needs_chrome
def test_a_real_design_through_geom_meshes(tmp_path):
    """examples/doorstop built by the kernel, its ASM1 meshes from anyshape.core.mesh, drawn and picked."""
    example = Path(__file__).resolve().parents[1] / "examples" / "doorstop"
    if not (example / "anyshape.json").exists():
        pytest.skip("examples/doorstop has not landed")
    out, _ = _selftest("selftest=real", project=example, png=tmp_path / "real.png", timeout=150)
    failed = {k: v for k, v in out["checks"].items() if not v["ok"]}
    assert not out["errors"] and not failed, json.dumps({"errors": out["errors"], "failed": failed}, indent=1)


def test_a_shot_with_no_picture_names_the_cause(monkeypatch):
    """h_ux: a locked screen or a hidden window, not 'is the window in front?'."""
    from anyshape.commands import view
    monkeypatch.setattr(view, "screen_locked", lambda: True)
    msg, hint = view.why_no_picture({"png": ""})
    assert "screen is locked" in msg and "unlock" in hint
    monkeypatch.setattr(view, "screen_locked", lambda: False)
    assert "hidden" in view.why_no_picture({"png": "", "hidden": True})[0]
    assert "did not answer" in view.why_no_picture(None)[0]
    assert "anyshape open" in view.why_no_picture({"png": ""})[1]


def test_the_lock_probe_reads_the_registry(monkeypatch):
    import plistlib
    import subprocess as sp
    from anyshape.commands import view
    monkeypatch.setattr("sys.platform", "darwin")
    for locked in (True, False):
        out = plistlib.dumps({"IOConsoleUsers": [{"CGSSessionScreenIsLocked": locked}]})
        monkeypatch.setattr(sp, "run", lambda *a, _o=out, **k: sp.CompletedProcess(a, 0, _o, b""))
        assert view.screen_locked() is locked
    monkeypatch.setattr(sp, "run", lambda *a, **k: sp.CompletedProcess(a, 0, b"not a plist", b""))
    assert view.screen_locked() is False
