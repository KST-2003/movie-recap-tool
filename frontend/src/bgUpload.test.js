// @vitest-environment jsdom
// Background upload helpers (native.js): the plugin's events are caught by ONE app-wide listener, so an upload that finishes before
// anyone waits for it is not lost, a 4xx answer counts as a refusal, and acknowledged events are removed from the plugin's cache.
import { beforeEach, describe, expect, it, vi } from 'vitest';

const plugin = { listener: null, acked: [], addListener: vi.fn(async (_n, fn) => { plugin.listener = fn; return { remove: vi.fn() }; }), acknowledgeEvent: vi.fn(async ({ eventId }) => { plugin.acked.push(eventId); }) };
vi.mock('@capacitor/core', () => ({ Capacitor: { isNativePlatform: () => true, getPlatform: () => 'ios', isPluginAvailable: (n) => n === 'Uploader' }, registerPlugin: () => plugin }));
vi.mock('@capacitor/app', () => ({ App: {} }));
vi.mock('@capgo/capacitor-updater', () => ({ CapacitorUpdater: {} }));
vi.mock('@capacitor/filesystem', () => ({ Directory: {}, Filesystem: {} }));
vi.mock('@capacitor/share', () => ({ Share: {} }));
vi.mock('@capacitor/status-bar', () => ({ StatusBar: {}, Style: {} }));

const native = await import('./native.js');

describe('background upload events', () => {
  beforeEach(async () => { await native.initBgUploads(); });

  it('is available only with the native plugin', () => {
    expect(native.bgUploadAvailable()).toBe(true);
  });

  it('keeps a final event that arrives before anyone waits', async () => {
    plugin.listener({ name: 'completed', id: 'p1', eventId: 'e1', payload: { statusCode: 200 } });
    await expect(native.waitBgUpload('p1')).resolves.toEqual({ status: 200 });
    expect(plugin.acked).toContain('e1');
  });

  it('reports progress, then resolves on completion', async () => {
    const seen = [];
    const done = native.waitBgUpload('p2', (p) => seen.push(p));
    await Promise.resolve(); await Promise.resolve();
    plugin.listener({ name: 'uploading', id: 'p2', payload: { percent: 40 } });
    plugin.listener({ name: 'uploading', id: 'other', payload: { percent: 99 } });
    plugin.listener({ name: 'completed', id: 'p2', eventId: 'e2', payload: { statusCode: 200 } });
    await expect(done).resolves.toEqual({ status: 200 });
    expect(seen).toEqual([40]);
  });

  it('treats a refused upload (402) as a failure with its status', async () => {
    plugin.listener({ name: 'completed', id: 'p3', eventId: 'e3', payload: { statusCode: 402 } });
    await expect(native.waitBgUpload('p3')).rejects.toMatchObject({ status: 402 });
  });

  it('rejects when the upload failed without reaching the server', async () => {
    plugin.listener({ name: 'failed', id: 'p4', eventId: 'e4', payload: { error: 'offline' } });
    await expect(native.waitBgUpload('p4')).rejects.toMatchObject({ status: 0, message: 'offline' });
  });

  it('remembers a pending upload for two days only', () => {
    localStorage.setItem('recat_bg_upload', JSON.stringify({ uploadId: 'up-x', pluginId: 'p', at: Date.now() }));
    expect(native.pendingBgUpload()?.uploadId).toBe('up-x');
    localStorage.setItem('recat_bg_upload', JSON.stringify({ uploadId: 'up-y', pluginId: 'p', at: Date.now() - 3 * 86400000 }));
    expect(native.pendingBgUpload()).toBe(null);
    native.clearPendingBgUpload();
    expect(localStorage.getItem('recat_bg_upload')).toBe(null);
  });
});
