import React, { useEffect, useRef } from 'react';
import { useI18n } from './i18n.jsx';

// "Choose the part to use" (owner, 2026-12-03): shown when the chosen video is longer than the user may use (minutes left, or
// the 10-minute limit). The user moves the start and the end; the part is at most `allowed` seconds. The page cuts it on this
// device before uploading (prepareUpload.js), so a 2-hour file never has to be uploaded.
export const clock = (t) => {
  const s = Math.max(0, Math.round(t || 0));
  const h = Math.floor(s / 3600); const m = Math.floor((s % 3600) / 60); const r = s % 60;
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}` : `${m}:${String(r).padStart(2, '0')}`;
};

export default function TrimPanel({ sourceUrl, duration, allowed, byMinutes, range, onRange, sizeNote }) {
  const { tr } = useI18n();
  const videoRef = useRef(null);
  const { start, end } = range;
  const len = end - start;
  const step = duration > 1800 ? 5 : 1;

  // show the frame where the chosen part starts
  useEffect(() => {
    const v = videoRef.current;
    if (v && Number.isFinite(start)) { try { v.currentTime = start + 0.05; } catch (e) { /* not ready */ } }
  }, [start]);

  const setStart = (s) => {
    const ns = Math.min(Math.max(0, s), Math.max(0, duration - 1));
    let ne = Math.max(end, ns + 1);
    if (ne - ns > allowed) ne = ns + allowed;
    onRange({ start: ns, end: Math.min(duration, ne) });
  };
  const setEnd = (e) => {
    const ne = Math.min(Math.max(1, e), duration);
    let ns = Math.min(start, ne - 1);
    if (ne - ns > allowed) ns = ne - allowed;
    onRange({ start: Math.max(0, ns), end: ne });
  };
  const pct = (t) => `${(100 * t) / duration}%`;

  return (
    <div className="mt-4 rounded-2xl border border-amber-200 bg-amber-50 p-3 sm:p-4" data-testid="trim-panel">
      <p className="text-sm font-semibold text-amber-800">{tr('Choose the part to use')}</p>
      <p className="mt-1 text-xs text-amber-800/90">
        {byMinutes
          ? tr('This video is {total} long, but you have {allowed} left. Only the part you choose is uploaded and used.', { total: clock(duration), allowed: clock(allowed) })
          : tr('This video is {total} long. A video can be at most {allowed}. Only the part you choose is uploaded and used.', { total: clock(duration), allowed: clock(allowed) })}
      </p>
      <div className="mt-3 flex flex-col gap-3 sm:flex-row">
        {sourceUrl && <video ref={videoRef} src={sourceUrl} muted playsInline preload="metadata" className="h-28 w-full rounded-xl bg-black object-contain sm:w-48" />}
        <div className="min-w-0 flex-1 space-y-2">
          <div className="relative h-3 rounded-full bg-amber-200/70" aria-hidden="true">
            <div className="absolute inset-y-0 rounded-full bg-violet-500" style={{ left: pct(start), width: pct(len) }} />
          </div>
          <label className="block text-xs text-ink-soft">
            <span className="flex justify-between"><span>{tr('Start')}</span><span className="font-mono">{clock(start)}</span></span>
            <input type="range" min="0" max={Math.max(0, duration - 1)} step={step} value={start} onChange={(e) => setStart(Number(e.target.value))} className="w-full accent-violet-500" aria-label={tr('Start')} />
          </label>
          <label className="block text-xs text-ink-soft">
            <span className="flex justify-between"><span>{tr('End')}</span><span className="font-mono">{clock(end)}</span></span>
            <input type="range" min="1" max={duration} step={step} value={end} onChange={(e) => setEnd(Number(e.target.value))} className="w-full accent-violet-500" aria-label={tr('End')} />
          </label>
          <div className="flex flex-wrap gap-2">
            {[[-10, '-10 s'], [-1, '-1 s'], [1, '+1 s'], [10, '+10 s']].map(([d, label]) => (
              <button key={label} type="button" onClick={() => { const s = Math.min(Math.max(0, start + d), Math.max(0, duration - len)); onRange({ start: s, end: s + len }); }}
                className="rounded-full bg-white px-3 py-1 text-xs font-medium text-violet-700 shadow-sm active:scale-95">{label}</button>
            ))}
          </div>
          <p className="text-xs font-semibold text-violet-700">{tr('Using {from} → {to} ({len})', { from: clock(start), to: clock(end), len: clock(len) })}</p>
        </div>
      </div>
      {sizeNote && <p className="mt-2 text-xs text-amber-800/90">{sizeNote}</p>}
    </div>
  );
}
