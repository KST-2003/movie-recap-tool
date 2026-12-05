// Push notifications in the phone app (backend/push.py). Plugin @capacitor-firebase/messaging (iPhone + Android through Firebase).
// After login the app asks once for permission (iPhone / Android 13+ show the system dialog), gets the phone's token and saves it on our
// server; on log out the token is removed so the next person on this phone does not get the previous user's notifications.
// App builds without the plugin (older store builds) and the website do nothing here.
import { Capacitor } from '@capacitor/core';
import axios from 'axios';

const KEY = 'push_token';
let started = false;

export const pushAvailable = () => Capacitor.isNativePlatform() && Capacitor.isPluginAvailable('FirebaseMessaging');

async function plugin() {
  return (await import('@capacitor-firebase/messaging')).FirebaseMessaging;
}

async function save(apiBase, token) {
  if (!token) return;
  localStorage.setItem(KEY, token);
  await axios.post(`${apiBase}/api/push/token`, { token, platform: Capacitor.getPlatform(), device_id: localStorage.getItem('device_id') || '' });
}

// Called when a logged-in account is shown. Never throws (push must never break the app).
export async function initPush(apiBase) {
  if (started || !pushAvailable()) return;
  started = true;
  try {
    const FM = await plugin();
    if (Capacitor.getPlatform() === 'android') {
      await FM.createChannel({ id: 'recat', name: 'Recat Studio', description: 'News and updates', importance: 4, visibility: 1 }).catch(() => {});
    }
    let { receive } = await FM.checkPermissions();
    if (receive === 'prompt' || receive === 'prompt-with-rationale') ({ receive } = await FM.requestPermissions());
    if (receive !== 'granted') return;
    await FM.addListener('tokenReceived', (e) => { save(apiBase, e?.token).catch(() => {}); });
    const { token } = await FM.getToken();
    await save(apiBase, token);
  } catch (e) {
    console.warn('[push] not available:', e?.message || e);
  }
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
