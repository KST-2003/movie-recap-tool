// @vitest-environment jsdom
import React from 'react';
import { afterEach, describe, it, expect } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { LangProvider } from './i18n.jsx';
import GoogleButton from './GoogleButton.jsx';
import DeleteAccountDialog from './DeleteAccountDialog.jsx';
afterEach(cleanup);

describe('Google sign-in pieces', () => {
  it('no Google button without a client ID', () => {
    render(<LangProvider><GoogleButton clientId={null} onToken={() => {}} /></LangProvider>);
    expect(screen.queryByTestId('google-button')).toBeNull();
  });
  it('a place for Google\'s button when a client ID is set (website)', () => {
    render(<LangProvider><GoogleButton clientId="web-1.apps.googleusercontent.com" onToken={() => {}} /></LangProvider>);
    expect(screen.getByTestId('google-button')).toBeTruthy();
  });
  it('an account made with Google deletes itself with a tick, not a password', () => {
    render(<LangProvider><DeleteAccountDialog apiBase="" noPassword onClose={() => {}} onDeleted={() => {}} /></LangProvider>);
    expect(screen.getByTestId('delete-confirm')).toBeTruthy();
    expect(document.querySelector('input[type=password]')).toBeNull();
  });
});
