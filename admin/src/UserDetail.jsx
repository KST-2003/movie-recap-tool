import React, { useState } from 'react';
import { Pencil, Film } from 'lucide-react';
import { useI18n } from './i18n.jsx';
import { fmtTime, Badge, Card, Stat, Sheet, DayBars, useApi, ErrorBox, btnGhost, btnPrimary } from './ui.jsx';
import JobDetail from './JobDetail.jsx';

// One account on one page (owner, 2026-12-06): credits, what the user made, money paid, and WHEN they use the app
// (per day, hour of day, weekday; Myanmar time). Data: GET /api/admin/users/{id}/detail.
const KINDS = { recap: 'Recap', full: 'Full movie', story: 'Story recap', subtitles: 'Subtitles only', edit: 'Edit / re-render' };
const VOICES = { standard: 'Standard', premium: 'High quality' };
const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const fmtDay = (iso) => (iso ? new Date(iso).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' }) : '–');
const n1 = (v) => (v == null ? '–' : (Math.round(v * 10) / 10).toLocaleString());

function Bars({ items, labels = {} }) {   // [name, count] rows as horizontal bars
  const { tr } = useI18n();
  const rows = Object.entries(items || {}).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...rows.map(([, v]) => v));
  if (!rows.length) return <p className="text-xs text-ink-faint">{tr('Nothing yet.')}</p>;
  return (
    <div className="space-y-1.5">
      {rows.map(([k, v]) => (
        <div key={k} className="flex items-center gap-2 text-xs">
          <span className="w-28 shrink-0 truncate text-ink-soft">{tr(labels[k] || k)}</span>
          <div className="h-2 min-w-0 flex-1 overflow-hidden rounded-full bg-violet-50"><div className="h-full rounded-full bg-violet-500" style={{ width: `${(v / max) * 100}%` }} /></div>
          <span className="w-8 shrink-0 text-right font-medium">{v}</span>
        </div>
      ))}
    </div>
  );
}

function Columns({ values, labels, every = 1 }) {   // small vertical bars (hours of the day, weekdays)
  const max = Math.max(1, ...values);
  return (
    <div>
      <div className="flex h-24 items-end gap-0.5">
        {values.map((v, i) => (
          <div key={i} className="flex h-full min-w-0 flex-1 flex-col justify-end" title={`${labels[i]}: ${v}`}>
            <div className="w-full rounded-t bg-violet-400" style={{ height: `${Math.max((v / max) * 100, v ? 3 : 0)}%` }} />
          </div>
        ))}
      </div>
      <div className="mt-1 flex gap-0.5 text-[10px] text-ink-faint">
        {labels.map((l, i) => <span key={i} className="min-w-0 flex-1 text-center">{i % every === 0 ? l : ''}</span>)}
      </div>
    </div>
  );
}

