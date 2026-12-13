import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';
import { removeVideo, storedIds } from './deviceStore.js';
import LongVideos from './LongVideos.jsx';
import MyThumbnails from './MyThumbnails.jsx';

// "My videos": every video the user made. The list is kept; the video file only for the keeping time (the owner sets the days).
const KIND = { recap: 'Recap voice-over', full: 'Full movie voice-over', subtitles: 'Subtitles only', edit: 'Edit / re-render' };
const fmt = (n) => (Math.round(n * 10) / 10).toLocaleString('en-US', { maximumFractionDigits: 1 });
const when = (iso) => new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
const daysLeft = (iso) => Math.max(0, Math.ceil((new Date(iso).getTime() - Date.now()) / 86400000));

// Library (owner, 2026-12-06): everything the user made, one tab per kind: Videos (incl. Long videos) and Thumbnails.
export default function HistoryPage({ apiBase, refreshKey, onOpen, onRedraw = null, active = true, tab = 'videos', onTab, onMakeThumb }) {
  const { tr, trs } = useI18n();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState('');
  const [onDevice, setOnDevice] = useState(new Set());   // videos made on this device that are in this browser's storage

  const load = () => axios.get(`${apiBase}/api/jobs?page=${page}&per_page=15`)
    .then(async (r) => { setOnDevice(await storedIds()); setData(r.data); setError(''); })
    .catch((e) => setError(trs(e.response?.data?.detail) || e.message));
  useEffect(() => { if (active) load(); }, [apiBase, refreshKey, page, active]);

  const remove = async (job) => {
    if (!window.confirm(tr('Delete this video and its files now? This cannot be undone.'))) return;
    setBusy(job.id);
    try { await axios.delete(`${apiBase}/api/jobs/${job.id}`); await removeVideo(job.id); await load(); }
    catch (e) { setError(trs(e.response?.data?.detail) || e.message); }
    finally { setBusy(''); }
  };

  const tabs = (
    <div className="space-y-3">
      <h2 className="text-xl font-bold text-ink">{tr('Library')}</h2>
      <div className="flex gap-2" role="tablist">
        {[['videos', 'Videos'], ['thumbs', 'Thumbnails']].map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} data-testid={`library-tab-${k}`} onClick={() => onTab?.(k)}
            className={`rounded-full px-4 py-1.5 text-sm font-semibold transition-colors ${tab === k ? 'bg-violet-500 text-white shadow-pop' : 'border border-violet-200 bg-white text-violet-600 hover:bg-violet-50'}`}>{tr(label)}</button>
        ))}
      </div>
    </div>
  );
  if (tab === 'thumbs') return (
    <div className="max-w-4xl mx-auto space-y-4">{tabs}<MyThumbnails apiBase={apiBase} active={active} onMake={onMakeThumb} heading={false} /></div>
  );
  if (error && !data) return <div className="max-w-4xl mx-auto p-4 rounded-2xl bg-rose-50/50 border border-rose-200 text-rose-600 text-sm">{error}</div>;
  if (!data) return <div className="max-w-4xl mx-auto text-sm text-ink-soft p-4">{tr('Loading…')}</div>;
  const pages = Math.max(1, Math.ceil(data.total / data.per_page));

  return (
    <div className="max-w-4xl mx-auto space-y-4 stagger">
      <div>
        {tabs}
        <p className="mt-2 text-xs text-ink-soft">
          {tr('Finished videos are kept for {n} days, then removed to save space. The list stays.', { n: data.keep_result_days })}{' '}
          {tr('You can edit a video for {n} days after you uploaded it.', { n: data.keep_source_days })}
        </p>
      </div>
      {error && <div className="p-3 rounded-2xl bg-rose-50/50 border border-rose-200 text-rose-600 text-sm">{error}</div>}
      <LongVideos apiBase={apiBase} refreshKey={refreshKey} active={active} />
      {data.items.length === 0 ? (
        <div className="rounded-2xl border border-violet-100 bg-white p-6 text-sm text-ink-soft">{tr('No videos yet.')}</div>
      ) : (
        <ul className="space-y-3 stagger">
          {data.items.map((j) => {
            const ok = j.status === 'done';
            const here = onDevice.has(j.id);                       // stored in this browser
            const available = j.video_available || here;
            const left = j.expires_at ? daysLeft(j.expires_at) : here ? daysLeft(new Date(new Date(j.created_at).getTime() + data.keep_result_days * 86400000).toISOString()) : null;
            return (
              <li key={j.id} className="rounded-2xl border border-violet-100 bg-white p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-semibold text-ink">{j.title || tr('Untitled video')}</p>
                    <p className="mt-0.5 text-xs text-ink-soft">
                      {when(j.created_at)} · {tr(KIND[j.kind] || j.kind)} · {fmt(j.minutes)} {tr('min')} · {j.aspect === 'original' ? tr('Original') : j.aspect}
                    </p>
                  </div>
                  <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs ${ok ? 'bg-emerald-50/50 text-emerald-700' : j.status === 'error' ? 'bg-rose-100/50 text-rose-600' : 'bg-violet-50 text-ink-soft'}`}>
                    {ok ? '✓ ' : j.status === 'error' ? '✕ ' : ''}{tr(j.status)}
                  </span>
                </div>
                {j.error && <p className="mt-2 text-xs text-rose-600">{trs(j.error)}</p>}
                {ok && (
                  <div className="mt-3 flex flex-wrap items-center gap-3">
                    {available ? (
                      <>
                        <button type="button" onClick={() => onOpen(!here && j.finished_by && j.finished_status === 'done' ? j.finished_by : j.id)} className="rounded-lg bg-violet-500 px-3 py-1.5 text-xs font-semibold hover:bg-violet-600 text-white">
                          {(j.can_edit || (here && j.editable)) ? tr('Open & edit') : tr('Open')}
                        </button>
                        <span className={`text-xs ${left <= 3 ? 'text-amber-700' : 'text-ink-soft'}`}>
                          {left <= 1 ? tr('Removed within a day: download it now') : tr('Kept for {n} more days', { n: left })}
                        </span>
                      </>
                    ) : j.finished_by && ['queued', 'running'].includes(j.finished_status) ? (
                      <span className="text-xs text-violet-600">{tr('The server is finishing this video now. It will open here when it is ready.')}</span>
                    ) : j.finished_by ? (
                      onRedraw && j.device && j.editable ? (
                        <>
                          <button type="button" onClick={() => onRedraw(j.id)} className="rounded-lg bg-violet-500 px-3 py-1.5 text-xs font-semibold hover:bg-violet-600 text-white">
                            {tr('Make it on my phone again')}
                          </button>
                          <span className="text-xs text-ink-soft">{tr('Free: no credits. Keep the screen open while it is made.')}</span>
                        </>
                      ) : <span className="text-xs text-ink-soft">{tr('The server could not finish this video. Upload the original again to make a new one.')}</span>
                    ) : (
                      j.device && j.editable && left === null && Date.now() - new Date(j.created_at).getTime() < data.keep_result_days * 86400000 ? (
                        // made for a phone that never drew it (app closed while the server worked): the server makes it now, free
                        <>
                          <button type="button" onClick={() => onOpen(j.id)} className="rounded-lg bg-violet-500 px-3 py-1.5 text-xs font-semibold hover:bg-violet-600 text-white">
                            {tr('Get my video')}
                          </button>
                          {onRedraw && (
                            <button type="button" onClick={() => onRedraw(j.id)} className="rounded-lg border border-violet-300 bg-white px-3 py-1.5 text-xs font-semibold text-violet-700 hover:bg-violet-50">
                              {tr('Make it on my phone again')}
                            </button>
                          )}
                          <span className="text-xs text-ink-soft">{onRedraw ? tr('Both are free: no credits.') : tr('The server will finish it for you, at no extra charge.')}</span>
                        </>
                      ) : <span className="text-xs text-ink-soft">{j.device && left === null && Date.now() - new Date(j.created_at).getTime() < data.keep_result_days * 86400000
                        ? tr('This video was made on another device and its copy did not reach the server.')
                        : tr('The video was removed after its keeping time. Upload the original again to make a new one.')}</span>
                    )}
                    <button type="button" disabled={busy === j.id} onClick={() => remove(j)} className="ml-auto text-xs text-ink-soft hover:text-rose-600 disabled:opacity-50">{tr('Delete')}</button>
                  </div>
                )}
                {!ok && j.status !== 'running' && j.status !== 'queued' && (
                  <div className="mt-3 flex"><button type="button" disabled={busy === j.id} onClick={() => remove(j)} className="ml-auto text-xs text-ink-soft hover:text-rose-600">{tr('Delete')}</button></div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {pages > 1 && (
        <div className="flex items-center justify-center gap-3 text-xs text-ink-soft">
          <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)} className="rounded-lg bg-violet-50 px-3 py-1.5 disabled:opacity-40">‹</button>
          <span>{page} / {pages}</span>
          <button type="button" disabled={page >= pages} onClick={() => setPage(page + 1)} className="rounded-lg bg-violet-50 px-3 py-1.5 disabled:opacity-40">›</button>
        </div>
      )}
    </div>
  );
}
