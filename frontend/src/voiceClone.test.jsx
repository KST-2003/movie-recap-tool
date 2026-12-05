// @vitest-environment jsdom
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axios from 'axios';
import VoiceClonePanel from './VoiceClonePanel.jsx';

vi.mock('axios', () => ({ default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }));
afterEach(() => { cleanup(); vi.clearAllMocks(); });

const LIST = { items: [], max: 3, enabled: true, read_text: 'ဒီဇာတ်လမ်းလေးက', min_seconds: 6, max_seconds: 15 };

describe('Voice clone panel', () => {
  it('shows the sentence to read and saves only with a file and the consent tick', async () => {
    axios.get.mockResolvedValue({ data: LIST });
    axios.post.mockResolvedValue({ data: { id: 'clone:abc', status: 'pending' } });
    render(<VoiceClonePanel apiBase="" />);
    await userEvent.click(await screen.findByTestId('clone-add'));
    expect(screen.getByText('ဒီဇာတ်လမ်းလေးက')).toBeTruthy();
    const save = screen.getByTestId('clone-save');
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('clone-file'), { target: { files: [new File(['x'], 'me.m4a', { type: 'audio/mp4' })] } });
    expect(save.disabled).toBe(true);   // consent still missing
    await userEvent.click(screen.getByTestId('clone-consent'));
    expect(save.disabled).toBe(false);
    await userEvent.type(screen.getByTestId('clone-name'), 'Aye');
    await userEvent.click(save);
    await waitFor(() => expect(axios.post).toHaveBeenCalledOnce());
    const fd = axios.post.mock.calls[0][1];
    expect(axios.post.mock.calls[0][0]).toBe('/api/voice-clones');
    expect(fd.get('consent')).toBe('true');
    expect(fd.get('name')).toBe('Aye');
  });

  it('lists saved voices with their state and blocks adding past the limit', async () => {
    axios.get.mockResolvedValue({ data: { ...LIST, max: 1, items: [{ id: 'clone:abc', name: 'Aye', gender: 'female', status: 'ready', has_sample: true }] } });
    render(<VoiceClonePanel apiBase="" />);
    expect(await screen.findByText('Aye')).toBeTruthy();
    expect(screen.getByText('Ready')).toBeTruthy();
    expect(screen.getByTestId('clone-add').disabled).toBe(true);
  });
});
