// @vitest-environment jsdom
import React, { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axios from 'axios';
import BgMusicPicker from './BgMusicPicker.jsx';

vi.mock('axios', () => ({ default: { get: vi.fn() } }));
afterEach(() => { cleanup(); vi.clearAllMocks(); });

const LIST = { default_volume: 0.35, tracks: [
  { id: 'another-august', title: 'Another August', mood: 'calm', url: '/api/bg-music/another-august.mp3' },
  { id: 'boss-battle', title: 'Epic Battle', mood: 'action', url: '/api/bg-music/boss-battle.mp3' },
] };

function Harness({ start = '' }) {
  const [v, setV] = useState(start);
  const [vol, setVol] = useState(null);
  return <><BgMusicPicker apiBase="" value={v} onChange={setV} volume={vol} onVolume={setVol} /><span data-testid="chosen">{v || 'none'}</span></>;
}

describe('Background music picker', () => {
  it('lists tracks by mood and picks / unpicks one', async () => {
    axios.get.mockResolvedValue({ data: LIST });
    render(<Harness />);
    await waitFor(() => expect(screen.getByText('Epic Battle')).toBeTruthy());
    expect(screen.getByText('Calm')).toBeTruthy();
    expect(screen.getByText('Action')).toBeTruthy();
    expect(screen.queryByText('Music volume')).toBeNull();
    await userEvent.click(screen.getByText('Epic Battle'));
    expect(screen.getByTestId('chosen').textContent).toBe('boss-battle');
    expect(screen.getByText('Music volume')).toBeTruthy();
    expect(screen.getByText('35%')).toBeTruthy();
    await userEvent.click(screen.getByText('No music'));
    expect(screen.getByTestId('chosen').textContent).toBe('none');
  });

  it('drops a choice the server does not have', async () => {
    axios.get.mockResolvedValue({ data: LIST });
    render(<Harness start="gone-track" />);
    await waitFor(() => expect(screen.getByTestId('chosen').textContent).toBe('none'));
  });

  it('shows nothing when the server has no music', async () => {
    axios.get.mockResolvedValue({ data: { tracks: [] } });
    render(<Harness />);
    await waitFor(() => expect(axios.get).toHaveBeenCalled());
    expect(screen.queryByTestId('bg-music')).toBeNull();
  });
});
