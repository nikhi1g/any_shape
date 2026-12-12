// The export dialog: everything or the selection, in the formats the `export` verb says it has. It runs
// that verb once and names the files it wrote.
import { h } from '../core/dom.js';
import { errorOf } from '../core/api.js';
import { icon } from './icons.js';
import { selected } from './commands.js';

// what each format is for; one the verb gains later shows by name alone
const FOR = {
  step: 'solid, for other CAD and machining', iges: 'surfaces, for older CAD', brep: 'exact solid, for the modelling kernel',
  stl: 'mesh, to print', '3mf': 'mesh with its units, to print', gltf: 'mesh, to show', dxf: 'outlines, to cut',
};
const DEFAULT = ['step', 'stl']; // the verb's own

/** The formats in the verb's own usage, `[--step --iges ... --all]`; none when it did not answer. */
export function formatsOf(rows) {
  const args = rows.find((r) => r._ === 'verb' && r.name === 'export')?.args || '';
  return (/\[((?:--\w+ )+)--all\]/.exec(args)?.[1] || '').split(' ').filter(Boolean).map((f) => f.slice(2));
}

let formats = null; // read once

export async function openExport(ctx) {
  if (document.querySelector('dialog.export')) return;
  if (!formats?.length) formats = formatsOf((await ctx.api.cmd(['export', '--help'], { read: true })).rows);
  const paths = selected(ctx).filter((p) => p !== '');
  const kept = ctx.store.pref('export', DEFAULT);
  const boxes = formats.map((f) => h('input', { type: 'checkbox', value: f, checked: kept.includes(f), onchange: () => paint() }));
  const which = (value, label, on, off) => h('label', null, h('input', { type: 'radio', name: 'what', value, checked: on, disabled: off }), label);
  const go = h('button', { class: 'primary', type: 'submit' }, 'Export');
  const out = h('div', { class: 'ex-out', role: 'status' });
  const chosen = () => boxes.filter((b) => b.checked).map((b) => b.value);
  let running = false;
  const paint = () => (go.disabled = running || !chosen().length);

  const form = h('form', { onsubmit: async (e) => {
    e.preventDefault();
    const fs = chosen();
    if (running || !fs.length) return;
    ctx.store.savePref('export', fs);
    const some = form.querySelector('[value=selection]').checked ? paths : [];
    running = true;
    paint();
    out.replaceChildren(h('div', { class: 'muted' }, 'Writing...'));
    // not ctx.run: its message would show behind this dialog, and each part that fails is named here
    const r = await ctx.api.cmd(['export', ...some, ...fs.map((f) => `--${f}`), '--files']);
    running = false;
    paint();
    out.replaceChildren(...result(r));
  } },
  h('div', { class: 'ex-head' }, h('h2', null, 'Export'),
    h('button', { class: 'ghost ib', type: 'button', title: 'Close (Esc)', 'aria-label': 'Close', onclick: () => close() }, icon('close'))),
  h('div', { class: 'ex-what' }, which('all', 'Everything', !paths.length),
    which('selection', paths.length > 1 ? `The ${paths.length} selected parts` : paths.length ? paths[0] : 'The selection', paths.length > 0, !paths.length)),
  h('div', { class: 'ex-formats' }, formats.length ? formats.map((f, i) => h('label', null, boxes[i], h('b', null, f === 'gltf' ? 'GLB' : f.toUpperCase()), h('span', { class: 'muted' }, FOR[f])))
    : h('div', { class: 'error' }, 'The application did not say which formats it has.')),
  out, h('div', { class: 'ex-foot' }, go));

  function result(r) {
    const files = r.rows.map((x) => (x._ === 'file' ? x.file || x.path : null)).filter(Boolean);
    const errors = (r.err || '').split('\n').map(errorOf).filter((x) => x?.msg);
    const skips = new Map(); // why -> how many
    for (const x of r.rows) if (x._ === 'skip') skips.set(`${x.format}: ${x.why}`, (skips.get(`${x.format}: ${x.why}`) || 0) + 1);
    return [
      errors.map((x) => h('div', { class: 'error' }, x.msg)),
      r.code && !errors.length ? h('div', { class: 'error' }, r.err || 'The export failed.') : [],
      files.length ? h('div', { class: 'ex-files mono' }, files.map((f) => h('div', null, f))) : [],
      [...skips].map(([why, n]) => h('div', { class: 'muted' }, `Skipped ${n}, ${why}`)),
      files.length ? h('button', { type: 'button', onclick: () => (close(), ctx.tab('files')) }, 'Show in Files') : [],
    ].flat();
  }

  const close = () => (box.close(), box.remove());
  const box = h('dialog', { class: 'export', 'aria-label': 'Export', onclose: () => box.remove(),
    onmousedown: (e) => e.target === box && close(), // the backdrop
    onkeydown: (e) => e.stopPropagation() }, form); // Delete or Escape in here is not the design's
  document.body.append(box);
  paint();
  box.showModal();
  go.focus();
}
