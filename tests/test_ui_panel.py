"""The panels around the 3D view: the action buttons, the inspector for hand parts, the view cube, the
export dialog and the align dots, in headless Chrome on the fixture (the harness of test_ui_shell.py).

Run through the slot: `tools/slot tools/py -m pytest tests/test_ui_panel.py`.
"""
from __future__ import annotations

import pytest
from test_ui_shell import blank, doorstop, pytestmark, run_js as shell_js  # noqa: F401  (pytestmark skips without Chrome)


def run_js(js: str, api=None, **kw) -> dict:
    """The shell's harness with reduced motion: headless Chrome draws no frames, so a camera move must land at once."""
    return shell_js("window.matchMedia = () => ({matches: true});\n" + js, api=api, **kw)


# -- the view verb -----------------------------------------------------------------------------------

def test_view_camera_takes_edges_corners_and_the_lens():
    from anyshape.commands.view import parse
    for v in ("top-front", "top-front-right", "bottom-back-left", "persp", "ortho", "iso", "left"):
        assert parse("camera", [v]) == {"view": v}
    for bad in (["front-back"], ["iso-front"], ["top-"], [""], [], ["top", "front"], ["persp-top"]):
        with pytest.raises(ValueError):
            parse("camera", bad)


def test_view_zoom_is_a_factor():
    from anyshape.commands.view import parse
    assert parse("zoom", ["in"])["k"] > 1 > parse("zoom", ["out"])["k"] > 0
    assert parse("zoom", ["in"])["k"] * parse("zoom", ["out"])["k"] == pytest.approx(1)
    assert parse("zoom", ["2"]) == {"k": 2.0}
    for bad in (["0"], ["-1"], ["nan"], ["far"], [], ["in", "in"]):
        with pytest.raises(ValueError):
            parse("zoom", bad)


def test_errors_are_said_to_a_person():
    """The verbs' own error lines: what happened and what to do here, with no command, flag or k=v."""
    import re
    said = {
        "NAME: expected a name not used yet, got 'q1'": "anyshape shape list",
        "NAME: expected letters, digits, _ and - only, got 'a b'": "anyshape shape list",
        "a1 size: expected 3 numbers > 0 like 10,10,10, got ['0', '10', '10']": "anyshape shape ops lists every op and its keys",
        "hole size: expected a diameter or one of M3, M4, got 'M99'": "anyshape shape ops lists every op and its keys",
        "PATH: expected a part that is not locked, got 'q1'": "anyshape unlock q1",
        "NAME: expected a shape no locked part is made of; q1 is, got 'q1'": "anyshape unlock q1",
        "q2 is held by a mate (flush on q1), so it does not move by hand": "place q2 offset=MM slides it along the mate; place q2 --clear frees it",
        "PATH: expected a part that moves by hand; this one is held by a mate (flush on q1), got 'q2'": "anyshape place q2 --clear frees it",
        "PATH: expected a path of the design, got 'q1'": "anyshape tree", "no node at 'q1'": "anyshape tree lists the paths",
        "group PATH PATH... [name=NAME]": "anyshape tree lists the paths", "nothing to undo": "",
        "PATH: expected a child added by hand (q2, m); a part from code is changed in its code, or with swap, got 'zz'": "",
        "no config 'zz'": "configs: none", "wheel_d: 900 is outside 100 to 250": "wheel_d runs 100 to 250 mm",
        "ops: expected valid JSON, got '{'": "shape add NAME box size=1,2,3",
    }
    import json
    r = run_js(f"const {{person}} = await import('./core/words.js'); out = {json.dumps([dict(msg=k, hint=v) for k, v in said.items()])}.map(person);")
    for k, t in zip(said, r["out"]):
        assert len(t) > 8 and t.endswith(".") and not re.search(r"anyshape|expected|PATH|NAME|--|=|undefined|\[", t), (k, t)
    assert r["out"][0] == "The name q1 is taken. Pick another." and r["out"][4] == "q1 is locked. Unlock it first (Cmd L).", r["out"]
    assert r["out"][14] == "Wheel_d: 900 is outside 100 to 250. Wheel_d runs 100 to 250 mm.", r["out"]


def test_an_undone_step_is_said_in_words():
    """A tile's add is one `batch` of three verbs; undoing it once read as that raw line."""
    import json
    did = {"batch --one-step -- 'shape new box2' 'shape add box2 box size=20,20,20' 'add / box2 shape:box2 pos=1,2,3'": "add box2",
           "batch --one-step -- 'shape set q1 hole=true'": "make q1 a hole", "place q1 at=1,2,3 rot=0,0,0": "move q1",
           "batch --one-step -- 'remove a' 'remove b' 'remove c'": "delete 3 parts", "shape edit q1 a1 size=1,2,3": "change q1",
           "align a b x=mid": "align a and b", "set base.width=40": "set base.width to 40", "shape set q1 color=#e0823d": "colour of q1"}
    r = run_js(f"const {{deed}} = await import('./core/words.js'); out = {json.dumps(list(did))}.map(deed);")
    assert r["out"] == list(did.values()), r["out"]


