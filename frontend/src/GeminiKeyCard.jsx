import React, { useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';

// Free plan (owner, 2026-12-03): videos are made with the user's OWN Gemini API key. The key is tested with one tiny request before it is
// saved; the server keeps it encrypted and only ever sends back its last 4 characters. Shows how many free requests the key has left
// today (our count since Google's reset at midnight Pacific) and lets the user test again or remove it.
const AISTUDIO = 'https://aistudio.google.com/apikey';

export default function GeminiKeyCard({ apiBase, info, onChanged }) {
  const { lang, trs } = useI18n();
  const L = (en, mm) => (lang === 'my' ? mm : en);
  const [value, setValue] = useState('');
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState('');
  const [msg, setMsg] = useState(null);   // {ok, text}
  if (!info?.needed) return null;
  if (info.activated === false) {   // the key box opens while the admin has activated the account for this month (500 THB a month)
    return (
      <section className="rounded-3xl border border-amber-200 bg-amber-50 p-4 sm:p-5 shadow-card" data-testid="gemini-key-card">
        <h3 className="text-sm font-semibold text-amber-900">{L('Activate your Free plan', 'Free plan ကို အသက်သွင်းရန်')}</h3>
        <p className="mt-1 text-xs leading-relaxed text-amber-900" data-testid="not-activated">
          {L('Your Free plan is not active. Pay 500 THB and ask the admin to activate it for one month: you can then add your own Gemini API key here and get 10 credits for that month. You can also make videos with bought credits at the normal rates.',
            'သင်၏ Free plan ကို အသက်သွင်းမထားပါ။ ၅၀၀ ဘတ် ပေးချေပြီး တစ်လ အသက်သွင်းပေးရန် admin ကို ဆက်သွယ်ပါ။ ထို့နောက် ဤနေရာတွင် ကိုယ်ပိုင် Gemini API key ထည့်နိုင်ပြီး ထိုလအတွက် ခရက်ဒစ် ၁၀ ရပါမည်။ ဝယ်ထားသော ခရက်ဒစ်ဖြင့်လည်း ပုံမှန်နှုန်းဖြင့် ဗီဒီယို ပြုလုပ်နိုင်ပါသည်။')}
        </p>
      </section>
    );
  }
  const locked = !!info.locked;

  const run = async (kind, fn) => {
    setBusy(kind); setMsg(null);
    try {
      const { data } = await fn();
      if (data.ok === false) setMsg({ ok: false, text: trs(data.message) });
      else setMsg({ ok: true, text: kind === 'save' ? L('Key works and is saved.', 'Key အလုပ်လုပ်ပြီး သိမ်းဆည်းပြီးပါပြီ။') : kind === 'remove' ? L('Key removed.', 'Key ကို ဖယ်ရှားပြီးပါပြီ။') : L('Key works.', 'Key အလုပ်လုပ်ပါသည်။') });
      if (kind === 'save') setValue('');
      onChanged && onChanged();
    } catch (e) {
      setMsg({ ok: false, text: trs(e?.response?.data?.detail) || L('Could not reach the server. Please try again.', 'Server ကို ဆက်သွယ်၍ မရပါ။ ထပ်ကြိုးစားပါ။') });
    } finally { setBusy(''); }
  };
  const save = (e) => { e.preventDefault(); if (value.trim()) run('save', () => axios.put(`${apiBase}/api/gemini-key`, { key: value.trim() })); };
  const test = () => run('test', () => axios.post(`${apiBase}/api/gemini-key/test`));
  const remove = () => run('remove', () => axios.delete(`${apiBase}/api/gemini-key`));

  const ok = info.set && info.status === 'ok' && !info.blocked;
  const pct = info.limit ? Math.min(100, ((info.used_today + info.reserved) / info.limit) * 100) : 0;
  const resets = info.resets_at ? new Date(info.resets_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';

  return (
    <section className="rounded-3xl border border-violet-100 bg-white p-4 sm:p-5 shadow-card" data-testid="gemini-key-card">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-ink">{L('Your Gemini API key', 'သင်၏ Gemini API key')}</h3>
        <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${ok ? 'bg-emerald-100 text-emerald-700' : info.set ? 'bg-rose-100 text-rose-700' : 'bg-amber-100 text-amber-700'}`}>
          {ok ? L('Working', 'အလုပ်လုပ်နေသည်') : info.blocked ? L('Used up today', 'ယနေ့ ကုန်သွားပြီ') : info.set ? L('Not working', 'အလုပ်မလုပ်ပါ') : L('Not added', 'မထည့်ရသေး')}
        </span>
      </div>
      <p className="text-xs leading-relaxed text-ink-soft">
        {L('On the Free plan your videos are made with your own free Gemini API key. Get one free at Google AI Studio, then paste it here. We test it before saving and keep it encrypted.',
          'Free plan တွင် သင်၏ဗီဒီယိုများကို သင့်ကိုယ်ပိုင် အခမဲ့ Gemini API key ဖြင့် ပြုလုပ်ပါသည်။ Google AI Studio တွင် အခမဲ့ရယူပြီး ဤနေရာတွင် ထည့်ပါ။ မသိမ်းမီ စမ်းသပ်ပြီး encrypt လုပ်၍ သိမ်းဆည်းပါသည်။')}
      </p>
      {info.active_until && (
        <p className="mt-2 rounded-2xl bg-violet-50 px-3 py-2 text-xs text-ink-soft" data-testid="active-until">
          {L(`Free plan active until ${new Date(info.active_until).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' })}`,
            `Free plan အသက်ဝင်သည့် နောက်ဆုံးရက် ${new Date(info.active_until).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' })}`)}
          {info.activation_credits > 0 && L(` · ${info.activation_credits} activation credits left`, ` · အသက်သွင်း ခရက်ဒစ် ${info.activation_credits} ကျန်`)}
          {L('. After that the key is removed and unused activation credits expire.', '။ ထို့နောက် key ကို ဖယ်ရှားပြီး မသုံးရသေးသော အသက်သွင်း ခရက်ဒစ်များ ကုန်ဆုံးပါမည်။')}
        </p>
      )}
      <a href={AISTUDIO} target="_blank" rel="noreferrer" className="mt-1 inline-block text-xs font-semibold text-violet-600 hover:underline">{L('Get a free key at Google AI Studio →', 'Google AI Studio တွင် အခမဲ့ key ရယူရန် →')}</a>

      {info.set && (
        <div className="mt-3 rounded-2xl bg-page p-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-ink-soft">{L('Saved key', 'သိမ်းထားသော key')}: <span className="font-mono font-semibold text-ink">••••{info.last4}</span></span>
            <span className="flex gap-2">
              <button type="button" onClick={test} disabled={!!busy} className="rounded-full bg-white px-3 py-1.5 font-semibold text-violet-700 shadow-card disabled:opacity-50">{busy === 'test' ? '…' : L('Test key', 'Key စမ်းရန်')}</button>
              {!locked && <button type="button" onClick={remove} disabled={!!busy} className="rounded-full px-3 py-1.5 font-semibold text-rose-600 hover:bg-rose-50 disabled:opacity-50">{L('Remove', 'ဖယ်ရှားရန်')}</button>}
            </span>
          </div>
          <div className="mt-3">
            <div className="mb-1 flex justify-between text-ink-soft">
              <span>{L('Free requests today', 'ယနေ့ အခမဲ့ request')}</span>
              <span className="font-medium text-ink" data-testid="key-left">{info.blocked ? L('used up', 'ကုန်ပြီ') : L(`${info.left} of ${info.limit} left`, `${info.limit} အနက် ${info.left} ကျန်`)}</span>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-violet-100"><div className={`h-full rounded-full ${info.blocked || pct >= 100 ? 'bg-rose-400' : pct >= 80 ? 'bg-popcorn' : 'bg-gradient-to-r from-violet-400 to-pink-300'}`} style={{ width: `${info.blocked ? 100 : pct}%` }} /></div>
            <p className="mt-1 text-[11px] text-ink-faint">
              {L(`A 1-minute video uses about 7 requests, a 10-minute one about 50. Resets at ${resets} (midnight in California).`,
                `၁ မိနစ်ဗီဒီယိုသည် request ၇ ခုခန့်၊ ၁၀ မိနစ်ဗီဒီယိုသည် ၅၀ ခုခန့် သုံးပါသည်။ ${resets} တွင် ပြန်စတင်ပါသည် (California ညသန်းခေါင်)။`)}
              {info.google_limit ? L(` Google's daily limit for this key: ${info.google_limit}.`, ` Google ၏ ဤ key အတွက် တစ်ရက်ကန့်သတ်ချက်: ${info.google_limit}။`) : ''}
              {info.reserved > 0 && L(` ${info.reserved} are kept for videos being made now.`, ` ယခုပြုလုပ်နေသော ဗီဒီယိုများအတွက် ${info.reserved} ခု သိမ်းထားပါသည်။`)}
            </p>
          </div>
          {info.status === 'failed' && info.error && <p className="mt-2 text-rose-600">{trs(info.error)}</p>}
        </div>
      )}

      {locked ? (
        <p className="mt-3 rounded-2xl bg-violet-50 px-3 py-2 text-xs text-ink-soft" data-testid="key-locked">
          🔒 {L('Your key is locked. To change or remove it, please ask the admin to allow a key change.',
            'သင်၏ key ကို သော့ခတ်ထားပါသည်။ ပြောင်းရန် သို့မဟုတ် ဖယ်ရှားရန် Admin ကို key ပြောင်းခွင့် တောင်းပါ။')}
        </p>
      ) : (
      <form onSubmit={save} className="mt-3 flex flex-col gap-2 sm:flex-row">
        <div className="relative flex-1">
          <input id="gemini-key-input" type={show ? 'text' : 'password'} value={value} onChange={(e) => setValue(e.target.value)} autoComplete="off" spellCheck={false}
            placeholder={info.set ? L('Paste a new key to replace it', 'အစားထိုးရန် key အသစ်ထည့်ပါ') : L('Paste your API key (AIza…)', 'API key ကို ထည့်ပါ (AIza…)')}
            className="w-full rounded-2xl border border-violet-200 bg-white px-4 py-2.5 pr-16 font-mono text-sm text-ink focus:border-violet-400 focus:outline-none focus:ring-2 focus:ring-violet-200" />
          <button type="button" onClick={() => setShow(!show)} className="absolute right-2 top-1/2 -translate-y-1/2 rounded-full px-2 py-1 text-[11px] font-semibold text-violet-600">{show ? L('Hide', 'ဖျောက်') : L('Show', 'ပြ')}</button>
        </div>
        <button type="submit" disabled={!value.trim() || !!busy} className="rounded-2xl bg-violet-500 px-5 py-2.5 text-sm font-semibold text-white shadow-card disabled:opacity-50">
          {busy === 'save' ? L('Testing…', 'စမ်းသပ်နေသည်…') : L('Test & save', 'စမ်းပြီး သိမ်းရန်')}
        </button>
      </form>
      )}
      {!locked && <p className="mt-2 text-[11px] text-ink-faint">{L('Once your key passes the test it is locked: only the admin can allow a change later.', 'Key စမ်းသပ်မှု အောင်ပြီးသည်နှင့် သော့ခတ်ပါမည်။ နောက်ပိုင်း ပြောင်းလိုပါက Admin ခွင့်ပြုမှသာ ပြောင်းနိုင်ပါသည်။')}</p>}
      {msg && <p className={`mt-2 text-xs font-medium ${msg.ok ? 'text-emerald-600' : 'text-rose-600'}`} role="status">{msg.text}</p>}
      <p className="mt-3 text-[11px] leading-relaxed text-ink-faint">
        {L("Google's free keys have a daily limit, and Google may use what is sent with a free key to improve its products. If your key stops working, no video can be made until it works again. Only the Free plan uses your key; paid plans use ours.",
          'Google ၏ အခမဲ့ key များတွင် တစ်ရက်ကန့်သတ်ချက်ရှိပြီး အခမဲ့ key ဖြင့် ပို့သောအရာများကို Google က ၎င်း၏ထုတ်ကုန်များ တိုးတက်စေရန် အသုံးပြုနိုင်ပါသည်။ သင့် key အလုပ်မလုပ်တော့ပါက ပြန်အလုပ်လုပ်သည်အထိ ဗီဒီယို မပြုလုပ်နိုင်ပါ။ ကိုယ်ပိုင် key ကို Free plan တွင်သာ အသုံးပြုပြီး ငွေပေး plan များတွင် ကျွန်ုပ်တို့၏ key ကို အသုံးပြုပါသည်။')}
      </p>
    </section>
  );
}
