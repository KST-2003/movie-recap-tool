// Helpers for the Capacitor shell (iPhone / Android app). On the normal website `isNative` is false and nothing here is used.
import { Capacitor, registerPlugin } from '@capacitor/core';
import { App as CapApp } from '@capacitor/app';
import { CapacitorUpdater } from '@capgo/capacitor-updater';
import { Directory, Filesystem } from '@capacitor/filesystem';
import { Share } from '@capacitor/share';
import { StatusBar, Style } from '@capacitor/status-bar';

export const isNative = Capacitor.isNativePlatform();

// A device id that survives clearing the app's web storage (free plan: 2 minutes per DEVICE, plans.py). Uses the Capacitor Device plugin
// (Android: ANDROID_ID, stays across reinstalls of the same signed app; iOS: identifierForVendor, resets only when every app of ours is
// removed) WHEN the native build has it; @capacitor/device is not in the current builds, so this returns null until a new native build
// adds it (npm i @capacitor/device && npm run cap:sync). The website keeps the random id in localStorage.
export async function nativeDeviceId() {
  if (!isNative || !Capacitor.isPluginAvailable('Device')) return null;
  try {
    const Device = registerPlugin('Device');
    const { identifier } = await Device.getId();
    const id = String(identifier || '').replace(/[^A-Za-z0-9_-]/g, '');
    return id.length >= 8 ? `n-${id}`.slice(0, 64) : null;
  } catch { return null; }
}

const CHUNK = 3 * 1024 * 1024;   // 3 MB per piece: a 100 MB video is never held as one huge base64 string

const toBase64 = (blob) => new Promise((resolve, reject) => {
  const r = new FileReader();
  r.onloadend = () => resolve(String(r.result).split(',')[1] || '');
  r.onerror = () => reject(r.error);
  r.readAsDataURL(blob);
});

