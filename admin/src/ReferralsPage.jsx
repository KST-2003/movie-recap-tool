import React, { useState } from 'react';
import axios from 'axios';
import { Copy, Check, Plus, Trash2, ChevronDown, ChevronUp } from 'lucide-react';
import { useI18n } from './i18n.jsx';
import { errText, fmtTime, Card, Stat, Toggle, btnPrimary, btnGhost, field, useApi, ErrorBox, Badge } from './ui.jsx';

// Referral codes. Every admin makes codes and gives them to the people they bring in; an account that uses a code (typed by the admin in
// Add user / Manage, or by the user in the app) is counted for that admin. No reward yet: it only shows who brought whom.
// An admin sees their own codes; the owner (superadmin) sees every admin's codes and a total per admin. API: backend/referrals.py.

function CopyCode({ code }) {
  const [done, setDone] = useState(false);
  const copy = async () => { try { await navigator.clipboard.writeText(code); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* no clipboard (http): the code is visible anyway */ } };
  return (
    <button type="button" onClick={copy} className="inline-flex items-center gap-2 rounded-2xl bg-violet-50 px-3 py-1.5 font-mono text-base font-semibold tracking-wider text-violet-700 hover:bg-violet-100">
      {code}{done ? <Check size={15} className="text-emerald-600" /> : <Copy size={15} className="text-ink-faint" />}
    </button>
  );
}

