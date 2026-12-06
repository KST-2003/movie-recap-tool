import React, { useEffect, useState } from 'react';
import { Capacitor } from '@capacitor/core';
import { useI18n } from './i18n.jsx';
import { isNative } from './native.js';

// "Continue with Apple" (owner, 2026-12-07). iPhone app only: App Store rule 4.8 asks for Sign in with Apple next to Google sign-in.
// The native plugin (@capgo/capacitor-social-login, provider "apple" = Apple's AuthenticationServices) gives Apple's identity token, which
// backend/apple_login.py checks against Apple's keys. Shown only when the server switched it on (APPLE_SIGNIN=1) AND this app build has the
// plugin with Apple enabled (builds made before the "Sign in with Apple" capability lack it: the call fails and the button stays hidden).
let init = null;
async function appleToken() {
  const { SocialLogin } = await import('@capgo/capacitor-social-login');
  if (!init) init = SocialLogin.initialize({ apple: { clientId: 'co.bronicon.recat' } }).catch((e) => { init = null; throw e; });
  await init;
  const res = await SocialLogin.login({ provider: 'apple', options: { scopes: ['email', 'name'] } });
  return res?.result?.idToken || null;
}

// Store builds before 5 have the plugin but its Apple part switched off: the button is shown only from build MIN_BUILD on.
const MIN_BUILD = 5;
let buildOk = null;
async function checkBuild() {
  if (buildOk !== null) return buildOk;
  try {
    const { App } = await import('@capacitor/app');
    buildOk = Number((await App.getInfo()).build) >= MIN_BUILD;
  } catch { buildOk = false; }
  return buildOk;
}
const platformOk = () => isNative && Capacitor.getPlatform() === 'ios' && Capacitor.isPluginAvailable('SocialLogin');
export const appleAvailable = (on) => !!on && platformOk() && buildOk === true;
export function useAppleReady(on) {
  const [ok, setOk] = useState(buildOk === true);
  useEffect(() => { if (on && platformOk() && buildOk === null) checkBuild().then(setOk); }, [on]);
  return !!on && platformOk() && ok;
}
const cancelled = (e) => /cancel|1001/i.test(String(e?.message || e?.code || e || ''));

function AppleLogo() {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" aria-hidden="true" fill="currentColor">
      <path d="M16.37 12.6c-.02-2.2 1.8-3.26 1.88-3.31-1.03-1.5-2.62-1.71-3.18-1.73-1.35-.14-2.64.8-3.33.8-.69 0-1.74-.78-2.87-.76-1.47.02-2.83.86-3.59 2.18-1.53 2.66-.39 6.6 1.1 8.75.73 1.05 1.59 2.24 2.72 2.2 1.1-.04 1.51-.71 2.84-.71 1.32 0 1.7.71 2.86.69 1.18-.02 1.93-1.07 2.65-2.13.84-1.22 1.18-2.41 1.2-2.47-.03-.01-2.3-.88-2.32-3.5zM14.2 6.13c.6-.73 1.01-1.75.9-2.76-.87.04-1.92.58-2.54 1.31-.56.65-1.05 1.68-.92 2.68.97.07 1.96-.49 2.56-1.23z" />
    </svg>
  );
}

export default function AppleButton({ on, onToken, onError, signup = false }) {
  const { tr } = useI18n();
  const [busy, setBusy] = useState(false);
  const ready = useAppleReady(on);
  if (!ready) return null;
  const press = async () => {
    setBusy(true);
    try {
      const tok = await appleToken();
      if (tok) await onToken(tok);
      else onError?.(tr('Apple sign-in did not work. Please try again.'));
    } catch (e) {
      if (!cancelled(e)) onError?.(tr('Apple sign-in did not work. Please try again.'));
    } finally {
      setBusy(false);
    }
  };
  return (
    <button type="button" onClick={() => press()} disabled={busy} data-testid="apple-button"
      className="flex min-h-[44px] w-full items-center justify-center gap-2 rounded-full bg-black px-4 text-sm font-medium text-white disabled:opacity-60">
      {busy ? <span className="h-5 w-5 animate-spin rounded-full border-2 border-white border-t-transparent" /> : <AppleLogo />}
      {tr(signup ? 'Sign up with Apple' : 'Continue with Apple')}
    </button>
  );
}
