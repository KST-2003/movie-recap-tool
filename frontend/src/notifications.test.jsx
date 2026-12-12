// @vitest-environment jsdom
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axios from 'axios';
import NotificationsPage from './NotificationsPage.jsx';
import ProfilePage from './ProfilePage.jsx';
import { takeOpenFromUrl } from './notifications.js';

vi.mock('axios', () => ({ default: { get: vi.fn(), post: vi.fn() } }));
afterEach(() => { cleanup(); vi.clearAllMocks(); });

const soon = new Date(Date.now() + 50 * 3600 * 1000).toISOString();
const ITEMS = [
  { id: 3, kind: 'gift', title: 'New year gift', body: 'Enjoy!', credits: 20, expires_at: soon, state: 'open', read: false, created_at: new Date().toISOString() },
  { id: 2, kind: 'message', title: 'New voices', body: 'Try Hla Hla', credits: 0, read: true, created_at: new Date().toISOString() },
  { id: 1, kind: 'gift', title: 'Old gift', body: 'Too late', credits: 5, expires_at: new Date(Date.now() - 1000).toISOString(), state: 'expired', read: true, created_at: new Date().toISOString() },
];

describe('notifications page', () => {
  it('lists gifts and messages, marks them read, claims a gift with a celebration that closes', async () => {
    axios.get.mockResolvedValue({ data: { items: ITEMS, unread: 1 } });
    axios.post.mockImplementation((url) => Promise.resolve({ data: url.endsWith('/claim') ? { ok: true, credits: 20, bought_credits: 120 } : { unread: 0 } }));
    const onUnread = vi.fn();
    const onClaimed = vi.fn();
    render(<NotificationsPage apiBase="" onUnread={onUnread} onClaimed={onClaimed} />);
    await waitFor(() => expect(screen.getByText('New year gift')).toBeTruthy());
    expect(screen.getByText('New voices')).toBeTruthy();
    expect(screen.getByText('Expired')).toBeTruthy();
    expect(screen.getByText(/2 days left to claim/)).toBeTruthy();
    await waitFor(() => expect(onUnread).toHaveBeenCalledWith(0));   // opening the page marks everything read
    expect(axios.post).toHaveBeenCalledWith('/api/notifications/read', {});
    await userEvent.click(screen.getByTestId('claim'));
    await waitFor(() => expect(screen.getByTestId('celebration')).toBeTruthy());
    expect(axios.post).toHaveBeenCalledWith('/api/notifications/3/claim');
    expect(screen.getByTestId('celebration-credits').textContent).toBe('+20');
    expect(onClaimed).toHaveBeenCalledOnce();
    await userEvent.click(screen.getByTestId('celebration-close'));
    expect(screen.queryByTestId('celebration')).toBeNull();
    expect(screen.queryByTestId('claim')).toBeNull();
    expect(screen.getByText(/Claimed/)).toBeTruthy();
  });

  it('a gift claimed elsewhere / expired meanwhile is shown so, with a message', async () => {
    axios.get.mockResolvedValue({ data: { items: [ITEMS[0]], unread: 0 } });
    axios.post.mockRejectedValue({ response: { status: 410 } });
    render(<NotificationsPage apiBase="" />);
    await waitFor(() => expect(screen.getByTestId('claim')).toBeTruthy());
    await userEvent.click(screen.getByTestId('claim'));
    await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/expired/));
    expect(screen.queryByTestId('celebration')).toBeNull();
  });

  it('empty page', async () => {
    axios.get.mockResolvedValue({ data: { items: [], unread: 0 } });
    render(<NotificationsPage apiBase="" />);
    await waitFor(() => expect(screen.getByTestId('no-notifications')).toBeTruthy());
  });

  it('the profile shows a Notifications row with the number of new ones', async () => {
    axios.get.mockImplementation((url) => Promise.resolve({ data: url.endsWith('/api/plans') ? { current: 'pro', packs: [], plans: [] } : { month_videos: 0, total_videos: 0, month_used_seconds: 0 } }));
    const onNotifications = vi.fn();
    render(<ProfilePage apiBase="" account={{ email: 'kyaw', plan: 'pro' }} unread={3} onNotifications={onNotifications} onUsage={() => {}} onHelp={() => {}} onLogout={() => {}} />);
    expect(screen.getByTestId('nav-badge').textContent).toBe('3');
    await userEvent.click(screen.getByTestId('open-notifications'));
    expect(onNotifications).toHaveBeenCalledOnce();
  });

  it('a link from the browser notification opens the page and is removed from the address', () => {
    window.history.replaceState(null, '', '/?open=job&job=abc');
    expect(takeOpenFromUrl()).toEqual({ open: 'job', job_id: 'abc' });
    expect(window.location.search).toBe('');
    expect(takeOpenFromUrl()).toBeNull();
  });
});
