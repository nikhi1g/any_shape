// Runs the viewport through its verbs in a real browser and writes the results into #result as JSON.
// tests/test_view.py loads the fixture page headless with ?selftest=1 and reads them.
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms = 8000) {
  const t0 = performance.now();
  while (performance.now() - t0 < ms) { if (fn()) return true; await sleep(30); }
  return false;
}
function pixels(url) { // decoded RGBA of a data URL
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      const c = document.createElement('canvas');
      c.width = img.width; c.height = img.height;
      const x = c.getContext('2d');
      x.drawImage(img, 0, 0);
      resolve(x.getImageData(0, 0, c.width, c.height));
    };
    img.src = url;
  });
}
function count(im, fn) { let n = 0; const d = im.data; for (let i = 0; i < d.length; i += 4) if (fn(d[i], d[i + 1], d[i + 2])) n++; return n / (d.length / 4); }
const near = (a, b, t = 1e-3) => a.every((v, i) => Math.abs(v - b[i]) <= t);
const post = (path, body) => fetch(path, { method: 'POST', body: JSON.stringify(body) }).then((r) => r.json());

export async function run({ viewport: vp, store, sent }) {
  const out = { checks: {}, errors: [] };
  window.selftest = out; // what has run so far, for a driver that times out
  const check = (name, ok, info) => { out.checks[name] = { ok: !!ok, ...(info === undefined ? {} : { info }) }; };
  try {
    if (new URLSearchParams(location.search).get('selftest') === 'real') { // a design built by the real kernel
      check('loaded', await until(() => vp.stats().items > 0 && vp.stats().loading === 0 && vp.stats().frames > 0, 60000), vp.stats());
      check('meshes read', !vp.stats().meshErrors.length, vp.stats().meshErrors);
      vp.fit(null, 0);
      const [it] = vp.three.items.values();
      const c = new vp.three.THREE.Box3().setFromObject(it.mesh).getCenter(new vp.three.THREE.Vector3());
      const s = vp.project(c.toArray());
      const h = vp.pick(s.x, s.y, { edges: false }) || vp.pick(s.x + 3, s.y + 3, { edges: false });
      check('pick a real face', h && Number.isInteger(h.face), h);
      // a picture to look at: ?selftest=real&isolate=PATH&camera=front&explode=1&section=z,20&select=PATH&focus=PATH&pick
      const q = new URLSearchParams(location.search);
      if (q.get('isolate')) vp.isolate([q.get('isolate')]);
      if (q.get('camera')) vp.camera(q.get('camera'));
      if (q.get('explode')) vp.explode(Number(q.get('explode')));
      if (q.get('section')) vp.section(...q.get('section').split(','));
      if (q.get('select')) store.set('selection', { paths: [q.get('select')], face: null, edge: null, point: null, op: null });
      if (q.get('focus')) vp.focus(q.get('focus'));
      if (q.has('pick')) store.set('selection', { paths: [h.path], face: h.face, edge: h.edge, point: h.point, op: null });
      await sleep(600);
      throw null;
    }
    if (new URLSearchParams(location.search).get('selftest') === 'perf') {
      await until(() => vp.stats().items > 0 && vp.stats().loading === 0);
      await perf(vp, out, check);
      throw null;
    }
    check('loaded', await until(() => vp.stats().items === 9 && vp.stats().loading === 0 && vp.stats().frames > 0), vp.stats());
    await sleep(50);
    vp.fit(null, 0);
    if (new URLSearchParams(location.search).get('selftest') === 'hands') {
      await hands(vp, store, sent, check);
      throw null;
    }
    if (new URLSearchParams(location.search).get('selftest') === 'finding') {
      await finding(vp, store, check);
      throw null;
    }
    const bg = (r, g, b) => Math.abs(r - 0x22) < 6 && Math.abs(g - 0x27) < 6 && Math.abs(b - 0x2e) < 6;
    const im = await pixels(vp.shot());
    check('drawn', count(im, (r, g, b) => !bg(r, g, b)) > 0.05, count(im, (r, g, b) => !bg(r, g, b)));
    check('geometry shared per shape_key', vp.stats().geometries === 6, vp.stats().geometries);

    // picking: the reference box (cart) at x=170, 60 mm cube: its top face is face 4, edge 1 is y=-30, z=60
    const top = vp.project([170, 0, 60]);
    const hit = vp.pick(top.x, top.y);
    check('pick face', hit && hit.path === 'cart' && hit.face === 4 && near(hit.point, [170, 0, 60], 0.5), hit);
    const e = vp.project([170, -30, 60]);
    const he = vp.pick(e.x, e.y);
    check('pick edge', he && he.path === 'cart' && he.edge === 1, he);
    store.set('selection', { paths: [hit.path], face: hit.face, edge: null, point: hit.point, op: null });

    check('holes drawn', (vp.three.items.get('bracket/plate').holes || []).length === 1, (vp.three.items.get('bracket/plate').holes || []).length);
    { // a hole cutter standing on the plate's top from outside is built turned into the face: its ghost too
      const s0 = store.get('scene'), s3 = JSON.parse(JSON.stringify(s0));
      const find = (n, p) => (n.path === p ? n : (n.children || []).map((c) => find(c, p)).find(Boolean));
      find(s3.root, 'bracket/plate').meta.ops.push({ id: 'a3', op: 'cylinder', d: 8, h: 6, pos: [-20, 0, 6], hole: true });
      s3.rev = 'r-hole-on-top';
      store.set('scene', s3);
      const hs = vp.three.items.get('bracket/plate').holes, det = (id) => hs.find((m) => m.userData.op === id).matrix.determinant();
      check('a hole standing on a face is drawn turned into it', det('a3') < 0 && det('a2') > 0, [det('a3'), det('a2')]);
      s3.findings = [{ severity: 'error', code: 'params.invalid', path: 'bracket', msg: 'h: expected 1..50' }];
      s3.rev = 'r-stale';
      store.set('scene', s3);
      const glow = (p) => vp.three.items.get(p).mesh.material.emissive.getHex();
      check('a part whose build failed is tinted', glow('bracket/motor') !== 0 && glow('frame/top') === 0, [glow('bracket/motor'), glow('frame/top')]);
      store.set('scene', s0);
    }
    const v = vp.project([141, -30, 60]), sv = vp.snap(v.x + 2, v.y + 1);
    check('snap to a vertex', sv && sv.kind === 'vertex' && near(sv.point, [140, -30, 60], 1e-3), sv);
    const mid = vp.project([171, -30, 60]), sm = vp.snap(mid.x, mid.y);
    check('snap to a midpoint', sm && sm.kind === 'midpoint' && near(sm.point, [170, -30, 60], 1e-3), sm);
    vp.isolate(['bracket']);
    check('isolate', vp.stats().visible === 2, vp.stats().visible);
    vp.show([]);
    check('show all', vp.stats().visible === 9, vp.stats().visible);
    vp.hide(['frame']);
    check('hide assembly', vp.stats().visible === 3, vp.stats().visible);
    vp.show(['frame/top']);
    check('show inside a hidden assembly', vp.stats().visible === 9, vp.stats().visible);

    vp.camera('iso');
    await until(() => near(vp.stats().view, [0.577, -0.577, 0.577], 0.01), 2000);
    vp.section('x', 0);
    const capHex = []; vp.three.scene.traverse((o) => { if (o.userData.cap && o.visible) capHex.push(o.material.color.getHex()); });
    const like = (h) => (r, g, b) => Math.abs(r - (h >> 16)) < 10 && Math.abs(g - ((h >> 8) & 255)) < 10 && Math.abs(b - (h & 255)) < 10;
    const cap = (r, g, b) => capHex.some((h) => like(h)(r, g, b));
    const ims = await pixels(vp.shot());
    check('section cap', count(ims, cap) > 0.003, count(ims, cap));
    const drawn = capHex.filter((h) => count(ims, like(h)) > 0.0005).map((h) => h.toString(16));
    check('section caps take their parts\' colours', drawn.length >= 2, { caps: capHex.map((h) => h.toString(16)), drawn });
    const outline = []; vp.three.scene.traverse((o) => { if (o.isLineSegments && o.renderOrder === 3 && o.visible) outline.push(o.geometry.attributes.position.count); });
    check('section outlines the cut parts', outline.some((k) => k > 0), outline);
    const hidden = vp.pick(vp.project([170, 0, 60]).x, vp.project([170, 0, 60]).y);
    check('section ignores the cut side', !hidden || hidden.path !== 'cart', hidden);
    { // on the base's top face: the base is kept whole, its top drawn as the face it is
      vp.section('z', 10);
      const imz = await pixels(vp.shot()), onTop = vp.project([-30, -20, 10]), cr = vp.three.renderer.domElement.getBoundingClientRect();
      const ix = 4 * (Math.round(onTop.y - cr.top) * imz.width + Math.round(onTop.x - cr.left));
      const px = [imz.data[ix], imz.data[ix + 1], imz.data[ix + 2]];
      check('section on a face keeps the face', !cap(...px) && !bg(...px) && vp.pick(onTop.x, onTop.y)?.path === 'frame/base', px);
    }
    vp.section(null, null);

    const at = (p) => { const e = vp.three.items.get(p).group.matrix.elements; return new vp.three.THREE.Vector3(e[12], e[13], e[14]); };
    const rest = Object.fromEntries(['bracket/motor', 'bracket/plate', 'frame/top'].map((p) => [p, at(p)]));
    vp.explode(1);
    const moved = Object.fromEntries(Object.keys(rest).map((p) => [p, at(p).sub(rest[p])]));
    check('explode moves parts', Math.abs(moved['bracket/motor'].z) > 10, moved['bracket/motor']);
    // by assembly: the bracket leaves the frame as a group, its own parts open up half as far
    const inGroup = moved['bracket/motor'].distanceTo(moved['bracket/plate']), apart = moved['bracket/motor'].distanceTo(moved['frame/top']);
    check('explode by assembly', inGroup > 0 && inGroup < apart / 4, [inGroup, apart]);
    vp.explode(0);

    store.set('notes', [{ _: 'note', id: 'n1', path: 'cart', face: 4, at: [170, 0, 60], text: 'wider', by: 'human' },
      { _: 'note', id: 'n2', at: [0, 0, 0], text: 'done', resolved: true }]);
    const texts = () => [...document.querySelectorAll('#view div div')].map((x) => x.textContent);
    check('notes pinned', texts().includes('n1') && !texts().includes('n2'), texts());
    const pin = [...document.querySelectorAll('#view div div')].find((x) => x.textContent === 'n1');
    vp.section('x', 0); vp.render(); // the cart, and its note, are on the side cut away
    const cutPin = pin.style.display;
    vp.section(null, null); vp.render();
    check('a note on the cut side is hidden', cutPin === 'none' && pin.style.display === '', [cutPin, pin.style.display]);
    store.set('notes', []);
    check('notes unpinned', !texts().includes('n1'), texts());
    await post('/dev/emit', { event: 'view', data: { op: 'focus', path: 'bracket/motor' } });
    check('focus selects and frames', await until(() => near(vp.stats().target, [0, 0, 169], 0.5), 3000)
      && JSON.stringify((store.get('selection') || {}).paths) === '["bracket/motor"]', [vp.stats().target, store.get('selection')]);
    vp.camera('top'); // the frame's top hides its base from above: focus turns to a side that shows it
    await until(() => near(vp.stats().view, [0, 0, 1], 0.01), 2000);
    vp.focus('frame/base');
    await sleep(400);
    check('focus looks from the clear side', vp.stats().view[2] < 0.99, vp.stats().view);
    const t0 = vp.stats().target.join();
    vp.focus('no/such/part');
    await sleep(300);
    check('focus on nothing drawn keeps the camera', vp.stats().target.join() === t0, [t0, vp.stats().target]);
    store.set('selection', { paths: [hit.path], face: hit.face, edge: null, point: hit.point, op: null });
    const d = vp.measure([0, 0, 0], [30, 40, 0]);
    check('measure', Math.abs(d.d - 50) < 1e-9, d);
    vp.measurePoint([170, 0, 60], { path: 'cart', face: 4, kind: 'face' }); // the cart's top and the base's top: parallel
    const gap = vp.measurePoint([-30, -20, 10], { path: 'frame/base', face: 4, kind: 'face' });
    vp.measurePoint([170, 0, 60], { path: 'cart', face: 4, kind: 'face' }); // the cart's top and its +X side
    const ang = vp.measurePoint([200, 0, 30], { path: 'cart', face: 0, kind: 'face' });
    check('measure two flat faces', Math.abs(gap.gap - 50) < 1e-6 && Math.abs(ang.angle - 90) < 1e-6, [gap, ang]);

    vp.camera('top');
    check('camera top', await until(() => near(vp.stats().view, [0, 0, 1], 0.01), 2000), vp.stats().view);
    const seen = {};
    for (const [name, dir] of [['back', [0, 1, 0]], ['left', [-1, 0, 0]], ['bottom', [0, 0, -1]], ['right', [1, 0, 0]]]) {
      vp.camera(name);
      seen[name] = await until(() => near(vp.stats().view, dir, 0.01), 2000);
    }
    check('standard views', Object.values(seen).every(Boolean), seen);
    vp.camera('persp');
    check('perspective', vp.stats().camera === 'persp');
    vp.camera('ortho');

    // events from the daemon: a view op and an ask for a screenshot
    await post('/dev/emit', { event: 'view', data: { op: 'camera', view: 'front' } });
    check('view event', await until(() => near(vp.stats().view, [0, -1, 0], 0.01), 3000), vp.stats().view);
    await post('/dev/emit', { event: 'ask', data: { id: 'shot-1', what: 'shot' } });
    await post('/dev/emit', { event: 'ask', data: { id: 'sel-1', what: 'selection' } });
    await sleep(300);

    // direct manipulation has a run of its own (?selftest=hands); here a palette drop: shape new/add + add
    store.set('tool', 'select');
    store.set('selection', { paths: [], face: null, edge: null, point: null, op: null });
    vp.camera('iso');
    await sleep(400);
    const spot = vp.project([-150, -100, 0]); // in front of the frame from the iso view
    const n0 = sent.length;
    const r = await vp.drop({ type: 'primitive', op: 'box', params: { size: [20, 20, 20] } }, { clientX: spot.x, clientY: spot.y });
    const made = (sent[n0] || []).slice(3).map((l) => l.split(' ')), add = made[2] || []; // one batch, one undo step
    const pos = (add[4] || '').replace('pos=', '').split(',').map(Number);
    check('drop snaps and selects', pos.every(Number.isInteger) && JSON.stringify((store.get('selection') || {}).paths) === '["box1"]', [pos, store.get('selection')]);
    check('drop on the workplane', r && sent.length === n0 + 1 && made[0][1] === 'new' && made[1][3] === 'box' && add[0] === 'add' && near(pos, [-150, -100, 0], 1), sent.slice(n0));
    const onTop = vp.project([170, 0, 60]);
    const n1 = sent.length;
    await vp.drop({ type: 'lib', key: 'm3_screw', kind: 'parts' }, { clientX: onTop.x, clientY: onTop.y });
    const add2 = sent[n1] || [];
    check('drop on a face', add2[0] === 'add' && near(add2[4].replace('pos=', '').split(',').map(Number), [170, 0, 60], 1), add2);
    store.set('selection', { paths: ['bracket/plate'], face: null, edge: null, point: null, op: null });
    // the plate's top beside the motor, where the plate is drawn now (the fixture never applies the drags above)
    const onPlate = vp.project(new vp.three.THREE.Vector3(-22.4, -12.6, 6).applyMatrix4(vp.three.items.get('bracket/plate').group.matrix).toArray());
    const n4 = sent.length;
    await vp.drop({ type: 'primitive', op: 'cylinder', params: { d: 5, h: 10 } }, { clientX: onPlate.x, clientY: onPlate.y });
    check('drop into the selected shape: whole mm on its face', JSON.stringify(sent[n4])
      === JSON.stringify(['shape', 'add', 'plate', 'cylinder', 'd=5', 'h=10', 'pos=-22,-13,6', 'rot=0,0,0']), sent.slice(n4));
    const floor = vp.project([-150, -100, 0]), n5 = sent.length; // beside it, on the workplane: a part of its own
    await vp.drop({ type: 'primitive', op: 'cylinder', params: { d: 5, h: 10 } }, { clientX: floor.x, clientY: floor.y });
    check('a drop beside the selected shape is a new part', /^shape new /.test((sent[n5] || [])[3]), sent.slice(n5));

    // sketch: a rectangle dragged on the workplane, a live height, a click: shape new, extrude, add
    store.set('selection', { paths: [], face: null, edge: null, point: null, op: null });
    store.set('tool', 'sketch-rect');
    const A = vp.project([-150, -100, 0]), B = vp.project([-110, -70, 0]);
    const fire = (type, x, y, buttons) => vp.three.renderer.domElement.dispatchEvent(new PointerEvent(type,
      { clientX: x, clientY: y, button: 0, buttons, bubbles: true, pointerId: 1, isPrimary: true }));
    const n2 = sent.length;
    fire('pointerdown', A.x, A.y, 1); fire('pointermove', (A.x + B.x) / 2, (A.y + B.y) / 2, 1);
    fire('pointermove', B.x, B.y, 1);
    const dims = [...document.querySelectorAll('#view div div')].map((d) => d.textContent);
    check('sketch shows its size', dims.some((x) => /^(39\.5|40|40\.5) x (29\.5|30|30\.5) mm$/.test(x)), dims);
    fire('pointerup', B.x, B.y, 0);
    fire('pointermove', B.x, B.y - 50, 0); fire('pointerdown', B.x, B.y - 50, 1); fire('pointerup', B.x, B.y - 50, 0);
    await until(() => sent.length >= n2 + 3, 3000);
    const ext = sent[n2 + 1] || [];
    const prof = JSON.parse((ext.find((a) => a.startsWith('profile=')) || 'profile=[{}]').slice(8))[0];
    const hgt = Number((ext.find((a) => a.startsWith('h=')) || 'h=0').slice(2));
    check('sketch rectangle into extrude', (sent[n2] || [])[1] === 'new' && ext[3] === 'extrude' && ext.includes('plane=XY')
      && near([prof.w, prof.h, prof.x, prof.y], [40, 30, -130, -85], 0.6) && hgt > 0 && (sent[n2 + 2] || [])[0] === 'add', sent.slice(n2));
    store.set('tool', 'sketch-circle');
    const C = vp.project([170, 0, 60]), D = vp.project([180, 3, 60]); // on the reference box top: a plane on the face; a rim off the axis
    const n3 = sent.length;
    fire('pointerdown', C.x + 0.4, C.y + 0.4, 1); fire('pointermove', D.x, D.y, 1); fire('pointerup', D.x, D.y, 0);
    fire('pointermove', D.x, D.y - 30, 0);
    const dims2 = [...document.querySelectorAll('#view div div')].map((d) => d.textContent);
    check('sketch keeps its size while extruded', dims2.some((x) => /^d 20 {2}h [\d.]+ mm$/.test(x)), dims2);
    fire('pointerdown', D.x, D.y - 30, 1); fire('pointerup', D.x, D.y - 30, 0);
    await until(() => sent.length >= n3 + 3, 3000);
    const ext2 = sent[n3 + 1] || [];
    const pl = JSON.parse((ext2.find((a) => a.startsWith('plane=')) || 'plane={}').slice(6));
    const c2 = JSON.parse((ext2.find((a) => a.startsWith('profile=')) || 'profile=[{}]').slice(8))[0];
    // the face frame starts at the part's origin dropped onto the face, so a click near the centre snaps onto it
    check('sketch circle on a face', near(pl.origin || [], [170, 0, 60], 1e-6) && near(pl.x || [], [1, 0, 0]) && near(pl.normal || [], [0, 0, 1])
      && c2.shape === 'circle' && c2.d === 20 && c2.x === 0 && c2.y === 0, sent.slice(n3));
    store.set('tool', 'select');

    const cv = vp.three.renderer.domElement;

    // idle: nothing changed, nothing drawn
    await sleep(300);
    const f0 = vp.stats().frames;
    await sleep(400);
    check('renders only on change', vp.stats().frames === f0, vp.stats().frames - f0);

    // every scroll zooms toward the pointer, wheel, two fingers or pinch, and none turns the view; a click selects; hovering points
    vp.camera('iso');
    await sleep(400);
    const v0 = vp.stats().view;
    for (const [name, o] of [['a wheel notch zooms', { deltaY: -100 }], ['two fingers zoom', { deltaX: 3, deltaY: -7 }], ['pinch zooms', { deltaY: -8, ctrlKey: true }]]) {
      const z0 = vp.three.camera.zoom, under = vp.unproject(600, 400);
      cv.dispatchEvent(new WheelEvent('wheel', { deltaMode: 0, clientX: 600, clientY: 400, bubbles: true, cancelable: true, ...o }));
      await sleep(50);
      check(name, vp.three.camera.zoom > z0 && near(vp.stats().view, v0, 1e-6) && near(vp.unproject(600, 400), under, 0.5), [z0, vp.three.camera.zoom, under, vp.unproject(600, 400)]);
    }
    vp.camera('iso');
    await sleep(400);
    const ct = vp.project([170, 0, 60]);
    const plain = (type, x, y, buttons) => cv.dispatchEvent(new PointerEvent(type, { clientX: x, clientY: y, button: 0, buttons, bubbles: true, pointerId: 1 }));
    plain('pointermove', ct.x, ct.y, 0);
    await sleep(100);
    check('hover', cv.style.cursor === 'pointer', cv.style.cursor);
    plain('pointerdown', ct.x, ct.y, 1); plain('pointerup', ct.x, ct.y, 0);
    const cs1 = store.get('selection') || {};
    check('click selects a face', JSON.stringify(cs1.paths) === '["cart"]' && cs1.face === 4, cs1);
    cv.dispatchEvent(new MouseEvent('dblclick', { clientX: ct.x, clientY: ct.y, bubbles: true }));
    check('double click frames a part', await until(() => near(vp.stats().target, [170, 0, 30], 0.5), 2000), vp.stats().target);
    vp.normalTo();
    check('look normal to the face', await until(() => near(vp.stats().view, [0, 0, 1], 0.01), 2000), vp.stats().view);
    { // the cart is rebuilt as a cylinder: its selected top face (4 on the box) is the cylinder's top (1)
      const s4 = JSON.parse(JSON.stringify(store.get('scene')));
      const find = (n, p) => (n.path === p ? n : (n.children || []).map((c) => find(c, p)).find(Boolean));
      find(s4.root, 'cart').shape_key = 'cyl-60x60';
      s4.rev = 'r-cart-rebuilt';
      store.set('scene', s4);
      check('a selected face follows a rebuild', await until(() => (store.get('selection') || {}).face === 1, 3000), store.get('selection'));
    }
    { // the size of a picked face or edge shows beside it
      const said = () => [...document.querySelectorAll('#view div div')].map((x) => x.textContent);
      const sizes = {};
      for (const [path, face, edge] of [['bracket/motor', 0, null], ['bracket/motor', null, 0], ['cart', null, 2], ['frame/base', 4, null]]) {
        store.set('selection', { paths: [path], face, edge, point: null, op: null });
        sizes[`${path} ${face ?? 'e' + edge}`] = said().find((t) => / mm/.test(t));
      }
      check('picked sizes', JSON.stringify(Object.values(sizes)) === JSON.stringify(['d 36.00 mm', 'd 36.00 mm', '60.00 mm', '24000.0 mm²']), sizes);
      store.set('selection', { paths: [], face: null, edge: null, point: null, op: null });
      check('picked size goes with the selection', !said().some((t) => / mm/.test(t)), said());
    }

    await perf(vp, out, check);
    await post('/dev/n', { n: 0 });
    check('free what leaves', await until(() => vp.stats().items === 9 && vp.stats().geometries === 6 && vp.stats().loading === 0, 8000), vp.stats());
    check('materials bounded', vp.stats().materials <= 4, vp.stats().materials);
    { // no growth: GPU geometries and textures come back to the same count after scene swaps
      const mem = () => { vp.render(); const m = vp.three.renderer.info.memory; return [m.geometries, m.textures]; };
      const m0 = mem();
      for (let i = 0; i < 3; i++) {
        await post('/dev/n', { n: 500 });
        await until(() => vp.stats().items === 500 && vp.stats().loading === 0, 15000);
        vp.render();
        await post('/dev/n', { n: 0 });
        await until(() => vp.stats().items === 9 && vp.stats().loading === 0, 15000);
      }
      const live = () => { const g = new Map(); vp.three.scene.traverse((o) => { if (o.geometry) g.set(o.geometry.uuid, `${o.type}:${o.parent && o.parent.userData.path}:${o.geometry.attributes.position && o.geometry.attributes.position.count}`); }); return [...g.values()]; };
      check('no GPU growth over scene swaps', JSON.stringify(mem()) === JSON.stringify(m0), [m0, mem(), live()]);
    }
    store.set('workplane', { plane: 'XZ', offset: 25 });
    const wm = vp.three.work.matrix.elements;
    check('workplane XZ offset', Math.abs(wm[13] + 25) < 1e-9 && Math.abs(wm[10]) < 1e-9, Array.from(wm));
    store.set('workplane', { plane: 'XY', offset: 0 });
  } catch (err) {
    if (err !== null) out.errors.push(String(err && err.stack || err));
  }
  out.ok = !out.errors.length && Object.values(out.checks).every((c) => c.ok);
  document.getElementById('result').textContent = JSON.stringify(out);
  document.title = 'done';
}

