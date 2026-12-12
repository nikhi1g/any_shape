// Bottom tabs: findings, bill of materials, console, notes, the report (tab id `sheet`), files.
import { h, fmt, splitArgs } from '../core/dom.js';
import { rowText, failure } from '../core/api.js';
import { plain } from '../core/words.js';
import { setSize, getSize } from './layout.js';

const TABS = [
  ['findings', 'Findings'],
  ['bom', 'Bill of materials'],
  ['console', 'Console'],
  ['notes', 'Notes'],
  ['sheet', 'Report'],
  ['files', 'Files'],
];
const SEV = { error: 0, warn: 1, info: 2 };
const LOG_MAX = 500;
const CLOSED = 28;

let active = null;
const panes = {};
const buttons = {};
let showFn = () => {};

/** Open a tab (and the panel, if it was closed). */
export function show(name, opts) {
  showFn(name, opts);
}

export function mount(el, ctx) {
  const { store } = ctx;
  const strip = h('div', { class: 'tabs', role: 'tablist' });
  const body = h('div', { class: 'tab-body' });
  const tools = h('div', { class: 'tab-tools' });
  el.append(h('div', { class: 'tab-strip' }, strip, h('span', { class: 'spacer' }), tools), body);

  const views = {
    findings: findings(ctx),
    bom: bom(ctx),
    console: consoleTab(ctx),
    notes: notes(ctx),
    sheet: sheet(ctx),
    files: files(ctx),
  };
  for (const [id, label] of TABS) {
    buttons[id] = h('button', { class: 'ghost tab', role: 'tab', 'data-tab': id, onclick: () => (active === id && getSize('bottom') > CLOSED ? collapse() : showFn(id)) },
      label, h('span', { class: 'count' }));
    strip.append(buttons[id]);
    panes[id] = h('div', { class: 'pane', hidden: true, role: 'tabpanel' }, views[id].el);
    body.append(panes[id]);
  }

  let lastOpen = Math.max(store.pref('size.bottom.open', 220), 120);
  function collapse() {
    lastOpen = getSize('bottom');
    store.savePref('size.bottom.open', lastOpen);
    setSize('bottom', CLOSED);
  }
  showFn = (id, opts = {}) => {
    if (active && active !== id) {
      panes[active].hidden = true;
      buttons[active].classList.remove('on');
    }
    active = id;
    store.savePref('tab', id);
    panes[id].hidden = false;
    buttons[id].classList.add('on');
    buttons[id].setAttribute('aria-selected', 'true');
    tools.replaceChildren(...(views[id].tools || []));
    if (getSize('bottom') <= CLOSED) setSize('bottom', lastOpen);
    views[id].shown?.(opts);
  };
  ctx.counts = (id, text, cls = '') => {
    const c = buttons[id].querySelector('.count');
    c.textContent = text;
    c.className = `count ${cls}`;
  };
  showFn(store.pref('tab', 'findings'));
  ctx.isShown = (id) => active === id && getSize('bottom') > CLOSED;
}

// -- findings ---------------------------------------------------------------------------------
// store.finding: the finding row last clicked, or null. The viewport lights the faces its
// `data.faces` names (print.overhang). It holds while its part stays selected and the row stays listed.
const fkey = (f) => f && `${f.severity}|${f.code}|${f.path}|${f.msg}`;

