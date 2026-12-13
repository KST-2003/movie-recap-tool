import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { ArrowLeft, Copy, Download, PlayCircle } from 'lucide-react';
import PresetEditor from './preset/PresetEditor.jsx';
import { useI18n } from './i18n.jsx';
import { fmtTime, Badge, Sheet, useApi, ErrorBox, btnGhost } from './ui.jsx';

// One video in detail: the full error, where it stopped, and EVERY option the user chose, so a failure can be traced to the settings behind it.
const GROUPS = [
  ['Upload', ['filename', 'mode', 'output', 'aspect', 'fit_mode', 'pan_x', 'pan_y', 'target_language']],
  ['Voice', ['voice_quality', 'voice_type', 'emotion', 'background', 'keep_background', 'soft_music']],
  ['Look', ['blur_subtitles', 'enable_subtitles', 'remove_watermark', 'enable_flip', 'flip_vertical', 'video_speed', 'brightness', 'contrast', 'saturation',
    'logo_position', 'logo_size', 'logo_x', 'logo_y', 'manual_blurs']],
  ['Timing', ['fit_translation', 'allow_voice_speedup', 'max_voice_speedup', 'min_video_speed']],
  ['Server', ['device_render', 'device_check', 'reserved_model', 'reserved_requests']],
];
const LABELS = {
  filename: 'File name', mode: 'Mode', output: 'Output', aspect: 'Format', fit_mode: 'Fit / crop', pan_x: 'Pan x', pan_y: 'Pan y', target_language: 'Language',
  voice_quality: 'Voice quality', voice_type: 'Voice', emotion: 'Emotion directions', background: 'Original sound', keep_background: 'Keep original music', soft_music: 'Soft tone',
  blur_subtitles: 'Blur original subtitles', enable_subtitles: 'Burmese subtitles', remove_watermark: 'Blur watermark', enable_flip: 'Flip horizontally', flip_vertical: 'Flip vertically',
  video_speed: 'Video speed', brightness: 'Brightness', contrast: 'Contrast', saturation: 'Saturation', logo_position: 'Logo corner', logo_size: 'Logo size', logo_x: 'Logo x', logo_y: 'Logo y',
  manual_blurs: 'Manual blur boxes', fit_translation: 'Fit script to speech', allow_voice_speedup: 'Allow voice speed-up', max_voice_speedup: 'Max voice speed-up', min_video_speed: 'Min video speed',
  device_render: 'Render on the device', device_check: 'Device test (on / unticked / unsupported / checking)',
  reserved_model: 'Reserved voice model', reserved_requests: 'Reserved voice requests',
};

// Defined OUTSIDE the page on purpose: a component declared inside another is a NEW type on every render, so React rebuilt everything under it
// (the video players stopped and went black) each time the page re-read the job.
const Section = ({ title, children }) => <section className="mt-5"><h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-soft">{title}</h4>{children}</section>;
const Rows = ({ list }) => (
  <dl className="divide-y divide-violet-100 rounded-2xl border border-violet-100 text-sm">
    {list.map(([k, v]) => <div key={k} className="flex justify-between gap-4 px-3 py-2"><dt className="flex-shrink-0 text-ink-soft">{k}</dt><dd className="break-all text-right">{v}</dd></div>)}
  </dl>
);
const LIVE = ['queued', 'running'];
// The phone side of a video (2026-12-13: the phone said "could not complete" while the server finished the video, and this page only said
// Done). What the app SHOWED the user, how the phone's own render went, and the link between a device video and the server's free copy.
const WHERE = { upload: 'Upload', follow: 'Waiting for the server', fallback: 'Handing over to the server', open: 'Opening from Library',
  edit: 'Editor re-render', device: 'Phone render' };
