import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { useI18n } from './i18n.jsx';
import CostsCard from './CostsCard.jsx';
import PricingCard from './PricingCard.jsx';
import { errText, Card, btnPrimary, btnGhost, field, Toggle, useApi, ErrorBox, Loading } from './ui.jsx';

const gb = (b) => (b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.round((b || 0) / 1e6)} MB`);

export default function SettingsPage() {
  const { tr, trs } = useI18n();
  const { data, error, reload } = useApi('/api/admin/settings');
  const [cap, setCap] = useState('');
  const [bal, setBal] = useState('');
  const [cost, setCost] = useState('');
  const [costStd, setCostStd] = useState('');
  const [floor, setFloor] = useState('');
  const [keepR, setKeepR] = useState('');
  const [keepS, setKeepS] = useState('');
  const [crf, setCrf] = useState('23');
  const [keyReq, setKeyReq] = useState('');
  const [actCr, setActCr] = useState('');
  const [thumbCr, setThumbCr] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [confirm, setConfirm] = useState(false);
  useEffect(() => {
    if (data) { setCap(String(data.global_daily_minutes)); setBal(data.budget_thb == null ? '' : String(data.budget_thb)); setCost(String(data.cost_per_minute_thb)); setCostStd(String(data.cost_per_minute_standard_thb)); setFloor(String(data.min_free_minutes)); }
  }, [data]);
  useEffect(() => { if (data) { setKeepR(String(data.keep_result_days)); setKeepS(String(data.keep_source_days)); setCrf(String(data.video_crf)); setKeyReq(String(data.user_key_daily_requests ?? 500)); setActCr(String(data.free_activation_credits ?? 0)); setThumbCr(String(data.thumbnail_credits ?? 25)); } }, [data]);
  if (!data) return error ? <ErrorBox error={error} onRetry={reload} /> : <Loading />;

  const save = async (patch, ok) => {
    setBusy(true); setMsg('');
    try { await axios.put('/api/admin/settings', patch); await reload(); setMsg(ok); } catch (e) { setMsg(trs(errText(e))); } finally { setBusy(false); setConfirm(false); }
  };
  const rows = [
    [tr('Sign-ups open'), data.allow_signup ? tr('yes') : tr('no')], [tr('Default daily minutes'), data.default_daily_minutes],
    [tr('Longest video'), tr('{n} min', { n: data.max_video_minutes })], [tr('Largest upload'), `${data.max_upload_mb} MB`],
    [tr('Active videos per user'), data.max_active_jobs_per_user], [tr('Queue'), data.queue_mode],
  ];
  return (
    <div className="space-y-4">
      <Card title={tr('Maintenance mode')}>
        <div className="flex items-center justify-between gap-3">
          <p className="text-sm text-ink-soft">{tr('When on, new videos and re-renders are refused with a "try again later" message. Running videos finish.')}</p>
          <Toggle checked={data.maintenance} disabled={busy} onChange={(v) => (v ? setConfirm(true) : save({ maintenance: false }, tr('Maintenance mode is off.')))} />
        </div>
        {confirm && (
          <div className="mt-3 flex flex-wrap items-center gap-2 rounded-2xl bg-amber-500/10 p-3 text-sm text-amber-700">
            <span className="flex-1">{tr('Stop accepting new videos for everyone?')}</span>
            <button className={btnGhost} onClick={() => setConfirm(false)}>{tr('Cancel')}</button>
            <button className={btnPrimary} disabled={busy} onClick={() => save({ maintenance: true }, tr('Maintenance mode is on.'))}>{tr('Turn on')}</button>
          </div>
        )}
      </Card>
      <Card title={tr('Pause uploads only')}>
        <div className="flex items-center justify-between gap-3">
          <p className="text-sm text-ink-soft">{tr('Lighter than maintenance mode: the app stays open (Library, editor, Profile...), users only see an "Under Maintenance. Please try again later." notice and cannot start new videos, thumbnails or voice clones until you turn it off. Running videos finish.')}</p>
          <Toggle checked={!!data.upload_pause} disabled={busy || data.maintenance} onChange={(v) => save({ upload_pause: v }, v ? tr('Uploads are paused.') : tr('Uploads are open again.'))} />
        </div>
        {data.maintenance && <p className="mt-2 text-xs text-ink-faint">{tr('Maintenance mode is on, so uploads are stopped anyway.')}</p>}
      </Card>
      <Card title={tr('Global daily ceiling (minutes of video, all users)')}>
        <p className="mb-3 text-sm text-ink-soft">{tr("Protects the API bill: once today's total reaches this, new videos are refused. 0 = unlimited.")}</p>
        <div className="flex gap-2">
          <input className={field} type="number" min="0" value={cap} onChange={(e) => setCap(e.target.value)} />
          <button className={btnPrimary} disabled={busy || cap === '' || Number(cap) === data.global_daily_minutes} onClick={() => save({ global_daily_minutes: Number(cap) }, tr('Ceiling saved.'))}>{tr('Save')}</button>
        </div>
      </Card>
      <Card title={tr('Budget gate (what is left in the Google billing account)')}>
        <p className="mb-3 text-sm text-ink-soft">{tr('Type what is left in your Google billing account. Every video uses its minutes x the cost per minute from this number. A video is only accepted while the budget covers it AND at least the "keep free" minutes stay free; otherwise users see "server busy" and you get an alert. Type the balance again whenever you top up or check billing: it is an estimate.')}</p>
        <div className="flex items-center justify-between rounded-2xl bg-violet-50/60 px-3 py-2 text-sm">
          <span>{tr('Budget gate on')}</span>
          <Toggle checked={!!data.budget_enabled} disabled={busy || data.budget_thb == null} onChange={(v) => save({ budget_enabled: v }, v ? tr('Budget gate is on.') : tr('Budget gate is off.'))} />
        </div>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="block text-xs text-ink-soft">{tr('Balance left (THB)')}<input className={`${field} mt-1`} type="number" min="0" value={bal} onChange={(e) => setBal(e.target.value)} /></label>
          <label className="block text-xs text-ink-soft">{tr('Cost per video minute (THB)')}<input className={`${field} mt-1`} type="number" min="0.01" step="0.01" value={cost} onChange={(e) => setCost(e.target.value)} /></label>
          <label className="block text-xs text-ink-soft">{tr('Cost per video minute, Standard voice (THB)')}<input className={`${field} mt-1`} type="number" min="0.01" step="0.01" value={costStd} onChange={(e) => setCostStd(e.target.value)} /></label>
          <label className="block text-xs text-ink-soft">{tr('Keep free (video minutes)')}<input className={`${field} mt-1`} type="number" min="0" value={floor} onChange={(e) => setFloor(e.target.value)} /></label>
        </div>
        <div className="mt-3 flex justify-end">
          <button className={btnPrimary} disabled={busy || bal === '' || cost === '' || floor === ''}
            onClick={() => save({ budget_thb: Number(bal), budget_enabled: true, cost_per_minute_thb: Number(cost), cost_per_minute_standard_thb: Number(costStd || cost), min_free_minutes: Number(floor) }, tr('Budget saved and turned on.'))}>{tr('Save budget')}</button>
        </div>
      </Card>
      <PricingCard settings={data} onSaved={reload} />
      <Card title={tr('Video quality')}>
        <p className="mb-3 text-sm text-ink-soft">{tr('How sharp the finished video is. Sharper = bigger files and slower renders. It applies to videos made from now on (the picture size is the same as the upload, up to 1080p).')}</p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="block flex-1 text-xs text-ink-soft">{tr('Picture quality')}
            <select className={`${field} mt-1`} value={crf} onChange={(e) => setCrf(e.target.value)}>
              {[['18', 'Best (largest files, slowest)'], ['20', 'Sharper'], ['23', 'Standard (default)'], ['26', 'Smaller files, faster'], ['28', 'Smallest, softer']].map(([v, l]) => <option key={v} value={v}>{tr(l)}</option>)}
              {!['18', '20', '23', '26', '28'].includes(crf) && <option value={crf}>{crf}</option>}
            </select>
          </label>
          <button className={btnPrimary} disabled={busy} onClick={() => save({ video_crf: Number(crf) }, tr('Video quality saved. New videos use it.'))}>{tr('Save')}</button>
        </div>
      </Card>
      <Card title={tr('Free plan')}>
        <p className="mb-3 text-sm text-ink-soft">{tr("You activate a Free account for one month after each 500 THB monthly payment: it then uses its own Gemini API key, Hla Hla, Nwe Nwe, Zayar, Kaung and subtitles only use no credits and have no daily limit, everything else (other voices, thumbnails) uses credits, and the activation credits below are added to try them (they expire with the month). When the month ends the key is removed. Without activation it can only use bought credits, at the normal rates.")}</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block text-xs text-ink-soft">{tr('Key requests a day (at most)')}<input className={`${field} mt-1`} type="number" min="1" step="1" value={keyReq} onChange={(e) => setKeyReq(e.target.value)} /></label>
          <label className="block text-xs text-ink-soft">{tr('Credits given at activation')}<input className={`${field} mt-1`} type="number" min="0" step="1" value={actCr} onChange={(e) => setActCr(e.target.value)} /></label>
        </div>
        <p className="mt-2 text-xs text-ink-faint">{tr('A 1-minute video uses about 7 key requests, a 10-minute one about 50. When Google names a smaller daily limit for a key, that key uses the smaller number.')}</p>
        <div className="mt-3 flex justify-end">
          <button className={btnPrimary} disabled={busy || keyReq === '' || actCr === '' || Number(keyReq) < 1 || Number(actCr) < 0}
            onClick={() => save({ user_key_daily_requests: Math.round(Number(keyReq)), free_activation_credits: Number(actCr) }, tr('Free plan saved.'))}>{tr('Save')}</button>
        </div>
      </Card>
      <Card title={tr('Thumbnail Maker')}>
        <p className="mb-3 text-sm text-ink-soft">{tr('Credits one request costs (3 thumbnails). Our cost is about 15 THB a request with Nano Banana Pro.')}</p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="block text-xs text-ink-soft">{tr('Credits per request')}<input className={`${field} mt-1`} type="number" min="0" step="1" value={thumbCr} onChange={(e) => setThumbCr(e.target.value)} /></label>
          <button className={btnPrimary} disabled={busy || thumbCr === '' || Number(thumbCr) < 0} onClick={() => save({ thumbnail_credits: Number(thumbCr) }, tr('Saved.'))}>{tr('Save')}</button>
        </div>
      </Card>
      <Card title={tr('Keeping videos')}>
        <p className="mb-3 text-sm text-ink-soft">{tr('Users see their list of videos for ever (it is tiny). The video files are what costs storage, so they are deleted after these days. The source video and voice clips are needed for editing, so a video can only be edited while its source is kept.')}</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block text-xs text-ink-soft">{tr('Keep finished videos (days)')}<input className={`${field} mt-1`} type="number" min="1" value={keepR} onChange={(e) => setKeepR(e.target.value)} /></label>
          <label className="block text-xs text-ink-soft">{tr('Keep source videos + voice clips (days)')}<input className={`${field} mt-1`} type="number" min="1" value={keepS} onChange={(e) => setKeepS(e.target.value)} /></label>
        </div>
        {data.storage && (
          <p className="mt-3 text-xs text-ink-soft">{tr('On this server now')}: {gb(data.storage.total)} · {tr('videos')} {gb(data.storage.results)} · {tr('sources')} {gb(data.storage.sources)} · {tr('voice clips')} {gb(data.storage.clips)} · {tr('other')} {gb(data.storage.other)}</p>
        )}
        <div className="mt-3 flex justify-end">
          <button className={btnPrimary} disabled={busy || keepR === '' || keepS === '' || Number(keepR) < 1 || Number(keepS) < 1}
            onClick={() => save({ keep_result_days: Number(keepR), keep_source_days: Number(keepS) }, tr('Keeping time saved. Old files are removed within the hour.'))}>{tr('Save')}</button>
        </div>
      </Card>
      <CostsCard onSaved={reload} />
      {msg && <p className="text-sm text-ink-soft">{msg}</p>}
      <Card title={tr('Server limits (edit backend/.env, then restart)')}>
        <dl className="divide-y divide-violet-100 text-sm">
          {rows.map(([k, v]) => <div key={k} className="flex justify-between gap-3 py-2"><dt className="text-ink-soft">{k}</dt><dd className="text-right">{String(v)}</dd></div>)}
        </dl>
      </Card>
    </div>
  );
}
