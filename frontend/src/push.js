// Push notifications in the phone app (backend/push.py). Plugin @capacitor-firebase/messaging (iPhone + Android through Firebase).
// After login the app asks once for permission (iPhone / Android 13+ show the system dialog), gets the phone's token and saves it on our
// server; on log out the token is removed so the next person on this phone does not get the previous user's notifications.
// App builds without the plugin (older store builds) and the website do nothing here.
import { Capacitor } from '@capacitor/core';
import axios from 'axios';

const KEY = 'push_token';
let started = false;
let listening = false;

export const pushAvailable = () => Capacitor.isNativePlatform() && Capacitor.isPluginAvailable('FirebaseMessaging');

const within = (p, step, ms = 20000) => Promise.race([p, new Promise((_, no) => setTimeout(() => no(new Error(`no answer after ${ms / 1000} s`)), ms))]);

// Returns the MODULE, not the plugin: a Capacitor plugin object answers every property as a native method, including "then", so
// returning it from an async function (or awaiting it) makes JavaScript wait for a native call that never answers (push hung at "load").
async function pluginModule() {
  return import('@capacitor-firebase/messaging');
}

async function save(apiBase, token) {
  if (!token) return;
  localStorage.setItem(KEY, token);
  await axios.post(`${apiBase}/api/push/token`, { token, platform: Capacitor.getPlatform(), device_id: localStorage.getItem('device_id') || '', lang: localStorage.getItem('lang') === 'my' ? 'my' : 'en' });
}

// Called when a logged-in account is shown, and by the Profile "Turn on notifications" button (force = ask again, report errors).
// Returns { state: 'on' | 'denied' | 'unsupported' | 'error', error?, step? }. Never throws (push must never break the app).
export async function initPush(apiBase, { force = false, onStep } = {}) {
  if (!pushAvailable()) return { state: 'unsupported' };
  if (started && !force) return { state: 'started' };
  started = true;
  let step = 'load';
  const at = (x) => { step = x; onStep?.(x); };
  try {
    at('load');
    const FM = (await within(pluginModule(), step, 15000)).FirebaseMessaging;
    if (Capacitor.getPlatform() === 'android') {
      at('channel');
      await FM.createChannel({ id: 'recat', name: 'Recat Studio', description: 'News and updates', importance: 4, visibility: 1 }).catch(() => {});
    }
    at('check permission');
    let { receive } = await within(FM.checkPermissions(), step, 15000);
    if (receive === 'prompt' || receive === 'prompt-with-rationale') { at('ask permission'); ({ receive } = await within(FM.requestPermissions(), step, 45000)); }
    if (receive !== 'granted') return { state: 'denied' };
    at('listen');
    if (!listening) {
      listening = true;
      await within(FM.addListener('tokenReceived', (e) => { save(apiBase, e?.token).catch(() => {}); }), step, 15000);
      // a tapped notification opens its page (gift / news -> Notifications), App.jsx listens for "recat-open"
      await within(FM.addListener('notificationActionPerformed', (e) => {
        const d = e?.notification?.data || {};
        if (d.open) window.dispatchEvent(new CustomEvent('recat-open', { detail: d }));
      }), step, 15000).catch(() => {});
    }
    at('get token');
    const { token } = await within(FM.getToken(), step, 30000);
    if (!token) return { state: 'error', step, error: 'No token from the phone' };
    at('save on server');
    await within(save(apiBase, token), step, 20000);
    return { state: 'on' };
  } catch (e) {
    console.warn('[push] not available:', e?.message || e);
    return { state: 'error', step, error: String(e?.message || e?.errorMessage || e).slice(0, 300) };
  }
}

// What the phone says right now (Profile card), without asking.
export async function pushPermission() {
  if (!pushAvailable()) return 'unsupported';
  try { const FM = (await pluginModule()).FirebaseMessaging; return (await within(FM.checkPermissions(), 'check', 10000)).receive; } catch { return 'error'; }
}

// Called just before log out (while the login token still works).
export async function dropPush(apiBase, authToken) {
  const token = localStorage.getItem(KEY);
  started = false;
  if (!token) return;
  localStorage.removeItem(KEY);
  try {
    await axios.delete(`${apiBase}/api/push/token`, { data: { token }, headers: authToken ? { Authorization: `Bearer ${authToken}` } : {} });
  } catch { /* the server also drops dead tokens when sending */ }
}