function findings(ctx) {
  const { store } = ctx;
  let checked = null; // rows of the last `check`, for the revision it ran on
  const list = h('div', { class: 'scroll' });
  const run = h('button', { onclick: async () => {
    const rev = store.get('scene')?.rev;
    const r = await ctx.api.cmd(['check']);
    checked = { rev, rows: r.rows.filter((x) => x.code).map(({ _: sev, ...f }) => ({ severity: f.severity || sev, ...f })) };
    paint();
  } }, 'Run checks');
  function paint() {
    const scene = store.get('scene');
    const seen = new Set();
    const all = [...(scene?.findings || []), ...(checked && checked.rev === scene?.rev ? checked.rows : [])].filter((f) => {
      const k = fkey(f);
      return !seen.has(k) && seen.add(k);
    }).sort((a, b) => SEV[a.severity] - SEV[b.severity]);
    const on = fkey(store.get('finding'));
    if (on && !seen.has(on)) return store.set('finding', null); // its revision is gone: so are its faces
    // the badge counts what needs attention (errors and warnings), in the colour of the worst
    const loud = all.filter((f) => f.severity !== 'info');
    ctx.counts?.('findings', loud.length ? String(loud.length) : '', loud[0]?.severity || '');
    const ran = checked && checked.rev === scene?.rev; // a claim holds for the revision its check ran on
    if (!all.length) {
      list.replaceChildren(h('div', { class: 'empty' }, ran ? 'Every check passed.' : 'No findings from the build. Run checks to test clashes, joints, the budget and printability.'));
      return;
    }
    list.replaceChildren(h('table', { class: 'findings' }, h('tbody', null, all.map((f) =>
      h('tr', { class: ['click', fkey(f) === on && 'sel'], title: plain(f.hint), onclick: () => pick(f) },
        h('td', null, h('span', { class: ['dot', f.severity] })),
        h('td', { class: 'mono' }, f.code),
        h('td', { class: 'mono muted fpath', title: f.path || 'the whole design' }, f.path || 'design'),
        h('td', { class: 'wrap' }, plain(f.msg) || f.msg, plain(f.hint) ? h('span', { class: 'muted' }, `  ${plain(f.hint)}`) : null),
        h('td', { class: 'num muted' }, f.value != null ? `${fmt.num(f.value)}${f.limit != null ? ` / ${fmt.num(f.limit)}` : ''} ${f.unit || ''}` : ''),
        h('td', { class: 'muted' }, f.kind && f.kind !== 'computed' ? f.kind : ''))))));
  }
  function pick(f) {
    store.set('finding', f);
    if (f.path != null) ctx.focus(f.path);
  }
  store.on('scene', paint);
  store.on('finding', paint);
  store.on('selection', (sel) => {
    const f = store.get('finding');
    if (f && !(sel?.paths || []).includes(f.path)) store.set('finding', null);
  });
  paint();
  return { el: list, tools: [run] };
}

// -- bill of materials ------------------------------------------------------------------------
// The rows of `bom`, which main.js runs once per revision: one per distinct item, then `total`.
const MONEY = new Set(['unit', 'ext', 'made', 'bought', 'shipping', 'tax', 'total', 'budget', 'left']);
const NUM = new Set(['qty', 'per', ...MONEY]);
const GROUP = { made: 'Make', bought: 'Buy', wire: 'Wire' };
// what a column of the bill holds, in words; one not here keeps the verb's name for it
const COL = { at: 'where', per: '', unit: 'each', ext: 'total', pack: 'pack of', pn: 'part no.', date: 'price read', kind: 'price from', process: 'made by', url: 'link', status: 'price', standing: 'store' };

