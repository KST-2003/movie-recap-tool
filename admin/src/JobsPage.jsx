import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { StopCircle as CircleStop, Search } from 'lucide-react';
import { useI18n } from './i18n.jsx';
import { errText, fmtTime, Badge, Card, btnGhost, field, Pager, Sheet, useApi, ErrorBox } from './ui.jsx';
import JobDetail from './JobDetail.jsx';

const STATUS_FILTERS = ['', 'queued', 'running', 'done', 'error', 'cancelled'];
// what was made (owner, 2026-12-06): one chip per kind; Thumbnails come from their own table
const KIND_FILTERS = [['', 'All kinds'], ['recap', 'Recap'], ['full', 'Full movie'], ['story', 'Story recap'], ['subtitles', 'Subtitles only'], ['edit', 'Edits'], ['thumbnails', 'Thumbnails']];
const KIND_LABEL = { recap: 'Recap', full: 'Full movie', story: 'Story recap', subtitles: 'Subtitles only', edit: 'Edit / re-render', thumbnails: 'Thumbnails' };

function ThumbDetail({ t, onClose }) {   // a Thumbnail Maker request: the pictures, what was asked, the error and the log
  const { tr } = useI18n();
  return (
    <Sheet title={`${tr('Thumbnails')} · ${t.email}`} onClose={onClose} wide>
      <div className="space-y-3 text-sm">
        <div className="flex flex-wrap items-center gap-2 text-xs text-ink-soft"><Badge status={t.status} /><span>{fmtTime(t.created_at)}</span><span>· {t.credits} {tr('credits')}</span>
          {t.cost_thb != null && <span>· {t.cost_thb} THB</span>}{t.run_seconds != null && <span>· {Math.round(t.run_seconds)} s</span>}</div>
        {(t.caption || t.title) && <p><b>{tr('Caption')}:</b> {t.caption || t.title}</p>}
        {t.prompt && <p><b>{tr('Description')}:</b> {t.prompt}</p>}
        {t.error && <p className="rounded-2xl bg-rose-50 p-3 text-rose-600">{t.error}</p>}
        {t.files?.length ? (
          <div className="grid grid-cols-3 gap-2">{t.files.map((f, i) => <a key={i} href={f.url} target="_blank" rel="noreferrer"><img src={f.url} alt="" className="w-full rounded-xl border border-violet-100" /></a>)}</div>
        ) : <p className="text-xs text-ink-faint">{tr('No pictures (failed, or already removed).')}</p>}
        {t.log?.length > 0 && <pre className="max-h-64 overflow-auto rounded-2xl bg-violet-50 p-3 text-[11px] leading-snug text-ink-soft">{t.log.join('\n')}</pre>}
      </div>
    </Sheet>
  );
}

// Marks from the phone side (2026-12-13): the app showed the user an error, the phone's own render failed, or this is the server's free copy.
function PhoneFlags({ j, tr }) {
  return (
    <>
      {j.user_saw_error > 0 && <span className="inline-block max-w-full truncate whitespace-nowrap rounded-full bg-red-500/10 px-2 py-0.5 text-[11px] font-semibold text-rose-600" title={tr('The user was shown an error')}>⚠ {tr('User saw an error')}</span>}
      {j.device_failed && <span className="inline-block max-w-full truncate whitespace-nowrap rounded-full bg-amber-50 px-2 py-0.5 text-[11px] text-amber-700" title={tr('Phone render failed')}>{tr('Phone render failed')}</span>}
      {j.copy_of && <span className="inline-block max-w-full truncate whitespace-nowrap rounded-full bg-violet-50 px-2 py-0.5 text-[11px] text-ink-soft" title={tr('Server copy')}>{tr('Server copy')}</span>}
    </>
  );
}

