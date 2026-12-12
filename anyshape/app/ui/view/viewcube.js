// The view cube in the view's top left: a click on a face, edge or corner looks from there, a drag on
// it orbits. Under it: home, fit, nearer, farther, and perspective or flat. The cube is six plain
// elements turned by the camera's own rotation, so it costs no second drawing surface.
import { h } from '../core/dom.js';
import { icon } from '../shell/icons.js';
import { act, atOnce, command } from '../shell/commands.js';

const SIDE = 56; // px, so an edge is 14 to hit; a cube seen corner on is sqrt(3) wider, so the box is 98
const BOX = 98;
// face -> its normal, and the directions its own right and up have in the design (front looks along +Y)
const FACES = {
  front: [[0, -1, 0], [1, 0, 0], [0, 0, 1]], back: [[0, 1, 0], [-1, 0, 0], [0, 0, 1]],
  right: [[1, 0, 0], [0, 1, 0], [0, 0, 1]], left: [[-1, 0, 0], [0, -1, 0], [0, 0, 1]],
  top: [[0, 0, 1], [1, 0, 0], [0, 1, 0]], bottom: [[0, 0, -1], [1, 0, 0], [0, -1, 0]],
};
const named = (id) => `${command(id).label} (${command(id).key})`;
const cap = (s) => s[0].toUpperCase() + s.slice(1);

/** A view by name: the camera turns at once, then the verb is sent so the log shows it; a window that
 * lost the application still turns. */
function viewTo(ctx, view) {
  return atOnce(ctx, { op: 'camera', view }, () => ctx.viewport.camera(view), ['view', 'camera', view]);
}

/** The view a direction names: [1, -1, 1] -> top-front-right. */
export function viewName([x, y, z]) {
  return [z && (z > 0 ? 'top' : 'bottom'), y && (y > 0 ? 'back' : 'front'), x && (x > 0 ? 'right' : 'left')].filter(Boolean).join('-');
}

export function mount(el, ctx) {
  const vp = ctx.viewport;
  let dragged = false;

  const faces = Object.entries(FACES).map(([name, [n, r, u]]) => {
    const cells = [1, 0, -1].flatMap((j) => [-1, 0, 1].map((i) => {
      const view = viewName([0, 1, 2].map((k) => n[k] + i * r[k] + j * u[k]));
      const face = view === name;
      return h('button', { class: ['vc-cell', face && 'mid'], 'data-view': view, tabindex: face ? null : '-1',
        title: command(view) ? named(view) : `${cap(view.replaceAll('-', ' '))} view` }, face ? cap(name) : null);
    }));
    return { n, r, u, el: h('div', { class: 'vc-face' }, cells) };
  });
  const cube = h('div', { class: 'vc-cube', 'aria-label': 'View cube', role: 'group' }, faces.map((f) => f.el));
  const hot = (view) => {
    for (const c of cube.querySelectorAll('.vc-cell')) c.classList.toggle('hot', c.dataset.view === view);
  };
  cube.addEventListener('pointerover', (e) => hot(e.target.dataset?.view));
  cube.addEventListener('pointerleave', () => hot(null));
  cube.addEventListener('click', (e) => {
    const view = e.target.closest('[data-view]')?.dataset.view;
    if (view && !dragged) viewTo(ctx, view);
  });
  cube.addEventListener('pointerdown', (e) => {
    if (e.button) return;
    dragged = false;
    let [x, y] = [e.clientX, e.clientY];
    const move = (m) => {
      const dx = m.clientX - x;
      const dy = m.clientY - y;
      if (!dragged && Math.hypot(dx, dy) < 4) return;
      dragged = true;
      [x, y] = [m.clientX, m.clientY];
      orbit(dx / (BOX / 2), dy / (BOX / 2));
    };
    const up = () => {
      removeEventListener('pointermove', move);
      removeEventListener('pointerup', up);
      removeEventListener('pointercancel', up);
    };
    addEventListener('pointermove', move);
    addEventListener('pointerup', up);
    addEventListener('pointercancel', up);
  });

  // the cube's surface follows the pointer: half its box is one radian
  function orbit(a, b) {
    const { THREE, camera, controls } = vp.three;
    const s = new THREE.Spherical();
    const off = camera.position.clone().sub(controls.target);
    const up = new THREE.Quaternion().setFromUnitVectors(camera.up, new THREE.Vector3(0, 1, 0));
    s.setFromVector3(off.applyQuaternion(up));
    s.theta -= a;
    s.phi -= b;
    s.makeSafe();
    camera.position.copy(off.setFromSpherical(s).applyQuaternion(up.invert())).add(controls.target);
    controls.update();
    vp.invalidate();
  }

  const button = (name, label, onclick) => h('button', { class: 'ghost ib', title: label, 'aria-label': label, 'data-act': name, onclick }, icon(name));
  const flat = () => vp.stats().camera === 'ortho';
  const lens = button('lens', '', () => viewTo(ctx, flat() ? 'persp' : 'ortho').then(paint));
  const box = h('div', { class: 'viewctl vc', role: 'toolbar', 'aria-label': 'Views' }, cube,
    button('home', `Home view (${command('iso').key})`, () => act(ctx, 'iso')),
    button('fit', named('fit'), () => act(ctx, 'fit')),
    button('nearer', 'Zoom in', () => atOnce(ctx, { op: 'zoom', k: 1.25 }, () => vp.zoomBy(1.25), ['view', 'zoom', 'in'])),
    button('farther', 'Zoom out', () => atOnce(ctx, { op: 'zoom', k: 0.8 }, () => vp.zoomBy(0.8), ['view', 'zoom', 'out'])),
    lens);

  let last = '';
  function paint() {
    const e = vp.three.camera.matrixWorldInverse.elements;
    const key = `${flat()}${e[0].toFixed(4)},${e[1].toFixed(4)},${e[4].toFixed(4)},${e[5].toFixed(4)},${e[6].toFixed(4)}`;
    if (key === last) return;
    last = key;
    // the design's direction v on the screen, in CSS axes (y down)
    const css = (v, k) => [0, 1, 2].map((i) => (i === 1 ? -k : k) * (e[i] * v[0] + e[4 + i] * v[1] + e[8 + i] * v[2]));
    for (const f of faces) {
      const [x, y, z, t] = [css(f.r, 1), css(f.u, -1), css(f.n, 1), css(f.n, SIDE / 2)];
      f.el.style.transform = `matrix3d(${[...x, 0, ...y, 0, ...z, 0, ...t, 1].map((c) => +c.toFixed(5)).join(',')})`;
    }
    const label = flat() ? 'Perspective (P)' : 'Flat view (P)';
    if (lens.title !== label) {
      lens.title = label;
      lens.setAttribute('aria-label', label);
      lens.replaceChildren(icon(flat() ? 'persp' : 'flat'));
    }
  }
  el.append(box);
  const off = vp.onFrame(paint);
  paint();
  return () => (off(), box.remove());
}
