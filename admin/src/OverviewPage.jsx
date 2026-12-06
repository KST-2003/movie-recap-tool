import React from 'react';
import { RefreshCw, AlertTriangle as TriangleAlert } from 'lucide-react';
import { useI18n } from './i18n.jsx';
import { Card, Stat, DayBars, useApi, ErrorBox, Loading } from './ui.jsx';
import GpuCard from './GpuCard.jsx';

export default function Overview({ go }) {
  const { tr } = useI18n();
  const { data, error, loading, reload } = useApi('/api/admin/overview', { every: 10000 });
  if (!data) return error ? <ErrorBox error={error} onRetry={reload} /> : <Loading />;
  const { jobs_today: j, queue, users } = data;
  const cap = data.global_daily_minutes;
  const capPct = cap ? Math.min(100, (data.minutes_today / cap) * 100) : 0;
  return (
    <div className="space-y-4">
      <ErrorBox error={error} onRetry={reload} />
      {data.maintenance && (
        <button onClick={() => go('settings')} className="flex w-full items-center gap-2 rounded-2xl border border-amber-500/30 bg-amber-500/10 p-3 text-left text-sm text-amber-700">
          <TriangleAlert size={16} className="flex-shrink-0" /> {tr('Maintenance mode is ON: new videos are refused. Tap to change.')}
        </button>
      )}
      {data.upload_pause && !data.maintenance && (
        <button onClick={() => go('settings')} className="flex w-full items-center gap-2 rounded-2xl border border-amber-500/30 bg-amber-500/10 p-3 text-left text-sm text-amber-700">
          <TriangleAlert size={16} className="flex-shrink-0" /> {tr('Uploads are paused: users see the maintenance notice and cannot start new videos. Tap to change.')}
        </button>
      )}
      {(data.alerts || []).map((a) => (
        <button key={a.kind} onClick={() => go('settings')} className="flex w-full items-start gap-2 rounded-2xl border border-red-500/30 bg-red-500/10 p-3 text-left text-sm text-rose-600">
          <TriangleAlert size={16} className="mt-0.5 flex-shrink-0" />
          <span className="min-w-0"><b>{tr('Server was busy: {n} video(s) refused in the last 24 h.', { n: a.count })}</b><br />{a.message}</span>
        </button>
      ))}
      {data.capacity?.low && !(data.alerts || []).length && (
        <button onClick={() => go('settings')} className="flex w-full items-center gap-2 rounded-2xl border border-amber-500/30 bg-amber-500/10 p-3 text-left text-sm text-amber-700">
          <TriangleAlert size={16} className="flex-shrink-0" /> {tr('Budget is getting low: {n} video minutes left. Top up Google billing and update the balance in Settings.', { n: Math.round(data.capacity.budget.available_minutes) })}
        </button>
      )}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label={tr('Videos today')} value={j.total} sub={tr('{done} done · {failed} failed', { done: j.done, failed: j.error })} />
        <Stat label={tr('Minutes today')} value={data.minutes_today} sub={cap ? tr('of {n} daily ceiling', { n: cap }) : tr('no daily ceiling')} />
        <Stat label={tr('In progress')} value={queue.running + queue.queued} tone={queue.queued ? 'text-amber-700' : ''}
          sub={tr('{running} running · {waiting} waiting ({mode})', { running: queue.running, waiting: queue.queued, mode: queue.mode })} />
        <Stat label={tr('Users')} value={users.total} sub={tr('{today} active today · {enabled} enabled', { today: users.active_today, enabled: users.active })} />
      </div>
      {data.capacity && (
        <Card title={tr('Capacity right now')}>
          <p className="text-sm text-ink-soft">
            {data.capacity.budget.enabled
              ? tr('Budget: {left} THB left (about {min} video minutes), {spent} THB counted as spent since the balance was set.', { left: data.capacity.budget.left_thb, min: Math.round(data.capacity.budget.available_minutes), spent: data.capacity.budget.spent_thb })
              : tr('Budget gate is off (set it in Settings).')}
          </p>
          <p className="mt-1.5 text-xs text-ink-soft">{tr('Free voice requests today across all models: {n} (after videos already running reserved theirs).', { n: data.capacity.voice_free_requests })}</p>
        </Card>
      )}
      {cap > 0 && (
        <Card title={tr('Global daily ceiling')}>
          <div className="h-2.5 overflow-hidden rounded-full bg-violet-50"><div className={`h-full ${capPct > 90 ? 'bg-red-500 text-white' : 'bg-violet-500 text-white'}`} style={{ width: `${capPct}%` }} /></div>
          <p className="mt-1.5 text-xs text-ink-soft">{tr('{used} / {cap} min used today ({pct}%)', { used: data.minutes_today, cap, pct: Math.round(capPct) })}</p>
        </Card>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={tr('Videos per day (red = failed)')} action={<button onClick={reload} aria-label={tr('Refresh')} className="text-ink-soft hover:text-ink"><RefreshCw size={15} className={loading ? 'animate-spin' : ''} /></button>}>
          <DayBars series={data.series} valueKey="jobs" errorKey="errors" unit={tr('videos')} />
        </Card>
        <Card title={tr('Video minutes per day')}>
          <DayBars series={data.series} valueKey="minutes" unit={tr('min')} color="#38bdf8" />
        </Card>
      </div>
      <GpuCard />
    </div>
  );
}
