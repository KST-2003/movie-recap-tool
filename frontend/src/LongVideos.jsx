import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';

// Pro "Long video" films (backend/long_video.py) at the top of My videos: progress of the parts, then the joined video.
// The phone app may have been closed while the parts uploaded / were made: this is where the user finds the result.
export default function LongVideos({ apiBase, refreshKey, active = true }) {
  const { tr, trs } = useI18n();
  const [items, setItems] = useState([]);
  const [error, setError] = useState('');
  const abs = (u) => (u && !u.startsWith('http') ? apiBase + u : u);

  const load = () => axios.get(`${apiBase}/api/long`).then((r) => { setItems((r.data?.items || []).filter((v) => v && Array.isArray(v.parts))); setError(""); })
    .catch(() => { /* older server: no Long videos */ });
  useEffect(() => { if (active) load(); }, [apiBase, refreshKey, active]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {   // refresh while one is still being made
    if (!active || !items.some((v) => ['uploading', 'processing', 'joining'].includes(v.status))) return undefined;
    const t = setInterval(load, 8000);
    return () => clearInterval(t);
  }, [active, items]);   // eslint-disable-line react-hooks/exhaustive-deps

  const act = async (fn) => { try { await fn(); await load(); } catch (e) { setError(trs(e.response?.data?.detail) || e.message); } };
  if (!items.length) return null;
  return (
    <div className="rounded-3xl bg-white shadow-card p-4 space-y-3" data-testid="long-videos">
      <h3 className="font-bold text-ink">{tr('Long videos')}</h3>
      {error && <p className="text-xs text-rose-600">{error}</p>}
      {items.map((v) => {
        const done = v.parts.filter((p) => p.status === 'done').length;
        const busy = ['uploading', 'processing', 'joining'].includes(v.status);
        return (
          <div key={v.id} className="rounded-2xl bg-violet-50 p-3 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold text-ink break-words">{v.title}</span>
              <span className="text-xs text-ink-soft">{tr('{m} min · {n} parts', { m: Math.round(v.seconds / 60), n: v.parts.length })}</span>
            </div>
            {busy && (
              <>
                <div className="h-2 rounded-full bg-white overflow-hidden"><div className="h-full bg-violet-500" style={{ width: `${v.progress}%` }} /></div>
                <p className="text-xs text-ink-soft">{v.status === 'joining' ? tr('Joining the parts') : tr('{d} of {n} parts done', { d: done, n: v.parts.length })}</p>
                <button type="button" onClick={() => act(() => axios.post(`${apiBase}/api/long/${v.id}/cancel`))} className="text-xs text-rose-600 underline">{tr('Cancel')}</button>
              </>
            )}
            {v.status === 'error' && (
              <p className="text-xs text-rose-700">{tr('Part {i} could not be made. Open the video again on the Create page to upload that part again, or contact the admin.', { i: (v.failed_parts[0] ?? 0) + 1 })}</p>
            )}
            {v.status === 'done' && v.video_url && (
              <div className="space-y-2">
                <video src={abs(v.video_url)} controls playsInline className="w-full max-h-80 rounded-xl bg-black" />
                <div className="flex flex-wrap gap-2 text-sm">
                  <a href={abs(v.download_url)} className="px-3 py-1.5 rounded-2xl bg-violet-500 text-white font-semibold">{tr('Download video')}</a>
                  {v.subtitle_url && <a href={abs(v.subtitle_url)} className="px-3 py-1.5 rounded-2xl bg-white text-violet-700 font-semibold">{tr('Download subtitles')}</a>}
                  <button type="button" onClick={() => window.confirm(tr('Delete this video and its files now? This cannot be undone.')) && act(() => axios.delete(`${apiBase}/api/long/${v.id}`))}
                    className="px-3 py-1.5 rounded-2xl bg-white text-rose-600 font-semibold">{tr('Delete')}</button>
                </div>
              </div>
            )}
            {v.expired && <p className="text-xs text-ink-soft">{tr('This video is no longer kept on the server.')}</p>}
          </div>
        );
      })}
    </div>
  );
}
