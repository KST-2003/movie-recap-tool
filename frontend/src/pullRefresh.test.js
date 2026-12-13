// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest';
import { pullToRefresh, PULL_TRIGGER } from './pullRefresh.js';

const touch = (type, x, y, target = document.body) => {
  const e = new Event(type, { bubbles: true });
  const t = [{ clientX: x, clientY: y }];
  Object.assign(e, { touches: type === 'touchend' ? [] : t, changedTouches: t });
  Object.defineProperty(e, 'target', { value: target });
  window.dispatchEvent(e);
};
const pull = (dy, x = 150, target) => { touch('touchstart', x, 100, target); touch('touchmove', x, 100 + dy / 2, target); touch('touchmove', x, 100 + dy, target); touch('touchend', x, 100 + dy, target); };

describe('pull to refresh', () => {
  let off;
  afterEach(() => { off?.(); window.scrollY = 0; });
  const setup = (canStart) => {
    const onRefresh = vi.fn(), onDrag = vi.fn();
    off = pullToRefresh({ onRefresh, onDrag, canStart });
    return { onRefresh, onDrag };
  };
  it('refreshes after a long pull at the top', () => {
    const { onRefresh, onDrag } = setup();
    pull(10 + PULL_TRIGGER * 2 + 20);
    expect(onRefresh).toHaveBeenCalledTimes(1);
    expect(onDrag).toHaveBeenLastCalledWith(0);
  });
  it('a short pull does nothing', () => {
    const { onRefresh } = setup();
    pull(60);
    expect(onRefresh).not.toHaveBeenCalled();
  });
  it('not when the page is scrolled down', () => {
    const { onRefresh } = setup();
    window.scrollY = 300;
    pull(400);
    expect(onRefresh).not.toHaveBeenCalled();
  });
  it('not from the left edge (back swipe), an input, or when the app says no', () => {
    const { onRefresh } = setup(() => false);
    pull(400);
    off();
    const r2 = setup();
    pull(400, 10);
    const input = document.createElement('input'); document.body.appendChild(input);
    pull(400, 150, input);
    expect(onRefresh).not.toHaveBeenCalled();
    expect(r2.onRefresh).not.toHaveBeenCalled();
  });
  it('a sideways swipe is not a pull', () => {
    const { onRefresh } = setup();
    touch('touchstart', 100, 100); touch('touchmove', 200, 110); touch('touchmove', 200, 400); touch('touchend', 200, 400);
    expect(onRefresh).not.toHaveBeenCalled();
  });
});
