import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';
import { errText, fmtTime, Card, btnPrimary, field, useApi } from './ui.jsx';

// Real cost from token counts: Google's USD prices per 1M tokens (editable) x the USD->THB rate. History is re-priced when a price changes.
const FIELDS = [['in', 'Text in'], ['audio_in', 'Voice in'], ['out', 'Text out'], ['audio_out', 'Voice out'], ['chars', 'Characters'], ['gpu_s', 'GPU seconds']];
// Our GPU voice (VoxCPM2 on RunPod, priced per 1M GPU-seconds): measured 23x real time on an L4 (2026-11-30) = ~2.6 GPU s per speech minute.
const GPU_S_PER_VOICE_MIN = 60 / 23;
// List price of ONE minute of speech from the default price alone (text input left out): voice output is ~25 tokens per second (measured,
// the same for every Gemini voice model); Azure bills characters, ~10 Burmese characters per second (BURMESE_CPS).
const VOICE_TOKENS_PER_MIN = 25 * 60;
const AZURE_CHARS_PER_MIN = 10 * 60;
const voiceMinuteThb = (p, rate) => {
  if (!p) return null;
  if (p.audio_out) return (p.audio_out * VOICE_TOKENS_PER_MIN / 1e6) * rate;
  if (p.chars) return (p.chars * AZURE_CHARS_PER_MIN / 1e6) * rate;
  if (p.gpu_s) return (p.gpu_s * GPU_S_PER_VOICE_MIN / 1e6) * rate;
  return null;
};
const money = (v) => (v == null ? '–' : v.toFixed(2));
const n = (v) => Number(v || 0).toLocaleString('en-US', { maximumFractionDigits: 1 });

