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
  it('nothing more than 7 days before the end, nothing without an end date or for admins', () => {
    expect(planEndState({ expires_at: iso(10 * DAY) })).toBeNull();
    expect(planEndState({})).toBeNull();
    expect(planEndState({ is_admin: true, expires_at: iso(DAY) })).toBeNull();
  });
  it('yellow box with days left and the data-loss warning within 7 days', () => {
    render(<LangProvider><PlanEndNotice account={{ plan: 'pro', expires_at: iso(3 * DAY - 1000) }} /></LangProvider>);
    expect(screen.getByTestId('plan-end-notice').textContent).toMatch(/ends in 3 days/);
    expect(screen.getByTestId('plan-end-notice').textContent).toMatch(/Free plan for 7 days.*all your videos and data will be lost/);
  });
  it('during the grace days: on the Free plan until the grace date', () => {
    const st = planEndState({ plan: 'free', plan_ended: true, paid_plan: 'plus', expires_at: iso(-DAY), grace_until: iso(6 * DAY - 1000) });
    expect(st.ended).toBe(true);
    expect(st.days).toBe(6);
    render(<LangProvider><PlanEndNotice account={{ plan: 'free', plan_ended: true, paid_plan: 'plus', expires_at: iso(-DAY), grace_until: iso(6 * DAY - 1000) }} /></LangProvider>);
    expect(screen.getByTestId('plan-end-notice').textContent).toMatch(/Plus plan has ended.*Free plan until/);
  });
});
