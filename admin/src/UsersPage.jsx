import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { Search, Plus, ShieldCheck, Pencil, Copy, KeyRound, Monitor, Trash2, Gift, Eye } from 'lucide-react';
import { useI18n } from './i18n.jsx';
import UserDetail from './UserDetail.jsx';
import { errText, fmtTime, Card, btnPrimary, btnGhost, field, Toggle, Pager, Sheet, useApi, ErrorBox } from './ui.jsx';

const STATUS_STYLE = {
  active: 'bg-emerald-500/15 text-emerald-700', paused: 'bg-amber-500/15 text-amber-700',
  deactivated: 'bg-violet-300/20 text-ink-soft', banned: 'bg-red-500/15 text-rose-600',
};
const STATUS_HELP = {
  active: 'Can log in and use the app.',
  paused: 'Suspended: cannot log in. Signed out at once; turn it back on any time. A suspended account can be deleted.',
  deactivated: 'Account closed (for example the plan ended). Signed out at once; can be turned back on.',
  banned: 'Blocked for breaking the rules. Signed out at once and the running videos are cancelled.',
};

// the status stored as "paused" is called "suspended" on screen (owner's word)
const statusName = (st) => (st === 'paused' ? 'suspended' : st);

function StatusChip({ status }) {
  const { tr } = useI18n();
  return <span className={`rounded-full px-2 py-0.5 text-[11px] ${STATUS_STYLE[status] || STATUS_STYLE.active}`}>{tr(statusName(status))}</span>;
}

// Shown ONCE after a login is made or a password is regenerated: the server keeps only a hash, so it cannot be shown again.
function Credentials({ username, password, expires, onClose }) {
  const { tr } = useI18n();
  const [copied, setCopied] = useState(false);
  const text = `${tr('Username')}: ${username}\n${tr('Password')}: ${password}${expires ? `\n${tr('Valid until')}: ${fmtDay(expires)}` : ''}`;
  const copy = async () => { try { await navigator.clipboard.writeText(text); setCopied(true); } catch (e) { setCopied(false); } };
  return (
    <Sheet title={tr('Login details')} onClose={onClose}>
      <div className="space-y-3">
        <p className="rounded-2xl bg-amber-500/10 p-3 text-xs text-amber-700">{tr('Send these to the user now. The password is shown only this once: it is stored scrambled and cannot be read again. If it is lost, make a new one.')}</p>
        <dl className="space-y-2 rounded-2xl bg-violet-50/60 p-3 text-sm">
          <div className="flex justify-between gap-3"><dt className="text-ink-soft">{tr('Username')}</dt><dd className="break-all font-mono">{username}</dd></div>
          <div className="flex justify-between gap-3"><dt className="text-ink-soft">{tr('Password')}</dt><dd className="break-all font-mono">{password}</dd></div>
          {expires && <div className="flex justify-between gap-3"><dt className="text-ink-soft">{tr('Valid until')}</dt><dd>{fmtDay(expires)}</dd></div>}
        </dl>
        <div className="flex justify-end gap-2">
          <button className={btnGhost} onClick={copy}><Copy size={14} />{copied ? tr('Copied') : tr('Copy')}</button>
          <button className={btnPrimary} onClick={onClose}>{tr('Done')}</button>
        </div>
      </div>
    </Sheet>
  );
}

