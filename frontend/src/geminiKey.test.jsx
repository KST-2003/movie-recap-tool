// @vitest-environment jsdom
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axios from 'axios';
import GeminiKeyCard from './GeminiKeyCard.jsx';

vi.mock('axios', () => ({ default: { put: vi.fn(), post: vi.fn(), delete: vi.fn() } }));
afterEach(() => { cleanup(); vi.clearAllMocks(); });

const NONE = { needed: true, set: false, status: null, used_today: 0, reserved: 0, limit: 500, left: 500, blocked: false, resets_at: '2026-12-04T08:00:00Z' };

describe('Gemini key card (Free plan)', () => {
  it('is not shown when the server says no key is needed', () => {
    render(<GeminiKeyCard apiBase="" info={{ ...NONE, needed: false }} />);
    expect(screen.queryByTestId('gemini-key-card')).toBeNull();
  });

  it('tests and saves a pasted key, then asks the app to reload the account', async () => {
    axios.put.mockResolvedValue({ data: { ok: true, ...NONE, set: true, status: 'ok', last4: 'abcd' } });
    const onChanged = vi.fn();
    render(<GeminiKeyCard apiBase="" info={NONE} onChanged={onChanged} />);
    expect(screen.getByText('Not added')).toBeTruthy();
    await userEvent.type(screen.getByPlaceholderText(/Paste your API key/), '  AIzaSyKEY-123  ');
    await userEvent.click(screen.getByRole('button', { name: 'Test & save' }));
    await waitFor(() => expect(screen.getByText('Key works and is saved.')).toBeTruthy());
    expect(axios.put).toHaveBeenCalledWith('/api/gemini-key', { key: 'AIzaSyKEY-123' });
    expect(onChanged).toHaveBeenCalledOnce();
  });

  it("shows the server's reason when a key fails its test", async () => {
    axios.put.mockRejectedValue({ response: { data: { detail: 'Google says this key is not valid. Check that you copied the whole key.' } } });
    render(<GeminiKeyCard apiBase="" info={NONE} />);
    await userEvent.type(screen.getByPlaceholderText(/Paste your API key/), 'AIzaBAD');
    await userEvent.click(screen.getByRole('button', { name: 'Test & save' }));
    await waitFor(() => expect(screen.getByText(/not valid/)).toBeTruthy());
  });

  it('shows the saved key only by its last 4, the requests left today, and can test it again', async () => {
    axios.post.mockResolvedValue({ data: { ok: false, message: "This key works, but it has used today's free requests. It can be used again after it resets." } });
    render(<GeminiKeyCard apiBase="" info={{ ...NONE, set: true, status: 'ok', last4: 'abcd', used_today: 40, reserved: 10, left: 450 }} />);
    expect(screen.getByText('••••abcd')).toBeTruthy();
    expect(screen.getByTestId('key-left').textContent).toBe('450 of 500 left');
    expect(screen.getByText('Working')).toBeTruthy();
    await userEvent.click(screen.getByRole('button', { name: 'Test key' }));
    await waitFor(() => expect(screen.getByText(/used today's free requests/)).toBeTruthy());
  });

  it('before the admin activates the account: shown but disabled (owner, 2026-12-06)', () => {
    render(<GeminiKeyCard apiBase="" info={{ ...NONE, activated: false }} />);
    expect(screen.getByTestId('gemini-key-card')).toBeTruthy();
    expect(screen.getByTestId('key-inactive')).toBeTruthy();
    expect(screen.getByPlaceholderText(/Paste your API key/).disabled).toBe(true);
    expect(screen.getByRole('button', { name: 'Test & save' }).disabled).toBe(true);
  });

  it('a key that passed is locked: no input, no Remove, only Test key', () => {
    render(<GeminiKeyCard apiBase="" info={{ ...NONE, activated: true, set: true, status: 'ok', last4: 'abcd', locked: true }} />);
    expect(screen.getByTestId('key-locked')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Remove' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Test & save' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Test key' })).toBeTruthy();
  });
});
