// The 3D viewport of the window (docs/design.md section 11): createViewport(el, {store, api}) -> viewport.
// Renders only when something changed, shares one geometry per shape_key, frees what leaves the scene.
import * as THREE from '../vendor/three/three.module.js';
import { OrbitControls } from '../vendor/three/controls/OrbitControls.js';
import { parseASM1, groupBy } from './asm1.js';
import { createHands } from './hands.js';
import { createInput } from './input.js';
import { createMates } from './mates.js';
import { resting } from './sizing.js';
import { freeName, together } from '../shell/commands.js';
import { len, shown } from '../core/dom.js';

const V3 = THREE.Vector3;
const M4 = THREE.Matrix4;
const DEG = 180 / Math.PI;

// GitHub Dark Dimmed (Primer primitives).
export const THEME = {
  bg: '#22272e', inset: '#1c2128', overlay: '#2d333b', border: '#444c56', borderMuted: '#373e47',
  fg: '#adbac7', muted: '#768390', accent: '#539bf5', success: '#57ab5a', attention: '#c69026',
  danger: '#e5534b', done: '#986ee2',
};
if (globalThis.document?.documentElement.dataset.theme === 'light') Object.assign(THEME, { // the window's setting, read once
  bg: '#ffffff', inset: '#3d444d', overlay: '#e6eaef', border: '#d1d9e0', borderMuted: '#d1d9e0',
  fg: '#1f2328', muted: '#59636e', accent: '#0969da', success: '#1a7f37', attention: '#9a6700', danger: '#d1242f', done: '#8250df',
});
const KIND_COLOR = { made: '#909dab', bought: '#b49a6a', reference: '#57ab5a' };
// The cut face of a section: its part's colour, darkened so the cut reads apart from the skin.
const CAP_SHADE = 0.7;
// Direction from the target to the camera. Front looks along +Y, top down -Z, right along -X.
const VIEWS = {
  front: [0, -1, 0], back: [0, 1, 0], right: [1, 0, 0], left: [-1, 0, 0],
  top: [0, -1e-4, 1], bottom: [0, -1e-4, -1], iso: [1, -1, 1],
};
const PRIMITIVES = new Set(['box', 'cylinder', 'sphere', 'cone', 'wedge', 'prism', 'torus', 'text']);
const HALF = 500; // orthographic half-height in mm at zoom 1