export default function JobsPage({ userFilter, clearUser }) {
  const { tr, trs } = useI18n();
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);
  const [actionError, setActionError] = useState('');
  const [openId, setOpenId] = useState(null);
  const [openThumb, setOpenThumb] = useState(null);
  const [kind, setKind] = useState('');
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  useEffect(() => { const t = setTimeout(() => { setQuery(q.trim()); setPage(1); }, 300); return () => clearTimeout(t); }, [q]);
  const url = `/api/admin/jobs?page=${page}${status ? `&status=${status}` : ''}${kind ? `&kind=${kind}` : ''}${query ? `&q=${encodeURIComponent(query)}` : ''}${userFilter ? `&user_id=${userFilter.id}` : ''}`;
  const open = (j) => (j.kind === 'thumbnails' ? setOpenThumb(j) : setOpenId(j.id));
  const { data, error, loading, reload } = useApi(url, { every: 8000 });
  const items = data?.items || [];

  const fmtDur = (s) => (s == null ? '–' : s >= 60 ? tr('{m}m {s}s', { m: Math.floor(s / 60), s: Math.round(s % 60) }) : tr('{s}s', { s: Math.round(s) }));
  const cancel = async (id) => {
    setActionError('');
    try { await axios.post(`/api/admin/jobs/${id}/cancel`); reload(); } catch (e) { setActionError(errText(e)); }
  };
  const mode = (j) => tr(KIND_LABEL[j.kind] || j.mode || '');
  const Stage = ({ j }) => (j.status === 'error' && j.error
    ? <span className="text-rose-600" title={j.error}>{trs(j.error)}</span>
    : <span className="text-ink-soft">{j.status === 'running' ? `${j.progress}% · ${trs(j.stage)}` : trs(j.stage)}</span>);
  const CancelBtn = ({ j }) => ['queued', 'running'].includes(j.status)
    ? <button className={`${btnGhost} !px-2.5 !py-1.5 text-rose-600`} onClick={(e) => { e.stopPropagation(); cancel(j.id); }}><CircleStop size={14} />{tr('Cancel')}</button> : null;

  return (
    <div>
      {userFilter && (
        <div className="mb-3 flex items-center justify-between gap-2 rounded-2xl bg-violet-500/10 px-3 py-2 text-sm text-violet-600">
          <span className="truncate">{tr('Videos of {email}', { email: userFilter.email })}</span><button className="flex-shrink-0 underline" onClick={clearUser}>{tr('Show all')}</button>
        </div>
      )}
      <div className="relative mb-3">
        <Search size={15} className="absolute left-3 top-2.5 text-ink-faint" />
        <input className={`${field} pl-9`} placeholder={tr('Search username…')} value={q} onChange={(e) => setQ(e.target.value)} data-testid="jobs-search" />
      </div>
      <div className="-mx-4 mb-2 flex gap-2 overflow-x-auto px-4 pb-1 md:mx-0 md:px-0">
        {KIND_FILTERS.map(([k, label]) => (
          <button key={k || 'all-kinds'} onClick={() => { setKind(k); setPage(1); }}
            className={`flex-shrink-0 rounded-full border px-3 py-1.5 text-xs font-medium ${kind === k ? 'border-violet-500 bg-violet-500 text-white' : 'border-violet-200 bg-white text-violet-700 hover:bg-violet-50'}`}>{tr(label)}</button>
        ))}
      </div>
      <div className="-mx-4 mb-3 flex gap-2 overflow-x-auto px-4 pb-1 md:mx-0 md:px-0">
        {STATUS_FILTERS.map((s) => (
          <button key={s || 'all'} onClick={() => { setStatus(s); setPage(1); }}
            className={`flex-shrink-0 rounded-full px-3 py-1.5 text-xs ${status === s ? 'bg-violet-500 text-white' : 'bg-violet-50 text-ink-soft hover:bg-violet-100'}`}>{tr(s || 'all')}</button>
        ))}
      </div>
      <ErrorBox error={error || actionError} onRetry={reload} />
      <Card className="overflow-hidden !p-0">
        <table className="hidden w-full table-fixed text-sm md:table">
          <thead className="bg-white text-left text-xs text-ink-soft">
            <tr><th className="w-44 px-4 py-3">{tr('Status')}</th><th className="w-1/4 px-4 py-3">{tr('User')}</th><th className="px-4 py-3">{tr('Stage / error')}</th><th className="w-24 px-4 py-3">{tr('Length')}</th><th className="w-24 px-4 py-3">{tr('Took')}</th><th className="w-36 px-4 py-3">{tr('Started')}</th><th className="w-28 px-4 py-3" /></tr>
          </thead>
          <tbody className="divide-y divide-violet-100">
            {items.map((j) => (
              <tr key={j.id} className="cursor-pointer hover:bg-violet-50/40" onClick={() => open(j)}>
                <td className="px-4 py-3"><div className="flex flex-col items-start gap-1"><Badge status={j.status} /><PhoneFlags j={j} tr={tr} /></div></td>
                <td className="px-4 py-3"><div className="truncate" title={j.email}>{j.email}</div><div className="text-[11px] text-ink-faint">{mode(j)}</div></td>
                <td className="px-4 py-3"><div className="line-clamp-2 break-words text-xs"><Stage j={j} /></div></td>
                <td className="px-4 py-3 text-ink-soft">{j.video_minutes ? tr('{n} min', { n: j.video_minutes }) : '–'}{j.cost_thb != null && <span className="block text-xs text-ink-faint">{j.cost_thb} THB{j.cost_complete ? '' : ' *'}</span>}</td>
                <td className="px-4 py-3 text-ink-soft">{fmtDur(j.run_seconds)}</td>
                <td className="px-4 py-3 text-ink-soft">{fmtTime(j.created_at)}</td>
                <td className="px-4 py-3 text-right"><CancelBtn j={j} /></td>
              </tr>
            ))}
          </tbody>
        </table>
        <ul className="divide-y divide-violet-100 md:hidden">
          {items.map((j) => (
            <li key={j.id} className="cursor-pointer p-4 active:bg-violet-50/40" onClick={() => open(j)}>
              <div className="flex items-center justify-between gap-2"><span className="flex flex-wrap items-center gap-1"><Badge status={j.status} /><PhoneFlags j={j} tr={tr} /></span><span className="text-xs text-ink-faint">{fmtTime(j.created_at)}</span></div>
              <div className="mt-1.5 break-all text-sm">{j.email} <span className="text-xs text-ink-faint">· {mode(j)}</span></div>
              <div className="mt-0.5 break-words text-xs"><Stage j={j} /></div>
              <div className="mt-2 flex items-center justify-between gap-2 text-xs text-ink-soft">
                <span className="min-w-0">{[j.video_minutes ? tr('{n} min video', { n: j.video_minutes }) : '', j.run_seconds ? tr('took {t}', { t: fmtDur(j.run_seconds) }) : '', j.cost_thb != null ? `${j.cost_thb} THB${j.cost_complete ? '' : ' *'}` : '', mode(j)].filter(Boolean).join(' · ')}</span>
                <CancelBtn j={j} />
              </div>
            </li>
          ))}
        </ul>
        {!items.length && <p className="p-6 text-center text-sm text-ink-faint">{loading ? tr('Loading…') : tr('No videos.')}</p>}
      </Card>
      {openId && <JobDetail key={openId} id={openId} onClose={() => setOpenId(null)} onOpenJob={setOpenId} />}
      {openThumb && <ThumbDetail t={openThumb} onClose={() => setOpenThumb(null)} />}
      {data && <Pager page={data.page} perPage={data.per_page} total={data.total} onPage={setPage} />}
    </div>
  );
}
