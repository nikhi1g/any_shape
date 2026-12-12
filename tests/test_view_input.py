"""The camera and the pointer, in the whole window with real mouse, wheel and key events (view/input.js,
view/menu.js): the events go through the browser's own input path, as a hand's do.

tools/slot tools/py -m pytest tests/test_view_input.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time

import pytest
from test_ui_shell import blank, served  # noqa: F401 - blank is a fixture
from test_view import UI, chrome, needs_chrome

STATE = """(() => { const v = anyshape.viewport, c = v.three.camera, s = v.stats();
  return {view: s.view, target: s.target, zoom: c.zoom, sel: anyshape.store.get('selection').paths,
          scheme: anyshape.store.get('scheme'), menu: [...document.querySelectorAll('.vm:not([hidden]) button')].map(b => b.dataset.act)}; })()"""


class Hand:
    def __init__(self, page):
        self.page = page

    def js(self, expr):
        return self.page.eval(expr)

    @property
    def now(self):
        time.sleep(0.05)
        return self.js(STATE)

    def mouse(self, kind, x, y, button="none", buttons=0, mods=0, **kw):
        self.page.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button=button, buttons=buttons, modifiers=mods, **kw)

    def drag(self, a, b, button="left", mods=0):
        bit = {"left": 1, "right": 2, "middle": 4}[button]
        self.mouse("mouseMoved", *a, mods=mods)
        self.mouse("mousePressed", *a, button, bit, mods, clickCount=1)
        for f in (0.3, 0.7, 1):
            self.mouse("mouseMoved", a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, button, bit, mods)
        self.mouse("mouseReleased", *b, button, 0, mods, clickCount=1)

    def click(self, x, y, button="left", count=1):
        for n in range(1, count + 1):
            self.mouse("mousePressed", x, y, button, 1 if button == "left" else 2, clickCount=n)
            self.mouse("mouseReleased", x, y, button, 0, clickCount=n)

    def wheel(self, x, y, dy, dx=0, mods=0):
        self.page.call("Input.dispatchMouseEvent", type="mouseWheel", x=x, y=y, deltaX=dx, deltaY=dy, modifiers=mods)

    def space(self, down):
        self.page.call("Input.dispatchKeyEvent", type="keyDown" if down else "keyUp", key=" ", code="Space", windowsVirtualKeyCode=32)


def drive(fn, api, parts=2):
    for n, x in (("a", 0), ("b", 70)):
        for argv in (["shape", "new", n], ["shape", "add", n, "box", "size=45,45,45"], ["add", "/", n, f"shape:{n}", f"pos={x},0,0"]):
            assert api.cmd(argv)["code"] == 0, argv
    with served(api=api) as base:
        return chrome.run(f"{base}/ui/index.html", wait=f"document.body.dataset.ready && anyshape.viewport?.stats().items === {parts} && !anyshape.viewport.stats().loading",
                          drive=lambda page: fn(Hand(page)))["value"]


def near(a, b, t=1e-3):
    return all(abs(x - y) <= t for x, y in zip(a, b))


SHIFT, SPOT = 8, """(() => { const v = anyshape.viewport, r = document.querySelector('#viewport canvas').getBoundingClientRect(); let e, p;
  for (let y = r.top + 30; y < r.bottom - 30; y += 12) for (let x = r.left + 150; x < r.right - 30; x += 12) {
    const h = document.elementFromPoint(x, y)?.tagName === 'CANVAS' ? v.pick(x, y, {edges: false}) : 0;
    if (h === null && x < r.right - 120 && y < r.bottom - 90) e ||= [x, y]; else if (h && [[-20, 0], [20, 0], [0, -20], [0, 20]].every(([i, j]) => v.pick(x + i, y + j, {edges: false})?.path === h.path)) p ||= [x, y, h.path]; }
  return {empty: e, part: p}; })()"""


@needs_chrome
def test_the_camera_under_a_real_hand(blank):  # noqa: F811
    def hand(h):
        h.js("matchMedia = () => ({matches: true})")  # no tween: the camera is where it is going
        home = lambda: h.js("anyshape.viewport.camera('iso')") or h.now  # noqa: E731
        s0, spot = home(), h.js(SPOT)
        (x, y), (px, py, path) = spot["empty"], spot["part"]
        there = (x + 80, y + 50)
        assert s0["scheme"] == "trackpad"
        # trackpad: empty space orbits, Shift selects by box, Space pans, Shift and a scroll pan
        h.drag((x, y), there)
        s = h.now
        assert not near(s["view"], s0["view"], 0.01), "a left drag on empty space orbits"
        s0 = home()
        h.drag((x, y), there, mods=SHIFT)
        assert near(h.now["view"], s0["view"]), "Shift and a drag box"
        h.space(True)
        h.drag((x, y), there)
        h.space(False)
        s = h.now
        assert near(s["view"], s0["view"]) and not near(s["target"], s0["target"], 0.5), "Space and a drag pan"
        s0 = home()
        h.wheel(x, y, 7, 5, SHIFT)
        s = h.now
        assert near(s["view"], s0["view"]) and s["zoom"] == s0["zoom"] and not near(s["target"], s0["target"], 1e-3), "Shift and a scroll pan"
        # a scroll zooms and never turns: few ticks or many, over the cube, while the view still moves, and
        # after a release the page never got, which left the next bare move orbiting and the wheel dead
        for ticks in (3, 5, -3, 300):
            s0 = home()
            h.wheel(x, y, ticks)
            s = h.now
            assert near(s["view"], s0["view"]) and (s["zoom"] < s0["zoom"]) == (ticks > 0) and s["zoom"] != s0["zoom"], (ticks, s0, s)
        cube = h.js("(r => [r.x + r.width / 2, r.y + r.height / 2])(document.querySelector('.vc-cube').getBoundingClientRect())")
        s0 = home()
        h.wheel(*cube, -100)
        s = h.now
        assert s["zoom"] > s0["zoom"] and near(s["view"], s0["view"]), "over the cube too"
        s0 = home()
        h.mouse("mousePressed", x, y, "left", 1, clickCount=1)
        h.mouse("mouseMoved", x, y + 60)  # no button down: the release was lost
        h.wheel(x, y + 60, -100)
        s = h.now
        assert near(s["view"], s0["view"]) and s["zoom"] > s0["zoom"], ("a lost release", s0, s)
        h.mouse("mouseReleased", x, y + 60, "left", 0)
        # the menu: on a part it selects it, on empty space it offers the views; Escape closes only it
        s0 = home()
        h.click(px, py, "right")
        s = h.now
        assert s["sel"] == [path] and {"copy", "lock", "hide", "drop", "delete", "fit"} <= set(s["menu"]) and "paste" not in s["menu"], s
        h.page.call("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
        s = h.now
        assert s["menu"] == [] and s["sel"] == [path] and near(s["view"], s0["view"])
        h.click(x, y, "right")
        assert {"selectAll", "fit", "iso", "top", "inputMouse"} <= set(h.now["menu"])
        h.js("document.querySelector('.vm [data-act=inputMouse]').click()")
        # mouse: the same drag selects by box and the view stays; the right drag orbits; a click on nothing clears
        s0 = home()
        assert s0["scheme"] == "mouse" and s0["menu"] == []
        r = h.js("(r => [r.left, r.top, r.right, r.bottom])(document.querySelector('#viewport canvas').getBoundingClientRect())")
        h.click(x, y)
        assert h.now["sel"] == []
        h.drag((x, y), (r[2] - 20, r[3] - 60))
        s = h.now
        assert near(s["view"], s0["view"]) and len(s["sel"]) > 1, s
        h.drag((x, y), there, "right")
        s = h.now
        assert not near(s["view"], s0["view"], 0.01) and s["menu"] == []
        s0 = home()
        h.drag((x, y), there, "middle")
        s = h.now
        assert near(s["view"], s0["view"]) and not near(s["target"], s0["target"], 0.5)
        # the choice is the person's and is kept; on Automatic the events tell the device
        assert h.js("localStorage.getItem('anyshape.input')") == '"mouse"'
        h.js("anyshape.store.set('input', 'auto')")
        assert h.now["scheme"] == "mouse", "a middle drag is a mouse"
        h.js("anyshape.store.set('pointers', ['trackpad'])")
        assert h.now["scheme"] == "trackpad", "the window says which are attached"
        # a double click fits the part, and everything from empty space; a drag and a quick press do not
        home()
        time.sleep(0.6)  # a press right after a drag is no double click
        h.click(px, py, count=2)
        assert h.js(f"(async () => {{ for (let i = 0; i < 100; i++) {{ if (anyshape.viewport.three.camera.zoom > {s0['zoom']} * 1.01) return true; await new Promise(r => setTimeout(r, 50)); }} }})()"), "a double click fits the part"
        h.js("anyshape.viewport.fit(null, 0)")
        everything = h.now
        s0 = home()
        h.click(x, y, count=2)
        s = h.now
        assert abs(s["zoom"] / everything["zoom"] - 1) < 1e-3 and s["zoom"] > s0["zoom"], "Home leaves more room than Fit"
        return True
    assert drive(hand, blank)


@needs_chrome
def test_home_and_the_cube_show_everything_whole_and_centred(blank):  # noqa: F811
    """A wide part and a taller one beside it, the camera moving as it does for a person, from a view zoomed elsewhere."""
    for argv in (["shape", "new", "tall"], ["shape", "add", "tall", "cylinder", "d=20", "h=69"], ["add", "/", "tall", "shape:tall", "pos=0,60,0"]):
        assert blank.cmd(argv)["code"] == 0, argv

    def hand(h):
        out = {}
        for press in ("[data-act=home]", "[data-view=top]", "[data-view=front]", "[data-view=right]"):
            h.js("anyshape.viewport.zoomBy(3)")
            h.js(f"document.querySelector('.viewctl {press}').click()")
            time.sleep(0.8)
            out[press] = h.js("""(() => { const v = anyshape.viewport, T = v.three.THREE, r = document.querySelector('#viewport canvas').getBoundingClientRect(), x = [], y = [];
              for (const it of v.three.items.values()) { const b = it.mesh.geometry.boundingBox;
                for (let i = 0; i < 8; i++) { const s = v.project(new T.Vector3(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z).applyMatrix4(it.group.matrix).toArray()); x.push((s.x - r.left) / r.width); y.push((s.y - r.top) / r.height); } }
              return [Math.min(...x), Math.max(...x), Math.min(...y), Math.max(...y)]; })()""")
        return out
    for press, (x0, x1, y0, y1) in drive(hand, blank, 3).items():
        assert min(x0, 1 - x1, y0, 1 - y1) > 0.06, (press, x0, x1, y0, y1)
        assert abs(x0 + x1 - 1) < 0.16 and abs(y0 + y1 - 1) < 0.3, (press, x0, x1, y0, y1)


@needs_chrome
def test_an_edit_leaves_the_camera_where_it_is(blank):  # noqa: F811
    def hand(h):
        h.js("matchMedia = () => ({matches: true})")
        still = lambda s: {k: s[k] for k in ("view", "target", "zoom")}  # noqa: E731
        h.js("anyshape.viewport.camera('iso')")
        wide = h.js("(v => { const x = [0, 1, 2, 3, 4, 5, 6, 7].map(i => v.project([i & 1 ? 22.5 : -22.5, i & 2 ? 22.5 : -22.5, i & 4 ? 45 : 0]).x); return (Math.max(...x) - Math.min(...x)) / document.querySelector('#viewport').clientWidth; })(anyshape.viewport)")
        assert 0.1 < wide < 0.4, f"a 45 mm box takes {wide:.0%} of the view's width"
        s0 = h.now
        x, y, path = h.js(SPOT)["part"]
        h.drag((x, y), (x - 40, y - 30))
        h.drag((x - 40, y - 30), (x - 30, y - 30))  # and again at once, where the last one let go
        moved = h.js("(async () => { for (let i = 0; i < 100; i++) { await new Promise(r => setTimeout(r, 100)); await anyshape.refresh(); if (sentAll()) return true; } })()".replace("sentAll()", f"anyshape.store.get('scene').root.children.find(c => c.path === '{path}').local[3] !== {{a: 0, b: 70}}['{path}']"))
        assert moved and still(h.now) == still(s0)
        h.js("anyshape.viewport.zoomBy(4)")  # so near that the dots' own place is out of sight
        h.js("anyshape.select(['a', 'b']); anyshape.store.set('tool', 'align')")
        s0 = h.now
        dot = h.js("(() => { const r = document.querySelector('#viewport').getBoundingClientRect(); return [...document.querySelectorAll('.al-dot:not(.done):not([hidden])')].map(d => [r.left + +d.getAttribute('cx'), r.top + +d.getAttribute('cy'), r.right, r.bottom]).filter(([x, y]) => document.elementFromPoint(x, y)?.tagName === 'CANVAS')[0]; })()")
        assert dot and dot[0] < dot[2] and dot[1] < dot[3], dot
        h.click(*dot[:2], count=2)
        time.sleep(0.5)
        h.js("anyshape.refresh()")
        assert still(h.now) == still(s0)
        return True
    assert drive(hand, blank)


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_a_stepping_wheel_is_told_from_two_fingers():
    """The sequences are as a browser on this system reports them: whole or accelerated steps, or a stream of small moves."""
    js = f"""import {{ wheelSense }} from {json.dumps((UI / 'view' / 'input.js').as_uri())};
const run = (evs) => {{ const s = wheelSense(); let t = 1000, out = null; for (const [dt, dy, o] of evs) {{ t += dt; out = s({{timeStamp: t, deltaX: 0, deltaY: dy, deltaMode: 0, ...o}}) || out; }} return out; }};
console.log(JSON.stringify({{
  notch: run([[500, 4.000244140625]]), step: run([[500, 120]]), lines: run([[500, 3, {{deltaMode: 1}}]]),
  fast: run([[500, 4.000244140625], [30, 40], [30, 80], [30, 120]]),
  fingers: run([[500, 1], [16, 3], [16, 7], [16, 12], [16, 20]]), one: run([[500, 2]]),
  pinch: run([[500, -1.5, {{ctrlKey: true}}]]), sideways: run([[500, 0, {{deltaX: 120, shiftKey: true}}]])}}));"""
    r = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {"notch": "mouse", "step": "mouse", "lines": "mouse", "fast": "mouse", "fingers": "trackpad", "one": None, "pinch": "trackpad", "sideways": "mouse"}
