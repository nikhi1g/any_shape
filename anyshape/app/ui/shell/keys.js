// Keyboard shortcuts, read from the window's actions (shell/commands.js). They act only when no text
// field has focus; what the viewport handles itself (a sketch, a drag) it marks, and is skipped here.
import { COMMANDS, act, enabled, pressed } from './commands.js';
import { busy } from '../core/turn.js';

export function keys(ctx) {
  const { store } = ctx;
  const ARROWS = { ArrowLeft: 1, ArrowRight: 1, ArrowUp: 1, ArrowDown: 1 };
  window.addEventListener('keydown', (e) => {
    if (e.defaultPrevented) return;
    const field = e.target.closest?.('input, textarea, select, [contenteditable]');
    const typing = field && e.target.type !== 'range';
    const list = e.target.closest?.('#tree, #bottom');
    if (e.key === 'Escape') {
      if (typing) e.target.blur();
      const idle = store.get('tool') === 'select';
      store.set('tool', 'select');
      if (!typing && idle) ctx.select([]); // ending a tool keeps what is selected; a second Esc lets it go
    } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') ctx.palette?.();
    else if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') ctx.tab('console');
    else if (typing) return;
    else if (e.key === ':') ctx.command?.();
    else if (ARROWS[e.key]) {
      if (field || list || !ctx.viewport?.nudge?.(e)) return; // a slider and the tree have their own arrows
    } else {
      const sketching = String(store.get('tool') || '').startsWith('sketch-');
      const fits = (c) => [c.key, ...(c.also || [])].some((k) => k && pressed(k, e));
      const c = COMMANDS.find((x) => x.sketch && sketching && fits(x)) || COMMANDS.find((x) => !x.sketch && fits(x));
      if (!c) return;
      if (e.repeat && c.id !== 'undo' && c.id !== 'redo') return e.preventDefault(); // a key held down is one action
      if (c.id === 'delete' && list && (e.key === 'Backspace' || e.target.closest('#bottom'))) return; // the tree zooms out with it
      if (c.id === 'copy' && String(window.getSelection?.() || '')) return; // text marked on the page: the browser copies it
      if (c.id === 'selectAll' && e.target.closest?.('#bottom')) return;
      if (!busy() && !enabled(ctx, c.id)) { // with a command on its way, act() judges by what it leaves
        if (e.metaKey || e.ctrlKey) e.preventDefault(); // never the browser's own Cmd D or Cmd G
        return;
      }
      act(ctx, c.id);
    }
    e.preventDefault();
  });
}