const MONTH_CHOICES = [1, 3, 6, 12];
const fmtDay = (iso) => (iso ? new Date(iso).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' }) : '');
const daysLeft = (iso) => Math.ceil((new Date(iso) - Date.now()) / 86400000);

// "1 month | 3 | 6 | 12 | (extra)" buttons; value 0 = the extra choice (no end date when creating)
function MonthPicker({ value, onChange, zeroLabel }) {
  const { tr } = useI18n();
  return (
    <div className="flex flex-wrap gap-2">
      {[...MONTH_CHOICES, ...(zeroLabel ? [0] : [])].map((m) => (
        <button key={m} type="button" aria-pressed={value === m} onClick={() => onChange(m)}
          className={`rounded-2xl border px-3 py-2 text-xs font-medium ${value === m ? 'border-violet-500 bg-violet-500 text-white shadow-pop' : 'border-violet-200 text-ink-soft hover:bg-violet-50'}`}>
          {m === 0 ? tr(zeroLabel) : m === 1 ? tr('1 month') : tr('{n} months', { n: m })}
        </button>
      ))}
    </div>
  );
}

const DevicePolicy = ({ value, onChange }) => {
  const { tr } = useI18n();
  return (
    <label className="block text-xs text-ink-soft">{tr('Devices that may use this login')}
      <select className={`${field} mt-1`} value={String(value)} onChange={(e) => onChange(Number(e.target.value))}>
        <option value="1">{tr('One device only')}</option>
        <option value="2">{tr('Up to 2 devices')}</option>
        <option value="3">{tr('Up to 3 devices')}</option>
        <option value="0">{tr('Any number of devices')}</option>
      </select>
    </label>
  );
};

function TypePicker({ value, onChange, disabled }) {
  const { tr } = useI18n();
  return (
    <div>
      <p className="mb-1.5 text-xs text-ink-soft">{tr('Account type')}</p>
      <div className="grid grid-cols-2 gap-2">
        {[[false, 'Full account'], [true, 'Trial account']].map(([v, label]) => (
          <button type="button" key={label} disabled={disabled} onClick={() => onChange(v)}
            className={`rounded-2xl border px-2 py-2 text-sm disabled:opacity-50 ${value === v ? 'border-violet-400 bg-violet-500/30 text-ink' : 'border-violet-200 text-ink-soft hover:bg-violet-50'}`}>{tr(label)}</button>
        ))}
      </div>
      {value && <p className="mt-1.5 text-xs text-ink-faint">{tr('Trial: ONE login you can give to many people. Any number of devices; each device gets the minutes you set below. Each device sees only its own videos. No top-ups.')}</p>}
    </div>
  );
}

// Plans (backend plans.py, changed 2026-12-03): free = a normal account with the Standard voices on our CPU only (Hla Hla, Nwe Nwe,
// Zayar, Kaung; NOT Moe Moe / Ko Ko), default 10 min a day and a month; plus = Standard + the natural (GPU) voices; pro = everything.
// Plus / Pro: 100 min a day, 2000 a month by default. Minutes PER DEVICE belong to TRIAL accounts (the shared login), not to Free.
export const PLAN_LIMITS = { free: [0, 0, 1], plus: [2000, 2000, 1], pro: [2300, 2300, 1] };   // credits a day / a month, devices (Plus / Pro: credits a month; Free: own key, no allowance)
const PLAN_HELP = {
  free: 'Free: Standard voices Hla Hla, Nwe Nwe, Zayar and Kaung only (not Moe Moe / Ko Ko), no editor, the minutes below.',
  plus: 'Plus: Standard + natural voices, editor, the minutes below.',
  pro: 'Pro: every voice (also High quality with emotion), editor, the minutes below.',
};
export function PlanTag({ plan }) {
  const { tr } = useI18n();
  if (!plan) return null;
  const tone = plan === 'pro' ? 'bg-violet-500 text-white' : plan === 'plus' ? 'bg-violet-500/15 text-violet-700' : 'bg-slate-500/10 text-ink-soft';
  return <span className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-medium ${tone}`}>{tr(plan === 'free' ? 'Free' : plan === 'plus' ? 'Plus' : 'Pro')}</span>;
}

function PlanPicker({ value, onChange, disabled }) {
  const { tr } = useI18n();
  return (
    <div>
      <p className="mb-1.5 text-xs text-ink-soft">{tr('Plan')}</p>
      <div className="grid grid-cols-3 gap-2">
        {['free', 'plus', 'pro'].map((p) => (
          <button type="button" key={p} disabled={disabled} onClick={() => onChange(p)}
            className={`rounded-2xl border px-2 py-2 text-sm disabled:opacity-50 ${value === p ? 'border-violet-400 bg-violet-500/30 text-ink' : 'border-violet-200 text-ink-soft hover:bg-violet-50'}`}>{tr(p === 'free' ? 'Free' : p === 'plus' ? 'Plus' : 'Pro')}</button>
        ))}
      </div>
      <p className="mt-1.5 text-xs text-ink-faint">{tr(PLAN_HELP[value] || PLAN_HELP.pro)}</p>
    </div>
  );
}

// Trial (shared) login: minutes each device may use, for the device's whole life.
function TrialMinutes({ value, onChange }) {
  const { tr } = useI18n();
  return (
    <label className="block text-xs text-ink-soft">{tr('Minutes per device')}
      <input className={`${field} mt-1`} type="number" min="0.25" max="600" step="0.25" value={value} onChange={(e) => onChange(e.target.value)} required />
      <span className="mt-1 block text-[11px] text-ink-faint">{tr('Each phone or browser that signs in with this login may make this many minutes of video in total.')}</span>
    </label>
  );
}

function RolePicker({ value, onChange, disabled, note }) {
  const { tr } = useI18n();
  return (
    <div>
      <p className="mb-1.5 text-xs text-ink-soft">{tr('Role')}</p>
      <div className="grid grid-cols-2 gap-2">
        {['user', 'admin'].map((r) => (
          <button type="button" key={r} disabled={disabled} onClick={() => onChange(r)}
            className={`rounded-2xl border px-2 py-2 text-sm disabled:opacity-50 ${value === r ? 'border-violet-400 bg-violet-500/30 text-ink' : 'border-violet-200 text-ink-soft hover:bg-violet-50'}`}>{tr(r === 'user' ? 'User' : 'Admin')}</button>
        ))}
      </div>
      <p className="mt-1.5 text-xs text-ink-faint">{note || tr('Admin: can use the dashboard (users, jobs, top-ups, voice models, audit log) but not Settings.')}</p>
    </div>
  );
}

function CreateForm({ defaultMinutes, defaultMonthly, superadmin, onClose, onCreated }) {
  const { tr, trs } = useI18n();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [minutes, setMinutes] = useState(100);   // Plus / Pro default (owner: 100 a day); the plan picker sets the rest
  const [monthly, setMonthly] = useState(2000);
  const [devices, setDevices] = useState(1);
  const [role, setRole] = useState('user');
  const [months, setMonths] = useState(1);
  const [trial, setTrialState] = useState(false);
  const [plan, setPlanState] = useState('pro');
  const [trialMin, setTrialMin] = useState(2);
  const setPlan = (p) => { setPlanState(p); const [d, m, dev] = PLAN_LIMITS[p] || PLAN_LIMITS.pro; setMinutes(d); setMonthly(m); setDevices(dev); };
  const setTrial = (v) => { setTrialState(v); if (v) setPlanState('free'); };   // a trial login uses the Free voices unless the admin picks another plan
  const [referral, setReferral] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const isTrial = role !== 'admin' && trial;
  const save = async (e) => {
    e.preventDefault(); setBusy(true); setError('');
    try {
      const limits = isTrial ? { trial_device_minutes: Number(trialMin) } : { daily_minutes: Number(minutes), monthly_minutes: Number(monthly), device_limit: devices };
      const { data } = await axios.post('/api/admin/users', { username: username.trim() || null, password: password || null, ...limits, role, months: role === 'admin' ? 0 : months, trial: isTrial, plan: role === 'admin' ? null : plan, referral_code: role !== 'admin' && referral.trim() ? referral.trim() : null });
      onCreated(data);
    } catch (err) { setError(errText(err)); setBusy(false); }
  };
  return (
    <Sheet title={tr('Add user')} onClose={onClose}>
      <form onSubmit={save} className="space-y-3">
        <input className={field} type="text" autoCapitalize="none" spellCheck={false} placeholder={tr('Username (leave empty to generate)')} value={username} onChange={(e) => setUsername(e.target.value)} />
        <input className={field} type="text" autoComplete="off" placeholder={tr('Password (leave empty to generate)')} value={password} onChange={(e) => setPassword(e.target.value)} minLength={password ? 8 : undefined} />
        {role !== 'admin' && (
          <div>
            <p className="mb-1.5 text-xs text-ink-soft">{tr('How long the login works')}</p>
            <MonthPicker value={months} onChange={setMonths} zeroLabel="No end date" />
            <p className="mt-1.5 text-xs text-ink-faint">{months ? tr('The login stops working after {n} month(s) from today. You can add months later in Manage.', { n: months }) : tr('The login keeps working until you pause or deactivate it.')}</p>
          </div>
        )}
        {role !== 'admin' && <TypePicker value={trial} onChange={setTrial} />}
        {role !== 'admin' && <PlanPicker value={plan} onChange={isTrial ? setPlanState : setPlan} />}
        {role !== 'admin' && (
          <label className="block text-xs text-ink-soft">{tr('Referral code (optional)')}
            <input className={`${field} mt-1 uppercase`} type="text" autoCapitalize="characters" spellCheck={false} placeholder="RC-XXXXXXXX" value={referral} onChange={(e) => setReferral(e.target.value)} maxLength={40} />
            <span className="mt-1 block text-[11px] text-ink-faint">{tr('The code the user was given by an admin. It records which admin brought this user in.')}</span>
          </label>
        )}
        {isTrial ? <TrialMinutes value={trialMin} onChange={setTrialMin} /> : <>
        <DevicePolicy value={devices} onChange={setDevices} />
        <label className="block text-xs text-ink-soft">{tr('Daily credits')}<input className={`${field} mt-1`} type="number" min="0" value={minutes} onChange={(e) => setMinutes(e.target.value)} required /></label>
        <label className="block text-xs text-ink-soft">{tr('Monthly credits')}<input className={`${field} mt-1`} type="number" min="0" value={monthly} onChange={(e) => setMonthly(e.target.value)} required /></label>
        </>}
        {superadmin && <RolePicker value={role} onChange={setRole} />}
        {error && <p className="text-sm text-rose-500">{trs(error)}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" className={btnGhost} onClick={onClose}>{tr('Cancel')}</button>
          <button className={btnPrimary} disabled={busy}>{tr('Create')}</button>
        </div>
      </form>
    </Sheet>
  );
}

function EditSheet({ user, me, superadmin, onClose, onSaved, onCredentials, defaultMinutes, defaultMonthly }) {
  const { tr, trs } = useI18n();
  const self = user.id === me;
  const [minutes, setMinutes] = useState(user.daily_minutes);
  const [monthly, setMonthly] = useState(user.monthly_minutes);
  const [status, setStatus] = useState(user.status || 'active');
  const [reason, setReason] = useState(user.status_reason || '');
  const [devices, setDevices] = useState(user.device_limit);
  const [trial, setTrial] = useState(!!user.is_trial);
  const [plan, setPlan] = useState(user.plan || 'pro');
  const [trialMin, setTrialMin] = useState(user.trial_device_minutes ?? 2);
  const pickPlan = (p) => {   // a full account takes the new plan's limits (still editable); a trial keeps its per-device minutes
    if (!trial && p !== plan) { const [d, m, dev] = PLAN_LIMITS[p] || PLAN_LIMITS.pro; setMinutes(d); setMonthly(m); setDevices(dev); }
    setPlan(p);
  };
  const pickTrial = (v) => {
    if (!v && trial) { const [d, m, dev] = PLAN_LIMITS[plan] || PLAN_LIMITS.pro; setMinutes(d); setMonthly(m); setDevices(dev); }   // back to a full account
    setTrial(v);
  };
  const [role, setRole] = useState(user.is_admin ? 'admin' : 'user');
  const locked = !superadmin && user.is_superadmin && !self;   // only the owner can change the owner account
  const [list, setList] = useState(null);
  const pick = (d) => ({ bought: d.bought_credits ?? d.credit_minutes ?? 0, plan: d.plan_credits || 0, held: d.held_credits || 0, act: d.activation_credits || 0 });
  const [bal, setBal] = useState(pick(user));   // bought / plan / frozen plan / activation credits (plan_credits.py)
  const [expires, setExpires] = useState(user.expires_at || null);
  const [addMonths, setAddMonths] = useState(1);
  const [refCode, setRefCode] = useState('');
  const [referral, setReferral] = useState(user.referral || null);
  const otherCode = !referral && user.has_referral;   // set with another admin's code: this admin may not see whose
  const extend = (body, ask) => { if (ask && !window.confirm(ask)) return; run(async () => { const { data } = await axios.patch(`/api/admin/users/${user.id}`, body); setExpires(data.expires_at || null); setBal(pick(data)); }); };
  const [activated, setActivated] = useState(!!user.free_activated);
  const [activeUntil, setActiveUntil] = useState(user.free_active_until || null);
  const [endedAt, setEndedAt] = useState(user.free_ended_at || null);
  const [keyChange, setKeyChange] = useState(!!user.key_change);
  const freeKey = !user.is_admin && !user.is_trial && ((user.plan || 'pro') === 'free' || user.plan_ended);   // a paid plan that ended is a Free account too
  const activate = (on) => {
    if (on && !window.confirm(tr('Activate this Free account for one month? Do this after the 500 THB monthly payment. The activation credits from Settings are added and expire with the month.'))) return;
    if (!on && !window.confirm(tr('End the activation now? The key is removed and unused activation credits expire (bought credits stay).'))) return;
    run(async () => { const { data } = await axios.patch(`/api/admin/users/${user.id}`, { free_activate: on }); setActivated(!!data.free_activated); setActiveUntil(data.free_active_until || null); setEndedAt(data.free_ended_at || null); setKeyChange(!!data.key_change); setBal(pick(data)); });
  };
  const allowKeyChange = (on) => run(async () => { const { data } = await axios.patch(`/api/admin/users/${user.id}`, { key_change: on }); setKeyChange(!!data.key_change); });
  // Owner, 2026-12-22: the admin can add (test & save) or re-test a Free user's Gemini key for users who cannot do it themselves.
  const [gk, setGk] = useState(user.gemini_key || null);
  const [newKey, setNewKey] = useState('');
  const [keyMsg, setKeyMsg] = useState(null);   // { ok, text }
  const [keyBusy, setKeyBusy] = useState(false);
  const keyCall = async (fn) => {
    setKeyBusy(true); setKeyMsg(null);
    try {
      const { data } = await fn();
      setGk(data.gemini_key || null);
      if (data.key_change === false) setKeyChange(false);
      setKeyMsg(data.ok ? { ok: true, text: tr('The key works.') } : { ok: false, text: data.message || tr('Not working') });
      if (data.ok) setNewKey('');
    } catch (e) { setKeyMsg({ ok: false, text: errText(e) }); }
    setKeyBusy(false);
  };
  const saveKey = () => keyCall(() => axios.put(`/api/admin/users/${user.id}/gemini-key`, { key: newKey.trim() }));
  const testKey = () => keyCall(() => axios.post(`/api/admin/users/${user.id}/gemini-key/test`));
  const [addMin, setAddMin] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const loadDevices = () => axios.get(`/api/admin/users/${user.id}/devices`).then((r) => setList(r.data.items)).catch((e) => setError(errText(e)));
  useEffect(() => { loadDevices(); }, []);

  const run = async (fn) => { setBusy(true); setError(''); try { await fn(); } catch (err) { setError(errText(err)); } finally { setBusy(false); } };
  const save = (e) => { e.preventDefault(); run(async () => {
    const isTrial = !user.is_admin && trial;
    await axios.patch(`/api/admin/users/${user.id}`, { ...(isTrial ? { trial_device_minutes: Number(trialMin) } : { daily_minutes: Number(minutes), monthly_minutes: Number(monthly), device_limit: devices }), status, status_reason: status === 'active' ? '' : reason, ...(user.is_admin ? {} : { is_trial: trial, plan }), ...(superadmin && !user.is_superadmin ? { role } : {}) });
    onSaved();
  }); };
  const regenerate = () => { if (!window.confirm(tr('Make a new password? The old one stops working and the user is signed out everywhere.'))) return; run(async () => {
    const { data } = await axios.post(`/api/admin/users/${user.id}/reset-password`);
    onCredentials({ username: data.username, password: data.password });
  }); };
  const suspended = user.status !== 'active' || (expires && daysLeft(expires) <= 0 && !user.is_admin);
  const canDelete = !self && !user.is_superadmin && (superadmin || !user.is_admin);
  const remove = () => { if (!window.confirm(tr('Delete the account "{u}" for good? Its videos, top-up requests and devices are deleted too. This cannot be undone.', { u: user.email }))) return; run(async () => { await axios.delete(`/api/admin/users/${user.id}`); onSaved(); }); };
  const removeDevice = (d) => run(async () => { await axios.delete(`/api/admin/users/${user.id}/devices/${d.id}`); await loadDevices(); });
  const resetFree = (d) => run(async () => { await axios.post(`/api/admin/users/${user.id}/devices/${d.id}/reset-free`); await loadDevices(); });
  const removeAll = () => { if (!window.confirm(tr('Sign this login out of all devices?'))) return; run(async () => { await axios.delete(`/api/admin/users/${user.id}/devices`); await loadDevices(); }); };

  return (
    <Sheet title={user.email} onClose={onClose}>
      <form onSubmit={save} className="space-y-3">
        <div>
          <p className="mb-1.5 text-xs text-ink-soft">{tr('Account status')}</p>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {['active', 'paused', 'deactivated', 'banned'].map((st) => (
              <button type="button" key={st} disabled={self && st !== 'active'} onClick={() => setStatus(st)}
                className={`rounded-2xl border px-2 py-2 text-xs capitalize disabled:opacity-40 ${status === st ? 'border-violet-400 bg-violet-500/30 text-ink' : 'border-violet-200 text-ink-soft hover:bg-violet-50'}`}>{tr(statusName(st))}</button>
            ))}
          </div>
          <p className="mt-1.5 text-xs text-ink-faint">{tr(STATUS_HELP[status])}</p>
          {status !== 'active' && <input className={`${field} mt-2`} placeholder={tr('Reason (only you see it)')} value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} />}
        </div>
        {!user.is_admin && <TypePicker value={trial} onChange={pickTrial} disabled={locked} />}
        {!user.is_admin && <PlanPicker value={plan} onChange={pickPlan} disabled={locked} />}
        {trial && !user.is_admin && <TrialMinutes value={trialMin} onChange={setTrialMin} />}
        {!(trial && !user.is_admin) && <DevicePolicy value={devices} onChange={setDevices} />}
        {!(trial && !user.is_admin) && <>
        <label className="block text-xs text-ink-soft">{tr('Daily credits')}<input className={`${field} mt-1`} type="number" min="0" value={minutes} onChange={(e) => setMinutes(e.target.value)} required /></label>
        <label className="block text-xs text-ink-soft">{tr('Monthly credits')}<input className={`${field} mt-1`} type="number" min="0" value={monthly} onChange={(e) => setMonthly(e.target.value)} required /></label>
        </>}
        {user.is_superadmin
          ? <p className="rounded-2xl bg-violet-500/10 px-3 py-2 text-xs text-violet-600">{tr('Superadmin (owner): sees everything, including Settings.')}</p>
          : superadmin && <RolePicker value={role} onChange={setRole} disabled={self} />}
        {locked && <p className="rounded-2xl bg-amber-500/10 px-3 py-2 text-xs text-amber-700">{tr('Only the owner (superadmin) can change the owner account.')}</p>}
        {self && <p className="text-xs text-ink-faint">{tr('You cannot disable or demote your own account.')}</p>}

        <div className="rounded-2xl border border-violet-100 p-3">
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm font-medium">{tr('Devices')} <span className="text-xs text-ink-soft">({list ? list.length : '…'} / {devices === 0 ? tr('any') : devices})</span></p>
            {list && list.length > 0 && <button type="button" className="text-xs text-ink-soft hover:text-rose-600" onClick={removeAll} disabled={busy}>{tr('Remove all')}</button>}
          </div>
          {list && list.length === 0 && <p className="mt-2 text-xs text-ink-faint">{tr('No device has logged in yet.')}</p>}
          <ul className="mt-2 divide-y divide-violet-100">
            {(list || []).map((d) => (
              <li key={d.id} className="flex items-start justify-between gap-2 py-2 text-xs">
                <div className="min-w-0"><p className="flex items-center gap-1.5 text-ink"><Monitor size={13} />{d.name || tr('Unknown device')}</p>
                  <p className="mt-0.5 text-ink-soft">{d.ip || '–'} · {tr('first')} {fmtTime(d.first_seen)} · {tr('last')} {fmtTime(d.last_seen)}</p>
                  {(user.is_trial || d.free_used_seconds > 0) && <p className="mt-0.5 text-ink-soft">{tr('Trial time used: {u} of {t} s', { u: Math.round(d.free_used_seconds || 0), t: Math.round(d.free_total_seconds || 120) })}
                    {d.free_used_seconds > 0 && <button type="button" className="ml-2 font-medium text-violet-600 hover:underline" onClick={() => resetFree(d)} disabled={busy}>{tr('Reset')}</button>}</p>}</div>
                <button type="button" className="shrink-0 text-ink-soft hover:text-rose-600" aria-label={tr('Remove')} onClick={() => removeDevice(d)} disabled={busy}><Trash2 size={14} /></button>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] text-ink-faint">{tr('A website cannot read the real device name, so the browser and system are shown. When the login is at its device limit, a new login signs out the device used longest ago. Removing a device signs it out.')}</p>
        </div>

        {freeKey && (
          <div className="rounded-2xl border border-violet-100 p-3" data-testid="free-activation">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-sm font-medium">{tr('Free plan activation')}: {activated ? <span className="text-emerald-600">{tr('Activated')}{activeUntil ? ` · ${tr('Active until {d}', { d: fmtDay(activeUntil) })}` : ''}</span> : endedAt ? <span className="text-rose-600">{tr('Ended on {d}', { d: fmtDay(endedAt) })}</span> : <span className="text-amber-600">{tr('Not activated')}</span>}</p>
              <button type="button" className={activated ? btnGhost : btnPrimary} disabled={busy || locked} onClick={() => activate(!activated)}>{activated ? tr('End now') : tr('Activate')}</button>
            </div>
            <p className="mt-1 text-[11px] text-ink-faint">{tr('Activation lasts one month (500 THB a month). It opens the Gemini API key box in the app and adds the activation credits set in Settings. When the month ends, the key is removed, unused activation credits expire, and the user asks you to activate again.')}</p>
            {activated && (
              <div className="mt-3 border-t border-violet-100 pt-3">
                <p className="text-xs text-ink-soft">{tr('Gemini API key')}: {gk ? <span className="font-mono text-ink">••••{gk.last4}</span> : tr('Not added')}{gk && gk.status !== 'ok' ? ` · ${tr('Not working')}` : ''}</p>
                <div className="mt-2 flex flex-wrap gap-2" data-testid="admin-key">
                  <input type="password" autoComplete="off" className={`${field} !w-auto min-w-[12rem] flex-1`} value={newKey}
                    onChange={(e) => setNewKey(e.target.value)} placeholder={gk ? tr('Paste a new key to replace it') : tr('Paste the user\'s Gemini API key')} />
                  <button type="button" className={btnPrimary} disabled={keyBusy || locked || !newKey.trim()} onClick={saveKey}>{keyBusy ? '…' : tr('Test & save')}</button>
                  {gk && <button type="button" className={btnGhost} disabled={keyBusy || locked} onClick={testKey}>{tr('Test key')}</button>}
                </div>
                {keyMsg && <p className={`mt-1 text-xs ${keyMsg.ok ? 'text-emerald-600' : 'text-rose-600'}`}>{trs(keyMsg.text)}</p>}
                <p className="mt-1 text-[11px] text-ink-faint">{tr('The key is tested with one tiny request and saved only when it works. It is stored encrypted, never shown again, and locked like a key the user saved. Make it in a NEW project in Google AI Studio: free requests are counted per project.')}</p>
                <label className="mt-2 flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={keyChange} disabled={busy || locked} onChange={(e) => allowKeyChange(e.target.checked)} />
                  {tr('Allow the user to change the key')}
                </label>
                <p className="mt-1 text-[11px] text-ink-faint">{tr('A key that passed its test is locked. Allow a change and the user can save one new key (it locks again once it passes) or remove it.')}</p>
              </div>
            )}
          </div>
        )}

        {!user.is_admin && (
          <div className="rounded-2xl border border-violet-100 p-3">
            <p className="text-sm font-medium">{tr('Subscription')}: {!expires ? <span className="text-ink-soft">{tr('No end date')}</span>
              : daysLeft(expires) > 0 ? <span className="text-violet-600">{tr('until {d} ({n} days left)', { d: fmtDay(expires), n: daysLeft(expires) })}</span>
                : <span className="text-rose-600">{tr('suspended · ended {d}', { d: fmtDay(expires) })}</span>}</p>
            <div className="mt-2"><MonthPicker value={addMonths} onChange={setAddMonths} /></div>
            <div className="mt-2 flex flex-wrap gap-2">
              <button type="button" className={btnPrimary} disabled={busy || locked} onClick={() => extend({ extend_months: addMonths })}>{addMonths === 1 ? tr('Add 1 month') : tr('Add {n} months', { n: addMonths })}</button>
              {expires && <button type="button" className={btnGhost} disabled={busy || locked} onClick={() => extend({ no_expiry: true }, tr('Remove the end date? The login will then never end by itself.'))}>{tr('Remove end date')}</button>}
            </div>
            <p className="mt-2 text-[11px] text-ink-faint">{tr('Months are added to the end date, or counted from today when it has already passed. After the end date the user is signed out and cannot log in until you add months.')}</p>
          </div>
        )}

        {!user.is_admin && (
          <div className="rounded-2xl border border-violet-100 p-3">
            <p className="flex items-center gap-1.5 text-sm font-medium"><Gift size={14} />{tr('Referral')}: {referral
              ? <span className="text-violet-600">{referral.code}{superadmin && referral.admin_label ? ` · ${tr('brought in by {a}', { a: referral.admin_label })}` : ''}</span>
              : otherCode ? <span className="text-ink-soft">{tr("another admin's code")}</span> : <span className="text-ink-soft">{tr('none')}</span>}</p>
            {((!referral && !otherCode) || superadmin) && (
              <div className="mt-2 flex gap-2">
                <input className={`${field} uppercase`} type="text" autoCapitalize="characters" spellCheck={false} placeholder="RC-XXXXXXXX" value={refCode} maxLength={40} onChange={(e) => setRefCode(e.target.value)} />
                <button type="button" className={btnGhost} disabled={busy || locked || !refCode.trim()} onClick={() => run(async () => { const { data } = await axios.patch(`/api/admin/users/${user.id}`, { referral_code: refCode.trim() }); setReferral(data.referral); setRefCode(''); })}>{tr(referral ? 'Change' : 'Add')}</button>
                {referral && superadmin && <button type="button" className={btnGhost} disabled={busy} onClick={() => { if (window.confirm(tr('Remove the referral code from this account?'))) run(async () => { await axios.patch(`/api/admin/users/${user.id}`, { referral_code: '' }); setReferral(null); }); }}>{tr('Remove')}</button>}
              </div>
            )}
            {!superadmin && referral && <p className="mt-2 text-[11px] text-ink-faint">{tr('Only the owner (superadmin) can change or remove a referral code that is already set.')}</p>}
          </div>
        )}

        <div className="rounded-2xl border border-violet-100 p-3">
          <p className="text-sm font-medium">{tr('Bought credits')}: <span className="text-violet-600">{bal.bought} {tr('credits')}</span> <span className="text-[11px] font-normal text-ink-faint">{tr('(never expire)')}</span></p>
          {(bal.plan > 0 || bal.act > 0) && <p className="mt-1 text-xs text-ink-soft" data-testid="plan-credits">{tr('Plan credits usable now')}: <b className="text-ink">{Math.round((bal.plan + bal.act) * 100) / 100}</b>{bal.act > 0 ? ` (${tr('{n} from the Free activation', { n: bal.act })})` : ''}</p>}
          {bal.held > 0 && <p className="mt-1 text-xs text-amber-700" data-testid="held-credits">❄ {tr('Plan credits on hold')}: <b>{bal.held}</b> · {tr('kept from the ended plan; usable again after the Free activation or a renewal')}</p>}
          <div className="mt-2 flex gap-2">
            <input className={field} type="number" step="1" placeholder={tr('Credits to add (negative takes back)')} value={addMin} onChange={(e) => setAddMin(e.target.value)} />
            <button type="button" className={btnGhost} disabled={busy || !Number(addMin)} onClick={() => run(async () => { const { data } = await axios.post(`/api/admin/users/${user.id}/credit`, { minutes: Number(addMin) }); setBal(pick(data)); setAddMin(''); })}>{tr('Add')}</button>
          </div>
        </div>
        <button type="button" className={`${btnGhost} w-full`} onClick={regenerate} disabled={busy}><KeyRound size={14} />{tr('Make a new password')}</button>
        {canDelete && (
          <div className="rounded-2xl border border-red-500/20 bg-red-500/5 p-3">
            <button type="button" onClick={remove} disabled={busy || !suspended}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-2xl bg-rose-500 px-3 py-2 text-sm font-medium text-white hover:bg-rose-600 disabled:opacity-40"><Trash2 size={14} />{tr('Delete account')}</button>
            <p className="mt-1.5 text-[11px] text-ink-faint">{suspended ? tr('Deletes the login with its videos, top-up requests and devices. This cannot be undone.') : tr('Only a suspended account can be deleted: set the status to Suspended and save first (an account whose time has ended is suspended already).')}</p>
          </div>
        )}
        {error && <p className="text-sm text-rose-500">{trs(error)}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" className={btnGhost} onClick={onClose}>{tr('Cancel')}</button>
          <button className={btnPrimary} disabled={busy}>{tr('Save')}</button>
        </div>
      </form>
    </Sheet>
  );
}

const FILTERS = ['', 'active', 'paused', 'deactivated', 'banned'];

export default function UsersPage({ me, superadmin, openJobsFor }) {
  const { tr } = useI18n();
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState(undefined); // undefined = closed, null = new user, object = edit
  const [detail, setDetail] = useState(null);   // the account whose detail page is open
  const [creds, setCreds] = useState(null);
  const { data, error, loading, reload } = useApi(`/api/admin/users?q=${encodeURIComponent(query)}&page=${page}&status=${status}`, { every: 15000 });

  useEffect(() => { const t = setTimeout(() => { setQuery(q); setPage(1); }, 300); return () => clearTimeout(t); }, [q]);
  const items = data?.items || [];
  const usage = (u) => tr('{used} / {limit} credits', { used: u.used_minutes_today, limit: u.daily_minutes });
  const monthUsage = (u) => tr('{used} / {limit} credits', { used: u.used_minutes_month ?? 0, limit: u.monthly_minutes });
  const pct = (u) => Math.min(100, u.daily_minutes ? (u.used_minutes_today / u.daily_minutes) * 100 : 100);
  const monthPct = (u) => Math.min(100, u.monthly_minutes ? ((u.used_minutes_month ?? 0) / u.monthly_minutes) * 100 : 100);
  const bar = (p) => <div className="mt-1 h-1.5 w-24 overflow-hidden rounded-full bg-violet-50"><div className={`h-full ${p > 90 ? 'bg-red-500 text-white' : 'bg-violet-500 text-white'}`} style={{ width: `${p}%` }} /></div>;
  const devLabel = (u) => (u.last_device ? `${u.last_device}` : tr('Never logged in'));
  const limitLabel = (u) => `${u.device_count} / ${u.device_limit === 0 ? tr('any') : u.device_limit}`;
  const Tags = ({ u }) => (<>
    {u.is_admin && <span className="inline-flex items-center gap-1 rounded-full bg-violet-500/15 px-2 py-0.5 text-[11px] text-violet-600"><ShieldCheck size={11} />{tr(u.is_superadmin ? 'superadmin' : 'admin')}</span>}
    {u.is_trial && <span className="inline-block rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] text-amber-700">{tr('Trial')}</span>}
    {!u.is_admin && !u.is_trial && <PlanTag plan={u.plan} />}
    {u.referral && <span className="inline-flex items-center gap-1 rounded-full bg-pink-500/10 px-2 py-0.5 text-[11px] text-pink-600" title={u.referral.code}><Gift size={11} />{superadmin ? u.referral.admin_label : u.referral.code}</span>}
    {u.status !== 'active' && <StatusChip status={u.status} />}
    {u.free_activated && u.free_active_until ? <span className={`inline-block rounded-full px-2 py-0.5 text-[11px] ${daysLeft(u.free_active_until) <= 5 ? 'bg-amber-500/15 text-amber-700' : 'bg-emerald-500/10 text-emerald-700'}`}>{tr('Free active until {d}', { d: fmtDay(u.free_active_until) })}</span>
      : u.free_ended_at ? <span className="inline-block rounded-full bg-red-500/15 px-2 py-0.5 text-[11px] text-rose-600">{tr('Free ended {d}', { d: fmtDay(u.free_ended_at) })}</span> : null}
    {u.plan_ended ? <span className="inline-block rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] text-amber-700">{tr('plan ended {d} · now Free', { d: fmtDay(u.expires_at) })}</span>
     : u.expired ? <span className="inline-block rounded-full bg-red-500/15 px-2 py-0.5 text-[11px] text-rose-600">{tr('suspended · ended {d}', { d: fmtDay(u.expires_at) })}</span>
      : u.expires_at && !u.is_admin ? <span className={`inline-block rounded-full px-2 py-0.5 text-[11px] ${daysLeft(u.expires_at) <= 7 ? 'bg-amber-500/15 text-amber-700' : 'bg-violet-50 text-ink-soft'}`}>{tr('until {d}', { d: fmtDay(u.expires_at) })}</span> : null}
  </>);

  return (
    <div>
      <div className="mb-3 flex gap-2">
        <div className="relative min-w-0 flex-1">
          <Search size={15} className="absolute left-3 top-2.5 text-ink-faint" />
          <input className={`${field} pl-9`} placeholder={tr('Search username…')} value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <button className={btnPrimary} onClick={() => setEditing(null)} aria-label={tr('Add user')}><Plus size={16} /><span className="hidden sm:inline">{tr('Add user')}</span></button>
      </div>
      <div className="mb-3 flex gap-2 overflow-x-auto">
        {FILTERS.map((f) => (
          <button key={f || 'all'} onClick={() => { setStatus(f); setPage(1); }}
            className={`shrink-0 rounded-full border px-3 py-1 text-xs ${status === f ? 'border-violet-400 bg-violet-500/30 text-ink' : 'border-violet-200 text-ink-soft hover:bg-violet-50'}`}>{f ? tr(statusName(f)) : tr('All')}</button>
        ))}
      </div>
      <ErrorBox error={error} onRetry={reload} />
      <Card className="overflow-hidden !p-0">
        <table className="hidden w-full text-sm md:table">
          <thead className="bg-white text-left text-xs text-ink-soft">
            <tr><th className="px-4 py-3">{tr('Username')}</th><th className="px-4 py-3">{tr('Device')}</th><th className="px-4 py-3">{tr('IP')}</th><th className="px-4 py-3">{tr('Last seen')}</th><th className="px-4 py-3">{tr('Today')}</th><th className="px-4 py-3">{tr('This month')}</th><th className="px-4 py-3" /></tr>
          </thead>
          <tbody className="divide-y divide-violet-100">
            {items.map((u) => (
              <tr key={u.id} className="hover:bg-violet-50/40">
                <td className="px-4 py-3"><div className="flex flex-wrap items-center gap-2"><button type="button" className="break-all text-left font-medium text-violet-700 hover:underline" onClick={() => setDetail(u)}>{u.email}</button><Tags u={u} /></div>
                  {u.status_reason && u.status !== 'active' && <p className="mt-0.5 text-[11px] text-ink-faint">{u.status_reason}</p>}</td>
                <td className="px-4 py-3 text-ink-soft"><div>{devLabel(u)}</div><div className="text-[11px] text-ink-faint">{tr('devices')} {limitLabel(u)}</div></td>
                <td className="px-4 py-3 text-ink-soft">{u.last_ip || '–'}</td>
                <td className="px-4 py-3 text-ink-soft">{fmtTime(u.last_seen)}</td>
                <td className="px-4 py-3 text-ink-soft"><div>{usage(u)}</div>{bar(pct(u))}</td>
                <td className="px-4 py-3 text-ink-soft"><div>{monthUsage(u)}</div>{bar(monthPct(u))}</td>
                <td className="px-4 py-3"><div className="flex justify-end gap-2">
                  <button className={btnGhost} onClick={() => setDetail(u)}><Eye size={14} />{tr('Details')}</button>
                  <button className={btnGhost} onClick={() => openJobsFor(u)}>{tr('Videos')}</button>
                  <button className={btnGhost} onClick={() => setEditing(u)}><Pencil size={14} />{tr('Manage')}</button>
                </div></td>
              </tr>
            ))}
          </tbody>
        </table>
        <ul className="divide-y divide-violet-100 md:hidden">
          {items.map((u) => (
            <li key={u.id} className="p-4">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0"><button type="button" className="break-all text-left text-sm font-medium text-violet-700" onClick={() => setDetail(u)}>{u.email}</button><div className="mt-1 flex flex-wrap gap-1.5"><Tags u={u} /></div></div>
                <button className={btnGhost} onClick={() => setEditing(u)} aria-label={tr('Manage')}><Pencil size={14} /></button>
              </div>
              <div className="mt-2 space-y-1 text-xs text-ink-soft">
                <div>{devLabel(u)} · {u.last_ip || '–'} · {tr('devices')} {limitLabel(u)}</div>
                <div>{tr('Last seen')} {fmtTime(u.last_seen)}</div>
              </div>
              <div className="mt-2 flex items-end justify-between text-xs text-ink-soft">
                <div>{tr('Today')} {usage(u)}{bar(pct(u))}<div className="mt-1">{tr('This month')} {monthUsage(u)}</div></div>
                <span className="flex gap-3"><button className="underline" onClick={() => setDetail(u)}>{tr('Details')}</button><button className="underline" onClick={() => openJobsFor(u)}>{tr('Videos')}</button></span>
              </div>
            </li>
          ))}
        </ul>
        {!items.length && <p className="p-6 text-center text-sm text-ink-faint">{loading ? tr('Loading…') : tr('No users found.')}</p>}
      </Card>
      {data && <Pager page={data.page} perPage={data.per_page} total={data.total} onPage={setPage} />}
      {editing === null && <CreateForm superadmin={superadmin} defaultMinutes={data?.default_daily_minutes} defaultMonthly={data?.default_monthly_minutes} onClose={() => setEditing(undefined)}
        onCreated={(u) => { setEditing(undefined); setCreds({ username: u.email, password: u.password, expires: u.expires_at }); reload(); }} />}
      {editing && <EditSheet key={editing.id} user={editing} me={me} superadmin={superadmin} defaultMinutes={data?.default_daily_minutes} defaultMonthly={data?.default_monthly_minutes} onClose={() => { setEditing(undefined); reload(); }} onSaved={() => { setEditing(undefined); reload(); }}
        onCredentials={(c) => { setEditing(undefined); setCreds(c); reload(); }} />}
      {detail && <UserDetail id={detail.id} superadmin={superadmin} onClose={() => setDetail(null)}
        onManage={() => { const u = detail; setDetail(null); setEditing(u); }} onAllVideos={() => { const u = detail; setDetail(null); openJobsFor(u); }} />}
      {creds && <Credentials username={creds.username} password={creds.password} expires={creds.expires} onClose={() => setCreds(null)} />}
    </div>
  );
}
