import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useI18n } from './i18n.jsx';

// Sample posters for the coming-soon Thumbnail Maker (files in public/thumb-samples: sN.jpg full, sN-sm.jpg small).
const SAMPLES = [1, 2, 3, 4, 5].map((n) => ({ full: `/thumb-samples/s${n}.jpg`, small: `/thumb-samples/s${n}-sm.jpg` }));
const asset = (path) => `${import.meta.env.BASE_URL || '/'}${path.replace(/^\//, '')}`;

// Full-screen viewer: X button, Esc, swipe / drag down to close; swipe left / right (or arrow keys) for the next sample.
// Android back closes it through window.__recatCloseOverlay (read by the back-button handler in App.jsx).
export function ThumbViewer({ index, onIndex, onClose }) {
  const { tr } = useI18n();
  const [drag, setDrag] = useState({ x: 0, y: 0 });
  const start = useRef(null);
  const count = SAMPLES.length;
  const go = (d) => onIndex((index + d + count) % count);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
      else if (e.key === 'ArrowRight') go(1);
      else if (e.key === 'ArrowLeft') go(-1);
    };
    window.addEventListener('keydown', onKey);
    window.__recatCloseOverlay = onClose;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      window.removeEventListener('keydown', onKey);
      if (window.__recatCloseOverlay === onClose) delete window.__recatCloseOverlay;
      document.body.style.overflow = overflow;
    };
  });

  const down = (e) => { start.current = { x: e.clientX, y: e.clientY, axis: null, dx: 0, dy: 0 }; };
  const move = (e) => {
    const s = start.current;
    if (!s) return;
    const dx = e.clientX - s.x, dy = e.clientY - s.y;
    s.dx = dx; s.dy = dy;   // kept in the ref: a fast flick can end before the next render
    if (!s.axis && Math.hypot(dx, dy) > 8) s.axis = Math.abs(dy) > Math.abs(dx) ? 'y' : 'x';
    if (s.axis === 'y') setDrag({ x: 0, y: Math.max(0, dy) });
    else if (s.axis === 'x') setDrag({ x: dx, y: 0 });
  };
  const up = () => {
    const s = start.current;
    start.current = null;
    if (s?.axis === 'y' && s.dy > 110) { onClose(); return; }
    if (s?.axis === 'x' && Math.abs(s.dx) > 60) go(s.dx < 0 ? 1 : -1);
    setDrag({ x: 0, y: 0 });
  };
  const dragging = !!start.current;
  const fade = Math.max(0.35, 1 - drag.y / 400);

  return createPortal(
    <div role="dialog" aria-modal="true" aria-label={tr('Sample thumbnail')} data-testid="thumb-viewer"
      className="fixed inset-0 z-[90] flex items-center justify-center select-none"
      style={{ backgroundColor: `rgba(10,6,24,${0.97 * fade})`, touchAction: 'none' }}
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
      <img src={asset(SAMPLES[index].full)} alt={tr('Sample thumbnail {n} of {t}', { n: index + 1, t: count })} draggable={false}
        className="max-h-[calc(100%-7rem)] max-w-[calc(100%-2rem)] rounded-2xl object-contain shadow-2xl"
        style={{ transform: `translate(${drag.x}px, ${drag.y}px) scale(${1 - drag.y / 1600})`, transition: dragging ? 'none' : 'transform 200ms ease-out' }} />
      <button type="button" onClick={onClose} onPointerDown={(e) => e.stopPropagation()} aria-label={tr('Close')} data-testid="thumb-viewer-close"
        className="absolute right-4 flex h-11 w-11 items-center justify-center rounded-full bg-white/15 text-white backdrop-blur hover:bg-white/25"
        style={{ top: 'calc(max(0.75rem, var(--safe-top, 0px)) + 0.25rem)' }}>
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
      </button>
      <div className="absolute inset-x-0 flex flex-col items-center gap-2 text-white/80" style={{ bottom: 'calc(max(0.75rem, var(--safe-bottom, 0px)) + 0.25rem)' }}>
        <div className="flex gap-1.5">{SAMPLES.map((_, i) => <span key={i} className={`h-1.5 rounded-full transition-all ${i === index ? 'w-5 bg-white' : 'w-1.5 bg-white/40'}`} />)}</div>
        <p className="text-xs">{tr('Sample · swipe down to close')}</p>
      </div>
    </div>,
    document.body,
  );
}

export default function ThumbnailSamples() {
  const { tr } = useI18n();
  const [open, setOpen] = useState(null);
  return (
    <>
      <div className="-mx-1 flex snap-x snap-mandatory gap-2.5 overflow-x-auto px-1 pb-1 [scrollbar-width:none]" data-testid="thumb-samples">
        {SAMPLES.map((s, i) => (
          <button key={i} type="button" onClick={() => setOpen(i)} aria-label={tr('Open sample thumbnail {n}', { n: i + 1 })}
            className="relative w-[28%] min-w-[96px] max-w-[132px] shrink-0 snap-start overflow-hidden rounded-xl shadow-card transition-transform active:scale-95">
            <img src={asset(s.small)} alt="" loading="lazy" draggable={false} className="aspect-[9/16] w-full object-cover" />
            <span className="absolute left-1.5 top-1.5 rounded-full bg-black/55 px-1.5 py-0.5 text-[9px] font-semibold text-white">{tr('Sample')}</span>
          </button>
        ))}
      </div>
      {open !== null && <ThumbViewer index={open} onIndex={setOpen} onClose={() => setOpen(null)} />}
    </>
  );
}
