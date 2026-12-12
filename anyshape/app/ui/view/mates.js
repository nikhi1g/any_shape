// Mates by hand: a face of the selected part, then a face of another, kept as `place PATH flush=|concentric=`.
// createMates(viewport's own helpers) -> {pick, clear}; the viewport gives it the clicks of the Mate tool.
export function createMates({ store, cmd, say, faceKind, inFrame }) {
  let mating = null; // {path, kind, point} once the selected part's own face is clicked
  /**
   * One click of the Mate tool: `hit` is a pick ({path, face, point}). The first is a face of the selected
   * part, the second a face of another part: two flat faces are flush, two round ones concentric.
   */
  async function pick(hit, kind = hit ? faceKind(hit.path, hit.face) : null) {
    const path = ((store.get('selection') || {}).paths || [])[0];
    if (!path) return say('Select a part first, then click one of its faces.', 'warn');
    if (!hit) return null;
    if (!kind) return say('A mate takes a flat face, or a round one: a hole or a shaft.', 'warn');
    const mine = hit.path === path || hit.path.startsWith(`${path}/`);
    if (mine || !mating || mating.path !== path) {
      if (!mine) return say(`Click a face of ${path} first, then the face it goes on.`, 'warn');
      mating = { path, kind, point: inFrame(path, hit.point) };
      store.set('selection', { paths: [path], face: hit.path === path ? hit.face : null, edge: null, point: hit.point, op: null });
      return say(kind === 'flat' ? 'Now the flat face of the part it sits on.' : 'Now the hole or shaft of the part it lines up with.');
    }
    if (kind !== mating.kind) return say('A flat face mates with a flat face, a round one with a round one.', 'warn');
    const argv = ['place', path, `${kind === 'flat' ? 'flush' : 'concentric'}=${mating.point.join(',')},${hit.path}:${inFrame(hit.path, hit.point).join(',')}`];
    mating = null;
    const res = await cmd(argv);
    if (res && res.code) store.set('say', { res, argv });
    else { // the part moved: its picked face is no longer where the mark was; the offset and the flip are in the inspector
      store.set('selection', { paths: [path], face: null, edge: null, point: null, op: null });
      store.set('tool', 'select');
    }
    return res;
  }
  return { pick, clear() { mating = null; } };
}