# -- the top bar -------------------------------------------------------------------------------------

def test_action_buttons_come_from_the_registry_and_grey_out():
    r = run_js("""
const {COMMANDS} = await import('./shell/commands.js');
const b = (id) => $(`#top [data-act=${id}]`);
const all = [...document.querySelectorAll('#top [data-act]')];
const off = () => all.filter((x) => x.disabled).map((x) => x.dataset.act);
const none = off();
anyshape.select(['bracket']); await wait();
const one = off();
b('copy').click(); await wait();
const copied = off();
out = {ids: all.map((x) => x.dataset.act), none, one, copied,
  names: all.every((x) => { const c = COMMANDS.find((c) => c.id === x.dataset.act); return x.title === `${c.label} (${c.key})`; }),
  drawn: all.every((x) => x.querySelector('path').getAttribute('d').length > 5), icons: new Set(all.map((x) => x.querySelector('path').getAttribute('d'))).size};
""")
    o = r["out"]
    want = ["copy", "paste", "duplicate", "delete", "showAll", "group", "ungroup", "align", "mirror", "drop"]
    assert [i for i in o["ids"] if i in want] == want, o
    assert {"select", "sketch-rect", "measure", "note", "undo", "redo"} < set(o["ids"]) and not {"move", "rotate"} & set(o["ids"]), o
    assert o["none"] == want, o  # nothing selected, nothing copied, nothing hidden
    assert o["one"] == ["paste", "showAll", "group", "ungroup", "align"], o  # one part, not a group
    assert o["copied"] == ["showAll", "group", "ungroup", "align"], o
    assert o["names"] and o["drawn"] and o["icons"] == len(o["ids"]), o


def test_an_action_button_sends_its_verb():
    r = run_js("""
const b = (id) => $(`#top [data-act=${id}]`);
anyshape.select(['bracket']); await wait();
b('drop').click(); await wait();
anyshape.store.set('hidden', new Set(['hook'])); await wait();
const lit = !b('showAll').disabled;
b('showAll').click(); await wait();
b('measure').click(); await wait();
const tool = [anyshape.store.get('tool'), b('measure').classList.contains('on')];
out = {lit, hidden: anyshape.store.get('hidden').size, tool, dark: b('showAll').disabled};
""")
    assert ["drop", "bracket"] in r["sent"] and ["view", "show"] in r["sent"], r["sent"]
    assert r["out"] == {"lit": True, "hidden": 0, "tool": ["measure", True], "dark": True}, r["out"]


@pytest.mark.parametrize("size", ["1400,900", "1200,800", "1024,640"])
def test_the_top_bar_fits(size):
    r = run_js("""
const top = $('#top').getBoundingClientRect(), bs = [...document.querySelectorAll('#top button, #top select')].filter((b) => b.offsetParent).map((b) => b.getBoundingClientRect());
let over = 0;
for (let i = 1; i < bs.length; i++) over = Math.max(over, bs[i - 1].right - bs[i].left);
out = {over, right: Math.max(...bs.map((b) => b.right)), width: innerWidth, small: Math.min(...bs.map((b) => b.width)), scroll: $('#top').scrollWidth - $('#top').clientWidth};
""", size=size)
    o = r["out"]
    assert o["over"] <= 0.5 and o["right"] <= o["width"] and o["scroll"] <= 0 and o["small"] >= 20, o


def test_the_tools_stand_still_and_every_icon_names_itself():
    r = run_js("""
anyshape.select(['bracket']); await wait(300);
const x = () => $('#top [data-act=undo]').getBoundingClientRect().left;
const was = x(), bom = anyshape.store.get('bom'), xs = [];
for (const [cost, unknown] of [[1, 0], [9999, 12], [312, 1]]) {
  anyshape.store.set('costs', {'': cost}); anyshape.store.set('bom', {...bom, rows: [{_: 'total', total: cost, unknown}]}); await wait(); xs.push(x() - was);
}
const right = (c) => new Set([...document.querySelectorAll(`#tree .row .${c}`)].map((e) => Math.round(e.getBoundingClientRect().right)));
out = {xs, columns: [right('mass').size, right('cost').size],
  mute: [...document.querySelectorAll('button')].filter((b) => b.offsetParent && !b.textContent.trim() && !b.title).map((b) => b.outerHTML.slice(0, 120))};
""")
    assert r["out"] == {"xs": [0, 0, 0], "columns": [1, 1], "mute": []}, r["out"]


def test_undo_keeps_what_is_still_there_selected(blank):
    r = run_js(BOXES + """
const sel = () => anyshape.store.get('selection').paths;
anyshape.select(['a']); await anyshape.run(['place', 'a', 'at=5,5,0']); await anyshape.run(['undo']); await wait();
const kept = sel();
key = (k, o = {}) => window.dispatchEvent(new KeyboardEvent('keydown', {key: k, bubbles: true, ...o}));
anyshape.select(['b']); key('d', {metaKey: true}); await sync();
const copy = sel(); await anyshape.run(['undo']); await wait();
const first = sel();
key('Delete'); await sync(); const none = sel(); await anyshape.run(['undo']); await wait();
out = {kept, copy, first, none, back: sel()};
""".replace("key = ", "const key = "), api=blank, budget=40000)
    assert r["out"] == {"kept": ["a"], "copy": ["b-2"], "first": ["b"], "none": [], "back": ["b"]}, r["out"]