function bom(ctx) {
  const { store } = ctx;
  const wrap = h('div', { class: 'scroll' });
  function paint() {
    const r = store.get('bom');
    if (!r) return wrap.replaceChildren(h('div', { class: 'empty' }, 'Waiting for the design.'));
    if (r.code && !r.rows.length) return wrap.replaceChildren(h('div', { class: 'empty error mono' }, r.err));
    const groups = new Map();
    for (const row of r.rows) {
      const g = row._ || '';
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(row);
    }
    const t = groups.get('total')?.[0];
    groups.delete('total');
    const out = [];
    if (t) {
      const over = t.over || (t.budget != null && t.total > t.budget);
      // the total against the budget is the top bar's; this line says what it is made of
      const parts = [['made', t.made], ['bought', t.bought], ['shipping', t.shipping], ['tax', t.tax]].filter(([, v]) => v);
      out.push(h('div', { class: 'bom-total' },
        h('span', { class: 'muted' }, parts.map(([k, v]) => `${k} ${fmt.usd(v)}`).join(', ')),
        t.unknown ? h('span', { class: 'warn' }, `${parts.length ? '; ' : ''}${t.unknown} without a price`) : null,
        over ? h('span', { class: 'error' }, `; ${fmt.usd(t.total - t.budget)} over the budget`) : null));
    }
    for (const [g, rows] of groups) {
      if (g === 'text' || g === 'file') {
        out.push(h('pre', { class: 'mono muted' }, rows.map(rowText).join('\n')));
        continue;
      }
      // the item's name first, its key on hover (the key is what `source add` takes)
      // a line without a name reads from its key: "design:gear_motor" is "gear motor"
      const named = rows.some((x) => x.name || x.key);
      const cols = [...new Set([...(named ? ['name'] : []), ...rows.flatMap((x) => Object.keys(x))])].filter((k) => k !== '_' && !(named && k === 'key'));
      out.push(h('table', { class: 'bom' },
        h('thead', null, h('tr', null, cols.map((c, i) => h('th', { class: NUM.has(c) ? 'num' : '' }, i ? COL[c] ?? c : GROUP[g] || g)))),
        h('tbody', null, rows.map((x) => h('tr', { class: ['click', x.status === 'unknown' && 'unknown'], title: [named && x.key, x.why].filter(Boolean).join('\n') || null,
          onclick: () => pickKey(x) },
        cols.map((c) => {
          const v = c === 'name' ? x.name || String(x.key ?? '').replace(/^(design|shape):/, '').replace(/_/g, ' ') : x[c];
          if (c === 'url' && v) return h('td', null, h('a', { href: v, target: '_blank', rel: 'noopener noreferrer' }, 'link'));
          // stock cut into pieces: how many bars, and what is left of them
          if (c === 'bars' && Array.isArray(v)) {
            return h('td', { title: v.map((b, i) => `bar ${i + 1}: ${b.pieces?.length ?? b.pieces} pieces, ${b.left_mm} mm left`).join('\n') },
              `${v.length} bar${v.length > 1 ? 's' : ''}, ${fmt.num(v.reduce((s, b) => s + (+b.left_mm || 0), 0), 4)} mm left`);
          }
          if (c === 'consolidated') return h('td', { class: 'muted', title: 'Moved to a supplier already in the order, to save shipping' }, v ? 'joined' : '');
          if (c === 'status') return h('td', { class: 'warn' }, v ? 'no price yet' : '');
          if (MONEY.has(c)) return h('td', { class: 'num' }, fmt.usd(v));
          return h('td', { class: NUM.has(c) ? 'num' : '' }, v == null ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v));
        }))))));
    }
    wrap.replaceChildren(...(out.length ? out : [h('div', { class: 'empty' }, 'Nothing to make or buy yet.')]));
  }
  // a line names an item, not a node: select every node that is that item
  function pickKey(x) {
    const paths = [];
    (function walk(n) {
      if ((x._ === 'made' && (n.definition || n.name) === x.key) || (x._ === 'bought' && (n.key || n.definition || n.name) === x.key)) paths.push(n.path);
      n.children.forEach(walk);
    })(store.get('scene').root);
    if (paths.length) ctx.select(paths);
  }
  store.on('bom', paint);
  paint();
  return { el: wrap };
}

