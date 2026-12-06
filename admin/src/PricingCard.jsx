import React, { useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';
import { errText, Card, btnPrimary, btnGhost, field, useApi } from './ui.jsx';

// Pay as you go: the price per video minute, the minute packs users can buy, the payment QR, and how the price compares with our real cost.
const API = import.meta.env.VITE_API_BASE || '';
const thb = (n) => `${Number(n).toLocaleString('en-US', { maximumFractionDigits: 2 })} THB`;

export default function PricingCard({ settings, onSaved }) {
  const { tr, trs } = useI18n();
  const { data, reload } = useApi('/api/admin/pricing');
  const [price, setPrice] = useState('');
  const [packs, setPacks] = useState('');
  const packList = () => packs.split(/[ ,]+/).filter(Boolean).map((t) => { const [c, p] = t.split('='); return { c: Number(c), price: p === undefined ? 0 : Number(p) }; });
  const [note, setNote] = useState('');
  const [contact, setContact] = useState('');   // "Contact admin" link in the user app (Telegram channel)
  const [plusThb, setPlusThb] = useState('');
  const [proThb, setProThb] = useState('');
  const MULTI = ['plus_price_2m_thb', 'plus_price_3m_thb', 'pro_price_2m_thb', 'pro_price_3m_thb'];   // several months at once (0 = not offered)
  const [multi, setMulti] = useState({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const fileRef = useRef(null);
  useEffect(() => { if (settings) { setPrice(String(settings.price_per_minute_thb)); setPacks(settings.topup_packs.map((c) => { const p = (settings.topup_pack_prices || {})[String(c)]; return p ? `${c}=${p}` : String(c); }).join(', ')); setNote(settings.payment_note || ''); setContact(settings.contact_url || ''); setPlusThb(String(settings.plus_price_thb ?? 250000)); setProThb(String(settings.pro_price_thb ?? 350000)); setMulti(Object.fromEntries(MULTI.map((k) => [k, String(settings[k] ?? 0)]))); } }, [settings]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!data) return null;

  const run = async (fn, ok) => { setBusy(true); setMsg(''); try { await fn(); await reload(); onSaved?.(); setMsg(ok); } catch (e) { setMsg(trs(errText(e))); } finally { setBusy(false); } };
  const save = () => run(() => axios.put('/api/admin/settings', {
    price_per_minute_thb: Number(price), topup_packs: packList().map((p) => p.c), topup_pack_prices: Object.fromEntries(packList().filter((p) => p.price > 0).map((p) => [String(p.c), p.price])), payment_note: note, contact_url: contact.trim(),
    plus_price_thb: Math.round(Number(plusThb) || 0), pro_price_thb: Math.round(Number(proThb) || 0),
    ...Object.fromEntries(MULTI.map((k) => [k, Math.round(Number(multi[k]) || 0)])),
  }), tr('Pricing saved.'));
  const savePct = (plan, n) => { const one = Number(plan === 'plus' ? plusThb : proThb); const v = Number(multi[`${plan}_price_${n}m_ks`]); return one && v ? Math.round(100 * (1 - v / (one * n))) : null; };
  const upload = (e) => {
    const f = e.target.files?.[0]; e.target.value = '';
    if (!f) return;
    const form = new FormData(); form.append('file', f);
    run(() => axios.post('/api/admin/payment-qr', form), tr('QR code saved.'));
  };
  const priceNum = Number(price) || 0;
  const bad = !(priceNum > 0) || packList().some((p) => !(p.c >= 1) || Number.isNaN(p.price));

  return (
    <Card title={tr('Pricing & payment (pay as you go)')}>
      <p className="mb-3 text-sm text-ink-soft">{tr('Users buy credits. A Standard minute (Hla Hla, Nwe Nwe, Zayar, Kaung) uses 1 credit, High quality and Moe Moe / Ko Ko 2, subtitles only 0.5. Users pay by the QR code below and send you the slip; you check it on the Top-ups page and the credits are added. Bought credits are used only after a user\'s daily or monthly allowance is used up.')}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block text-xs text-ink-soft">{tr('Price per credit (THB)')}<input className={`${field} mt-1`} type="number" min="0.01" step="0.01" value={price} onChange={(e) => setPrice(e.target.value)} /></label>
        <label className="block text-xs text-ink-soft">{tr('Credit packs: credits=THB, comma separated (no price = credits x price per credit)')}<input className={`${field} mt-1`} value={packs} onChange={(e) => setPacks(e.target.value)} placeholder="75=150, 400=750, 550=1000, 1500=2500" /></label>
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="block text-xs text-ink-soft">{tr('Plus plan, THB per month')}<input className={`${field} mt-1`} type="number" min="0" step="100" value={plusThb} onChange={(e) => setPlusThb(e.target.value)} /></label>
        <label className="block text-xs text-ink-soft">{tr('Pro plan, THB per month')}<input className={`${field} mt-1`} type="number" min="0" step="100" value={proThb} onChange={(e) => setProThb(e.target.value)} /></label>
        {['plus', 'pro'].flatMap((plan) => [2, 3].map((n) => {
          const k = `${plan}_price_${n}m_ks`; const pct = savePct(plan, n);
          return (
            <label key={k} className="block text-xs text-ink-soft">{tr('{plan} plan, {n} months at once (THB, 0 = not offered)', { plan: plan === 'plus' ? 'Plus' : 'Pro', n })}
              <input className={`${field} mt-1`} type="number" min="0" step="100" value={multi[k] ?? ''} onChange={(e) => setMulti({ ...multi, [k]: e.target.value })} />
              {pct != null && pct > 0 && <span className="mt-1 inline-block rounded-full bg-emerald-500 px-2 py-0.5 text-[10px] font-bold text-white">{tr('Save {n}%', { n: pct })}</span>}
            </label>
          );
        }))}
      </div>
      <p className="mt-1 text-[11px] text-ink-faint">{tr('Shown to users on their Profile page (website and phone app). Payment stays manual: set the plan and months in Users -> Manage. The marketing website has its own copy of these prices (site.config.js).')}</p>
      <label className="mt-3 block text-xs text-ink-soft">{tr('Note shown next to the QR (account name, what to write on the transfer...)')}
        <textarea className={`${field} mt-1`} rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} /></label>
      <label className="mt-3 block text-xs text-ink-soft">{tr('Contact link (Telegram): where "Contact admin" in the app goes')}
        <input className={`${field} mt-1`} maxLength={300} placeholder="https://t.me/yourchannel" value={contact} onChange={(e) => setContact(e.target.value)} /></label>

      <div className="mt-3 overflow-x-auto rounded-2xl border border-violet-100">
        <table className="w-full text-sm">
          <thead className="bg-white text-left text-xs text-ink-soft"><tr><th className="px-3 py-2">{tr('Pack')}</th><th className="px-3 py-2">{tr('Users pay')}</th>
            <th className="px-3 py-2">{tr('Our cost (High quality, 8 credits a minute)')}</th><th className="px-3 py-2">{tr('Our cost (Standard, 2 credits a minute)')}</th></tr></thead>
          <tbody className="divide-y divide-violet-100">
            {packList().filter((p) => p.c >= 1).map(({ c: m, price }) => (
              <tr key={m}><td className="px-3 py-2">{m} {tr('credits')}</td><td className="px-3 py-2">{thb(price > 0 ? price : m * priceNum)}</td>
                <td className="px-3 py-2 text-ink-soft">{thb(m * data.cost_per_minute.premium / 8)}</td><td className="px-3 py-2 text-ink-soft">{thb(m * data.cost_per_minute.standard / 2)}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <dl className="mt-3 grid gap-2 text-xs text-ink-soft sm:grid-cols-2">
        {['premium', 'standard'].map((q) => {
          const perCredit = data.cost_per_minute[q] / (q === 'premium' ? 8 : 2);   // a High minute uses 8 credits, a Standard (Nara) minute 2
          const margin = priceNum > 0 ? Math.round(((priceNum - perCredit) / priceNum) * 1000) / 10 : null;
          return (
            <div key={q} className="rounded-2xl bg-violet-50/60 px-3 py-2">
              <dt>{q === 'premium' ? tr('High quality') : tr('Standard')}: {tr('cost per credit')} {thb(perCredit)} {data.cost_measured[q] ? tr('(measured)') : tr('(estimate, set in Budget)')}</dt>
              <dd className={`mt-0.5 text-sm ${margin == null ? '' : margin < 50 ? 'text-amber-700' : 'text-emerald-700'}`}>{tr('Margin')}: {margin == null ? '–' : `${margin}%`}</dd>
            </div>
          );
        })}
      </dl>
      <p className="mt-2 text-[11px] text-ink-faint">{tr('Margin = (price - cost) / price, before payment fees. Google says the Gemini 3.8 prices double on 2027-01-01: check the margin again then.')}</p>

      <div className="mt-4 rounded-2xl border border-violet-100 p-3">
        <p className="mb-2 text-sm font-medium">{tr('Payment QR code')}</p>
        {data.qr_url ? <img src={`${API}${data.qr_url}`} alt="QR" className="mb-2 max-h-56 rounded-lg bg-white p-2" /> : <p className="mb-2 text-xs text-amber-700">{tr('No QR yet: users cannot top up until you upload one.')}</p>}
        <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" onChange={upload} />
        <div className="flex gap-2">
          <button className={btnGhost} disabled={busy} onClick={() => fileRef.current?.click()}>{data.qr_url ? tr('Replace QR') : tr('Upload QR (screenshot)')}</button>
          {data.qr_url && <button className={btnGhost} disabled={busy} onClick={() => run(() => axios.delete('/api/admin/payment-qr'), tr('QR code removed.'))}>{tr('Remove')}</button>}
        </div>
      </div>
      <div className="mt-3 flex items-center justify-end gap-3">
        {msg && <span className="text-xs text-ink-soft">{msg}</span>}
        <button className={btnPrimary} disabled={busy || bad} onClick={save}>{tr('Save pricing')}</button>
      </div>
    </Card>
  );
}
