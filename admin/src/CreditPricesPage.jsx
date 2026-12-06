import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';
import { Card, ErrorBox, Loading, btnGhost, btnPrimary, errText, useApi } from './ui.jsx';
import { UNIT, costOf, fmt, margin, marginText, marginTone } from './creditMath.js';

// Superadmin: how many credits each function costs users (paid plans and the Free plan), next to what it really costs us.
// Backend: GET/PUT /api/admin/credit-prices (credit_catalog.py, credits.price). The original prices are on the "Original prices" page.

function CostCell({ est, note, measured, unit, tr }) {
  const c = costOf(est, measured);
  return (
    <div className="min-w-[11rem]">
      <div className="font-semibold">{c.thb == null ? '–' : `${fmt(c.thb)} THB`} <span className="text-xs font-normal text-ink-faint">{tr(UNIT[unit] || '')}</span></div>
      <div className="text-xs text-ink-soft">
        {c.measured ? tr('measured, last 30 days ({n})', { n: measured.n })
          : measured?.n ? tr('our estimate (only {n} measured: {thb} THB)', { n: measured.n, thb: fmt(measured.thb) }) : tr('our estimate')}
      </div>
      {note && <div className="mt-1 max-w-xs text-xs text-ink-faint">{tr(note)}</div>}
    </div>
  );
}

function PriceCell({ value, onChange, original, cost, worth, unit, tr }) {
  const n = value === '' ? null : Number(value);
  const m = unit === 'percent' || unit === 'count' ? null : margin(n, cost, worth);
  const changed = n != null && original != null && n !== original;
  return (
    <div className="min-w-[8rem]">
      <input type="number" min="0" step={unit === 'count' ? 1 : 0.5} value={value} onChange={(e) => onChange(e.target.value)}
        className={`w-24 rounded-xl border px-2 py-1 text-sm outline-none focus:border-violet-400 ${changed ? 'border-amber-300 bg-amber-50' : 'border-violet-200 bg-violet-50'}`} />
      {m != null && <div className={`mt-1 text-xs font-medium ${marginTone(m)}`}>{tr('margin')} {tr(marginText(m))}</div>}
      {original != null && <div className="text-xs text-ink-faint">{tr('original')} {fmt(original)}</div>}
    </div>
  );
}

export default function CreditPricesPage() {
  const { tr, trs } = useI18n();
  const { data, error, loading, reload } = useApi('/api/admin/credit-prices');
  const [vals, setVals] = useState({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');

  const fromData = (d) => {
    const v = {};
    for (const r of d.rows) { v[r.key] = String(r.price); if (r.free_key) v[r.free_key] = String(r.free_price); }
    return v;
  };
  useEffect(() => { if (data) setVals(fromData(data)); }, [data]);
  if (loading && !data) return <Loading />;
  if (error && !data) return <ErrorBox error={error} onRetry={reload} />;
  const worth = data.worth?.thb;

  const current = fromData(data);
  const dirty = Object.keys(vals).filter((k) => vals[k] !== current[k]);
  const send = async (values, ok) => {
    setBusy(true); setMsg('');
    try { await axios.put('/api/admin/credit-prices', { values }); await reload(); setMsg(ok); } catch (e) { setMsg(trs(errText(e))); } finally { setBusy(false); }
  };
  const save = () => send(Object.fromEntries(dirty.map((k) => [k, vals[k] === '' ? null : Number(vals[k])])), tr('Credit prices saved.'));
  const toOriginal = () => send({ ...data.original.prices }, tr('All prices are back to the original.'));
  const set = (k) => (v) => setVals((x) => ({ ...x, [k]: v }));

  return (
    <div className="space-y-4">
      <Card title={tr('Credits per function')}>
        <p className="text-sm text-ink-soft">
          {tr('Change how many credits each function costs. The Free plan column applies to activated Free accounts on their own key (and trial logins); every other account pays the paid-plan price. Changes apply to new videos at once.')}
        </p>
        <p className="mt-2 text-sm">
          {tr('At worst 1 credit brings in {thb} THB', { thb: fmt(worth, 3) })} <span className="text-ink-faint">({trs(data.worth?.from || '')})</span>.{' '}
          {tr('Margin = (credits × that) minus our cost, before payment fees and server rent.')}
        </p>
      </Card>

      <div className="overflow-x-auto rounded-2xl border border-violet-100 bg-white">
        <table className="w-full text-left text-sm">
          <thead className="bg-violet-50 text-xs text-ink-soft">
            <tr>
              <th className="p-3">{tr('Function')}</th>
              <th className="p-3">{tr('Our cost (paid plans)')}</th>
              <th className="p-3">{tr('Credits: paid plans')}</th>
              <th className="p-3">{tr('Our cost (Free plan)')}</th>
              <th className="p-3">{tr('Credits: Free plan')}</th>
            </tr>
          </thead>
          <tbody>
            {data.rows.map((r) => {
              const cPaid = costOf(r.est, r.measured).thb;
              const cFree = costOf(r.free_est, r.free_measured).thb;
              return (
                <tr key={r.key} className="border-t border-violet-100 align-top">
                  <td className="p-3">
                    <div className="min-w-[9rem] font-medium">{tr(r.label)}</div>
                    <div className="text-xs text-ink-faint">{tr(UNIT[r.unit] || '')}</div>
                  </td>
                  <td className="p-3"><CostCell est={r.est} note={r.note} measured={r.measured} unit={r.unit === 'percent' || r.unit === 'count' ? 'video' : r.unit} tr={tr} /></td>
                  <td className="p-3"><PriceCell value={vals[r.key] ?? ''} onChange={set(r.key)} original={r.original} cost={cPaid} worth={worth} unit={r.unit} tr={tr} /></td>
                  <td className="p-3">{r.free_key ? <CostCell est={r.free_est} note={r.free_note} measured={r.free_measured} unit={r.unit} tr={tr} /> : <span className="text-xs text-ink-faint">{tr('same for every plan')}</span>}</td>
                  <td className="p-3">{r.free_key ? <PriceCell value={vals[r.free_key] ?? ''} onChange={set(r.free_key)} original={r.free_original} cost={cFree} worth={worth} unit={r.unit} tr={tr} /> : null}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button className={btnPrimary} disabled={busy || !dirty.length} onClick={save}>{tr('Save changes')}{dirty.length ? ` (${dirty.length})` : ''}</button>
        <button className={btnGhost} disabled={busy || !dirty.length} onClick={() => setVals(current)}>{tr('Undo edits')}</button>
        <button className={btnGhost} disabled={busy} onClick={toOriginal}>{tr('Back to the original prices')}</button>
        {msg && <span className="text-sm text-ink-soft">{msg}</span>}
      </div>
      <p className="text-xs text-ink-faint">
        {tr('"Measured" = what the finished videos / requests of the last 30 days really cost us (tokens, characters, GPU time incl. start-ups); shown when there are at least 3. GPU voice and speech removal are billed per start-up, so a few videos at once cost less each. Free-plan Nara voices and Spleeter run on our server: no bill, but they use its CPU.')}
      </p>
    </div>
  );
}
