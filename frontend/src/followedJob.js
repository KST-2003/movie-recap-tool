// The job the page is following, kept in localStorage so a page reload (an OTA update, iOS freeing the page's memory while the
// user is in another app) can follow it again instead of showing an empty form (owner 2026-12-15).
const KEY = 'recat.followingJob';
export const RESUME_WITHIN_MS = 3 * 60 * 60 * 1000;   // older than this: the Library shows it, no resume

export function rememberFollowedJob(id, store = globalThis.localStorage, now = Date.now()) {
  try { store?.setItem(KEY, JSON.stringify({ id, at: now })); } catch (e) { /* private mode / full: ignore */ }
}

export function forgetFollowedJob(id, store = globalThis.localStorage) {
  try {
    const cur = JSON.parse(store?.getItem(KEY) || 'null');
    if (!cur || cur.id === id) store?.removeItem(KEY);   // a newer job (a fallback copy) keeps its own entry
  } catch (e) { try { store?.removeItem(KEY); } catch (e2) { /* ignore */ } }
}

export function followedJobToResume(store = globalThis.localStorage, now = Date.now()) {
  try {
    const cur = JSON.parse(store?.getItem(KEY) || 'null');
    if (cur?.id && typeof cur.id === 'string' && now - cur.at < RESUME_WITHIN_MS) return cur.id;
    if (cur) store?.removeItem(KEY);
  } catch (e) { /* ignore */ }
  return null;
}
