// Live progress of the video being made, outside the app (owner, 2026-12-06/07).
// iPhone: Live Activity = lock screen + Dynamic Island card. Native: ios/App/App/LiveActivity (plugin "RecatLiveActivity") + ios/App/RecatLiveActivity.
// Android: an ongoing progress notification (Android 16: a promoted "Live Update" with a status-bar chip), same plugin name, native code in
// android/app/src/main/java/co/bronicon/recat/live/; the server moves it with Firebase data messages to the app's push token.
// The app starts the card when the upload starts and moves it while it is open; the server (backend/live_activity.py) pushes the same state
// through Apple while the app is in the background or closed, using the push token the plugin reports. Every call here fails soft: app builds
// without the plugin (older store builds that got this bundle by OTA), Android and the website do nothing.
import { Capacitor, registerPlugin } from '@capacitor/core';
import axios from 'axios';

const PLATFORM = Capacitor.getPlatform?.() || 'web';
const native = () => !!Capacitor.isNativePlatform?.();
let laPlugin;   // made on first use (importing this module must not touch native code)
const LAP = () => (laPlugin === undefined ? (laPlugin = (PLATFORM === 'ios' || PLATFORM === 'android') && native() ? registerPlugin('RecatLiveActivity') : null) : laPlugin);
export const laAndroid = () => PLATFORM === 'android' && native();
let apiBase = '';
let current = null;          // { activityId, uploadId, jobId }
let available = null;        // null = not asked yet
let listening = false;
let lastSent = { at: 0, key: '' };
let pendingTimer = null;

async function isAvailable() {
  if (!LAP()) return false;
  if (available !== null) return available;
  try { available = !!(await LAP().isAvailable()).available; } catch { available = false; }   // UNIMPLEMENTED on builds without the plugin
  return available;
}

const register = (body) => axios.post(`${apiBase}/api/live-activity`, body).catch(() => {});
// Android: the server reaches the notification through the app's Firebase token (push.js keeps it), not through a per-card token
const androidToken = () => (laAndroid() ? localStorage.getItem('push_token') || '' : '');

// The push token can come later than start() and can change: every one goes to the server with what the card follows.
async function listen() {
  if (listening) return;
  listening = true;
  try {
    await LAP().addListener('pushToken', ({ activityId, token, env }) => {
      if (!token) return;
      const follows = current?.activityId === activityId ? current : {};
      register({ activity_id: activityId, token, env, lang: lang(), upload_id: follows.uploadId || null, job_id: follows.jobId || null });
    });
  } catch { listening = false; }
}

const lang = () => (localStorage.getItem('lang') === 'my' ? 'my' : 'en');
const short = (name) => {
  const base = String(name || '').replace(/\.[a-z0-9]{2,4}$/i, '').trim();
  return (base.length > 34 ? `${base.slice(0, 33)}…` : base) || (lang() === 'my' ? 'သင့်ဗီဒီယို' : 'Your video');
};

// Called once when a logged-in account is shown: finds a card that is still on the lock screen (app was closed while a video was made).
export async function initLiveActivity(base) {
  apiBase = base;
  if (!(await isAvailable())) return;
  await listen();
  try {
    const c = await LAP().current();
    if (c?.activityId && !current) current = { activityId: c.activityId };
  } catch { /* ignore */ }
}

// A video starts. uploadId = the X-Upload-Id of a background upload (the server links it to the job when it arrives); jobId = an editor
// re-render (the job already exists); longId = a Pro Long video (one card for the whole film).
export async function laStart({ title, kind = 'recap', uploadId = null, jobId = null, longId = null }) {
  if (!(await isAvailable())) return null;
  await listen();
  try {
    const t = short(title);
    const state = jobId ? { phase: 'queued', progress: 0.02, step: 'queue' } : { phase: 'uploading', progress: 0.01, step: 'upload' };
    const r = await LAP().start({ title: t, lang: lang(), kind, state });
    if (!r?.started) return null;
    current = { activityId: r.activityId, uploadId, jobId, longId };
    lastSent = { at: Date.now(), key: '' };
    const token = androidToken();
    register({ activity_id: r.activityId, env: token ? 'fcm' : r.env, token: token || undefined, lang: lang(), title: t, kind,
      upload_id: uploadId, job_id: jobId, long_id: longId });
    return r.activityId;
  } catch { return null; }
}

