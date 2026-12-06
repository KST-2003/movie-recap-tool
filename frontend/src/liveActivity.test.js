import { describe, expect, it } from 'vitest';
import { stateFromProgress } from './liveActivity.js';

describe('Live Activity state (same steps as backend/live_activity.py)', () => {
  it('upload, queue and pipeline steps', () => {
    expect(stateFromProgress({ uploadPct: 40 })).toEqual({ phase: 'uploading', progress: 0.4, step: 'upload' });
    expect(stateFromProgress({ uploadPct: null, queued: true, queuePos: 3 })).toMatchObject({ phase: 'queued', step: 'queue', queuePos: 3 });
    expect(stateFromProgress({ pct: 3 }).step).toBe('detect');
    expect(stateFromProgress({ pct: 20 }).step).toBe('translate');
    expect(stateFromProgress({ pct: 50 }).step).toBe('voice');
    expect(stateFromProgress({ pct: 66 }).step).toBe('fit');
    expect(stateFromProgress({ pct: 90 })).toMatchObject({ step: 'render', progress: 0.9 });
  });
  it('device render: server part is 70 % of the bar, the phone the rest', () => {
    expect(stateFromProgress({ pct: 80, deviceJob: true })).toMatchObject({ step: 'sound', progress: 0.56 });
    expect(stateFromProgress({ pct: 50, device: true, deviceJob: true })).toMatchObject({ step: 'device', progress: 0.85 });
  });
  it('time left becomes an end time', () => {
    const s = stateFromProgress({ pct: 50, etaSeconds: 120 });
    expect(s.etaEnd).toBeGreaterThan(Date.now() / 1000 + 100);
    expect(stateFromProgress({ pct: 50, etaSeconds: null }).etaEnd).toBeUndefined();
  });
});