function PhoneSide({ phone, tr, onOpenJob }) {
  if (!phone) return null;
  const copyErrs = phone.server_copy?.client_errors || [];
  const errs = [...(phone.client_errors || []), ...copyErrs];
  const dev = phone.device_render;
  const jump = (j) => (
    <button type="button" className="font-mono text-violet-700 underline" onClick={() => onOpenJob?.(j.id)}>{j.id}</button>
  );
  if (!errs.length && !dev && !phone.server_copy && !phone.copy_of) return null;
  return (
    <Section title={tr('Phone side')}>
      {errs.length > 0 && (
        <div className="mb-2 rounded-2xl border border-red-500/30 bg-red-500/10 p-3">
          <p className="text-sm font-semibold text-rose-600">{tr('The user was shown an error ({n}×)', { n: errs.length })}</p>
          <ul className="mt-2 space-y-2">
            {errs.map((e, i) => (
              <li key={i} className="text-xs text-rose-600">
                <span className="text-ink-soft">{fmtTime(new Date(e.at * 1000).toISOString())} · {tr(WHERE[e.where] || e.where || '–')} · {tr('server status then: {s}', { s: e.job_status || '–' })}</span>
                <div className="font-semibold">“{e.shown}”</div>
                {e.cause && <div className="font-mono text-[11px] text-ink-soft select-text">{tr('cause')}: {e.cause}{e.status ? ` (HTTP ${e.status})` : ''}</div>}
              </li>
            ))}
          </ul>
        </div>
      )}
      <Rows list={[
        ...(dev ? [[tr('Phone render'), dev.ok ? tr('OK in {s} s', { s: Math.round(dev.seconds || 0) })
          : `${tr('FAILED after {s} s', { s: Math.round(dev.seconds || 0) })}${dev.error ? `: ${dev.error}` : ''}${dev.fell_back ? ` → ${tr('handed to the server')}` : ''}`]] : []),
        ...(phone.server_copy ? [[tr('Server copy (free)'), <span key="c">{jump(phone.server_copy)} · {tr(phone.server_copy.status)}</span>]] : []),
        ...(phone.copy_of ? [[tr('Copy of the device video'), <span key="o">{jump(phone.copy_of)} · {tr(phone.copy_of.status)}{phone.copy_of.device_render?.ok === false ? ` · ${tr('phone render failed')}` : ''}</span>]] : []),
        ...(phone.copy_of?.client_errors?.length ? [[tr('Errors shown on the device video'), <span key="e" className="text-rose-600">{phone.copy_of.client_errors.map((e) => e.shown).join(' | ')}</span>]] : []),
      ]} />
    </Section>
  );
}


