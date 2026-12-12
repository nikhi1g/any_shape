"""The window's tools on a real project: import, mirror, ruler, workplane, the two further groups.

Run through the slot: `tools/slot tools/py -m pytest tests/test_ui_tools.py`.
"""
import json

import pytest

from anyshape.project import Project
from tests import test_ui_shell as shell
from tests.test_direct_hands import box, data, design, ok

pytestmark = shell.pytestmark

# a press, a move and a release on the canvas at a point of the design, as a hand makes them
HAND = """
const vp = anyshape.viewport, canvas = document.querySelector('#viewport canvas');
const at = (p) => { const q = vp.project(p); return {clientX: q.x, clientY: q.y, button: 0, pointerId: 1, isPrimary: true, bubbles: true, cancelable: true}; };
const send = (type, e, o = {}) => canvas.dispatchEvent(new PointerEvent(type, {...e, buttons: type === 'pointerdown' ? 1 : 0, ...o}));
const clickPx = (e) => { send('pointermove', e); send('pointerdown', e); send('pointerup', e); };
const clickAt = (p) => clickPx(at(p));
const press = (k, o = {}, on = window) => on.dispatchEvent(new KeyboardEvent('keydown', {key: k, bubbles: true, cancelable: true, ...o}));
const settle = async (n = 1200) => { await wait(n); await anyshape.refresh(); await wait(300); };
const verbs = () => sent.filter((a) => !['tree', 'bom', 'config', 'lib', 'note', 'shape', 'view'].includes(a[0]));
vp.camera('iso'); vp.fit([], 0); await wait(400); vp.render();
"""


@pytest.fixture
def proj(tmp_path):
    p = Project(tmp_path, {"name": "t", "budget_usd": 100})
    p.save()
    return p


def window(proj, js: str) -> dict:
    return shell.run_js(HAND + js + "\nout = {...out, verbs: verbs()};", api=shell.RealDesign(proj.dir), budget=20000)["out"]


def test_a_file_dropped_on_the_window_is_a_part_where_it_fell(proj, tmp_path_factory):
    from build123d import Box, export_step
    f = tmp_path_factory.mktemp("maker") / "motor.step"
    export_step(Box(10, 10, 10), str(f))
    box(proj, "base", "60,60,20")
    o = window(proj, f"""
anyshape.api.upload = async (file) => (file.name === 'motor.step' ? {json.dumps(str(f))} : Promise.reject(new Error('what')));
const dt = new DataTransfer(); dt.items.add(new File(['x'], 'motor.step'));
const p = at([10, 10, 20]);
canvas.dispatchEvent(new DragEvent('drop', {{dataTransfer: dt, clientX: p.clientX, clientY: p.clientY, bubbles: true, cancelable: true}}));
await settle();
out = {{sel: anyshape.store.get('selection').paths}};
""")
    assert o["verbs"][0][:2] == ["import", str(f)] and o["sel"] == ["motor"], o
    assert data(proj)["add"][""][1]["pos"] == pytest.approx([10, 10, 20], abs=1.01)


def test_mirror_flips_the_selection_across_the_arrow_clicked(proj):
    box(proj, "foot", "30,20,10", "5,0,0")
    ok(proj, "shape", "add", "foot", "box", "size=10,6,8", "pos=10,-7,10")
    o = window(proj, """
press('m'); const none = anyshape.store.get('tool');  // nothing selected: the key is left alone
anyshape.select(['foot']); press('m'); vp.render(); await wait(50); vp.render();
const svg = document.querySelector('.mi-tool'), arrow = svg.querySelector('[data-axis=x]').getBoundingClientRect();
const box = {clientX: arrow.x + arrow.width / 2, clientY: arrow.y + arrow.height / 2, button: 0, pointerId: 1, isPrimary: true, bubbles: true, cancelable: true};
send('pointermove', box); vp.render(); const hot = svg.querySelector('.on')?.dataset.axis;
clickPx(box); await settle();
out = {none, hot, tool: anyshape.store.get('tool'), arrows: svg.querySelectorAll('.mi-arrow:not([hidden])').length};
""")
    assert o["verbs"] == [["mirror", "foot", "x"]] and o == {**o, "none": "select", "hot": "x", "tool": "mirror", "arrows": 3}, o
    assert data(proj)["shapes"]["foot"]["ops"][-1]["op"] == "mirror"