// The upload became a job (in-page uploads learn the id here; background uploads are linked by the server too).
export function laFollowJob(jobId) {
  if (!current || !jobId || current.jobId === jobId || current.longId) return;
  current.jobId = jobId;
  register({ activity_id: current.activityId, job_id: jobId, upload_id: current.uploadId || null, lang: lang() });
}

// Local update while the app is open (cheap, but iOS asks to keep them reasonable: at most one every 1.5 s, same state skipped).
export function laUpdate(state) {
  if (!current || !LAP()) return;
  const s = { ...state, progress: Math.max(0, Math.min(1, state.progress || 0)) };
  const key = JSON.stringify({ ...s, progress: Math.round(s.progress * 100), etaEnd: s.etaEnd ? Math.round(s.etaEnd / 15) : null });
  if (key === lastSent.key) return;
  const send = () => {
    pendingTimer = null;
    lastSent = { at: Date.now(), key };
    LAP().update({ activityId: current?.activityId, state: s }).catch(() => {});
  };
  clearTimeout(pendingTimer);
  const wait = 1500 - (Date.now() - lastSent.at);
  if (wait <= 0) send(); else pendingTimer = setTimeout(send, wait);
}

// The video ended in the app: done (stays a while), failed, or cancelled (goes at once).
export async function laEnd(phase = 'done') {
  if (!current || !LAP()) return;
  const { activityId } = current;
  current = null;
  clearTimeout(pendingTimer);
  const state = phase === 'done' ? { phase: 'done', progress: 1, step: 'done' } : { phase, progress: 0, step: 'failed' };
  const dismissAfter = phase === 'done' ? 15 * 60 : phase === 'failed' ? 10 * 60 : 0;
  try { await LAP().end({ activityId, state, dismissAfter }); } catch { /* ignore */ }
  axios.post(`${apiBase}/api/live-activity/end`, { activity_id: activityId }).catch(() => {});
}

export const laActive = () => !!current;

// The app's progress (App.jsx) -> card state. Same steps as the server (backend/live_activity.py _step).
export function stateFromProgress({ uploadPct = null, pct = 0, device = false, deviceJob = false, queued = false, queuePos = null, etaSeconds = null, long = null }) {
  if (long) {   // Pro Long video: one bar over all parts (App.jsx runLongVideo sets progress.long)
    const base = { parts: long.parts, part: Math.max(1, Math.min(long.parts, long.part || 1)) };
    if (long.uploading) return { phase: 'uploading', progress: Math.max(0.01, Math.min(0.2, pct / 100)), step: 'upload', ...base };
    return { phase: 'working', progress: Math.max(0.03, Math.min(0.99, pct / 100)), step: long.joining ? 'join' : 'parts', ...base };
  }
  if (uploadPct !== null && uploadPct < 100) return { phase: 'uploading', progress: Math.max(0.01, uploadPct / 100), step: 'upload' };
  if (queued) return { phase: 'queued', progress: 0.02, step: 'queue', ...(queuePos ? { queuePos } : {}) };
  const share = deviceJob ? 0.7 : 1;
  const r3 = (x) => Math.round(x * 1000) / 1000;
  if (device) return { phase: 'working', progress: r3(0.7 + (pct / 100) * 0.3), step: 'device' };
  const step = pct < 10 ? 'detect' : pct < 35 ? 'translate' : pct < 62 ? 'voice' : pct < 75 ? 'fit' : deviceJob ? 'sound' : 'render';
  const s = { phase: 'working', progress: r3(Math.max(0.03, (pct / 100) * share)), step };
  if (Number.isFinite(etaSeconds) && etaSeconds > 5) s.etaEnd = Math.round(Date.now() / 1000 + etaSeconds);
  return s;
}
