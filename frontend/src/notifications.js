// Notifications page + browser push (owner, 2026-12-12; backend inbox.py + push.py).
// - unreadCount / list / markRead / claim: the user's Notifications page (admin messages, credit gifts).
// - Browser push (the website, not the phone app): the server says if it is set up (/api/push/web-config: Firebase web config + VAPID
//   key in its .env). The user turns it on with a button (browsers refuse a permission popup nobody asked for); our service worker
//   public/recat-push-sw.js shows the notifications and opens the right page when one is tapped. The token is saved like a phone's
//   (platform "web") under the same localStorage key, so log out (push.js dropPush) removes it too.
// - Taps: a phone push (push.js), the service worker and a ?open= link all end in a window event "recat-open" that App.jsx handles.
import axios from 'axios';
import { isNative } from './native.js';

const KEY = 'push_token';
const SW_URL = '/recat-push-sw.js';

export const unreadCount = (apiBase) => axios.get(`${apiBase}/api/notifications/unread`).then((r) => r.data.count || 0);
export const listNotifications = (apiBase) => axios.get(`${apiBase}/api/notifications`).then((r) => r.data);
export const markAllRead = (apiBase) => axios.post(`${apiBase}/api/notifications/read`, {}).then((r) => r.data.unread || 0);
export const claimGift = (apiBase, id) => axios.post(`${apiBase}/api/notifications/${id}/claim`).then((r) => r.data);

// ----- what to open after a tap -----
export function emitOpen(data) {
  if (!data || !data.open) return;
  window.dispatchEvent(new CustomEvent('recat-open', { detail: data }));
}

// A link like /?open=notifications or /?open=job&job=ID (the service worker opens one when no Recat tab is open). -> the request, or null.
export function takeOpenFromUrl() {
  try {
    const u = new URL(window.location.href);
    const open = u.searchParams.get('open');
    if (!open) return null;
    const out = { open, job_id: u.searchParams.get('job') || undefined };
    u.searchParams.delete('open'); u.searchParams.delete('job');
    window.history.replaceState(window.history.state, '', u.pathname + (u.search || '') + u.hash);
    return out;
  } catch { return null; }
}

// The service worker tells an open tab what was tapped.
export function listenServiceWorker() {
  if (isNative || typeof navigator === 'undefined' || !navigator.serviceWorker) return () => {};
  const on = (e) => { if (e.data?.type === 'recat-open') emitOpen(e.data); };
  navigator.serviceWorker.addEventListener('message', on);
  return () => navigator.serviceWorker.removeEventListener('message', on);
}

// ----- browser push -----
export const webPushSupported = () => !isNative && typeof window !== 'undefined' && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;

let cfgPromise = null;
export function webPushConfig(apiBase) {
  if (!webPushSupported()) return Promise.resolve(null);
  if (!cfgPromise) cfgPromise = axios.get(`${apiBase}/api/push/web-config`).then((r) => (r.data?.enabled ? r.data : null)).catch(() => { cfgPromise = null; return null; });
  return cfgPromise;
}

// 'unsupported' (old browser, iPhone Safari outside the Home Screen, or not set up on the server) | 'default' (not asked) | 'granted' | 'denied'
export async function webPushState(apiBase) {
  if (!(await webPushConfig(apiBase))) return 'unsupported';
  return Notification.permission;
}

async function token(apiBase, cfg) {
  const reg = await navigator.serviceWorker.register(SW_URL, { scope: '/' });
  await navigator.serviceWorker.ready;
  const { initializeApp, getApps } = await import('firebase/app');
  const { getMessaging, getToken } = await import('firebase/messaging');
  const app = getApps().find((a) => a.name === 'recat-web') || initializeApp(cfg.config, 'recat-web');
  return getToken(getMessaging(app), { vapidKey: cfg.vapid_key, serviceWorkerRegistration: reg });
}

async function save(apiBase, tok, lang) {
  localStorage.setItem(KEY, tok);
  await axios.post(`${apiBase}/api/push/token`, { token: tok, platform: 'web', lang: lang === 'my' ? 'my' : 'en', device_id: localStorage.getItem('device_id') || '' });
}

// The "Turn on notifications" button (must be a tap). -> { state: 'on' | 'denied' | 'unsupported' | 'error', error? }
export async function enableWebPush(apiBase, lang) {
  const cfg = await webPushConfig(apiBase);
  if (!cfg) return { state: 'unsupported' };
  try {
    const perm = Notification.permission === 'granted' ? 'granted' : await Notification.requestPermission();
    if (perm !== 'granted') return { state: perm === 'denied' ? 'denied' : 'default' };
    const tok = await token(apiBase, cfg);
    if (!tok) return { state: 'error', error: 'No token from the browser' };
    await save(apiBase, tok, lang);
    return { state: 'on' };
  } catch (e) {
    console.warn('[web push]', e?.message || e);
    return { state: 'error', error: String(e?.message || e).slice(0, 200) };
  }
}

// After login: a browser that already allowed us gets its token saved again for this user (quietly; never asks).
export async function refreshWebPush(apiBase, lang) {
  try {
    const cfg = await webPushConfig(apiBase);
    if (!cfg || Notification.permission !== 'granted') return false;
    const tok = await token(apiBase, cfg);
    if (tok) await save(apiBase, tok, lang);
    return !!tok;
  } catch { return false; }
}
