// Pictures of parts, drawn once by the application and kept on disk (GET /api/thumb/KEY).
import { h } from '../core/dom.js';

const token = document.querySelector('meta[name="anyshape-token"]')?.content || '';

/** The picture of a shape key of the design, or with `lib`, of a library key. */
export const thumbUrl = (key, lib = false) =>
  `/api/thumb/${lib ? 'lib/' : ''}${encodeURIComponent(key)}?token=${encodeURIComponent(token)}`;

/** An <img> of it, loaded once in sight; with no picture it stays blank and the rows keep their line. */
export const thumb = (key, lib = false) =>
  h('img', { class: 'thumb', src: thumbUrl(key, lib), alt: '', loading: 'lazy', decoding: 'async', width: 32, height: 24,
    onerror: (e) => e.target.classList.add('none') });

/** One picture beside a list, shown while the pointer rests on a part's row. `rowOf(id)` finds the row
 * again, as the list may be drawn anew under the pointer; `keep()` after drawing hides it if its row went. */
export function hover(host, rowOf) {
  const img = h('img', { alt: '', width: 96, height: 72 });
  const pop = h('div', { class: 'thumb-pop', hidden: true, 'aria-hidden': 'true' }, img);
  host.append(pop);
  let timer = 0;
  let want = null; // [key, row id] while the pointer is on a row
  const place = () => {
    const r = rowOf(want[1])?.getBoundingClientRect();
    if (!r) return hide();
    Object.assign(pop.style, { top: `${Math.max(4, Math.min(r.top, innerHeight - 84))}px`, left: `${r.right + 6}px` });
    return true;
  };
  img.onload = () => want && img.dataset.key === want[0] && place() && (pop.hidden = false);
  function hide() {
    clearTimeout(timer);
    want = null;
    pop.hidden = true;
  }
  const show = (key, id) => {
    hide();
    if (!key) return;
    want = [key, id];
    timer = setTimeout(() => { // a pointer passing over rows asks for nothing
      img.dataset.key = key;
      if (img.complete && img.naturalWidth && img.src.endsWith(thumbUrl(key))) place() && (pop.hidden = false);
      else img.src = thumbUrl(key);
    }, 250);
  };
  const keep = () => want && (pop.hidden || place());
  return { show, hide, keep };
}
