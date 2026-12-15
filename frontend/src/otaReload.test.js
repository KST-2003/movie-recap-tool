// @vitest-environment jsdom
// Owner 2026-12-15: a video being uploaded "disappeared" after 10 s in another app. The OTA plugin installed a downloaded bundle
// when the app went to the background, which reloaded the page. Updates are now held and installed at start-up only, and the
// followed job is picked up again after any reload.
import { describe, expect, it, vi } from 'vitest';

vi.mock('@capacitor/core', () => ({ Capacitor: { isNativePlatform: () => true, getPlatform: () => 'ios' } }));
vi.mock('@capacitor/app', () => ({ App: {} }));
vi.mock('@capgo/capacitor-updater', () => ({ CapacitorUpdater: {} }));
vi.mock('@capacitor/filesystem', () => ({ Directory: {}, Filesystem: {} }));
vi.mock('@capacitor/share', () => ({ Share: {} }));
vi.mock('@capacitor/status-bar', () => ({ StatusBar: {}, Style: {} }));

import { OTA_HOLD, otaStartupApply } from './native.js';
import { followedJobToResume, forgetFollowedJob, rememberFollowedJob, RESUME_WITHIN_MS } from './followedJob.js';

const memStore = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) }; };
const fakeUpdater = (next, current = { id: 'old' }) => ({
  getNextBundle: vi.fn(async () => next), setMultiDelay: vi.fn(async () => {}), current: vi.fn(async () => ({ bundle: current })), set: vi.fn(async () => {}),
});

describe('OTA updates never install while the app is in the background', () => {
  it('always holds the plugin\'s own background install', async () => {
    const u = fakeUpdater(null);
    expect(await otaStartupApply(u, memStore())).toBe(false);
    expect(u.setMultiDelay).toHaveBeenCalledWith({ delayConditions: OTA_HOLD });
    expect(u.set).not.toHaveBeenCalled();
  });
  it('installs a waiting bundle at start-up', async () => {
    const u = fakeUpdater({ id: 'b2', status: 'pending' });
    expect(await otaStartupApply(u, memStore())).toBe(true);
    expect(u.set).toHaveBeenCalledWith({ id: 'b2' });
  });
  it('does not reinstall the bundle that is already running, a failed or unfinished one', async () => {
    for (const next of [{ id: 'old', status: 'success' }, { id: 'b3', status: 'error' }, { id: 'b4', status: 'downloading' }, { id: 'builtin' }]) {
      const u = fakeUpdater(next);
      expect(await otaStartupApply(u, memStore())).toBe(false);
      expect(u.set).not.toHaveBeenCalled();
    }
  });
  it('never loops: the same bundle is not tried again within 10 minutes', async () => {
    const store = memStore(), t = 1_000_000;
    const u = fakeUpdater({ id: 'b2', status: 'pending' });
    expect(await otaStartupApply(u, store, t)).toBe(true);
    expect(await otaStartupApply(u, store, t + 60_000)).toBe(false);
    expect(await otaStartupApply(u, store, t + 11 * 60_000)).toBe(true);
  });
  it('an app build whose plugin lacks getNextBundle is left alone (no hold that would block every update)', async () => {
    const u = { getNextBundle: vi.fn(async () => { throw new Error('not implemented'); }), setMultiDelay: vi.fn(), current: vi.fn(), set: vi.fn() };
    await expect(otaStartupApply(u, memStore())).rejects.toThrow();
    expect(u.setMultiDelay).not.toHaveBeenCalled();
  });
});

describe('the followed job survives a page reload', () => {
  it('is remembered while followed and forgotten when it ends', () => {
    const s = memStore();
    rememberFollowedJob('j1', s, 1000);
    expect(followedJobToResume(s, 2000)).toBe('j1');
    forgetFollowedJob('j1', s);
    expect(followedJobToResume(s, 2000)).toBe(null);
  });
  it('a server copy followed inside keeps its own entry until it ends', () => {
    const s = memStore();
    rememberFollowedJob('j1', s, 1000); rememberFollowedJob('copy', s, 1500);
    forgetFollowedJob('j1', s);
    expect(followedJobToResume(s, 2000)).toBe('copy');
  });
  it('an old entry is not resumed', () => {
    const s = memStore();
    rememberFollowedJob('j1', s, 0);
    expect(followedJobToResume(s, RESUME_WITHIN_MS + 1)).toBe(null);
  });
});