export function createViewport(el, { store, api } = {}) {
  if (!store || !api) throw new Error('createViewport(el, {store, api}): both are required');
  if (getComputedStyle(el).position === 'static') el.style.position = 'relative';

  // -- renderer and the label layer ------------------------------------------------------------
  const renderer = new THREE.WebGLRenderer({ antialias: true, stencil: true, powerPreference: 'high-performance' });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.localClippingEnabled = true;
  renderer.autoClear = false;
  renderer.setClearColor(THEME.bg, 1);
  const canvas = renderer.domElement;
  canvas.tabIndex = 0;
  canvas.style.cssText = 'display:block;width:100%;height:100%;outline:none;touch-action:none';
  el.appendChild(canvas);
  const layer = document.createElement('div');
  layer.style.cssText = 'position:absolute;inset:0;pointer-events:none;overflow:hidden;' +
    `font:12px ui-monospace,SFMono-Regular,Menlo,monospace;color:${THEME.fg}`;
  el.appendChild(layer);

  // -- scene -----------------------------------------------------------------------------------
  const scene = new THREE.Scene();
  const model = new THREE.Group();
  const marks = new THREE.Group();
  const work = new THREE.Group(); // the workplane: the grid lives in it
  work.matrixAutoUpdate = false;
  scene.add(work, model, marks);

  const hemi = new THREE.HemisphereLight(0xffffff, 0x2d333b, 1.3);
  hemi.position.set(0, 0, 1);
  const rig = new THREE.Group(); // follows the camera: light over the viewer's shoulder
  const key = new THREE.DirectionalLight(0xffffff, 2.2);
  key.position.set(-1, 1.4, 0.5);
  key.target.position.set(0, 0, -2);
  const fill = new THREE.DirectionalLight(0xffffff, 0.5);
  fill.position.set(1.2, -0.6, 0.3);
  fill.target.position.set(0, 0, -2);
  rig.add(key, key.target, fill, fill.target);
  scene.add(hemi, rig);

  // -- cameras and controls --------------------------------------------------------------------
  const persp = new THREE.PerspectiveCamera(30, 1, 1, 1e5);
  const ortho = new THREE.OrthographicCamera(-HALF, HALF, HALF, -HALF, -1e5, 1e5);
  for (const c of [persp, ortho]) { c.up.set(0, 0, 1); c.position.set(300, -450, 300); }
  let cam = ortho;
  const controls = new OrbitControls(cam, canvas);
  controls.zoomToCursor = true;
  controls.zoomSpeed = 2; // 10 % a wheel notch; a two-finger sweep about halves or doubles the view
  controls.screenSpacePanning = true;
  // Right orbits, middle and Shift + right pan; who gets the left button is decided at each press: onDown.
  controls.mouseButtons = { LEFT: -1, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.ROTATE };
  controls.addEventListener('change', invalidate);

  // -- state -----------------------------------------------------------------------------------
  const items = new Map(); // leaf path -> {path, key, node, group, mesh, edges, world, mat, selected}
  const nodes = new Map(); // every path -> node of the last scene
  const geoms = new Map(); // shape_key -> {users, ready, faces, edges, data, faceIx, edgeIx}
  const mats = new Map(); // kind|colour|opacity -> {base, sel}
  const clipPlane = new THREE.Plane(new V3(-1, 0, 0), 0);
  const clipPlanes = []; // shared by every clipped material: [] or [clipPlane]
  const clipped = new Set(); // materials that follow the section
  let sectionState = null;
  let explodeK = 0;
  let exploded = null; // leaf path -> its explode offset at k = 1, rebuilt when the scene or a mesh changes
  let fitted = false;
  let loading = 0;
  let sceneRev = null;
  let frames = 0;
  let destroyed = false;
  let lastFrameMs = 0;
  let drawn = { calls: 0, triangles: 0 }; // the model pass of the last frame
  const offs = [];
  const tools = []; // what takes the left button before a click does: see addTool
  let hands = null; // the first of them: select, move, size, turn (view/hands.js)

  const edgeMat = clipMat(new THREE.LineBasicMaterial({ color: THEME.inset }));
  const holeLineMat = clipMat(new THREE.LineBasicMaterial({ color: THEME.muted })); // a part that is a hole: grey, see-through, its edges drawn
  const hoverFaceMat = clipMat(overlayMat(THEME.accent, 0.28));
  const selFaceMat = clipMat(overlayMat(THEME.accent, 0.55));
  const hoverEdgeMat = clipMat(new THREE.LineBasicMaterial({ color: THEME.accent, depthTest: false }));
  const selEdgeMat = clipMat(new THREE.LineBasicMaterial({ color: '#6cb6ff', depthTest: false }));
  // a selected part: its edges in the accent colour, and again over everything at low opacity, so it
  // shows through whatever stands in front of it
  const selLineMat = clipMat(new THREE.LineBasicMaterial({ color: THEME.accent }));
  const xrayMat = clipMat(new THREE.LineBasicMaterial({ color: THEME.accent, transparent: true, opacity: 0.45, depthTest: false, depthWrite: false }));
  // The section cap: each cut part counts its kept surfaces into the stencil (back +1, front -1), and a
  // plane on the cut draws where the count says the plane is inside material. It writes depth, so the
  // inside of a hole below the cut is hidden by the cap the way the solid would hide it.
  const stencilMat = (side, op) => clipMat(new THREE.MeshBasicMaterial({
    side, colorWrite: false, depthWrite: false, depthTest: false, stencilWrite: true, stencilFunc: THREE.AlwaysStencilFunc,
    stencilFail: op, stencilZFail: op, stencilZPass: op,
  }));
  const stencilMats = [stencilMat(THREE.BackSide, THREE.IncrementWrapStencilOp), stencilMat(THREE.FrontSide, THREE.DecrementWrapStencilOp)];
  // One cap per part colour, so a cut through an assembly reads part by part: each colour's counts draw,
  // then its cap, which zeroes the stencil it covers before the next colour counts.
  // ponytail: a cap is kept per colour ever seen (a design has a handful); past ~490 colours the orders
  // reach the parts' 0. Upgrade: reuse a cap slot when no part uses its colour.
  const capGeom = new THREE.PlaneGeometry(1e6, 1e6);
  const caps = new Map(); // part colour -> { mesh, order }
  function placeCap(mesh) {
    mesh.visible = clipPlanes.length > 0;
    if (mesh.visible) {
      mesh.position.copy(clipPlane.coplanarPoint(new V3()));
      mesh.quaternion.setFromUnitVectors(new V3(0, 0, 1), clipPlane.normal);
    }
  }
  function capFor(color) {
    let c = caps.get(color);
    if (!c) {
      const mesh = new THREE.Mesh(capGeom, new THREE.MeshBasicMaterial({
        color: new THREE.Color(color).multiplyScalar(CAP_SHADE), side: THREE.DoubleSide, stencilWrite: true, stencilRef: 0,
        stencilFunc: THREE.NotEqualStencilFunc,
        stencilFail: THREE.ReplaceStencilOp, stencilZFail: THREE.ReplaceStencilOp, stencilZPass: THREE.ReplaceStencilOp,
      }));
      c = { mesh, order: -1000 + 2 * caps.size }; // its counts, then the cap, all before the parts (0)
      mesh.renderOrder = c.order + 1;
      mesh.userData.cap = true;
      placeCap(mesh);
      scene.add(mesh);
      caps.set(color, c);
    }
    return c;
  }
  const holeMat = clipMat(new THREE.MeshBasicMaterial({ color: THEME.danger, transparent: true, opacity: 0.22, depthWrite: false }));

  function overlayMat(color, opacity) {
    return new THREE.MeshBasicMaterial({
      color, transparent: true, opacity, depthWrite: false,
      polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -4,
    });
  }
  function clipMat(m) { clipped.add(m); applyClip(m); return m; }
  function applyClip(m) {
    m.clippingPlanes = clipPlanes.length ? clipPlanes : null;
    if (m.userData.capped) m.side = clipPlanes.length ? THREE.DoubleSide : THREE.FrontSide;
    m.needsUpdate = true;
  }

  // A part material whose back faces, seen only through a section cut, draw as a flat cap.
  function partMat(color, opacity, emissive) {
    const m = new THREE.MeshPhongMaterial({
      color, specular: 0x1c2128, shininess: 24, transparent: opacity < 1, opacity, depthWrite: opacity >= 1,
      polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1,
    });
    if (emissive) m.emissive.set(emissive);
    m.userData.capped = opacity >= 1; // a see-through real-world object is cut open, never capped
    m.onBeforeCompile = (sh) => {
      sh.fragmentShader = sh.fragmentShader.replace('#include <dithering_fragment>',
        `#include <dithering_fragment>\n\tif (!gl_FrontFacing) gl_FragColor = linearToOutputTexel(vec4(diffuse * ${CAP_SHADE.toFixed(2)}, 1.0));`);
    };
    m.customProgramCacheKey = () => 'anyshape-cap';
    return clipMat(m);
  }
  const seeThrough = (path) => [...(store.get('glass') || [])].some((p) => under(path, p)); // the key T
  function partColor(n) { if (n.hole) return THEME.muted; return (n.meta && (n.meta.color || n.meta.tint)) || KIND_COLOR[n.kind] || KIND_COLOR.made; }
  function matFor(n) {
    const color = partColor(n);
    // A reference with a colour of its own stays nearly solid: at 0.35 a white object reads as grey.
    const opacity = n.hole || seeThrough(n.path) ? 0.35 : n.kind === 'reference' ? (n.meta && n.meta.color ? 0.85 : 0.35) : 1;
    const bad = [...stale].some((p) => under(n.path, p));
    const k = `${n.kind}|${color}|${opacity}|${bad}`;
    let m = mats.get(k);
    if (!m) {
      m = { base: partMat(color, opacity, bad ? '#5c201d' : null), sel: partMat(color, opacity, '#28548c'), users: 0 };
      mats.set(k, m);
    }
    return m;
  }
  // Nodes whose build did not take the last edit (an error from evaluation at or above them) are drawn
  // tinted red: what is shown there is not what was asked for.
  let stale = new Set();
  const STALE = /^(build|params|swap|pose|place|add|direct)\./;
  function pruneMats() {
    const used = new Set([...items.values()].map((it) => it.mat));
    for (const [k, m] of mats) {
      if (used.has(m)) continue;
      for (const x of [m.base, m.sel]) { clipped.delete(x); x.dispose(); }
      mats.delete(k);
    }
  }

  // -- geometry shared per shape_key -----------------------------------------------------------
  function useGeom(k) {
    let g = geoms.get(k);
    if (!g) {
      g = { key: k, users: 0, ready: false, dead: false };
      geoms.set(k, g);
      loading++;
      loadGeom(g).finally(() => {
        if (--loading) return;
        updateGrid(); // the grid spans what has loaded, not the empty scene it started from
        if (!fitted && items.size) overview(viewDir(), 0);
        showWanted();
      });
    }
    g.users++;
    return g;
  }
  function dropGeom(k) {
    const g = geoms.get(k);
    if (!g || --g.users > 0) return;
    geoms.delete(k);
    g.dead = true;
    if (g.faces) { g.faces.dispose(); g.edges.dispose(); }
  }
  async function loadGeom(g) {
    try {
      let buf = await api.mesh(g.key);
      if (buf && typeof buf.arrayBuffer === 'function') buf = await buf.arrayBuffer();
      if (g.dead) return;
      const d = parseASM1(buf);
      const faces = new THREE.BufferGeometry();
      faces.setAttribute('position', new THREE.BufferAttribute(d.positions, 3));
      faces.setAttribute('normal', new THREE.BufferAttribute(d.normals, 3));
      faces.setIndex(new THREE.BufferAttribute(d.index, 1));
      const bb = d.header.bbox;
      if (bb && bb.length === 6) faces.boundingBox = new THREE.Box3(new V3(bb[0], bb[1], bb[2]), new V3(bb[3], bb[4], bb[5]));
      else faces.computeBoundingBox();
      faces.boundingSphere = faces.boundingBox.getBoundingSphere(new THREE.Sphere());
      const edges = new THREE.BufferGeometry();
      edges.setAttribute('position', new THREE.BufferAttribute(d.segments, 3));
      edges.boundingSphere = faces.boundingSphere.clone();
      edges.boundingSphere.radius *= 1.01;
      Object.assign(g, { faces, edges, data: d, ready: true });
      for (const it of items.values()) if (it.key === g.key) { attach(it, g); settle(it); }
      cutDirty = true;
      if (explodeK) { exploded = null; placeAll(); } // the new part has a centre now
      for (const t of tools) t.onMesh?.();
      invalidate();
    } catch (e) {
      g.error = String(e && e.message || e);
      for (const it of items.values()) if (it.key === g.key && it.pend) { // no successor: the old shape is not shown as the new one
        if (it.mesh) it.group.remove(it.mesh, it.edges, ...[it.xray, ...(it.stencil || [])].filter(Boolean));
        it.mesh = it.edges = it.xray = it.stencil = null;
        settle(it);
      }
      console.warn(`viewport: mesh ${g.key}: ${g.error}`);
    }
  }
  function faceGeometry(g, f) { return facesGeometry(g, [f]); } // the triangles of one B-rep face, unindexed: a highlight
  /** The triangles of several B-rep faces in one unindexed geometry; null when none of `ids` is a face. */
  function facesGeometry(g, ids) {
    g.faceIx = g.faceIx || groupBy(g.data.triFace, g.data.header.faces);
    const { start, order } = g.faceIx;
    const fs = ids.filter((f) => Number.isInteger(f) && f >= 0 && f + 1 < start.length);
    if (!fs.length) return null;
    const P = g.data.positions, I = g.data.index;
    const out = new Float32Array(fs.reduce((n, f) => n + start[f + 1] - start[f], 0) * 9);
    let o = 0;
    for (const f of fs) for (let i = start[f]; i < start[f + 1]; i++) {
      const t = order[i];
      for (let k = 0; k < 3; k++) { const v = I[t * 3 + k] * 3; out[o++] = P[v]; out[o++] = P[v + 1]; out[o++] = P[v + 2]; }
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(out, 3));
    return geo;
  }
  function edgeGeometry(g, e) { // the segments of one B-rep edge
    g.edgeIx = g.edgeIx || groupBy(g.data.segEdge, g.data.header.edges);
    const { start, order } = g.edgeIx;
    if (e < 0 || e + 1 >= start.length) return null;
    const S6 = g.data.segments;
    const out = new Float32Array((start[e + 1] - start[e]) * 6);
    let o = 0;
    for (let i = start[e]; i < start[e + 1]; i++) { const s = order[i] * 6; for (let k = 0; k < 6; k++) out[o++] = S6[s + k]; }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(out, 3));
    return geo;
  }

  // -- scene sync ------------------------------------------------------------------------------
  function walk(n, fn) { fn(n); for (const c of n.children || []) walk(c, fn); }
  function matrixOf(world) { return world && world.length === 16 ? new M4().set(...world) : new M4(); }

  function setScene(s) {
    if (!s || !s.root) return;
    sceneRev = s.rev;
    stale = new Set((s.findings || []).filter((f) => f && f.severity === 'error' && f.path && STALE.test(f.code || '')).map((f) => f.path));
    nodes.clear();
    const seen = new Set();
    walk(s.root, (n) => {
      nodes.set(n.path, n);
      if (n.kind !== 'assembly' && n.shape_key) { seen.add(n.path); upsert(n); }
    });
    for (const [p, it] of items) if (!seen.has(p)) removeItem(it);
    pruneMats();
    exploded = null;
    placeAll();
    applyHidden();
    paintSelection();
    paintFinding();
    updateGrid();
    if (!fitted && !items.size && !loading) { onGround(0); wanted = ''; } // an empty project opens on its ground plane
    for (const t of tools) t.onScene?.();
    showWanted();
    invalidate();
  }
  function upsert(n) {
    let it = items.get(n.path);
    if (!it) {
      it = { path: n.path, key: null, node: n, group: new THREE.Group(), mesh: null, edges: null, world: new M4(), mat: null, selected: false };
      it.group.matrixAutoUpdate = false;
      it.group.userData.path = n.path;
      items.set(n.path, it);
      model.add(it.group);
    }
    it.node = n;
    it.world = matrixOf(n.world);
    it.mat = matFor(n);
    if (it.key !== n.shape_key) {
      for (const k of ['hover', 'sel']) if (hl[k] && hl[k].it === it) clearMark(k); // old geometry
      const sel = store.get('selection') || {}, was = geoms.get(it.key);
      if ((sel.paths || []).length === 1 && sel.paths[0] === it.path && (sel.face != null || sel.edge != null) && was && was.ready) {
        it.remap = { face: sel.face, edge: sel.edge, sig: sel.face != null ? faceSigs(was)[sel.face] : null };
      }
      const old = it.key;
      it.key = n.shape_key;
      const g = useGeom(it.key);
      if (it.pend) dropGeom(old); // asked for and never drawn
      it.pend = true; // what is drawn (`shown`) stays until its successor's mesh is in: a rebuilt part never blinks
      if (g.ready) { attach(it, g); settle(it); }
    } else paintItem(it);
    paintHoles(it);
  }
  function settle(it) { // the mesh of `key` is drawn: the one it replaces is let go
    if (!it.pend) return;
    it.pend = false;
    if (it.shown) dropGeom(it.shown);
    it.shown = it.key;
  }
  // The hole ops of a hand-built shape (node.meta.ops), drawn translucent where they cut.
  function paintHoles(it) {
    for (const m of it.holes || []) { it.group.remove(m); m.geometry.dispose(); }
    it.holes = [];
    const ops = it.node.meta && it.node.meta.ops;
    if (!Array.isArray(ops)) return;
    const g = geoms.get(it.key);
    for (const op of ops) {
      const geo = op && op.hole ? primitiveGeometry(op) : null;
      if (!geo) continue;
      const m = new THREE.Mesh(geo, holeMat);
      m.matrixAutoUpdate = false;
      m.matrix.copy(trs(op.pos, op.rot));
      if (g && g.ready && turnedIn(g, geo, m.matrix)) m.matrix.multiply(new M4().makeScale(1, 1, -1));
      m.userData.op = op.id;
      m.renderOrder = 1;
      it.group.add(m);
      it.holes.push(m);
    }
  }
  /**
   * Whether a cutter standing on its own base was built turned into the face under it, as direct does
   * for a hole dropped on a face from outside (docs/design.md 9): beside the cutter, half way up, there
   * is no material, and half way down the mirror image there is. Read from the built mesh, so the
   * ghost is drawn where the cut is.
   */
  const _probe = new THREE.Raycaster(), _probeDir = new V3(0.0123, 0.0071, 1).normalize();
  let probeMesh = null;
  function inside(g, p) { // ray parity against the part's own mesh
    probeMesh = probeMesh || new THREE.Mesh(undefined, new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));
    probeMesh.geometry = g.faces;
    _probe.set(p, _probeDir);
    const n = _probe.intersectObject(probeMesh, false).length;
    probeMesh.geometry = undefined;
    return n % 2 === 1;
  }
  function turnedIn(g, cutter, T) {
    cutter.computeBoundingBox();
    const b = cutter.boundingBox, h = b.max.z - b.min.z, e = Math.max(1e-3, 1e-4 * h);
    if (b.min.z < -1e-9 || h <= 0) return false; // only cutters that stand on their base
    const at = (x, z) => new V3(x, (b.min.y + b.max.y) / 2, z).applyMatrix4(T);
    const sides = [b.max.x + e, b.min.x - e];
    return sides.every((x) => !inside(g, at(x, h / 2))) && sides.some((x) => inside(g, at(x, -h / 2)));
  }
  function attach(it, g) {
    if (g.key !== it.key) return;
    if (!it.mesh) {
      it.mesh = new THREE.Mesh(g.faces, it.mat.base);
      it.edges = new THREE.LineSegments(g.edges, edgeMat);
      it.mesh.userData.item = it.edges.userData.item = it;
      it.group.add(it.mesh, it.edges);
    } else { it.mesh.geometry = g.faces; it.edges.geometry = g.edges; }
    if (it.remap) remapSelection(it, g);
    paintItem(it);
    paintHoles(it); // with the mesh known, a cutter turned into a face is drawn there
    if (((store.get('selection') || {}).paths || []).includes(it.path)) paintSelection();
    if ((store.get('finding') || {}).path === it.path) paintFinding();
  }
  /** Per B-rep face: area, area-weighted unit normal and centroid, from the triangles. */
  function faceSigs(g) {
    if (g.sigs) return g.sigs;
    const P = g.data.positions, I = g.data.index, F = g.data.triFace, out = [];
    for (let f = 0; f < g.data.header.faces; f++) out.push({ area: 0, n: new V3(), c: new V3() });
    const a = new V3(), b = new V3(), c = new V3(), x = new V3();
    for (let t = 0; t < F.length; t++) {
      a.fromArray(P, I[t * 3] * 3); b.fromArray(P, I[t * 3 + 1] * 3); c.fromArray(P, I[t * 3 + 2] * 3);
      x.subVectors(b, a).cross(c.clone().sub(a));
      const s = out[F[t]], ar = x.length() / 2;
      if (!s) continue;
      s.area += ar; s.n.add(x); s.c.addScaledVector(a.add(b).add(c), ar / 3);
    }
    for (const s of out) { if (s.area > 0) s.c.divideScalar(s.area); s.n.normalize(); }
    return (g.sigs = out);
  }
  /**
   * A selected face whose part was rebuilt (a fillet, a new size) follows to the face of the new mesh
   * that points the same way and sits nearest, of a like area; an edge, or a face with no match, falls
   * back to the whole part.
   */
  function remapSelection(it, g) {
    const r = it.remap, sel = store.get('selection') || {};
    it.remap = null;
    if ((sel.paths || [])[0] !== it.path || sel.face !== r.face || sel.edge !== r.edge) return; // moved on since
    let face = null;
    if (r.sig) {
      let best = Infinity;
      const size = Math.sqrt(r.sig.area) + 1e-9;
      faceSigs(g).forEach((s, i) => {
        if (!(s.area > 0) || s.n.dot(r.sig.n) < Math.cos(10 / DEG)) return;
        const score = s.c.distanceTo(r.sig.c) / size + Math.abs(Math.log(s.area / r.sig.area));
        if (score < best) { best = score; face = i; }
      });
      if (best > 2) face = null;
    }
    store.set('selection', { ...sel, face, edge: null });
  }
  function paintItem(it) {
    if (!it.mesh) return;
    it.mesh.material = it.selected ? it.mat.sel : it.mat.base;
    it.edges.material = it.selected ? selLineMat : it.node.hole ? holeLineMat : edgeMat;
    if (it.selected && !it.xray) {
      it.xray = new THREE.LineSegments(it.edges.geometry, xrayMat);
      it.xray.renderOrder = 5;
      it.group.add(it.xray);
    } else if (!it.selected && it.xray) { it.group.remove(it.xray); it.xray = null; }
    if (it.xray) it.xray.geometry = it.edges.geometry; // shared with the edges: freed with its shape_key
    const counted = clipPlanes.length > 0 && it.node.kind !== 'reference'; // a real-world object is not capped
    if (counted && !it.stencil) {
      it.stencil = stencilMats.map((m) => { const x = new THREE.Mesh(it.mesh.geometry, m); it.group.add(x); return x; });
    } else if (!counted && it.stencil) { it.group.remove(...it.stencil); it.stencil = null; }
    if (it.stencil) {
      const order = capFor(partColor(it.node)).order;
      for (const x of it.stencil) { x.geometry = it.mesh.geometry; x.renderOrder = order; }
    }
  }
  function removeItem(it) {
    for (const m of it.holes || []) m.geometry.dispose();
    for (const k of ['hover', 'sel']) if (hl[k] && hl[k].it === it) clearMark(k);
    if (fmark && fmark.it === it) clearFinding();
    model.remove(it.group);
    if (it.key) dropGeom(it.key);
    if (it.pend && it.shown) dropGeom(it.shown);
    items.delete(it.path);
  }

  // -- placement: world matrix, explode, what the hands hold --------------------------------------------
  const _box = new THREE.Box3();
  function itemBox(it, out = new THREE.Box3()) {
    const g = geoms.get(it.key);
    if (!g || !g.ready) return out.makeEmpty();
    return out.copy(g.faces.boundingBox).applyMatrix4(it.group.matrix);
  }
  /**
   * Explode by assembly: each child moves away from its assembly's centre by the distance between the
   * two centres, and every level down moves half as far as the one above, so a sub-assembly leaves as a
   * group and then opens up. Only what is shown counts, and levels with one child shown do not: isolate
   * an assembly and it opens fully. Offsets are for k = 1.
   */
  function explodeOffsets() {
    const box = new Map(), kids = new Map(), chains = new Map(), h = hiddenSet();
    for (const it of items.values()) {
      const g = geoms.get(it.key);
      if (!g || !g.ready || isHidden(it.path, h)) continue;
      const b = _box.copy(g.faces.boundingBox).applyMatrix4(it.world);
      const parts = it.path.split('/'), chain = [''];
      for (let i = 1; i <= parts.length; i++) chain.push(parts.slice(0, i).join('/'));
      if (it.path === '') chain.pop();
      chains.set(it, chain);
      for (let i = 0; i < chain.length; i++) {
        if (!box.has(chain[i])) box.set(chain[i], new THREE.Box3());
        box.get(chain[i]).union(b);
        if (i) { if (!kids.has(chain[i - 1])) kids.set(chain[i - 1], new Set()); kids.get(chain[i - 1]).add(chain[i]); }
      }
    }
    const out = new Map(), c0 = new V3(), c1 = new V3();
    for (const [it, chain] of chains) {
      const off = new V3();
      let w = 1;
      for (let i = 1; i < chain.length; i++) {
        if (kids.get(chain[i - 1]).size < 2) continue;
        box.get(chain[i]).getCenter(c1);
        box.get(chain[i - 1]).getCenter(c0);
        off.addScaledVector(c1.sub(c0), w);
        w /= 2;
      }
      out.set(it.path, off);
    }
    return out;
  }
  function placeAll() {
    cutDirty = true;
    if (explodeK && !exploded) exploded = explodeOffsets();
    for (const it of items.values()) {
      it.group.matrix.copy(rest(it));
      it.group.matrixWorldNeedsUpdate = true;
    }
    hands?.apply();
  }
  function rest(it) { // where a part is when nobody holds it
    const off = explodeK && exploded && exploded.get(it.path), M = it.world.clone();
    return off ? M.premultiply(new M4().makeTranslation(off.x * explodeK, off.y * explodeK, off.z * explodeK)) : M;
  }
  function explode(k) {
    const was = explodeK;
    explodeK = Math.max(0, Number(k) || 0);
    if (explodeK === was) return; // the verb's echo of what the slider did
    exploded = null;
    placeAll();
    fit();
  }

  // -- visibility ------------------------------------------------------------------------------
  function hiddenSet() { const h = store.get('hidden'); return h instanceof Set ? h : new Set(h || []); }
  function under(path, root) { return root === '' || path === root || path.startsWith(root + '/'); }
  function isHidden(path, h) {
    if (h.has(path)) return true;
    for (let p = path; p.includes('/');) { p = p.slice(0, p.lastIndexOf('/')); if (h.has(p)) return true; }
    return false;
  }
  function applyHidden() {
    cutDirty = true;
    const h = hiddenSet();
    for (const it of items.values()) it.group.visible = !isHidden(it.path, h);
    if (explodeK) { exploded = null; placeAll(); }
    invalidate();
  }
  function hide(paths = []) { const h = new Set(hiddenSet()); for (const p of paths) h.add(p); store.set('hidden', h); }
  function show(paths = []) {
    if (!paths.length) { store.set('hidden', new Set()); return; }
    const h = new Set(hiddenSet());
    for (const x of [...h]) if (paths.some((p) => under(x, p) || under(p, x))) h.delete(x);
    store.set('hidden', h);
  }
  function isolate(paths = []) { // and frame what is left, which is what the person wants to look at
    const h = new Set();
    if (paths.length) for (const p of items.keys()) if (!paths.some((q) => under(p, q))) h.add(p);
    store.set('hidden', h);
    if (paths.length) fit(paths);
  }

  // -- section ---------------------------------------------------------------------------------
  function section(axis, offset) {
    if (axis == null || offset == null || offset === '') {
      sectionState = null;
      clipPlanes.length = 0;
    } else {
      const a = String(axis).toLowerCase();
      const i = 'xyz'.indexOf(a.replace('-', ''));
      if (i < 0) throw new Error(`section: axis is x, y or z (or -x, -y, -z), not ${axis}`);
      const flip = a.startsWith('-');
      const n = new V3();
      n.setComponent(i, flip ? 1 : -1); // keep the side below offset (above it with -axis)
      clipPlane.normal.copy(n);
      // a hair toward the removed side: a face lying on the plane is kept whole (a cut on a box's top
      // leaves the box), and the cap stands clear of it in depth, never speckled
      const r = visibleBox().getBoundingSphere(new THREE.Sphere()).radius;
      clipPlane.constant = (flip ? -Number(offset) : Number(offset)) + Math.max(1e-3, 1e-5 * (Number.isFinite(r) ? r : 0));
      sectionState = { axis: a, offset: Number(offset) };
      if (!clipPlanes.length) clipPlanes.push(clipPlane);
    }
    for (const m of clipped) applyClip(m);
    for (const it of items.values()) paintItem(it);
    cutDirty = true;
    for (const c of caps.values()) placeCap(c.mesh);
    invalidate();
    return sectionState;
  }
  function isClipped(p) { return clipPlanes.length > 0 && clipPlane.distanceToPoint(p) < 0; }

  // -- grid, workplane, triad ------------------------------------------------------------------
  let grid = null, gridHalf = 0;
  const GROUND = 50; // mm: what stands within this of the origin gets the smallest grid
  function updateGrid() {
    const b = new THREE.Box3();
    for (const it of items.values()) b.union(_box.copy(geoms.get(it.key)?.faces?.boundingBox || _box.makeEmpty()).applyMatrix4(it.world));
    const r = b.isEmpty() ? GROUND : Math.max(Math.abs(b.min.x), Math.abs(b.max.x), Math.abs(b.min.y), Math.abs(b.max.y), GROUND);
    const step = 10 ** Math.floor(Math.log10(r / 10));
    const half = Math.ceil((r * 1.5) / (step * 10)) * step * 10;
    if (grid && half === gridHalf) return;
    if (grid) { work.remove(grid); grid.geometry.dispose(); grid.material.dispose(); }
    gridHalf = half;
    grid = makeGrid(half, step);
    grid.userData.step = step;
    work.add(grid);
  }
  function makeGrid(half, step) {
    const n = Math.round(half / step), pos = [], col = [];
    const minor = new THREE.Color(THEME.overlay), major = new THREE.Color(THEME.borderMuted);
    const xAxis = new THREE.Color(THEME.danger).multiplyScalar(0.55), yAxis = new THREE.Color(THEME.success).multiplyScalar(0.55);
    for (let i = -n; i <= n; i++) {
      const v = i * step;
      const cx = i === 0 ? yAxis : i % 10 === 0 ? major : minor; // line x = v runs along Y
      const cy = i === 0 ? xAxis : i % 10 === 0 ? major : minor; // line y = v runs along X
      pos.push(v, -half, 0, v, half, 0, -half, v, 0, half, v, 0);
      for (const c of [cx, cx, cy, cy]) col.push(c.r, c.g, c.b);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    geo.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
    const g = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ vertexColors: true, depthWrite: false }));
    g.renderOrder = -1;
    return g;
  }
  /** The workplane: 'XY' | 'XZ' | 'YZ' | {origin, x, normal}, or the store's {plane, offset} around one. */
  function workMatrix(w) {
    const m = new M4();
    const pl = w && typeof w === 'object' && 'plane' in w ? w.plane : w;
    if (pl && typeof pl === 'object' && pl.normal) {
      const z = new V3(...pl.normal).normalize();
      const x = new V3(...(pl.x || [1, 0, 0])).normalize();
      const y = new V3().crossVectors(z, x).normalize();
      x.crossVectors(y, z);
      m.makeBasis(x, y, z).setPosition(...(pl.origin || [0, 0, 0]));
    } else if (pl === 'XZ') m.makeBasis(new V3(1, 0, 0), new V3(0, 0, 1), new V3(0, -1, 0));
    else if (pl === 'YZ') m.makeBasis(new V3(0, 1, 0), new V3(0, 0, 1), new V3(1, 0, 0));
    const off = Number(w && typeof w === 'object' && w.offset) || 0;
    if (off) m.premultiply(new M4().makeTranslation(...new V3().setFromMatrixColumn(m, 2).multiplyScalar(off).toArray()));
    return m;
  }
  function setWorkplane(w) {
    work.matrix.copy(workMatrix(w));
    work.matrixWorldNeedsUpdate = true;
    invalidate();
  }
  const triad = makeTriad();
  function makeTriad() {
    const s = new THREE.Scene();
    const c = new THREE.OrthographicCamera(-1.6, 1.6, 1.6, -1.6, 0.1, 10);
    const axes = [[THEME.danger, 'X', [1, 0, 0]], [THEME.success, 'Y', [0, 1, 0]], [THEME.accent, 'Z', [0, 0, 1]]];
    for (const [color, label, d] of axes) {
      const geo = new THREE.BufferGeometry().setFromPoints([new V3(), new V3(...d)]);
      s.add(new THREE.Line(geo, new THREE.LineBasicMaterial({ color })));
      const cv = document.createElement('canvas');
      cv.width = cv.height = 64;
      const x = cv.getContext('2d');
      x.fillStyle = color; x.font = 'bold 44px -apple-system,system-ui,sans-serif';
      x.textAlign = 'center'; x.textBaseline = 'middle'; x.fillText(label, 32, 34);
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(cv), depthTest: false }));
      sp.position.set(...d).multiplyScalar(1.32);
      sp.scale.setScalar(0.62);
      s.add(sp);
    }
    return { scene: s, camera: c };
  }

  // -- rendering on demand ---------------------------------------------------------------------
  let raf = 0;
  function invalidate() { if (!raf && !destroyed) raf = requestAnimationFrame(frame); }
  function frame(now) {
    raf = 0;
    const again = tween ? stepTween(now) : false;
    render();
    if (again) invalidate();
  }
  const _sphere = new THREE.Sphere();
  function clipRange() {
    const b = new THREE.Box3();
    for (const it of items.values()) if (it.group.visible) b.union(itemBox(it, _box));
    if (grid) b.union(new THREE.Box3(new V3(-gridHalf, -gridHalf, 0), new V3(gridHalf, gridHalf, 0)).applyMatrix4(work.matrix));
    b.getBoundingSphere(_sphere);
    const R = Math.max(_sphere.radius, 1), d = cam.position.distanceTo(_sphere.center);
    if (cam === ortho) { ortho.near = d - 2 * R - 10; ortho.far = d + 2 * R + 10; }
    else { persp.far = d + 2 * R + 10; persp.near = Math.max(0.05, d - 2 * R, persp.far / 2e4); }
    cam.updateProjectionMatrix();
  }
  // Where the section plane meets each cut part, a line: parts whose caps touch stay told apart.
  const cutLines = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: THEME.inset }));
  cutLines.renderOrder = 3;
  cutLines.visible = false;
  marks.add(cutLines);
  let cutDirty = false;
  function paintCut() {
    cutDirty = false;
    cutLines.visible = clipPlanes.length > 0;
    if (!cutLines.visible) return;
    const n = clipPlane.normal, c = clipPlane.constant + 2e-3, out = []; // a hair nearer the viewer than the cap
    const a = new V3(), b = new V3(), d = new V3(), P = [a, b, d], dist = [0, 0, 0];
    for (const it of items.values()) {
      if (!it.mesh || it.pend || !it.group.visible || it.node.kind === 'reference') continue;
      const g = geoms.get(it.key), pos = g.data.positions, I = g.data.index, M = it.group.matrix;
      const box = itemBox(it, _box);
      if (box.isEmpty() || !box.intersectsPlane(new THREE.Plane(n, c))) continue;
      for (let t = 0; t < I.length; t += 3) {
        for (let k = 0; k < 3; k++) { P[k].fromArray(pos, I[t + k] * 3).applyMatrix4(M); dist[k] = n.dot(P[k]) + c; }
        for (let k = 0; k < 3; k++) {
          const i = k, j = (k + 1) % 3;
          if ((dist[i] < 0) !== (dist[j] < 0)) {
            const f = dist[i] / (dist[i] - dist[j]);
            out.push(P[i].x + f * (P[j].x - P[i].x), P[i].y + f * (P[j].y - P[i].y), P[i].z + f * (P[j].z - P[i].z));
          }
        }
        if (out.length % 6) out.length -= 3; // a vertex on the plane: no segment from this triangle
      }
    }
    cutLines.geometry.dispose();
    cutLines.geometry = new THREE.BufferGeometry();
    cutLines.geometry.setAttribute('position', new THREE.Float32BufferAttribute(out, 3));
  }
  function render() {
    const t0 = performance.now();
    if (cutDirty) paintCut();
    for (const t of tools) t.before?.();
    clipRange();
    rig.position.copy(cam.position);
    rig.quaternion.copy(cam.quaternion);
    renderer.setScissorTest(false);
    renderer.setViewport(0, 0, el.clientWidth, el.clientHeight);
    renderer.clear();
    renderer.render(scene, cam);
    drawn = { calls: renderer.info.render.calls, triangles: renderer.info.render.triangles };
    // axes triad, bottom left
    const s = 84;
    triad.camera.position.set(0, 0, 5).applyQuaternion(cam.quaternion);
    triad.camera.quaternion.copy(cam.quaternion);
    renderer.setViewport(6, 6, s, s);
    renderer.setScissor(6, 6, s, s);
    renderer.setScissorTest(true);
    renderer.clearDepth();
    renderer.render(triad.scene, triad.camera);
    renderer.setScissorTest(false);
    renderer.setViewport(0, 0, el.clientWidth, el.clientHeight);
    placeLabels();
    for (const t of tools) t.frame?.();
    for (const fn of [...drawnFns]) fn();
    frames++;
    lastFrameMs = performance.now() - t0;
  }
  function resize() {
    const w = Math.max(1, el.clientWidth), h = Math.max(1, el.clientHeight);
    renderer.setSize(w, h, false);
    persp.aspect = w / h;
    persp.updateProjectionMatrix();
    Object.assign(ortho, { left: -HALF * w / h, right: HALF * w / h, top: HALF, bottom: -HALF });
    ortho.updateProjectionMatrix();
    render();
  }
  const ro = new ResizeObserver(resize);
  ro.observe(el);

  // -- camera: fit, standard views, projection, smooth moves -----------------------------------
  let tween = null;
  /**
   * The corners of every visible part's own box (under `paths` when given), in the design frame. A
   * real-world object (a road, a trash cart) is context: it widens the frame by at most the size of
   * the design's own parts around them, so a long road never shrinks the car on it to a speck.
   */
  function visibleCorners(paths) {
    const out = [], refs = [], asked = paths && paths.length;
    for (const it of items.values()) {
      if (!it.group.visible) continue;
      if (asked && !paths.some((p) => under(it.path, p))) continue;
      const g = geoms.get(it.key);
      if (!g || !g.ready) continue;
      const b = g.faces.boundingBox, to = !asked && it.node.kind === 'reference' ? refs : out;
      for (let i = 0; i < 8; i++) to.push(new V3(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z).applyMatrix4(it.group.matrix));
    }
    if (!out.length) return refs;
    const box = new THREE.Box3().setFromPoints(out), grow = box.getSize(new V3());
    const room = grow.setScalar(Math.max(grow.x, grow.y, grow.z));
    box.min.sub(room); box.max.add(room);
    for (const p of refs) out.push(box.clampPoint(p, new V3()));
    return out;
  }
  function visibleBox(paths) { return new THREE.Box3().setFromPoints(visibleCorners(paths)); }
  /**
   * The camera that looks along -dir and fills the view with `pts`: their extent across the screen,
   * not their bounding sphere, so a flat or long design fills the frame instead of floating in it.
   */
  function framing(pts, dir, m = 1.1) {
    if (!pts.length) pts = [new V3(-100, -100, -100), new V3(100, 100, 100)];
    const box = new THREE.Box3().setFromPoints(pts), c = box.getCenter(new V3());
    const right = new V3().crossVectors(cam.up, dir);
    if (right.lengthSq() < 1e-12) right.set(1, 0, 0);
    right.normalize();
    const up = new V3().crossVectors(dir, right).normalize();
    let u0 = Infinity, u1 = -Infinity, v0 = Infinity, v1 = -Infinity, w1 = -Infinity;
    const d = new V3();
    for (const p of pts) {
      d.subVectors(p, c);
      const u = d.dot(right), v = d.dot(up), w = d.dot(dir);
      if (u < u0) u0 = u; if (u > u1) u1 = u; if (v < v0) v0 = v; if (v > v1) v1 = v; if (w > w1) w1 = w;
    }
    const target = c.clone().addScaledVector(right, (u0 + u1) / 2).addScaledVector(up, (v0 + v1) / 2);
    const hw = Math.max((u1 - u0) / 2, 0.5) * m, hh = Math.max((v1 - v0) / 2, 0.5) * m;
    const aspect = el.clientWidth / Math.max(1, el.clientHeight);
    const t = Math.tan((persp.fov * Math.PI) / 360);
    const R = box.getBoundingSphere(new THREE.Sphere()).radius;
    const dist = cam === persp ? Math.max(hh / t, hw / (t * aspect)) + Math.max(w1, 0) : Math.max(R, 1) * 4;
    const zoom = cam === ortho ? Math.min(HALF / hh, (HALF * aspect) / hw) : 1;
    return { pos: target.clone().addScaledVector(dir, dist), target, zoom };
  }
  /** Frame the whole ground plane and what stands on it: never tighter than the grid. */
  function onGround(ms) {
    const g = gridHalf, plane = [[-g, -g], [g, -g], [g, g], [-g, g]].map(([x, y]) => new V3(x, y, 0).applyMatrix4(work.matrix));
    const f = framing([...plane, ...visibleCorners()], viewDir(), 1);
    fitted = true;
    moveTo(f.pos, f.target, f.zoom, ms);
  }
  /**
   * The whole design from `dir` with room to work: the ground around it in sight and a margin, so a
   * small part stands on the plane instead of filling the window. Home, the view keys and the cube.
   */
  function overview(dir, ms) {
    const pts = visibleCorners(), b = new THREE.Box3().setFromPoints(pts);
    if (!pts.length) for (const x of [-gridHalf, gridHalf]) for (const y of [-gridHalf, gridHalf]) pts.push(new V3(x, y, 0).applyMatrix4(work.matrix));
    else {
      const s = b.getSize(new V3()), big = Math.max(s.x, s.y, s.z), r = Math.max(40, big / 4);
      const z = b.min.z > big + r ? b.min.z - r : Math.min(0, b.min.z); // what flies high keeps only the margin
      for (const x of [b.min.x - r, b.max.x + r]) for (const y of [b.min.y - r, b.max.y + r]) pts.push(new V3(x, y, z));
    }
    const f = framing(pts, dir, 1.2);
    fitted = fitted || items.size > 0;
    moveTo(f.pos, f.target, f.zoom, ms);
  }
  let wanted = null; // a part added by hand, or '' for the first content of an empty project: looked for when its mesh is in
  /** A part added by hand out of sight: say where it went. The camera is the person's: an edit never moves it. */
  function reveal(path) { wanted = path; showWanted(); }
  function showWanted() {
    if (wanted == null || loading || (wanted ? !items.has(wanted) : !items.size)) return;
    const path = wanted, pts = visibleCorners(path ? [path] : null), r = canvas.getBoundingClientRect();
    wanted = null;
    const out = pts.filter((p) => { const s = project(p.toArray()); return !(s.x >= r.left && s.x <= r.right && s.y >= r.top && s.y <= r.bottom); }).length;
    if (!path && out) onGround(); // an agent filled an empty project
    else if (path && out === pts.length && out) say(`${nodes.get(path)?.name || path} is outside the view. F shows it.`, 'info');
  }
  function viewDir() { return new V3().subVectors(cam.position, controls.target).normalize(); }
  function fit(paths, ms = 260) {
    const f = framing(visibleCorners(paths), viewDir());
    fitted = fitted || items.size > 0;
    moveTo(f.pos, f.target, f.zoom, ms);
  }
  /**
   * Frame one node with some room around it, from the side where the fewest other parts stand in
   * front of it: the current direction when nothing hides it, else the clearest of the standard and
   * iso directions (from above before below).
   */
  function focus(path) {
    if (path == null) return;
    store.set('selection', { paths: [path], face: null, edge: null, point: null, op: null });
    const pts = visibleCorners([path]);
    if (!pts.length) return; // nothing of it is drawn (hidden, or no shape yet): selected, the camera stays
    const f = framing(pts, clearestDir(pts, path), 1.6);
    fitted = true;
    moveTo(f.pos, f.target, f.zoom);
  }
  const DIRS = [[1, -1, 1], [-1, -1, 1], [1, 1, 1], [-1, 1, 1], [0, -1, 0], [1, 0, 0], [0, 1, 0], [-1, 0, 0], [0, -1e-4, 1],
    [1, -1, -1], [-1, -1, -1], [1, 1, -1], [-1, 1, -1], [0, -1e-4, -1]].map((d) => new V3(...d).normalize());
  function clearestDir(pts, path) {
    const here = viewDir();
    if (!pts.length) return here;
    const c = new THREE.Box3().setFromPoints(pts).getCenter(new V3());
    const probes = [c, ...pts.map((p) => p.clone().lerp(c, 0.3))]; // the centre and the box corners pulled in
    const others = [];
    for (const it of items.values()) if (it.mesh && it.group.visible && it.node.kind !== 'reference' && !under(it.path, path)) others.push(it.mesh); // see-through: no blocker
    if (!others.length) return here;
    const hidden = (dir) => {
      let n = 0;
      for (const p of probes) { raycaster.set(p, dir); if (raycaster.intersectObjects(others, false).some((h) => !isClipped(h.point))) n++; }
      return n;
    };
    const seen = (dir) => { // the area the part's box shows from `dir`: a plate is not looked at edge-on
      const r = new V3().crossVectors(cam.up, dir);
      if (r.lengthSq() < 1e-12) r.set(1, 0, 0);
      r.normalize();
      const u = new V3().crossVectors(dir, r);
      let a0 = Infinity, a1 = -Infinity, b0 = Infinity, b1 = -Infinity;
      for (const p of pts) { const x = p.dot(r), y = p.dot(u); a0 = Math.min(a0, x); a1 = Math.max(a1, x); b0 = Math.min(b0, y); b1 = Math.max(b1, y); }
      return (a1 - a0) * (b1 - b0);
    };
    let best = here, bestN = hidden(here), bestA = -1;
    if (!bestN) return here;
    for (const d of DIRS) {
      const n = hidden(d);
      if (n > bestN) continue;
      const a = seen(d);
      if (n < bestN || a > bestA) { best = d; bestN = n; bestA = a; }
    }
    return best;
  }
  function setView(name) {
    const v = String(name || '').toLowerCase();
    if (v === 'ortho' || v === 'orthographic' || v === 'persp' || v === 'perspective') {
      useCamera(v.startsWith('o') ? ortho : persp);
      return;
    }
    const d = new V3(); // an edge or a corner names its faces: top-front, top-front-right
    for (const w of v.split('-')) {
      if (!VIEWS[w]) throw new Error(`camera: one of ${Object.keys(VIEWS).join(', ')}, two or three faces as top-front-right, ortho, persp`);
      d.add(_dir.set(...VIEWS[w]));
    }
    overview(d.normalize());
  }
  const _dir = new V3();
  /** Nearer (k > 1) or farther (k < 1) about the view's centre; clicks add up while the camera still moves. */
  function zoomBy(k) {
    const t = tween ? tween.t1 : controls.target, l = tween ? tween.l1 : cam.position.distanceTo(t);
    const dir = tween ? tween.u0.clone().applyQuaternion(tween.q) : viewDir();
    const flat = cam === ortho;
    moveTo(t.clone().addScaledVector(dir, flat ? l : l / k), t.clone(), flat ? (tween ? tween.z1 : cam.zoom) * k : cam.zoom, 120);
  }
  /** Look straight at the selected face (the area-weighted normal of its triangles). */
  function normalTo() {
    const sel = store.get('selection') || {}, path = (sel.paths || [])[0];
    const it = items.get(path), g = it && geoms.get(it.key);
    if (!g || !g.ready || sel.face == null) return false;
    const geo = faceGeometry(g, sel.face);
    if (!geo) return false;
    const a = geo.attributes.position.array, n = new V3(), e1 = new V3(), e2 = new V3();
    for (let i = 0; i < a.length; i += 9) {
      e1.set(a[i + 3] - a[i], a[i + 4] - a[i + 1], a[i + 5] - a[i + 2]);
      e2.set(a[i + 6] - a[i], a[i + 7] - a[i + 1], a[i + 8] - a[i + 2]);
      n.add(e1.cross(e2));
    }
    geo.dispose();
    if (n.lengthSq() === 0) return false;
    n.transformDirection(it.group.matrixWorld);
    if (Math.abs(n.z) > 0.9999) n.y -= 1e-4 * Math.sign(n.z); // the controls keep off the poles
    const f = framing(visibleCorners([path]), n.normalize());
    moveTo(f.pos, f.target, f.zoom);
    return true;
  }
  function useCamera(next) {
    if (next === cam) return;
    const d = cam.position.distanceTo(controls.target);
    const fov = (persp.fov * Math.PI) / 360;
    if (next === ortho) { // keep the apparent size at the target
      ortho.position.copy(cam.position);
      ortho.zoom = HALF / Math.max(1e-6, d * Math.tan(fov));
    } else {
      const half = HALF / ortho.zoom;
      persp.position.copy(controls.target).addScaledVector(viewDir(), half / Math.tan(fov));
    }
    next.quaternion.copy(cam.quaternion);
    next.updateProjectionMatrix();
    cam = next;
    controls.object = cam;
    controls.update();
    invalidate();
  }
  function moveTo(pos, target, zoom, ms = 260) {
    if (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches) ms = 0;
    const d0 = new V3().subVectors(cam.position, controls.target), d1 = new V3().subVectors(pos, target);
    tween = {
      t0: controls.target.clone(), t1: target.clone(), z0: cam.zoom, z1: zoom == null ? cam.zoom : zoom,
      l0: d0.length(), l1: d1.length(), u0: d0.clone().normalize(), q: new THREE.Quaternion().setFromUnitVectors(d0.normalize(), d1.normalize()),
      start: performance.now(), ms,
    };
    if (!ms) { stepTween(Infinity); render(); } else invalidate();
  }
  function arrive() { if (tween) { stepTween(Infinity); render(); } }
  /** Remember the camera; the function returned puts it back (a click that slipped a pixel turned it). */
  function keep() {
    const p = cam.position.clone(), t = controls.target.clone(), z = cam.zoom, c = cam;
    return () => {
      if (c !== cam || (p.equals(cam.position) && z === cam.zoom)) return;
      cam.position.copy(p); controls.target.copy(t); cam.zoom = z;
      cam.updateProjectionMatrix();
      controls.update();
      invalidate();
    };
  }
  const _q = new THREE.Quaternion();
  function stepTween(now) {
    const k = tween.ms ? Math.min(1, Math.max(0, (now - tween.start) / tween.ms)) : 1;
    const e = k < 0.5 ? 2 * k * k : 1 - ((-2 * k + 2) ** 2) / 2;
    controls.target.lerpVectors(tween.t0, tween.t1, e);
    _q.identity().slerp(tween.q, e);
    cam.position.copy(tween.u0).applyQuaternion(_q).multiplyScalar(tween.l0 + (tween.l1 - tween.l0) * e).add(controls.target);
    cam.zoom = tween.z0 + (tween.z1 - tween.z0) * e;
    cam.updateProjectionMatrix();
    controls.update();
    if (k >= 1) { tween = null; return false; }
    return true;
  }

  // -- picking ---------------------------------------------------------------------------------
  const raycaster = new THREE.Raycaster();
  const _ndc = new THREE.Vector2();
  function rayAt(x, y) {
    const r = canvas.getBoundingClientRect();
    _ndc.set(((x - r.left) / r.width) * 2 - 1, -((y - r.top) / r.height) * 2 + 1);
    raycaster.setFromCamera(_ndc, cam);
    return raycaster;
  }
  function worldPerPixel(at) {
    const h = Math.max(1, el.clientHeight);
    if (cam === ortho) return (ortho.top - ortho.bottom) / ortho.zoom / h;
    return (2 * cam.position.distanceTo(at) * Math.tan((persp.fov * Math.PI) / 360)) / h;
  }
  function toDesign(it, p) { // a point on the exploded or dragged item, back in the design frame
    return p.clone().applyMatrix4(new M4().copy(it.group.matrix).invert()).applyMatrix4(it.world);
  }
  /** What is under client point (x, y): {path, face, edge, point, normal} or null. */
  function pick(x, y, { edges = true } = {}) {
    rayAt(x, y);
    model.updateMatrixWorld(); // where the parts are now, drawn or not yet
    const meshes = [], lines = [];
    for (const it of items.values()) if (it.mesh && !it.pend && it.group.visible) { meshes.push(it.mesh); lines.push(it.edges); }
    const hit = raycaster.intersectObjects(meshes, false).find((h) => !isClipped(h.point));
    let best = null;
    if (edges) {
      const ref = hit ? hit.point : controls.target;
      const wpp = worldPerPixel(ref);
      raycaster.params.Line.threshold = wpp * 5;
      const limit = hit ? hit.distance + wpp * 4 : Infinity;
      let bestD = Infinity;
      for (const h of raycaster.intersectObjects(lines, false)) {
        if (h.distance > limit || isClipped(h.point)) continue;
        const d = raycaster.ray.distanceSqToPoint(h.point);
        if (d < bestD) { bestD = d; best = h; }
      }
    }
    if (best) {
      const it = best.object.userData.item, g = geoms.get(it.key);
      return {
        path: it.path, face: hit && hit.object === it.mesh ? g.data.triFace[hit.faceIndex] : null,
        edge: g.data.segEdge[best.index >> 1], point: toDesign(it, best.point).toArray(), normal: null,
      };
    }
    if (!hit) return null;
    const it = hit.object.userData.item, g = geoms.get(it.key);
    const normal = hit.face ? hit.face.normal.clone().transformDirection(it.group.matrixWorld).toArray() : null;
    return { path: it.path, face: g.data.triFace[hit.faceIndex], edge: null, point: toDesign(it, hit.point).toArray(), normal };
  }
  /**
   * What is under (x, y), snapped to an edge's end (vertex) or its middle (midpoint) within 12 px:
   * {point, kind: 'vertex' | 'midpoint' | 'edge' | 'face', path, face, edge} or null.
   */
  function snap(x, y) {
    const h = pick(x, y);
    if (!h) return null;
    if (h.edge == null) return { ...h, kind: 'face' };
    const it = items.get(h.path), g = geoms.get(it.key), geo = edgeGeometry(g, h.edge);
    const a = geo.attributes.position.array;
    geo.dispose();
    const n = a.length / 3, cands = [[a[0], a[1], a[2], 'vertex'], [a[(n - 1) * 3], a[(n - 1) * 3 + 1], a[(n - 1) * 3 + 2], 'vertex']];
    let len = 0;
    for (let i = 0; i < n; i += 2) len += Math.hypot(a[i * 3 + 3] - a[i * 3], a[i * 3 + 4] - a[i * 3 + 1], a[i * 3 + 5] - a[i * 3 + 2]);
    for (let i = 0, run = 0; i < n; i += 2) { // the point half way along the edge's segments
      const s = Math.hypot(a[i * 3 + 3] - a[i * 3], a[i * 3 + 4] - a[i * 3 + 1], a[i * 3 + 5] - a[i * 3 + 2]);
      if (run + s >= len / 2 && s > 0) {
        const t = (len / 2 - run) / s, q = (k) => a[i * 3 + k] + t * (a[i * 3 + 3 + k] - a[i * 3 + k]);
        cands.push([q(0), q(1), q(2), 'midpoint']);
        break;
      }
      run += s;
    }
    let best = null, bestD = 12;
    for (const [cx, cy, cz, kind] of cands) {
      const w = new V3(cx, cy, cz).applyMatrix4(it.group.matrix), s = project(w.toArray());
      const d = Math.hypot(s.x - x, s.y - y);
      if (d < bestD) { bestD = d; best = { ...h, point: toDesign(it, w).toArray().map((v) => +v.toFixed(6)), kind }; }
    }
    return best || { ...h, kind: 'edge' };
  }
  function planeAt(x, y) { // where client point (x, y) meets the workplane, design frame
    rayAt(x, y);
    const n = new V3(0, 0, 1).transformDirection(work.matrix);
    const p = new THREE.Plane().setFromNormalAndCoplanarPoint(n, new V3().setFromMatrixPosition(work.matrix));
    const out = raycaster.ray.intersectPlane(p, new V3());
    return out ? { point: out.toArray(), normal: n.toArray() } : null;
  }
  /** Client coordinates of a design-frame point. */
  function project(xyz) {
    const v = new V3(...xyz).project(cam), r = canvas.getBoundingClientRect();
    return { x: r.left + ((v.x + 1) / 2) * r.width, y: r.top + ((1 - v.y) / 2) * r.height, visible: v.z > -1 && v.z < 1 };
  }

  // -- highlights ------------------------------------------------------------------------------
  const hl = { hover: null, sel: null }; // {it, objs}
  function clearMark(k) {
    const m = hl[k];
    if (!m) return;
    if (m.label) dropLabel(m.label);
    for (const o of m.objs) { o.parent && o.parent.remove(o); o.geometry.dispose(); }
    hl[k] = null;
  }
  function setMark(k, path, face, edge) {
    const cur = hl[k];
    if (cur && cur.path === path && cur.face === face && cur.edge === edge) return false;
    clearMark(k);
    const it = items.get(path), g = it && geoms.get(it.key);
    if (!it || !g || !g.ready || (face == null && edge == null)) return true;
    const objs = [];
    if (edge != null) {
      const geo = edgeGeometry(g, edge);
      if (geo) objs.push(new THREE.LineSegments(geo, k === 'sel' ? selEdgeMat : hoverEdgeMat));
    } else {
      const geo = faceGeometry(g, face);
      if (geo) objs.push(new THREE.Mesh(geo, k === 'sel' ? selFaceMat : hoverFaceMat));
    }
    for (const o of objs) { o.renderOrder = 2; it.group.add(o); }
    hl[k] = { it, path, face, edge, objs };
    if (k === 'sel') { // the size of what was picked, beside the snap step: on the part it covered the handles and stayed when the part moved
      const d = edge != null ? edgeSize(g, edge) : faceSize(g, face);
      if (d) hl[k].label = label(d.text);
    }
    return true;
  }
  const mm = (v) => (len.mm !== 1 ? (v / len.mm).toFixed(3) : Math.abs(v) >= 100 ? v.toFixed(1) : v.toFixed(2)); // as shown
  /** An edge: `d` for a circle, `r` and length for an arc, else its length; at its middle. */
  function edgeSize(g, e) {
    const geo = edgeGeometry(g, e);
    if (!geo) return null;
    const a = geo.attributes.position.array, n = a.length / 3, P = (i) => new V3(a[i * 3], a[i * 3 + 1], a[i * 3 + 2]);
    geo.dispose();
    if (n < 2) return null;
    let L = 0;
    for (let i = 0; i < n; i += 2) L += P(i).distanceTo(P(i + 1));
    const A = P(0), B = P(n - 1), M = P(Math.floor(n / 4) * 2 + 1), at = n > 2 ? M : A.clone().lerp(B, 0.5);
    if (n <= 2 || A.distanceTo(B) > L * 0.999) return { text: `${mm(L)} ${len.unit}`, at };
    const closed = A.distanceTo(B) < 1e-6 * L + 1e-9;
    const c = closed ? (() => { const s = new V3(); for (let i = 0; i < n; i++) s.add(P(i)); return s.divideScalar(n); })() : circumcentre(A, M, B);
    if (c) {
      let lo = Infinity, hi = 0;
      for (let i = 0; i < n; i++) { const r = P(i).distanceTo(c); lo = Math.min(lo, r); hi = Math.max(hi, r); }
      if (hi > 0 && (hi - lo) / hi < 0.01) return { text: closed ? `d ${mm(hi + lo)} ${len.unit}` : `r ${mm((hi + lo) / 2)}  ${mm(L)} ${len.unit}`, at };
    }
    return { text: `${mm(L)} ${len.unit}`, at };
  }
  function circumcentre(a, b, c) {
    const ab = new V3().subVectors(b, a), ac = new V3().subVectors(c, a), n = new V3().crossVectors(ab, ac), d = 2 * n.lengthSq();
    if (d < 1e-18) return null;
    return a.clone().add(new V3().crossVectors(n, ab).multiplyScalar(ac.lengthSq()).add(new V3().crossVectors(ac, n).multiplyScalar(ab.lengthSq())).divideScalar(d));
  }
  /**
   * A face: `d` for a cylinder (a hole or a shaft), else its area; at its middle. The axis comes from
   * the triangles' own normals (square to it), the diameter from a circle through the face's points
   * seen along the axis: no vertex normal, smoothed at a seam, can bend it.
   */
  function faceSize(g, f) {
    const s = faceSigs(g)[f];
    if (!s || !(s.area > 0)) return null;
    g.faceIx = g.faceIx || groupBy(g.data.triFace, g.data.header.faces);
    const { start, order } = g.faceIx, I = g.data.index, P = g.data.positions, tn = [], pts = [];
    const a = new V3(), b = new V3(), c = new V3();
    for (let i = start[f]; i < start[f + 1]; i++) {
      const t = order[i];
      a.fromArray(P, I[t * 3] * 3); b.fromArray(P, I[t * 3 + 1] * 3); c.fromArray(P, I[t * 3 + 2] * 3);
      const n = new V3().subVectors(b, a).cross(new V3().subVectors(c, a));
      if (n.lengthSq() > 1e-18) tn.push(n.normalize());
      pts.push(a.clone(), b.clone(), c.clone());
    }
    const area = { text: `${mm(s.area / len.mm)} ${len.unit}²`, at: s.c.clone() };
    if (tn.length < 3) return area;
    let far = tn[0], low = 1;
    for (const n of tn) { const d = Math.abs(n.dot(tn[0])); if (d < low) { low = d; far = n; } }
    if (low > 0.98) return area; // flat
    const axis = new V3().crossVectors(tn[0], far).normalize();
    if (!tn.every((n) => Math.abs(n.dot(axis)) < 0.03)) return area; // curved, but not a cylinder
    const q = pts.map((p) => p.addScaledVector(axis, -p.dot(axis)));
    const A = q[0];
    const B = q.reduce((m, p) => (p.distanceToSquared(A) > m.distanceToSquared(A) ? p : m), A);
    const ab = new V3().subVectors(B, A).normalize();
    const off = (p) => new V3().subVectors(p, A).cross(ab).lengthSq();
    const C = q.reduce((m, p) => (off(p) > off(m) ? p : m), A);
    const o = circumcentre(A, B, C);
    if (!o) return area;
    const r = q.map((p) => p.distanceTo(o)).sort((x, y) => x - y);
    const mid = r[r.length >> 1];
    if (!(mid > 0) || (r[r.length - 1] - r[0]) / mid > 0.02) return area;
    return { text: `d ${mm(2 * mid)} ${len.unit}`, at: s.c.clone() };
  }
  function paintSelection() {
    const s = store.get('selection') || {};
    const paths = s.paths || [];
    const whole = s.face == null && s.edge == null;
    for (const it of items.values()) {
      it.selected = paths.some((p) => under(it.path, p));
      paintItem(it);
    }
    if (paths.length === 1 && !whole) setMark('sel', paths[0], s.face ?? null, s.edge ?? null);
    else clearMark('sel');
    invalidate();
  }
  // The selected finding (store.finding, the findings tab's): the faces its `data.faces` names on its
  // part, tinted in the warning colour, and again through the part, as an overhang faces away from above.
  const findMat = clipMat(overlayMat(THEME.attention, 0.6));
  const findXrayMat = clipMat(new THREE.MeshBasicMaterial({ color: THEME.attention, transparent: true, opacity: 0.22, depthTest: false, depthWrite: false, side: THREE.DoubleSide }));
  let fmark = null; // {it, k, objs, tris}
  function clearFinding() {
    if (!fmark) return;
    for (const o of fmark.objs) o.parent && o.parent.remove(o);
    fmark.objs[0].geometry.dispose();
    fmark = null;
  }
  function paintFinding() {
    const f = store.get('finding'), ids = f && f.data && Array.isArray(f.data.faces) ? f.data.faces : null;
    const it = ids && items.get(f.path), g = it && geoms.get(it.key);
    const k = g && g.ready ? `${it.path}|${g.key}|${ids.join(',')}` : '';
    if ((fmark ? fmark.k : '') === k) return;
    clearFinding();
    const geo = k && facesGeometry(g, ids);
    if (geo) {
      const objs = [new THREE.Mesh(geo, findMat), new THREE.Mesh(geo, findXrayMat)];
      for (const o of objs) { o.renderOrder = 2; it.group.add(o); }
      fmark = { it, k, objs, tris: geo.attributes.position.count / 3 };
    }
    invalidate();
  }
  let hoverAt = null, hoverRaf = 0;
  function hoverSoon(x, y) {
    hoverAt = { x, y };
    if (!hoverRaf) hoverRaf = requestAnimationFrame(() => {
      hoverRaf = 0;
      if (!hoverAt) { if (hl.hover) { clearMark('hover'); invalidate(); } return; }
      const h = pick(hoverAt.x, hoverAt.y);
      canvas.style.cursor = h ? 'pointer' : '';
      if (setMark('hover', h ? h.path : null, h ? h.face : null, h ? h.edge : null)) invalidate();
    });
  }

  // -- labels ----------------------------------------------------------------------------------
  const drawnFns = new Set(); // called after every drawn frame: overlays that follow the camera (view/sketch.js)
  function onFrame(fn) { drawnFns.add(fn); return () => drawnFns.delete(fn); }
  const labels = new Set();
  function label(text, xyz) {
    const d = document.createElement('div');
    d.textContent = text;
    d.style.cssText = `position:absolute;left:0;top:0;padding:2px 6px;border-radius:6px;white-space:nowrap;background:${THEME.overlay};border:1px solid ${THEME.border}`;
    layer.appendChild(d);
    if (!xyz) Object.assign(d.style, { left: 'auto', top: 'auto', right: '128px', bottom: '10px' }); // a status, not a place in the model
    const l = { el: d, pos: xyz && new V3(...xyz) };
    labels.add(l);
    return l;
  }
  function dropLabel(l) { l.el.remove(); labels.delete(l); }
  function placeLabels() {
    if (!labels.size) return;
    const r = canvas.getBoundingClientRect();
    for (const l of labels) {
      if (!l.pos) continue;
      const v = l.pos.clone().project(cam);
      const x = ((v.x + 1) / 2) * r.width, y = ((1 - v.y) / 2) * r.height;
      l.el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, -130%)`;
      l.el.style.display = v.z > 1 || (l.clips && isClipped(l.pos)) ? 'none' : '';
    }
  }

  // -- measure ---------------------------------------------------------------------------------
  const meas = { pts: [], objs: [], label: null };
  const measMat = new THREE.LineBasicMaterial({ color: THEME.attention, depthTest: false });
  const dotMat = new THREE.PointsMaterial({ color: THEME.attention, size: 7, sizeAttenuation: false, depthTest: false });
  function clearMeasure() {
    for (const o of meas.objs) { marks.remove(o); o.geometry.dispose(); }
    if (meas.label) dropLabel(meas.label);
    Object.assign(meas, { pts: [], objs: [], label: null });
    invalidate();
  }
  /** The design-frame normal of a picked face when it is flat, else null. */
  function flatNormal(path, face) {
    const it = items.get(path), g = it && geoms.get(it.key);
    if (!g || !g.ready || face == null) return null;
    const sig = faceSigs(g)[face];
    if (!sig || !(sig.area > 0)) return null;
    g.faceIx = g.faceIx || groupBy(g.data.triFace, g.data.header.faces);
    const { start, order } = g.faceIx, I = g.data.index, N = g.data.normals;
    for (let i = start[face]; i < start[face + 1]; i++) for (let k = 0; k < 3; k++) {
      const v = I[order[i] * 3 + k];
      if (N[v * 3] * sig.n.x + N[v * 3 + 1] * sig.n.y + N[v * 3 + 2] * sig.n.z < 0.9998) return null; // curved
    }
    return sig.n.clone().transformDirection(it.world);
  }
  /** One measure pick; with `hit` ({path, face, kind}) two flat faces also give their angle, or their gap when parallel. */
  function measurePoint(p, hit = null) {
    if (meas.pts.length >= 2) clearMeasure();
    meas.pts.push(p);
    meas.faces = (meas.pts.length === 1 ? [] : meas.faces || []).concat([hit && hit.kind === 'face' ? flatNormal(hit.path, hit.face) : null]);
    const dot = new THREE.Points(new THREE.BufferGeometry().setFromPoints([new V3(...p)]), dotMat);
    dot.renderOrder = 3;
    meas.objs.push(dot);
    marks.add(dot);
    const out = meas.pts.length === 2 ? measure(meas.pts[0], meas.pts[1], true, meas.faces) : null;
    invalidate();
    return out;
  }
  /** Distance between two design-frame points; drawn with its value. `normals`: the two flat faces they lie on, if they do. */
  function measure(a, b, keep = false, normals = []) {
    if (!keep) { clearMeasure(); meas.pts = [a, b]; }
    const A = new V3(...a), B = new V3(...b);
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([A, B]), measMat);
    line.renderOrder = 3;
    meas.objs.push(line);
    marks.add(line);
    const d = A.distanceTo(B), dx = B.x - A.x, dy = B.y - A.y, dz = B.z - A.z;
    const f = mm;
    const out = { d, dx, dy, dz };
    let more = '';
    const [n1, n2] = normals || [];
    if (n1 && n2) {
      const t = Math.acos(Math.min(1, Math.abs(n1.dot(n2)))) * DEG; // between the planes: 0 to 90 degrees
      if (t < 0.05) { out.gap = Math.abs(B.clone().sub(A).dot(n1)); more = `  gap ${f(out.gap)} ${len.unit}`; }
      else { out.angle = t; more = `  angle ${t.toFixed(2)}°`; }
    }
    meas.label = label(`${f(d)} ${len.unit}  dx ${f(dx)}  dy ${f(dy)}  dz ${f(dz)}${more}`, A.clone().add(B).multiplyScalar(0.5).toArray());
    invalidate();
    return out;
  }

  // -- notes pinned to geometry: the id of each open note at its point (store.notes, rows of `note list`)
  const pins = new Map(); // note id -> label
  function paintNotes(rows) {
    const open = (Array.isArray(rows) ? rows : []).filter((n) => n && n.id && Array.isArray(n.at) && n.at.length === 3 && !n.resolved);
    const keep = new Set(open.map((n) => n.id));
    for (const [id, l] of pins) if (!keep.has(id)) { dropLabel(l); pins.delete(id); }
    for (const n of open) {
      let l = pins.get(n.id);
      if (!l) { l = label(n.id, n.at); l.el.style.borderColor = THEME.attention; l.clips = true; pins.set(n.id, l); } // gone with what a section cuts away
      l.pos.set(...n.at.map(Number));
    }
    invalidate();
  }

  // -- screenshots -----------------------------------------------------------------------------
  function shot() { render(); return canvas.toDataURL('image/png'); }

  // -- placing by hand: the arithmetic the hands (view/hands.js) share with the drop and the sketch ---
  function parentWorld(path) {
    if (!path.includes('/')) return path === '' ? new M4() : matrixOf((nodes.get('') || {}).world);
    return matrixOf((nodes.get(path.slice(0, path.lastIndexOf('/'))) || {}).world);
  }
  function trs(pos = [0, 0, 0], rot = [0, 0, 0]) {
    const m = new M4().makeRotationFromEuler(new THREE.Euler(rot[0] / DEG, rot[1] / DEG, rot[2] / DEG, 'XYZ'));
    return m.setPosition(pos[0], pos[1], pos[2]);
  }
  const round = (v, q) => Math.round(v / q) * q;
  function decompose(m) {
    const p = new V3(), q = new THREE.Quaternion(), s = new V3();
    m.decompose(p, q, s);
    const e = new THREE.Euler().setFromQuaternion(q, 'XYZ');
    const fix = (v, k) => { const r = +round(v, k).toFixed(6); return Object.is(r, -0) ? 0 : r; };
    return { pos: p.toArray().map((v) => fix(v, 1e-3)), rot: [e.x, e.y, e.z].map((v) => fix(v * DEG, 1e-2)) };
  }
  // -- palette drop ----------------------------------------------------------------------------
  function zUp(normal) {
    if (!normal) return [0, 0, 0];
    const q = new THREE.Quaternion().setFromUnitVectors(new V3(0, 0, 1), new V3(...normal).normalize());
    const e = new THREE.Euler().setFromQuaternion(q, 'XYZ');
    return [e.x, e.y, e.z].map((v) => +(v * DEG).toFixed(2) || 0);
  }
  const nameFor = (base) => freeName(api, store.get('scene')?.root, base);
  /** A point rounded to whole millimetres, then put back on the plane through it with `normal`, so a point on a face stays on it. */
  function onGrid(p, normal) {
    const r = new V3(...p.map((v) => Math.round(v)));
    if (normal) { const n = new V3(...normal).normalize(); r.addScaledVector(n, new V3(...p).sub(r).dot(n)); }
    return r.toArray().map((v) => +v.toFixed(6) || 0);
  }
  /** Where something let go at a pointer event lands: {path, point, normal, rot}, on a face or the workplane. */
  function landing(ev) {
    const hit = pick(ev.clientX, ev.clientY, { edges: false }) || planeAt(ev.clientX, ev.clientY);
    return hit && { ...hit, point: onGrid(hit.point, hit.normal), rot: zUp(hit.normal) };
  }
  const kv = (o) => Object.entries(o).map(([k, v]) => `${k}=${Array.isArray(v) ? v.join(',') : typeof v === 'object' ? JSON.stringify(v) : v}`);
  const fmt = (a) => a.map((v) => +v.toFixed(3)).join(',');
  /**
   * A palette item dropped at a pointer event: {type: 'primitive', op, params} or {type: 'lib', key}. Lands on the picked face, else on the
   * workplane; into the selected hand-built shape when there is one. Returns the commands run.
   */
  async function drop(item, ev) {
    const hit = landing(ev);
    if (!hit) return null;
    wanted = null; // put down by hand: in sight already
    const { rot } = hit;
    let made = null;
    const sel = (store.get('selection') || {}).paths || [];
    const selNode = sel.length === 1 ? nodes.get(sel[0]) : null;
    // the palette sends {type: 'primitive', op, params} or {type: 'lib', key, kind}; {op, ...params} and {use} also work
    const { op, use: use0, key: libKey, name, params: given, type: _t, label: _l, kind: _k, ...rest } = item;
    const use = use0 || libKey;
    const params = given || rest;
    const parent = selNode && selNode.kind === 'assembly' ? selNode.path : '';
    const cmds = [];
    if (op && PRIMITIVES.has(op)) {
      if (selNode && String(selNode.definition || '').startsWith('shape:') && hit.path === selNode.path) { // onto the shape itself
        const W = matrixOf(selNode.world), Wi = W.clone().invert();
        const n = hit.normal && new V3(...hit.normal).transformDirection(Wi).toArray();
        const local = onGrid(new V3(...hit.point).applyMatrix4(Wi).toArray(), n); // whole mm in the shape's own frame
        cmds.push(['shape', 'add', selNode.definition.slice(6), op, ...kv(params), `pos=${fmt(local)}`, `rot=${zUp(n).join(',')}`]);
      } else {
        const nm = name || await nameFor(op);
        cmds.push(together([['shape', 'new', nm], ['shape', 'add', nm, op, ...kv(resting(op, params))],
          ['add', parent || '/', nm, `shape:${nm}`, `pos=${fmt(hit.point)}`, `rot=${rot.join(',')}`]]));
        made = parent ? `${parent}/${nm}` : nm;
      }
    } else if (use) {
      const nm = name || await nameFor(String(use).split(/[:/]/).pop());
      made = parent ? `${parent}/${nm}` : nm;
      const add = ['add', parent || '/', nm, use, `pos=${fmt(hit.point)}`, `rot=${rot.join(',')}`];
      const ground = !hit.path && !parent && Math.abs(hit.point[2]) < 1e-6 && rot.every((a) => !a);
      cmds.push(ground ? together([add, ['drop', made]]) : add); // on the plane it rests; on a face it mounts by its origin
    } else return null;
    for (const c of cmds) {
      const r = await cmd(c);
      if (r && r.code) return { cmds, failed: c, result: r };
    }
    if (made) store.set('selection', { paths: [made], face: null, edge: null, point: null, op: null });
    return { cmds };
  }

  // -- sketch: rectangle, circle, polyline on the workplane or a face; a live height into extrude -
  let sk = null; // {kind, frame, inv, target, pts, phase: 'draw' | 'height', y0, h, preview}
  const skLineMat = new THREE.LineBasicMaterial({ color: THEME.accent, depthTest: false });
  const skBodyMat = new THREE.MeshBasicMaterial({ color: THEME.accent, transparent: true, opacity: 0.3, depthWrite: false, side: THREE.DoubleSide });
  const selectedShape = () => {
    const p = ((store.get('selection') || {}).paths || [])[0];
    const n = p == null ? null : nodes.get(p);
    return n && String(n.definition || '').startsWith('shape:') ? n : null;
  };
  /**
   * A right-handed frame on a face: its origin is the part's origin dropped onto the face plane, and x
   * is the part's own X (else Y) laid in the plane, so a profile's numbers read in the part's axes and
   * the snap grid meets the part's centre lines and edges.
   */
  function planeFrame(point, normal, partWorld = new M4()) {
    const z = new V3(...normal).normalize();
    let x = new V3().setFromMatrixColumn(partWorld, 0).normalize();
    if (Math.abs(x.dot(z)) > 0.9) x = new V3().setFromMatrixColumn(partWorld, 1).normalize();
    x.addScaledVector(z, -x.dot(z)).normalize();
    const o = new V3().setFromMatrixPosition(partWorld), p = new V3(...point);
    o.addScaledVector(z, p.clone().sub(o).dot(z));
    return new M4().makeBasis(x, new V3().crossVectors(z, x), z).setPosition(o);
  }
  /** The sketch snap in mm: 1, 2 or 5 times a power of ten, about 5 pixels at this zoom. */
  function sketchStep(at) {
    const v = Math.min(100, Math.max(0.1, worldPerPixel(at) * 5)), p = 10 ** Math.floor(Math.log10(v)), m = v / p;
    return +(p * (m >= 5 ? 5 : m >= 2 ? 2 : 1)).toPrecision(3);
  }
  function onPlane(x, y) {
    const n = new V3().setFromMatrixColumn(sk.frame, 2).normalize(), o = new V3().setFromMatrixPosition(sk.frame);
    const s = snap(x, y); // a vertex or an edge's midpoint within 12 px wins over the grid
    if (s && (s.kind === 'vertex' || s.kind === 'midpoint')) {
      const p = new V3(...s.point).applyMatrix4(sk.inv);
      if (Math.abs(p.z) < 1e-3 * Math.max(1, p.length())) { sk.snapKind = s.kind; return new THREE.Vector2(+p.x.toFixed(6), +p.y.toFixed(6)); }
    }
    rayAt(x, y);
    const p = raycaster.ray.intersectPlane(new THREE.Plane().setFromNormalAndCoplanarPoint(n, o), new V3());
    if (!p) return null;
    p.applyMatrix4(sk.inv);
    sk.step = sketchStep(o);
    sk.snapKind = 'grid';
    return new THREE.Vector2(round(p.x, sk.step), round(p.y, sk.step));
  }
  function sketchStart(e, kind) {
    const h = pick(e.clientX, e.clientY, { edges: false });
    let frame = null, target = null;
    if (h && h.normal) {
      const n = nodes.get(h.path);
      frame = planeFrame(h.point, h.normal, matrixOf(n && n.world));
      if (n && String(n.definition || '').startsWith('shape:')) target = n;
    } else frame = workMatrix(store.get('workplane'));
    target = target || selectedShape();
    sk = { kind, frame, inv: frame.clone().invert(), target, face: !!(h && h.normal), pts: [], phase: 'draw', h: 0, preview: new THREE.Group() };
    sk.preview.matrixAutoUpdate = false;
    sk.preview.matrix.copy(frame);
    marks.add(sk.preview);
  }
  function profileOf() {
    const [a, b] = sk.pts, r2 = (v) => +v.toFixed(3);
    if (sk.kind === 'sketch-rect') return { shape: 'rect', w: r2(Math.abs(b.x - a.x)), h: r2(Math.abs(b.y - a.y)), x: r2((a.x + b.x) / 2), y: r2((a.y + b.y) / 2) };
    if (sk.kind === 'sketch-circle') return { shape: 'circle', d: r2(2 * radius()), x: r2(a.x), y: r2(a.y) };
    return { shape: 'polygon', points: sk.pts.map((p) => [r2(p.x), r2(p.y)]), x: 0, y: 0 };
  }
  /** A circle's radius: on the grid when the rim was put on the grid, exact when it was put on a vertex or midpoint. */
  function radius() {
    const r = sk.pts[0].distanceTo(sk.pts[1]);
    return sk.snapKind === 'grid' && sk.step ? Math.max(round(r, sk.step), sk.step) : r;
  }
  function outline() { // the profile as a three.js Shape in plane coordinates
    const s = new THREE.Shape(), [a, b] = sk.pts;
    if (sk.kind === 'sketch-rect') { s.moveTo(a.x, a.y); s.lineTo(b.x, a.y); s.lineTo(b.x, b.y); s.lineTo(a.x, b.y); s.closePath(); }
    else if (sk.kind === 'sketch-circle') s.absarc(a.x, a.y, Math.max(radius(), 1e-3), 0, 2 * Math.PI, false);
    else { s.moveTo(sk.pts[0].x, sk.pts[0].y); for (const p of sk.pts.slice(1)) s.lineTo(p.x, p.y); }
    return s;
  }
  /**
   * What the polyline means so far, one glyph set per line: H level, V upright, a square corner with
   * the line before, a ring where the loop closes or a point sits on an existing one. The rule and
   * its 5 degrees are `sketch_solve.infer`'s, which writes the constraints when the sketch is stored.
   */
  function meant(pts, closing) {
    const lim = Math.sin((5 * Math.PI) / 180), out = [];
    let before = null;
    for (let i = 0; i + 1 < pts.length; i++) {
      const d = pts[i + 1].clone().sub(pts[i]), len = d.length();
      if (len < 1e-9) { before = null; continue; }
      d.divideScalar(len);
      const axis = Math.abs(d.y) <= lim ? 'H' : Math.abs(d.x) <= lim ? 'V' : '';
      const square = before && !(axis && before.axis) && Math.abs(d.dot(before.d)) <= lim ? '\u22a5' : '';
      const last = i + 2 === pts.length;
      const joined = last && (closing || sk.snapKind === 'vertex' || sk.snapKind === 'midpoint') ? '\u25e6' : '';
      if (axis || square || joined) out.push({ at: pts[i].clone().add(pts[i + 1]).multiplyScalar(0.5), text: [axis, square, joined].filter(Boolean).join(' ') });
      before = { d, axis };
    }
    return out;
  }
  function sketchGlyphs() {
    for (const l of sk.glyphs || []) dropLabel(l);
    sk.glyphs = [];
    if (sk.kind !== 'sketch-poly' || sk.phase !== 'draw') return;
    for (const g of meant(sk.pts, sk.closing)) {
      const l = label(g.text, new V3(g.at.x, g.at.y, 0).applyMatrix4(sk.frame).toArray());
      l.el.style.color = THEME.accent;
      l.el.dataset.glyph = g.text;
      sk.glyphs.push(l);
    }
  }
  function sketchPreview() {
    for (const o of [...sk.preview.children]) { sk.preview.remove(o); o.geometry.dispose(); }
    sketchGlyphs();
    if (sk.pts.length < 2) return invalidate();
    const s = outline();
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(s.getPoints(48).map((p) => new V3(p.x, p.y, 0))), skLineMat);
    line.renderOrder = 4;
    sk.preview.add(line);
    if (sk.phase === 'height' && Math.abs(sk.h) > 1e-3) {
      const body = new THREE.Mesh(new THREE.ExtrudeGeometry(s, { depth: Math.abs(sk.h), bevelEnabled: false, curveSegments: 32 }), skBodyMat);
      body.position.z = Math.min(0, sk.h);
      sk.preview.add(body);
    }
    // the live dimension: size while drawing, height while extruding
    const last = sk.pts[sk.pts.length - 1], prof = profileOf(), f = (v) => shown(+v, 1);
    const at = sk.phase === 'height' ? new V3(sk.pts[0].x, sk.pts[0].y, sk.h) : new V3(last.x, last.y, 0);
    const size = prof.shape === 'rect' ? `${f(prof.w)} x ${f(prof.h)}` : prof.shape === 'circle' ? `d ${f(prof.d)}`
      : sk.phase === 'height' ? '' : `${f(sk.pts[sk.pts.length - 2].distanceTo(last))}`;
    const text = sk.phase === 'height' ? `${size ? `${size}  ` : ''}h ${f(sk.h)} ${len.unit}` : `${size} ${len.unit}`;
    if (!sk.label) sk.label = label('', [0, 0, 0]);
    sk.label.pos.copy(at.applyMatrix4(sk.frame));
    sk.label.el.textContent = text;
    invalidate();
  }
  function sketchCancel() {
    if (!sk) return;
    for (const o of [...sk.preview.children]) o.geometry.dispose();
    marks.remove(sk.preview);
    if (sk.label) dropLabel(sk.label);
    for (const l of sk.glyphs || []) dropLabel(l);
    sk = null;
    invalidate();
  }
  function planeArg(F) {
    const o = new V3().setFromMatrixPosition(F), x = new V3().setFromMatrixColumn(F, 0), n = new V3().setFromMatrixColumn(F, 2);
    const r = (v) => v.toArray().map((a) => +a.toFixed(4) || 0);
    return { origin: r(o), x: r(x), normal: r(n) };
  }
  async function sketchCommit() {
    const h = +sk.h.toFixed(2), s = sk;
    // a polyline is stored as a sketch: its points, and the constraints the drawing means (--infer)
    const drawn = sk.kind === 'sketch-poly'
      ? [`points=${JSON.stringify(sk.pts.map((p) => [+p.x.toFixed(3), +p.y.toFixed(3)]))}`,
        ...(sk.pins && sk.pins.size ? [`constraints=${JSON.stringify([...sk.pins].filter((i) => i < sk.pts.length).map((i) => `fixed ${i}`))}`] : []), '--infer']
      : [`profile=${JSON.stringify([profileOf()])}`];
    sketchCancel();
    let cmds, shape, path;
    if (s.target) { // into the hand-built shape, in its own frame
      const F = matrixOf(s.target.world).invert().multiply(s.frame);
      shape = s.target.definition.slice(6);
      path = s.target.path;
      cmds = [['shape', 'add', shape, 'extrude', `plane=${JSON.stringify(planeArg(F))}`, 'offset=0', `h=${h}`, ...drawn]];
    } else {
      const nm = await nameFor('sketch'), wp = store.get('workplane');
      const named = s.face ? null : typeof wp === 'string' ? wp : wp && typeof wp.plane === 'string' ? wp.plane : !wp ? 'XY' : null;
      const plane = named ? [`plane=${named}`, `offset=${(wp && wp.offset) || 0}`] : [`plane=${JSON.stringify(planeArg(s.frame))}`, 'offset=0'];
      shape = path = nm;
      cmds = [['shape', 'new', nm], ['shape', 'add', nm, 'extrude', ...plane, `h=${h}`, ...drawn], ['add', '/', nm, `shape:${nm}`]];
    }
    let id = null;
    for (const c of cmds) {
      const r = await cmd(c);
      if (r && r.code) return { cmds, failed: c, result: r };
      if (c[1] === 'add' && c[0] === 'shape') id = ((r && r.rows) || []).map((x) => x.id).find(Boolean) || null;
    }
    if (s.kind === 'sketch-poly' && id) { // open for dimensions: the tool is done, the sketch is not
      store.set('tool', 'select');
      store.set('sketch', { shape, id, path });
    }
    return { cmds };
  }
  /** Client coordinates of [x, y] on an op's sketch plane, in the part at `path` (else in the design). */
  function planeProject(path, plane, offset) {
    const n = path == null ? null : nodes.get(path);
    const F = matrixOf(n && n.world).multiply(workMatrix({ plane: plane || 'XY', offset: Number(offset) || 0 }));
    return (x, y) => project(new V3(x, y, 0).applyMatrix4(F).toArray());
  }
  /** The last extrude of a hand-built part that was drawn as a sketch, as the store's `sketch` request. */
  async function sketchOf(path) {
    const n = nodes.get(path);
    if (!n || !String(n.definition || '').startsWith('shape:')) return null;
    const shape = n.definition.slice(6), r = await api.cmd(['shape', 'show', shape], { read: true });
    const op = ((r && r.rows) || []).filter((o) => o.op === 'extrude' && Array.isArray(o.points)).pop();
    return op ? { shape, id: op.id, path } : null;
  }
  function sketchDown(e, kind) {
    if (e.button !== 0) return;
    if (sk && sk.phase === 'height') { if (Math.abs(sk.h) > 1e-3) sketchCommit(); else sketchCancel(); return; }
    if (!sk) sketchStart(e, kind);
    const p = onPlane(e.clientX, e.clientY);
    if (!p) return;
    if (kind === 'sketch-poly') {
      if (sk.pts.length >= 4) { // closing on the first point ends the polyline
        const a = project(new V3(...sk.pts[0].toArray(), 0).applyMatrix4(sk.frame).toArray());
        if (Math.hypot(a.x - e.clientX, a.y - e.clientY) < 8) { sk.pts.pop(); return toHeight(e); }
      }
      // a corner put on a vertex or a midpoint of the model stays on it: fixed there
      if (sk.snapKind !== 'grid') (sk.pins = sk.pins || new Set()).add(Math.max(0, sk.pts.length - 1));
      if (!sk.pts.length) sk.pts.push(p.clone());
      sk.pts.push(p);
    } else sk.pts = [p, p.clone()];
    sketchPreview();
  }
  function sketchMove(e) {
    if (!sk) return;
    sk.lastY = e.clientY;
    if (sk.phase === 'height') {
      const o = new V3().setFromMatrixPosition(sk.frame);
      sk.h = +round((sk.y0 - e.clientY) * worldPerPixel(o), sketchStep(o)).toFixed(3);
      return sketchPreview();
    }
    if (!sk.pts.length || (sk.kind !== 'sketch-poly' && !e.buttons)) return;
    const p = onPlane(e.clientX, e.clientY);
    if (p && sk.kind === 'sketch-poly' && sk.pts.length >= 4) { // over the first point: the next click closes the loop
      const a = project(new V3(...sk.pts[0].toArray(), 0).applyMatrix4(sk.frame).toArray());
      sk.closing = Math.hypot(a.x - e.clientX, a.y - e.clientY) < 8;
    }
    if (p) { sk.pts[sk.pts.length - 1] = p; sketchPreview(); }
  }
  function sketchUp(e) {
    if (!sk || sk.phase !== 'draw' || sk.kind === 'sketch-poly' || sk.pts.length < 2) return;
    const [a, b] = sk.pts;
    const ok = sk.kind === 'sketch-rect' ? Math.abs(b.x - a.x) > 1e-3 && Math.abs(b.y - a.y) > 1e-3 : a.distanceTo(b) > 1e-3;
    if (ok) toHeight(e); else sketchCancel();
  }
  function toHeight(e) { sk.phase = 'height'; sk.y0 = e.clientY; sk.h = 0; sketchPreview(); }

  // -- commands, events, ask -------------------------------------------------------------------
  async function cmd(argv) {
    store.set('busy', true);
    try { return await api.cmd(argv); } finally { store.set('busy', false); }
  }
  let refreshing = null;
  async function refresh() {
    if (refreshing) return refreshing;
    refreshing = (async () => {
      try { const s = await api.scene(); if (s && s.rev !== (store.get('scene') || {}).rev) store.set('scene', s); }
      catch (e) { console.warn('viewport: scene', e); }
      finally { refreshing = null; }
    })();
    return refreshing;
  }
  function applyView(d) {
    switch (d.op) {
      case 'focus': return focus(d.path);
      case 'select': return store.set('selection', { paths: d.paths || [], face: null, edge: null, point: null, op: null });
      case 'hide': return hide(d.paths || []);
      case 'show': return show(d.paths || []);
      case 'isolate': return isolate(d.paths || []);
      case 'section': return section(d.axis, d.offset);
      case 'explode': return explode(d.k);
      case 'camera': return setView(d.view);
      case 'zoom': return zoomBy(d.k);
      case 'fit': return fit(d.paths);
      case 'glass': return store.set('glass', new Set(d.paths || []));
      default: console.warn('viewport: unknown view op', d.op);
    }
  }
  async function answer(d) {
    let data;
    if (d.what === 'selection') {
      const s = store.get('selection') || {};
      data = { paths: s.paths || [], face: s.face ?? null, edge: s.edge ?? null, point: s.point ?? null };
    } else if (d.what === 'shot') data = { png: shot().split(',')[1], hidden: document.hidden };  // hidden: why a picture is blank
    else return;
    if (typeof api.reply === 'function') return api.reply(d.id, data);
    const token = document.querySelector('meta[name="anyshape-token"]');
    return fetch('/api/ui/reply', {
      method: 'POST', body: JSON.stringify({ id: d.id, data }),
      headers: { 'Content-Type': 'application/json', 'X-Anyshape-Token': token ? token.content : '' },
    });
  }
  /**
   * The window does a view action at once and then sends its verb, so the log shows it. The verb's event
   * comes back later, after a slow build much later, and must not move a camera the person has moved on
   * from: `own(d)` names the event to skip, and returns what forgets it when the verb failed.
   */
  const echoes = [];
  const echoKey = (d) => [d.op, d.view, d.k, d.path, ...(d.paths || [])].join();
  function own(d) {
    const e = { k: echoKey(d) };
    echoes.push(e);
    if (echoes.length > 50) echoes.shift();
    return () => { const i = echoes.indexOf(e); if (i >= 0) echoes.splice(i, 1); };
  }
  function onEvent(type, data) {
    try {
      const i = type === 'view' && data ? echoes.findIndex((e) => e.k === echoKey(data)) : -1;
      if (i >= 0) return void echoes.splice(i, 1);
      // `scene` events are the shell's: it refetches and sets store.scene, which this follows
      if (type === 'view') applyView(data || {});
      else if (type === 'ask') answer(data || {});
    } catch (e) { console.warn(`viewport: ${type}`, e); }
  }
  if (typeof api.events === 'function') {
    const off = api.events((a, b) => {
      if (typeof a === 'string') return onEvent(a, b);
      if (a && (a.type || a.event)) return onEvent(a.type || a.event, a.data !== undefined ? a.data : a);
    });
    if (typeof off === 'function') offs.push(off);
  }

  // -- mate: view/mates.js --
  function say(text, cls = 'info') { store.set('say', { text, cls }); }
  /** 'flat', 'round' (a hole or a shaft) or null for the face of a part. */
  function faceKind(path, face) {
    if (face == null) return null;
    if (flatNormal(path, face)) return 'flat';
    const it = items.get(path), g = it && geoms.get(it.key);
    const s = g && g.ready ? faceSize(g, face) : null;
    return s && s.text.startsWith('d ') ? 'round' : null;
  }
  function inFrame(path, p) { // a design-frame point in the node's own frame, to a micron
    const v = new V3(...p).applyMatrix4(matrixOf((nodes.get(path) || {}).world).invert());
    return v.toArray().map((x) => Math.round(x * 1000) / 1000 + 0);
  }

  // -- input -----------------------------------------------------------------------------------
  // View tools: what takes the left button before the click does. Each is an object with any of
  //   down(e) -> true     takes the press; move(e), up(e) and cancel() follow until the button is up
  //   hover(e) -> true    the pointer is on something of its own: no part is marked under it
  //   before(), frame()   around every drawn frame: to place what it shows (viewport.project(xyz))
  //   onScene(), onMesh() the scene, or a part's mesh, has changed
  // The last added is asked first; the hands (view/hands.js) are the first, so they get what is left.
  function addTool(tool) {
    tools.unshift(tool);
    invalidate();
    return () => { if (held === tool) { held = null; tool.cancel?.(); } tools.splice(tools.indexOf(tool), 1); invalidate(); };
  }
  let down = null, held = null; // the press of a click; the tool that took the button
  let dragged = 0; // when the last press that was no plain click began: one just before makes no double click
  let pressed = 0;
  const input = createInput({ el, canvas, controls, store, settle: arrive, keep });
  const sketching = () => String(store.get('tool') || '').startsWith('sketch-');
  // A press, before the controls see it. The left button is a tool's (a handle, a part, a box with Shift or
  // with a mouse) or the sketch's; what neither takes turns the view. With Space it pans; with Ctrl the
  // controls make an orbit of their pan.
  function onDown(e) {
    if (e.target !== canvas) return;
    arrive(); // what is pressed is where it will be
    canvas.focus({ preventScroll: true });
    if (e.button !== 0) return;
    held = down = null;
    if (pressed) dragged = pressed;
    pressed = performance.now();
    controls.mouseButtons.LEFT = e.ctrlKey || input.space ? THREE.MOUSE.PAN : -1;
    if (e.ctrlKey || input.space) return;
    if (sketching()) return sketchDown(e, store.get('tool'));
    clearHover();
    held = tools.find((t) => t.down?.(e)) || null;
    if (held) return;
    down = { x: e.clientX, y: e.clientY, back: keep() };
    if (!e.shiftKey && !e.metaKey) controls.mouseButtons.LEFT = THREE.MOUSE.ROTATE;
  }
  function onUp(e) {
    if (e.button !== 0) return;
    if (sketching()) return sketchUp(e);
    const t = held, d = down;
    held = down = null;
    if (t) return t.up?.(e);
    if (d && Math.hypot(e.clientX - d.x, e.clientY - d.y) <= 4) { d.back(); click(e); }
  }
  /** A click with the current tool. */
  function click(e) {
    pressed = 0;
    const tool = store.get('tool') || 'select';
    const h = pick(e.clientX, e.clientY);
    if (tool === 'measure') { const s = snap(e.clientX, e.clientY); if (s) measurePoint(s.point, s); return; }
    if (tool === 'mate') { mates.pick(pick(e.clientX, e.clientY, { edges: false })); return; }
    const more = e.shiftKey || e.metaKey;
    if (!h) { if (!more) store.set('selection', { paths: [], face: null, edge: null, point: null, op: null }); return; }
    const cur = store.get('selection') || {};
    if (more) {
      const ps = new Set(cur.paths || []);
      if (ps.has(h.path)) ps.delete(h.path); else ps.add(h.path);
      store.set('selection', { paths: [...ps], face: null, edge: null, point: h.point, op: null });
    } else store.set('selection', { paths: [h.path], face: h.face, edge: h.edge, point: h.point, op: null });
  }
  function clearHover() { hoverAt = null; if (hl.hover) { clearMark('hover'); invalidate(); } }
  function onMove(e) {
    if (held && e.buttons) return held.move?.(e);
    if (held) { held.cancel?.(); held = null; } // let go where the page could not see it
    if (sketching()) return sketchMove(e);
    if (e.buttons || input.space) return;
    if (tools.some((t) => t.hover?.(e))) { clearHover(); canvas.style.cursor = 'grab'; return; }
    hoverSoon(e.clientX, e.clientY);
  }
  // Keys while the viewport has focus. The window's key map is the shell's (shell/keys.js): only what
  // the viewport alone knows is handled here, and handled keys are marked so the shell skips them.
  function onKey(e) {
    if (e.target !== canvas) return;
    const k = e.key;
    if (k === 'Escape' && held) { held.cancel?.(); held = null; e.preventDefault(); return; }
    if (k.startsWith('Arrow')) { if (hands.nudge(e)) e.preventDefault(); return; }
    if (e.metaKey || e.ctrlKey) return;
    if (k === 'Enter' && sk && sk.kind === 'sketch-poly' && sk.pts.length >= 4) { sk.pts.pop(); toHeight({ clientY: sk.lastY || 0 }); }
    else if (k === 'Escape' && sk) sketchCancel();
    else if (k === 'Escape' && meas.pts.length) clearMeasure();
    else if (k === 'p') useCamera(cam === ortho ? persp : ortho);
    else return;
    e.preventDefault();
  }
  /**
   * Paths of the visible parts the client rectangle touches: a corner of their mesh inside it, or their
   * surface under its middle or corners. A real-world object (a road, a cart) counts only when wholly inside.
   */
  function boxed(x0, y0, x1, y1) {
    const [lx, hx, ly, hy] = [Math.min(x0, x1), Math.max(x0, x1), Math.min(y0, y1), Math.max(y0, y1)], out = new Set();
    const inside = (c) => c.x >= lx && c.x <= hx && c.y >= ly && c.y <= hy, r = canvas.getBoundingClientRect(), v = new V3(), M = new M4();
    for (const it of items.values()) {
      if (!it.group.visible || !it.mesh || it.pend || it.node.locked) continue;
      const b = itemBox(it, _box), cs = [];
      for (let i = 0; i < 8; i++) cs.push(project([i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z]));
      if (cs.every(inside)) { out.add(it.path); continue; }
      if (it.node.kind === 'reference' || Math.max(...cs.map((c) => c.x)) < lx || Math.min(...cs.map((c) => c.x)) > hx
        || Math.max(...cs.map((c) => c.y)) < ly || Math.min(...cs.map((c) => c.y)) > hy) continue;
      const P = geoms.get(it.key).data.positions, n = Math.max(1, Math.floor(P.length / 6000)) * 3; // 2000 points of a part tell
      M.copy(cam.matrixWorld).invert().premultiply(cam.projectionMatrix).multiply(it.group.matrix);
      for (let i = 0; i < P.length; i += n) {
        v.fromArray(P, i).applyMatrix4(M);
        if (inside({ x: r.left + ((v.x + 1) / 2) * r.width, y: r.top + ((1 - v.y) / 2) * r.height })) { out.add(it.path); break; }
      }
    }
    for (const [x, y] of [[(lx + hx) / 2, (ly + hy) / 2], [lx, ly], [hx, ly], [lx, hy], [hx, hy]]) {
      const h = pick(x, y, { edges: false }), n = h && nodes.get(h.path);
      if (n && n.kind !== 'reference' && !n.locked) out.add(h.path);
    }
    return [...out];
  }
  el.addEventListener('pointerdown', onDown, { capture: true });
  canvas.addEventListener('dblclick', async (e) => { // a sketched part reopens its sketch; any other is framed; off the parts, all of them
    if ((store.get('tool') || 'select') !== 'select' || (dragged && performance.now() - dragged < 500) || tools.some((t) => t.hover?.(e))) return; // a handle is no part
    const h = pick(e.clientX, e.clientY, { edges: false });
    if (!h) return fit();
    const open = await sketchOf(h.path).catch(() => null);
    if (open) store.set('sketch', open); else fit([h.path]);
  });
  canvas.addEventListener('pointerup', onUp);
  canvas.addEventListener('pointercancel', () => { held?.cancel?.(); held = down = null; });
  canvas.addEventListener('pointermove', onMove);
  canvas.addEventListener('pointerleave', () => { hoverAt = null; hoverSoon(0, 0); hoverAt = null; });
  canvas.addEventListener('keydown', onKey);
  el.addEventListener('dragover', (e) => e.preventDefault());

  // -- store -----------------------------------------------------------------------------------
  function onTool(t) {
    if (t !== 'mate') mates.clear();
    if (t !== 'measure') clearMeasure();
    sketchCancel();
  }
  offs.push(
    store.on('scene', setScene),
    store.on('selection', paintSelection),
    store.on('glass', () => { for (const it of items.values()) { it.mat = matFor(it.node); paintItem(it); } pruneMats(); invalidate(); }),
    store.on('hidden', applyHidden),
    store.on('tool', onTool),
    store.on('workplane', setWorkplane),
    store.on('notes', paintNotes),
    store.on('finding', paintFinding),
  );
  /** The scene that came of a command sent while the scene was `rev`: the shell fetches it; else this does. */
  async function settled(rev) {
    for (let i = 0; i < 16 && (store.get('scene') || {}).rev === rev; i++) await new Promise((r) => setTimeout(r, 25));
    if ((store.get('scene') || {}).rev === rev) await refresh();
  }
  hands = createHands({ el, canvas, scene, marks, store, items, nodes, geom: (k) => geoms.get(k), rest, parentWorld, matrixOf, trs, decompose,
    boxes: (e) => input.mouse || e.shiftKey || e.metaKey, placeAll, invalidate, project, pick, rayAt, worldPerPixel, camera: () => cam, under, cut: () => clipPlanes.length > 0, say, cmd, settled, click, boxed });
  addTool(hands);
  const mates = createMates({ store, cmd, say, faceKind, inFrame });
  paintNotes(store.get('notes'));
  setWorkplane(store.get('workplane'));
  onTool(store.get('tool'));
  resize();
  if (store.get('scene')) setScene(store.get('scene')); else refresh();

  // -- teardown --------------------------------------------------------------------------------
  function destroy() {
    if (destroyed) return;
    destroyed = true;
    if (raf) cancelAnimationFrame(raf);
    if (hoverRaf) cancelAnimationFrame(hoverRaf);
    for (const off of offs) if (typeof off === 'function') off();
    ro.disconnect();
    el.removeEventListener('pointerdown', onDown, { capture: true });
    for (const t of [...tools]) t.destroy?.();
    input.destroy();
    controls.dispose();
    clearMeasure();
    paintNotes([]);
    sketchCancel();
    skLineMat.dispose();
    skBodyMat.dispose();
    clearMark('hover');
    clearMark('sel');
    clearFinding();
    for (const it of [...items.values()]) removeItem(it);
    pruneMats();
    if (grid) { grid.geometry.dispose(); grid.material.dispose(); }
    triad.scene.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) { if (o.material.map) o.material.map.dispose(); o.material.dispose(); } });
    if (probeMesh) probeMesh.material.dispose();
    capGeom.dispose();
    cutLines.geometry.dispose();
    cutLines.material.dispose();
    for (const c of caps.values()) c.mesh.material.dispose();
    for (const m of stencilMats) m.dispose();
    for (const m of [holeMat, holeLineMat, edgeMat, selLineMat, xrayMat, hoverFaceMat, selFaceMat, hoverEdgeMat, selEdgeMat, measMat, dotMat, findMat, findXrayMat]) m.dispose();
    renderer.dispose();
    canvas.remove();
    layer.remove();
  }

  return {
    focus, fit, reveal, camera: setView, zoomBy, normalTo, section, explode, shot, drop, landing, pick, snap, project, unproject: (x, y) => planeAt(x, y)?.point || null, measure, measurePoint, hide, show,
    mate: mates.pick,
    isolate, invalidate, own, onMenu: input.onMenu, destroy, refresh, render, planeProject, sketchOf, onFrame, addTool,
    nudge: (e) => hands.nudge(e), moveBy: (x, y, z) => hands.moveBy(x, y, z), handles: () => hands.handles(),
    get snapStep() { return hands.step; },
    /** Numbers for tests and the status bar. */
    stats() {
      const i = renderer.info;
      return {
        items: items.size, visible: [...items.values()].filter((it) => it.group.visible).length,
        geometries: geoms.size, gpuGeometries: i.memory.geometries, calls: drawn.calls, triangles: drawn.triangles,
        frames, frameMs: lastFrameMs, loading, rev: sceneRev, meshErrors: [...geoms.values()].filter((g) => g.error).map((g) => `${g.key}: ${g.error}`), section: sectionState, explode: explodeK,
        camera: cam === ortho ? 'ortho' : 'persp', view: viewDir().toArray().map((v) => +v.toFixed(3)),
        target: controls.target.toArray(), materials: mats.size, finding: fmark ? fmark.tris : 0,
      };
    },
    get three() { return { THREE, renderer, scene, camera: cam, controls, items, work }; },
  };
}

/** Geometry of one primitive op in its own frame: centred on pos in X and Y, sitting on it in Z. */
export function primitiveGeometry(op) {
  let g = null;
  switch (op.op) {
    case 'box': case 'wedge': { const [x, y, z] = op.size || [10, 10, 10]; g = new THREE.BoxGeometry(x, y, z).translate(0, 0, z / 2); break; }
    case 'cylinder': g = new THREE.CylinderGeometry(op.d / 2, op.d / 2, op.h, 48).rotateX(Math.PI / 2).translate(0, 0, op.h / 2); break;
    case 'cone': g = new THREE.CylinderGeometry(op.d2 / 2, op.d1 / 2, op.h, 48).rotateX(Math.PI / 2).translate(0, 0, op.h / 2); break;
    case 'prism': g = new THREE.CylinderGeometry(op.d / 2, op.d / 2, op.h, op.n || 6).rotateX(Math.PI / 2).translate(0, 0, op.h / 2); break;
    case 'sphere': g = new THREE.SphereGeometry(op.d / 2, 32, 16); break;
    case 'torus': g = new THREE.TorusGeometry((op.d1 || 20) / 2, (op.d2 || 4) / 2, 16, 48); break;
    default: return null;
  }
  return g;
}