// A selected finding (store.finding) tints the faces its data names: the cart's top, face 4, at (170, 0, 60).
async function finding(vp, store, check) {
  const top = vp.project([170, 0, 60]), cr = vp.three.renderer.domElement.getBoundingClientRect();
  const warm = async () => { // red over blue at the face's middle: the warning colour is far warmer than the part
    const im = await pixels(vp.shot()), i = 4 * (Math.round(top.y - cr.top) * im.width + Math.round(top.x - cr.left));
    return im.data[i] - im.data[i + 2];
  };
  const before = await warm();
  const f = { severity: 'warn', code: 'print.overhang', path: 'cart', msg: 'overhangs', data: { faces: [4, 99, -1], up: [0, 0, 1] } };
  store.set('finding', f);
  const lit = await warm();
  check('a finding tints the faces it names', vp.stats().finding === 2 && lit - before > 50, { tris: vp.stats().finding, before, lit });
  store.set('finding', { ...f, path: 'nowhere' });
  check('a finding on a part not drawn tints nothing', vp.stats().finding === 0, vp.stats().finding);
  store.set('finding', f);
  store.set('finding', null);
  const after = await warm();
  check('the tint goes with the finding', vp.stats().finding === 0 && Math.abs(after - before) < 10, { before, after });
}

