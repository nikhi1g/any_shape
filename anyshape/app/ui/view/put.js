// Putting a shape down: after a click on its tile, or while its tile is dragged, the shape shows where
// it would stand and follows the pointer; a click (or the drop) leaves it there, Esc lets it go. It
// stays, fainter, until the part itself is drawn.
import { primitiveGeometry } from './viewport.js';
import { resting } from './sizing.js';
import { failure } from '../core/api.js';

const DEG = Math.PI / 180;

export function mount(el, ctx) {
  const vp = ctx.viewport, { store } = ctx;
  if (!vp?.addTool || !vp.landing) return () => {};
  const { THREE, scene } = vp.three;
  const mat = new THREE.MeshBasicMaterial({ color: '#539bf5', transparent: true, opacity: 0.45, depthWrite: false });
  let ghost = null, item = null, press = false, landing = 0;

  function show(of) {
    if (of === item && ghost) return;
    hide();
    item = of;
    if (!of?.op) return;
    const p = { op: of.op, ...resting(of.op, of.params) };
    const g = primitiveGeometry(p) || new THREE.BoxGeometry(p.size * 0.7, p.size * 0.8, p.h).translate(0, 0, p.h / 2); // a letter
    if (p.pos) g.translate(...p.pos);
    ghost = new THREE.Mesh(g, mat);
    ghost.visible = false;
    scene.add(ghost);
  }
  function hide() {
    if (ghost) { scene.remove(ghost); ghost.geometry.dispose(); }
    ghost = item = null;
    vp.invalidate();
  }
  function follow(e) {
    const at = ghost && vp.landing(e);
    if (!ghost) return;
    ghost.visible = !!at;
    if (at) {
      ghost.position.set(...at.point);
      ghost.rotation.set(...at.rot.map((a) => a * DEG), 'XYZ');
    }
    vp.invalidate();
  }
  /** Leave `of` at the pointer: the part, or the reason there is none. */
  async function land(of, e) {
    show(of);
    follow(e);
    mat.opacity = 0.25;
    const mine = ++landing;
    const r = await vp.drop(of, e);
    if (r?.failed) ctx.toast(failure(r.result));
    else if (!r) ctx.toast('Point at the plane or at a part, then click.', 'warn');
    else await ctx.refresh?.();
    if (mine !== landing) return;
    mat.opacity = 0.45;
    if (store.get('tool') !== 'put') hide();
  }

  const off = vp.addTool({
    down() { return store.get('tool') === 'put' && !!item && (press = true); },
    move: follow,
    up(e) {
      if (!press) return;
      press = false;
      const of = item;
      store.set('tool', 'select');
      land(of, e);
    },
    cancel() { press = false; },
    hover(e) {
      if (store.get('tool') !== 'put') return false;
      follow(e);
      return true;
    },
  });
  const offs = [
    store.on('tool', (t) => { if (t !== 'put' && !press) hide(); document.body.dataset.put = t === 'put' ? item?.op || '' : ''; }),
  ];
  const over = (e) => ctx.dragged && (show(ctx.dragged), follow(e));
  const leave = (e) => { if (ctx.dragged && !el.contains(e.relatedTarget)) hide(); };
  el.addEventListener('dragover', over);
  el.addEventListener('dragleave', leave);
  /** Take `of` in hand: the next click in the view puts it down. The same tile again lets it go. */
  ctx.put = (of) => {
    const same = store.get('tool') === 'put' && item?.op === of.op;
    store.set('tool', 'select');
    if (same) return;
    show(of);
    store.set('tool', 'put');
  };
  ctx.land = land;
  return () => (off(), offs.forEach((f) => f()), hide(), mat.dispose(), el.removeEventListener('dragover', over), el.removeEventListener('dragleave', leave));
}