// Streams a https: / blob: address into the app's cache folder in bounded pieces and returns { path, uri }. On any failure the partial file is removed.
// onProgress(received, total): bytes so far and the file size (0 when the server does not say it), so the button can show a percentage.
async function writeCacheFile(url, filename, onProgress) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Download failed (${response.status})`);
  const total = Number(response.headers?.get?.('content-length')) || 0;
  let received = 0;
  const report = () => { try { onProgress?.(received, total); } catch { /* the button may be gone */ } };
  report();
  const path = `recat_${Date.now()}_${filename}`;
  let first = true;
  let ok = false;
  let reader;
  try {
    const write = async (blob) => {
      const data = await toBase64(blob);
      if (first) await Filesystem.writeFile({ path, data, directory: Directory.Cache });
      else await Filesystem.appendFile({ path, data, directory: Directory.Cache });
      first = false;
    };
    if (response.body?.getReader) {
      reader = response.body.getReader();
      let parts = [], size = 0;
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        received += value.length; report();
        for (let offset = 0; offset < value.length;) {
          const take = Math.min(CHUNK - size, value.length - offset);
          parts.push(value.subarray(offset, offset + take)); size += take; offset += take;
          if (size === CHUNK) { await write(new Blob(parts)); parts = []; size = 0; }
        }
      }
      if (size) await write(new Blob(parts));
    } else {
      // Older WebViews may not expose streaming responses.
      const blob = await response.blob();
      received = blob.size; report();
      for (let off = 0; off < blob.size; off += CHUNK) await write(blob.slice(off, off + CHUNK));
    }
    if (first) await Filesystem.writeFile({ path, data: '', directory: Directory.Cache });
    const { uri } = await Filesystem.getUri({ path, directory: Directory.Cache });
    ok = true;
    return { path, uri };
  } finally {
    if (reader) { if (!ok) await reader.cancel().catch(() => {}); reader.releaseLock(); }
    if (!ok) Filesystem.deleteFile({ path, directory: Directory.Cache }).catch(() => {});
  }
}
const removeCacheFile = (path, delayMs = 0) => {
  const remove = () => { Filesystem.deleteFile({ path, directory: Directory.Cache }).catch(() => {}); };
  if (delayMs > 0) setTimeout(remove, delayMs); else remove();
};

// Saves a VIDEO straight into the phone's photo library (iPhone: Photos > Recents; Android: Gallery / Photos, album "Recat"), no share sheet.
// Returns true when saved. Returns false when the app build has no photo-library plugin yet (an older store build that got this web bundle by OTA)
// or the save failed / was refused: the caller then falls back to the share sheet (saveToDevice).
export async function saveVideoToPhotos(url, filename, onProgress) {
  if (!isNative || !Capacitor.isPluginAvailable?.('Media')) return false;
  const { Media } = await import('@capacitor-community/media');   // loaded only here: it registers a native plugin at import time
  const { path, uri } = await writeCacheFile(url, filename, onProgress);
  try {
    if (Capacitor.getPlatform() === 'android') {
      const { path: root } = await Media.getAlbumsPath();
      try { await Media.createAlbum({ name: 'Recat' }); } catch (e) { /* already exists */ }
      await Media.saveVideo({ path: uri, albumIdentifier: `${root}/Recat`, fileName: `Recat_${Date.now()}` });
    } else {
      await Media.saveVideo({ path: uri });   // iOS: add-only access to the photo library, asked once
    }
    return true;
  } catch (e) {
    console.warn('save to photos failed', e);
    return false;
  } finally {
    removeCacheFile(path, 15000);
  }
}

// Saves a video / subtitle file (a https: address or a blob: address) and opens the system share sheet,
// where the user taps "Save Video" / "Save to Files". WKWebView ignores <a download>, so the web way does not work there.
export async function saveToDevice(url, filename, title, onProgress) {
  const { path, uri } = await writeCacheFile(url, filename, onProgress);
  let shared = false;
  try {
    await Share.share({ title: title || filename, files: [uri], dialogTitle: title || filename });
    shared = true;
  } finally {
    removeCacheFile(path, shared ? 120000 : 0);   // the shared copy is only needed while the share sheet is open
  }
}

// ---- OTA (over-the-air) web updates: see backend/ota.py and frontend/scripts/publish-ota.mjs ----
// The plugin checks our server by itself (capacitor.config.json -> CapacitorUpdater.updateUrl) and downloads a new bundle; the app must say it started
// fine with notifyAppReady(), otherwise the plugin goes back to the previous bundle after appReadyTimeout.
//
// WHEN a new bundle starts (owner 2026-12-15: a video being uploaded "disappeared" after 10 s in another app): with autoUpdate
// "atBackground" the plugin installs a downloaded bundle the moment the app goes to the background, which RELOADS the page, so the
// chosen video and the progress screen were gone on return. The page now holds every update with a delay that never clears by
// itself, and installs a waiting bundle itself at start-up, before the user has done anything (otaStartupApply). capacitor.config.json
// is native (needs a store build to change), so this is done from the web code; builds whose plugin lacks getNextBundle keep the
// plugin's own behaviour.
export const OTA_HOLD = [{ kind: 'date', value: '2099-01-01T00:00:00Z' }];
const OTA_APPLIED_KEY = 'recat.otaApplied';

export async function otaStartupApply(updater, store = globalThis.localStorage, now = Date.now()) {
  const next = await updater.getNextBundle();   // throws on a plugin without it: the caller then leaves the plugin alone
  await updater.setMultiDelay({ delayConditions: OTA_HOLD });
  const cur = (await updater.current())?.bundle;
  if (!next?.id || next.id === cur?.id || next.id === 'builtin' || next.status === 'error' || next.status === 'downloading') return false;
  let last = null;
  try { last = JSON.parse(store?.getItem(OTA_APPLIED_KEY) || 'null'); } catch (e) { /* ignore */ }
  if (last?.id === next.id && now - last.at < 10 * 60 * 1000) return false;   // tried this one a moment ago: no reload loop
  try { store?.setItem(OTA_APPLIED_KEY, JSON.stringify({ id: next.id, at: now })); } catch (e) { /* ignore */ }
  await updater.set({ id: next.id });   // reloads the page into the new bundle (the user has not done anything yet)
  return true;
}

export async function initOta() {
  if (!isNative) return;
  try { await CapacitorUpdater.notifyAppReady(); } catch (e) { console.warn('OTA: notifyAppReady failed', e); }
  try { await otaStartupApply(CapacitorUpdater); } catch (e) { console.warn('OTA: start-up update check skipped', e); }
}

/** "1.1.0 (build 3) · bundle ota-20261117-1500" for the account box (support: which web bundle runs). null on the website. */
export async function nativeVersionLabel() {
  if (!isNative) return null;
  try {
    const [info, cur] = await Promise.all([CapApp.getInfo(), CapacitorUpdater.current()]);
    const bundle = cur?.bundle?.version;
    return `${info.version} (${info.build})${bundle && bundle !== 'builtin' ? ` · ${bundle}` : ''}`;
  } catch (e) { return null; }
}

/** The status bar is transparent (the page shows through), so only the TEXT colour matters: light text on the dark opening screen, dark text everywhere else. */
export async function statusBarOnDark(onDark) {
  if (!isNative) return;
  try { await StatusBar.setStyle({ style: onDark ? Style.Dark : Style.Light }); } catch (e) { /* older app build / Android without the plugin call: ignore */ }
}

/** Phone app: the page runs under the transparent status bar, so it must keep its own content clear of the clock / notch / home bar.
 *  Android keeps CSS references live because Capacitor can supply its insets after the page starts.
 *  On iOS, read the web view insets and fall back to the screen size when they are unavailable. */
export function initSafeArea() {
  if (!isNative) return;
  if (Capacitor.getPlatform() === 'android') {
    // Capacitor updates these variables when Android's system-bar insets arrive or change.
    // Until then, leave room for the status bar so controls do not start beneath it.
    document.documentElement.style.setProperty('--safe-top', 'max(env(safe-area-inset-top, 0px), var(--safe-area-inset-top, 32px))');
    document.documentElement.style.setProperty('--safe-bottom', 'max(env(safe-area-inset-bottom, 0px), var(--safe-area-inset-bottom, 0px))');
    return;
  }
  try {
    const probe = document.createElement('div');
    probe.style.cssText = 'position:fixed;visibility:hidden;pointer-events:none;padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)';
    document.body.appendChild(probe);
    const cs = getComputedStyle(probe);
    let top = parseFloat(cs.paddingTop) || 0, bottom = parseFloat(cs.paddingBottom) || 0;
    probe.remove();
    const ios = Capacitor.getPlatform() === 'ios', h = Math.max(screen.height, screen.width);
    if (ios && !top) top = h >= 852 ? 59 : h >= 812 ? 47 : 20;   // Dynamic Island / notch / old home-button iPhones
    if (ios && !bottom) bottom = h >= 812 ? 34 : 0;
    document.documentElement.style.setProperty('--safe-top', `${top}px`);
    document.documentElement.style.setProperty('--safe-bottom', `${bottom}px`);
  } catch (e) { /* keep the CSS env() values */ }
}

// ---------- background upload (owner, 2026-12-06) ----------
// The phone app sends the video with the native uploader (@capgo/capacitor-uploader: iOS background URLSession, Android upload service),
// so the upload keeps going when the app goes to the background or is closed. The plugin reports only the HTTP status, so the request carries
// a random X-Upload-Id and the app asks GET /api/uploads/<id> which job it became (backend/main.py). Builds without the plugin (older store
// builds that got this web bundle by OTA) keep the normal in-page upload: bgUploadAvailable() is false there.
const PENDING_KEY = 'recat_bg_upload';
export const bgUploadAvailable = () => isNative && !!Capacitor.isPluginAvailable?.('Uploader');
let uploaderPlugin = null;
const Uploader = new Proxy({}, { get: (_, k) => (uploaderPlugin ||= registerPlugin('Uploader'))[k] });   // created on first use
export const newUploadId = () => `up-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;

