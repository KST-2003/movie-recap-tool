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
  // owner, 2026-12-06: before the admin activates the Free plan the box is SHOWN but disabled (was hidden); it opens once activated
  const inactive = info.activated === false;
  const endedOn = inactive && info.ended_at ? new Date(info.ended_at).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' }) : '';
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
        <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${inactive ? (endedOn ? 'bg-rose-100 text-rose-700' : 'bg-violet-100 text-ink-soft') : ok ? 'bg-emerald-100 text-emerald-700' : info.set ? 'bg-rose-100 text-rose-700' : 'bg-amber-100 text-amber-700'}`}>
          {inactive ? (endedOn ? L('Ended', 'ကုန်ဆုံးသွားပြီ') : L('Not active yet', 'မအသက်သွင်းရသေး')) : ok ? L('Working', 'အလုပ်လုပ်နေသည်') : info.blocked ? L('Used up today', 'ယနေ့ ကုန်သွားပြီ') : info.set ? L('Not working', 'အလုပ်မလုပ်ပါ') : L('Not added', 'မထည့်ရသေး')}
        </span>
      </div>
      <ul className="space-y-0.5 text-xs text-ink-soft">
        <li>• {L('Free plan videos use your own Gemini key', 'Free plan ဗီဒီယိုများသည် သင့်ကိုယ်ပိုင် Gemini key ကို သုံးပါသည်')}</li>
        <li>• {L('Tested before saving, kept encrypted', 'မသိမ်းမီ စမ်းသပ်ပြီး encrypt လုပ်သိမ်းပါသည်')}</li>
        <li>• {L('Locked after saving: ask the admin to change it', 'သိမ်းပြီးနောက် သော့ခတ်မည်၊ ပြောင်းရန် Admin ကို မေးပါ')}</li>
      </ul>
      {info.active_until && (
        <p className="mt-2 rounded-2xl bg-violet-50 px-3 py-2 text-xs text-ink-soft" data-testid="active-until">
          {L(`Active until ${new Date(info.active_until).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' })}`,
            `${new Date(info.active_until).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' })} အထိ အသက်ဝင်`)}
          {info.activation_credits > 0 && L(` · ${info.activation_credits} credits left`, ` · ခရက်ဒစ် ${info.activation_credits} ကျန်`)}
        </p>
      )}
      <a href={AISTUDIO} target="_blank" rel="noreferrer" className="mt-1 inline-block text-xs font-semibold text-violet-600 hover:underline">{L('Get a free key →', 'အခမဲ့ key ရယူရန် →')}</a>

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
              {L(`~7 per video minute · resets ${resets}`, `ဗီဒီယို ၁ မိနစ် ~၇ ခု · ${resets} တွင် ပြန်စ`)}
              {info.reserved > 0 && L(` · ${info.reserved} in use now`, ` · ယခု ${info.reserved} သုံးနေ`)}
            </p>
          </div>
          {info.status === 'failed' && info.error && <p className="mt-2 text-rose-600">{trs(info.error)}</p>}
        </div>
      )}

      {inactive && (
        <p className="mt-3 rounded-2xl bg-violet-50 px-3 py-2 text-xs text-ink-soft" data-testid="key-inactive">
          🔒 {endedOn ? L(`Your Free month ended on ${endedOn}. Your key was removed. Contact the admin to renew it, then add your key again.`,
              `သင်၏ Free လ ${endedOn} တွင် ကုန်ဆုံးသွားပါပြီ။ Key ကို ဖယ်ရှားပြီးပါပြီ။ သက်တမ်းတိုးရန် Admin ကို ဆက်သွယ်ပြီး key ကို ပြန်ထည့်ပါ။`)
            : L('Opens when the admin activates your Free plan.', 'Admin က Free plan ကို အသက်သွင်းပေးမှ ထည့်နိုင်ပါမည်။')}
        </p>
      )}
      {locked ? (
        <p className="mt-3 rounded-2xl bg-violet-50 px-3 py-2 text-xs text-ink-soft" data-testid="key-locked">
          🔒 {L('Locked. Ask the admin to change it.', 'သော့ခတ်ထားသည်။ ပြောင်းရန် Admin ကို မေးပါ။')}
        </p>
      ) : (
      <form onSubmit={save} className="mt-3 flex flex-col gap-2 sm:flex-row" aria-disabled={inactive || undefined}>
        <div className="relative flex-1">
          <input id="gemini-key-input" type={show ? 'text' : 'password'} value={value} onChange={(e) => setValue(e.target.value)} autoComplete="off" spellCheck={false} disabled={inactive}
            placeholder={info.set ? L('Paste a new key to replace it', 'အစားထိုးရန် key အသစ်ထည့်ပါ') : L('Paste your API key (AIza…)', 'API key ကို ထည့်ပါ (AIza…)')}
            className="w-full rounded-2xl border border-violet-200 bg-white px-4 py-2.5 pr-16 font-mono text-sm text-ink focus:border-violet-400 focus:outline-none focus:ring-2 focus:ring-violet-200 disabled:cursor-not-allowed disabled:bg-violet-50/60 disabled:opacity-60" />
          <button type="button" disabled={inactive} onClick={() => setShow(!show)} className="absolute right-2 top-1/2 -translate-y-1/2 rounded-full px-2 py-1 text-[11px] font-semibold text-violet-600">{show ? L('Hide', 'ဖျောက်') : L('Show', 'ပြ')}</button>
        </div>
        <button type="submit" disabled={inactive || !value.trim() || !!busy} className="rounded-2xl bg-violet-500 px-5 py-2.5 text-sm font-semibold text-white shadow-card disabled:opacity-50">
          {busy === 'save' ? L('Testing…', 'စမ်းသပ်နေသည်…') : L('Test & save', 'စမ်းပြီး သိမ်းရန်')}
        </button>
      </form>
      )}
      {msg && <p className={`mt-2 text-xs font-medium ${msg.ok ? 'text-emerald-600' : 'text-rose-600'}`} role="status">{msg.text}</p>}
    </section>
  );
}
