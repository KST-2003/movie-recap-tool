// @vitest-environment jsdom
import React from 'react';
import { afterEach, expect, it } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import ThumbnailSamples from './ThumbnailSamples.jsx';

// jsdom has no PointerEvent: without this, fired pointer events carry no clientX / clientY
if (typeof window.PointerEvent === 'undefined') window.PointerEvent = class extends MouseEvent {};
afterEach(cleanup);
const open = (n) => fireEvent.click(screen.getByTestId('thumb-samples').querySelectorAll('button')[n - 1]);
const viewer = () => screen.queryByTestId('thumb-viewer');
const shown = () => viewer().querySelector('img').getAttribute('src');
const drag = (dx, dy) => {
  const v = viewer();
  fireEvent.pointerDown(v, { clientX: 200, clientY: 300 });
  fireEvent.pointerMove(v, { clientX: 200 + dx / 2, clientY: 300 + dy / 2 });
  fireEvent.pointerMove(v, { clientX: 200 + dx, clientY: 300 + dy });
  fireEvent.pointerUp(v, { clientX: 200 + dx, clientY: 300 + dy });
};

it('shows 5 samples; tapping one opens it full screen; X closes', () => {
  render(<ThumbnailSamples />);
  expect(screen.getByTestId('thumb-samples').querySelectorAll('button')).toHaveLength(5);
  open(3);
  expect(viewer()).not.toBeNull();
  expect(shown()).toMatch(/s3\.jpg$/);
  fireEvent.click(screen.getByTestId('thumb-viewer-close'));
  expect(viewer()).toBeNull();
});

it('pulling down far enough closes; a short pull does not', () => {
  render(<ThumbnailSamples />);
  open(1);
  act(() => drag(0, 40));
  expect(viewer()).not.toBeNull();
  act(() => drag(0, 200));
  expect(viewer()).toBeNull();
});

it('swipe left / right moves between samples (wrapping); Escape and Android back close', () => {
  render(<ThumbnailSamples />);
  open(5);
  act(() => drag(-150, 0));
  expect(shown()).toMatch(/s1\.jpg$/);
  act(() => drag(150, 0));
  expect(shown()).toMatch(/s5\.jpg$/);
  fireEvent.keyDown(window, { key: 'Escape' });
  expect(viewer()).toBeNull();
  open(2);
  expect(typeof window.__recatCloseOverlay).toBe('function');
  act(() => window.__recatCloseOverlay());
  expect(viewer()).toBeNull();
  expect(window.__recatCloseOverlay).toBeUndefined();
});