# -- the inspector -----------------------------------------------------------------------------------

PART = """
const part = (name) => $(`#inspector [data-part=${name}]`);
const seg = (t) => [...document.querySelectorAll('#inspector .seg')].find((b) => b.textContent === t);
const size = (label) => $(`#inspector input[aria-label="${label}"]`);
const type = async (el, v) => { el.focus(); el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); await wait(); };
"""


def test_the_size_of_a_hand_part_is_typed_in_the_inspector():
    """docs/review/ux.md 16: a box's size was words. Each size is a field that writes one `shape edit`."""
    r = run_js(PART + """
anyshape.select(['bracket']); await wait(300);
const labels = [...document.querySelectorAll('#inspector .op-sizes input')].map((i) => `${i.getAttribute('aria-label')}=${i.value}`);
await type(size('a1 x'), '2 in'); await wait(200);
await type(size('a2 d'), '6'); await wait(200);
await type(size('a3 x'), '14'); await wait(200);
await type(size('a4 r'), 'round');
const bad = size('a4 r').classList.contains('bad');
out = {labels, x: size('a1 x').value, bad, row: $('#inspector .op').textContent};
""")
    o = r["out"]
    assert o["labels"] == ["a1 x=40", "a1 y=20", "a1 z=5", "a2 d=5", "a2 h=12", "a3 x=10", "a3 y=8", "a3 h=12", "a4 r=2"], o
    edits = [a[3:] for a in r["sent"] if a[:2] == ["shape", "edit"]]
    assert edits == [["a1", "size=50.8,20,5"], ["a2", "d=6"],
                     ["a3", 'profile=[{"shape":"rect","w":14,"h":8,"x":0,"y":0}]']], edits
    assert o["x"] == "50.8" and o["bad"], o
    assert "50.8" not in o["row"] and "40" not in o["row"], o  # the size is said once, in its field


def test_tab_keeps_the_next_field_while_the_design_updates():
    """The panel redraws when the edit lands; the field the person moved on to, and its text, stay."""
    r = run_js(PART + """
anyshape.select(['bracket']); await wait(300);
const x = size('a1 x');
x.focus(); x.value = '44'; x.dispatchEvent(new Event('change', {bubbles: true}));
const y = size('a1 y');
y.focus(); y.value = '2'; y.dispatchEvent(new Event('input', {bubbles: true}));
await wait(500);
const now = document.activeElement;
out = {redrawn: !y.isConnected, label: now.getAttribute('aria-label'), text: now.value, x: size('a1 x').value};
""")
    assert r["out"] == {"redrawn": True, "label": "a1 y", "text": "2", "x": "44"}, r["out"]


def test_the_place_is_where_the_part_is(blank):
    """A copy, and a part given back by its group, read the place they have, not a move from a hidden one."""
    r = run_js(PART + """
const place = () => [...document.querySelectorAll('#inspector .axis input')].map((i) => +i.value);
const go = async (...argv) => { const r = await anyshape.api.cmd(argv); if (r.code) throw new Error(r.err); await anyshape.refresh(); await wait(300); return r; };
const see = async (p) => { anyshape.select([p]); await wait(300); return place(); };
for (const n of ['q1', 'q2']) { await go('shape', 'new', n); await go('shape', 'add', n, 'box', 'size=10,10,10'); }
await go('add', '/', 'q1', 'shape:q1', 'pos=8,4,0');
await go('add', '/', 'q2', 'shape:q2', 'pos=12,4,2');
await see('q1');
await type(size('turn z'), '-35'); await anyshape.refresh(); await wait(300);
await type(size('position x'), '1 in'); await anyshape.refresh(); await wait(300);
const one = place(), back = /Back to/.test($('#inspector').textContent);
const copy = (await go('duplicate', 'q1', 'pos=50,4,0')).rows.find((x) => x._ === 'duplicated').path;
const two = await see(copy);
const g = (await go('group', 'q1', 'q2')).rows.find((x) => x._ === 'grouped').path;
await go('ungroup', g);
out = {one, back, two, three: await see('q1')};
for (const p of ['q1', 'q2', copy]) await go('remove', p);
""", api=blank, budget=20000)
    o = r["out"]
    assert o["one"] == [25.4, 4, 0, 0, 0, -35] and not o["back"], o  # a hand part has no design to go back to
    assert o["two"] == [50, 4, 0, 0, 0, -35], o
    assert o["three"] == pytest.approx([25.4, 4, 0, 0, 0, -35], abs=2e-3), o


