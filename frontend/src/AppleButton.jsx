import React, { useEffect, useState } from 'react';
import { Capacitor } from '@capacitor/core';
import { useI18n } from './i18n.jsx';
import { isNative } from './native.js';

// "Continue with Apple" (owner, 2026-12-07). Two ways to get Apple's identity token, which backend/apple_login.py checks against Apple's keys:
// - iPhone app: the native plugin (@capgo/capacitor-social-login, provider "apple" = AuthenticationServices). App Store rule 4.8 asks
//   for it next to Google sign-in. Store builds before 5 have the plugin with Apple switched off: the button shows from build 5 on.
// - Website: Apple's JS (appleid.auth.js) in a popup, with the web Services ID (server env APPLE_SERVICES_ID, served as
//   apple_web_client_id by /api/auth/options). No Services ID = no website button. The return URL registered for that Services ID at
//   developer.apple.com must be WEB_REDIRECT (the popup hands the token back to this page; the URL itself is not loaded).
// Android app: no button (Apple's sign-in there would need a web redirect flow).
export const WEB_REDIRECT = 'https://movie-recap.bronicon.co/apple-signin';

let init = null;
async function nativeToken() {
  const { SocialLogin } = await import('@capgo/capacitor-social-login');
  if (!init) init = SocialLogin.initialize({ apple: { clientId: 'co.bronicon.recat' } }).catch((e) => { init = null; throw e; });
  await init;
  const res = await SocialLogin.login({ provider: 'apple', options: { scopes: ['email', 'name'] } });
  return res?.result?.idToken || null;
}

let script = null;
function loadAppleJs() {
  if (window.AppleID?.auth) return Promise.resolve();
  if (!script) {
    script = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = `https://appleid.cdn-apple.com/appleauth/static/jsapi/appleid/1/en_US/appleid.auth.js`;
      s.async = true;
      s.onload = () => resolve();
      s.onerror = () => { script = null; reject(new Error('apple script')); };
      document.head.appendChild(s);
    });
  }
  return script;
}
async function webToken(clientId) {
  await loadAppleJs();
  window.AppleID.auth.init({ clientId, scope: 'name email', redirectURI: WEB_REDIRECT, usePopup: true,
    state: Math.random().toString(36).slice(2) });
  const res = await window.AppleID.auth.signIn();
  return res?.authorization?.id_token || null;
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
const nativeOk = () => isNative && Capacitor.getPlatform() === 'ios' && Capacitor.isPluginAvailable('SocialLogin');

// on = /api/auth/options apple_signin; webClientId = apple_web_client_id (website only)
export function useAppleReady(on, webClientId = null) {
  const [ok, setOk] = useState(buildOk === true);
  useEffect(() => { if (on && nativeOk() && buildOk === null) checkBuild().then(setOk); }, [on]);
  if (!on) return false;
  if (!isNative) return !!webClientId;
  return nativeOk() && ok;
}
const cancelled = (e) => /cancel|1001|popup_closed_by_user|user_cancelled/i.test(String(e?.error || e?.message || e?.code || e || ''));

function AppleLogo() {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" aria-hidden="true" fill="currentColor">
      <path d="M16.37 12.6c-.02-2.2 1.8-3.26 1.88-3.31-1.03-1.5-2.62-1.71-3.18-1.73-1.35-.14-2.64.8-3.33.8-.69 0-1.74-.78-2.87-.76-1.47.02-2.83.86-3.59 2.18-1.53 2.66-.39 6.6 1.1 8.75.73 1.05 1.59 2.24 2.72 2.2 1.1-.04 1.51-.71 2.84-.71 1.32 0 1.7.71 2.86.69 1.18-.02 1.93-1.07 2.65-2.13.84-1.22 1.18-2.41 1.2-2.47-.03-.01-2.3-.88-2.32-3.5zM14.2 6.13c.6-.73 1.01-1.75.9-2.76-.87.04-1.92.58-2.54 1.31-.56.65-1.05 1.68-.92 2.68.97.07 1.96-.49 2.56-1.23z" />
    </svg>
  );
}

export default function AppleButton({ on, webClientId = null, onToken, onError, signup = false }) {
  const { tr } = useI18n();
  const [busy, setBusy] = useState(false);
  const ready = useAppleReady(on, webClientId);
  if (!ready) return null;
  const press = async () => {
    setBusy(true);
    try {
      const tok = isNative ? await nativeToken() : await webToken(webClientId);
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