export default function UserDetail({ id, superadmin, onClose, onManage, onAllVideos }) {
  const { tr } = useI18n();
  const { data: d, error, reload } = useApi(`/api/admin/users/${id}/detail`);
  const { data: recent } = useApi(`/api/admin/jobs?user_id=${id}&per_page=8`);
  const [job, setJob] = useState(null);
  const u = d?.user;
  const busiestHour = d ? d.activity.hours.indexOf(Math.max(...d.activity.hours)) : -1;
  return (
    <Sheet title={u ? u.email : tr('Loading…')} onClose={onClose} wide>
      <ErrorBox error={error} onRetry={reload} />
      {d && (
        <div className="space-y-4" data-testid="user-detail">
          <div className="flex flex-wrap items-center gap-2 text-xs text-ink-soft">
            <span className="rounded-full bg-violet-100 px-2 py-0.5 font-semibold uppercase text-violet-700">{u.is_trial ? tr('Trial') : u.plan}</span>
            <span>{tr('Status')}: {tr(u.status === 'paused' ? 'suspended' : u.status)}</span>
            <span>· {tr('Joined')} {fmtDay(u.created_at)}</span>
            {u.expires_at && <span>· {tr('Until')} {fmtDay(u.expires_at)}</span>}
            <span>· {tr('Last seen')} {fmtTime(u.last_seen)}</span>
          </div>
          <div className="flex flex-wrap gap-2">
            <button className={btnPrimary} onClick={onManage}><Pencil size={14} />{tr('Manage')}</button>
            <button className={btnGhost} onClick={onAllVideos}><Film size={14} />{tr('All videos')}</button>
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Stat label={tr('Bought credits left')} value={n1(d.credits.bought_left)} />
            <Stat label={tr('Credits used today')} value={n1(d.credits.used_today)} sub={tr('limit {n}', { n: d.credits.daily_limit })} />
            <Stat label={tr('Credits this month')} value={n1(d.credits.used_month)} sub={tr('limit {n}', { n: d.credits.monthly_limit })} />
            <Stat label={tr('Credits used in total')} value={n1(d.credits.used_total)} />
            <Stat label={tr('Videos')} value={d.videos.total} sub={tr('{n} finished', { n: d.videos.by_status.done || 0 })} />
            <Stat label={tr('Minutes of video made')} value={n1(d.videos.video_minutes)} />
            <Stat label={tr('Thumbnails')} value={d.thumbnails.total} sub={tr('{n} finished', { n: d.thumbnails.done })} />
            <Stat label={tr('Long videos')} value={d.long_videos.total} sub={tr('{n} finished', { n: d.long_videos.done })} />
            <Stat label={tr('Paid (top-ups)')} value={`${n1(d.money.paid_thb)} ฿`} sub={tr('{n} top-ups · {c} credits', { n: d.money.topups, c: d.money.credits_bought })} />
            {d.money.pending_topups > 0 && <Stat label={tr('Top-ups waiting')} value={d.money.pending_topups} tone="text-amber-600" />}
            {superadmin && d.money.cost_thb != null && <Stat label={tr('Our API cost')} value={`${n1(d.money.cost_thb)} ฿`} />}
            <Stat label={tr('Average make time')} value={d.videos.avg_run_seconds != null ? `${Math.round(d.videos.avg_run_seconds / 60 * 10) / 10} min` : '–'} />
          </div>

          <Card title={tr('Videos in the last 30 days')}>
            <DayBars series={d.activity.days} valueKey="videos" unit={tr('videos')} />
            <p className="mt-2 text-xs text-ink-soft">{tr('First video {a} · last video {b} · active on {n} days', { a: fmtDay(d.videos.first_at), b: fmtDay(d.videos.last_at), n: d.videos.active_days })}</p>
          </Card>
          <div className="grid gap-4 md:grid-cols-2">
            <Card title={tr('Hour of the day ({tz})', { tz: d.activity.timezone })}>
              <Columns values={d.activity.hours} labels={d.activity.hours.map((_, i) => String(i))} every={3} />
              {busiestHour >= 0 && Math.max(...d.activity.hours) > 0 && <p className="mt-2 text-xs text-ink-soft">{tr('Busiest hour: {h}:00', { h: busiestHour })}</p>}
            </Card>
            <Card title={tr('Day of the week')}>
              <Columns values={d.activity.weekdays} labels={WEEKDAYS.map((w) => tr(w))} />
            </Card>
          </div>
          <div className="grid gap-4 md:grid-cols-3">
            <Card title={tr('By kind')}><Bars items={d.videos.by_kind} labels={KINDS} /></Card>
            <Card title={tr('By voice')}><Bars items={d.videos.by_voice} labels={VOICES} /></Card>
            <Card title={tr('By result')}><Bars items={d.videos.by_status} /></Card>
          </div>

          <Card title={tr('Latest videos')}>
            {!recent?.items?.length ? <p className="text-xs text-ink-faint">{tr('Nothing yet.')}</p> : (
              <ul className="divide-y divide-violet-100 text-sm">
                {recent.items.map((j) => (
                  <li key={j.id}><button className="flex w-full items-center justify-between gap-2 py-2 text-left hover:bg-violet-50/50" onClick={() => setJob(j.id)}>
                    <span className="min-w-0 truncate">{fmtTime(j.created_at)} · {tr(KINDS[j.mode] || j.mode || '')} · {j.video_minutes} min · {j.credits} {tr('credits')}</span>
                    <Badge status={j.status} />
                  </button></li>
                ))}
              </ul>
            )}
          </Card>

          {d.voice_clones.length > 0 && (
            <Card title={tr('Voice clones')}>
              <ul className="text-sm">{d.voice_clones.map((c, i) => <li key={i}>{c.name} · {tr(c.gender)} · {tr(c.status)}</li>)}</ul>
            </Card>
          )}
          <Card title={tr('Devices')}>
            {!d.devices.length ? <p className="text-xs text-ink-faint">{tr('Never logged in')}</p> : (
              <ul className="divide-y divide-violet-100 text-xs">
                {d.devices.map((v, i) => (
                  <li key={i} className="py-2"><div className="font-medium text-ink">{v.name || '–'} · {v.browser} · {v.os}</div>
                    <div className="text-ink-soft">{v.ip} · {tr('first')} {fmtTime(v.first_seen)} · {tr('last')} {fmtTime(v.last_seen)}</div></li>
                ))}
              </ul>
            )}
          </Card>
          {d.audit.length > 0 && (
            <Card title={tr('Admin changes to this account')}>
              <ul className="divide-y divide-violet-100 text-xs">
                {d.audit.map((a, i) => (
                  <li key={i} className="py-2"><span className="text-ink-soft">{fmtTime(a.at)} · {a.by}</span> · <b>{a.action}</b>
                    <span className="ml-1 break-all text-ink-faint">{JSON.stringify(a.details || {}).slice(0, 140)}</span></li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      )}
      {job && <JobDetail key={job} id={job} onClose={() => setJob(null)} onOpenJob={setJob} />}
    </Sheet>
  );
}