function CodeUsers({ id }) {
  const { tr } = useI18n();
  const { data, error, loading } = useApi(`/api/admin/referral-codes/${id}/users`);
  if (error) return <p className="mt-2 text-xs text-rose-500">{error}</p>;
  if (loading && !data) return <p className="mt-2 text-xs text-ink-faint">{tr('Loading…')}</p>;
  const users = data?.users || [];
  if (!users.length) return <p className="mt-2 text-xs text-ink-faint">{tr('Nobody has used this code yet.')}</p>;
  return (
    <ul className="mt-2 divide-y divide-violet-100 rounded-2xl border border-violet-100">
      {users.map((u) => (
        <li key={u.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs">
          <span className="flex items-center gap-2"><span className="break-all font-medium text-ink">{u.email}</span>{u.status !== 'active' && <Badge status={u.status} />}{u.is_trial && <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] text-amber-700">{tr('Trial')}</span>}</span>
          <span className="text-ink-soft">{tr('joined {d}', { d: fmtTime(u.referred_at || u.created_at) })}</span>
        </li>
      ))}
    </ul>
  );
}

export default function ReferralsPage() {
  const { tr, trs } = useI18n();
  const [adminFilter, setAdminFilter] = useState(null);
  const { data, error, loading, reload } = useApi(`/api/admin/referral-codes${adminFilter ? `?admin_id=${adminFilter}` : ''}`);
  const [note, setNote] = useState('');
  const [own, setOwn] = useState('');   // the admin's own code text (empty = random)
  const [forAdmin, setForAdmin] = useState('');   // superadmin: make the code for this admin ('' = for yourself)
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const items = data?.items || [];
  const all = !!data?.can_see_all;

  const run = async (fn) => { setBusy(true); setErr(''); try { await fn(); await reload(); } catch (e) { setErr(trs(errText(e))); } finally { setBusy(false); } };
  const create = (e) => { e.preventDefault(); run(async () => { await axios.post('/api/admin/referral-codes', { note: note.trim() || null, code: own.trim() || null, admin_id: forAdmin ? Number(forAdmin) : null }); setNote(''); setOwn(''); }); };
  const toggle = (c) => run(() => axios.patch(`/api/admin/referral-codes/${c.id}`, { active: !c.active }));
  const remove = (c) => { if (window.confirm(tr('Delete the code {c}? It has not been used yet.', { c: c.code }))) run(() => axios.delete(`/api/admin/referral-codes/${c.id}`)); };

  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-soft">{tr('Make a code and give it to the people you bring in. When an account uses your code (you type it in Add user, or the user enters it in the app), it is counted as yours. There is no reward yet: this only shows which admin brought which users.')}</p>

      {all && data && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <Stat label={tr('Users who came with a code')} value={data.referred_total} sub={tr('of {n} user accounts', { n: data.users_total })} />
            <Stat label={tr('Admins with codes')} value={data.by_admin?.length || 0} />
            <Stat label={tr('Codes')} value={items.length} />
          </div>
          <Card title={tr('Users brought in, per admin or user')}>
            {data.by_admin?.length ? (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-left text-xs text-ink-soft"><tr><th className="py-2 pr-3">{tr('Brought in by')}</th><th className="py-2 pr-3">{tr('Codes')}</th><th className="py-2 pr-3">{tr('Users')}</th><th className="py-2 pr-3">{tr('This month')}</th><th /></tr></thead>
                  <tbody className="divide-y divide-violet-100">
                    {data.by_admin.map((a) => (
                      <tr key={a.admin_id}>
                        <td className="py-2 pr-3"><span className="break-all font-medium">{a.admin_label}</span>{a.owner_is_user && <span className="ml-2 rounded-full bg-sky-500/15 px-2 py-0.5 text-[11px] text-sky-700">{tr('user')}</span>}{a.admin_deleted && <span className="ml-2 text-[11px] text-ink-faint">{tr('(deleted account)')}</span>}</td>
                        <td className="py-2 pr-3 text-ink-soft">{a.codes}</td>
                        <td className="py-2 pr-3 font-semibold text-violet-600">{a.users}</td>
                        <td className="py-2 pr-3 text-ink-soft">{a.users_month}</td>
                        <td className="py-2 text-right"><button className="text-xs underline text-ink-soft" onClick={() => setAdminFilter(adminFilter === a.admin_id ? null : a.admin_id)}>{tr(adminFilter === a.admin_id ? 'Show all codes' : 'Show codes')}</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <p className="text-sm text-ink-faint">{tr('No admin has made a code yet.')}</p>}
          </Card>
        </>
      )}

      <Card title={tr('New code')}>
        <form onSubmit={create} className="flex flex-col gap-2 sm:flex-row">
          {all && data?.admins?.length > 1 && (
            <select className={`${field} sm:w-44`} value={forAdmin} onChange={(e) => setForAdmin(e.target.value)} aria-label={tr('Code for')}>
              <option value="">{tr('For me')}</option>
              {data.admins.map((a) => <option key={a.id} value={a.id}>{tr('For {a}', { a: a.label })}</option>)}
            </select>
          )}
          <div className="flex shrink-0 items-center rounded-2xl border border-violet-200 bg-violet-50 pl-3 sm:w-56">
            <span className="font-mono text-sm text-ink-soft">RC-</span>
            <input className="min-w-0 flex-1 bg-transparent px-1 py-2 font-mono text-sm uppercase text-ink outline-none placeholder:font-sans placeholder:normal-case" maxLength={12}
              placeholder={tr('Your code (optional)')} value={own} onChange={(e) => setOwn(e.target.value.replace(/[^A-Za-z0-9]/g, ''))} />
          </div>
          <input className={field} placeholder={tr('Note for yourself (optional), e.g. Facebook group')} value={note} maxLength={120} onChange={(e) => setNote(e.target.value)} />
          <button className={`${btnPrimary} shrink-0`} disabled={busy}><Plus size={16} />{tr('Make a code')}</button>
        </form>
        <p className="mt-2 text-[11px] text-ink-faint">{tr('Choose your own code (4-12 letters or numbers, e.g. KYAW2026) or leave it empty for a random one.')} {tr('A code belongs to you. Switch it off to stop new accounts using it; accounts already counted stay counted.')}</p>
      </Card>

      <ErrorBox error={error} onRetry={reload} />
      {err && <p className="text-sm text-rose-500">{err}</p>}
      {all && adminFilter && <p className="text-xs text-ink-soft">{tr('Showing one admin\'s codes.')} <button className="underline" onClick={() => setAdminFilter(null)}>{tr('Show all codes')}</button></p>}

      <div className="space-y-3">
        {items.map((c) => (
          <Card key={c.id}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 space-y-1">
                <CopyCode code={c.code} />
                {c.note && <p className="text-sm">{c.note}</p>}
                <p className="text-xs text-ink-soft">{all ? `${c.admin_label}${c.owner_is_user ? ` (${tr('user')})` : ''} · ` : ''}{tr('made {d}', { d: fmtTime(c.created_at) })}{!c.active && <span className="ml-2 rounded-full bg-red-500/15 px-2 py-0.5 text-[11px] text-rose-600">{tr('off')}</span>}</p>
              </div>
              <div className="flex items-center gap-4">
                <div className="text-right"><p className="text-2xl font-semibold text-violet-600">{c.users}</p><p className="text-[11px] text-ink-soft">{tr('users · {n} this month', { n: c.users_month })}</p></div>
                <label className="flex flex-col items-center gap-1 text-[11px] text-ink-soft"><Toggle checked={c.active} onChange={() => toggle(c)} disabled={busy} />{tr(c.active ? 'On' : 'Off')}</label>
              </div>
            </div>
            <div className="mt-2 flex flex-wrap gap-2">
              <button type="button" className={btnGhost} onClick={() => setOpen(open === c.id ? null : c.id)}>{open === c.id ? <ChevronUp size={14} /> : <ChevronDown size={14} />}{tr('Who used it')}</button>
              {c.users === 0 && <button type="button" className={btnGhost} disabled={busy} onClick={() => remove(c)}><Trash2 size={14} />{tr('Delete')}</button>}
            </div>
            {open === c.id && <CodeUsers id={c.id} />}
          </Card>
        ))}
        {!items.length && <p className="p-6 text-center text-sm text-ink-faint">{loading ? tr('Loading…') : tr('No codes yet. Make your first one above.')}</p>}
      </div>
    </div>
  );
}