export default function JobDetail({ id, onClose, onOpenJob }) {
  const { tr, trs } = useI18n();
  // Re-read every 8 s only while the video is still being made; a finished one does not change.
  const [poll, setPoll] = useState(8000);
  const { data: d, error, reload } = useApi(`/api/admin/jobs/${id}`, { every: poll });
  useEffect(() => { if (d && !LIVE.includes(d.status)) setPoll(0); }, [d]);
  const [copied, setCopied] = useState(false);
  const [view, setView] = useState('details');   // 'details' | 'result' (the user's upload, our result, and the settings on the user's screens)
  const topRef = React.useRef(null);
  useEffect(() => { topRef.current?.closest('.overflow-y-auto')?.scrollTo({ top: 0 }); }, [view]);
  // The page re-reads the job every 8 s; the file links are signed anew each time, which would reload the players. Keep the first set of
  // links (and the settings) until the video's status changes (e.g. a running video finishes and gets its result).
  const [snap, setSnap] = useState(null);
  useEffect(() => {
    if (d && (!snap || snap.status !== d.status)) setSnap({ status: d.status, files: d.files || {}, settings: d.settings, extra: d.preview_extra });
  }, [d, snap]);
  const abs = (u) => (u && u.startsWith('/') ? `${axios.defaults.baseURL || ''}${u}` : u);

  const show = (v) => {
    if (v === null || v === undefined || v === '') return '–';
    if (typeof v === 'boolean') return v ? tr('Yes') : tr('No');
    if (Array.isArray(v)) return v.length ? `${v.length} ${tr('items')}: ${JSON.stringify(v).slice(0, 160)}` : '–';
    if (typeof v === 'object') return JSON.stringify(v).slice(0, 160);
    return String(v);
  };
  const t0 = d?.stages?.length ? new Date(d.stages[0].at).getTime() : 0;
  const rows = (keys) => keys.filter((k) => d.params && k in d.params);
  const used = d ? GROUPS.flatMap(([, k]) => k) : [];
  const other = d ? Object.keys(d.params || {}).filter((k) => !used.includes(k)) : [];

  const report = () => {
    const lines = [`Job ${d.id} (${d.status}) - ${d.user.email}`, `Created ${d.created_at}, finished ${d.finished_at || '-'}, run ${d.run_seconds ?? '-'} s`,
      `Stage: ${d.stage} (${d.progress}%)`, d.failed_stage ? `Failed at: ${d.failed_stage.stage} (${d.failed_stage.progress}%) ${d.failed_stage.at}` : '',
      d.error ? `Error: ${d.error}` : '', d.error_detail ? `Details:\n${d.error_detail}` : '', 'Options:', ...Object.entries(d.params || {}).map(([k, v]) => `  ${k}: ${typeof v === 'object' ? JSON.stringify(v) : v}`),
      'Stages:', ...d.stages.map((s) => `  ${s.at} ${s.progress}% ${s.stage}`),
      ...(d.log?.length ? ['Log:', ...d.log] : []),
      ...((d.phone?.client_errors || []).length ? ['Shown to the user:', ...d.phone.client_errors.map((e) => `  ${new Date(e.at * 1000).toISOString()} [${e.where}] "${e.shown}" cause: ${e.cause || '-'}`)] : []),
      d.phone?.device_render ? `Phone render: ${JSON.stringify(d.phone.device_render)}` : '',
      d.phone?.server_copy ? `Server copy: ${d.phone.server_copy.id} (${d.phone.server_copy.status})` : '',
      d.phone?.copy_of ? `Copy of device video: ${d.phone.copy_of.id} (${d.phone.copy_of.status})` : ''];
    return lines.filter((l) => l !== '').join('\n');
  };
  const copy = async () => {
    try { await navigator.clipboard.writeText(report()); setCopied(true); setTimeout(() => setCopied(false), 2000); } catch (e) { /* clipboard blocked: the text can still be selected by hand */ }
  };

  return (
    <Sheet wide title={view === 'result' ? tr('Result') : tr('Video details')} onClose={onClose}>
      <div ref={topRef} />
      <ErrorBox error={error} onRetry={reload} />
      {!d ? (!error && <p className="py-6 text-center text-sm text-ink-faint">{tr('Loading…')}</p>) : (
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge status={d.status} />
            <span className="break-all text-sm">{d.user.email}</span>
            <span className="text-xs text-ink-faint">· {d.id}</span>
            {view === 'details' ? (
              <span className="ml-auto flex flex-wrap gap-2">
                <button className={`${btnGhost} !px-2.5 !py-1.5 text-xs`} onClick={copy}><Copy size={13} />{copied ? tr('Copied') : tr('Copy all details')}</button>
                <button className="inline-flex items-center gap-1.5 rounded-xl bg-violet-500 px-3 py-1.5 text-xs font-semibold text-white shadow-pop" onClick={() => setView('result')}><PlayCircle size={14} />{tr('See result')}</button>
              </span>
            ) : (
              <button className={`${btnGhost} ml-auto !px-2.5 !py-1.5 text-xs`} onClick={() => setView('details')}><ArrowLeft size={13} />{tr('Video details')}</button>
            )}
          </div>

          {view === 'result' && (snap ? (
            <>
              <Files f={snap.files} params={d.params} tr={tr} abs={abs} />
              {snap.settings && (
                <Section title={tr('Settings as the user saw them')}>
                  <p className="mb-2 text-xs text-ink-faint">{tr('The same screens the user had in the app, filled in with this video\'s choices. Locked: only the preview can be tried out.')}</p>
                  <PresetEditor key={`${d.id}-${snap.status}`} readOnly initial={{ settings: snap.settings }}
                    previewSrc={abs(snap.files.source_url) || ''} previewLogo={abs(snap.files.logo_url) || null} previewExtra={snap.extra} />
                </Section>
              )}
            </>
          ) : <p className="py-6 text-center text-sm text-ink-faint">{tr('Loading…')}</p>)}

          {view === 'details' && (<>

          {d.status === 'error' && (
            <Section title={tr('Error')}>
              <div className="rounded-2xl border border-red-500/30 bg-red-500/10 p-3">
                <pre className="whitespace-pre-wrap break-words font-mono text-xs text-rose-600 select-text">{d.error || tr('No message was saved.')}</pre>
                {d.failed_stage && <p className="mt-2 text-xs text-rose-600/80">{tr('It stopped at: {stage} ({p}%)', { stage: d.failed_stage.stage, p: d.failed_stage.progress })} · {fmtTime(d.failed_stage.at)}</p>}
              </div>
              {d.error_detail && (
                <details className="mt-2 rounded-2xl border border-violet-100 p-3">
                  <summary className="cursor-pointer text-xs text-ink-soft">{tr('Technical details (where in the code)')}</summary>
                  <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words font-mono text-[11px] text-ink-soft select-text">{d.error_detail}</pre>
                </details>
              )}
            </Section>
          )}

          <PhoneSide phone={d.phone} tr={tr} onOpenJob={onOpenJob} />

          <Section title={tr('Summary')}>
            <Rows list={[
              [tr('Status'), `${tr(d.status)} · ${d.status === 'running' ? `${d.progress}% · ` : ''}${trs(d.stage)}`],
              [tr('Started'), fmtTime(d.created_at)], [tr('Finished'), fmtTime(d.finished_at)],
              [tr('Took'), d.run_seconds == null ? '–' : `${Math.round(d.run_seconds)} s`],
              [tr('Credits charged'), `${d.charged_minutes} ${tr('allowance')} + ${d.bought_minutes} ${tr('bought')}`],
              [tr('Cost'), d.cost_thb == null ? '–' : `${d.cost_thb} THB${d.cost_complete ? '' : ' *'}`],
              ...Object.entries(d.usage || {}).filter(([m]) => m.startsWith('nara/')).map(([m, u]) => [
                tr('Voice on our CPU (Nara)'), `${m.slice(5)} · ${Number(u.chars || 0).toLocaleString('en-US')} ${tr('chars')} · ${Math.round(u.cpu_s || 0)} ${tr('CPU s')} · 0 THB`]),
              ...(d.voice_check ? [[tr('Voice check (heard back)'), `${d.voice_check.mean == null ? '–' : Math.round(d.voice_check.mean * 100) + '%'} · ${tr('{n} lines below {t}%', { n: (d.voice_check.low || []).length, t: Math.round((d.voice_check.threshold || 0) * 100) })}${(d.voice_check.low || []).length ? ` (${d.voice_check.low.slice(0, 12).map((i) => i + 1).join(', ')})` : ''}`]] : []),
              [tr('Source video still kept'), show(d.source_kept)], [tr('Logo uploaded'), show(d.has_logo)],
            ]} />
          </Section>

          <Section title={tr('What the user chose')}>
            <div className="space-y-3">
              {GROUPS.map(([g, keys]) => rows(keys).length > 0 && (
                <div key={g}><p className="mb-1 text-[11px] text-ink-faint">{tr(g)}</p><Rows list={rows(keys).map((k) => [tr(LABELS[k] || k), show(d.params[k])])} /></div>
              ))}
              {other.length > 0 && <div><p className="mb-1 text-[11px] text-ink-faint">{tr('Other')}</p><Rows list={other.map((k) => [k, show(d.params[k])])} /></div>}
              <details className="rounded-2xl border border-violet-100 p-3"><summary className="cursor-pointer text-xs text-ink-soft">{tr('Raw options (JSON)')}</summary>
                <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-all font-mono text-[11px] text-ink-soft select-text">{JSON.stringify(d.params, null, 2)}</pre></details>
            </div>
          </Section>

          <Section title={tr('Steps')}>
            {d.stages.length === 0 ? <p className="text-xs text-ink-faint">{tr('No step history was recorded for this video.')}</p> : (
              <ol className="divide-y divide-violet-100 rounded-2xl border border-violet-100 text-sm">
                {d.stages.map((s, i) => (
                  <li key={i} className="flex items-center justify-between gap-3 px-3 py-1.5">
                    <span className="min-w-0 break-words">{trs(s.stage)}</span>
                    <span className="flex-shrink-0 text-xs text-ink-faint">{s.progress}% · +{Math.max(0, Math.round((new Date(s.at).getTime() - t0) / 1000))} s</span>
                  </li>
                ))}
              </ol>
            )}
          </Section>

          <Section title={tr('Log (what the server printed for this video)')}>
            {!d.log?.length ? <p className="text-xs text-ink-faint">{tr('No log was recorded for this video (videos made before this feature have none).')}</p> : (
              <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-2xl border border-violet-100 bg-page p-3 font-mono text-[11px] leading-relaxed text-ink-soft select-text">{d.log.join('\n')}</pre>
            )}
            {d.status === 'running' && <p className="mt-1 text-xs text-ink-faint">{tr('Updates about every 8 seconds while the video is running.')}</p>}
          </Section>

          {d.result?.warnings?.length > 0 && (
            <Section title={tr('Warnings')}><ul className="list-disc space-y-1 pl-5 text-xs text-amber-700">{d.result.warnings.map((w, i) => <li key={i}>{trs(w)}</li>)}</ul></Section>
          )}
          </>)}
        </div>
      )}
    </Sheet>
  );
}

