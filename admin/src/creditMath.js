// Shared by CreditPricesPage and OriginalPricesPage: what a price brings in and the margin over our cost.
// cost = measured (last 30 days, at least 3 videos / requests) when there is enough data, else our written estimate.

export const MIN_MEASURED = 3;

export function costOf(est, measured) {
  if (measured && measured.thb != null && measured.n >= MIN_MEASURED) return { thb: measured.thb, measured: true };
  return { thb: est, measured: false };
}

// credits x THB per credit -> income per unit; margin in % (null when it cannot be worked out)
export function margin(credits, costThb, worth) {
  if (costThb == null || !worth || credits == null) return null;
  const income = credits * worth;
  if (income <= 0) return costThb > 0 ? -Infinity : null;   // free to the user while it costs us = a loss
  return Math.round(((income - costThb) / income) * 100);
}

export const fmt = (n, d = 2) => (n == null ? '–' : Number(n).toLocaleString('en-US', { maximumFractionDigits: d }));

export function marginTone(m) {
  if (m == null) return 'text-ink-faint';
  if (m === -Infinity || m < 0) return 'text-rose-600';
  if (m < 40) return 'text-amber-600';
  return 'text-emerald-600';
}

export const marginText = (m) => (m == null ? '–' : m === -Infinity ? 'loss' : `${m}%`);

export const UNIT = { minute: 'per video minute', video: 'per video', request: 'per request', percent: '% of the video’s credits', count: 'per video' };
