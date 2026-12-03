// @vitest-environment jsdom
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axios from 'axios';
import ProfilePage from './ProfilePage.jsx';

vi.mock('axios', () => ({ default: { get: vi.fn() } }));
afterEach(() => { cleanup(); vi.clearAllMocks(); });

const PLANS = { current: 'plus', packs: [{ minutes: 75, price_thb: 150, bonus_percent: 0 }, { minutes: 1500, price_thb: 2400, bonus_percent: 20 }], plans: [
  { id: 'free', price_thb: 0, free_seconds: 120, voices: ['standard'], editor: false },
  { id: 'plus', price_thb: 2500, minutes_day: 100, minutes_month: 2000, voices: ['standard', 'natural'], editor: true,
    options: [{ months: 1, price_thb: 2500, save_percent: 0 }, { months: 2, price_thb: 4000, save_percent: 20 }] },
  { id: 'pro', price_thb: 3000, minutes_day: 100, minutes_month: 2000, voices: ['standard', 'natural', 'high'], editor: true }] };
const USAGE = { month_videos: 4, total_videos: 9, month_used_seconds: 1500 };

function mockApi(current) {
  axios.get.mockImplementation((url) => Promise.resolve({ data: url.endsWith('/api/plans') ? { ...PLANS, current } : USAGE }));
}

describe('profile page', () => {
  it('shows the plan, usage summary, limits and plans; the Usage details button opens the usage page', async () => {
    mockApi('plus');
    const onUsage = vi.fn();
    const account = { email: 'kyaw', plan: 'plus', used_seconds: 600, daily_minutes: 100, month_used_seconds: 1500, monthly_minutes: 2000, credit_seconds: 0 };
    render(<ProfilePage apiBase="" account={account} onUsage={onUsage} onHelp={() => {}} onLogout={() => {}} />);
    await waitFor(() => expect(screen.getByText('2,500 THB')).toBeTruthy());
    expect(screen.getByText('Your plan')).toBeTruthy();
    expect(screen.getByText('4,000 THB')).toBeTruthy();   // 2 months at once
    expect(screen.getByTestId('credit-packs').textContent).toMatch(/1,500.*2,400 THB.*\+20% credits/);
    expect(screen.getByText('Save 20%')).toBeTruthy();
    expect(screen.getByText('9')).toBeTruthy();   // videos in total
    expect(screen.getByText('25 / 2000 credits')).toBeTruthy();   // this month (plans give credits a month)
    await userEvent.click(screen.getByRole('button', { name: /Usage details/ }));
    expect(onUsage).toHaveBeenCalledOnce();
    const text = document.body.textContent.toLowerCase();
    for (const word of ['gemini', 'azure', 'voxcpm', 'nara', 'google', 'runpod']) expect(text).not.toContain(word);
  });

  it('trial (shared) login: shows the time left on this device and no minute limits', async () => {
    mockApi('free');
    const account = { email: 'trial', plan: 'free', is_trial: true, free: { left: 80, device_left: 80, ip_left: 600, device_total: 120 } };
    render(<ProfilePage apiBase="" account={account} onUsage={() => {}} onHelp={() => {}} onLogout={() => {}} />);
    expect(screen.getByText(/1:20 left on this device/)).toBeTruthy();
    expect(screen.queryByText('Limits')).toBeNull();
  });
});

describe('invite card', () => {
  it('shows a big Get my invite code button, then the code with the friends count', async () => {
    mockApi('plus');
    const onInvite = vi.fn().mockResolvedValue();
    const account = { email: 'kyaw', plan: 'plus', used_seconds: 0, daily_minutes: 100, month_used_seconds: 0, monthly_minutes: 2000 };
    const { rerender } = render(<ProfilePage apiBase="" account={account} onInvite={onInvite} onUsage={() => {}} onHelp={() => {}} onLogout={() => {}} />);
    await userEvent.click(screen.getByRole('button', { name: 'Get my invite code' }));
    expect(onInvite).toHaveBeenCalledOnce();
    rerender(<ProfilePage apiBase="" account={{ ...account, my_invite: { code: 'RC-K7M2PQ9X', joined: 3 } }} onInvite={onInvite} onUsage={() => {}} onHelp={() => {}} onLogout={() => {}} />);
    expect(screen.getByText('RC-K7M2PQ9X')).toBeTruthy();
    expect(screen.getByText('Friends who joined with it: 3')).toBeTruthy();
  });
});