def test_a_part_has_a_colour_of_its_own_then_its_materials(blank):
    r = run_js(PART + """
const go = async (...argv) => { const r = await anyshape.api.cmd(argv); if (r.code) throw new Error(r.err); await anyshape.refresh(); await wait(300); };
for (const n of ['c1', 'c2']) { await go('shape', 'new', n); await go('shape', 'add', n, 'box', 'size=10,10,10'); await go('add', '/', n, `shape:${n}`); }
const meta = (p) => anyshape.store.get('scene').root.children.find((c) => c.path === p).meta;
const made = [meta('c1').color, meta('c2').color];
anyshape.select(['c1']); await wait(300);
const was = size('colour').value;
size('colour').value = '#123456'; size('colour').dispatchEvent(new Event('change')); await wait(200); await anyshape.refresh(); await wait(200);
const picked = meta('c1').color;
await go('shape', 'set', 'c2', 'material=brass');
out = {made, was, picked, brass: [meta('c2').color ?? null, meta('c2').tint]};
""", api=blank, budget=20000)
    o = r["out"]
    assert len(set(o["made"])) == 2 and o["was"] == o["made"][0] and o["picked"] == "#123456", o
    assert o["brass"] == [None, "#c69026"], o  # the colour it was given stood in for a material's


def test_solid_hole_lock_and_hide_of_one_part():
    r = run_js(PART + """
anyshape.select(['bracket']); await wait(300);
const on = () => [...document.querySelectorAll('#inspector .seg.on')].map((b) => b.textContent);
const a = on();
seg('Hole').click(); await wait(300);
const b = on(), made = $('#inspector').textContent.includes('material');
seg('Hole').click(); await wait(100);
seg('Solid').click(); await wait(300);
const c = on();
part('lock').click(); await wait(300);
const locked = [part('lock').getAttribute('aria-label'), !!$('#inspector .op').closest('[inert]'), seg('Hole').disabled, !!part('hide').closest('[inert]')];
part('lock').click(); await wait(300);
const free = [part('lock').getAttribute('aria-label'), !!$('#inspector .op').closest('[inert]')];
part('hide').click(); await wait(300);
const gone = [...anyshape.store.get('hidden')], sel = anyshape.store.get('selection').paths;
anyshape.select(['bracket']); await wait(300);
const again = part('hide').getAttribute('aria-label');
part('hide').click(); await wait(300);
anyshape.select(['chassis']); await wait(300);
out = {a, b, made, c, locked, free, gone, sel, again, left: anyshape.store.get('hidden').size, code: !!seg('Hole'), codeLock: !!part('lock')};
""")
    o = r["out"]
    assert o["a"] == ["Solid"] and o["b"] == ["Hole"] and o["c"] == ["Solid"], o
    assert not o["made"], o  # a hole is not matter
    assert [a for a in r["sent"] if a[:2] == ["shape", "set"]] == [["shape", "set", "bracket", "hole=true"], ["shape", "set", "bracket", "hole=false"]]
    assert o["locked"] == ["Unlock", True, True, False] and o["free"] == ["Lock", False], o
    assert ["lock", "bracket"] in r["sent"] and ["unlock", "bracket"] in r["sent"]
    assert o["gone"] == ["bracket"] and o["sel"] == [] and o["again"] == "Show" and o["left"] == 0, o
    assert not o["code"] and o["codeLock"], o  # a part from code is no hole, but it can be locked


def test_several_parts_have_one_set_of_controls():
    r = run_js(PART + """
[...document.querySelectorAll('.tile')].find((b) => b.textContent === 'cylinder').click(); await wait(500);
anyshape.select(['bracket', 'cylinder1']); await wait(300);
const title = $('#inspector .insp-title').textContent;
seg('Hole').click(); await wait(300);
const on = [...document.querySelectorAll('#inspector .seg.on')].map((b) => b.textContent);
const mass = () => [...document.querySelectorAll('#inspector dt')].find((d) => d.textContent === 'mass')?.nextSibling.textContent ?? null;
anyshape.select(['battery', 'hook']); await wait(300);
const some = mass();
anyshape.select(['battery', 'cart']); await wait(300);
const none = mass();
anyshape.select(['bracket', 'hook']); await wait(300);
const mixed = !!seg('Hole');
part('lock').click(); await wait(300);
out = {title, on, mixed, masses: [some, none], lock: part('lock').getAttribute('aria-label')};
""")
    o = r["out"]
    assert o == {"title": "2 parts", "on": ["Hole"], "mixed": False, "masses": ["140 g, 1 unknown", "2 unknown"], "lock": "Unlock"}, o
    assert ["batch", "--one-step", "--", "shape set bracket hole=true", "shape set cylinder1 hole=true"] in r["sent"], r["sent"]
    assert ["lock", "bracket", "hook"] in r["sent"], r["sent"]


