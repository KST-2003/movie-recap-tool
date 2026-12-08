// "Back" inside a page (owner, 2026-12-08): a screen that sits on top of a page (a tool inside Studio Tools, the preset editor...) registers
// how to go back from it; the Android back button / back swipe and the iPhone left-edge swipe (App.jsx) run the newest one first, and only
// then go back between the app's pages. Works without a native change (OTA).
import { useEffect, useRef } from 'react';

const stack = [];

/** While `active`, a back gesture calls `fn` (newest registration wins). */
export function useBack(active, fn) {
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => {
    if (!active) return undefined;
    const entry = () => ref.current();
    stack.push(entry);
    return () => { const i = stack.lastIndexOf(entry); if (i >= 0) stack.splice(i, 1); };
  }, [active]);
}

/** Runs the newest in-page back step. -> true when there was one. */
export function runBack() {
  const fn = stack[stack.length - 1];
  if (!fn) return false;
  fn();
  return true;
}

/** iPhone app: a swipe that starts at the left edge and moves right = back (Android sends its own back event). */
export function edgeSwipe(onBack, onDrag) {
  let start = null;
  const down = (e) => {
    const t = e.touches?.[0];
    start = t && e.touches.length === 1 && t.clientX <= 24 ? { x: t.clientX, y: t.clientY, at: Date.now() } : null;
  };
  const move = (e) => {
    if (!start) return;
    const t = e.touches[0];
    const dx = t.clientX - start.x, dy = Math.abs(t.clientY - start.y);
    if (dy > 60 && dy > dx) { start = null; onDrag?.(0); return; }   // a scroll, not a swipe
    onDrag?.(Math.max(0, dx));
  };
  const up = (e) => {
    if (!start) return;
    const t = e.changedTouches?.[0];
    const dx = t ? t.clientX - start.x : 0, dy = t ? Math.abs(t.clientY - start.y) : 0;
    start = null;
    onDrag?.(0);
    if (dx > 80 && dy < 80) onBack();
  };
  window.addEventListener('touchstart', down, { passive: true });
  window.addEventListener('touchmove', move, { passive: true });
  window.addEventListener('touchend', up, { passive: true });
  window.addEventListener('touchcancel', up, { passive: true });
  return () => {
    window.removeEventListener('touchstart', down);
    window.removeEventListener('touchmove', move);
    window.removeEventListener('touchend', up);
    window.removeEventListener('touchcancel', up);
  };
}
