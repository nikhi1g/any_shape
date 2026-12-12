// Top bar: project and budget, tools, section, explode, undo and redo, the outputs.
import { h, fmt, later, len } from '../core/dom.js';
import { icon } from './icons.js';
import { act, command, enabled } from './commands.js';
import { REPORT } from './bottom.js';
import { openExport } from './exportdialog.js';
import { deed } from '../core/words.js';

document.head.append(h('link', { rel: 'stylesheet', href: 'shell/panels.css' })); // what the panels add to shell.css

// the toolbar, in groups; each id is a row of shell/commands.js, and an id it does not have shows no button
const GROUPS = [
  ['undo', 'redo'],
  ['import', 'copy', 'paste', 'duplicate', 'delete'],
  ['showAll'],
  ['group', 'ungroup'],
  ['align', 'mirror', 'drop'],
  ['select', 'sketch-rect', 'sketch-circle', 'sketch-poly', 'measure', 'mate', 'note'],
];
const ICONS = { delete: 'trash', showAll: 'eye' };

/** Section and explode controls open in the viewport's top-right corner: never over the inspector. */
function overView(pop) {
  const vp = document.getElementById('viewport');
  if (vp && pop.parentElement !== vp) vp.append(pop);
}

/** The design's extent along one axis: the root's box, else every node's, else what the view shows. */
export function extent(scene, viewport, axis) {
  const i = 'xyz'.indexOf(axis);
  let lo = Infinity;
  let hi = -Infinity;
  const grow = (bb) => {
    if (Array.isArray(bb) && bb.length === 6 && bb.every(Number.isFinite)) {
      lo = Math.min(lo, bb[i]);
      hi = Math.max(hi, bb[i + 3]);
    }
  };
  const root = scene?.root;
  grow(root?.props?.bbox);
  if (lo > hi && root) (function walk(n) {
    grow(n.props?.bbox);
    n.children?.forEach(walk);
  })(root);
  if (lo > hi && viewport?.three) {
    const { THREE, items } = viewport.three;
    const box = new THREE.Box3();
    for (const it of items.values()) if (it.group?.visible) box.expandByObject(it.group);
    if (!box.isEmpty()) [lo, hi] = [box.min.getComponent(i), box.max.getComponent(i)];
  }
  if (lo > hi) return [-100, 100];
  if (hi - lo < 1e-6) return [lo - 1, hi + 1];
  return [lo, hi];
}

/** 1, 2 or 5 times a power of ten, at least `raw`. */
export function niceStep(raw) {
  const p = 10 ** Math.floor(Math.log10(Math.max(raw, 1e-6)));
  return [1, 2, 5, 10].map((m) => m * p).find((x) => x >= raw);
}

