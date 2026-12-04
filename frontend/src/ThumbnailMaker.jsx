import React, { useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';
import { isNative, saveToDevice } from './native.js';

// Thumbnail Maker (owner, 2026-12-04): the user picks a video (up to 30 minutes), types a caption or leaves it empty, and may let us
// write a Burmese title. The server makes 3 movie-poster thumbnails (backend/thumbnails.py) for a fixed number of credits.
// A file over the upload limit is made smaller on this device first (prepareUpload.js, loaded only then).
const MAX_MB = 200;

function readDuration(file) {
  return new Promise((resolve) => {
    const v = document.createElement('video');
    v.preload = 'metadata';
    const url = URL.createObjectURL(file);
    const done = (d) => { URL.revokeObjectURL(url); resolve(d); };
    v.onloadedmetadata = () => done(Number.isFinite(v.duration) ? v.duration : 0);
    v.onerror = () => done(0);
    v.src = url;
  });
}

export default function ThumbnailMaker({ apiBase, onOpenAll }) {
  const { tr } = useI18n();
  const [info, setInfo] = useState(null);
  const [file, setFile] = useState(null);
  const [caption, setCaption] = useState('');
  const [wish, setWish] = useState('');
  const [auto, setAuto] = useState(true);
  const [busy, setBusy] = useState('');
  const [pct, setPct] = useState(0);
  const [error, setError] = useState('');
  const [current, setCurrent] = useState(null);
  const [viewer, setViewer] = useState(null);
  const [shown, setShown] = useState(0);   // the bar: the server's percent, creeping slowly between its steps so it never looks stuck
  const poll = useRef(null);
  const abort = useRef(null);

  const load = () => axios.get(`${apiBase}/api/thumbnails`).then((r) => {
    setInfo(r.data);
    const running = (r.data.items || []).find((t) => t.status === 'queued' || t.status === 'running');
    if (running) follow(running.id);
    else if (!current && r.data.items?.length) setCurrent(r.data.items[0]);
  }).catch(() => {});
  useEffect(() => { load(); return () => clearInterval(poll.current); }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  const follow = (id) => {
    clearInterval(poll.current);
    const tick = () => axios.get(`${apiBase}/api/thumbnails/${id}`).then((r) => {
      setCurrent(r.data);
      if (r.data.status === 'done' || r.data.status === 'error') { clearInterval(poll.current); setBusy(''); load(); }
    }).catch(() => {});
    tick();
    poll.current = setInterval(tick, 3000);
  };

  const pick = async (f) => {
    setError('');
    if (!f) { setFile(null); return; }
    const d = await readDuration(f);
    if (d > (info?.max_minutes || 30) * 60 + 5) { setError(tr('Thumbnails can be made from videos up to 30 minutes long.')); setFile(null); return; }
    setFile({ f, d });
  };

  const make = async () => {
    if (!file) return;
    setError(''); setPct(0);
    let upload = file.f;
    try {
      if (upload.size > MAX_MB * 1024 * 1024) {
        setBusy('shrink');
        const { prepareVideo } = await import('./prepareUpload.js');
        upload = await prepareVideo(upload, { duration: file.d, maxBytes: MAX_MB * 1024 * 1024, onProgress: (_s, f) => setPct(Math.round(f * 100)) });
      }
      setBusy('upload'); setPct(0);
      const form = new FormData();
      form.append('video', upload, upload.name || 'video.mp4');
      form.append('caption', caption.trim());
      form.append('auto_caption', auto ? 'true' : 'false');
      if (wish.trim()) form.append('prompt', wish.trim());
      abort.current = new AbortController();
      const r = await axios.post(`${apiBase}/api/thumbnails`, form, { signal: abort.current.signal,
        onUploadProgress: (e) => e.total && setPct(Math.round((e.loaded / e.total) * 100)) });
      setBusy('making');
      setCurrent(r.data);
      follow(r.data.id);
    } catch (e) {
      setBusy('');
      if (e?.code === 'ERR_CANCELED') return;
      if (e?.tooBig) { setError(tr('This video is too big for this device to make smaller. Please choose a smaller file.')); return; }
      const d = e?.response?.data?.detail;
      setError(typeof d === 'string' ? tr(d) : tr('Something went wrong. Please try again.'));
    }
  };

  const running = busy === 'making' || current?.status === 'queued' || current?.status === 'running';
  const serverPct = current?.progress || 0;
  useEffect(() => {
    if (!running) { setShown(0); return undefined; }
    const t = setInterval(() => setShown((v) => {
      const base = Math.max(v, serverPct);
      const cap = Math.min(97, serverPct + (serverPct >= 40 ? 18 : 12));   // never runs far ahead of the server
      return base < cap ? Math.min(cap, base + 0.4) : base;
    }), 1000);
    return () => clearInterval(t);
  }, [running, serverPct]);
  const save = (f, i) => {
    if (isNative) saveToDevice(`${apiBase}${f.download_url}`, `recat-thumbnail-${i + 1}.jpg`, tr('Save thumbnail'));
    else window.open(`${apiBase}${f.download_url}`, '_blank');
  };

  return (
    <div className="space-y-4 rounded-2xl border border-violet-100 bg-white p-4 shadow-card" data-testid="thumbnail-maker">
      <div>
        <p className="text-sm font-semibold text-ink">{tr('Thumbnail Maker')}</p>
        <p className="mt-0.5 text-xs text-ink-soft">{tr('Choose a video (up to 30 minutes). We make 3 movie-poster thumbnails from it, with a Burmese title if you want one.')}</p>
      </div>

      <label className="block text-xs font-medium text-ink-soft">{tr('Video')}
        <input type="file" accept="video/*" disabled={!!busy || running} onChange={(e) => pick(e.target.files?.[0])}
          className="mt-1 block w-full text-sm text-ink file:mr-3 file:rounded-xl file:border-0 file:bg-violet-100 file:px-3 file:py-2 file:text-sm file:font-semibold file:text-violet-700" />
      </label>
      <label className="block text-xs font-medium text-ink-soft">{tr('Caption (leave empty for none)')}
        <input type="text" maxLength={60} value={caption} onChange={(e) => setCaption(e.target.value)} disabled={!!busy || running}
          placeholder={tr('Your title, e.g. the drama name')}
          className="mt-1 w-full rounded-xl border border-violet-200 bg-white px-3 py-2 text-base text-ink sm:text-sm" />
      </label>
      <label className="block text-xs font-medium text-ink-soft">{tr('Describe your poster (optional)')}
        <textarea rows={2} maxLength={300} value={wish} onChange={(e) => setWish(e.target.value)} disabled={!!busy || running}
          placeholder={tr('e.g. the hero holding a sword, red sky, the villain behind him')}
          className="mt-1 w-full resize-none rounded-xl border border-violet-200 bg-white px-3 py-2 text-base text-ink sm:text-sm" />
      </label>
      <label className="flex items-center gap-2 text-sm text-ink">
        <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} disabled={!!busy || running} className="h-4 w-4 accent-violet-500" />
        {tr('Write a Burmese title for me when the caption is empty')}
      </label>

      {error && <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}

      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={make} disabled={!file || !!busy || running}
          className="btn-candy rounded-2xl px-5 py-2.5 text-sm font-semibold text-white shadow-pop disabled:opacity-40">
          {tr('Make 3 thumbnails')}{info ? ` · ${tr('uses {n} credits', { n: info.credits })}` : ''}
        </button>
        {busy === 'upload' && <button type="button" onClick={() => abort.current?.abort()} className="text-sm text-ink-soft underline">{tr('Cancel')}</button>}
      </div>
      {(busy === 'shrink' || busy === 'upload' || running) && (() => {
        const pctNow = running && busy !== 'upload' && busy !== 'shrink' ? Math.round(Math.max(shown, serverPct)) : pct;
        const label = busy === 'shrink' ? tr('Making the video smaller on this device') : busy === 'upload' ? tr('Uploading') : tr(current?.stage || 'Queued');
        return (
          <div className="space-y-1.5 rounded-2xl bg-violet-50 p-3" data-testid="thumb-progress">
            <div className="flex items-center justify-between text-xs font-semibold text-violet-700"><span>{label}</span><span>{pctNow}%</span></div>
            <div className="h-2.5 overflow-hidden rounded-full bg-white">
              <div className="h-full rounded-full bg-gradient-to-r from-violet-500 to-pink-400 transition-all duration-700" style={{ width: `${Math.max(3, pctNow)}%` }} />
            </div>
            {running && busy !== 'upload' && busy !== 'shrink' && <p className="text-[11px] text-ink-soft">{tr('this takes about 1-3 minutes')}</p>}
          </div>
        );
      })()}

      {current?.status === 'error' && <p className="rounded-xl bg-amber-50 px-3 py-2 text-sm text-amber-800">{tr(current.error || 'Something went wrong. Please try again.')}</p>}
      {current?.status === 'done' && current.files?.length > 0 && (
        <div className="grid grid-cols-3 gap-2" data-testid="thumb-results">
          {current.files.map((f, i) => (
            <div key={f.url} className="space-y-1">
              <button type="button" onClick={() => setViewer(f)} className="block w-full overflow-hidden rounded-xl bg-violet-50">
                <img src={`${apiBase}${f.url}`} alt={tr('Thumbnail {n}', { n: i + 1 })} className="aspect-[9/16] w-full object-cover" />
              </button>
              <button type="button" onClick={() => save(f, i)} className="w-full rounded-xl bg-violet-100 py-1.5 text-xs font-semibold text-violet-700">{tr('Download')}</button>
            </div>
          ))}
        </div>
      )}
      {current?.status === 'done' && onOpenAll && (
        <button type="button" onClick={onOpenAll} className="text-xs font-semibold text-violet-600 hover:underline">{tr('Saved in Profile › My Thumbnails')} →</button>
      )}
      {viewer && (
        <div role="dialog" aria-modal="true" onClick={() => setViewer(null)} className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-4">
          <img src={`${apiBase}${viewer.url}`} alt="" className="max-h-full max-w-full rounded-xl" />
        </div>
      )}
    </div>
  );
}
