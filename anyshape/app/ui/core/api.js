// The window's one door to the application: the same verbs an agent types (docs/design.md, 6).
import { person } from './words.js';

const token = document.querySelector('meta[name="anyshape-token"]')?.content || '';
const auth = { 'X-Anyshape-Token': token };

/** `head k=v ...`, the text form of a record, as the command line prints it. */
export function rowText(row) {
  const { _: head = '', ...kv } = row;
  if (head === 'text') return kv.text ?? '';
  const q = (v) => {
    if (typeof v === 'boolean') return v ? 'true' : 'false';
    if (typeof v === 'number') return String(+v.toPrecision(6));
    if (Array.isArray(v)) return v.map(q).join(',');
    if (v && typeof v === 'object') return JSON.stringify(v);
    const s = String(v);
    return !s || /[\s"=]/.test(s) ? JSON.stringify(s) : s;
  };
  return [head, ...Object.entries(kv).filter(([, v]) => v != null).map(([k, v]) => `${k}=${q(v)}`)].join(' ');
}

/** The last `error code=.. msg=".." hint=".."` line of stderr as {code, msg, hint}, or null. */
export function errorOf(err) {
  const line = (err || '').split('\n').filter((l) => /^\s*(\{.*"_"\s*:\s*"error"|error\s)/.test(l)).pop();
  if (!line) return null;
  try {
    const j = JSON.parse(line);
    if (j && typeof j === 'object') return { code: j.code || '', msg: j.msg || '', hint: j.hint || '' };
  } catch {
    /* the text form */
  }
  const out = {};
  for (const m of line.matchAll(/(\w+)=("(?:[^"\\]|\\.)*"|\S+)/g)) {
    try {
      out[m[1]] = m[2].startsWith('"') ? JSON.parse(m[2]) : m[2];
    } catch {
      out[m[1]] = m[2].slice(1, -1);
    }
  }
  return { code: out.code || '', msg: out.msg || '', hint: out.hint || '' };
}

/** What a failed verb says in the window: what happened and what to do about it (core/words.js). */
export function failure(res) {
  const e = errorOf(res.err);
  if (e?.msg) return person(e);
  // an edit that was saved but broke the design prints the errors it made as rows
  const errs = (res.rows || []).filter((r) => r._ === 'error' && r.code);
  if (errs.length) {
    const where = [...new Set(errs.map((f) => f.path).filter(Boolean))];
    return `Saved, but ${where.slice(0, 3).join(', ') || 'the design'}${where.length > 3 ? ' and more' : ''} cannot be built that way: ${person(errs[0])} Undo (Cmd Z) takes it back.`;
  }
  return person({ msg: (res.err || '').split('\n').filter(Boolean).pop() });
}

/** One JSON record per line; a line that is not JSON becomes a `text` record. */
export function parseRows(out) {
  const rows = [];
  for (const line of (out || '').split('\n')) {
    if (!line.trim()) continue;
    try {
      const r = JSON.parse(line);
      rows.push(r && typeof r === 'object' && !Array.isArray(r) ? r : { _: 'text', text: line });
    } catch {
      rows.push({ _: 'text', text: line });
    }
  }
  return rows;
}

/** Run a verb: `cmd(["set", "base.width=40"])` -> {code, out, err, rows}. */
export async function cmd(argv, { json = true } = {}) {
  try {
    const r = await fetch('/api/cmd', {
      method: 'POST',
      headers: { ...auth, 'Content-Type': 'application/json' },
      body: JSON.stringify({ argv: argv.map(String), json }),
    });
    if (!r.ok) return { code: 1, out: '', err: `error code=http_${r.status} msg=${JSON.stringify(await r.text())}`, rows: [] };
    const res = await r.json();
    return { ...res, rows: json ? parseRows(res.out) : [] };
  } catch (e) {
    console.warn('cmd', argv, e);
    return { code: 1, out: '', err: 'error code=offline msg="the application is not answering"', rows: [] };
  }
}

/** Hand the application a model file the person chose or dropped; its path, for `import`. */
export async function upload(file) {
  const r = await fetch(`/api/import/${encodeURIComponent(file.name)}`, { method: 'POST', headers: auth, body: file });
  const j = await r.json().catch(() => ({}));
  if (!r.ok || !j.path) throw new Error(j.msg || `http ${r.status}`);
  return j.path;
}

export async function scene() {
  const r = await fetch('/api/scene', { headers: auth });
  if (!r.ok) throw new Error(`scene: http ${r.status}`);
  return r.json();
}

/** ASM1 bytes of one shape (docs/design.md, 7). Immutable per key. */
export async function mesh(key) {
  const r = await fetch(`/api/mesh/${encodeURIComponent(key)}`, { headers: auth, cache: 'force-cache' });
  if (!r.ok) throw new Error(`mesh ${key}: http ${r.status}`);
  return r.arrayBuffer();
}

/** A file under out/, as a Response. */
export function file(path) {
  return fetch(`/api/file/${path.split('/').map(encodeURIComponent).join('/')}`, { headers: auth });
}

/** The window answering an `ask` event. */
export function reply(id, data) {
  return fetch('/api/ui/reply', {
    method: 'POST',
    headers: { ...auth, 'Content-Type': 'application/json' },
    body: JSON.stringify({ id, data }),
  });
}

// One event stream for the whole window, shared by every subscriber, closed with the last one.
const TYPES = ['scene', 'log', 'notes', 'view', 'ask'];
const listeners = new Set();
let source = null;

/** `events((type, data) => ...)` for scene, log, notes, view and ask; returns the unsubscriber. */
export function events(fn) {
  listeners.add(fn);
  if (!source) {
    source = new EventSource(`/api/events?token=${encodeURIComponent(token)}`);
    for (const t of TYPES) {
      source.addEventListener(t, (e) => {
        let d = {};
        try {
          d = JSON.parse(e.data || '{}');
        } catch {
          /* a malformed event carries nothing */
        }
        for (const l of [...listeners]) l(t, d);
      });
    }
    source.onerror = () => {
      for (const l of [...listeners]) l('offline', {});
    };
  }
  return () => {
    listeners.delete(fn);
    if (!listeners.size && source) {
      source.close();
      source = null;
    }
  };
}

/** What is under out/: {files: [{path, bytes, mtime}], changed: when the design last changed}, or null. */
export async function files() {
  try {
    const r = await fetch('/api/files', { headers: auth });
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}
