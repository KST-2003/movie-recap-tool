// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { render } from '@testing-library/react';
import React from 'react';
import { edgeSwipe, runBack, useBack } from './backStack.js';

function Screen({ open, onBack }) { useBack(open, onBack); return null; }

const touch = (type, x, y) => {
  const t = { clientX: x, clientY: y };
  const e = new Event(type);
  Object.assign(e, { touches: type === 'touchend' ? [] : [t], changedTouches: [t] });
  window.dispatchEvent(e);
};

describe('back', () => {
  it('an open screen inside a page goes back first, then nothing is left', () => {
    const onBack = vi.fn();
    const { rerender } = render(<Screen open onBack={onBack} />);
    expect(runBack()).toBe(true);
    expect(onBack).toHaveBeenCalledTimes(1);
    rerender(<Screen open={false} onBack={onBack} />);
    expect(runBack()).toBe(false);
  });
  it('a swipe from the left edge is back, a scroll or a swipe from the middle is not', () => {
    const back = vi.fn();
    const stop = edgeSwipe(back);
    touch('touchstart', 10, 300); touch('touchmove', 80, 305); touch('touchend', 140, 310);
    expect(back).toHaveBeenCalledTimes(1);
    touch('touchstart', 200, 300); touch('touchend', 340, 300);    // not from the edge
    touch('touchstart', 10, 300); touch('touchend', 30, 500);      // mostly up / down
    expect(back).toHaveBeenCalledTimes(1);
    stop();
  });
});
