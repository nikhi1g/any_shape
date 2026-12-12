// h(tag, props, ...children): a DOM element. `on*` props are listeners; `value`, `checked` and
// `disabled` are set as properties; `class` may be an array with falsy entries; children nest
// and skip null, false and undefined.
export function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === 'class') el.className = Array.isArray(v) ? v.filter(Boolean).join(' ') : v;
    else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
    else if (k === 'value' || k === 'checked' || k === 'disabled') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  add(el, children);
  return el;
}

function add(el, c) {
  if (c == null || c === false) return;
  if (Array.isArray(c)) for (const x of c) add(el, x);
  else el.append(c instanceof Node ? c : String(c));
}

/** The length a person sees and types: millimetres, or inches when the window's settings say so. Everything
 * kept and sent is in mm: `v / len.mm` is shown, and what is typed is times `len.mm`. Set once, before the panels. */
export const len = { unit: 'mm', mm: 1 };
/** A length in the shown unit to `d` decimals; an inch takes one more. */
export const shown = (v, d = 2) => String(+(v / len.mm).toFixed(len.mm === 1 ? d : d + 1) + 0);

/** Numbers as a person reads them: grams to kg past a kilo, dollars to cents. */
export const fmt = {
  num: (v, d = 3) => (v == null ? '' : String(+(+v).toPrecision(d))),
  mm: (v) => (v == null ? '' : shown(+v, v >= 100 ? 0 : 1)),
  mass: (g) => (g == null ? '' : g >= 1000 ? `${+(g / 1000).toFixed(2)} kg` : `${+g.toFixed(g >= 10 ? 0 : 1)} g`),
  usd: (v) => (v == null ? '' : `$${v >= 10 ? Math.round(v) : (+v).toFixed(2)}`),
};

/** The last path segment, or the project name for the root. */
export const leaf = (path, rootName = '') => (path ? path.split('/').pop() : rootName);

/** Split a command line into argv, honouring single and double quotes. */
export function splitArgs(s) {
  const out = [];
  let cur = '';
  let q = null;
  let any = false;
  for (const ch of s) {
    if (q) {
      if (ch === q) q = null;
      else cur += ch;
    } else if (ch === '"' || ch === "'") {
      q = ch;
      any = true;
    } else if (/\s/.test(ch)) {
      if (cur || any) out.push(cur);
      cur = '';
      any = false;
    } else cur += ch;
  }
  if (cur || any) out.push(cur);
  return out;
}

/** A value for `k=v` on the command line: lists as `1,2,3`, objects as JSON. */
export function argValue(v) {
  if (Array.isArray(v)) return v.join(',');
  if (v && typeof v === 'object') return JSON.stringify(v);
  return String(v);
}

/** `later(fn)`: a function that runs `fn` once after the current task, however often it is called. */
export function later(fn) {
  let queued = false;
  return () => {
    if (queued) return;
    queued = true;
    queueMicrotask(() => {
      queued = false;
      fn();
    });
  };
}
