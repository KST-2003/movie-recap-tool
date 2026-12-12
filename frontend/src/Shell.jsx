import React, { useEffect, useRef, useState } from 'react';
import { LangSwitch, useI18n } from './i18n.jsx';
import Mascot, { Brand } from './Mascot.jsx';
import { isNative, nativeVersionLabel } from './native.js';

// App frame (Recat look): white sidebar on wide screens; on phones a small top bar + a bottom tab bar, the account sheet
// (allowance meters, language, log out) opens from the round button at the top right.
const ICONS = {
  create: <path d="M12 5v14M5 12h14" />,
  history: <><rect x="3" y="5" width="18" height="14" rx="3" /><path d="M10 9.5v5l4.5-2.5z" /></>,
  topup: <><rect x="3" y="6" width="18" height="13" rx="3" /><path d="M3 10.5h18M7 15h3" /></>,
  usage: <path d="M5 19V11M12 19V5M19 19v-6" />,
  profile: <><circle cx="12" cy="8.5" r="3.5" /><path d="M5 19.5c1.2-3.3 3.8-5 7-5s5.8 1.7 7 5" /></>,
  help: <><circle cx="12" cy="12" r="9" /><path d="M9.5 9.5a2.5 2.5 0 1 1 3.3 2.4c-.5.2-.8.6-.8 1.1v.5M12 16.5h.01" /></>,
  presets: <><rect x="4" y="4" width="6.5" height="6.5" rx="1.5" /><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5" /><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5" /><path d="M16.75 13.5v6.5M13.5 16.75H20" /></>,   // Tools (the page key stays "presets")
};
const NAV = [
  ['create', 'Create video', 'Create'],
  ['presets', 'Tools', 'Tools'],   // owner, 2026-12-05: "Tools" = presets, thumbnails, voice clone, sound library (page key kept)
  ['history', 'My library', 'Library'],   // owner, 2026-12-06: everything the user made (videos, thumbnails)
  ['topup', 'Top up', 'Top up'],
  ['profile', 'Profile', 'Profile'],   // owner, 2026-12-03: replaces "My usage" (the usage details open from the profile)
  ['help', 'Help & FAQ', 'Help'],
];
function Icon({ name, className = 'h-5 w-5' }) {
  return <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{ICONS[name]}</svg>;
}

// The store app (Capacitor) has no Top up page and shows no bought-minutes balance for now: Apple / Google want their own in-app purchase for
// digital goods, so the bank-QR top-up stays on the website until that is decided. (App.jsx also hides the page itself.)
const NAV_SHOWN = isNative ? NAV.filter(([key]) => key !== 'topup') : NAV;
const TABS = NAV_SHOWN.filter(([key]) => key !== 'help');   // phone bottom bar: Help is in the account sheet instead (no room for a 6th tab)

