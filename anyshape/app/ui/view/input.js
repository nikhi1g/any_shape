// Which pointing device is in hand, and what its events do to the camera. Two schemes: with a trackpad a
// left drag on empty space orbits, with a mouse it selects by box and the right drag orbits; everything
// else is the same in both. Any scroll zooms toward the pointer, with Shift it pans; Space and a drag pan.
// The store carries `input` (the person's choice: auto, trackpad, mouse) and `scheme` (the one in use).
export const CHOICES = ['auto', 'trackpad', 'mouse'];
const NONE = -1; // the controls' state with no gesture on

/**
 * Tells a wheel that steps from two fingers on glass, event by event: 'mouse', 'trackpad' or null when
 * one event alone cannot say. A wheel's burst starts with a whole step (40 px and up, or a part of one
 * that is no whole pixel); fingers start at a pixel or two and stream at the screen's rate.
 */
export function wheelSense() {
  let last = -1e9, run = 0;
  return (e, ctrlHeld = false) => {
    const gap = e.timeStamp - last, x = Math.abs(e.deltaX), y = Math.abs(e.deltaY);
    const d = e.shiftKey ? Math.max(x, y) : y;
    last = e.timeStamp;
    if (e.ctrlKey && !ctrlHeld) return 'trackpad'; // a pinch
    if (e.deltaMode) return 'mouse';
    run = gap < 40 && d < 40 ? run + 1 : 0;
    if (gap > 100 && (e.shiftKey || !x) && (d >= 40 || (d >= 4 && !Number.isInteger(d)))) return 'mouse';
    return run >= 3 ? 'trackpad' : null;
  };
}

export function createInput({ el, canvas, controls, store, settle, keep }) {
  const offs = [];
  const on = (t, type, fn, opts) => { t.addEventListener(type, fn, opts); offs.push(() => t.removeEventListener(type, fn, opts)); };
  const pref = (k, v) => store.pref?.(k, v) ?? v;

  // -- the scheme ----------------------------------------------------------------------------------
  let sensed = pref('input.sensed', 'trackpad');
  const apply = () => {
    const c = store.get('input'), s = c === 'trackpad' || c === 'mouse' ? c : sensed;
    if (store.get('scheme') !== s) store.set('scheme', s);
  };
  function sense(kind) {
    if (!kind || kind === sensed) return;
    sensed = kind;
    store.savePref?.('input.sensed', kind);
    apply();
  }
  offs.push(store.on('input', (c) => { store.savePref?.('input', c); apply(); }));
  // the native window names the attached devices, and has the choice among its settings too
  const attached = (list) => { if (list?.length) sense(list.includes('mouse') ? 'mouse' : 'trackpad'); };
  const setting = (s) => {
    const c = { automatic: 'auto' }[s?.input] || s?.input;
    if (!CHOICES.includes(c) || c === pref('input.setting', null)) return; // unchanged there: the choice made here stands
    store.savePref?.('input.setting', c);
    store.set('input', c);
  };
  store.set('input', pref('input', 'auto'));
  attached(store.get('pointers'));
  setting(store.get('settings'));
  apply();
  offs.push(store.on('pointers', attached), store.on('settings', setting));

  // -- scroll --------------------------------------------------------------------------------------
  const wheel = wheelSense();
  let ctrl = false, space = false, inside = false;
  /** A release the page never got (a system dialog, another window) leaves the controls turning with the bare pointer. */
  function release() {
    for (const p of [...(controls._pointers || [])]) controls._onPointerUp({ pointerId: p });
    controls.state = NONE;
  }
  on(el, 'wheel', (e) => {
    if (e.target !== canvas && e.target.closest?.('select, textarea, .pop, .vm, .scroll')) return;
    e.preventDefault();
    e.stopPropagation();
    const kind = wheel(e, ctrl), mouseHere = (store.get('pointers') || []).includes('mouse');
    if (kind === 'mouse' || (kind && (!mouseHere || e.ctrlKey))) sense(kind); // a smooth-scrolling mouse reads as fingers
    if (controls.state !== NONE) { if (e.buttons) return; release(); }
    settle();
    if (e.shiftKey) { const k = e.deltaMode ? 16 : 1; controls.pan(-e.deltaX * k, -e.deltaY * k); } else controls._onMouseWheel(e);
  }, { capture: true, passive: false });

  // WebKit tells a pinch as a gesture with a scale, not as a scroll
  let scale = 1;
  on(el, 'gesturestart', (e) => { e.preventDefault(); scale = 1; sense('trackpad'); settle(); });
  on(el, 'gesturechange', (e) => {
    e.preventDefault();
    const deltaY = (100 * Math.log(e.scale / scale)) / (controls.zoomSpeed * Math.log(0.95));
    scale = e.scale;
    controls._onMouseWheel({ clientX: e.clientX, clientY: e.clientY, deltaY, deltaMode: 0, preventDefault() {} });
  });

  // -- Space: the drag pans ------------------------------------------------------------------------
  const own = (t) => t?.closest?.('input:not([type="range"]), textarea, select, [contenteditable]') || t?.matches?.('button:focus-visible');
  on(window, 'keydown', (e) => {
    if (e.key === 'Control') ctrl = true;
    if (e.key !== ' ' || e.metaKey || e.ctrlKey || own(e.target) || !(inside || e.target === canvas)) return;
    e.preventDefault();
    if (!space) canvas.style.cursor = 'grab';
    space = true;
  }, true);
  on(window, 'keyup', (e) => {
    if (e.key === 'Control') ctrl = false;
    if (e.key !== ' ' || !space) return;
    e.preventDefault();
    space = false;
    canvas.style.cursor = '';
  }, true);
  on(window, 'blur', () => { ctrl = space = false; });

  // -- the menu press: the right button, two fingers or Ctrl and a click, let go where it went down --
  let press = null, menu = null;
  on(el, 'pointerdown', (e) => {
    press = null;
    if (e.target !== canvas || e.pointerType === 'touch') return;
    if (e.button === 1) sense('mouse');
    if (e.button === 2 || (e.button === 0 && e.ctrlKey)) press = { x: e.clientX, y: e.clientY, right: e.button === 2, back: keep() };
  }, true);
  on(el, 'pointermove', (e) => {
    inside = true;
    if (!e.buttons && e.pointerType !== 'touch' && controls.state !== NONE) release();
    if (!press || Math.hypot(e.clientX - press.x, e.clientY - press.y) <= 4) return;
    if (press.right) sense('mouse');
    press = null;
  }, true);
  on(el, 'pointerleave', () => { inside = false; });
  on(canvas, 'pointerup', (e) => {
    const p = press;
    press = null;
    if (!p) return;
    p.back(); // the pixel or two the press slipped turned the view
    menu?.(p.x, p.y);
  });
  on(canvas, 'pointercancel', () => { press = null; });
  on(el, 'contextmenu', (e) => { if (!e.target.closest?.('input')) e.preventDefault(); });

  return {
    get mouse() { return store.get('scheme') === 'mouse'; },
    get space() { return space; },
    onMenu(fn) { menu = fn; return () => { if (menu === fn) menu = null; }; },
    destroy() { for (const off of offs) if (typeof off === 'function') off(); },
  };
}
