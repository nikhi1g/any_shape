// One line for everything the window does to the model: an action starts from the scene that the one
// before it left, so a key pressed while a command is on its way never writes what that command changed.
const inflight = new Set(); // commands sent and not answered
let stale = false; // a command was answered and no scene was fetched since
let count = 0;
let catchUp = null;
let line = Promise.resolve(), turns = 0, ring = () => {};

/** Told once by the window: how to fetch the scene. */
export function follow(refresh) { catchUp = refresh; }
/** Told of every command that may change the model. */
export function sent(p) {
  count++;
  const q = Promise.resolve(p).catch(() => {}).then(() => { inflight.delete(q); stale = true; });
  inflight.add(q);
}
/** Around a fetch of the scene: `const since = fetching(); ...; since()` once it is in the store. */
export function fetching() {
  const n = inflight.size ? -1 : count;
  return () => { if (n === count) stale = false; };
}
export const busy = () => turns > 0 || inflight.size > 0;
/** The scene in the store is what the last command made; false when nobody here can tell. */
export async function settled() {
  if (!catchUp) return false;
  while (inflight.size || stale) {
    if (inflight.size) await Promise.all(inflight);
    else { stale = false; await catchUp(); }
  }
  return true;
}
/**
 * Run `fn` after everything before it: at once when the line is empty. It gets a promise that resolves
 * when another turn is asked for, so one that waits for more (a burst of nudges) knows to finish.
 */
export function turn(fn) {
  ring();
  const next = new Promise((r) => { ring = r; });
  const free = !busy() && !stale;
  turns++;
  const run = async () => { await settled(); return fn(next); };
  let p;
  try { p = free ? fn(next) : line.then(run); } catch (e) { p = Promise.reject(e); }
  line = Promise.resolve(p).catch(() => {}).then(() => { turns--; });
  return p;
}
