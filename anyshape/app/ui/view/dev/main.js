// The fixture page: a store and an api with the shapes of core/store.js and core/api.js (design.md 11).
import { createViewport } from '../viewport.js';

const values = new Map(), subs = new Map();
export const store = {
  get: (k) => values.get(k),
  set: (k, v) => { values.set(k, v); for (const fn of [...(subs.get(k) || [])]) fn(v); },
  on: (k, fn) => { if (!subs.has(k)) subs.set(k, new Set()); subs.get(k).add(fn); return () => subs.get(k).delete(fn); },
  prefs: new Map(),
  pref(k, fallback) { return this.prefs.has(k) ? this.prefs.get(k) : fallback; },
  savePref(k, v) { this.prefs.set(k, v); },
};
const q = new URLSearchParams(location.search);
export const sent = [];
export const api = {
  async cmd(argv) {
    if (argv[1] !== 'list') sent.push(argv); // asking for names changes nothing
    const r = await fetch('/api/cmd', { method: 'POST', body: JSON.stringify({ argv, json: true }) });
    return r.json();
  },
  scene: async () => (await fetch('/api/scene' + (q.get('n') ? `?n=${q.get('n')}` : ''))).json(),
  mesh: async (key) => {
    const r = await fetch('/api/mesh/' + encodeURIComponent(key));
    if (!r.ok) throw new Error(`mesh ${key}: ${r.status}`);
    return r.arrayBuffer();
  },
  events(fn) {
    const es = new EventSource('/api/events');
    for (const t of ['scene', 'log', 'notes', 'view', 'ask']) es.addEventListener(t, (e) => fn(t, JSON.parse(e.data)));
    return () => es.close();
  },
  file: (p) => fetch('/api/file/' + p),
};
store.set('tool', q.get('tool') || 'select');
export const viewport = createViewport(document.getElementById('view'), { store, api });
// As the shell does: refetch the scene on every `scene` event.
api.events(async (type) => {
  if (type !== 'scene') return;
  const s = await api.scene();
  if (s.rev !== (store.get('scene') || {}).rev) store.set('scene', s);
});
Object.assign(window, { viewport, store, api, sent });
if (q.has('selftest')) import('./selftest.js').then((m) => m.run({ viewport, store, api, sent }));