def test_sizes_hole_and_lock_on_the_real_verbs(blank):
    """A box dropped from the palette is resized, an extrude's outline too; a hole says so, and a locked part
    shows what it is but takes no edit."""
    r = run_js(PART + """
const refused = [], ask = anyshape.api.cmd;
anyshape.api.cmd = async (a, o) => { const r = await ask(a, o); if (r.code) refused.push([a.join(' '), r.err]); return r; };
const sync = async (n = 300) => { await wait(n); await anyshape.refresh(); await wait(n); };
[...document.querySelectorAll('.tile')].find((b) => b.textContent === 'box').click(); await sync(800);
const name = anyshape.store.get('selection').paths[0];
const shape = anyshape.store.get('scene').root.children[0].definition.slice(6);
const labels = [...document.querySelectorAll('#inspector .op-sizes input')].map((i) => i.value);
const twice = [...document.querySelectorAll('#inspector dt')].map((d) => d.textContent).includes('size');
const id = document.querySelector('#inspector .op').dataset.id;
await type(size(`${id} x`), '1 in'); await sync();
await anyshape.api.cmd(['shape', 'add', shape, 'extrude', 'h=30', 'profile=[{"shape":"rect","w":10,"h":8}]']); await sync();
const two = document.querySelectorAll('#inspector .op')[1].dataset.id;
await type(size(`${two} y`), '6'); await sync();
const box = anyshape.store.get('scene').root.children[0].props.size.map((v) => Math.round(v * 10) / 10);
seg('Hole').click(); await sync();
const hole = [anyshape.store.get('scene').root.children[0].kind, [...document.querySelectorAll('#inspector .seg.on')].map((b) => b.textContent)];
part('lock').click(); await sync();
const locked = [part('lock').getAttribute('aria-label'), seg('Solid').disabled, !!document.querySelector('#inspector .op').closest('[inert]')];
out = {name, labels, twice, box, hole, locked, ops: anyshape.store.get('scene').root.children[0].meta.ops, refused};
""", api=blank, budget=30000)
    o = r["out"]
    assert o["labels"] == ["20", "20", "20"] and not o["twice"], o  # one box: its fields are the size, said once
    assert o["box"] == [25.4, 20, 30] and o["refused"] == [], o
    assert o["ops"][1]["profile"][0]["h"] == 6 and o["ops"][1]["profile"][0]["w"] == 10, o
    assert o["hole"] == ["hole", ["Hole"]] and o["locked"] == ["Unlock", True, True], o


# -- the export dialog -------------------------------------------------------------------------------

DIALOG = """
const topExport = () => [...document.querySelectorAll('#top button')].find((b) => b.textContent === 'Export');
const box = () => $('dialog.export');
const fmt = (f) => box().querySelector(`input[value="${f}"]`);
const key = (el, k) => el.dispatchEvent(new KeyboardEvent('keydown', {key: k, bubbles: true}));
"""


def test_export_asks_what_and_in_which_formats():
    r = run_js(DIALOG + """
topExport().click(); await wait(300);
const none = {all: box().querySelector('[value=all]').checked, off: box().querySelector('[value=selection]').disabled,
  formats: [...box().querySelectorAll('.ex-formats input')].map((i) => [i.value, i.checked])};
fmt('step').click(); fmt('stl').click();
const empty = box().querySelector('[type=submit]').disabled;
const shut = () => [...box().querySelectorAll('button')].find((b) => b.title.startsWith('Close')).click();
shut(); await wait(100);
const closed = !box();
anyshape.select(['bracket', 'hook']); await wait();
topExport().click(); await wait(300);
const two = [box().querySelector('[value=selection]').checked, box().querySelector('.ex-what').textContent];
fmt('step').click(); fmt('3mf').click();
box().querySelector('[type=submit]').click(); await wait(300);
const files = [...box().querySelectorAll('.ex-files div')].map((d) => d.textContent);
key(box(), 'Delete'); await wait();
shut(); await wait(100);
topExport().click(); await wait(300);
out = {none, empty, closed, two, files, kept: [...box().querySelectorAll('.ex-formats :checked')].map((i) => i.value)};
""")
    o = r["out"]
    assert o["none"]["all"] and o["none"]["off"], o
    assert o["none"]["formats"] == [["step", True], ["iges", False], ["brep", False], ["stl", True], ["3mf", False], ["gltf", False], ["dxf", False]], o
    assert o["empty"] and o["closed"] and o["two"][0] and "The 2 selected parts" in o["two"][1], o
    assert [a for a in r["sent"] if a[0] == "export" and "--help" not in a] == [["export", "bracket", "hook", "--stl", "--3mf", "--files"]], r["sent"]
    assert o["files"] == ["out/step/cart_mover.step", "out/stl/cart_mover-chassis.stl"] and o["kept"] == ["stl", "3mf"], o
    assert not any(a[0] == "remove" or "remove" in a[-1] for a in r["sent"]), r["sent"]  # Delete in the dialog is not the design's


