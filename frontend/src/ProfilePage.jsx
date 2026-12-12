import React, { useEffect, useState } from 'react';
import PlanEndNotice from './PlanEndNotice.jsx';
import GeminiKeyCard from './GeminiKeyCard.jsx';
import GoogleButton, { googleAvailable } from './GoogleButton.jsx';
import ContactAdmin from './ContactAdmin.jsx';
import axios from 'axios';
import { LangSwitch, useI18n } from './i18n.jsx';
import { isNative, nativeVersionLabel } from './native.js';
import { initPush, pushAvailable, pushPermission } from './push.js';
import { enableWebPush, webPushState } from './notifications.js';
import { NavBadge } from './Shell.jsx';

// Profile (owner, 2026-12-03): replaces "My usage" in the menu. A short usage summary (the full page is one tap away: "Usage details"),
// the plan + the three plans we sell, limits, language, policy guidelines and account actions. Texts carry both languages here
// (Burmese AI-written, needs a native read). Rule: never name the AI models or providers, never mention how videos are voiced.
const SITE = 'https://recat-web.bronicon.co';
export const PLAN_NAMES = { free: ['Standard', 'Standard'], plus: ['Plus', 'Plus'], pro: ['Pro', 'Pro'] };

export function clock(seconds) {
  const s = Math.max(0, Math.floor(seconds || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

export function PlanBadge({ plan, className = '' }) {
  const { lang } = useI18n();
  const name = (PLAN_NAMES[plan] || PLAN_NAMES.pro)[lang === 'my' ? 1 : 0];
  const tone = plan === 'pro' ? 'bg-gradient-to-r from-violet-500 to-pink-400 text-white' : plan === 'plus' ? 'bg-violet-100 text-violet-700' : 'bg-slate-100 text-ink-soft';
  return <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${tone} ${className}`}>{name}</span>;
}

const VOICE_TEXT = {
  standard: ['Standard voices', 'Standard အသံများ'],
  natural: ['Natural voices', 'သဘာဝ အသံများ'],
  high: ['High quality voices', 'High quality အသံများ'],
};

// Short on purpose (owner, 2026-12-04): one point per line.
const POLICY = [
  ['Make a Free account on the login page. Plus and Pro come from the admin. Do not share your password or make extra accounts.',
    'Free အကောင့်ကို login စာမျက်နှာတွင် ဖွင့်ပါ။ Plus / Pro ကို Admin က ဖွင့်ပေးပါသည်။ စကားဝှက် မမျှဝေပါနှင့်၊ အကောင့် အပို မဖွင့်ပါနှင့်။'],
  ['Free: the admin activates it for one month (+10 credits that month). Add your own Gemini API key; it locks once it works.',
    'Free: Admin က တစ်လစာ အသက်သွင်းပေးပါသည် (ထိုလ ခရက်ဒစ် ၁၀ ပါ)။ ကိုယ်ပိုင် Gemini API key ထည့်ပါ၊ အလုပ်လုပ်ပြီးလျှင် သော့ခတ်ပါမည်။'],
  ['Free: no daily limit with Hla Hla, Nwe Nwe, Zayar, Kaung and subtitles only (your own key). Other voices and thumbnails use credits.',
    'Free: လှလှ၊ နွယ်နွယ်၊ ဇေယျာ၊ ကောင်း နှင့် စာတန်းထိုးသီးသန့်ကို (ကိုယ်ပိုင် key ဖြင့်) နေ့စဉ် ကန့်သတ်ချက်မရှိ သုံးနိုင်ပါသည်။ အခြားအသံများနှင့် Thumbnail များ ခရက်ဒစ် သုံးပါသည်။'],
  ['Plan credits are used first, then bought credits (they never expire). A video that has started keeps its credits.',
    'Plan ခရက်ဒစ်ကို အရင်သုံးပြီး ဝယ်ထားသော ခရက်ဒစ်ကို နောက်မှ သုံးပါသည် (သက်တမ်း မကုန်ပါ)။ စတင်ပြီးသော ဗီဒီယို၏ ခရက်ဒစ် ပြန်မရပါ။'],
  ['When Plus or Pro ends you become Free. Plan credits left are kept on hold until you activate Free or renew; bought credits always work.',
    'Plus / Pro ကုန်လျှင် Free ဖြစ်ပါမည်။ ကျန်သော plan ခရက်ဒစ်ကို Free အသက်သွင်းသည်အထိ သို့မဟုတ် သက်တမ်းတိုးသည်အထိ ခေတ္တ ရပ်ထားပါမည်။ ဝယ်ထားသော ခရက်ဒစ် အမြဲ သုံးနိုင်ပါသည်။'],
  ['Only upload videos you may use. Nothing illegal, sexual or hateful.',
    'သုံးခွင့်ရှိသော ဗီဒီယိုသာ တင်ပါ။ ဥပဒေနှင့်မညီ၊ လိင်ပိုင်းဆိုင်ရာ၊ အမုန်းစကား မတင်ပါနှင့်။'],
  ['Videos and thumbnails are kept for 14 days. Download what you want to keep.',
    'ဗီဒီယိုနှင့် thumbnail များကို ၁၄ ရက် သိမ်းထားပါသည်။ လိုသည်ကို Download လုပ်ပါ။'],
  ['Trial logins are limited per device. Getting around the limit can get you blocked.',
    'စမ်းသပ် login များကို စက်အလိုက် ကန့်သတ်ထားပါသည်။ ရှောင်ရန် ကြိုးစားလျှင် ပိတ်ခံရနိုင်ပါသည်။'],
  ['Fake payment slips are refused and the account can be suspended.',
    'ငွေလွှဲပြေစာ အတုများကို ငြင်းပယ်ပြီး အကောင့်ကို ရပ်ဆိုင်းနိုင်ပါသည်။'],
];

// Invite friends (owner, 2026-12-03: marketing, so a big card near the top). The code is made on the first tap (onInvite ->
// POST /api/referral/mine); then it is shown large with Copy and Share (the phone's share sheet when the browser has one).
function InviteCard({ invite, onInvite, L }) {
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const make = async () => { setBusy(true); try { await onInvite(); } catch (e) { /* stays a button */ } finally { setBusy(false); } };
  const message = invite ? L(`Make Burmese recap videos with Recat Studio. Use my invite code ${invite.code} when you log in.`,
    `Recat Studio ဖြင့် မြန်မာ recap ဗီဒီယိုများ ပြုလုပ်ပါ။ Login ဝင်သည့်အခါ ကျွန်ုပ်၏ ဖိတ်ခေါ်ကုဒ် ${invite.code} ကို ထည့်ပါ။`) : '';
  const copy = async () => { try { await navigator.clipboard.writeText(invite.code); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch (e) { /* ignore */ } };
  const share = async () => { try { await navigator.share({ title: 'Recat Studio', text: message }); } catch (e) { /* cancelled */ } };
  return (
    <section className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-pink-400 via-violet-500 to-violet-600 p-5 text-white shadow-pop">
      <div aria-hidden="true" className="pointer-events-none absolute -right-6 -top-6 h-28 w-28 rounded-full bg-white/15" />
      <div aria-hidden="true" className="pointer-events-none absolute -bottom-10 right-16 h-24 w-24 rounded-full bg-popcorn/30" />
      <p className="text-lg font-bold">🎁 {L('Invite your friends', 'သူငယ်ချင်းများကို ဖိတ်ခေါ်ပါ')}</p>
      <p className="mt-1 max-w-md text-sm text-white/90">{L('Friends type it at their first login.', 'သူငယ်ချင်းများ ပထမဆုံး login တွင် ထည့်ပါ။')}</p>
      {!invite ? (
        <button type="button" disabled={busy} onClick={make}
          className="mt-4 w-full rounded-2xl bg-white px-5 py-3.5 text-base font-bold text-violet-700 shadow-lg transition-transform hover:scale-[1.02] active:scale-95 disabled:opacity-60 sm:w-auto">
          {busy ? '…' : L('Get my invite code', 'ကျွန်ုပ်၏ ဖိတ်ခေါ်ကုဒ် ရယူရန်')}
        </button>
      ) : (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-2xl bg-white/95 px-4 py-2.5 font-mono text-xl font-bold tracking-wider text-violet-700 sm:text-2xl">{invite.code}</span>
            <button type="button" onClick={copy} className="rounded-2xl bg-white/20 px-4 py-3 text-sm font-semibold hover:bg-white/30 active:scale-95">{copied ? L('Copied', 'ကူးပြီး') : L('Copy', 'ကူးရန်')}</button>
            {typeof navigator !== 'undefined' && navigator.share && <button type="button" onClick={share} className="rounded-2xl bg-white px-4 py-3 text-sm font-bold text-violet-700 active:scale-95">{L('Share', 'မျှဝေရန်')}</button>}
          </div>
          <p className="text-sm text-white/90">{L(`Friends who joined with it: ${invite.joined}`, `ဤကုဒ်ဖြင့် ဝင်ရောက်လာသော သူငယ်ချင်း: ${invite.joined}`)}</p>
        </div>
      )}
    </section>
  );
}

function Card({ title, children, action }) {
  return (
    <section className="rounded-3xl border border-violet-100 bg-white p-4 sm:p-5 shadow-card">
      {(title || action) && <div className="mb-3 flex items-center justify-between gap-3"><h3 className="text-sm font-semibold text-ink">{title}</h3>{action}</div>}
      {children}
    </section>
  );
}

function Bar({ label, used, limit, unit }) {
  const pct = limit > 0 ? Math.min(100, (used / limit) * 100) : 100;
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs text-ink-soft"><span>{label}</span><span className="font-medium text-ink">{Math.round(used)} / {limit} {unit}</span></div>
      <div className="h-2 overflow-hidden rounded-full bg-violet-50">
        <div className={`h-full rounded-full ${pct >= 100 ? 'bg-rose-400' : pct >= 80 ? 'bg-popcorn' : 'bg-gradient-to-r from-violet-400 to-pink-300'}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

// Connect / disconnect Google sign-in (backend/google_login.py). Website: Google's button; phone app: the native plugin (GoogleButton.jsx).
// Phone app: are notifications on for this phone? A button asks for permission and shows the real error if registration fails.
// Push notifications on this device: the phone app (push.js) or, on the website, the browser (notifications.js; only when the server has
// the web push keys, and on iPhone only for the Home Screen web app).
function NotificationsCard({ apiBase, L }) {
  const { lang } = useI18n();
  const [perm, setPerm] = useState(null);
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState('');
  useEffect(() => { (isNative ? pushPermission() : webPushState(apiBase)).then(setPerm); }, [apiBase]);
  if (!isNative) {
    if (!perm || perm === 'unsupported') return null;
    const turnOnWeb = async () => { setBusy(true); setRes(null); const r = await enableWebPush(apiBase, lang); setRes(r); setPerm(await webPushState(apiBase)); setBusy(false); };
    const state = res?.state || (perm === 'granted' ? 'on' : perm);
    const text = state === 'on' ? L('Notifications are on in this browser.', 'ဤ browser တွင် အကြောင်းကြားချက်များ ဖွင့်ထားပါသည်။')
      : state === 'denied' ? L('Notifications are blocked for this site. Allow them in the browser settings (the lock icon next to the address), then come back.', 'ဤဆိုက်အတွက် အကြောင်းကြားချက်များ ပိတ်ထားသည်။ Browser ဆက်တင် (လိပ်စာဘေးရှိ သော့ပုံ) တွင် ခွင့်ပြုပြီး ပြန်လာပါ။')
      : state === 'error' ? L('Could not turn on notifications. Please try again.', 'အကြောင်းကြားချက် ဖွင့်၍ မရပါ။ ထပ်ကြိုးစားပါ။')
      : L('Get gifts, news and "your video is ready" in this browser, even when Recat is closed.', 'လက်ဆောင်၊ သတင်းနှင့် "ဗီဒီယို အသင့်ဖြစ်ပြီ" ကို Recat ပိတ်ထားချိန်တွင်ပါ ဤ browser တွင် ရယူပါ။');
    return (
      <Card title={L('Push notifications', 'Push အကြောင်းကြားချက်များ')}>
        <p className={`text-sm ${state === 'error' ? 'text-rose-600' : 'text-ink-soft'}`} data-testid="push-status">{text}</p>
        {state !== 'on' && state !== 'denied' && (
          <button type="button" disabled={busy} onClick={turnOnWeb} className="mt-3 rounded-2xl bg-violet-500 px-4 py-2.5 text-sm font-semibold text-white shadow-pop disabled:opacity-60" data-testid="web-push-on">
            {busy ? '…' : L('Turn on notifications', 'အကြောင်းကြားချက်များ ဖွင့်ရန်')}
          </button>
        )}
      </Card>
    );
  }
  const turnOn = async () => {
    setBusy(true); setRes(null);
    const r = await initPush(apiBase, { force: true, onStep: setStep });
    setRes(r); setPerm(await pushPermission()); setBusy(false);
  };
  // Allowed once = allowed for good: the app saves this phone's token by itself at every login (App.jsx initPush), so no button again.
  const state = res?.state || (perm === 'granted' ? 'on' : perm);
  const text = !pushAvailable() ? L('This app version cannot get notifications yet. Update the app from the store.', 'ဤ app ဗားရှင်းတွင် အကြောင်းကြားချက် မရသေးပါ။ Store မှ app ကို update လုပ်ပါ။')
    : state === 'on' ? L('Notifications are on for this phone.', 'ဤဖုန်းအတွက် အကြောင်းကြားချက်များ ဖွင့်ထားပါသည်။')
    : state === 'denied' ? L('Notifications are blocked. Turn them on in your phone Settings → Apps → Recat Studio → Notifications, then come back.', 'အကြောင်းကြားချက်များ ပိတ်ထားသည်။ ဖုန်း Settings → Apps → Recat Studio → Notifications တွင် ဖွင့်ပြီး ပြန်လာပါ။')
    : state === 'error' ? L('Could not turn on notifications', 'အကြောင်းကြားချက် ဖွင့်၍ မရပါ') + ` (${res.step}): ${res.error}`
    : state === 'granted' ? L('Allowed on this phone. Tap the button once to connect it.', 'ဤဖုန်းတွင် ခွင့်ပြုထားသည်။ ချိတ်ဆက်ရန် ခလုတ်ကို တစ်ကြိမ်နှိပ်ပါ။')
    : L('Get news and updates from Recat Studio on this phone.', 'Recat Studio ၏ သတင်းနှင့် အပ်ဒိတ်များကို ဤဖုန်းတွင် ရယူပါ။');
  return (
    <Card title={L('Push notifications', 'Push အကြောင်းကြားချက်များ')}>
      <p className={`text-sm ${state === 'error' ? 'text-rose-600 break-words' : 'text-ink-soft'}`} data-testid="push-status">{text}</p>
      {pushAvailable() && state !== 'on' && (
        <button type="button" disabled={busy} onClick={turnOn} className="mt-3 rounded-2xl bg-violet-500 px-4 py-2.5 text-sm font-semibold text-white shadow-pop disabled:opacity-60">
          {busy ? '…' : L('Turn on notifications', 'အကြောင်းကြားချက်များ ဖွင့်ရန်')}
        </button>
      )}
      {busy && step && <p className="mt-2 text-xs text-ink-faint">{L('Step', 'အဆင့်')}: {step}…</p>}
    </Card>
  );
}

// Profile -> Notifications page (owner 2026-12-12), with the number of new ones.
function InboxRow({ unread, onOpen, L }) {
  return (
    <button type="button" onClick={onOpen} data-testid="open-notifications"
      className="flex w-full items-center gap-3 rounded-3xl border border-violet-100 bg-white p-4 text-left shadow-card transition-colors hover:bg-violet-50 sm:p-5">
      <span className="relative flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-violet-500 to-pink-400 text-xl text-white shadow-pop">
        🔔{unread > 0 && <NavBadge n={unread} className="absolute -right-1.5 -top-1.5" />}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-semibold text-ink">{L('Notifications', 'အကြောင်းကြားချက်များ')}</span>
        <span className="block truncate text-xs text-ink-soft">{unread > 0 ? L(`${unread} new`, `အသစ် ${unread} ခု`) : L('News and gifts', 'သတင်းနှင့် လက်ဆောင်များ')}</span>
      </span>
      <span className="text-lg text-violet-400" aria-hidden="true">›</span>
    </button>
  );
}

function GoogleCard({ apiBase, info, onChanged, L }) {
  const { trs } = useI18n();
  const [clientId, setClientId] = useState(null);
  const [iosId, setIosId] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  useEffect(() => { axios.get(`${apiBase}/api/auth/options`).then((r) => { setClientId(r.data.google_client_id || null); setIosId(r.data.google_ios_client_id || null); }).catch(() => {}); }, [apiBase]);
  if (!info || (!googleAvailable(clientId, iosId) && !info.connected)) return null;
  const run = async (fn) => {
    setBusy(true); setMsg('');
    try { await fn(); onChanged?.(); } catch (err) { setMsg(trs(err.response?.data?.detail) || L('Could not reach the server.', 'ဆာဗာသို့ မရောက်ပါ။')); } finally { setBusy(false); }
  };
  return (
    <Card title={L('Google sign-in', 'Google ဖြင့် ဝင်ရောက်ခြင်း')}>
      {info.connected ? (
        <div className="space-y-2 text-sm" data-testid="google-connected">
          <p className="text-ink">{L('Connected', 'ချိတ်ဆက်ထားသည်')}: <b>{info.email}</b></p>
          {info.has_password
            ? <button type="button" disabled={busy} onClick={() => run(() => axios.delete(`${apiBase}/api/auth/google/link`))} className="rounded-full px-3 py-1.5 text-xs font-semibold text-rose-600 hover:bg-rose-50 disabled:opacity-50">{L('Disconnect Google', 'Google ချိတ်ဆက်မှု ဖြုတ်ရန်')}</button>
            : <p className="text-xs text-ink-soft">{L('You log in with Google. To also log in with a password, ask the admin to set one.', 'သင် Google ဖြင့် ဝင်ပါသည်။ စကားဝှက်ဖြင့်လည်း ဝင်လိုပါက admin ကို စကားဝှက် သတ်မှတ်ပေးရန် ပြောပါ။')}</p>}
        </div>
      ) : (
        <div className={`space-y-2 ${busy ? 'pointer-events-none opacity-50' : ''}`}>
          <p className="text-xs text-ink-soft">{L('Connect your Google account to log in with it next time.', 'နောက်တစ်ကြိမ် Google ဖြင့် ဝင်နိုင်ရန် သင့် Google အကောင့်ကို ချိတ်ဆက်ပါ။')}</p>
          <GoogleButton clientId={clientId} iosClientId={iosId} onError={setMsg} text="continue_with" onToken={(tok) => run(() => axios.post(`${apiBase}/api/auth/google/link`, { id_token: tok }))} />
        </div>
      )}
      {msg && <p className="mt-2 rounded-2xl bg-rose-50 px-3 py-2 text-xs text-rose-600">{msg}</p>}
    </Card>
  );
}

export default function ProfilePage({ apiBase, account, active = true, refreshKey, onUsage, onHelp, onLogout, onDeleteAccount, onInvite, onAccountChanged, unread = 0, onNotifications, children }) {
  const { tr, lang } = useI18n();
  const my = lang === 'my';
  const L = (en, mm) => (my ? mm : en);
  const [usage, setUsage] = useState(null);
  const [plans, setPlans] = useState(null);
  const [policyOpen, setPolicyOpen] = useState(false);
  const [appVersion, setAppVersion] = useState(null);
  useEffect(() => { nativeVersionLabel().then(setAppVersion); }, []);
  useEffect(() => {
    if (!active) return;
    axios.get(`${apiBase}/api/usage`).then((r) => setUsage(r.data)).catch(() => {});
    axios.get(`${apiBase}/api/plans`).then((r) => setPlans(r.data)).catch(() => {});
  }, [apiBase, active, refreshKey]);

  const plan = account?.plan || 'pro';
  const free = account?.free;
  const trial = !!account?.is_trial;
  const minutes = (s) => (s || 0) / 60;
  const freeUntil = account?.gemini_key?.active_until ? new Date(account.gemini_key.active_until) : null;   // Free plan: activated until this date
  const expires = freeUntil || (account?.expires_at && !account?.plan_ended ? new Date(account.expires_at) : null);
  const daysLeft = expires ? Math.ceil((expires - Date.now()) / 86400000) : null;
  const ks = (n) => `${Number(n).toLocaleString('en-US')} THB`;

  return (
    <div className="stagger mx-auto max-w-3xl space-y-4">
      {/* who + plan */}
      <section className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-violet-500 via-violet-400 to-pink-300 p-5 text-white shadow-pop">
        <div className="flex items-center gap-4">
          <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full bg-white/25 text-2xl font-bold">{(account?.email || '?').slice(0, 1).toUpperCase()}</div>
          <div className="min-w-0">
            <p className="truncate text-lg font-semibold">{account?.email}</p>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-white/90">
              {trial ? <span className="rounded-full bg-amber-100 px-2.5 py-0.5 font-semibold text-amber-700">{tr('Trial User')}</span> : <PlanBadge plan={plan} className="!bg-white/95 !text-violet-700" />}
              {expires && <span>{freeUntil ? L('Free plan active until', 'Free plan အသက်ဝင်သည့် နောက်ဆုံးရက်') : L('Valid until', 'သက်တမ်းကုန်ရက်')} {expires.toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' })} · <b className={daysLeft <= 5 ? 'text-rose-600' : 'text-violet-700'} data-testid="days-left">{daysLeft > 0 ? tr('{n} days left', { n: daysLeft }) : tr('Ended')}</b></span>}
            </div>
          </div>
        </div>
      </section>

      {onNotifications && <InboxRow unread={unread} onOpen={onNotifications} L={L} />}

      <PlanEndNotice account={account} />

      {account && !account.is_admin && account.plan !== 'free' && !account.is_trial && onInvite && <InviteCard invite={account.my_invite} onInvite={onInvite} L={L} />}

      {/* usage summary */}
      <Card title={L('Usage', 'အသုံးပြုမှု')} action={<button type="button" onClick={onUsage} className="rounded-full bg-violet-50 px-3 py-1.5 text-xs font-semibold text-violet-600 hover:bg-violet-100">{L('Usage details', 'အသေးစိတ် ကြည့်ရန်')} →</button>}>
        {free && (
          <div className="mb-3 rounded-2xl bg-violet-50 p-3 text-sm text-ink">
            <b>{L('Trial', 'စမ်းသပ်')}: {L(`${clock(free.left)} left on this device`, `ဤစက်တွင် ${clock(free.left)} ကျန်သည်`)}</b>
            <p className="mt-1 text-xs text-ink-soft">{L(`${clock(free.device_total)} per device. A plan removes the limit.`, `စက်တစ်လုံးလျှင် ${clock(free.device_total)}။ Plan ယူလျှင် ကန့်သတ်ချက် မရှိပါ။`)}</p>
            {free.ip_left < free.device_left && <p className="mt-1 text-xs text-amber-700">{L('Almost used up on this network today.', 'ဤကွန်ရက်တွင် ယနေ့ ကုန်ခါနီးပါပြီ။')}</p>}
          </div>
        )}
        <div className="grid grid-cols-3 gap-2 text-center">
          {[[L('Videos this month', 'ယခုလ ဗီဒီယို'), usage ? usage.month_videos : '–'],
            [L('Videos in total', 'ဗီဒီယို စုစုပေါင်း'), usage ? usage.total_videos : '–'],
            [L('Credits this month', 'ယခုလ ခရက်ဒစ်'), usage ? Math.round(minutes(usage.month_used_seconds)) : '–']].map(([k, v]) => (
            <div key={k} className="rounded-2xl bg-page p-3"><p className="text-xl font-bold text-ink">{v}</p><p className="mt-0.5 text-[11px] text-ink-soft">{k}</p></div>
          ))}
        </div>
      </Card>

      {/* Free plan: the user's own Gemini API key (shown only when the server says it is needed) */}
      <NotificationsCard apiBase={apiBase} L={L} />
      {account?.google && <GoogleCard apiBase={apiBase} info={account.google} onChanged={onAccountChanged} L={L} />}

      {account?.gemini_key && <GeminiKeyCard apiBase={apiBase} info={account.gemini_key} onChanged={onAccountChanged} />}

      {/* limits */}
      {account && !free && (
        <Card title={L('Limits', 'ကန့်သတ်ချက်များ')}>
          <div className="space-y-3">
            {account.usage_by_key
              ? <p className="text-xs text-ink-soft">{L('No daily limit: Hla Hla, Nwe Nwe, Zayar, Kaung and subtitles only are free with your key. Other voices and thumbnails use credits.', 'နေ့စဉ် ကန့်သတ်ချက် မရှိပါ။ သင့် key ဖြင့် လှလှ၊ နွယ်နွယ်၊ ဇေယျာ၊ ကောင်း အသံများနှင့် စာတန်းထိုးသီးသန့် အခမဲ့ဖြစ်ပါသည်။ အခြားအသံများနှင့် Thumbnail များ ခရက်ဒစ် သုံးပါသည်။')}</p>
              : <Bar label={tr('This month')} used={minutes(account.month_used_seconds)} limit={account.monthly_minutes} unit={tr('credits')} />}
            {!isNative && <div className="flex justify-between text-xs text-ink-soft"><span>{tr('Bought credits')}</span><span className="font-medium text-ink">{Math.floor(account.bought_credits ?? minutes(account.credit_seconds))} {tr('credits')}</span></div>}
            {(account.plan_credits > 0 || account.activation_credits > 0) && <div className="flex justify-between text-xs text-ink-soft" data-testid="plan-credits"><span>{L('Plan credits', 'Plan ခရက်ဒစ်')}</span><span className="font-medium text-ink">{Math.floor((account.plan_credits || 0) + (account.activation_credits || 0))} {tr('credits')}</span></div>}
            {account.held_credits > 0 && <div className="rounded-2xl bg-amber-50 px-3 py-2 text-xs text-amber-800" data-testid="held-credits">❄ {L(`${Math.floor(account.held_credits).toLocaleString('en-US')} plan credits on hold. They can be used again after the admin activates your Free plan or renews your plan.`, `Plan ခရက်ဒစ် ${Math.floor(account.held_credits).toLocaleString('en-US')} ကို ခေတ္တ ရပ်ထားပါသည်။ Admin က Free plan အသက်သွင်းပေးပြီး သို့မဟုတ် သက်တမ်းတိုးပေးပြီးမှ ပြန်သုံးနိုင်ပါမည်။`)}</div>}
            <p className="text-[11px] text-ink-faint">{L('3 free re-renders per video.', 'ဗီဒီယိုတစ်ခုလျှင် ပြန်လုပ်ခြင်း ၃ ကြိမ် အခမဲ့။')}</p>
          </div>
        </Card>
      )}

      {/* plans */}
      {plans && (
        <Card title={L('Plans', 'Plan များ')}>
          <div className="grid gap-3 sm:grid-cols-3">
            {plans.plans.map((p) => {
              const current = p.id === plans.current;
              return (
                <div key={p.id} className={`flex flex-col rounded-2xl border p-4 ${current ? 'border-violet-400 bg-violet-50 ring-2 ring-violet-200' : 'border-violet-100 bg-white'}`}>
                  <div className="flex items-center justify-between"><PlanBadge plan={p.id} />{current && <span className="text-[11px] font-semibold text-violet-600">{L('Your plan', 'သင့် Plan')}</span>}</div>
                  {!(p.options || []).length && <p className="mt-2 text-lg font-bold text-ink">{p.price_thb ? <>{ks(p.price_thb)}<span className="text-xs font-normal text-ink-soft"> / {L('month', 'လ')}</span></> : p.entry_thb ? <>{ks(p.entry_thb)}<span className="text-xs font-normal text-ink-soft"> / {L('month', 'လ')}</span></> : L('Free', 'အခမဲ့')}</p>}
                  {(p.options || []).length > 0 && (
                    <div className="mt-2 space-y-1.5" data-testid={`plan-options-${p.id}`}>
                      {p.options.map((o) => (
                        <div key={o.months} className="flex flex-wrap items-center justify-between gap-1 rounded-xl bg-white/70 px-2.5 py-1.5 ring-1 ring-violet-100">
                          <span className="text-xs text-ink-soft">{o.months === 1 ? L('1 month', '၁ လ') : L(`${o.months} months`, `${o.months} လ`)}</span>
                          <span className="flex items-center gap-1.5">
                            <span className="text-sm font-bold text-ink">{ks(o.price_thb)}</span>
                            {o.save_percent > 0 && <span className="rounded-full bg-emerald-500 px-2 py-0.5 text-[10px] font-bold text-white">{L(`Save ${o.save_percent}%`, `${o.save_percent}% သက်သာ`)}</span>}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                  <ul className="mt-2 space-y-1 text-xs text-ink-soft">
                    {p.usage === 'key' ? (<>
                      <li>• {L('Your own Gemini API key', 'ကိုယ်ပိုင် Gemini API key')}</li>
                      <li>• {L(`Standard voices with ${p.activation_credits || 10} credits`, `Standard အသံများ နှင့် ခရက်ဒစ် ${p.activation_credits || 10}`)}</li>
                    </>) : (<>
                      <li>• {L(`${Number(p.credits_month || 0).toLocaleString('en-US')} credits / month`, `တစ်လ ခရက်ဒစ် ${Number(p.credits_month || 0).toLocaleString('en-US')}`)}</li>
                      {p.voices.map((v) => <li key={v}>• {VOICE_TEXT[v][my ? 1 : 0]}</li>)}
                    </>)}
                    <li>• {p.editor ? L('Editor', 'Editor ပါ') : L('No editor', 'Editor မပါ')}</li>
                    {(p.id === 'plus' || p.id === 'pro') && <li>• {L('Thumbnails', 'Thumbnail များ')}</li>}
                    {p.id === 'pro' && <li>• {L('Voice clone', 'Voice Clone (ကိုယ်ပိုင်အသံ)')}</li>}
                  </ul>
                </div>
              );
            })}
          </div>
          {(plans.packs || []).length > 0 && (
            <div className="mt-4" data-testid="credit-packs">
              <h3 className="text-sm font-semibold text-ink">{L('Credit packs', 'ခရက်ဒစ် အထုပ်များ')}</h3>
              <p className="text-xs text-ink-soft">{L('Never expire.', 'သက်တမ်း မကုန်ပါ။')}</p>
              <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
                {plans.packs.map((k) => (
                  <div key={k.minutes} className="rounded-2xl border border-violet-100 bg-violet-50/50 p-3">
                    <p className="text-lg font-bold text-ink">{k.minutes.toLocaleString('en-US')} <span className="text-xs font-normal text-ink-soft">{L('credits', 'ခရက်ဒစ်')}</span></p>
                    <p className="text-sm text-violet-600">{ks(k.price_thb)}</p>
                    {k.bonus_percent > 0 && <span className="mt-1 inline-block rounded-full bg-emerald-500 px-2 py-0.5 text-[10px] font-bold text-white">{L(`+${k.bonus_percent}% credits`, `ခရက်ဒစ် +${k.bonus_percent}%`)}</span>}
                  </div>
                ))}
              </div>
            </div>
          )}
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <p className="text-xs text-ink-soft">{L('Contact the admin to get or renew a plan.', 'Plan ယူရန် / သက်တမ်းတိုးရန် Admin ကို ဆက်သွယ်ပါ။')}</p>
            <ContactAdmin url={plans.contact_url} label="Telegram" />
          </div>
        </Card>
      )}

      {/* language + account */}
      <Card title={L('Settings', 'ဆက်တင်များ')}>
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-3 text-sm"><span className="text-ink-soft">{L('Language', 'ဘာသာစကား')}</span><LangSwitch /></div>
          {children}
          {plans?.contact_url && (
            <div className="flex items-center justify-between gap-3 border-t border-violet-100 pt-3 text-sm">
              <span className="text-ink-soft">{L('Need help? Message us on Telegram.', 'အကူအညီလိုပါသလား။ Telegram တွင် ဆက်သွယ်ပါ။')}</span>
              <ContactAdmin url={plans.contact_url} label="Telegram" />
            </div>
          )}
        </div>
      </Card>

      {/* policy */}
      <Card title={L('Policy guidelines', 'မူဝါဒ လမ်းညွှန်')} action={<button type="button" onClick={() => setPolicyOpen(!policyOpen)} className="text-xs font-semibold text-violet-600">{policyOpen ? L('Hide', 'ပိတ်ရန်') : L('Read', 'ဖတ်ရန်')}</button>}>
        {policyOpen && <ol className="mb-3 list-decimal space-y-1.5 pl-5 text-xs leading-relaxed text-ink-soft">{POLICY.map(([en, mm]) => <li key={en}>{my ? mm : en}</li>)}</ol>}
        <div className="flex flex-wrap gap-x-4 gap-y-2 text-xs font-medium">
          <button type="button" onClick={onHelp} className="text-violet-600 hover:underline">{tr('Help & FAQ')}</button>
          <a href={`${SITE}/terms`} target="_blank" rel="noreferrer" className="text-violet-600 hover:underline">{L('Terms of service', 'ဝန်ဆောင်မှု စည်းကမ်းချက်များ')}</a>
          <a href={`${SITE}/privacy`} target="_blank" rel="noreferrer" className="text-violet-600 hover:underline">{L('Privacy policy', 'ကိုယ်ရေးအချက်အလက် မူဝါဒ')}</a>
        </div>
      </Card>

      <div className="flex flex-wrap items-center justify-between gap-3 px-1 pb-2">
        <button type="button" onClick={onLogout} className="rounded-full bg-white px-4 py-2 text-sm font-semibold text-ink-soft shadow-card hover:text-violet-600">{tr('Log out')}</button>
        {account && !account.is_admin && onDeleteAccount && <button type="button" onClick={onDeleteAccount} className="text-xs font-medium text-rose-600/80 hover:text-rose-700 hover:underline">{tr('Delete my account')}</button>}
      </div>
      {appVersion && <p className="px-1 text-[10px] text-ink-faint">Recat {appVersion}</p>}
    </div>
  );
}