export function pendingBgUpload() {
  try {
    const p = JSON.parse(localStorage.getItem(PENDING_KEY) || 'null');
    return p && Date.now() - p.at < 2 * 86400 * 1000 ? p : null;
  } catch { return null; }
}
export function clearPendingBgUpload() { try { localStorage.removeItem(PENDING_KEY); } catch { /* ignore */ } }

// One listener for the whole app, started before any upload (a small upload can finish before a per-upload listener is attached, and the
// plugin re-delivers final events of uploads that ended while the app was closed when it starts). Final events wait in `finals`.
const finals = new Map();
const waiters = new Map();
const progressFns = new Map();
let listening = null;
export function initBgUploads() {
  if (!bgUploadAvailable() || listening) return listening;
  listening = Uploader.addListener('events', (ev) => {
    if (ev.name === 'uploading') { progressFns.get(ev.id)?.(ev.payload?.percent || 0); return; }
    if (ev.eventId) Promise.resolve(Uploader.acknowledgeEvent?.({ eventId: ev.eventId })).catch(() => {});
    const fin = { ok: ev.name === 'completed', status: ev.payload?.statusCode || 0, error: ev.payload?.error || '' };
    const w = waiters.get(ev.id);
    if (w) { waiters.delete(ev.id); progressFns.delete(ev.id); w(fin); } else finals.set(ev.id, fin);
  }).catch(() => null);
  return listening;
}