def test_export_dialog_on_the_real_verb(doorstop):
    """It offers the formats the verb has, no others, and names files that are there."""
    from anyshape.export import ALL
    r = run_js(DIALOG + """
topExport().click(); await wait(800);
const formats = [...box().querySelectorAll('.ex-formats input')].map((i) => i.value);
fmt('step').click(); fmt('dxf').click();
box().querySelector('[type=submit]').click();
for (let i = 0; i < 60 && !box().querySelector('.ex-files, .error'); i++) await wait(250);
out = {formats, files: [...box().querySelectorAll('.ex-files div')].map((d) => d.textContent), text: box().querySelector('.ex-out').textContent};
""", api=doorstop, budget=30000)
    o = r["out"]
    assert o["formats"] == list(ALL), o
    assert o["files"] and all((doorstop.dir / f).stat().st_size > 0 for f in o["files"]), o
    assert any(f.endswith(".stl") for f in o["files"]), o


# -- the view cube -----------------------------------------------------------------------------------

def test_cube_looks_from_a_face_an_edge_and_a_corner():
    """Each click sends one `view camera`, and the camera ends on the direction the cell names."""
    r = run_js("""
const vp = anyshape.viewport, cube = $('.vc-cube'), got = {};
for (const v of ['front', 'left', 'top-right', 'top-back-left', 'bottom-front-right']) {
  cube.querySelector(`[data-view="${v}"]`).click();
  await wait(400); vp.render();
  got[v] = vp.stats().view.map((x) => Math.round(x * 10) / 10);
}
const cells = [...new Set([...cube.querySelectorAll('[data-view]')].map((c) => c.dataset.view))];
out = {got, views: cells.length, named: cells.every((v) => v.split('-').length <= 3)};
""")
    o = r["out"]
    assert o["views"] == 26, o  # 6 faces, 12 edges, 8 corners
    assert o["got"]["front"] == [0, -1, 0] and o["got"]["left"] == [-1, 0, 0], o
    assert o["got"]["top-right"] == [0.7, 0, 0.7], o
    assert o["got"]["top-back-left"] == [-0.6, 0.6, 0.6] and o["got"]["bottom-front-right"] == [0.6, -0.6, -0.6], o
    assert [a[2] for a in r["sent"] if a[:2] == ["view", "camera"]] == list(o["got"]), r["sent"]


def test_cube_faces_the_way_the_camera_looks():
    """From the front the Front face fills the cube, upright; from a corner three faces show."""
    r = run_js("""
const vp = anyshape.viewport;
const shown = () => [...document.querySelectorAll('.vc-face')].filter((f) => {
  const m = new DOMMatrix(getComputedStyle(f).transform); return m.m33 > 0.01;
}).map((f) => f.querySelector('.mid').textContent).sort();
vp.camera('front'); await wait(400); vp.render();
const front = shown();
const m = new DOMMatrix(getComputedStyle($('.vc-face')).transform);
const at = (v) => { const b = $(`.vc-cube [data-view="${v}"]`).getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; };
const mid = at('front'), right = at('front-right'), top = at('top-front');
const under = document.elementFromPoint(...mid)?.dataset.view;
vp.camera('iso'); await wait(400); vp.render();
out = {front, m: [m.m11, m.m22, m.m33].map(Math.round), right: right[0] > mid[0], top: top[1] < mid[1], under, iso: shown()};
""")
    o = r["out"]
    assert o["front"] == ["Front"] and o["m"] == [1, 1, 1] and o["right"] and o["top"] and o["under"] == "front", o
    assert o["iso"] == ["Front", "Right", "Top"], o


def test_cube_drag_orbits_and_sends_nothing():
    r = run_js("""
const vp = anyshape.viewport, c = $('.vc-cube [data-view=front]');
vp.camera('front'); await wait(400); vp.render();
const n = sent.length, b = c.getBoundingClientRect(), x = b.left + 5, y = b.top + 5;
const ev = (t, dx, dy) => c.dispatchEvent(new PointerEvent(t, {bubbles: true, clientX: x + dx, clientY: y + dy, button: 0, pointerId: 1}));
ev('pointerdown', 0, 0); ev('pointermove', 10, 0); ev('pointermove', 20, 6); ev('pointerup', 20, 6);
c.click();
vp.render();
const a = vp.stats().view;
ev('pointermove', 90, 90); vp.render();
out = {a, b: vp.stats().view, sent: sent.slice(n)};
""")
    o = r["out"]
    assert o["sent"] == [], o  # a drag is no click
    assert o["a"][0] < -0.3 and o["a"][2] > 0.1, o  # dragged right: the left side comes round; down: the top
    assert o["a"] == o["b"], o  # the drag ended with the button


