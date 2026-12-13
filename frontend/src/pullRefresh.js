// Pull down to refresh (owner, 2026-12-13: "like Facebook": no more closing the app from recents to see new credits / videos).
// Phone app only (a phone browser has its own pull-to-refresh). Works without a native change (OTA).

export const PULL_TRIGGER = 70;   // px the indicator must travel to refresh on release
export const PULL_MAX = 110;

const NO_PULL = 'input, textarea, select, video, canvas, [contenteditable="true"], [role="slider"], [data-no-pull]';

/** A finger that starts inside something scrolled down (a list, a sheet) scrolls that, not the page. */
function insideScrolled(el) {
  for (let n = el; n && n !== document.body && n !== document.documentElement; n = n.parentElement) {
    if (n.scrollTop > 0) return true;
  }
  return false;
}

/** Window listeners: `onDrag(px)` moves the indicator (0 = hide), `onRefresh()` runs when released past PULL_TRIGGER.
 *  `canStart()` lets the app say no (a menu or dialog open, already refreshing). Returns the remover. */
export function pullToRefresh({ onDrag, onRefresh, canStart = () => true }) {
  let start = null, dist = 0;
  const down = (e) => {
    start = null; dist = 0;
    const t = e.touches?.[0];
    if (!t || e.touches.length !== 1 || t.clientX <= 24) return;   // the left edge is the back swipe
    if ((window.scrollY || document.documentElement.scrollTop || 0) > 0 || !canStart()) return;
    const target = e.target instanceof Element ? e.target : null;
    if (target && (target.closest(NO_PULL) || insideScrolled(target))) return;
    start = { x: t.clientX, y: t.clientY, pulling: false };
  };
  const move = (e) => {
    if (!start) return;
    const t = e.touches[0];
    const dy = t.clientY - start.y, dx = Math.abs(t.clientX - start.x);
    if (!start.pulling) {
      if (dy < -4 || dx > 12 && dx > dy) { start = null; return; }   // scrolling up or swiping sideways
      if (dy < 10) return;
      start.pulling = true;
    }
    if ((window.scrollY || 0) > 0) { start = null; dist = 0; onDrag(0); return; }
    dist = Math.max(0, Math.min(PULL_MAX, (dy - 10) * 0.5));   // resistance: the indicator moves half as far as the finger
    onDrag(dist);
  };
  const up = () => {
    if (!start) return;
    const fire = start.pulling && dist >= PULL_TRIGGER;
    start = null; dist = 0;
    onDrag(0);
    if (fire) onRefresh();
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
