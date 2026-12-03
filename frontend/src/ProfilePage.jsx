import React, { useEffect, useState } from 'react';
import PlanEndNotice from './PlanEndNotice.jsx';
import GeminiKeyCard from './GeminiKeyCard.jsx';
import axios from 'axios';
import { LangSwitch, useI18n } from './i18n.jsx';
import { isNative, nativeVersionLabel } from './native.js';

// Profile (owner, 2026-12-03): replaces "My usage" in the menu. A short usage summary (the full page is one tap away: "Usage details"),
// the plan + the three plans we sell, limits, language, policy guidelines and account actions. Texts carry both languages here
// (Burmese AI-written, needs a native read). Rule: never name the AI models or providers, never mention how videos are voiced.
const SITE = 'https://recat-web.bronicon.co';
export const PLAN_NAMES = { free: ['Free', 'အခမဲ့'], plus: ['Plus', 'Plus'], pro: ['Pro', 'Pro'] };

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
  natural: ['Natural narrator & character voices', 'သဘာဝကျသော ဇာတ်ကြောင်းပြော နှင့် ဇာတ်ကောင် အသံများ'],
  high: ['High quality voices with emotion', 'ခံစားချက်ပါသော High quality အသံများ'],
};

const POLICY = [
  ['Anyone can create a Free account on the login page; Plus and Pro are set up by the admin team. Forgot your password? Ask the admin. Do not share your password or make several accounts to get around the Free limits.',
    'Login စာမျက်နှာမှ Free အကောင့်ကို ကိုယ်တိုင် ဖွင့်နိုင်ပါသည်။ Plus နှင့် Pro ကို Admin အဖွဲ့က ဖွင့်ပေးပါသည်။ စကားဝှက် မေ့လျှင် Admin ထံ မေးပါ။ စကားဝှက်ကို မမျှဝေပါနှင့်။ Free ကန့်သတ်ချက်ကို ရှောင်ရန် အကောင့်များစွာ မဖွင့်ပါနှင့်။'],
  ['The admin activates a Free account for one month after a payment of 500 THB a month, and adds 10 credits that expire with that month. During the month, add your own Gemini API key on this page. When the month ends, the key is removed and the key box disappears: ask the admin to activate it again. Once the key passes its test it is locked: to change or remove it, ask the admin to allow a change. The key is stored encrypted and used only for your videos; Google may use what is sent with a free key.',
    'Admin သည် တစ်လ ၅၀၀ ဘတ် ပေးချေပြီးနောက် Free အကောင့်ကို တစ်လ အသက်သွင်းပေးပြီး ထိုလနှင့်အတူ ကုန်ဆုံးမည့် ခရက်ဒစ် ၁၀ ထည့်ပေးပါသည်။ ထိုလအတွင်း ဤစာမျက်နှာတွင် ကိုယ်ပိုင် Gemini API key ထည့်ပါ။ လကုန်လျှင် key ကို ဖယ်ရှားပြီး key ထည့်ရန်နေရာ ပျောက်သွားပါမည်။ ထပ်မံ အသက်သွင်းရန် admin ကို ဆက်သွယ်ပါ။ Key စမ်းသပ်မှု အောင်ပြီးသည်နှင့် သော့ခတ်ပါမည်။ ပြောင်းရန် သို့မဟုတ် ဖယ်ရှားရန် Admin ကို ခွင့်တောင်းပါ။ Key ကို စာဝှက်၍ သိမ်းပြီး သင့်ဗီဒီယိုများအတွက်သာ သုံးပါသည်။ အခမဲ့ key ဖြင့် ပို့သော အချက်အလက်ကို Google က သုံးနိုင်ပါသည်။'],
  ['While the Free plan is active every video runs on your own key. The first 10 video minutes each day are free with Hla Hla, Nwe Nwe, Zayar and Kaung; after that, videos use your bought credits at the normal rates. Plus and Pro use their monthly credits first and bought credits only when those run out. If the key fails or runs out, nothing can be made until it works again (a video that stops half way keeps its credits). Without activation, videos use your bought credits at the normal rates.',
    'Free plan အသက်သွင်းထားစဉ် ဗီဒီယိုတိုင်းကို သင့်ကိုယ်ပိုင် key ဖြင့် ပြုလုပ်ပါသည်။ တစ်ရက်လျှင် ပထမ ဗီဒီယို ၁၀ မိနစ်သည် လှလှ၊ နွယ်နွယ်၊ ဇေယျာ၊ ကောင်း ဖြင့် အခမဲ့ဖြစ်ပြီး ထို့နောက် ဝယ်ထားသော ခရက်ဒစ်ကို ပုံမှန်နှုန်းဖြင့် သုံးပါသည်။ Plus နှင့် Pro တွင် လစဉ် ခရက်ဒစ်ကို အရင်သုံးပြီး ကုန်မှသာ ဝယ်ထားသော ခရက်ဒစ်ကို သုံးပါသည်။ Key အလုပ်မလုပ်လျှင် သို့မဟုတ် ကုန်သွားလျှင် ပြန်အလုပ်လုပ်သည်အထိ ဘာမှ မပြုလုပ်နိုင်ပါ (တစ်ဝက်တွင် ရပ်သွားသော ဗီဒီယို၏ ခရက်ဒစ် ပြန်မရပါ)။ အသက်မသွင်းထားလျှင် ဝယ်ထားသော ခရက်ဒစ်ကို ပုံမှန်နှုန်းဖြင့် သုံးပါသည်။'],
  ['Each video uses credits for its length, per minute: 2 with Hla Hla, Nwe Nwe, Zayar or Kaung (0 on an active Free plan), 3 with Moe Moe or Ko Ko, 4 with the Natural voices, 8 with High quality, 1 for subtitles only. Plus gives 2,000 credits a month and Pro 2,300 (they reset each month); bought credits do not expire; the 10 Free activation credits expire with the month. A video that has started keeps its credits even if it fails or is cancelled; a video still waiting in line gives them back.',
    'ဗီဒီယိုတစ်ခုစီသည် ၎င်း၏ အရှည်အလိုက် တစ်မိနစ်လျှင် ခရက်ဒစ် သုံးပါသည် - လှလှ၊ နွယ်နွယ်၊ ဇေယျာ၊ ကောင်း ဖြင့် ၂ (အသက်သွင်းထားသော Free plan တွင် ၀)၊ မိုးမိုး သို့မဟုတ် ကိုကို ဖြင့် ၃၊ သဘာဝအသံဖြင့် ၄၊ High quality ဖြင့် ၈၊ စာတန်းထိုးသာ ၁။ Plus တွင် တစ်လ ၂,၀၀၀ ခရက်ဒစ်၊ Pro တွင် ၂,၃၀၀ ရပါသည် (လစဉ် ပြန်စပါသည်)။ ဝယ်ထားသော ခရက်ဒစ် သက်တမ်း မကုန်ပါ။ Free အသက်သွင်း ခရက်ဒစ် ၁၀ သည် ထိုလနှင့်အတူ ကုန်ဆုံးပါသည်။ စတင်ပြီးသော ဗီဒီယို မအောင်မြင်လျှင် သို့မဟုတ် Cancel လုပ်လျှင် ခရက်ဒစ် ပြန်မရပါ။ တန်းစီနေဆဲ ဗီဒီယိုမှာ ပြန်ရပါသည်။'],
  ['Only upload videos you have the right to use. Do not upload content that is illegal, sexual, hateful or harms others.',
    'အသုံးပြုခွင့်ရှိသော ဗီဒီယိုများကိုသာ တင်ပါ။ ဥပဒေနှင့် မညီသော၊ လိင်ပိုင်းဆိုင်ရာ၊ အမုန်းစကား သို့မဟုတ် အခြားသူကို ထိခိုက်စေသော အကြောင်းအရာများ မတင်ပါနှင့်။'],
  ['Finished videos are kept for 14 days. Download the ones you want to keep.',
    'ပြီးသော ဗီဒီယိုများကို ၁၄ ရက် သိမ်းထားပါသည်။ သိမ်းထားလိုသည်များကို Download လုပ်ပါ။'],
  ['Trial logins are limited per device. Trying to get around the limit (clearing the app, many devices) can get the device or network blocked.',
    'စမ်းသပ် login များကို စက်တစ်လုံးချင်းစီအလိုက် ကန့်သတ်ထားပါသည်။ ကန့်သတ်ချက်ကို ရှောင်ရန် ကြိုးစားခြင်း (app ကို ရှင်းခြင်း၊ စက်များစွာ သုံးခြင်း) သည် စက် သို့မဟုတ် ကွန်ရက်ကို ပိတ်ခံရနိုင်ပါသည်။'],
  ['When a Plus or Pro plan ends, your account becomes a Free account that is not activated: it is not suspended, nothing is deleted, and your bought credits keep working at the normal rates. To use your own Gemini API key, ask the admin to activate Free (500 THB a month). You can renew Plus or Pro at any time.',
    'Plus သို့မဟုတ် Pro plan သက်တမ်းကုန်လျှင် အကောင့်သည် အသက်မသွင်းထားသော Free အကောင့် ဖြစ်သွားပါမည်။ အကောင့်ကို မပိတ်ပါ၊ ဘာမှ မဖျက်ပါ၊ ဝယ်ထားသော ခရက်ဒစ်ကို ပုံမှန်နှုန်းဖြင့် ဆက်သုံးနိုင်ပါသည်။ ကိုယ်ပိုင် Gemini API key သုံးရန် Free ကို အသက်သွင်းပေးရန် (တစ်လ ၅၀၀ ဘတ်) admin ကို ဆက်သွယ်ပါ။ Plus / Pro ကို အချိန်မရွေး ပြန်ယူနိုင်ပါသည်။'],
  ['Fake or repeated payment slips are refused and the account can be suspended.',
    'အတု သို့မဟုတ် ထပ်ခါတင်သော ငွေလွှဲပြေစာများကို ငြင်းပယ်ပြီး အကောင့်ကို ရပ်ဆိုင်းနိုင်ပါသည်။'],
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
      <p className="mt-1 max-w-md text-sm text-white/90">{L('Share your code. Friends type it when they log in for the first time.', 'သင့်ကုဒ်ကို မျှဝေပါ။ သူငယ်ချင်းများ ပထမဆုံး login ဝင်သည့်အခါ ထည့်ရပါမည်။')}</p>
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

export default function ProfilePage({ apiBase, account, active = true, refreshKey, onUsage, onHelp, onLogout, onDeleteAccount, onInvite, onAccountChanged, children }) {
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
              {expires && <span>{freeUntil ? L('Free plan active until', 'Free plan အသက်ဝင်သည့် နောက်ဆုံးရက်') : L('Valid until', 'သက်တမ်းကုန်ရက်')} {expires.toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' })} · <b className={daysLeft <= 7 ? 'text-rose-600' : 'text-violet-700'} data-testid="days-left">{daysLeft > 0 ? tr('{n} days left', { n: daysLeft }) : tr('Ended')}</b></span>}
            </div>
          </div>
        </div>
      </section>

      <PlanEndNotice account={account} />

      {account && !account.is_admin && account.plan !== 'free' && !account.is_trial && onInvite && <InviteCard invite={account.my_invite} onInvite={onInvite} L={L} />}

      {/* usage summary */}
      <Card title={L('Usage', 'အသုံးပြုမှု')} action={<button type="button" onClick={onUsage} className="rounded-full bg-violet-50 px-3 py-1.5 text-xs font-semibold text-violet-600 hover:bg-violet-100">{L('Usage details', 'အသေးစိတ် ကြည့်ရန်')} →</button>}>
        {free && (
          <div className="mb-3 rounded-2xl bg-violet-50 p-3 text-sm text-ink">
            <b>{L('Trial', 'စမ်းသပ်')}: {L(`${clock(free.left)} left on this device`, `ဤစက်တွင် ${clock(free.left)} ကျန်သည်`)}</b>
            <p className="mt-1 text-xs text-ink-soft">{L(`Every device gets ${clock(free.device_total)} of video once on this trial login. A plan removes this limit.`,
              `ဤစမ်းသပ် login တွင် စက်တစ်လုံးလျှင် ဗီဒီယို ${clock(free.device_total)} တစ်ကြိမ်သာ ရပါသည်။ Plan ရယူပါက ဤကန့်သတ်ချက် မရှိပါ။`)}</p>
            {free.ip_left < free.device_left && <p className="mt-1 text-xs text-amber-700">{L('Trial videos from your network are almost used up for today.', 'သင့်ကွန်ရက်မှ ယနေ့အတွက် စမ်းသပ် ဗီဒီယိုများ ကုန်ခါနီးပါပြီ။')}</p>}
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
      {account?.gemini_key && <GeminiKeyCard apiBase={apiBase} info={account.gemini_key} onChanged={onAccountChanged} />}

      {/* limits */}
      {account && !free && (
        <Card title={L('Limits', 'ကန့်သတ်ချက်များ')}>
          <div className="space-y-3">
            {account.usage_by_key
              ? (account.free_video && <Bar label={L('Video minutes today', 'ယနေ့ ဗီဒီယို မိနစ်')} used={account.free_video.daily_minutes - minutes(account.free_video.left_seconds)} limit={account.free_video.daily_minutes} unit={L('min', 'မိနစ်')} />)
              : <Bar label={tr('This month')} used={minutes(account.month_used_seconds)} limit={account.monthly_minutes} unit={tr('credits')} />}
            {!isNative && <div className="flex justify-between text-xs text-ink-soft"><span>{tr('Bought credits')}</span><span className="font-medium text-ink">{Math.floor(minutes(account.credit_seconds))} {tr('credits')}</span></div>}
            {<p className="text-[11px] text-ink-faint">{L('Free editor re-renders: 3 per video, then 40% of the video\'s credits.', 'Editor ဖြင့် ပြန်လုပ်ခြင်း: ဗီဒီယိုတစ်ခုလျှင် ၃ ကြိမ် အခမဲ့၊ ထို့နောက် ဗီဒီယို၏ ခရက်ဒစ် ၄၀% သုံးပါသည်။')}</p>}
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
                      <li>• {L('Activated by the admin for one month per payment; uses your own Gemini API key', 'ငွေပေးချေမှု တစ်ကြိမ်လျှင် Admin က တစ်လ အသက်သွင်းပေးသည်၊ သင့်ကိုယ်ပိုင် Gemini API key ကို သုံးသည်')}</li>
                      {p.activation_credits > 0 && <li>• {L(`${p.activation_credits} credits each month, used up or expiring with it`, `လစဉ် ခရက်ဒစ် ${p.activation_credits} (ထိုလနှင့်အတူ ကုန်ဆုံး)`)}</li>}
                      <li>• {L(`${p.minutes_day} free video minutes a day, then your bought credits`, `တစ်ရက် ဗီဒီယို ${p.minutes_day} မိနစ် အခမဲ့၊ ထို့နောက် ဝယ်ထားသော ခရက်ဒစ်`)}</li>
                      <li>• {L('Hla Hla, Nwe Nwe, Zayar, Kaung: no credits within the free minutes', 'လှလှ၊ နွယ်နွယ်၊ ဇေယျာ၊ ကောင်း: အခမဲ့ မိနစ်အတွင်း ခရက်ဒစ် မသုံးပါ')}</li>
                      <li>• {L('Every other voice and feature with credits', 'အခြားအသံနှင့် လုပ်ဆောင်ချက်အားလုံး ခရက်ဒစ်ဖြင့်')}</li>
                    </>) : (<>
                      <li>• {L(`${p.credits_month} credits a month`, `တစ်လ ${p.credits_month} ခရက်ဒစ်`)}</li>
                      {p.voices.map((v) => <li key={v}>• {VOICE_TEXT[v][my ? 1 : 0]}</li>)}
                    </>)}
                    <li>• {p.editor ? L('Editor: change lines, voices, look', 'Editor: စာကြောင်း၊ အသံ၊ ပုံစံ ပြင်နိုင်') : L('No editor', 'Editor မပါ')}</li>
                  </ul>
                </div>
              );
            })}
          </div>
          {plans.plans[0]?.rates && (
            <p className="mt-3 text-xs text-ink-soft" data-testid="credit-rates">
              {L(`Credits per video minute: Hla Hla, Nwe Nwe, Zayar, Kaung ${plans.plans[1].rates.standard} (free within the Free plan's daily minutes) · Moe Moe, Ko Ko ${plans.plans[1].rates.standard_plus} · Natural voices ${plans.plans[1].rates.natural} · High quality ${plans.plans[1].rates.high} · Subtitles only ${plans.plans[1].rates.subtitles}`,
                `ဗီဒီယို တစ်မိနစ်လျှင် ခရက်ဒစ်: လှလှ၊ နွယ်နွယ်၊ ဇေယျာ၊ ကောင်း ${plans.plans[1].rates.standard} (Free plan ၏ နေ့စဉ် အခမဲ့ မိနစ်အတွင်း 0) · မိုးမိုး၊ ကိုကို ${plans.plans[1].rates.standard_plus} · သဘာဝအသံ ${plans.plans[1].rates.natural} · High quality ${plans.plans[1].rates.high} · စာတန်းထိုးသာ ${plans.plans[1].rates.subtitles}`)}
            </p>
          )}
          {(plans.packs || []).length > 0 && (
            <div className="mt-4" data-testid="credit-packs">
              <h3 className="text-sm font-semibold text-ink">{L('Credit packs', 'ခရက်ဒစ် အထုပ်များ')}</h3>
              <p className="text-xs text-ink-soft">{L('Bought credits never expire and are used after your plan\'s credits.', 'ဝယ်ထားသော ခရက်ဒစ် သက်တမ်းမကုန်ပါ၊ plan ခရက်ဒစ် ကုန်မှ သုံးပါသည်။')}</p>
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
          <p className="mt-3 text-xs text-ink-soft">{L('To get or renew a plan, contact the admin team. Payment is checked by hand.', 'Plan ရယူရန် သို့မဟုတ် သက်တမ်းတိုးရန် Admin အဖွဲ့ထံ ဆက်သွယ်ပါ။ ငွေပေးချေမှုကို လူကိုယ်တိုင် စစ်ဆေးပါသည်။')}</p>
        </Card>
      )}

      {/* language + account */}
      <Card title={L('Settings', 'ဆက်တင်များ')}>
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-3 text-sm"><span className="text-ink-soft">{L('Language', 'ဘာသာစကား')}</span><LangSwitch /></div>
          {children}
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