export function mount(el, ctx) {
  const { store } = ctx;
  const ib = (name, title, onclick, extra = {}) =>
    h('button', { class: ['ghost', 'ib', extra.class], title, 'aria-label': title, onclick, ...extra.attrs }, icon(name));

  // project and budget
  const name = h('span', { class: 'project' });
  const busy = h('span', { class: 'busy', title: 'A command is running' });
  const bar = h('span', { class: 'meter-fill' });
  const meterText = h('span', { class: 'meter-text' });
  const meterMore = h('span', { class: 'warn' });
  const meter = h('button', { class: 'ghost meter', title: 'Bill of materials', onclick: () => ctx.tab('bom') },
    h('span', { class: 'meter-track' }, bar), meterText, meterMore);

  // the actions and the tools: what a button does, its name, its key and when it applies are the registry's
  const buttons = new Map();
  const groups = GROUPS.map((ids) => ids.filter(command).map((id) => {
    const c = command(id);
    const b = ib(ICONS[id] || id, `${c.label} (${c.key})`, async () => {
      await act(ctx, id);
      paintActs(); // what was copied is not in the store
      if (id === 'undo') peekUndo();
    }, { attrs: { 'data-act': id, 'data-tool': c.tool } });
    buttons.set(id, b);
    return b;
  })).filter((bs) => bs.length);

  // section: an axis and an offset across the design's extent, the offset shown in mm
  let section = null;
  const axisSel = h('select', { title: 'Section axis', onchange: () => ((offset.value = mid()), sendSection()) },
    ['x', 'y', 'z'].map((a) => h('option', { value: a }, a.toUpperCase())));
  const offset = h('input', { type: 'range', class: 'pop-range', title: 'Section offset',
    oninput: () => (offsetMm.value = fmt.num(offset.value / len.mm, 4)), onchange: () => sendSection() });
  const offsetMm = h('input', { type: 'number', class: 'num-field', step: 'any', title: `Section offset, ${len.unit}`, 'aria-label': `Section offset in ${len.unit}`,
    onchange: () => offsetMm.value !== '' && ((offset.value = offsetMm.value * len.mm), sendSection(offsetMm.value * len.mm)) });
  const sectionPop = h('span', { class: 'pop', hidden: true }, axisSel, offset, offsetMm, h('span', { class: 'muted' }, len.unit));
  const sectionBtn = ib('section', `Section (${command('section').key})`, () => toggleSection());
  const mid = () => {
    const [lo, hi] = extent(store.get('scene'), ctx.viewport, axisSel.value);
    return (lo + hi) / 2;
  };
  function sendSection(exact) {
    const [lo, hi] = extent(store.get('scene'), ctx.viewport, axisSel.value);
    offset.min = lo;
    offset.max = hi;
    offset.step = niceStep((hi - lo) / 200);
    const v = exact ?? +offset.value;
    offsetMm.value = fmt.num(v / len.mm, 4);
    section = { axis: axisSel.value, offset: v };
    try { ctx.viewport?.section?.(section.axis, v); } catch { /* the verb says why */ }  // at once; the verb follows
    ctx.run(['view', 'section', `${section.axis}=${fmt.num(v, 4)}`]);
  }
  function toggleSection() {
    if (section) {
      section = null;
      try { ctx.viewport?.section?.(); } catch { /* the verb says why */ }
      ctx.run(['view', 'section', 'off']);
    } else {
      axisSel.value = 'z';
      const [lo, hi] = extent(store.get('scene'), ctx.viewport, 'z');
      offset.min = lo;
      offset.max = hi;
      offset.value = (lo + hi) / 2;
      sendSection((lo + hi) / 2);
    }
    sectionPop.hidden = !section;
    overView(sectionPop);
    sectionBtn.classList.toggle('on', !!section);
  }

  // explode
  const explode = h('input', { type: 'range', class: 'pop-range', min: 0, max: 1, step: 0.05, value: 0, title: 'Explode',
    onchange: () => sendExplode() });
  function sendExplode() {
    try { ctx.viewport?.explode?.(+explode.value); } catch { /* the verb says why */ }  // at once; the verb follows
    return ctx.run(['view', 'explode', explode.value]);
  }
  const explodePop = h('span', { class: 'pop explode', hidden: true }, explode);
  const explodeBtn = ib('explode', `Explode (${command('explode').key})`, () => {
    const on = explodePop.hidden;
    explodePop.hidden = !on;
    overView(explodePop);
    explodeBtn.classList.toggle('on', on);
    explode.value = on ? 0.5 : 0;
    sendExplode();
  });

  // variants: the saved sets of edits (`config`), read when the list is opened
  const variant = h('select', { class: 'variant', title: 'Variants of this design', 'aria-label': 'Variants',
    onmousedown: () => listVariants(), onfocus: () => listVariants(),
    onchange: () => {
      const v = variant.value;
      variant.value = '';
      if (v === '\u0000save') {
        variant.hidden = true;
        saveAs.hidden = false;
        saveAs.value = '';
        saveAs.focus();
      } else if (v) ctx.run(['config', 'load', v]);
    } }, h('option', { value: '' }, 'Variants'));
  const saveAs = h('input', { type: 'text', class: 'variant', hidden: true, placeholder: 'variant name', 'aria-label': 'Save as variant',
    onkeydown: (e) => {
      if (e.key === 'Enter' && saveAs.value.trim()) ctx.run(['config', 'save', saveAs.value.trim().replace(/\s+/g, '_')]);
      if (e.key === 'Enter' || e.key === 'Escape') saveAs.blur();
    },
    onblur: () => ((saveAs.hidden = true), (variant.hidden = false)) });
  let listed = null;
  async function listVariants() {
    const rev = store.get('scene')?.rev;
    if (listed === rev) return;
    listed = rev;
    const r = await ctx.api.cmd(['config', 'list'], { read: true });
    const rows = r.rows.filter((x) => x._ === 'config' && x.name);
    // a variant keeps everything edited after the code: values, swaps, poses, moves, hand-built shapes
    // and parts added by hand (FIELDS in commands/config.py)
    variant.replaceChildren(h('option', { value: '' }, 'Variants'),
      ...rows.map((x) => h('option', { value: x.name }, x.current ? `${x.name} (current)` : x.name)),
      h('option', { value: '\u0000save', title: 'A variant keeps the values, swaps, poses, moves and hand-built parts' }, 'Save this version as...'));
  }

  // an agent's `view section` and `view explode` move these controls too
  ctx.api.events((type, d) => {
    if (type !== 'view') return;
    if (d.op === 'section') {
      const on = d.axis != null && d.offset != null;
      section = on ? { axis: String(d.axis).replace('-', ''), offset: +d.offset } : null;
      if (on) {
        axisSel.value = section.axis;
        const [lo, hi] = extent(store.get('scene'), ctx.viewport, section.axis);
        Object.assign(offset, { min: Math.min(lo, section.offset), max: Math.max(hi, section.offset), step: niceStep((hi - lo) / 200) });
        offset.value = section.offset;
        offsetMm.value = fmt.num(section.offset / len.mm, 4);
      }
      sectionPop.hidden = !on;
      overView(sectionPop);
      sectionBtn.classList.toggle('on', on);
    } else if (d.op === 'explode') {
      const k = +d.k || 0;
      explode.max = Math.max(1, k);
      explode.value = k;
      explodePop.hidden = !k;
      overView(explodePop);
      explodeBtn.classList.toggle('on', !!k);
    }
  });

  // the undo button's title names the step it would revert, read when the pointer or focus arrives
  const peekUndo = async () => {
    const res = await ctx.api.cmd(['undo', '--peek']);
    const r = !res.code && (res.rows || []).find((x) => x._ === 'undo' && x.did);
    const t = r ? `Undo: ${deed(r.did)} (Cmd Z)` : 'Undo (Cmd Z)';
    undoBtn.title = t;
    undoBtn.setAttribute('aria-label', t);
  };
  const undoBtn = buttons.get('undo');
  undoBtn?.addEventListener('pointerenter', peekUndo);
  undoBtn?.addEventListener('focus', peekUndo);

  const target = () => store.get('selection')?.paths?.[0] || '';
  el.append(
    h('div', { class: 'group' }, busy, name, variant, saveAs, meter),
    h('div', { class: 'acts', role: 'toolbar', 'aria-label': 'Tools' }, groups.map((bs) => h('div', { class: 'group' }, bs)),
      h('div', { class: 'group cut' }, sectionBtn, sectionPop, explodeBtn, explodePop)),
    h('span', { class: 'spacer' }),
    h('div', { class: 'group' },
      h('button', { class: 'ghost', title: 'Every action, tool and key (?)', 'aria-label': 'Help', onclick: () => ctx.palette(true) }, h('span', { class: 'wide' }, 'Help'), h('span', { class: 'narrow' }, '?')),
      h('button', { title: 'Files to print, cut or open elsewhere: of the selection, or of everything. Written to out/', onclick: () => openExport(ctx) }, 'Export'),
      h('button', { title: 'Dimensioned drawings of the selection, or of every part. Written to out/drawings/', onclick: async () => {
        const p = target();
        const r = await ctx.run(['draw', p || '--all']);
        if (!r.code) ctx.tab('files');
      } }, 'Draw'),
      h('button', { class: 'primary', title: `${REPORT} Written to out/report.html and .pdf`, onclick: () => ctx.writeReport() }, 'Report')),
  );

  const paint = () => {
    const s = store.get('scene');
    name.textContent = s?.project?.name || 'Any Shape';
    document.title = s?.project?.name ? `${s.project.name} - Any Shape` : 'Any Shape';
    const cost = store.get('costs')?.[''];
    const budget = s?.project?.budget_usd;
    meter.hidden = cost == null && budget == null;
    const f = budget ? Math.min(cost / budget, 1) : 0;
    bar.style.width = `${(f * 100).toFixed(1)}%`;
    meter.dataset.state = !budget || cost == null ? '' : cost > budget ? 'over' : cost > 0.85 * budget ? 'near' : 'ok';
    meterText.textContent = budget ? `${fmt.usd(cost ?? 0)} of ${fmt.usd(budget)}` : fmt.usd(cost);
    // a part without a price is not free: the total says it is short
    const unknown = store.get('bom')?.rows?.find((r) => r._ === 'total')?.unknown;
    meterMore.replaceChildren(...(unknown ? [`+${unknown}`, h('span', { class: 'word' }, ' unpriced')] : []));
    meter.title = unknown ? `Bill of materials: ${unknown} item${unknown > 1 ? 's' : ''} without a price, not in the total` : 'Bill of materials';
  };
  const paintActs = later(() => {
    const t = store.get('tool');
    for (const [id, b] of buttons) {
      b.disabled = !enabled(ctx, id);
      b.classList.toggle('on', b.dataset.tool === t);
    }
  });
  store.on('scene', paint);
  store.on('costs', paint);
  store.on('bom', paint);
  for (const k of ['tool', 'selection', 'scene', 'hidden']) store.on(k, paintActs);
  el.addEventListener('pointerenter', paintActs); // copied by key
  store.on('busy', (b) => busy.classList.toggle('on', b));
  paint();
  paintActs();
}
