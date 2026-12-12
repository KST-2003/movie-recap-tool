import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { Eye, Gift } from 'lucide-react';
import { useI18n } from './i18n.jsx';
import { errText, fmtTime, Card, Sheet, btnPrimary, btnGhost, field, Pager, useApi, ErrorBox } from './ui.jsx';
import { UserPicker } from './PushPage.jsx';

// Gift credits (owner, 2026-12-12; backend/inbox.py). Give free credits to all users, a filtered group or chosen users. Each user finds the
// gift on their Notifications page and claims it before the deadline (it is added to their bought credits). Optional push notification
// that opens the Notifications page. History on the right: how many claimed.
const MAX_TITLE = 100;
const MAX_BODY = 500;
const TARGETS = [['all', 'All active users'], ['filter', 'Filter users'], ['selected', 'Choose users']];
const UNITS = [['hours', 'hours', 1], ['days', 'days', 24]];

function Detail({ id, onClose }) {
  const { tr, trs } = useI18n();
  const { data, error } = useApi(`/api/admin/gifts/${id}`, { every: 10000 });
  return (
    <Sheet title={tr('Gift')} onClose={onClose}>
      {error && <ErrorBox error={trs(error)} />}
      {data && (
        <div className="space-y-3 text-sm">
          <div className="rounded-2xl bg-violet-50 p-3">
            <div className="font-semibold">🎁 {data.title} · +{data.credits} {tr('credits')}</div>
            <div className="mt-1 whitespace-pre-wrap text-ink-soft">{data.body}</div>
          </div>
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div>{tr('Sent to')}: {data.target_label}</div>
            <div>{tr('By')}: {data.admin_email} · {fmtTime(data.created_at)}</div>
            <div>{tr('Claimed')}: <b className="text-emerald-700">{data.claimed}</b> / {data.users}</div>
            <div>{tr('Claim before')}: {fmtTime(data.expires_at)} {data.expired && <span className="text-rose-600">({tr('Expired')})</span>}</div>
            <div>{tr('Push notification')}: {data.push ? tr('Yes') : tr('No')}</div>
          </div>
          <div className="max-h-72 overflow-y-auto rounded-2xl border border-violet-100">
            {(data.recipients || []).map((r) => (
              <div key={r.email} className="flex justify-between border-b border-violet-50 px-3 py-1.5 text-xs">
                <span className="truncate">{r.email}</span>
                <span className={r.claimed_at ? 'text-emerald-700' : 'text-ink-faint'}>{r.claimed_at ? `✓ ${fmtTime(r.claimed_at)}` : tr('Not claimed')}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </Sheet>
  );
}

export default function GiftsPage() {
  const { tr, trs } = useI18n();
  const [page, setPage] = useState(1);
  const { data, error, reload } = useApi(`/api/admin/gifts?page=${page}&per_page=10`, { every: 15000 });
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [credits, setCredits] = useState(10);
  const [expN, setExpN] = useState(3);
  const [expUnit, setExpUnit] = useState('days');
  const [target, setTarget] = useState('all');
  const [filter, setFilter] = useState({ plan: '', q: '', joined_days: 0, with_app: false });
  const [chosen, setChosen] = useState([]);
  const [push, setPush] = useState(true);
  const [count, setCount] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);
  const [open, setOpen] = useState(null);

  const hours = Math.round(Number(expN) * (UNITS.find((u) => u[0] === expUnit)?.[2] || 1));
  const who = { target, filter: { ...filter, joined_days: Number(filter.joined_days) || 0 }, user_ids: chosen.map((u) => u.id) };
  useEffect(() => {   // how many users this would reach
    if (target === 'selected' && !chosen.length) { setCount({ users: 0, sample: [], with_notifications: 0 }); return undefined; }
    const t = setTimeout(() => axios.post('/api/admin/gifts/preview', who).then((r) => setCount(r.data)).catch(() => setCount(null)), 300);
    return () => clearTimeout(t);
  }, [target, JSON.stringify(filter), chosen.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const ready = title.trim() && body.trim() && credits >= 1 && hours >= 1 && hours <= 90 * 24 && count?.users > 0 && (!push || data?.push_configured);
  const give = async () => {
    if (!window.confirm(tr('Give {c} credits to {n} users? They can claim it for {h} hours.', { c: credits, n: count?.users ?? 0, h: hours }))) return;
    setBusy(true); setMsg(null);
    try {
      const r = await axios.post('/api/admin/gifts', { title: title.trim(), body: body.trim(), credits: Number(credits), expires_hours: hours, push, ...who });
      setMsg({ ok: true, text: tr('Gift sent to {n} users.', { n: r.data.users }) });
      setTitle(''); setBody(''); setChosen([]); setPage(1); reload();
    } catch (e) {
      setMsg({ ok: false, text: trs(errText(e)) });
    } finally { setBusy(false); }
  };
  const setF = (k, v) => setFilter((f) => ({ ...f, [k]: v }));

  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-soft">{tr('Give free credits. Users claim them on their Notifications page before the deadline; claimed credits are added to their bought credits.')}</p>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
        <Card title={tr('New gift')} className="min-w-0">
          <input className={field} value={title} maxLength={MAX_TITLE} onChange={(e) => setTitle(e.target.value)} placeholder={tr('Title')} data-testid="gift-title" />
          <div className="mt-1 text-right text-[11px] text-ink-faint">{title.length} / {MAX_TITLE}</div>
          <textarea className={`${field} min-h-[6rem]`} value={body} maxLength={MAX_BODY} onChange={(e) => setBody(e.target.value)} placeholder={tr('Description')} data-testid="gift-body" />
          <div className="mt-1 text-right text-[11px] text-ink-faint">{body.length} / {MAX_BODY}</div>

          <div className="mt-2 grid grid-cols-2 gap-3">
            <label className="text-xs text-ink-soft">{tr('Credits')}
              <input type="number" min={1} max={10000} className={`${field} mt-1`} value={credits} onChange={(e) => setCredits(Math.max(0, Math.floor(Number(e.target.value) || 0)))} data-testid="gift-credits" />
            </label>
            <label className="text-xs text-ink-soft">{tr('Expires if not claimed in')}
              <div className="mt-1 flex gap-1.5">
                <input type="number" min={1} className={`${field} w-20`} value={expN} onChange={(e) => setExpN(Math.max(0, Math.floor(Number(e.target.value) || 0)))} data-testid="gift-expires" />
                <select className={field} value={expUnit} onChange={(e) => setExpUnit(e.target.value)}>
                  {UNITS.map(([id, label]) => <option key={id} value={id}>{tr(label)}</option>)}
                </select>
              </div>
            </label>
          </div>
          {hours > 90 * 24 && <div className="mt-1 text-xs text-rose-600">{tr('At most 90 days.')}</div>}

          <div className="mt-3 border-t border-violet-100 pt-3">
            <div className="mb-2 text-sm font-semibold">{tr('Give to')}</div>
            {TARGETS.map(([id, label]) => (
              <label key={id} className="flex cursor-pointer items-center gap-2 py-1 text-sm">
                <input type="radio" name="gift-target" checked={target === id} onChange={() => setTarget(id)} className="accent-violet-500" />{tr(label)}
              </label>
            ))}
            {target === 'filter' && (
              <div className="mt-2 grid grid-cols-2 gap-2 rounded-2xl bg-violet-50/60 p-3">
                <label className="text-xs text-ink-soft">{tr('Plan')}
                  <select className={`${field} mt-1 bg-white`} value={filter.plan} onChange={(e) => setF('plan', e.target.value)} data-testid="gift-plan">
                    <option value="">{tr('Any plan')}</option><option value="free">Free</option><option value="plus">Plus</option><option value="pro">Pro</option>
                  </select>
                </label>
                <label className="text-xs text-ink-soft">{tr('Joined in the last (days)')}
                  <input type="number" min={0} className={`${field} mt-1 bg-white`} value={filter.joined_days || ''} placeholder={tr('Any time')} onChange={(e) => setF('joined_days', Math.max(0, Math.floor(Number(e.target.value) || 0)))} />
                </label>
                <label className="col-span-2 text-xs text-ink-soft">{tr('Username contains')}
                  <input className={`${field} mt-1 bg-white`} value={filter.q} onChange={(e) => setF('q', e.target.value)} />
                </label>
                <label className="col-span-2 flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={filter.with_app} onChange={(e) => setF('with_app', e.target.checked)} className="accent-violet-500" />{tr('Only users with notifications on')}
                </label>
              </div>
            )}
            {target === 'selected' && <UserPicker multi chosen={chosen} setChosen={setChosen} />}
            {count && (
              <div className="mt-2 text-xs text-ink-soft" data-testid="gift-count">
                <b className="text-ink">{tr('{n} users', { n: count.users })}</b> · {tr('{d} with notifications on', { d: count.with_notifications })}
                {target !== 'selected' && count.sample?.length > 0 && <div className="mt-0.5 truncate text-ink-faint">{count.sample.join(', ')}{count.users > count.sample.length ? ' …' : ''}</div>}
              </div>
            )}
            {target !== 'selected' && <div className="mt-1 text-[11px] text-ink-faint">{tr('Trial logins and paused / banned accounts are left out.')}</div>}
          </div>

          <div className="mt-3 border-t border-violet-100 pt-3">
            <label className="flex cursor-pointer items-center gap-2 text-sm">
              <input type="checkbox" checked={push} onChange={(e) => setPush(e.target.checked)} className="accent-violet-500" data-testid="gift-push" />{tr('Send a push notification')}
            </label>
            <div className="mt-1 text-[11px] text-ink-faint">{tr('Tapping it opens the Notifications page. Without it, users see the gift (and a number badge) next time they open the app.')}</div>
            {push && data && !data.push_configured && <div className="mt-2 rounded-xl bg-amber-50 p-2 text-xs text-amber-800">{tr('Push is not set up on the server yet (Firebase key missing). You can look around, but nothing can be sent.')}</div>}
          </div>

          <div className="mt-3 flex items-start gap-3 rounded-2xl bg-gradient-to-br from-violet-500 to-pink-400 p-3 text-white">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white/20 text-xl">🎁</div>
            <div className="min-w-0">
              <div className="truncate text-sm font-bold">{title || tr('Gift title')}</div>
              <div className="line-clamp-2 text-xs text-white/90">{body || tr('Gift description')}</div>
              <div className="mt-1 text-lg font-extrabold">+{credits || 0} {tr('credits')}</div>
            </div>
          </div>
          {msg && <div className={`mt-3 rounded-xl p-2 text-xs ${msg.ok ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'}`}>{msg.text}</div>}
          <button type="button" className={`${btnPrimary} mt-3 w-full py-2.5`} disabled={!ready || busy} onClick={give} data-testid="gift-send">
            <Gift size={15} />{busy ? tr('Sending…') : tr('Give credits')}
          </button>
        </Card>

        <Card title={tr('Gift history')} className="min-w-0">
          {error && <ErrorBox error={trs(error)} onRetry={reload} />}
          {data && data.items.length === 0 && <div className="py-8 text-center text-sm text-ink-faint">{tr('No gifts yet.')}</div>}
          {data && data.items.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead><tr className="bg-violet-50 text-left text-xs text-ink-soft">
                  <th className="px-3 py-2 font-medium">{tr('Gift')}</th><th className="px-3 py-2 font-medium">{tr('Sent to')}</th>
                  <th className="px-3 py-2 text-right font-medium">{tr('Claimed')}</th><th className="px-3 py-2 font-medium">{tr('Claim before')}</th><th />
                </tr></thead>
                <tbody>
                  {data.items.map((g) => (
                    <tr key={g.id} className="border-b border-violet-50 align-top">
                      <td className="max-w-[14rem] px-3 py-2"><div className="truncate font-medium">{g.title}</div><div className="text-xs text-violet-600">+{g.credits} {tr('credits')}{g.push ? ' · 🔔' : ''}</div></td>
                      <td className="max-w-[12rem] px-3 py-2 text-xs"><div className="truncate">{g.target_label}</div><div className="text-ink-faint">{fmtTime(g.created_at)} · {g.admin_email}</div></td>
                      <td className="px-3 py-2 text-right">{g.claimed}<span className="text-ink-faint"> / {g.users}</span></td>
                      <td className="whitespace-nowrap px-3 py-2 text-xs">{fmtTime(g.expires_at)}{g.expired && <div className="text-rose-600">{tr('Expired')}</div>}</td>
                      <td className="px-2 py-2"><button type="button" className={`${btnGhost} px-2 py-1`} aria-label={tr('Details')} onClick={() => setOpen(g.id)}><Eye size={14} /></button></td>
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
