// The window's shared state. A value is replaced, never mutated in place, so `on` always fires.
//   scene      the last /api/scene
//   selection  {paths, face, edge, point, op}
//   hidden     Set of paths
//   tool       select | move | rotate | sketch-rect | sketch-circle | sketch-poly | measure | note
//   workplane  {plane: "XY"|"XZ"|"YZ"|{origin, x, normal}, offset}
//   busy       true while a command runs
//   costs      path -> USD, from `tree`
//   zoom       the path the tree is zoomed into
//   notes      the rows of `note list --all`
//   bom        the last `bom` answer, {rev, code, rows, err}
//   sketch     the hand sketch open for editing (view/sketch.js): {shape, id, path} asks for it, the
//              editor adds state, dof, points, lines, free, conflict, constraints; null closes it
//   finding    the findings row last clicked, or null (shell/bottom.js); the view tints its data.faces
const data = new Map();
const subs = new Map();

export function get(k) {
  return data.get(k);
}

export function set(k, v) {
  if (data.get(k) === v) return;
  data.set(k, v);
  const fns = subs.get(k);
  if (fns) for (const fn of [...fns]) fn(v, k);
}

/** Subscribe to one key; returns the function that unsubscribes. */
export function on(k, fn) {
  let fns = subs.get(k);
  if (!fns) subs.set(k, (fns = new Set()));
  fns.add(fn);
  return () => fns.delete(fn);
}

/** A value kept across reloads in localStorage, under `anyshape.` + k. */
export function pref(k, fallback) {
  try {
    const v = localStorage.getItem('anyshape.' + k);
    return v === null ? fallback : JSON.parse(v);
  } catch {
    return fallback;
  }
}

export function savePref(k, v) {
  try {
    localStorage.setItem('anyshape.' + k, JSON.stringify(v));
  } catch {
    /* storage full or disabled: the preference lasts this session only */
  }
}

set('scene', null);
set('selection', { paths: [] });
set('hidden', new Set());
set('tool', 'select');
set('workplane', { plane: 'XY', offset: 0 });
set('busy', false);
set('costs', {});
set('zoom', '');
set('notes', []);