// 500 instances: frame time with the GPU this browser has, synced every frame by a pixel read.
async function perf(vp, out, check) {
    await post('/dev/n', { n: 500 });
    check('500 loaded', await until(() => vp.stats().items === 500 && vp.stats().loading === 0, 15000), vp.stats().items);
    vp.fit(null, 0);
    const { renderer, controls } = vp.three;
    const gl = renderer.getContext(), px = new Uint8Array(4);
    vp.render(); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
    const t0 = performance.now();
    for (let i = 0; i < 60; i++) { controls.rotateLeft(0.01); vp.render(); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); }
    const ms = (performance.now() - t0) / 60;
    out.perf = { msPerFrame: +ms.toFixed(2), calls: vp.stats().calls, triangles: vp.stats().triangles, renderer: gl.getParameter(gl.RENDERER) };
    const dbg = gl.getExtension('WEBGL_debug_renderer_info');
    if (dbg) out.perf.gpu = gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL);
}

// The hands (view/hands.js): real pointer and key events on the canvas, and the one command each gesture sends.
async function hands(vp, store, sent, check) {
  const { THREE, renderer, items } = vp.three, cv = renderer.domElement, json = JSON.stringify;
  const at = (x, y, z) => [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z, 0, 0, 0, 1];
  const part = (path, kind, key, world, extra = {}) => ({ path, name: path, kind, definition: 'design:x', local: world, world, shape_key: key, meta: {}, props: {}, children: [], ...extra });
  const hand = (path, key, world, ops, extra = {}) => part(path, 'made', key, world, { definition: `shape:${path}`, meta: { ops }, ...extra });
  const scene = (rev, kids) => ({ rev, project: { name: 'hands', dir: '/hands', budget_usd: 1 }, findings: [], root: part('', 'assembly', null, at(0, 0, 0), { children: kids }) });
  const s = Math.SQRT1_2;
  const kids = () => [
    hand('cube', 'box-20x20x20', at(0, 0, 0), [{ id: 'a1', op: 'box', size: [20, 20, 20], pos: [0, 0, 0], rot: [0, 0, 0] }]),
    hand('can', 'cyl-20x30', at(60, 0, 0), [{ id: 'a1', op: 'cylinder', d: 20, h: 30, pos: [0, 0, 0] }]),
    hand('two', 'box-30x20x10', at(0, 60, 5), [{ id: 'a1', op: 'box', size: [30, 20, 10] }, { id: 'a2', op: 'cylinder', d: 5, h: 10, hole: true }]),
    part('coded', 'made', 'box-20x20x10', at(60, 60, 0)),
    part('lid', 'made', 'box-20x20x5', at(-60, 0, 10), { meta: { mate: { kind: 'flush', on: 'cube', axis: [0, 0, 1], offset: 1 } } }),
    part('fixed', 'made', 'box-20x20x5', at(-60, 60, 0), { locked: true }),
    hand('cut', 'box-10x10x10', [s, -s, 0, -60, s, s, 0, -60, 0, 0, 1, 0, 0, 0, 0, 1], [{ id: 'a1', op: 'box', size: [10, 10, 10] }], { hole: true, kind: 'hole' }),
  ];
  let rev = 0;
  const fresh = async (paths = []) => {
    store.set('scene', scene(`h${++rev}`, kids()));
    await until(() => vp.stats().loading === 0 && items.size === 7);
    store.set('selection', { paths, face: null, edge: null, point: null, op: null });
    vp.render();
  };
  await fresh();
  const iso = async () => { vp.camera('iso'); await until(() => near(vp.stats().view, [0.577, -0.577, 0.577], 2e-3), 2000); await sleep(60); vp.fit(null, 0); };
  await iso();
  const ev = (type, x, y, o = {}) => cv.dispatchEvent(new PointerEvent(type, { clientX: x, clientY: y, button: o.button || 0, buttons: type === 'pointerup' ? 0 : 1,
    shiftKey: !!o.shift, altKey: !!o.alt, ctrlKey: !!o.ctrl, bubbles: true, cancelable: true, pointerId: 1, isPrimary: true }));
  const pull = (a, b, o = {}) => { // press at a, three moves, stay down at b
    ev('pointerdown', a.x, a.y, o);
    for (const f of [0.3, 0.7, 1]) ev('pointermove', a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f, o);
    vp.render();
  };
  const drag = async (a, b, o = {}) => { const n = sent.length; pull(a, b, o); ev('pointerup', b.x, b.y, o); await sleep(60); return sent.slice(n); };
  const P = (x, y, z) => vp.project([x, y, z]);
  const H = (id) => vp.handles().find((h) => h.id === id);
  // a handle may stand out from a small part: it is pulled by what its corner, side or top is to move
  const by = (id, a, b) => { const h = H(id), p = P(...a), q = P(...b); return [h, { x: h.x + q.x - p.x, y: h.y + q.y - p.y }]; };
  const sel = () => (store.get('selection') || {}).paths || [];
  const numbers = () => [...document.querySelectorAll('.hd-num')].filter((n) => !n.hidden).map((n) => n.value);
  const settle = async () => { await sleep(650); await fresh(sel()); };
  const pos = (p) => new THREE.Vector3().setFromMatrixPosition(items.get(p).group.matrix).toArray().map((v) => +v.toFixed(3));
  const is = (name, got, want) => check(name, json(got) === json(want), got);

  { // select, and a drag that moves what it pressed
    const top = P(-6, -6, 20);
    ev('pointerdown', top.x, top.y); ev('pointerup', top.x, top.y);
    is('click selects', sel(), ['cube']);
    is('click sends nothing', sent.length, 0);
    store.set('selection', { paths: [] });
    const a = P(55, -5, 30), b = P(67, 2.3, 30);
    const n = sent.length;
    pull(a, b);
    is('the part follows before any command', [sent.length - n, pos('can')], [0, [72, 7, 0]]);
    is('the distance moved shows along each ground axis', numbers(), ['12.00', '7.00']);
    const hint = document.querySelector('.hd-hint');
    is('the hint names the keys', [hint.hidden, hint.textContent], [false, 'Shiftstraight lineAlta copy']);
    ev('pointerup', b.x, b.y); await sleep(60);
    is('a left drag sends one place', sent.slice(n), [['place', 'can', 'pos=12,7,0', 'rot=0,0,0']]);
    is('and selects the part', [sel(), hint.hidden], [['can'], true]);
    await settle();
    is('Shift keeps a straight line', await drag(P(55, -5, 30), P(67, -2, 30), { shift: true }), [['place', 'can', 'pos=12,0,0', 'rot=0,0,0']]);
    await settle();
    is('Alt moves a copy', await drag(P(55, -5, 30), P(55, -25, 30), { alt: true }), [['duplicate', 'can', 'pos=60,-20,0']]);
    await settle();
    is('a mated part moves only along its mate', await drag(P(-60, 0, 15), P(-50, 0, 15)), []);
    check('and says why', /held by a mate/.test((store.get('say') || {}).text || ''), store.get('say'));
    is('a locked part stays', await drag(P(-60, 60, 5), P(-50, 60, 5)), []);
    check('and says so', /fixed is locked/.test((store.get('say') || {}).text || ''), store.get('say'));
    await fresh();
  }
  { // empty space: a box; the other buttons: the camera
    const n = sent.length, c = [P(-10, -10, 0), P(10, -10, 0), P(10, 10, 0), P(-10, 10, 0), P(-10, -10, 20), P(10, 10, 20)];
    const x0 = Math.min(...c.map((q) => q.x)) - 6, x1 = Math.max(...c.map((q) => q.x)) + 6, y0 = Math.min(...c.map((q) => q.y)) - 6, y1 = Math.max(...c.map((q) => q.y)) + 6;
    const v0 = vp.stats().view, t0 = vp.stats().target;
    store.set('selection', { paths: ['can'] });
    await drag({ x: x0, y: y0 }, { x: x1, y: y1 }, { shift: true });
    is('Shift and a drag on empty space add by box', sel().sort(), ['can', 'cube']);
    await drag({ x: x0 - 40, y: y0 }, { x: x0, y: y1 }, { shift: true });
    is('a box that touches nothing adds nothing', [sel().sort(), vp.stats().view], [['can', 'cube'], v0]);
    store.set('selection', { paths: ['cube'] });
    await drag({ x: x0, y: y0 }, { x: x0 + 60, y: y0 + 30 });
    check('a left drag on empty space orbits and keeps the selection', !near(vp.stats().view, v0, 0.01) && json(sel()) === '["cube"]', [v0, vp.stats().view, sel()]);
    await iso();
    await drag({ x: 700, y: 60 }, { x: 760, y: 90 }, { button: 2 });
    const v1 = vp.stats().view;
    check('a right drag orbits', !near(v1, v0, 0.01), [v0, v1]);
    await iso();
    await drag({ x: 700, y: 60 }, { x: 760, y: 90 }, { ctrl: true });
    check('Ctrl and a left drag orbit', !near(vp.stats().view, v0, 0.01), vp.stats().view);
    await iso();
    for (const [name, o] of [['a middle drag pans', { button: 1 }], ['Shift and a right drag pan', { button: 2, shift: true }]]) {
      const a = vp.stats().target;
      await drag({ x: 700, y: 60 }, { x: 760, y: 90 }, o);
      check(name, near(vp.stats().view, v0, 1e-3) && !near(vp.stats().target, a, 0.5), [a, vp.stats().target, vp.stats().view]);
      vp.fit(null, 0);
    }
    is('the camera sends nothing', [sent.length - n, sel()], [0, ['cube']]);
  }
  { // sizes
    await fresh(['cube']);
    is('a hand part has every handle', vp.handles().map((h) => h.id).sort(), ['c00', 'c01', 'c10', 'c11', 'lift', 'rx', 'ry', 'rz', 'top', 'x0', 'x1', 'y0', 'y1']);
    const to = P(20, 15, 0), c = H('c11');
    ev('pointermove', c.x, c.y, {}); // buttons: 1 is a drag elsewhere: hover needs none
    cv.dispatchEvent(new PointerEvent('pointermove', { clientX: c.x, clientY: c.y, buttons: 0, bubbles: true, pointerId: 1 }));
    vp.render();
    is('hovering a corner shows its two sizes', numbers(), ['20.00', '20.00']);
    is('a corner sends one shape edit with two sizes', await drag(c, to), [['shape', 'edit', 'cube', 'a1', 'size=30,25,20', 'pos=5,2.5,0']]);
    await settle();
    is('Shift keeps the proportions', await drag(H('c11'), P(20, 20, 0), { shift: true }), [['shape', 'edit', 'cube', 'a1', 'size=30,30,30', 'pos=5,5,0']]);
    await settle();
    is('Alt sizes about the centre', await drag(H('c11'), P(15, 12, 0), { alt: true }), [['shape', 'edit', 'cube', 'a1', 'size=30,24,20']]);
    await settle();
    is('a side handle sends one size', await drag(H('x0'), P(-14, 0, 0)), [['shape', 'edit', 'cube', 'a1', 'size=24,20,20', 'pos=-2,0,0']]);
    await settle();
    is('the top handle sends the height', await drag(H('top'), P(0, 0, 33)), [['shape', 'edit', 'cube', 'a1', 'size=20,20,33']]);
    await fresh(['can']);
    is('a round part is stretched along one side', await drag(H('x1'), P(75, 0, 0)), [['shape', 'add', 'can', 'stretch', 'by=1.25,1,1', 'pos=2.5,0,0']]);
    await fresh(['can']);
    is('its height is a number of its own', await drag(H('top'), P(60, 0, 45)), [['shape', 'edit', 'can', 'a1', 'h=45']]);
    await fresh(['can']);
    is('Shift sizes it whole', await drag(H('x1'), P(75, 0, 0), { shift: true }), [['shape', 'edit', 'can', 'a1', 'd=25', 'h=37.5', 'pos=2.5,0,0']]);
    await fresh(['two']);
    const g = await drag(...by('top', [0, 60, 10], [0, 60, 15]));
    is('a part of several features is stretched, its base kept', g, [['shape', 'add', 'two', 'stretch', 'by=1,1,1.5', 'pos=0,0,0']]);
    await fresh(['two']);
    const g2 = await drag(...by('x1', [15, 60, 0], [30, 60, 0]), { shift: true });
    is('with Shift it is scaled whole, and the other side stays', g2, [['batch', '--one-step', '--', 'shape scale two 1.5', 'place two pos=7.5,0,0 rot=0,0,0']]);
    await fresh(['cut']);
    const [q, e] = by('x1', [-60 + 5 * s, -60 + 5 * s, 0], [-60 + 20 * s, -60 + 20 * s, 0]);
    is('a turned part is sized along its own sides', await drag(q, e), [['shape', 'edit', 'cut', 'a1', 'size=25,10,10', 'pos=7.5,0,0']]);
    check('a hole is drawn see-through', items.get('cut').mesh.material.opacity < 0.5 && items.get('cube').mesh.material.opacity === 1);
    await fresh(['coded']);
    for (const [view, far] of [['iso', 1], ['top', 1], ['front', 1], ['iso', 0.35]]) { // none within reach of two
      vp.camera(view); await sleep(400); vp.fit(null, 0); vp.zoomBy?.(far);
      await fresh(['cube']);
      const hs = vp.handles(), near2 = [];
      for (const a of hs) for (const b of hs) if (a.id < b.id && Math.hypot(a.x - b.x, a.y - b.y) < 24) near2.push(`${a.id} ${b.id} ${Math.hypot(a.x - b.x, a.y - b.y).toFixed(0)}`);
      is(`handles stand apart, ${view} ${far}`, near2, []);
      const under = []; // and no number lies on a handle other than the one it belongs to
      for (const a of hs.filter((q) => /^[cxy]/.test(q.id))) {
        cv.dispatchEvent(new PointerEvent('pointermove', { clientX: a.x, clientY: a.y, buttons: 0, bubbles: true, pointerId: 1 })); vp.render();
        for (const n of [...document.querySelectorAll('.hd-num')].filter((q) => !q.hidden)) { const r = n.getBoundingClientRect(); for (const b of hs) if (b.x > r.left - 6 && b.x < r.right + 6 && b.y > r.top - 6 && b.y < r.bottom + 6) under.push(`${a.id} ${b.id}`); }
      }
      is(`no number covers a handle, ${view} ${far}`, under, []);
    }
    await iso(); await fresh(['coded']);
    is('a part from code has no size handle', vp.handles().map((h) => h.id).sort(), ['lift', 'rx', 'ry', 'rz']);
    await fresh(['cube', 'can']);
    is('nor do several parts', vp.handles().map((h) => h.id).sort(), ['lift', 'rx', 'ry', 'rz']);
    await fresh(['fixed']);
    is('a locked part has none', vp.handles(), []);
  }
  { // a round part: the numbers are its measured size, not its mesh's, which falls short of it
    const ball = (world, props) => hand('cube', 'cyl-12.94x12.95', world, [{ id: 'a1', op: 'sphere', d: 13, pos: [0, 0, 6.5] }], { props: { size: [13, 13, 13], ...props } });
    const put = async (b) => {
      store.set('scene', scene(`h${++rev}`, [b]));
      store.set('selection', { paths: [] });
      await until(() => vp.stats().loading === 0 && items.size === 1);
      store.set('selection', { paths: ['cube'] });
      vp.render();
    };
    for (const [name, world, props, z] of [['a ball', at(0, 0, 0), { bbox: [-6.5, -6.5, 0, 6.5, 6.5, 13] }, 0], ['a turned ball', [s, -s, 0, 0, s, s, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], { bbox: [-6.5, -6.5, 0, 6.5, 6.5, 13] }, 0]]) {
      await put(ball(world, props));
      const c = H('c11');
      cv.dispatchEvent(new PointerEvent('pointermove', { clientX: c.x, clientY: c.y, buttons: 0, bubbles: true, pointerId: 1 }));
      vp.render();
      is(`${name} reads its true size`, numbers(), ['13.00', '13.00']);
      const x = H('x1'), to = new THREE.Vector3(13.5, 0, 0).applyMatrix4(new THREE.Matrix4().set(...world));
      is(`${name} is written in whole numbers`, await drag(x, P(to.x, to.y, 0), { shift: true }), [['shape', 'edit', 'cube', 'a1', 'd=20', 'pos=3.5,0,10']]);
    }
    await fresh(['cube']);
  }
  { // lift, turn
    await fresh(['coded']);
    const l = H('lift'), z0 = P(60, 60, 10), z1 = P(60, 60, 22), n = sent.length;
    pull(l, { x: l.x + z1.x - z0.x, y: l.y + z1.y - z0.y });
    is('the lift cone shows the height off the plane and the part\'s own', numbers(), ['12.00', '10.00']);
    check('a lifted part leaves its footprint on the plane', document.querySelector('.hd [data-h="land"]')?.hasAttribute('d'));
    ev('pointerup', l.x, l.y); await sleep(60);
    is('the lift cone sends one place', sent.slice(n), [['place', 'coded', 'pos=0,0,12', 'rot=0,0,0']]);
    await fresh(['cube']);
    const r = H('rz'), c = P(0, 0, 0);
    const round = (deg, k = 1) => { // the pointer turned about the part's axis on the ground
      const w = new THREE.Vector3(r.x, r.y, 0), u = vp.unproject(w.x, w.y), a = deg * Math.PI / 180;
      return P(k * (u[0] * Math.cos(a) - u[1] * Math.sin(a)), k * (u[0] * Math.sin(a) + u[1] * Math.cos(a)), 0);
    };
    const turn = async (deg, o = {}, k = 1) => { await fresh(['cube']); return drag(r, round(deg, k), o); };
    is('a turn with Shift lands on 45', await turn(52, { shift: true }), [['place', 'cube', 'pos=0,0,0', 'rot=0,0,45']]);
    is('on the inner band, on 22.5', await turn(26), [['place', 'cube', 'pos=0,0,0', 'rot=0,0,22.5']]);
    const far = await turn(26, {}, 2.2);
    is('on the outer band, on the degree', far, [['place', 'cube', 'pos=0,0,0', 'rot=0,0,26']]);
    store.set('selection', { paths: ['cube'], face: 1, edge: null }); vp.render();
    const chip = [...document.querySelectorAll('div')].find((d) => !d.childElementCount && / mm/.test(d.textContent) && d.style.right), cr = chip?.getBoundingClientRect();
    check('the size of a picked face covers no handle', !!cr && vp.handles().every((h) => h.x < cr.left - 6 || h.x > cr.right + 6 || h.y < cr.top - 6 || h.y > cr.bottom + 6), chip?.textContent);
    await fresh(['cube']);
    is('the ring goes with its turn', [document.querySelector('.hd [data-h="ring"]')?.hasAttribute('d') ?? false, (vp.render(), numbers())], [false, []]);
    await fresh(['cube']);
    pull(r, round(-40, 1));
    check('the swept angle is filled and labelled', document.querySelector('.hd [data-h="swept"]')?.hasAttribute('d') && numbers()[0] === '-45\u00b0', numbers());
    const k = sent.length;
    cv.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    ev('pointerup', c.x, c.y); await sleep(60);
    is('Escape gives a gesture up', [sent.length - k, pos('cube'), vp.handles().length], [0, [0, 0, 0], 13]);
  }
  { // several parts are one; a refused command puts the parts back; a group is sized whole
    await fresh(['cube', 'can']);
    const r = H('rz'), c = P(30, 0, 0), u = vp.unproject(r.x, r.y), to = P(30 - u[1], u[0] - 30, 0);
    const [got] = await drag(r, to, { shift: true });
    is('several parts turn about their one centre, in one undo step', got, ['batch', '--one-step', '--', 'place cube pos=30,-30,0 rot=0,0,90', 'place can pos=30,-30,0 rot=0,0,90']);
    await fresh(['coded']);
    const real = window.api.cmd;
    window.api.cmd = async () => ({ code: 1, err: 'error code=no msg="not today"', rows: [] });
    await drag(P(55, 55, 10), P(65, 55, 10));
    is('a refused move puts the part back and says why', [pos('coded'), store.get('say')?.res?.code], [[60, 60, 0], 1]);
    window.api.cmd = real;
    const g = kids(); g[0].meta = { group: true, ops: [{ id: 'a1', op: 'shape', use: 'x', pos: [0, 0, 0] }, { id: 'a2', op: 'shape', use: 'y', pos: [1, 0, 0], hole: true }] };
    store.set('scene', scene(`h${++rev}`, g));
    store.set('selection', { paths: ['cube'] });
    is('a group is stretched', await drag(H('top'), P(0, 0, 30)), [['shape', 'add', 'cube', 'stretch', 'by=1,1,1.5', 'pos=0,0,0']]);
    await settle();
    const on = kids(); // a second pull edits the stretch the first one made
    on[0].meta.ops = [{ id: 'a1', op: 'sphere', d: 20 }, { id: 'a2', op: 'stretch', by: [2, 1, 1], pos: [10, 0, 0] }];
    store.set('scene', scene(`h${++rev}`, on));
    is('a stretched part is stretched on', await drag(H('y1'), P(0, 20, 0)), [['shape', 'edit', 'cube', 'a2', 'by=2,1.5,1', 'pos=10,5,0']]);
  }
  { // typed numbers
    await fresh(['cube']);
    const c = H('c10');
    ev('pointerdown', c.x, c.y); ev('pointerup', c.x, c.y); vp.render();
    const [a, b] = [...document.querySelectorAll('.hd-num')], n = sent.length;
    const key = (el, k) => el.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true }));
    a.focus(); a.value = '42'; key(a, 'Tab');
    is('Tab goes to the next number', [document.activeElement === b, a.value], [true, '42']);
    b.value = '1 in'; key(b, 'Enter'); await sleep(60);
    is('typed sizes are one command, the opposite corner kept', sent.slice(n), [['shape', 'edit', 'cube', 'a1', 'size=42,25.4,20', 'pos=11,-2.7,0']]);
    await fresh(['cube']);
    const l = H('lift');
    ev('pointerdown', l.x, l.y); ev('pointerup', l.x, l.y); vp.render();
    a.focus(); a.value = '5'; key(a, 'Escape'); await sleep(30); vp.render();
    is('Escape leaves the number as it was', [sent.length - n, a.value], [1, '0.00']);
    a.focus(); a.value = '5'; key(a, 'Enter'); await sleep(60);
    is('a typed height lifts', sent.at(-1), ['place', 'cube', 'pos=0,0,5', 'rot=0,0,0']);
  }
  { // keys and the snap step
    await fresh(['cube']);
    vp.camera('front'); await sleep(400);
    cv.focus();
    const key = async (k, o = {}) => { const n = sent.length; cv.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true, ...o })); await sleep(520); const got = sent.slice(n); await sleep(500); await fresh(['cube']); return got; };
    is('an arrow nudges one snap step', await key('ArrowRight'), [['place', 'cube', 'pos=1,0,0', 'rot=0,0,0']]);
    is('Shift, ten', await key('ArrowLeft', { shiftKey: true }), [['place', 'cube', 'pos=-10,0,0', 'rot=0,0,0']]);
    is('up goes away over the ground', await key('ArrowUp'), [['place', 'cube', 'pos=0,1,0', 'rot=0,0,0']]);
    is('Ctrl, in height', await key('ArrowUp', { ctrlKey: true }), [['place', 'cube', 'pos=0,0,1', 'rot=0,0,0']]);
    const menu = document.querySelector('.hd-snap select');
    is('the snap menu', [...menu.options].map((o) => o.textContent), ['Off', '0.1 mm', '0.25 mm', '0.5 mm', '1 mm', '2 mm', '5 mm']);
    menu.value = '5'; menu.dispatchEvent(new Event('change'));
    is('a nudge takes the step chosen', await key('ArrowRight'), [['place', 'cube', 'pos=5,0,0', 'rot=0,0,0']]);
    is('it is remembered for the project', store.pref('snap./hands', 1), 5);
    await iso();
    is('and so does a drag', await drag(P(-6, -6, 20), P(7, -6, 20)), [['place', 'cube', 'pos=15,0,0', 'rot=0,0,0']]);
    menu.value = '1'; menu.dispatchEvent(new Event('change'));
    await fresh(['cube']); // a burst of presses is one command, so one undo step
    const n = sent.length;
    for (let i = 0; i < 5; i++) { cv.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', ctrlKey: true, bubbles: true, cancelable: true })); await sleep(i ? 0 : 150); }
    is('five presses show at once', pos('cube'), [0, 0, 5]);
    await sleep(1300);
    is('and are one command', sent.slice(n), [['place', 'cube', 'pos=0,0,5', 'rot=0,0,0']]);
    const off = kids(); // a place off the grid, as a turn about the centre leaves it, is back on it after a drag
    off[0].local = off[0].world = at(3.726, 4.816, 0); off[0].meta.place = { pos: [3.726, 4.816, 0], rot: [0, 0, 0] };
    store.set('scene', scene(`h${++rev}`, off));
    await iso();
    is('a drag lands the place on the grid', await drag(P(-3, -2, 20), P(4, -2, 20)), [['place', 'cube', 'pos=11,5,0', 'rot=0,0,0']]);
  }
  { // a view tool of another module is asked first
    await fresh(['cube']);
    const seen = [], off = vp.addTool({ down: () => { seen.push('down'); return true; }, move: () => seen.push('move'), up: () => seen.push('up') });
    const n = await drag(P(-6, -6, 20), P(4, -6, 20));
    off();
    is('an added tool takes the button first', [seen, n], [['down', 'move', 'move', 'move', 'up'], []]);
    is('and lets go when removed', await drag(P(-6, -6, 20), P(4, -6, 20)), [['place', 'cube', 'pos=10,0,0', 'rot=0,0,0']]);
  }
  { // a drag costs no more than a frame: matrices only
    await fresh(['cube']);
    const a = P(-6, -6, 20);
    ev('pointerdown', a.x, a.y);
    const n = sent.length, t0 = performance.now();
    for (let i = 0; i < 200; i++) ev('pointermove', a.x + i / 4, a.y, {});
    const ms = (performance.now() - t0) / 200;
    ev('pointerup', a.x + 50, a.y);
    check('a pointer move costs under 1 ms', ms < 1, ms);
    await sleep(60);
    check('and the whole drag is one command', sent.length - n === 1, sent.length - n);
  }
}