// -- console ----------------------------------------------------------------------------------
function consoleTab(ctx) {
  const { store } = ctx;
  const log = h('div', { class: 'scroll console mono', 'aria-live': 'polite' });
  const history = store.pref('console.history', []);
  let hi = history.length;
  const pending = new Map(); // JSON argv -> entry typed here, waiting for its log event
  const input = h('input', { type: 'text', class: 'mono', placeholder: 'any verb: tree, set base.width=40, check, bom --csv',
    'aria-label': 'Command', spellcheck: 'false', autocomplete: 'off', onkeydown: async (e) => {
      if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
        hi = Math.max(0, Math.min(history.length, hi + (e.key === 'ArrowUp' ? -1 : 1)));
        input.value = history[hi] ?? '';
        e.preventDefault();
      } else if (e.key === 'Enter' && input.value.trim()) {
        const text = input.value.trim();
        input.value = '';
        if (history[history.length - 1] !== text) history.push(text);
        history.splice(0, Math.max(0, history.length - 100));
        hi = history.length;
        store.savePref('console.history', history);
        const argv = splitArgs(text.replace(/^anyshape\s+/, ''));
        const entry = add({ argv, typed: true });
        pending.set(JSON.stringify(argv), entry);
        const r = await ctx.api.cmd(argv);
        entry.done(r);
      }
    } });
  const bar = h('div', { class: 'cmd-bar' }, h('span', { class: 'muted mono' }, 'anyshape'), input);
  const el = h('div', { class: 'console-wrap' }, log, bar);

  function add({ argv, typed, code, ms, read }) {
    const head = h('div', { class: 'entry-head' },
      h('span', { class: 'time muted' }, new Date().toTimeString().slice(0, 8)),
      h('span', { class: 'argv' }, argv.map((a) => (/[\s"']/.test(a) || a === '' ? JSON.stringify(a) : a)).join(' ')),
      h('span', { class: 'meta muted' }));
    const out = h('div', { class: 'entry-out' });
    const row = h('div', { class: ['entry', typed && 'typed', read && 'read'] }, head, out);
    const stick = log.scrollTop + log.clientHeight >= log.scrollHeight - 4;
    log.append(row);
    while (log.childElementCount > LOG_MAX) log.firstElementChild.remove();
    if (stick) log.scrollTop = log.scrollHeight;
    const meta = (c, t) => {
      head.querySelector('.meta').textContent = `${c ? `exit ${c}  ` : ''}${t != null ? `${t} ms` : ''}`;
      row.classList.toggle('failed', !!c);
    };
    if (code != null) meta(code, ms);
    return {
      meta,
      done(r) {
        meta(r.code, r.ms);
        const text = [...r.rows.map(rowText), ...(r.err ? r.err.split('\n').filter(Boolean) : [])];
        out.replaceChildren(...text.slice(0, 400).map((t) => h('div', { class: t.startsWith('error') ? 'error' : '' }, t)),
          text.length > 400 ? h('div', { class: 'muted' }, `${text.length - 400} more lines`) : null);
        // what was typed is what the person reads next: its head at the top when the answer is long
        log.scrollTop = row.offsetHeight > log.clientHeight ? row.offsetTop - log.offsetTop : log.scrollHeight;
      },
    };
  }

  ctx.api.events((type, d) => {
    if (type !== 'log' || !d.argv) return;
    const k = JSON.stringify(d.argv.map(String));
    const typed = pending.get(k);
    if (typed) {
      pending.delete(k);
      typed.meta(d.code, d.ms);
    } else add({ argv: d.argv.map(String), code: d.code, ms: d.ms, read: ctx.ownRead?.(d.argv) });
  });
  ctx.command = (text = '') => {
    show('console');
    input.value = text;
    input.focus();
  };
  const clear = h('button', { class: 'ghost', onclick: () => log.replaceChildren() }, 'Clear');
  // the window's own reads (bom, tree, shape show, note list ...) stay out of sight unless asked for
  const reads = h('label', { class: 'muted check', title: 'Also list what the window asks for itself, to draw its panels' },
    h('input', { type: 'checkbox', checked: store.pref('console.reads', false), onchange: (e) => {
      log.classList.toggle('reads', e.target.checked);
      store.savePref('console.reads', e.target.checked);
    } }), 'background reads');
  log.classList.toggle('reads', store.pref('console.reads', false));
  return { el, tools: [reads, clear], shown: () => input.focus() };
}

// -- notes ------------------------------------------------------------------------------------
/** Where a note is pinned, as a person reads it: `base, face 3 at 10, 0, 25`. */
export function pinText(n, rootName = 'design') {
  const at = Array.isArray(n.at) ? n.at : typeof n.at === 'string' && n.at ? n.at.split(',') : null;
  return [n.path || ((n.face != null || at) && rootName) || '', n.face != null ? `face ${n.face}` : '',
    at ? `at ${at.map((x) => String(Math.round(+x * 10) / 10 + 0)).join(', ')}` : ''].filter(Boolean).join(' ');
}

function notes(ctx) {
  const { store } = ctx;
  const list = h('div', { class: 'scroll' });
  const pin = h('span', { class: 'muted mono pin' });
  const text = h('input', { type: 'text', placeholder: 'A note for the agent, pinned to the selection', 'aria-label': 'New note',
    onkeydown: (e) => e.key === 'Enter' && addNote() });
  const rootName = () => store.get('scene')?.project?.name || 'design';
  // the note goes where the selection is: say where before it is written
  const paintPin = () => {
    const sel = store.get('selection') || {};
    const where = pinText({ path: sel.paths?.[0], face: sel.face, at: sel.point }, rootName());
    pin.textContent = where ? `on ${where}` : '';
  };
  store.on('selection', paintPin);
  // the Note tool: a click in the view picks the spot, and the note is written here
  store.on('selection', (sel) => {
    if (store.get('tool') !== 'note' || !(sel?.paths?.length || sel?.point)) return;
    show('notes');
    text.focus();
  });
  async function addNote() {
    const t = text.value.trim();
    if (!t) return;
    const sel = store.get('selection') || {};
    const p = sel.paths?.[0];
    // `--k=v` keeps a negative coordinate from reading as an option
    const at = sel.point ? [`--at=${sel.point.map((x) => +(+x).toFixed(2)).join(',')}`] : [];
    const r = await ctx.run(['note', 'add', t, ...(p ? [`--path=${p}`] : []), ...(sel.face != null ? [`--face=${sel.face}`] : []), ...at, '--by=human']);
    if (!r.code) {
      text.value = '';
      load();
    }
  }
  // a note shows the spot it is pinned to; a click goes there
  function goTo(n) {
    const path = n.path || '';
    const at = Array.isArray(n.at) ? n.at : null;
    ctx.select([path], { face: n.face ?? null, edge: null, point: at, op: null });
    if (ctx.viewport?.fit) ctx.viewport.fit([path]);
    else ctx.run(['view', 'focus', path]);
  }
  async function load() {
    const r = await ctx.api.cmd(['note', 'list', '--all'], { read: true });
    const rows = r.rows.filter((x) => x.id);
    store.set('notes', rows); // the viewport pins each open note at its point
    const open = rows.filter((x) => !x.resolved);
    ctx.counts?.('notes', open.length ? String(open.length) : '');
    list.replaceChildren(...(rows.length ? rows.map((n) => {
      const done = !!n.resolved;
      const where = pinText(n, rootName());
      return h('div', { class: ['note', done && 'done', where && 'click'], title: where ? `Go to ${where}` : null,
        onclick: () => where && goTo(n) },
        h('span', { class: 'muted by' }, n.by === 'human' ? 'you' : n.by || ''),
        h('span', { class: 'note-text' }, n.text),
        where ? h('span', { class: 'mono muted pin' }, where) : null,
        done ? h('span', { class: 'muted' }, 'resolved') : h('button', { class: 'ghost', onclick: async (e) => {
          e.stopPropagation();
          await ctx.run(['note', 'resolve', n.id, '--by=human']);
          load();
        } }, 'Resolve'));
    }) : [h('div', { class: 'empty' }, 'Select a part, write what should change, press Enter. The agent reads it.')]));
  }
  ctx.api.events((type) => type === 'notes' && load());
  load();
  paintPin();
  return { el: h('div', { class: 'notes-wrap' }, list, h('div', { class: 'cmd-bar' }, pin, text)), shown: load };
}

// -- the report -------------------------------------------------------------------------------
export const REPORT = 'What to buy, what to make and how to put it together, with pictures, cost and checks.';
// on screen it wears the window's colours (core/theme.css; a frame does not inherit them); printed or
// opened by itself it is the white page it was written as
const look = (v) => `@media screen {
  :root { color-scheme: ${document.documentElement.dataset.theme || 'dark'}; }
  body { margin: 0 auto !important; padding: 16px 24px 32px !important; max-width: 860px !important; background: ${v('bg')} !important; color: ${v('fg')} !important;
    font: 13px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif !important; }
  h1, h2, h3, h4, strong, b { color: ${v('fg-strong')} !important; } h1 { font-size: 20px; } h2 { font-size: 15px; } h3, h4 { font-size: 13px; }
  h2, th { border-color: ${v('border')} !important; } td, table.kv th { border-color: ${v('border-muted')} !important; }
  table, table.kv { font-size: 12px; } table.kv th, figcaption, .sub, .not-run, .fn { color: ${v('fg-muted')} !important; } .note { color: ${v('fg')}; border-color: ${v('attention')}; }
  figure img { border: 1px solid ${v('border')}; border-radius: 6px; }
  a { color: ${v('accent')} !important; } .fails { color: ${v('danger')}; } .warning { color: ${v('attention')}; } .passes { color: ${v('success')}; }
  ::-webkit-scrollbar { width: 10px; height: 10px; } ::-webkit-scrollbar-thumb { background: ${v('border')}; border-radius: 5px; border: 2px solid ${v('bg')}; }
}`;
function sheet(ctx) {
  const frame = h('iframe', { class: 'sheet', sandbox: '', title: 'Report' });
  const wrap = h('div', { class: 'sheet-wrap' });
  let url = null;
  let loaded = false;
  // the verb writes the sheet even when the design has errors, and then exits 1: show it, say so
  ctx.writeReport = async () => {
    const r = await ctx.api.cmd(['report']);
    const done = r.rows.find((x) => x._ === 'report');
    if (!done) {
      ctx.toast(failure(r, ['report']));
      return r;
    }
    show('sheet', { reload: true });
    if (done.errors) ctx.toast(`Report written, but the design has ${done.errors} error${done.errors > 1 ? 's' : ''}. See Findings.`, 'warn');
    return r;
  };
  const write = h('button', { onclick: () => ctx.writeReport() }, 'Write it');
  async function load(force) {
    if (loaded && !force) return;
    const r = await ctx.api.file('report.html');
    if (!r.ok) {
      wrap.replaceChildren(h('div', { class: 'empty' }, 'No report yet. ', write, h('br'), REPORT, ' Written to ', h('span', { class: 'mono' }, 'out/report.html'), ' and ', h('span', { class: 'mono' }, '.pdf'), '.'));
      return;
    }
    const text = await r.text();
    sheetRev = /revision ([0-9a-f]{6,})/.exec(text)?.[1] || null;
    const page = `<style>${look((n) => getComputedStyle(document.documentElement).getPropertyValue(`--${n}`).trim())}</style>`;
    const blob = new Blob([/<\/head>/i.test(text) ? text.replace(/<\/head>/i, `${page}</head>`) : page + text], { type: 'text/html' });
    if (url) URL.revokeObjectURL(url);
    url = URL.createObjectURL(blob);
    frame.src = url;
    loaded = true;
    wrap.replaceChildren(old, frame);
    paintOld();
  }
  // the sheet names the revision it was written for; once the design moves on, it says so
  let sheetRev = null;
  const old = h('div', { class: 'sheet-old', hidden: true }, 'The design has changed since this report. ',
    h('button', { onclick: () => ctx.writeReport() }, 'Write it again'));
  function paintOld() {
    const rev = String(ctx.store.get('scene')?.rev || '');
    old.hidden = !loaded || !sheetRev || !rev || rev.startsWith(sheetRev) || sheetRev.startsWith(rev);
  }
  ctx.store.on('scene', paintOld);
  return { el: wrap, tools: [h('button', { class: 'ghost', title: 'Open it as a page of its own', onclick: () => ctx.openFile('report.html') }, 'Open'),
    h('button', { class: 'ghost', title: 'Write it for the design as it is now', onclick: () => ctx.writeReport() }, 'Write again')], shown: (o) => load(o?.reload) };
}

// -- files ------------------------------------------------------------------------------------
function files(ctx) {
  const { store } = ctx;
  const list = h('div', { class: 'scroll' });
  const native = !!window.webkit?.messageHandlers?.anyshape;
  async function open(path, download) {
    // in the macOS app: open the file in its own application, or show it in the Finder
    if (native) return window.webkit.messageHandlers.anyshape.postMessage({ op: download ? 'reveal' : 'open', path });
    const r = await ctx.api.file(path);
    if (!r.ok) return ctx.toast(`${path} is not there any more.`);
    const url = URL.createObjectURL(await r.blob());
    const a = h('a', { href: url, target: '_blank', rel: 'noopener', download: download ? path.split('/').pop() : null });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }
  const when = (s) => new Date(s * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  async function load() {
    const got = (await ctx.api.files?.()) || {};
    const all = new Map();
    for (const f of [...(got.files || []), ...(store.get('files') || [])]) all.set(f.path, { ...f, ...all.get(f.path) });
    const items = [...all.values()].sort((a, b) => a.path.localeCompare(b.path));
    if (!items.length) {
      return list.replaceChildren(h('div', { class: 'empty' }, 'No files yet. ', h('b', null, 'Export'), ' writes files to print or cut, ', h('b', null, 'Draw'), ' writes drawings, ',
        h('b', null, 'Report'), ' writes what to buy and make.'));
    }
    const newest = items.reduce((a, b) => ((b.mtime || 0) > (a.mtime || 0) ? b : a));
    const dir = store.get('scene')?.project?.dir;
    list.replaceChildren(
      h('div', { class: 'files-at' }, h('span', { class: 'muted' }, 'In'), h('span', { class: 'mono where' }, `${dir ? `${dir.replace(/\/$/, '')}/` : ''}out`),
        native ? h('button', { onclick: () => open(newest.path, true) }, 'Show in Finder') : null),
      h('table', { class: 'files' }, h('tbody', null, items.map((f) => {
        const old = f.mtime && got.changed && f.mtime < got.changed;
        return h('tr', null,
          h('td', { class: 'mono' }, h('a', { href: '#', title: 'Open', onclick: (e) => (e.preventDefault(), open(f.path)) }, f.path)),
          h('td', null, old ? h('span', { class: 'warn', title: 'Written before the last change to the design; write it again' }, 'older than the design') : null),
          h('td', { class: 'num muted' }, f.mtime ? when(f.mtime) : ''),
          h('td', { class: 'num muted' }, f.bytes != null ? fmtBytes(f.bytes) : ''),
          h('td', { class: 'num' }, h('button', { class: 'ghost', onclick: () => open(f.path, true) }, native ? 'Show in Finder' : 'Save a copy')));
      }))));
  }
  ctx.openFile = open;
  store.on('files', () => ctx.isShown?.('files') && load());
  return { el: list, shown: load };
}

function fmtBytes(b) {
  return b >= 1e6 ? `${(b / 1e6).toFixed(1)} MB` : b >= 1e3 ? `${Math.round(b / 1e3)} kB` : `${b} B`;
}
