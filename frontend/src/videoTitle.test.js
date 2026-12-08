import { describe, expect, it } from 'vitest';
import { videoTitle } from './videoTitle.js';

const when = new Date(2026, 11, 8, 16, 48);
describe('videoTitle', () => {
  it('turns phone ids into a short dated name', () => {
    expect(videoTitle('8943878b-334c-4e4e-9060-149433dc3abc.mp4', { when })).toBe('Video 8 Dec 16:48');
    expect(videoTitle('recat_1765187234_8943878b-334c-4e4e-9060-149433dc3abc', { when })).toBe('Video 8 Dec 16:48');
    expect(videoTitle('VID_20261208_164812.mp4', { when })).toBe('Video 8 Dec 16:48');
    expect(videoTitle('1000123456.mp4', { when, lang: 'my' })).toBe('ဗီဒီယို 8 Dec 16:48');
  });
  it('keeps real names, shortened', () => {
    expect(videoTitle('The Billionaire Secret Sister EP 1.mov', { when })).toBe('The Billionaire Secret Sister EP 1');
    expect(videoTitle('my_drama_ep2.mp4', { when })).toBe('my drama ep2');
    expect(videoTitle(`${'Long name '.repeat(8)}.mp4`, { when }).length).toBe(40);
  });
});
