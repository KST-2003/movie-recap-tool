import { useI18n } from './i18n.jsx';
import { Card, Stat, DayBars, useApi } from './ui.jsx';

// GPU voice (RunPod) per day: what the app recorded for each video. The bill is an ESTIMATE (run time + start-ups + one idle period
// per start-up): compare it with RunPod -> Billing in the first days. Shown only when the GPU voice is set up or has been used.
export default function GpuCard() {
  const { tr } = useI18n();
  const { data } = useApi('/api/admin/gpu?days=14', { every: 60000 });
  if (!data || (!data.enabled && !data.total.gpu_videos)) return null;
  const t = data.total;
  const coldPct = t.gpu_jobs ? Math.round((100 * t.cold) / t.gpu_jobs) : 0;
  return (
    <Card title={tr('GPU voice (last 14 days)')}>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Stat label={tr('GPU videos')} value={t.gpu_videos}
          sub={tr('set B {b} · recap {r} · set A {a}', { b: t.set_b, r: t.recap_gpu, a: t.set_a })} />
        <Stat label={tr('Cold starts')} value={`${t.cold}`} sub={tr('{pct}% of {n} GPU jobs', { pct: coldPct, n: t.gpu_jobs })}
          tone={coldPct > 50 ? 'text-amber-600' : ''} />
        <Stat label={tr('Wait for a worker')} value={`${t.wait_avg} s`} sub={tr('longest {s} s', { s: t.wait_max })} />
        <Stat label={tr('Estimated GPU bill')} value={`${t.est_thb} THB`}
          sub={t.thb_per_gpu_video != null ? tr('{thb} THB per GPU video', { thb: t.thb_per_gpu_video }) : ''} />
        <Stat label={tr('Fell back to Gemini')} value={t.fallbacks} tone={t.fallbacks ? 'text-red-600' : ''}
          sub={tr('{n} speech removals on the GPU', { n: t.demucs_jobs })} />
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <div><p className="mb-1 text-xs text-ink-soft">{tr('GPU videos per day')}</p><DayBars series={data.series} valueKey="gpu_videos" unit={tr('videos')} /></div>
        <div><p className="mb-1 text-xs text-ink-soft">{tr('Estimated GPU bill per day')}</p><DayBars series={data.series} valueKey="est_thb" unit="THB" color="#38bdf8" /></div>
      </div>
      <p className="mt-3 text-xs text-ink-soft">
        {tr('Estimate = GPU run time + worker start-ups + one idle period ({idle} s) per start-up. Compare with RunPod → Billing; set GPU_IDLE_SECONDS to the endpoint’s idle timeout.', { idle: data.idle_seconds })}
      </p>
    </Card>
  );
}
