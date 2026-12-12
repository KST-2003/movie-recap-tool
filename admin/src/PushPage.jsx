import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { Eye, Search, Send, X } from 'lucide-react';
import { useI18n } from './i18n.jsx';
import { errText, fmtTime, Card, Sheet, btnPrimary, btnGhost, field, Pager, useApi, ErrorBox } from './ui.jsx';

// Push notifications to the phone app (backend/push.py). Compose on the left, history on the right.
// "All active users" = every active account that has the phone app with notifications allowed; single user / several users = chosen by search.
const MAX_TITLE = 100;
const MAX_BODY = 500;
const TARGETS = [['all', 'All active users'], ['user', 'Single user'], ['batch', 'Multiple users (batch)']];

export function UserPicker({ multi, chosen, setChosen }) {
  const { tr } = useI18n();
  const [q, setQ] = useState('');
  const [hits, setHits] = useState([]);
  useEffect(() => {
    if (!q.trim()) { setHits([]); return undefined; }
    const t = setTimeout(() => {
      axios.get('/api/admin/users', { params: { q: q.trim(), per_page: 8 } }).then((r) => setHits(r.data.items || [])).catch(() => setHits([]));
    }, 250);
    return () => clearTimeout(t);
  }, [q]);
  const add = (u) => { setChosen(multi ? (chosen.some((c) => c.id === u.id) ? chosen : [...chosen, { id: u.id, email: u.email }]) : [{ id: u.id, email: u.email }]); setQ(''); };
  return (
    <div className="mt-3 space-y-2">
      {chosen.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {chosen.map((u) => (
            <span key={u.id} className="inline-flex items-center gap-1 rounded-full bg-violet-100 px-2.5 py-1 text-xs text-violet-700">
              {u.email}
              <button type="button" aria-label={tr('Remove')} onClick={() => setChosen(chosen.filter((c) => c.id !== u.id))}><X size={12} /></button>
            </span>
          ))}
        </div>
      )}
      {(multi || chosen.length === 0) && (
        <div className="relative">
          <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-faint" />
          <input className={`${field} pl-8`} value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr('Search a username')} data-testid="push-user-search" />
          {hits.length > 0 && (
            <div className="absolute z-20 mt-1 w-full overflow-hidden rounded-2xl border border-violet-100 bg-white shadow-card">
              {hits.map((u) => (
                <button key={u.id} type="button" onClick={() => add(u)} className="block w-full truncate px-3 py-2 text-left text-sm hover:bg-violet-50">{u.email}</button>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function TargetTag({ m }) {
  const { tr } = useI18n();
  if (m.target === 'all') return <span className="whitespace-nowrap rounded-full bg-sky-500/15 px-2 py-0.5 text-[11px] font-medium text-sky-700">{tr('All users')}</span>;
  if (m.target === 'batch') return <span className="whitespace-nowrap rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] font-medium text-amber-700">{tr('Batch')} · {m.target_label}</span>;
  return <span className="inline-block max-w-[10rem] truncate rounded-full border border-violet-200 px-2 py-0.5 text-[11px] text-ink-soft">{m.target_label}</span>;
}

function Detail({ id, onClose }) {
  const { tr, trs } = useI18n();
  const { data, error } = useApi(`/api/admin/push/${id}`, { every: 3000 });
  return (
    <Sheet title={tr('Notification')} onClose={onClose}>
      {error && <ErrorBox error={trs(error)} />}
      {data && (
        <div className="space-y-3 text-sm">
          <div className="rounded-2xl bg-violet-50 p-3"><div className="font-semibold">{data.title}</div><div className="mt-1 whitespace-pre-wrap text-ink-soft">{data.body}</div></div>
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div>{tr('Sent to')}: <TargetTag m={data} /></div>
            <div>{tr('By')}: {data.admin_email} · {fmtTime(data.created_at)}</div>
            <div>{tr('Users')}: <b>{data.users}</b> · {tr('Phones')}: <b>{data.devices}</b></div>
            <div>{tr('Delivered')}: <b className="text-emerald-700">{data.sent}</b> · {tr('Failed')}: <b className="text-rose-600">{data.failed}</b> · {tr('Uninstalled')}: {data.removed}</div>
          </div>
          {data.status === 'sending' && <div className="text-xs text-sky-700">{tr('Sending…')}</div>}
          {data.error && <div className="rounded-xl bg-rose-50 p-2 text-xs text-rose-700">{data.error}</div>}
          {data.recipients?.length > 0 && <div className="text-xs text-ink-soft">{tr('Chosen users')}: {data.recipients.join(', ')}</div>}
        </div>
      )}
    </Sheet>
  );
}

export default function PushPage() {
  const { tr, trs } = useI18n();
  const [page, setPage] = useState(1);
  const { data, error, reload } = useApi(`/api/admin/push?page=${page}&per_page=10`, { every: 10000 });
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [target, setTarget] = useState('all');
  const [chosen, setChosen] = useState([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);
  const [open, setOpen] = useState(null);
  useEffect(() => { if (target === 'user' && chosen.length > 1) setChosen(chosen.slice(0, 1)); }, [target]); // eslint-disable-line react-hooks/exhaustive-deps

  const ready = title.trim() && body.trim() && (target === 'all' || chosen.length > 0) && data?.configured;
  const send = async () => {
    if (target === 'all' && !window.confirm(tr('Send this to ALL active users ({n} phones)?', { n: data?.devices ?? 0 }))) return;
    setBusy(true); setMsg(null);
    try {
      const r = await axios.post('/api/admin/push', { title: title.trim(), body: body.trim(), target, user_ids: chosen.map((u) => u.id) });
      setMsg({ ok: true, text: tr('Sending to {n} phones.', { n: r.data.devices }) });
      setTitle(''); setBody(''); setChosen([]); setPage(1); reload();
    } catch (e) {
      setMsg({ ok: false, text: trs(errText(e)) });
    } finally { setBusy(false); }
  };

  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-soft">{tr('Compose and send announcements to app users')}</p>
      {data && !data.configured && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">{tr('Push is not set up on the server yet (Firebase key missing). You can look around, but nothing can be sent.')}</div>
      )}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
        <Card title={tr('Compose')} className="min-w-0">
          <p className="-mt-2 mb-3 text-xs text-ink-soft">{tr('Write a message and choose your audience')}</p>
          <input className={field} value={title} maxLength={MAX_TITLE} onChange={(e) => setTitle(e.target.value)} placeholder={tr('Title')} data-testid="push-title" />
          <div className="mt-1 text-right text-[11px] text-ink-faint">{title.length} / {MAX_TITLE}</div>
          <textarea className={`${field} min-h-[7rem]`} value={body} maxLength={MAX_BODY} onChange={(e) => setBody(e.target.value)} placeholder={tr('Message')} data-testid="push-body" />
          <div className="mt-1 text-right text-[11px] text-ink-faint">{body.length} / {MAX_BODY}</div>

          <div className="mt-3 border-t border-violet-100 pt-3">
            <div className="mb-2 text-sm font-semibold">{tr('Send to')}</div>
            {TARGETS.map(([id, label]) => (
              <label key={id} className="flex cursor-pointer items-center gap-2 py-1 text-sm">
                <input type="radio" name="push-target" checked={target === id} onChange={() => setTarget(id)} className="accent-violet-500" />{tr(label)}
              </label>
            ))}
            {target !== 'all' && <UserPicker multi={target === 'batch'} chosen={chosen} setChosen={setChosen} />}
            {data && <div className="mt-2 text-xs text-ink-faint">{tr('{u} users have notifications on, on {d} phones.', { u: data.users_with_devices, d: data.devices })}</div>}
          </div>

          <div className="mt-3 border-t border-violet-100 pt-3">
            <div className="mb-2 text-sm font-semibold">{tr('Preview')}</div>
            <div className="flex items-start gap-3 rounded-2xl bg-violet-50 p-3">
              <img src="/recat-icon.png" alt="" className="h-9 w-9 flex-shrink-0 rounded-xl" />
              <div className="min-w-0">
                <div className="text-[11px] text-ink-faint">Recat Studio · {tr('now')}</div>
                <div className="truncate text-sm font-semibold">{title || tr('Notification title')}</div>
                <div className="line-clamp-2 text-xs text-ink-soft">{body || tr('Notification message will appear here')}</div>
              </div>
            </div>
          </div>
          {msg && <div className={`mt-3 rounded-xl p-2 text-xs ${msg.ok ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'}`}>{msg.text}</div>}
          <button type="button" className={`${btnPrimary} mt-3 w-full py-2.5`} disabled={!ready || busy} onClick={send} data-testid="push-send">
            <Send size={15} />{busy ? tr('Sending…') : tr('Send notification')}
          </button>
        </Card>

        <Card title={tr('Send history')} className="min-w-0">
          <p className="-mt-2 mb-3 text-xs text-ink-soft">{tr('Notifications sent before')}</p>
          {error && <ErrorBox error={trs(error)} onRetry={reload} />}
          {data && data.items.length === 0 && <div className="py-8 text-center text-sm text-ink-faint">{tr('Nothing sent yet.')}</div>}
          {data && data.items.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead><tr className="bg-violet-50 text-left text-xs text-ink-soft">
                  <th className="px-3 py-2 font-medium">{tr('Title / Message')}</th><th className="px-3 py-2 font-medium">{tr('Target')}</th>
                  <th className="px-3 py-2 text-right font-medium">{tr('Delivered')}</th><th className="px-3 py-2 font-medium">{tr('Sent')}</th><th />
                </tr></thead>
                <tbody>
                  {data.items.map((m) => (
                    <tr key={m.id} className="border-b border-violet-50 align-top">
                      <td className="max-w-[16rem] px-3 py-2"><div className="truncate font-medium">{m.title}</div><div className="line-clamp-2 text-xs text-ink-soft">{m.body}</div></td>
                      <td className="px-3 py-2"><TargetTag m={m} /></td>
                      <td className="px-3 py-2 text-right">{m.status === 'sending' ? <span className="text-xs text-sky-700">{tr('Sending…')}</span> : <>{m.sent}<span className="text-ink-faint"> / {m.devices}</span></>}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-xs">{fmtTime(m.created_at)}<div className="text-ink-faint">{m.admin_email}</div></td>
                      <td className="px-2 py-2"><button type="button" className={`${btnGhost} px-2 py-1`} aria-label={tr('Details')} onClick={() => setOpen(m.id)}><Eye size={14} /></button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <Pager page={page} perPage={10} total={data.total} onPage={setPage} />
            </div>
          )}
        </Card>
      </div>
      {open && <Detail id={open} onClose={() => setOpen(null)} />}
    </div>
  );
}