def test_view_buttons_home_fit_zoom_and_lens():
    r = run_js("""
const vp = anyshape.viewport, act = (a) => $(`.vc [data-act=${a}]`);
const zoom = () => vp.three.camera.zoom;
const z0 = zoom();
act('nearer').click(); await wait(400); vp.render(); const z1 = zoom();
act('farther').click(); await wait(400); vp.render(); const z2 = zoom();
act('home').click(); await wait(300); act('fit').click(); await wait(300);
const was = act('lens').title;
act('lens').click(); await wait(300); vp.render();
const persp = [vp.stats().camera, act('lens').title];
const d = () => vp.three.camera.position.distanceTo(vp.three.controls.target);
const d0 = d(); act('nearer').click(); await wait(400); vp.render();
const closer = d() / d0;
act('lens').click(); await wait(300); vp.render();
out = {steps: [z1 / z0, z2 / z0], was, persp, closer, back: vp.stats().camera};
""")
    o = r["out"]
    assert o["steps"] == pytest.approx([1.25, 1]), o  # one click is one step, not one here and one by the event
    assert o["was"] == "Perspective (P)" and o["persp"] == ["persp", "Flat view (P)"] and o["back"] == "ortho", o
    assert o["closer"] == pytest.approx(0.8), o
    v = [a[1:] for a in r["sent"] if a[0] == "view"]
    assert v == [["zoom", "in"], ["zoom", "out"], ["camera", "iso"], ["fit"], ["camera", "persp"], ["zoom", "in"], ["camera", "ortho"]], v


# -- the align dots ----------------------------------------------------------------------------------

BOXES = """
const run = async (...argv) => { const r = await anyshape.api.cmd(argv); if (r.code) throw new Error(argv.join(' ') + r.err); return r; };
const sync = async () => { await wait(200); await anyshape.refresh(); await wait(300); anyshape.viewport.render(); };
for (const [n, size, pos] of [['a', '40,40,10', '0,0,0'], ['b', '20,30,20', '70,20,0'], ['c', '10,10,40', '20,80,0']]) {
  await run('shape', 'new', n); await run('shape', 'add', n, 'box', `size=${size}`); await run('add', '', n, `shape:${n}`, `pos=${pos}`);
}
await sync();
const vp = anyshape.viewport, canvas = $('#viewport canvas');
for (let i = 0; i < 40 && vp.stats().loading; i++) await wait(100);
vp.camera('iso'); vp.render();
const dot = (d) => document.querySelector(`.al-dot[data-dot="${d}"]`);
const ev = (t, x, y) => canvas.dispatchEvent(new PointerEvent(t, {clientX: x, clientY: y, button: 0, buttons: t === 'pointerdown' ? 1 : 0, pointerId: 1, bubbles: true}));
const press = async (x, y) => { ev('pointermove', x, y); vp.render(); ev('pointerdown', x, y); ev('pointerup', x, y); await sync(); };
const at = (d) => { const r = $('#viewport').getBoundingClientRect(), e = dot(d); return [r.left + +e.getAttribute('cx'), r.top + +e.getAttribute('cy')]; };
const bar = () => $('#top [data-act=align]');
const node = (n) => anyshape.store.get('scene').root.children.find((c) => c.path === n);
const origin = (n) => [3, 7, 11].map((i) => Math.round(node(n).world[i] * 1000) / 1000 + 0);
const aligned = () => sent.filter((a) => a[0] === 'align');
"""


def test_align_dots_line_parts_up_and_a_click_pins_one(blank):
    """Three dots per axis around the selection: each click is one `align`; a clicked part stays and the rest come to it."""
    r = run_js(BOXES + """
anyshape.select(['a', 'b', 'c']); await wait();
const off = getComputedStyle($('.al')).display;
vp.camera('iso'); vp.zoomBy(3); vp.render();  // the parts run off the view: the dots stay in reach and the camera stays
bar().click(); await wait(); vp.render(); await wait(); vp.render();
const shown = [...document.querySelectorAll('.al-dot')].filter((d) => getComputedStyle(d).display !== 'none').length;
const inView = ['x=min', 'x=max', 'y=min', 'y=max', 'z=min', 'z=max'].every((d) => document.elementFromPoint(...at(d)) === canvas);
const ground = dot('z=min').classList.contains('done');  // all three stand on the plane already
await press(...at('z=min'));
const idle = aligned().length;
await press(...at('x=mid'));
const x = ['a', 'b', 'c'].map((n) => origin(n)[0]), used = dot('x=mid').classList.contains('done');
const before = at('y=mid');
const p = vp.project([origin('a')[0] - 15, origin('a')[1] - 15, 10]); await press(p.x, p.y);
const moved = Math.hypot(at('y=mid')[0] - before[0], at('y=mid')[1] - before[1]) > 5;
await press(...at('y=mid'));
const a1 = $('#prompt').getBoundingClientRect(), snap = $('.hd-snap').getBoundingClientRect();
const y = ['a', 'b', 'c'].map((n) => origin(n)[1]);
const still = anyshape.store.get('selection').paths;
ev('pointermove', ...at('x=max')); vp.render();
const ghosts = []; vp.three.scene.traverse((m) => { if (m.isMesh && m.material.opacity === 0.35) ghosts.push(Math.round(m.matrix.elements[12])); });
window.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'})); await wait(); vp.render();
out = {off, shown, inView, ground, idle, x, used, moved, y, still, clear: a1.right <= snap.left, ghosts, quiet: aligned().length, after: anyshape.store.get('selection').paths, argv: aligned(), end: [anyshape.store.get('tool'), getComputedStyle($('.al')).display]};
""", api=blank, budget=40000)
    o = r["out"]
    assert o["off"] == "none" and o["shown"] == 9 and o["inView"], o
    assert o["clear"], o  # the prompt leaves the snap menu in reach
    assert o["ground"] and o["idle"] == 0, o  # a grey dot does nothing
    assert len(set(o["x"])) == 1 and o["used"], o
    assert o["moved"] and o["y"] == [0, 0, 0] and o["still"] == ["a", "b", "c"], o
    assert o["argv"] == [["align", "a", "b", "c", "x=mid"], ["align", "a", "b", "c", "y=mid", "to=a"]], o
    assert o["end"] == ["select", "none"] and o["after"] == ["a", "b", "c"], o  # Esc ends the tool, not the selection
    assert sorted(o["ghosts"]) == [40, 45] and o["quiet"] == 2, o  # hovering shows b and c at the far side of a; nothing has moved