const PLAN_LABEL = { free: 'Standard', plus: 'Plus', pro: 'Pro' };
const mins = (seconds) => Math.max(0, seconds || 0) / 60;
const freeClock = (seconds) => { const s = Math.max(0, Math.floor(seconds || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };

function Meter({ label, used, limit }) {
  const { tr } = useI18n();
  const pct = limit > 0 ? Math.min(100, (used / limit) * 100) : 100;
  const full = limit > 0 && used >= limit;
  const warn = pct >= 80;
  return (
    <div>
      <div className="flex justify-between text-[11px] text-ink-soft mb-1">
        <span>{label}</span>
        <span className="text-ink font-medium">{tr('{used} / {limit} credits', { used: Math.round(used), limit })}</span>
      </div>
      <div className="h-2 rounded-full bg-violet-100 overflow-hidden">
        <div className={`h-full rounded-full transition-all duration-700 ease-out ${full ? 'bg-rose-400' : warn ? 'bg-popcorn' : 'bg-gradient-to-r from-violet-400 to-pink-300'}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

// The user's own invite code (2026-12-01): made on first tap (onInvite -> POST /api/referral/mine), then shown with Copy and the number of
// accounts that joined with it.
export function InviteBox({ account, onInvite }) {
  const { tr } = useI18n();
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const inv = account.my_invite;
  if (!inv) {
    return <button type="button" disabled={busy} onClick={async () => { setBusy(true); try { await onInvite(); } catch (e) { /* stays a button */ } finally { setBusy(false); } }}
      className="text-left text-[11px] font-medium text-violet-600 hover:underline disabled:opacity-50">{tr('Get my invite code')}</button>;
  }
  const copy = async () => { try { await navigator.clipboard.writeText(inv.code); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch (e) { /* ignore */ } };
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between gap-2 text-[11px] text-ink-soft"><span>{tr('My invite code')}</span>
        <button type="button" onClick={copy} className="font-mono font-medium text-violet-600" title={tr('Copy')}>{copied ? tr('Copied') : inv.code}</button></div>
      <p className="text-[11px] text-ink-faint">{tr('Friends who joined with it: {n}', { n: inv.joined })}</p>
    </div>
  );
}

// Referral code from an admin: entered once; afterwards only shown. onReferral(code) sends it (App.jsx) and throws the server's text on refusal.
export function ReferralBox({ account, onReferral }) {
  const { tr, trs } = useI18n();
  const [code, setCode] = useState('');
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  if (account.referral_code) {
    return <div className="flex justify-between gap-2 text-[11px] text-ink-soft"><span>{tr('Referral code')}</span><span className="font-mono font-medium text-ink">{account.referral_code}</span></div>;
  }
  if (!onReferral) return null;   // codes are typed on the login page now (owner, 2026-12-01)
  if (!open) return <button type="button" onClick={() => setOpen(true)} className="text-left text-[11px] font-medium text-violet-600 hover:underline">{tr('Have a referral code?')}</button>;
  const save = async (e) => {
    e.preventDefault(); setBusy(true); setErr('');
    try { await onReferral(code.trim()); setOpen(false); setCode(''); } catch (ex) { setErr(trs(ex.message)); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={save} className="space-y-1.5">
      <p className="text-[11px] text-ink-soft">{tr('Enter the code an admin or a friend gave you. It can be entered only once.')}</p>
      <div className="flex gap-1.5">
        <input value={code} onChange={(e) => setCode(e.target.value)} maxLength={40} autoCapitalize="characters" spellCheck={false} placeholder="RC-XXXXXXXX"
          className="min-w-0 flex-1 rounded-xl border border-violet-200 bg-white px-2 py-1.5 font-mono text-xs uppercase text-ink outline-none focus:border-violet-400" />
        <button disabled={busy || !code.trim()} className="rounded-xl bg-violet-500 px-3 text-xs font-medium text-white disabled:opacity-50">{tr('Save')}</button>
      </div>
      {err && <p className="text-[11px] text-rose-600">{err}</p>}
    </form>
  );
}

function AccountBox({ account, onLogout, onDeleteAccount, onReferral, onInvite, onHelp }) {
  const { tr } = useI18n();
  const [appVersion, setAppVersion] = useState(null);   // phone app only: app version + OTA bundle
  useEffect(() => { nativeVersionLabel().then(setAppVersion); }, []);
  return (
    <>
      {account?.is_trial && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-3 text-center">
          <p className="text-sm font-semibold text-amber-700">{tr('Trial User')}</p>
          <p className="mt-1 text-[11px] text-amber-700/80">{tr('Trial: {t} of video left on this device.', { t: freeClock(account.free?.left) })}</p>
        </div>
      )}
      {account && (
        <div className="space-y-3 rounded-2xl bg-page border border-violet-100 p-3">
          {account.plan && !account.is_admin && <div className="flex justify-between text-[11px] text-ink-soft"><span>{tr('Plan')}</span><span className="font-semibold text-violet-700">{tr(PLAN_LABEL[account.plan] || 'Pro')}</span></div>}
          {account.free
            ? null
            : account.usage_by_key
            ? <>
              <Meter label={tr('Today')} used={mins(account.used_seconds)} limit={account.daily_minutes} />
              <div className="flex justify-between gap-2 text-[11px] text-ink-soft"><span>{tr('Your key')}</span><span className="text-right font-medium text-ink">{account.gemini_key?.set ? tr('{n} requests left today', { n: account.gemini_key.blocked ? 0 : account.gemini_key.left }) : tr('Not added')}</span></div>
            </>
            : <>
              <Meter label={tr('Today')} used={mins(account.used_seconds)} limit={account.daily_minutes} />
              <Meter label={tr('This month')} used={mins(account.month_used_seconds)} limit={account.monthly_minutes} />
            </>}
          {!isNative && <div className="flex justify-between text-[11px] text-ink-soft"><span>{tr('Bought credits')}</span><span className="text-ink font-medium">{Math.floor(mins(account.credit_seconds))} {tr('credits')}</span></div>}
          {!account.is_admin && <ReferralBox account={account} onReferral={onReferral} />}
          {!account.is_admin && account.plan !== 'free' && !account.is_trial && onInvite && <InviteBox account={account} onInvite={onInvite} />}
          {account.expires_at && (() => {
            if (account.plan_ended) return null;   // the plan ended: the yellow notice explains it (Free, bought credits)
            const endAt = account.expires_at;
            const days = Math.ceil((new Date(endAt) - Date.now()) / 86400000);
            return (
              <div className="flex justify-between gap-2 text-[11px] text-ink-soft"><span>{tr('Valid until')}</span>
                <span className={`text-right font-medium ${days <= 7 ? 'text-amber-700' : 'text-ink'}`}>{new Date(endAt).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' })}{` · ${days > 0 ? tr('{n} days left', { n: days }) : tr('Ended')}`}</span></div>
            );
          })()}
        </div>
      )}
      <div className="mt-auto space-y-3">
        {onHelp && <button type="button" onClick={onHelp} className="block text-sm font-medium text-violet-600 hover:underline">{tr('Help & FAQ')}</button>}
        {account && <p className="text-xs text-ink-soft break-all">{account.email}</p>}
        <div className="flex items-center justify-between">
          <LangSwitch />
          <button type="button" onClick={onLogout} className="text-xs font-medium text-ink-soft hover:text-violet-600">{tr('Log out')}</button>
        </div>
        {account && !account.is_admin && onDeleteAccount && (
          <button type="button" onClick={onDeleteAccount} className="block text-xs font-medium text-rose-600/80 hover:text-rose-700 hover:underline">{tr('Delete my account')}</button>
        )}
        {appVersion && <p className="text-[10px] text-ink-faint">Recat {appVersion}</p>}
      </div>
    </>
  );
}

// Number badge (new notifications on the Profile tab, owner 2026-12-12)
export function NavBadge({ n, className = '' }) {
  return <span className={`inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-pink-500 px-1 text-[10px] font-bold leading-none text-white ring-2 ring-white ${className}`} data-testid="nav-badge">{n > 9 ? '9+' : n}</span>;
}

export default function Shell({ view, setView, account, onLogout, onDeleteAccount, onReferral, onInvite, children, menuOpen, onMenuChange, badges = {} }) {
  const { tr } = useI18n();
  const [internalOpen, setInternalOpen] = useState(false);
  const open = menuOpen ?? internalOpen;
  const setOpen = onMenuChange || setInternalOpen;
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => e.key === 'Escape' && setOpen(false);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);
  // The phone top bar's real height (status bar + content + border) as --topbar-h, so sticky page headers
  // (Tools) sit exactly under it on every phone instead of at a guessed offset.
  const barRef = useRef(null);
  useEffect(() => {
    const el = barRef.current;
    if (!el) return undefined;
    const set = () => document.documentElement.style.setProperty('--topbar-h', `${el.getBoundingClientRect().height}px`);
    set();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(set) : null;
    ro?.observe(el);
    window.addEventListener('resize', set);
    return () => { ro?.disconnect(); window.removeEventListener('resize', set); };
  }, []);
  const trial = !!account?.is_trial;
  const left = account && !trial ? Math.floor(account.remaining_seconds / 60) : null;   // trial: time per device instead
  const navOn = (key) => view === key || (key === 'profile' && (view === 'usage' || view === 'notifications')) || (key === 'history' && view === 'thumbs');   // the usage details belong to the profile
  const initial = (account?.email || '?').slice(0, 1).toUpperCase();

  return (
    <div className="min-h-screen text-ink font-sans lg:flex lg:h-screen lg:overflow-hidden">
      {/* Wide screens: sidebar */}
      <aside className="hidden lg:flex flex-col gap-6 w-64 shrink-0 h-full p-5 bg-white/80 backdrop-blur border-r border-violet-100 overflow-y-auto">
        <Brand />
        <nav className="flex flex-col gap-1.5">
          {NAV_SHOWN.map(([key, label]) => (
            <button key={key} type="button" onClick={() => setView(key)} aria-current={navOn(key) ? 'page' : undefined}
              className={`group flex items-center gap-3 px-3 py-2.5 rounded-2xl text-sm font-medium text-left ${navOn(key)
                ? 'bg-gradient-to-r from-violet-500 to-violet-400 text-white shadow-pop'
                : 'text-ink-soft hover:bg-violet-50 hover:text-violet-600'}`}>
              <span className={`flex h-8 w-8 items-center justify-center rounded-xl transition-transform duration-300 group-hover:scale-110 group-hover:-rotate-6 ${navOn(key) ? 'bg-white/20' : 'bg-violet-50 text-violet-500'}`}><Icon name={key} className="h-4 w-4" /></span>
              {tr(label)}
              {badges[key] > 0 && <NavBadge n={badges[key]} className="ml-auto" />}
            </button>
          ))}
        </nav>
        <AccountBox account={account} onLogout={onLogout} onReferral={onReferral} onInvite={onInvite} onDeleteAccount={() => { setOpen(false); onDeleteAccount?.(); }} />
      </aside>

      {/* Phones: top bar */}
      <header ref={barRef} className="lg:hidden sticky top-0 z-30 flex items-center gap-3 px-4 pb-2.5 pt-[max(0.625rem,var(--safe-top))] bg-page/75 backdrop-blur border-b border-violet-100/60">
        <Brand size="text-lg" icon="h-9 w-9" />
        {left != null && !trial && <span className="ml-auto min-w-0 truncate rounded-full bg-violet-50 px-3 py-1 text-xs font-medium text-violet-600">{tr('{n} credits left', { n: left })}</span>}
        {trial && <span className="ml-auto min-w-0 truncate rounded-full bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-700">{tr('Trial · {t} left', { t: freeClock(account.free?.left) })}</span>}
        <button type="button" aria-label={tr('Menu')} aria-expanded={open} onClick={() => setOpen(true)}
          className={`${left == null && !trial ? 'ml-auto' : ''} h-9 w-9 shrink-0 rounded-full bg-gradient-to-br from-violet-400 to-pink-300 text-sm font-bold text-white shadow-pop`}>{initial}</button>
      </header>
      {open && (
        <div className="lg:hidden fixed inset-0 z-50">
          <div className="absolute inset-0 bg-ink/40 backdrop-blur-sm" onClick={() => setOpen(false)} />
          <div className="absolute inset-x-0 bottom-0 max-h-[85vh] overflow-y-auto rounded-t-[2rem] bg-white p-5 pb-8 shadow-2xl animate-rise flex flex-col gap-4">
            <div className="flex items-center justify-between">
              <Brand size="text-lg" icon="h-9 w-9" />
              <button type="button" aria-label={tr('Close menu')} onClick={() => setOpen(false)} className="h-8 w-8 rounded-full bg-violet-50 text-ink-soft">✕</button>
            </div>
            <AccountBox account={account} onLogout={onLogout} onReferral={onReferral} onInvite={onInvite} onHelp={() => { setOpen(false); setView('help'); }} onDeleteAccount={() => { setOpen(false); onDeleteAccount?.(); }} />
          </div>
        </div>
      )}

      <main className="flex-1 min-w-0 p-4 pb-28 sm:p-6 sm:pb-28 lg:pb-6 lg:h-full lg:overflow-y-auto">{children}</main>

      {/* Phones: bottom tab bar */}
      <nav className="lg:hidden fixed inset-x-0 bottom-0 z-30 flex items-stretch justify-around gap-1 rounded-t-[1.75rem] border-t border-violet-100 bg-white/95 px-3 pt-2 pb-[max(0.5rem,var(--safe-bottom))] shadow-[0_-10px_30px_-12px_rgba(139,92,246,0.3)] backdrop-blur">
        {TABS.map(([key, label, short]) => (
          <button key={key} type="button" onClick={() => setView(key)} aria-label={tr(label)} aria-current={navOn(key) ? 'page' : undefined}
            className={`flex min-w-0 flex-1 flex-col items-center gap-0.5 rounded-2xl py-1.5 text-[11px] font-medium ${navOn(key) ? 'bg-violet-100 text-violet-600' : 'text-ink-faint'}`}>
            <span className="relative"><Icon name={key} className={`h-5 w-5 transition-transform duration-300 ${navOn(key) ? 'scale-110 -translate-y-0.5' : ''}`} />
              {badges[key] > 0 && <NavBadge n={badges[key]} className="absolute -right-2.5 -top-1.5" />}</span>
            <span className="max-w-full truncate">{tr(short)}</span>
          </button>
        ))}
      </nav>
    </div>
  );
}