export default function CostsCard({ onSaved }) {
  const { tr } = useI18n();
  const [period, setPeriod] = useState('30d');   // '30d' | 'all' | 'YYYY-MM' (UTC calendar month: compare with the provider's monthly bill)
  const { data, error, reload } = useApi(`/api/admin/costs?period=${encodeURIComponent(period)}`);
  const [rate, setRate] = useState('');
  const [prices, setPrices] = useState({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  useEffect(() => { if (data) { setRate(String(data.usd_thb)); setPrices(JSON.parse(JSON.stringify(data.prices))); } }, [data]);
  if (!data) return error ? <p className="text-sm text-rose-600">{errText({ response: { data: { detail: error } } })}</p> : null;

  const set = (model, key, v) => setPrices((p) => ({ ...p, [model]: { ...(p[model] || {}), [key]: v === '' ? undefined : Number(v) } }));
  const save = async () => {
    setBusy(true); setMsg('');
    try { await axios.put('/api/admin/settings', { usd_thb: Number(rate), prices }); await reload(); onSaved?.(); setMsg(tr('Prices saved. Past videos were re-priced.')); }
    catch (e) { setMsg(errText(e)); } finally { setBusy(false); }
  };
  const unpriced = data.models.filter((m) => !m.priced).map((m) => m.model);

  return (
    <Card title={tr('Real cost (from token counts)')}>
      <p className="mb-3 text-sm text-ink-soft">{tr("Every video's Gemini / Claude token counts are saved and priced with the USD prices below (per 1M tokens, from Google's pricing page) x the exchange rate. Check the prices again when Google changes them (the 3.8 models double on 2027-01-01).")}</p>
      <div className="mb-3 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-2xl bg-violet-50/60 p-3"><div className="text-xs text-ink-soft">{tr('Measured cost per video minute')}</div>
          <div className="mt-0.5 text-lg font-semibold">{data.measured_cost_per_minute != null ? `${data.measured_cost_per_minute} THB` : '–'}</div>
          <div className="text-[11px] text-ink-faint">{data.measured_cost_per_minute != null ? tr('last 30 finished videos') : tr('needs 3 finished videos; using {c} THB', { c: data.configured_cost_per_minute })}</div></div>
        <div className="rounded-2xl bg-violet-50/60 p-3"><div className="text-xs text-ink-soft">{tr('Counted cost')}</div>
          <div className="mt-0.5 text-lg font-semibold">{n(data.total_thb ?? data.total_thb_30d)} THB</div>
          <div className="text-[11px] text-ink-faint">{tr('{n} videos', { n: data.videos ?? 0 })}</div></div>
        <label className="rounded-2xl bg-violet-50/60 p-3 text-xs text-ink-soft">{tr('Period')}
          <select className={`${field} mt-1`} value={period} onChange={(e) => setPeriod(e.target.value)}>
            <option value="30d">{tr('Last 30 days')}</option>
            <option value="all">{tr('All time')}</option>
            {(data.months || []).map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
          <div className="mt-1 text-[11px] text-ink-faint">{tr('Months are UTC calendar months: compare a month with that month\'s bill.')}</div></label>
        <label className="rounded-2xl bg-violet-50/60 p-3 text-xs text-ink-soft">{tr('THB per 1 USD')}<input className={`${field} mt-1`} type="number" min="1" step="0.1" value={rate} onChange={(e) => setRate(e.target.value)} /></label>
      </div>
      {unpriced.length > 0 && <p className="mb-3 rounded-2xl bg-amber-500/10 p-3 text-sm text-amber-700">{tr('No price for: {m}. Videos using them are priced only in part, so the budget falls back to the estimate. Add the price below.', { m: unpriced.join(', ') })}</p>}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[820px] text-xs">
          <thead className="text-left text-ink-soft"><tr><th className="py-1.5 pr-2">{tr('Model')}</th><th className="px-2">{tr('Calls')}</th><th className="px-2">{tr('Tokens in / out / voice')}</th><th className="px-2">THB</th>
            <th className="px-2" title={tr('Cost of one minute of speech at the price below (voice only, no text input)')}>{tr('THB / voice min (price)')}</th>
            <th className="px-2" title={tr('This model\'s real cost divided by the minutes of the videos that used it')}>{tr('THB / video min (real)')}</th>
            {FIELDS.map(([k, l]) => <th key={k} className="px-2">{tr(l)} $/1M</th>)}</tr></thead>
          <tbody className="divide-y divide-violet-100">
            {data.models.map((m) => (
              <tr key={m.model} className={m.priced ? '' : 'bg-amber-500/5'}>
                <td className="py-1.5 pr-2 break-all">{m.model}{data.assumed.includes(m.model) && <span className="ml-1 text-amber-700" title={tr('Assumed equal to the AI Studio price: check Cloud pricing')}>*</span>}{m.est > 0 && <span className="ml-1 text-ink-faint" title={tr('voice tokens estimated from clip length')}>~</span>}</td>
                <td className="px-2">{n(m.calls)}</td>
                <td className="px-2 text-ink-soft">{n(m.in + m.audio_in)} / {n(m.out)} / {n(m.audio_out)}{m.chars > 0 && ` · ${n(m.chars)} ${tr('chars')}`}{m.gpu_s > 0 && ` · ${n(m.gpu_s)} ${tr('GPU s')}`}{m.cpu_s > 0 && ` · ${n(m.cpu_s)} ${tr('CPU s')}`}</td>
                <td className="px-2">{n(m.thb)}</td>
                <td className="px-2">{money(voiceMinuteThb(prices[m.model], Number(rate) || data.usd_thb))}</td>
                <td className="px-2">{money(m.thb_per_video_min)}</td>
                {FIELDS.map(([k]) => <td key={k} className="px-2"><input className={`${field} !px-2 !py-1 w-20`} type="number" min="0" step="0.01" value={prices[m.model]?.[k] ?? ''} onChange={(e) => set(m.model, k, e.target.value)} /></td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-3 flex items-center justify-between gap-3">
        <span className="text-sm text-ink-soft">{msg}</span>
        <button className={btnPrimary} disabled={busy || !rate} onClick={save}>{tr('Save prices')}</button>
      </div>
      {data.standard_voices?.rows?.length > 0 && (
        <div className="mt-4">
          <div className="mb-1 text-xs text-ink-soft">{tr('Standard voices in this period')}</div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[520px] text-xs">
              <thead className="text-left text-ink-soft"><tr><th className="py-1.5 pr-2">{tr('Voice')}</th><th className="px-2">{tr('Engine')}</th><th className="px-2">{tr('Videos')}</th><th className="px-2">{tr('Video minutes')}</th><th className="px-2">{tr('Characters')}</th><th className="px-2">THB</th></tr></thead>
              <tbody className="divide-y divide-violet-100">
                {data.standard_voices.rows.map((r) => (
                  <tr key={r.voice}><td className="py-1.5 pr-2">{r.voice}</td>
                    <td className="px-2 text-ink-soft">{r.engine === 'nara' ? `${tr('Nara (our CPU)')}${r.cpu_s > 0 ? ` · ${n(r.cpu_s)} ${tr('CPU s')}` : ''}` : tr('Azure (paid)')}</td>
                    <td className="px-2">{n(r.videos)}</td><td className="px-2">{n(r.minutes)}</td><td className="px-2">{n(r.chars)}</td><td className="px-2">{money(r.thb)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-1 text-[11px] text-ink-faint">{tr('Nara {nara} min, Azure {azure} min. Nara saved about {thb} THB (its characters at the Azure price).', { nara: n(data.standard_voices.nara_minutes), azure: n(data.standard_voices.azure_minutes), thb: money(data.standard_voices.azure_thb_saved) })}</p>
          {data.standard_voices.azure_free && (
            <p className="mt-1 text-[11px] text-ink-faint" data-testid="azure-free">{data.standard_voices.azure_free.enabled
              ? tr('Free Azure resource: {used} of {limit} characters used this month{blocked}.', { used: n(data.standard_voices.azure_free.chars), limit: n(data.standard_voices.azure_free.limit), blocked: data.standard_voices.azure_free.blocked ? tr(' (used up: paid until the 1st)') : '' })
              : tr('Free Azure resource: not set up (AZURE_FREE_SPEECH_KEY).')}</p>
          )}
        </div>
      )}
      {data.recent.length > 0 && (
        <div className="mt-4">
          <div className="mb-1 text-xs text-ink-soft">{tr('Latest videos in this period')}</div>
          <ul className="divide-y divide-violet-100 text-xs">
            {data.recent.map((j) => (
              <li key={j.id} className="flex flex-wrap items-center gap-x-3 py-1.5">
                <span className="w-28 text-ink-soft">{fmtTime(j.created_at)}</span>
                <span className="text-ink-soft">{j.edit ? tr('re-render') : tr('{n} min video', { n: j.minutes })}</span>
                <span className="ml-auto text-ink">{j.cost_thb} THB{!j.complete ? ' *' : ''}{j.estimated ? ' ~' : ''}</span>
                {j.minutes > 0 && <span className="w-24 text-right text-ink-faint">{(j.cost_thb / j.minutes).toFixed(2)} {tr('THB/min')}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}
