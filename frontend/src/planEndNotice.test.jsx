// @vitest-environment jsdom
import React from 'react';
import { afterEach, describe, it, expect } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
afterEach(cleanup);
import { LangProvider } from './i18n.jsx';
import PlanEndNotice, { planEndState } from './PlanEndNotice.jsx';

const DAY = 86400000;
const iso = (ms) => new Date(Date.now() + ms).toISOString();

describe('plan end notice', () => {
  it('nothing more than 5 days before the end, nothing without an end date or for admins', () => {
    expect(planEndState({ expires_at: iso(10 * DAY) })).toBeNull();
    expect(planEndState({ expires_at: iso(6 * DAY) })).toBeNull();
    expect(planEndState({})).toBeNull();
    expect(planEndState({ is_admin: true, expires_at: iso(DAY) })).toBeNull();
  });
  it('yellow box within 5 days: contact the admin to renew', () => {
    render(<LangProvider><PlanEndNotice account={{ plan: 'pro', expires_at: iso(3 * DAY - 1000) }} /></LangProvider>);
    expect(screen.getByTestId('plan-end-notice').textContent).toMatch(/ends in 3 days/);
    expect(screen.getByTestId('plan-end-notice').textContent).toMatch(/Contact the admin to renew your plan/);
  });
  it('after the end: Free plan, leftover plan credits on hold, no suspension', () => {
    const acc = { plan: 'free', plan_ended: true, paid_plan: 'plus', expires_at: iso(-30 * DAY), held_credits: 1200 };
    expect(planEndState(acc).ended).toBe(true);
    render(<LangProvider><PlanEndNotice account={acc} /></LangProvider>);
    const t = screen.getByTestId('plan-end-notice').textContent;
    expect(t).toMatch(/Plus plan has ended.*Free plan.*1,200 remaining plan credits are kept on hold.*activate the Free plan/);
    expect(t).not.toMatch(/suspend|THB/);
  });
  it('a Free plan month ending: the key is removed and activation credits expire', () => {
    render(<LangProvider><PlanEndNotice account={{ plan: 'free', gemini_key: { needed: true, activated: true, active_until: iso(2 * DAY - 1000) } }} /></LangProvider>);
    expect(screen.getByTestId('plan-end-notice').textContent).toMatch(/Free plan ends in 2 days.*Contact the admin to renew/);
    expect(planEndState({ plan: 'free', gemini_key: { active_until: iso(20 * DAY) } })).toBeNull();
  });
});