def test_a_tile_click_puts_the_shape_where_the_next_click_is(blank):
    r = run_js(BOXES + """
const tile = document.querySelector('.tile[data-op=sphere]');
const take = () => tile.dispatchEvent(new MouseEvent('click', {detail: 1, bubbles: true}));
const ghost = () => { let g = null; vp.three.scene.traverse((m) => { if (m.isMesh && m.geometry.type === 'SphereGeometry' && m.visible) g = m; }); return g && g.position.toArray().map(Math.round); };
const names = () => anyshape.store.get('scene').root.children.map((c) => c.path);
vp.camera('top'); vp.fit([], 0); vp.render(); await wait();
const to = vp.project([-30, 50, 0]);
take(); await wait(); ev('pointermove', to.x, to.y);
const held = [anyshape.store.get('tool'), ghost(), tile.classList.contains('on'), $('#prompt').textContent];
window.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'})); await wait();
const gone = [anyshape.store.get('tool'), ghost(), names().length];
take(); await wait(); await press(to.x, to.y); await sync();
const s = anyshape.store.get('scene').root.children.find((c) => c.path === 'sphere1');
out = {held, gone, names: names(), at: s && origin('sphere1'), after: [anyshape.store.get('tool'), ghost(), tile.classList.contains('on')], sel: anyshape.store.get('selection').paths};
""", api=blank, budget=40000)
    o = r["out"]
    assert o["held"][0] == "put" and o["held"][1] == [-30, 50, 0] and o["held"][2] and o["held"][3].startswith("Click where it goes"), o
    assert o["gone"] == ["select", None, 3], o
    assert o["at"] == [-30, 50, 0] and o["after"] == ["select", None, False] and o["sel"] == ["sphere1"], o


def test_align_ends_with_its_selection_and_hides_an_axis_seen_end_on(blank):
    r = run_js(BOXES + """
anyshape.select(['a', 'b']); await wait();
bar().click(); await wait(); vp.render();
vp.camera('top'); vp.render();
const top = [...document.querySelectorAll('.al-dot')].filter((d) => getComputedStyle(d).display !== 'none').map((d) => d.dataset.dot);
anyshape.select(['a']); await wait(); vp.render();
out = {top, tool: anyshape.store.get('tool'), shown: getComputedStyle($('.al')).display, off: bar().disabled};
""", api=blank, budget=40000)
    o = r["out"]
    assert o["top"] == ["x=min", "x=mid", "x=max", "y=min", "y=mid", "y=max"], o
    assert o["tool"] == "select" and o["shown"] == "none" and o["off"], o


def test_a_group_reads_as_its_members_and_dots_hold_for_turned_parts(blank):
    """A turned part's dots stand on its true box, as the verb measures it: after a click the dot is grey.
    A group's features are the shapes it is made of."""
    r = run_js(BOXES + """
await run('place', 'b', 'pos=70,20,0', 'rot=0,0,30'); await sync();
anyshape.select(['a', 'b']); await wait();
bar().click(); await wait(); vp.render(); await wait(); vp.render();
const done = {};
for (const d of ['x=max', 'y=min', 'z=max']) { const was = dot(d).classList.contains('done'); await press(...at(d)); done[d] = [was, dot(d).classList.contains('done')]; }
const steps = aligned().length;
await run('undo'); await sync();
const undone = ['x=max', 'y=min', 'z=max'].map((d) => dot(d).classList.contains('done'));
anyshape.store.set('tool', 'select');
const g = (await run('group', 'a', 'b')).rows.find((x) => x.path && x._ === 'grouped').path;
await sync(); anyshape.select([g]); await wait(500);
const parts = !$('#top [data-act=ungroup]').disabled;
out = {parts, done, steps, undone, group: [...document.querySelectorAll('#inspector .op-line')].map((e) => e.textContent), seg: [...document.querySelectorAll('#inspector .seg.on')].map((b) => b.textContent)};
""", api=blank, budget=40000)
    o = r["out"]
    assert o["done"] == {"x=max": [False, True], "y=min": [False, True], "z=max": [False, True]} and o["steps"] == 3, o
    assert o["undone"] == [True, True, False], o  # one click is one undo step
    assert o["parts"] and len(o["group"]) == 2 and "shape" in o["group"][0] and o["seg"] == ["Solid"], o
