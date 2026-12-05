import React from 'react';
import { useI18n } from './i18n.jsx';
import { Card, ErrorBox, Loading, useApi } from './ui.jsx';
import { UNIT, costOf, fmt, margin, marginText, marginTone } from './creditMath.js';

// Superadmin, read only: the credit prices as they were on the record date (credit_catalog.ORIGINAL, never changed) next to today's,
// with the margin each gave, so a later change can be checked against where we started.

function Change({ from, to, tr }) {
  if (from == null || to == null) return <span className="text-ink-faint">–</span>;
  if (from === to) return <span className="text-ink-faint">{tr('same')}</span>;
  const up = to > from;
  return <span className={`font-medium ${up ? 'text-emerald-700' : 'text-rose-600'}`}>{up ? '▲' : '▼'} {fmt(from)} → {fmt(to)}</span>;
}

function Side({ label, origPrice, nowPrice, est, measured, worthThen, worthNow, unit, tr }) {
  const noMargin = unit === 'percent' || unit === 'count';
  const mThen = noMargin ? null : margin(origPrice, est, worthThen);
  const mNow = noMargin ? null : margin(nowPrice, costOf(est, measured).thb, worthNow);
  return (
    <div className="min-w-[12rem] space-y-0.5">
      <div className="text-xs text-ink-faint">{tr(label)}</div>
      <div><span className="text-ink-soft">{tr('Original')}:</span> <b>{fmt(origPrice)}</b>
        {!noMargin && <span className={`ml-1 text-xs ${marginTone(mThen)}`}>({tr('margin')} {tr(marginText(mThen))})</span>}</div>
      <div><span className="text-ink-soft">{tr('Now')}:</span> <b>{fmt(nowPrice)}</b>
        {!noMargin && <span className={`ml-1 text-xs ${marginTone(mNow)}`}>({tr('margin')} {tr(marginText(mNow))})</span>}</div>
      <div className="text-xs"><Change from={origPrice} to={nowPrice} tr={tr} /></div>
    </div>
  );
}

export default function OriginalPricesPage() {
  const { tr, trs } = useI18n();
  const { data, error, loading, reload } = useApi('/api/admin/credit-prices');
  if (loading && !data) return <Loading />;
  if (error && !data) return <ErrorBox error={error} onRetry={reload} />;
  const o = data.original;
  const worthNow = data.worth?.thb;

  return (
    <div className="space-y-4">
      <Card title={tr('Original credit prices ({date})', { date: o.date })}>
        <p className="text-sm text-ink-soft">
          {tr('This record never changes. Compare your current prices (Credit prices page) with it: the margin is what each price brings in over our cost, before payment fees and server rent.')}
        </p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <div className="rounded-2xl bg-violet-50 p-3 text-sm">
            <div className="text-xs text-ink-soft">{tr('1 credit brought in at worst')} ({o.date})</div>
            <div className="text-lg font-bold">{fmt(o.credit_worth_thb, 3)} THB</div>
            <div className="text-xs text-ink-faint">{trs(o.credit_worth_from)}</div>
          </div>
          <div className="rounded-2xl bg-violet-50 p-3 text-sm">
            <div className="text-xs text-ink-soft">{tr('1 credit brings in at worst now')}</div>
            <div className="text-lg font-bold">{fmt(worthNow, 3)} THB</div>
            <div className="text-xs text-ink-faint">{trs(data.worth?.from || '')}</div>
          </div>
        </div>
      </Card>

      <div className="overflow-x-auto rounded-2xl border border-violet-100 bg-white">
        <table className="w-full text-left text-sm">
          <thead className="bg-violet-50 text-xs text-ink-soft">
            <tr>
              <th className="p-3">{tr('Function')}</th>
              <th className="p-3">{tr('Our cost (written {date})', { date: o.date })}</th>
              <th className="p-3">{tr('Paid plans')}</th>
              <th className="p-3">{tr('Free plan')}</th>
            </tr>
          </thead>
          <tbody>
            {data.rows.map((r) => (
              <tr key={r.key} className="border-t border-violet-100 align-top">
                <td className="p-3">
                  <div className="min-w-[9rem] font-medium">{tr(r.label)}</div>
                  <div className="text-xs text-ink-faint">{tr(UNIT[r.unit] || '')}</div>
                </td>
                <td className="p-3 text-xs">
                  {r.est != null ? <div><b className="text-sm">{fmt(r.est)} THB</b> {tr('paid plans')}</div> : <div className="text-ink-faint">–</div>}
                  {r.free_key && r.free_est != null && <div><b className="text-sm">{fmt(r.free_est)} THB</b> {tr('Free plan')}</div>}
                  <div className="mt-1 max-w-xs text-ink-faint">{tr(r.note)}</div>
                </td>
                <td className="p-3"><Side label="credits" origPrice={r.original} nowPrice={r.price} est={r.est} measured={r.measured} worthThen={o.credit_worth_thb} worthNow={worthNow} unit={r.unit} tr={tr} /></td>
                <td className="p-3">{r.free_key
                  ? <Side label="credits" origPrice={r.free_original} nowPrice={r.free_price} est={r.free_est} measured={r.free_measured} worthThen={o.credit_worth_thb} worthNow={worthNow} unit={r.unit} tr={tr} />
                  : <span className="text-xs text-ink-faint">{tr('same for every plan')}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <Card title={tr('Plans and credit packs on {date}', { date: o.date })}>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-ink-soft"><tr><th className="py-1 pr-3">{tr('What')}</th><th className="py-1 pr-3">{tr('Original')}</th><th className="py-1 pr-3">{tr('Now')}</th><th className="py-1">{tr('THB per credit (original → now)')}</th></tr></thead>
            <tbody>
              {['plus', 'pro'].map((p) => {
                const a = o.plans[p]; const b = data.worth?.plans?.[p] || {};
                return (
                  <tr key={p} className="border-t border-violet-100">
                    <td className="py-1.5 pr-3 font-medium">{p === 'plus' ? 'Plus' : 'Pro'} {tr('plan (a month)')}</td>
                    <td className="py-1.5 pr-3">{fmt(a.thb, 0)} THB · {fmt(a.credits, 0)} cr</td>
                    <td className="py-1.5 pr-3">{fmt(b.thb, 0)} THB · {fmt(b.credits, 0)} cr</td>
                    <td className="py-1.5">{fmt(a.thb / a.credits, 3)} → {b.credits ? fmt(b.thb / b.credits, 3) : '–'}</td>
                  </tr>
                );
              })}
              {o.packs.map((a) => {
                const b = (data.worth?.packs || []).find((x) => x.credits === a.credits);
                return (
                  <tr key={a.credits} className="border-t border-violet-100">
                    <td className="py-1.5 pr-3 font-medium">{tr('Pack of {n} credits', { n: a.credits })}</td>
                    <td className="py-1.5 pr-3">{fmt(a.thb, 0)} THB</td>
                    <td className="py-1.5 pr-3">{b ? `${fmt(b.thb, 0)} THB` : tr('not sold now')}</td>
                    <td className="py-1.5">{fmt(a.thb / a.credits, 3)} → {b ? fmt(b.thb / b.credits, 3) : '–'}</td>
                  </tr>
                );
              })}
              <tr className="border-t border-violet-100">
                <td className="py-1.5 pr-3 font-medium">{tr('Free plan activation (a month)')}</td>
                <td className="py-1.5 pr-3">{fmt(o.free_entry_thb, 0)} THB · {o.free_activation_credits} cr</td>
                <td className="py-1.5 pr-3 text-ink-faint">{tr('see Settings')}</td>
                <td className="py-1.5">–</td>
              </tr>
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