// Waits for the final event of one upload. Resolves { status } when the server answered 2xx, rejects otherwise ({ status } on the error).
export async function waitBgUpload(pluginId, onProgress) {
  await initBgUploads();
  const fin = finals.get(pluginId) || await new Promise((resolve) => { if (onProgress) progressFns.set(pluginId, onProgress); waiters.set(pluginId, resolve); });
  finals.delete(pluginId);
  if (fin.ok && fin.status >= 200 && fin.status < 300) return { status: fin.status };
  throw Object.assign(new Error(fin.error || 'Upload failed'), { status: fin.status });
}

// Starts the upload: the video (and logo) are copied into the app's cache folder first (the plugin needs a file path), then handed to the
// native uploader. Returns { uploadId, pluginId, files } and remembers it in localStorage, so a relaunched app can pick up the job.
export async function startBgUpload({ url, token, fields, files, onPrepare, remember = true, uploadId: given = null }) {
  const uploadId = given || newUploadId();
  const written = [];
  try {
    for (const f of files) {
      onPrepare?.(f.field);
      const blobUrl = URL.createObjectURL(f.blob);
      try { written.push({ ...(await writeCacheFile(blobUrl, f.name.replace(/[^\w.-]/g, '_'))), field: f.field, type: f.blob.type || 'application/octet-stream' }); }
      finally { URL.revokeObjectURL(blobUrl); }
    }
    const parameters = {};
    for (const [k, v] of Object.entries(fields)) parameters[k] = String(v);
    const { id } = await Uploader.startUpload({
      serverUrl: url, method: 'POST', uploadType: 'multipart', notificationTitle: 'Uploading your video',
      headers: { Authorization: `Bearer ${token}`, 'X-Upload-Id': uploadId },
      files: written.map((w) => ({ filePath: w.uri, fieldName: w.field, mimeType: w.type })),
      parameters, maxRetries: 2,
    });
    if (remember) { try { localStorage.setItem(PENDING_KEY, JSON.stringify({ uploadId, pluginId: id, at: Date.now(), paths: written.map((w) => w.path) })); } catch { /* ignore */ } }
    return { uploadId, pluginId: id, paths: written.map((w) => w.path) };
  } catch (e) {
    written.forEach((w) => removeCacheFile(w.path));
    throw e;
  }
}
export async function cancelBgUpload(pluginId) { try { await Uploader.removeUpload({ id: pluginId }); } catch { /* finished or unknown */ } }
export function removeBgUploadFiles(paths) { (paths || []).forEach((p) => removeCacheFile(p)); }

// Parts of a Pro Long video uploading in the background (long_video.py): their cache files are removed once each upload has ended,
// also after the app was closed and opened again (the plugin delivers the final event again).
const LONG_KEY = 'recat_long_parts';
export function rememberLongPart(entry) {
  try { const all = JSON.parse(localStorage.getItem(LONG_KEY) || '[]'); all.push({ ...entry, at: Date.now() }); localStorage.setItem(LONG_KEY, JSON.stringify(all)); } catch { /* ignore */ }
}
function forgetLongPart(pluginId) {
  try { const all = JSON.parse(localStorage.getItem(LONG_KEY) || '[]').filter((e) => e.pluginId !== pluginId); localStorage.setItem(LONG_KEY, JSON.stringify(all)); } catch { /* ignore */ }
}
export function cleanLongPartWhenDone(entry) {
  waitBgUpload(entry.pluginId).catch(() => null).finally(() => { removeBgUploadFiles(entry.paths); forgetLongPart(entry.pluginId); });
}
export function cleanLongParts() {
  let all = [];
  try { all = JSON.parse(localStorage.getItem(LONG_KEY) || '[]'); } catch { /* ignore */ }
  all.forEach((e) => {
    if (Date.now() - (e.at || 0) > 2 * 86400000) { removeBgUploadFiles(e.paths); forgetLongPart(e.pluginId); } else cleanLongPartWhenDone(e);
  });
}
