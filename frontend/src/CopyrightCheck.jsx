import React, { useCallback, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';

// Copyright check of a finished video (backend copyright_check.py): songs in the sound, logos / watermarks in the picture and the
// settings the video was made with -> Low / Medium / High risk. An estimate only: the platforms' own checks are the final word.
const LEVEL = {
  low: { text: 'Low risk', cls: 'bg-emerald-50 text-emerald-700 ring-emerald-200', dot: 'bg-emerald-500' },
  medium: { text: 'Medium risk', cls: 'bg-amber-50 text-amber-800 ring-amber-200', dot: 'bg-amber-500' },
  high: { text: 'High risk', cls: 'bg-rose-50 text-rose-700 ring-rose-200', dot: 'bg-rose-500' },
};
const KIND = {
  tv_logo: 'TV or streaming logo',
  platform_watermark: "Another app's watermark",
  channel_name: 'Channel name on the picture',
  brand_logo: 'Brand logo',
};
const SETTING = {
  sound_all: "The video keeps the film's whole original sound. Its music can be claimed.",
  sound_under_voice: "The film's original sound is kept quietly under the voice. Its music can still be matched.",
  sound_music: "The film's music and sound effects are kept (only the speech was removed). The music can be matched.",
  subtitles_not_blurred: 'The original subtitles are not blurred.',
};
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const fmtCredits = (n) => Number(n || 0).toLocaleString('en-US', { maximumFractionDigits: 2 });

export default function CopyrightCheck({ apiBase, jobId }) {
  const { tr, trs } = useI18n();
  const [view, setView] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const timer = useRef(null);

  const load = useCallback(async () => {
    try {
      const r = await axios.get(`${apiBase}/api/jobs/${jobId}/copyright-check`);
      setView(r.data);
      return r.data;
    } catch (e) { return null; }
  }, [apiBase, jobId]);

  useEffect(() => { load(); return () => clearTimeout(timer.current); }, [load]);
  useEffect(() => {
    clearTimeout(timer.current);
    if (view && (view.status === 'queued' || view.status === 'running')) timer.current = setTimeout(load, 3000);
  }, [view, load]);

  const start = async () => {
    if (busy) return;
    setBusy(true); setError('');
    try { const r = await axios.post(`${apiBase}/api/jobs/${jobId}/copyright-check`); setView(r.data); }
    catch (e) {
      const code = e?.response?.status;
      const detail = e?.response?.data?.detail;
      setError([402, 409, 410, 429, 503].includes(code) && typeof detail === 'string' ? trs(detail)
        : tr('We could not complete this just now. Our team has been notified. Please try again a little later.'));
    } finally { setBusy(false); }
  };

  if (!view) return null;
  const running = view.status === 'queued' || view.status === 'running';
  const done = view.status === 'done';
  const lv = LEVEL[view.level] || LEVEL.low;
  const songs = (done && view.music?.songs) || [];
  const items = (done && view.picture?.items) || [];
  const notes = (done && view.settings) || [];
  const button = (label) => (
    <button type="button" onClick={start} disabled={busy || running}
      className="mt-3 rounded-full bg-violet-500 px-4 py-2 text-sm font-semibold text-white shadow-md hover:bg-violet-600 disabled:opacity-50">
      {tr(label, { n: fmtCredits(view.credits) })}
    </button>
  );

  return (
    <div className="w-full max-w-md rounded-2xl border border-violet-100 bg-white p-4 text-left shadow-card animate-rise" data-testid="copyright-check">
      <p className="text-sm font-semibold text-ink">{tr('Copyright check')}</p>
      <p className="mt-0.5 text-xs text-ink-soft">{tr('Before you post on YouTube, TikTok or Facebook: we look for known songs in the sound, logos and watermarks in the picture, and settings that raise the risk.')}</p>

      {view.status === 'none' && button('Check copyright · {n} credits')}

      {running && (
        <div className="mt-3">
          <p className="text-xs text-ink-soft">{tr('Checking your video…')}</p>
          <div className="mt-1 h-2 w-full overflow-hidden rounded-full bg-violet-100">
            <div className="h-full rounded-full bg-violet-500 transition-all" style={{ width: `${Math.max(5, view.progress || 0)}%` }} />
          </div>
        </div>
      )}

      {view.status === 'error' && (<>
        <p className="mt-3 text-xs text-rose-600">{trs(view.error)}</p>
        {button('Check again · {n} credits')}
      </>)}

      {done && (
        <div className="mt-3 space-y-3">
          <span className={`inline-flex items-center gap-2 rounded-full px-3 py-1 text-sm font-semibold ring-1 ${lv.cls}`}>
            <span className={`h-2.5 w-2.5 rounded-full ${lv.dot}`} />{tr(lv.text)}
          </span>

          <div>
            <p className="text-xs font-semibold text-ink">{tr('Music')}</p>
            {!view.music?.checked
              ? <p className="text-xs text-ink-soft">{tr('Songs could not be checked right now.')}</p>
              : songs.length === 0
                ? <p className="text-xs text-emerald-700">{tr('No known songs found.')}</p>
                : <ul className="mt-1 space-y-1">
                  {songs.map((s, i) => (
                    <li key={i} className="text-xs text-rose-700">🎵 <b>{s.title || tr('Unknown title')}</b>{s.artist ? ` · ${s.artist}` : ''}
                      <span className="text-ink-soft"> · {s.ranges.map((r) => `${clock(r[0])}–${clock(r[1])}`).join(', ')}</span></li>
                  ))}
                </ul>}
          </div>

          <div>
            <p className="text-xs font-semibold text-ink">{tr('Picture')}</p>
            {!view.picture?.checked
              ? <p className="text-xs text-ink-soft">{tr('The picture could not be checked.')}</p>
              : items.length === 0
                ? <p className="text-xs text-emerald-700">{tr('No logos or watermarks found.')}</p>
                : <ul className="mt-1 space-y-1">
                  {items.map((it, i) => (
                    <li key={i} className="text-xs text-amber-800">🖼 {tr(KIND[it.kind] || it.kind)}{it.what ? `: ${it.what}` : ''}
                      <span className="text-ink-soft">{it.at != null ? ` · ${clock(it.at)}` : ''}</span></li>
                  ))}
                </ul>}
          </div>

          {notes.length > 0 && (
            <div>
              <p className="text-xs font-semibold text-ink">{tr('Settings')}</p>
              <ul className="mt-1 space-y-1">
                {notes.map((n) => <li key={n.id} className="text-xs text-ink-soft">• {tr(SETTING[n.id] || n.id)}</li>)}
              </ul>
            </div>
          )}

          <p className="rounded-xl bg-violet-50 p-2.5 text-[11px] leading-relaxed text-ink-soft">
            {tr("This is an estimate. Before posting, upload the video as Private or Unlisted on YouTube and look at 'Checks'. The film footage itself can still be claimed by its owner.")}
          </p>
          {button('Check again · {n} credits')}
        </div>
      )}
      {error && <p className="mt-2 text-xs text-rose-600">{error}</p>}
    </div>
  );
}