// What the user uploaded next to what we made, so the owner can judge the result. Files are kept for the keeping time (14 days), then gone.
// A player for one file. Fixed 9:16-ish height so a tall phone video and a wide one both fit; when the link fails (expired after an hour,
// file removed meanwhile) it says so instead of staying black.
function Player({ title, url, note, tr, children }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [url]);
  return (
    <div className="min-w-0 rounded-2xl border border-violet-100 p-2">
      <p className="mb-1 px-1 text-xs font-semibold text-ink-soft">{title}</p>
      {url && !failed ? <video className="h-[55vh] max-h-[520px] w-full rounded-xl bg-black object-contain" src={url} controls playsInline preload="metadata" onError={() => setFailed(true)} />
        : <p className="rounded-xl bg-page px-3 py-8 text-center text-xs text-ink-faint">{url ? tr('This file could not be played here. Close and open the video again, or use the button below.') : note}</p>}
      {children && <div className="mt-2 flex flex-wrap gap-2 px-1">{children}</div>}
    </div>
  );
}

function Files({ f, params, tr, abs }) {
  const link = (url, label) => url && (
    <a href={abs(url)} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 rounded-xl border border-violet-200 bg-white px-2.5 py-1 text-xs text-ink-soft"><Download size={12} />{label}</a>
  );
  const device = params?.device_render;
  return (
    <Section title={tr('Files')}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Player tr={tr} title={tr('Uploaded by the user')} url={abs(f.source_url)} note={tr('No longer on the server (keeping time over, or deleted by the user).')}>
          {link(f.source_url, tr('Open the upload'))}
          {f.logo_url && <a href={abs(f.logo_url)} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 rounded-xl border border-violet-200 bg-white px-2 py-1 text-xs text-ink-soft">
            <img src={abs(f.logo_url)} alt="" className="h-5 w-5 rounded object-contain" />{tr('Logo')}</a>}
        </Player>
        <Player tr={tr} title={tr('Result')} url={abs(f.video_url)}
          note={device && !f.video_url ? tr('Made on the user\'s device and not uploaded to the server.') : tr('No result video on the server (not finished, failed, or removed after the keeping time).')}>
          {link(f.download_url, tr('Download video'))}
          {link(f.subtitle_url, tr('Subtitles (.srt)'))}
          {!f.video_url && link(f.audio_url, tr('Sound track (device render)'))}
        </Player>
      </div>
    </Section>
  );
}
