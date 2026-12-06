import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';
import { isNative, saveToDevice } from './native.js';

// Library > Thumbnails (moved out of Profile 2026-12-06) (owner, 2026-12-04): every finished Thumbnail Maker request, newest first. Files are kept like videos
// (14 days); a request whose files are gone is not listed.
export default function MyThumbnails({ apiBase, active = true, onMake, heading = true }) {
  const { tr } = useI18n();
  const [items, setItems] = useState(null);
  const [viewer, setViewer] = useState(null);
  useEffect(() => {
    if (!active) return;
    axios.get(`${apiBase}/api/thumbnails`).then((r) => setItems((r.data.items || []).filter((t) => t.status === 'done' && t.files?.length))).catch(() => setItems([]));
  }, [apiBase, active]);
  const save = (f, i) => {
    if (isNative) saveToDevice(`${apiBase}${f.download_url}`, `recat-thumbnail-${i + 1}.jpg`, tr('Save thumbnail'));
    else window.open(`${apiBase}${f.download_url}`, '_blank');
  };
  return (
    <div className="stagger mx-auto max-w-3xl space-y-4" data-testid="my-thumbnails">
      <div className="flex items-end justify-between gap-3">
        {heading ? <h1 className="text-lg font-bold text-ink sm:text-xl">{tr('My Thumbnails')}</h1> : <span />}
        {onMake && <button type="button" onClick={onMake} className="shrink-0 rounded-2xl bg-violet-500 px-4 py-2.5 text-sm font-semibold text-white shadow-pop">+ {tr('Make thumbnails')}</button>}
      </div>
      {items === null && <p className="text-sm text-ink-soft">…</p>}
      {items && !items.length && <p className="rounded-2xl bg-white p-4 text-sm text-ink-soft shadow-card">{tr('No thumbnails yet.')}</p>}
      {(items || []).map((t) => (
        <section key={t.id} className="space-y-2 rounded-2xl border border-violet-100 bg-white p-3 shadow-card">
          <div className="flex items-center justify-between gap-2 text-xs text-ink-soft">
            <span className="truncate font-semibold text-ink">{t.title || tr('No title')}</span>
            <span className="shrink-0">{t.created_at ? new Date(t.created_at).toLocaleDateString([], { month: 'short', day: 'numeric' }) : ''}</span>
          </div>
          <div className="grid grid-cols-3 gap-2">
            {t.files.map((f, i) => (
              <div key={f.url} className="space-y-1">
                <button type="button" onClick={() => setViewer(f)} className="block w-full overflow-hidden rounded-xl bg-violet-50">
                  <img src={`${apiBase}${f.url}`} alt={tr('Thumbnail {n}', { n: i + 1 })} loading="lazy" className="aspect-[9/16] w-full object-cover" />
                </button>
                <button type="button" onClick={() => save(f, i)} className="w-full rounded-xl bg-violet-100 py-1.5 text-xs font-semibold text-violet-700">{tr('Download')}</button>
              </div>
            ))}
          </div>
        </section>
      ))}
      {items && items.length > 0 && <p className="px-1 text-[11px] text-ink-faint">{tr('Thumbnails are kept for 14 days. Download the ones you want to keep.')}</p>}
      {viewer && (
        <div role="dialog" aria-modal="true" onClick={() => setViewer(null)} className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-4">
          <img src={`${apiBase}${viewer.url}`} alt="" className="max-h-full max-w-full rounded-xl" />
        </div>
      )}
    </div>
  );
}
